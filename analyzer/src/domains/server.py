"""`domains serve`: the web page plus a small API to analyse a GitHub repository from its link.

- POST /api/domains/analyze {"url": "https://github.com/owner/repo"} clones the repository (two years of history) into
  work/<name> and queues its analysis. One worker runs one job at a time. A repository that is already analysed is
  returned as done at once.
- GET /api/domains/jobs/<name> gives the state of a job: queued | running (with the current stage) | done | error.
- POST /api/domains/codedrift/<name> starts the before/after-March-2025 comparison (beforeafter.py) of an analysed
  repository; the page calls it only when the user opens the "Code drift" tab. GET /api/domains/codedrift/<name> gives
  its state.
  Drift jobs have their own worker, so a long domain analysis does not hold them up.
- POST /api/domains/chat/<name> {"issue", "messages", "file"?, "line"?} answers a question about one issue (chat.py),
  streamed as NDJSON events.
- /domains-data/ serves the analysis results (web/public/domains-data), / serves the built page (web/dist).
"""

from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import threading
import time
import traceback
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import beforeafter, chat
from .core import OUT_DIR, ROOT
from .llm import DEFAULT_CODEDRIFT_MODEL, DEFAULT_MODEL, MODELS, validate_model
from .pipelines import STAGE_NAMES, Context, run as run_pipeline

