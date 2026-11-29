"""Self-contained tree-sitter parsing and dependency resolution for Java and TypeScript/TSX.

Other languages come from the caller as LanguageHooks (RepoConfig.language_hooks): the hook reads imports and resolves
them, and `measure` fills in functions, complexity and types from the GRAMMARS table."""

from __future__ import annotations

import json
import posixpath
import re
from bisect import bisect_right
from dataclasses import dataclass, field

import tree_sitter as ts
import tree_sitter_language_pack as tslp


@dataclass
class Function:
    name: str
    start: int
    end: int
    ccn: int


@dataclass
class TypeDecl:
    name: str
    start: int
    end: int
    top_level: bool


@dataclass
class Import:
    spec: str
    line: int
    kind: str


@dataclass
class ParsedFile:
    path: str
    lang: str
    loc: int
    package: str = ""
    functions: list[Function] = field(default_factory=list)
    types: list[TypeDecl] = field(default_factory=list)
    imports: list[Import] = field(default_factory=list)
    refs: dict[str, int] = field(default_factory=dict)
    facts: object = None  # a LanguageHook's own data for its resolve step

    @property
    def decisions(self) -> int:
        return sum(f.ccn - 1 for f in self.functions)

    @property
    def max_ccn(self) -> int:
        return max((f.ccn for f in self.functions), default=0)


@dataclass(frozen=True, order=True)
class Edge:
    src: str
    dst: str
    line: int
    kind: str


_parsers: dict[str, ts.Parser] = {}
_queries: dict[tuple[str, str], ts.Query] = {}


def _parser(lang: str) -> ts.Parser:
    if lang not in _parsers:
        _parsers[lang] = tslp.get_parser(lang)
    return _parsers[lang]


def _query(lang: str, src: str) -> ts.Query:
    key = (lang, src)
    if key not in _queries:
        _queries[key] = ts.Query(tslp.get_language(lang), src)
    return _queries[key]


def _captures(lang: str, src: str, node: ts.Node) -> dict[str, list[ts.Node]]:
    return ts.QueryCursor(_query(lang, src)).captures(node)


def _text(node: ts.Node) -> str:
    return node.text.decode("utf-8", errors="replace") if node.text is not None else ""


def count_loc(source: bytes) -> int:
    """Non-blank lines that are not comment-only."""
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


# ---------------------------------------------------------------- Java

JAVA_TYPES = (
    "[(class_declaration) (interface_declaration) (enum_declaration) "
    "(record_declaration) (annotation_type_declaration)]"
)

JAVA_Q_MAIN = f"""
(package_declaration [(scoped_identifier) (identifier)] @pkg)
(import_declaration) @import
{JAVA_TYPES} @type
[(method_declaration) (constructor_declaration) (compact_constructor_declaration)] @fn
[(if_statement) (for_statement) (enhanced_for_statement) (while_statement) (do_statement)
 (catch_clause) (ternary_expression)] @decision
(binary_expression operator: ["&&" "||"]) @decision
(switch_label) @case
(type_identifier) @ref
(method_invocation object: (identifier) @ref)
(field_access object: (identifier) @ref)
"""

JAVA_TYPE_NODE_TYPES = {
    "class_declaration",
    "interface_declaration",
    "enum_declaration",
    "record_declaration",
    "annotation_type_declaration",
}
JAVA_IMPORT_RE = re.compile(r"import\s+(static\s+)?([\w.]+?)(\.\*)?\s*;")


def _java_type_name(node: ts.Node) -> str:
    parts = []
    cur: ts.Node | None = node
    while cur is not None:
        if cur.type in JAVA_TYPE_NODE_TYPES:
            name = cur.child_by_field_name("name")
            if name is not None:
                parts.append(_text(name))
        cur = cur.parent
    return ".".join(reversed(parts))


