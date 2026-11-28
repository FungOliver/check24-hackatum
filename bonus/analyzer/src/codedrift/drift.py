"""Architectural drift comparison between Before (pre-March 2025) and After snapshots.

Separates genuine net-new architectural risk from pre-existing coupling exposed when monoliths are
modularized (restructuring), healthy cleanups, and clean dependency growth.
"""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .parse import Edge
from .snapshot import Finding, SnapshotAnalysis
from .transition import TransitionHistory


def _module_pain(a: SnapshotAnalysis) -> dict[str, float]:
    pain: dict[str, float] = defaultdict(float)
    for i in a.issues:
        if not i.files:
            continue
        share = Counter(a.model.files[p].module for p in i.files)
        for mod, n in share.items():
            pain[mod] += i.pain * n / len(i.files)
    return {k: round(v, 2) for k, v in pain.items()}


def _permalink(url: str, sha: str, path: str, start: int | None = None, end: int | None = None) -> str:
    out = f"{url}/blob/{sha}/{path}"
    if start:
        out += f"#L{start}" + (f"-L{end}" if end and end != start else "")
    return out


# ---------------------------------------------------------------- Provenance & Split Detection


@dataclass
class ProvenanceContext:
    before_file_edges: set[tuple[str, str]]
    extracted_from: dict[str, str]  # newly added after_module -> dominant before_module

    def classify_refs(self, refs: list[Edge], before: SnapshotAnalysis, transition: TransitionHistory) -> dict[str, int]:
        exposed_by_split = 0
        preexisting_cross = 0
        net_new = 0
        for e in refs:
            bs = transition.after_to_before.get(e.src)
            bd = transition.after_to_before.get(e.dst)
            if bs and bd and (bs, bd) in self.before_file_edges:
                if before.model.files[bs].module == before.model.files[bd].module:
                    exposed_by_split += 1
                else:
                    preexisting_cross += 1
            else:
                net_new += 1
        return {
            "total": len(refs),
            "net_new": net_new,
            "exposed_by_split": exposed_by_split,
            "preexisting": preexisting_cross,
        }

    def is_split_pair(self, a: str, b: str) -> bool:
        ea = self.extracted_from.get(a)
        eb = self.extracted_from.get(b)
        return ea == b or eb == a or (ea is not None and ea == eb)


def build_provenance_context(
    before: SnapshotAnalysis,
    after: SnapshotAnalysis,
    transition: TransitionHistory,
) -> ProvenanceContext:
    before_file_edges = {(e.src, e.dst) for e in before.model.file_edges}
    extracted_from: dict[str, str] = {}
    for mid, am in after.model.modules.items():
        if am.side == "other" or mid in before.model.modules:
            continue
        lineage = transition.module_lineage.get(mid, {})
        inherited = sum(lineage.values())
        if not am.files or inherited / len(am.files) < 0.30:
            continue
        top_before, top_cnt = max(lineage.items(), key=lambda kv: (kv[1], kv[0]))
        if top_cnt / inherited >= 0.45:
            extracted_from[mid] = top_before
    return ProvenanceContext(before_file_edges=before_file_edges, extracted_from=extracted_from)


# ---------------------------------------------------------------- Normalized Scorecard


def _boundary_stats(a: SnapshotAnalysis, target_subset: set[str] | None = None) -> tuple[int, int, float]:
    """Return (violation_refs, total_api_guarded_external_refs, compliance_rate)."""
    rule = a.cfg.boundary
    if not rule.public_packages:
        return 0, 0, 1.0
    bad_refs = 0
    total_refs = 0
    for (_src_mod, dst_mod), me in a.model.module_edges.items():
        if target_subset is not None and dst_mod not in target_subset:
            continue
        ma, mb = a.model.modules[me.source], a.model.modules[me.target]
        if rule.applies_to_side and (ma.side != rule.applies_to_side or mb.side != rule.applies_to_side):
            continue
        if mb.name in rule.exempt_modules or (rule.require_package and not mb.has_api):
            continue
        total_refs += me.weight
        bad_refs += sum(1 for e in me.refs if a.model.files[e.dst].sub not in rule.public_packages)
    compliance = round((total_refs - bad_refs) / total_refs, 4) if total_refs else 1.0
    return bad_refs, total_refs, compliance


def _applicable_api_counts(a: SnapshotAnalysis) -> tuple[int, int, float]:
    rule = a.cfg.boundary
    if not rule.public_packages:
        return 0, 0, 0.0
    mods = [
        m
        for m in a.model.modules.values()
        if m.side != "other"
        and (not rule.applies_to_side or m.side == rule.applies_to_side)
        and m.name not in rule.exempt_modules
    ]
    guarded = sum(1 for m in mods if m.has_api)
    share = round(guarded / len(mods), 4) if mods else 0.0
    return guarded, len(mods), share


