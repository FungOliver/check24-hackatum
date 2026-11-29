"""Optional cached & grounded LLM layer for drift commit-intent classification and repo-level verdict."""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import os
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Literal

import anthropic
from pydantic import BaseModel, Field

from . import gitio
from .config import BONUS_ROOT, CACHE_DIR
from .pipeline import BonusAnalysis

DEFAULT_BASE_URL = "https://llm.hackatum.check24.de/api/v1/proxy/anthropic/auto"
MODEL = "claude-opus-5-5"
PRICE_PER_MTOK = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
MAX_EXCERPT_LINES = 260


def load_env() -> None:
    """Load bonus/.env then root .env; existing environment variables always win."""
    for path in (BONUS_ROOT / ".env", BONUS_ROOT.parent / ".env"):
        if not path.exists():
            continue
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


class BudgetExceeded(RuntimeError):
    pass


# ---------------------------------------------------------------- Schemas


class Claim(BaseModel):
    claim: str = Field(description="One sentence (max 25 words) supported by the cited lines")
    snapshot: Literal["before", "after"] = Field(description="Which snapshot excerpt contains the lines")
    file: str = Field(description="Repository-relative path exactly as shown in the excerpt header")
    start: int = Field(description="First cited line number")
    end: int = Field(description="Last cited line number")
    quote: str = Field(description="Short verbatim snippet copied exactly from the cited lines")


class DriftIntent(BaseModel):
    intent: Literal[
        "planned_refactoring",
        "modular_extraction",
        "feature_expansion",
        "feature_workaround",
        "accidental_coupling",
        "cleanup_and_deprecation",
        "unclear",
    ]
    drift_assessment: Literal["beneficial", "acceptable_tradeoff", "concerning"]
    summary: str = Field(description="2-3 sentences (max 25 words each) built strictly on the facts, commit messages, and code")
    cited_commits: list[str] = Field(description="Up to 4 short commit SHAs from the provided list")
    claims: list[Claim] = Field(description="1-3 claims grounded verbatim in the shown excerpts")


class RepoVerdict(BaseModel):
    verdict: Literal["improved", "mixed_improving", "mixed_degrading", "degraded", "insufficient_change"]
    headline: str = Field(description="One sentence (max 22 words) answering whether the codebase is better or worse after March 2025")
    narrative: str = Field(description="3-4 sentences (max 25 words each) balancing healthy and risky drift, hotspots, back-test, and AI risk")
    top_improvements: list[str] = Field(description="2-3 concrete data-backed improvements (max 25 words each)")
    top_risks: list[str] = Field(description="2-3 concrete data-backed risks or regressions (max 25 words each)")
    recommended_actions: list[str] = Field(description="2-3 actionable next steps; each one imperative sentence, one action, max 20 words")


# ---------------------------------------------------------------- Client + Cache


@dataclass
class LlmStats:
    calls: int = 0
    cached: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    model: str = MODEL
    refusals: int = 0
    errors: list[str] = field(default_factory=list)


class CachedJudge:
    def __init__(self, budget_usd: float = 10.0, model: str = MODEL, concurrency: int = 6, offline: bool = False):
        load_env()
        self.model = model
        self.budget = budget_usd
        self.offline = offline
        self.stats = LlmStats(model=model)
        self.sem = asyncio.Semaphore(concurrency)
        self.client: anthropic.AsyncAnthropic | None = None
        if not offline:
            token = os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("LLM_API_KEY")
            if not token:
                raise RuntimeError(
                    "Set LLM_API_KEY in bonus/.env (or root .env) to run with --llm, or pass --llm-offline"
                )
            self.client = anthropic.AsyncAnthropic(
                base_url=os.environ.get("ANTHROPIC_BASE_URL", DEFAULT_BASE_URL),
                auth_token=token,
                max_retries=3,
            )
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

    def _key(self, system: str, user: str, schema: type[BaseModel], effort: str) -> str:
        raw = json.dumps([self.model, effort, system, user, schema.model_json_schema()], sort_keys=True)
        return hashlib.sha256(raw.encode()).hexdigest()

    def _cost(self, usage) -> float:
        reported = getattr(usage, "cost", None)
        if isinstance(reported, (int, float)):
            return float(reported)
        pin, pout = PRICE_PER_MTOK.get(self.model, (4.0, 20.0))
        return (usage.input_tokens * pin + usage.output_tokens * pout) / 1e6

    async def ask(self, system: str, user: str, schema: type[BaseModel], effort: str = "high"):
        key = self._key(system, user, schema, effort)
        path = CACHE_DIR / f"{key}.json"
        if path.exists():
            rec = json.loads(path.read_text())
            self.stats.cached += 1
            self.stats.input_tokens += rec["input_tokens"]
            self.stats.output_tokens += rec["output_tokens"]
            self.stats.cost_usd += rec["cost_usd"]
            return schema.model_validate(rec["output"])
        if self.offline or self.client is None:
            return None
        async with self.sem:
            if self.stats.cost_usd >= self.budget:
                raise BudgetExceeded(f"LLM budget of ${self.budget:.2f} reached")
            resp = await self.client.messages.parse(
                model=self.model,
                max_tokens=16000,
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user}],
                output_config={"effort": effort},
                output_format=schema,
            )
        self.stats.calls += 1
        cost = self._cost(resp.usage)
        self.stats.input_tokens += resp.usage.input_tokens
        self.stats.output_tokens += resp.usage.output_tokens
        self.stats.cost_usd += cost
        if resp.stop_reason == "refusal" or resp.parsed_output is None:
            self.stats.refusals += 1
            return None
        rec = {
            "model": self.model,
            "effort": effort,
            "input_tokens": resp.usage.input_tokens,
            "output_tokens": resp.usage.output_tokens,
            "cost_usd": round(cost, 6),
            "output": resp.parsed_output.model_dump(),
        }
        path.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n")
        return resp.parsed_output


