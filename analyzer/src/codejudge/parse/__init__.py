"""Language dispatch for parsing."""

from __future__ import annotations

from .common import ParsedFile
from .java import parse_java
from .ts import parse_ts


def parse_file(path: str, source: bytes) -> ParsedFile | None:
    if path.endswith(".java"):
        return parse_java(path, source)
    if path.endswith((".ts", ".tsx")) and not path.endswith(".d.ts"):
        return parse_ts(path, source)
    return None