def _snapshot_metrics(a: SnapshotAnalysis, comparable_api_mods: set[str]) -> dict:
    files = a.model.files.values()
    loc = sum(f.loc for f in files)
    kloc = max(loc / 1000.0, 0.001)
    hundred_kloc = max(loc / 100_000.0, 0.0001)

    total_decisions = sum(f.decisions for f in files)
    all_fns = [fn for f in files for fn in f.functions]
    high_ccn_fns = sum(1 for fn in all_fns if fn.ccn >= 15)

    arch = a.flags["architecture"]
    total_arch_mods = sum(s["modules"] for s in arch.values())
    total_cycle_mods = sum(s["largest_cycle"] for s in arch.values())
    mutual_pairs = sum(s["mutual_pairs"] for s in arch.values())

    comp_boundary_refs, _comp_tot, _ = _boundary_stats(a, comparable_api_mods)
    all_boundary_refs, _all_tot, api_compliance = _boundary_stats(a, None)
    api_guarded, _api_total, api_guarded_share = _applicable_api_counts(a)

    layer_refs = sum(f.facts.get("refs", 0) for f in a.findings if f.kind == "layer")
    upward_refs = sum(f.facts.get("refs", 0) for f in a.findings if f.kind == "upward")

    commits = len(a.history.commits)
    bugfixes = sum(1 for c in a.history.commits if c.bugfix)
    ai_commits = sum(1 for c in a.history.commits if c.ai)
    top10_pain = sum(i.pain for i in a.issues[:10])

    return {
        "loc": loc,
        "files": len(a.model.files),
        "modules": len([m for m in a.model.modules.values() if m.side != "other"]),
        "commits_12m": commits,
        "bugfix_commits_12m": bugfixes,
        "ai_commits_12m": ai_commits,
        "file_edges_per_kloc": round(len(a.model.file_edges) / kloc, 2),
        "largest_cycle_share": round(total_cycle_mods / total_arch_mods, 4) if total_arch_mods else 0.0,
        "mutual_pairs": mutual_pairs,
        "mutual_pairs_per_10_modules": round(mutual_pairs * 10.0 / total_arch_mods, 2) if total_arch_mods else 0.0,
        "api_guarded_modules": api_guarded,
        "api_guarded_share": api_guarded_share,
        "api_compliance_rate": api_compliance,
        "comparable_boundary_refs_per_100kloc": round(comp_boundary_refs / hundred_kloc, 2),
        "boundary_refs_per_100kloc": round(all_boundary_refs / hundred_kloc, 2),
        "layer_refs_per_100kloc": round(layer_refs / hundred_kloc, 2),
        "upward_refs_per_100kloc": round(upward_refs / hundred_kloc, 2),
        "decisions_per_kloc": round(total_decisions / kloc, 2),
        "high_ccn_fn_rate": round(high_ccn_fns / len(all_fns), 4) if all_fns else 0.0,
        "bugfix_rate": round(bugfixes / commits, 4) if commits else 0.0,
        "top10_pain_per_100_commits": round(top10_pain * 100.0 / commits, 2) if commits else 0.0,
    }


def compute_scorecard(before: SnapshotAnalysis, after: SnapshotAnalysis) -> dict:
    has_boundary_rule = bool(after.cfg.boundary.public_packages)
    comp_api_mods = {m.id for m in before.model.modules.values() if m.has_api} & {
        m.id for m in after.model.modules.values() if m.has_api
    }

    bm = _snapshot_metrics(before, comp_api_mods)
    am = _snapshot_metrics(after, comp_api_mods)

    specs: list[tuple[str, str, str, str, float, bool]] = [
        ("file_edges_per_kloc", "File coupling / KLOC", "num", "lower_better", 0.2, True),
        ("upward_refs_per_100kloc", "Foundation → feature / 100 KLOC", "num", "lower_better", 0.2, True),
        (
            "api_guarded_share" if has_boundary_rule else "mutual_pairs_per_10_modules",
            "API-guarded modules" if has_boundary_rule else "Mutual cycles / 10 modules",
            "pct" if has_boundary_rule else "num",
            "higher_better" if has_boundary_rule else "lower_better",
            0.01 if has_boundary_rule else 0.05,
            True,
        ),
        ("bugfix_rate", "Bugfix commit share", "pct", "lower_better", 0.005, True),
        ("largest_cycle_share", "Modules in largest cycle", "pct", "lower_better", 0.01, False),
    ]
    if has_boundary_rule:
        specs += [
            ("api_guarded_modules", "Modules with public api/ package", "count", "higher_better", 0.5, False),
            ("api_compliance_rate", "Public API compliance (external refs)", "pct", "higher_better", 0.005, False),
            (
                "comparable_boundary_refs_per_100kloc",
                "Boundary leaks (comparable modules) / 100 KLOC",
                "num",
                "lower_better",
                0.5,
                False,
            ),
            ("mutual_pairs_per_10_modules", "Mutual cycles / 10 modules", "num", "lower_better", 0.05, False),
        ]
    specs += [
        ("layer_refs_per_100kloc", "Layering violations / 100 KLOC", "num", "lower_better", 0.5, False),
        ("decisions_per_kloc", "Decision density / KLOC", "num", "lower_better", 0.5, False),
        ("high_ccn_fn_rate", "High-complexity functions (CCN≥15)", "pct", "lower_better", 0.002, False),
        ("top10_pain_per_100_commits", "Top-10 issue pain / 100 commits", "num", "lower_better", 0.5, False),
        ("loc", "Codebase LOC", "count", "neutral", 0.05, False),
        ("files", "In-scope files", "count", "neutral", 0.05, False),
        ("modules", "Architecture modules", "count", "neutral", 0.05, False),
        ("commits_12m", "Commits (12m window)", "count", "neutral", 0.05, False),
    ]

    metrics = []
    for key, label, fmt, pref, tol, featured in specs:
        bv, av = bm[key], am[key]
        delta = round(av - bv, 4)
        pct_change = round((av - bv) / bv, 4) if bv else None
        if pref == "neutral" or abs(delta) <= tol:
            direction = "neutral"
        elif pref == "lower_better":
            direction = "improved" if delta < 0 else "regressed"
        else:
            direction = "improved" if delta > 0 else "regressed"
        metrics.append(
            {
                "key": key,
                "label": label,
                "format": fmt,
                "preference": pref,
                "featured": featured,
                "before": bv,
                "after": av,
                "delta": delta,
                "pct_change": pct_change,
                "direction": direction,
            }
        )

    sides = sorted(set(before.flags["architecture"]) | set(after.flags["architecture"]))
    arch_sides = {}
    for side in sides:
        bs = before.flags["architecture"].get(side, {})
        as_ = after.flags["architecture"].get(side, {})
        b_mods = bs.get("modules", 0)
        a_mods = as_.get("modules", 0)
        arch_sides[side] = {
            "before": bs,
            "after": as_,
            "before_cycle_share": round(bs.get("largest_cycle", 0) / b_mods, 4) if b_mods else 0.0,
            "after_cycle_share": round(as_.get("largest_cycle", 0) / a_mods, 4) if a_mods else 0.0,
        }

    return {
        "metrics": metrics,
        "raw_before": bm,
        "raw_after": am,
        "comparable_api_modules": sorted(comp_api_mods),
        "sides": arch_sides,
    }


