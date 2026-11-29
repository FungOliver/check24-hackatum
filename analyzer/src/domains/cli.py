"""`domains run <name>`: run all pipeline stages on work/<name> (or --path) and write the page data."""

from __future__ import annotations

from pathlib import Path

import typer

from .core import ROOT
from .pipelines import Context, run as run_pipeline

app = typer.Typer(add_completion=False, help="Domain coupling analysis: cluster files into domains, flag likely violations.")


@app.command()
def run(name: str, path: Path = typer.Option(None, help="git clone (default: work/<name>)"),
        since: str = typer.Option("2.years", help="history window for co-change"),
        budget: float = typer.Option(5.0, help="LLM budget in USD for this run"),
        model: str = typer.Option("claude-haiku-5-5", help="LLM model (cheap Haiku by default)"),
        detail_model: str = typer.Option("", help="model for the detailed analysis of the top 5 (default: --model)"),
        overview_model: str = typer.Option("claude-sonnet-5-5", help="model for the first-pass verdict of every candidate"),
        review: bool = typer.Option(True, help="let a reviewer agent read the code to confirm, revise or discard the top candidates"),
        review_model: str = typer.Option("claude-sonnet-5-5", help="model for the reviewer agent"),
        offline: bool = typer.Option(False, help="no LLM calls; cached verdicts are still used"),
        drift_months: int = typer.Option(24, help="monthly snapshots for the drift history (0 = no drift)"),
        plugin: list[str] = typer.Option(None, help="restrict to these plugins (repeatable)")):
    ctx = Context(name=name, repo=(path or ROOT / "work" / name).resolve(), since=since, budget=budget, model=model,
                  detail_model=detail_model, overview_model=overview_model, review=review, review_model=review_model, offline=offline, plugins=plugin or None,
                  drift_months=drift_months)
    run_pipeline(ctx)
    for i in ctx.issues:
        rev = (i.get("review") or {}).get("decision", "")
        trend = (i.get("drift") or {}).get("status") or ""
        typer.echo(f"{i['id']:<14} {i.get('verdict') or 'not judged':<17} {rev:<10} {trend:<10} {i.get('title')}")
    for d in ctx.discarded:
        typer.echo(f"{d['id']:<14} {'discarded':<17} {'':<10} {'':<10} {d['title']}")


@app.command("codedrift")
def codedrift_cmd(name: str, path: Path = typer.Option(None, help="git clone (default: work/<name>)"),
              cutoff: str = typer.Option("2025-03-01", help="cutoff date YYYY-MM-DD to compare before and after"),
              llm: bool = typer.Option(True, help="let an LLM write the verdict and judge the top drift stories"),
              budget: float = typer.Option(1.0, help="LLM budget in USD for this run"),
              model: str = typer.Option("claude-haiku-5-5", help="LLM model"),
              offline: bool = typer.Option(False, help="no LLM calls; cached answers are still used")):
    """Compare the repository before and after a cutoff date (code drift). The page runs this when its tab is opened."""
    from . import beforeafter

    out = beforeafter.run(name, (path or ROOT / "work" / name).resolve(), cutoff=cutoff, llm=llm, budget=budget, model=model, offline=offline)
    typer.echo(f"wrote {out}")


@app.command()
def serve(host: str = typer.Option("127.0.0.1"), port: int = typer.Option(8090)):
    """Serve the web page and the API that analyses a GitHub repository from its link."""
    import uvicorn

    from .server import create_app

    uvicorn.run(create_app(), host=host, port=port)


@app.command()
def plugins():
    """List the loaded plugins."""
    from . import plugins as reg

    langs, fws = reg.load()
    for p in langs:
        typer.echo(f"language   {p.name}@{p.version}  {' '.join(p.extensions)}")
    for p in fws:
        typer.echo(f"framework  {p.name}@{p.version}  on {', '.join(p.languages)}")


@app.command()
def tour(name: str, model: str = typer.Option("claude-haiku-5-5", help="LLM model for the comments"),
         budget: float = typer.Option(1.0, help="LLM budget in USD"),
         offline: bool = typer.Option(False, help="no LLM calls; cached comments are still used")):
    """Add the code tours (files, highlighted lines, short comments) to an existing report, without a full run."""
    from .pipelines.annotate import backfill

    backfill(name, model=model, budget=budget, offline=offline, log=typer.echo)


if __name__ == "__main__":
    app()
