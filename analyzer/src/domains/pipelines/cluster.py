"""Stage 4: domains. Louvain communities (fixed seed) on the coupling graph; communities above MAX_CLUSTER files are
split once more. Also derives each file's folder module from its path, which the detectors compare against."""

from __future__ import annotations

import posixpath
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import networkx as nx

SEED = 42
MAX_CLUSTER = 400
MIN_CLUSTER = 5
# container folders that never name a domain themselves
GENERIC = {
    "src", "source", "sources", "main", "java", "kotlin", "scala", "groovy", "webapp", "app", "apps", "lib", "libs",
    "packages", "plugins", "modules", "services", "internal", "pkg", "cmd", "js", "ts", "typescript", "javascript",
    "resources", "server", "client", "frontend", "backend", "components", "shared", "common", "public", "private",
}


def module_keys(paths: list[str], max_share: float = 0.12) -> dict[str, str]:
    """Folder module per file: start at the first directory that is neither a generic container nor a token found in
    most paths (package roots such as org/keycloak), e.g. `Checkout` in src/Core/Checkout/Cart. A module holding more
    than `max_share` of all files with at least three subfolders is split one level deeper (Checkout/Cart), repeatedly."""
    dirs = {p: [t for t in posixpath.dirname(p).split("/") if t] for p in paths}
    freq = Counter(t for ts in dirs.values() for t in set(ts))
    noise = {t for t, n in freq.items() if n > 0.4 * len(paths)}
    depth = {}  # file -> (index of first meaningful token, number of tokens used)
    for p, ts in dirs.items():
        i = next((k for k, t in enumerate(ts) if t.lower() not in GENERIC and t not in noise), None)
        depth[p] = (i, 1) if i is not None else (max(0, len(ts) - 1), 1)

    def key(p):
        i, n = depth[p]
        ts = dirs[p]
        return "/".join(ts[i : i + n]) if ts else "(root)"

    for _ in range(4):
        groups = defaultdict(list)
        for p in paths:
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
    return {p: key(p) for p in paths}


@dataclass
class Clustering:
    graph: nx.Graph
    cluster_of: dict[str, int]
    clusters: dict[int, list[str]]
    module_of: dict[str, str]
    hubs: set[str] = field(default_factory=set)


def _louvain(g: nx.Graph) -> list[list[str]]:
    # Louvain iterates over sets of nodes; with string nodes their order depends on the per-process hash seed, so
    # run it on integer labels (sorted paths) to get the same communities in every run.
    names = sorted(g.nodes)
    idx = {p: i for i, p in enumerate(names)}
    h = nx.Graph()
    h.add_nodes_from(range(len(names)))
    h.add_weighted_edges_from(sorted((idx[a], idx[b], d["weight"]) if idx[a] < idx[b] else (idx[b], idx[a], d["weight"])
                                     for a, b, d in g.edges(data=True)))
    comms = nx.community.louvain_communities(h, weight="weight", seed=SEED)
    return sorted((sorted(names[i] for i in c) for c in comms), key=lambda c: (-len(c), c[0]))


def cluster(g: nx.Graph, hubs: set[str] = frozenset()) -> Clustering:
    files = list(g.nodes)
    linked = g.subgraph([n for n in g if g.degree(n) > 0]).copy()
    out: list[list[str]] = []
    for c in _louvain(linked):
        if len(c) > MAX_CLUSTER:  # one more level for very large communities
            sub = _louvain(linked.subgraph(c).copy())
            out += sub if len(sub) > 1 else [c]
        else:
            out.append(c)
    out = sorted(out, key=lambda c: (-len(c), c[0]))
    clusters, cluster_of = {}, {}
    for i, c in enumerate(x for x in out if len(x) >= MIN_CLUSTER):
        clusters[i] = c
        for p in c:
            cluster_of[p] = i
    return Clustering(g, cluster_of, clusters, module_keys(files), hubs)


def module_shares(members: list[str], module_of: dict[str, str]) -> list[tuple[str, float]]:
    cnt = Counter(module_of[p] for p in members)
    return [(m, n / len(members)) for m, n in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))]


def weight_by_module(g: nx.Graph, p: str, module_of: dict[str, str], key: str = "weight") -> dict[str, float]:
    out: dict[str, float] = defaultdict(float)
    for q, d in g[p].items():
        out[module_of[q]] += d[key]
    return dict(out)


def run(ctx) -> None:
    ctx.clustering = cl = cluster(ctx.graph, ctx.hubs)
    sizes = [len(c) for c in cl.clusters.values()]
    ctx.log(f"[cluster] {len(sizes)} domains (sizes {sizes[:8]}{'...' if len(sizes) > 8 else ''}), "
            f"{len(cl.cluster_of)} of {len(ctx.facts)} files clustered, {len(set(cl.module_of.values()))} folder modules")
