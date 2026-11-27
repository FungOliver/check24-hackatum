"""TypeScript/TSX parsing with tree-sitter: imports (static, re-export, dynamic), types, functions (+ complexity)."""

from __future__ import annotations

from .common import Function, Import, ParsedFile, TypeDecl, attribute_decisions, captures, count_loc, parser, text

Q_MAIN = """
(import_statement source: (string) @import)
(export_statement source: (string) @reexport)
(call_expression function: (import) arguments: (arguments . (string) @dynamic))
[(class_declaration) (abstract_class_declaration) (interface_declaration) (enum_declaration)
 (type_alias_declaration)] @type
[(function_declaration) (generator_function_declaration) (method_definition) (function_expression)] @fn
(arrow_function) @arrow
[(if_statement) (for_statement) (for_in_statement) (while_statement) (do_statement)
 (catch_clause) (ternary_expression) (switch_case)] @decision
(binary_expression operator: ["&&" "||" "??"]) @decision
"""

NAMED_ARROW_PARENTS = {"variable_declarator", "public_field_definition", "pair"}


def _fn_name(node) -> str:
    name = node.child_by_field_name("name")
    if name is None and node.type == "arrow_function" and node.parent is not None:
        p = node.parent
        name = p.child_by_field_name("name") or p.child_by_field_name("key")
    base = text(name) if name is not None else "<anonymous>"
    cur = node.parent
    while cur is not None:
        if cur.type in ("class_declaration", "abstract_class_declaration"):
            cls = cur.child_by_field_name("name")
            if cls is not None:
                return f"{text(cls)}.{base}"
        cur = cur.parent
    return base


def _is_top_level(node) -> bool:
    p = node.parent
    while p is not None and p.type in ("export_statement",):
        p = p.parent
    return p is not None and p.type == "program"


def parse_ts(path: str, source: bytes) -> ParsedFile:
    lang = "tsx" if path.endswith(".tsx") else "typescript"
    tree = parser(lang).parse(source)
    caps = captures(lang, Q_MAIN, tree.root_node)
    pf = ParsedFile(path=path, lang="typescript", loc=count_loc(source))

    for kind in ("import", "reexport", "dynamic"):
        for node in caps.get(kind, []):
            spec = text(node)[1:-1]
            if spec:
                pf.imports.append(Import(spec=spec, line=node.start_point[0] + 1, kind=kind))
    pf.imports.sort(key=lambda i: (i.line, i.spec))

    for node in sorted(caps.get("type", []), key=lambda n: n.start_byte):
        name = node.child_by_field_name("name")
        if name is not None:
            pf.types.append(
                TypeDecl(
                    name=text(name),
                    start=node.start_point[0] + 1,
                    end=node.end_point[0] + 1,
                    top_level=_is_top_level(node),
                )
            )

    fn_nodes = list(caps.get("fn", []))
    fn_nodes += [n for n in caps.get("arrow", []) if n.parent is not None and n.parent.type in NAMED_ARROW_PARENTS]
    fn_nodes.sort(key=lambda n: n.start_byte)
    counts = attribute_decisions(fn_nodes, caps.get("decision", []))
    for node, c in zip(fn_nodes, counts):
        pf.functions.append(
            Function(name=_fn_name(node), start=node.start_point[0] + 1, end=node.end_point[0] + 1, ccn=1 + c)
        )
    return pf