def parse_java(path: str, source: bytes) -> ParsedFile:
    tree = _parser("java").parse(source)
    caps = _captures("java", JAVA_Q_MAIN, tree.root_node)
    pf = ParsedFile(path=path, lang="java", loc=count_loc(source))

    if caps.get("pkg"):
        pf.package = _text(caps["pkg"][0])

    for node in caps.get("import", []):
        m = JAVA_IMPORT_RE.search(_text(node))
        if not m:
            continue
        static, spec, star = m.groups()
        kind = "wildcard" if star and not static else ("static" if static else "import")
        pf.imports.append(Import(spec=spec, line=node.start_point[0] + 1, kind=kind))

    for node in sorted(caps.get("type", []), key=lambda n: n.start_byte):
        name = _java_type_name(node)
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
    decisions += [n for n in caps.get("case", []) if _text(n).startswith("case")]
    counts = attribute_decisions(fn_nodes, decisions)
    for node, c in zip(fn_nodes, counts):
        name_node = node.child_by_field_name("name")
        owner = _java_type_name(node.parent) if node.parent is not None else ""
        name = _text(name_node) if name_node is not None else "<init>"
        pf.functions.append(
            Function(
                name=f"{owner}.{name}" if owner else name,
                start=node.start_point[0] + 1,
                end=node.end_point[0] + 1,
                ccn=1 + c,
            )
        )

    for node in sorted(caps.get("ref", []), key=lambda n: n.start_byte):
        t = _text(node)
        if t[:1].isupper() and t not in pf.refs:
            pf.refs[t] = node.start_point[0] + 1
    return pf


# ---------------------------------------------------------------- TypeScript / TSX

