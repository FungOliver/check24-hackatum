"""tree-sitter helpers shared by the language plugins."""

from __future__ import annotations

from functools import cache


@cache
def parser(lang: str):
    import tree_sitter_language_pack as tslp

    return tslp.get_parser(lang)


@cache
def query(lang: str, src: str):
    import tree_sitter as ts
    import tree_sitter_language_pack as tslp

    return ts.Query(tslp.get_language(lang), src)


def captures(lang: str, src: str, data: bytes) -> dict[str, list]:
    import tree_sitter as ts

    root = parser(lang).parse(data).root_node
    return ts.QueryCursor(query(lang, src)).captures(root)


def text(node) -> str:
    return node.text.decode("utf-8", "replace") if node.text is not None else ""
