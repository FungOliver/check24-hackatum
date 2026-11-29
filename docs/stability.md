# How the findings are extracted, and what keeps them stable

The challenge asks: "Run it twice on the same repo, and the top findings stay (nearly) the same." This page lists,
stage by stage, how the `domains` pipeline gets from a git clone to the top 5 findings, every measure that keeps
that result stable, and what we measured. Code: `analyzer/src/domains/pipelines/`; every constant named here is
defined at the top of the stage's module.

## The pipeline in one paragraph

Deterministic stages turn the repository into facts: import statements between files, files that change together,
domains (clusters of coupled files) and folder modules. Detectors list the places where domains and folders
disagree, each with its import lines, and rank them by a deterministic impact score. Only then does an LLM look at
them: a first pass judges each candidate from its counted facts, and a reviewer agent reads the code at the analysed
commit for every candidate and confirms, corrects or discards it, quoting lines that are checked against the real
file. The page shows the 5 highest-impact candidates that survive. The LLM never decides what is a candidate or in
which order the findings are shown.

## Stage by stage

### 1. `ingest`: the commit and its history

Extracts the git tree at HEAD and the commits of the history window (`--since`, default 2 years).

- **The window is counted back from the HEAD commit's date, not from today** (`ingest.window_start`). The same
  commit analysed on another day reads exactly the same commits. Before, a rerun one week later changed 2 of
  Shopware's top 5, and every day changed the prompts, so the LLM cache missed.

### 2. `parse`: imports per file

Language plugins (Java, PHP, TypeScript, Python) read the import statements of each production file; framework
plugins tag wiring files (configuration, DI, migrations), which are never part of a finding.

- **Scope is fixed by path rules** (`core.in_scope`): tests, vendored, generated and example code are never read.
- **Results are cached per git blob**, so an unchanged file always gives the same facts.

### 3. `couple`: one weighted graph

Import edges plus co-change: two files changed together in at least `MIN_SHARED` (3) commits.

- **Noise in the history is removed:** bot commits, and commits touching more than `MAX_FILES` (40) source files
  (mass changes say nothing about which files belong together).
- **Hub files are damped:** edges of the most imported 1 % of files count `1 / log2(2 + fan-in)`, so a type such as
  `User` does not glue every domain together. One popular file therefore cannot flip the clustering.

### 4. `cluster`: domains and folder modules

Domains are Louvain communities on the graph (communities above `MAX_CLUSTER` = 400 files are split once more,
communities below `MIN_CLUSTER` = 5 files are not domains). Folder modules come from the paths: the first folder
that is neither a generic container (`src`, `services`, `common`, ...) nor a package root found in most paths
(`org/keycloak`); a module with more than 12 % of the files is split one level deeper (`Checkout/Cart`).

- **Louvain runs on integer labels of the sorted paths, with a fixed seed.** Python's per-process hash seed changes
  the iteration order of string sets; integer labels make the communities identical in every process.
- **Same-named folders get unique module names** (`cluster._qualify`). Keycloak has two unrelated `util` packages,
  `common/.../util` and `services/.../util`; as one module, the imports between them looked like a cycle that does
  not exist. Same-named folders of the same language are now named by the nearest folder that tells them apart
  (`common/util`, `services/util`). Same-named folders that each hold a different language stay one module: in
  Artemis, the Java `exam/` and the Angular `exam/` are the server and client side of one feature and cannot import
  each other.

### 5. `detect`: candidates, ranked by impact

Three kinds of candidate, each with its import sites (file, line, imported file):

- `misplaced`: files in module M coupled almost only to module D;
- `scattered`: one domain spread over three or more modules;
- `back`: two modules that import each other; the smaller direction, against the main one, is the issue.

Every number shown is a count of import statements in one direction, never an undirected or transitive count.

- **Consensus over 10 Louvain seeds** (`detect.SEEDS`, `detect.consensus`). Louvain's result depends on its seed and
  on how the files are numbered, so adding one file can reshuffle the domains. With one seed, 2 of the top 5 changed
  from one commit to the next, and changing only the seed changed results as much. The detectors now run on the
  clustering of each of 10 seeds; a candidate is kept only if at least `MIN_AGREE` (60 %) of the runs find it (same
  kind, file sets overlapping by at least `SAME_FILES`, Jaccard 0.5). The run that is the median by impact provides
  its data, so every number shown comes from one real run. `back` candidates do not depend on the seed and are found
  in every run. Costs 10-16 s per repository, no LLM.
- **One impact score orders all kinds** (`Detector.impact`):

  > impact = (files + changes) × share

  `files` are the distinct files at either end of the offending imports, `changes` the commits that changed those
  files in the history window, `share` the fraction of the imports that reach internal classes (an import of a
  published API, such as `api/`, `spi/`, `dto/` or `index.ts`, counts a quarter). In words: a big tangle in code
  people actually change comes first. It is computed from facts only, so it is the same on every run.
