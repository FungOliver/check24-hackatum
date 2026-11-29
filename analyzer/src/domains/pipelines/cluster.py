"""Stage 4: domains. Louvain communities (fixed seed) on the coupling graph; communities above MAX_CLUSTER files are
split once more. Also derives each file's folder module from its path, which the detectors compare against.

Radar's history-only domains (Louvain on the co-change of active files, tuned per repository) were tried here on
2026-11-29 and dropped: on the files they cover they predict later co-change better, but they cover only 9-23 % of
the files, are less stable between halves of the history, and gave fewer findings, none confirmed by the reviewer.
"""

from __future__ import annotations

import json
import posixpath
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import networkx as nx

SEED = 42
MAX_CLUSTER = 400  # split larger communities once more
MIN_CLUSTER = 5  # communities smaller than this are not domains
# container folders that never name a domain themselves
GENERIC = {
    "src", "source", "sources", "main", "java", "kotlin", "scala", "groovy", "webapp", "app", "apps", "lib", "libs",
    "packages", "plugins", "modules", "services", "internal", "pkg", "cmd", "js", "ts", "typescript", "javascript",
    "resources", "server", "client", "frontend", "backend", "components", "shared", "common", "public", "private",
}


def _dir_tokens(path: str) -> list[str]:
    return [t for t in posixpath.dirname(path).split("/") if t]


def _noise(dirs: dict[str, list[str]]) -> set[str]:
    """Tokens found in most paths (package roots such as org/keycloak): never a module name."""
    freq = Counter(t for ts in dirs.values() for t in set(ts))
    return {t for t, n in freq.items() if n > 0.4 * len(dirs)}


def _first_token(ts: list[str], noise: set[str]) -> int:
    i = next((k for k, t in enumerate(ts) if t.lower() not in GENERIC and t not in noise), None)
    return i if i is not None else max(0, len(ts) - 1)