# ---------------------------------------------------------------- Graph Diff


def _edge_flags(a: SnapshotAnalysis) -> dict[tuple[str, str], dict]:
    out: dict[tuple[str, str], dict] = defaultdict(lambda: {"cycle": False, "upward": False, "boundary": 0, "layer": 0})
    for e in a.flags["cycle_edges"]:
        out[tuple(e)]["cycle"] = True
    for f in a.findings:
        for e in f.edges:
            t = tuple(e)
            if f.kind == "upward":
                out[t]["upward"] = True
            elif f.kind == "boundary":
                out[t]["boundary"] += int(f.facts.get("refs", 1))
            elif f.kind == "layer":
                out[t]["layer"] += int(f.facts.get("refs", 1))
    return out


def build_graph_diff(
    before: SnapshotAnalysis,
    after: SnapshotAnalysis,
    transition: TransitionHistory,
    prov: ProvenanceContext,
) -> dict:
    bpain = _module_pain(before)
    apain = _module_pain(after)
    bfan_in, bfan_out = Counter(), Counter()
    for s, t in before.model.module_edges:
        bfan_out[s] += 1
        bfan_in[t] += 1
    afan_in, afan_out = Counter(), Counter()
    for s, t in after.model.module_edges:
        afan_out[s] += 1
        afan_in[t] += 1

    all_mids = sorted(
        {m.id for m in before.model.modules.values() if m.side != "other"}
        | {m.id for m in after.model.modules.values() if m.side != "other"}
    )
    modules = []
    for mid in all_mids:
        bm = before.model.modules.get(mid)
        am = after.model.modules.get(mid)
        status = "persisting" if (bm and am) else ("added" if am else "removed")
        ref = am or bm
        assert ref is not None
        modules.append(
            {
                "id": mid,
                "name": ref.name,
                "side": ref.side,
                "status": status,
                "extracted_from": prov.extracted_from.get(mid),
                "foundation": am.foundation if am else bm.foundation,
                "before": (
                    {
                        "files": len(bm.files),
                        "loc": bm.loc,
                        "commits": bm.commits,
                        "fan_in": bfan_in[mid],
                        "fan_out": bfan_out[mid],
                        "pain": bpain.get(mid, 0.0),
                        "foundation": bm.foundation,
                        "has_api": bm.has_api,
                    }
                    if bm
                    else None
                ),
                "after": (
                    {
                        "files": len(am.files),
                        "loc": am.loc,
                        "commits": am.commits,
                        "fan_in": afan_in[mid],
                        "fan_out": afan_out[mid],
                        "pain": apain.get(mid, 0.0),
                        "foundation": am.foundation,
                        "has_api": am.has_api,
                    }
                    if am
                    else None
                ),
                "delta_loc": (am.loc if am else 0) - (bm.loc if bm else 0),
                "delta_pain": round((apain.get(mid, 0.0) if am else 0.0) - (bpain.get(mid, 0.0) if bm else 0.0), 2),
                "delta_fan_in": afan_in[mid] - bfan_in[mid],
                "delta_fan_out": afan_out[mid] - bfan_out[mid],
            }
        )

    bflags = _edge_flags(before)
    aflags = _edge_flags(after)
    all_edges = sorted(
        {
            (s, t)
            for (s, t) in (set(before.model.module_edges) | set(after.model.module_edges))
            if (before.model.modules.get(s) or after.model.modules.get(s)).side
            == (before.model.modules.get(t) or after.model.modules.get(t)).side
            and (before.model.modules.get(s) or after.model.modules.get(s)).side != "other"
        }
    )
    edges = []
    for s, t in all_edges:
        bme = before.model.module_edges.get((s, t))
        ame = after.model.module_edges.get((s, t))
        bw = bme.weight if bme else 0
        aw = ame.weight if ame else 0
        bf = bflags[(s, t)]
        af = aflags[(s, t)]
        if bw == 0:
            status = "added"
        elif aw == 0:
            status = "removed"
        elif aw > bw:
            status = "strengthened"
        elif aw < bw:
            status = "weakened"
        else:
            status = "unchanged"

        b_bad = int(bf["cycle"]) + int(bf["upward"]) + int(bf["boundary"] > 0) + int(bf["layer"] > 0)
        a_bad = int(af["cycle"]) + int(af["upward"]) + int(af["boundary"] > 0) + int(af["layer"] > 0)
        b_vrefs = bf["boundary"] + bf["layer"]
        a_vrefs = af["boundary"] + af["layer"]

        worsened = (
            (not bf["cycle"] and af["cycle"])
            or (not bf["upward"] and af["upward"])
            or (a_vrefs > b_vrefs and (b_vrefs == 0 or a_vrefs >= 1.5 * b_vrefs))
            or a_bad > b_bad
        )
        improved = (
            (bf["cycle"] and not af["cycle"])
            or (bf["upward"] and not af["upward"])
            or (b_vrefs > a_vrefs and (a_vrefs == 0 or a_vrefs <= 0.5 * b_vrefs))
            or a_bad < b_bad
        )

        if worsened:
            refs_prov = prov.classify_refs(ame.refs if ame else [], before, transition)
            pre_share = (refs_prov["exposed_by_split"] + refs_prov["preexisting"]) / max(1, refs_prov["total"])
            bt_mod = before.model.modules.get(t)
            boundary_newly_turned_on = af["boundary"] > 0 and bf["boundary"] == 0 and (bt_mod is None or not bt_mod.has_api)
            if prov.is_split_pair(s, t) or pre_share >= 0.50 or boundary_newly_turned_on:
                polarity = "restructuring"
            else:
                polarity = "risky"
        elif improved:
            polarity = "healthy"
        else:
            polarity = "neutral"

        side = (after.model.modules.get(s) or before.model.modules[s]).side
        edges.append(
            {
                "source": s,
                "target": t,
                "side": side,
                "status": status,
                "before_weight": bw,
                "after_weight": aw,
                "delta_weight": aw - bw,
                "before_cycle": bf["cycle"],
                "after_cycle": af["cycle"],
                "before_upward": bf["upward"],
                "after_upward": af["upward"],
                "before_boundary": bf["boundary"],
                "after_boundary": af["boundary"],
                "before_layer": bf["layer"],
                "after_layer": af["layer"],
                "polarity": polarity,
            }
        )

    return {"modules": modules, "module_edges": edges}


