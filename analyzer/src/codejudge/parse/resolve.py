"""Resolve imports/references to in-scope files. Produces file-level edges, each with the source line as evidence."""

from __future__ import annotations

import json
import posixpath
import re
from dataclasses import dataclass

from .common import ParsedFile


@dataclass(frozen=True, order=True)
class Edge:
    src: str
    dst: str
    line: int
    kind: str


# ---------------------------------------------------------------- Java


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


# ---------------------------------------------------------------- TypeScript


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
        self.aliases: list[tuple[str, list[str]]] = []  # (pattern, [replacement]) both may contain one '*'
        for cfg_path, content in sorted(tsconfigs.items()):
            try:
                opts = _load_jsonc(content).get("compilerOptions", {})
            except (json.JSONDecodeError, ValueError):
                continue
            base = posixpath.normpath(posixpath.join(posixpath.dirname(cfg_path), opts.get("baseUrl", ".")))
            for pattern, targets in opts.get("paths", {}).items():
                self.aliases.append(
                    (pattern, [posixpath.normpath(posixpath.join(base, t)) for t in targets])
                )
        self.aliases.sort(key=lambda a: -len(a[0]))
        self.packages: dict[str, str] = {}  # npm package name -> directory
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
            built = re.sub(r"^(lib|dist|esm|cjs)/", "", rest)  # build-output subpaths map back to src/
            cands = [f"{pkg_dir}/src/{rest}", f"{pkg_dir}/src/{built}", f"{pkg_dir}/{rest}"] if rest else [
                f"{pkg_dir}/src/index",
                pkg_dir,
            ]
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
