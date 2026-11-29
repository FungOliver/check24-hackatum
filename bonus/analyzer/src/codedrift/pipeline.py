"""End-to-end before-vs-after-AI pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import gitio
from .airisk import compute_ai_risk
from .config import RepoConfig
from .drift import DriftEvent, build_graph_diff, build_provenance_context, compute_drift_events, compute_scorecard
from .hotspots import compute_backtest, compute_hotspot_lifecycle
from .snapshot import SnapshotAnalysis, analyze_snapshot
from .transition import TransitionHistory, load_transition_history

DEFAULT_CUTOFF = "2025-03-01T00:00:00Z"


@dataclass
class BonusAnalysis:
    cfg: RepoConfig
    repo: Path
    cutoff_iso: str
    before: SnapshotAnalysis
    after: SnapshotAnalysis
    transition: TransitionHistory
    scorecard: dict
    graph_diff: dict
    drift_events: list[DriftEvent]
    drift_stories: list[dict]
    drift_summary: dict
    hotspots: dict
    backtest: dict
    ai_risk: dict
    warnings: list[str]


def _other_share(a: SnapshotAnalysis) -> float:
    total = len(a.model.files)
    if not total:
        return 0.0
    other = sum(1 for f in a.model.files.values() if f.side == "other")
    return other / total


def run_bonus_analysis(
    cfg: RepoConfig,
    cutoff: str = "2025-03-01",
    after_rev: str | None = None,
    repo_dir: Path | None = None,
    log=print,
    on_stage: Callable[[str], None] | None = None,
) -> BonusAnalysis:
    """`on_stage` is told when each step starts: before, after, compare."""
    stage = on_stage or (lambda _name: None)
    repo = cfg.resolve_clone_dir(repo_dir)
    if not repo.exists():
        raise RuntimeError(f"Repository clone not found at {repo}. Run `codedrift clone {cfg.name}` first.")

    cutoff_iso = cutoff if "T" in cutoff else f"{cutoff}T00:00:00Z"
    after_sha = gitio.resolve_sha(repo, after_rev or cfg.sha or "HEAD")
    before_sha = gitio.last_commit_before(repo, after_sha, cutoff_iso)

    warnings: list[str] = []
    earliest = gitio.earliest_commit_time(repo, after_sha)
    before_time = gitio.commit_time(repo, before_sha)
    needed_since = before_time - int(cfg.window_months * 30.44 * 86400)
    if earliest > needed_since + 14 * 86400:
        warnings.append(
            f"Shallow clone history begins after the full pre-cutoff 12-month window; "
            f"pre-{cutoff_iso[:10]} churn/back-test coverage may be partial."
        )

    stage("before")
    before = analyze_snapshot(cfg, repo, before_sha, log=log)
    stage("after")
    after = analyze_snapshot(cfg, repo, after_sha, log=log)

    b_other = _other_share(before)
    a_other = _other_share(after)
    if b_other > 0.30 or a_other > 0.30:
        warnings.append(
            f"High unmapped module share (`other/`): before {b_other:.0%}, after {a_other:.0%}. "
            f"Directory layout may have changed between snapshots."
        )

    stage("compare")
    transition = load_transition_history(repo, cfg, before, after, cutoff_iso)
    log(
        f"[{cfg.name}] transition {len(transition.commits)} commits "
        f"({sum(1 for c in transition.commits if c.in_post_cutoff and c.ai)} post-cutoff AI-marked, "
        f"skipped {transition.skipped_bulk} bulk, {transition.skipped_bot} bot)"
    )

    prov = build_provenance_context(before, after, transition)
    scorecard = compute_scorecard(before, after)
    graph_diff = build_graph_diff(before, after, transition, prov)
    drift_events, drift_stories, drift_summary = compute_drift_events(before, after, transition, graph_diff, prov)
    hotspots_data = compute_hotspot_lifecycle(before, after, transition)
    backtest = compute_backtest(before, after, transition)
    ai_risk = compute_ai_risk(after, transition, hotspots_data, drift_events)

    return BonusAnalysis(
        cfg=cfg,
        repo=repo,
        cutoff_iso=cutoff_iso,
        before=before,
        after=after,
        transition=transition,
        scorecard=scorecard,
        graph_diff=graph_diff,
        drift_events=drift_events,
        drift_stories=drift_stories,
        drift_summary=drift_summary,
        hotspots=hotspots_data,
        backtest=backtest,
        ai_risk=ai_risk,
        warnings=warnings,
    )
