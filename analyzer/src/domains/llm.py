"""Minimal LLM client for the hackathon proxy: structured output, answers cached on disk by a hash of the input,
a spending cap per run. The key is read from LLM_API_KEY (environment or the repository's .env)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading

from pydantic import BaseModel, ValidationError

from .core import CACHE_DIR, ROOT

BASE_URL = "https://llm.hackatum.check24.de/api/v1/proxy/anthropic/auto"
PRICE = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}
MODELS = ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5")
DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_CODEDRIFT_MODEL = "claude-haiku-5-5"


def validate_model(model: str | None, default: str = DEFAULT_MODEL) -> str:
    """Return a known model name (or `default` when omitted); ValueError for unknown models."""
    if not model:
        return default
    m = model.strip()
    if m not in PRICE:
        raise ValueError(f"Unknown model {m!r}. Choose one of: {', '.join(MODELS)}.")
    return m


def _load_env() -> None:
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


class Budget(RuntimeError):
    pass


class Llm:
    def __init__(self, model: str = "claude-haiku-5-5", budget_usd: float = 5.0, offline: bool = False):
        _load_env()
        self.model, self.budget, self.spent, self.calls, self.cached = model, budget_usd, 0.0, 0, 0
        self.lock = threading.Lock()  # ask() is called from several threads
        self.cache = CACHE_DIR / "llm"
        self.cache.mkdir(parents=True, exist_ok=True)
        token = os.environ.get("LLM_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
        self.client = None
        if token and not offline:
            import anthropic

            self.client = anthropic.Anthropic(base_url=os.environ.get("ANTHROPIC_BASE_URL", BASE_URL), auth_token=token,
                                              max_retries=3, timeout=300)

    def ask(self, system: str, user: str, schema: type[BaseModel]) -> BaseModel | None:
        key = hashlib.sha256(json.dumps([self.model, system, user, schema.model_json_schema()], sort_keys=True).encode()).hexdigest()
        path = self.cache / f"{key}.json"
        if path.exists():
            with self.lock:
                self.cached += 1
            return schema.model_validate(json.loads(path.read_text())["output"])
        if self.client is None:
            return None
        with self.lock:
            over = self.spent >= self.budget
        if over:
            raise Budget(f"LLM budget of ${self.budget:.2f} used up")
        import anthropic

        msgs = [{"role": "user", "content": user}]
        try:
            resp = self.client.messages.parse(model=self.model, max_tokens=4000, system=system, messages=msgs, output_format=schema)
            out = resp.parsed_output
        except anthropic.BadRequestError as e:  # some proxy backends reject structured outputs: ask for plain JSON
            if "output_format" not in str(e) and "structured" not in str(e):
                raise
            plain = system + "\n\nAnswer with one JSON object only, matching this JSON schema:\n" + json.dumps(schema.model_json_schema())
            resp = self.client.messages.create(model=self.model, max_tokens=4000, system=plain, messages=msgs)
            out = _parse(("".join(b.text for b in resp.content if b.type == "text")), schema)
        pin, pout = PRICE.get(self.model, (4.0, 20.0))
        with self.lock:
            self.spent += (resp.usage.input_tokens * pin + resp.usage.output_tokens * pout) / 1e6
            self.calls += 1
        if out is None:
            return None
        path.write_text(json.dumps({"model": self.model, "output": out.model_dump()}, indent=1) + "\n")
        return out

    def agent(self, system: str, user: str, tools: list[dict], run_tool, schema: type[BaseModel], max_turns: int = 8,
              submit: str = "submit") -> BaseModel | None:
        """A tool-use loop: the model calls `tools` (answered by `run_tool(name, input) -> str`) and ends by calling the
        `submit` tool with an answer matching `schema`. The last turn forces `submit`. Only the final answer is cached
        (keyed like `ask`, plus the tool names and turn limit); the budget is checked before every turn."""
        key = hashlib.sha256(json.dumps([self.model, system, user, schema.model_json_schema(), [t["name"] for t in tools], max_turns,
                                         "agent"], sort_keys=True).encode()).hexdigest()
        path = self.cache / f"{key}.json"
        if path.exists():
            with self.lock:
                self.cached += 1
            return schema.model_validate(json.loads(path.read_text())["output"])
        if self.client is None:
            return None
        spec = {"name": submit, "description": "Submit your final answer. Call this exactly once, when you are done.",
                "input_schema": schema.model_json_schema()}
        msgs: list[dict] = [{"role": "user", "content": user}]
        pin, pout = PRICE.get(self.model, (4.0, 20.0))
        out, turns = None, 0
        for turn in range(max_turns):
            with self.lock:
                over = self.spent >= self.budget
            if over:
                raise Budget(f"LLM budget of ${self.budget:.2f} used up")
            last = turn == max_turns - 1
            resp = self.client.messages.create(model=self.model, max_tokens=4000, system=system, messages=msgs, tools=[*tools, spec],
                                               tool_choice={"type": "tool", "name": submit} if last else {"type": "auto"})
            turns += 1
            with self.lock:
                self.spent += (resp.usage.input_tokens * pin + resp.usage.output_tokens * pout) / 1e6
            msgs.append({"role": "assistant", "content": resp.content})
            results = []
            for b in resp.content:
                if b.type != "tool_use":
                    continue
                if b.name == submit:
                    try:
                        out = schema.model_validate(b.input)
                        content, err = "ok", False
                    except ValidationError as e:
                        content, err = f"invalid answer, fix it and submit again: {str(e)[:1500]}", True
                else:
                    content, err = run_tool(b.name, b.input), False
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": content, "is_error": err})
            if out is not None:
                break
            msgs.append({"role": "user", "content": results or f"Call {submit} with your answer now."})
        with self.lock:
            self.calls += turns
        if out is None:
            return None
        path.write_text(json.dumps({"model": self.model, "output": out.model_dump()}, indent=1) + "\n")
        return out

    def stats(self) -> dict:
        return {"model": self.model, "calls": self.calls, "cached": self.cached, "cost_usd": round(self.spent, 4)}


def _parse(text: str, schema: type[BaseModel]) -> BaseModel | None:
    m = re.search(r"\{.*\}", text, re.S)
    try:
        return schema.model_validate(json.loads(m.group(0))) if m else None
    except (json.JSONDecodeError, ValidationError):
        return None
