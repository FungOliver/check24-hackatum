"""Shared parse data structures and helpers (tree-sitter based, deterministic)."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field

import tree_sitter as ts
import tree_sitter_language_pack as tslp


@dataclass
class Function:
    name: str
    start: int  # 1-based line
    end: int
    ccn: int  # cyclomatic complexity: 1 + decision points


@dataclass
class TypeDecl:
    name: str  # dotted for nested types: Outer.Inner
    start: int
    end: int
    top_level: bool


@dataclass
class Import:
    spec: str
    line: int
    kind: str  # import | static | wildcard | dynamic | reexport


@dataclass
class ParsedFile:
    path: str
    lang: str
    loc: int
    package: str = ""
    functions: list[Function] = field(default_factory=list)
    types: list[TypeDecl] = field(default_factory=list)
    imports: list[Import] = field(default_factory=list)
    refs: dict[str, int] = field(default_factory=dict)  # identifier -> first line (Java same-package refs)

    @property
    def decisions(self) -> int:
        return sum(f.ccn - 1 for f in self.functions)

    @property
    def max_ccn(self) -> int:
        return max((f.ccn for f in self.functions), default=0)


_parsers: dict[str, ts.Parser] = {}
_queries: dict[tuple[str, str], ts.Query] = {}


def parser(lang: str) -> ts.Parser:
    if lang not in _parsers:
        _parsers[lang] = tslp.get_parser(lang)
    return _parsers[lang]


def query(lang: str, src: str) -> ts.Query:
    key = (lang, src)
    if key not in _queries:
        _queries[key] = ts.Query(tslp.get_language(lang), src)
    return _queries[key]


def captures(lang: str, src: str, node: ts.Node) -> dict[str, list[ts.Node]]:
    return ts.QueryCursor(query(lang, src)).captures(node)


def text(node: ts.Node) -> str:
    return node.text.decode("utf-8", errors="replace") if node.text is not None else ""


def count_loc(source: bytes) -> int:
    """Non-blank lines that are not comment-only (heuristic, deterministic)."""
    n = 0
    for line in source.decode("utf-8", errors="replace").splitlines():
        s = line.strip()
        if s and not s.startswith(("//", "/*", "*", "*/")):
            n += 1
    return n


def attribute_decisions(fn_nodes: list[ts.Node], decision_nodes: list[ts.Node]) -> list[int]:
    """Count decision points per function, attributing each to its innermost enclosing function."""
    order = sorted(range(len(fn_nodes)), key=lambda i: (fn_nodes[i].start_byte, -fn_nodes[i].end_byte))
    starts = [fn_nodes[i].start_byte for i in order]
    counts = [0] * len(fn_nodes)
    for d in decision_nodes:
        b = d.start_byte
        k = bisect_right(starts, b) - 1
        while k >= 0:
            fn = fn_nodes[order[k]]
            if fn.start_byte <= b < fn.end_byte:
                counts[order[k]] += 1
                break
            k -= 1
    return counts
