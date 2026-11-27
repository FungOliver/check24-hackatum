"""Command line: `codejudge clone <repo>`, `codejudge analyze <repo>`."""

from __future__ import annotations

import subprocess
from pathlib import Path

import typer

from .config import OUT_DIR, load_config
from .pipeline import analyze
from .report import write_outputs

app = typer.Typer(add_completion=False, no_args_is_help=True)


@app.command()
def clone(name: str, since: str = typer.Option("2024-01-01", help="Shallow history start (covers both bonus windows)")):
    """Clone a configured repo into work/<name> with history since a date."""
    cfg = load_config(name)
    if cfg.clone_dir.exists():
        typer.echo(f"{cfg.clone_dir} exists; fetching")
        subprocess.run(["git", "-C", str(cfg.clone_dir), "fetch", f"--shallow-since={since}"], check=True)
        return
    cfg.clone_dir.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "clone", "--single-branch", f"--shallow-since={since}", cfg.url, str(cfg.clone_dir)], check=True
    )


@app.command("analyze")
def analyze_cmd(
    name: str,
    rev: str = typer.Option(None, help="Commit to analyse (default: pinned sha in the config, else HEAD)"),
    out: Path = typer.Option(None, help="Output directory (default: out/<name>)"),
    llm: bool = typer.Option(False, "--llm", help="Annotate the top issues with the LLM judge (cached)"),
    llm_top: int = typer.Option(10, help="How many top issues the LLM judges"),
    llm_budget: float = typer.Option(15.0, help="Hard USD cap for new LLM calls in this run"),
    llm_offline: bool = typer.Option(False, help="Use cached LLM answers only; never call the API"),
):
    """Run the deterministic analysis (plus the optional LLM judge) and write out/<name>/."""
    cfg = load_config(name)
    a = analyze(cfg, rev)
    judged = None
    if llm or llm_offline:
        from .judge.run import run_judge

        judged = run_judge(a, top=llm_top, budget=llm_budget, offline=llm_offline)
        st = judged["stats"]
        typer.echo(
            f"[{name}] LLM {st['model']}: {st['api_calls_this_run']} API calls + {st['cached']} cached, "
            f"${st['cost_usd']:.2f} total; claims verified {st['claims_verified']}/{st['claims_total']}"
            + (f"; errors: {st['errors']}" if st["errors"] else "")
        )
    target = out or OUT_DIR / name
    write_outputs(a, target, judged)
    typer.echo(f"wrote {target}")
    for i in a.issues[:10]:
        typer.echo(f"  {i.rank:2d}. [{i.category:15s}] pain {i.pain:8.1f}  {i.title}")


if __name__ == "__main__":
    app()
