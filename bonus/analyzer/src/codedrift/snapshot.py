"""Deterministic single-snapshot analysis: git window history, module model, findings, and pain-ranked issues."""

from __future__ import annotations

import hashlib
import posixpath
import re
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import combinations
from pathlib import Path

import networkx as nx

from . import gitio
from .config import RepoConfig
from .parse import Edge, Function, ParsedFile, TsResolver, parse_file, resolve_java, resolve_ts

REC, UNIT, BODY_END = "\x1e", "\x1f", "\x1d"
MAX_EVIDENCE = 8
HOTSPOT_CANDIDATES = 60
TOP_N = 10
MAX_PER_CATEGORY_IN_TOP = 4

SEVERITY = {"cycle": 1.0, "upward": 1.0, "boundary": 0.8, "layer": 0.6}
CATEGORY = {
    "hotspot": "hotspot",
    "cycle": "tangle",
    "upward": "tangle",
    "boundary": "tangle",
    "layer": "tangle",
    "hidden_coupling": "hidden_coupling",
}
KIND_LABEL = {
    "cycle": "mutual dependency",
    "upward": "foundation depends on feature",
    "boundary": "module boundary violation",
    "layer": "layering violation",
    "hidden_coupling": "hidden coupling",
    "hotspot": "hotspot",
}

AI_AUTHOR_RE = re.compile(
    r"copilot-swe-agent|copilot@|github-copilot|claude\[bot\]|noreply@anthropic\.com|"
    r"cursoragent|devin-ai|openai-codex|codex\[bot\]|noreply@openai\.com|"
    r"\baider\b|sweep-ai|\bjunie\b|windsurf|gemini-code-assist|amazon-q|\bqodo\b",
    re.IGNORECASE,
)
AI_TRAILER_RE = re.compile(
    r"^(?:co-authored-by|generated-by|assisted-by|ai-assisted-by)\s*:\s*(.+)$",
    re.IGNORECASE | re.MULTILINE,
)
AI_TRAILER_TOOL_RE = re.compile(
    r"claude|copilot|cursor|devin|codex|gemini|chatgpt|openai|anthropic|aider|sweep|junie|windsurf|cody|qodo|amazon\s+q",
    re.IGNORECASE,
)
AI_BODY_RE = re.compile(
    r"(?:generated|authored|written|created)\s+(?:with|by|using)\s+(?:\[)?(?:claude|github\s+copilot|copilot|cursor|chatgpt|codex|devin|gemini|aider|windsurf|amazon\s+q)\b|"
    r"🤖\s*generated\s+with[^\n]*",
    re.IGNORECASE,
)


def detect_ai(author: str, email: str, body: str) -> tuple[bool, str | None, str | None]:
    """Strict AI-commit detection using author identities, trailers, and explicit body attribution."""
    who = f"{author} {email}"
    if AI_AUTHOR_RE.search(who):
        return True, normalize_ai_tool(who), "author"
    for m in AI_TRAILER_RE.finditer(body):
        val = m.group(1)
        if AI_TRAILER_TOOL_RE.search(val):
            return True, normalize_ai_tool(val), "trailer"
    m_body = AI_BODY_RE.search(body)
    if m_body:
        return True, normalize_ai_tool(m_body.group(0)), "body"
    return False, None, None


def normalize_ai_tool(text: str) -> str:
    low = text.lower()
    if "claude" in low or "anthropic" in low:
        return "Claude"
    if "copilot" in low:
        return "Copilot"
    if "cursor" in low:
        return "Cursor"
    if "codex" in low or "openai" in low or "chatgpt" in low:
        return "Codex"
    if "devin" in low:
        return "Devin"
    if "gemini" in low:
        return "Gemini"
    if "aider" in low:
        return "Aider"
    return "Other"


def split_rename(raw: str) -> tuple[str | None, str]:
    if " => " not in raw:
        return None, raw
    if "{" in raw and "}" in raw:
        pre, rest = raw.split("{", 1)
        mid, post = rest.split("}", 1)
        old_mid, new_mid = mid.split(" => ", 1)
        old = (pre + old_mid + post).replace("//", "/")
        new = (pre + new_mid + post).replace("//", "/")
        return old, new
    old, new = raw.split(" => ", 1)
    return old, new


