"""Stage 6: LLM judgement on verified facts only.

1. Overview, for every candidate (ctx.overview_model, Sonnet): verdict, short title, a 1-2 sentence explanation and
   a one-line fix. The LLM sees only the counted import facts per direction (which files import which, how often),
   never guessed context. It decides nothing on its own: its verdict is the claim the reviewer tests.
2. Review, for every candidate, highest impact first: an agent with read-only tools over the
   analysed commit (read_file, grep, list_dir) tests the first-pass claim against the code and decides confirm /
   revise / discard, quoting the lines that decide it; quotes are checked against the real lines. It also writes the
   detailed analysis below. With review off (or if a review fails) the plain detail pass runs instead.
   Detail, for the top issues: the same facts plus the actual import lines and the lines where each imported class
   is used. It answers per imported class (easy to move / needs refactoring / inherent to the design) and gives a
   concrete plan: where to start, the steps, what "done" looks like and why it is worth it.

Every answer is checked against the facts: classes or files the LLM names that are not in them are dropped, so the
page never shows a name that is not in the code.
"""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from pydantic import BaseModel, Field

from .. import git
from ..llm import Budget, Llm
from .review_tools import SPECS as TOOL_SPECS, Tools

PARALLEL = 8
TOP = 5
MAX_SNIPPET_SITES = 40
REVIEW_TURNS = 8

KIND_RULE = {
    "misplaced": "These files sit in the first module, but their imports go almost only to or from the second module.",
    "scattered": "These files form one tightly coupled group (by imports and by changing together) but live in several modules.",
    "back": "The two modules import each other. 'main' is the larger direction, 'back' the smaller one that goes against it.",
}

COMMON = """You review the domain structure of a software repository. A deterministic analysis counted import
statements between modules (folders); every number and every class name you may use is in the FACTS below.

Rules:
- Use only numbers and class/file names that appear in FACTS. Never invent a class, a count or a relationship.
- Respect direction. Imports in the larger ('main') direction are usually how the code is meant to be layered
  (e.g. modules defining their entities with a framework layer). Do not present the expected direction as a problem;
  the issue is the direction that goes against it.
- Name things precisely: a framework/platform concept (language, user, sales channel, currency) is not business logic.
- If some imports are inherent to the design (e.g. a built-in feature that must know a concept), say so.
- Say 'intended' when the coupling is how such code is normally structured, 'unclear' when the facts do not allow a
  judgement, 'likely_violation' only when the facts show code of one domain depending on another against the layering.
- The verdict must agree with your reasoning: if the imports run in the expected direction, or are inherent to the
  design, the verdict is 'intended', not 'likely_violation'.
- Write for a developer new to this code; no internal metric names (weights, scores, clusters).

Write all text in ASD-STE100 Simplified Technical English:
- Use simple, common words, each with one meaning. Class, file and module names are technical names: keep them as they are.
- Descriptive sentences: max 25 words. Instructions (fixes, steps, changes): max 20 words, imperative, one action each.
- Use the active voice and the simple tenses (present, past, future). No phrasal verbs (write "remove", not "get rid of").
- Use articles ("the", "a") and do not leave out words. No idioms, slang or jokes."""


class Overview(BaseModel):
    verdict: Literal["likely_violation", "intended", "unclear"]
    title: str = Field(description="headline, max 80 characters, no file paths")
    explanation: str = Field(description="1-2 plain sentences, max 45 words, no file paths")
    suggested_fix: str = Field(description="one imperative sentence, max 20 words, naming the class(es) to change")


class TargetAssessment(BaseModel):
    target: str = Field(description="an imported class exactly as named in FACTS")
    assessment: Literal["easy_to_move", "needs_refactoring", "inherent_to_design"]
    reason: str = Field(description="1-2 sentences grounded in how the CODE uses it")
    change: str = Field(description="the change for this class as one imperative sentence, or 'Keep it' and why")


class DetailAnswer(BaseModel):
    summary: str = Field(description="3-4 sentences: what is coupled, in which direction, and why it matters")
    expected_direction: str = Field(description="1-2 sentences: which direction is the intended one and why")
    targets: list[TargetAssessment] = Field(description="one entry per imported class worth discussing, most important first")
    start_with: str = Field(description="the one file (path from FACTS) to change first")
    steps: list[str] = Field(description="3-6 steps naming classes from FACTS; each step one imperative sentence, one action, max 20 words")
    done_when: str = Field(description="a checkable end state, e.g. which imports no longer exist")
    worth_it: str = Field(description="1-2 sentences: what improves, and for whom")
    caveats: str = Field(description="what the facts cannot show, or which imports should stay")


