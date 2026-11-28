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
        offline: bool = typer.Option(False, help="no LLM calls; cached verdicts are still used"),
        plugin: list[str] = typer.Option(None, help="restrict to these plugins (repeatable)")):
    ctx = Context(name=name, repo=(path or ROOT / "work" / name).resolve(), since=since, budget=budget, model=model,
                  detail_model=detail_model, offline=offline, plugins=plugin or None)
    run_pipeline(ctx)
    for i in ctx.issues:
        typer.echo(f"{i['id']:<14} {i.get('verdict') or 'not judged':<17} {i.get('title')}")


@app.command()
def plugins():
    """List the loaded plugins."""
    from . import plugins as reg

    langs, fws = reg.load()
    for p in langs:
        typer.echo(f"language   {p.name}@{p.version}  {' '.join(p.extensions)}")
    for p in fws:
        typer.echo(f"framework  {p.name}@{p.version}  on {', '.join(p.languages)}")


if __name__ == "__main__":
    app()