# ---------------------------------------------------------------- Drift Events & Grouped Stories


@dataclass
class DriftEvent:
    id: str
    polarity: str  # healthy | restructuring | risky | neutral
    kind: str
    title: str
    side: str
    modules: list[str]
    edges: list[tuple[str, str]]
    before_refs: int
    after_refs: int
    delta_refs: int
    impact_score: float
    provenance: dict
    facts: dict
    evidence: list[dict] = field(default_factory=list)
    commits: list[dict] = field(default_factory=list)
    total_attributing_commits: int = 0
    ai_attributing_commits: int = 0


def _finding_evidence(a: SnapshotAnalysis, snap_label: str, f: Finding) -> list[dict]:
    return [
        {
            "snapshot": snap_label,
            "file": ev.file,
            "start": ev.start,
            "end": ev.end,
            "note": ev.note,
            "url": _permalink(a.cfg.url, a.sha, ev.file, ev.start, ev.end),
        }
        for ev in f.evidence[:6]
    ]


def _edge_evidence(a: SnapshotAnalysis, snap_label: str, edge: tuple[str, str], note: str) -> list[dict]:
    me = a.model.module_edges.get(edge)
    if not me:
        return []
    ordered = sorted(me.refs, key=lambda r: (-a.model.files[r.src].commits, r.src, r.line, r.dst))
    out, seen = [], set()
    for r in ordered:
        if (r.src, r.line) in seen:
            continue
        seen.add((r.src, r.line))
        out.append(
            {
                "snapshot": snap_label,
                "file": r.src,
                "start": r.line,
                "end": r.line,
                "note": note.format(dst=r.dst.split("/")[-1]),
                "url": _permalink(a.cfg.url, a.sha, r.src, r.line, r.line),
            }
        )
        if len(out) >= 6:
            break
    return out


def _attributing_commits(
    evidence: list[dict],
    extra_files: list[str],
    after: SnapshotAnalysis,
    transition: TransitionHistory,
) -> tuple[list[dict], int, int]:
    after_paths: set[str] = set()
    for ev in evidence:
        p = ev["file"]
        if ev["snapshot"] == "after":
            after_paths.add(p)
        else:
            mapped = transition.before_to_after.get(p)
            if mapped:
                after_paths.add(mapped)
    for p in extra_files:
        if p in after.model.files:
            after_paths.add(p)
        elif p in transition.before_to_after and transition.before_to_after[p]:
            after_paths.add(transition.before_to_after[p])  # type: ignore[arg-type]

    commit_ids: set[int] = set()
    for p in sorted(after_paths):
        commit_ids.update(transition.file_to_post_commits.get(p, []))

    commits_list = [transition.commits[i] for i in sorted(commit_ids, reverse=True)]
    total = len(commits_list)
    ai_total = sum(1 for c in commits_list if c.ai)
    sample = [
        {
            "sha": c.sha,
            "short_sha": c.sha[:10],
            "date": c.date,
            "author": c.author,
            "subject": c.subject,
            "ai": c.ai,
            "ai_tool": c.ai_tool,
            "bugfix": c.bugfix,
            "url": f"{after.cfg.url}/commit/{c.sha}",
        }
        for c in commits_list[:8]
    ]
    return sample, total, ai_total


