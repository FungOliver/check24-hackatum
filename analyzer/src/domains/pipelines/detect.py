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

import math
import posixpath
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import networkx as nx

from ..core import API_SURFACE, Edge
from .cluster import SEED, cluster, language_family, module_shares, weight_by_module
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
EXPAND_RESOLUTION = 2.0  # finer Louvain resolution used only if < TOP findings survive the main search
EXPAND_MIN_BACK = 2  # minimum internal back-imports for same-domain module cycles in the extended search
EXPAND_ASYM_MAIN = 10  # minimum main-direction imports for 1-2 import asymmetric back-leaks
EXPAND_ASYM_RATIO = 5  # main / back ratio required for 1-2 import asymmetric back-leaks
EXPAND_MAX = 24  # cap on newly discovered fallback candidates per run


LANG_LABEL = {"jvm": "Java", "js": "TS/JS", "php": "PHP", "py": "Python", "go": "Go"}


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
    """Whether both modules have home domains and those domains differ (symmetric in a and b)."""
    return home.get(a) is not None and home.get(b) is not None and home[a] != home[b]


def _impact_from(ends: set[str], pairs: set[tuple[str, str]], imports: int, internal: int,
                 changes_map, shared_map, since: str) -> dict:
    """Compute deterministic impact score:
    - per-file churn is damped with log2(1 + commits) so a single unrelated hot file cannot dominate
      (for 1 commit, log2(2) == 1.0);
    - actual cross-boundary co-changes add a log-damped ripple-effect bonus;
    - scaled by internal import share (published API / type-only imports count API_WEIGHT)."""
    raw_changes = sum(changes_map.get(p, 0) for p in ends)
    damped_changes = sum(math.log2(1 + changes_map.get(p, 0)) for p in ends)
    cross_co = sum(math.log2(1 + shared_map.get((a, b) if a < b else (b, a), 0))
                   for a, b in pairs if shared_map.get((a, b) if a < b else (b, a), 0) > 0)
    share = (internal + API_WEIGHT * (imports - internal)) / imports if imports else 0.0
    window = (since or "").replace(".", " ").replace("_", " ") or "the analysed history"
    reason = (f"{imports} import{'s' if imports != 1 else ''} connect {len(ends)} files, which changed "
              f"{raw_changes} time{'s' if raw_changes != 1 else ''} in {window}")
    if imports and internal < imports:
        reason += f"; {round(100 * internal / imports)}% reach internal classes"
    return {"score": round((len(ends) + damped_changes + cross_co) * share, 1), "files": len(ends),
            "changes": raw_changes, "imports": imports, "internal": internal, "reason": reason}


def recompute_impact(issue: dict, detail: dict | None, changes_map, shared_map, since: str) -> None:
    """When the reviewer marks some targets as `inherent_to_design` while keeping others, recompute impact over only
    the non-inherent targets so a few misplaced helpers inside a large intended boundary do not outrank a pure violation."""
    targets = (detail or {}).get("targets") or []
    inherent = {t["target"] for t in targets if t.get("assessment") == "inherent_to_design"}
    violating = {t["target"] for t in targets if t.get("assessment") != "inherent_to_design"}
    if not inherent or not violating:
        return
    flows = [d for d in issue.get("directions") or [] if d.get("role") != "main"]
    if not flows:
        return
    ends: set[str] = set()
    pairs: set[tuple[str, str]] = set()
    imports = 0
    internal = 0
    for d in flows:
        kept_targets = [t for t in d.get("targets") or [] if t["name"] not in inherent]
        if kept_targets:
            imports += sum(t["imports"] for t in kept_targets)
            internal += sum(t["imports"] for t in kept_targets if not t.get("public_api"))
        for s in d.get("sites") or []:
            if name_of(s["dst"]) not in inherent:
                ends.add(s["src"])
                ends.add(s["dst"])
                pairs.add((s["src"], s["dst"]))
        for t in kept_targets:
            ends.add(t["file"])
            for src in t.get("from_files") or []:
                ends.add(src)
                pairs.add((src, t["file"]))
    if not imports or not ends:
        return
    prev = issue.get("impact") or {}
    updated = _impact_from(ends, pairs, imports, internal, changes_map, shared_map, since)
    # Never let post-review recomputation exceed the original full-candidate score (preserves branch-and-bound bound)
    orig_score = prev.get("original_score", prev.get("score"))
    if orig_score is not None:
        updated["score"] = min(updated["score"], orig_score)
        updated["original_score"] = orig_score
    issue["impact"] = updated


