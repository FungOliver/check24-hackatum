"""Stage 3: coupling metrics between files and the weighted graph the clustering runs on.

- static: import edges from each language plugin's resolver (+ framework plugin edges), undirected per pair;
- co-change: pairs changed together in at least MIN_SHARED commits (bots and commits with > MAX_FILES source files
  skipped), strength = shared / min(changes of either file);
- graph weight = W_IMPORT * import + W_COCHANGE * co-change, edges of hub files (most imported 1 %) damped by
  1 / log2(2 + fan-in), so ubiquitous types such as `User` do not glue every domain together; every edge also
  carries `shared` (commits);
- reach = the same without imports into a published API surface (files tagged "api-surface", imports by package
  name, paths such as api/, spi/, dto/, index.ts). Clustering uses weight; the detectors use reach, because using
  another module's public API is coupling by design, reaching into its internals is not.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import networkx as nx

from .. import plugins
from ..core import API_SURFACE

W_IMPORT, W_COCHANGE = 0.6, 0.4
MAX_FILES = 40
MIN_SHARED = 3
HUB_FRACTION = 0.01
BOT = re.compile(r"\[bot\]|\bbot\b|dependabot|renovate|github-actions|jenkins|semantic-release", re.I)


@dataclass
class CoChange:
    pairs: dict[tuple[str, str], float]  # shared / min(changes of either file)
    shared: dict[tuple[str, str], int]
    changes: Counter  # commits per file in the window
    commits: list  # Commit objects used, newest first
    window: dict = field(default_factory=dict)


def _pair(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a < b else (b, a)


def cochange(commits, files: set[str]) -> CoChange:
    """Co-change of `files` in the human commits (`commits` is newest first)."""
    human = [c for c in commits if not (BOT.search(c.author) or BOT.search(c.email))]
    used, changes, shared = [], Counter(), Counter()
    skipped = Counter()
    for c in human:
        touched = sorted({p for p in c.files if p in files})
        if not touched:
            continue
        if len(touched) > MAX_FILES:
            skipped["large"] += 1
            continue
        used.append(c)
        changes.update(touched)
        for i, a in enumerate(touched):
            for b in touched[i + 1 :]:
                shared[(a, b)] += 1
    keep = {k: v for k, v in shared.items() if v >= MIN_SHARED}
    pairs = {k: v / min(changes[k[0]], changes[k[1]]) for k, v in keep.items()}
    window = {"human_commits": len(human), "used_commits": len(used), "skipped": dict(skipped),
              "since": human[-1].date if human else 0}
    return CoChange(pairs, keep, changes, used, window)


def commits_for(cc: CoChange, a: str, b: str, limit: int = 3) -> list[dict]:
    out = []
    for c in cc.commits:
        if a in c.files and b in c.files:
            out.append({"sha": c.sha, "date": c.date, "subject": c.subject})
            if len(out) >= limit:
                break
    return out


def resolve_edges(facts: dict, aux: dict[str, str], only: list[str] | None, log=None) -> list:
    """Import edges between the given files: each language plugin's resolver, then the framework plugins' edges."""
    langs, fws = plugins.load(only)
    edges: list = []
    for lp in langs:
        mine = {p: f for p, f in facts.items() if f.lang == lp.name}
        if mine:
            n = len(edges)
            edges += [e for e in lp.resolve(mine, aux) if e.dst in facts and e.src != e.dst]
            if log:
                log(f"[couple] {lp.name}: {len(edges) - n} import edges")
    for fw in fws:
        edges += [e for e in fw.edges(facts) if e.src in facts and e.dst in facts]
    return edges


def run(ctx) -> None:
    ctx.edges += resolve_edges(ctx.facts, ctx.aux, ctx.plugins, ctx.log)

    imports: dict[tuple[str, str], float] = defaultdict(float)
    reach_in: dict[tuple[str, str], float] = defaultdict(float)
    importers: dict[str, set[str]] = defaultdict(set)
    for e in ctx.edges:
        k = _pair(e.src, e.dst)
        imports[k] = max(imports[k], min(1.0, e.weight))
        importers[e.dst].add(e.src)
        if e.kind not in ("public", "type") and "api-surface" not in ctx.facts[e.dst].tags and not API_SURFACE.search(e.dst):
            reach_in[k] = max(reach_in[k], min(1.0, e.weight))
    ctx.imports = dict(imports)
    ctx.fan_in = {p: len(s) for p, s in importers.items()}
    ctx.cochange = cochange(ctx.commits, set(ctx.facts))

    ranked = sorted(ctx.fan_in.values(), reverse=True)
    cut = ranked[max(0, int(len(ctx.facts) * HUB_FRACTION) - 1)] if ranked else 0
    ctx.hubs = {p for p, n in ctx.fan_in.items() if n >= max(cut, 20)}
    damp = {p: 1 / math.log2(2 + ctx.fan_in[p]) for p in ctx.hubs}
    g = nx.Graph()
    g.add_nodes_from(sorted(ctx.facts))
    for a, b in sorted(set(ctx.imports) | set(ctx.cochange.pairs)):
        imp, cc = ctx.imports.get((a, b), 0.0), ctx.cochange.pairs.get((a, b), 0.0)
        d = damp.get(a, 1.0) * damp.get(b, 1.0)
        w = (W_IMPORT * imp + W_COCHANGE * cc) * d
        if w > 0:
            g.add_edge(a, b, weight=w, reach=(W_IMPORT * reach_in.get((a, b), 0.0) + W_COCHANGE * cc) * d, imp=imp, cc=cc,
                       reach_imp=reach_in.get((a, b), 0.0), shared=ctx.cochange.shared.get((a, b), 0))
    ctx.graph = g
    ctx.log(f"[couple] {len(ctx.imports)} import pairs ({len(reach_in)} into internals), {len(ctx.cochange.pairs)} co-change pairs "
            f"({len(ctx.cochange.commits)} of {ctx.cochange.window.get('human_commits', 0)} human commits), {len(ctx.hubs)} hubs damped")
