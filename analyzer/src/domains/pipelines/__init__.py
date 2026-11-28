"""The analysis as a sequence of pipeline stages over one shared Context.

ingest  → git tree, commit log, remote          (git)
parse   → FileFacts per file, via language plugins, tags via framework plugins (cached per blob)
couple  → import edges (plugin resolvers) + co-change pairs → one weighted coupling graph
cluster → domains: Louvain communities on the coupling graph; folder modules from paths
detect  → candidates where domains and folders disagree (deterministic, ranked)
judge   → LLM verdict per candidate from paths, names and metrics; keep the top 5
report  → JSON for the web page

Each stage is a module with `run(ctx)`; a stage reads only fields earlier stages set.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..core import Commit, Edge, FileFacts


@dataclass
class Context:
    name: str
    repo: Path
    since: str = "2.years"
    budget: float = 5.0
    model: str = "claude-haiku-5-5"
    detail_model: str = ""  # model for the detailed analysis of the top issues; empty = same as model
    offline: bool = False
    plugins: list[str] | None = None
    log: Callable[[str], None] = print
    # ingest
    sha: str = ""
    date: int = 0
    url: str = ""
    tree: dict[str, str] = field(default_factory=dict)
    commits: list[Commit] = field(default_factory=list)
    # parse
    facts: dict[str, FileFacts] = field(default_factory=dict)
    aux: dict[str, str] = field(default_factory=dict)
    plugin_stats: dict[str, int] = field(default_factory=dict)
    # couple
    edges: list[Edge] = field(default_factory=list)
    imports: dict[tuple[str, str], float] = field(default_factory=dict)
    fan_in: dict[str, int] = field(default_factory=dict)
    cochange: Any = None
    graph: Any = None
    hubs: set[str] = field(default_factory=set)
    # cluster
    clustering: Any = None
    # detect / judge
    candidates: list[dict] = field(default_factory=list)
    issues: list[dict] = field(default_factory=list)
    llm_stats: dict = field(default_factory=dict)
    out_path: Path | None = None


def stages():
    from . import cluster, couple, detect, ingest, judge, parse, report

    return [ingest, parse, couple, cluster, detect, judge, report]


def run(ctx: Context) -> Context:
    import time

    for stage in stages():
        t = time.time()
        stage.run(ctx)
        ctx.log(f"[{stage.__name__.rsplit('.', 1)[-1]}] done in {time.time() - t:.1f}s")
    return ctx
