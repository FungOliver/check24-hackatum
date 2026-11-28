"""`domains serve`: the web page plus a small API to analyse a GitHub repository from its link.

- POST /api/domains/analyze {"url": "https://github.com/owner/repo"} clones the repository (two years of history) into
  work/<name> and queues its analysis. One worker runs one job at a time. A repository that is already analysed is
  returned as done at once.
- GET /api/domains/jobs/<name> gives the state of a job: queued | running (with the current stage) | done | error.
- /domains-data/ serves the analysis results (web/public/domains-data), / serves the built page (web/dist).
"""

from __future__ import annotations

import os
import queue
import re
import subprocess
import threading
import time
import traceback
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .core import OUT_DIR, ROOT
from .pipelines import STAGE_NAMES, Context, run as run_pipeline

WORK = ROOT / "work"
WEB_DIST = Path(os.environ.get("DOMAINS_WEB_DIST", ROOT / "web" / "dist"))
BUDGET = float(os.environ.get("DOMAINS_BUDGET_USD", "3"))  # LLM budget per analysis started from the page
CLONE_TIMEOUT = 900
GITHUB = re.compile(r"^(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?(?:[#?].*)?$")
SHORT = re.compile(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$")


class AnalyzeIn(BaseModel):
    url: str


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


class Jobs:
    def __init__(self):
        self.lock = threading.Lock()
        self.jobs: dict[str, dict] = {}
        self.q: queue.Queue[str] = queue.Queue()
        threading.Thread(target=self._worker, daemon=True).start()

    def submit(self, owner: str, repo: str) -> dict:
        name = name_for(owner, repo)
        with self.lock:
            job = self.jobs.get(name)
            if job and job["state"] in ("queued", "running"):
                return dict(job)
            if (OUT_DIR / f"{name}.json").exists() and (WORK / name).exists() and not job:
                return {"name": name, "state": "done", "stage": "", "stages": STAGE_NAMES, "existing": True}
            job = {"name": name, "url": f"https://github.com/{owner}/{repo}", "state": "queued", "stage": "",
                   "stages": ["clone", *STAGE_NAMES], "error": "", "started": time.time(), "finished": 0}
            self.jobs[name] = job
        self.q.put(name)
        return dict(job)

    def get(self, name: str) -> dict | None:
        with self.lock:
            job = self.jobs.get(name)
            return dict(job) if job else None

    def _set(self, name: str, **kw) -> None:
        with self.lock:
            self.jobs[name].update(kw)

    def _worker(self) -> None:
        while True:
            name = self.q.get()
            job = self.get(name)
            try:
                self._set(name, state="running", stage="clone")
                path = WORK / name
                if not path.exists():
                    since = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 2 * 365 * 86400))
                    WORK.mkdir(exist_ok=True)
                    p = subprocess.run(["git", "clone", "--quiet", f"--shallow-since={since}", "--", job["url"] + ".git", str(path)],
                                       capture_output=True, text=True, timeout=CLONE_TIMEOUT,
                                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
                    if p.returncode != 0:
                        raise RuntimeError("The repository could not be cloned. Make sure that it exists and is public.")
                ctx = Context(name=name, repo=path.resolve(), budget=BUDGET, log=lambda m: None)
                run_pipeline(ctx, on_stage=lambda s: self._set(name, stage=s))
                self._set(name, state="done", stage="", finished=time.time())
            except Exception as e:  # report the error to the page, keep the worker alive
                traceback.print_exc()
                msg = str(e) if isinstance(e, RuntimeError) else f"The analysis failed: {type(e).__name__}"
                self._set(name, state="error", error=msg, finished=time.time())


def create_app() -> FastAPI:
    app = FastAPI(title="domains")
    jobs = Jobs()

    @app.post("/api/domains/analyze")
    def analyze(body: AnalyzeIn):
        try:
            owner, repo = parse_url(body.url)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return jobs.submit(owner, repo)

    @app.get("/api/domains/jobs/{name}")
    def job(name: str):
        j = jobs.get(name)
        if j is None:
            if (OUT_DIR / f"{name}.json").exists():
                return {"name": name, "state": "done", "stage": "", "stages": STAGE_NAMES}
            raise HTTPException(404, "no such job")
        return j

    @app.get("/")
    def root():
        return RedirectResponse("/domains.html")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    app.mount("/domains-data", StaticFiles(directory=OUT_DIR), name="data")
    if WEB_DIST.exists():
        app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
    return app
