"""Git side: snapshot scheduling (sampled cadence) and git log mining for C8 (hotspots, change coupling)."""

from __future__ import annotations

import bisect
import datetime as dt
import re
import sqlite3
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def git_bytes(repo: Path, *args: str, input: bytes | None = None) -> bytes:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True, input=input).stdout


# ---------------------------------------------------------------------------------------------- scheduling

@dataclass
class Planned:
    sha: str
    date: int
    tier: str
    author: str
    message: str


DEFAULT_CADENCE = {"daily_days": 90, "weekly_days": 730}


def plan_snapshots(repo: Path, rev: str = "HEAD", cadence: dict | None = None, since: str | None = None) -> list[Planned]:
    """Sampled commits on the first-parent (main) history, newest first.

    Last 3 months: last commit of each day; 3-24 months: last commit of each ISO week; older: last of each month.
    Windows are measured back from the date of `rev` (not today), so results do not drift with the clock.
    """
    cad = {**DEFAULT_CADENCE, **(cadence or {})}
    args = ["log", "--first-parent", "--format=%H%x1f%ct%x1f%an%x1f%s", rev]
    if since:
        args.insert(1, f"--since={since}")
    rows = [l.split("\x1f", 3) for l in git(repo, *args).splitlines() if l]
    if not rows:
        return []
    head_date = int(rows[0][1])
    seen = set()
    out = []
    for sha, ct, author, msg in rows:  # newest first: the first commit seen per bucket is its last commit
        t = int(ct)
        age = (head_date - t) / 86400
        d = dt.datetime.fromtimestamp(t, dt.UTC)
        if age <= cad["daily_days"]:
            tier, bucket = "day", d.strftime("%Y-%m-%d")
        elif age <= cad["weekly_days"]:
            iso = d.isocalendar()
            tier, bucket = "week", f"{iso[0]}-W{iso[1]:02d}"
        else:
            tier, bucket = "month", d.strftime("%Y-%m")
        if (tier, bucket) in seen:
            continue
        seen.add((tier, bucket))
        out.append(Planned(sha, t, tier, author, msg[:200]))
    return out


# ---------------------------------------------------------------------------------------------- git mining

BOT = re.compile(r"\[bot\]|dependabot|renovate|github-actions|greenkeeper|snyk-bot", re.I)
NOISE_FILES = 50  # commits touching more files are formatting runs, mass moves, license headers...


def mine(con: sqlite3.Connection, repo: Path, rev: str = "HEAD") -> int:
    """Rebuild git_commit/git_change from `git log` with rename tracking. Returns the number of commits."""
    raw = git_bytes(repo, "log", "--no-merges", "-M", "--name-status", "--reverse", "-z",
                    "--format=%x1e%H%x1f%ct%x1f%an%x1f%s", rev).decode("utf-8", errors="replace")
    con.execute("DELETE FROM git_commit")
    con.execute("DELETE FROM git_change")
    cur: dict[str, int] = {}
    next_fid = 0
    commits, changes = [], []
    for block in raw.split("\x1e")[1:]:
        head, _, body = block.partition("\n")
        sha, ct, author, msg = (head.split("\x1f", 3) + ["", "", "", ""])[:4]
        tokens = [t for t in body.replace("\n", "\0").split("\0") if t != ""]
        i = 0
        paths = []
        while i < len(tokens):
            st = tokens[i]
            if st[:1] in ("R", "C") and i + 2 < len(tokens) + 1:
                old, new = tokens[i + 1], tokens[i + 2]
                if st[0] == "R":
                    fid = cur.pop(old, None)
                else:
                    fid = None
                if fid is None:
                    fid = next_fid
                    next_fid += 1
                cur[new] = fid
                paths.append((new, fid))
                i += 3
            elif st[:1] in ("A", "M", "D", "T"):
                p = tokens[i + 1] if i + 1 < len(tokens) else ""
                fid = cur.get(p)
                if fid is None:
                    fid = next_fid
                    next_fid += 1
                    cur[p] = fid
                if st[0] == "D":
                    cur.pop(p, None)
                paths.append((p, fid))
                i += 2
            else:
                i += 1
        noise = int(len(paths) > NOISE_FILES or bool(BOT.search(author)))
        commits.append((sha, int(ct), author, msg[:300], len(paths), noise))
        changes += [(sha, int(ct), p, fid) for p, fid in paths]
    con.executemany("INSERT OR REPLACE INTO git_commit VALUES (?,?,?,?,?,?)", commits)
    con.executemany("INSERT INTO git_change VALUES (?,?,?,?)", changes)
    con.commit()
    return len(commits)


class GitFacts:
    """In-memory index over git_change for fast per-snapshot churn and co-change queries."""

    WINDOW = 365 * 86400

    def __init__(self, con: sqlite3.Connection):
        self.path_hist: dict[str, list[tuple[int, int]]] = defaultdict(list)  # path -> [(date, fid)]
        self.fid_dates: dict[int, list[int]] = defaultdict(list)  # fid -> sorted dates (non-noise commits)
        self.commits: list[tuple[int, str, list[int]]] = []  # (date, sha, fids) for non-noise commits
        noise = {r[0] for r in con.execute("SELECT sha FROM git_commit WHERE noise=1")}
        authors = {r[0]: r[1] for r in con.execute("SELECT sha, author FROM git_commit")}
        by_commit: dict[str, list[int]] = defaultdict(list)
        dates: dict[str, int] = {}
        for sha, date, path, fid in con.execute("SELECT sha, date, path, fid FROM git_change ORDER BY date, rowid"):
            self.path_hist[path].append((date, fid))
            if sha not in noise:
                self.fid_dates[fid].append(date)
                by_commit[sha].append(fid)
                dates[sha] = date
        for sha, fids in by_commit.items():
            self.commits.append((dates[sha], sha, fids))
        self.commits.sort()
        self.commit_dates = [c[0] for c in self.commits]
        self.authors = authors
        for v in self.fid_dates.values():
            v.sort()

    def fid(self, path: str, date: int) -> int | None:
        h = self.path_hist.get(path)
        if not h:
            return None
        k = bisect.bisect_right(h, (date, 1 << 62)) - 1
        return h[k][1] if k >= 0 else None

    def churn(self, fid: int | None, date: int) -> int:
        if fid is None:
            return 0
        ds = self.fid_dates.get(fid, [])
        return bisect.bisect_right(ds, date) - bisect.bisect_right(ds, date - self.WINDOW)

    def co_changes(self, fid_to_path: dict[int, str], date: int, max_files: int = 30) -> tuple[Counter, Counter]:
        """Pair and single counts over the window, on files present in the snapshot."""
        lo = bisect.bisect_right(self.commit_dates, date - self.WINDOW)
        hi = bisect.bisect_right(self.commit_dates, date)
        pairs: Counter = Counter()
        singles: Counter = Counter()
        for _, _, fids in self.commits[lo:hi]:
            ps = sorted({fid_to_path[f] for f in fids if f in fid_to_path})
            if len(ps) > max_files:
                continue
            singles.update(ps)
            for i in range(len(ps)):
                for j in range(i + 1, len(ps)):
                    pairs[(ps[i], ps[j])] += 1
        return pairs, singles
