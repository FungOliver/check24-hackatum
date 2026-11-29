"""Stage 7: drift. How each problem, and the layering of the whole repository, changed over the analysed history.

Definitions are frozen at HEAD and applied to older commits: the folder modules (an older path gets the module it
would get at HEAD, see cluster.ModuleKeyer), the domains and the main direction of every module pair. Clustering
each commit again would relabel the domains and look like drift. Snapshots: the last commit on the main line (first
parent) of each of the last `drift_months` months, as far back as the clone goes, and HEAD. Each snapshot is parsed
(cached per file content) and resolved with the same plugins as HEAD; no LLM.

Files keep their identity across renames (git diff -M between consecutive snapshots). A file whose folder does not
exist at HEAD gets the module of the file it became, so renaming a folder is not drift. A file that moved from one
existing module to another counts in its old module before the move, so moving code is visible as a change.

Per issue, for its first direction (the one its summary counts), with the detector's filters:
- series: import statements at each snapshot; the HEAD value equals the issue's count;
- status: new / growing / shrinking / stable, HEAD against the snapshot RECENT_MONTHS earlier;
- since: the start of the latest unbroken run of snapshots with imports (or before the window);
- origin: git blame of the import lines at HEAD, by commit: the commits that wrote the import lines still there.
Repository, over the module pairs the back detector checks (modules of different domains):
- against: imports against the main direction of their pair (the larger direction at HEAD), as a share of all
  imports between those modules;
- mutual: pairs whose smaller direction has at least MIN_BACK_IMPORTS imports (what the back detector reports);
- resolved: pairs that were mutual in some snapshot and whose smaller direction has no import left at HEAD.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from .. import git
from . import couple, parse
from .cluster import ModuleKeyer, language_family
from .detect import MIN_BACK_IMPORTS, across_domains, home_domains

RECENT_MONTHS = 6
MIN_CHANGE, MIN_CHANGE_SHARE = 3, 0.1  # growing / shrinking: at least 3 imports and 10 % more or fewer
TOP_ORIGIN = 5
TOP_RESOLVED = 5
BLAME_PARALLEL = 8
PR = re.compile(r"\(#(\d+)\)\s*$")  # squash merges on GitHub end with "(#1234)"


def plan(repo, head_sha: str, head_date: int, months: int) -> list[tuple[str, int]]:
    """(sha, date) oldest first: the last main-line commit before the first day of each month, then HEAD."""
    rows = git.first_parent(repo, head_sha)
    d = dt.datetime.fromtimestamp(head_date, dt.UTC)
    out: list[tuple[str, int]] = []
    for k in range(months - 1, -1, -1):
        y, m = divmod(d.year * 12 + d.month - 1 - k, 12)
        cut = dt.datetime(y, m + 1, 1, tzinfo=dt.UTC).timestamp()
        s = next(((sha, t) for sha, t in rows if t < cut), None)
        if s and s[0] != head_sha and (not out or out[-1][0] != s[0]):
            out.append(s)
    return out + [(head_sha, head_date)]


def import_pairs(facts: dict, edges: list) -> tuple[set, set]:
    """(src, dst) file pairs with an import line: with the detector's filters (no infrastructure files) and with the
    report's (all files)."""
    skip = {p for p, f in facts.items() if "infrastructure" in f.tags}
    detect, report = set(), set()
    for e in edges:
        if e.kind == "ref":
            continue
        report.add((e.src, e.dst))
        if e.src not in skip and e.dst not in skip:
            detect.add((e.src, e.dst))
    return detect, report


def track(issue: dict) -> tuple[str, str, set | None, set | None, str | None]:
    """The issue's first direction as (from module, to module, importing files, imported files, lang family);
    None = any file / any language. The file sets are HEAD paths, as the detector restricted them."""
    d = issue["directions"][0]
    fs = set(issue["files"])
    lang = d.get("lang")
    if issue["kind"] == "misplaced":
        return (d["from"], d["to"], fs, None, lang) if d["from"] == issue["modules"][0] else (d["from"], d["to"], None, fs, lang)
    if issue["kind"] == "scattered":
        return d["from"], d["to"], fs, fs, lang
    return d["from"], d["to"], None, None, lang


def count(t: tuple, cross: list[tuple[str, str, str | None, str | None, str]]) -> int:
    """Imports of a track among (src module, dst module, src HEAD path, dst HEAD path, lang family) rows."""
    a, b, src, dst, lang = t
    return sum(1 for ma, mb, hs, hd, fam in cross
               if ma == a and mb == b and (lang is None or fam == lang)
               and (src is None or hs in src) and (dst is None or hd in dst))


