"""Continuous git history across the March 2025 cutoff: forward renames, AI attribution, 30d rework, monthly buckets."""

from __future__ import annotations

import calendar
import re
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from statistics import median

from . import gitio
from .config import RepoConfig
from .snapshot import BODY_END, REC, UNIT, SnapshotAnalysis, detect_ai, split_rename

REWORK_WINDOW_SECS = 30 * 86400

TEST_PATH_RE = re.compile(
    r"(^|/)src/test/|(^|/)(?:test|tests|__tests__|__mocks__|e2e)/|"
    r"\.(?:spec|test)\.(?:ts|tsx|js|jsx)$|(?:Test|Tests|IT|Spec)\.java$",
    re.IGNORECASE,
)


def is_test_path(path: str) -> bool:
    return bool(TEST_PATH_RE.search(path))


@dataclass
class TransitionCommit:
    idx: int
    sha: str
    author: str
    email: str
    time: int
    date: str
    month: str
    subject: str
    bugfix: bool
    ai: bool
    ai_tool: str | None
    ai_signal: str | None
    in_post_cutoff: bool
    prod_added: int
    prod_deleted: int
    test_added: int
    test_deleted: int
    touches_prod: bool
    touches_test: bool
    after_prod_files: list[str]
    after_modules: list[str]
    rework_eligible: bool = False
    any_rework_30d: bool = False
    bugfix_rework_30d: bool = False
    cross_author_bugfix_rework_30d: bool = False
    file_bugfix_rework_30d: dict[str, bool] = field(default_factory=dict)

    @property
    def touches_code(self) -> bool:
        return self.touches_prod or self.touches_test

    @property
    def total_churn(self) -> int:
        return self.prod_added + self.prod_deleted + self.test_added + self.test_deleted

    @property
    def prod_churn(self) -> int:
        return self.prod_added + self.prod_deleted


@dataclass
class PostFileStats:
    commits: int = 0
    bugfixes: int = 0
    ai_commits: int = 0
    added: int = 0
    deleted: int = 0


@dataclass
class TransitionHistory:
    since: int
    until: int
    cutoff_time: int
    cutoff_month: str
    rework_cutoff_time: int
    commits: list[TransitionCommit]
    skipped_bulk: int
    skipped_bot: int
    before_to_after: dict[str, str | None]
    after_to_before: dict[str, str]
    post_file_stats_12m: dict[str, PostFileStats]
    post_file_stats_all: dict[str, PostFileStats]
    after_file_ai_commits: dict[str, int]
    file_to_post_commits: dict[str, list[int]]  # after_path -> list of commit indices
    module_lineage: dict[str, dict[str, int]]  # after_module -> {before_module: count}
    monthly: list[dict]
    monthly_summary: dict


def _parse_log_records(text: str) -> list[tuple[str, str, str, int, str, str, list[tuple[str | None, str, int, int]]]]:
    out = []
    for rec in text.split(REC)[1:]:
        if BODY_END not in rec:
            continue
        meta_part, stat_part = rec.split(BODY_END, 1)
        header_end = meta_part.find("\n")
        if header_end == -1:
            header_line, body = meta_part, ""
        else:
            header_line, body = meta_part[:header_end], meta_part[header_end + 1 :]
        parts_h = header_line.split(UNIT)
        if len(parts_h) < 5:
            continue
        sha, author, email, ts, subject = parts_h[:5]
        entries = []
        for line in stat_part.splitlines():
            parts = line.split("\t")
            if len(parts) != 3:
                continue
            a, d, raw = parts
            old, new = split_rename(raw)
            entries.append((old, new, int(a) if a.isdigit() else 0, int(d) if d.isdigit() else 0))
        out.append((sha, author, email, int(ts), subject, body, entries))
    return out


def _month_str(ts: int) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m")


def _date_str(ts: int) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%d")


