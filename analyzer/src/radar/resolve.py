"""Per-snapshot resolution: raw per-file facts -> typed file-level edges.

Edge types (plan, "Dependency graph and cycles"):
- code_import       per-language import resolution (TS/JS, Python, Java/Kotlin, Go, PHP, C#)
- build_dependency  workspace/package manifests, path deps, Gradle project deps, Go replace, Composer/csproj paths
- api_call          gRPC client -> server matched through .proto services; HTTP routes; hosts named in config
- messaging         topic/queue names, producer -> consumer
- shared_db         table user -> table owner; same database name in two places (undirected)
- manual            explicit edges from radar-edges.yaml (repo root or repos/<name>.edges.yaml)

Code import, build and manual edges have confidence 1.0; the heuristic ones carry a lower confidence so the UI can
hide them.
"""

from __future__ import annotations

import posixpath
import re
from collections import defaultdict
from dataclasses import dataclass, field

import yaml

from .extract import kind_of


@dataclass
class SnapFile:
    path: str
    hash: str
    lang: str
    role: str
    ncloc: int
    facts: dict
    metrics: dict
    kind: str = "source"  # source | test | generated (code), or the role for non-code files

    @property
    def dir(self) -> str:
        return posixpath.dirname(self.path)


def make_snapfile(path: str, h: str, lang: str, ncloc: int, facts: dict, metrics: dict) -> SnapFile:
    role = facts.get("role", "code")
    kind = kind_of(path, lang, facts.get("gen_header", False)) if role == "code" else role
    return SnapFile(path, h, lang, role, ncloc, facts, metrics, kind)


@dataclass
class Edge:
    src: str
    dst: str
    type: str
    weight: float = 1.0
    confidence: float = 1.0
    detail: str = ""


