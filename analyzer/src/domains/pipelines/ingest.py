"""Stage 1: the repository at HEAD and its recent history."""

from __future__ import annotations

from .. import git


def run(ctx) -> None:
    ctx.sha, ctx.date = git.rev(ctx.repo)
    ctx.url = git.remote_url(ctx.repo)
    ctx.tree = git.tree(ctx.repo, ctx.sha)
    ctx.commits = git.log(ctx.repo, ctx.since)
    ctx.log(f"[ingest] {ctx.name} @ {ctx.sha[:8]}: {len(ctx.tree)} files, {len(ctx.commits)} commits since {ctx.since}")
