"""LLM access for the partitioner, through the hackathon proxy configured in .env.

Determinism measures (plan, "Making it kinda deterministic"): fixed model, structured JSON output validated against a
schema, sorted input, answers cached on disk by a hash of the exact input (plus the run index for the majority vote).
Only folder trees, counts and import summaries are ever sent, never file contents.

The proxy routes requests to different backends; some reject structured outputs. Those calls are retried once as a
plain request that asks for JSON matching the schema, and the answer is validated the same way.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading

import anthropic
from pydantic import BaseModel, ValidationError

from .config import CACHE_DIR, load_env

DEFAULT_BASE_URL = "https://llm.hackatum.check24.de/api/v1/proxy/anthropic/auto"
MODEL = os.environ.get("RADAR_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("RADAR_EFFORT", "medium")
PRICE_PER_MTOK = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}
AVAILABLE_MODELS = [
    {"id": "claude-haiku-5-5", "label": "Haiku"},
    {"id": "claude-sonnet-5-5", "label": "Sonnet"},
    {"id": "claude-opus-5-5", "label": "Opus"},
]
MODEL_ALIASES = {
    "haiku": "claude-haiku-5-5",
    "sonnet": "claude-sonnet-5-5",
    "opus": "claude-opus-5-5",
}


class LlmUnavailable(RuntimeError):
    pass


class Llm:
    def __init__(self, budget_usd: float = 10.0, offline: bool = False, model: str | None = None):
        load_env()
        self.offline = offline
        self.budget = budget_usd
        self.model = model or MODEL
        self.spent = 0.0
        self.calls = 0
        self.cached = 0
        self.errors: list[str] = []
        self.lock = threading.Lock()
        self.client = None
        token = os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("LLM_API_KEY")
        if not offline and token:
            self.client = anthropic.Anthropic(
                base_url=os.environ.get("ANTHROPIC_BASE_URL", DEFAULT_BASE_URL), auth_token=token, max_retries=3, timeout=300
            )
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

    @property
    def available(self) -> bool:
        return self.client is not None

    def set_model(self, model: str) -> str:
        resolved = MODEL_ALIASES.get(model.strip().lower(), model.strip())
        if resolved not in PRICE_PER_MTOK:
            raise ValueError(f"unsupported model '{model}'; choose from {sorted(PRICE_PER_MTOK)}")
        with self.lock:
            self.model = resolved
        return resolved

    def stats(self) -> dict:
        with self.lock:
            cur_model = self.model
        return {"model": cur_model, "models": AVAILABLE_MODELS, "calls": self.calls, "cached": self.cached,
                "cost_usd": round(self.spent, 4), "budget_usd": self.budget, "available": self.available,
                "errors": self.errors[-5:]}

    def _cost(self, usage, model: str | None = None) -> float:
        reported = getattr(usage, "cost", None)
        if isinstance(reported, (int, float)):
            return float(reported)
        pin, pout = PRICE_PER_MTOK.get(model or self.model, (4.0, 20.0))
        return (usage.input_tokens * pin + usage.output_tokens * pout) / 1e6

    def ask(self, system: str, user: str, schema: type[BaseModel], run: int = 0) -> BaseModel | None:
        with self.lock:
            cur_model = self.model
        key = hashlib.sha256(json.dumps([cur_model, EFFORT, system, user, schema.model_json_schema(), run], sort_keys=True).encode()).hexdigest()
        path = CACHE_DIR / f"{key}.json"
        if path.exists():
            with self.lock:
                self.cached += 1
            return schema.model_validate(json.loads(path.read_text())["output"])
        if self.client is None:
            return None
        with self.lock:
            if self.spent >= self.budget:
                raise LlmUnavailable(f"LLM budget of ${self.budget:.2f} reached")
        messages = [{"role": "user", "content": user}]
        try:
            resp = self.client.messages.parse(model=cur_model, max_tokens=16000, system=system, messages=messages,
                                              output_format=schema, output_config={"effort": EFFORT})
            out = resp.parsed_output
        except anthropic.BadRequestError as e:
            if "structured_outputs" not in str(e) and "output_format" not in str(e):
                raise
            # backend without structured outputs: ask for the same JSON in plain text and validate it ourselves
            plain = system + "\n\nAnswer with one JSON object only (no prose, no code fence) that validates against this JSON schema:\n" + json.dumps(schema.model_json_schema())
            resp = self.client.messages.create(model=cur_model, max_tokens=16000, system=plain, messages=messages,
                                               output_config={"effort": EFFORT})
            text = "".join(b.text for b in resp.content if b.type == "text")
            out = parse_json(text, schema)
        cost = self._cost(resp.usage, cur_model)
        with self.lock:
            self.calls += 1
            self.spent += cost
        if resp.stop_reason == "refusal" or out is None:
            with self.lock:
                self.errors.append(f"no usable answer (stop_reason={resp.stop_reason})")
            return None
        path.write_text(json.dumps({"model": cur_model, "run": run, "cost_usd": round(cost, 6), "output": out.model_dump()}, indent=1) + "\n")
        return out


def parse_json(text: str, schema: type[BaseModel]) -> BaseModel | None:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return schema.model_validate(json.loads(m.group(0)))
    except (json.JSONDecodeError, ValidationError):
        return None
