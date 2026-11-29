"""AI-generated risk indicators: time-matched and same-file controlled comparison of AI-marked vs unmarked commits."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from statistics import median

from .drift import DriftEvent
from .snapshot import SnapshotAnalysis
from .transition import TransitionCommit, TransitionHistory


def wilson_ci(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Deterministic closed-form Wilson 95% confidence interval for a binomial proportion."""
    if n <= 0:
        return 0.0, 0.0
    p = k / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n)) / denom
    return round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)


def _rate_metric(k: int, n: int) -> dict:
    lo, hi = wilson_ci(k, n)
    return {
        "count": k,
        "eligible": n,
        "rate": round(k / n, 4) if n else 0.0,
        "ci_low": lo,
        "ci_high": hi,
    }


def _percentile(values: list[int | float], q: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, int(q * (len(s) - 1)))
    return float(s[idx])


def _cohort_metrics(
    cs: list[TransitionCommit],
    emerging_paths: set[str],
    risky_paths: set[str],
) -> dict:
    elig = [c for c in cs if c.rework_eligible]
    prod = [c for c in cs if c.touches_prod]
    code = [c for c in cs if c.touches_code]
    churns = [c.total_churn for c in code]
    addeds = [c.prod_added + c.test_added for c in code]
    deleteds = [c.prod_deleted + c.test_deleted for c in code]
    file_counts = [len(c.after_prod_files) + int(c.touches_test) for c in code]
    ratios = [round(c.test_added / max(1, c.prod_added), 3) for c in prod if c.prod_added > 0]

    return {
        "commits": len(cs),
        "prod_commits": len(prod),
        "rework_eligible_commits": len(elig),
        "any_rework_30d": _rate_metric(sum(1 for c in elig if c.any_rework_30d), len(elig)),
        "bugfix_rework_30d": _rate_metric(sum(1 for c in elig if c.bugfix_rework_30d), len(elig)),
        "cross_author_bugfix_rework_30d": _rate_metric(
            sum(1 for c in elig if c.cross_author_bugfix_rework_30d), len(elig)
        ),
        "median_churn": round(float(median(churns)), 1) if churns else 0.0,
        "p90_churn": round(_percentile(churns, 0.90), 1) if churns else 0.0,
        "median_added": round(float(median(addeds)), 1) if addeds else 0.0,
        "median_deleted": round(float(median(deleteds)), 1) if deleteds else 0.0,
        "median_files": round(float(median(file_counts)), 1) if file_counts else 0.0,
        "multi_module_rate": _rate_metric(sum(1 for c in prod if len(c.after_modules) >= 2), len(prod)),
        "test_touch_rate": _rate_metric(sum(1 for c in prod if c.touches_test), len(prod)),
        "median_test_to_prod_ratio": round(float(median(ratios)), 3) if ratios else 0.0,
        "emerging_hotspot_touch_rate": _rate_metric(
            sum(1 for c in prod if any(p in emerging_paths for p in c.after_prod_files)),
            len(prod),
        ),
        "risky_drift_touch_rate": _rate_metric(
            sum(1 for c in prod if any(p in risky_paths for p in c.after_prod_files)),
            len(prod),
        ),
    }


def _same_file_controlled_rework(commits: list[TransitionCommit]) -> dict:
    """Compare 30d bugfix rework within files touched by BOTH AI and time-matched unmarked commits."""
    ai_by_file: dict[str, list[bool]] = defaultdict(list)
    un_by_file: dict[str, list[bool]] = defaultdict(list)

    for c in commits:
        if not c.rework_eligible:
            continue
        target = ai_by_file if c.ai else un_by_file
        for p, rw in c.file_bugfix_rework_30d.items():
            target[p].append(rw)

    shared = sorted(set(ai_by_file) & set(un_by_file))
    if not shared:
        return {
            "shared_files": 0,
            "mean_ai_rate": None,
            "mean_unmarked_rate": None,
            "mean_delta": None,
            "ai_observations": 0,
            "unmarked_observations": 0,
        }

    ai_rates = [sum(ai_by_file[p]) / len(ai_by_file[p]) for p in shared]
    un_rates = [sum(un_by_file[p]) / len(un_by_file[p]) for p in shared]
    mean_ai = round(sum(ai_rates) / len(shared), 4)
    mean_un = round(sum(un_rates) / len(shared), 4)
    return {
        "shared_files": len(shared),
        "mean_ai_rate": mean_ai,
        "mean_unmarked_rate": mean_un,
        "mean_delta": round(mean_ai - mean_un, 4),
        "ai_observations": sum(len(ai_by_file[p]) for p in shared),
        "unmarked_observations": sum(len(un_by_file[p]) for p in shared),
    }


