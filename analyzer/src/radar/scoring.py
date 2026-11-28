"""Scoring (plan, "Scoring: absolute and relative").

    P_u = sum_c  w_c * s_{u,c}            absolute: total penalty points (how much structural debt sits there)
    R_u = P_u / (KLOC_u + k)              relative: penalty per 1,000 lines (how dense the debt is)

- KLOC counts non-comment lines of source code, multiplied by a per-language line factor (fairness across
  languages: Java needs more lines than Python for the same logic). k (default 2) keeps tiny units off the top.
- Cross-unit problems (cycles, change coupling, cross-unit duplication) are split equally across the units
  involved; hubs, coupling and rule violations count fully against their own unit.
- Findings are counted once at the finest level and rolled up: a unit's score includes the graph problems of its
  child view (e.g. a cycle between the parts of a service), never twice.
- Test and generated code get separate sub-scores and never enter the main score.
- Rank 1 = least structural debt; the highest rank (N of N) is the unit that needs the most attention.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from .extract import FAMILY
from .findings import Finding
from .resolve import SnapFile


@dataclass
class UnitScore:
    uid: str
    absolute: float = 0.0
    relative: float = 0.0
    kloc: float = 0.0
    kloc_eff: float = 0.0
    categories: dict[str, float] = field(default_factory=dict)
    kinds: dict[str, float] = field(default_factory=dict)
    test: dict = field(default_factory=dict)
    generated: dict = field(default_factory=dict)
    langs: dict[str, float] = field(default_factory=dict)
    rank_abs: int | None = None
    rank_rel: int | None = None


def _points(weights: dict[str, float], f: Finding) -> float:
    return weights.get(f.kind, weights.get(f.category, 1.0)) * f.severity


def score_units(scoring: dict, uids: list[str], files: dict[str, SnapFile], assignment: dict[str, str],
                file_level: list[Finding], graph_level: list[Finding], rolled_up: dict[str, list[Finding]] | None = None) -> dict[str, UnitScore]:
    weights = scoring.get("weights", {})
    k = float(scoring.get("k", 2))
    norm = scoring.get("normalisation", {})
    factors = norm.get("factors", {}) if norm.get("mode", "line_factor") == "line_factor" else {}
    scores = {u: UnitScore(u) for u in uids}
    test_pts: dict[str, float] = defaultdict(float)
    test_kloc: dict[str, float] = defaultdict(float)
    gen_kloc: dict[str, float] = defaultdict(float)
    gen_files: dict[str, int] = defaultdict(int)

    for p, f in files.items():
        u = assignment.get(p)
        if u not in scores or f.role != "code":
            continue
        if f.kind == "source":
            fam = FAMILY.get(f.lang, f.lang)
            s = scores[u]
            s.kloc += f.ncloc / 1000
            s.kloc_eff += f.ncloc * float(factors.get(fam, 1.0)) / 1000
            s.langs[fam] = s.langs.get(fam, 0.0) + f.ncloc / 1000
        elif f.kind == "test":
            test_kloc[u] += f.ncloc / 1000
        elif f.kind == "generated":
            gen_kloc[u] += f.ncloc / 1000
            gen_files[u] += 1

    def add(u: str, f: Finding, pts: float):
        if u not in scores or pts <= 0:
            return
        if scores[u].kloc == 0 and test_kloc[u] > 0:  # a unit of test code only: its problems belong to the test sub-score
            test_pts[u] += pts
            return
        s = scores[u]
        s.absolute += pts
        s.categories[f.category] = s.categories.get(f.category, 0.0) + pts
        s.kinds[f.kind] = s.kinds.get(f.kind, 0.0) + pts

    for f in file_level:
        if f.kind == "change_coupling_pair":
            continue  # only counted where it crosses units (graph level)
        pts = _points(weights, f)
        owners = [o for o in (assignment.get(p) for p in f.files) if o]
        if not owners:
            continue
        share = pts / len(f.files)  # a block copied between two units counts half for each
        is_test = f.detail.get("test")
        for o in owners:
            if is_test:
                test_pts[o] += share
            else:
                add(o, f, share)

    for f in list(graph_level) + [x for lst in (rolled_up or {}).values() for x in lst]:
        pts = _points(weights, f)
        involved = [u for u in (f.units or []) if u in scores]
        if not involved:
            continue
        if f.kind in ("cycle", "change_coupling"):
            for u in involved:
                add(u, f, pts / len(involved))
        else:
            add(involved[0], f, pts)

    for u, s in scores.items():
        s.absolute = round(s.absolute, 3)
        s.relative = round(s.absolute / (s.kloc_eff + k), 3)
        s.kloc = round(s.kloc, 3)
        s.kloc_eff = round(s.kloc_eff, 3)
        s.categories = {c: round(v, 3) for c, v in sorted(s.categories.items())}
        s.kinds = {c: round(v, 3) for c, v in sorted(s.kinds.items())}
        s.langs = {c: round(v, 3) for c, v in sorted(s.langs.items())}
        s.test = {"kloc": round(test_kloc[u], 3), "absolute": round(test_pts[u], 3),
                  "relative": round(test_pts[u] / (test_kloc[u] + k), 3)}
        s.generated = {"kloc": round(gen_kloc[u], 3), "files": gen_files[u],
                       "share": round(gen_kloc[u] / (gen_kloc[u] + s.kloc), 3) if gen_kloc[u] + s.kloc else 0.0}

    ranked = [u for u in scores if u != "unassigned" and (scores[u].kloc > 0 or scores[u].absolute > 0)]
    for key, attr in (("absolute", "rank_abs"), ("relative", "rank_rel")):
        order = sorted(ranked, key=lambda u: (getattr(scores[u], key), u))
        for i, u in enumerate(order, 1):
            setattr(scores[u], attr, i)
    return scores