def _make_event(
    polarity: str,
    kind: str,
    title: str,
    side: str,
    modules: list[str],
    edges: list[tuple[str, str]],
    before_refs: int,
    after_refs: int,
    severity_weight: float,
    provenance: dict,
    facts: dict,
    evidence: list[dict],
    extra_files: list[str],
    after: SnapshotAnalysis,
    transition: TransitionHistory,
) -> DriftEvent:
    sample_commits, total_c, ai_c = _attributing_commits(evidence, extra_files, after, transition)
    delta_refs = after_refs - before_refs
    impact = round(severity_weight * (abs(delta_refs) + 1) * (1.0 + min(total_c, 25) * 0.15), 2)
    raw_id = f"{polarity}|{kind}|{'|'.join(sorted(modules))}|{'|'.join(f'{s}->{t}' for s, t in sorted(edges))}"
    eid = hashlib.sha1(raw_id.encode()).hexdigest()[:10]
    return DriftEvent(
        id=eid,
        polarity=polarity,
        kind=kind,
        title=title,
        side=side,
        modules=sorted(modules),
        edges=sorted(edges),
        before_refs=before_refs,
        after_refs=after_refs,
        delta_refs=delta_refs,
        impact_score=impact,
        provenance=provenance,
        facts=facts,
        evidence=evidence,
        commits=sample_commits,
        total_attributing_commits=total_c,
        ai_attributing_commits=ai_c,
    )


def _pair_map(findings: list[Finding], kind: str) -> dict[tuple[str, str], Finding]:
    out: dict[tuple[str, str], Finding] = {}
    for f in findings:
        if f.kind != kind:
            continue
        if len(f.modules) == 2:
            key = tuple(sorted(f.modules))
        elif len(f.modules) == 1:
            key = (f.modules[0], f.modules[0])
        else:
            continue
        out[key] = f
    return out


def _refs_for_finding(a: SnapshotAnalysis, f: Finding) -> list[Edge]:
    if not f.edges:
        return []
    refs: list[Edge] = []
    edge_set = set(f.edges)
    if f.kind == "boundary":
        pub = set(a.cfg.boundary.public_packages)
        for edge in edge_set:
            me = a.model.module_edges.get(edge)
            if me:
                refs.extend(e for e in me.refs if a.model.files[e.dst].sub not in pub)
    elif f.kind == "layer":
        rank = {name: i for i, name in enumerate(a.cfg.layers)}
        for edge in edge_set:
            me = a.model.module_edges.get(edge)
            if me:
                refs.extend(
                    e
                    for e in me.refs
                    if a.model.files[e.src].sub in rank
                    and a.model.files[e.dst].sub in rank
                    and rank[a.model.files[e.src].sub] > rank[a.model.files[e.dst].sub]
                )
    else:
        for edge in edge_set:
            me = a.model.module_edges.get(edge)
            if me:
                refs.extend(me.refs)
    return refs


def _classify_regression_polarity(
    pair: tuple[str, str],
    refs: list[Edge],
    before: SnapshotAnalysis,
    transition: TransitionHistory,
    prov: ProvenanceContext,
    boundary_newly_adopted: bool = False,
) -> tuple[str, dict]:
    p_stats = prov.classify_refs(refs, before, transition)
    pre_share = (p_stats["exposed_by_split"] + p_stats["preexisting"]) / max(1, p_stats["total"])
    is_split = prov.is_split_pair(pair[0], pair[1])
    if is_split or pre_share >= 0.50 or boundary_newly_adopted:
        return "restructuring", p_stats
    return "risky", p_stats