def status(series: list[int], dates: list[int], head_date: int) -> dict:
    """Trend of one series: HEAD against the last snapshot at least RECENT_MONTHS old (else the oldest)."""
    if len(series) < 2:
        return {"status": None}
    cut = head_date - RECENT_MONTHS * 30.44 * 86400
    j = max((k for k, t in enumerate(dates[:-1]) if t <= cut), default=0)
    then, now = series[j], series[-1]
    need = max(MIN_CHANGE, math.ceil(MIN_CHANGE_SHARE * then))
    s = "new" if then == 0 and now > 0 else "growing" if now - then >= need else "shrinking" if then - now >= need else "stable"
    k = len(series)
    while k > 0 and series[k - 1] > 0:
        k -= 1
    since = None if k == len(series) else k  # start of the latest unbroken run with imports
    return {"status": s, "then": then, "then_date": dates[j], "now": now,
            "since": dates[since] if since is not None else None, "before_window": since == 0}


def origin(repo, sha: str, sites: list[dict]) -> tuple[list[dict], int]:
    """The commits that wrote the import lines (git blame at HEAD), most lines first; and how many lines were found."""
    by_file: dict[str, list[int]] = defaultdict(list)
    for s in sites:
        if s.get("line"):
            by_file[s["src"]].append(s["line"])
    files = sorted(by_file.items())
    with ThreadPoolExecutor(BLAME_PARALLEL) as ex:
        res = list(ex.map(lambda kv: git.blame(repo, sha, kv[0], kv[1]), files))
    cnt: Counter = Counter()
    info: dict[str, dict] = {}
    for (_, lines), b in zip(files, res):
        for n in lines:
            c = b.get(n)
            if c:
                key = "" if c["boundary"] else c["sha"]  # lines older than a shallow clone: one entry, no commit
                cnt[key] += 1
                info[key] = c
    order = sorted(cnt, key=lambda s: (-cnt[s], -info[s]["date"], s))[:TOP_ORIGIN]
    out = []
    for s in order:
        c = info[s]
        m = PR.search(c["subject"])
        out.append({"sha": s or None, "date": c["date"], "subject": c["subject"] if s else "",
                    "pr": int(m.group(1)) if m and s else None, "imports": cnt[s], "before_history": not s})
    return out, sum(cnt.values())


def repo_metrics(by: Counter, head_by: Counter, home: dict[str, int]) -> dict:
    cross = against = mutual = 0
    for a, b in sorted({tuple(sorted(k)) for k in by}):
        if not across_domains(a, b, home):
            continue
        ab, ba = by.get((a, b), 0), by.get((b, a), 0)
        hab, hba = head_by.get((a, b), 0), head_by.get((b, a), 0)
        main_ab = hab >= hba if (hab or hba) else ab >= ba
        cross += ab + ba
        against += ba if main_ab else ab
        mutual += min(ab, ba) >= MIN_BACK_IMPORTS
    return {"cross": cross, "against": against, "share": round(against / cross, 4) if cross else 0.0, "mutual": mutual}


def resolved(snaps: list[dict], bys: list[Counter], home: dict[str, int]) -> tuple[list[dict], int]:
    """Module pairs that imported each other in some snapshot and whose smaller direction is gone at HEAD."""
    head = bys[-1]
    out = []
    for a, b in sorted({tuple(sorted(k)) for by in bys for k in by}):
        if not across_domains(a, b, home) or min(head.get((a, b), 0), head.get((b, a), 0)) > 0:
            continue
        mins = [min(by.get((a, b), 0), by.get((b, a), 0)) for by in bys]
        peak = max(range(len(mins)), key=lambda k: (mins[k], k))
        if mins[peak] < MIN_BACK_IMPORTS:
            continue
        pk = bys[peak]
        # the direction that is gone: the one without imports at HEAD (both gone: the smaller one at the peak)
        if head.get((a, b), 0) == 0 and (head.get((b, a), 0) > 0 or pk.get((a, b), 0) <= pk.get((b, a), 0)):
            x, y = a, b
        else:
            x, y = b, a
        series = [by.get((x, y), 0) for by in bys]
        last = max(k for k, v in enumerate(series) if v > 0)
        out.append({"from": x, "to": y, "peak": series[peak], "peak_date": snaps[peak]["date"],
                    "main_at_peak": pk.get((y, x), 0), "main_now": head.get((y, x), 0),
                    "last_sha": snaps[last]["sha"], "last_date": snaps[last]["date"],
                    "gone_sha": snaps[last + 1]["sha"], "gone_date": snaps[last + 1]["date"], "series": series})
    out.sort(key=lambda r: (-r["peak"], r["from"], r["to"]))
    return out[:TOP_RESOLVED], len(out)


