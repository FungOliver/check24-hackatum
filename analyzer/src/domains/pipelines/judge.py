"""Stage 6: LLM judgement on verified facts only.

1. Overview, for every candidate: verdict, short title, a 1-2 sentence explanation and a one-line fix. The LLM sees
   only the counted import facts per direction (which files import which, how often), never guessed context.
2. Detail, for the top issues: the same facts plus the actual import lines and the lines where each imported class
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

PARALLEL = 8
TOP = 5
MAX_SNIPPET_SITES = 40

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
- Write for a developer new to this code; no internal metric names (weights, scores, clusters)."""


class Overview(BaseModel):
    verdict: Literal["likely_violation", "intended", "unclear"]
    title: str = Field(description="headline, max 80 characters, no file paths")
    explanation: str = Field(description="1-2 plain sentences, max 45 words, no file paths")
    suggested_fix: str = Field(description="one concrete sentence, max 25 words, naming the class(es) to change")


class TargetAssessment(BaseModel):
    target: str = Field(description="an imported class exactly as named in FACTS")
    assessment: Literal["easy_to_move", "needs_refactoring", "inherent_to_design"]
    reason: str = Field(description="1-2 sentences grounded in how the CODE uses it")
    change: str = Field(description="the concrete change for this class, or 'keep' with why")


class DetailAnswer(BaseModel):
    summary: str = Field(description="3-4 sentences: what is coupled, in which direction, and why it matters")
    expected_direction: str = Field(description="1-2 sentences: which direction is the intended one and why")
    targets: list[TargetAssessment] = Field(description="one entry per imported class worth discussing, most important first")
    start_with: str = Field(description="the one file (path from FACTS) to change first")
    steps: list[str] = Field(description="3-6 concrete steps naming classes from FACTS")
    done_when: str = Field(description="a checkable end state, e.g. which imports no longer exist")
    worth_it: str = Field(description="1-2 sentences: what improves, and for whom")
    caveats: str = Field(description="what the facts cannot show, or which imports should stay")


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
        uses = []
        word = re.compile(rf"\b{re.escape(name)}\b")
        for k, line in enumerate(lines, start=1):
            t = line.strip()
            if k != s["line"] and word.search(t) and not t.startswith(("use ", "import ", "from ", "*", "//", "#")):
                uses.append(f"{k}: {t[:160]}")
                if len(uses) == 2:
                    break
        out.append({"file": s["src"], "imports": name, "import_line": f"{s['line']}: {imp}" if imp else "", "used_at": uses})
    return out


# ---------------------------------------------------------------------------------------------- checks

def _known(issue: dict) -> tuple[set[str], set[str]]:
    classes = {t["name"] for d in issue["directions"] for t in d["targets"]}
    files = {p for d in issue["directions"] for t in d["targets"] for p in [t["file"], *t["from_files"]]}
    files |= {s["src"] for d in issue["directions"] for s in d["sites"]}
    return classes, files


def check_detail(issue: dict, d: DetailAnswer) -> dict:
    classes, files = _known(issue)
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


ORDER = {"likely_violation": 0, "unclear": 1, None: 1, "intended": 2}


def top(issues: list[dict], n: int = TOP) -> list[dict]:
    keep = [i for i in issues if i.get("verdict") != "intended"]
    keep.sort(key=lambda i: (ORDER[i.get("verdict")], -i["norm_score"], i["id"]))
    return keep[:n]


def run(ctx) -> None:
    llm = Llm(model=ctx.model, budget_usd=ctx.budget, offline=ctx.offline)
    detail_llm = llm if not ctx.detail_model or ctx.detail_model == ctx.model else Llm(model=ctx.detail_model, budget_usd=ctx.budget, offline=ctx.offline)
    if llm.client is None:
        ctx.log("[judge] no LLM key (or --offline): only cached answers are used")
    for i in ctx.candidates:
        i["judged"] = False

    system = COMMON + "\n\nGive a short overview judgement of one issue."
    with ThreadPoolExecutor(PARALLEL) as ex:
        res = ex.map(lambda i: _ask(llm, system, "FACTS:\n" + json.dumps(facts(i), indent=1), Overview, ctx.log, i["id"]), ctx.candidates)
        for i, v in zip(ctx.candidates, res):
            if v:
                i.update(v.model_dump())
                i["judged"] = True
    ctx.issues = top(ctx.candidates)

    system = COMMON + """

Write the detailed analysis of one issue for a developer who will fix it. CODE shows the real import lines and where
each imported class is used; base your per-class assessment on it. Group by imported class; not every import is
equally hard to remove. Make the plan concrete: the first file to change, the steps, a checkable end state."""
    def detail(i):
        user = "FACTS:\n" + json.dumps(facts(i), indent=1) + "\n\nCODE:\n" + json.dumps(snippets(i, ctx.repo, ctx.tree), indent=1)
        return _ask(detail_llm, system, user, DetailAnswer, ctx.log, i["id"] + " detail")
    with ThreadPoolExecutor(PARALLEL) as ex:
        for i, d in zip(ctx.issues, ex.map(detail, ctx.issues)):
            i["detail"] = check_detail(i, d) if d else None

    stats = llm.stats()
    if detail_llm is not llm:
        stats["detail"] = detail_llm.stats()
    ctx.llm_stats = stats
    ctx.log(f"[judge] {sum(i['judged'] for i in ctx.candidates)} judged, {sum(1 for i in ctx.issues if i.get('detail'))} detailed, LLM {stats}")
