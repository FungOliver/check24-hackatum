"""Group findings into issues and rank them by developer pain (deterministic).

pain(issue) = number of distinct commits in the window that touched the code you would change to fix the issue,
              each weighted by the highest severity among the issue's findings that cover that commit.
Code nobody touches scores low however messy it is; problems in code people keep changing score high.
"""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .findings import Finding
from .model import Model

TOP_N = 10
MAX_PER_CATEGORY_IN_TOP = 4

KIND_LABEL = {
    "cycle": "mutual dependency",
    "upward": "foundation depends on feature",
    "boundary": "module boundary violation",
    "layer": "layering violation",
    "hidden_coupling": "hidden coupling",
    "hotspot": "hotspot",
}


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


def _title(key: str, findings: list[Finding]) -> str:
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
                title=_title(key, fs),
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
    # Variety: at most MAX_PER_CATEGORY_IN_TOP issues of one category in the top N, shown in pain order.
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
