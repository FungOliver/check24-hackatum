"""radar CLI: init a repo, schedule sampled snapshots, run workers, rescore, serve the API + dashboard."""

from __future__ import annotations

from pathlib import Path

import typer

from . import pipeline
from .llm import Llm

app = typer.Typer(add_completion=False, help="Code Quality Radar: structural quality per unit, over time.")


def _llm(use: bool, offline: bool, budget: float):
    if not use:
        return None
    llm = Llm(budget_usd=budget, offline=offline)
    if not llm.available:
        typer.echo("[llm] no API key in .env; only cached LLM answers are used, otherwise the deterministic split")
    return llm


@app.command()
def init(name: str, path: Path):
    """Register a local git clone under NAME (creates out/radar/NAME.sqlite)."""
    ctx = pipeline.init_repo(name, path)
    typer.echo(f"registered {name} -> {ctx.repo} ({pipeline.db_path(name)})")


@app.command()
def schedule(name: str, rev: str = "HEAD", max_snapshots: int = typer.Option(None, help="only the newest N sampled snapshots"),
             since: str = typer.Option(None, help="git --since, e.g. 2023-01-01")):
    """Mine git and queue the sampled snapshots (newest first)."""
    ctx = pipeline.open_ctx(name)
    pipeline.schedule(ctx, rev, max_snapshots, since)


@app.command()
def work(name: str, workers: int = typer.Option(None), max_jobs: int = typer.Option(None),
         llm: bool = typer.Option(False, help="use the LLM for grouping/naming units"),
         llm_offline: bool = False, llm_budget: float = 5.0):
    """Process queued jobs (snapshots newest first, rescore, mine)."""
    ctx = pipeline.open_ctx(name, workers, llm=_llm(llm or llm_offline, llm_offline, llm_budget))
    n = pipeline.work(ctx, max_jobs)
    typer.echo(f"processed {n} jobs")


@app.command()
def run(name: str, path: Path = typer.Option(None, help="register the clone first"), max_snapshots: int = typer.Option(None),
        since: str = typer.Option(None), workers: int = typer.Option(None), llm: bool = False, llm_offline: bool = False,
        llm_budget: float = 5.0):
    """init (optional) + schedule + work in one go."""
    if path is not None:
        pipeline.init_repo(name, path)
    ctx = pipeline.open_ctx(name, workers, llm=_llm(llm or llm_offline, llm_offline, llm_budget))
    pipeline.schedule(ctx, "HEAD", max_snapshots, since)
    pipeline.work(ctx)


@app.command()
def rescore(name: str, llm: bool = False, llm_offline: bool = False, llm_budget: float = 5.0):
    """Recompute partitions, graphs and scores from stored facts (no re-scan of history)."""
    ctx = pipeline.open_ctx(name, llm=_llm(llm or llm_offline, llm_offline, llm_budget))
    pipeline.rescore(ctx)


@app.command()
def reprocess(name: str):
    """Queue analysed snapshots again (after a resolver change); the running server picks them up."""
    from . import db

    n = pipeline.reprocess(db.connect(pipeline.db_path(name)))
    typer.echo(f"queued {n} snapshots of {name} again")


@app.command()
def add(url: str):
    """Add a GitHub repository (clone with two years of history, then analyse). Same as the dashboard's add box."""
    import time

    from .api import Registry

    reg = Registry(None)
    info = reg.add(url)
    typer.echo(f"added {info['name']}; cloning in the background of this command...")
    while reg.meta(info["name"], "status") == "cloning":
        time.sleep(2)
    typer.echo(f"{reg.meta(info['name'], 'status')}: {reg.meta(info['name'], 'message')}")


@app.command()
def serve(host: str = "0.0.0.0", port: int = 8080, worker: bool = True):
    """Serve every repository in radar-data/ (API + dashboard from web/dist) with a background job worker."""
    import uvicorn

    from .api import create_app

    uvicorn.run(create_app(background_worker=worker), host=host, port=port, log_level="warning")


if __name__ == "__main__":
    app()