# ---------------------------------------------------------------- Grounding


@dataclass
class SnapshotExcerpt:
    snapshot: str  # "before" | "after"
    file: str
    start: int
    end: int


def _norm(s: str) -> str:
    return " ".join(s.split())


def verify_claim(
    c: Claim,
    excerpts: list[SnapshotExcerpt],
    sources_by_snapshot: dict[str, dict[str, list[str]]],
) -> bool:
    """Claim passes only if its snapshot+file+lines were shown and quote appears verbatim in those lines."""
    src_map = sources_by_snapshot.get(c.snapshot, {})
    if c.start > c.end or c.file not in src_map:
        return False
    if not any(
        ex.snapshot == c.snapshot and ex.file == c.file and ex.start <= c.start and c.end <= ex.end
        for ex in excerpts
    ):
        return False
    quote = _norm(c.quote)
    text = _norm(" ".join(src_map[c.file][c.start - 1 : c.end]))
    return len(quote) >= 4 and quote in text


def verify_commits(cited: list[str], allowed_shas: list[str]) -> list[str]:
    """Keep only cited SHAs (len >= 7) that uniquely match an actual commit SHA provided to the prompt."""
    out: list[str] = []
    for cand in cited:
        clean = cand.strip().lower()
        if len(clean) < 7:
            continue
        for full in allowed_shas:
            if full.lower().startswith(clean):
                out.append(full[:10])
                break
    return sorted(set(out))


# ---------------------------------------------------------------- Prompts & Execution


STE_RULES = """Write all text in ASD-STE100 Simplified Technical English:
- Use simple, common words, each with one meaning. Class, file, module and metric names are technical names: keep them as they are. Keep verbatim code quotes unchanged.
- Descriptive sentences: max 25 words. Instructions (recommended actions): max 20 words, imperative, one action each.
- Use the active voice and the simple tenses (present, past, future). No phrasal verbs (write "remove", not "get rid of").
- Use articles ("the", "a") and do not leave out words. No idioms, slang or jokes."""

SYSTEM_DRIFT = """You analyze one architectural drift event comparing a codebase before and after March 2025.
Deterministic analysis computed all metrics, edges, and attributing commits; do not dispute or recompute them.
Remember: drift isn't automatically bad. Classify the engineering intent behind the change using the facts,
commit messages, and code excerpts, and explain whether it represents healthy refactoring, an acceptable trade-off,
or concerning architectural decay.

Rules:
- Cite only commit SHAs that appear in the provided commit list.
- Every claim must cite a snapshot ("before" or "after"), file path, and line numbers from the excerpts, with a
  verbatim quote copied from those exact lines. Unverified claims are dropped.
- Be crisp, concrete, and non-speculative.

""" + STE_RULES

SYSTEM_VERDICT = """You summarize a complete before-vs-after-March-2025 architectural & AI-risk evaluation.
All numbers, KLOC-normalized deltas, back-test precision/lift, and 30-day rework rates are deterministic facts.
Synthesize whether this codebase became healthier, degraded, or mixed after March 2025, explicitly separating
healthy architectural evolution from risky drift and noting any AI-risk signals or low-sample caveats.
Be direct, balanced, and strictly grounded in the provided JSON facts.

""" + STE_RULES


