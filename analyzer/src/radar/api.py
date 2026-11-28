"""HTTP server: several repositories, one dashboard.

- `/api/repos` lists the analysed repositories; `POST /api/repos {"url": "https://github.com/owner/repo"}` clones a
  GitHub repository (two years of history) in the background and queues its analysis.
- `/api/r/<repo>/...` is the per-repository API (view, series, unit, partition, config, overrides, source, ...). Every
  screen is one View page; the API serves any view config the same way.
- One background worker runs queued jobs for all repositories, one job per repository in turn.

Writes (overrides, config edits) are versioned with author and reason, can be reverted, and queue a `rescore`; there is
no access control between editors (plan, "Decisions taken").
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import threading
import time
import traceback
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import db, pipeline
from .config import DATA_DIR, ROOT, WORK_DIR
from .graph import add_manual_edges, build_unit_graph
from .history import git_bytes
from .partition import active_overrides, glob_re, load_partition, slug
from .calibrate import calibrate as run_calibration
from .resolve import Edge
from .teams_xray import DEFAULT_WINDOW_DAYS, compute_teams_xray, extract_db_commits, extract_git_commits

WEB_DIST = Path(os.environ.get("RADAR_WEB_DIST", ROOT / "web" / "dist"))
HISTORY_YEARS = float(os.environ.get("RADAR_HISTORY_YEARS", "0"))  # 0 = the full history
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")
GITHUB_RE = re.compile(r"^(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?(?:[#?].*)?$")
SHORT_RE = re.compile(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$")


class OverrideIn(BaseModel):
    view: str
    scope: str
    kind: str
    payload: dict
    author: str
    reason: str


class RevertIn(BaseModel):
    author: str
    reason: str


class ConfigIn(BaseModel):
    config: dict
    author: str
    reason: str


class MergeIn(BaseModel):
    sha: str


class ResplitIn(BaseModel):
    view: str
    scope: str
    author: str
    reason: str


class StructureIn(BaseModel):
    paused: bool


class RepoIn(BaseModel):
    url: str


class ModelIn(BaseModel):
    model: str


SOURCE_EXT = re.compile(r"\.(rs|c|cc|cpp|cxx|h|hh|hpp|m|mm|swift|rb|scala|sc|kt|kts|dart|ex|exs|erl|hs|ml|fs|clj|cljs|lua|r|jl|zig|nim|"
                        r"vue|svelte|sh|bash|ps1|sql|proto|graphql|cs|go|py|java|ts|tsx|js|jsx|mjs|cjs|php)$")
# test support code that the general test pattern does not catch (benchmarks, test utils, fixtures, e2e runners)
TEST_SUPPORT = re.compile(r"(^|/)([\w-]*test[-_]?utils?|[\w-]*-testing|testing|fixtures?|mock-data|mocks?|micro)?benchmarks?/|"
                          r"(^|/)([\w-]*test[-_]?utils?|[\w-]*-testing|fixtures?|mock-data|__mocks__|cypress|playwright|vitest-config)/|"
                          r"\.(cy|e2e|bench)\.[a-z]+$|\.(test|spec)\.(mjs|cjs|mts|cts)$|\.(test|spec)[.-][\w.-]+\.[a-z]+$|"
                          r"(^|/)[\w.-]*(vitest|jest|karma|stryker)[\w.-]*\.(ts|js|mjs|cjs|mts|cts)$|"
                          r"(^|/)(playwright|cypress)[\w.-]*\.config[\w.-]*\.[a-z]+$|"
                          r"(^|/)\.[^/]+(/|$)", re.I)  # hidden folders and files: tooling (.github, .claude, .agents, .eslintrc.js ...)

# tool configuration that changes with everything (lint rule updates, build tweaks) and links unrelated files
TOOL_CONFIG = re.compile(r"(^|/)(eslint|prettier|stylelint|babel|webpack|rollup|vite|vitest|tsup|esbuild|tailwind|postcss|commitlint|"
                         r"lint-staged|biome|turbo|nx|karma|jest|svelte|next|nuxt|astro|remix|metro|tsconfig)[\w.-]*\.(js|cjs|mjs|ts|cts|mts|json)$|"
                         r"\.config\.(js|cjs|mjs|ts|cts|mts)$|(^|/)(eslint|eslint-rules|eslint-plugin[\w-]*|lint-rules)/")

# commit messages of mass changes that say nothing about how the code belongs together
REFACTOR = re.compile(
    # the subject starts (after an optional "Area:" prefix) with what the commit does: a refactoring or mass change
    r"^\s*(?:[\w .&/()-]{1,40}:\s*)?(?:\[[^\]]*\]\s*)?"
    r"(refactor\w*|renam\w*|mov(e|es|ed|ing)\b|reformat\w*|format (the )?code|apply (prettier|spotless|formatting|linter)|"
    r"lint\w*|migrat\w*|clean[- ]?up|bump\w*|upgrad\w*|update (the )?(license|copyright)|codemod|sort imports)", re.I)
OVERRIDE_KINDS = {"rename", "move", "add_unit", "merge", "set_kind", "set_layer", "set_purpose", "edge", "stop", "deeper"}


class CalibrateIn(BaseModel):
    view: str = "level"
    scope: str = "repo"
    ranking: list[str]  # unit ids, most structural debt first (the expert's order)
    metric: str = "relative"
    snapshot: int | None = None


# ---------------------------------------------------------------------------------------------- per-repo API

def create_repo_app(name: str, llm=None) -> FastAPI:
    path = pipeline.db_path(name)
    app = FastAPI(title=f"radar:{name}")
    local = threading.local()

    def con() -> sqlite3.Connection:
        c = getattr(local, "con", None)
        if c is None:
            c = local.con = db.connect(path)
        return c

    def repo_path() -> Path:
        return Path(db.get_meta(con(), "path") or ".")

    def snapshot_row(sid: int | None) -> sqlite3.Row:
        c = con()
        if sid is None:
            r = c.execute("SELECT * FROM snapshot WHERE status='done' ORDER BY date DESC, id DESC LIMIT 1").fetchone()
        else:
            r = c.execute("SELECT * FROM snapshot WHERE id=?", (sid,)).fetchone()
        if r is None:
            raise HTTPException(404, "no analysed snapshot yet")
        return r

    def snap_dict(r) -> dict:
        return {"id": r["id"], "sha": r["sha"], "date": r["date"], "tier": r["tier"], "status": r["status"],
                "author": r["author"], "message": r["message"]}

    def cfg(view: str) -> dict:
        r = con().execute("SELECT config, version FROM view_def WHERE name=?", (view,)).fetchone()
        if r is None:
            raise HTTPException(404, f"unknown view {view}")
        c = json.loads(r[0])
        c["_version"] = r[1]
        return c

    def score_rows(sid: int, view: str, scope: str, mode: str) -> list[sqlite3.Row]:
        return con().execute("SELECT * FROM unit_score WHERE snapshot=? AND view=? AND scope=? AND mode=?", (sid, view, scope, mode)).fetchall()

    @lru_cache(maxsize=16)
    def snapshot_files(sid: int) -> dict[str, dict]:
        # json_extract: never parse the full facts (fingerprints etc.) just to read one flag
        rows = con().execute(
            "SELECT sf.path, fv.lang, fv.kind AS role, fv.ncloc, json_extract(fv.facts, '$.gen_header') AS gen "
            "FROM snapshot_file sf JOIN file_version fv ON fv.hash=sf.hash WHERE sf.snapshot=?", (sid,)).fetchall()
        from .extract import kind_of

        out = {}
        for r in rows:
            role = r["role"]
            if role not in ("code", "manifest", "deploy", "contract"):
                continue
            kind = kind_of(r["path"], r["lang"], bool(r["gen"])) if role == "code" else role
            out[r["path"]] = {"lang": r["lang"], "role": role, "kind": kind, "ncloc": r["ncloc"]}
        return out

    @lru_cache(maxsize=8)
    def snapshot_edges(sid: int) -> tuple[Edge, ...]:
        return tuple(Edge(r[0], r[1], r[2], r[3], r[4], r[5] or "") for r in
                     con().execute("SELECT src, dst, type, weight, confidence, detail FROM file_edge WHERE snapshot=?", (sid,)))

    def view_scope_files(sid: int, view: str, scope: str, mode: str = "reprojected") -> dict[str, dict]:
        """Files of a scope path (repo/<unit>/<part>/...), walked down with the splits used for this commit."""
        files = snapshot_files(sid)
        parts = scope.split("/")
        for i in range(1, len(parts)):
            part = partition_for(view, "/".join(parts[:i]), sid, mode)
            if part is None:
                return {}
            a = part.assign(files)
            files = {p: f for p, f in files.items() if a.get(p) == parts[i]}
        return files

    def breadcrumb(view: str, scope: str, sid: int, mode: str) -> list[dict]:
        parts = scope.split("/")
        out = []
        for i in range(1, len(parts) + 1):
            here = "/".join(parts[:i])
            part = partition_for(view, here, sid, mode)
            if i == 1:
                nm = name
            else:
                parent = partition_for(view, "/".join(parts[: i - 1]), sid, mode)
                u = parent.unit(parts[i - 1]) if parent else None
                nm = u.name if u else parts[i - 1]
            out.append({"scope": here, "name": nm, "label": level_label(part, i == 1)})
        return out

    def level_label(part, top: bool) -> str:
        if part is not None and part.label:
            return part.label
        return "Services and libraries" if top else "Parts"

    def partition_for(view: str, scope: str, sid: int, mode: str):
        r = con().execute("SELECT partition FROM unit_score WHERE snapshot=? AND view=? AND scope=? AND mode=? LIMIT 1",
                          (sid, view, scope, mode)).fetchone()
        if r and r[0]:
            return load_partition(con(), r[0])
        return pipeline.active_partition(con(), view, scope)

    def problems(sid: int, view: str, scope: str, assignment: dict[str, str]) -> list[dict]:
        out = []
        for r in con().execute("SELECT * FROM finding WHERE snapshot=? AND view=? AND scope=? ORDER BY id", (sid, view, scope)):
            out.append({"id": r["id"], "category": r["category"], "kind": r["kind"], "severity": r["severity"],
                        "units": json.loads(r["units"] or "[]"), "files": json.loads(r["files"]), "detail": json.loads(r["detail"] or "{}"),
                        "analyser": r["analyser"], "level": "system"})
        for r in con().execute("SELECT * FROM finding WHERE snapshot=? AND view IS NULL AND kind='duplication_block'", (sid,)):
            files = json.loads(r["files"])
            us = sorted({assignment.get(p) for p in files if assignment.get(p)})
            if len(us) == 2 and len([p for p in files if p in assignment]) == 2:
                d = json.loads(r["detail"] or "{}")
                if d.get("test"):
                    continue
                out.append({"id": r["id"], "category": "C6", "kind": "duplication_across_units", "severity": r["severity"],
                            "units": us, "files": files, "detail": d, "analyser": r["analyser"], "level": "system"})
        order = {"cycle": 0, "forbidden_dependency": 1, "layer_violation": 2, "hub": 3, "unstable_foundation": 4,
                 "high_coupling": 5, "change_coupling": 6, "duplication_across_units": 7}
        out.sort(key=lambda x: (order.get(x["kind"], 9), -x["severity"], x["id"]))
        return out[:300]

    # ------------------------------------------------------------------ read endpoints
    @app.get("/api/meta")
    def meta():
        c = con()
        snaps = [snap_dict(r) for r in c.execute("SELECT * FROM snapshot ORDER BY date DESC, id DESC")]
        views = []
        for r in c.execute("SELECT name, config, version FROM view_def ORDER BY name"):
            v = json.loads(r[1])
            views.append({"name": r[0], "title": v.get("title", r[0]), "question": v.get("question", ""), "child": v.get("child"), "version": r[2]})
        jobs = dict(c.execute("SELECT status, COUNT(*) FROM job GROUP BY status").fetchall())
        return {"name": name, "repo": db.get_meta(c, "url") or str(repo_path()), "snapshots": snaps, "views": views, "jobs": jobs,
                "status": db.get_meta(c, "status") or "ready", "message": db.get_meta(c, "message") or "",
                "facts": {"file_versions": c.execute("SELECT COUNT(*) FROM file_version").fetchone()[0],
                          "commits": c.execute("SELECT COUNT(*) FROM git_commit").fetchone()[0]}}

    @app.get("/api/view")
    def view(view: str = "level", scope: str = "repo", snapshot: int | None = None, mode: str = "reprojected"):
        snap = snapshot_row(snapshot)
        sid = snap["id"]
        c = cfg(view)
        part = partition_for(view, scope, sid, mode)
        scored = con().execute("SELECT 1 FROM unit_score WHERE snapshot=? AND view=? AND scope=? AND mode=? LIMIT 1", (sid, view, scope, mode)).fetchone()
        if part is None or (scope.count("/") and scored is None):
            # an old split may still exist for a unit that is no longer split further: never show a stale level
            raise HTTPException(404, f"{scope} is not split further at this commit")
        files = view_scope_files(sid, view, scope, mode)
        a = part.assign(files)
        nonprod = {p for p, f in files.items() if f["role"] == "code" and f["kind"] in ("test", "generated")}
        g = build_unit_graph(a, list(snapshot_edges(sid)), c.get("edges", []), 0.0, nonprod)
        add_manual_edges(g, active_overrides(con(), view, scope), {u.uid for u in part.units})
        scores = {r["uid"]: r for r in score_rows(sid, view, scope, mode)}
        units = []
        extra = [type(part.units[0])("unassigned", "unassigned", [], "unassigned", "files no unit claims")] if part.units and "unassigned" in scores else []
        files_per_unit: dict[str, int] = defaultdict(int)
        for p, f in files.items():
            if f["role"] == "code":
                files_per_unit[a.get(p, "")] += 1
        for u in part.units + extra:
            s = scores.get(u.uid)
            cats = json.loads(s["categories"]) if s else {}
            units.append({
                "uid": u.uid, "name": u.name, "kind": u.kind, "purpose": u.purpose, "layer": u.layer, "globs": u.globs,
                "kloc": s["kloc"] if s else 0, "absolute": s["absolute"] if s else 0, "relative": s["relative"] if s else 0,
                "rank_abs": s["rank_abs"] if s else None, "rank_rel": s["rank_rel"] if s else None,
                "categories": cats.get("categories", {}), "kinds": cats.get("kinds", {}), "kloc_eff": cats.get("kloc_eff"),
                "test": json.loads(s["test"]) if s else {}, "generated": json.loads(s["generated"]) if s else {},
                "langs": json.loads(s["langs"]) if s else {}, "files": files_per_unit.get(u.uid, 0),
                "depth": cats.get("depth"),
            })
        edges = [{"from": e.src, "to": e.dst, "weight": e.weight, "types": e.types, "confidence": e.confidence,
                  "undirected": e.undirected, "samples": e.samples} for e in g.edges.values()]
        crumbs = breadcrumb(view, scope, sid, mode)
        depth = len(crumbs) - 1
        qs = c.get("questions", [])
        question = qs[depth] if depth < len(qs) else c.get("question_deeper", "Which part of {name} is the problem?").format(name=crumbs[-1]["name"])
        parent = None if depth == 0 else {"view": view, "scope": crumbs[-2]["scope"], "uid": scope.split("/")[-1], "name": crumbs[-1]["name"]}
        prev = con().execute("SELECT * FROM snapshot WHERE status='done' AND date<? ORDER BY date DESC LIMIT 1", (snap["date"],)).fetchone()
        return {
            "view": {"name": view, "title": crumbs[-1]["label"], "question": question, "child": c.get("child"),
                     "edges": c.get("edges", []), "analysers": c.get("analysers", []), "scoring": c.get("scoring", {}),
                     "version": c["_version"]},
            "scope": scope, "mode": mode, "parent": parent, "breadcrumb": crumbs, "depth": depth, "label": crumbs[-1]["label"],
            "snapshot": snap_dict(snap),
            "partition": {"id": part.id, "version": part.version, "source": part.source, "style": part.style,
                          "confidence": part.confidence, "validation": part.validation, "active": part.active,
                          **dict(con().execute("SELECT created, author, reason FROM partition WHERE id=?", (part.id,)).fetchone())},
            "units": units, "edges": edges, "problems": problems(sid, view, scope, a),
            "previous_snapshot": prev["id"] if prev else None,
        }

    @app.get("/api/series")
    def series(view: str = "level", scope: str = "repo", mode: str = "reprojected", start: int | None = None, end: int | None = None):
        c = con()
        q = "SELECT s.id, s.sha, s.date, s.tier, s.author, s.message FROM snapshot s WHERE s.status='done'"
        args: list = []
        if start:
            q += " AND s.date>=?"
            args.append(start)
        if end:
            q += " AND s.date<=?"
            args.append(end)
        snaps = [dict(r) for r in c.execute(q + " ORDER BY s.date, s.id", args)]
        ids = {s["id"] for s in snaps}
        pts: dict[str, list] = defaultdict(list)
        part_of: dict[int, int] = {}
        for r in c.execute("SELECT us.snapshot, us.uid, us.absolute, us.relative, us.rank_abs, us.rank_rel, us.kloc, us.partition FROM unit_score us "
                           "JOIN snapshot s ON s.id=us.snapshot WHERE us.view=? AND us.scope=? AND us.mode=? ORDER BY s.date, s.id",
                           (view, scope, mode)):
            if r[0] in ids:
                pts[r[1]].append([r[0], r[2], r[3], r[4], r[5], r[6]])
                part_of[r[0]] = r[7]
        names: dict[str, dict] = {}
        for pid in sorted(set(part_of.values())):
            for u in c.execute("SELECT uid, name, kind FROM unit WHERE partition=?", (pid,)):
                names[u[0]] = {"name": u[1], "kind": u[2]}
        units = [{"uid": uid, **names.get(uid, {"name": uid, "kind": "unassigned"}), "points": p} for uid, p in sorted(pts.items())]
        events = []
        date_of = {s["id"]: s["date"] for s in snaps}
        order = sorted(part_of.items(), key=lambda kv: (date_of[kv[0]], kv[0]))
        for (s1, p1), (s2, p2) in zip(order, order[1:]):
            if p1 != p2:
                rels = c.execute("SELECT old_uid, new_uid, overlap, relation FROM unit_lineage WHERE (old_partition=? AND new_partition=?) OR (old_partition=? AND new_partition=?)",
                                 (p1, p2, p2, p1)).fetchall()
                events.append({"snapshot": s2, "from_partition": p1, "to_partition": p2,
                               "relations": [dict(r) for r in rels if r["relation"] != "same"]})
        return {"snapshots": snaps, "units": units, "events": events, "mode": mode}

    @app.get("/api/unit")
    def unit(view: str = "level", scope: str = "repo", uid: str = Query(...), snapshot: int | None = None, mode: str = "reprojected"):
        snap = snapshot_row(snapshot)
        sid = snap["id"]
        part = partition_for(view, scope, sid, mode)
        files = view_scope_files(sid, view, scope, mode)
        a = part.assign(files) if part else {}
        mine = {p for p, u in a.items() if u == uid}
        churn = json.loads(db.get_meta(con(), f"churn:{sid}") or "{}")
        fl = []
        for r in con().execute("SELECT * FROM finding WHERE snapshot=? AND view IS NULL ORDER BY severity DESC, id", (sid,)):
            fs = json.loads(r["files"])
            if r["kind"] == "change_coupling_pair" or not any(p in mine for p in fs):
                continue
            fl.append({"id": r["id"], "category": r["category"], "kind": r["kind"], "severity": r["severity"], "files": fs,
                       "detail": json.loads(r["detail"] or "{}"), "analyser": r["analyser"], "level": "file"})
        gl = []
        child = f"{scope}/{uid}"
        rows = con().execute("SELECT * FROM finding WHERE snapshot=? AND view=? AND (scope=? OR scope=? OR scope LIKE ?)",
                             (sid, view, scope, child, child + "/%")).fetchall()
        for r in rows:
            us = json.loads(r["units"] or "[]")
            if r["scope"] == scope and uid not in us:
                continue
            gl.append({"id": r["id"], "category": r["category"], "kind": r["kind"], "severity": r["severity"], "units": us,
                       "files": json.loads(r["files"]), "detail": json.loads(r["detail"] or "{}"), "analyser": r["analyser"],
                       "level": "system" if r["scope"] == scope else f"inside {r['scope'][len(scope) + 1:]}"})
        flist = sorted(({"path": p, **files[p], "churn": churn.get(p, 0)} for p in mine), key=lambda x: (-x["ncloc"], x["path"]))
        u = part.unit(uid) if part else None
        return {"uid": uid, "name": u.name if u else uid, "kind": u.kind if u else "", "globs": u.globs if u else [],
                "purpose": u.purpose if u else "", "snapshot": snap_dict(snap), "findings": gl + fl[:500], "files": flist[:400],
                "file_count": len(flist)}

    @app.get("/api/partition")
    def partition(view: str = "level", scope: str = "repo"):
        c = con()
        versions = [dict(r) for r in c.execute(
            "SELECT id, version, source, style, confidence, active, created, author, reason, snapshot, input_hash, validation FROM partition WHERE view=? AND scope=? ORDER BY version DESC LIMIT 30",
            (view, scope))]
        for v in versions:
            v["validation"] = json.loads(v["validation"] or "{}")
            v["units"] = [dict(u) | {"globs": json.loads(u["globs"])} for u in c.execute("SELECT uid, name, kind, layer, purpose, globs FROM unit WHERE partition=? ORDER BY uid", (v["id"],))]
            v["lineage"] = [dict(r) for r in c.execute("SELECT old_partition, old_uid, new_uid, overlap, relation FROM unit_lineage WHERE new_partition=? OR old_partition=?", (v["id"], v["id"]))]
        overrides = [dict(r) | {"payload": json.loads(r["payload"])} for r in c.execute("SELECT * FROM override WHERE view=? AND scope=? ORDER BY id DESC", (view, scope))]
        return {"versions": versions, "overrides": overrides}

    @app.get("/api/config/{view}")
    def get_config(view: str):
        c = cfg(view)
        hist = [dict(r) for r in con().execute("SELECT version, created, author, reason FROM view_def_history WHERE name=? ORDER BY version DESC", (view,))]
        return {"config": {k: v for k, v in c.items() if not k.startswith("_")}, "version": c["_version"], "history": hist}

    @app.get("/api/audit")
    def audit_log(limit: int = 100):
        return [dict(r) | {"payload": json.loads(r["payload"] or "null")} for r in con().execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))]

    @app.get("/api/jobs")
    def jobs(limit: int = 30):
        return [dict(r) for r in con().execute("SELECT id, kind, payload, status, priority, created, started, finished, error FROM job ORDER BY id DESC LIMIT ?", (limit,))]

    def cochange_end(snapshot: int | None) -> int:
        if snapshot is not None:
            return snapshot_row(snapshot)["date"]
        c = con()
        r = c.execute("SELECT MAX(date) FROM snapshot WHERE status='done'").fetchone()
        return r[0] or c.execute("SELECT MAX(date) FROM git_commit").fetchone()[0] or 0

    @lru_cache(maxsize=12)
    def cochange_data(period: str, end: int, max_files: int, skip_refactors: bool) -> dict:
        """Co-change counts for one period (cached: the slider-driven Louvain calls reuse them)."""
        days = {"week": 7, "month": 30, "year": 365, "all": None}[period]
        start = 0 if days is None else end - days * 86400  # all: every commit in the clone
        from .extract import GENERATED_PATH, TEST_PATH, VENDORED, classify_path
        from .history import BOT

        by_commit: dict[str, set[int]] = defaultdict(set)
        info: dict[str, tuple[str, str]] = {}
        latest_path: dict[int, tuple[int, str]] = {}
        for sha, date, path, fid, author, message in con().execute(
                "SELECT ch.sha, ch.date, ch.path, ch.fid, cm.author, cm.message FROM git_change ch JOIN git_commit cm ON cm.sha=ch.sha "
                "WHERE ch.date>? AND ch.date<=? ORDER BY ch.date", (start, end)):
            info[sha] = (author or "", message or "")
            # tests, test support, generated code and tool configuration would dominate and say nothing about structure
            if TEST_PATH.search(path) or TEST_SUPPORT.search(path) or GENERATED_PATH.search(path) or TOOL_CONFIG.search(path):
                continue
            cls = classify_path(path)
            # any common source language counts here, not just the five the structure analysis parses
            if not (cls is not None and cls[1] == "code") and not (SOURCE_EXT.search(path) and not VENDORED.search(path)):
                continue
            by_commit[sha].add(fid)
            if fid not in latest_path or date >= latest_path[fid][0]:
                latest_path[fid] = (date, path)
        pairs: dict[tuple[int, int], int] = defaultdict(int)
        commits_per_file: dict[int, int] = defaultdict(int)
        kept: list[list[int]] = []
        skipped = {"bots": 0, "large": 0, "refactor": 0}
        dropped = []
        for sha, fids in by_commit.items():
            author, message = info[sha]
            reason = ("bots" if BOT.search(author) else "large" if len(fids) > max_files
                      else "refactor" if skip_refactors and REFACTOR.search(message) else None)
            if reason:
                skipped[reason] += 1
                dropped.append({"sha": sha, "files": len(fids), "reason": reason, "message": message[:140]})
                continue
            fl = sorted(fids)
            kept.append(fl)
            for f in fl:
                commits_per_file[f] += 1
            for a in range(len(fl)):
                for b in range(a + 1, len(fl)):
                    pairs[(fl[a], fl[b])] += 1
        index = {fid: k for k, fid in enumerate(sorted(commits_per_file, key=lambda f: latest_path[f][1]))}
        files = [{"path": latest_path[f][1], "commits": commits_per_file[f]} for f in sorted(index, key=index.get)]
        dropped.sort(key=lambda x: (-x["files"], x["sha"]))
        return {
            "period": period, "start": start, "end": end, "commits": len(kept),
            "skipped": skipped, "skipped_large": sum(skipped.values()), "largest_skipped": dropped[:12],
            "files": files,
            "pairs": [[index[a], index[b], w] for (a, b), w in pairs.items()],
            # the files of every counted commit, so the browser can count distinct commits per (grouped) node
            "commit_files": [[index[f] for f in fl] for fl in kept],
            "max_files": max_files, "skip_refactors": skip_refactors,
        }

    def check_cochange_args(period: str, max_files: int):
        if period not in ("week", "month", "year", "all"):
            raise HTTPException(400, "period must be week, month, year or all")
        if not 1 <= max_files <= 200:  # above that, single commits create hundreds of thousands of pairs
            raise HTTPException(400, "max_files must be between 1 and 200")

    @app.get("/api/cochange")
    def cochange(period: str = "month", snapshot: int | None = None, max_files: int = 50, skip_refactors: bool = False):
        """Co-change graph between files: for every commit in the period, +1 between every pair of files it touches.

        The period ends at the selected commit (or the newest analysed one). Left out: bot commits, commits touching
        more than `max_files` code files and, with `skip_refactors`, commits whose message reads like a refactoring;
        test code, generated code and tool configuration. Normalising (Jaccard) and grouping happen in the browser;
        Louvain communities come from /api/cochange/louvain.
        """
        check_cochange_args(period, max_files)
        return cochange_data(period, cochange_end(snapshot), max_files, skip_refactors)

    @app.get("/api/cochange/louvain")
    def cochange_louvain(period: str = "month", snapshot: int | None = None, max_files: int = 50, skip_refactors: bool = False,
                         resolution: float = 1.0, min_shared: int = 2):
        """Louvain communities on the Jaccard-weighted co-change graph (pairs with >= min_shared shared commits).
        Returns one community id per file (in the order of /api/cochange's files); -1 = no community (alone)."""
        check_cochange_args(period, max_files)
        if not 0.05 <= resolution <= 20:
            raise HTTPException(400, "resolution must be between 0.05 and 20")
        return louvain(period, cochange_end(snapshot), max_files, skip_refactors, round(resolution, 3), min_shared)

    @lru_cache(maxsize=32)
    def louvain(period: str, end: int, max_files: int, skip_refactors: bool, resolution: float, min_shared: int) -> dict:
        import networkx as nx

        d = cochange_data(period, end, max_files, skip_refactors)
        c = [f["commits"] for f in d["files"]]
        g = nx.Graph()
        for a, b, w in d["pairs"]:
            if w >= min_shared:
                g.add_edge(a, b, weight=w / (c[a] + c[b] - w))  # Jaccard
        comm = [-1] * len(c)
        if g.number_of_edges():
            parts = sorted((sorted(x) for x in nx.community.louvain_communities(g, weight="weight", resolution=resolution, seed=1)),
                           key=lambda x: (-len(x), x[0]))
            for k, members in enumerate(parts):
                if len(members) > 1:
                    for f in members:
                        comm[f] = k
        return {"resolution": resolution, "community": comm}

    @app.get("/api/source", response_class=PlainTextResponse)
    def source(path: str, snapshot: int | None = None):
        snap = snapshot_row(snapshot)
        r = con().execute("SELECT hash FROM snapshot_file WHERE snapshot=? AND path=?", (snap["id"], path)).fetchone()
        if r is None:
            raise HTTPException(404, "file not in snapshot")
        data = git_bytes(repo_path(), "cat-file", "blob", r[0])
        return data[:1_000_000].decode("utf-8", errors="replace")

    @lru_cache(maxsize=12)
    def _cached_teams_xray(sid: int, view: str, scope: str, mode: str, window_days: int, use_llm: bool) -> dict:
        snap = snapshot_row(sid)
        c = cfg(view)
        part = partition_for(view, scope, sid, mode)
        if part is None:
            raise HTTPException(404, f"no split for {scope} at this commit")
        files = view_scope_files(sid, view, scope, mode)
        a = part.assign(files)
        nonprod = {p for p, f in files.items() if f["role"] == "code" and f["kind"] in ("test", "generated")}
        g = build_unit_graph(a, list(snapshot_edges(sid)), c.get("edges", []), 0.0, nonprod)
        add_manual_edges(g, active_overrides(con(), view, scope), {u.uid for u in part.units})
        scores = {r["uid"]: r for r in score_rows(sid, view, scope, mode)}
        modules = [
            {
                "uid": u.uid,
                "name": u.name,
                "globs": u.globs,
                "kloc": float(scores[u.uid]["kloc"]) if u.uid in scores and scores[u.uid]["kloc"] is not None else 0.0,
            }
            for u in part.units
        ]
        static_edges = [{"from": e.src, "to": e.dst, "weight": e.weight} for e in g.edges.values()]

        rp = repo_path()
        raw_commits = []
        ref_ts = int(snap["date"])
        if rp.exists() and (rp / ".git").exists():
            raw_commits, ref_ts = extract_git_commits(rp, rev=snap["sha"], window_days=window_days, ref_timestamp=ref_ts)
        if not raw_commits:
            raw_commits = extract_db_commits(con(), ref_timestamp=ref_ts, window_days=window_days)

        result = compute_teams_xray(
            modules=modules,
            file_to_module=a,
            static_edges=static_edges,
            raw_commits=raw_commits,
            ref_timestamp=ref_ts,
            repo=rp if rp.exists() else None,
            window_days=window_days,
            llm=llm if use_llm else None,
        )
        result["snapshot"] = snap_dict(snap)
        result["scope"] = scope
        return result

    @app.get("/api/teams-xray")
    def teams_xray(
        view: str = "level",
        scope: str = "repo",
        snapshot: int | None = None,
        mode: str = "reprojected",
        window_days: int = Query(DEFAULT_WINDOW_DAYS, ge=30, le=1095),
        use_llm: bool = True,
    ):
        snap = snapshot_row(snapshot)
        return _cached_teams_xray(snap["id"], view, scope, mode, window_days, use_llm)

    # ------------------------------------------------------------------ write endpoints (versioned, revertible)
    def queue_rescore(reason: str) -> int:
        c = con()
        existing = c.execute("SELECT id FROM job WHERE kind='rescore' AND status='queued'").fetchone()
        if existing:
            c.execute("UPDATE job SET priority=? WHERE id=?", (pipeline.P_USER_RESCORE, existing[0]))
            c.commit()
            return existing[0]
        return pipeline.enqueue(c, "rescore", {"reason": reason}, priority=pipeline.P_USER_RESCORE)

    @app.post("/api/override")
    def add_override(o: OverrideIn):
        if o.kind not in OVERRIDE_KINDS:
            raise HTTPException(400, f"kind must be one of {sorted(OVERRIDE_KINDS)}")
        if not o.author.strip() or not o.reason.strip():
            raise HTTPException(400, "author and reason are required")
        if o.kind == "move":
            if "glob" not in o.payload or "to" not in o.payload:
                raise HTTPException(400, "move needs payload.glob and payload.to")
            glob_re(o.payload["glob"])
        if o.kind in ("stop", "deeper") and not o.payload.get("uid"):
            raise HTTPException(400, f"{o.kind} needs payload.uid")
        if o.kind == "add_unit" and not o.payload.get("uid"):
            o.payload["uid"] = slug(o.payload.get("name", "unit"))
        c = con()
        oid = c.execute("INSERT INTO override (view, scope, kind, payload, author, reason, created) VALUES (?,?,?,?,?,?,?)",
                        (o.view, o.scope, o.kind, db.dumps(o.payload), o.author, o.reason, db.now())).lastrowid
        db.audit(c, "override.add", {"id": oid, "view": o.view, "scope": o.scope, "kind": o.kind, "payload": o.payload}, o.author, o.reason)
        c.commit()
        return {"id": oid, "job": queue_rescore(f"override {oid}")}

    @app.post("/api/override/{oid}/revert")
    def revert_override(oid: int, r: RevertIn):
        c = con()
        if c.execute("SELECT 1 FROM override WHERE id=?", (oid,)).fetchone() is None:
            raise HTTPException(404, "no such override")
        c.execute("UPDATE override SET reverted=? WHERE id=?", (db.now(), oid))
        db.audit(c, "override.revert", {"id": oid}, r.author, r.reason)
        c.commit()
        return {"id": oid, "job": queue_rescore(f"revert {oid}")}

    @app.put("/api/config/{view}")
    def put_config(view: str, body: ConfigIn):
        if not body.author.strip() or not body.reason.strip():
            raise HTTPException(400, "author and reason are required")
        old = cfg(view)
        new = {**{k: v for k, v in old.items() if not k.startswith("_")}, **body.config}
        new["view"] = view
        w = new.get("scoring", {}).get("weights", {})
        if any(not isinstance(v, (int, float)) or v < 0 for v in w.values()):
            raise HTTPException(400, "weights must be non-negative numbers")
        c = con()
        version = old["_version"] + 1
        c.execute("UPDATE view_def SET config=?, version=?, updated=?, author=?, reason=? WHERE name=?",
                  (db.dumps(new), version, db.now(), body.author, body.reason, view))
        c.execute("INSERT INTO view_def_history VALUES (?,?,?,?,?,?)", (view, version, db.dumps(new), db.now(), body.author, body.reason))
        db.audit(c, "config.update", {"view": view, "version": version, "changes": body.config}, body.author, body.reason)
        c.commit()
        return {"version": version, "job": queue_rescore(f"config {view} v{version}")}

    @app.post("/api/config/{view}/revert/{version}")
    def revert_config(view: str, version: int, r: RevertIn):
        row = con().execute("SELECT config FROM view_def_history WHERE name=? AND version=?", (view, version)).fetchone()
        if row is None:
            raise HTTPException(404, "no such version")
        return put_config(view, ConfigIn(config=json.loads(row[0]), author=r.author, reason=f"revert to v{version}: {r.reason}"))

    @app.post("/api/calibrate")
    def calibrate(body: CalibrateIn):
        """Phase 4: compare the ranking with an engineer's own ranking and suggest category weights."""
        snap = snapshot_row(body.snapshot)
        rows = score_rows(snap["id"], body.view, body.scope, "reprojected")
        weights = cfg(body.view).get("scoring", {}).get("weights", {})
        k = float(cfg(body.view).get("scoring", {}).get("k", 2))
        units = {r["uid"]: {"kinds": json.loads(r["categories"]).get("kinds", {}), "kloc_eff": json.loads(r["categories"]).get("kloc_eff") or r["kloc"]}
                 for r in rows if r["uid"] != "unassigned"}
        res = run_calibration(units, body.ranking, weights, k, body.metric)
        db.audit(con(), "calibration", {"view": body.view, "scope": body.scope, "ranking": body.ranking, "result": res}, "dashboard", "calibration run")
        con().commit()
        return res

    @app.post("/api/resplit")
    def resplit(r: ResplitIn):
        """Ask the LLM for a fresh split of one view scope (a new, revertible split version), then rescore."""
        if not r.author.strip() or not r.reason.strip():
            raise HTTPException(400, "author and reason are required")
        c = con()
        db.audit(c, "partition.resplit", {"view": r.view, "scope": r.scope}, r.author, r.reason)
        jid = pipeline.enqueue(c, "refine", {"view": r.view, "scope": r.scope}, priority=pipeline.P_USER_RESCORE + 1)
        return {"job": jid}

    @app.post("/api/hooks/merge")
    def merge_hook(m: MergeIn):
        ctx = pipeline.Ctx(name, repo_path(), con())
        sid = pipeline.add_merge(ctx, m.sha)
        con().commit()
        return {"snapshot": sid}

    return app


# ---------------------------------------------------------------------------------------------- registry + worker

class Registry:
    def __init__(self, llm):
        self.apps: dict[str, FastAPI] = {}
        self.lock = threading.Lock()
        self.llm = llm
        self.ctxs: dict[str, pipeline.Ctx] = {}
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        resume = []
        for f in sorted(DATA_DIR.glob("*.sqlite")):
            pipeline.requeue_interrupted(f.stem)
            c = db.connect(f)
            pipeline.seed_views(c)  # also migrates older databases (fixed CTO/Service views -> recursive levels)
            c.close()
            self.apps[f.stem] = create_repo_app(f.stem, llm=self.llm)
            if self.meta(f.stem, "status") == "cloning":  # interrupted by a restart: pick up where it stopped
                resume.append(f.stem)
        for name in resume:
            url = self.meta(name, "url") or ""
            threading.Thread(target=self._clone, args=(name, url, WORK_DIR / name), daemon=True).start()

    def names(self) -> list[str]:
        with self.lock:
            return sorted(self.apps)

    def app(self, name: str) -> FastAPI | None:
        with self.lock:
            return self.apps.get(name)

    def meta(self, name: str, key: str, value: str | None = None) -> str | None:
        c = db.connect(pipeline.db_path(name))
        try:
            if value is not None:
                db.set_meta(c, key, value)
                c.commit()
                return value
            return db.get_meta(c, key)
        finally:
            c.close()

    def summary(self, name: str) -> dict:
        c = db.connect(pipeline.db_path(name))
        try:
            snaps = dict(c.execute("SELECT status, COUNT(*) FROM snapshot GROUP BY status").fetchall())
            jobs = dict(c.execute("SELECT status, COUNT(*) FROM job GROUP BY status").fetchall())
            last = c.execute("SELECT sha, date FROM snapshot WHERE status='done' ORDER BY date DESC LIMIT 1").fetchone()
            running = c.execute("SELECT kind, payload FROM job WHERE status='running' LIMIT 1").fetchone()
            status = db.get_meta(c, "status") or "ready"
            if status not in ("cloning", "error", "stopped"):
                status = "analysing" if (jobs.get("queued") or jobs.get("running")) else "ready"
                if status == "analysing" and pipeline.structure_paused() and not jobs.get("running"):
                    status = "paused"
            return {"name": name, "url": db.get_meta(c, "url"), "status": status, "message": db.get_meta(c, "message") or "",
                    "snapshots_done": snaps.get("done", 0), "snapshots_total": sum(snaps.values()),
                    "jobs_queued": jobs.get("queued", 0), "running": dict(running) if running else None,
                    "latest": {"sha": last[0], "date": last[1]} if last else None}
        finally:
            c.close()

    # ------------------------------------------------------------------ adding repositories
    def add(self, url: str) -> dict:
        url = url.strip()
        m = GITHUB_RE.match(url) or SHORT_RE.match(url)
        if not m:
            raise HTTPException(400, "expected a GitHub link like https://github.com/owner/repo")
        owner, repo = m.group(1), m.group(2)
        clean = f"https://github.com/{owner}/{repo}"
        for existing in self.names():
            if (self.meta(existing, "url") or "").lower() == clean.lower():
                return self.summary(existing)
        name = repo.lower()
        if name in self.names() or not NAME_RE.match(name):
            name = slug(f"{owner}-{repo}")
        dest = WORK_DIR / name
        pipeline.init_repo(name, dest).con.close()
        self.meta(name, "url", clean)
        self.meta(name, "status", "cloning")
        self.meta(name, "message", f"cloning {clean} ({'full history' if not HISTORY_YEARS else f'history of the last {HISTORY_YEARS:g} years'})")
        with self.lock:
            self.apps[name] = create_repo_app(name, llm=self.llm)
        threading.Thread(target=self._clone, args=(name, clean, dest), daemon=True).start()
        return self.summary(name)

    def _clone(self, name: str, url: str, dest: Path) -> None:
        try:
            if (dest / ".git").exists() and subprocess.run(["git", "-C", str(dest), "rev-parse", "--verify", "HEAD"],
                                                           capture_output=True).returncode != 0:
                raise RuntimeError(f"the clone in {dest} is incomplete; remove that folder and add the repository again")
            if not (dest / ".git").exists():
                WORK_DIR.mkdir(parents=True, exist_ok=True)
                args = ["git", "clone", "--quiet"]
                if HISTORY_YEARS:
                    args.append("--shallow-since=" + time.strftime("%Y-%m-%d", time.gmtime(time.time() - HISTORY_YEARS * 365 * 86400)))
                res = subprocess.run([*args, url, str(dest)], capture_output=True, text=True, timeout=4 * 3600)
                if res.returncode != 0:
                    raise RuntimeError(res.stderr.strip()[-400:] or "git clone failed")
            self.meta(name, "message", "mining git history and planning snapshots")
            ctx = pipeline.open_ctx(name, log=lambda m: print(f"[{name}] {m}", flush=True))
            n = pipeline.schedule(ctx)
            ctx.con.close()
            self.meta(name, "status", "queued")
            self.meta(name, "message", f"{n} snapshots queued: current state first, then about one per month, then the rest")
        except Exception as e:
            traceback.print_exc()
            self.meta(name, "status", "error")
            self.meta(name, "message", f"{type(e).__name__}: {e}"[:400])

    def stop_analysis(self, name: str) -> dict:
        if self.app(name) is None:
            raise HTTPException(404, f"unknown repository {name}")
        c = db.connect(pipeline.db_path(name))
        try:
            c.execute("UPDATE job SET status='cancelled' WHERE status='queued'")
            db.set_meta(c, "status", "stopped")
            db.set_meta(c, "message", "analysis stopped by user")
            db.audit(c, "analysis.stop", {"repo": name}, "dashboard", "stopped from UI")
            c.commit()
        finally:
            c.close()
        return self.summary(name)

    def resume_analysis(self, name: str) -> dict:
        if self.app(name) is None:
            raise HTTPException(404, f"unknown repository {name}")
        c = db.connect(pipeline.db_path(name))
        try:
            c.execute("UPDATE job SET status='queued' WHERE status='cancelled'")
            db.set_meta(c, "status", "queued")
            db.set_meta(c, "message", "analysis resumed by user")
            db.audit(c, "analysis.resume", {"repo": name}, "dashboard", "resumed from UI")
            c.commit()
        finally:
            c.close()
        return self.summary(name)

    # ------------------------------------------------------------------ worker
    def work_forever(self, stop: threading.Event) -> None:
        while not stop.is_set():
            did = 0
            for name in self.names():
                if self.meta(name, "status") in ("cloning", "error", "stopped"):
                    continue
                try:
                    ctx = self.ctxs.get(name)
                    if ctx is None:
                        ctx = self.ctxs[name] = pipeline.open_ctx(name, workers=max(1, (os.cpu_count() or 2) - 1), llm=self.llm,
                                                                  log=lambda m, n=name: print(f"[{n}] {m}", flush=True))
                    did += pipeline.work(ctx, max_jobs=1)
                except Exception as e:  # keep the worker alive
                    traceback.print_exc()
                    print(f"[worker] {name}: {e}", flush=True)
            if not did:
                stop.wait(2)


# ---------------------------------------------------------------------------------------------- server

def create_app(background_worker: bool = True):
    from .llm import Llm

    llm = Llm(budget_usd=float(os.environ.get("RADAR_LLM_BUDGET", "30")))
    reg = Registry(llm)
    main = FastAPI(title="Code Quality Radar")
    stop = threading.Event()

    @main.get("/api/repos")
    def repos():
        return {"repos": [reg.summary(n) for n in reg.names()], "llm": llm.stats(), "structure_paused": pipeline.structure_paused()}

    @main.post("/api/repos")
    def add_repo(r: RepoIn):
        return reg.add(r.url)

    @main.post("/api/structure")
    def structure(s: StructureIn):
        """Pause or resume the code structure analysis for all repositories (git mining keeps running)."""
        pipeline.set_structure_paused(s.paused)
        return {"paused": pipeline.structure_paused()}

    @main.post("/api/repos/{name}/stop")
    def stop_repo(name: str):
        return reg.stop_analysis(name)

    @main.post("/api/repos/{name}/resume")
    def resume_repo(name: str):
        return reg.resume_analysis(name)

    @main.post("/api/llm/model")
    def set_llm_model(body: ModelIn):
        try:
            llm.set_model(body.model)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return llm.stats()

    @main.on_event("startup")
    def _start():
        if background_worker:
            threading.Thread(target=reg.work_forever, args=(stop,), daemon=True).start()

    @main.on_event("shutdown")
    def _stop():
        stop.set()

    if WEB_DIST.exists():
        @main.get("/")
        def index():
            return FileResponse(WEB_DIST / "index.html")

        main.mount("/", StaticFiles(directory=WEB_DIST), name="web")

    prefix = re.compile(r"^/api/r/([a-z0-9][a-z0-9._-]*)(/.*)$")

    async def root(scope, receive, send):
        if scope["type"] == "http":
            m = prefix.match(scope["path"])
            if m:
                sub = reg.app(m.group(1))
                if sub is None:
                    return await JSONResponse({"detail": f"unknown repository {m.group(1)}"}, 404)(scope, receive, send)
                path = "/api" + m.group(2)
                return await sub(dict(scope, path=path, raw_path=path.encode(), root_path=""), receive, send)
        await main(scope, receive, send)

    root.registry = reg  # type: ignore[attr-defined]
    return root
