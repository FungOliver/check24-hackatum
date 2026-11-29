"""Deterministic findings. Three categories: hotspot, tangle (cycle / upward / boundary / layer), hidden coupling.

Every finding carries the files it involves (for the pain score), facts (numbers) and evidence (file + line range).
"""

from __future__ import annotations

import hashlib
import posixpath
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import networkx as nx

from .config import RepoConfig
from .history import History
from .model import Model
from .parse.resolve import Edge

MAX_EVIDENCE = 8
HOTSPOT_CANDIDATES = 60

SEVERITY = {"cycle": 1.0, "upward": 1.0, "boundary": 0.8, "layer": 0.6}
CATEGORY = {"hotspot": "hotspot", "cycle": "tangle", "upward": "tangle", "boundary": "tangle", "layer": "tangle",
            "hidden_coupling": "hidden_coupling"}


@dataclass
class Evidence:
    file: str
    start: int
    end: int
    note: str


@dataclass
class Finding:
    kind: str
    key: str  # issue grouping key
    title: str
    severity: float
    files: list[str]
    modules: list[str]
    edges: list[tuple[str, str]] = field(default_factory=list)  # module edges involved
    facts: dict = field(default_factory=dict)
    evidence: list[Evidence] = field(default_factory=list)
    pain_mode: str = "any"  # any: commits touching any of `files`; both: commits touching all of them

    def commit_ids(self, model: Model) -> frozenset[int]:
        sets = [model.files[p].commit_ids for p in self.files]
        if not sets:
            return frozenset()
        return frozenset.intersection(*sets) if self.pain_mode == "both" else frozenset().union(*sets)

    @property
    def category(self) -> str:
        return CATEGORY[self.kind]

    @property
    def id(self) -> str:
        raw = f"{self.kind}|{self.key}|{'|'.join(self.files[:50])}|{self.edges}"
        return hashlib.sha1(raw.encode()).hexdigest()[:10]


def pair_key(a: str, b: str) -> str:
    return "modules:" + "|".join(sorted((a, b)))


def short(path: str) -> str:
    """parent/file name: unambiguous enough for titles (two app.py files stay distinguishable)."""
    parent = posixpath.basename(posixpath.dirname(path))
    return f"{parent}/{posixpath.basename(path)}" if parent else posixpath.basename(path)


def percentiles(values: dict[str, float]) -> dict[str, float]:
    """Mid-rank percentile in [0, 1]; ties share a value (deterministic)."""
    ordered = sorted(values.values())
    n = len(ordered)
    out = {}
    from bisect import bisect_left, bisect_right

    for k, v in values.items():
        lo, hi = bisect_left(ordered, v), bisect_right(ordered, v)
        out[k] = round((lo + (hi - lo) / 2) / n, 4) if n else 0.0
    return out


def _ref_evidence(model: Model, refs: list[Edge], note_fmt: str) -> list[Evidence]:
    ordered = sorted(refs, key=lambda e: (-model.files[e.src].commits, e.src, e.line, e.dst))
    out, seen = [], set()
    for e in ordered:
        if (e.src, e.line) in seen:
            continue
        seen.add((e.src, e.line))
        out.append(Evidence(e.src, e.line, e.line, note_fmt.format(dst=short(e.dst), src=short(e.src))))
        if len(out) >= MAX_EVIDENCE:
            break
    return out


def _ref_files(refs: list[Edge]) -> list[str]:
    """Files that hold the offending references, i.e. the code you would change to fix the problem."""
    return sorted({e.src for e in refs})


# ---------------------------------------------------------------- hotspots


def hotspots(model: Model) -> list[Finding]:
    files = model.files
    pc = percentiles({p: f.commits for p, f in files.items()})
    pd = percentiles({p: f.decisions for p, f in files.items()})
    cands = [p for p, f in files.items() if f.commits >= 2 and f.decisions >= 1]
    cands.sort(key=lambda p: (-(pc[p] * pd[p]), -files[p].commits, p))
    out = []
    for p in cands[:HOTSPOT_CANDIDATES]:
        f = files[p]
        top_fns = sorted((fn for fn in f.functions if fn.ccn >= 5), key=lambda fn: (-fn.ccn, fn.start))[:3]
        out.append(
            Finding(
                kind="hotspot",
                key=f"file:{p}",
                title=f"{short(p)} changed in {f.commits} commits ({f.bugfixes} bug fixes) and has "
                f"{f.decisions} decision points",
                severity=pd[p],
                files=[p],
                modules=[f.module],
                facts={
                    "commits": f.commits,
                    "bugfix_commits": f.bugfixes,
                    "ai_commits": f.ai_commits,
                    "authors": f.authors,
                    "top_author_share": f.top_author_share,
                    "loc": f.loc,
                    "decision_points": f.decisions,
                    "max_ccn": f.max_ccn,
                    "commit_percentile": pc[p],
                    "complexity_percentile": pd[p],
                },
                evidence=[Evidence(p, fn.start, fn.end, f"{fn.name}: cyclomatic complexity {fn.ccn}") for fn in top_fns],
            )
        )
    return out