def _merge_ranges(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for s, e in sorted(ranges):
        if out and s <= out[-1][1] + 2:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def _story_excerpts(story: dict, sources_by_snapshot: dict[str, dict[str, list[str]]]) -> tuple[list[SnapshotExcerpt], str]:
    wanted: dict[tuple[str, str], list[tuple[int, int]]] = defaultdict(list)
    for item in story["evidence"][:6]:
        s = max(1, item["start"] - 3)
        e = item["end"] + 3
        wanted[(item["snapshot"], item["file"])].append((s, e))
    excerpts: list[SnapshotExcerpt] = []
    blocks: list[str] = []
    total = 0
    for (snap, path) in sorted(wanted):
        lines = sources_by_snapshot.get(snap, {}).get(path, [])
        if not lines:
            continue
        for s, e in _merge_ranges(wanted[(snap, path)]):
            e = min(e, len(lines), s + max(0, MAX_EXCERPT_LINES - total) - 1)
            if e < s:
                break
            excerpts.append(SnapshotExcerpt(snap, path, s, e))
            body = "\n".join(f"{n:>5}| {lines[n - 1]}" for n in range(s, e + 1))
            blocks.append(f"=== [{snap}] {path} (lines {s}-{e}) ===\n{body}")
            total += e - s + 1
    return excerpts, "\n\n".join(blocks)


def _select_stories_for_llm(stories: list[dict], max_per_polarity: int = 4) -> list[dict]:
    risky = [s for s in stories if s["polarity"] == "risky"][:max_per_polarity]
    healthy = [s for s in stories if s["polarity"] == "healthy"][:max_per_polarity]
    return risky + healthy


def _cutoff_label(cutoff_iso: str) -> str:
    """'March 2025' for 2025-03-01 (matching cached prompts), or 'Month YYYY' / 'Mon D, YYYY' for other dates."""
    d = dt.date.fromisoformat(cutoff_iso[:10])
    if d.day == 1:
        return d.strftime("%B %Y")
    return f"{d.strftime('%b')} {d.day}, {d.year}"


def _drift_system(cutoff_iso: str) -> str:
    label = _cutoff_label(cutoff_iso)
    return SYSTEM_DRIFT if label == "March 2025" else SYSTEM_DRIFT.replace("March 2025", label)


def _verdict_system(cutoff_iso: str) -> str:
    label = _cutoff_label(cutoff_iso)
    if label == "March 2025":
        return SYSTEM_VERDICT
    return SYSTEM_VERDICT.replace("before-vs-after-March-2025", f"before-vs-after-{label}").replace("March 2025", label)


def deterministic_verdict(b: BonusAnalysis) -> dict:
    """Rule-based transparent verdict separating healthy modularization from genuine net-new risk."""
    improved_kpis = [m for m in b.scorecard["metrics"] if m["direction"] == "improved"]
    regressed_kpis = [m for m in b.scorecard["metrics"] if m["direction"] == "regressed"]

    ds = b.drift_summary
    healthy_i = ds["healthy_impact"]
    risky_i = ds["risky_impact"]
    restruct_n = ds.get("restructuring_stories", 0)
    label = _cutoff_label(b.cutoff_iso)

    if healthy_i == 0 and risky_i == 0 and not improved_kpis and not regressed_kpis:
        verdict = "insufficient_change"
        headline = f"The architecture and hotspot metrics stayed stable across the {label} cutoff."
    elif healthy_i >= risky_i * 1.25 and len(improved_kpis) >= len(regressed_kpis):
        verdict = "improved"
        headline = (
            f"The codebase improved after {label}: {ds['healthy_stories']} healthy structural changes "
            f"outweighed {ds['risky_stories']} new risky areas."
        )
    elif risky_i >= healthy_i * 1.35 and len(regressed_kpis) > len(improved_kpis):
        verdict = "degraded"
        headline = (
            f"New architectural risk increased after {label}: {ds['risky_stories']} risky areas "
            f"outweighed {ds['healthy_stories']} healthy improvements."
        )
    elif healthy_i >= risky_i or len(improved_kpis) > len(regressed_kpis):
        verdict = "mixed_improving"
        headline = (
            f"The codebase had mixed changes with net improvement: {ds['healthy_stories']} cleanups offset "
            f"{ds['risky_stories']} new risks"
            + (f" ({restruct_n} from module splits)." if restruct_n else ".")
        )
    else:
        verdict = "mixed_degrading"
        headline = (
            f"The codebase had mixed changes with rising coupling: {ds['risky_stories']} new risky areas "
            f"against {ds['healthy_stories']} healthy improvements."
        )

    def _fmt_kpi(m: dict) -> str:
        if m["format"] == "pct":
            return f"{m['label']}: {m['before'] * 100:.1f}% → {m['after'] * 100:.1f}%"
        if m["format"] == "count":
            return f"{m['label']}: {int(m['before']):,} → {int(m['after']):,}"
        return f"{m['label']}: {m['before']:.1f} → {m['after']:.1f}"

    top_improvements = [_fmt_kpi(m) for m in improved_kpis[:3]] or [
        s["subtitle"] for s in b.drift_stories if s["polarity"] == "healthy"
    ][:3]
    top_risks = [_fmt_kpi(m) for m in regressed_kpis[:3]] or [
        s["subtitle"] for s in b.drift_stories if s["polarity"] == "risky"
    ][:3]

    bt10 = b.backtest["at_10"]
    lift_txt = f"{bt10['bugfix_lift']}× bugfix lift" if bt10.get("bugfix_lift") else "n/a"
    loc_before = sum(f.loc for f in b.before.model.files.values())
    loc_after = sum(f.loc for f in b.after.model.files.values())
    growth_pct = round(((loc_after - loc_before) / max(1, loc_before)) * 100)
    mods_b = len([m for m in b.before.model.modules.values() if m.side != "other"])
    mods_a = len([m for m in b.after.model.modules.values() if m.side != "other"])
    sf = b.ai_risk["same_file_controlled"]
    sf_txt = f"{sf['mean_delta'] * 100:+.1f} pp same-file rework delta" if sf.get("mean_delta") is not None else "n/a"

    narrative = (
        f"Between {b.before.commit_date} and {b.after.commit_date}, {b.cfg.name} changed by {growth_pct:+d}% LOC "
        f"and went from {mods_b} to {mods_a} modules. "
        f"The analysis found {ds['healthy_stories']} healthy improvements, "
        f"{restruct_n} coupling areas that module splits exposed, and {ds['risky_stories']} new risky areas. "
        f"The hotspot back-test showed {lift_txt} at the top 10 files ({bt10['precision_top_decile']:.0%} precision "
        f"against a {bt10['baseline_top_decile']:.0%} baseline). "
        f"The time-matched AI-marked commits (n={b.ai_risk['ai']['commits']}) showed {sf_txt}."
    )
    top_risky_story = next((s for s in b.drift_stories if s["polarity"] == "risky"), None)
    return {
        "source": "deterministic",
        "model": None,
        "verdict": verdict,
        "headline": headline,
        "narrative": narrative,
        "top_improvements": top_improvements,
        "top_risks": top_risks,
        "recommended_actions": [
            f"Remove the new coupling in {top_risky_story['title']}."
            if top_risky_story
            else "Keep automated module boundary checks active.",
            f"Audit the {b.hotspots['counts']['emerging']} emerging hotspots for high complexity.",
        ],
    }


async def _run_judge_async(b: BonusAnalysis, judge: CachedJudge) -> tuple[dict[str, dict], dict | None]:
    selected = _select_stories_for_llm(b.drift_stories)
    wanted_by_snap: dict[str, set[str]] = {"before": set(), "after": set()}
    for st in selected:
        for item in st["evidence"]:
            wanted_by_snap[item["snapshot"]].add(item["file"])

    sources_by_snapshot: dict[str, dict[str, list[str]]] = {"before": {}, "after": {}}
    if wanted_by_snap["before"]:
        blobs_b = gitio.read_blobs(b.repo, b.before.sha, sorted(wanted_by_snap["before"]))
        sources_by_snapshot["before"] = {
            p: raw.decode("utf-8", errors="replace").splitlines() for p, raw in blobs_b.items()
        }
    if wanted_by_snap["after"]:
        blobs_a = gitio.read_blobs(b.repo, b.after.sha, sorted(wanted_by_snap["after"]))
        sources_by_snapshot["after"] = {
            p: raw.decode("utf-8", errors="replace").splitlines() for p, raw in blobs_a.items()
        }

    async def judge_story(st: dict):
        excerpts, excerpt_text = _story_excerpts(st, sources_by_snapshot)
        allowed_shas = [c["sha"] for c in st["commits"]]
        payload = {
            "polarity": st["polarity"],
            "kind": st["kind"],
            "title": st["title"],
            "subtitle": st["subtitle"],
            "before_refs": st["before_refs"],
            "after_refs": st["after_refs"],
            "net_new_refs": st["net_new_refs"],
            "exposed_refs": st["exposed_refs"],
            "recent_commits_on_involved_files": [
                {
                    "sha": c["short_sha"],
                    "date": c["date"],
                    "author": c["author"],
                    "ai": c["ai"],
                    "ai_tool": c["ai_tool"],
                    "subject": c["subject"],
                }
                for c in st["commits"]
            ],
        }
        user = (
            f"Repository: {b.cfg.name} ({b.before.commit_date} -> {b.after.commit_date})\n"
            f"Drift story facts:\n{json.dumps(payload, indent=1, ensure_ascii=False)}\n\n"
            f"Code excerpts:\n{excerpt_text or '(no excerpts available)'}"
        )
        out = await judge.ask(_drift_system(b.cutoff_iso), user, DriftIntent, "high")
        if out is None:
            return st["id"], None
        claims = [
            {**c.model_dump(), "verified": verify_claim(c, excerpts, sources_by_snapshot)}
            for c in out.claims
        ]
        verified_shas = verify_commits(out.cited_commits, allowed_shas)
        return st["id"], {
            "intent": out.intent,
            "drift_assessment": out.drift_assessment,
            "summary": out.summary,
            "cited_commits": verified_shas,
            "claims": claims,
            "model": judge.model,
        }

    async def judge_verdict():
        summary_payload = {
            "repo": b.cfg.name,
            "before": {"sha": b.before.sha[:12], "date": b.before.commit_date},
            "after": {"sha": b.after.sha[:12], "date": b.after.commit_date},
            "scorecard": b.scorecard["metrics"],
            "drift_summary": b.drift_summary,
            "top_drift_stories": [
                {
                    "polarity": s["polarity"],
                    "title": s["title"],
                    "subtitle": s["subtitle"],
                    "net_new_refs": s["net_new_refs"],
                    "exposed_refs": s["exposed_refs"],
                    "impact": s["impact_score"],
                }
                for s in b.drift_stories[:10]
            ],
            "hotspots_counts": b.hotspots["counts"],
            "backtest_at_10": b.backtest["at_10"],
            "ai_risk": {
                "time_matched_window": b.ai_risk["time_matched_window"],
                "ai_commits": b.ai_risk["ai"]["commits"],
                "unmarked_matched_commits": b.ai_risk["unmarked"]["commits"],
                "low_sample_warning": b.ai_risk["low_sample_warning"],
                "ai_bugfix_rework_30d": b.ai_risk["ai"]["bugfix_rework_30d"],
                "unmarked_bugfix_rework_30d": b.ai_risk["unmarked"]["bugfix_rework_30d"],
                "same_file_controlled": b.ai_risk["same_file_controlled"],
                "ai_test_touch_rate": b.ai_risk["ai"]["test_touch_rate"],
                "unmarked_test_touch_rate": b.ai_risk["unmarked"]["test_touch_rate"],
            },
            "monthly_summary": b.transition.monthly_summary,
        }
        label = _cutoff_label(b.cutoff_iso)
        tag = "March-2025" if label == "March 2025" else label
        user = f"Analyze this before-vs-after-{tag} summary:\n{json.dumps(summary_payload, indent=1)}"
        out = await judge.ask(_verdict_system(b.cutoff_iso), user, RepoVerdict, "high")
        if out is None:
            return None
        return {"source": "llm", "model": judge.model, **out.model_dump()}

    results = await asyncio.gather(
        *(judge_story(st) for st in selected),
        judge_verdict(),
        return_exceptions=True,
    )
    intents: dict[str, dict] = {}
    verdict_out: dict | None = None
    for r in results:
        if isinstance(r, BudgetExceeded):
            judge.stats.errors.append(str(r))
        elif isinstance(r, BaseException):
            judge.stats.errors.append(f"{type(r).__name__}: {r}")
        elif isinstance(r, tuple):
            if r[1] is not None:
                intents[r[0]] = r[1]
        elif isinstance(r, dict):
            verdict_out = r
    return intents, verdict_out


def run_bonus_judge(b: BonusAnalysis, budget: float = 10.0, offline: bool = False, model: str = MODEL) -> dict:
    judge = CachedJudge(budget_usd=budget, model=model, offline=offline)
    intents, verdict_out = asyncio.run(_run_judge_async(b, judge))
    s = judge.stats
    claims_total = sum(len(x["claims"]) for x in intents.values())
    claims_verified = sum(c["verified"] for x in intents.values() for c in x["claims"])
    return {
        "intents": intents,
        "verdict": verdict_out or deterministic_verdict(b),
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
            "claims_total": claims_total,
            "claims_verified": claims_verified,
        },
    }
