"""Code drift: the repository before and after March 2025 (the bonus challenge, package `codedrift` in bonus/analyzer).
Not the same as pipelines/drift.py, which follows each domain problem through monthly snapshots.

Runs only on request (the page's "Code drift" tab, or `domains codedrift <name>`), never as part of `domains run`.

A repository with a hand-written codedrift config (bonus/repos/<name>.yaml) uses it. Any other repository gets one
derived from its paths: the production files (the same test, vendored and generated rules as the domain analysis) of
every language codedrift parses itself (Java, TypeScript) or reads through a domain-analysis language plugin (PHP,
Python, and any installed plugin), grouped into the folder modules of the domain analysis (cluster.module_keys), one
side per language.

Output: web/public/domains-data/codedrift/<name>/drift.json, plus src/before and src/after with the files the page shows.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import posixpath
import re
import subprocess
import time
from calendar import timegm
from functools import cache
from pathlib import Path
from typing import Callable

from codedrift import gitio
from codedrift.config import REPOS_DIR, RepoConfig, load_config
from codedrift.parse import Edge as DriftEdge, LanguageHook, ParsedFile, measure
from codedrift.pipeline import run_bonus_analysis
from codedrift.report import write_outputs

from . import git, plugins
from .core import OUT_DIR, VENDORED, in_scope
from .plugins.base import LanguagePlugin
from .pipelines.cluster import module_keys

OUT = OUT_DIR / "codedrift"
CUTOFF = "2025-03-01"
WINDOW_MONTHS = 12  # codedrift compares the 12 months before each snapshot
STAGES = ["history", "before", "after", "compare", "judge", "write"]
NATIVE = {".java": "java", ".ts": "typescript", ".tsx": "typescript"}  # parsed by codedrift itself
LANGUAGE = {"java": "Java", "typescript": "TypeScript", "php": "PHP", "python": "Python"}
MIN_FILES = 30  # fewer source files than this: nothing worth comparing
MAX_TSCONFIGS = 400
NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*$")


@cache
def _plugin_languages() -> tuple[LanguagePlugin, ...]:
    """The domain-analysis language plugins for languages codedrift does not parse itself."""
    langs, _ = plugins.load()
    return tuple(p for p in langs if p.name not in NATIVE.values())


def _side(path: str) -> str | None:
    side = NATIVE.get(posixpath.splitext(path)[1])
    return side or next((p.name for p in _plugin_languages() if p.handles(path)), None)


def _languages_text() -> str:
    names = [LANGUAGE.get(s, s.capitalize()) for s in dict.fromkeys([*NATIVE.values(), *(p.name for p in _plugin_languages())])]
    return ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else names[0]


def _code(path: str) -> bool:
    return _side(path) is not None and in_scope(path)


class PluginLanguage(LanguageHook):
    """A domain-analysis language plugin as a codedrift language: the plugin reads and resolves the imports,
    codedrift's grammar table (codedrift.parse.GRAMMARS) adds functions, complexity and types."""

    def __init__(self, plugin: LanguagePlugin):
        self.plugin, self.name, self.aux_names = plugin, plugin.name, plugin.aux_names

    def handles(self, path: str) -> bool:
        return self.plugin.handles(path)

    def parse(self, path: str, source: bytes) -> ParsedFile | None:
        try:
            facts = self.plugin.parse(path, source.decode("utf-8", "replace"))
            return measure(ParsedFile(path=path, lang=self.name, loc=facts.loc, facts=facts), self.name, source)
        except Exception:  # one unparsable file must not stop the comparison
            return None

    def resolve(self, files: dict[str, ParsedFile], aux: dict[str, str]) -> list[DriftEdge]:
        facts = {p: f.facts for p, f in files.items()}
        return [DriftEdge(e.src, e.dst, e.line, e.kind) for e in self.plugin.resolve(facts, aux)]


