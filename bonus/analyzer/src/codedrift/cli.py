"""CLI: `codedrift clone <repo>`, `codedrift analyze <repo>`, `codedrift all`."""

from __future__ import annotations

import subprocess
from pathlib import Path

import typer

from .config import OUT_DIR, REPOS_DIR, load_config
from .pipeline import run_bonus_analysis
from .report import write_outputs

app = typer.Typer(add_completion=False, no_args_is_help=True)


@app.command()
def clone(
    name: str,
    since: str = typer.Option("2024-01-01", help="Shallow history start covering pre- and post-March-2025 windows"),
):
    """Clone a configured repo into bonus/work/<name> (or fetch if it exists)."""
    cfg = load_config(name)
    if cfg.clone_dir.exists():
        typer.echo(f"{cfg.clone_dir} exists; fetching")
        subprocess.run(["git", "-C", str(cfg.clone_dir), "fetch", f"--shallow-since={since}"], check=True)
        return
    cfg.clone_dir.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "clone", "--single-branch", f"--shallow-since={since}", cfg.url, str(cfg.clone_dir)],
        check=True,
    )


def _analyze_one(
    name: str,
    cutoff: str,
    after_rev: str | None,
    repo_dir: Path | None,
    out: Path | None,
    llm: bool,
    llm_offline: bool,
    llm_budget: float,
) -> None:
    cfg = load_config(name)
    analysis = run_bonus_analysis(cfg, cutoff=cutoff, after_rev=after_rev, repo_dir=repo_dir)
    judged = None
    if llm or llm_offline:
        from .judge import run_bonus_judge

        judged = run_bonus_judge(analysis, budget=llm_budget, offline=llm_offline)
        st = judged["stats"]
        typer.echo(
            f"[{name}] LLM {st['model']}: {st['api_calls_this_run']} API + {st['cached']} cached, "
            f"${st['cost_usd']:.2f}; claims verified {st['claims_verified']}/{st['claims_total']}"
            + (f"; errors: {st['errors']}" if st["errors"] else "")
        )
    target = out or OUT_DIR / cfg.name
    write_outputs(analysis, target, judged)
    ds = analysis.drift_summary
    bt10 = analysis.backtest["at_10"]
    typer.echo(
        f"[{cfg.name}] wrote {target} · healthy={ds['healthy_stories']} split={ds['restructuring_stories']} "
        f"risky={ds['risky_stories']} · backtest lift@10={bt10['bugfix_lift']}x · AI commits={analysis.ai_risk['ai']['commits']}"
    )


@app.command("analyze")
def analyze_cmd(
    name: str,
    cutoff: str = typer.Option("2025-03-01", help="ISO cutoff date separating before/after snapshots"),
    after_rev: str = typer.Option(None, help="After-snapshot git rev (default: config sha or HEAD)"),
    repo_dir: Path = typer.Option(None, help="Explicit local git repository path"),
    out: Path = typer.Option(None, help="Output directory (default: bonus/out/<name>)"),
    llm: bool = typer.Option(False, "--llm", help="Run cached & grounded LLM drift intent + verdict"),
    llm_offline: bool = typer.Option(False, help="Use cached LLM answers only; never call API"),
    llm_budget: float = typer.Option(10.0, help="Hard USD cap for new LLM calls in this run"),
):
    """Run before-vs-after-AI analysis for one repository."""
    _analyze_one(name, cutoff, after_rev, repo_dir, out, llm, llm_offline, llm_budget)


@app.command("all")
def all_cmd(
    cutoff: str = typer.Option("2025-03-01", help="ISO cutoff date separating before/after snapshots"),
    llm: bool = typer.Option(False, "--llm", help="Run cached & grounded LLM drift intent + verdict"),
    llm_offline: bool = typer.Option(False, help="Use cached LLM answers only; never call API"),
    llm_budget: float = typer.Option(10.0, help="Hard USD cap for new LLM calls per repo"),
):
    """Analyze all repositories configured in bonus/repos/*.yaml."""
    for yaml_path in sorted(REPOS_DIR.glob("*.yaml")):
        _analyze_one(yaml_path.stem, cutoff, None, None, None, llm, llm_offline, llm_budget)


if __name__ == "__main__":
    app()
