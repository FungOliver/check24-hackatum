"""Domain violations on the change-coupling graph: where the domains the history shows (files that change together)
and the folder structure disagree.

1. Window: the newest 10 % of the human (non-bot) commits, at least 200.
2. Graph: co-change pairs in that window (same filters as the change-coupling view: no tests, generated code, tool
   configuration, refactor-like or > 50-file commits), Jaccard-weighted, pairs with >= 2 shared commits, only files
   with >= `activity` commits.
3. Domains: Louvain communities. `activity` and the Louvain `resolution` are tuned per repository so that the
   number of domains fits the repository's size: about one domain per 20 active files, between 4 and 80.
4. Folder modules from the paths (domains.cluster.module_keys: the first meaningful folder, split deeper when big).
5. Candidates (deterministic, ranked within each kind):
   - misplaced:  files in folder M that change almost only with files of folder D, which dominates their domain;
   - scattered:  one domain whose files are spread over three or more folders;
   - entangled:  two folders in different domains that nevertheless change together in many commits.
6. Verdict per candidate by an LLM that sees only the counted facts and the subjects of the shared commits.

Hybrid graph (default, `graph="hybrid"`): the static imports of the commit at the window's end (parsed with the
`domains` language plugins, as on /web) are added between the active files: weight = 0.3 x import + 0.7 x Jaccard,
edges of hub files (most imported 1 %) damped by 1 / log2(2 + fan-in). Measured on held-out commits (README,
"Domain violations"): domains predict the other half of the commits as well as co-change alone, and are clearly more
stable. The imports also become evidence: a candidate whose files import each other's internals ranks above one that
only changes together (often the layers of one feature: UI, API types, server).
"""

from __future__ import annotations

import json
import math
import sqlite3
import subprocess
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import networkx as nx
from pydantic import BaseModel, Field

from . import cochange
from .history import BOT

WINDOW_SHARE, WINDOW_MIN = 0.10, 200
MAX_FILES, MIN_SHARED = 50, 2
MAX_ACTIVE = 1500  # raise the activity threshold until at most this many files remain
FILES_PER_DOMAIN, MIN_DOMAINS, MAX_DOMAINS = 20, 4, 80
RESOLUTIONS = [0.3, 0.5, 0.75, 1, 1.5, 2, 3, 4, 5, 6, 8, 10, 13, 16]
MIN_DOMAIN = 3  # communities smaller than this are not domains
MISPLACED_TO, MISPLACED_OWN = 0.6, 0.2
SCATTER_MIN_SHARE = 0.10
ENTANGLED_MIN, ENTANGLED_RATIO = 5, 0.25
PER_KIND = 8
W_IMPORT, W_COCHANGE = 0.3, 0.7  # best on held-out commits of five repositories; /web uses 0.6 / 0.4 for clustering
EVIDENCE_FACTOR = {"internal": 1.0, "api": 0.6, "none": 0.35, "unknown": 1.0}  # rank weight by import evidence
LLM_MODEL = "claude-opus-5-5"


# ---------------------------------------------------------------------------------------------- window and graph

def window(con: sqlite3.Connection, end: int) -> dict:
    """The newest max(200, 10 %) human commits up to `end`; returns their start date (exclusive) and counts."""
    rows = con.execute("SELECT date, author FROM git_commit WHERE date<=? ORDER BY date DESC", (end,)).fetchall()
    human = [d for d, a in rows if not BOT.search(a or "")]
    n = min(len(human), max(WINDOW_MIN, math.ceil(WINDOW_SHARE * len(human))))
    start = human[n] if n < len(human) else 0
    return {"start": start, "end": end, "window_commits": n, "human_commits": len(human)}


@dataclass
class Static:
    """Import edges of one commit, from the `domains` language plugins (cached per file blob)."""

    sha: str
    files: int
    imp: dict[tuple[str, str], float]  # undirected pair (sorted) -> strength 0..1
    edges: list[tuple[str, str, int, bool]]  # directed (src, dst, line, into an internal file), one per file pair
    damp: dict[str, float]  # hub file -> damping factor
    parsed: frozenset[str]  # files a plugin could read (imports of other files are unknown, e.g. Rust or .vue)