# ---------------------------------------------------------------- tangles


def cycles(model: Model) -> tuple[list[Finding], set[tuple[str, str]], set[tuple[str, str]], dict]:
    """Mutual module dependencies (A ⇄ B). The lighter direction is the proposed cut.

    In a dense graph nearly every module sits in one big cycle; listing a feedback arc set would produce hundreds of
    edges. Mutual pairs are the actionable unit: each says exactly which references to remove. The big cycle is
    reported once, as a summary fact.
    """
    findings: list[Finding] = []
    cycle_edges: set[tuple[str, str]] = set()
    cut_edges: set[tuple[str, str]] = set()
    summary: dict[str, dict] = {}
    for side in sorted({m.side for m in model.modules.values()} - {"other"}):
        g = nx.DiGraph()
        g.add_nodes_from(model.side_modules(side))
        for (a, b), me in model.module_edges.items():
            if model.modules[a].side == side and model.modules[b].side == side:
                g.add_edge(a, b, weight=me.weight)
        sccs = [sorted(c) for c in nx.strongly_connected_components(g) if len(c) > 1]
        for scc in sccs:
            cycle_edges |= set(g.subgraph(scc).edges())
        mutual = sorted((a, b) for a, b in g.edges() if a < b and g.has_edge(b, a))
        summary[side] = {
            "modules": g.number_of_nodes(),
            "module_dependencies": g.number_of_edges(),
            "largest_cycle": max((len(c) for c in sccs), default=0),
            "largest_cycle_modules": max(sccs, key=len) if sccs else [],
            "mutual_pairs": len(mutual),
        }
        for a, b in mutual:
            wab, wba = g[a][b]["weight"], g[b][a]["weight"]
            s, t = (a, b) if wab <= wba else (b, a)
            light, heavy = min(wab, wba), max(wab, wba)
            cut_edges.add((s, t))
            refs = model.module_edges[(s, t)].refs
            findings.append(
                Finding(
                    kind="cycle",
                    key=pair_key(a, b),
                    title=f"{s} and {t} depend on each other; removing the {light} reference(s) {s} → {t} breaks the cycle",
                    severity=SEVERITY["cycle"],
                    files=_ref_files(refs),
                    modules=[a, b],
                    edges=[(s, t), (t, s)],
                    facts={
                        "refs_to_cut": light,
                        "refs_other_direction": heavy,
                        "cut": f"{s} → {t}",
                        "suggestion": f"move or invert the {light} reference(s) from {s} to {t}",
                    },
                    evidence=_ref_evidence(model, refs, "depends on {dst}"),
                )
            )
    return findings, cycle_edges, cut_edges, summary


def upward(model: Model) -> list[Finding]:
    out = []
    for (a, b), me in model.module_edges.items():
        ma, mb = model.modules[a], model.modules[b]
        if ma.side == mb.side and ma.foundation and not mb.foundation:
            out.append(
                Finding(
                    kind="upward",
                    key=pair_key(a, b),
                    title=f"Foundation module {a} depends on feature module {b} ({me.weight} refs)",
                    severity=SEVERITY["upward"],
                    files=_ref_files(me.refs),
                    modules=sorted({a, b}),
                    edges=[(a, b)],
                    facts={"refs": me.weight, "foundation": a},
                    evidence=_ref_evidence(model, me.refs, "foundation code depends on {dst}"),
                )
            )
    return out


def boundary(model: Model, cfg: RepoConfig) -> list[Finding]:
    """Cross-module references that bypass a module's public surface.

    Two generic conventions: (1) another module's internal/impl code (Python: _private modules) is off limits;
    (2) where several modules expose an `api` facade package, only the facade and data-type packages are public.
    Foundation modules are exempt as targets (shared kernel).
    """
    rule = cfg.boundary
    api_modules: dict[str, int] = defaultdict(int)
    for m in model.modules.values():
        if m.has_api:
            api_modules[m.side] += 1
    out = []
    for (a, b), me in model.module_edges.items():
        ma, mb = model.modules[a], model.modules[b]
        if ma.side != mb.side or ma.side == "other":
            continue
        if rule.applies_to_side and ma.side != rule.applies_to_side:
            continue
        if mb.foundation or mb.name in rule.exempt_modules:
            continue
        facade = (
            rule.require_package is not None
            and mb.has_api
            and api_modules[mb.side] >= rule.min_modules_with_api
            and rule.public_packages
        )
        bad = [
            e
            for e in me.refs
            if model.files[e.dst].internal or (facade and model.files[e.dst].sub not in rule.public_packages)
        ]
        if not bad:
            continue
        pkgs = Counter(
            ("internal" if model.files[e.dst].internal else model.files[e.dst].sub) or "(module root)" for e in bad
        )
        pkg_text = ", ".join(f"{k} ×{v}" for k, v in sorted(pkgs.items(), key=lambda kv: (-kv[1], kv[0])))
        public = "/".join(rule.public_packages) if facade else "its public code"
        if facade:
            rule_text = f"{b} exposes an api package; only {', '.join(rule.public_packages)} should be used from outside"
        else:
            rule_text = f"{b}'s internal/impl code should only be used inside {b}"
        out.append(
            Finding(
                kind="boundary",
                key=pair_key(a, b),
                title=f"{a} reaches into {b} internals ({len(bad)} refs outside {public})",
                severity=SEVERITY["boundary"],
                files=_ref_files(bad),
                modules=sorted({a, b}),
                edges=[(a, b)],
                facts={
                    "refs": len(bad),
                    "target_packages": dict(sorted(pkgs.items())),
                    "target_enforced": mb.enforced,
                    "rule": rule_text,
                    "note": (
                        f"{b} is guarded by the repository's own architecture test, so these references must be on "
                        "its ignore list"
                        if mb.enforced
                        else ""
                    ),
                    "by_package": pkg_text,
                },
                evidence=_ref_evidence(model, bad, "uses internal {dst}"),
            )
        )
    return out