def load_transition_history(
    repo: Path,
    cfg: RepoConfig,
    before: SnapshotAnalysis,
    after: SnapshotAnalysis,
    cutoff_iso: str,
) -> TransitionHistory:
    since = before.commit_time - int(cfg.window_months * 30.44 * 86400)
    since_iso = datetime.fromtimestamp(since, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    fmt = f"{REC}%H{UNIT}%an{UNIT}%ae{UNIT}%ct{UNIT}%s\n%b{BODY_END}"
    text = gitio.git(
        repo,
        "log",
        "--no-merges",
        "-M",
        "--numstat",
        "--reverse",
        f"--format={fmt}",
        f"--since={since_iso}",
        after.sha,
    )
    raw_records = _parse_log_records(text)
    post_shas = gitio.rev_list_between(repo, before.sha, after.sha)
    tree_map = gitio.tree_renames(repo, before.sha, after.sha)

    before_files = set(before.model.files)
    after_files = set(after.model.files)

    # Reverse pass (newest -> oldest) builds full path -> final after-snapshot path alias map.
    alias_to_after: dict[str, str] = {}
    for _sha, _author, _email, _ts, _subj, _body, entries in reversed(raw_records):
        for old, new, _a, _d in entries:
            final = alias_to_after.get(new, new)
            if old is not None:
                alias_to_after[old] = final

    # Forward pass (oldest -> newest) tracks pre-cutoff files across post-cutoff renames + builds kept commits.
    origin_of: dict[str, str] = {p: p for p in before_files}
    current_of: dict[str, str] = {p: p for p in before_files}

    bugfix_re = re.compile(cfg.bugfix_regex, re.IGNORECASE)
    followup_end = min(before.commit_time + int(365 * 86400), after.commit_time)
    cutoff_dt = datetime.fromisoformat(cutoff_iso.replace("Z", "+00:00"))
    cutoff_time = int(cutoff_dt.timestamp())
    cutoff_month = cutoff_dt.astimezone(UTC).strftime("%Y-%m")
    rework_cutoff_time = after.commit_time - REWORK_WINDOW_SECS

    commits: list[TransitionCommit] = []
    skipped_bulk = 0
    skipped_bot = 0
    post_file_stats_12m: dict[str, PostFileStats] = defaultdict(PostFileStats)
    post_file_stats_all: dict[str, PostFileStats] = defaultdict(PostFileStats)
    after_file_ai_commits: dict[str, int] = defaultdict(int)
    file_to_post_commits: dict[str, list[int]] = defaultdict(list)

    for sha, author, email, ts, subject, body, entries in raw_records:
        in_post = sha in post_shas

        # Propagate forward renames on ALL commits (even bulk ones) so moved files never lose lineage.
        if in_post:
            for old, new, _a, _d in entries:
                if old is not None and old in origin_of:
                    orig = origin_of[old]
                    origin_of[new] = orig
                    current_of[orig] = new

        is_ai, ai_tool, ai_signal = detect_ai(author, email, body)
        who = f"{author} {email}".lower()
        if any(b.lower() in who for b in cfg.bot_patterns) and not is_ai:
            skipped_bot += 1
            continue
        if len(entries) > cfg.max_commit_files:
            skipped_bulk += 1
            continue

        is_bugfix = bool(bugfix_re.search(subject))
        prod_added = prod_deleted = test_added = test_deleted = 0
        touches_prod = touches_test = False
        commit_after_prod: set[str] = set()
        commit_before_origins: dict[str, tuple[int, int]] = defaultdict(lambda: (0, 0))

        for old, new, a, d in entries:
            mapped_after = alias_to_after.get(new, new)
            if mapped_after not in after_files and new in tree_map:
                mapped_after = tree_map[new]
            if is_test_path(new) or is_test_path(mapped_after):
                touches_test = True
                test_added += a
                test_deleted += d
            elif mapped_after in after_files:
                touches_prod = True
                prod_added += a
                prod_deleted += d
                commit_after_prod.add(mapped_after)
            elif cfg.in_scope(new) or cfg.in_scope(mapped_after):
                touches_prod = True
                prod_added += a
                prod_deleted += d

            if in_post:
                orig = origin_of.get(new)
                if orig is None and new in before_files:
                    orig = new
                if orig is not None:
                    prev_a, prev_d = commit_before_origins[orig]
                    commit_before_origins[orig] = (prev_a + a, prev_d + d)

        after_prod_sorted = sorted(commit_after_prod)
        after_mods = sorted({after.model.files[p].module for p in after_prod_sorted if p in after.model.files})
        idx = len(commits)
        tc = TransitionCommit(
            idx=idx,
            sha=sha,
            author=author,
            email=email,
            time=ts,
            date=_date_str(ts),
            month=_month_str(ts),
            subject=subject,
            bugfix=is_bugfix,
            ai=is_ai,
            ai_tool=ai_tool,
            ai_signal=ai_signal,
            in_post_cutoff=in_post,
            prod_added=prod_added,
            prod_deleted=prod_deleted,
            test_added=test_added,
            test_deleted=test_deleted,
            touches_prod=touches_prod,
            touches_test=touches_test,
            after_prod_files=after_prod_sorted,
            after_modules=after_mods,
        )
        commits.append(tc)

        if in_post:
            for p in after_prod_sorted:
                file_to_post_commits[p].append(idx)
                if is_ai:
                    after_file_ai_commits[p] += 1
            for orig, (a_lines, d_lines) in commit_before_origins.items():
                st_all = post_file_stats_all[orig]
                st_all.commits += 1
                st_all.bugfixes += int(is_bugfix)
                st_all.ai_commits += int(is_ai)
                st_all.added += a_lines
                st_all.deleted += d_lines
                if ts <= followup_end:
                    st_12m = post_file_stats_12m[orig]
                    st_12m.commits += 1
                    st_12m.bugfixes += int(is_bugfix)
                    st_12m.ai_commits += int(is_ai)
                    st_12m.added += a_lines
                    st_12m.deleted += d_lines

    # Resolve final before <-> after path mapping.
    before_to_after: dict[str, str | None] = {}
    after_to_before: dict[str, str] = {}
    for b_path in sorted(before_files):
        cand = current_of.get(b_path)
        if cand in after_files:
            before_to_after[b_path] = cand
            after_to_before.setdefault(cand, b_path)
        elif b_path in tree_map and tree_map[b_path] in after_files:
            a_path = tree_map[b_path]
            before_to_after[b_path] = a_path
            after_to_before.setdefault(a_path, b_path)
        elif b_path in after_files:
            before_to_after[b_path] = b_path
            after_to_before.setdefault(b_path, b_path)
        else:
            before_to_after[b_path] = None

    # Compute 30-day rework in O(N log N) via sorted per-file commit timelines.
    file_timeline: dict[str, list[tuple[int, int, bool, str]]] = defaultdict(list)
    file_times: dict[str, list[int]] = {}
    for tc in commits:
        for p in tc.after_prod_files:
            file_timeline[p].append((tc.time, tc.idx, tc.bugfix, tc.author))
    for p, events in file_timeline.items():
        events.sort()
        file_times[p] = [e[0] for e in events]

    for tc in commits:
        if tc.time > rework_cutoff_time or not tc.after_prod_files:
            continue
        tc.rework_eligible = True
        win_end = tc.time + REWORK_WINDOW_SECS
        any_rw = False
        bug_rw = False
        xauthor_bug_rw = False
        for p in tc.after_prod_files:
            events = file_timeline[p]
            times = file_times[p]
            pos = bisect_right(times, tc.time)
            p_bug = False
            while pos < len(events) and events[pos][0] <= win_end:
                _t2, _idx2, bug2, author2 = events[pos]
                any_rw = True
                if bug2:
                    bug_rw = True
                    p_bug = True
                    if author2 != tc.author:
                        xauthor_bug_rw = True
                pos += 1
            tc.file_bugfix_rework_30d[p] = p_bug
        tc.any_rework_30d = any_rw
        tc.bugfix_rework_30d = bug_rw
        tc.cross_author_bugfix_rework_30d = xauthor_bug_rw

    module_lineage: dict[str, Counter] = defaultdict(Counter)
    for ap, bp in after_to_before.items():
        if ap in after.model.files and bp in before.model.files:
            am = after.model.files[ap].module
            bm = before.model.files[bp].module
            module_lineage[am][bm] += 1

    monthly, monthly_summary = _build_monthly_trajectory(commits, cutoff_month, since, after.commit_time)

    return TransitionHistory(
        since=since,
        until=after.commit_time,
        cutoff_time=cutoff_time,
        cutoff_month=cutoff_month,
        rework_cutoff_time=rework_cutoff_time,
        commits=commits,
        skipped_bulk=skipped_bulk,
        skipped_bot=skipped_bot,
        before_to_after=before_to_after,
        after_to_before=after_to_before,
        post_file_stats_12m=dict(post_file_stats_12m),
        post_file_stats_all=dict(post_file_stats_all),
        after_file_ai_commits=dict(after_file_ai_commits),
        file_to_post_commits=dict(file_to_post_commits),
        module_lineage={k: dict(v) for k, v in module_lineage.items()},
        monthly=monthly,
        monthly_summary=monthly_summary,
    )


def _month_coverage_days(month: str, since: int, until: int) -> float:
    year, mon = map(int, month.split("-"))
    last_day = calendar.monthrange(year, mon)[1]
    m_start = int(datetime(year, mon, 1, 0, 0, 0, tzinfo=UTC).timestamp())
    m_end = int(datetime(year, mon, last_day, 23, 59, 59, tzinfo=UTC).timestamp())
    overlap = min(until, m_end) - max(since, m_start)
    return max(0.0, overlap / 86400.0)


def _build_monthly_trajectory(
    commits: list[TransitionCommit],
    cutoff_month: str,
    since: int,
    until: int,
) -> tuple[list[dict], dict]:
    buckets: dict[str, list[TransitionCommit]] = defaultdict(list)
    for c in commits:
        buckets[c.month].append(c)

    sorted_months = sorted(buckets)
    rows: list[dict] = []
    for idx, month in enumerate(sorted_months):
        is_boundary = idx == 0 or idx == len(sorted_months) - 1
        if is_boundary and _month_coverage_days(month, since, until) < 10.0:
            continue
        cs = buckets[month]
        n = len(cs)
        ai_n = sum(1 for c in cs if c.ai)
        bug_n = sum(1 for c in cs if c.bugfix)
        prod_cs = [c for c in cs if c.touches_prod]
        code_cs = [c for c in cs if c.touches_code]
        test_touch_n = sum(1 for c in prod_cs if c.touches_test)
        elig = [c for c in cs if c.rework_eligible]
        rw_n = sum(1 for c in elig if c.any_rework_30d)
        bug_rw_n = sum(1 for c in elig if c.bugfix_rework_30d)
        churns = [c.total_churn for c in code_cs]
        rows.append(
            {
                "month": month,
                "period": "before" if month < cutoff_month else "after",
                "commits": n,
                "ai_commits": ai_n,
                "ai_share": round(ai_n / n, 4) if n else 0.0,
                "bugfix_commits": bug_n,
                "bugfix_share": round(bug_n / n, 4) if n else 0.0,
                "median_churn": round(float(median(churns)), 1) if churns else 0.0,
                "prod_commits": len(prod_cs),
                "test_touch_rate": round(test_touch_n / len(prod_cs), 4) if prod_cs else 0.0,
                "rework_eligible": len(elig),
                "rework_30d_rate": round(rw_n / len(elig), 4) if elig else None,
                "bugfix_rework_30d_rate": round(bug_rw_n / len(elig), 4) if elig else None,
            }
        )

    def _period_avg(period_rows: list[dict]) -> dict:
        if not period_rows:
            return {
                "months": 0,
                "commits_per_month": 0.0,
                "ai_share": 0.0,
                "bugfix_share": 0.0,
                "test_touch_rate": 0.0,
                "bugfix_rework_30d_rate": None,
            }
        tot_c = sum(r["commits"] for r in period_rows)
        tot_ai = sum(r["ai_commits"] for r in period_rows)
        tot_bug = sum(r["bugfix_commits"] for r in period_rows)
        tot_prod = sum(r["prod_commits"] for r in period_rows)
        tot_test = sum(round(r["test_touch_rate"] * r["prod_commits"]) for r in period_rows)
        rw_rows = [r for r in period_rows if r["rework_eligible"] > 0 and r["bugfix_rework_30d_rate"] is not None]
        tot_elig = sum(r["rework_eligible"] for r in rw_rows)
        tot_bug_rw = sum(round(r["bugfix_rework_30d_rate"] * r["rework_eligible"]) for r in rw_rows)
        return {
            "months": len(period_rows),
            "commits_per_month": round(tot_c / len(period_rows), 1),
            "ai_share": round(tot_ai / tot_c, 4) if tot_c else 0.0,
            "bugfix_share": round(tot_bug / tot_c, 4) if tot_c else 0.0,
            "test_touch_rate": round(tot_test / tot_prod, 4) if tot_prod else 0.0,
            "bugfix_rework_30d_rate": round(tot_bug_rw / tot_elig, 4) if tot_elig else None,
        }

    before_rows = [r for r in rows if r["period"] == "before"]
    after_rows = [r for r in rows if r["period"] == "after"]
    return rows, {"before": _period_avg(before_rows), "after": _period_avg(after_rows)}