def compute_ai_risk(
    after: SnapshotAnalysis,
    transition: TransitionHistory,
    hotspots_data: dict,
    drift_events: list[DriftEvent],
) -> dict:
    post_commits = [c for c in transition.commits if c.in_post_cutoff]
    ai_commits = [c for c in post_commits if c.ai]
    un_all_commits = [c for c in post_commits if not c.ai]

    if ai_commits:
        first_ai = min(ai_commits, key=lambda c: c.time)
        first_ai_time = first_ai.time
        matched_since = first_ai.date
        matched_commits = [c for c in post_commits if c.time >= first_ai_time]
        un_matched_commits = [c for c in matched_commits if not c.ai]
        time_matched_active = True
    else:
        matched_since = after.commit_date
        matched_commits = post_commits
        un_matched_commits = un_all_commits
        time_matched_active = False

    emerging_paths = {h["path"] for h in hotspots_data["emerging"]}
    risky_paths: set[str] = set()
    for ev in drift_events:
        if ev.polarity == "risky":
            for e in ev.evidence:
                if e["snapshot"] == "after":
                    risky_paths.add(e["file"])
                elif e["file"] in transition.before_to_after and transition.before_to_after[e["file"]]:
                    risky_paths.add(transition.before_to_after[e["file"]])  # type: ignore[arg-type]

    ai_stats = _cohort_metrics(ai_commits, emerging_paths, risky_paths)
    un_matched_stats = _cohort_metrics(un_matched_commits, emerging_paths, risky_paths)
    un_all_stats = _cohort_metrics(un_all_commits, emerging_paths, risky_paths)
    same_file = _same_file_controlled_rework(matched_commits)

    by_tool_groups: dict[str, list[TransitionCommit]] = defaultdict(list)
    signal_counts: Counter = Counter()
    for c in ai_commits:
        by_tool_groups[c.ai_tool or "Other"].append(c)
        signal_counts[c.ai_signal or "unknown"] += 1

    by_tool = []
    for tool, cs in sorted(by_tool_groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        elig = [c for c in cs if c.rework_eligible]
        prod = [c for c in cs if c.touches_prod]
        code = [c for c in cs if c.touches_code]
        churns = [c.total_churn for c in code]
        by_tool.append(
            {
                "tool": tool,
                "commits": len(cs),
                "share_of_ai": round(len(cs) / len(ai_commits), 4) if ai_commits else 0.0,
                "bugfix_rework_30d_rate": round(sum(1 for c in elig if c.bugfix_rework_30d) / len(elig), 4)
                if elig
                else None,
                "test_touch_rate": round(sum(1 for c in prod if c.touches_test) / len(prod), 4) if prod else None,
                "median_churn": round(float(median(churns)), 1) if churns else 0.0,
            }
        )

    ai_heavy_hotspots = []
    for h in hotspots_data["emerging"] + hotspots_data["persisting"]:
        if h["post_ai_commits"] <= 0:
            continue
        p = h["path"]
        commit_idxs = transition.file_to_post_commits.get(p, [])
        sample_ai = [
            {
                "sha": transition.commits[i].sha,
                "short_sha": transition.commits[i].sha[:10],
                "date": transition.commits[i].date,
                "author": transition.commits[i].author,
                "subject": transition.commits[i].subject,
                "ai_tool": transition.commits[i].ai_tool,
                "url": f"{after.cfg.url}/commit/{transition.commits[i].sha}",
            }
            for i in reversed(commit_idxs)
            if transition.commits[i].ai
        ][:3]
        ai_heavy_hotspots.append(
            {
                "path": p,
                "module": h["module"],
                "status": "emerging" if h["reason"] in ("new_file", "surged") else "persisting",
                "post_ai_commits": h["post_ai_commits"],
                "total_commits": h["after"]["commits"],
                "post_ai_share": h["post_ai_share"],
                "bugfixes": h["after"]["bugfixes"],
                "decisions": h["after"]["decisions"],
                "pain": h["after"]["pain"],
                "url": h["url"],
                "sample_ai_commits": sample_ai,
            }
        )
    ai_heavy_hotspots.sort(key=lambda x: (-x["post_ai_commits"], -x["pain"], x["path"]))

    sample_ai_commits = [
        {
            "sha": c.sha,
            "short_sha": c.sha[:10],
            "date": c.date,
            "author": c.author,
            "subject": c.subject,
            "ai_tool": c.ai_tool,
            "ai_signal": c.ai_signal,
            "churn": c.total_churn,
            "touches_test": c.touches_test,
            "bugfix_rework_30d": c.bugfix_rework_30d if c.rework_eligible else None,
            "url": f"{after.cfg.url}/commit/{c.sha}",
        }
        for c in reversed(ai_commits)
    ][:8]

    return {
        "post_cutoff_total_commits": len(post_commits),
        "matched_window_total_commits": len(matched_commits),
        "ai_share": round(len(ai_commits) / len(post_commits), 4) if post_commits else 0.0,
        "ai_share_matched": round(len(ai_commits) / len(matched_commits), 4) if matched_commits else 0.0,
        "low_sample_warning": len(ai_commits) < 20,
        "time_matched_window": {
            "active": time_matched_active,
            "since": matched_since,
            "until": after.commit_date,
        },
        "ai": ai_stats,
        "unmarked": un_matched_stats,
        "unmarked_all_post": un_all_stats,
        "same_file_controlled": same_file,
        "by_tool": by_tool,
        "by_signal": dict(sorted(signal_counts.items())),
        "ai_heavy_hotspots": ai_heavy_hotspots[:10],
        "sample_ai_commits": sample_ai_commits,
        "methodology_note": (
            "AI-marked commits are compared against time-matched unmarked commits starting from the first attributed "
            "AI commit (eliminating calendar confounding), plus a within-file comparison on shared files (eliminating "
            "file-churn confounding). Commits within 30 days of HEAD are excluded from rework denominators to prevent "
            "right-censoring. Unattributed AI work may still appear in the unmarked baseline."
        ),
    }