@dataclass
class Detector:
    ctx: object
    clustering: object = None  # default: ctx.clustering
    skip: set[str] = field(default_factory=set)
    surface: set[str] = field(default_factory=set)
    by_mods: dict[tuple[str, str], list[Edge]] = field(default_factory=dict)  # (src module, dst module) -> edges
    by_mods_lang: dict[tuple[str, str, str], list[Edge]] = field(default_factory=dict)  # (lang_fam, src mod, dst mod) -> edges
    importers_all: dict[str, set[str]] = field(default_factory=dict)  # dst file -> set of importing modules (incl. public/type)
    instability: dict[str, dict[str, float]] = field(default_factory=dict)  # lang_fam -> module -> Ce / (Ca + Ce)
    in_modules: dict[str, dict[str, set[str]]] = field(default_factory=dict)  # lang_fam -> module -> importing modules
    has_public: set[tuple[str, str, str]] = field(default_factory=set)  # (lang_fam, src mod, dst mod) with public/api imports

    def __post_init__(self):
        ctx = self.ctx
        self.cl = self.clustering or ctx.clustering
        self.mod = self.cl.module_of
        self.skip = {p for p, f in ctx.facts.items() if "infrastructure" in f.tags}
        self.surface = {p for p, f in ctx.facts.items() if "api-surface" in f.tags or API_SURFACE.search(p)}
        by: dict[tuple[str, str], list[Edge]] = defaultdict(list)
        by_lang: dict[tuple[str, str, str], list[Edge]] = defaultdict(list)
        imp_mods: dict[str, set[str]] = defaultdict(set)
        in_m: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        out_m: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        pub_pairs: set[tuple[str, str, str]] = set()
        seen = set()
        for e in sorted(ctx.edges, key=lambda e: (e.src, e.dst, e.kind != "import")):
            if e.kind == "ref" or e.src in self.skip or e.dst in self.skip or (e.src, e.dst) in seen:
                continue  # same-package references have no import line; count each (src, dst) once
            seen.add((e.src, e.dst))
            ma, mb = self.mod[e.src], self.mod[e.dst]
            imp_mods[e.dst].add(ma)
            if ma != mb:
                fam = language_family(e.src)
                by[(ma, mb)].append(e)
                by_lang[(fam, ma, mb)].append(e)
                out_m[fam][ma].add(mb)
                in_m[fam][mb].add(ma)
                if e.kind in ("public", "type") or e.dst in self.surface:
                    pub_pairs.add((fam, ma, mb))
        self.by_mods = dict(by)
        self.by_mods_lang = dict(by_lang)
        self.importers_all = dict(imp_mods)
        self.in_modules = {fam: dict(d) for fam, d in in_m.items()}
        self.has_public = pub_pairs
        inst: dict[str, dict[str, float]] = {}
        for fam in set(in_m) | set(out_m):
            mods_f = set(in_m[fam]) | set(out_m[fam])
            inst[fam] = {}
            for m in mods_f:
                ca, ce = len(in_m[fam].get(m, ())), len(out_m[fam].get(m, ()))
                inst[fam][m] = ce / (ca + ce) if (ca + ce) else 0.5
        self.instability = inst

    def _pick_main_back(self, ab: dict, ba: dict, lang: str) -> tuple[dict, dict]:
        """Pick (main, back) direction: clear >=2x dominance wins; near-equal pairs use global module instability
        (higher-instability consumer -> lower-instability foundation is main) so direction does not flip on 1-2 imports."""
        na, nb = ab["imports"], ba["imports"]
        if na >= 2 * nb:
            return ab, ba
        if nb >= 2 * na:
            return ba, ab
        inst = self.instability.get(lang, {})
        ia, ib = inst.get(ab["from"], 0.5), inst.get(ba["from"], 0.5)
        if abs(ia - ib) >= 0.05:
            return (ab, ba) if ia > ib else (ba, ab)
        return (ab, ba) if na >= nb else (ba, ab)

    # ------------------------------------------------------------------ facts
    def flow(self, a: str, b: str, src: set[str] | None = None, dst: set[str] | None = None, lang: str | None = None) -> dict:
        """Imports from module a to module b (optionally restricted to files or one language family)."""
        raw = self.by_mods_lang.get((lang, a, b), []) if lang else self.by_mods.get((a, b), [])
        es = [e for e in raw if (src is None or e.src in src) and (dst is None or e.dst in dst)]
        by_target: dict[str, list[Edge]] = defaultdict(list)
        for e in es:
            by_target[e.dst].append(e)
        targets = sorted(by_target.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        out = {
            "from": a, "to": b, "imports": len(es),
            "source_files": len({e.src for e in es}), "target_files": len(by_target),
            "into_internal_files": sum(1 for e in es if e.dst not in self.surface and e.kind not in ("public", "type")),
            "targets": [{"file": t, "name": name_of(t), "imports": len(v),
                         "public_api": t in self.surface or all(e.kind in ("public", "type") for e in v),
                         "from_files": sorted({e.src for e in v})[:8]} for t, v in targets[:MAX_TARGETS]],
            "sites": [{"src": e.src, "line": e.line, "dst": e.dst} for t, v in targets for e in sorted(v, key=lambda e: e.src)][:MAX_SITES],
            "_ends": {p for e in es for p in (e.src, e.dst)},  # all files at either end (sites are capped); see impact()
            "_pairs": {(e.src, e.dst) for e in es},
        }
        if lang:
            out["lang"] = lang
        return out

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
                if tot < MIN_FILE_WEIGHT or wm.get(dom, 0) < MISPLACED_TO * tot or wm.get(own, 0) > MISPLACED_OWN * tot:
                    continue
                # Check full coupling weight (including public/API edges) so shared libraries used by many modules
                # via public APIs do not look single-consumer just because one consumer uses an internal path.
                wm_all = weight_by_module(cl.graph, p, self.mod, "weight")
                tot_all = sum(wm_all.values())
                if tot_all > 0 and wm_all.get(dom, 0) < MISPLACED_TO * tot_all:
                    continue
                groups[(own, dom)].append((p, wm[dom]))
        out = []
        for (own, dom), rows in groups.items():
            rows.sort(key=lambda r: (-r[1], r[0]))
            files = [r[0] for r in rows]
            fs = set(files)
            uses = self.flow(own, dom, src=fs)  # these files import the other module
            used = self.flow(dom, own, dst=fs)  # the other module imports these files
            if uses["into_internal_files"] + used["into_internal_files"] == 0:
                continue  # coupled only by co-change or public/type-only APIs
            main = uses if uses["imports"] >= used["imports"] else used
            if main is used:
                # Incoming-only provider files (shared helpers, SPI, UI libs): drop files that are published API
                # or imported by any other module (including their own module), as those are shared abstractions.
                priv = [r for r in rows if r[0] not in self.surface and not (self.importers_all.get(r[0], set()) - {dom})]
                if not priv:
                    continue
                rows = priv
                files = [r[0] for r in rows]
                fs = set(files)
                uses = self.flow(own, dom, src=fs)
                used = self.flow(dom, own, dst=fs)
                if uses["into_internal_files"] + used["into_internal_files"] == 0:
                    continue
                main = uses if uses["imports"] >= used["imports"] else used
            else:
                if uses["into_internal_files"] == 0:
                    continue
                # Skip expected one-way consumption of a broad shared foundation module when `own` already
                # normally depends on `dom` (e.g. docs -> ui, controllers -> core/framework).
                fams = {language_family(p) for p in files}
                if len(fams) == 1:
                    fam = next(iter(fams))
                    dom_importers = self.in_modules.get(fam, {}).get(dom, set())
                    dom_to_own = len(self.by_mods_lang.get((fam, dom, own), []))
                    other_own_to_dom = any(e.src not in fs for e in self.by_mods_lang.get((fam, own, dom), []))
                    if len(dom_importers) >= 3 and dom_to_own == 0 and other_own_to_dom:
                        continue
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
            flows = sorted((f for f in flows if f["imports"]), key=lambda f: (-f["imports"], f["from"], f["to"]))
            internal_total = sum(f["into_internal_files"] for f in flows)
            if internal_total < 2:
                continue  # pure public-API / type-only cross-module usage is not domain scatter
            # Distinguish a real structural tangle from a clean layered DAG (e.g. Controller -> Service -> DB):
            # keep if the cluster's modules contain a cycle, violate global layering, or bypass a public API boundary.
            dg = nx.DiGraph()
            for f in flows:
                dg.add_edge(f["from"], f["to"])
            has_cycle = not nx.is_directed_acyclic_graph(dg)
            anti_layer = False
            bypasses_public = False
            for f in flows:
                if f["into_internal_files"] <= 0:
                    continue
                fams = {language_family(s["src"]) for s in f["sites"]}
                for fam in fams:
                    inst = self.instability.get(fam, {})
                    if inst.get(f["from"], 0.5) + 0.15 < inst.get(f["to"], 0.5):
                        anti_layer = True
                    if (fam, f["from"], f["to"]) in self.has_public:
                        bypasses_public = True
            if not (has_cycle or anti_layer or bypasses_public):
                continue
            flows = flows[:4]
            total = sum(f["into_internal_files"] + API_WEIGHT * (f["imports"] - f["into_internal_files"]) for f in flows)
            out.append({
                "kind": "scattered", "cluster": cid, "modules": mods, "files": ms, "score": float(round(total, 3)),
                "title": f"One domain of {len(ms)} files spread over {', '.join(repr(m) for m in mods)}",
                "directions": flows, "evidence": self.evidence(flows),
            })
        return out

    def multi_hop_cycles(self) -> list[dict]:
        """3-module directed cycles over internal imports (A -> B -> C -> A) where no leg is already a 2-node cycle.
        The weakest leg (fewest internal imports) is marked role='back' (the cycle-closing edge to break) and the
        other two legs role='main', so impact is comparable to `back` and `Detail` highlights the break edge."""
        out: list[dict] = []
        fams = sorted({fam for fam, _, _ in self.by_mods_lang})
        for fam in fams:
            dg = nx.DiGraph()
            pair_flows: dict[tuple[str, str], dict] = {}
            for (f, a, b), es in self.by_mods_lang.items():
                if f != fam:
                    continue
                fl = self.flow(a, b, lang=fam)
                if fl["into_internal_files"] >= MIN_BACK_IMPORTS:
                    dg.add_edge(a, b)
                    pair_flows[(a, b)] = fl
            found_fam: list[dict] = []
            seen_cycles: set[frozenset[str]] = set()
            for scc in sorted((sorted(c) for c in nx.strongly_connected_components(dg) if len(c) >= 3),
                              key=lambda c: (-len(c), c[0])):
                sub = dg.subgraph(scc)
                for start in scc:
                    for nxt in sorted(sub.successors(start)):
                        if nxt <= start:
                            continue
                        for mid in sorted(sub.successors(nxt)):
                            if mid <= start or mid == nxt:
                                continue
                            if sub.has_edge(mid, start):
                                cyc = [start, nxt, mid]
                                key = frozenset(cyc)
                                if key in seen_cycles:
                                    continue
                                legs = [(start, nxt), (nxt, mid), (mid, start)]
                                # Skip if any leg is already a 2-node cycle (already surfaced by `back`)
                                if any(sub.has_edge(v, u) for u, v in legs):
                                    continue
                                seen_cycles.add(key)
                                flows = [dict(pair_flows[leg]) for leg in legs]
                                for fl in flows:
                                    fl["_ends"] = set(fl["_ends"])
                                    fl["_pairs"] = set(fl["_pairs"])
                                # Weakest leg is the cycle-closing feedback edge
                                flows.sort(key=lambda fl: (fl["into_internal_files"], fl["imports"], fl["from"], fl["to"]))
                                flows[0]["role"] = "back"
                                for fl in flows[1:]:
                                    fl["role"] = "main"
                                files = sorted(flows[0]["_ends"])
                                score = float(flows[0]["into_internal_files"])
                                found_fam.append({
                                    "kind": "scattered", "modules": cyc, "files": files, "score": score,
                                    "title": f"3-module cycle {' → '.join(repr(m) for m in [*cyc, cyc[0]])}",
                                    "directions": flows, "evidence": self.evidence([flows[0]]),
                                })
            found_fam.sort(key=lambda c: (-c["score"], c["title"]))
            out.extend(found_fam[:4])
        return out

    def _make_back(self, back: dict, main: dict) -> dict:
        main["role"], back["role"] = "main", "back"
        files = list(dict.fromkeys([s["src"] for s in back["sites"]] + [s["dst"] for s in back["sites"]]))
        lang = back.get("lang")
        fams = {f for f, a, b in self.by_mods_lang if {a, b} == {back["from"], back["to"]}}
        prefix = f"{LANG_LABEL.get(lang, lang)}: " if lang and len(fams) > 1 else ""
        return {
            "kind": "back", "modules": [back["from"], back["to"]], "files": files,
            "score": float(back["into_internal_files"] + 0.25 * (back["imports"] - back["into_internal_files"])),
            "title": f"'{back['from']}' depends back on '{back['to']}' ({prefix}{back['imports']} imports of {back['target_files']} files)",
            "directions": [back, main], "evidence": self.evidence([back]),
        }

    def back(self) -> list[dict]:
        """Module pairs of the same language family that import each other; the smaller (or anti-layer) direction is
        reported against the main one. Includes strong same-domain internal cycles that Louvain may have merged."""
        home = home_domains(self.mod, self.cl.cluster_of)
        out = []
        pairs = sorted({(fam, *sorted((a, b))) for fam, a, b in self.by_mods_lang})
        for fam, a, b in pairs:
            ab, ba = self.flow(a, b, lang=fam), self.flow(b, a, lang=fam)
            if ab["imports"] == 0 or ba["imports"] == 0:
                continue
            main, back = self._pick_main_back(ab, ba, fam)
            if back["imports"] < MIN_BACK_IMPORTS or back["into_internal_files"] < 1:
                continue
            across = across_domains(a, b, home)
            if not across and back["into_internal_files"] < MIN_BACK_IMPORTS:
                continue  # weak same-domain mutual link; strong internal cycles (>= MIN_BACK_IMPORTS) are kept
            out.append(self._make_back(back, main))
        return out

    def expanded_back(self) -> list[dict]:
        """Fallback back-dependencies with internal imports:
        - smaller same-domain module cycles (EXPAND_MIN_BACK .. MIN_BACK_IMPORTS - 1 internal imports);
        - asymmetric small back-leaks (1 to MIN_BACK_IMPORTS-1 imports, >= 1 internal) against a large main direction."""
        home = home_domains(self.mod, self.cl.cluster_of)
        out = []
        pairs = sorted({(fam, *sorted((a, b))) for fam, a, b in self.by_mods_lang})
        for fam, a, b in pairs:
            ab, ba = self.flow(a, b, lang=fam), self.flow(b, a, lang=fam)
            if ab["imports"] == 0 or ba["imports"] == 0:
                continue
            main, back = self._pick_main_back(ab, ba, fam)
            if back["imports"] == 0 or back["into_internal_files"] < 1:
                continue
            across = across_domains(a, b, home)
            same_domain_cycle = not across and back["imports"] >= EXPAND_MIN_BACK and back["into_internal_files"] >= EXPAND_MIN_BACK
            asym_leak = (back["imports"] < MIN_BACK_IMPORTS
                         and main["imports"] >= EXPAND_ASYM_MAIN and main["imports"] >= EXPAND_ASYM_RATIO * back["imports"])
            if same_domain_cycle or asym_leak:
                out.append(self._make_back(back, main))
        return self._finalize(out)

    def impact(self, issue: dict) -> dict:
        """How much fixing the issue matters, comparable across kinds: every file at either end of the issue's imports
        counts 1 plus log-damped commits + cross-boundary co-change bonus; scaled by internal import share."""
        flows = [d for d in issue["directions"] if d.get("role") != "main"]
        ends = set().union(*(d["_ends"] for d in flows)) if flows else set()
        pairs = set().union(*(d.get("_pairs", set()) for d in flows)) if flows else set()
        imports = sum(d["imports"] for d in flows)
        internal = sum(d["into_internal_files"] for d in flows)
        return _impact_from(ends, pairs, imports, internal, self.ctx.cochange.changes, self.ctx.cochange.shared, self.ctx.since)

    def _finalize(self, out: list[dict]) -> list[dict]:
        for i in out:
            i["impact"] = self.impact(i)
        for i in out:
            for d in i["directions"]:
                d.pop("_ends", None)
                d.pop("_pairs", None)
        return out

    def found(self) -> list[dict]:
        """Every candidate of every kind, with its impact."""
        scat = self.scattered()
        scat_mods = [set(c["modules"]) for c in scat]
        cycles = [c for c in self.multi_hop_cycles() if not any(set(c["modules"]) <= m for m in scat_mods)]
        return self._finalize(self.misplaced() + scat + cycles + self.back())

    def candidates(self) -> list[dict]:
        return rank(self.found())


def split_ranked(found: list[dict], per_kind: int = PER_KIND) -> tuple[list[dict], list[dict]]:
    """Split consensus candidates into the primary pool (top `per_kind` of each kind, ranked by impact) and the
    overflow pool (everything else, ranked by impact) used to extend the search when fewer than TOP findings survive."""
    primary, overflow = [], []
    for kind in ("misplaced", "scattered", "back"):
        kind_list = sorted((i for i in found if i["kind"] == kind), key=lambda i: (-i["score"], i["title"]))
        best = kind_list[0]["score"] if kind_list else 1
        for i in kind_list:
            i["norm_score"] = round(i["score"] / best, 3) if best else 0.0
        primary += kind_list[:per_kind]
        overflow += kind_list[per_kind:]
    key = lambda i: (-i["impact"]["score"], -i["norm_score"], i["kind"], i["title"])
    primary.sort(key=key)
    overflow.sort(key=key)
    for n, i in enumerate(primary):
        i["id"] = f"{i['kind']}-{n + 1}"
    return primary, overflow


def rank(found: list[dict]) -> list[dict]:
    """Top PER_KIND of each kind by the kind's own strength (`score`; `norm_score` 1.0 = strongest of its kind),
    then all of them ranked by impact; ids follow that order."""
    return split_ranked(found)[0]


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a | b else 1.0


def _back_key(c: dict) -> tuple | None:
    if c.get("kind") != "back" or not c.get("modules"):
        return None
    dirs = c.get("directions") or []
    lang = dirs[0].get("lang") if dirs else None
    return (tuple(c["modules"]), lang)


def _same_candidate(a: dict, b: dict) -> bool:
    if a["kind"] != b["kind"]:
        return False
    if a["kind"] == "back":
        ka, kb = _back_key(a), _back_key(b)
        if ka is not None and kb is not None:
            return ka == kb
    return _jaccard(set(a["files"]), set(b["files"])) >= SAME_FILES


def expand(ctx, seen: list[dict], limit: int = EXPAND_MAX, resolution: float = EXPAND_RESOLUTION) -> list[dict]:
    """Extended deterministic search run only when the initial search (plus consensus overflow) yields fewer than TOP
    surviving findings:
    1. Internal back-dependencies filtered out of the first pass (same-domain cycles and high-asymmetry small leaks).
    2. Finer-resolution Louvain domains (`resolution` over SEEDS with consensus), keeping only candidates with internal
       imports so public-API monorepo usage does not flood the reviewer."""
    if ctx.graph is None or ctx.clustering is None:
        return []
    det = Detector(ctx)
    pool = det.expanded_back()
    runs = []
    for seed in SEEDS:
        cl = cluster(ctx.graph, ctx.hubs, seed=seed, module_of=ctx.clustering.module_of, resolution=resolution,
                     declared_roots=ctx.clustering.declared_roots)
        runs.append(Detector(ctx, clustering=cl).found())
    pool += [c for c in consensus(runs) if (c.get("impact") or {}).get("internal", 0) >= 1]
    pool.sort(key=lambda i: (-i["impact"]["score"], -i["score"], i["kind"], i["title"]))
    out: list[dict] = []
    known = list(seen)
    for c in pool:
        if any(_same_candidate(c, prev) for prev in known):
            continue
        item = dict(c)
        item["summary"] = summary(item)
        item["expanded"] = True
        known.append(item)
        out.append(item)
        if len(out) >= limit:
            break
    ctx.log(f"[detect] extended search found {len(out)} extra candidates (resolution={resolution})")
    return out


def consensus(runs: list[list[dict]], min_agree: float = MIN_AGREE) -> list[dict]:
    """The candidates at least `min_agree` of the runs find. Within one kind, a run's candidate joins the first group
    (in the order groups were made) whose first files it overlaps by >= SAME_FILES and that has none of this run yet.
    Each kept group is represented by its median member by impact (ties: the earlier run), so every number shown
    comes from one real run. `agree` is the share of runs that found it."""
    groups: list[dict] = []
    for r, cands in enumerate(runs):
        for c in sorted(cands, key=lambda c: (-c["score"], c["title"])):
            fs = set(c["files"])
            bk = _back_key(c)
            g = next((g for g in groups if g["kind"] == c["kind"] and r not in g["runs"]
                      and ((bk is not None and g["back_key"] == bk) or (bk is None and _jaccard(g["files"], fs) >= SAME_FILES))), None)
            if g is None:
                g = {"kind": c["kind"], "files": fs, "back_key": bk, "runs": set(), "members": []}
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
            cl = cluster(ctx.graph, ctx.hubs, seed=seed, module_of=ctx.clustering.module_of,
                         declared_roots=ctx.clustering.declared_roots)
            runs.append(Detector(ctx, clustering=cl).found())
    ctx.candidates, ctx.overflow = split_ranked(consensus(runs))
    for c in (*ctx.candidates, *ctx.overflow):
        c["summary"] = summary(c)
    kinds = Counter(c["kind"] for c in ctx.candidates)
    ctx.log(f"[detect] {len(ctx.candidates)} candidates {dict(kinds)} (+{len(ctx.overflow)} overflow), kept by {len(runs)} Louvain seeds agreeing >= {MIN_AGREE:.0%} "
            f"({len(det.skip)} infrastructure files excluded)")
