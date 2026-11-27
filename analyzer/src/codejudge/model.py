"""The graph model: file -> package -> module, with aggregated module edges and per-file facts."""

from __future__ import annotations

import posixpath
from collections import defaultdict
from dataclasses import dataclass, field

from .config import RepoConfig
from .history import History
from .parse.common import Function, ParsedFile
from .parse.resolve import Edge


@dataclass
class FileNode:
    path: str
    module: str
    side: str
    sub: str | None
    package: str
    lang: str
    loc: int
    decisions: int
    max_ccn: int
    functions: list[Function]
    types: list
    commits: int = 0
    bugfixes: int = 0
    ai_commits: int = 0
    authors: int = 0
    top_author_share: float = 0.0
    commit_ids: frozenset[int] = frozenset()


@dataclass
class ModuleNode:
    id: str
    side: str
    files: list[str] = field(default_factory=list)
    loc: int = 0
    commits: int = 0
    foundation: bool = False
    has_api: bool = False
    enforced: bool = False

    @property
    def name(self) -> str:
        return self.id.split("/", 1)[1]


@dataclass
class ModuleEdge:
    source: str
    target: str
    refs: list[Edge] = field(default_factory=list)

    @property
    def weight(self) -> int:
        return len(self.refs)


@dataclass
class Model:
    files: dict[str, FileNode]
    modules: dict[str, ModuleNode]
    file_edges: list[Edge]
    module_edges: dict[tuple[str, str], ModuleEdge]

    def side_modules(self, side: str) -> list[str]:
        return sorted(m for m, n in self.modules.items() if n.side == side)


def build_model(cfg: RepoConfig, parsed: dict[str, ParsedFile], edges: list[Edge], hist: History) -> Model:
    files: dict[str, FileNode] = {}
    modules: dict[str, ModuleNode] = {}
    for path in sorted(parsed):
        pf = parsed[path]
        module, side, sub = cfg.module_of(path)
        fh = hist.files.get(path)
        node = FileNode(
            path=path,
            module=module,
            side=side,
            sub=sub,
            package=posixpath.dirname(path),
            lang=pf.lang,
            loc=pf.loc,
            decisions=pf.decisions,
            max_ccn=pf.max_ccn,
            functions=pf.functions,
            types=pf.types,
        )
        if fh is not None:
            node.commits = fh.commits
            node.bugfixes = fh.bugfixes
            node.ai_commits = fh.ai_commits
            node.authors = len(fh.authors)
            node.top_author_share = fh.top_author_share
            node.commit_ids = frozenset(fh.commit_ids)
        files[path] = node
        mod = modules.setdefault(module, ModuleNode(id=module, side=side))
        mod.files.append(path)
        mod.loc += node.loc
        mod.commits += node.commits
        if sub is not None and sub == cfg.boundary.require_package:
            mod.has_api = True

    module_edges: dict[tuple[str, str], ModuleEdge] = {}
    for e in edges:
        a, b = files[e.src].module, files[e.dst].module
        if a != b:
            module_edges.setdefault((a, b), ModuleEdge(a, b)).refs.append(e)

    # Foundation modules: declared in the config, else those almost every other module on the same side depends on.
    dependents: dict[str, set[str]] = defaultdict(set)
    for a, b in module_edges:
        if modules[a].side == modules[b].side:
            dependents[b].add(a)
    for side in sorted({m.side for m in modules.values()} - {"other"}):
        mods = [m for m in modules.values() if m.side == side]
        for m in mods:
            if cfg.foundation is not None:
                m.foundation = m.id in cfg.foundation
            else:
                m.foundation = len(mods) > 2 and len(dependents[m.id]) >= cfg.foundation_threshold * (len(mods) - 1)
    for m in modules.values():
        m.enforced = m.side == cfg.boundary.applies_to_side and m.name in cfg.boundary.enforced_modules

    return Model(files=files, modules=modules, file_edges=edges, module_edges=dict(sorted(module_edges.items())))
