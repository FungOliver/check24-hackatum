"""File-level structural findings, computed once per snapshot and shared by every view.

C4 god modules        files far above this repo's per-language size norm (95th percentile, floor 400 lines)
C5 complexity conc.   lines inside functions with cyclomatic complexity > 15, aggregated per file
C6 duplication        blocks of >= 15 lines copied between files (line-window fingerprints, our own polyglot detector)
C7 dead modules       source files nothing imports (entry points, framework-loaded and served files excluded)
C8 hotspots           files in the top 10% by churn (12 months) and top 25% by complexity
C8 change coupling    file pairs that changed together >= 5 times with >= 50% confidence and no static edge;
                      stored as candidates here, counted only when they cross units of a view

Severity is a dimensionless count-like number (roughly 1 = one typical instance) so weights stay meaningful.
"""

from __future__ import annotations

import posixpath
from collections import defaultdict
from dataclasses import dataclass, field

from .extract import FAMILY
from .history import GitFacts
from .resolve import Edge, SnapFile


@dataclass
class Finding:
    category: str  # C1..C8
    kind: str
    severity: float
    files: list[str]
    analyser: str
    detail: dict = field(default_factory=dict)
    units: list[str] | None = None


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    v = sorted(values)
    k = (len(v) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def pct_rank(values: dict[str, float]) -> dict[str, float]:
    order = sorted(values, key=lambda p: (values[p], p))
    n = max(1, len(order) - 1)
    return {p: i / n for i, p in enumerate(order)}


ENTRY_NAMES = {"__init__.py", "__main__.py", "setup.py", "conftest.py", "manage.py", "wsgi.py", "asgi.py",
               "main.ts", "main.tsx", "main.js", "index.ts", "index.tsx", "index.js", "index.mjs", "server.js",
               "app.js", "App.tsx", "vite.config.ts", "Program.cs", "Startup.cs"}
DJANGO = {"models.py", "views.py", "urls.py", "admin.py", "apps.py", "settings.py", "tasks.py", "signals.py"}


def file_findings(files: dict[str, SnapFile], edges: list[Edge], git: GitFacts | None, date: int,
                  churn_out: dict[str, int] | None = None) -> list[Finding]:
    src = {p: f for p, f in files.items() if f.role == "code" and f.kind == "source"}
    out: list[Finding] = []

    # ---- C4, C5, C6 for source and (separately, for the test sub-score) test code
    for kind in ("source", "test"):
        group = {p: f for p, f in files.items() if f.role == "code" and f.kind == kind}
        tag = {} if kind == "source" else {"test": True}
        # C4 god modules: per-language-family percentile thresholds from this repo
        by_fam: dict[str, list[int]] = defaultdict(list)
        for f in group.values():
            by_fam[FAMILY.get(f.lang, f.lang)].append(f.ncloc)
        thresh = {fam: max(400.0, percentile(v, 0.95) if len(v) >= 20 else 600.0) for fam, v in by_fam.items()}
        for p, f in sorted(group.items()):
            t = thresh[FAMILY.get(f.lang, f.lang)]
            if f.ncloc > t:
                out.append(Finding("C4", "god_module", round(min(5.0, f.ncloc / t), 3), [p], "size-p95",
                                   {"ncloc": f.ncloc, "threshold": round(t), "functions": f.metrics.get("functions", 0), **tag}))
        # C5 complexity concentration
        for p, f in sorted(group.items()):
            cn = f.metrics.get("complex_nloc", 0)
            if cn:
                out.append(Finding("C5", "complexity", round(min(5.0, cn / 100), 3), [p], "lizard",
                                   {"complex_nloc": cn, "complex_fns": f.metrics.get("complex_fns", 0),
                                    "ccn_max": f.metrics.get("ccn_max", 0), "share": round(cn / max(1, f.ncloc), 3),
                                    "top_fn": f.facts.get("top_fn"), **tag}))
        # C6 duplication between files
        for d in duplication(group):
            d.detail.update(tag)
            out.append(d)

    # ---- C7 dead modules
    incoming: dict[str, int] = defaultdict(int)
    resolved_langs = set()
    for e in edges:
        if e.type == "code_import":
            sf = files.get(e.src)
            if sf and sf.kind != "test":
                incoming[e.dst] += 1
            if sf:
                resolved_langs.add(sf.lang)
    entries = set()
    for p, f in files.items():
        if f.role == "manifest":
            d = posixpath.dirname(p)
            for ent in f.facts.get("manifest", {}).get("entries", []):
                base = posixpath.normpath(posixpath.join(d, ent))
                stem = base.rsplit(".", 1)[0]
                for ext in (".ts", ".tsx", ".js", ".mjs"):
                    entries.add(stem + ext)
                    entries.add(stem.replace("/dist/", "/src/").replace("/lib/", "/src/") + ext)
    for p, f in sorted(src.items()):
        if f.lang in ("csharp", "php", "go") or f.lang not in resolved_langs:
            continue  # namespace-level or package-level resolution: per-file deadness is not meaningful
        name = posixpath.basename(p)
        c = f.facts.get("contracts", {})
        if (incoming.get(p) or f.facts.get("main") or f.facts.get("framework") or name in ENTRY_NAMES
                or (f.lang == "python" and name in DJANGO) or p in entries
                or c.get("grpc_serves") or c.get("http_serves") or c.get("topics_sub")
                or "/migrations/" in p or "/bin/" in p or "/scripts/" in p):
            continue
        out.append(Finding("C7", "dead_module", round(min(3.0, 0.5 + f.ncloc / 400), 3), [p], "import-graph",
                           {"ncloc": f.ncloc}))

    # ---- C8 hotspots and change-coupling candidates
    if git is not None:
        fids = {p: git.fid(p, date) for p in files if files[p].role == "code"}
        churn = {p: git.churn(fid, date) for p, fid in fids.items()}
        if churn_out is not None:
            churn_out.update(churn)
        active = {p: c for p, c in churn.items() if c > 0 and p in src}
        if len(active) >= 10:
            cpct = pct_rank(active)
            cx = {p: float(src[p].metrics.get("ccn_sum", 0)) for p in active}
            xpct = pct_rank(cx)
            for p in sorted(active):
                if cpct[p] >= 0.9 and xpct[p] >= 0.75 and active[p] >= 5:
                    sev = 1 + 4 * ((cpct[p] - 0.9) / 0.1) * xpct[p]
                    out.append(Finding("C8", "hotspot", round(min(5.0, sev), 3), [p], "git+lizard",
                                       {"commits_12m": active[p], "ccn_sum": int(cx[p]),
                                        "churn_pct": round(cpct[p], 3), "complexity_pct": round(xpct[p], 3)}))
        fid_to_path = {fid: p for p, fid in fids.items() if fid is not None and files[p].kind != "generated"}
        pairs, singles = git.co_changes(fid_to_path, date)
        static = {(e.src, e.dst) for e in edges}
        for (a, b), n in sorted(pairs.items()):
            if n < 5:
                continue
            conf = n / min(singles[a], singles[b])
            if conf < 0.5 or (a, b) in static or (b, a) in static:
                continue
            fa, fb = files.get(a), files.get(b)
            if not fa or not fb or "test" in (fa.kind, fb.kind):
                continue
            out.append(Finding("C8", "change_coupling_pair", round(min(3.0, conf * n / 5), 3), [a, b], "git",
                               {"co_changes": n, "confidence": round(conf, 3)}))
    return out


def duplication(src: dict[str, SnapFile], min_lines: int = 15, max_occ: int = 12) -> list[Finding]:
    occ: dict[int, list[tuple[str, int, int]]] = defaultdict(list)
    for p in sorted(src):
        for h, a, b in src[p].facts.get("fp", []):
            occ[h].append((p, a, b))
    # windows shared between two different files, grouped by file pair
    pair_windows: dict[tuple[str, str], list[tuple[int, int, int, int]]] = defaultdict(list)
    for h, lst in occ.items():
        if len(lst) < 2 or len(lst) > max_occ:
            continue
        for i in range(len(lst)):
            for j in range(i + 1, len(lst)):
                (pa, a1, a2), (pb, b1, b2) = lst[i], lst[j]
                if pa == pb:
                    continue
                if pa > pb:
                    pa, a1, a2, pb, b1, b2 = pb, b1, b2, pa, a1, a2
                pair_windows[(pa, pb)].append((a1, a2, b1, b2))
    out = []
    for (pa, pb), wins in sorted(pair_windows.items()):
        wins.sort()
        blocks = []
        cur = list(wins[0])
        for a1, a2, b1, b2 in wins[1:]:
            if a1 <= cur[1] + 1 and b1 <= cur[3] + 1 and b1 >= cur[2]:
                cur[1] = max(cur[1], a2)
                cur[3] = max(cur[3], b2)
            else:
                blocks.append(cur)
                cur = [a1, a2, b1, b2]
        blocks.append(cur)
        for a1, a2, b1, b2 in blocks:
            lines = min(a2 - a1, b2 - b1) + 1
            if lines >= min_lines:
                out.append(Finding("C6", "duplication_block", round(min(5.0, lines / 30), 3), [pa, pb], "fingerprint",
                                   {"lines": lines, "a": [a1, a2], "b": [b1, b2]}))
    return out
