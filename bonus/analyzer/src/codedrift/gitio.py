"""Thin, deterministic wrappers around the git CLI. Everything reads from pinned commits, never the working tree."""

from __future__ import annotations

import subprocess
from pathlib import Path


def git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return res.stdout


def resolve_sha(repo: Path, rev: str) -> str:
    return git(repo, "rev-parse", "--verify", f"{rev}^{{commit}}").strip()


def commit_time(repo: Path, sha: str) -> int:
    return int(git(repo, "show", "-s", "--format=%ct", sha).strip())


def last_commit_before(repo: Path, sha: str, iso_date: str) -> str:
    out = git(repo, "rev-list", "-1", f"--before={iso_date}", sha).strip()
    if not out:
        raise RuntimeError(
            f"No commit found before {iso_date} reachable from {sha[:12]} in {repo}. "
            "Ensure the repository was cloned with history covering that date (e.g. `--since 2024-01-01`)."
        )
    return out


def earliest_commit_time(repo: Path, sha: str) -> int:
    roots = [r.strip() for r in git(repo, "rev-list", "--max-parents=0", sha).splitlines() if r.strip()]
    if not roots:
        return commit_time(repo, sha)
    return min(commit_time(repo, r) for r in roots)


def rev_list_between(repo: Path, before_sha: str, after_sha: str) -> set[str]:
    """All commits reachable from after_sha and not reachable from before_sha."""
    out = git(repo, "rev-list", f"{before_sha}..{after_sha}")
    return {line.strip() for line in out.splitlines() if line.strip()}


def ls_files(repo: Path, sha: str) -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(repo), "ls-tree", "-r", "--name-only", "-z", sha],
        capture_output=True,
        check=True,
    ).stdout
    return sorted(p.decode("utf-8", errors="replace") for p in out.split(b"\0") if p)


def read_blobs(repo: Path, sha: str, paths: list[str]) -> dict[str, bytes]:
    """Read many files at a commit with one `git cat-file --batch` process."""
    if not paths:
        return {}
    request = "".join(f"{sha}:{p}\n" for p in paths).encode("utf-8")
    out = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "--batch"],
        input=request,
        capture_output=True,
        check=True,
    ).stdout
    result: dict[str, bytes] = {}
    pos = 0
    for p in paths:
        nl = out.index(b"\n", pos)
        header = out[pos:nl].split()
        pos = nl + 1
        if len(header) < 3 or header[1] != b"blob":
            continue
        size = int(header[2])
        result[p] = out[pos : pos + size]
        pos += size + 1
    return result


def tree_renames(repo: Path, before_sha: str, after_sha: str) -> dict[str, str]:
    """Direct tree-to-tree rename map (`old_path -> new_path`) across before_sha..after_sha."""
    out = subprocess.run(
        ["git", "-C", str(repo), "diff", "--name-status", "-M50%", "-z", before_sha, after_sha],
        capture_output=True,
        check=True,
    ).stdout
    tokens = out.split(b"\0")
    renames: dict[str, str] = {}
    i = 0
    while i < len(tokens):
        status = tokens[i].decode("utf-8", errors="replace")
        i += 1
        if not status:
            continue
        if status.startswith(("R", "C")):
            if i + 1 < len(tokens):
                old = tokens[i].decode("utf-8", errors="replace")
                new = tokens[i + 1].decode("utf-8", errors="replace")
                if status.startswith("R"):
                    renames[old] = new
                i += 2
        else:
            i += 1
    return renames
