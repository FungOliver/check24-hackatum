"""Stage 5: deterministic candidates where the domains (clusters) and the folder structure (modules) disagree.

- misplaced: files that sit in module M but are coupled almost only to module D, which dominates their cluster;
- scattered: one cluster (domain) whose files are spread over three or more modules;
- back:      two modules that depend on each other; the smaller direction goes against the main one (e.g. a framework
             layer importing a few classes from a module that is built on it) and is the issue.

Every number a reader sees is a count of import statements in one direction (one statement = one `use`/`import`
line, i.e. one source file importing one target file), never an undirected or transitive count. Each candidate
carries its import sites (file, line, imported file), so the LLM only works with verified facts.
Files that framework plugins tagged "infrastructure" (configuration, wiring) are never part of a candidate.

Candidates of all kinds are ranked by one impact score (see `impact`): the files at either end of the imports the
issue is about, each weighted by how often it changed in the history window, discounted for imports of published API.

Consensus over Louvain seeds: misplaced and scattered candidates depend on the domains, and Louvain's result depends
on its seed and on the numbering of the files (adding one file renumbers them), so one seed makes about 2 of the top
5 change from one commit to the next. The detectors therefore run on the clustering of each of the SEEDS; a candidate
is kept when at least MIN_AGREE of the runs find it (same kind, file sets with Jaccard >= SAME_FILES), and the run
that is the median by impact provides its data. Back dependencies do not depend on the seed and are found in every
run. Measured before this change: top 5 at HEAD vs 150 commits earlier 3/5 with one seed, 4/5 with the consensus.
"""

from __future__ import annotations

import posixpath
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from ..core import API_SURFACE, Edge
from .cluster import SEED, cluster, module_shares, weight_by_module
from .couple import commits_for

MISPLACED_TO = 0.6
MISPLACED_OWN = 0.2
MIN_FILE_WEIGHT = 1.0
SCATTER_MIN_SHARE = 0.10
MIN_BACK_IMPORTS = 3
MAX_TARGETS = 25
MAX_SITES = 80
MAX_EVIDENCE = 8
PER_KIND = 8
SEEDS = (SEED, 1, 2, 3, 4, 5, 6, 7, 8, 9)  # Louvain seeds the detectors run on
MIN_AGREE = 0.6  # share of the runs that must find a candidate
SAME_FILES = 0.5  # Jaccard of two candidates' files above which they are the same candidate
API_WEIGHT = 0.25  # an import of a published API file counts a quarter of an import of an internal file


def name_of(path: str) -> str:
    """Class / module name of a file: its base name without extension."""
    return posixpath.basename(path).rsplit(".", 1)[0]


