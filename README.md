# codejudge: visualise and judge a codebase

CHECK24 challenge at hackaTUM 2026. For each repository the tool produces an interactive module map and a
quality report that opens with the issues to fix first. Every issue links to the part of the graph and the exact
lines of code behind it.

Deterministic analysis produces all facts and the ranking. An LLM is used only where code can't do the job: it
explains the top issues and writes a one-line purpose per module. Every quote it cites is checked verbatim against
the source.

See [PLAN.md](PLAN.md) for the full plan and the reasoning behind it.

## Quick start

```bash
cp .env.example .env            # add the team key; only needed for --llm
cd analyzer && uv sync
uv run codejudge clone artemis   # shallow clone with history since 2024-01-01 into work/artemis
uv run codejudge analyze artemis --llm
cd ../web && npm install && npm run dev   # open the printed URL
```

- `codejudge analyze <repo>`: deterministic analysis only. It takes about 20 s for Artemis and writes `out/<repo>/`.
- `--llm`: also judges the top 10 issues and describes the modules. Answers are cached in `cache/llm/`, so a rerun
  costs nothing and produces identical output.
- `--llm-offline`: uses cached answers only and never calls the API.
- `--llm-budget`: a hard cap in USD for new calls in one run (default 15).

## Pipeline

| Stage | What happens | Code |
|---|---|---|
| 1 Repository | Pinned commit. Git history over 12 months, with renames followed and merges, bots and bulk commits (more than 50 files) dropped. Per file: commits, authors, bug fixes, co-changes, AI-marked commits | `history.py` |
| 2 Parse | tree-sitter for Java and TypeScript: imports with line numbers, same-package type references, types, functions with cyclomatic complexity | `parse/` |
| 3 Model | file → package → module (regex rules per repo); foundation modules (used by at least 90% of the other modules) | `model.py` |
| 4 Analyze | Hotspots (churn × complexity), tangles (mutual module dependencies, module boundary violations, inverted layering, foundation → feature), hidden coupling (files that change together without a dependency) | `findings.py` |
| 5 Rank | Findings grouped into issues. **Pain** = commits in the window that touched the code you would change, weighted by severity. The top 10 holds at most 4 issues of one category | `rank.py` |
| 6 LLM judge | The top issues get facts plus targeted, line-numbered excerpts and return structured output: assessment, responsibilities (fixed list), root cause, fix, claims with verbatim quotes | `judge/` |
| 7 Explain | `meta.json`, `graph.json`, `issues.json`, `report.md`, plus `src/` copies of the evidence files | `report.py` |

The web app (`web/`, Vite + React + Cytoscape) reads `out/`:
- **Module map:** height follows instability, so stable modules are at the bottom; colour shows pain and size shows LOC.
- **Issue list and detail:** facts, evidence and the LLM assessment, all clickable into code.
- **Shareable links:** the URL hash identifies the repo, issue or module.

## Robustness check

```bash
uv run codejudge analyze artemis --llm --out /tmp/run2 && diff -rq ../out/artemis /tmp/run2 && echo identical
```

## Adding a repository

Create `repos/<name>.yaml` with the fields below. See [repos/artemis.yaml](repos/artemis.yaml) for an example.
- `url`
- `include` / `exclude` globs
- module regexes (group `name` = module, optional group `sub` = first sub-package)
- optionally `layers` and a `boundary` rule

Then run `codejudge clone <name>` and `codejudge analyze <name>`.
