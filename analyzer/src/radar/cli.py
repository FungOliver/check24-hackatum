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
def structure(action: str):
    """`radar structure pause|resume`: pause or resume the code structure analysis (git mining keeps running)."""
    if action not in ("pause", "resume"):
        raise typer.BadParameter("pause or resume")
    pipeline.set_structure_paused(action == "pause")
    typer.echo(f"code structure analysis {'paused' if pipeline.structure_paused() else 'running'}")


@app.command()
def deepen(name: str, since: str = typer.Option(None, help="fetch history back to this date (YYYY-MM-DD) instead of all of it")):
    """Fetch more git history for a shallow clone (all of it by default), then queue re-mining of the history.
    Mining also runs while the code structure analysis is paused; no extra structure snapshots are planned."""
    import subprocess

    from . import db

    con = db.connect(pipeline.db_path(name))
    path = db.get_meta(con, "path")
    if not path:
        raise typer.BadParameter(f"unknown repository {name}")
    shallow = (Path(path) / ".git" / "shallow").exists()
    if not shallow and not since:
        typer.echo(f"{name}: already the full history")
    else:
        db.set_meta(con, "message", "fetching more git history")
        con.commit()
        args = ["git", "-C", path, "fetch", "--quiet", "--unshallow"] if not since else ["git", "-C", path, "fetch", "--quiet", f"--shallow-since={since}"]
        typer.echo(f"{name}: {' '.join(args[3:])} ...")
        res = subprocess.run(args, capture_output=True, text=True)
        if res.returncode != 0 and not since:
            # some --shallow-since clones cannot be unshallowed ("error in object: unshallow ..."): clone the full
            # history next to it and swap; the old clone is kept as <name>.shallow-backup (delete it when done)
            url = db.get_meta(con, "url")
            if not url:
                raise typer.Exit(f"{name}: git fetch failed and no URL is known: {res.stderr.strip()[-300:]}")
            fresh, backup = Path(path + ".full-clone"), Path(path + ".shallow-backup")
            typer.echo(f"{name}: unshallow failed ({res.stderr.strip()[-80:]}); cloning the full history instead ...")
            res = subprocess.run(["git", "clone", "--quiet", url, str(fresh)], capture_output=True, text=True)
            if res.returncode != 0:
                raise typer.Exit(f"{name}: full clone failed: {res.stderr.strip()[-300:]}")
            if backup.exists():
                raise typer.Exit(f"{name}: {backup} already exists; remove it first")
            Path(path).rename(backup)
            fresh.rename(path)
            typer.echo(f"{name}: swapped in the full clone; the old one is kept as {backup}")
        elif res.returncode != 0:
            raise typer.Exit(f"{name}: git fetch failed: {res.stderr.strip()[-300:]}")
    n = int(subprocess.run(["git", "-C", path, "rev-list", "--count", "HEAD"], capture_output=True, text=True).stdout.strip() or 0)
    first = subprocess.run(["git", "-C", path, "log", "--reverse", "--format=%cs", "--max-parents=0"], capture_output=True, text=True).stdout.split()
    if not con.execute("SELECT 1 FROM job WHERE kind='mine' AND status='queued'").fetchone():
        pipeline.enqueue(con, "mine", {"rev": "HEAD"}, priority=pipeline.P_MERGE)
    db.set_meta(con, "message", f"history: {n} commits since {first[0] if first else '?'}; re-mining queued")
    con.commit()
    typer.echo(f"{name}: {n} commits since {first[0] if first else '?'}; re-mining queued")


@app.command()
def prune(name: str):
    """Drop files that are out of scope under the current rules from stored snapshots, then queue a rescore."""
    from . import db

    typer.echo(f"{name}: {pipeline.prune_out_of_scope(db.connect(pipeline.db_path(name)))}")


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
