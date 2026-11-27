"""Java parsing with tree-sitter: package, imports, types, methods (+ complexity), type references."""

from __future__ import annotations

import re

from .common import Function, Import, ParsedFile, TypeDecl, attribute_decisions, captures, count_loc, parser, text

LANG = "java"

TYPES = "[(class_declaration) (interface_declaration) (enum_declaration) (record_declaration) (annotation_type_declaration)]"

Q_MAIN = f"""
(package_declaration [(scoped_identifier) (identifier)] @pkg)
(import_declaration) @import
{TYPES} @type
[(method_declaration) (constructor_declaration) (compact_constructor_declaration)] @fn
[(if_statement) (for_statement) (enhanced_for_statement) (while_statement) (do_statement)
 (catch_clause) (ternary_expression)] @decision
(binary_expression operator: ["&&" "||"]) @decision
(switch_label) @case
(type_identifier) @ref
(method_invocation object: (identifier) @ref)
(field_access object: (identifier) @ref)
"""

TYPE_NODE_TYPES = {
    "class_declaration",
    "interface_declaration",
    "enum_declaration",
    "record_declaration",
    "annotation_type_declaration",
}
IMPORT_RE = re.compile(r"import\s+(static\s+)?([\w.]+?)(\.\*)?\s*;")


def _type_name(node) -> str:
    parts = []
    cur = node
    while cur is not None:
        if cur.type in TYPE_NODE_TYPES:
            name = cur.child_by_field_name("name")
            if name is not None:
                parts.append(text(name))
        cur = cur.parent
    return ".".join(reversed(parts))


def parse_java(path: str, source: bytes) -> ParsedFile:
    tree = parser(LANG).parse(source)
    caps = captures(LANG, Q_MAIN, tree.root_node)
    pf = ParsedFile(path=path, lang=LANG, loc=count_loc(source))

    if caps.get("pkg"):
        pf.package = text(caps["pkg"][0])

    for node in caps.get("import", []):
        m = IMPORT_RE.search(text(node))
        if not m:
            continue
        static, spec, star = m.groups()
        kind = "wildcard" if star and not static else ("static" if static else "import")
        pf.imports.append(Import(spec=spec, line=node.start_point[0] + 1, kind=kind))

    for node in sorted(caps.get("type", []), key=lambda n: n.start_byte):
        name = _type_name(node)
        if name:
            pf.types.append(
                TypeDecl(
                    name=name,
                    start=node.start_point[0] + 1,
                    end=node.end_point[0] + 1,
                    top_level="." not in name,
                )
            )

    fn_nodes = sorted(caps.get("fn", []), key=lambda n: n.start_byte)
    decisions = list(caps.get("decision", []))
    decisions += [n for n in caps.get("case", []) if text(n).startswith("case")]
    counts = attribute_decisions(fn_nodes, decisions)
    for node, c in zip(fn_nodes, counts):
        name_node = node.child_by_field_name("name")
        owner = _type_name(node.parent) if node.parent is not None else ""
        name = text(name_node) if name_node is not None else "<init>"
        pf.functions.append(
            Function(
                name=f"{owner}.{name}" if owner else name,
                start=node.start_point[0] + 1,
                end=node.end_point[0] + 1,
                ccn=1 + c,
            )
        )

    for node in sorted(caps.get("ref", []), key=lambda n: n.start_byte):
        t = text(node)
        if t[:1].isupper() and t not in pf.refs:
            pf.refs[t] = node.start_point[0] + 1
    return pf
