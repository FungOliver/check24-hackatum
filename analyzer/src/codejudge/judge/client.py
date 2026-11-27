"""LLM client with an on-disk cache and a hard budget. Cached answers make reruns identical and free."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

import anthropic
from pydantic import BaseModel

from ..config import ROOT

CACHE_DIR = ROOT / "cache" / "llm"
DEFAULT_BASE_URL = "https://llm.hackatum.check24.de/api/v1/proxy/anthropic/auto"
MODEL = "claude-opus-5-5"
PRICE_PER_MTOK = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.12, 0.59)}


def load_env(path: Path = ROOT / ".env") -> None:
    """Minimal .env loader (KEY=VALUE lines); existing environment variables win."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class LlmStats:
    calls: int = 0  # API calls actually made this run
    cached: int = 0  # answers served from cache
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0  # spend of answers used in this report (cached answers keep their original cost)
    model: str = MODEL
    refusals: int = 0
    errors: list[str] = field(default_factory=list)


class Judge:
    def __init__(self, budget_usd: float = 15.0, model: str = MODEL, concurrency: int = 6, offline: bool = False):
        load_env()
        self.model = model
        self.budget = budget_usd
        self.offline = offline  # only use the cache
        self.stats = LlmStats(model=model)
        self.sem = asyncio.Semaphore(concurrency)
        self.client: anthropic.AsyncAnthropic | None = None
        if not offline:
            token = os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("LLM_API_KEY")
            if not token:
                raise RuntimeError("Set LLM_API_KEY in .env (see .env.example) or run with --llm-offline")
            self.client = anthropic.AsyncAnthropic(
                base_url=os.environ.get("ANTHROPIC_BASE_URL", DEFAULT_BASE_URL), auth_token=token, max_retries=3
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
