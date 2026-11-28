"""Pipeline (plan, "Architecture"): seven stages run as queued jobs.

  1 snapshot scheduler   sampled commits on main + every merge (CI webhook)            history.plan_snapshots
  2 extractors           per-file facts for blobs not seen before (parallel workers)   extract.extract
  3 file facts store     file_version / file_metric / snapshot_file, keyed by blob id   db
  ---- everything above is shared by all views; everything below runs once per View config ----
  4 partitioner          units per view scope, versioned, with lineage                 partition.ensure_partition
  5 graph/problem engine unit graph, cycles, coupling, layer rules                     graph
  6 scoring engine       absolute + relative score per unit and snapshot               scoring
  7 API + dashboard      api.py + web/

The content-hash cache is git's own blob id: a file whose blob is already in file_version is never re-analysed.
A new view, split or weights re-runs only stages 4-6 (`rescore`), which is what keeps history cheap.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .config import DATA_DIR, REPOS_DIR, WORK_DIR

from . import db
from .extract import EXTRACTOR_VERSION, classify_path, extract_batch
from .findings import Finding, file_findings
from .graph import add_manual_edges, build_unit_graph, graph_findings
from .history import GitFacts, git, git_bytes, mine, plan_snapshots
from .partition import Partition, active_overrides, active_partition, common_root, ensure_partition, load_partition, scope_files, structural_hash
from .resolve import Resolver, SnapFile, load_manual_edges, make_snapfile
from .scoring import score_units

VIEWS_DIR = Path(__file__).parent / "views"


# Pausing the code structure analysis (snapshots, splits, LLM, rescores) leaves only git mining running, which is all
# the change coupling view needs. Queued jobs stay queued and continue on resume.
PAUSE_FILE = DATA_DIR / "structure.paused"


def structure_paused() -> bool:
    return PAUSE_FILE.exists()


def set_structure_paused(paused: bool) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if paused:
        PAUSE_FILE.write_text("paused\n")
    elif PAUSE_FILE.exists():
        PAUSE_FILE.unlink()


def db_path(name: str) -> Path:
    return DATA_DIR / f"{name}.sqlite"


@dataclass
class Ctx:
    name: str
    repo: Path
    con: sqlite3.Connection
    workers: int = max(1, (os.cpu_count() or 2) - 1)
    llm: object | None = None
    git: GitFacts | None = None
    cache: dict = field(default_factory=dict)  # blob -> (lang, ncloc, facts, metrics)
    log: callable = print


def open_ctx(name: str, workers: int | None = None, llm=None, log=print) -> Ctx:
    con = db.connect(db_path(name))
    repo = db.get_meta(con, "path")
    if not repo:
        raise SystemExit(f"unknown repo '{name}': run `radar init {name} <path>` first")
    seed_views(con)
    ctx = Ctx(name, Path(repo), con, llm=llm, log=log)
    if workers:
        ctx.workers = workers
    return ctx


def requeue_interrupted(name: str) -> None:
    """At server start: a job interrupted by a restart is simply run again."""
    con = db.connect(db_path(name))
    con.execute("UPDATE job SET status='queued', error=NULL WHERE status IN ('running', 'error')")  # a restart is a retry
    con.execute("UPDATE snapshot SET status='queued' WHERE status IN ('running', 'error')")
    con.commit()
    con.close()


def init_repo(name: str, path: Path) -> Ctx:
    con = db.connect(db_path(name))
    db.set_meta(con, "path", str(path.resolve()))
    db.set_meta(con, "name", name)
    seed_views(con)
    con.commit()
    return Ctx(name, path.resolve(), con)


# ---------------------------------------------------------------------------------------------- view configs

def seed_views(con: sqlite3.Connection) -> None:
    for f in sorted(VIEWS_DIR.glob("*.yaml")):
        cfg = yaml.safe_load(f.read_text())
        if not con.execute("SELECT 1 FROM view_def WHERE name=?", (cfg["view"],)).fetchone():
            con.execute("INSERT INTO view_def (name, config, version, updated, author, reason) VALUES (?,?,1,?,?,?)",
                        (cfg["view"], db.dumps(cfg), db.now(), "default", "initial config"))
            con.execute("INSERT INTO view_def_history VALUES (?,?,?,?,?,?)", (cfg["view"], 1, db.dumps(cfg), db.now(), "default", "initial config"))
    migrate_to_levels(con)
    con.execute("DELETE FROM unit_score WHERE mode != 'reprojected'")  # lineage mode was removed: history is re-projected
    con.commit()


def migrate_to_levels(con: sqlite3.Connection) -> None:
    """Fixed CTO/Service views -> one recursive level view. Splits (and their LLM work), lineage and human edits are
    kept: 'cto'/'repo' becomes 'level'/'repo', 'service'/<uid> becomes 'level'/'repo/<uid>'. Scores are recomputed."""
    if not con.execute("SELECT 1 FROM view_def WHERE name IN ('cto', 'service')").fetchone():
        return
    for table in ("partition", "override"):
        con.execute(f"UPDATE {table} SET view='level' WHERE view='cto'")
        con.execute(f"UPDATE {table} SET view='level', scope='repo/' || scope WHERE view='service'")
    con.execute("DELETE FROM unit_score")
    con.execute("DELETE FROM finding WHERE view IS NOT NULL")
    con.execute("DELETE FROM view_def WHERE name IN ('cto', 'service')")
    con.execute("DELETE FROM repo WHERE key LIKE 'refine:%'")
    if not con.execute("SELECT 1 FROM job WHERE kind='rescore' AND status='queued'").fetchone():
        con.execute("INSERT INTO job (kind, payload, priority, created) VALUES ('rescore', ?, ?, ?)",
                    (db.dumps({"reason": "migrated to recursive levels"}), P_EARLY_RESCORE, db.now()))
    db.audit(con, "migrate", {"to": "level"}, "pipeline", "fixed CTO/Service views replaced by recursive levels")


def view_cfg(con: sqlite3.Connection, name: str) -> dict:
    return json.loads(con.execute("SELECT config FROM view_def WHERE name=?", (name,)).fetchone()[0])


def bounds(cfg: dict, top: bool = True) -> tuple[int, int]:
    c = cfg.get("partitioner", {}).get("top_units" if top else "child_units", {})
    return (int(c.get("min", 2)), int(c.get("max", 150))) if top else (int(c.get("min", 3)), int(c.get("max", 12)))


# Job priorities: the current state first, then LLM refinement of the biggest services, then a coarse pass over the
# whole history (about one snapshot per month, newest first) so every chart has its full range early, then the fine fill.
P_MERGE = 2**62
P_USER_RESCORE = 2**61
P_HEAD = 3 * 10**10
P_REFINE = 25 * 10**9
P_EARLY_RESCORE = 24 * 10**9
P_COARSE = 2 * 10**10


def enqueue(con: sqlite3.Connection, kind: str, payload: dict, priority: int = 0) -> int:
    cur = con.execute("INSERT INTO job (kind, payload, priority, created) VALUES (?,?,?,?)",
                      (kind, db.dumps(payload), priority, db.now()))
    con.commit()
    return cur.lastrowid


def schedule(ctx: Ctx, rev: str = "HEAD", max_snapshots: int | None = None, since: str | None = None, cadence: dict | None = None) -> int:
    """Mine git, plan sampled snapshots (newest first) and queue the ones not analysed yet."""
    n = mine(ctx.con, ctx.repo, rev)
    ctx.log(f"[schedule] mined {n} commits")
    planned = plan_snapshots(ctx.repo, rev, cadence, since)
    if max_snapshots:
        planned = planned[:max_snapshots]
    queued = 0
    last_coarse = None
    for i, p in enumerate(planned):
        if i == 0:
            prio = P_HEAD
        elif last_coarse is None or last_coarse - p.date >= 30 * 86400:
            prio = P_COARSE + p.date
            last_coarse = p.date
        else:
            prio = p.date
        row = ctx.con.execute("SELECT id, status FROM snapshot WHERE sha=?", (p.sha,)).fetchone()
        if row and row["status"] == "done":
            continue
        if not row:
            sid = ctx.con.execute("INSERT INTO snapshot (sha, date, tier, status, author, message) VALUES (?,?,?,?,?,?)",
                                  (p.sha, p.date, p.tier, "queued", p.author, p.message)).lastrowid
        else:
            sid = row["id"]
        if not ctx.con.execute("SELECT 1 FROM job WHERE kind='snapshot' AND status='queued' AND payload=?", (db.dumps({"snapshot": sid}),)).fetchone():
            enqueue(ctx.con, "snapshot", {"snapshot": sid}, priority=prio)
            queued += 1
    ctx.con.commit()
    ctx.log(f"[schedule] {len(planned)} sampled snapshots, {queued} queued (newest first)")
    return queued


def add_merge(ctx: Ctx, sha: str) -> int:
    """CI webhook: a merge to main. Analysed before any backfill work, then becomes the current state."""
    try:
        git(ctx.repo, "fetch", "--quiet", "origin")
    except Exception:
        pass
    sha = git(ctx.repo, "rev-parse", "--verify", f"{sha}^{{commit}}").strip()
    row = ctx.con.execute("SELECT id FROM snapshot WHERE sha=?", (sha,)).fetchone()
    if row:
        return row[0]
    ct, author, msg = git(ctx.repo, "show", "-s", "--format=%ct%x1f%an%x1f%s", sha).strip().split("\x1f", 2)
    sid = ctx.con.execute("INSERT INTO snapshot (sha, date, tier, status, author, message) VALUES (?,?,?,?,?,?)",
                          (sha, int(ct), "merge", "queued", author, msg[:200])).lastrowid
    enqueue(ctx.con, "mine", {"rev": sha}, priority=P_MERGE)
    enqueue(ctx.con, "snapshot", {"snapshot": sid}, priority=P_MERGE - 1)
    return sid


def work(ctx: Ctx, max_jobs: int | None = None) -> int:
    done = 0
    while max_jobs is None or done < max_jobs:
        only_mining = " AND kind='mine'" if structure_paused() else ""
        job = ctx.con.execute(f"SELECT * FROM job WHERE status='queued'{only_mining} ORDER BY priority DESC, id LIMIT 1").fetchone()
        if not job:
            break
        ctx.con.execute("UPDATE job SET status='running', started=? WHERE id=?", (db.now(), job["id"]))
        ctx.con.commit()
        payload = json.loads(job["payload"])
        try:
            if job["kind"] == "snapshot":
                process_snapshot(ctx, payload["snapshot"])
            elif job["kind"] == "rescore":
                rescore(ctx, payload.get("views"))
            elif job["kind"] == "refine":
                refine(ctx, payload["view"], payload["scope"])
            elif job["kind"] == "mine":
                mine(ctx.con, ctx.repo, payload.get("rev", "HEAD"))
                ctx.git = None
            ctx.con.execute("UPDATE job SET status='done', finished=? WHERE id=?", (db.now(), job["id"]))
        except Exception as e:
            import traceback

            traceback.print_exc()
            ctx.con.rollback()
            ctx.con.execute("UPDATE job SET status='error', finished=?, error=? WHERE id=?", (db.now(), f"{type(e).__name__}: {e}"[:500], job["id"]))
            if job["kind"] == "snapshot":
                ctx.con.execute("UPDATE snapshot SET status='error', error=? WHERE id=?", (f"{type(e).__name__}: {e}"[:500], payload["snapshot"]))
        ctx.con.commit()
        done += 1
    return done


# ---------------------------------------------------------------------------------------------- stages 1-3

def ls_tree(repo: Path, sha: str) -> dict[str, str]:
    out = git_bytes(repo, "ls-tree", "-r", "-z", "--full-tree", sha)
    res = {}
    for entry in out.split(b"\0"):
        if not entry:
            continue
        meta, _, path = entry.partition(b"\t")
        mode, typ, blob = meta.split()
        if typ == b"blob" and mode != b"120000":
            res[path.decode("utf-8", errors="replace")] = blob.decode()
    return res


def read_blobs(repo: Path, blobs: list[str]) -> dict[str, bytes]:
    if not blobs:
        return {}
    out = git_bytes(repo, "cat-file", "--batch", input="".join(b + "\n" for b in blobs).encode())
    res, pos = {}, 0
    for b in blobs:
        nl = out.index(b"\n", pos)
        header = out[pos:nl].split()
        pos = nl + 1
        if len(header) < 3 or header[1] != b"blob":
            continue
        size = int(header[2])
        res[b] = out[pos : pos + size]
        pos += size + 1
    return res


MAX_BYTES = 2_000_000


def extract_missing(ctx: Ctx, todo: dict[str, str]) -> int:
    """todo: blob -> one path where it occurs. Extract facts for blobs not cached at the current extractor version."""
    have = set()
    blobs = sorted(todo)
    for i in range(0, len(blobs), 900):
        chunk = blobs[i : i + 900]
        q = f"SELECT hash FROM file_version WHERE extractor=? AND hash IN ({','.join('?' * len(chunk))})"
        have |= {r[0] for r in ctx.con.execute(q, (EXTRACTOR_VERSION, *chunk))}
    missing = [b for b in blobs if b not in have]
    if not missing:
        return 0
    rows, metrics = [], []
    batches = []
    for i in range(0, len(missing), 400):
        chunk = missing[i : i + 400]
        data = read_blobs(ctx.repo, chunk)
        batches.append([(b, todo[b], data.get(b, b"")[:MAX_BYTES]) for b in chunk])
    results = []
    if ctx.workers > 1 and len(missing) > 50:
        small = [items[j : j + 25] for items in batches for j in range(0, len(items), 25)]
        try:
            with ProcessPoolExecutor(ctx.workers) as ex:
                for res in ex.map(extract_batch, small):
                    results += res
        except (BrokenProcessPool, OSError, EOFError) as e:  # a dead worker pool must not fail the snapshot
            ctx.log(f"[extract] worker pool failed ({type(e).__name__}); extracting in-process")
            results = []
            for items in batches:
                results += extract_batch(items)
    else:
        for items in batches:
            results += extract_batch(items)
    for b, path, r in results:
        if r is None:
            r = {"lang": "other", "role": "other", "ncloc": 0, "facts": {"role": "other"}, "metrics": {}}
        rows.append((b, r["lang"], r["facts"].get("role", "other"), r["ncloc"], EXTRACTOR_VERSION, db.dumps(r["facts"])))
        metrics += [(b, k, float(v)) for k, v in r["metrics"].items() if isinstance(v, (int, float))]
        ctx.cache[b] = (r["lang"], r["ncloc"], r["facts"], r["metrics"])
    ctx.con.executemany("INSERT OR REPLACE INTO file_version (hash, lang, kind, ncloc, extractor, facts) VALUES (?,?,?,?,?,?)", rows)
    ctx.con.executemany("DELETE FROM file_metric WHERE hash=?", [(b,) for b, *_ in rows])
    ctx.con.executemany("INSERT OR REPLACE INTO file_metric (hash, metric, value) VALUES (?,?,?)", metrics)
    return len(missing)


def load_versions(ctx: Ctx, blobs: list[str]) -> None:
    need = [b for b in set(blobs) if b not in ctx.cache]
    for i in range(0, len(need), 900):
        chunk = need[i : i + 900]
        ph = ",".join("?" * len(chunk))
        met: dict[str, dict] = {}
        for r in ctx.con.execute(f"SELECT hash, metric, value FROM file_metric WHERE hash IN ({ph})", chunk):
            met.setdefault(r[0], {})[r[1]] = r[2]
        for r in ctx.con.execute(f"SELECT hash, lang, ncloc, facts FROM file_version WHERE hash IN ({ph})", chunk):
            ctx.cache[r[0]] = (r[1], r[2], json.loads(r[3]), met.get(r[0], {}))
    if len(ctx.cache) > 300_000:  # bound memory on very large backfills
        ctx.cache.clear()


def snapfiles(ctx: Ctx, tree: dict[str, str]) -> dict[str, SnapFile]:
    load_versions(ctx, list(tree.values()))
    files = {}
    for p, b in sorted(tree.items()):
        lang, ncloc, facts, metrics = ctx.cache[b]
        if facts.get("role") == "other":
            continue
        files[p] = make_snapfile(p, b, lang, ncloc, facts, metrics)
    return files


def manual_edges(ctx: Ctx, tree_all: dict[str, str]) -> list[dict]:
    entries = []
    if "radar-edges.yaml" in tree_all:
        entries += load_manual_edges(read_blobs(ctx.repo, [tree_all["radar-edges.yaml"]]).get(tree_all["radar-edges.yaml"], b"").decode())
    local = REPOS_DIR / f"{ctx.name}.edges.yaml"
    if local.exists():
        entries += load_manual_edges(local.read_text())
    return entries


def process_snapshot(ctx: Ctx, sid: int) -> None:
    t0 = time.time()
    snap = ctx.con.execute("SELECT * FROM snapshot WHERE id=?", (sid,)).fetchone()
    ctx.con.execute("UPDATE snapshot SET status='running' WHERE id=?", (sid,))
    ctx.con.commit()  # never hold the write lock during extraction: the dashboard writes too
    tree_all = ls_tree(ctx.repo, snap["sha"])
    tree = {p: b for p, b in tree_all.items() if classify_path(p) is not None}
    todo = {}
    for p, b in sorted(tree.items()):
        todo.setdefault(b, p)
    new = extract_missing(ctx, todo)
    ctx.con.execute("DELETE FROM snapshot_file WHERE snapshot=?", (sid,))
    ctx.con.executemany("INSERT INTO snapshot_file (snapshot, path, hash) VALUES (?,?,?)", [(sid, p, b) for p, b in tree.items()])
    ctx.con.commit()
    files = snapfiles(ctx, tree)

    res = Resolver(files, manual_edges(ctx, tree_all))
    edges = res.run()
    ctx.con.execute("DELETE FROM file_edge WHERE snapshot=?", (sid,))
    ctx.con.executemany("INSERT INTO file_edge (snapshot, src, dst, type, weight, confidence, detail) VALUES (?,?,?,?,?,?,?)",
                        [(sid, e.src, e.dst, e.type, round(e.weight, 4), e.confidence, e.detail) for e in edges])

    if ctx.git is None:
        ctx.git = GitFacts(ctx.con)
    churn: dict[str, int] = {}
    ff = file_findings(files, edges, ctx.git, snap["date"], churn)
    ctx.con.execute("DELETE FROM finding WHERE snapshot=? AND view IS NULL", (sid,))
    store_findings(ctx.con, sid, None, None, None, ff)
    db.set_meta(ctx.con, f"churn:{sid}", db.dumps({p: c for p, c in churn.items() if c}))
    ctx.con.commit()

    run_views(ctx, sid, files, edges, ff)
    ctx.con.execute("UPDATE snapshot SET status='done', files=?, new_versions=?, seconds=?, error=NULL WHERE id=?",
                    (len(files), new, round(time.time() - t0, 2), sid))
    ctx.con.commit()
    d = time.strftime("%Y-%m-%d", time.gmtime(snap["date"]))
    ctx.log(f"[snapshot] {snap['sha'][:10]} {d} {snap['tier']:5s} files={len(files)} new={new} edges={len(edges)} "
            f"findings={len(ff)} {time.time() - t0:.1f}s")


def store_findings(con, sid, view, scope, partition, findings: list[Finding]) -> None:
    con.executemany(
        "INSERT INTO finding (snapshot, view, scope, partition, category, kind, severity, files, units, analyser, detail) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [(sid, view, scope, partition, f.category, f.kind, f.severity, db.dumps(f.files), db.dumps(f.units) if f.units else None,
          f.analyser, db.dumps(f.detail)) for f in findings],
    )


def load_snapshot(ctx: Ctx, sid: int):
    tree = {r[0]: r[1] for r in ctx.con.execute("SELECT path, hash FROM snapshot_file WHERE snapshot=?", (sid,))}
    files = snapfiles(ctx, tree)
    from .resolve import Edge

    edges = [Edge(r[0], r[1], r[2], r[3], r[4], r[5] or "") for r in
             ctx.con.execute("SELECT src, dst, type, weight, confidence, detail FROM file_edge WHERE snapshot=?", (sid,))]
    ff = [Finding(r["category"], r["kind"], r["severity"], json.loads(r["files"]), r["analyser"], json.loads(r["detail"] or "{}"))
          for r in ctx.con.execute("SELECT * FROM finding WHERE snapshot=? AND view IS NULL ORDER BY id", (sid,))]
    return files, edges, ff


# ---------------------------------------------------------------------------------------------- stages 4-6

def is_newest(con, sid: int) -> bool:
    d = con.execute("SELECT date FROM snapshot WHERE id=?", (sid,)).fetchone()[0]
    newer = con.execute("SELECT 1 FROM snapshot WHERE status='done' AND id!=? AND (date>? OR (date=? AND id>?)) LIMIT 1", (sid, d, d, sid)).fetchone()
    return newer is None


def _active_ids(con) -> set[int]:
    return {r[0] for r in con.execute("SELECT id FROM partition WHERE active=1")}


def run_views(ctx: Ctx, sid: int, files, edges, ff, in_rescore: bool = False) -> dict:
    con = ctx.con
    before = _active_ids(con)
    stats = _run_views(ctx, sid, files, edges, ff)
    after = _active_ids(con)
    if before and after != before and not in_rescore:
        # the current split changed (structural trigger on a new merge): re-project all history onto it
        if not con.execute("SELECT 1 FROM job WHERE kind='rescore' AND status='queued'").fetchone():
            enqueue(con, "rescore", {"reason": f"split changed at snapshot {sid}"}, priority=P_EARLY_RESCORE)
    return stats


ROOT_SCOPE = "repo"
VIEW = "level"


def _run_views(ctx: Ctx, sid: int, files, edges, ff) -> dict:
    con = ctx.con
    cfg = view_cfg(con, VIEW)
    newest = is_newest(con, sid)
    scope_all = scope_files(files)
    cur = active_partition(con, VIEW, ROOT_SCOPE)
    if newest or cur is None:
        cur = ensure_partition(con, VIEW, ROOT_SCOPE, "", scope_all, edges, bounds(cfg, True), ctx.llm, sid, as_current=True)
    con.execute("DELETE FROM unit_score WHERE snapshot=?", (sid,))
    con.execute("DELETE FROM finding WHERE snapshot=? AND view IS NOT NULL", (sid,))
    stats = {"scopes": 0}
    candidates: list[dict] = []
    score_level(ctx, sid, cfg, ROOT_SCOPE, cur, scope_all, edges, ff, "reprojected", newest, 0, candidates, stats)
    if newest and ctx.llm is not None and getattr(ctx.llm, "available", False):
        queue_refinements(ctx, cfg, candidates)
    return stats


def depth_decision(con, cfg: dict, scope: str, part: Partition, unit, kloc: float, child: Partition | None,
                   child_files: dict[str, SnapFile], depth: int) -> dict:
    """Split this unit further? Human override > deterministic floor/ceiling > LLM judgement > size default."""
    d = cfg.get("depth", {})
    human = None
    for o in active_overrides(con, VIEW, scope):
        if o["kind"] in ("stop", "deeper") and o["payload"].get("uid") == unit.uid:
            human = o  # the latest edit wins
    meaningful = 0
    if child is not None:
        ca = child.assign(child_files)
        ck: dict[str, float] = {}
        for p, f in child_files.items():
            if f.role == "code" and f.kind == "source":
                ck[ca[p]] = ck.get(ca[p], 0.0) + f.ncloc / 1000
        meaningful = sum(1 for uid, k in ck.items() if uid != "unassigned" and k >= float(d.get("child_min_kloc", 0.3)))
    res = {"kloc": round(kloc, 2), "parts": meaningful}
    if human is not None:
        yes = human["kind"] == "deeper" and child is not None and meaningful >= 2
        return {**res, "deeper": yes, "source": "human", "reason": f"{human['author']}: {human['reason']}", "override": human["id"]}
    if depth + 1 > int(d.get("max_depth", 4)):
        return {**res, "deeper": False, "source": "floor", "reason": "maximum depth"}
    if kloc < float(d.get("min_kloc", 8)):
        return {**res, "deeper": False, "source": "floor", "reason": f"{kloc:.1f} KLOC is below the {d.get('min_kloc', 8)} KLOC floor"}
    if meaningful < int(d.get("min_children", 3)):
        return {**res, "deeper": False, "source": "floor", "reason": f"only {meaningful} meaningful parts"}
    if kloc >= float(d.get("always_kloc", 60)):
        return {**res, "deeper": True, "source": "size", "reason": f"{kloc:.0f} KLOC is above the {d.get('always_kloc', 60)} KLOC ceiling"}
    if part.source == "llm" and unit.deeper is not None:
        return {**res, "deeper": bool(unit.deeper), "source": "llm", "reason": unit.deeper_reason}
    yes = kloc >= float(d.get("default_kloc", 20))
    return {**res, "deeper": yes, "source": "default", "reason": f"not judged by the LLM; {'at least' if yes else 'below'} {d.get('default_kloc', 20)} KLOC"}


def score_level(ctx: Ctx, sid: int, cfg: dict, scope: str, part: Partition, files: dict[str, SnapFile], edges, ff,
                mode: str, newest: bool, depth: int, candidates: list | None, stats: dict) -> list[Finding]:
    """Score one level and, for every unit that is split further, the levels below it (recursively).

    Returns every graph-level problem found at this level and below. A parent attributes all of them to the unit
    they sit in, so each problem is counted once at the finest level and rolled up through all levels.
    """
    con = ctx.con
    stats["scopes"] += 1
    a = part.assign(files)
    nonprod = {p for p, f in files.items() if f.role == "code" and f.kind in ("test", "generated")}
    graph = build_unit_graph(a, edges, cfg.get("edges", []), cfg.get("min_confidence", 0.0), nonprod)
    add_manual_edges(graph, active_overrides(con, VIEW, scope), {u.uid for u in part.units})
    gf = graph_findings(cfg, part, graph, a, ff, files)
    # child levels only see edges inside their own unit: bucket them once instead of rescanning per unit
    inner: dict[str, list] = {}
    for e in edges:
        ua = a.get(e.src)
        if ua is not None and ua == a.get(e.dst):
            inner.setdefault(ua, []).append(e)
    kloc: dict[str, float] = {}
    for p, f in files.items():
        if f.role == "code" and f.kind == "source":
            kloc[a.get(p, "")] = kloc.get(a.get(p, ""), 0.0) + f.ncloc / 1000
    rolled: dict[str, list[Finding]] = {}
    decisions: dict[str, dict] = {}
    below: list[Finding] = []
    for u in part.units:
        k = kloc.get(u.uid, 0.0)
        if k <= 0:
            continue
        child_scope = f"{scope}/{u.uid}"
        ufiles = {p: f for p, f in files.items() if a.get(p) == u.uid}
        uedges = inner.get(u.uid, [])
        root = common_root(u.globs)
        cbounds = bounds(cfg, False)
        child = None
        if k >= float(cfg.get("depth", {}).get("min_kloc", 8)) or any(o["kind"] == "deeper" and o["payload"].get("uid") == u.uid
                                                                      for o in active_overrides(con, VIEW, scope)):
            child = active_partition(con, VIEW, child_scope)
            if newest or child is None:
                child = ensure_partition(con, VIEW, child_scope, root, ufiles, uedges, cbounds, None, sid, as_current=True)
        dec = depth_decision(con, cfg, scope, part, u, k, child, ufiles, depth)
        dec["child"] = child_scope if dec["deeper"] else None
        decisions[u.uid] = dec
        if dec["deeper"] and child is not None:
            sub = score_level(ctx, sid, cfg, child_scope, child, ufiles, uedges, ff, mode, newest, depth + 1, candidates, stats)
            rolled[u.uid] = [Finding(f.category, f.kind, f.severity, f.files, f.analyser,
                                     {**f.detail, "rolled_up_from": f.detail.get("rolled_up_from") or child_scope}, units=[u.uid]) for f in sub]
            below += sub
            if candidates is not None:
                candidates.append({"scope": child_scope, "kloc": k, "root": root, "unit": u, "files": ufiles, "parent_label": part.label})
    scores = score_units(cfg.get("scoring", {}), [u.uid for u in part.units] + ["unassigned"], files, a, ff, gf, rolled)
    if mode == "reprojected":
        store_findings(con, sid, VIEW, scope, part.id, gf)
    con.executemany(
        "INSERT OR REPLACE INTO unit_score (snapshot, view, scope, mode, partition, uid, absolute, relative, rank_abs, rank_rel, kloc, categories, test, generated, langs) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [(sid, VIEW, scope, mode, part.id, s.uid, s.absolute, s.relative, s.rank_abs, s.rank_rel, s.kloc,
          db.dumps({"categories": s.categories, "kinds": s.kinds, "kloc_eff": s.kloc_eff, "depth": decisions.get(s.uid)}),
          db.dumps(s.test), db.dumps(s.generated), db.dumps(s.langs))
         for s in scores.values() if s.kloc > 0 or s.absolute > 0 or s.test.get("kloc")],  # no point before a unit exists
    )
    return gf + below


def queue_refinements(ctx: Ctx, cfg: dict, candidates: list[dict]) -> None:
    """LLM split (and depth judgement) for the biggest scopes below the repository level only (3 calls each).
    A scope that already has an LLM split is re-asked only when its structure changed."""
    top = int(cfg.get("llm", {}).get("refine_top", 12))
    big = {c["scope"] for c in sorted(candidates, key=lambda c: (-c["kloc"], c["scope"]))[:top]}
    for c in candidates:
        sp = active_partition(ctx.con, VIEW, c["scope"])
        if sp is None or (c["scope"] not in big and sp.source != "llm"):
            continue
        h = structural_hash(c["files"], c["root"], active_overrides(ctx.con, VIEW, c["scope"]))
        key = f"refine:{c['scope']}"
        if (sp.source == "llm" and sp.input_hash == h) or db.get_meta(ctx.con, key) == h:
            continue
        db.set_meta(ctx.con, key, h)  # one LLM attempt per structural input
        enqueue(ctx.con, "refine", {"view": VIEW, "scope": c["scope"]}, priority=P_REFINE + int(c["kloc"] * 10))


def scope_context(con, scope: str, files: dict[str, SnapFile]):
    """Walk a scope path from the repository down: (files of the scope, directory root, LLM context)."""
    parts = scope.split("/")
    cur = files
    root = ""
    trail = []
    unit = None
    for i in range(1, len(parts)):
        part = active_partition(con, VIEW, "/".join(parts[:i]))
        if part is None or part.unit(parts[i]) is None:
            return None
        a = part.assign(cur)
        cur = {p: f for p, f in cur.items() if a.get(p) == parts[i]}
        unit = part.unit(parts[i])
        root = common_root(unit.globs)
        trail.append({"level": part.label or "units", "unit": unit.name})
    ctx = None if unit is None else {"path": [t["unit"] for t in trail], "parent_levels": [t["level"] for t in trail],
                                    "unit": unit.name, "purpose": unit.purpose, "kind": unit.kind}
    return cur, root, ctx


def refine(ctx: Ctx, view: str, scope: str) -> None:
    """Ask the LLM for a fresh split (and depth judgement) of one scope at any level, then re-project history onto it."""
    row = ctx.con.execute("SELECT id FROM snapshot WHERE status='done' ORDER BY date DESC, id DESC LIMIT 1").fetchone()
    if row is None or ctx.llm is None or not getattr(ctx.llm, "available", False) or ctx.llm.spent >= ctx.llm.budget:
        ctx.log(f"[refine] {scope}: LLM unavailable or budget reached, keeping the current split")
        return
    sid = row[0]
    files, edges, _ = load_snapshot(ctx, sid)
    sc = scope_context(ctx.con, scope, scope_files(files))
    if sc is None:
        ctx.log(f"[refine] unknown scope {scope}")
        return
    sfiles, root, context = sc
    inner = [e for e in edges if e.src in sfiles and e.dst in sfiles] if scope != ROOT_SCOPE else edges
    before = active_partition(ctx.con, VIEW, scope)
    p = ensure_partition(ctx.con, VIEW, scope, root, sfiles, inner, bounds(view_cfg(ctx.con, VIEW), scope == ROOT_SCOPE), ctx.llm, sid,
                         as_current=True, force=True, context=context)
    ctx.con.commit()
    ctx.log(f"[refine] {scope} -> v{p.version} ({p.source}, {len(p.units)} {p.label or 'units'})")
    if before is None or p.id != before.id:
        if not ctx.con.execute("SELECT 1 FROM job WHERE kind='rescore' AND status='queued'").fetchone():
            enqueue(ctx.con, "rescore", {"reason": f"LLM split for {scope}"}, priority=P_EARLY_RESCORE)


def prune_out_of_scope(con: sqlite3.Connection) -> dict:
    """After the scope rules changed (e.g. hidden folders are now ignored): drop files that are out of scope from the
    stored snapshots, with their edges and file-level findings, and queue a rescore. Much cheaper than re-processing,
    and safe: re-processing would remove exactly the same rows."""
    paths = [r[0] for r in con.execute("SELECT DISTINCT path FROM snapshot_file")]
    gone = sorted(p for p in paths if classify_path(p) is None)
    if not gone:
        return {"files": 0}
    con.execute("CREATE TEMP TABLE IF NOT EXISTS gone (path TEXT PRIMARY KEY)")
    con.execute("DELETE FROM gone")
    con.executemany("INSERT INTO gone VALUES (?)", [(p,) for p in gone])
    n_files = con.execute("DELETE FROM snapshot_file WHERE path IN (SELECT path FROM gone)").rowcount
    n_edges = con.execute("DELETE FROM file_edge WHERE src IN (SELECT path FROM gone) OR dst IN (SELECT path FROM gone)").rowcount
    goneset = set(gone)
    ids = [r[0] for r in con.execute("SELECT id, files FROM finding WHERE view IS NULL") if goneset & set(json.loads(r[1]))]
    con.executemany("DELETE FROM finding WHERE id=?", [(i,) for i in ids])
    if not con.execute("SELECT 1 FROM job WHERE kind='rescore' AND status='queued'").fetchone():
        enqueue(con, "rescore", {"reason": "out-of-scope files pruned"}, priority=P_USER_RESCORE)
    db.audit(con, "prune", {"paths": len(gone), "rows": n_files, "edges": n_edges, "findings": len(ids)}, "pipeline", "scope rules changed")
    con.commit()
    return {"paths": len(gone), "snapshot_files": n_files, "edges": n_edges, "findings": len(ids)}


def reprocess(con: sqlite3.Connection) -> int:
    """Re-run resolution and findings for analysed snapshots after a resolver change (files stay cached)."""
    rows = con.execute("SELECT id, date FROM snapshot WHERE status='done' ORDER BY date DESC, id DESC").fetchall()
    for i, (sid, date) in enumerate(rows):
        con.execute("UPDATE snapshot SET status='queued' WHERE id=?", (sid,))
        enqueue(con, "snapshot", {"snapshot": sid}, priority=(P_HEAD + 1 if i == 0 else P_COARSE + date))
    con.commit()
    return len(rows)


def rescore(ctx: Ctx, views: list[str] | None = None) -> int:
    """Re-run stages 4-6 for every analysed snapshot (new weights, new split, human edits). No re-scan."""
    sids = [r[0] for r in ctx.con.execute("SELECT id FROM snapshot WHERE status='done' ORDER BY date DESC, id DESC")]
    t0 = time.time()
    scopes = 0
    for sid in sids:
        files, edges, ff = load_snapshot(ctx, sid)
        st = run_views(ctx, sid, files, edges, ff, in_rescore=True)
        scopes += st["scopes"]
        ctx.con.commit()
    ctx.log(f"[rescore] {len(sids)} snapshots, {scopes} level scopes in {time.time() - t0:.1f}s")
    return len(sids)
