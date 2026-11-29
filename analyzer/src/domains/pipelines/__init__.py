"""The analysis as a sequence of pipeline stages over one shared Context.

ingest  → git tree, commit log, remote          (git)
parse   → FileFacts per file, via language plugins, tags via framework plugins (cached per blob)
couple  → import edges (plugin resolvers) + co-change pairs → one weighted coupling graph
cluster → domains: Louvain communities on the coupling graph; folder modules from paths
detect  → candidates where domains and folders disagree (deterministic, ranked)
judge   → LLM verdict per candidate from the facts; a reviewer agent reads the code to confirm/revise/discard; top 5
annotate → code tour per top issue: the files with problem lines, the lines to highlight, a short LLM comment on each
drift   → each issue and the repository's layering at monthly snapshots, with HEAD's definitions; blame of the imports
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
    model: str = "claude-haiku-5-5"  # cheap model for bulk work (code tour comments)
    overview_model: str = "claude-sonnet-5-5"  # first-pass verdict of every candidate
    detail_model: str = ""  # model for the detailed analysis of the top issues; empty = same as model
    review: bool = True  # let a reviewer agent read the code to confirm, revise or discard the top candidates
    review_model: str = "claude-sonnet-5-5"
    offline: bool = False
    plugins: list[str] | None = None
    drift_months: int = 24  # monthly snapshots for the drift stage; 0 = no drift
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
    overflow: list[dict] = field(default_factory=list)  # consensus candidates past PER_KIND, reviewed if < TOP survive
    issues: list[dict] = field(default_factory=list)
    discarded: list[dict] = field(default_factory=list)  # candidates the reviewer discarded after reading the code
    llm_stats: dict = field(default_factory=dict)
    expand_stats: dict = field(default_factory=dict)  # counts from extended search when < TOP findings survived
    # drift
    drift: dict = field(default_factory=dict)
    out_path: Path | None = None


def stages():
    from . import annotate, cluster, couple, detect, drift, ingest, judge, parse, report

    return [ingest, parse, couple, cluster, detect, judge, annotate, drift, report]


STAGE_NAMES = ["ingest", "parse", "couple", "cluster", "detect", "judge", "annotate", "drift", "report"]


def run(ctx: Context, on_stage: Callable[[str], None] | None = None) -> Context:
    import time

    for stage in stages():
        if on_stage:
            on_stage(stage.__name__.rsplit(".", 1)[-1])
        t = time.time()
        stage.run(ctx)
        ctx.log(f"[{stage.__name__.rsplit('.', 1)[-1]}] done in {time.time() - t:.1f}s")
    return ctx
