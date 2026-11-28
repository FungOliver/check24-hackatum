"""Thin git access: the tree at a revision, blob contents, and the commit log."""

from __future__ import annotations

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


def blobs(repo: Path, ids: list[str]) -> dict[str, bytes]:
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