def run(ctx) -> None:
    ctx.drift = {}
    if not ctx.drift_months:
        return
    cl = ctx.clustering
    keyer = ModuleKeyer(cl.module_of, getattr(cl, "declared_roots", None))
    plan_ = plan(ctx.repo, ctx.sha, ctx.date, ctx.drift_months)
    tracks = [track(i) for i in ctx.issues]
    main_tracks = [(i["directions"][1]["from"], i["directions"][1]["to"], None, None, i["directions"][1].get("lang"))
                   if i["kind"] == "back" and len(i["directions"]) > 1 else None for i in ctx.issues]
    n = len(plan_)
    snaps: list[dict] = [{}] * n
    bys: list[Counter] = [Counter()] * n  # detector filters: module pair -> imports
    graph_bys: list[Counter] = [Counter()] * n  # report filters (the module graph's counts)
    values = [[0] * n for _ in ctx.issues]
    main_values = [[0] * n for _ in ctx.issues]

    ident: dict[str, str | None] = {p: p for p in ctx.facts}  # snapshot path -> HEAD path
    prev_sha = None
    for k in range(n - 1, -1, -1):  # newest first: identities are carried back through the renames
        sha, date = plan_[k]
        if k == n - 1:
            facts, edges = ctx.facts, ctx.edges
            mod = dict(cl.module_of)
            parsed = 0
        else:
            ren = git.renames(ctx.repo, sha, prev_sha)
            facts, aux, _ = parse.load(ctx.repo, git.tree(ctx.repo, sha), ctx.plugins, lambda *_: None)
            edges = couple.resolve_edges(facts, aux, ctx.plugins)
            ident = {p: ident.get(ren.get(p, p)) for p in facts}
            mod = {}
            for p in facts:
                m = keyer.key(p)
                if m is None and ident[p] is not None:
                    m = cl.module_of.get(ident[p])
                mod[p] = m
        prev_sha = sha
        detect_pairs, report_pairs = import_pairs(facts, edges)
        cross = [(mod[s], mod[d], ident.get(s), ident.get(d), language_family(s)) for s, d in detect_pairs
                 if mod[s] and mod[d] and mod[s] != mod[d]]
        by = Counter((a, b) for a, b, _, _, _ in cross)
        gby = Counter((mod[s], mod[d]) for s, d in report_pairs if mod[s] and mod[d] and mod[s] != mod[d])
        bys[k], graph_bys[k] = by, gby
        for j, t in enumerate(tracks):
            values[j][k] = count(t, cross)
            if main_tracks[j]:
                main_values[j][k] = count(main_tracks[j], cross)
        placed = sum(1 for p in facts if mod[p])
        snaps[k] = {"sha": sha, "date": date, "files": len(facts), "loc": sum(f.loc for f in facts.values()),
                    "placed": round(placed / len(facts), 4) if facts else 1.0, "imports": sum(by.values())}
        ctx.log(f"[drift] {dt.datetime.fromtimestamp(date, dt.UTC):%Y-%m-%d} {sha[:8]}: {len(facts)} files "
                f"({snaps[k]['placed']:.0%} placed in a HEAD module), {snaps[k]['imports']} imports between modules")
        del facts, edges

    home = home_domains(cl.module_of, cl.cluster_of)
    for k in range(n):
        snaps[k].update(repo_metrics(bys[k], bys[-1], home))
    dates = [s["date"] for s in snaps]
    for j, i in enumerate(ctx.issues):
        if values[j][-1] != i["directions"][0]["imports"]:
            ctx.log(f"[drift] {i['id']}: HEAD count {values[j][-1]} != issue count {i['directions'][0]['imports']}")
        commits, blamed = origin(ctx.repo, ctx.sha, i["directions"][0]["sites"])
        i["drift"] = {"series": values[j], "main_series": main_values[j] if main_tracks[j] else None,
                      **status(values[j], dates, ctx.date), "origin": commits, "blamed": blamed}
    first = git.first_parent(ctx.repo, ctx.sha)
    gone, gone_total = resolved(snaps, bys, home)
    ctx.drift = {
        "months": ctx.drift_months, "recent_months": RECENT_MONTHS,
        "history_start": first[-1][1] if first else ctx.date, "shallow": git.is_shallow(ctx.repo),
        "snapshots": snaps, "resolved": gone, "resolved_total": gone_total, "graph_by": graph_bys,
    }
    st = Counter(i["drift"]["status"] for i in ctx.issues)
    ctx.log(f"[drift] {n} snapshots; issues {dict(st)}; against the main direction "
            f"{snaps[0]['share']:.1%} -> {snaps[-1]['share']:.1%}; {gone_total} resolved pairs")
