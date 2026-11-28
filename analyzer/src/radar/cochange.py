"""Co-change counting shared by the change-coupling and the domain-violation views.

For every commit in a time window, +1 between every pair of code files it touches. Left out: bot commits, commits
touching more than `max_files` code files and (optionally) commits whose message reads like a refactoring; test code,
generated code, tool configuration and hidden paths.
"""

from __future__ import annotations

import re
import sqlite3
from collections import defaultdict

from .extract import GENERATED_PATH, TEST_PATH, VENDORED, classify_path
from .history import BOT

SOURCE_EXT = re.compile(r"\.(rs|c|cc|cpp|cxx|h|hh|hpp|m|mm|swift|rb|scala|sc|kt|kts|dart|ex|exs|erl|hs|ml|fs|clj|cljs|lua|r|jl|zig|nim|"
                        r"vue|svelte|sh|bash|ps1|sql|proto|graphql|cs|go|py|java|ts|tsx|js|jsx|mjs|cjs|php)$")
# test support code that the general test pattern does not catch (benchmarks, test utils, fixtures, e2e runners)
TEST_SUPPORT = re.compile(r"(^|/)([\w-]*test[-_]?utils?|[\w-]*-testing|testing|fixtures?|mock-data|mocks?|micro)?benchmarks?/|"
                          r"(^|/)([\w-]*test[-_]?utils?|[\w-]*-testing|fixtures?|mock-data|__mocks__|cypress|playwright|vitest-config)/|"
                          r"\.(cy|e2e|bench)\.[a-z]+$|\.(test|spec)\.(mjs|cjs|mts|cts)$|\.(test|spec)[.-][\w.-]+\.[a-z]+$|"
                          r"(^|/)[\w.-]*(vitest|jest|karma|stryker)[\w.-]*\.(ts|js|mjs|cjs|mts|cts)$|"
                          r"(^|/)(playwright|cypress)[\w.-]*\.config[\w.-]*\.[a-z]+$|"
                          r"(^|/)\.[^/]+(/|$)", re.I)  # hidden folders and files: tooling (.github, .claude, .agents, .eslintrc.js ...)

# tool configuration that changes with everything (lint rule updates, build tweaks) and links unrelated files
TOOL_CONFIG = re.compile(r"(^|/)(eslint|prettier|stylelint|babel|webpack|rollup|vite|vitest|tsup|esbuild|tailwind|postcss|commitlint|"
                         r"lint-staged|biome|turbo|nx|karma|jest|svelte|next|nuxt|astro|remix|metro|tsconfig)[\w.-]*\.(js|cjs|mjs|ts|cts|mts|json)$|"
                         r"\.config\.(js|cjs|mjs|ts|cts|mts)$|(^|/)(eslint|eslint-rules|eslint-plugin[\w-]*|lint-rules)/")

# commit messages of mass changes that say nothing about how the code belongs together
REFACTOR = re.compile(
    # the subject starts (after an optional "Area:" prefix) with what the commit does: a refactoring or mass change
    r"^\s*(?:[\w .&/()-]{1,40}:\s*)?(?:\[[^\]]*\]\s*)?"
    r"(refactor\w*|renam\w*|mov(e|es|ed|ing)\b|reformat\w*|format (the )?code|apply (prettier|spotless|formatting|linter)|"
    r"lint\w*|migrat\w*|clean[- ]?up|bump\w*|upgrad\w*|update (the )?(license|copyright)|codemod|sort imports)", re.I)


def compute(con: sqlite3.Connection, start: int, end: int, max_files: int, skip_refactors: bool, period: str) -> dict:
    """Commits with start < date <= end. The result is what /api/cochange returns, plus `commit_info` (sha, date,
    author, subject of every counted commit, aligned with `commit_files`) for server-side use only."""
    by_commit: dict[str, set[int]] = defaultdict(set)
    info: dict[str, tuple[str, str, int]] = {}
    latest_path: dict[int, tuple[int, str]] = {}
    for sha, date, path, fid, author, message in con.execute(
            "SELECT ch.sha, ch.date, ch.path, ch.fid, cm.author, cm.message FROM git_change ch JOIN git_commit cm ON cm.sha=ch.sha "
            "WHERE ch.date>? AND ch.date<=? ORDER BY ch.date", (start, end)):
        info[sha] = (author or "", message or "", date)
        # tests, test support, generated code and tool configuration would dominate and say nothing about structure
        if TEST_PATH.search(path) or TEST_SUPPORT.search(path) or GENERATED_PATH.search(path) or TOOL_CONFIG.search(path):
            continue
        cls = classify_path(path)
        # any common source language counts here, not just the five the structure analysis parses
        if not (cls is not None and cls[1] == "code") and not (SOURCE_EXT.search(path) and not VENDORED.search(path)):
            continue
        by_commit[sha].add(fid)
        if fid not in latest_path or date >= latest_path[fid][0]:
            latest_path[fid] = (date, path)
    pairs: dict[tuple[int, int], int] = defaultdict(int)
    commits_per_file: dict[int, int] = defaultdict(int)
    kept: list[tuple[str, list[int]]] = []
    skipped = {"bots": 0, "large": 0, "refactor": 0}
    dropped = []
    for sha, fids in by_commit.items():
        author, message, _ = info[sha]
        reason = ("bots" if BOT.search(author) else "large" if len(fids) > max_files
                  else "refactor" if skip_refactors and REFACTOR.search(message) else None)
        if reason:
            skipped[reason] += 1
            dropped.append({"sha": sha, "files": len(fids), "reason": reason, "message": message[:140]})
            continue
        fl = sorted(fids)
        kept.append((sha, fl))
        for f in fl:
            commits_per_file[f] += 1
        for a in range(len(fl)):
            for b in range(a + 1, len(fl)):
                pairs[(fl[a], fl[b])] += 1
    index = {fid: k for k, fid in enumerate(sorted(commits_per_file, key=lambda f: latest_path[f][1]))}
    files = [{"path": latest_path[f][1], "commits": commits_per_file[f]} for f in sorted(index, key=index.get)]
    dropped.sort(key=lambda x: (-x["files"], x["sha"]))
    return {
        "period": period, "start": start, "end": end, "commits": len(kept),
        "skipped": skipped, "skipped_large": sum(skipped.values()), "largest_skipped": dropped[:12],
        "files": files,
        "pairs": [[index[a], index[b], w] for (a, b), w in pairs.items()],
        # the files of every counted commit, so the browser can count distinct commits per (grouped) node
        "commit_files": [[index[f] for f in fl] for _, fl in kept],
        "max_files": max_files, "skip_refactors": skip_refactors,
        "commit_info": [{"sha": sha, "date": info[sha][2], "author": info[sha][0], "subject": info[sha][1].split("\n", 1)[0][:140]}
                        for sha, _ in kept],
    }


def public(d: dict) -> dict:
    """The response without the server-side extras."""
    return {k: v for k, v in d.items() if k != "commit_info"}
