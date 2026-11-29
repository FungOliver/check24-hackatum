"""The "Ask" chat on the issue page and in the code tour: a conversation about one issue of a report.

The model gets the issue's counted facts and the analysis/review results, and may read the code at the analysed
commit with the reviewer's read-only tools (pipelines/review_tools.py). Answers stream as NDJSON events:
  {"type": "text", "text": ...}   a piece of the answer
  {"type": "tool", "label": ...}  the model is reading code (e.g. "read Foo.java:10-80")
  {"type": "done"} | {"type": "error", "message": ...}
Answers are not cached (a chat is not reproducible anyway); one budget for all chats of the server process caps spend.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator

from . import git
from .core import OUT_DIR, ROOT
from .llm import PRICE, Llm
from .pipelines.judge import facts
from .pipelines.review_tools import SPECS, Tools

MODEL = os.environ.get("DOMAINS_CHAT_MODEL", "claude-sonnet-5-5")
BUDGET = float(os.environ.get("DOMAINS_CHAT_BUDGET_USD", "5"))
ROUNDS = 6  # model turns per answer; the last one may not call tools
HISTORY = 12  # messages kept from the conversation
MSG_CHARS = 4000

_lock = threading.Lock()
_llm: Llm | None = None
_spent = 0.0
_tools: dict[str, Tools] = {}

SYSTEM = """You are the assistant on a page that explains one likely domain violation (a coupling problem between
modules) found in the repository {repo} by a static analysis plus an LLM reviewer. A developer asks you about this
one issue. Answer plainly and briefly (usually under 150 words), in the language of the question.

You can read the code of the repository at the analysed commit with the tools (read_file, grep, list_dir). Read the
code when the question depends on it instead of guessing; be economical, a few reads are usually enough. When you
refer to code, cite it as path:line with the full repository path as the tools and FACTS give it (for example
src/main/java/de/foo/Bar.java:42, never just Bar.java:42), so that the page can link it. Say so when
you are not sure, and say so when you disagree with the analysis below: it can be wrong.

Use light formatting only: short paragraphs, "- " lists and `code`. No headings, no tables.

ISSUE FACTS (counted from the imports):
{facts}