_static_cache: dict[str, Static | None] = {}


def static_imports(repo: Path, end: int, log=print) -> Static | None:
    """Imports at the last commit on or before `end`; None when no plugin language is in the repository."""
    from domains import git as dgit
    from domains.core import API_SURFACE
    from domains.pipelines import Context, couple, parse

    try:
        sha = subprocess.run(["git", "-C", str(repo), "rev-list", "-1", f"--before={end}", "HEAD"], capture_output=True,
                             text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    if not sha:
        return None
    if sha not in _static_cache:
        ctx = Context(name=repo.name, repo=repo, log=lambda s: None)
        ctx.sha, ctx.date = dgit.rev(repo, sha)
        ctx.tree = dgit.tree(repo, sha)
        parse.run(ctx)
        couple.run(ctx)  # imports, fan-in and hubs (no commits given: the co-change part stays empty)
        if not ctx.edges:
            _static_cache[sha] = None
        else:
            seen, edges = set(), []
            for e in sorted(ctx.edges, key=lambda e: (e.src, e.dst, e.kind != "import")):
                if e.kind == "ref" or (e.src, e.dst) in seen:
                    continue
                seen.add((e.src, e.dst))
                internal = e.kind != "public" and "api-surface" not in ctx.facts[e.dst].tags and not API_SURFACE.search(e.dst)
                edges.append((e.src, e.dst, e.line, internal))
            damp = {p: 1 / math.log2(2 + ctx.fan_in[p]) for p in ctx.hubs}
            _static_cache[sha] = Static(sha, len(ctx.facts), ctx.imports, edges, damp, frozenset(ctx.facts))
            log(f"[violations] {repo.name}@{sha[:8]}: {len(ctx.facts)} files, {len(edges)} import edges")
    return _static_cache[sha]


def _graph(d: dict, activity: int, st: Static | None = None) -> nx.Graph:
    """Jaccard co-change graph of the active files; with `st`, imports between them are mixed in (hybrid)."""
    c = [f["commits"] for f in d["files"]]
    g = nx.Graph()
    for a, b, w in d["pairs"]:
        if w >= MIN_SHARED and c[a] >= activity and c[b] >= activity:
            g.add_edge(a, b, weight=w / (c[a] + c[b] - w), shared=w, imp=0.0)
    if st is None:
        return g
    idx = {f["path"]: k for k, f in enumerate(d["files"])}
    nodes = set(g.nodes)
    for (pa, pb), w in st.imp.items():
        a, b = idx.get(pa), idx.get(pb)
        if a is None or b is None or a not in nodes or b not in nodes:
            continue  # only between files the history already places
        if g.has_edge(a, b):
            g[a][b]["imp"] = w
        else:
            g.add_edge(a, b, weight=0.0, shared=0, imp=w)
    paths = [f["path"] for f in d["files"]]
    for a, b, e in g.edges(data=True):
        e["cc"] = e["weight"]
        e["weight"] = (W_IMPORT * e["imp"] + W_COCHANGE * e["cc"]) * st.damp.get(paths[a], 1.0) * st.damp.get(paths[b], 1.0)
    return g


def _louvain(g: nx.Graph, resolution: float) -> list[list[int]]:
    parts = nx.community.louvain_communities(g, weight="weight", resolution=resolution, seed=1)
    return sorted((sorted(p) for p in parts), key=lambda p: (-len(p), p[0]))


def tune(d: dict, st: Static | None = None) -> dict:
    """Pick the activity threshold, then the resolution whose number of domains is closest to the target."""
    c = [f["commits"] for f in d["files"]]
    activity = 2
    while sum(1 for x in c if x >= activity) > MAX_ACTIVE:
        activity += 1
    g = _graph(d, activity, st)
    nodes = g.number_of_nodes()
    target = max(MIN_DOMAINS, min(MAX_DOMAINS, round(nodes / FILES_PER_DOMAIN)))
    tried = []
    best = None
    for r in RESOLUTIONS:
        parts = _louvain(g, r) if nodes else []
        doms = [p for p in parts if len(p) >= MIN_DOMAIN]
        tried.append({"resolution": r, "domains": len(doms), "largest": len(doms[0]) if doms else 0})
        # closest to the target; on a tie the lower resolution (fewer, more natural splits)
        if best is None or abs(len(doms) - target) < abs(len(best[1]) - target):
            best = (r, doms)
        if len(doms) > target * 1.5:
            break  # more resolution only adds domains
    r, doms = best if best else (1.0, [])
    return {"activity": activity, "resolution": r, "target": target, "nodes": nodes, "graph": g, "domains": doms, "tried": tried}


# ---------------------------------------------------------------------------------------------- detection

class Detector:
    def __init__(self, d: dict, t: dict, st: Static | None = None):
        from domains.pipelines.cluster import module_keys

        self.d, self.t = d, t
        self.paths = [f["path"] for f in d["files"]]
        self.idx = {p: k for k, p in enumerate(self.paths)}
        self.fc = [f["commits"] for f in d["files"]]
        self.g: nx.Graph = t["graph"]
        self.mod = module_keys(self.paths)  # folder module of every file in the window
        self.dom: dict[int, int] = {f: k for k, members in enumerate(t["domains"]) for f in members}
        self.commits = d["commit_files"]
        self.info = d["commit_info"]
        self.commits_of: dict[int, list[int]] = defaultdict(list)
        for k, fl in enumerate(self.commits):
            for f in fl:
                self.commits_of[f].append(k)
        self.st = st
        self.out: dict[int, list[tuple[int, int, bool]]] = defaultdict(list)  # imports between files of the window
        for src, dst, line, internal in (st.edges if st else []):
            a, b = self.idx.get(src), self.idx.get(dst)
            if a is not None and b is not None:
                self.out[a].append((b, line, internal))

    def m(self, f: int) -> str:
        return self.mod[self.paths[f]]

    def shares(self, members: list[int]) -> list[tuple[str, float]]:
        cnt = Counter(self.m(f) for f in members)
        return [(m, n / len(members)) for m, n in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))]

    # ------------------------------------------------------------------ facts
    def shared_commits(self, side_a: set[int], side_b: set[int], limit: int = 12) -> tuple[int, list[dict]]:
        """Commits touching a file of both sides, newest first."""
        hits = [k for k, fl in enumerate(self.commits) if not side_a.isdisjoint(fl) and not side_b.isdisjoint(fl)]
        hits.sort(key=lambda k: -self.info[k]["date"])
        out = []
        for k in hits[:limit]:
            fl = self.commits[k]
            out.append({**self.info[k], "files": len(fl),
                        "a": [self.paths[f] for f in fl if f in side_a][:4], "b": [self.paths[f] for f in fl if f in side_b][:4]})
        return len(hits), out

    def pairs(self, side_a: set[int], side_b: set[int], limit: int = 15) -> list[dict]:
        out = []
        for a in side_a:
            if a not in self.g:
                continue
            for b, e in self.g[a].items():
                if b in side_b and e["shared"]:
                    out.append({"a": self.paths[a], "b": self.paths[b], "shared": e["shared"], "jaccard": round(e["weight"], 3)})
        out.sort(key=lambda p: (-p["shared"], -p["jaccard"], p["a"], p["b"]))
        return out[:limit]

    def file_rows(self, fs: list[int]) -> list[dict]:
        return [{"path": self.paths[f], "module": self.m(f), "commits": self.fc[f], "domain": self.dom.get(f, -1)} for f in fs]

    def graph(self, fs: list[int], focus: set[tuple[int, int]] | None = None, limit: int = 60) -> dict:
        """The co-change graph between the issue's files (most active first), edges weighted by Jaccard."""
        keep = sorted(fs, key=lambda f: (-self.fc[f], self.paths[f]))[:limit]
        ks = set(keep)
        nodes = [{"id": self.paths[f], "module": self.m(f), "commits": self.fc[f], "domain": self.dom.get(f, -1)} for f in keep]
        edges = []
        for a in keep:
            if a not in self.g:
                continue
            for b, e in self.g[a].items():
                if b in ks and a < b:
                    cross = self.m(a) != self.m(b)
                    edges.append({"a": self.paths[a], "b": self.paths[b], "shared": e["shared"], "jaccard": round(e.get("cc", e["weight"]), 3),
                                  "imports": e["imp"] > 0,
                                  "cross": cross, "highlight": cross if focus is None else ((a, b) in focus or (b, a) in focus)})
        return {"nodes": nodes, "edges": edges}

    def imports(self, src: set[int], dst: set[int], cross_only: bool = False, limit: int = 12) -> dict | None:
        """Import statements from files of `src` to files of `dst` (None when the imports are unknown)."""
        if self.st is None or not any(self.paths[f] in self.st.parsed for f in src | dst):
            return None
        es = [(s, t, line, internal) for s in src for t, line, internal in self.out.get(s, [])
              if t in dst and (not cross_only or self.m(s) != self.m(t))]
        es.sort(key=lambda e: (not e[3], self.paths[e[0]], self.paths[e[1]]))
        by_dir = Counter(f"{self.m(s)} → {self.m(t)}" for s, t, _, _ in es)
        return {"count": len(es), "internal": sum(1 for e in es if e[3]),
                "directions": [{"direction": k, "imports": n} for k, n in by_dir.most_common(6)],
                "sites": [{"src": self.paths[s], "dst": self.paths[t], "line": line, "internal": internal} for s, t, line, internal in es[:limit]]}

    @staticmethod
    def merge_imports(*xs: dict | None) -> dict | None:
        xs = [x for x in xs if x is not None]
        if not xs:
            return None
        dirs = Counter()
        for x in xs:
            for d in x["directions"]:
                dirs[d["direction"]] += d["imports"]
        sites = sorted((s for x in xs for s in x["sites"]), key=lambda s: not s["internal"])
        return {"count": sum(x["count"] for x in xs), "internal": sum(x["internal"] for x in xs),
                "directions": [{"direction": k, "imports": n} for k, n in dirs.most_common(6)], "sites": sites[:12]}

    def by_module(self, fs: list[int]) -> list[dict]:
        cnt = Counter(self.m(f) for f in fs)
        com = Counter()
        for f in fs:
            com[self.m(f)] += self.fc[f]
        return [{"module": m, "files": n, "commits": com[m]} for m, n in cnt.most_common()]

    # ------------------------------------------------------------------ kinds
    def misplaced(self) -> list[dict]:
        groups: dict[tuple[str, str], list[tuple[int, float, int]]] = defaultdict(list)
        for members in self.t["domains"]:
            dom, share = self.shares(members)[0]
            if share < 0.5:
                continue
            for f in members:
                own = self.m(f)
                if own == dom:
                    continue
                wm: dict[str, float] = defaultdict(float)
                sm: dict[str, int] = defaultdict(int)
                for q, e in self.g[f].items():
                    wm[self.m(q)] += e["weight"]
                    sm[self.m(q)] += e["shared"]
                tot = sum(wm.values())
                if tot and wm.get(dom, 0) >= MISPLACED_TO * tot and wm.get(own, 0) <= MISPLACED_OWN * tot and sm.get(dom, 0) >= 3:
                    groups[(own, dom)].append((f, wm[dom], sm[dom]))
        out = []
        for (own, dom), rows in groups.items():
            rows.sort(key=lambda r: (-r[2], self.paths[r[0]]))
            fs = [r[0] for r in rows]
            side_a = set(fs)
            side_b = {q for f in fs for q in self.g[f] if self.m(q) == dom}
            n_shared, commits = self.shared_commits(side_a, side_b)
            n = len(fs)
            mates = {q for q in range(len(self.paths)) if self.m(q) == dom}
            out.append({
                "imports": self.merge_imports(self.imports(side_a, mates), self.imports(mates, side_a)),
                "kind": "misplaced", "modules": [own, dom], "score": float(sum(r[2] for r in rows)),
                "title": f"{n} file{'s' if n > 1 else ''} in '{own}' change{'s' if n == 1 else ''} mostly with '{dom}'",
                "summary": (f"{n} file{'s' if n > 1 else ''} in {own} ({', '.join(self.paths[f].rsplit('/', 1)[-1] for f in fs[:3])}"
                            f"{', …' if n > 3 else ''}) changed together with {dom} in {n_shared} commits; "
                            f"at least {round(MISPLACED_TO * 100)} % of their co-change goes to {dom}, at most {round(MISPLACED_OWN * 100)} % stays in {own}."),
                "files": self.file_rows(fs + sorted(side_b - side_a)),
                "pairs": self.pairs(side_a, side_b), "commits": commits, "shared_commits": n_shared,
                "graph": self.graph(fs + sorted(side_b - side_a)), "by_module": self.by_module(fs + sorted(side_b - side_a)),
            })
        return out

    def scattered(self) -> list[dict]:
        out = []
        for k, members in enumerate(self.t["domains"]):
            shares = [(m, s) for m, s in self.shares(members) if s >= SCATTER_MIN_SHARE]
            mods = [m for m, _ in shares]
            if len(mods) < 3:
                continue
            ms = set(members)
            # commits that touch files of this domain in at least two of its folders
            cross = [i for i, fl in enumerate(self.commits) if len({self.m(f) for f in fl if f in ms and self.m(f) in mods}) >= 2]
            if len(cross) < 3:
                continue
            cross.sort(key=lambda i: -self.info[i]["date"])
            commits = []
            for i in cross[:12]:
                fl = [f for f in self.commits[i] if f in ms]
                commits.append({**self.info[i], "files": len(self.commits[i]), "a": [self.paths[f] for f in fl][:6], "b": []})
            side = {m: {f for f in members if self.m(f) == m} for m in mods}
            prs = []
            for x in range(len(mods)):
                for y in range(x + 1, len(mods)):
                    prs += self.pairs(side[mods[x]], side[mods[y]], 6)
            prs.sort(key=lambda p: (-p["shared"], -p["jaccard"]))
            out.append({
                "imports": self.imports(ms, ms, cross_only=True),
                "kind": "scattered", "modules": mods, "score": float(len(cross)), "domain": k,
                "title": f"One domain of {len(members)} files spread over {', '.join(repr(m) for m in mods)}",
                "summary": (f"{len(members)} files that change together form one domain, but they live in {len(mods)} folders "
                            f"({', '.join(f'{m} {round(s * 100)} %' for m, s in shares)}); {len(cross)} commits touched several of these folders at once."),
                "files": self.file_rows(sorted(members, key=lambda f: (self.m(f), self.paths[f]))),
                "pairs": prs[:15], "commits": commits, "shared_commits": len(cross),
                "graph": self.graph(members), "by_module": self.by_module(members),
            })
        return out

    def entangled(self) -> list[dict]:
        """Folder pairs whose home domains differ but which change together in many commits."""
        files_of: dict[str, list[int]] = defaultdict(list)
        for f in range(len(self.paths)):
            files_of[self.m(f)].append(f)
        home = {}
        for m, fs in files_of.items():
            cs = Counter(self.dom[f] for f in fs if f in self.dom)
            if cs:
                home[m] = sorted(cs.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        per_mod: Counter = Counter()
        both: Counter = Counter()
        for fl in self.commits:
            ms = sorted({self.m(f) for f in fl})
            per_mod.update(ms)
            if len(ms) <= 6:  # a commit across many folders says little about any one pair
                for x in range(len(ms)):
                    for y in range(x + 1, len(ms)):
                        both[(ms[x], ms[y])] += 1
        out = []
        for (a, b), n in both.items():
            if home.get(a) is None or home.get(b) is None or home[a] == home[b] or n < ENTANGLED_MIN:
                continue
            ratio = n / min(per_mod[a], per_mod[b])
            if ratio < ENTANGLED_RATIO:
                continue
            sa, sb = set(files_of[a]), set(files_of[b])
            _, commits = self.shared_commits(sa, sb)
            prs = self.pairs(sa, sb)
            fs = list(dict.fromkeys([self.idx[p["a"]] for p in prs] + [self.idx[p["b"]] for p in prs]))
            if not fs:  # no single file pair changes together twice: the folders only meet in broad commits
                continue
            small, big = (a, b) if per_mod[a] <= per_mod[b] else (b, a)
            out.append({
                "imports": self.merge_imports(self.imports(sa, sb), self.imports(sb, sa)),
                "kind": "entangled", "modules": [a, b], "score": round(n * ratio, 3),
                "title": f"'{a}' and '{b}' belong to different domains but change together",
                "summary": (f"{n} commits changed both {a} and {b}: {round(ratio * 100)} % of the {per_mod[small]} commits that touched "
                            f"{small}. By how their files change, the two folders belong to different domains."),
                "files": self.file_rows(fs), "pairs": prs, "commits": commits, "shared_commits": n,
                "graph": self.graph(fs), "by_module": self.by_module(fs),
            })
        return out

    def candidates(self) -> list[dict]:
        out = []
        for lst in (self.misplaced(), self.scattered(), self.entangled()):
            for i in lst:  # files that import each other's internals are stronger evidence than co-change alone
                imp = i["imports"]
                i["evidence"] = "unknown" if imp is None else "internal" if imp["internal"] else "api" if imp["count"] else "none"
                i["cochange_score"] = i["score"]
                i["score"] = round(i["score"] * EVIDENCE_FACTOR[i["evidence"]], 3)
            lst.sort(key=lambda i: (-i["score"], i["title"]))
            top = lst[:PER_KIND]
            best = top[0]["score"] if top else 1
            for i in top:
                i["norm_score"] = round(i["score"] / best, 3) if best else 0.0
            out += top
        for n, i in enumerate(sorted(out, key=lambda i: (-i["norm_score"], i["kind"], i["title"]))):
            i["id"] = f"{i['kind']}-{n + 1}"
        return out

    def domains(self) -> list[dict]:
        return [{"id": k, "files": len(ms), "modules": [{"module": m, "share": round(s, 3)} for m, s in self.shares(ms)[:5]]}
                for k, ms in enumerate(self.t["domains"])]


# ---------------------------------------------------------------------------------------------- LLM verdicts

KIND_RULE = {
    "misplaced": "These files sit in the first folder, but in the commits they almost only change together with files of the second folder.",
    "scattered": "These files form one group that changes together, but they live in several folders.",
    "entangled": "The two folders belong to different groups of files that change together, yet many commits change both.",
}

SYSTEM = """You review the domain structure of a software repository from its change history. A deterministic analysis
counted which files change together in the same commits; every number, path and commit subject you may use is in the
FACTS below.

Rules:
- Use only numbers, paths and names that appear in FACTS. Never invent a class, a count or a relationship.
- Changing together is a hint, not proof: shared commits can come from one feature touching several layers on purpose
  (e.g. an API plus its client, a server change plus its UI), from generated or registry files, or from translations.
- Say 'intended' when the co-change is how such code is normally organised (layers of one feature, client/server pairs,
  registries), 'unclear' when the facts do not allow a judgement, 'likely_violation' only when the facts suggest code of
  one domain lives in, or depends on the internals of, another domain's folder.
- Use the commit subjects to understand what the shared work was.
- Write for a developer new to this code; no internal metric names (Jaccard, Louvain, scores)."""


IMPORT_RULES = """
- FACTS also list the import statements between the two sides: how many, in which direction, and how many go into
  internal files (not a published API, DTO or index file). Files that change together AND import each other's internals
  across folders are the strongest sign of misplaced code. Co-change without imports, or with imports only into
  published APIs, usually means the layers of one feature (UI, API types, server) or a contract and its implementation."""


class Verdict(BaseModel):
    verdict: Literal["likely_violation", "intended", "unclear"]
    title: str = Field(description="headline, max 80 characters, no file paths")
    explanation: str = Field(description="2-3 plain sentences, max 60 words, no file paths")
    suggested_fix: str = Field(description="one concrete sentence, max 30 words; for 'intended' say what to keep")


def llm_facts(i: dict) -> dict:
    return {
        "kind": i["kind"], "rule": KIND_RULE[i["kind"]], "folders": i["modules"], "summary": i["summary"],
        "files_by_folder": {m["module"]: [f["path"] for f in i["files"] if f["module"] == m["module"]][:12] for m in i["by_module"][:6]},
        "pairs_that_change_together": [{"a": p["a"], "b": p["b"], "shared_commits": p["shared"]} for p in i["pairs"][:12]],
        "shared_commit_subjects": [c["subject"] for c in i["commits"][:12]],
    } | ({} if i.get("imports") is None else {"imports_between_the_sides": {
        "import_statements": i["imports"]["count"], "into_internal_files": i["imports"]["internal"],
        "by_direction": i["imports"]["directions"],
        "examples": [f"{s['src'].rsplit('/', 1)[-1]} imports {s['dst'].rsplit('/', 1)[-1]}{'' if s['internal'] else ' (published API)'}"
                     for s in i["imports"]["sites"][:8]]}})


def judge(cands: list[dict], budget: float = 2.0, offline: bool = False, log=print) -> dict:
    """Adds verdict, title, explanation and suggested_fix to every candidate (answers cached on disk)."""
    from domains.llm import Budget, Llm

    llm = Llm(model=LLM_MODEL, budget_usd=budget, offline=offline)

    def ask(i):
        try:
            system = SYSTEM if i.get("imports") is None else SYSTEM + IMPORT_RULES
            return llm.ask(system, "FACTS:\n" + json.dumps(llm_facts(i), indent=1), Verdict)
        except Budget as e:
            log(f"[violations] {e}")
        except Exception as e:  # a failing call must not lose the deterministic result
            log(f"[violations] {i['id']}: {type(e).__name__}: {e}")
        return None

    with ThreadPoolExecutor(8) as ex:
        for i, v in zip(cands, ex.map(ask, cands)):
            i["judged"] = v is not None
            if v:
                i["fact_title"] = i["title"]
                i.update(v.model_dump())
    return llm.stats()


ORDER = {"likely_violation": 0, "unclear": 1, None: 1, "intended": 2}


def analyse(con: sqlite3.Connection, end: int, use_llm: bool = True, log=print, repo: Path | None = None,
            graph: str = "hybrid") -> dict:
    w = window(con, end)
    d = cochange.compute(con, w["start"], end, MAX_FILES, True, "last")
    st = static_imports(repo, end, log) if graph == "hybrid" and repo is not None and repo.exists() else None
    t = tune(d, st)
    det = Detector(d, t, st)
    cands = det.candidates()
    for i in cands:
        i.setdefault("verdict", None)
        i["judged"] = False
    stats = judge(cands, offline=not use_llm, log=log)
    cands.sort(key=lambda i: (ORDER[i.get("verdict")], -i["norm_score"], i["id"]))
    for rank, i in enumerate(cands, start=1):
        i["rank"] = rank
    return {
        **w, "counted_commits": d["commits"], "skipped": d["skipped"], "files": len(d["files"]),
        "activity": t["activity"], "resolution": t["resolution"], "target_domains": t["target"], "active_files": t["nodes"],
        "tried": t["tried"], "domains": det.domains(), "modules": len(set(det.mod.values())),
        "issues": cands, "llm": stats, "graph": "hybrid" if st else "cochange", "requested_graph": graph,
        "imports": None if st is None else {"sha": st.sha, "files": st.files, "edges": len(st.edges), "hubs": len(st.damp)},
    }
