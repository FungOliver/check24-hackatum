"""Stage 7: write web/public/domains-data/<name>.json and index.json.

Overview data per issue: title, verdict, the verified one-line summary, a short explanation and fix.
Detail data per issue: the import counts per direction with the imported classes and import sites, the LLM's
detailed analysis, a directed module graph (the issue's modules and their most coupled neighbours), a file graph
(the most involved files) and a file table. Every count is a number of import statements in one direction.
With the drift stage: each module graph edge carries its count per snapshot (`series`), and `removed` lists the edges
between the shown modules that had imports in a snapshot but have none at HEAD."""

from __future__ import annotations

import json
import posixpath
import time
from collections import Counter, defaultdict

from ..core import OUT_DIR
from .cluster import module_shares

NEIGHBOURS = 6  # extra modules shown around an issue's modules
GRAPH_FILES = 40  # files in the file graph
MAX_FILES = 300


def _module_imports(ctx) -> dict[tuple[str, str], dict]:
    """Directed: (from module, to module) -> import statements and importing files."""
    mod = ctx.clustering.module_of
    out: dict[tuple[str, str], dict] = defaultdict(lambda: {"imports": 0, "files": set()})
    seen = set()
    for e in ctx.edges:
        if e.kind == "ref" or (e.src, e.dst) in seen:
            continue
        seen.add((e.src, e.dst))
        a, b = mod[e.src], mod[e.dst]
        if a != b:
            out[(a, b)]["imports"] += 1
            out[(a, b)]["files"].add(e.src)
    return {k: {"imports": v["imports"], "files": len(v["files"])} for k, v in out.items()}


def _module_graph(issue: dict, links: dict, sizes: dict, history: list | None = None) -> dict:
    core = list(dict.fromkeys(issue["modules"]))
    score: Counter = Counter()
    for (a, b), e in links.items():
        if (a in core) != (b in core):
            score[b if a in core else a] += e["imports"]
    extra = [m for m, _ in sorted(score.items(), key=lambda kv: (-kv[1], kv[0]))[:NEIGHBOURS]]
    shown = set(core) | set(extra)
    focus = {(d["from"], d["to"]) for d in issue["directions"] if d.get("role", "back") != "main"}
    nodes = [{"id": m, "files": sizes[m][0], "loc": sizes[m][1], "highlight": m in core} for m in sorted(shown)]
    edges = [{"from": a, "to": b, **e, "highlight": (a, b) in focus} for (a, b), e in sorted(links.items()) if a in shown and b in shown]
    if not history:
        return {"nodes": nodes, "edges": edges}
    for e in edges:
        e["series"] = [by.get((e["from"], e["to"]), 0) for by in history]
    gone = sorted({k for by in history for k in by if k[0] in shown and k[1] in shown and k not in links})
    removed = [{"from": a, "to": b, "highlight": (a, b) in focus, "series": [by.get((a, b), 0) for by in history]} for a, b in gone]
    return {"nodes": nodes, "edges": edges, "removed": removed}


MAP_MODULES = 24  # largest folder modules on the repo map
MAP_EDGES = 30  # strongest import links between them (more turns the map into a hairball)


def _overview(links: dict, sizes: dict, issues: list[dict]) -> dict:
    """The repo map: the largest folder modules (by LOC, plus every module of a top issue) and the strongest
    directed import links between them. Each node and edge names the issues it is part of. Deterministic, no LLM."""
    by_mod: dict[str, list[str]] = defaultdict(list)
    by_edge: dict[tuple[str, str], list[str]] = defaultdict(list)
    for i in issues:
        for m in dict.fromkeys(i["modules"]):
            by_mod[m].append(i["id"])
        for d in i["directions"]:
            if i["id"] not in by_edge[(d["from"], d["to"])]:
                by_edge[(d["from"], d["to"])].append(i["id"])
    ranked = sorted(sizes, key=lambda m: (-sizes[m][1], m))
    shown = ranked[:MAP_MODULES] + [m for m in by_mod if m in sizes and m not in ranked[:MAP_MODULES]]
    ss = set(shown)
    cand = sorted(((k, e) for k, e in links.items() if k[0] in ss and k[1] in ss), key=lambda kv: (-kv[1]["imports"], kv[0]))
    keep = {k for k, e in cand[:MAP_EDGES] if e["imports"] >= 2} | {k for k, _ in cand if k in by_edge}
    for m in shown:  # every module keeps its strongest link, so none floats alone without reason
        best = next((k for k, _ in cand if m in k), None)
        if best:
            keep.add(best)
    edges = [{"from": a, "to": b, **e, "issues": by_edge.get((a, b), [])} for (a, b), e in cand if (a, b) in keep]
    nodes = [{"id": m, "files": sizes[m][0], "loc": sizes[m][1], "issues": by_mod.get(m, [])} for m in shown]
    return {
        "nodes": nodes, "edges": edges,
        "covered": {"modules": len(nodes), "files": sum(n["files"] for n in nodes), "loc": sum(n["loc"] for n in nodes)},
        "total": {"modules": len(sizes), "files": sum(v[0] for v in sizes.values()), "loc": sum(v[1] for v in sizes.values()),
                  "links": len(cand)},
    }


