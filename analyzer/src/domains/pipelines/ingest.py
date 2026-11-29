"""Stage 1: the repository at HEAD and its recent history.

The history window (`--since`, e.g. "2.years") is counted back from the date of the HEAD commit, not from today: the
same commit analysed on another day reads the same commits, so the co-change, the domains, the prompts and the LLM
cache keys stay the same. (Counted from today, a rerun one week later changed 2 of Shopware's top 5.)"""

from __future__ import annotations

import re

from .. import git

UNIT = {"year": 365 * 86400, "month": 30 * 86400, "week": 7 * 86400, "day": 86400}


def window_start(since: str, head_date: int) -> str:
    """git's --since for a window that ends at the HEAD commit: '@<unix time>' for 'N.years' / 'N months' / ... ;
    anything else (an absolute date) is passed through."""
    m = re.fullmatch(r"\s*(\d+)[ ._]*(year|month|week|day)s?\s*", since or "")
    return f"@{head_date - int(m.group(1)) * UNIT[m.group(2)]}" if m else since


def run(ctx) -> None:
    ctx.sha, ctx.date = git.rev(ctx.repo)
    ctx.url = git.remote_url(ctx.repo)
    ctx.tree = git.tree(ctx.repo, ctx.sha)
    ctx.commits = git.log(ctx.repo, window_start(ctx.since, ctx.date))
    ctx.log(f"[ingest] {ctx.name} @ {ctx.sha[:8]}: {len(ctx.tree)} files, {len(ctx.commits)} commits since {ctx.since}")