def home_domains(module_of: dict[str, str], cluster_of: dict[str, int]) -> dict[str, int]:
    """module -> the domain most of its clustered files belong to (modules without clustered files have none)."""
    files_of: dict[str, list[str]] = defaultdict(list)
    for p, m in module_of.items():
        files_of[m].append(p)
    home = {}
    for m, ps in files_of.items():
        cs = Counter(cluster_of[p] for p in ps if p in cluster_of)
        if cs:
            home[m] = sorted(cs.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    return home


def across_domains(a: str, b: str, home: dict[str, int]) -> bool:
    """Whether the back detector checks this module pair: the (alphabetically) first module has a home domain and the
    other module's differs."""
    a, b = sorted((a, b))
    return home.get(a) is not None and home.get(a) != home.get(b)


@dataclass
class Detector:
    ctx: object
    clustering: object = None  # default: ctx.clustering
    skip: set[str] = field(default_factory=set)
    surface: set[str] = field(default_factory=set)
    by_mods: dict[tuple[str, str], list[Edge]] = field(default_factory=dict)  # (src module, dst module) -> edges

    def __post_init__(self):
        ctx = self.ctx
        self.cl = self.clustering or ctx.clustering
        self.mod = self.cl.module_of
        self.skip = {p for p, f in ctx.facts.items() if "infrastructure" in f.tags}
        self.surface = {p for p, f in ctx.facts.items() if "api-surface" in f.tags or API_SURFACE.search(p)}
        by: dict[tuple[str, str], list[Edge]] = defaultdict(list)
        seen = set()
        for e in sorted(ctx.edges, key=lambda e: (e.src, e.dst, e.kind != "import")):
            if e.kind == "ref" or e.src in self.skip or e.dst in self.skip or (e.src, e.dst) in seen:
                continue  # same-package references have no import line; count each (src, dst) once
            seen.add((e.src, e.dst))
            ma, mb = self.mod[e.src], self.mod[e.dst]
            if ma != mb:
                by[(ma, mb)].append(e)
        self.by_mods = dict(by)

    # ------------------------------------------------------------------ facts
    def flow(self, a: str, b: str, src: set[str] | None = None, dst: set[str] | None = None) -> dict:
        """Imports from module a to module b (optionally only from / to the given files)."""
        es = [e for e in self.by_mods.get((a, b), []) if (src is None or e.src in src) and (dst is None or e.dst in dst)]
        by_target: dict[str, list[Edge]] = defaultdict(list)
        for e in es:
            by_target[e.dst].append(e)
        targets = sorted(by_target.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        return {
            "from": a, "to": b, "imports": len(es),
            "source_files": len({e.src for e in es}), "target_files": len(by_target),
            "into_internal_files": sum(1 for e in es if e.dst not in self.surface and e.kind != "public"),
            "targets": [{"file": t, "name": name_of(t), "imports": len(v), "public_api": t in self.surface,
                         "from_files": sorted({e.src for e in v})[:8]} for t, v in targets[:MAX_TARGETS]],
            "sites": [{"src": e.src, "line": e.line, "dst": e.dst} for t, v in targets for e in sorted(v, key=lambda e: e.src)][:MAX_SITES],
            "_ends": {p for e in es for p in (e.src, e.dst)},  # all files at either end (sites are capped); see impact()
        }

    def evidence(self, flows: list[dict]) -> list[dict]:
        """One import site per most-imported target, with how often the two files changed together."""
        cc = self.ctx.cochange
        out = []
        for f in flows:
            for t in f["targets"]:
                site = next((s for s in f["sites"] if s["dst"] == t["file"]), None)
                if site and len(out) < MAX_EVIDENCE:
                    a, b = site["src"], site["dst"]
                    shared = cc.shared.get((a, b) if a < b else (b, a), 0)
                    out.append({"a": a, "b": b, "line": site["line"], "import": True, "cochanges": shared,
                                "commits": commits_for(cc, a, b) if shared else []})
        return out

    # ------------------------------------------------------------------ kinds
    def misplaced(self) -> list[dict]:
        cl = self.cl
        groups: dict[tuple[str, str], list[tuple[str, float]]] = defaultdict(list)
        for members in cl.clusters.values():
            dom, share = module_shares(members, self.mod)[0]
            if share < 0.5:
                continue
            for p in members:
                own = self.mod[p]
                if own == dom or p in self.skip:
                    continue
                wm = weight_by_module(cl.graph, p, self.mod, "reach")
                tot = sum(wm.values())
                if tot >= MIN_FILE_WEIGHT and wm.get(dom, 0) >= MISPLACED_TO * tot and wm.get(own, 0) <= MISPLACED_OWN * tot:
                    groups[(own, dom)].append((p, wm[dom]))
        out = []
        for (own, dom), rows in groups.items():
            rows.sort(key=lambda r: (-r[1], r[0]))
            files = [r[0] for r in rows]
            fs = set(files)
            uses = self.flow(own, dom, src=fs)  # these files import the other module
            used = self.flow(dom, own, dst=fs)  # the other module imports these files
            if uses["imports"] + used["imports"] == 0:
                continue  # coupled only by co-change: nothing a reader can verify in the code
            main = uses if uses["imports"] >= used["imports"] else used
            n = len(files)
            if n == 1 and main is used:
                continue  # one shared class that another module happens to use most: weak evidence
            if main is uses:
                verb = f"mostly use{'s' if n == 1 else ''} '{dom}'"
            else:
                verb = f"{'is' if n == 1 else 'are'} used mostly by '{dom}'"
            out.append({
                "kind": "misplaced", "modules": [own, dom], "files": files, "score": round(sum(r[1] for r in rows), 3),
                "title": f"{n} file{'s' if n > 1 else ''} in '{own}' {verb}",
                "directions": [main, used if main is uses else uses], "evidence": self.evidence([main]),
            })
        return out

    def scattered(self) -> list[dict]:
        out = []
        for cid, members in self.cl.clusters.items():
            shares = [(m, s) for m, s in module_shares(members, self.mod) if s >= SCATTER_MIN_SHARE]
            if len(shares) < 3:
                continue
            ms = [p for p in members if p not in self.skip]
            fs = set(ms)
            mods = [m for m, _ in shares]
            flows = [self.flow(a, b, src=fs, dst=fs) for a in mods for b in mods if a != b]
            flows = sorted((f for f in flows if f["imports"]), key=lambda f: (-f["imports"], f["from"], f["to"]))[:4]
            if not flows:
                continue
            total = sum(f["imports"] for f in flows)
            out.append({
                "kind": "scattered", "cluster": cid, "modules": mods, "files": ms, "score": float(total),
                "title": f"One domain of {len(ms)} files spread over {', '.join(repr(m) for m in mods)}",
                "directions": flows, "evidence": self.evidence(flows),
            })
        return out

    def back(self) -> list[dict]:
        """Module pairs that import each other; the smaller direction is reported against the main one."""
        home = home_domains(self.mod, self.cl.cluster_of)
        out = []
        for a, b in sorted({tuple(sorted(k)) for k in self.by_mods}):
            if not across_domains(a, b, home):
                continue  # same domain: mutual use inside one domain is not a boundary problem
            ab, ba = self.flow(a, b), self.flow(b, a)
            main, back = (ab, ba) if ab["imports"] >= ba["imports"] else (ba, ab)
            if back["imports"] < MIN_BACK_IMPORTS:
                continue
            main["role"], back["role"] = "main", "back"
            files = list(dict.fromkeys([s["src"] for s in back["sites"]] + [s["dst"] for s in back["sites"]]))
            out.append({
                "kind": "back", "modules": [back["from"], back["to"]], "files": files,
                "score": float(back["into_internal_files"] + 0.25 * (back["imports"] - back["into_internal_files"])),
                "title": f"'{back['from']}' depends back on '{back['to']}' ({back['imports']} imports of {back['target_files']} files)",
                "directions": [back, main], "evidence": self.evidence([back]),
            })
        return out

    def impact(self, issue: dict) -> dict:
        """How much fixing the issue matters, comparable across kinds: every file at either end of the issue's imports
        counts 1 plus 1 per commit that changed it in the history window; the sum is scaled by the share of imports that
        reach internal (not published API) files, an API import counting API_WEIGHT. The issue's imports are the ones
        the page highlights: all directions, except the expected 'main' direction of a back dependency."""
        flows = [d for d in issue["directions"] if d.get("role") != "main"]
        ends = set().union(*(d["_ends"] for d in flows)) if flows else set()
        imports = sum(d["imports"] for d in flows)
        internal = sum(d["into_internal_files"] for d in flows)
        changes = sum(self.ctx.cochange.changes.get(p, 0) for p in ends)
        share = (internal + API_WEIGHT * (imports - internal)) / imports if imports else 0.0
        window = (self.ctx.since or "").replace(".", " ").replace("_", " ") or "the analysed history"
        reason = (f"{imports} import{'s' if imports != 1 else ''} connect {len(ends)} files, which changed "
                  f"{changes} time{'s' if changes != 1 else ''} in {window}")
        if imports and internal < imports:
            reason += f"; {round(100 * internal / imports)}% reach internal classes"
        return {"score": round((len(ends) + changes) * share, 1), "files": len(ends), "changes": changes,
                "imports": imports, "internal": internal, "reason": reason}

    def found(self) -> list[dict]:
        """Every candidate of every kind, with its impact."""
        out = self.misplaced() + self.scattered() + self.back()
        for i in out:
            i["impact"] = self.impact(i)
        for i in out:
            for d in i["directions"]:
                d.pop("_ends", None)
        return out

    def candidates(self) -> list[dict]:
        return rank(self.found())


def rank(found: list[dict]) -> list[dict]:
    """Top PER_KIND of each kind by the kind's own strength (`score`; `norm_score` 1.0 = strongest of its kind),
    then all of them ranked by impact; ids follow that order."""
    out = []
    for kind in ("misplaced", "scattered", "back"):
        kind_list = sorted((i for i in found if i["kind"] == kind), key=lambda i: (-i["score"], i["title"]))
        top = kind_list[:PER_KIND]
        best = top[0]["score"] if top else 1
        for i in top:
            i["norm_score"] = round(i["score"] / best, 3) if best else 0.0
        out += top
    out.sort(key=lambda i: (-i["impact"]["score"], -i["norm_score"], i["kind"], i["title"]))
    for n, i in enumerate(out):
        i["id"] = f"{i['kind']}-{n + 1}"
    return out


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a | b else 1.0


def consensus(runs: list[list[dict]], min_agree: float = MIN_AGREE) -> list[dict]:
    """The candidates at least `min_agree` of the runs find. Within one kind, a run's candidate joins the first group
    (in the order groups were made) whose first files it overlaps by >= SAME_FILES and that has none of this run yet.
    Each kept group is represented by its median member by impact (ties: the earlier run), so every number shown
    comes from one real run. `agree` is the share of runs that found it."""
    groups: list[dict] = []
    for r, cands in enumerate(runs):
        for c in sorted(cands, key=lambda c: (-c["score"], c["title"])):
            fs = set(c["files"])
            g = next((g for g in groups if g["kind"] == c["kind"] and r not in g["runs"] and _jaccard(g["files"], fs) >= SAME_FILES), None)
            if g is None:
                g = {"kind": c["kind"], "files": fs, "runs": set(), "members": []}
                groups.append(g)
            g["runs"].add(r)
            g["members"].append((r, c))
    out = []
    for g in groups:
        if len(g["runs"]) < min_agree * len(runs):
            continue
        members = sorted(g["members"], key=lambda m: (m[1]["impact"]["score"], m[0]))
        rep = dict(members[(len(members) - 1) // 2][1])
        rep["agree"] = round(len(g["runs"]) / len(runs), 2)
        out.append(rep)
    return out


def summary(issue: dict) -> str:
    """One verified sentence for the overview, built only from the counted facts."""
    d = issue["directions"]
    f0 = d[0]
    names = ", ".join(t["name"] for t in f0["targets"][:3]) + (", …" if f0["target_files"] > 3 else "")
    s = (f"{f0['from']} → {f0['to']}: {f0['imports']} import{'s' if f0['imports'] != 1 else ''} of "
         f"{f0['target_files']} file{'s' if f0['target_files'] != 1 else ''} ({names}) from {f0['source_files']} file{'s' if f0['source_files'] != 1 else ''}.")
    if issue["kind"] == "back" and len(d) > 1:
        s += f" The main direction, {d[1]['from']} → {d[1]['to']}, has {d[1]['imports']} imports from {d[1]['source_files']} files."
    return s


def run(ctx) -> None:
    det = Detector(ctx)
    runs = [det.found()]
    for seed in SEEDS:
        if seed != ctx.clustering.info.get("seed", SEED):
            cl = cluster(ctx.graph, ctx.hubs, seed=seed, module_of=ctx.clustering.module_of)
            runs.append(Detector(ctx, clustering=cl).found())
    ctx.candidates = rank(consensus(runs))
    for c in ctx.candidates:
        c["summary"] = summary(c)
    kinds = Counter(c["kind"] for c in ctx.candidates)
    ctx.log(f"[detect] {len(ctx.candidates)} candidates {dict(kinds)}, kept by {len(runs)} Louvain seeds agreeing >= {MIN_AGREE:.0%} "
            f"({len(det.skip)} infrastructure files excluded)")