def _file_graph(ctx, issue: dict) -> dict:
    mod = ctx.clustering.module_of
    sites = [s for d in issue["directions"] for s in d["sites"]]
    focus = {(s["src"], s["dst"]) for d in issue["directions"] if d.get("role", "back") != "main" for s in d["sites"]}
    files = list(dict.fromkeys([p for s in sites for p in (s["src"], s["dst"])] + issue["files"]))[:GRAPH_FILES]
    fs = set(files)
    nodes = [{"id": p, "module": mod[p], "loc": ctx.facts[p].loc, "highlight": any(p in k for k in focus)} for p in files]
    seen, edges = set(), []
    for e in ctx.edges:
        if e.src in fs and e.dst in fs and e.kind != "ref" and (e.src, e.dst) not in seen:
            seen.add((e.src, e.dst))
            edges.append({"from": e.src, "to": e.dst, "line": e.line, "cross": mod[e.src] != mod[e.dst],
                          "highlight": (e.src, e.dst) in focus})
    return {"nodes": nodes, "edges": edges}


def _files(ctx, paths: list[str]) -> list[dict]:
    cl = ctx.clustering
    return [{"path": p, "module": cl.module_of[p], "loc": ctx.facts[p].loc, "tags": ctx.facts[p].tags,
             "imported_by": ctx.fan_in.get(p, 0), "commits": ctx.cochange.changes.get(p, 0)} for p in paths[:MAX_FILES]]


def report_model(doc: dict) -> str:
    """The primary LLM model recorded in a report (review model if present, else overview model)."""
    llm = (doc.get("stats") or {}).get("llm") or {}
    return (llm.get("review") or {}).get("model") or llm.get("model") or ""


def run(ctx) -> None:
    cl = ctx.clustering
    links = _module_imports(ctx)
    sizes: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for p, f in ctx.facts.items():
        sizes[cl.module_of[p]][0] += 1
        sizes[cl.module_of[p]][1] += f.loc
    issues = []
    for rank, i in enumerate(ctx.issues, start=1):
        loc_mod: Counter = Counter()
        n_mod: Counter = Counter()
        for p in i["files"]:
            loc_mod[cl.module_of[p]] += ctx.facts[p].loc
            n_mod[cl.module_of[p]] += 1
        issues.append({
            "rank": rank, "id": i["id"], "kind": i["kind"], "title": i.get("title") or i["id"], "modules": i["modules"],
            "verdict": i.get("verdict"), "judged": i["judged"], "summary": i["summary"],
            "explanation": i.get("explanation"), "suggested_fix": i.get("suggested_fix"), "detail": i.get("detail"),
            "review": i.get("review"), "drift": i.get("drift"), "impact": i.get("impact"), "tour": i.get("tour") or [],
            "directions": i["directions"], "evidence": i["evidence"],
            "totals": {"files": len(i["files"]), "loc": sum(loc_mod.values()),
                       "by_module": [{"module": m, "files": n_mod[m], "loc": loc_mod[m]} for m, _ in n_mod.most_common()]},
            "files": _files(ctx, i["files"]),
            "module_graph": _module_graph(i, links, sizes, ctx.drift.get("graph_by")), "file_graph": _file_graph(ctx, i),
        })
    domains = [{"id": cid, "size": len(ms), "modules": [{"module": m, "share": round(s, 3)} for m, s in module_shares(ms, cl.module_of)[:6]],
                "entities": sorted(posixpath.basename(p) for p in ms if "entity" in ctx.facts[p].tags)[:20]}
               for cid, ms in cl.clusters.items()]
    doc = {
        "name": ctx.name, "url": ctx.url, "sha": ctx.sha, "date": ctx.date, "generated": int(time.time()),
        "stats": {"files": len(ctx.facts), "languages": ctx.plugin_stats, "commits": len(ctx.cochange.commits),
                  "domains": len(cl.clusters), "modules": len(set(cl.module_of.values())),
                  "candidates": len(ctx.candidates), "llm": ctx.llm_stats,
                  "reviewed": sum(1 for i in ctx.candidates if i.get("review")), "discarded": len(ctx.discarded),
                  **({"expanded": ctx.expand_stats} if ctx.expand_stats else {}),
                  "clustering": {k: v for k, v in cl.info.items() if k != "tried"}, "window": ctx.cochange.window},
        "discarded": ctx.discarded,
        "drift": {k: v for k, v in ctx.drift.items() if k != "graph_by"} or None,
        "issues": issues, "domains": domains,
        "overview": _overview(links, sizes, issues),
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ctx.out_path = OUT_DIR / f"{ctx.name}.json"
    cur_model = report_model(doc)
    # preserve an earlier report produced by a different model under `<name>--<model>.json` before overwriting `<name>.json`
    if ctx.out_path.exists():
        try:
            prev_text = ctx.out_path.read_text()
            prev_model = report_model(json.loads(prev_text))
        except (OSError, ValueError):
            prev_text, prev_model = "", ""
        if prev_model and prev_model != cur_model:
            prev_path = OUT_DIR / f"{ctx.name}--{prev_model}.json"
            if not prev_path.exists():
                prev_path.write_text(prev_text)
    payload = json.dumps(doc, indent=1, ensure_ascii=False) + "\n"
    ctx.out_path.write_text(payload)
    if cur_model:
        (OUT_DIR / f"{ctx.name}--{cur_model}.json").write_text(payload)
    idx_path = OUT_DIR / "index.json"
    idx = json.loads(idx_path.read_text()) if idx_path.exists() else []
    idx = sorted({r["name"]: r for r in [*idx, {"name": ctx.name, "sha": ctx.sha, "url": ctx.url, "date": ctx.date, "issues": len(issues)}]}.values(), key=lambda r: r["name"])
    idx_path.write_text(json.dumps(idx, indent=1) + "\n")
    ctx.log(f"[report] wrote {ctx.out_path}")