class CodeEvidence(BaseModel):
    file: str = Field(description="repository path of a file you read or found with grep")
    line: int = Field(description="line number, as shown by read_file or grep")
    quote: str = Field(description="the text of that line, copied from the tool output")
    shows: str = Field(description="one sentence: what this line proves about the claim")


class Review(BaseModel):
    evidence: list[CodeEvidence] = Field(description="2-6 lines of code that decide the question, most telling first")
    reason: str = Field(description="1-2 sentences: why the code supports, corrects or refutes the claim")
    decision: Literal["confirm", "revise", "discard"] = Field(
        description="confirm: the code shows the claim is right; revise: a real problem, but the claim's description, "
                    "verdict or fix is wrong; discard: the code shows the coupling is intended, inherent or not real")
    verdict: Literal["likely_violation", "intended", "unclear"]
    title: str = Field(description="headline, max 80 characters, no file paths")
    explanation: str = Field(description="1-2 plain sentences, max 45 words, no file paths")
    suggested_fix: str = Field(description="one imperative sentence, max 20 words, naming the class(es) to change")
    analysis: DetailAnswer


REVIEW_SYSTEM = COMMON + """

You are the second reviewer. A quick first pass that saw NO code made the CLAIM below from the counted facts only.
Treat the claim as a hypothesis to test, not as a conclusion: it is often wrong. Use the tools to read the code
(start with the importing files and the imported classes in FACTS and CODE; grep for how a class is used; look at
neighbouring files to see the module's intended layering). Then decide:
- confirm only if the code shows the claim is right;
- revise if there is a real problem but the claim's verdict, description or fix is wrong;
- discard if the code shows the coupling is intended, inherent to the design, or not really there.
Every decision, including confirm, needs evidence: 2-6 lines quoted exactly from tool output. You may name files and
classes you found with the tools, not only those in FACTS. Be economical: a few well-chosen reads, then submit.
Also write the detailed analysis for a developer who will fix it (if you discard, explain briefly why it should stay)."""


# ---------------------------------------------------------------------------------------------- facts for the LLM

def facts(issue: dict) -> dict:
    dirs = []
    for d in issue["directions"]:
        dirs.append({
            "from": d["from"], "to": d["to"], "role": d.get("role", ""),
            "import_statements": d["imports"], "importing_files": d["source_files"], "imported_files": d["target_files"],
            "imported_classes": [{"class": t["name"], "file": t["file"], "imports": t["imports"], "published_api": t["public_api"],
                                  "imported_by": [p.rsplit("/", 1)[-1] for p in t["from_files"][:6]]} for t in d["targets"][:20]],
        })
    return {"kind": issue["kind"], "rule": KIND_RULE[issue["kind"]], "modules": issue["modules"],
            "files_involved": len(issue["files"]), "directions": dirs}


