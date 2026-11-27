"""Prompts for the LLM judge: the facts the tool computed plus targeted, line-numbered code excerpts."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass

from ..model import Model
from ..rank import Issue

MAX_EXCERPT_LINES = 360

SYSTEM_ISSUE = """You review one code-quality issue that a deterministic analysis tool has already found and ranked.
The facts (dependency counts, commit counts, complexity numbers) were computed by the tool and are correct: do not
recompute or dispute them. Your job is the part the tool cannot do: read the code excerpts and explain what the design
problem is, which responsibilities are mixed, why it happened, and which concrete change would fix it.

Rules:
- Base every statement on the facts and the code excerpts. Do not speculate about code you were not shown.
- assessment: 2-3 sentences for an engineer deciding whether to fix this now. Name the concrete classes or modules
  and use the key numbers from the facts.
- responsibilities: the 1-4 responsibilities (from the allowed list) that the code in focus mixes. For dependency
  issues, what the offending references are used for.
- root_cause: one sentence.
- suggestion: the smallest concrete refactoring step that removes the problem (what to move, extract or invert, and
  to where), 1-2 sentences.
- claims: 1-4 claims supporting the assessment. Each cites a file and line range shown in the excerpts (use the line
  numbers printed before each line) and includes a short verbatim quote copied exactly from those lines (a few words,
  at most one line). Claims whose quote is not found in the cited lines are discarded.
- Be specific and brief. No praise, no filler."""

SYSTEM_MODULES = """You write one-line descriptions of the modules of a software system for an engineer who is new to
the codebase. You get each module's name, size, sub-packages and its largest types. For every module, write what it is
responsible for in at most 16 words, in plain language, without repeating the module name and without marketing words.
If the evidence is thin, describe what the names show rather than guessing."""


@dataclass
class Excerpt:
    file: str
    start: int
    end: int


def _merge(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for s, e in sorted(ranges):
        if out and s <= out[-1][1] + 2:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def _header(model: Model, path: str) -> tuple[int, int] | None:
    t = next((t for t in model.files[path].types if t.top_level), None)
    return (t.start, t.start + 2) if t else None


def _outline(model: Model, path: str, n: int) -> str:
    fns = sorted(model.files[path].functions, key=lambda f: (-f.ccn, f.start))[:n]
    return "\n".join(f"  L{f.start}-{f.end} {f.name} (complexity {f.ccn})" for f in sorted(fns, key=lambda f: f.start))


def issue_excerpts(model: Model, issue: Issue) -> tuple[list[Excerpt], str]:
    """Choose code to show the LLM. Returns excerpts and an outline text block."""
    wanted: dict[str, list[tuple[int, int]]] = defaultdict(list)
    outline = []
    if issue.category == "hotspot":
        path = issue.findings[0].files[0]
        f = model.files[path]
        if (h := _header(model, path)) is not None:
            wanted[path].append(h)
        for fn in sorted(f.functions, key=lambda x: (-x.ccn, x.start))[:2]:
            if fn.ccn >= 5:
                wanted[path].append((fn.start, min(fn.end, fn.start + 140)))
        outline.append(f"Outline of {path} (most complex functions):\n{_outline(model, path, 20)}")
    elif issue.category == "tangle":
        files_seen: list[str] = []
        for finding in issue.findings[:4]:
            for ev in finding.evidence[:6]:
                if ev.file not in files_seen:
                    if len(files_seen) >= 6:
                        continue
                    files_seen.append(ev.file)
                wanted[ev.file].append((max(1, ev.start - 2), ev.end + 2))
        for p in files_seen:
            if (h := _header(model, p)) is not None:
                wanted[p].append(h)
    else:  # hidden coupling
        for finding in issue.findings[:3]:
            for p in finding.files:
                if (h := _header(model, p)) is not None:
                    wanted[p].append((h[0], h[0] + 14))
                if p not in "".join(outline):
                    outline.append(f"Outline of {p}:\n{_outline(model, p, 8)}")
    excerpts, total = [], 0
    for path in wanted:
        for s, e in _merge(wanted[path]):
            e = min(e, s + max(0, MAX_EXCERPT_LINES - total) - 1)
            if e < s:
                break
            excerpts.append(Excerpt(path, s, e))
            total += e - s + 1
    return excerpts, "\n\n".join(outline)


def render_excerpts(excerpts: list[Excerpt], sources: dict[str, list[str]]) -> tuple[list[Excerpt], str]:
    blocks, kept = [], []
    for ex in excerpts:
        lines = sources.get(ex.file, [])
        end = min(ex.end, len(lines))
        if ex.start > end:
            continue
        kept.append(Excerpt(ex.file, ex.start, end))
        body = "\n".join(f"{n:>5}| {lines[n - 1]}" for n in range(ex.start, end + 1))
        blocks.append(f"=== {ex.file} (lines {ex.start}-{end}) ===\n{body}")
    return kept, "\n\n".join(blocks)


def issue_prompt(repo: str, sha: str, issue: Issue, excerpts_text: str, outline: str) -> str:
    facts = {
        "rank": issue.rank,
        "category": issue.category,
        "title": issue.title,
        "pain": issue.pain,
        "commits_in_window": issue.commits,
        "findings": [
            {
                "kind": f.kind,
                "title": f.title,
                "facts": f.facts,
                "evidence": [f"{e.file}:{e.start} {e.note}" for e in f.evidence[:6]],
            }
            for f in issue.findings[:6]
        ],
    }
    parts = [
        f"Repository: {repo} (commit {sha[:12]})",
        "Facts computed by the analysis tool:",
        json.dumps(facts, indent=1, ensure_ascii=False),
    ]
    if outline:
        parts += ["", outline]
    parts += ["", "Code excerpts (line numbers are the real line numbers in the file):", excerpts_text]
    return "\n".join(parts)


def modules_prompt(repo: str, side: str, model: Model) -> tuple[str, list[str]]:
    ids = model.side_modules(side)
    rows = []
    for mid in ids:
        mod = model.modules[mid]
        subs = Counter(model.files[p].sub or "(root)" for p in mod.files)
        biggest = sorted(mod.files, key=lambda p: (-model.files[p].loc, p))[:12]
        types = [t.name for p in biggest for t in model.files[p].types if t.top_level][:12]
        rows.append(
            {
                "id": mid,
                "files": len(mod.files),
                "loc": mod.loc,
                "sub_packages": [k for k, _ in sorted(subs.items(), key=lambda kv: (-kv[1], kv[0]))[:8]],
                "largest_types": types,
            }
        )
    user = (
        f"Repository: {repo}, {side} side. Describe every module listed below; return one entry per id, "
        f"using the ids exactly as given.\n\n{json.dumps(rows, indent=1)}"
    )
    return user, ids
