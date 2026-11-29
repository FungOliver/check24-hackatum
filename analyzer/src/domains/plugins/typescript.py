"""TypeScript / JavaScript: ES imports, re-exports, dynamic import() and require().

Resolution: relative paths, tsconfig `baseUrl` / `paths` aliases, and workspace packages by their package.json name
(monorepos such as Backstage import `@backstage/catalog-model` instead of a path)."""

from __future__ import annotations

import json
import posixpath
import re

from ..core import Edge, FileFacts, count_loc
from . import _ts
from .base import LanguagePlugin

Q = """
(import_statement source: (string (string_fragment) @spec))
(export_statement source: (string (string_fragment) @spec))
(call_expression function: (identifier) @fn (#eq? @fn "require") arguments: (arguments . (string (string_fragment) @spec)))
"""
Q_DYNAMIC = '(call_expression function: (import) arguments: (arguments . (string (string_fragment) @spec)))'
EXTS = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
TRY = ["", ".ts", ".tsx", ".js", ".jsx", ".mjs", "/index.ts", "/index.tsx", "/index.js", "/index.jsx"]


def _json(text: str) -> dict:
    """JSON with comments and trailing commas (tsconfig)."""
    text = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', lambda m: m.group(1) or "", text, flags=re.S)
    text = re.sub(r",(\s*[}\]])", r"\1", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {}


TYPE_STMT = re.compile(r"^(?:import|export)\s+type\b")
NAMED_IMPORT = re.compile(r"^(?:import|export)\s*\{([^}]*)\}\s*from\b", re.S)


def _is_type_only(stmt_text: str) -> bool:
    s = stmt_text.strip()
    if TYPE_STMT.match(s):
        return True
    m = NAMED_IMPORT.match(s)
    if m:
        items = [x.strip() for x in m.group(1).split(",") if x.strip()]
        return bool(items) and all(re.match(r"^type\s+\w", x) for x in items)
    return False


class TypeScriptPlugin(LanguagePlugin):
    name, version, extensions = "typescript", 4, EXTS
    aux_names = ("package.json", "tsconfig.json", "tsconfig.base.json", "tsconfig.app.json")

    def parse(self, path: str, text: str) -> FileFacts:
        lang = "tsx" if path.endswith((".tsx", ".jsx")) else "typescript" if path.endswith((".ts", ".mts", ".cts")) else "javascript"
        q = Q if lang == "javascript" else Q + Q_DYNAMIC
        lines: dict[str, int] = {}
        runtime: set[str] = set()
        type_only: set[str] = set()
        for n in _ts.captures(lang, q, text.encode()).get("spec", []):
            spec = _ts.text(n)
            lines.setdefault(spec, n.start_point[0] + 1)
            stmt = n.parent.parent if n.parent and n.parent.parent else None
            if stmt is not None and stmt.type in ("import_statement", "export_statement") and _is_type_only(_ts.text(stmt)):
                type_only.add(spec)
            else:
                runtime.add(spec)
        only_type = sorted(type_only - runtime)
        return FileFacts(path, "typescript", count_loc(text), sorted(lines), {"lines": lines, "type_only": only_type})

    def resolve(self, files, aux):
        packages = {}  # package name -> package dir
        for p, t in aux.items():
            if p.endswith("package.json"):
                cfg = _json(t)
                name = cfg.get("name") if isinstance(cfg, dict) else None
                if isinstance(name, str):
                    packages[name] = posixpath.dirname(p)
        aliases = []  # (dir of tsconfig, baseUrl, {pattern: [targets]})
        for p, t in sorted(aux.items()):
            if "/tsconfig" in "/" + p:
                cfg = _json(t)
                co = cfg.get("compilerOptions") if isinstance(cfg, dict) else None
                co = co if isinstance(co, dict) else {}
                paths = co.get("paths") if isinstance(co.get("paths"), dict) else {}
                base_url = co.get("baseUrl") if isinstance(co.get("baseUrl"), str) else None
                base = posixpath.normpath(posixpath.join(posixpath.dirname(p), base_url or ".")) if base_url or paths else None
                if base is not None:
                    aliases.append((posixpath.dirname(p), base, paths))
        aliases.sort(key=lambda a: -len(a[0]))

        def find(base: str) -> str | None:
            base = posixpath.normpath(base).lstrip("./") if base not in (".", "") else ""
            for suf in TRY:
                if base + suf in files:
                    return base + suf
            if base.endswith(".js"):  # TS ESM style: import "./x.js" means x.ts
                return find(base[:-3])
            return None

        for p, f in files.items():
            d = posixpath.dirname(p)
            type_only = set(f.raw.get("type_only") or ())
            for spec in f.imports:
                t, public = None, False
                if spec.startswith("."):
                    t = find(posixpath.join(d, spec))
                else:
                    for root, base, paths in aliases:
                        if root and not p.startswith(root + "/"):
                            continue
                        for pat, targets in paths.items():
                            pre = pat.rstrip("*")
                            if spec == pat or (pat.endswith("*") and spec.startswith(pre)):
                                rest = spec[len(pre):] if pat.endswith("*") else ""
                                for tg in targets if isinstance(targets, list) else []:
                                    t = t or find(posixpath.join(base, tg.replace("*", rest)))
                        t = t or find(posixpath.join(base, spec))
                        break
                    if t is None:
                        parts = spec.split("/")
                        name = "/".join(parts[:2]) if spec.startswith("@") else parts[0]
                        if name in packages:
                            public = True  # imported by package name: the package's published entry points
                            sub = spec[len(name):].lstrip("/")
                            root = packages[name]
                            t = find(posixpath.join(root, sub)) if sub else (find(posixpath.join(root, "src/index")) or find(posixpath.join(root, "index")))
                if t and t != p:
                    if spec in type_only:
                        yield Edge(p, t, "type", 0.25, line=f.raw.get("lines", {}).get(spec, 0))
                    else:
                        yield Edge(p, t, "public" if public else "import", line=f.raw.get("lines", {}).get(spec, 0))