def layers(model: Model, cfg: RepoConfig) -> list[Finding]:
    """References from a lower layer to a higher one (e.g. repository -> service), on sides that use layer names."""
    groups: dict[tuple[str, str], list[Edge]] = defaultdict(list)
    for e in model.file_edges:
        fs, fd = model.files[e.src], model.files[e.dst]
        order = model.layer_order.get(fs.side)
        if not order or fs.side != fd.side or fs.layer is None or fd.layer is None:
            continue
        rank = {name: i for i, name in enumerate(order)}
        if rank[fs.layer] > rank[fd.layer]:
            groups[(fs.module, fd.module)].append(e)
    out = []
    for (a, b), refs in sorted(groups.items()):
        kinds = Counter(f"{model.files[e.src].layer}→{model.files[e.dst].layer}" for e in refs)
        where = a if a == b else f"{a} → {b}"
        order = model.layer_order[model.files[refs[0].src].side]
        out.append(
            Finding(
                kind="layer",
                key=pair_key(a, b),
                title=f"Layering inverted in {where}: {len(refs)} refs from lower to higher layers",
                severity=SEVERITY["layer"],
                files=_ref_files(refs),
                modules=sorted({a, b}),
                edges=[(a, b)] if a != b else [],
                facts={
                    "refs": len(refs),
                    "by_direction": dict(sorted(kinds.items())),
                    "layer_order": " → ".join(order),
                },
                evidence=_ref_evidence(model, refs, "lower layer depends on {dst}"),
            )
        )
    return out


# ---------------------------------------------------------------- hidden coupling


def hidden_coupling(model: Model, hist: History, cfg: RepoConfig) -> list[Finding]:
    neigh: dict[str, set[str]] = defaultdict(set)
    for e in model.file_edges:
        neigh[e.src].add(e.dst)
        neigh[e.dst].add(e.src)
    out = []
    for (a, b), n in sorted(hist.cochange.items()):
        if n < cfg.min_cochange or a not in model.files or b not in model.files:
            continue
        fa, fb = model.files[a], model.files[b]
        if fa.module == fb.module or "other" in (fa.side, fb.side):
            continue
        conf = n / max(1, min(fa.commits, fb.commits))
        if conf < cfg.min_cochange_confidence:
            continue
        if b in neigh[a]:
            continue  # a direct dependency explains the co-change
        cross_stack = fa.side != fb.side
        ev = []
        for f in (fa, fb):
            t = next((t for t in f.types if t.top_level), None)
            ev.append(Evidence(f.path, t.start if t else 1, t.end if t else min(f.loc, 40) or 1, f"changed together {n}×"))
        how = "across server and client" if cross_stack else "without a direct dependency"
        out.append(
            Finding(
                kind="hidden_coupling",
                key=pair_key(fa.module, fb.module),
                title=f"{short(a)} and {short(b)} changed together in {n} commits {how}",
                severity=round(min(conf, 1.0), 3),
                files=[a, b],
                modules=sorted({fa.module, fb.module}),
                facts={
                    "cochanges": n,
                    "confidence": round(conf, 3),
                    "commits_a": fa.commits,
                    "commits_b": fb.commits,
                    "cross_stack": cross_stack,
                },
                evidence=ev,
                pain_mode="both",
            )
        )
    return out


def all_findings(model: Model, hist: History, cfg: RepoConfig) -> tuple[list[Finding], dict]:
    cyc, cycle_edges, cut_edges, summary = cycles(model)
    findings = hotspots(model) + cyc + upward(model) + boundary(model, cfg) + layers(model, cfg)
    findings += hidden_coupling(model, hist, cfg)
    for f in findings:
        f.facts = {k: v for k, v in f.facts.items() if v not in ("", None)}
    flags = {"cycle_edges": cycle_edges, "cut_edges": cut_edges, "architecture": summary}
    return findings, flags