- **All ties are broken by sorted keys** (score, then title or path), never by dictionary or set order.

### 6. `judge`: the LLM on top of the facts

1. **First pass, every candidate** (`claude-sonnet-5-5`, `--overview-model`). The model gets only the counted facts
   of one candidate and returns a verdict (`likely_violation` / `unclear` / `intended`), title, explanation and fix.
2. **Reviewer agent, every candidate, highest impact first** (`claude-sonnet-5-5`, `--review-model`). It gets the
   facts, the first-pass claim, the real import lines and usage lines, and read-only tools over the git objects of
   the analysed commit (`read_file`, `grep`, `list_dir`; at most 8 turns). It must confirm, revise or discard with
   quoted lines.

Stability measures:

- **The first pass filters nothing.** It used to drop the candidates it called "intended" before any code was read.
  That verdict varied between fresh runs (on Shopware, one run dropped System → Framework/App, another kept it), and
  it hid some of the highest-impact candidates (Keycloak: 8 files in `server-spi-private` used by `protocol`). Now
  every candidate goes to the reviewer, and only a code-backed decision removes one.
- **The page order is impact only** (`judge.top`). It used to sort by verdict first; verdicts flipped between
  "unclear" and "likely violation" between fresh runs and moved findings up and down. The verdict is now only a
  badge.
- **Quotes are verified.** Each quote must match the real line at the analysed commit (`Tools.verify`); a decision
  without one verified quote counts as unverified and does not discard. Classes and files the LLM names that are not
  in the facts are dropped, so the page never shows a name that is not in the code.
- **Answers are cached** by a hash of model, system prompt, input and schema (and, for the agent, the tool names and
  turn limit) in `cache/domains/llm/`, committed. The same commit gives byte-identical findings at no cost.
- **Temperature cannot be set.** Claude Sonnet 5.5 and Haiku 5.5 return an error for a non-default `temperature`.
  The design therefore keeps the LLM away from what must be stable: the candidates and their order are
  deterministic, and the LLM only decides keep or discard, with evidence.

### 7. `annotate`, `drift`, `report`

`annotate` builds the code tour (cheap model, `--model`, one cached call per file). `drift` replays each finding at
monthly snapshots with HEAD's module and domain definitions; re-clustering old commits would relabel the domains
and look like drift. `report` writes the JSON; the repository map uses the largest folder modules and their
strongest links, sorted, so it does not depend on the LLM.

## What we measured

Keycloak and Shopware, on 2026-11-29. "Top 5 overlap" counts findings of the same kind whose files overlap by at
least half.

| Test | Result |
|---|---|
| Same commit, separate processes, `PYTHONHASHSEED` 1, 2 and 7 | Identical candidates (Keycloak 24/24, Shopware 23/23) |
| Same commit, rerun later | Identical input by construction (window anchored at the HEAD commit). Before: identical at +8 h and +24 h, Shopware top 5 at 3/5 after +1 week |
| HEAD vs 150 / 200 commits earlier, one seed (before) | Keycloak 3/5, 3/5; Shopware 3/5, 4/5; top 10: 5-8/10 |
| HEAD vs 150 / 200 commits earlier, 10-seed consensus (now) | **Keycloak 4/5, 4/5; Shopware 4/5, 4/5; top 10: 7-9/10** |
| `back` (module cycle) candidates over 200 commits | 8/8 kept in every comparison |
| Fresh LLM runs without cache, current judge (2 fresh runs + the committed run per repository) | Keep/discard of each candidate unanimous for 57 of 66 candidates. Findings in all three runs: Artemis 4 of 5, Shopware 3, Keycloak 1. Shared findings always in the same order |

The judge's stability is evaluated in detail, with the method, in [`judge-stability.md`](judge-stability.md): the
judge is consistent on 86 % of the candidates and on the order, and the remaining variation is limited to mixed
candidates (partly intended, partly misplaced), most of them on Keycloak, with a clear fix.

## Known limits

- The reviewer is an LLM: on a mixed candidate it can keep in one fresh run what it discards in another (9 of 66
  candidates, see [`judge-stability.md`](judge-stability.md)). The cache makes reruns of the same commit identical; a
  fresh run can differ on those cases.
- The confirm / revise label varies between fresh runs; keep vs discard is the stable signal.
- `misplaced` and `scattered` candidates still depend on the domains; the consensus keeps the ones most seeds agree
  on, but a domain that only some seeds form is dropped, even when it is a real finding.
- In the web app, "run it twice" on a repository already analysed returns the stored result. To rerun, use
  `uv run domains run <name>` (cached answers are reused; delete `cache/domains/llm/` for a fresh LLM run).

## How to reproduce

```bash
cd analyzer
uv run domains run keycloak            # uses the committed cache: the same findings as the committed JSON
uv run domains run keycloak --offline  # no LLM calls at all
uv run pytest tests/test_domains.py    # includes tests for the consensus, the module names and the ordering
```
