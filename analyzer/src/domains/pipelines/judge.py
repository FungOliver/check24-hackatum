"""Stage 6: LLM judgement on verified facts only.

1. With code review enabled (default): a reviewer agent with read-only tools over the analysed commit
   (read_file, grep, list_dir) reads the code directly from FACTS and CODE — without a blind facts-only pass that
   can anchor its judgement — and decides confirm / revise / discard, quoting lines checked against the real commit.
   When the reviewer narrows a finding (marking some targets `inherent_to_design`), impact is recomputed over only the
   remaining offending targets, and branch-and-bound stops reviewing once no unreviewed candidate can beat the 5th
   surviving finding.
2. With `--no-review` (or if a review call fails): falls back to the facts-only overview + detail pass.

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
from . import detect
from .review_tools import SPECS as TOOL_SPECS, Tools

PARALLEL = 8
TOP = 5
MAX_EXTRA_REVIEW = 24  # cap on extra candidates reviewed when extending the search (< TOP findings survived)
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

You are a code reviewer testing a deterministic structural-coupling candidate against the real code.
Treat the detector's candidate as a hypothesis to test, not as a conclusion: many candidates turn out to be intended
layering. Use the tools to read the code (start with the importing files and the imported classes in FACTS and CODE;
grep for how a class is used; look at neighbouring files to see the module's intended layering).
Assess each important imported class in `analysis.targets` as `easy_to_move`, `needs_refactoring`, or
`inherent_to_design`. Mixed-case rule:
- confirm if every assessed class is a real violation (`easy_to_move` or `needs_refactoring`);
- revise if at least one assessed class is a real violation while others are `inherent_to_design` — name only the
  violating classes in your title, explanation, and fix;
- discard only when every assessed class is `inherent_to_design` (or the coupling is not really there).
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
    return sorted(issues, key=lambda i: (-_impact(i), i.get("id", ""), i.get("title", "")))


def top(issues: list[dict], n: int = TOP) -> list[dict]:
    """The page's order: by impact only, a deterministic number, so a verdict that flips between runs does not move
    an issue; the verdict is shown as a badge. 'intended' ones are not issues."""
    keep = [i for i in issues if i.get("verdict") != "intended" and not i.get("discarded")]
    keep.sort(key=lambda i: (-_impact(i), i["id"]))
    return keep[:n]


def _offending_classes(issue: dict) -> set[str]:
    return {t["name"] for d in issue.get("directions") or [] if d.get("role") != "main" for t in d.get("targets") or []}


def check_review(issue: dict, r: Review, tools: Tools, detail: dict | None = None) -> dict:
    """Keep only evidence whose quote matches the real line at the analysed commit. A decision without any verified
    evidence does not count ('unverified'). When verified per-target assessments exist for the offending direction,
    derive keep/discard bottom-up from them (eliminating mixed-case LLM variance): discard iff every assessed target
    is `inherent_to_design`; otherwise `revise` if mixed or `confirm` if all violate."""
    ev = []
    for e in r.evidence:
        real = tools.verify(e.file, e.line, e.quote)
        if real is not None:
            ev.append({"file": e.file.strip().lstrip("/"), "line": e.line, "quote": real, "shows": e.shows})
    if not ev:
        decision = "unverified"
    else:
        targets = (detail or {}).get("targets") or []
        offending = _offending_classes(issue)
        assessed = [t for t in targets if not offending or t["target"] in offending]
        if assessed:
            bad = [t for t in assessed if t.get("assessment") != "inherent_to_design"]
            inherent = [t for t in assessed if t.get("assessment") == "inherent_to_design"]
            if not bad:
                decision = "discard"
            else:
                decision = "revise" if inherent else "confirm"
        else:
            decision = "discard" if r.verdict == "intended" else r.decision
    return {"decision": decision, "reason": r.reason, "evidence": ev, "first_verdict": issue.get("verdict"),
            "unverified_evidence": len(r.evidence) - len(ev)}


def apply_review(issue: dict, r: Review, tools: Tools, ctx=None) -> None:
    ev_files = {e.file.strip().lstrip("/") for e in r.evidence if tools.verify(e.file, e.line, e.quote) is not None}
    detail = check_detail(issue, r.analysis, ev_files)
    rev = check_review(issue, r, tools, detail=detail)
    issue["review"] = rev
    issue["detail"] = detail
    if rev["decision"] == "discard":
        issue["discarded"] = True
        issue["judged"] = True
    elif rev["decision"] in ("confirm", "revise"):
        verdict = r.verdict if r.verdict != "intended" else "likely_violation"
        issue.update(verdict=verdict, title=r.title, explanation=r.explanation, suggested_fix=r.suggested_fix, judged=True)
        if ctx is not None and getattr(ctx, "cochange", None) is not None:
            detect.recompute_impact(issue, issue["detail"], ctx.cochange.changes, ctx.cochange.shared, ctx.since)


def select(pool: list[dict], review_one, want: int = TOP, keep=None, limit: int | None = None, stop=None,
           bound: bool = False) -> list[dict]:
    """Review candidates in order, in parallel batches, until `want` survive or the pool (or `limit`) is used up.
    With `bound=True` (for pools sorted descending by initial impact where review narrowing can only lower impact),
    also continues past `want` surviving candidates only while the next unreviewed candidate's initial impact exceeds
    the `want`-th highest surviving impact (exact branch-and-bound for the top `want`)."""
    is_kept = keep or (lambda i: not i.get("discarded"))
    cap = len(pool) if limit is None else min(len(pool), limit)
    kept, k = [], 0
    with ThreadPoolExecutor(PARALLEL) as ex:
        while k < cap and not (stop and stop()):
            if len(kept) >= want:
                if not bound:
                    break
                floor = sorted((_impact(i) for i in kept), reverse=True)[want - 1]
                if _impact(pool[k]) <= floor:
                    break
                # Review only as many contenders as needed to potentially fill slots below the next candidate's score
                nxt_score = _impact(pool[k])
                above = sum(1 for i in kept if _impact(i) >= nxt_score)
                need = max(1, min(PARALLEL, want - above))
                end = k
                while end < cap and end - k < need and _impact(pool[end]) > floor:
                    end += 1
                batch = pool[k:end]
            else:
                batch = pool[k : min(cap, k + want - len(kept))]
            k += len(batch)
            list(ex.map(review_one, batch))
            kept += [i for i in batch if is_kept(i)]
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

    # 1. facts-only overview (used when --no-review or as fallback if a review call fails)
    system = COMMON + "\n\nGive a short overview judgement of one issue."

    def overview_one(i):
        i.setdefault("judged", False)
        v = _ask(llm, system, "FACTS:\n" + json.dumps(facts(i), indent=1), Overview, ctx.log, i["id"])
        if v:
            i.update(v.model_dump())
            i["judged"] = True

    def detail(i):
        user = "FACTS:\n" + json.dumps(facts(i), indent=1) + "\n\nCODE:\n" + json.dumps(snippets(i, ctx.repo, ctx.tree), indent=1)
        d = _ask(detail_llm, DETAIL_SYSTEM, user, DetailAnswer, ctx.log, i["id"] + " detail")
        i["detail"] = check_detail(i, d) if d else None

    if review_llm is None:
        with ThreadPoolExecutor(PARALLEL) as ex:
            list(ex.map(overview_one, ctx.candidates))
        ctx.issues = top(ctx.candidates)
        with ThreadPoolExecutor(PARALLEL) as ex:
            list(ex.map(detail, ctx.issues))
    else:
        # 2. the reviewer reads the code directly (no blind first-pass claim), highest impact first, stopping once
        #    TOP findings survive and no remaining candidate can beat the TOP-th surviving impact score.
        tools = Tools(ctx.repo, ctx.sha, ctx.tree)
        budget_hit = False

        def review_one(i, fallback_detail: bool = True):
            nonlocal budget_hit
            user = "FACTS:\n" + json.dumps(facts(i), indent=1) + "\n\nCODE:\n" + json.dumps(snippets(i, ctx.repo, ctx.tree), indent=1)
            r = None
            try:
                r = review_llm.agent(REVIEW_SYSTEM, user, TOOL_SPECS, tools.call, Review, max_turns=REVIEW_TURNS)
            except Budget as e:
                budget_hit = True
                ctx.log(f"[judge] {e}")
            except Exception as e:  # a failing review must not lose the deterministic result
                ctx.log(f"[judge] {i['id']} review: {type(e).__name__}: {e}")
            if r is None:
                i["review"] = None
                if fallback_detail:
                    overview_one(i)
                    detail(i)
            else:
                apply_review(i, r, tools, ctx=ctx)

        pool = to_review(ctx.candidates)
        kept = select(pool, review_one, want=TOP, stop=lambda: budget_hit, bound=True)

        # 3. if fewer than TOP real findings survived, extend the search into consensus overflow and fallback search
        #    (keeping the exact same code-review bar; never fabricating findings when nothing survives)
        if len(top(kept, TOP)) < TOP and not budget_hit:
            def _assign_ids(items: list[dict], start: int) -> list[dict]:
                out = []
                for k, c in enumerate(items, start=start):
                    item = dict(c)
                    item["id"] = f"{item['kind']}-{k}"
                    item["judged"] = False
                    out.append(item)
                return out

            def _extra_one(i):
                review_one(i, fallback_detail=False)

            def _extra_kept(i):
                return i.get("review") is not None and not i.get("discarded") and i.get("verdict") != "intended"

            extra_kept: list[dict] = []
            extra_reviewed_ov = 0
            extra_reviewed_fb = 0
            fb_found = 0
            next_id = len(ctx.candidates) + 1
            remaining_limit = MAX_EXTRA_REVIEW
            seen_for_expand = list(ctx.candidates)

            overflow = _assign_ids(to_review(ctx.overflow), next_id) if ctx.overflow else []
            if overflow and remaining_limit > 0 and not budget_hit:
                need = TOP - len(top(kept, TOP))
                got = select(overflow, _extra_one, want=need, keep=_extra_kept, limit=remaining_limit, stop=lambda: budget_hit)
                tried_ov = sum(1 for c in overflow if "review" in c)
                reviewed_ov = [c for c in overflow if c.get("review") is not None]
                ctx.candidates.extend(reviewed_ov)
                seen_for_expand.extend(overflow)
                extra_kept.extend(got)
                extra_reviewed_ov = len(reviewed_ov)
                remaining_limit -= tried_ov
                next_id += len(overflow)

            if len(top(kept + extra_kept, TOP)) < TOP and remaining_limit > 0 and not budget_hit:
                raw_fb = detect.expand(ctx, seen_for_expand)
                fb_found = len(raw_fb)
                fallback = _assign_ids(to_review(raw_fb), next_id)
                if fallback:
                    need = TOP - len(top(kept + extra_kept, TOP))
                    got = select(fallback, _extra_one, want=need, keep=_extra_kept, limit=remaining_limit, stop=lambda: budget_hit)
                    reviewed_fb = [c for c in fallback if c.get("review") is not None]
                    ctx.candidates.extend(reviewed_fb)
                    extra_kept.extend(got)
                    extra_reviewed_fb = len(reviewed_fb)

            kept = kept + extra_kept
            if extra_reviewed_ov or extra_reviewed_fb or fb_found:
                ctx.expand_stats = {
                    "overflow_available": len(ctx.overflow),
                    "overflow_reviewed": extra_reviewed_ov,
                    "fallback_found": fb_found,
                    "fallback_reviewed": extra_reviewed_fb,
                    "kept": len(extra_kept),
                }
                ctx.log(f"[judge] extended search: reviewed {extra_reviewed_ov} overflow + {extra_reviewed_fb} fallback, "
                        f"kept {len(extra_kept)} more")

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
