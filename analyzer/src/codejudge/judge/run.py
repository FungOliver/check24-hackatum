"""Run the LLM judge on the top issues and describe modules. Claims are checked against the source (grounding)."""

from __future__ import annotations

import asyncio
from dataclasses import asdict

from .. import gitio
from ..pipeline import Analysis
from .client import BudgetExceeded, Judge
from .prompts import (
    SYSTEM_ISSUE,
    SYSTEM_MODULES,
    Excerpt,
    issue_excerpts,
    issue_prompt,
    modules_prompt,
    render_excerpts,
)
from .schema import Claim, Judgment, ModulePurposes


def _norm(s: str) -> str:
    return " ".join(s.split())


def verify_claim(c: Claim, excerpts: list[Excerpt], sources: dict[str, list[str]]) -> bool:
    """A claim counts only if its lines were shown to the model and its quote appears verbatim in those lines."""
    if c.start > c.end or c.file not in sources:
        return False
    if not any(ex.file == c.file and ex.start <= c.start and c.end <= ex.end for ex in excerpts):
        return False
    quote = _norm(c.quote)
    text = _norm(" ".join(sources[c.file][c.start - 1 : c.end]))
    return len(quote) >= 4 and quote in text


async def _judge(a: Analysis, judge: Judge, top: int) -> tuple[dict[str, dict], dict[str, str]]:
    issues = a.issues[:top]
    plans = {i.id: issue_excerpts(a.model, i) for i in issues}
    paths = sorted({ex.file for exs, _ in plans.values() for ex in exs})
    sources = {
        p: b.decode("utf-8", errors="replace").splitlines() for p, b in gitio.read_blobs(a.cfg.clone_dir, a.sha, paths).items()
    }

    async def one_issue(issue):
        exs, outline = plans[issue.id]
        kept, text = render_excerpts(exs, sources)
        out = await judge.ask(SYSTEM_ISSUE, issue_prompt(a.cfg.name, a.sha, issue, text, outline), Judgment, "high")
        if out is None:
            return issue.id, None
        claims = [{**c.model_dump(), "verified": verify_claim(c, kept, sources)} for c in out.claims]
        return issue.id, {
            "assessment": out.assessment,
            "responsibilities": sorted(set(out.responsibilities)),
            "root_cause": out.root_cause,
            "suggestion": out.suggestion,
            "claims": claims,
            "model": judge.model,
            "excerpts": [asdict(e) for e in kept],
        }

    async def one_side(side):
        user, ids = modules_prompt(a.cfg.name, side, a.model)
        out = await judge.ask(SYSTEM_MODULES, user, ModulePurposes, "low")
        if out is None:
            return {}
        valid = set(ids)
        return {m.id: m.purpose.strip() for m in out.modules if m.id in valid}

    sides = sorted({m.side for m in a.model.modules.values()} - {"other"})
    results = await asyncio.gather(
        *(one_issue(i) for i in issues), *(one_side(s) for s in sides), return_exceptions=True
    )
    judgments: dict[str, dict] = {}
    purposes: dict[str, str] = {}
    for r in results:
        if isinstance(r, BudgetExceeded):
            judge.stats.errors.append(str(r))
        elif isinstance(r, BaseException):
            judge.stats.errors.append(f"{type(r).__name__}: {r}")
        elif isinstance(r, tuple):
            if r[1] is not None:
                judgments[r[0]] = r[1]
        else:
            purposes.update(r)
    return judgments, purposes


def run_judge(a: Analysis, top: int = 10, budget: float = 15.0, offline: bool = False) -> dict:
    judge = Judge(budget_usd=budget, offline=offline)
    judgments, purposes = asyncio.run(_judge(a, judge, top))
    s = judge.stats
    return {
        "judgments": judgments,
        "purposes": purposes,
        "stats": {
            "model": s.model,
            "calls": s.calls + s.cached,
            "api_calls_this_run": s.calls,
            "cached": s.cached,
            "input_tokens": s.input_tokens,
            "output_tokens": s.output_tokens,
            "cost_usd": round(s.cost_usd, 4),
            "refusals": s.refusals,
            "errors": s.errors,
            "claims_total": sum(len(j["claims"]) for j in judgments.values()),
            "claims_verified": sum(c["verified"] for j in judgments.values() for c in j["claims"]),
        },
    }
