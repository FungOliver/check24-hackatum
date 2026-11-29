"""PHP: namespace, `use` imports (incl. group use), declared types and same-namespace references.

Resolution is by fully qualified name (namespace + class), which matches PSR-4 autoloading without reading composer.json."""

from __future__ import annotations

import re
from collections import defaultdict

from ..core import Edge, FileFacts, count_loc
from . import _ts
from .base import LanguagePlugin

Q = """
(namespace_definition name: (namespace_name) @ns)
(namespace_use_declaration) @use
(class_declaration name: (name) @decl)
(interface_declaration name: (name) @decl @iface)
(trait_declaration name: (name) @decl)
(enum_declaration name: (name) @decl)
(name) @ref
"""
ATTRIBUTE = re.compile(r"#\[\\?Attribute\b")
PKG_ATTR = re.compile(r"#\[\\?(?:[\w\\]+\\)?Package\(\s*['\"]([^'\"]+)['\"]\s*\)\]")
GROUP = re.compile(r"use\s+(?:function\s+|const\s+)?([\\\w]+)\\\s*\{([^}]*)\}", re.S)


class PhpPlugin(LanguagePlugin):
    name, version, extensions = "php", 4, (".php",)

    def parse(self, path: str, text: str) -> FileFacts:
        caps = _ts.captures("php", Q, text.encode())
        uses, lines = [], {}
        for n in caps.get("use", []):
            t = re.sub(r"\s+", " ", _ts.text(n))
            if t.startswith(("use function", "use const")):
                continue
            m = GROUP.match(t)
            parts = [f"{m.group(1).strip(chr(92))}\\{x}" for x in m.group(2).split(",")] if m else re.sub(r"^use\s+", "", t).rstrip(";").split(",")
            for part in parts:
                part = part.strip().split(" as ")[0].strip().lstrip("\\")
                if part:
                    uses.append(part)
                    lines.setdefault(part, n.start_point[0] + 1)
        ns = _ts.text(caps["ns"][0]) if caps.get("ns") else ""
        decls = sorted({_ts.text(n) for n in caps.get("decl", [])})
        refs = sorted({r for n in caps.get("ref", []) if (r := _ts.text(n))[:1].isupper()} - set(decls))
        stem = path.rsplit("/", 1)[-1][:-4]
        surface = stem in {_ts.text(n) for n in caps.get("iface", [])} or stem.endswith(("Interface", "Event", "Struct")) \
            or bool(ATTRIBUTE.search(text))  # attribute classes such as #[Package] are put on everything
        pm = PKG_ATTR.search(text)
        raw = {"ns": ns, "decls": decls, "refs": refs[:500], "lines": lines}
        if pm:
            raw["pkg_attr"] = pm.group(1)
        return FileFacts(path, "php", count_loc(text), sorted(set(uses)), raw,
                         ["api-surface"] if surface else [])

    def resolve(self, files, aux):
        fqn: dict[str, str] = {}
        by_ns: dict[str, dict[str, str]] = defaultdict(dict)
        for p, f in sorted(files.items()):
            ns = f.raw["ns"]
            for t in [p.rsplit("/", 1)[-1][:-4], *f.raw["decls"]]:
                fqn.setdefault(f"{ns}\\{t}" if ns else t, p)
                by_ns[ns].setdefault(t, p)
        for p, f in files.items():
            seen = set()
            for spec in f.imports:
                t = fqn.get(spec)
                if t and t != p:
                    seen.add(t)
                    yield Edge(p, t, line=f.raw.get("lines", {}).get(spec, 0))
            for ref in f.raw["refs"]:
                t = by_ns[f.raw["ns"]].get(ref)
                if t and t != p and t not in seen:
                    seen.add(t)
                    yield Edge(p, t, "ref")
