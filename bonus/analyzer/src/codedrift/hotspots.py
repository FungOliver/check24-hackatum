"""Rename-aware hotspot lifecycle (emerging, persisting, resolved) and historical back-test proof."""

from __future__ import annotations

import math

from .snapshot import SnapshotAnalysis, percentiles
from .transition import PostFileStats, TransitionHistory

LIFECYCLE_TOP_N = 20


def _permalink(url: str, sha: str, path: str, start: int | None = None, end: int | None = None) -> str:
    out = f"{url}/blob/{sha}/{path}"
    if start:
        out += f"#L{start}" + (f"-L{end}" if end and end != start else "")
    return out


def _ranked_hotspots(a: SnapshotAnalysis) -> tuple[list[dict], dict[str, dict]]:
    files = a.model.files
    pc = percentiles({p: f.commits for p, f in files.items()})
    pd = percentiles({p: f.decisions for p, f in files.items()})
    cands = [p for p, f in files.items() if f.commits >= 2 and f.decisions >= 1]
    cands.sort(key=lambda p: (-(pc[p] * pd[p]), -files[p].commits, p))

    ranked: list[dict] = []
    by_path: dict[str, dict] = {}
    for idx, p in enumerate(cands, 1):
        f = files[p]
        pain = round(f.commits * pd[p], 2)
        top_fns = [
            {
                "name": fn.name,
                "start": fn.start,
                "end": fn.end,
                "ccn": fn.ccn,
            }
            for fn in sorted((fn for fn in f.functions if fn.ccn >= 5), key=lambda fn: (-fn.ccn, fn.start))[:3]
        ]
        row = {
            "rank": idx,
            "path": p,
            "module": f.module,
            "side": f.side,
            "loc": f.loc,
            "decisions": f.decisions,
            "max_ccn": f.max_ccn,
            "commits": f.commits,
            "bugfixes": f.bugfixes,
            "ai_commits": f.ai_commits,
            "authors": f.authors,
            "pain": pain,
            "commit_percentile": pc[p],
            "complexity_percentile": pd[p],
            "top_functions": top_fns,
        }
        ranked.append(row)
        by_path[p] = row
    return ranked, by_path


def _file_snapshot_summary(a: SnapshotAnalysis, path: str) -> dict | None:
    f = a.model.files.get(path)
    if f is None:
        return None
    return {
        "path": path,
        "loc": f.loc,
        "decisions": f.decisions,
        "max_ccn": f.max_ccn,
        "commits": f.commits,
        "bugfixes": f.bugfixes,
        "ai_commits": f.ai_commits,
        "authors": f.authors,
    }