def snippets(issue: dict, repo, tree: dict[str, str]) -> list[dict]:
    """For the most imported classes: the import line and up to two lines where the class is used."""
    sites, per_target = [], {}
    for d in issue["directions"][:1] if issue["kind"] != "scattered" else issue["directions"]:
        for s in d["sites"]:
            if per_target.get(s["dst"], 0) < 2 and len(sites) < MAX_SNIPPET_SITES:
                per_target[s["dst"]] = per_target.get(s["dst"], 0) + 1
                sites.append(s)
    blobs = git.blobs(repo, sorted({tree[s["src"]] for s in sites if s["src"] in tree}))
    out = []
    for s in sites:
        data = blobs.get(tree.get(s["src"], ""))
        if data is None:
            continue
        lines = data.decode("utf-8", "replace").splitlines()
        name = s["dst"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
        imp = lines[s["line"] - 1].strip()[:160] if 0 < s["line"] <= len(lines) else ""
        uses = [f"{k}: {lines[k - 1].strip()[:160]}" for k in usage_lines(lines, name, s["line"])]
        out.append({"file": s["src"], "imports": name, "import_line": f"{s['line']}: {imp}" if imp else "", "used_at": uses})
    return out


NOT_USES = ("use ", "import ", "from ", "*", "//", "#")  # import statements and comments


def usage_lines(lines: list[str], name: str, skip_line: int = 0, limit: int = 2) -> list[int]:
    """Numbers (from 1) of the first `limit` lines that use `name` as a word, outside import statements and comments."""
    word = re.compile(rf"\b{re.escape(name)}\b")
    out = []
    for k, line in enumerate(lines, start=1):
        t = line.strip()
        if k != skip_line and word.search(t) and not t.startswith(NOT_USES):
            out.append(k)
            if len(out) == limit:
                break
    return out


# ---------------------------------------------------------------------------------------------- checks

def _known(issue: dict) -> tuple[set[str], set[str]]:
    classes = {t["name"] for d in issue["directions"] for t in d["targets"]}
    files = {p for d in issue["directions"] for t in d["targets"] for p in [t["file"], *t["from_files"]]}
    files |= {s["src"] for d in issue["directions"] for s in d["sites"]}
    return classes, files


def check_detail(issue: dict, d: DetailAnswer, extra_files: set[str] = frozenset()) -> dict:
    classes, files = _known(issue)
    files = files | set(extra_files)
    out = d.model_dump()
    out["targets"] = [t for t in out["targets"] if t["target"] in classes]
    sw = out["start_with"].strip().strip("`")
    match = [f for f in files if f == sw or f.endswith("/" + sw) or f.rsplit("/", 1)[-1] == sw]
    out["start_with"] = sorted(match)[0] if match else ""
    return out


# ---------------------------------------------------------------------------------------------- run

def _ask(llm: Llm, system: str, user: str, schema, log, ident: str):
    try:
        return llm.ask(system, user, schema)
    except Budget as e:
        log(f"[judge] {e}")
    except Exception as e:  # a failing call must not lose the deterministic result
        log(f"[judge] {ident}: {type(e).__name__}: {e}")
    return None




def _impact(i: dict) -> float:
    return (i.get("impact") or {}).get("score", 0.0)


def to_review(issues: list[dict]) -> list[dict]:
    """The candidates the reviewer reads code for: all of them, the highest impact first. The first-pass verdict (no
    code seen) filters nothing: it varied between fresh runs and hid some of the highest-impact candidates."""
    return sorted(issues, key=lambda i: (-_impact(i), i["id"]))


def top(issues: list[dict], n: int = TOP) -> list[dict]:
    """The page's order: by impact only, a deterministic number, so a verdict that flips between runs does not move
    an issue; the verdict is shown as a badge. 'intended' ones are not issues."""
    keep = [i for i in issues if i.get("verdict") != "intended" and not i.get("discarded")]
    keep.sort(key=lambda i: (-_impact(i), i["id"]))
    return keep[:n]


def check_review(issue: dict, r: Review, tools: Tools) -> dict:
    """Keep only evidence whose quote matches the real line at the analysed commit. A decision without any verified
    evidence does not count ('unverified'); 'intended' cannot be confirmed, so it is a discard."""
    ev = []
    for e in r.evidence:
        real = tools.verify(e.file, e.line, e.quote)
        if real is not None:
            ev.append({"file": e.file.strip().lstrip("/"), "line": e.line, "quote": real, "shows": e.shows})
    decision = r.decision if ev else "unverified"
    if ev and r.verdict == "intended":
        decision = "discard"
    return {"decision": decision, "reason": r.reason, "evidence": ev, "first_verdict": issue.get("verdict"),
            "unverified_evidence": len(r.evidence) - len(ev)}


def apply_review(issue: dict, r: Review, tools: Tools) -> None:
    rev = check_review(issue, r, tools)
    issue["review"] = rev
    issue["detail"] = check_detail(issue, r.analysis, {e["file"] for e in rev["evidence"]})
    if rev["decision"] == "discard":
        issue["discarded"] = True
    elif rev["decision"] in ("confirm", "revise"):
        issue.update(verdict=r.verdict, title=r.title, explanation=r.explanation, suggested_fix=r.suggested_fix)


def select(pool: list[dict], review_one, want: int = TOP) -> list[dict]:
    """Review candidates in order, in parallel batches, until `want` survive or the pool is used up."""
    kept, k = [], 0
    with ThreadPoolExecutor(PARALLEL) as ex:
        while len(kept) < want and k < len(pool):
            batch = pool[k : k + want - len(kept)]
            k += len(batch)
            list(ex.map(review_one, batch))
            kept += [i for i in batch if not i.get("discarded")]
    return kept


DETAIL_SYSTEM = COMMON + """

Write the detailed analysis of one issue for a developer who will fix it. CODE shows the real import lines and where
each imported class is used; base your per-class assessment on it. Group by imported class; not every import is
equally hard to remove. Make the plan concrete: the first file to change, the steps, a checkable end state."""


def run(ctx) -> None:
    llm = Llm(model=ctx.overview_model or ctx.model, budget_usd=ctx.budget, offline=ctx.offline)
    detail_llm = llm if not ctx.detail_model or ctx.detail_model == llm.model else Llm(model=ctx.detail_model, budget_usd=ctx.budget, offline=ctx.offline)
    review_llm = Llm(model=ctx.review_model or ctx.model, budget_usd=ctx.budget, offline=ctx.offline) if ctx.review else None
    if llm.client is None:
        ctx.log("[judge] no LLM key (or --offline): only cached answers are used")
    for i in ctx.candidates:
        i["judged"] = False

    # 1. overview of every candidate, from the counted facts only (cheap, wide)
    system = COMMON + "\n\nGive a short overview judgement of one issue."
    with ThreadPoolExecutor(PARALLEL) as ex:
        res = ex.map(lambda i: _ask(llm, system, "FACTS:\n" + json.dumps(facts(i), indent=1), Overview, ctx.log, i["id"]), ctx.candidates)
        for i, v in zip(ctx.candidates, res):
            if v:
                i.update(v.model_dump())
                i["judged"] = True

    def detail(i):
        user = "FACTS:\n" + json.dumps(facts(i), indent=1) + "\n\nCODE:\n" + json.dumps(snippets(i, ctx.repo, ctx.tree), indent=1)
        d = _ask(detail_llm, DETAIL_SYSTEM, user, DetailAnswer, ctx.log, i["id"] + " detail")
        i["detail"] = check_detail(i, d) if d else None

    if review_llm is None:
        ctx.issues = top(ctx.candidates)
        with ThreadPoolExecutor(PARALLEL) as ex:
            list(ex.map(detail, ctx.issues))
    else:
        # 2. the reviewer reads the code for every candidate: confirm, revise or discard; it also writes the detail
        tools = Tools(ctx.repo, ctx.sha, ctx.tree)

        def review_one(i):
            claim = {k: i.get(k) for k in ("verdict", "title", "explanation", "suggested_fix")}
            user = ("FACTS:\n" + json.dumps(facts(i), indent=1) + "\n\nCODE:\n" + json.dumps(snippets(i, ctx.repo, ctx.tree), indent=1)
                    + "\n\nCLAIM (first pass, no code seen):\n" + json.dumps(claim, indent=1))
            r = None
            try:
                r = review_llm.agent(REVIEW_SYSTEM, user, TOOL_SPECS, tools.call, Review, max_turns=REVIEW_TURNS)
            except Budget as e:
                ctx.log(f"[judge] {e}")
            except Exception as e:  # a failing review must not lose the first-pass result
                ctx.log(f"[judge] {i['id']} review: {type(e).__name__}: {e}")
            if r is None:
                i["review"] = None
                detail(i)
            else:
                apply_review(i, r, tools)

        pool = to_review(ctx.candidates)
        kept = select(pool, review_one, want=len(pool))
        ctx.discarded = [{"id": i["id"], "title": i.get("title") or i["id"], "reason": i["review"]["reason"]}
                         for i in ctx.candidates if i.get("discarded")]
        ctx.issues = top(kept)

    stats = llm.stats()
    if detail_llm is not llm:
        stats["detail"] = detail_llm.stats()
    if review_llm is not None:
        stats["review"] = review_llm.stats()
    ctx.llm_stats = stats
    reviewed = sum(1 for i in ctx.candidates if i.get("review"))
    ctx.log(f"[judge] {sum(i['judged'] for i in ctx.candidates)} judged, {reviewed} reviewed in code, {len(ctx.discarded)} discarded, "
            f"{sum(1 for i in ctx.issues if i.get('detail'))} detailed, LLM {stats}")