WHAT THE PAGE SHOWS (the analysis and the code review):
{shown}"""


class ChatError(RuntimeError):
    pass


def _client() -> Llm:
    global _llm
    with _lock:
        if _llm is None:
            _llm = Llm(model=MODEL, budget_usd=BUDGET)
        if _llm.client is None:
            raise ChatError("The assistant has no LLM key (set LLM_API_KEY in .env).")
        return _llm


def load(name: str, issue_id: str, model: str | None = None) -> tuple[dict, dict]:
    """(report, issue); KeyError if either is unknown."""
    path = OUT_DIR / f"{name}--{model}.json" if model else OUT_DIR / f"{name}.json"
    if not path.exists():
        path = OUT_DIR / f"{name}.json"
    if not path.exists():
        raise KeyError("no such report")
    report = json.loads(path.read_text())
    for i in report.get("issues", []):
        if i.get("id") == issue_id:
            return report, i
    raise KeyError("no such issue")


def tools_for(name: str, sha: str) -> Tools:
    with _lock:
        t = _tools.get(name)
        if t is not None and t.sha == sha:
            return t
    repo = ROOT / "work" / name
    if not repo.exists():
        raise ChatError(f"The clone work/{name} is missing, so the assistant cannot read the code. Analyse the repository again from the start page.")
    try:
        tree = git.tree(repo.resolve(), sha)
    except Exception:
        raise ChatError("The analysed commit is not in the local clone, so the assistant cannot read the code.")
    t = Tools(repo.resolve(), sha, tree)
    with _lock:
        _tools[name] = t
    return t


def system_prompt(report: dict, issue: dict, file: str | None, line: int | None) -> str:
    shown = {k: issue.get(k) for k in ("title", "verdict", "summary", "explanation", "suggested_fix", "detail")}
    r = issue.get("review")
    if r:
        shown["review"] = {"decision": r.get("decision"), "reason": r.get("reason"), "evidence": r.get("evidence")}
    text = SYSTEM.format(repo=report.get("url") or report.get("name"), facts=json.dumps(facts(issue), indent=1),
                         shown=json.dumps(shown, indent=1))
    if file:
        text += f"\n\nThe user is looking at the file {file}" + (f" around line {line}" if line else "") + " in the code tour."
    return text


def _label(name: str, args: dict) -> str:
    if name == "read_file":
        p = str(args.get("path", "")).rsplit("/", 1)[-1]
        s, e = args.get("start"), args.get("end")
        return f"read {p}" + (f":{s or 1}-{e}" if e else (f":{s}" if s else ""))
    if name == "grep":
        return f"search {args.get('pattern', '')!s}" + (f" in {args['path_prefix']}" if args.get("path_prefix") else "")
    if name == "list_dir":
        return f"list {args.get('path') or '/'}"
    return name


def _clean(messages: list[dict]) -> list[dict]:
    """The last HISTORY text messages, alternating, starting with the user."""
    out: list[dict] = []
    for m in messages[-HISTORY:]:
        role, content = m.get("role"), str(m.get("content") or "")[:MSG_CHARS].strip()
        if role not in ("user", "assistant") or not content:
            continue
        if out and out[-1]["role"] == role:
            out[-1]["content"] += "\n\n" + content
        else:
            out.append({"role": role, "content": content})
    while out and out[0]["role"] != "user":
        out.pop(0)
    if not out or out[-1]["role"] != "user":
        raise ChatError("The last message must be a question.")
    return out


def _charge(llm: Llm, usage) -> None:
    global _spent
    pin, pout = PRICE.get(llm.model, (4.0, 20.0))
    cost = (usage.input_tokens * pin + usage.output_tokens * pout) / 1e6
    with _lock:
        _spent += cost
    print(f"[chat] {llm.model} {usage.input_tokens} in / {usage.output_tokens} out, ${cost:.4f} (total ${_spent:.3f} of ${BUDGET:.2f})", flush=True)


def stream(name: str, issue_id: str, messages: list[dict], file: str | None = None, line: int | None = None,
           model: str | None = None) -> Iterator[dict]:
    """The answer to the last user message, as events. Raises KeyError for an unknown report/issue before the first event."""
    report, issue = load(name, issue_id, model=model)
    try:
        msgs = _clean(messages)
        llm = _client()
        tools = tools_for(name, report["sha"])
    except ChatError as e:
        yield {"type": "error", "message": str(e)}
        return
    system = system_prompt(report, issue, file, line)
    yield from _loop(llm, tools, system, msgs)


def _loop(llm: Llm, tools: Tools, system: str, msgs: list[dict]) -> Iterator[dict]:
    import anthropic

    for turn in range(ROUNDS):
        with _lock:
            over = _spent >= BUDGET
        if over:
            yield {"type": "error", "message": f"The chat budget of ${BUDGET:.2f} is used up. Restart the server or raise DOMAINS_CHAT_BUDGET_USD."}
            return
        kw = dict(model=llm.model, max_tokens=2000, system=system, messages=msgs, tools=SPECS,
                  tool_choice={"type": "none"} if turn == ROUNDS - 1 else {"type": "auto"})
        sent = False
        try:
            with llm.client.messages.stream(**kw) as s:
                for t in s.text_stream:
                    sent = True
                    yield {"type": "text", "text": t}
                resp = s.get_final_message()
        except anthropic.APIError as e:
            if sent:
                yield {"type": "error", "message": f"The answer broke off: {type(e).__name__}"}
                return
            try:  # some proxy backends do not stream: ask without streaming
                resp = llm.client.messages.create(**kw)
            except anthropic.APIError as e2:
                print(f"[chat] {type(e2).__name__}: {e2}", flush=True)
                yield {"type": "error", "message": f"The LLM request failed ({type(e2).__name__})."}
                return
            for b in resp.content:
                if b.type == "text" and b.text:
                    yield {"type": "text", "text": b.text}
        _charge(llm, resp.usage)
        uses = [b for b in resp.content if b.type == "tool_use"]
        if not uses:
            yield {"type": "done"}
            return
        msgs = [*msgs, {"role": "assistant", "content": resp.content}]
        results = []
        for b in uses:
            yield {"type": "tool", "label": _label(b.name, b.input or {})}
            results.append({"type": "tool_result", "tool_use_id": b.id, "content": tools.call(b.name, b.input or {})})
        msgs.append({"role": "user", "content": results})
    yield {"type": "done"}