@dataclass
class Commit:
    sha: str
    author: str
    time: int
    subject: str
    bugfix: bool
    ai: bool
    files: list[str]


@dataclass
class FileHistory:
    commits: int = 0
    bugfixes: int = 0
    ai_commits: int = 0
    added: int = 0
    deleted: int = 0
    authors: Counter = field(default_factory=Counter)
    commit_ids: set[int] = field(default_factory=set)
    first: int = 0
    last: int = 0

    @property
    def top_author_share(self) -> float:
        total = sum(self.authors.values())
        return round(max(self.authors.values()) / total, 3) if total else 0.0


@dataclass
class History:
    since: int
    until: int
    commits: list[Commit]
    skipped_bulk: int
    skipped_bot: int
    files: dict[str, FileHistory]
    cochange: Counter


def _parse_window_log(text: str) -> list[tuple[str, str, str, int, str, str, list[tuple[str | None, str, int, int]]]]:
    out = []
    for rec in text.split(REC)[1:]:
        if BODY_END not in rec:
            continue
        meta_part, stat_part = rec.split(BODY_END, 1)
        header_end = meta_part.find("\n")
        if header_end == -1:
            header_line, body = meta_part, ""
        else:
            header_line, body = meta_part[:header_end], meta_part[header_end + 1 :]
        parts_h = header_line.split(UNIT)
        if len(parts_h) < 5:
            continue
        sha, author, email, ts, subject = parts_h[:5]
        entries = []
        for line in stat_part.splitlines():
            parts = line.split("\t")
            if len(parts) != 3:
                continue
            a, d, raw = parts
            old, new = split_rename(raw)
            entries.append((old, new, int(a) if a.isdigit() else 0, int(d) if d.isdigit() else 0))
        out.append((sha, author, email, int(ts), subject, body, entries))
    return out


