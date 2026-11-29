"""Stage: a code tour for each top issue, for the page's step-through popup. It gives the files with problem lines,
the lines to highlight in each, and a short model comment on them. It shows only what is part of the problem.

The candidates come from the counted facts. The candidate files, in order: the files that the reviewer quoted, the file
that the plan starts with, then every file that imports along a direction of the issue (the most imported class first).
The candidate lines: each such import line, up to USES lines where the imported class is used, and the reviewer's
quoted lines. The facts do not tell which of them are the problem: a scattered issue has flows in the expected
direction too, and a back direction often mixes the problem with imports that are inherent to the design.

So the cheap model decides (one call for each file, in parallel, cached). It sees the final judgement of the issue and
gives a verdict for each imported class and each reviewer quote of the file: part of the problem or not. Only the
relevant ones stay, with a comment on the line that shows the coupling best; the other lines are not marked and get no
comment, and a file without relevant lines leaves the tour. The plan's first file always stays, with the plan's first
step on its declaration. If there is no answer, the detailed analysis decides: a class that it assesses as easy to
move or as needing refactoring stays, with that assessment as the comment; the reviewer's quotes stay.

Each mark keeps the text of its line, so the page can show the marked lines when it cannot load the whole file from
GitHub. Line numbers count newlines only, the same as GitHub and the import lines of the language plugins.

`domains tour <name>` adds the tours to an existing report, without a new run of the other stages.
"""

from __future__ import annotations

import json
import posixpath
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from pydantic import BaseModel, Field

from .. import git
from ..core import OUT_DIR, ROOT
from ..llm import Llm
from .detect import name_of
from .judge import COMMON, KIND_RULE, PARALLEL, _ask, usage_lines

MAX_TOUR_FILES = 40
USES = 2  # usage lines marked for each import
MAX_NOTES = 6  # comments for each file
CONTEXT = 6  # lines the model sees around each mark
MAX_PROMPT_LINES = 120
LINE_CHARS = 200
NOTE_CHARS = 400
GENERIC = {"index", "__init__", "mod", "main"}  # file names that are not the name of what the file exports
KIND_ORDER = {"import": 0, "use": 1, "evidence": 2, "start": 3}
DECL = r"\b(?:class|interface|trait|enum|record|object|function|type|const|def)\s+{}\b"

Reader = Callable[[str], "list[str] | None"]


class Verdict(BaseModel):
    id: str = Field(description="the id of an item in ITEMS")
    relevant: bool = Field(description="true only if the item is part of the problem in ANALYSIS")
    line: int = Field(description="a line of the item; for a class, the line that shows the coupling best")
    comment: str = Field(description="for a relevant class: max 30 words, what the line couples against the layering and the "
                                     "change to make; empty for all other items")


class FileVerdicts(BaseModel):
    items: list[Verdict] = Field(description="one verdict for each item in ITEMS, in the same order")


SYSTEM = COMMON + """

You prepare the code tour of one file for a developer who will fix the issue. The tour shows only the problem.
ANALYSIS is the final judgement of the issue: follow it. CODE shows lines of the file at the analysed commit. ITEMS in
FACTS are the candidates for the tour:
- a class item: a class that this file imports from another module, with its import line and the lines that use it;
- a quote item: a line that the reviewer quoted, with the reviewer's comment.
Give one verdict for each item:
- relevant = true only if the item is part of the problem in ANALYSIS: for a class, a use that the fix must change;
  for a quote, a line that shows the problem or a fact that the fix needs.
- relevant = false if ANALYSIS says, or the code shows, that the import is expected, intended or inherent to the
  design, or if a quote only shows that an import can stay.
- For a relevant class, write a comment of max 30 words on the line that shows the coupling best (usually a 'use'
  line): what the line couples against the layering, then the change to make. Leave the comment empty for all other
  items. Never write a comment that says that a line can stay.
- Use only line numbers from ITEMS. You may name classes that appear in CODE."""


# ---------------------------------------------------------------------------------------------- files and marks

def split(data: bytes | None) -> list[str] | None:
    """A file's lines as GitHub numbers them, or None for a missing or binary file."""
    if data is None or b"\0" in data[:4096]:
        return None
    lines = [s.removesuffix("\r") for s in data.decode("utf-8", "replace").split("\n")]
    if len(lines) > 1 and lines[-1] == "":
        lines.pop()
    return lines


def reader(repo, tree: dict[str, str], paths) -> Reader:
    """The lines of the given files at the analysed commit (one git call), as a lookup."""
    ids = {p: tree[p] for p in paths if p in tree}
    blobs = git.blobs(repo, sorted(set(ids.values())))
    return {p: split(blobs.get(b)) for p, b in ids.items()}.get


