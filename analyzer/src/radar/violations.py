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
"""

from __future__ import annotations

import json
import math
import sqlite3
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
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
LLM_MODEL = "claude-opus-5-5"


# ---------------------------------------------------------------------------------------------- window and graph

def window(con: sqlite3.Connection, end: int) -> dict:
    """The newest max(200, 10 %) human commits up to `end`; returns their start date (exclusive) and counts."""
    rows = con.execute("SELECT date, author FROM git_commit WHERE date<=? ORDER BY date DESC", (end,)).fetchall()
    human = [d for d, a in rows if not BOT.search(a or "")]
    n = min(len(human), max(WINDOW_MIN, math.ceil(WINDOW_SHARE * len(human))))
    start = human[n] if n < len(human) else 0
    return {"start": start, "end": end, "window_commits": n, "human_commits": len(human)}


def _jaccard_graph(d: dict, activity: int) -> nx.Graph:
    c = [f["commits"] for f in d["files"]]
    g = nx.Graph()
    for a, b, w in d["pairs"]:
        if w >= MIN_SHARED and c[a] >= activity and c[b] >= activity:
            g.add_edge(a, b, weight=w / (c[a] + c[b] - w), shared=w)
    return g


def _louvain(g: nx.Graph, resolution: float) -> list[list[int]]:
    parts = nx.community.louvain_communities(g, weight="weight", resolution=resolution, seed=1)
    return sorted((sorted(p) for p in parts), key=lambda p: (-len(p), p[0]))


def tune(d: dict) -> dict:
    """Pick the activity threshold, then the resolution whose number of domains is closest to the target."""
    c = [f["commits"] for f in d["files"]]
    activity = 2
    while sum(1 for x in c if x >= activity) > MAX_ACTIVE:
        activity += 1
    g = _jaccard_graph(d, activity)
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
    def __init__(self, d: dict, t: dict):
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
                if b in side_b:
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
                    edges.append({"a": self.paths[a], "b": self.paths[b], "shared": e["shared"], "jaccard": round(e["weight"], 3),
                                  "cross": cross, "highlight": cross if focus is None else ((a, b) in focus or (b, a) in focus)})
        return {"nodes": nodes, "edges": edges}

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
            out.append({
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
    }


def judge(cands: list[dict], budget: float = 2.0, offline: bool = False, log=print) -> dict:
    """Adds verdict, title, explanation and suggested_fix to every candidate (answers cached on disk)."""
    from domains.llm import Budget, Llm

    llm = Llm(model=LLM_MODEL, budget_usd=budget, offline=offline)

    def ask(i):
        try:
            return llm.ask(SYSTEM, "FACTS:\n" + json.dumps(llm_facts(i), indent=1), Verdict)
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


def analyse(con: sqlite3.Connection, end: int, use_llm: bool = True, log=print) -> dict:
    w = window(con, end)
    d = cochange.compute(con, w["start"], end, MAX_FILES, True, "last")
    t = tune(d)
    det = Detector(d, t)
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
        "issues": cands, "llm": stats,
    }
