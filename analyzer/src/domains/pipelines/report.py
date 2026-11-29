"""Stage 7: write web/public/domains-data/<name>.json and index.json.

Overview data per issue: title, verdict, the verified one-line summary, a short explanation and fix.
Detail data per issue: the import counts per direction with the imported classes and import sites, the LLM's
detailed analysis, a directed module graph (the issue's modules and their most coupled neighbours), a file graph
(the most involved files) and a file table. Every count is a number of import statements in one direction."""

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


def _module_graph(issue: dict, links: dict, sizes: dict) -> dict:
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
    return {"nodes": nodes, "edges": edges}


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
            "review": i.get("review"), "tour": i.get("tour") or [],
            "directions": i["directions"], "evidence": i["evidence"],
            "totals": {"files": len(i["files"]), "loc": sum(loc_mod.values()),
                       "by_module": [{"module": m, "files": n_mod[m], "loc": loc_mod[m]} for m, _ in n_mod.most_common()]},
            "files": _files(ctx, i["files"]),
            "module_graph": _module_graph(i, links, sizes), "file_graph": _file_graph(ctx, i),
        })
    domains = [{"id": cid, "size": len(ms), "modules": [{"module": m, "share": round(s, 3)} for m, s in module_shares(ms, cl.module_of)[:6]],
                "entities": sorted(posixpath.basename(p) for p in ms if "entity" in ctx.facts[p].tags)[:20]}
               for cid, ms in cl.clusters.items()]
    doc = {
        "name": ctx.name, "url": ctx.url, "sha": ctx.sha, "date": ctx.date, "generated": int(time.time()),
        "stats": {"files": len(ctx.facts), "languages": ctx.plugin_stats, "commits": len(ctx.cochange.commits),
                  "domains": len(cl.clusters), "modules": len(set(cl.module_of.values())),
                  "candidates": len(ctx.candidates), "llm": ctx.llm_stats,
                  "reviewed": sum(1 for i in ctx.candidates if i.get("review")), "discarded": len(ctx.discarded)},
        "discarded": ctx.discarded,
        "issues": issues, "domains": domains,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ctx.out_path = OUT_DIR / f"{ctx.name}.json"
    ctx.out_path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    idx_path = OUT_DIR / "index.json"
    idx = json.loads(idx_path.read_text()) if idx_path.exists() else []
    idx = sorted({r["name"]: r for r in [*idx, {"name": ctx.name, "sha": ctx.sha, "url": ctx.url, "date": ctx.date, "issues": len(issues)}]}.values(), key=lambda r: r["name"])
    idx_path.write_text(json.dumps(idx, indent=1) + "\n")
    ctx.log(f"[report] wrote {ctx.out_path}")
