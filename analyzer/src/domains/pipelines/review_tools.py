"""Read-only code tools for the reviewer agent, over the analysed commit only.

Files come from git objects at the analysed sha (the tree from the ingest stage), never from the working tree, so the
agent can only see what the analysis saw and cannot escape the repository. Output is capped per call.
"""

from __future__ import annotations

import posixpath
import subprocess
from pathlib import Path

from .. import git

MAX_LINES = 150  # per read_file call
MAX_HITS = 40  # per grep call
MAX_ENTRIES = 150  # per list_dir call
LINE_CHARS = 200

SPECS = [
    {
        "name": "read_file",
        "description": "Read lines of a file of the repository (at the analysed commit). Returns 'line: text' rows, "
                       f"at most {MAX_LINES} lines per call.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "repository path, as in FACTS"},
                "start": {"type": "integer", "description": "first line, from 1", "default": 1},
                "end": {"type": "integer", "description": "last line (inclusive)"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "grep",
        "description": f"Search the repository with an extended regular expression. Returns up to {MAX_HITS} "
                       "'path:line: text' hits. Use path_prefix to limit the search to a folder.",
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "extended regex, e.g. 'class OrderEntity\\b'"},
                "path_prefix": {"type": "string", "description": "folder to search in, e.g. 'src/Core/Checkout/'"},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "list_dir",
        "description": "List the files and folders directly inside a folder of the repository.",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "folder path, '' for the root"}},
            "required": ["path"],
        },
    },
]


class Tools:
    def __init__(self, repo: Path, sha: str, tree: dict[str, str]):
        self.repo, self.sha, self.tree = repo, sha, tree
        self._text: dict[str, list[str] | None] = {}

    def lines(self, path: str) -> list[str] | None:
        """The file's lines at the analysed commit, or None if it is not in the tree (or not text)."""
        if path not in self._text:
            blob = self.tree.get(path)
            data = git.blobs(self.repo, [blob]).get(blob) if blob else None
            self._text[path] = None if data is None or b"\0" in data[:4096] else data.decode("utf-8", "replace").splitlines()
        return self._text[path]

    def call(self, name: str, args: dict) -> str:
        try:
            if name == "read_file":
                return self.read_file(str(args.get("path", "")), int(args.get("start") or 1), args.get("end"))
            if name == "grep":
                return self.grep(str(args.get("pattern", "")), str(args.get("path_prefix") or ""))
            if name == "list_dir":
                return self.list_dir(str(args.get("path") or ""))
        except (TypeError, ValueError) as e:
            return f"error: bad arguments: {e}"
        return f"error: unknown tool {name}"

    def read_file(self, path: str, start: int = 1, end=None) -> str:
        path = path.strip().lstrip("/")
        lines = self.lines(path)
        if lines is None:
            return f"error: {path} is not a text file at the analysed commit"
        start = max(1, start)
        end = min(len(lines), int(end) if end else start + MAX_LINES - 1, start + MAX_LINES - 1)
        rows = [f"{k}: {lines[k - 1][:LINE_CHARS]}" for k in range(start, end + 1)]
        more = f"\n[file has {len(lines)} lines; showing {start}-{end}]" if end < len(lines) or start > 1 else ""
        return "\n".join(rows) + more

    def grep(self, pattern: str, prefix: str = "") -> str:
        if not pattern:
            return "error: empty pattern"
        cmd = ["git", "-C", str(self.repo), "grep", "-n", "-I", "-E", "--max-count=5", "-e", pattern, self.sha]
        if prefix:
            cmd += ["--", prefix.strip().lstrip("/")]
        try:
            p = subprocess.run(cmd, capture_output=True, timeout=30)
        except subprocess.TimeoutExpired:
            return "error: search took too long; use a narrower path_prefix"
        if p.returncode == 1:
            return "no matches"
        if p.returncode != 0:
            return "error: " + p.stderr.decode("utf-8", "replace").strip()[:300]
        hits = []
        for row in p.stdout.decode("utf-8", "replace").splitlines():
            parts = row.split(":", 3)  # <sha>:<path>:<line>:<text>
            if len(parts) == 4:
                hits.append(f"{parts[1]}:{parts[2]}: {parts[3].strip()[:LINE_CHARS]}")
        extra = f"\n[{len(hits) - MAX_HITS} more hits not shown]" if len(hits) > MAX_HITS else ""
        return "\n".join(hits[:MAX_HITS]) + extra

    def list_dir(self, path: str) -> str:
        path = path.strip().strip("/")
        pre = path + "/" if path else ""
        entries = sorted({(p[len(pre):].split("/", 1)[0] + ("/" if "/" in p[len(pre):] else "")) for p in self.tree if p.startswith(pre)})
        if not entries:
            return f"error: no folder {path!r} at the analysed commit"
        extra = f"\n[{len(entries) - MAX_ENTRIES} more entries]" if len(entries) > MAX_ENTRIES else ""
        return "\n".join(entries[:MAX_ENTRIES]) + extra

    def verify(self, path: str, line: int, quote: str) -> str | None:
        """The real text of path:line if `quote` matches it (whitespace-insensitive, may be shortened); else None."""
        path = posixpath.normpath(path.strip().lstrip("/"))
        lines = self.lines(path)
        if lines is None or not 0 < line <= len(lines):
            return None
        real = " ".join(lines[line - 1].split())
        q = " ".join(quote.strip().strip("`").split())
        if len(q) >= 8 and (q in real or (len(real) >= 8 and real in q) or q[:40] in real):
            return lines[line - 1].strip()[:LINE_CHARS]
        return None