def problem_directions(issue: dict) -> list[dict]:
    """The directions that are the problem: all but the expected ('main') one."""
    return [d for d in issue["directions"] if d.get("role") != "main"]


def _evidence(issue: dict) -> list[dict]:
    return [{**e, "file": posixpath.normpath(e["file"])} for e in (issue.get("review") or {}).get("evidence") or []]


def tour_paths(issue: dict) -> list[str]:
    """The candidate files of the tour, in order: the reviewer's quotes, the plan's first file, the importing files."""
    start = (issue.get("detail") or {}).get("start_with") or ""
    return list(dict.fromkeys([e["file"] for e in _evidence(issue)] + ([start] if start else [])
                              + [s["src"] for d in problem_directions(issue) for s in d["sites"]]))


def _imports(issue: dict, path: str) -> dict[str, tuple[str, str]]:
    """Imported class -> (from module, to module), for the problem imports of one file."""
    out: dict[str, tuple[str, str]] = {}
    for d in problem_directions(issue):
        for s in d["sites"]:
            if s["src"] == path:
                out.setdefault(name_of(s["dst"]), (d["from"], d["to"]))
    return out


def build(issue: dict, read: Reader, module_of: Callable[[str], str]) -> list[dict]:
    """The tour of one issue: its files with the marked lines, and the notes that need no model (the reviewer's comments
    on the quoted lines, the plan's first step on the declaration in the plan's first file)."""
    detail = issue.get("detail") or {}
    evidence = _evidence(issue)
    start = detail.get("start_with") or ""
    sites = [s for d in problem_directions(issue) for s in d["sites"]]
    out = []
    for path in tour_paths(issue):
        lines = read(path)
        if not lines:
            continue
        marks: dict[tuple, dict] = {}
        notes: list[dict] = []

        def mark(line: int, kind: str, target: str = "") -> bool:
            if not 0 < line <= len(lines):
                return False
            marks.setdefault((line, kind, target), {"line": line, "kind": kind, "text": lines[line - 1].rstrip()[:LINE_CHARS],
                                                     **({"target": target} if target else {})})
            return True

        for s in sites:
            if s["src"] == path:
                name = name_of(s["dst"])
                mark(s["line"], "import", name)
                if name not in GENERIC:
                    for k in usage_lines(lines, name, s["line"], USES):
                        mark(k, "use", name)
        for e in evidence:
            if e["file"] == path and mark(e["line"], "evidence"):
                notes.append({"line": e["line"], "text": e["shows"], "by": "review"})
        if path == start:
            decl = re.compile(DECL.format(re.escape(name_of(path))))
            line = next((k for k, t in enumerate(lines, start=1) if decl.search(t)), 1)
            if mark(line, "start") and detail.get("steps"):
                notes.append({"line": line, "text": detail["steps"][0], "by": "plan"})
        out.append({"path": path, "module": module_of(path),
                    **({"start": True} if path == start else {}),
                    **({"checked": True} if any(e["file"] == path for e in evidence) else {}),
                    "marks": sorted(marks.values(), key=lambda m: (m["line"], KIND_ORDER[m["kind"]])),
                    "notes": sorted(notes, key=lambda n: n["line"])})
        if len(out) == MAX_TOUR_FILES:
            break
    return out


# ---------------------------------------------------------------------------------------------- comments

def _excerpt(lines: list[str], marks: list[int]) -> str:
    """The lines around the marks as 'N: text', with '...' for the lines left out."""
    keep = sorted({k for m in marks for k in range(max(1, m - CONTEXT), min(len(lines), m + CONTEXT) + 1)})[:MAX_PROMPT_LINES]
    out, prev = [], 0
    for k in keep:
        if k > prev + 1:
            out.append("...")
        out.append(f"{k}: {lines[k - 1][:LINE_CHARS]}")
        prev = k
    if prev < len(lines):
        out.append("...")
    return "\n".join(out)


def _candidates(f: dict) -> tuple[dict[str, list[dict]], list[dict]]:
    """What the model decides on in one file: each imported class with its import/use marks, and each reviewer quote."""
    classes: dict[str, list[dict]] = {}
    for m in f["marks"]:
        if m["kind"] in ("import", "use"):
            classes.setdefault(m["target"], []).append(m)
    return classes, [n for n in f["notes"] if n["by"] == "review"]


