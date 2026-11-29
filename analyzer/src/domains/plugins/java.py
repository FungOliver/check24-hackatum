"""Java: package, imports, declared types and same-package type references (no import needed for those)."""

from __future__ import annotations

import re
from collections import defaultdict

from ..core import Edge, FileFacts, count_loc
from . import _ts
from .base import LanguagePlugin

Q = """
(package_declaration [(scoped_identifier) (identifier)] @pkg)
(import_declaration) @imp
(class_declaration name: (identifier) @decl)
(interface_declaration name: (identifier) @decl @iface)
(enum_declaration name: (identifier) @decl)
(record_declaration name: (identifier) @decl)
(annotation_type_declaration name: (identifier) @decl @iface)
(type_identifier) @ref
"""
IMPORT = re.compile(r"import\s+(static\s+)?([\w.]+?)(\.\*)?\s*;")


class JavaPlugin(LanguagePlugin):
    name, version, extensions = "java", 3, (".java",)
    aux_names = ("pom.xml", "build.gradle", "build.gradle.kts")

    def parse(self, path: str, text: str) -> FileFacts:
        caps = _ts.captures("java", Q, text.encode())
        imports, lines = [], {}
        for n in caps.get("imp", []):
            m = IMPORT.search(_ts.text(n))
            if m:
                static, spec, star = m.groups()
                spec += ".*" if star and not static else ""
                imports.append(spec)
                lines.setdefault(spec, n.start_point[0] + 1)
        pkg = _ts.text(caps["pkg"][0]) if caps.get("pkg") else ""
        decls = sorted({_ts.text(n) for n in caps.get("decl", [])})
        refs = sorted({_ts.text(n) for n in caps.get("ref", [])} - set(decls))
        stem = path.rsplit("/", 1)[-1][:-5]
        surface = stem in {_ts.text(n) for n in caps.get("iface", [])} or bool(re.search(r"\.(api|spi|dto|dtos)(\.|$)", pkg))
        return FileFacts(path, "java", count_loc(text), sorted(set(imports)), {"pkg": pkg, "decls": decls, "refs": refs[:500], "lines": lines},
                         ["api-surface"] if surface else [])

    def resolve(self, files, aux):
        fqn: dict[str, str] = {}
        by_pkg: dict[str, dict[str, str]] = defaultdict(dict)
        for p, f in sorted(files.items()):
            pkg = f.raw["pkg"]
            stem = p.rsplit("/", 1)[-1][:-5]
            for t in [stem, *f.raw["decls"]]:
                fqn.setdefault(f"{pkg}.{t}" if pkg else t, p)
                by_pkg[pkg].setdefault(t, p)
        for p, f in files.items():
            seen = set()
            for spec in f.imports:
                if spec.endswith(".*"):
                    for q in set(by_pkg.get(spec[:-2], {}).values()):
                        seen.add(q)
                        yield Edge(p, q, "import", 0.5, f.raw.get("lines", {}).get(spec, 0))
                    continue
                s, t = spec, fqn.get(spec)
                while t is None and "." in s:  # static imports and nested types: strip trailing members
                    s = s.rsplit(".", 1)[0]
                    t = fqn.get(s)
                if t and t != p:
                    seen.add(t)
                    yield Edge(p, t, line=f.raw.get("lines", {}).get(spec, 0))
            for ref in f.raw["refs"]:
                t = by_pkg[f.raw["pkg"]].get(ref)
                if t and t != p and t not in seen:
                    seen.add(t)
                    yield Edge(p, t, "ref")
