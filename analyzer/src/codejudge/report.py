"""Write out/<repo>/: meta.json, graph.json, issues.json, report.md and src/ copies of evidence files.

Output is byte-identical for the same repo and commit (no timestamps, sorted collections, rounded floats).
"""

from __future__ import annotations

import json
import shutil
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

from . import __version__, gitio
from .pipeline import Analysis
from .rank import TOP_N

TOP_SRC_ISSUES = 60


def _dump(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def permalink(a: Analysis, path: str, start: int | None = None, end: int | None = None) -> str:
    url = f"{a.cfg.url}/blob/{a.sha}/{path}"
    if start:
        url += f"#L{start}" + (f"-L{end}" if end and end != start else "")
    return url


def module_pain(a: Analysis) -> dict[str, float]:
    """Issue pain split across modules by their share of the issue's files (for colouring the map)."""
    pain: dict[str, float] = defaultdict(float)
    for i in a.issues:
        if not i.files:
            continue
        share = Counter(a.model.files[p].module for p in i.files)
        for mod, n in share.items():
            pain[mod] += i.pain * n / len(i.files)
    return {k: round(v, 2) for k, v in pain.items()}


def graph_json(a: Analysis, llm: dict | None = None) -> dict:
    m = a.model
    fan_in, fan_out = Counter(), Counter()
    for s, t in m.module_edges:
        fan_out[s] += 1
        fan_in[t] += 1
    kinds_on_edge: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for f in a.findings:
        for e in f.edges:
            kinds_on_edge[tuple(e)][f.kind] += f.facts.get("refs", 1)
    mp = module_pain(a)
    modules = [
        {
            "id": mid,
            "name": mod.name,
            "side": mod.side,
            "files": len(mod.files),
            "loc": mod.loc,
            "commits": mod.commits,
            "foundation": mod.foundation,
            "has_api": mod.has_api,
            "enforced": mod.enforced,
            "fan_in": fan_in[mid],
            "fan_out": fan_out[mid],
            "pain": mp.get(mid, 0.0),
            "purpose": (llm or {}).get("purposes", {}).get(mid),
        }
        for mid, mod in sorted(m.modules.items())
    ]
    edges = [
        {
            "source": s,
            "target": t,
            "weight": me.weight,
            "cycle": (s, t) in a.flags["cycle_edges"],
            "cut": (s, t) in a.flags["cut_edges"],
            "upward": kinds_on_edge[(s, t)].get("upward", 0) > 0,
            "boundary": kinds_on_edge[(s, t)].get("boundary", 0),
            "layer": kinds_on_edge[(s, t)].get("layer", 0),
        }
        for (s, t), me in m.module_edges.items()
    ]
    paths = sorted(m.files)
    index = {p: i for i, p in enumerate(paths)}
    files = [
        {
            "path": p,
            "module": f.module,
            "sub": f.sub,
            "loc": f.loc,
            "decisions": f.decisions,
            "max_ccn": f.max_ccn,
            "commits": f.commits,
            "bugfixes": f.bugfixes,
            "authors": f.authors,
            "ai_commits": f.ai_commits,
        }
        for p, f in ((p, m.files[p]) for p in paths)
    ]
    file_edges = sorted({(index[e.src], index[e.dst], e.line) for e in m.file_edges})
    return {"modules": modules, "module_edges": edges, "files": files, "file_edges": [list(e) for e in file_edges]}


def issues_json(a: Analysis, llm: dict | None = None) -> list[dict]:
    out = []
    for i in a.issues:
        out.append(
            {
                "id": i.id,
                "rank": i.rank,
                "category": i.category,
                "title": i.title,
                "pain": i.pain,
                "commits": i.commits,
                "modules": i.modules,
                "edges": [list(e) for e in i.edges],
                "files": i.files[:40],
                "file_count": len(i.files),
                "pain_breakdown": i.pain_breakdown,
                "findings": [
                    {
                        "id": f.id,
                        "kind": f.kind,
                        "title": f.title,
                        "severity": round(f.severity, 3),
                        "facts": f.facts,
                        "evidence": [
                            {"file": e.file, "start": e.start, "end": e.end, "note": e.note,
                             "url": permalink(a, e.file, e.start, e.end)}
                            for e in f.evidence
                        ],
                    }
                    for f in i.findings
                ],
                "judgment": (llm or {}).get("judgments", {}).get(i.id),
            }
        )
    return out


def meta_json(a: Analysis, llm: dict | None = None) -> dict:
    h = a.history
    return {
        "repo": a.cfg.name,
        "url": a.cfg.url,
        "sha": a.sha,
        "commit_date": a.commit_date,
        "window": {
            "since": datetime.fromtimestamp(h.since, UTC).strftime("%Y-%m-%d"),
            "until": datetime.fromtimestamp(h.until, UTC).strftime("%Y-%m-%d"),
            "months": a.cfg.window_months,
        },
        "generator": f"codejudge {__version__}",
        "counts": {
            "files": len(a.model.files),
            "loc": sum(f.loc for f in a.model.files.values()),
            "modules": len(a.model.modules),
            "file_edges": len(a.model.file_edges),
            "module_edges": len(a.model.module_edges),
            "commits": len(h.commits),
            "skipped_bulk_commits": h.skipped_bulk,
            "skipped_bot_commits": h.skipped_bot,
            "bugfix_commits": sum(c.bugfix for c in h.commits),
            "ai_marked_commits": sum(c.ai for c in h.commits),
            "findings": len(a.findings),
            "issues": len(a.issues),
        },
        "architecture": {
            side: {**s, "foundation": sorted(m for m, n in a.model.modules.items() if n.side == side and n.foundation)}
            for side, s in sorted(a.flags["architecture"].items())
        },
        "llm": _llm_meta(llm),
    }


def _llm_meta(llm: dict | None) -> dict:
    """Run-independent LLM facts (cache hits vs. fresh calls are printed by the CLI, not stored, so reruns match)."""
    if not llm:
        return {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "model": None}
    st = llm["stats"]
    keys = ("model", "calls", "input_tokens", "output_tokens", "cost_usd", "refusals", "claims_total", "claims_verified")
    return {k: st[k] for k in keys}


def report_md(a: Analysis, meta: dict, issues: list[dict], graph: dict) -> str:
    c = meta["counts"]
    lines = [
        f"# {a.cfg.name}: code quality report",
        "",
        f"Commit [`{a.sha[:12]}`]({a.cfg.url}/tree/{a.sha}) ({a.commit_date}). "
        f"History window {meta['window']['since']} → {meta['window']['until']}.",
        "",
        f"{c['files']} files · {c['loc']:,} lines of code · {c['modules']} modules · "
        f"{c['file_edges']:,} file dependencies · {c['commits']} commits analysed "
        f"({c['bugfix_commits']} bug fixes, {c['ai_marked_commits']} AI-marked).",
        "",
        "Issues are ranked by **pain**: the number of commits in the window that touched the code you would change "
        "to fix the issue, weighted by severity. Code nobody changes ranks low, however messy it is. "
        "The top list keeps a mix of problem types (at most 4 of one kind).",
        "",
        "## Architecture at a glance",
        "",
    ]
    for side, s in meta["architecture"].items():
        lines.append(
            f"- **{side}**: {s['modules']} modules, {s['module_dependencies']} module dependencies; "
            f"{s['largest_cycle']} modules sit in one dependency cycle; {s['mutual_pairs']} module pairs depend on "
            f"each other; foundation: {', '.join(s['foundation']) or 'none'}."
        )
    lines += ["", f"## Fix first (top {TOP_N})", ""]
    for i in issues[:TOP_N]:
        lines += [f"### {i['rank']}. {i['title']}", "", f"Pain **{i['pain']}** ({i['commits']} commits) · "
                  f"{i['category']} · {i['file_count']} files · modules: {', '.join(i['modules'])}", ""]
        j = i.get("judgment")
        if j:
            lines += [f"> **Assessment** ({j['model']}): {j['assessment']}", ">",
                      f"> **Suggested fix:** {j['suggestion']}", ""]
            for c in j["claims"]:
                if c["verified"]:
                    lines.append(f"> - {c['claim']} ([{c['file'].split('/')[-1]}:{c['start']}-{c['end']}]"
                                 f"({permalink(a, c['file'], c['start'], c['end'])}))")
            lines.append("")
        for f in i["findings"][:3]:
            lines.append(f"- **{f['title']}**")
            facts = {k: v for k, v in f["facts"].items() if not isinstance(v, (dict, list))}
            lines.append("  - " + "; ".join(f"{k}: {v}" for k, v in facts.items()))
            for e in f["evidence"][:3]:
                lines.append(f"  - [{e['file']}:{e['start']}]({e['url']}): {e['note']}")
        if len(i["findings"]) > 3:
            lines.append(f"- … and {len(i['findings']) - 3} more findings")
        lines.append("")
    lines += ["## Modules", "", "| module | purpose | files | LOC | commits | fan-in | fan-out | role |",
              "|---|---|---:|---:|---:|---:|---:|---|"]
    for mod in sorted(graph["modules"], key=lambda m: (-m["loc"], m["id"])):
        role = "foundation" if mod["foundation"] else ""
        lines.append(f"| {mod['id']} | {mod['purpose'] or ''} | {mod['files']} | {mod['loc']:,} | {mod['commits']} | "
                     f"{mod['fan_in']} | {mod['fan_out']} | {role} |")
    lines += [
        "",
        "## How this report was made",
        "",
        "Everything above comes from deterministic analysis: tree-sitter parsing, import resolution, git history "
        "(renames followed, merges, bots and commits touching more than "
        f"{a.cfg.max_commit_files} files excluded) and graph algorithms. "
        f"The LLM ({meta['llm']['model'] or 'not used'}) only annotates the top issues and describes modules; it never "
        f"changes the ranking. LLM answers: {meta['llm']['calls']}, cost ${meta['llm']['cost_usd']:.2f}"
        + (f", {meta['llm'].get('claims_verified', 0)}/{meta['llm'].get('claims_total', 0)} cited claims verified "
           "verbatim against the source." if meta['llm']['calls'] else "."),
        "",
    ]
    return "\n".join(lines)


def write_outputs(a: Analysis, out_dir: Path, llm: dict | None = None) -> None:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "src").mkdir(parents=True)
    meta = meta_json(a, llm)
    issues = issues_json(a, llm)
    graph = graph_json(a, llm)
    _dump(out_dir / "meta.json", meta)
    _dump(out_dir / "graph.json", graph)
    _dump(out_dir / "issues.json", issues)
    (out_dir / "report.md").write_text(report_md(a, meta, issues, graph))
    wanted = {e["file"] for i in issues[:TOP_SRC_ISSUES] for f in i["findings"] for e in f["evidence"]}
    wanted |= {c["file"] for i in issues if i["judgment"] for c in i["judgment"]["claims"]}
    wanted = sorted(wanted)
    for path, blob in gitio.read_blobs(a.cfg.clone_dir, a.sha, wanted).items():
        dst = out_dir / "src" / path
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(blob)
    write_index(out_dir.parent)


def write_index(root: Path) -> None:
    """out/index.json: one entry per analysed repo, for the site's repo selector."""
    entries = []
    for meta_path in sorted(root.glob("*/meta.json")):
        m = json.loads(meta_path.read_text())
        entries.append({"repo": m["repo"], "dir": meta_path.parent.name, "sha": m["sha"], "commit_date": m["commit_date"],
                        "files": m["counts"]["files"], "loc": m["counts"]["loc"]})
    _dump(root / "index.json", entries)
