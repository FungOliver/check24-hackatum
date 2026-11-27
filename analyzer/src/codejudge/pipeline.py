"""End-to-end deterministic analysis of one repo at one commit."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from . import gitio
from .config import RepoConfig
from .findings import Finding, all_findings
from .history import History, load_history
from .model import Model, build_model
from .parse import parse_file
from .parse.resolve import TsResolver, resolve_java, resolve_ts
from .rank import Issue, build_issues


@dataclass
class Analysis:
    cfg: RepoConfig
    sha: str
    commit_time: int
    model: Model
    history: History
    findings: list[Finding]
    issues: list[Issue]
    flags: dict

    @property
    def commit_date(self) -> str:
        return datetime.fromtimestamp(self.commit_time, UTC).strftime("%Y-%m-%d")


def analyze(cfg: RepoConfig, rev: str | None = None, log=print) -> Analysis:
    repo = cfg.clone_dir
    sha = gitio.resolve_sha(repo, rev or cfg.sha or "HEAD")
    when = gitio.commit_time(repo, sha)
    log(f"[{cfg.name}] commit {sha[:12]} ({datetime.fromtimestamp(when, UTC):%Y-%m-%d})")

    all_paths = gitio.ls_files(repo, sha)
    scope = [p for p in all_paths if cfg.in_scope(p)]
    blobs = gitio.read_blobs(repo, sha, scope)
    parsed = {}
    for p in scope:
        pf = parse_file(p, blobs[p]) if p in blobs else None
        if pf is not None:
            parsed[p] = pf
    log(f"[{cfg.name}] parsed {len(parsed)} files, {sum(f.loc for f in parsed.values())} LOC")

    tsconfigs = {p: b.decode() for p, b in gitio.read_blobs(repo, sha, [p for p in all_paths if p in cfg.tsconfigs]).items()}
    pkg_paths = [p for p in all_paths if p.endswith("package.json") and "node_modules/" not in p]
    pkgs = {p: b.decode(errors="replace") for p, b in gitio.read_blobs(repo, sha, pkg_paths).items()}
    edges = resolve_java(parsed) + resolve_ts(parsed, TsResolver(set(parsed), tsconfigs, pkgs))
    edges.sort()
    log(f"[{cfg.name}] {len(edges)} file dependencies")

    hist = load_history(repo, sha, when, cfg, set(parsed))
    log(f"[{cfg.name}] {len(hist.commits)} commits in window "
        f"(skipped {hist.skipped_bulk} bulk, {hist.skipped_bot} bot)")

    model = build_model(cfg, parsed, edges, hist)
    findings, flags = all_findings(model, hist, cfg)
    issues = build_issues(findings, model)
    log(f"[{cfg.name}] {len(findings)} findings → {len(issues)} issues")
    return Analysis(cfg, sha, when, model, hist, findings, issues, flags)