def compute_drift_events(
    before: SnapshotAnalysis,
    after: SnapshotAnalysis,
    transition: TransitionHistory,
    graph_diff: dict,
    prov: ProvenanceContext,
) -> tuple[list[DriftEvent], list[dict], dict]:
    events: list[DriftEvent] = []
    empty_prov = {"total": 0, "net_new": 0, "exposed_by_split": 0, "preexisting": 0}

    # 1. Mutual cycles broken (healthy) vs introduced/exposed (risky or restructuring)
    b_cycles = _pair_map(before.findings, "cycle")
    a_cycles = _pair_map(after.findings, "cycle")
    for pair in sorted(set(b_cycles) - set(a_cycles)):
        f = b_cycles[pair]
        side = before.model.modules[pair[0]].side
        cut = f.edges[0]
        after_w = after.model.module_edges.get(cut).weight if cut in after.model.module_edges else 0
        events.append(
            _make_event(
                "healthy",
                "cycle_broken",
                f"Cycle broken between {pair[0]} and {pair[1]}",
                side,
                list(pair),
                f.edges,
                f.facts["refs_to_cut"],
                after_w,
                10.0,
                empty_prov,
                {"before_cut": f.facts["cut"], "before_refs_to_cut": f.facts["refs_to_cut"], "after_refs_on_cut": after_w},
                _finding_evidence(before, "before", f),
                f.files,
                after,
                transition,
            )
        )
    for pair in sorted(set(a_cycles) - set(b_cycles)):
        f = a_cycles[pair]
        side = after.model.modules[pair[0]].side
        cut = f.edges[0]
        before_w = before.model.module_edges.get(cut).weight if cut in before.model.module_edges else 0
        cut_refs = after.model.module_edges.get(cut).refs if cut in after.model.module_edges else []
        polarity, p_stats = _classify_regression_polarity(pair, cut_refs, before, transition, prov)
        kind = "cycle_exposed" if polarity == "restructuring" else "cycle_introduced"
        title = (
            f"Cycle exposed by modularization: {pair[0]} ⇄ {pair[1]}"
            if polarity == "restructuring"
            else f"New mutual dependency cycle: {pair[0]} ⇄ {pair[1]}"
        )
        events.append(
            _make_event(
                polarity,
                kind,
                title,
                side,
                list(pair),
                f.edges,
                before_w,
                f.facts["refs_to_cut"],
                6.5 if polarity == "restructuring" else 10.0,
                p_stats,
                {"cut": f.facts["cut"], "refs_to_cut": f.facts["refs_to_cut"], "refs_other_direction": f.facts["refs_other_direction"]},
                _finding_evidence(after, "after", f),
                f.files,
                after,
                transition,
            )
        )

    # 2. Upward (foundation -> feature) edges removed vs introduced/exposed
    b_up = _pair_map(before.findings, "upward")
    a_up = _pair_map(after.findings, "upward")
    for pair in sorted(set(b_up) - set(a_up)):
        f = b_up[pair]
        side = before.model.modules[pair[0]].side
        events.append(
            _make_event(
                "healthy",
                "upward_removed",
                f"Removed upward dependency from foundation {f.facts['foundation']}",
                side,
                list(pair),
                f.edges,
                f.facts["refs"],
                0,
                9.0,
                empty_prov,
                {"foundation": f.facts["foundation"], "before_refs": f.facts["refs"]},
                _finding_evidence(before, "before", f),
                f.files,
                after,
                transition,
            )
        )
    for pair in sorted(set(a_up) - set(b_up)):
        f = a_up[pair]
        side = after.model.modules[pair[0]].side
        refs = _refs_for_finding(after, f)
        polarity, p_stats = _classify_regression_polarity(pair, refs, before, transition, prov)
        kind = "upward_exposed" if polarity == "restructuring" else "upward_introduced"
        other_mod = [m for m in pair if m != f.facts["foundation"]][0] if len(set(pair)) > 1 else pair[0]
        title = (
            f"Upward leak exposed by split: {f.facts['foundation']} → {other_mod}"
            if polarity == "restructuring"
            else f"New upward dependency: foundation {f.facts['foundation']} → {other_mod}"
        )
        events.append(
            _make_event(
                polarity,
                kind,
                title,
                side,
                list(pair),
                f.edges,
                0,
                f.facts["refs"],
                6.0 if polarity == "restructuring" else 9.0,
                p_stats,
                {"foundation": f.facts["foundation"], "after_refs": f.facts["refs"]},
                _finding_evidence(after, "after", f),
                f.files,
                after,
                transition,
            )
        )

    # 3. Boundary violations improved vs worsened/exposed
    b_bound = _pair_map(before.findings, "boundary")
    a_bound = _pair_map(after.findings, "boundary")
    for pair in sorted(set(b_bound) | set(a_bound)):
        fb, fa = b_bound.get(pair), a_bound.get(pair)
        br = fb.facts["refs"] if fb else 0
        ar = fa.facts["refs"] if fa else 0
        if br >= 2 and (ar == 0 or (ar <= 0.5 * br and br - ar >= 2)):
            assert fb is not None
            side = before.model.modules[pair[0]].side
            events.append(
                _make_event(
                    "healthy",
                    "boundary_improved",
                    f"Boundary violation {'eliminated' if ar == 0 else 'cut'}: {fb.edges[0][0]} → {fb.edges[0][1]} ({br} → {ar} refs)",
                    side,
                    list(pair),
                    fb.edges,
                    br,
                    ar,
                    6.0,
                    empty_prov,
                    {"before_refs": br, "after_refs": ar, "before_packages": fb.facts.get("by_package", "")},
                    _finding_evidence(before, "before", fb),
                    fb.files,
                    after,
                    transition,
                )
            )
        elif ar >= 2 and (br == 0 or (ar >= 1.5 * br and ar - br >= 2)):
            assert fa is not None
            side = after.model.modules[pair[0]].side
            target_mod_id = fa.edges[0][1]
            bt_mod = before.model.modules.get(target_mod_id)
            newly_guarded = br == 0 and (bt_mod is None or not bt_mod.has_api)
            refs = _refs_for_finding(after, fa)
            polarity, p_stats = _classify_regression_polarity(
                pair, refs, before, transition, prov, boundary_newly_adopted=newly_guarded
            )
            kind = "boundary_exposed" if polarity == "restructuring" else "boundary_worsened"
            title = (
                f"Internal boundary refs surfaced in {fa.edges[0][0]} → {target_mod_id} ({ar} refs)"
                if polarity == "restructuring"
                else f"Boundary violation {'introduced' if br == 0 else 'worsened'}: {fa.edges[0][0]} → {target_mod_id} ({br} → {ar} refs)"
            )
            events.append(
                _make_event(
                    polarity,
                    kind,
                    title,
                    side,
                    list(pair),
                    fa.edges,
                    br,
                    ar,
                    4.0 if polarity == "restructuring" else 6.5,
                    p_stats,
                    {"before_refs": br, "after_refs": ar, "by_package": fa.facts.get("by_package", ""), "newly_guarded_target": newly_guarded},
                    _finding_evidence(after, "after", fa),
                    fa.files,
                    after,
                    transition,
                )
            )

    # 4. Layering violations improved vs worsened/exposed
    b_layer = _pair_map(before.findings, "layer")
    a_layer = _pair_map(after.findings, "layer")
    for pair in sorted(set(b_layer) | set(a_layer)):
        fb, fa = b_layer.get(pair), a_layer.get(pair)
        br = fb.facts["refs"] if fb else 0
        ar = fa.facts["refs"] if fa else 0
        where = pair[0] if pair[0] == pair[1] else f"{pair[0]} → {pair[1]}"
        if br >= 2 and (ar == 0 or (ar <= 0.5 * br and br - ar >= 2)):
            assert fb is not None
            side = before.model.modules[pair[0]].side
            events.append(
                _make_event(
                    "healthy",
                    "layer_improved",
                    f"Layering inversion {'eliminated' if ar == 0 else 'reduced'} in {where} ({br} → {ar} refs)",
                    side,
                    list(set(pair)),
                    fb.edges,
                    br,
                    ar,
                    5.0,
                    empty_prov,
                    {"before_refs": br, "after_refs": ar, "before_directions": fb.facts.get("by_direction", {})},
                    _finding_evidence(before, "before", fb),
                    fb.files,
                    after,
                    transition,
                )
            )
        elif ar >= 2 and (br == 0 or (ar >= 1.5 * br and ar - br >= 2)):
            assert fa is not None
            side = after.model.modules[pair[0]].side
            refs = _refs_for_finding(after, fa)
            polarity, p_stats = _classify_regression_polarity(pair, refs, before, transition, prov)
            kind = "layer_exposed" if polarity == "restructuring" else "layer_worsened"
            title = (
                f"Layering inversion exposed in {where} ({br} → {ar} refs)"
                if polarity == "restructuring"
                else f"Layering inversion {'introduced' if br == 0 else 'worsened'} in {where} ({br} → {ar} refs)"
            )
            events.append(
                _make_event(
                    polarity,
                    kind,
                    title,
                    side,
                    list(set(pair)),
                    fa.edges,
                    br,
                    ar,
                    3.5 if polarity == "restructuring" else 5.5,
                    p_stats,
                    {"before_refs": br, "after_refs": ar, "by_direction": fa.facts.get("by_direction", {})},
                    _finding_evidence(after, "after", fa),
                    fa.files,
                    after,
                    transition,
                )
            )

    # 5. Hidden coupling resolved vs emerged
    b_hc = _pair_map(before.findings, "hidden_coupling")
    a_hc = _pair_map(after.findings, "hidden_coupling")
    for pair in sorted(set(b_hc) - set(a_hc)):
        f = b_hc[pair]
        side = before.model.modules[pair[0]].side
        events.append(
            _make_event(
                "healthy",
                "hidden_coupling_resolved",
                f"Hidden coupling resolved between {pair[0]} and {pair[1]}",
                side,
                list(pair),
                [],
                f.facts["cochanges"],
                0,
                4.5,
                empty_prov,
                {"before_cochanges": f.facts["cochanges"], "before_confidence": f.facts["confidence"]},
                _finding_evidence(before, "before", f),
                f.files,
                after,
                transition,
            )
        )
    for pair in sorted(set(a_hc) - set(b_hc)):
        f = a_hc[pair]
        side = after.model.modules[pair[0]].side
        polarity = "restructuring" if prov.is_split_pair(pair[0], pair[1]) else "risky"
        events.append(
            _make_event(
                polarity,
                "hidden_coupling_emerged",
                f"New hidden coupling between {pair[0]} and {pair[1]} ({f.facts['cochanges']} co-changes)",
                side,
                list(pair),
                [],
                0,
                f.facts["cochanges"],
                3.5 if polarity == "restructuring" else 5.0,
                empty_prov,
                {"cochanges": f.facts["cochanges"], "confidence": f.facts["confidence"], "cross_stack": f.facts["cross_stack"]},
                _finding_evidence(after, "after", f),
                f.files,
                after,
                transition,
            )
        )

    # 6. Public API boundaries adopted & clean new modules (healthy)
    risky_mods = {m for ev in events if ev.polarity == "risky" for m in ev.modules}
    for mod in graph_diff["modules"]:
        if mod["status"] == "added" and mod["after"] and mod["after"]["files"] >= 3 and mod["id"] not in risky_mods:
            am = after.model.modules[mod["id"]]
            top_files = sorted(am.files, key=lambda p: (-after.model.files[p].commits, -after.model.files[p].loc, p))[:4]
            ev_list = [
                {
                    "snapshot": "after",
                    "file": p,
                    "start": 1,
                    "end": min(after.model.files[p].loc, 20) or 1,
                    "note": f"new module file ({after.model.files[p].loc} LOC)",
                    "url": _permalink(after.cfg.url, after.sha, p, 1, 20),
                }
                for p in top_files
            ]
            events.append(
                _make_event(
                    "healthy",
                    "clean_new_module",
                    f"New module {mod['id']} added without net-new cycles ({mod['after']['files']} files)",
                    mod["side"],
                    [mod["id"]],
                    [],
                    0,
                    mod["after"]["files"],
                    4.5,
                    empty_prov,
                    {"files": mod["after"]["files"], "loc": mod["after"]["loc"], "extracted_from": mod.get("extracted_from")},
                    ev_list,
                    top_files,
                    after,
                    transition,
                )
            )
        elif (
            mod["status"] == "persisting"
            and mod["before"]
            and mod["after"]
            and not mod["before"]["has_api"]
            and mod["after"]["has_api"]
        ):
            am = after.model.modules[mod["id"]]
            api_files = sorted(p for p in am.files if after.model.files[p].sub == after.cfg.boundary.require_package)[:4]
            ev_list = [
                {
                    "snapshot": "after",
                    "file": p,
                    "start": 1,
                    "end": min(after.model.files[p].loc, 20) or 1,
                    "note": "new public api/ boundary",
                    "url": _permalink(after.cfg.url, after.sha, p, 1, 20),
                }
                for p in api_files
            ]
            events.append(
                _make_event(
                    "healthy",
                    "api_boundary_adopted",
                    f"{mod['id']} adopted a public api/ boundary",
                    mod["side"],
                    [mod["id"]],
                    [],
                    0,
                    len(api_files) or 1,
                    4.5,
                    empty_prov,
                    {"api_files": len([p for p in am.files if after.model.files[p].sub == after.cfg.boundary.require_package])},
                    ev_list,
                    api_files,
                    after,
                    transition,
                )
            )

    # 7. Clean dependency growth (neutral)
    for edge in graph_diff["module_edges"]:
        if edge["status"] == "added" and edge["polarity"] == "neutral" and edge["after_weight"] >= 4:
            pair = (edge["source"], edge["target"])
            ev_list = _edge_evidence(after, "after", pair, "clean dependency on {dst}")
            events.append(
                _make_event(
                    "neutral",
                    "clean_dependency_growth",
                    f"New clean dependency {pair[0]} → {pair[1]} ({edge['after_weight']} refs)",
                    edge["side"],
                    list(pair),
                    [pair],
                    0,
                    edge["after_weight"],
                    2.0,
                    empty_prov,
                    {"after_weight": edge["after_weight"]},
                    ev_list,
                    [e["file"] for e in ev_list],
                    after,
                    transition,
                )
            )

    events.sort(key=lambda e: (-e.impact_score, e.polarity, e.id))
    stories = _group_into_stories(events, prov)

    summary = {
        "healthy_count": sum(1 for e in events if e.polarity == "healthy"),
        "restructuring_count": sum(1 for e in events if e.polarity == "restructuring"),
        "risky_count": sum(1 for e in events if e.polarity == "risky"),
        "neutral_count": sum(1 for e in events if e.polarity == "neutral"),
        "healthy_stories": sum(1 for s in stories if s["polarity"] == "healthy"),
        "restructuring_stories": sum(1 for s in stories if s["polarity"] == "restructuring"),
        "risky_stories": sum(1 for s in stories if s["polarity"] == "risky"),
        "neutral_stories": sum(1 for s in stories if s["polarity"] == "neutral"),
        "healthy_impact": round(sum(e.impact_score for e in events if e.polarity == "healthy"), 2),
        "restructuring_impact": round(sum(e.impact_score for e in events if e.polarity == "restructuring"), 2),
        "risky_impact": round(sum(e.impact_score for e in events if e.polarity == "risky"), 2),
        "neutral_impact": round(sum(e.impact_score for e in events if e.polarity == "neutral"), 2),
    }
    return events, stories, summary