def prompt(issue: dict, f: dict, lines: list[str]) -> str:
    d = issue.get("detail") or {}
    imports = _imports(issue, f["path"])
    classes, quotes = _candidates(f)
    items = [{"id": f"c{k}", "class": t, "class_module": imports[t][1], "lines": [{"line": m["line"], "kind": m["kind"]} for m in ms]}
             for k, (t, ms) in enumerate(classes.items(), start=1)]
    items += [{"id": f"q{k}", "quoted_line": n["line"], "reviewer_comment": n["text"]} for k, n in enumerate(quotes, start=1)]
    facts = {
        "kind": issue["kind"], "rule": KIND_RULE[issue["kind"]], "modules": issue["modules"],
        "directions": [{"from": x["from"], "to": x["to"], "role": x.get("role", ""), "import_statements": x["imports"]}
                       for x in issue["directions"]],
        "file": f["path"], "module": f["module"], "items": items,
    }
    analysis = {
        "verdict": issue.get("verdict"), "title": issue.get("title"), "explanation": issue.get("explanation"),
        "suggested_fix": issue.get("suggested_fix"), "reviewer": (issue.get("review") or {}).get("reason"),
        "summary": d.get("summary"), "expected_direction": d.get("expected_direction"), "caveats": d.get("caveats"),
        "classes": [{"class": t["target"], "assessment": t["assessment"], "reason": t["reason"], "change": t["change"]}
                    for t in d.get("targets", []) if t["target"] in classes],
    }
    return ("FACTS:\n" + json.dumps(facts, indent=1) + "\n\nANALYSIS:\n" + json.dumps(analysis, indent=1)
            + f"\n\nCODE ({f['path']}):\n" + _excerpt(lines, [m["line"] for m in f["marks"]]))


def _only_start(f: dict) -> None:
    """Remove all candidate lines of a file: only the plan's start (if any) stays."""
    f["marks"] = [m for m in f["marks"] if m["kind"] == "start"]
    f["notes"] = [n for n in f["notes"] if n["by"] == "plan"]
    f.pop("checked", None)


def annotate_file(issue: dict, f: dict, lines: list[str] | None, ask) -> bool:
    """Keep only what is part of the problem in a tour file, with a comment on each relevant class. The model decides
    (`ask(system, user, schema)` gives a FileVerdicts or None); without an answer, the detailed analysis decides. The
    other candidate lines lose their marks and comments. True if the model answered."""
    classes, quotes = _candidates(f)
    if not (classes or quotes):
        return False
    if not lines:
        _only_start(f)
        return False
    assess = {t["target"]: t for t in (issue.get("detail") or {}).get("targets", [])}

    def note(line: int, text: str, by: str, target: str) -> dict:
        return {"line": line, "text": text, "by": by, "target": target,
                **({"assessment": assess[target]["assessment"]} if target in assess else {})}

    def plan_note(target: str, line: int) -> dict | None:
        a = assess.get(target)
        return note(line, f"{a['reason']} {a['change']}", "plan", target) if a else None

    def best(ms: list[dict]) -> int:  # where a class shows best: its first use, else its import
        return next((m["line"] for m in ms if m["kind"] == "use"), ms[0]["line"])

    answer = ask(SYSTEM, prompt(issue, f, lines), FileVerdicts)
    keep: dict[str, dict | None] = {}  # relevant class -> its comment
    if answer is not None:
        verdicts: dict[str, Verdict] = {}
        for v in answer.items:
            verdicts.setdefault(v.id, v)  # if the model repeats an item, its first verdict counts
        for k, (t, ms) in enumerate(classes.items(), start=1):
            v = verdicts.get(f"c{k}")
            if v is not None and v.relevant:
                line = v.line if v.line in {m["line"] for m in ms} else best(ms)
                text = " ".join(v.comment.split())[:NOTE_CHARS]
                keep[t] = note(line, text, "model", t) if text else plan_note(t, line)
        quotes = [n for k, n in enumerate(quotes, start=1) if (v := verdicts.get(f"q{k}")) is not None and v.relevant]
    else:
        for t, ms in classes.items():
            if assess.get(t, {}).get("assessment") in ("easy_to_move", "needs_refactoring"):
                keep[t] = plan_note(t, best(ms))

    quoted = {n["line"] for n in quotes}
    f["marks"] = [m for m in f["marks"] if m["kind"] == "start" or (m["kind"] == "evidence" and m["line"] in quoted)
                  or (m["kind"] in ("import", "use") and m["target"] in keep)]
    comments = [n for n in keep.values() if n is not None][:MAX_NOTES]
    f["notes"] = sorted([n for n in f["notes"] if n["by"] == "plan"] + quotes + comments, key=lambda n: n["line"])
    if quoted:
        f["checked"] = True
    else:
        f.pop("checked", None)
    return answer is not None