WORK = ROOT / "work"
WEB_DIST = Path(os.environ.get("DOMAINS_WEB_DIST", ROOT / "web" / "dist"))
BUDGET = float(os.environ.get("DOMAINS_BUDGET_USD", "3"))  # LLM budget per analysis started from the page
CODEDRIFT_BUDGET = float(os.environ.get("DOMAINS_CODEDRIFT_BUDGET_USD", "1"))  # LLM budget per drift comparison
CLONE_TIMEOUT = 900
GITHUB = re.compile(r"^(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?(?:[#?].*)?$")
SHORT = re.compile(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$")


class AnalyzeIn(BaseModel):
    url: str
    model: str | None = None


class CodeDriftIn(BaseModel):
    cutoff: str | None = None
    model: str | None = None


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatIn(BaseModel):
    issue: str
    messages: list[ChatMessage]
    file: str | None = None
    line: int | None = None
    model: str | None = None


def parse_url(url: str) -> tuple[str, str]:
    """(owner, repo) of a GitHub link or an 'owner/repo' string; ValueError for anything else."""
    url = url.strip()
    m = GITHUB.match(url) or SHORT.match(url)
    if not m or m.group(1) in (".", "..") or m.group(2) in (".", ".."):
        raise ValueError("Enter a GitHub link, for example https://github.com/owner/repository")
    return m.group(1), m.group(2)


def _remote(path: Path) -> str:
    try:
        return subprocess.run(["git", "-C", str(path), "remote", "get-url", "origin"], capture_output=True, text=True,
                              check=True).stdout.strip().removesuffix(".git").lower()
    except subprocess.CalledProcessError:
        return ""


def name_for(owner: str, repo: str) -> str:
    """The repository name; owner-repo if work/<repo> already holds a different repository."""
    name = re.sub(r"[^a-z0-9._-]", "-", repo.lower())
    path = WORK / name
    if path.exists() and not _remote(path).endswith(f"github.com/{owner}/{repo}".lower()):
        name = re.sub(r"[^a-z0-9._-]", "-", f"{owner}-{repo}".lower())
    return name


def clone(url: str, path: Path, since: str) -> None:
    WORK.mkdir(exist_ok=True)
    p = subprocess.run(["git", "clone", "--quiet", f"--shallow-since={since}", "--", url + ".git", str(path)],
                       capture_output=True, text=True, timeout=CLONE_TIMEOUT, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if p.returncode != 0:
        raise RuntimeError("The repository could not be cloned. Make sure that it exists and is public.")


class Worker:
    """One background thread that runs queued jobs one at a time. The page polls a job's state."""

    def __init__(self):
        self.lock = threading.Lock()
        self.jobs: dict[str, dict] = {}
        self.q: queue.Queue[str] = queue.Queue()
        threading.Thread(target=self._loop, daemon=True).start()

    def get(self, name: str) -> dict | None:
        with self.lock:
            job = self.jobs.get(name)
            return dict(job) if job else None

    def _set(self, name: str, **kw) -> None:
        with self.lock:
            self.jobs[name].update(kw)

    def work(self, name: str, job: dict) -> None:
        raise NotImplementedError

    def _loop(self) -> None:
        while True:
            name = self.q.get()
            try:
                self.work(name, self.get(name))
                self._set(name, state="done", stage="", finished=time.time())
            except Exception as e:  # report the error to the page, keep the worker alive
                traceback.print_exc()
                msg = str(e) if isinstance(e, RuntimeError) else f"The analysis failed: {type(e).__name__}"
                self._set(name, state="error", error=msg, finished=time.time())


def _report_model_at(path: Path) -> str:
    """The LLM model recorded in a domain report file (review model if present, else overview model)."""
    try:
        llm = json.loads(path.read_text()).get("stats", {}).get("llm", {})
        return (llm.get("review") or {}).get("model") or llm.get("model") or ""
    except (OSError, ValueError, AttributeError):
        return ""


def _report_model(name: str) -> str:
    return _report_model_at(OUT_DIR / f"{name}.json")


def _saved_report_file(name: str, model: str) -> Path | None:
    """Return the saved report file for `(name, model)` if already generated, else None."""
    per_model = OUT_DIR / f"{name}--{model}.json"
    if per_model.exists():
        return per_model
    default_path = OUT_DIR / f"{name}.json"
    if default_path.exists() and _report_model_at(default_path) == model:
        return default_path
    return None


def _saved_models(name: str) -> list[str]:
    """Models that already have saved findings for `name`."""
    return [m for m in MODELS if _saved_report_file(name, m) is not None]


class Jobs(Worker):
    """Domain analyses started from a GitHub link, keyed per `(repo, model)` so each model's findings stay saved."""

    def submit(self, owner: str, repo: str, model: str | None = None) -> dict:
        name = name_for(owner, repo)
        chosen = validate_model(model, DEFAULT_MODEL)
        key = f"{name}--{chosen}"
        with self.lock:
            job = self.jobs.get(key)
            if job and job["state"] in ("queued", "running"):
                return dict(job)
            saved = _saved_report_file(name, chosen)
            if saved is not None and (not job or job["state"] == "done"):
                return {"name": name, "model": chosen, "file": saved.name, "state": "done", "stage": "",
                        "stages": STAGE_NAMES, "existing": True}
            if not model and (OUT_DIR / f"{name}.json").exists() and (WORK / name).exists() and not job:
                return {"name": name, "model": _report_model(name) or chosen, "file": f"{name}.json", "state": "done",
                        "stage": "", "stages": STAGE_NAMES, "existing": True}
            job = {"name": name, "url": f"https://github.com/{owner}/{repo}", "model": chosen,
                   "file": f"{name}--{chosen}.json", "state": "queued", "stage": "",
                   "stages": ["clone", *STAGE_NAMES], "error": "", "started": time.time(), "finished": 0}
            self.jobs[key] = job
        self.q.put(key)
        return dict(job)

    def get_for(self, name: str, model: str | None = None) -> dict | None:
        if model:
            return self.get(f"{name}--{validate_model(model, DEFAULT_MODEL)}")
        with self.lock:
            matches = [dict(j) for j in self.jobs.values() if j.get("name") == name]
        if not matches:
            return None
        active = [j for j in matches if j["state"] in ("queued", "running")]
        pool = active or matches
        return max(pool, key=lambda j: j.get("started", 0))

    def work(self, key: str, job: dict) -> None:
        self._set(key, state="running", stage="clone")
        name = job["name"]
        path = WORK / name
        if not path.exists():
            clone(job["url"], path, time.strftime("%Y-%m-%d", time.gmtime(time.time() - 2 * 365 * 86400)))
        chosen = job.get("model") or DEFAULT_MODEL
        ctx = Context(name=name, repo=path.resolve(), budget=BUDGET, overview_model=chosen, review_model=chosen,
                      log=lambda m: None)
        run_pipeline(ctx, on_stage=lambda s: self._set(key, stage=s))


def codedrift_done(name: str, cutoff: str = beforeafter.CUTOFF, model: str = DEFAULT_CODEDRIFT_MODEL) -> bool:
    return (beforeafter.OUT / beforeafter.out_dir_name(name, cutoff, model) / "drift.json").exists()


class CodeDriftJobs(Worker):
    """Before/after comparisons, saved per `(repo, cutoff, model)` so switching back never regenerates."""

    def submit(self, name: str, cutoff: str | None = None, model: str | None = None) -> dict:
        c = beforeafter.parse_cutoff(cutoff)
        chosen = validate_model(model, DEFAULT_CODEDRIFT_MODEL)
        key = beforeafter.out_dir_name(name, c, chosen)
        with self.lock:
            job = self.jobs.get(key)
            if job and job["state"] in ("queued", "running"):
                return dict(job)
            if codedrift_done(name, c, chosen) and (not job or job["state"] == "done"):
                return {"name": name, "dir": key, "cutoff": c, "model": chosen, "state": "done",
                        "stage": "", "stages": beforeafter.STAGES}
            url = _report_url(name)
            if not (WORK / name).exists() and not url:
                raise HTTPException(404, "This repository has not been analysed here. Analyse it from the start page first.")
            job = {"name": name, "dir": key, "url": url, "cutoff": c, "model": chosen, "state": "queued", "stage": "",
                   "stages": beforeafter.STAGES, "error": "", "started": time.time(), "finished": 0}
            self.jobs[key] = job
        self.q.put(key)
        return dict(job)

    def work(self, key: str, job: dict) -> None:
        self._set(key, state="running", stage="history", started=time.time())
        name = job["name"]
        cutoff = job.get("cutoff") or beforeafter.CUTOFF
        model = job.get("model") or DEFAULT_CODEDRIFT_MODEL
        path = WORK / name
        if not path.exists():
            clone(job["url"], path, beforeafter.history_since(cutoff))
        beforeafter.run(name, path.resolve(), cutoff=cutoff, budget=CODEDRIFT_BUDGET, model=model,
                        on_stage=lambda s: self._set(key, stage=s), log=lambda m: print(m, flush=True))


def _report_url(name: str) -> str:
    """The GitHub link stored in the domain report, to clone a repository whose report exists but whose clone does not."""
    try:
        url = json.loads((OUT_DIR / f"{name}.json").read_text()).get("url", "")
    except (OSError, ValueError):
        return ""
    return url if GITHUB.match(url) else ""


def create_app() -> FastAPI:
    app = FastAPI(title="domains")
    jobs = Jobs()
    codedrifts = CodeDriftJobs()

    @app.get("/api/domains/models")
    def models():
        return {"models": list(MODELS), "default": DEFAULT_MODEL, "codedrift_default": DEFAULT_CODEDRIFT_MODEL}

    @app.get("/api/domains/reports/{name}")
    def saved_reports(name: str):
        return {"name": _codedrift_name(name), "saved_models": _saved_models(name)}

    @app.post("/api/domains/analyze")
    def analyze(body: AnalyzeIn):
        try:
            owner, repo = parse_url(body.url)
            return jobs.submit(owner, repo, model=body.model)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/domains/jobs/{name}")
    def job(name: str, model: str | None = None):
        try:
            j = jobs.get_for(name, model=model)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if j is None:
            if model:
                saved = _saved_report_file(name, validate_model(model, DEFAULT_MODEL))
                if saved is not None:
                    return {"name": name, "model": model, "file": saved.name, "state": "done", "stage": "",
                            "stages": STAGE_NAMES}
            elif (OUT_DIR / f"{name}.json").exists():
                return {"name": name, "model": _report_model(name) or DEFAULT_MODEL, "file": f"{name}.json",
                        "state": "done", "stage": "", "stages": STAGE_NAMES}
            raise HTTPException(404, "no such job")
        return j

    def _codedrift_name(name: str) -> str:
        if not beforeafter.NAME.match(name):
            raise HTTPException(400, "invalid repository name")
        return name

    @app.post("/api/domains/codedrift/{name}")
    def codedrift_start(name: str, body: CodeDriftIn | None = None):
        try:
            return codedrifts.submit(_codedrift_name(name), cutoff=body.cutoff if body else None,
                                     model=body.model if body else None)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/domains/codedrift/{name}")
    def codedrift_job(name: str, cutoff: str | None = None, model: str | None = None):
        repo_name = _codedrift_name(name)
        try:
            c = beforeafter.parse_cutoff(cutoff)
            m = validate_model(model, DEFAULT_CODEDRIFT_MODEL)
        except ValueError as e:
            raise HTTPException(400, str(e))
        key = beforeafter.out_dir_name(repo_name, c, m)
        j = codedrifts.get(key)
        if j is None:
            if codedrift_done(repo_name, c, m):
                return {"name": repo_name, "dir": key, "cutoff": c, "model": m,
                        "state": "done", "stage": "", "stages": beforeafter.STAGES}
            raise HTTPException(404, "not compared yet")
        return j

    @app.post("/api/domains/chat/{name}")
    def chat_answer(name: str, body: ChatIn):
        """The "Ask" chat about one issue: the answer streams as NDJSON events (chat.py)."""
        if not beforeafter.NAME.match(name):
            raise HTTPException(400, "invalid repository name")
        events = chat.stream(name, body.issue, [m.model_dump() for m in body.messages], body.file, body.line,
                             model=body.model)
        try:
            first = next(events)
        except KeyError as e:
            raise HTTPException(404, str(e.args[0]) if e.args else "not found")
        except StopIteration:
            first = {"type": "done"}

        def lines():
            yield json.dumps(first) + "\n"
            for ev in events:
                yield json.dumps(ev) + "\n"

        return StreamingResponse(lines(), media_type="application/x-ndjson")

    @app.get("/")
    def root():
        return RedirectResponse("/domains.html")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    app.mount("/domains-data", StaticFiles(directory=OUT_DIR), name="data")
    if WEB_DIST.exists():
        app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
    return app