# build-layout folders that say nothing about what a folder is; never used to qualify a module name
LAYOUT = {"src", "source", "sources", "main", "java", "kotlin", "scala", "groovy", "webapp", "resources", "lib", "libs", "js", "ts"}
FAMILY = {".java": "jvm", ".kt": "jvm", ".kts": "jvm", ".scala": "jvm", ".groovy": "jvm", ".php": "php", ".py": "py", ".go": "go",
          **{e: "js" for e in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte")}}


def _family(path: str) -> str:
    return FAMILY.get(posixpath.splitext(path)[1].lower(), "other")


language_family = _family

POM_PARENT = re.compile(r"<parent\b.*?</parent>", re.S)
POM_ARTIFACT = re.compile(r"<artifactId>\s*([^<\s]+)\s*</artifactId>")


def _declared_roots(paths: list[str], aux: dict[str, str] | None) -> dict[tuple[str, str], str]:
    """Extract declared multi-module roots from manifests in `aux`.
    Returns `(lang_family, dir_prefix) -> base_module_name`.
    Only activates for a manifest kind when >= 2 non-root sub-packages contain in-scope files."""
    if not aux:
        return {}
    by_fam_dirs: dict[str, set[str]] = defaultdict(set)
    for p in paths:
        fam = _family(p)
        d = posixpath.dirname(p)
        while d:
            by_fam_dirs[fam].add(d)
            d = posixpath.dirname(d)

    roots: dict[tuple[str, str], str] = {}

    # 1. JS/TS workspaces: package.json
    js_pkgs: dict[str, str] = {}
    for p, text in sorted(aux.items()):
        if posixpath.basename(p) != "package.json":
            continue
        d = posixpath.dirname(p)
        if not d or d not in by_fam_dirs["js"]:
            continue
        try:
            cfg = json.loads(text)
        except ValueError:
            continue
        name = cfg.get("name") if isinstance(cfg, dict) else None
        if isinstance(name, str) and name.strip():
            js_pkgs[d] = name.strip()
    if len(js_pkgs) >= 2:
        short = {d: (n.split("/", 1)[1] if n.startswith("@") and "/" in n else n) for d, n in js_pkgs.items()}
        cnt = Counter(short.values())
        for d, n in js_pkgs.items():
            roots[("js", d)] = short[d] if cnt[short[d]] == 1 else n

    # 2. Maven multi-module: pom.xml
    poms: dict[str, str] = {}
    for p, text in sorted(aux.items()):
        if posixpath.basename(p) != "pom.xml":
            continue
        d = posixpath.dirname(p)
        if not d or d not in by_fam_dirs["jvm"]:
            continue
        body = POM_PARENT.sub("", text)
        m = POM_ARTIFACT.search(body)
        if m:
            poms[d] = m.group(1).strip()
    if len(poms) >= 2:
        prefixes = Counter(n.split("-", 1)[0] + "-" for n in poms.values() if "-" in n)
        common_pre = next((pre for pre, c in prefixes.most_common(1) if c >= 0.4 * len(poms)), "")
        stripped = {d: (n[len(common_pre):] if common_pre and n.startswith(common_pre) and len(n) > len(common_pre) else n)
                    for d, n in poms.items()}
        use_stripped = len(set(stripped.values())) == len(poms)
        for d, n in poms.items():
            roots[("jvm", d)] = stripped[d] if use_stripped else n

    # 3. Gradle multi-module: build.gradle / build.gradle.kts (only if Maven didn't declare jvm roots)
    if not any(fam == "jvm" for fam, _ in roots):
        gradles: list[str] = []
        for p in sorted(aux):
            if posixpath.basename(p) not in ("build.gradle", "build.gradle.kts"):
                continue
            d = posixpath.dirname(p)
            if d and d in by_fam_dirs["jvm"]:
                gradles.append(d)
        gradles = sorted(set(gradles))
        if len(gradles) >= 2:
            bases = {d: posixpath.basename(d) for d in gradles}
            cnt = Counter(bases.values())
            for d in gradles:
                roots[("jvm", d)] = bases[d] if cnt[bases[d]] == 1 else "/".join(d.split("/")[-2:])

    return roots


def _match_root(path: str, roots: dict[tuple[str, str], str]) -> tuple[str, str] | None:
    """Longest declared root matching `path`'s language family: returns (root_dir, base_name) or None."""
    if not roots:
        return None
    fam = _family(path)
    d = posixpath.dirname(path)
    while d:
        if (fam, d) in roots:
            return d, roots[(fam, d)]
        d = posixpath.dirname(d)
    return None


def _qualify(keys: dict[str, str], prefix: dict[str, str], noise: set[str]) -> dict[tuple[str, str], str]:
    """Unique names for same-named folders in different places. Two `util` folders of the same language (Keycloak's
    common/.../util and services/.../util) are unrelated packages: one module for both would show imports between
    them as a cycle that does not exist. They get the nearest folder above them that tells them apart (common/util,
    services/util), skipping build-layout folders (src, main, java), folders all of them share, and package roots
    (org/keycloak) unless nothing else is left. If that is still ambiguous: the path without layout folders and
    package roots, or else the full path. Same-named folders that each hold a different language stay one module:
    they are the server and the client side of one feature (Artemis' Java exam/ and Angular exam/), which cannot
    import each other. Returns (name, folder) -> new name."""
    folders: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    for p, k in keys.items():
        if p in prefix:
            folders[k][prefix[p]][_family(p)] += 1
    rename = {}
    for k, pres in sorted(folders.items()):
        if len(pres) < 2:
            continue
        langs = [c.most_common(1)[0][0] for c in pres.values()]
        if len(set(langs)) == len(langs):
            continue  # one folder per language
        drop = k.count("/") + 1
        above = {pre: pre.split("/")[:-drop] for pre in pres}
        shared = set.intersection(*(set(ts) for ts in above.values()))
        quals = {}
        for pre, ts in above.items():
            ts = [t for t in ts if t not in shared and t.lower() not in LAYOUT]
            quals[pre] = [t for t in ts if t not in noise] or ts
        for q in range(1, 4):
            names = {pre: "/".join(qs[-q:] + [k]) for pre, qs in quals.items()}
            if len(set(names.values())) == len(names):
                break
        else:
            names = {pre: "/".join(t for t in pre.split("/") if t not in noise and t.lower() not in LAYOUT) or pre for pre in pres}
            if len(set(names.values())) < len(names):
                names = {pre: pre for pre in pres}
        rename.update({(k, pre): n for pre, n in names.items()})
    return rename


class ModuleKeyer:
    """The folder module an arbitrary path (e.g. one from an older commit) would get under the modules of a given
    analysis: declared package/module roots when present, otherwise the same first meaningful token, splits one level
    deeper and qualified names for same-named folders; None if that module does not exist in the analysis."""

    def __init__(self, module_of: dict[str, str], declared_roots: dict[tuple[str, str], str] | None = None):
        self.module_of = module_of
        self.modules = set(module_of.values())
        self.declared_roots = dict(declared_roots or {})
        self.noise = _noise({p: _dir_tokens(p) for p in module_of})
        self.split = {"/".join(m.split("/")[:k]) for m in self.modules for k in range(1, m.count("/") + 1)}
        self.by_folder: dict[str, str] = {}
        self.renamed: set[str] = set()  # plain names that were qualified: never returned without a folder match
        for p, m in module_of.items():
            if _match_root(p, self.declared_roots) is not None:
                continue
            raw, folder = self._raw(_dir_tokens(p))
            if folder:
                self.by_folder.setdefault(folder, m)
                if raw != m:
                    self.renamed.add(raw)

    def _raw(self, ts: list[str]) -> tuple[str, str]:
        if not ts:
            return "(root)", ""
        i, n = _first_token(ts, self.noise), 1
        while "/".join(ts[i : i + n]) in self.split and len(ts) > i + n:
            n += 1
        return "/".join(ts[i : i + n]), "/".join(ts[: i + n])

    def key(self, path: str) -> str | None:
        return self.module_of[path] if path in self.module_of else self.derive(path)

    def derive(self, path: str) -> str | None:
        hit = _match_root(path, self.declared_roots)
        if hit is not None:
            root_dir, base = hit
            rel = path[len(root_dir) + 1 :]
            ts = _dir_tokens(rel)
            if base in self.split and ts:
                i = _first_token(ts, self.noise)
                cand = f"{base}/{ts[i]}"
                if cand in self.modules:
                    return cand
            return base if base in self.modules else None
        k, folder = self._raw(_dir_tokens(path))
        if folder in self.by_folder:
            return self.by_folder[folder]
        return k if k in self.modules and k not in self.renamed else None


def module_keys(paths: list[str], max_share: float = 0.12, aux: dict[str, str] | None = None,
                facts: dict | None = None, _out_roots: dict | None = None) -> dict[str, str]:
    """Module per file: uses declared multi-module boundaries (`package.json` workspaces, Maven `pom.xml`, Gradle
    subprojects, PHP `#[Package(...)]`) when present, and falls back to the folder heuristic (first directory neither
    a generic container nor a package root). Any module holding more than `max_share` of all files with >= 3
    meaningful subfolders is split one level deeper. Same-named folders of one language get unique names."""
    dirs = {p: _dir_tokens(p) for p in paths}
    noise = _noise(dirs)
    roots = _declared_roots(paths, aux)
    if _out_roots is not None:
        _out_roots.update(roots)

    declared: dict[str, tuple[str, list[str]]] = {}  # path -> (base_module, sub_dir_tokens_below_root)
    for p in paths:
        hit = _match_root(p, roots)
        if hit is not None:
            root_dir, base = hit
            declared[p] = (base, _dir_tokens(p[len(root_dir) + 1 :]))

    # PHP #[Package('...')] declared boundaries (e.g. Shopware), only when broadly adopted
    if facts:
        php_paths = [p for p in paths if p not in declared and _family(p) == "php"]
        tagged = {p: facts[p].raw.get("pkg_attr") for p in php_paths if p in facts and facts[p].raw.get("pkg_attr")}
        if php_paths and len(tagged) >= 0.3 * len(php_paths) and len(set(tagged.values())) >= 3:
            for p, pkg in tagged.items():
                ts = dirs[p]
                i = _first_token(ts, noise)
                # use tokens after the package name token if present, else from first meaningful token
                sub = next((ts[k + 1 :] for k, t in enumerate(ts) if t.lower() == pkg.lower()), ts[i:])
                declared[p] = (pkg, sub)

    # Split oversized declared modules one level deeper by their first meaningful subfolder
    decl_keys: dict[str, str] = {p: base for p, (base, _) in declared.items()}
    if decl_keys:
        by_base: dict[str, list[str]] = defaultdict(list)
        for p, base in decl_keys.items():
            by_base[base].append(p)
        for base, ps in by_base.items():
            if len(ps) <= max_share * len(paths):
                continue
            sub_tok: dict[str, str] = {}
            for p in ps:
                ts = declared[p][1]
                if ts:
                    sub_tok[p] = ts[_first_token(ts, noise)]
            if len(set(sub_tok.values())) >= 3:
                for p, tok in sub_tok.items():
                    decl_keys[p] = f"{base}/{tok}"

    # Fallback path-based modules for files not covered by declared boundaries
    rest = [p for p in paths if p not in decl_keys]
    depth = {p: (_first_token(dirs[p], noise), 1) for p in rest}

    def key(p):
        i, n = depth[p]
        ts = dirs[p]
        return "/".join(ts[i : i + n]) if ts else "(root)"

    for _ in range(4):
        groups = defaultdict(list)
        for p in rest:
            groups[key(p)].append(p)
        changed = False
        for k, ps in groups.items():
            if len(ps) <= max_share * len(paths):
                continue
            subs = {dirs[p][depth[p][0] + depth[p][1]] for p in ps if len(dirs[p]) > sum(depth[p])}
            if len(subs) >= 3:
                for p in ps:
                    if len(dirs[p]) > sum(depth[p]):
                        depth[p] = (depth[p][0], depth[p][1] + 1)
                changed = True
        if not changed:
            break
    keys = {p: key(p) for p in rest}
    prefix = {p: "/".join(dirs[p][: sum(depth[p])]) for p in rest if dirs[p]}
    rename = _qualify(keys, prefix, noise)
    out = {p: rename.get((k, prefix.get(p, "")), k) for p, k in keys.items()}
    out.update(decl_keys)
    return out


@dataclass
class Clustering:
    graph: nx.Graph
    cluster_of: dict[str, int]
    clusters: dict[int, list[str]]
    module_of: dict[str, str]
    hubs: set[str] = field(default_factory=set)
    info: dict = field(default_factory=dict)  # mode, files in the clustered graph
    declared_roots: dict[tuple[str, str], str] = field(default_factory=dict)


def _louvain(g: nx.Graph, resolution: float = 1.0, seed: int = SEED) -> list[list[str]]:
    # Louvain iterates over sets of nodes; with string nodes their order depends on the per-process hash seed, so
    # run it on integer labels (sorted paths) to get the same communities in every run.
    names = sorted(g.nodes)
    idx = {p: i for i, p in enumerate(names)}
    h = nx.Graph()
    h.add_nodes_from(range(len(names)))
    h.add_weighted_edges_from(sorted((idx[a], idx[b], d["weight"]) if idx[a] < idx[b] else (idx[b], idx[a], d["weight"])
                                     for a, b, d in g.edges(data=True)))
    comms = nx.community.louvain_communities(h, weight="weight", resolution=resolution, seed=seed)
    return sorted((sorted(names[i] for i in c) for c in comms), key=lambda c: (-len(c), c[0]))


def _result(g: nx.Graph, comms: list[list[str]], hubs: set[str], info: dict, module_of: dict[str, str] | None = None,
            declared_roots: dict[tuple[str, str], str] | None = None) -> Clustering:
    """Domains of >= MIN_CLUSTER files; folder modules for every file of the full graph, whose neighbour weights the
    detectors read (also to files outside the clustered part)."""
    comms = sorted((c for c in comms if len(c) >= MIN_CLUSTER), key=lambda c: (-len(c), c[0]))
    clusters = {i: c for i, c in enumerate(comms)}
    cluster_of = {p: i for i, c in clusters.items() for p in c}
    return Clustering(g, cluster_of, clusters, module_of or module_keys(list(g.nodes)), hubs, info, declared_roots or {})


def cluster(g: nx.Graph, hubs: set[str] = frozenset(), seed: int = SEED, module_of: dict[str, str] | None = None,
            resolution: float = 1.0, declared_roots: dict[tuple[str, str], str] | None = None) -> Clustering:
    """`seed` is Louvain's; the detectors rerun this with other seeds (see detect.SEEDS) and keep what most agree on."""
    linked = g.subgraph([n for n in g if g.degree(n) > 0]).copy()
    out: list[list[str]] = []
    for c in _louvain(linked, resolution=resolution, seed=seed):
        if len(c) > MAX_CLUSTER:  # one more level for very large communities
            sub = _louvain(linked.subgraph(c).copy(), resolution=resolution, seed=seed)
            out += sub if len(sub) > 1 else [c]
        else:
            out.append(c)
    info = {"mode": "static", "files": linked.number_of_nodes(), "seed": seed}
    if resolution != 1.0:
        info["resolution"] = resolution
    return _result(g, out, hubs, info, module_of, declared_roots)


def module_shares(members: list[str], module_of: dict[str, str]) -> list[tuple[str, float]]:
    cnt = Counter(module_of[p] for p in members)
    return [(m, n / len(members)) for m, n in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))]


def weight_by_module(g: nx.Graph, p: str, module_of: dict[str, str], key: str = "weight") -> dict[str, float]:
    out: dict[str, float] = defaultdict(float)
    for q, d in g[p].items():
        out[module_of[q]] += d[key]
    return dict(out)


def run(ctx) -> None:
    roots: dict[tuple[str, str], str] = {}
    mod = module_keys(list(ctx.graph.nodes), aux=ctx.aux, facts=ctx.facts, _out_roots=roots)
    ctx.clustering = cl = cluster(ctx.graph, ctx.hubs, module_of=mod, declared_roots=roots)
    sizes = [len(c) for c in cl.clusters.values()]
    ctx.log(f"[cluster] {len(sizes)} domains (sizes {sizes[:8]}{'...' if len(sizes) > 8 else ''}), "
            f"{len(cl.cluster_of)} of {len(ctx.facts)} files clustered, {len(set(cl.module_of.values()))} modules"
            + (f" ({len(roots)} declared roots)" if roots else ""))