def load_window_history(repo: Path, sha: str, until: int, cfg: RepoConfig, scope: set[str]) -> History:
    since = until - int(cfg.window_months * 30.44 * 86400)
    fmt = f"{REC}%H{UNIT}%an{UNIT}%ae{UNIT}%ct{UNIT}%s\n%b{BODY_END}"
    since_iso = datetime.fromtimestamp(since, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    text = gitio.git(repo, "log", "--no-merges", "-M", "--numstat", f"--format={fmt}", f"--since={since_iso}", sha)
    bugfix_re = re.compile(cfg.bugfix_regex, re.IGNORECASE)

    alias: dict[str, str] = {}
    commits: list[Commit] = []
    skipped_bulk = skipped_bot = 0
    files: dict[str, FileHistory] = defaultdict(FileHistory)
    cochange: Counter = Counter()

    for sha_, author, email, ts, subject, body, entries in _parse_window_log(text):
        paths = []
        for old, new, _a, _d in entries:
            current = alias.get(new, new)
            if old is not None:
                alias[old] = current
            paths.append(current)

        is_ai, _tool, _sig = detect_ai(author, email, body)
        who = f"{author} {email}".lower()
        if any(b.lower() in who for b in cfg.bot_patterns) and not is_ai:
            skipped_bot += 1
            continue
        if len(entries) > cfg.max_commit_files:
            skipped_bulk += 1
            continue

        c = Commit(
            sha=sha_,
            author=author,
            time=ts,
            subject=subject,
            bugfix=bool(bugfix_re.search(subject)),
            ai=is_ai,
            files=paths,
        )
        commits.append(c)
        touched = sorted({p for p in paths if p in scope})
        for (_old, _new, a, d), p in zip(entries, paths):
            if p not in scope:
                continue
            fh = files[p]
            fh.added += a
            fh.deleted += d
        for p in touched:
            fh = files[p]
            fh.commit_ids.add(len(commits) - 1)
            fh.commits += 1
            fh.bugfixes += int(c.bugfix)
            fh.ai_commits += int(c.ai)
            fh.authors[author] += 1
            fh.first = ts if not fh.first else min(fh.first, ts)
            fh.last = max(fh.last, ts)
        if len(touched) >= 2:
            for a, b in combinations(touched, 2):
                cochange[(a, b)] += 1

    return History(
        since=since,
        until=until,
        commits=commits,
        skipped_bulk=skipped_bulk,
        skipped_bot=skipped_bot,
        files=dict(files),
        cochange=cochange,
    )


# ---------------------------------------------------------------- Model


@dataclass
class FileNode:
    path: str
    module: str
    side: str
    sub: str | None
    package: str
    lang: str
    loc: int
    decisions: int
    max_ccn: int
    functions: list[Function]
    types: list
    commits: int = 0
    bugfixes: int = 0
    ai_commits: int = 0
    authors: int = 0
    top_author_share: float = 0.0
    commit_ids: frozenset[int] = frozenset()


@dataclass
class ModuleNode:
    id: str
    side: str
    files: list[str] = field(default_factory=list)
    loc: int = 0
    commits: int = 0
    foundation: bool = False
    has_api: bool = False
    enforced: bool = False

    @property
    def name(self) -> str:
        return self.id.split("/", 1)[1]


@dataclass
class ModuleEdge:
    source: str
    target: str
    refs: list[Edge] = field(default_factory=list)

    @property
    def weight(self) -> int:
        return len(self.refs)


@dataclass
class Model:
    files: dict[str, FileNode]
    modules: dict[str, ModuleNode]
    file_edges: list[Edge]
    module_edges: dict[tuple[str, str], ModuleEdge]

    def side_modules(self, side: str) -> list[str]:
        return sorted(m for m, n in self.modules.items() if n.side == side)


def build_model(cfg: RepoConfig, parsed: dict[str, ParsedFile], edges: list[Edge], hist: History) -> Model:
    files: dict[str, FileNode] = {}
    modules: dict[str, ModuleNode] = {}
    for path in sorted(parsed):
        pf = parsed[path]
        module, side, sub = cfg.module_of(path)
        fh = hist.files.get(path)
        node = FileNode(
            path=path,
            module=module,
            side=side,
            sub=sub,
            package=posixpath.dirname(path),
            lang=pf.lang,
            loc=pf.loc,
            decisions=pf.decisions,
            max_ccn=pf.max_ccn,
            functions=pf.functions,
            types=pf.types,
        )
        if fh is not None:
            node.commits = fh.commits
            node.bugfixes = fh.bugfixes
            node.ai_commits = fh.ai_commits
            node.authors = len(fh.authors)
            node.top_author_share = fh.top_author_share
            node.commit_ids = frozenset(fh.commit_ids)
        files[path] = node
        mod = modules.setdefault(module, ModuleNode(id=module, side=side))
        mod.files.append(path)
        mod.loc += node.loc
        mod.commits += node.commits
        if sub is not None and sub == cfg.boundary.require_package:
            mod.has_api = True

    module_edges: dict[tuple[str, str], ModuleEdge] = {}
    for e in edges:
        a, b = files[e.src].module, files[e.dst].module
        if a != b:
            module_edges.setdefault((a, b), ModuleEdge(a, b)).refs.append(e)

    dependents: dict[str, set[str]] = defaultdict(set)
    for a, b in module_edges:
        if modules[a].side == modules[b].side:
            dependents[b].add(a)
    for side in sorted({m.side for m in modules.values()} - {"other"}):
        mods = [m for m in modules.values() if m.side == side]
        for m in mods:
            if cfg.foundation is not None:
                m.foundation = m.id in cfg.foundation
            else:
                m.foundation = len(mods) > 2 and len(dependents[m.id]) >= cfg.foundation_threshold * (len(mods) - 1)
    for m in modules.values():
        m.enforced = m.side == cfg.boundary.applies_to_side and m.name in cfg.boundary.enforced_modules

    return Model(files=files, modules=modules, file_edges=edges, module_edges=dict(sorted(module_edges.items())))


# ---------------------------------------------------------------- Findings & Issues


@dataclass
class Evidence:
    file: str
    start: int
    end: int
    note: str


@dataclass
class Finding:
    kind: str
    key: str
    title: str
    severity: float
    files: list[str]
    modules: list[str]
    edges: list[tuple[str, str]] = field(default_factory=list)
    facts: dict = field(default_factory=dict)
    evidence: list[Evidence] = field(default_factory=list)
    pain_mode: str = "any"

    def commit_ids(self, model: Model) -> frozenset[int]:
        sets = [model.files[p].commit_ids for p in self.files]
        if not sets:
            return frozenset()
        return frozenset.intersection(*sets) if self.pain_mode == "both" else frozenset().union(*sets)

    @property
    def category(self) -> str:
        return CATEGORY[self.kind]

    @property
    def id(self) -> str:
        raw = f"{self.kind}|{self.key}|{'|'.join(self.files[:50])}|{self.edges}"
        return hashlib.sha1(raw.encode()).hexdigest()[:10]


def pair_key(a: str, b: str) -> str:
    return "modules:" + "|".join(sorted((a, b)))


def short(path: str) -> str:
    return posixpath.basename(path)


def percentiles(values: dict[str, float]) -> dict[str, float]:
    ordered = sorted(values.values())
    n = len(ordered)
    out = {}
    for k, v in values.items():
        lo, hi = bisect_left(ordered, v), bisect_right(ordered, v)
        out[k] = round((lo + (hi - lo) / 2) / n, 4) if n else 0.0
    return out


def _ref_evidence(model: Model, refs: list[Edge], note_fmt: str) -> list[Evidence]:
    ordered = sorted(refs, key=lambda e: (-model.files[e.src].commits, e.src, e.line, e.dst))
    out, seen = [], set()
    for e in ordered:
        if (e.src, e.line) in seen:
            continue
        seen.add((e.src, e.line))
        out.append(Evidence(e.src, e.line, e.line, note_fmt.format(dst=short(e.dst), src=short(e.src))))
        if len(out) >= MAX_EVIDENCE:
            break
    return out


def _ref_files(refs: list[Edge]) -> list[str]:
    return sorted({e.src for e in refs})


def hotspots(model: Model) -> list[Finding]:
    files = model.files
    pc = percentiles({p: f.commits for p, f in files.items()})
    pd = percentiles({p: f.decisions for p, f in files.items()})
    cands = [p for p, f in files.items() if f.commits >= 2 and f.decisions >= 1]
    cands.sort(key=lambda p: (-(pc[p] * pd[p]), -files[p].commits, p))
    out = []
    for p in cands[:HOTSPOT_CANDIDATES]:
        f = files[p]
        top_fns = sorted((fn for fn in f.functions if fn.ccn >= 5), key=lambda fn: (-fn.ccn, fn.start))[:3]
        out.append(
            Finding(
                kind="hotspot",
                key=f"file:{p}",
                title=f"{short(p)} changed in {f.commits} commits ({f.bugfixes} bug fixes) and has "
                f"{f.decisions} decision points",
                severity=pd[p],
                files=[p],
                modules=[f.module],
                facts={
                    "commits": f.commits,
                    "bugfix_commits": f.bugfixes,
                    "ai_commits": f.ai_commits,
                    "authors": f.authors,
                    "top_author_share": f.top_author_share,
                    "loc": f.loc,
                    "decision_points": f.decisions,
                    "max_ccn": f.max_ccn,
                    "commit_percentile": pc[p],
                    "complexity_percentile": pd[p],
                },
                evidence=[Evidence(p, fn.start, fn.end, f"{fn.name}: cyclomatic complexity {fn.ccn}") for fn in top_fns],
            )
        )
    return out


def cycles(model: Model) -> tuple[list[Finding], set[tuple[str, str]], set[tuple[str, str]], dict]:
    findings: list[Finding] = []
    cycle_edges: set[tuple[str, str]] = set()
    cut_edges: set[tuple[str, str]] = set()
    summary: dict[str, dict] = {}
    for side in sorted({m.side for m in model.modules.values()} - {"other"}):
        g = nx.DiGraph()
        g.add_nodes_from(model.side_modules(side))
        for (a, b), me in model.module_edges.items():
            if model.modules[a].side == side and model.modules[b].side == side:
                g.add_edge(a, b, weight=me.weight)
        sccs = [sorted(c) for c in nx.strongly_connected_components(g) if len(c) > 1]
        for scc in sccs:
            cycle_edges |= set(g.subgraph(scc).edges())
        mutual = sorted((a, b) for a, b in g.edges() if a < b and g.has_edge(b, a))
        summary[side] = {
            "modules": g.number_of_nodes(),
            "module_dependencies": g.number_of_edges(),
            "largest_cycle": max((len(c) for c in sccs), default=0),
            "largest_cycle_modules": max(sccs, key=len) if sccs else [],
            "mutual_pairs": len(mutual),
        }
        for a, b in mutual:
            wab, wba = g[a][b]["weight"], g[b][a]["weight"]
            s, t = (a, b) if wab <= wba else (b, a)
            light, heavy = min(wab, wba), max(wab, wba)
            cut_edges.add((s, t))
            refs = model.module_edges[(s, t)].refs
            findings.append(
                Finding(
                    kind="cycle",
                    key=pair_key(a, b),
                    title=f"{s} and {t} depend on each other; removing the {light} reference(s) {s} → {t} breaks the cycle",
                    severity=SEVERITY["cycle"],
                    files=_ref_files(refs),
                    modules=[a, b],
                    edges=[(s, t), (t, s)],
                    facts={
                        "refs_to_cut": light,
                        "refs_other_direction": heavy,
                        "cut": f"{s} → {t}",
                        "suggestion": f"move or invert the {light} reference(s) from {s} to {t}",
                    },
                    evidence=_ref_evidence(model, refs, "depends on {dst}"),
                )
            )
    return findings, cycle_edges, cut_edges, summary


def upward(model: Model) -> list[Finding]:
    out = []
    for (a, b), me in model.module_edges.items():
        ma, mb = model.modules[a], model.modules[b]
        if ma.side == mb.side and ma.foundation and not mb.foundation:
            out.append(
                Finding(
                    kind="upward",
                    key=pair_key(a, b),
                    title=f"Foundation module {a} depends on feature module {b} ({me.weight} refs)",
                    severity=SEVERITY["upward"],
                    files=_ref_files(me.refs),
                    modules=sorted({a, b}),
                    edges=[(a, b)],
                    facts={"refs": me.weight, "foundation": a},
                    evidence=_ref_evidence(model, me.refs, "foundation code depends on {dst}"),
                )
            )
    return out


def boundary(model: Model, cfg: RepoConfig) -> list[Finding]:
    rule = cfg.boundary
    if not rule.public_packages:
        return []
    out = []
    for (a, b), me in model.module_edges.items():
        ma, mb = model.modules[a], model.modules[b]
        if rule.applies_to_side and (ma.side != rule.applies_to_side or mb.side != rule.applies_to_side):
            continue
        if mb.name in rule.exempt_modules or (rule.require_package and not mb.has_api):
            continue
        bad = [e for e in me.refs if model.files[e.dst].sub not in rule.public_packages]
        if not bad:
            continue
        pkgs = Counter(model.files[e.dst].sub or "(module root)" for e in bad)
        pkg_text = ", ".join(f"{k} ×{v}" for k, v in sorted(pkgs.items(), key=lambda kv: (-kv[1], kv[0])))
        out.append(
            Finding(
                kind="boundary",
                key=pair_key(a, b),
                title=f"{a} reaches into {b} internals ({len(bad)} refs outside {'/'.join(rule.public_packages)})",
                severity=SEVERITY["boundary"],
                files=_ref_files(bad),
                modules=sorted({a, b}),
                edges=[(a, b)],
                facts={
                    "refs": len(bad),
                    "target_packages": dict(sorted(pkgs.items())),
                    "target_enforced": mb.enforced,
                    "by_package": pkg_text,
                },
                evidence=_ref_evidence(model, bad, "uses internal {dst}"),
            )
        )
    return out


def layers(model: Model, cfg: RepoConfig) -> list[Finding]:
    if not cfg.layers:
        return []
    rank = {name: i for i, name in enumerate(cfg.layers)}
    groups: dict[tuple[str, str], list[Edge]] = defaultdict(list)
    for e in model.file_edges:
        fs, fd = model.files[e.src], model.files[e.dst]
        if cfg.layers_side and (fs.side != cfg.layers_side or fd.side != cfg.layers_side):
            continue
        if fs.sub in rank and fd.sub in rank and rank[fs.sub] > rank[fd.sub]:
            groups[(fs.module, fd.module)].append(e)
    out = []
    for (a, b), refs in sorted(groups.items()):
        kinds = Counter(f"{model.files[e.src].sub}→{model.files[e.dst].sub}" for e in refs)
        where = a if a == b else f"{a} → {b}"
        out.append(
            Finding(
                kind="layer",
                key=pair_key(a, b),
                title=f"Layering inverted in {where}: {len(refs)} refs from lower to higher layers",
                severity=SEVERITY["layer"],
                files=_ref_files(refs),
                modules=sorted({a, b}),
                edges=[(a, b)] if a != b else [],
                facts={"refs": len(refs), "by_direction": dict(sorted(kinds.items()))},
                evidence=_ref_evidence(model, refs, "lower layer depends on {dst}"),
            )
        )
    return out


def hidden_coupling(model: Model, hist: History, cfg: RepoConfig) -> list[Finding]:
    neigh: dict[str, set[str]] = defaultdict(set)
    for e in model.file_edges:
        neigh[e.src].add(e.dst)
        neigh[e.dst].add(e.src)
    out = []
    for (a, b), n in sorted(hist.cochange.items()):
        if n < cfg.min_cochange or a not in model.files or b not in model.files:
            continue
        fa, fb = model.files[a], model.files[b]
        if fa.module == fb.module or "other" in (fa.side, fb.side):
            continue
        conf = n / max(1, min(fa.commits, fb.commits))
        if conf < cfg.min_cochange_confidence or b in neigh[a]:
            continue
        cross_stack = fa.side != fb.side
        ev = []
        for f in (fa, fb):
            t = next((t for t in f.types if t.top_level), None)
            ev.append(Evidence(f.path, t.start if t else 1, t.end if t else min(f.loc, 40) or 1, f"changed together {n}×"))
        how = "across server and client" if cross_stack else "without a direct dependency"
        out.append(
            Finding(
                kind="hidden_coupling",
                key=pair_key(fa.module, fb.module),
                title=f"{short(a)} and {short(b)} changed together in {n} commits {how}",
                severity=round(min(conf, 1.0), 3),
                files=[a, b],
                modules=sorted({fa.module, fb.module}),
                facts={
                    "cochanges": n,
                    "confidence": round(conf, 3),
                    "commits_a": fa.commits,
                    "commits_b": fb.commits,
                    "cross_stack": cross_stack,
                },
                evidence=ev,
                pain_mode="both",
            )
        )
    return out


def all_findings(model: Model, hist: History, cfg: RepoConfig) -> tuple[list[Finding], dict]:
    cyc, cycle_edges, cut_edges, summary = cycles(model)
    findings = hotspots(model) + cyc + upward(model) + boundary(model, cfg) + layers(model, cfg)
    findings += hidden_coupling(model, hist, cfg)
    flags = {"cycle_edges": cycle_edges, "cut_edges": cut_edges, "architecture": summary}
    return findings, flags


@dataclass
class Issue:
    id: str
    key: str
    category: str
    title: str
    pain: float
    commits: int
    findings: list[Finding]
    files: list[str]
    modules: list[str]
    edges: list[tuple[str, str]]
    rank: int = 0
    pain_breakdown: list[dict] = field(default_factory=list)


def finding_pain(f: Finding, model: Model) -> float:
    return len(f.commit_ids(model)) * f.severity


def _issue_title(key: str, findings: list[Finding]) -> str:
    if key.startswith("file:"):
        return findings[0].title
    mods = key.removeprefix("modules:").split("|")
    head = mods[0] if mods[0] == mods[1] else f"{mods[0]} ⇄ {mods[1]}"
    kinds = Counter(f.kind for f in findings)
    parts = []
    for kind in ("cycle", "upward", "boundary", "layer", "hidden_coupling"):
        n = kinds.get(kind)
        if n:
            parts.append(KIND_LABEL[kind] if n == 1 else f"{n}× {KIND_LABEL[kind]}")
    return f"{head}: {', '.join(parts)}"


def build_issues(findings: list[Finding], model: Model) -> list[Issue]:
    groups: dict[str, list[Finding]] = defaultdict(list)
    for f in findings:
        groups[f.key].append(f)
    issues = []
    for key, fs in sorted(groups.items()):
        fs.sort(key=lambda f: (-finding_pain(f, model), f.kind, f.id))
        weight: dict[int, float] = {}
        file_sev: dict[str, float] = {}
        for f in fs:
            for c in f.commit_ids(model):
                weight[c] = max(weight.get(c, 0.0), f.severity)
            for p in f.files:
                file_sev[p] = max(file_sev.get(p, 0.0), f.severity)
        breakdown = sorted(
            ({"file": p, "commits": model.files[p].commits, "severity": round(s, 3)} for p, s in file_sev.items()),
            key=lambda d: (-d["commits"] * d["severity"], d["file"]),
        )
        issues.append(
            Issue(
                id=hashlib.sha1(f"{fs[0].category}|{key}".encode()).hexdigest()[:10],
                key=key,
                category=fs[0].category,
                title=_issue_title(key, fs),
                pain=round(sum(weight.values()), 2),
                commits=len(weight),
                findings=fs,
                files=sorted(file_sev),
                modules=sorted({m for f in fs for m in f.modules}),
                edges=sorted({e for f in fs for e in f.edges}),
                pain_breakdown=breakdown[:15],
            )
        )
    issues.sort(key=lambda i: (-i.pain, i.id))
    top, rest, per_cat = [], [], Counter()
    for i in issues:
        if len(top) < TOP_N and per_cat[i.category] < MAX_PER_CATEGORY_IN_TOP:
            top.append(i)
            per_cat[i.category] += 1
        else:
            rest.append(i)
    while len(top) < TOP_N and rest:
        top.append(rest.pop(0))
    top.sort(key=lambda i: (-i.pain, i.id))
    for n, i in enumerate(top + rest, 1):
        i.rank = n
    return top + rest


@dataclass
class SnapshotAnalysis:
    cfg: RepoConfig
    repo: Path
    sha: str
    commit_time: int
    model: Model
    history: History
    findings: list[Finding]
    issues: list[Issue]
    flags: dict

    @property
    def commit_date(self) -> str:
        return datetime.fromtimestamp(self.commit_time, UTC).strftime("%Y-%m-%d")


def analyze_snapshot(cfg: RepoConfig, repo: Path, rev: str, log=print) -> SnapshotAnalysis:
    sha = gitio.resolve_sha(repo, rev)
    when = gitio.commit_time(repo, sha)
    log(f"[{cfg.name}] snapshot {sha[:12]} ({datetime.fromtimestamp(when, UTC):%Y-%m-%d})")

    all_paths = gitio.ls_files(repo, sha)
    scope = [p for p in all_paths if cfg.in_scope(p)]
    blobs = gitio.read_blobs(repo, sha, scope)
    hooks = cfg.language_hooks()
    parsed: dict[str, ParsedFile] = {}
    for p in scope:
        if p not in blobs:
            continue
        pf = parse_file(p, blobs[p])
        if pf is None:
            hook = next((h for h in hooks if h.handles(p)), None)
            pf = hook.parse(p, blobs[p]) if hook is not None else None
        if pf is not None:
            parsed[p] = pf
    log(f"[{cfg.name}]   parsed {len(parsed)} files, {sum(f.loc for f in parsed.values()):,} LOC")

    tsconfigs = {
        p: b.decode("utf-8", errors="replace")
        for p, b in gitio.read_blobs(repo, sha, [p for p in all_paths if p in cfg.tsconfigs]).items()
    }
    pkg_paths = [p for p in all_paths if p.endswith("package.json") and "node_modules/" not in p]
    pkgs = {p: b.decode("utf-8", errors="replace") for p, b in gitio.read_blobs(repo, sha, pkg_paths).items()}
    edges = resolve_java(parsed) + resolve_ts(parsed, TsResolver(set(parsed), tsconfigs, pkgs))
    for h in hooks:
        mine = {p: f for p, f in parsed.items() if f.lang == h.name}
        if not mine:
            continue
        aux_paths = [p for p in all_paths if posixpath.basename(p) in h.aux_names]
        aux = {p: b.decode("utf-8", errors="replace") for p, b in gitio.read_blobs(repo, sha, aux_paths).items()}
        edges += [e for e in h.resolve(mine, aux) if e.dst in parsed and e.dst != e.src]
    edges = sorted(set(edges))

    hist = load_window_history(repo, sha, when, cfg, set(parsed))
    log(
        f"[{cfg.name}]   {len(edges):,} file deps, {len(hist.commits)} commits "
        f"(skipped {hist.skipped_bulk} bulk, {hist.skipped_bot} bot)"
    )
    model = build_model(cfg, parsed, edges, hist)
    findings, flags = all_findings(model, hist, cfg)
    issues = build_issues(findings, model)
    return SnapshotAnalysis(cfg, repo, sha, when, model, hist, findings, issues, flags)
