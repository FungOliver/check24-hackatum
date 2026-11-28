"""Python: absolute and relative imports, resolved to modules by dotted name (longest match wins)."""

from __future__ import annotations

import posixpath

from ..core import Edge, FileFacts, count_loc
from . import _ts
from .base import LanguagePlugin

Q = """
(import_statement name: (dotted_name) @abs)
(import_statement name: (aliased_import name: (dotted_name) @abs))
(import_from_statement module_name: (dotted_name) @from)
(import_from_statement module_name: (relative_import) @rel)
"""


class PythonPlugin(LanguagePlugin):
    name, version, extensions = "python", 2, (".py",)

    def parse(self, path: str, text: str) -> FileFacts:
        caps = _ts.captures("python", Q, text.encode())
        specs, lines = [], {}
        for n in caps.get("abs", []):
            specs.append(_ts.text(n))
            lines.setdefault(_ts.text(n), n.start_point[0] + 1)
        for kind in ("from", "rel"):
            for n in caps.get(kind, []):
                names = []
                for c in n.parent.children_by_field_name("name"):
                    names.append(_ts.text(c.child_by_field_name("name") or c))
                base = _ts.text(n)
                new = [f"{base}.{x}" if not base.endswith(".") else base + x for x in names] or [base]
                specs += new + [base]
                for x in new + [base]:
                    lines.setdefault(x, n.start_point[0] + 1)
        return FileFacts(path, "python", count_loc(text), sorted(set(specs)), {"lines": lines})

    def resolve(self, files, aux):
        mods: dict[str, str] = {}
        for p in sorted(files):
            parts = p[:-3].split("/")
            if parts[-1] == "__init__":
                parts = parts[:-1]
            for i in range(len(parts)):  # every suffix: src/pkg/mod.py is importable as pkg.mod or mod
                mods.setdefault(".".join(parts[i:]), p)
        for p, f in files.items():
            pkg = p[:-3].split("/")[:-1]
            for spec in f.imports:
                line = f.raw.get("lines", {}).get(spec, 0)
                if spec.startswith("."):
                    dots = len(spec) - len(spec.lstrip("."))
                    base = pkg[: len(pkg) - (dots - 1)] if dots > 1 else pkg
                    spec = ".".join(base + [s for s in spec.lstrip(".").split(".") if s])
                s = spec
                while s and s not in mods:
                    s = s.rpartition(".")[0]
                t = mods.get(s)
                if t and t != p:
                    yield Edge(p, t, line=line)
