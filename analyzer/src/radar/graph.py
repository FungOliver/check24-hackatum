"""Unit graph and graph-level problems (plan, "Dependency graph and cycles").

The unit graph is derived from the file graph: an edge between two units exists when any file of one depends on
any file of the other. Edges carry a type and a weight (number of file-level references). Problems are computed
the same way for every language, on this common graph:

C1 cycles                strongly connected components (Tarjan); the edges closing the cycle, lightest first,
                         with a greedy minimal cut so "the cheapest edge to cut" is explicit
C3 hubs                  very high fan-in and fan-out
C3 high coupling         efferent coupling far above the view's norm
C3 unstable foundations  a unit many depend on that itself depends on more volatile units (Martin's instability)
C2 forbidden directions  per-view rules ("frontend must not touch the database") and layer rules (no upward
                         dependencies; API must not reach persistence directly)
C8 change coupling       file pairs that change together without a static edge, when they cross units
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass, field

import networkx as nx

from .findings import Finding, percentile
from .partition import Partition
from .resolve import Edge, SnapFile


@dataclass
class UnitEdge:
    src: str
    dst: str
    weight: float = 0.0
    types: dict[str, float] = field(default_factory=dict)
    confidence: float = 0.0
    undirected: bool = False
    samples: list[list[str]] = field(default_factory=list)


@dataclass
class UnitGraph:
    edges: dict[tuple[str, str], UnitEdge]

    def directed(self, exclude: set[str] = frozenset()) -> nx.DiGraph:
        g = nx.DiGraph()
        for (a, b), e in self.edges.items():
            if not e.undirected and a not in exclude and b not in exclude:
                g.add_edge(a, b, weight=e.weight)
        return g


def feedback_arcs(g: nx.DiGraph) -> list[list]:
    """Edges to cut to make one strongly connected component acyclic: the back edges of a weighted
    Eades-Lin-Smyth ordering (repeatedly peel sinks and sources, otherwise take the node with the largest
    out-weight minus in-weight). Returned lightest first, so the cheapest edge to cut is on top."""
    h = g.copy()
    left: list[str] = []
    right: list[str] = []
    while h.number_of_nodes():
        changed = True
        while changed:
            changed = False
            for v in sorted(v for v in h if h.out_degree(v) == 0):
                right.insert(0, v)
                h.remove_node(v)
                changed = True
            for v in sorted(v for v in h if h.in_degree(v) == 0):
                left.append(v)
                h.remove_node(v)
                changed = True
        if not h.number_of_nodes():
            break
        delta = lambda v: (h.out_degree(v, weight="weight") - h.in_degree(v, weight="weight"), v)  # noqa: E731
        v = max(h, key=delta)
        left.append(v)
        h.remove_node(v)
    pos = {v: i for i, v in enumerate(left + right)}
    back = [[a, b, d["weight"]] for a, b, d in g.edges(data=True) if pos[a] > pos[b]]
    return sorted(back, key=lambda x: (x[2], x[0], x[1]))


def build_unit_graph(assignment: dict[str, str], edges: list[Edge], edge_types: list[str], min_conf: float = 0.0,
                     exclude: set[str] | frozenset = frozenset()) -> UnitGraph:
    """`exclude`: files left out of the structural graph (test and generated code, scored separately)."""
    out: dict[tuple[str, str], UnitEdge] = {}
    for e in edges:
        if e.type not in edge_types or e.confidence < min_conf or e.src in exclude or e.dst in exclude:
            continue
        a, b = assignment.get(e.src), assignment.get(e.dst)
        if a is None or b is None or a == b:
            continue
        ue = out.get((a, b))
        if ue is None:
            ue = out[(a, b)] = UnitEdge(a, b)
        ue.weight += e.weight
        ue.types[e.type] = ue.types.get(e.type, 0.0) + e.weight
        ue.confidence = max(ue.confidence, e.confidence)
        ue.undirected = ue.undirected or ("undirected" in e.detail and len(ue.types) == 1)
        if len(ue.samples) < 5:
            ue.samples.append([e.src, e.dst, e.type, e.detail])
    for ue in out.values():
        ue.weight = round(ue.weight, 3)
        ue.types = {k: round(v, 3) for k, v in sorted(ue.types.items())}
        if any(t != "shared_db" for t in ue.types):
            ue.undirected = False
    return UnitGraph(dict(sorted(out.items())))


def add_manual_edges(graph: UnitGraph, overrides: list[dict], uids: set[str]) -> None:
    """Explicit unit-level edges added by people (architect review), stored as overrides of kind 'edge'."""
    for o in overrides:
        if o["kind"] != "edge":
            continue
        p = o["payload"]
        a, b, t = p.get("from"), p.get("to"), p.get("type", "manual")
        if a not in uids or b not in uids or a == b:
            continue
        ue = graph.edges.get((a, b)) or UnitEdge(a, b)
        ue.weight = round(ue.weight + float(p.get("weight", 1)), 3)
        ue.types[t] = ue.types.get(t, 0.0) + float(p.get("weight", 1))
        ue.confidence = 1.0
        ue.samples.insert(0, ["(manual)", "(manual)", t, f"manual:{o.get('author', '')}: {o.get('reason', '')}"])
        graph.edges[(a, b)] = ue


def _sel(selector: str, uid: str, unit) -> bool:
    if selector in ("*", ""):
        return True
    k, _, v = selector.partition(":")
    if k == "kind":
        return unit is not None and unit.kind == v
    if k == "name":
        return unit is not None and re.fullmatch(v.replace("*", ".*"), unit.name) is not None
    if k == "uid":
        return uid == v
    if k == "layer":
        return unit is not None and unit.layer is not None and str(unit.layer) == v
    return False


def graph_findings(view: dict, part: Partition, graph: UnitGraph, assignment: dict[str, str],
                   file_level: list[Finding], files: dict[str, SnapFile]) -> list[Finding]:
    analysers = set(view.get("analysers", []))
    units = {u.uid: u for u in part.units}
    g = graph.directed(exclude={"unassigned"})
    out: list[Finding] = []

    if "cycles" in analysers:
        for comp in sorted((sorted(c) for c in nx.strongly_connected_components(g) if len(c) > 1), key=lambda c: c[0]):
            sub = g.subgraph(comp)
            inner = sorted(((a, b, d["weight"]) for a, b, d in sub.edges(data=True)), key=lambda x: (x[2], x[0], x[1]))
            cut = feedback_arcs(sub)
            n = len(comp)
            # every unit in a tangle pays; bigger and denser tangles pay more, but logarithmically
            severity = n * (1 + math.log10(1 + len(cut) / n))
            out.append(Finding("C1", "cycle", round(severity, 3), [], "scc", {
                "units": comp,
                "edges": [{"from": a, "to": b, "weight": w, "types": graph.edges[(a, b)].types,
                           "samples": graph.edges[(a, b)].samples[:3]} for a, b, w in inner][:400],
                "cut": cut,
                "cut_weight": round(sum(c[2] for c in cut), 3),
                "edge_count": len(inner),
            }, units=comp))

    nodes = [u for u in units if u != "unassigned"]
    fan_in = {u: (g.in_degree(u) if u in g else 0) for u in nodes}
    fan_out = {u: (g.out_degree(u) if u in g else 0) for u in nodes}
    if "hubs" in analysers and len(nodes) >= 4:
        ti = max(3.0, percentile(list(fan_in.values()), 0.8))
        to = max(3.0, percentile(list(fan_out.values()), 0.8))
        for u in nodes:
            if fan_in[u] >= ti and fan_out[u] >= to:
                out.append(Finding("C3", "hub", round((fan_in[u] / ti + fan_out[u] / to) / 2, 3), [], "fan-in/out",
                                   {"fan_in": fan_in[u], "fan_out": fan_out[u], "thresholds": [ti, to]}, units=[u]))
    if "coupling" in analysers and len(nodes) >= 4:
        t = max(4.0, percentile(list(fan_out.values()), 0.9))
        for u in nodes:
            if fan_out[u] > t:
                out.append(Finding("C3", "high_coupling", round(fan_out[u] / t, 3), [], "efferent-coupling",
                                   {"fan_out": fan_out[u], "threshold": t}, units=[u]))
    if "unstable_foundations" in analysers and len(nodes) >= 4:
        inst = {u: fan_out[u] / (fan_in[u] + fan_out[u]) if fan_in[u] + fan_out[u] else 0.0 for u in nodes}
        t = max(3.0, percentile(list(fan_in.values()), 0.75))
        for u in nodes:
            if fan_in[u] >= t:
                volatile = sorted(v for v in (g.successors(u) if u in g else []) if v in inst and inst[v] > inst[u] + 0.3)
                if len(volatile) >= 2:
                    out.append(Finding("C3", "unstable_foundation", round(len(volatile) / 2, 3), [], "instability",
                                       {"instability": round(inst[u], 3), "fan_in": fan_in[u], "volatile_deps":
                                        [{"uid": v, "instability": round(inst[v], 3)} for v in volatile]}, units=[u]))

    # forbidden directions: explicit rules + layer rules
    for rule in view.get("rules", []):
        types = set(rule.get("types") or [])
        for (a, b), e in graph.edges.items():
            if types and not (types & set(e.types)):
                continue
            if _sel(rule.get("from", ""), a, units.get(a)) and _sel(rule.get("to", ""), b, units.get(b)):
                out.append(Finding("C2", "forbidden_dependency", round(min(3.0, 1 + e.weight / 20), 3), [], "rules",
                                   {"rule": rule, "from": a, "to": b, "weight": e.weight, "samples": e.samples[:3]}, units=[a]))
    if view.get("layer_rules"):
        for (a, b), e in graph.edges.items():
            la, lb = getattr(units.get(a), "layer", None), getattr(units.get(b), "layer", None)
            if la is None or lb is None or e.undirected:
                continue
            if lb < la:
                why, sev = f"upward dependency: layer {la} -> layer {lb}", 1.0
            elif la == 0 and lb == 2:
                why, sev = "entry layer reaches persistence directly (skips the application layer)", 0.5
            else:
                continue
            out.append(Finding("C2", "layer_violation", round(sev * min(3.0, 1 + e.weight / 20), 3), [], "layers",
                               {"from": a, "to": b, "why": why, "weight": e.weight, "samples": e.samples[:3]}, units=[a]))

    if "change_coupling" in analysers:
        for f in file_level:
            if f.kind != "change_coupling_pair":
                continue
            a, b = (assignment.get(p) for p in f.files)
            if a and b and a != b and "unassigned" not in (a, b):
                out.append(Finding("C8", "change_coupling", f.severity, list(f.files), "git", dict(f.detail), units=sorted({a, b})))
    return out