TS_Q_MAIN = """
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


def _ts_fn_name(node: ts.Node) -> str:
    name = node.child_by_field_name("name")
    if name is None and node.type == "arrow_function" and node.parent is not None:
        p = node.parent
        name = p.child_by_field_name("name") or p.child_by_field_name("key")
    base = _text(name) if name is not None else "<anonymous>"
    cur = node.parent
    while cur is not None:
        if cur.type in ("class_declaration", "abstract_class_declaration"):
            cls = cur.child_by_field_name("name")
            if cls is not None:
                return f"{_text(cls)}.{base}"
        cur = cur.parent
    return base


def _ts_is_top_level(node: ts.Node) -> bool:
    p = node.parent
    while p is not None and p.type in ("export_statement",):
        p = p.parent
    return p is not None and p.type == "program"


def parse_ts(path: str, source: bytes) -> ParsedFile:
    lang = "tsx" if path.endswith(".tsx") else "typescript"
    tree = _parser(lang).parse(source)
    caps = _captures(lang, TS_Q_MAIN, tree.root_node)
    pf = ParsedFile(path=path, lang="typescript", loc=count_loc(source))

    for kind in ("import", "reexport", "dynamic"):
        for node in caps.get(kind, []):
            spec = _text(node)[1:-1]
            if spec:
                pf.imports.append(Import(spec=spec, line=node.start_point[0] + 1, kind=kind))
    pf.imports.sort(key=lambda i: (i.line, i.spec))

    for node in sorted(caps.get("type", []), key=lambda n: n.start_byte):
        name = node.child_by_field_name("name")
        if name is not None:
            pf.types.append(
                TypeDecl(
                    name=_text(name),
                    start=node.start_point[0] + 1,
                    end=node.end_point[0] + 1,
                    top_level=_ts_is_top_level(node),
                )
            )

    fn_nodes = list(caps.get("fn", []))
    fn_nodes += [n for n in caps.get("arrow", []) if n.parent is not None and n.parent.type in NAMED_ARROW_PARENTS]
    fn_nodes.sort(key=lambda n: n.start_byte)
    counts = attribute_decisions(fn_nodes, caps.get("decision", []))
    for node, c in zip(fn_nodes, counts):
        pf.functions.append(
            Function(name=_ts_fn_name(node), start=node.start_point[0] + 1, end=node.end_point[0] + 1, ccn=1 + c)
        )
    return pf


def parse_file(path: str, source: bytes) -> ParsedFile | None:
    if path.endswith(".java"):
        return parse_java(path, source)
    if path.endswith((".ts", ".tsx")):
        return parse_ts(path, source)
    return None


# ---------------------------------------------------------------- Other languages (supplied by the caller)


class LanguageHook:
    """A language codedrift does not parse itself. `parse` returns a ParsedFile (keep what `resolve` needs in
    `facts`) or None; `resolve` turns the files of this language into edges. `aux_names` are the basenames of other
    files `resolve` needs (e.g. go.mod), handed over as path -> text."""

    name: str = ""
    aux_names: tuple[str, ...] = ()

    def handles(self, path: str) -> bool:
        return False

    def parse(self, path: str, source: bytes) -> ParsedFile | None:
        return None

    def resolve(self, files: dict[str, ParsedFile], aux: dict[str, str]) -> list[Edge]:
        return []


@dataclass(frozen=True)
class Grammar:
    """Node kinds of a tree-sitter grammar for function metrics. Kinds the installed grammar lacks are ignored."""

    functions: tuple[str, ...]
    types: tuple[str, ...]
    decisions: tuple[str, ...]  # each node is one decision point
    binary_ops: tuple[str, ...] = ()  # operators of binary_expression that branch


GRAMMARS = {
    "python": Grammar(
        functions=("function_definition",),
        types=("class_definition",),
        decisions=("if_statement", "elif_clause", "for_statement", "while_statement", "except_clause",
                   "conditional_expression", "case_clause", "for_in_clause", "if_clause", "boolean_operator"),
    ),
    "php": Grammar(
        functions=("function_definition", "method_declaration", "anonymous_function", "arrow_function"),
        types=("class_declaration", "interface_declaration", "trait_declaration", "enum_declaration"),
        decisions=("if_statement", "else_if_clause", "for_statement", "foreach_statement", "while_statement",
                   "do_statement", "catch_clause", "conditional_expression", "case_statement",
                   "match_conditional_expression"),
        binary_ops=("&&", "||", "??", "and", "or"),
    ),
}

_grammar_queries: dict[str, str] = {}


def _grammar_query(lang: str) -> str:
    if lang not in _grammar_queries:
        g, language = GRAMMARS[lang], tslp.get_language(lang)
        parts = []
        for cap, kinds in (("fn", g.functions), ("type", g.types), ("decision", g.decisions)):
            known = [k for k in kinds if language.id_for_node_kind(k, True)]
            if known:
                parts.append("[" + " ".join(f"({k})" for k in known) + f"] @{cap}")
        if g.binary_ops and language.id_for_node_kind("binary_expression", True):
            parts.append("(binary_expression) @binop")
        _grammar_queries[lang] = "\n".join(parts)
    return _grammar_queries[lang]


def _owner(node: ts.Node | None, kinds: set[str]) -> str:
    """Dotted names of the type declarations around a node, outermost first."""
    parts = []
    while node is not None:
        if node.type in kinds and (name := node.child_by_field_name("name")) is not None:
            parts.append(_text(name))
        node = node.parent
    return ".".join(reversed(parts))


def measure(pf: ParsedFile, lang: str, source: bytes) -> ParsedFile:
    """Fill in the functions (with cyclomatic complexity) and type declarations of a file whose tree-sitter grammar
    `lang` is in GRAMMARS; other files keep only their size and imports."""
    g = GRAMMARS.get(lang)
    if g is None:
        return pf
    caps = _captures(lang, _grammar_query(lang), _parser(lang).parse(source).root_node)
    kinds = set(g.types)
    for node in sorted(caps.get("type", []), key=lambda n: n.start_byte):
        name = node.child_by_field_name("name")
        if name is not None:
            outer = _owner(node.parent, kinds)
            pf.types.append(TypeDecl(f"{outer}.{_text(name)}" if outer else _text(name),
                                     node.start_point[0] + 1, node.end_point[0] + 1, top_level=not outer))
    fn_nodes = sorted(caps.get("fn", []), key=lambda n: n.start_byte)
    decisions = list(caps.get("decision", []))
    for node in caps.get("binop", []):
        op = node.child_by_field_name("operator")
        if op is not None and _text(op).lower() in g.binary_ops:
            decisions.append(node)
    for node, c in zip(fn_nodes, attribute_decisions(fn_nodes, decisions)):
        name = node.child_by_field_name("name")
        base, owner = _text(name) if name is not None else "<anonymous>", _owner(node.parent, kinds)
        pf.functions.append(Function(f"{owner}.{base}" if owner else base, node.start_point[0] + 1,
                                     node.end_point[0] + 1, 1 + c))
    return pf


# ---------------------------------------------------------------- Resolution


def resolve_java(files: dict[str, ParsedFile]) -> list[Edge]:
    fqn: dict[str, str] = {}
    pkg_types: dict[str, dict[str, str]] = {}
    for path, pf in files.items():
        if pf.lang != "java":
            continue
        for t in pf.types:
            full = f"{pf.package}.{t.name}" if pf.package else t.name
            fqn.setdefault(full, path)
            if t.top_level:
                pkg_types.setdefault(pf.package, {}).setdefault(t.name, path)

    edges: set[Edge] = set()
    for path, pf in files.items():
        if pf.lang != "java":
            continue
        visible_pkgs = [pf.package]
        imported_names: set[str] = set()
        for imp in pf.imports:
            if imp.kind == "wildcard":
                visible_pkgs.append(imp.spec)
                continue
            parts = imp.spec.split(".")
            imported_names.add(parts[-1])
            for cut in range(len(parts), max(len(parts) - 3, 0), -1):
                target = fqn.get(".".join(parts[:cut]))
                if target:
                    if target != path:
                        edges.add(Edge(path, target, imp.line, "import"))
                    break
        for name, line in pf.refs.items():
            if name in imported_names:
                continue
            for pkg in visible_pkgs:
                target = pkg_types.get(pkg, {}).get(name)
                if target and target != path:
                    edges.add(Edge(path, target, line, "package"))
                    break
    return sorted(edges)


def _load_jsonc(text: str) -> dict:
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
            out.append(c)
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        else:
            out.append(c)
        i += 1
    cleaned = re.sub(r",(\s*[}\]])", r"\1", "".join(out))
    return json.loads(cleaned)


class TsResolver:
    EXTS = ("", ".ts", ".tsx", ".d.ts", "/index.ts", "/index.tsx")

    def __init__(self, all_paths: set[str], tsconfigs: dict[str, str], package_jsons: dict[str, str]):
        self.paths = all_paths
        self.aliases: list[tuple[str, list[str]]] = []
        for cfg_path, content in sorted(tsconfigs.items()):
            try:
                opts = _load_jsonc(content).get("compilerOptions") or {}
            except (json.JSONDecodeError, ValueError, AttributeError):
                continue
            if not isinstance(opts, dict):
                continue
            # baseUrl / paths may be null or malformed in real-world tsconfigs: skip what is not a string mapping
            base_url = opts.get("baseUrl") if isinstance(opts.get("baseUrl"), str) else "."
            base = posixpath.normpath(posixpath.join(posixpath.dirname(cfg_path), base_url))
            paths = opts.get("paths") if isinstance(opts.get("paths"), dict) else {}
            for pattern, targets in paths.items():
                if not isinstance(targets, list):
                    continue
                self.aliases.append(
                    (pattern, [posixpath.normpath(posixpath.join(base, t)) for t in targets if isinstance(t, str)])
                )
        self.aliases.sort(key=lambda a: -len(a[0]))
        self.packages: dict[str, str] = {}
        for pj_path, content in sorted(package_jsons.items()):
            try:
                name = json.loads(content).get("name")
            except (json.JSONDecodeError, ValueError):
                continue
            if name:
                self.packages.setdefault(name, posixpath.dirname(pj_path))

    def _try(self, base: str) -> str | None:
        base = posixpath.normpath(base)
        if base.endswith(".js"):
            base = base[:-3]
        for ext in self.EXTS:
            if base + ext in self.paths:
                return base + ext
        return None

    def resolve(self, src: str, spec: str) -> str | None:
        if spec.startswith("."):
            return self._try(posixpath.join(posixpath.dirname(src), spec))
        for pattern, targets in self.aliases:
            if "*" in pattern:
                pre, post = pattern.split("*", 1)
                if spec.startswith(pre) and spec.endswith(post) and len(spec) >= len(pre) + len(post):
                    star = spec[len(pre) : len(spec) - len(post)]
                    for t in targets:
                        hit = self._try(t.replace("*", star))
                        if hit:
                            return hit
            elif spec == pattern:
                for t in targets:
                    hit = self._try(t)
                    if hit:
                        return hit
        parts = spec.split("/")
        name_len = 2 if spec.startswith("@") else 1
        name, rest = "/".join(parts[:name_len]), "/".join(parts[name_len:])
        pkg_dir = self.packages.get(name)
        if pkg_dir is not None:
            built = re.sub(r"^(lib|dist|esm|cjs)/", "", rest)
            cands = (
                [f"{pkg_dir}/src/{rest}", f"{pkg_dir}/src/{built}", f"{pkg_dir}/{rest}"]
                if rest
                else [f"{pkg_dir}/src/index", pkg_dir]
            )
            for cand in cands:
                hit = self._try(cand)
                if hit:
                    return hit
        return None


def resolve_ts(files: dict[str, ParsedFile], resolver: TsResolver) -> list[Edge]:
    edges: set[Edge] = set()
    for path, pf in files.items():
        if pf.lang != "typescript":
            continue
        for imp in pf.imports:
            target = resolver.resolve(path, imp.spec)
            if target and target != path and target in files:
                edges.add(Edge(path, target, imp.line, imp.kind))
    return sorted(edges)
