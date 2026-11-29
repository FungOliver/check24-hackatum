# Domains: where the code's real domains and its folder structure disagree

Built for the CHECK24 challenge "Visualise and judge a codebase" at hackaTUM 2026.

```bash
scripts/start.sh            # backend + frontend: open http://localhost:5173/domains.html
scripts/start.sh restart    # or stop | status; logs in .run/
```

Needs uv, Node.js and git; the first start installs the dependencies. Copy `.env.example` to `.env` and set
`LLM_API_KEY` for new analyses (the committed reports work without it). Details: [Run it](#run-it).

The tool finds the few places in a large repository where the code's real structure and its folder structure
disagree, ranks them by how much they cost, and has an AI reviewer check each one in the code before it is shown.

It builds a weighted graph of the repository from two sources: the **static imports** between files, and the files
that **change together in git**. **Louvain community detection** on that graph gives the domains, the groups of files
that really belong together. Deterministic detectors compare the domains with the modules declared by the folders
and build files, and list the disagreements, each backed by its import lines. An **AI review loop** then reads the
code at the analysed commit for each candidate and confirms, corrects or discards it, quoting lines that are
checked against the real file. The page shows the 5 highest-impact findings that survive, each with a fix plan, the
graph, a guided code tour, a chat, and the history of the problem.

"The LLM sits on top of facts, not instead of them": the LLM never decides what is a candidate or in which order the
findings are shown, and every claim it makes must be backed by code.

## Features at a glance

**Analysis (deterministic, no LLM)**
- **A weighted coupling graph** from static imports (language plugins for Java, PHP, TypeScript/JavaScript and
  Python) and git co-change over the last 2 years, with hub files damped so ubiquitous types do not glue everything
  together.
- **Domains from Louvain community detection**, run with 10 seeds; only what most seeds agree on is kept.
- **Modules from the build files** (`package.json` workspaces, Maven `pom.xml`, Gradle subprojects, PHP
  `#[Package]` attributes) or from the folder structure, with unique names for same-named folders.
- **Three detectors**: misplaced files, domains scattered over several modules, and modules that import each other
  against their main direction.
- **One impact score** for all findings: a big tangle in code that people actually change comes first.
- **History**: each finding replayed at monthly snapshots over 2 years (growing, shrinking, new), plus git blame of
  the import lines.

**AI review loop (LLM)**
- **A reviewer agent with read-only tools** (`read_file`, `grep`, `list_dir` over the git objects of the analysed
  commit) tests every candidate as a hypothesis and decides confirm, revise or discard.
- **Verified evidence**: 2-6 quoted lines per decision, each checked against the real line; names that are not in
  the code are dropped.
- **Narrowing**: when only some imported classes are a problem, the finding is rewritten to name only those, and
  its impact is recomputed over them.
- **Branch-and-bound**: review stops as soon as no unreviewed candidate can beat the 5th surviving finding.
- **Extended search**: if fewer than 5 findings survive, the search widens (more candidates, finer domains), with
  the same review bar.
- **A fix plan per finding**: per-class assessment (easy to move, needs refactoring, inherent to the design), the
  first file to change, the steps and a checkable "done when".

**Web page**
- **Ranked findings** with the reason for their rank ("Why #1: ..."), verdict badges and checked evidence.
- **Graphs**: the module graph and the file graph of each finding, with the problem direction highlighted.
- **Code tour**: steps through the problem lines file by file, each with a short comment.
- **"Ask about this issue"**: a chat that knows the finding and reads the code to answer.
- **New analysis** of any public GitHub repository from its link, with a choice of model (Haiku, Sonnet, Opus).
- **"Code drift" tab** for the bonus challenge: the repository before and after March 2025.
- **"How it works"** page (`?page=how`) that explains the method step by step.

## What a finding looks like

Shopware, commit `ec8b7141`, rank 1 in `web/public/domains-data/shopware.json` (issue `back-4`):

> **System uses generic XML helpers from Framework/App; other imports are intended** (likely violation; the
> reviewer read the code and narrowed the claim to the classes that are really misplaced)
>
> System → Framework/App: 50 imports of 27 files (AppEntity, XmlElement, AppDefinition, ...) from 30 files. The main
> direction, Framework/App → System, has 52 imports from 27 files.
>
> Why #1: 50 imports connect 57 files, which changed 126 times in 2 years; 94% reach internal classes.
>
> Fix: Move XmlElement and XmlParserUtils to a shared Framework XML namespace, and keep the other imports.
>
> Evidence checked against the code (2 of 5 quotes):
> - `src/Core/System/CustomEntity/Xml/Entities.php:12` `class Entities extends XmlElement`
> - `src/Core/System/CustomEntity/Xml/Field/Field.php:39` `$values = XmlParserUtils::parseAttributes($element);`
>
> Trend: growing, 32 imports two years ago, 50 now.

The detail view adds the per-class assessment (here `AppDefinition` is kept, because apps own those records), the
step plan with a checkable end state ("no file in System imports ... XmlElement or ... XmlParserUtils"), the module
and file graphs, every import line, the code tour, the chat, and the commits whose import lines are still there.

## How it works

One `Context` passes through nine stages (`analyzer/src/domains/pipelines/`; each stage's docstring has the
details). Only `judge` and `annotate` use an LLM, and neither decides what is a candidate or the order.

```
 git clone
    │
 ingest ── parse ── couple ──────────── cluster ─────────── detect ──────────── judge ───────── annotate ── drift ── report
  tree,    imports  weighted graph:     Louvain domains     3 detectors,        AI review       code tour   monthly    JSON
  commits  per file static imports +    (10 seeds),         10-seed consensus,  loop: read      comments    history,   for the
                    git co-change       modules from        impact ranking      code, confirm/              blame      page
                                        build files/folders                     revise/discard
 └──────────────────────── deterministic ────────────────────────────────────┘ └──── LLM ─────┘
```

### 1. The weighted graph: static imports + git history (`parse`, `couple`)

- **Static imports.** Language plugins read the import statements of every production file (tests, vendored,
  generated and example code are out of scope) and resolve them to files. Framework plugins (Spring,
  Symfony/Shopware, Angular, NestJS, React, Django) tag wiring files such as configuration, DI and migrations, which
  never become findings. Results are cached per git blob.
- **Git co-change.** Two files that changed together in at least 3 commits of the last 2 years are linked; strength
  = shared commits / commits of the less active file. Bot commits and mass changes (more than 40 source files) are
  skipped. The window ends at the HEAD commit, not today, so the same commit always reads the same history.
- **One graph.** Edge weight = 0.6 × import + 0.4 × co-change. Edges of the most imported 1 % of files are damped by
  `1 / log2(2 + fan-in)`, so a type such as `User` does not glue every domain together.
- **Reach.** The detectors use the same graph without imports into a published API (`api/`, `spi/`, `dto/`,
  `index.ts`, package imports): using another module's public API is coupling by design, reaching into its
  internals is not.

### 2. Domains and modules (`cluster`)

- **Domains: Louvain community detection** on the weighted graph. Communities above 400 files are split once more;
  communities below 5 files are not domains. Louvain runs on integer labels of the sorted paths with a fixed seed,
  so the result does not depend on Python's hash seed.
- **Modules: what the code declares as its parts.** Build files define them when present (`package.json` workspaces,
  Maven `pom.xml` modules, Gradle subprojects, PHP `#[Package('...')]` attributes as in Shopware). Otherwise the
  folders do: the first folder that is neither a generic container (`src`, `services`, ...) nor a package root found
  in most paths (`org/keycloak`); a module with more than 12 % of the files is split one level deeper
  (`Checkout/Cart`).
- **Unique names.** Two unrelated same-language folders with the same name (Keycloak's `common/.../util` and
  `services/.../util`) become `common/util` and `services/util`, so imports between them are not mistaken for a
  cycle. Same-named folders of different languages (Artemis' Java and Angular `exam/`) stay one feature module.

### 3. Candidates and their ranking (`detect`)

Three detectors, each candidate carrying its import sites (file, line, imported file):

| Kind | Rule |
|---|---|
| `misplaced` | files in module M whose coupling goes at least 60 % to module D, which dominates their domain, and at most 20 % to M |
| `scattered` | one domain spread over three or more modules, each holding at least 10 % of its files |
| `back` | two modules of different domains that import each other; the smaller direction (at least 3 imports), against the main one, is the issue |

- **Every number is a count of import statements in one direction**, never an undirected or transitive count.
- **Consensus over 10 Louvain seeds.** Louvain's result depends on its seed and on how files are numbered, so the
  detectors run on the domains of 10 seeds and keep a candidate only if at least 6 runs find it. This raised the
  share of the top 5 that survives 150-200 new commits from 3 of 5 to 4 of 5.
- **Impact ranking.** One score for all kinds:

  > impact = (files + changes) × share

  `files` are the files at either end of the offending imports, `changes` the commits that changed them in the
  history window, `share` the fraction of imports that reach internal classes (an import of a published API counts
  a quarter). At most 8 candidates per kind enter the review; the rest are kept for the extended search.

### 4. The AI review loop (`judge`)

The reviewer agent (`claude-sonnet-5-5` by default) gets one candidate at a time: its counted facts, the real
import lines and the lines where each imported class is used, and three read-only tools over the git objects of the
analysed commit: `read_file` (at most 150 lines per call), `grep` (at most 40 hits) and `list_dir`, for at most 8
turns.

```
 candidates, highest impact first
        │
        ▼
 ┌─ reviewer agent ───────────────────────────────────────────┐
 │  read the importing files and the imported classes         │
 │  grep how each class is used, look at neighbouring files   │
 │  assess each class: easy to move / needs refactoring /     │
 │                     inherent to the design                 │
 │  decide: confirm · revise (narrow) · discard               │
 │  quote 2-6 lines that decide it                            │
 └────────────────────────────────────────────────────────────┘
        │
        ▼
 checks: every quote must match the real line at the commit; names not in the facts or the
         verified evidence are dropped; a decision without a verified quote does not count
        │
        ▼
 revise → impact recomputed over the classes that are really misplaced
 discard → kept in the report with its reason ("N more candidates discarded after reading the code")
        │
        ▼
 stop when 5 findings survive and no unreviewed candidate can beat the 5th (branch-and-bound);
 fewer than 5 → extended search: the overflow candidates, then finer domains and smaller back-leaks
```

- **The candidate is a hypothesis, not a conclusion.** The prompt says that many candidates turn out to be
  intended layering, and gives an explicit rule for mixed cases: confirm when every assessed class is a real
  violation, revise when at least one is (and name only those), discard only when every class is inherent to the
  design.
- **The output is a full fix plan**: a title, a short explanation, a one-line fix, the per-class assessment, the
  first file to change, the steps, a checkable "done when", why it is worth it and caveats.
- **The page order stays deterministic.** The findings are ordered by impact; the verdict ("likely violation",
  "unclear") is only a badge.
- **Fallback.** With `--no-review`, or if a review fails, a facts-only judge (no code) writes the verdict and plan.

### 5. Code tour, history, report (`annotate`, `drift`, `report`)

- **Code tour** (`annotate`): for each finding, the files with problem lines, in order: the reviewer's quoted files,
  the plan's first file, then every importing file. A cheap model (`claude-haiku-5-5`, one cached call per file)
  decides which import and use lines are part of the problem and writes a one-line comment on them; the page steps
  through them.
- **History** (`drift`): each finding's import count at the last main-line commit of each of the last 24 months,
  with today's modules and domains applied to every snapshot (re-clustering old commits would relabel domains and
  look like drift), renames followed with `git diff -M`. Status: new, growing, shrinking or stable. Plus git blame of
  the import lines, and repository-wide: the share of imports against the main direction, and cycles resolved.
- **Report** (`report`): `web/public/domains-data/<repo>.json` with the findings, the discarded candidates and their
  reasons, the module and file graphs, the tour and the history.

### 6. The page and the chat

- **Repository page**: the ranked findings, each with its summary, "Why #N", verdict, "checked in code" badge, fix
  and trend.
- **Issue page**: the module graph and file graph, every import line linked to
  `github.com/<repo>/blob/<sha>/<file>#L<line>`, the fix plan, the history and the code tour.
- **"Ask about this issue"**: a chat about one finding. The model knows the finding's facts and review, and reads
  the code at the analysed commit with the reviewer's read-only tools; its `path:line` references link into the tour
  or GitHub. Answers stream in and are not cached.

## Stability and evaluation

- **Deterministic up to the candidates**: separate processes give identical candidates, and the history window is
  anchored at the HEAD commit, so a rerun on another day reads the same input.
- **Stable over time**: with the 10-seed consensus, 4 of the top 5 candidates stay between HEAD and 150 or 200
  commits earlier on Keycloak and Shopware (3 of 5 with one seed).
- **Stable LLM decisions**: three independent runs with no cache agreed on keep or discard for 86 % of the
  candidates and always showed shared findings in the same order; on Artemis, 4 of the 5 top findings appeared in
  every run. Measured with the judge of commit `0783924`; the explicit rule for mixed cases was added afterwards.
- **Cached**: LLM answers are cached by a hash of model, prompt and schema in `cache/domains/llm/` (committed), so a
  rerun of the same commit gives the same findings at no cost.

Every measure, measurement and how to reproduce it: [`docs/stability.md`](docs/stability.md) and
[`docs/judge-stability.md`](docs/judge-stability.md).

## How it meets the judging criteria

- **Actionability.** At most 5 findings per repository, ordered by impact, each saying why it ranks where it does,
  with a one-line fix and a full plan with a checkable "done when". Intended coupling is never shown.
- **Traceability.** Every number is a count of import statements, backed by its import sites. Every finding links to
  its module graph, file graph, import lines on GitHub, verified evidence quotes and a code tour of the problem
  lines.
- **Understandability.** One sentence per finding with the direction that goes against the main one; graphs of the
  finding's modules and their neighbours; the "How it works" page; a chat that answers questions about the finding.
  The LLM writes ASD-STE100 Simplified Technical English without internal metric names.
- **Robustness.** Deterministic candidates and order, a 10-seed consensus, a history window anchored at the commit,
  verified evidence and a committed cache; measured in [`docs/stability.md`](docs/stability.md).
- **Efficiency.** The LLM does not search for problems: it reviews only the candidates the detectors produce, reads
  only the code they point to, and stops as soon as the top 5 is decided. The cheap model writes the tour comments.
  `--budget` caps the spending of each model per run; the history uses no LLM.

### Numbers from the generated data

The committed reports were produced on 2026-11-29 with the judge of commit `0783924`, which ran a facts-only first
pass and then reviewed every candidate. The current judge reviews directly and stops early (branch-and-bound), so it
reads fewer candidates per run. Cost is computed by the client from token counts and list prices in
`analyzer/src/domains/llm.py`, because the proxy returns no cost.

| Repo | Source files | Candidates | Reviewed | Discarded | Shown | First pass (Sonnet) | Reviewer (Sonnet) |
|---|---|---|---|---|---|---|---|
| artemis | 7,416 | 24 | 24 | 12 | 5 | $0.08 (10 new calls) | $2.25 (64 calls) |
| shopware | 9,648 | 19 | 19 | 14 | 5 | $0.23 (19 calls) | $1.46 (43 calls) |
| keycloak | 6,302 | 23 | 23 | 19 | 4 | $0.25 (23 calls) | $1.74 (51 calls) |
| prestashop | 7,624 | 24 | 24 | 22 | 2 | $0.24 (24 calls) | $1.58 (51 calls) |
| backstage | 5,560 | 9 | 9 | 8 | 1 | $0.05 (9 calls) | $0.42 (22 calls) |
| n8n | 14,612 | 14 | 14 | 13 | 1 | $0.07 (14 calls) | $0.66 (34 calls) |
| turnierplaner | 133 | 7 | 7 | 7 | 0 | $0.04 (7 calls) | $0.33 (16 calls) |

The reviewer discards most of what it reads (95 of 120 candidates): the detectors are deliberately wide, and reading
the code decides. A repository with few findings is not a failed run: on Backstage, n8n and Turnierplaner the
reviewer found the candidates' coupling intended. Discarded candidates and the reviewer's reasons are kept in the
JSON (`discarded`) and listed on the page.

## Run it

Requirements: Python 3.13+ with [uv](https://docs.astral.sh/uv/), Node.js, git.

```bash
cp .env.example .env                       # set LLM_API_KEY to the team key (read from the repository root)
cd analyzer && uv sync && cd ..
cd web && npm install && npm run build && cd ..   # or `npm run build:compat` on a CPU without SSE4.1
cd analyzer && uv run domains serve        # http://127.0.0.1:8090 (opens /domains.html)
```

The page lists the analysed repositories. "New analysis" takes any public GitHub link and a model (Haiku, Sonnet or
Opus): the server clones two years of history into `work/<name>` and runs the pipeline, showing the current stage
(LLM budget per analysis: `DOMAINS_BUDGET_USD`, default 3). `--host` and `--port` change the address.

The chat needs `domains serve` and the clone in `work/<name>`. Its model is `DOMAINS_CHAT_MODEL` (default
`claude-sonnet-5-5`); all chats of one server process share one budget, `DOMAINS_CHAT_BUDGET_USD` (default 5).

CLI, from `analyzer/`:

```bash
git clone --shallow-since=2024-11-29 https://github.com/shopware/shopware ../work/shopware
uv run domains run shopware                # writes web/public/domains-data/shopware.json and index.json
uv run domains run shopware --offline      # no LLM calls; cached answers are still used
uv run domains run myrepo --path /some/clone --budget 2 --no-review --drift-months 0
uv run domains tour shopware               # add code tours to an existing report
uv run domains codedrift shopware          # before/after comparison for the "Code drift" tab
uv run domains plugins                     # list the language and framework plugins
uv run pytest tests/test_domains.py
```

Other `run` options: `--since` (history window, default `2.years` before the HEAD commit), `--review-model`,
`--overview-model` (facts-only judge, used with `--no-review` or when a review fails), `--model` (code tour),
`--detail-model`, `--plugin` (repeatable). Without a key, only cached answers are used.

Frontend development: `cd web && npm run dev`, then open `/domains.html` on the printed address. Vite proxies
`/api/domains` to `domains serve` on port 8090.

Further plugins can be added from any installed package through the `domains.plugins` entry point group
(`analyzer/src/domains/plugins/__init__.py`).

## Repositories analysed

| Repo | Commit | Languages (source files) | Domains | Modules | Findings shown |
|---|---|---|---|---|---|
| [ls1intum/Artemis](https://github.com/ls1intum/Artemis) | `d8fc4519` (2026-11-27) | Java 4,323, TypeScript 3,029, Python 64 | 86 | 54 | 5 |
| [shopware/shopware](https://github.com/shopware/shopware) | `ec8b7141` (2026-11-28) | PHP 7,453, TypeScript 2,195 | 127 | 98 | 5 |
| [keycloak/keycloak](https://github.com/keycloak/keycloak) | `94ec569e` (2026-11-27) | Java 5,435, TypeScript 866, Python 1 | 90 | 99 | 4 |
| [prestashop/prestashop](https://github.com/prestashop/prestashop) | `10f52f09` (2026-11-27) | PHP 6,732, TypeScript 892 | 86 | 301 | 2 |
| [backstage/backstage](https://github.com/backstage/backstage) | `3e7b88dd` (2026-11-27) | TypeScript 5,560 | 54 | 260 | 1 |
| [n8n-io/n8n](https://github.com/n8n-io/n8n) | `5de543b0` (2026-11-28) | TypeScript 14,543, Python 69 | 330 | 438 | 1 |
| [jonastahl/Turnierplaner](https://github.com/jonastahl/Turnierplaner) | `9021811d` (2026-07-17) | Java 92, TypeScript 41 | 7 | 18 | 0 |

## Bonus challenge: better or worse after AI?

`bonus/` (codedrift) compares each repository before and after March 2025 with equal 12-month windows: dependency
cycles, boundary leaks and API adoption per KLOC, back-tested against later bugfix commits, and the rework of
AI-attributed commits against time-matched others. See [`bonus/README.md`](bonus/README.md). In the main page it is
the "Code drift" tab of each repository (`?repo=<name>&page=codedrift`), run on request by `domains serve` or by
hand with `uv run domains codedrift <name>` (`--cutoff` changes the date).

## Documents

- [`docs/stability.md`](docs/stability.md): how each stage extracts its result and what keeps it stable.
- [`docs/judge-stability.md`](docs/judge-stability.md): how stable the LLM judge is, and how we evaluated it.
- [`docs/domains-3min-pitch.pdf`](docs/domains-3min-pitch.pdf) and
  [`docs/domains-technical-pitch.pdf`](docs/domains-technical-pitch.pdf): the pitch slides.

## Other tools in this repo

- **Code Quality Radar** (`analyzer/src/radar/`, `web/src/radar/`, `uv run radar ...`): an earlier dashboard that
  scores the structural quality of a monorepo unit by unit over time. Not the submission; its documentation is in
  [`analyzer/src/radar/README.md`](analyzer/src/radar/README.md).
