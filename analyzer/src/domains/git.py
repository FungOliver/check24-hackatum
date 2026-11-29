"""Thin git access: the tree at a revision, blob contents, and the commit log."""

from __future__ import annotations

import functools
import os
import subprocess
from pathlib import Path

from .core import Commit


def run(repo: Path, *args: str, input: bytes | None = None) -> bytes:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True, input=input).stdout


def rev(repo: Path, ref: str = "HEAD") -> tuple[str, int]:
    sha = run(repo, "rev-parse", ref).decode().strip()
    return sha, int(run(repo, "show", "-s", "--format=%ct", sha).decode().strip())


def remote_url(repo: Path) -> str:
    try:
        url = run(repo, "remote", "get-url", "origin").decode().strip()
    except subprocess.CalledProcessError:
        return ""
    url = url.removesuffix(".git")
    if url.startswith("git@github.com:"):
        url = "https://github.com/" + url.split(":", 1)[1]
    return url


def tree(repo: Path, sha: str) -> dict[str, str]:
    """path -> blob id for every file at the revision."""
    out = {}
    for line in run(repo, "ls-tree", "-r", "-z", "--full-tree", sha).decode("utf-8", "replace").split("\0"):
        if "\t" in line:
            meta, path = line.split("\t", 1)
            _, typ, blob = meta.split()
            if typ == "blob":
                out[path] = blob
    return out


@functools.cache
def _partial(repo: Path) -> bool:
    """A partial clone (e.g. --filter=blob:none) has file contents fetched on demand, one request per object."""
    try:
        return bool(run(repo, "config", "--get", "remote.origin.partialclonefilter").strip())
    except subprocess.CalledProcessError:
        return False


def prefetch(repo: Path, ids) -> None:
    """In a partial clone, fetch the missing objects of `ids` in one request (git would fetch each one on its own)."""
    ids = sorted({i for i in ids if i and set(i) != {"0"}})
    if not ids or not _partial(repo):
        return
    check = subprocess.run(["git", "-C", str(repo), "cat-file", "--batch-check"], input=("\n".join(ids) + "\n").encode(),
                           capture_output=True, check=True, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"}).stdout
    missing = [line.split()[0] for line in check.decode().splitlines() if line.endswith(" missing")]
    for k in range(0, len(missing), 20000):
        run(repo, "-c", "fetch.negotiationAlgorithm=noop", "fetch", "origin", "--no-tags", "--no-write-fetch-head",
            "--recurse-submodules=no", "--filter=blob:none", "--stdin", input=("\n".join(missing[k : k + 20000]) + "\n").encode())


def blobs(repo: Path, ids: list[str]) -> dict[str, bytes]:
    prefetch(repo, ids)
    out: dict[str, bytes] = {}
    for k in range(0, len(ids), 2000):
        raw = run(repo, "cat-file", "--batch", input="\n".join(ids[k : k + 2000]).encode() + b"\n")
        i = 0
        while i < len(raw):
            nl = raw.index(b"\n", i)
            head = raw[i:nl].split()
            if len(head) < 3:  # "<id> missing"
                i = nl + 1
                continue
            size = int(head[2])
            out[head[0].decode()] = raw[nl + 1 : nl + 1 + size]
            i = nl + 1 + size + 1
    return out


def log(repo: Path, since: str) -> list[Commit]:
    raw = run(repo, "log", "HEAD", "--no-merges", "--name-only", f"--since={since}", "-z",
              "--format=%x1e%H%x1f%ct%x1f%an%x1f%ae%x1f%s").decode("utf-8", "replace")
    out = []
    for block in raw.split("\x1e")[1:]:
        head, _, body = block.partition("\n")
        sha, ct, name, email, subject = (head.split("\x1f", 4) + [""] * 5)[:5]
        files = [t for t in body.replace("\n", "\0").split("\0") if t]
        out.append(Commit(sha, int(ct or 0), name, email, subject.strip()[:120], files))
    return out


def first_parent(repo: Path, ref: str = "HEAD") -> list[tuple[str, int]]:
    """(sha, commit time) of the main line of history, newest first."""
    out = []
    for line in run(repo, "log", "--first-parent", "--format=%H %ct", ref).decode().splitlines():
        sha, _, ct = line.partition(" ")
        if ct:
            out.append((sha, int(ct)))
    return out


def is_shallow(repo: Path) -> bool:
    return run(repo, "rev-parse", "--is-shallow-repository").decode().strip() == "true"


@functools.cache
def shallow_commits(repo: Path) -> frozenset[str]:
    """The commits where a shallow clone's history is cut off (their parents are not in the clone)."""
    path = Path(run(repo, "rev-parse", "--git-path", "shallow").decode().strip())
    path = path if path.is_absolute() else repo / path
    return frozenset(path.read_text().split()) if path.exists() else frozenset()


def renames(repo: Path, a: str, b: str) -> dict[str, str]:
    """old path -> new path for the files renamed between two commits (content at least 50 % the same)."""
    if _partial(repo):  # rename detection compares the contents of the added and deleted files
        raw = run(repo, "diff", "--raw", "--no-abbrev", "--no-renames", "-z", "--diff-filter=AD", a, b).decode("utf-8", "replace")
        prefetch(repo, [w for part in raw.split("\0") if part.startswith(":") for w in part.split()[2:4]])
    raw = run(repo, "diff", "-M50%", "-l20000", "--name-status", "-z", "--diff-filter=R", a, b).decode("utf-8", "replace")
    parts = raw.split("\0")
    out, i = {}, 0
    while i + 2 < len(parts):
        if parts[i].startswith("R"):
            out[parts[i + 1]] = parts[i + 2]
            i += 3
        else:
            i += 1
    return out


def blame(repo: Path, sha: str, path: str, lines: list[int]) -> dict[int, dict]:
    """line -> the commit that last changed it at `sha`: {sha, date, subject, boundary}. Whitespace changes and lines
    moved inside the file are looked through. `boundary` marks a commit where a shallow clone is cut off: the line is
    at least that old. (A full clone's first commit is a real origin, hence --root.)"""
    args = ["blame", "--porcelain", "--root", "-w", "-M", *(f"-L{n},{n}" for n in sorted(set(lines))), sha, "--", path]
    cut = shallow_commits(repo)
    if _partial(repo):  # blame reads every version of the file
        raw = run(repo, "log", "--raw", "--no-abbrev", "--format=", sha, "--", path).decode("utf-8", "replace")
        prefetch(repo, [w for line in raw.splitlines() if line.startswith(":") for w in line.split()[2:4]])
    try:
        raw = run(repo, *args).decode("utf-8", "replace")
    except subprocess.CalledProcessError:
        return {}
    commits: dict[str, dict] = {}
    out: dict[int, dict] = {}
    cur = None
    for line in raw.split("\n"):
        if line.startswith("\t"):
            cur = None
            continue
        head = line.split(" ")
        if len(head) >= 3 and len(head[0]) == 40 and head[1].isdigit() and head[2].isdigit():
            cur = commits.setdefault(head[0], {"sha": head[0], "date": 0, "subject": "", "boundary": head[0] in cut})
            out[int(head[2])] = cur
        elif cur is not None:
            key, _, val = line.partition(" ")
            if key == "committer-time":
                cur["date"] = int(val)
            elif key == "summary":
                cur["subject"] = val.strip()[:120]
    return out
