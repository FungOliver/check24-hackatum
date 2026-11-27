"""Thin, deterministic wrappers around the git CLI. Everything reads from a pinned commit, never the working tree."""

from __future__ import annotations

import subprocess
from pathlib import Path


def git(repo: Path, *args: str) -> str:
    res = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)
    return res.stdout


def resolve_sha(repo: Path, rev: str) -> str:
    return git(repo, "rev-parse", "--verify", f"{rev}^{{commit}}").strip()


def commit_time(repo: Path, sha: str) -> int:
    return int(git(repo, "show", "-s", "--format=%ct", sha).strip())


def last_commit_before(repo: Path, sha: str, iso_date: str) -> str:
    return git(repo, "rev-list", "-1", f"--before={iso_date}", sha).strip()


def ls_files(repo: Path, sha: str) -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(repo), "ls-tree", "-r", "--name-only", "-z", sha], capture_output=True, check=True
    ).stdout
    return sorted(p.decode() for p in out.split(b"\0") if p)


def read_blobs(repo: Path, sha: str, paths: list[str]) -> dict[str, bytes]:
    """Read many files at a commit with one `git cat-file --batch` process."""
    if not paths:
        return {}
    request = "".join(f"{sha}:{p}\n" for p in paths).encode()
    out = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "--batch"], input=request, capture_output=True, check=True
    ).stdout
    result: dict[str, bytes] = {}
    pos = 0
    for p in paths:
        nl = out.index(b"\n", pos)
        header = out[pos:nl].split()
        pos = nl + 1
        if len(header) < 3 or header[1] != b"blob":
            continue  # missing or not a blob
        size = int(header[2])
        result[p] = out[pos : pos + size]
        pos += size + 1
    return result