def compute_hotspot_lifecycle(
    before: SnapshotAnalysis,
    after: SnapshotAnalysis,
    transition: TransitionHistory,
) -> dict:
    b_ranked, b_by_path = _ranked_hotspots(before)
    a_ranked, _a_by_path = _ranked_hotspots(after)

    b_top = b_ranked[:LIFECYCLE_TOP_N]
    a_top = a_ranked[:LIFECYCLE_TOP_N]
    b_top_paths = {r["path"] for r in b_top}
    a_top_paths = {r["path"] for r in a_top}

    emerging: list[dict] = []
    persisting: list[dict] = []
    resolved: list[dict] = []

    for row in a_top:
        ap = row["path"]
        bp = transition.after_to_before.get(ap)
        b_row = b_by_path.get(bp) if bp else None
        b_summary = _file_snapshot_summary(before, bp) if bp else None
        post_ai = transition.after_file_ai_commits.get(ap, row["ai_commits"])
        post_ai_share = round(post_ai / row["commits"], 4) if row["commits"] else 0.0

        item = {
            "path": ap,
            "before_path": bp,
            "renamed": bool(bp and bp != ap),
            "module": row["module"],
            "side": row["side"],
            "after_rank": row["rank"],
            "before_rank": b_row["rank"] if b_row else None,
            "after": {
                "loc": row["loc"],
                "decisions": row["decisions"],
                "max_ccn": row["max_ccn"],
                "commits": row["commits"],
                "bugfixes": row["bugfixes"],
                "pain": row["pain"],
            },
            "before": (
                {
                    "loc": b_summary["loc"],
                    "decisions": b_summary["decisions"],
                    "max_ccn": b_summary["max_ccn"],
                    "commits": b_summary["commits"],
                    "bugfixes": b_summary["bugfixes"],
                    "pain": b_row["pain"] if b_row else 0.0,
                }
                if b_summary
                else None
            ),
            "post_ai_commits": post_ai,
            "post_ai_share": post_ai_share,
            "top_functions": row["top_functions"],
            "url": _permalink(after.cfg.url, after.sha, ap, row["top_functions"][0]["start"] if row["top_functions"] else 1),
        }

        if bp is None or bp not in before.model.files:
            item["reason"] = "new_file"
            emerging.append(item)
        elif bp not in b_top_paths or (b_row and row["pain"] >= 1.75 * max(b_row["pain"], 1.0)):
            item["reason"] = "surged"
            emerging.append(item)
        else:
            item["reason"] = "persisting"
            persisting.append(item)

    for b_row in b_top:
        bp = b_row["path"]
        ap = transition.before_to_after.get(bp)
        if ap is not None and ap in a_top_paths:
            continue
        a_summary = _file_snapshot_summary(after, ap) if ap else None
        if ap is None or a_summary is None:
            resolution = "deleted_or_decomposed"
            url = _permalink(before.cfg.url, before.sha, bp, b_row["top_functions"][0]["start"] if b_row["top_functions"] else 1)
        elif a_summary["loc"] <= 0.8 * max(b_row["loc"], 1) or a_summary["decisions"] <= 0.8 * max(b_row["decisions"], 1):
            resolution = "refactored"
            url = _permalink(after.cfg.url, after.sha, ap, 1)
        else:
            resolution = "cooled"
            url = _permalink(after.cfg.url, after.sha, ap, 1)
        resolved.append(
            {
                "path": ap or bp,
                "before_path": bp,
                "renamed": bool(ap and ap != bp),
                "module": b_row["module"],
                "side": b_row["side"],
                "before_rank": b_row["rank"],
                "resolution": resolution,
                "before": {
                    "loc": b_row["loc"],
                    "decisions": b_row["decisions"],
                    "max_ccn": b_row["max_ccn"],
                    "commits": b_row["commits"],
                    "bugfixes": b_row["bugfixes"],
                    "pain": b_row["pain"],
                },
                "after": a_summary,
                "top_functions": b_row["top_functions"],
                "url": url,
            }
        )

    return {
        "emerging": emerging,
        "persisting": persisting,
        "resolved": resolved,
        "counts": {
            "emerging": len(emerging),
            "emerging_new_files": sum(1 for e in emerging if e["reason"] == "new_file"),
            "emerging_surged": sum(1 for e in emerging if e["reason"] == "surged"),
            "persisting": len(persisting),
            "resolved": len(resolved),
            "resolved_refactored": sum(1 for r in resolved if r["resolution"] in ("refactored", "deleted_or_decomposed")),
            "resolved_cooled": sum(1 for r in resolved if r["resolution"] == "cooled"),
        },
    }


def _hypergeom_p_ge(k_hits: int, total_n: int, positives_m: int, draws_k: int) -> float:
    """Exact upper-tail hypergeometric p-value P(X >= k_hits)."""
    if k_hits <= 0 or positives_m <= 0 or draws_k <= 0 or total_n <= 0:
        return 1.0
    denom = math.comb(total_n, draws_k)
    if denom == 0:
        return 1.0
    lo = max(k_hits, draws_k - (total_n - positives_m))
    hi = min(draws_k, positives_m)
    if lo > hi:
        return 0.0
    num = sum(math.comb(positives_m, j) * math.comb(total_n - positives_m, draws_k - j) for j in range(lo, hi + 1))
    return min(1.0, round(num / denom, 8))


