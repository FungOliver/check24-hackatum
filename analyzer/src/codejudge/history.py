"""Git history facts: churn, authors, bug-fix commits, co-change pairs, AI markers.

Paths are mapped through renames to their name at the pinned commit, so files that moved keep their history.
Merge commits, bot commits and bulk commits (formatting runs, mass moves) are excluded from churn and co-change.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import combinations
from pathlib import Path

from .config import RepoConfig
from .gitio import git

REC, UNIT = "\x1e", "\x1f"


@dataclass
class Commit:
    sha: str
    author: str
    time: int
    subject: str
    bugfix: bool
    ai: bool
    files: list[str]  # current paths (after rename mapping), all files touched


@dataclass
class FileHistory:
    commits: int = 0
    bugfixes: int = 0
    ai_commits: int = 0
    added: int = 0
    deleted: int = 0
    authors: Counter = field(default_factory=Counter)
    commit_ids: set[int] = field(default_factory=set)  # indices into History.commits
    first: int = 0
    last: int = 0

    @property
    def top_author_share(self) -> float:
        total = sum(self.authors.values())
        return round(max(self.authors.values()) / total, 3) if total else 0.0


@dataclass
class History:
    since: int
    until: int
    commits: list[Commit]
    skipped_bulk: int
    skipped_bot: int
    files: dict[str, FileHistory]
    cochange: Counter  # (path_a, path_b) sorted -> number of commits touching both


def _split_rename(raw: str) -> tuple[str | None, str]:
    if " => " not in raw:
        return None, raw
    if "{" in raw and "}" in raw:
        pre, rest = raw.split("{", 1)
        mid, post = rest.split("}", 1)
        old_mid, new_mid = mid.split(" => ", 1)
        old = (pre + old_mid + post).replace("//", "/")
        new = (pre + new_mid + post).replace("//", "/")
        return old, new
    old, new = raw.split(" => ", 1)
    return old, new


def _parse_log(text: str) -> list[tuple[str, str, str, int, str, str, list[tuple[str | None, str, int, int]]]]:
    out = []
    for rec in text.split(REC)[1:]:
        lines = rec.split("\n")
        sha, author, email, ts, subject, trailers = lines[0].split(UNIT)
        entries = []
        for line in lines[1:]:
            parts = line.split("\t")
            if len(parts) != 3:
                continue
            a, d, raw = parts
            old, new = _split_rename(raw)
            entries.append((old, new, int(a) if a.isdigit() else 0, int(d) if d.isdigit() else 0))
        out.append((sha, author, email, int(ts), subject, trailers, entries))
    return out


def load_history(repo: Path, sha: str, until: int, cfg: RepoConfig, scope: set[str]) -> History:
    since = until - int(cfg.window_months * 30.44 * 86400)
    fmt = f"{REC}%H{UNIT}%an{UNIT}%ae{UNIT}%ct{UNIT}%s{UNIT}%(trailers:key=Co-authored-by,valueonly,separator=%x1d)"
    since_iso = datetime.fromtimestamp(since, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    text = git(repo, "log", "--no-merges", "-M", "--numstat", f"--format={fmt}", f"--since={since_iso}", sha)
    bugfix_re = re.compile(cfg.bugfix_regex, re.IGNORECASE)
    ai_re = re.compile(cfg.ai_regex, re.IGNORECASE)

    alias: dict[str, str] = {}  # path at some older commit -> path at the pinned commit
    commits: list[Commit] = []
    skipped_bulk = skipped_bot = 0
    files: dict[str, FileHistory] = defaultdict(FileHistory)
    cochange: Counter = Counter()

    for sha_, author, email, ts, subject, trailers, entries in _parse_log(text):  # newest first
        paths = []
        for old, new, _a, _d in entries:
            current = alias.get(new, new)
            if old is not None:
                alias[old] = current
            paths.append(current)
        who = f"{author} {email}".lower()
        if any(b.lower() in who for b in cfg.bot_patterns) and not ai_re.search(who):
            skipped_bot += 1
            continue
        if len(entries) > cfg.max_commit_files:
            skipped_bulk += 1
            continue
        c = Commit(
            sha=sha_,
            author=author,
            time=ts,
            subject=subject,
            bugfix=bool(bugfix_re.search(subject)),
            ai=bool(ai_re.search(trailers) or ai_re.search(who)),
            files=paths,
        )
        commits.append(c)
        touched = sorted({p for p in paths if p in scope})
        for (old, new, a, d), p in zip(entries, paths):
            if p not in scope:
                continue
            fh = files[p]
            fh.added += a
            fh.deleted += d
        for p in touched:
            fh = files[p]
            fh.commit_ids.add(len(commits) - 1)
            fh.commits += 1
            fh.bugfixes += c.bugfix
            fh.ai_commits += c.ai
            fh.authors[author] += 1
            fh.first = ts if not fh.first else min(fh.first, ts)
            fh.last = max(fh.last, ts)
        if 2 <= len(touched):
            for a, b in combinations(touched, 2):
                cochange[(a, b)] += 1

    return History(
        since=since,
        until=until,
        commits=commits,
        skipped_bulk=skipped_bulk,
        skipped_bot=skipped_bot,
        files=dict(files),
        cochange=cochange,
    )