class AutoConfig(RepoConfig):
    """A codedrift config without a YAML file: scope and folder modules from the domain analysis' path rules."""

    module_map: dict[str, str] = {}

    def in_scope(self, path: str) -> bool:
        return _code(path)

    def language_hooks(self) -> list[LanguageHook]:
        return [PluginLanguage(p) for p in _plugin_languages()]

    def module_of(self, path: str) -> tuple[str, str, str | None]:
        side = _side(path)
        key = self.module_map.get(path)
        if side is None or key is None:
            return "other/" + path.split("/", 1)[0], "other", None
        return f"{side}/{key}", side, None


def parse_cutoff(cutoff: str | None) -> str:
    """Validate and normalize a YYYY-MM-DD cutoff date (defaults to CUTOFF); ValueError if invalid."""
    if not cutoff:
        return CUTOFF
    raw = cutoff.strip()[:10]
    try:
        parsed = dt.date.fromisoformat(raw)
    except ValueError:
        raise ValueError("Enter a cutoff date in YYYY-MM-DD format, for example 2025-03-01.") from None
    return parsed.isoformat()


def format_cutoff(cutoff: str) -> str:
    """Human-readable label for a YYYY-MM-DD cutoff ('March 2025' on the 1st, else 'Jun 15, 2025')."""
    d = dt.date.fromisoformat(cutoff[:10])
    if d.day == 1:
        return d.strftime("%B %Y")
    return f"{d.strftime('%b')} {d.day}, {d.year}"


def out_dir_name(name: str, cutoff: str = CUTOFF, model: str = "claude-haiku-5-5") -> str:
    """Output directory under OUT: `<name>` for the default cutoff and model, suffixed with `--<cutoff>` and/or `--<model>` otherwise."""
    c = parse_cutoff(cutoff)
    parts = [name]
    if c != CUTOFF:
        parts.append(c)
    if model and model != "claude-haiku-5-5":
        parts.append(model)
    return "--".join(parts)


def _cutoff_ts(cutoff: str = CUTOFF) -> int:
    return timegm(time.strptime(parse_cutoff(cutoff), "%Y-%m-%d"))


def history_since(cutoff: str = CUTOFF) -> str:
    """ISO date covering the 12-month pre-cutoff window (plus one month buffer)."""
    need = _cutoff_ts(cutoff) - int((WINDOW_MONTHS + 1) * 30.44 * 86400)
    return time.strftime("%Y-%m-%d", time.gmtime(need))


def _before_sha(repo: Path, head: str, cutoff: str = CUTOFF) -> str:
    c = parse_cutoff(cutoff)
    label = format_cutoff(c)
    try:
        sha = gitio.last_commit_before(repo, head, c + "T00:00:00Z")
    except RuntimeError:
        raise RuntimeError(f"The repository has no commit before {label}, so there is nothing to compare.") from None
    if sha == head:
        raise RuntimeError(f"The repository has no commit after {label}, so there is nothing to compare.")
    return sha


def config_for(name: str, repo: Path, cutoff: str = CUTOFF) -> RepoConfig:
    """The hand-written config for `name` if there is one, else one derived from the paths at both snapshots."""
    c = parse_cutoff(cutoff)
    head = gitio.resolve_sha(repo, "HEAD")
    before = _before_sha(repo, head, c)
    if (REPOS_DIR / f"{name}.yaml").exists():
        return load_config(name)
    files = {sha: gitio.ls_files(repo, sha) for sha in (before, head)}
    paths = sorted({p for ps in files.values() for p in ps if _code(p)})
    if len(paths) < MIN_FILES:
        raise RuntimeError(f"Code drift reads {_languages_text()} code. This repository has too little of it to compare.")
    tsconfigs = sorted({p for ps in files.values() for p in ps if posixpath.basename(p) == "tsconfig.json" and not VENDORED.search(p)})
    return AutoConfig(
        name=name,
        url=git.remote_url(repo) or f"https://github.com/{name}",
        include=["**/*"],
        modules=[],
        tsconfigs=tsconfigs[:MAX_TSCONFIGS] or ["tsconfig.json"],
        module_map=module_keys(paths),
    )