def compute_backtest(before: SnapshotAnalysis, after: SnapshotAnalysis, transition: TransitionHistory) -> dict:
    """Back-test pre-March-2025 hotspot predictions against actual post-cutoff bugfixes (zero lookahead)."""
    b_ranked, _ = _ranked_hotspots(before)
    all_before_paths = sorted(before.model.files)
    n_total = len(all_before_paths)

    stats = transition.post_file_stats_12m
    bug_counts = {p: stats.get(p, PostFileStats()).bugfixes for p in all_before_paths}
    commit_counts = {p: stats.get(p, PostFileStats()).commits for p in all_before_paths}

    sorted_bugs = sorted(bug_counts.values())
    if sorted_bugs:
        idx90 = min(len(sorted_bugs) - 1, int(0.90 * len(sorted_bugs)))
        decile_threshold = max(1, sorted_bugs[idx90])
    else:
        decile_threshold = 1

    pos_decile = {p for p, b in bug_counts.items() if b >= decile_threshold}
    pos_ge3 = {p for p, b in bug_counts.items() if b >= 3}

    total_post_bugfixes = sum(bug_counts.values())
    total_post_commits = sum(commit_counts.values())
    avg_bug_all = total_post_bugfixes / n_total if n_total else 0.0
    avg_com_all = total_post_commits / n_total if n_total else 0.0

    def eval_k(k: int) -> dict:
        preds = b_ranked[:k]
        actual_k = len(preds)
        pred_paths = [r["path"] for r in preds]
        sum_bugs = sum(bug_counts[p] for p in pred_paths)
        sum_coms = sum(commit_counts[p] for p in pred_paths)
        avg_bug_k = sum_bugs / actual_k if actual_k else 0.0
        avg_com_k = sum_coms / actual_k if actual_k else 0.0

        hits_dec = sum(1 for p in pred_paths if p in pos_decile)
        hits_ge3 = sum(1 for p in pred_paths if p in pos_ge3)
        base_dec = len(pos_decile) / n_total if n_total else 0.0
        base_ge3 = len(pos_ge3) / n_total if n_total else 0.0

        return {
            "k": actual_k,
            "avg_bugfixes_predicted": round(avg_bug_k, 3),
            "avg_bugfixes_baseline": round(avg_bug_all, 3),
            "bugfix_lift": round(avg_bug_k / avg_bug_all, 2) if avg_bug_all > 0 else None,
            "avg_commits_predicted": round(avg_com_k, 3),
            "avg_commits_baseline": round(avg_com_all, 3),
            "commit_lift": round(avg_com_k / avg_com_all, 2) if avg_com_all > 0 else None,
            "bugfix_capture_share": round(sum_bugs / total_post_bugfixes, 4) if total_post_bugfixes else 0.0,
            "precision_top_decile": round(hits_dec / actual_k, 4) if actual_k else 0.0,
            "hits_top_decile": hits_dec,
            "baseline_top_decile": round(base_dec, 4),
            "p_value_top_decile": _hypergeom_p_ge(hits_dec, n_total, len(pos_decile), actual_k),
            "precision_ge3_bugfixes": round(hits_ge3 / actual_k, 4) if actual_k else 0.0,
            "hits_ge3_bugfixes": hits_ge3,
            "baseline_ge3_bugfixes": round(base_ge3, 4),
            "p_value_ge3_bugfixes": _hypergeom_p_ge(hits_ge3, n_total, len(pos_ge3), actual_k),
        }

    audit_table = []
    for r in b_ranked[:10]:
        bp = r["path"]
        ap = transition.before_to_after.get(bp)
        status = "deleted" if ap is None else ("renamed" if ap != bp else "active")
        url = _permalink(after.cfg.url, after.sha, ap, 1) if ap else _permalink(before.cfg.url, before.sha, bp, 1)
        audit_table.append(
            {
                "rank": r["rank"],
                "before_path": bp,
                "after_path": ap,
                "status": status,
                "module": r["module"],
                "before_pain": r["pain"],
                "before_commits": r["commits"],
                "before_decisions": r["decisions"],
                "post_commits_12m": commit_counts[bp],
                "post_bugfixes_12m": bug_counts[bp],
                "hit_top_decile": bp in pos_decile,
                "hit_ge3": bp in pos_ge3,
                "url": url,
            }
        )

    return {
        "universe_files": n_total,
        "total_post_bugfix_touches_12m": total_post_bugfixes,
        "decile_bugfix_threshold": decile_threshold,
        "top_decile_file_count": len(pos_decile),
        "ge3_bugfix_file_count": len(pos_ge3),
        "at_10": eval_k(10),
        "at_20": eval_k(20),
        "audit_table": audit_table,
    }