def _group_into_stories(events: list[DriftEvent], prov: ProvenanceContext) -> list[dict]:
    """Collapse co-occurring drift events on the same module pair into one clean DriftStory."""
    groups: dict[tuple[str, ...], list[DriftEvent]] = defaultdict(list)
    for ev in events:
        groups[tuple(sorted(ev.modules))].append(ev)

    rank_pol = {"risky": 3, "restructuring": 2, "healthy": 1, "neutral": 0}
    stories: list[dict] = []
    for mod_key, evs in sorted(groups.items()):
        evs.sort(key=lambda e: (-rank_pol[e.polarity], -e.impact_score, e.id))
        dom = max(evs, key=lambda e: (rank_pol[e.polarity], e.impact_score))
        polarity = dom.polarity
        modules = list(mod_key)
        edges = sorted({edge for e in evs for edge in e.edges})

        if len(modules) == 2:
            title = f"{modules[0].split('/', 1)[1]} ↔ {modules[1].split('/', 1)[1]}"
            if len(evs) == 1:
                subtitle = evs[0].title
            else:
                subtitle = f"{len(evs)} structural changes (" + ", ".join(e.kind.replace("_", " ") for e in evs[:3]) + ")"
        else:
            title = modules[0].split("/", 1)[1] if modules else dom.title
            subtitle = dom.title

        # Deduplicate evidence and commits
        ev_seen: set[tuple[str, str, int, int]] = set()
        merged_ev: list[dict] = []
        for e in evs:
            for item in e.evidence:
                k = (item["snapshot"], item["file"], item["start"], item["end"])
                if k not in ev_seen:
                    ev_seen.add(k)
                    merged_ev.append(item)
                if len(merged_ev) >= 6:
                    break
            if len(merged_ev) >= 6:
                break

        c_seen: set[str] = set()
        merged_commits: list[dict] = []
        for e in evs:
            for c in e.commits:
                if c["sha"] not in c_seen:
                    c_seen.add(c["sha"])
                    merged_commits.append(c)
        merged_commits.sort(key=lambda c: c["date"], reverse=True)
        merged_commits = merged_commits[:8]

        net_new = sum(e.provenance.get("net_new", 0) for e in evs)
        exposed = sum(e.provenance.get("exposed_by_split", 0) + e.provenance.get("preexisting", 0) for e in evs)
        split_origin = None
        for m in modules:
            if m in prov.extracted_from:
                split_origin = prov.extracted_from[m]
                break

        sid = hashlib.sha1(f"{polarity}|{'|'.join(modules)}".encode()).hexdigest()[:10]
        stories.append(
            {
                "id": sid,
                "polarity": polarity,
                "kind": dom.kind,
                "title": title,
                "subtitle": subtitle,
                "side": dom.side,
                "modules": modules,
                "edges": [list(edge) for edge in edges],
                "kinds": [e.kind for e in evs],
                "before_refs": max(e.before_refs for e in evs),
                "after_refs": max(e.after_refs for e in evs),
                "net_new_refs": net_new,
                "exposed_refs": exposed,
                "split_origin": split_origin,
                "impact_score": round(sum(e.impact_score for e in evs), 2),
                "sub_events": [
                    {
                        "id": e.id,
                        "polarity": e.polarity,
                        "kind": e.kind,
                        "title": e.title,
                        "before_refs": e.before_refs,
                        "after_refs": e.after_refs,
                        "provenance": e.provenance,
                    }
                    for e in evs
                ],
                "evidence": merged_ev,
                "commits": merged_commits,
                "total_attributing_commits": max(e.total_attributing_commits for e in evs),
                "ai_attributing_commits": max(e.ai_attributing_commits for e in evs),
                "llm_intent": None,
            }
        )

    stories.sort(key=lambda s: (-s["impact_score"], s["polarity"], s["id"]))
    return stories