def _net(repo: Path, log: Callable[[str], None], *args: str) -> None:
    """A git command that talks to the remote. Failing is not fatal: codedrift then warns that the old window is partial."""
    try:
        p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=1800,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except subprocess.TimeoutExpired:
        log(f"[codedrift] git {args[0]} timed out")
        return
    if p.returncode != 0:
        log(f"[codedrift] git {args[0]} failed: {p.stderr.strip()[:300]}")


def ensure_history(repo: Path, log: Callable[[str], None] = print, cutoff: str = CUTOFF) -> None:
    """The comparison needs the 12 months before the cutoff, with file contents (codedrift reads `git log -M --numstat`).
    The page clones only two years back: deepen a shallow clone that starts too late. A partial clone (blob:none) would
    fetch the contents of every commit one at a time during the log: download them first, in large batches."""
    need = _cutoff_ts(cutoff) - int((WINDOW_MONTHS + 1) * 30.44 * 86400)
    shallow = gitio.git(repo, "rev-parse", "--is-shallow-repository").strip() == "true"
    if shallow and gitio.earliest_commit_time(repo, gitio.resolve_sha(repo, "HEAD")) > need:
        since = time.strftime("%Y-%m-%d", time.gmtime(need))
        log(f"[codedrift] fetching the history since {since}")
        _net(repo, log, "fetch", "--quiet", f"--shallow-since={since}", "origin")
    promisor = subprocess.run(["git", "-C", str(repo), "config", "--get", "remote.origin.promisor"], capture_output=True, text=True)
    if promisor.stdout.strip() == "true":
        log("[codedrift] partial clone: downloading the file contents of the history")
        _net(repo, log, "backfill", "--min-batch-size=50000")


def _add_scope(out: Path, cfg: RepoConfig) -> None:
    """Tell the page which languages were compared and whether the modules come from a hand-written config."""
    path = out / "drift.json"
    data = json.loads(path.read_text())
    sides = sorted({m["side"] for m in data["graph_diff"]["modules"] if m["side"] != "other"})
    data["meta"]["scope"] = {
        "config": "auto" if isinstance(cfg, AutoConfig) else "file",
        "languages": sorted({LANGUAGE.get(s, s.capitalize()) for s in sides}) if isinstance(cfg, AutoConfig) else [],
        "sides": sides,
    }
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def run(name: str, repo: Path, *, cutoff: str = CUTOFF, llm: bool = True, budget: float = 1.0, model: str = "claude-haiku-5-5",
        offline: bool = False, out_root: Path = OUT, on_stage: Callable[[str], None] | None = None,
        log: Callable[[str], None] = print) -> Path:
    """Compare the last commit before the cutoff with HEAD and write the page data. Returns the output folder."""
    if not NAME.match(name):
        raise RuntimeError(f"Invalid repository name: {name}")
    c = parse_cutoff(cutoff)
    stage = on_stage or (lambda _s: None)
    stage("history")
    ensure_history(repo, log, cutoff=c)
    cfg = config_for(name, repo, cutoff=c)
    analysis = run_bonus_analysis(cfg, cutoff=c, repo_dir=repo, log=log, on_stage=stage)
    judged = None
    if llm:
        stage("judge")
        try:
            from codedrift.judge import run_bonus_judge

            judged = run_bonus_judge(analysis, budget=budget, offline=offline, model=model)
            st = judged["stats"]
            log(f"[codedrift] LLM {st['model']}: {st['api_calls_this_run']} calls, {st['cached']} cached, ${st['cost_usd']:.2f}"
                + (f"; errors: {st['errors'][:3]}" if st["errors"] else ""))
        except Exception as e:  # no key, proxy down, budget: the deterministic verdict stays
            log(f"[codedrift] LLM step skipped: {type(e).__name__}: {e}")
    stage("write")
    out = out_root / out_dir_name(name, c, model)
    write_outputs(analysis, out, judged)
    _add_scope(out, cfg)
    return out