@dataclass
class Resolver:
    files: dict[str, SnapFile]
    extra_edges: list[dict] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    stats: dict = field(default_factory=lambda: defaultdict(int))

    def __post_init__(self):
        self.by_dir: dict[str, list[str]] = defaultdict(list)
        for p in sorted(self.files):
            self.by_dir[posixpath.dirname(p)].append(p)
        self.manifests = {p: f for p, f in self.files.items() if f.role == "manifest"}

    # ------------------------------------------------------------------ helpers
    def add(self, src: str, dst: str, type_: str, weight: float = 1.0, confidence: float = 1.0, detail: str = ""):
        if src != dst and dst in self.files and src in self.files:
            self.edges.append(Edge(src, dst, type_, weight, confidence, detail))

    def rep_file(self, d: str) -> str | None:
        """A representative file for a directory target: its manifest, deploy file, else first code file."""
        cands = self.by_dir.get(d, [])
        for role in ("manifest", "deploy", "code"):
            for p in cands:
                if self.files[p].role == role:
                    return p
        # descend one level (e.g. src/cartservice/src/cartservice.csproj)
        for sub in sorted(k for k in self.by_dir if k.startswith(d + "/") and k.count("/") == d.count("/") + 1):
            for p in self.by_dir[sub]:
                if self.files[p].role in ("manifest", "deploy"):
                    return p
        return None

    def code(self, *langs: str):
        for p, f in self.files.items():
            if f.role == "code" and f.lang in langs:
                yield p, f

    # ------------------------------------------------------------------ run
    def run(self) -> list[Edge]:
        self.resolve_ts()
        self.resolve_python()
        self.resolve_jvm()
        self.resolve_go()
        self.resolve_php()
        self.resolve_csharp()
        self.resolve_build()
        self.resolve_api()
        self.resolve_messaging()
        self.resolve_db()
        self.resolve_manual()
        # merge duplicates (same src, dst, type): sum weights, keep max confidence
        merged: dict[tuple, Edge] = {}
        for e in self.edges:
            k = (e.src, e.dst, e.type)
            if k in merged:
                m = merged[k]
                m.weight += e.weight
                m.confidence = max(m.confidence, e.confidence)
                if e.detail and e.detail not in m.detail.split(";") and len(m.detail) < 200:
                    m.detail = f"{m.detail};{e.detail}" if m.detail else e.detail
            else:
                merged[k] = Edge(e.src, e.dst, e.type, e.weight, e.confidence, e.detail)
        self.edges = sorted(merged.values(), key=lambda e: (e.src, e.dst, e.type))
        for e in self.edges:
            self.stats[e.type] += 1
        return self.edges

    # ------------------------------------------------------------------ TS / JS
    TS_EXT = ["", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", "/index.ts", "/index.tsx", "/index.js", "/index.jsx", "/index.mjs"]

    def _ts_try(self, base: str) -> str | None:
        base = posixpath.normpath(base)
        cands = [base + e for e in self.TS_EXT]
        if base.endswith((".js", ".jsx", ".mjs")):
            stem = base.rsplit(".", 1)[0]
            cands = [stem + e for e in (".ts", ".tsx", ".mts")] + cands
        for c in cands:
            if c in self.files and self.files[c].role == "code":
                return c
        if base in self.files:  # json, etc. that is in scope
            return base
        return None

    def _tsconfigs(self) -> dict[str, dict]:
        """Effective baseUrl/paths per tsconfig file (following relative `extends`), keyed by its directory."""
        raw = {p: f.facts.get("tsconfig", {}) for p, f in self.files.items() if f.lang == "tsconfig"}

        def effective(p: str, depth: int = 0) -> dict:
            cfg = raw.get(p, {})
            base: dict = {}
            ext = cfg.get("extends")
            if ext and ext.startswith(".") and depth < 6:
                q = posixpath.normpath(posixpath.join(posixpath.dirname(p), ext))
                q = q if q.endswith(".json") else q + ".json"
                if q in raw:
                    base = effective(q, depth + 1)
            out = dict(base)
            here = posixpath.dirname(p)
            if "baseUrl" in cfg:
                out["base"] = posixpath.normpath(posixpath.join(here, cfg["baseUrl"]))
                out["has_base_url"] = True
            if "paths" in cfg:
                out["paths"] = cfg["paths"]
                out.setdefault("base", out.get("base") or here)  # paths without baseUrl are relative to the tsconfig
                out["paths_base"] = posixpath.normpath(posixpath.join(here, cfg.get("baseUrl", ".")))
            return out

        by_dir: dict[str, dict] = {}
        for p in sorted(raw, key=lambda x: (posixpath.basename(x) != "tsconfig.json", x)):
            d = posixpath.dirname(p)
            if d not in by_dir:
                by_dir[d] = effective(p)
        return {d: c for d, c in by_dir.items() if c.get("paths") or c.get("base")}

    def _ts_alias(self, cfgs: dict[str, dict], importer: str, spec: str) -> str | None:
        d = posixpath.dirname(importer)
        while True:
            cfg = cfgs.get(d)
            if cfg:
                break
            if not d:
                return None
            d = posixpath.dirname(d)
        paths = cfg.get("paths") or {}
        base = cfg.get("paths_base") or cfg.get("base") or ""
        for pat in sorted(paths, key=lambda k: -len(k.split("*")[0])):
            if pat.endswith("*") and spec.startswith(pat[:-1]):
                rest = spec[len(pat) - 1:]
            elif pat == spec:
                rest = ""
            else:
                continue
            for target in paths[pat]:
                t = self._ts_try(posixpath.join(base, target.replace("*", rest)))
                if t:
                    return t
        if cfg.get("has_base_url"):  # bare specifiers relative to baseUrl
            return self._ts_try(posixpath.join(cfg["base"], spec))
        return None

    def resolve_ts(self):
        cfgs = self._tsconfigs()
        pkgs: dict[str, str] = {}  # package name -> package dir
        for p, f in self.manifests.items():
            m = f.facts.get("manifest", {})
            if m.get("type") == "package.json" and m.get("name"):
                pkgs[m["name"]] = posixpath.dirname(p)
        for p, f in self.code("typescript", "javascript"):
            d = posixpath.dirname(p)
            for spec, _kind in f.facts.get("imports", []):
                if spec.startswith("."):
                    t = self._ts_try(posixpath.join(d, spec))
                    if t:
                        self.add(p, t, "code_import")
                    else:
                        self.stats["ts_unresolved"] += 1
                    continue
                if cfgs:
                    t = self._ts_alias(cfgs, p, spec)
                    if t:
                        self.add(p, t, "code_import", detail="tsconfig-path")
                        continue
                parts = spec.split("/")
                name = "/".join(parts[:2]) if spec.startswith("@") else parts[0]
                if name not in pkgs:
                    continue  # external package
                root = pkgs[name]
                sub = spec[len(name):].lstrip("/")
                t = None
                if sub:
                    t = self._ts_try(posixpath.join(root, "src", sub)) or self._ts_try(posixpath.join(root, sub))
                else:
                    for cand in ("src/index", "index", "src/main", "lib/index"):
                        t = self._ts_try(posixpath.join(root, cand))
                        if t:
                            break
                t = t or posixpath.join(root, "package.json")
                self.add(p, t, "code_import", detail="workspace")

    # ------------------------------------------------------------------ Python
    def resolve_python(self):
        idx: dict[str, list[str]] = defaultdict(list)
        pys = [p for p, f in self.files.items() if f.lang == "python" and f.role == "code"]
        for p in pys:
            mod = p[:-3]
            if mod.endswith("/__init__"):
                mod = mod[: -len("/__init__")]
            parts = mod.split("/")
            for k in range(len(parts)):
                idx[".".join(parts[k:])].append(p)

        def best(importer: str, name: str) -> str | None:
            cands = idx.get(name)
            if not cands:
                return None
            full = [c for c in cands if c[:-3].replace("/", ".").removesuffix(".__init__") == name]
            if full:
                return full[0]

            def score(c):
                common = posixpath.commonpath([importer, c]) if "/" in importer and "/" in c else ""
                return (len(common), -len(c), c)

            top = max(cands, key=score)
            # suffix matches only inside the importer's own source tree (guards against stdlib-name collisions)
            common = posixpath.commonpath([importer, top]) if "/" in importer and "/" in top else ""
            return top if common else None

        for p in pys:
            f = self.files[p]
            d = posixpath.dirname(p)
            for spec, kind in f.facts.get("imports", []):
                targets = []
                if kind.startswith("rel:"):
                    dots = len(spec) - len(spec.lstrip("."))
                    base = d
                    for _ in range(dots - 1):
                        base = posixpath.dirname(base)
                    rest = spec.lstrip(".")
                    names = [n for n in kind[4:].split(",") if n]
                    basemod = posixpath.join(base, rest.replace(".", "/")) if rest else base
                    hit = False
                    for n in names:
                        for c in (posixpath.join(basemod, n) + ".py", posixpath.join(basemod, n, "__init__.py")):
                            if c in self.files:
                                targets.append(c)
                                hit = True
                    if not hit:
                        for c in (basemod + ".py", posixpath.join(basemod, "__init__.py")):
                            if c in self.files:
                                targets.append(c)
                elif kind.startswith("from:"):
                    names = [n for n in kind[5:].split(",") if n]
                    hit = False
                    for n in names:
                        t = idx.get(f"{spec}.{n}") and best(p, f"{spec}.{n}")
                        if t:
                            targets.append(t)
                            hit = True
                    if not hit:
                        t = best(p, spec)
                        if t:
                            targets.append(t)
                else:
                    t = best(p, spec)
                    if t:
                        targets.append(t)
                for t in targets:
                    self.add(p, t, "code_import")

    # ------------------------------------------------------------------ Java / Kotlin
    def resolve_jvm(self):
        fqn: dict[str, str] = {}
        pkg_files: dict[str, list[str]] = defaultdict(list)
        pkg_types: dict[str, dict[str, str]] = defaultdict(dict)
        jvm = list(self.code("java", "kotlin"))
        for p, f in jvm:
            pkg = f.facts.get("pkg", "")
            pkg_files[pkg].append(p)
            stem = posixpath.basename(p).rsplit(".", 1)[0]
            for t in set(f.facts.get("types", []) + [stem]):
                key = f"{pkg}.{t}" if pkg else t
                fqn.setdefault(key, p)
                pkg_types[pkg].setdefault(t, p)
        for p, f in jvm:
            pkg = f.facts.get("pkg", "")
            seen = set()
            for spec, kind in f.facts.get("imports", []):
                if kind == "wildcard":
                    files = pkg_files.get(spec, [])
                    for t in files:
                        self.add(p, t, "code_import", weight=1 / max(1, len(files)))
                    continue
                s = spec
                t = fqn.get(s)
                while t is None and "." in s:  # static imports and nested types: strip trailing members
                    s = s.rsplit(".", 1)[0]
                    t = fqn.get(s)
                if t:
                    self.add(p, t, "code_import")
                    seen.add(t)
            # same-package references (no import statement needed)
            for ref in f.facts.get("refs", []):
                t = pkg_types[pkg].get(ref)
                if t and t != p and t not in seen:
                    self.add(p, t, "code_import", detail="same-package")
                    seen.add(t)

    # ------------------------------------------------------------------ Go
    def resolve_go(self):
        mods = []
        for p, f in self.manifests.items():
            m = f.facts.get("manifest", {})
            if m.get("type") == "go.mod" and m.get("name"):
                mods.append((m["name"], posixpath.dirname(p)))
        mods.sort(key=lambda x: -len(x[0]))
        go_dirs: dict[str, list[str]] = defaultdict(list)
        for p, f in self.code("go"):
            if not p.endswith("_test.go"):
                go_dirs[posixpath.dirname(p)].append(p)
        for p, f in self.code("go"):
            for spec, _ in f.facts.get("imports", []):
                for modname, root in mods:
                    if spec == modname or spec.startswith(modname + "/"):
                        rel = spec[len(modname):].lstrip("/")
                        d = posixpath.normpath(posixpath.join(root, rel)) if (root or rel) else ""
                        d = "" if d == "." else d
                        files = go_dirs.get(d, [])
                        for t in files:
                            self.add(p, t, "code_import", weight=1 / len(files))
                        break

    # ------------------------------------------------------------------ PHP
    def resolve_php(self):
        psr4 = []
        for p, f in self.manifests.items():
            m = f.facts.get("manifest", {})
            for prefix, d in (m.get("psr4") or {}).items():
                psr4.append((prefix.strip("\\"), posixpath.normpath(posixpath.join(posixpath.dirname(p), d))))
        psr4.sort(key=lambda x: -len(x[0]))
        cls: dict[str, str] = {}
        for p, f in self.code("php"):
            ns = f.facts.get("pkg", "")
            for t in f.facts.get("types", []) + [posixpath.basename(p)[:-4]]:
                cls.setdefault(f"{ns}\\{t}" if ns else t, p)
        for p, f in self.code("php"):
            d = posixpath.dirname(p)
            for spec, kind in f.facts.get("imports", []):
                if kind == "require":
                    t = posixpath.normpath(posixpath.join(d, spec))
                    if t in self.files:
                        self.add(p, t, "code_import")
                    continue
                t = cls.get(spec)
                if not t:
                    for prefix, root in psr4:
                        if spec.startswith(prefix + "\\"):
                            c = posixpath.join(root, spec[len(prefix) + 1:].replace("\\", "/") + ".php")
                            if c in self.files:
                                t = c
                            break
                if t:
                    self.add(p, t, "code_import")

    # ------------------------------------------------------------------ C# (namespace level)
    def resolve_csharp(self):
        ns_files: dict[str, list[str]] = defaultdict(list)
        for p, f in self.code("csharp"):
            if f.facts.get("pkg"):
                ns_files[f.facts["pkg"]].append(p)
        for p, f in self.code("csharp"):
            for spec, _ in f.facts.get("imports", []):
                files = [t for t in ns_files.get(spec, []) if t != p]
                for t in files:
                    self.add(p, t, "code_import", weight=1 / len(files))

    # ------------------------------------------------------------------ build manifests
    def resolve_build(self):
        by_name: dict[str, str] = {}
        for p, f in self.manifests.items():
            n = f.facts.get("manifest", {}).get("name")
            if n:
                by_name.setdefault(n, p)
        for p, f in self.manifests.items():
            m = f.facts.get("manifest", {})
            d = posixpath.dirname(p)
            for dep in m.get("deps", []):
                t = by_name.get(dep)
                if t and t != p:
                    self.add(p, t, "build_dependency", detail=dep)
            for rel in m.get("path_deps", []):
                tdir = posixpath.normpath(posixpath.join(d, rel))
                if tdir in self.files:  # csproj points at a file
                    self.add(p, tdir, "build_dependency", detail=rel)
                else:
                    t = self.rep_file(tdir)
                    if t:
                        self.add(p, t, "build_dependency", detail=rel)
            for proj in m.get("project_deps", []):
                rel = proj.strip(":").replace(":", "/")
                for base in (d, ""):
                    t = self.rep_file(posixpath.normpath(posixpath.join(base, rel)) if base else rel)
                    if t:
                        self.add(p, t, "build_dependency", detail=proj)
                        break

    # ------------------------------------------------------------------ API calls
    def resolve_api(self):
        services = set()
        for f in self.files.values():
            services.update(f.facts.get("contracts", {}).get("proto_services", []))
        live = {p: f for p, f in self.files.items() if f.role == "code" and f.kind != "generated"}
        servers: dict[str, list[str]] = defaultdict(list)
        for p, f in live.items():
            for s in f.facts.get("contracts", {}).get("grpc_serves", []):
                if s in services:
                    servers[s].append(p)
        for p, f in live.items():
            for s in f.facts.get("contracts", {}).get("grpc_calls", []):
                for t in servers.get(s, []):
                    if posixpath.dirname(t) != posixpath.dirname(p):
                        self.add(p, t, "api_call", confidence=0.85, detail=f"grpc:{s}")
        # HTTP routes
        norm = lambda u: re.sub(r"\{[^}]*\}|:\w+|\$\{[^}]*\}|<[^>]*>", "*", u.split("?")[0]).rstrip("/") or "/"  # noqa: E731
        routes: dict[str, list[str]] = defaultdict(list)
        for p, f in live.items():
            for r in f.facts.get("contracts", {}).get("http_serves", []):
                if len(r) > 1:
                    routes[norm(r)].append(p)
        for p, f in live.items():
            for u in f.facts.get("contracts", {}).get("http_calls", []):
                for t in routes.get(norm(u), []):
                    if posixpath.dirname(t) != posixpath.dirname(p):
                        self.add(p, t, "api_call", confidence=0.5, detail=f"http:{norm(u)}")
        # hosts: from env vars set in config/deploy files, and from literal URLs in code
        env_hosts: dict[str, set[str]] = defaultdict(set)
        for f in self.files.values():
            for var, host in f.facts.get("contracts", {}).get("env_hosts", {}).items():
                env_hosts[var].add(host)
        host_dirs = self._host_dirs()
        for p, f in live.items():
            c = f.facts.get("contracts", {})
            hosts = {(h, "url") for h in c.get("hosts", [])}
            for var in c.get("env_reads", []):
                hosts |= {(h, var) for h in env_hosts.get(var, ())}
            for h, via in sorted(hosts):
                d = host_dirs.get(h)
                if d and not (p + "/").startswith(d + "/"):
                    t = self.rep_file(d)
                    if t:
                        self.add(p, t, "api_call", confidence=0.6, detail=f"host:{h}" + (f"({via})" if via != "url" else ""))

    def _host_dirs(self) -> dict[str, str]:
        """Map a service host name (as used in config) to the directory that holds that service."""
        dirs = {}
        roots = {posixpath.dirname(p) for p, f in self.files.items() if f.role in ("manifest", "deploy")}
        for d in sorted(roots, key=lambda x: (x.count("/"), x)):
            base = posixpath.basename(d).lower()
            if base and base not in dirs:
                dirs[base] = d
                dirs.setdefault(base.replace("_", "-"), d)
        return dirs

    # ------------------------------------------------------------------ messaging
    def resolve_messaging(self):
        pub, sub = defaultdict(list), defaultdict(list)
        for p, f in self.files.items():
            if f.kind == "generated":
                continue
            c = f.facts.get("contracts", {})
            for t in c.get("topics_pub", []):
                pub[t].append(p)
            for t in c.get("topics_sub", []):
                sub[t].append(p)
        for topic in sorted(set(pub) & set(sub)):
            for a in pub[topic]:
                for b in sub[topic]:
                    self.add(a, b, "messaging", confidence=0.5, detail=f"topic:{topic}")

    # ------------------------------------------------------------------ shared database
    def resolve_db(self):
        own, use, dbs = defaultdict(list), defaultdict(list), defaultdict(list)
        for p, f in self.files.items():
            if f.kind in ("generated", "test"):
                continue
            c = f.facts.get("contracts", {})
            for t in c.get("tables_own", []):
                own[t.lower()].append(p)
            for t in c.get("tables_use", []):
                use[t.lower()].append(p)
            for d in c.get("db_names", []):
                dbs[d.lower()].append(p)
        for table in sorted(set(own) & set(use)):
            owner = sorted(own[table])[0]
            for u in use[table]:
                if posixpath.dirname(u) != posixpath.dirname(owner):
                    self.add(u, owner, "shared_db", confidence=0.5, detail=f"table:{table}")
        for name, files in sorted(dbs.items()):
            files = sorted(set(files))
            for a in files[1:]:
                self.add(a, files[0], "shared_db", confidence=0.4, detail=f"db:{name};undirected")

    # ------------------------------------------------------------------ manual edges
    def resolve_manual(self):
        entries = list(self.extra_edges)
        if "radar-edges.yaml" in self.files:
            pass  # in-repo file is passed in via extra_edges by the pipeline (it is not a code file)
        for e in entries:
            a, b = e.get("from", "").rstrip("/"), e.get("to", "").rstrip("/")
            sa = a if a in self.files else self.rep_file(a)
            sb = b if b in self.files else self.rep_file(b)
            if sa and sb:
                self.add(sa, sb, e.get("type", "manual"), confidence=1.0, detail="manual:" + e.get("reason", ""))


def load_manual_edges(text: str | None) -> list[dict]:
    if not text:
        return []
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        return []
    return [e for e in data.get("edges", []) if isinstance(e, dict)]