# ---------------------------------------------------------------------------------------------- run

def tours(issues: list[dict], read: Reader, module_of: Callable[[str], str], llm: Llm, log) -> int:
    """Set issue['tour'] for each issue: build the candidates, let the model keep what is part of the problem, and drop
    the files with nothing left. Gives the number of files the model decided on. The tour is an extra: an error leaves
    an issue without a tour (or a file out of it), never stops the run."""
    jobs = []
    for i in issues:
        try:
            i["tour"] = build(i, read, module_of)
        except Exception as e:
            log(f"[annotate] {i.get('id')}: no tour: {type(e).__name__}: {e}")
            i["tour"] = []
        jobs += [(i, f) for f in i["tour"]]

    def one(job) -> bool:
        i, f = job
        try:
            return annotate_file(i, f, read(f["path"]), lambda s, u, schema: _ask(llm, s, u, schema, log, f"{i['id']} {f['path']}"))
        except Exception as e:  # undecided: show nothing of the file rather than lines that may not be the problem
            log(f"[annotate] {i['id']} {f['path']}: not decided: {type(e).__name__}: {e}")
            _only_start(f)
            return False

    with ThreadPoolExecutor(PARALLEL) as ex:
        n = sum(ex.map(one, jobs))
    for i in issues:
        i["tour"] = [f for f in i["tour"] if f["marks"]]
    return n


def run(ctx) -> None:
    llm = Llm(model=ctx.detail_model or ctx.model, budget_usd=ctx.budget, offline=ctx.offline)
    try:
        read = reader(ctx.repo, ctx.tree, {p for i in ctx.issues for p in tour_paths(i)})
    except Exception as e:  # the tour is an extra: the report must still be written
        ctx.log(f"[annotate] no tours: {type(e).__name__}: {e}")
        return
    n = tours(ctx.issues, read, lambda p: ctx.clustering.module_of.get(p, ""), llm, ctx.log)
    ctx.llm_stats["annotate"] = llm.stats()
    ctx.log(f"[annotate] {sum(len(i['tour']) for i in ctx.issues)} files in {len(ctx.issues)} tours, "
            f"{n} decided by the model, LLM {llm.stats()}")


def _fingerprint(issue: dict) -> str:
    return json.dumps([issue.get("directions"), issue.get("review"), issue.get("detail")], sort_keys=True)


def backfill(name: str, model: str = "claude-haiku-5-5", budget: float = 1.0, offline: bool = False, log=print) -> None:
    """Add the tours to web/public/domains-data/<name>.json without a new run of the other stages. The files come from
    work/<name> at the report's commit. Only the issues' `tour` (and stats.llm.annotate) change."""
    path = OUT_DIR / f"{name}.json"
    doc = json.loads(path.read_text())
    repo = ROOT / "work" / name
    issues = doc["issues"]
    mods: dict[str, str] = {}
    for i in issues:
        mods.update({f["path"]: f["module"] for f in i["files"]})
        for d in i["directions"]:
            for s in d["sites"]:
                mods.setdefault(s["src"], d["from"])
                mods.setdefault(s["dst"], d["to"])
    llm = Llm(model=model, budget_usd=budget, offline=offline)
    read = reader(repo, git.tree(repo, doc["sha"]), {p for i in issues for p in tour_paths(i)})
    n = tours(issues, read, lambda p: mods.get(p, ""), llm, log)

    fresh = json.loads(path.read_text())  # another run may have written the report meanwhile: change only the tours
    if fresh.get("sha") != doc["sha"]:
        raise RuntimeError(f"{path.name} now describes another commit; run `domains tour {name}` again")
    made = {i["id"]: i for i in issues}
    skipped = []
    for i in fresh["issues"]:
        m = made.get(i["id"])
        if m and _fingerprint(m) == _fingerprint(i):
            i["tour"] = m["tour"]
        else:
            skipped.append(i["id"])
    fresh.setdefault("stats", {}).setdefault("llm", {})["annotate"] = llm.stats()
    path.write_text(json.dumps(fresh, indent=1, ensure_ascii=False) + "\n")
    log(f"[tour] {name}: {sum(len(i['tour']) for i in issues)} files in {len(issues)} tours, {n} decided by the model, "
        f"LLM {llm.stats()}" + (f"; changed meanwhile, run again for: {', '.join(skipped)}" if skipped else ""))
