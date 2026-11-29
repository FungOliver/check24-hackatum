# Domains: where the code's real domains and its folder structure disagree

Built for the CHECK24 challenge "Visualise and judge a codebase" at hackaTUM 2026.

The tool clusters the files of a repository into domains from how they actually depend on each other (import
statements and files that change together in git), compares those domains with the folder modules, and reports the
few places where the two disagree: files in the wrong module, one domain scattered over several modules, and modules
that import each other against their main direction. Everything up to a ranked list of candidates is deterministic.
An LLM then judges those candidates from the counted facts, and a reviewer agent reads the code at the analysed
commit to confirm, correct or discard each one, quoting lines that are checked against the real file. The page shows
the 5 highest-impact findings that survive, with a map of the codebase, the graph, the import lines and links to
the code on GitHub. How each stage extracts its result and what keeps the result stable:
[`docs/stability.md`](docs/stability.md).

## What a finding looks like

Shopware, commit `ec8b7141`, rank 1 in `web/public/domains-data/shopware.json` (issue `back-4`):

> **System uses generic XML helpers from Framework/App; other imports are intended** (likely violation; the
> reviewer read the code and narrowed the first pass's claim)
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

The detail view adds a per-class assessment (easy to move / needs refactoring / inherent to the design: here
`AppDefinition` is kept because apps own those records), a step plan with a checkable end state ("no file in System
imports ... XmlElement or ... XmlParserUtils"), the module and file graphs, every import line, and the commits whose
import lines are still there (git blame).

## How it works

One `Context` passes through nine stages (`analyzer/src/domains/pipelines/`, each stage's docstring has the
details). Only `judge` and `annotate` use an LLM, and neither decides what is a candidate or the order.

| Stage | What it does | LLM |
|---|---|---|
| `ingest` | git tree at HEAD, commit log of the history window (default 2 years, counted back from the HEAD commit's date), remote URL | no |
| `parse` | language plugins (Java, PHP, TypeScript, Python) read imports per file; framework plugins (Spring, Symfony/Shopware, Angular, NestJS, React, Django) tag wiring files such as configuration, DI and migrations. Only production code: tests, vendored, generated and example code are out of scope. Cached per git blob | no |
| `couple` | import edges plus co-change pairs (at least 3 shared commits; bot commits and commits touching more than 40 files skipped) into one weighted graph; edges of the most imported 1 % of files are damped so ubiquitous types do not glue every domain together | no |
| `cluster` | Louvain communities with a fixed seed (42) = domains; folder modules derived from paths, same-named folders of one language get unique names (`common/util`, `services/util`) | no |
| `detect` | candidates where domains and modules disagree: `misplaced`, `scattered`, `back`. Each carries its import sites (file, line, imported file). Run on the domains of 10 Louvain seeds; a candidate is kept when at least 6 of the 10 runs find it. Top 8 per kind, then all ranked by impact (see Actionability below) | no |
| `judge` | 1. first pass, Sonnet (`claude-sonnet-5-5`), every candidate, from the counted facts. 2. reviewer agent, Sonnet, every candidate, reads the code | yes |
| `annotate` | code tour per finding: the files with the problem lines and a short comment each (cheap model, `claude-haiku-5-5`) | yes |
| `drift` | each finding and the repository's layering at the last main-line commit of each of the last 24 months, with HEAD's module and domain definitions; git blame of the import lines | no |
| `report` | `web/public/domains-data/<repo>.json` and `index.json` for the page | no |

### What the LLM sees

- **First pass (Sonnet), all candidates.** Only the counted facts of one candidate: its kind and rule, the modules,
  and per direction the number of import statements, importing and imported files, and the imported classes with
  their counts. No code. It returns a verdict (`likely_violation` / `unclear` / `intended`), a title, a short
  explanation and a one-line fix. It filters nothing: its verdict is the claim the reviewer tests.
- **Reviewer (Sonnet), every candidate, highest impact first.** The same facts, the first-pass claim, the real import
  lines and up to two usage lines per imported class, plus three read-only tools over the git objects of the analysed
  commit (`read_file` at most 150 lines per call, `grep` at most 40 hits, `list_dir`; at most 8 turns). It must
  decide confirm / revise / discard with 2 to 6 quoted lines. Each quote is checked against the real line at that
  commit; a decision without any verified quote is marked unverified, and a candidate it judges "intended" (with
  verified quotes) is discarded.
- **Checks on every answer.** Classes and files the LLM names that are not in the facts (or in the reviewer's
  verified evidence) are dropped, so the page never shows a name that is not in the code. Prompts and schemas:
  `analyzer/src/domains/pipelines/judge.py`.

### Numbers from the generated data

Candidates found by `detect`, reviewed in code, discarded by the reviewer, and the LLM cost of the run of
2026-11-29 that produced the committed data (every answer new, except 14 of Artemis' first-pass answers, which an
earlier run that day had cached). Cost is computed by the client from token counts and list prices in
`analyzer/src/domains/llm.py`, because the proxy returns no cost. Code tour comments (Haiku) add at most $0.12.

| Repo | Source files | Candidates | Reviewed | Discarded | Shown | First pass (Sonnet) | Reviewer (Sonnet) |
|---|---|---|---|---|---|---|---|
| artemis | 7,416 | 24 | 24 | 12 | 5 | $0.08 (10 new calls) | $2.25 (64 calls) |
| shopware | 9,648 | 19 | 19 | 14 | 5 | $0.23 (19 calls) | $1.46 (43 calls) |
| keycloak | 6,302 | 23 | 23 | 19 | 4 | $0.25 (23 calls) | $1.74 (51 calls) |
| prestashop | 7,624 | 24 | 24 | 22 | 2 | $0.24 (24 calls) | $1.58 (51 calls) |
| backstage | 5,560 | 9 | 9 | 8 | 1 | $0.05 (9 calls) | $0.42 (22 calls) |
| n8n | 14,612 | 14 | 14 | 13 | 1 | $0.07 (14 calls) | $0.66 (34 calls) |
| turnierplaner | 133 | 7 | 7 | 7 | 0 | $0.04 (7 calls) | $0.33 (16 calls) |

The reviewer discards most of what it reads (95 of 120 candidates): the detectors are deliberately wide, and the
code read decides. A repository with few findings is not a failed run: on Backstage, n8n and Turnierplaner the
reviewer found the candidates' coupling intended. Discarded candidates and the reviewer's reason are kept in the
JSON (`discarded`) and listed on the page as a tooltip on "N more candidates discarded after reading the code".

## How it meets the judging criteria

- **Actionability.** At most 5 findings per repository, ordered by impact only: (files + changes) × share, where
  `files` are the files at either end of the offending imports, `changes` the commits that changed them in the
  history window, and `share` the fraction of imports that reach internal (not published API) classes
  (`Detector.impact` in `detect.py`). A big tangle in code people actually change comes first; each finding says why
  ("Why #1: 50 imports connect 57 files, which changed 126 times in 2 years" on Shopware). The verdict is a badge and does not
  change the order. "Intended" coupling is never shown. Each finding has a one-line fix; the detail adds a first file
  to change, steps and a checkable "done when".
- **Traceability.** Every number is a count of import statements in one direction, and each one is backed by its
  import sites (file, line). The detail view shows the module graph, the file graph and every import line, linked
  to `github.com/<repo>/blob/<sha>/<file>#L<line>`. The reviewer's quotes are verified against the analysed commit.
- **Understandability.** The page states each finding in one sentence with the direction that goes against the main
  one; the module graph shows the finding's modules and their most coupled neighbours. The LLM is prompted to
  write ASD-STE100 Simplified Technical English and to avoid internal metric names. "How it works" (`?page=how`)
  explains the method on the page.
- **Robustness.** Everything before `judge` is deterministic: separate processes give identical candidates, and the
  history window is anchored at the HEAD commit, so a rerun on another day reads the same input. The candidates come
  from a consensus over 10 Louvain seeds; between HEAD and 150 or 200 commits earlier, 4 of the top 5 stay on
  Keycloak and Shopware (3 of 5 with one seed). The order is impact only, never the LLM's verdict. LLM answers are
  cached by a hash of model, prompt and schema in `cache/domains/llm/` (committed), so a rerun on the same commit
  gives the same findings at no cost. Even without the cache, three independent runs agree on keep or discard for
  86 % of the candidates and always show shared findings in the same order; on Artemis, 4 of the 5 top findings
  appear in every run ([`docs/judge-stability.md`](docs/judge-stability.md)). Every measure and measurement:
  [`docs/stability.md`](docs/stability.md).
- **Efficiency.** The LLM does not search for problems: it only judges the at most 24 candidates the detectors
  produce, from facts computed without it, and reads only the code those candidates point to. The cheap model writes
  the code tour comments. `--budget` caps the spending of each model per run. The `drift` stage uses no LLM.

"The LLM sits on top of facts, not instead of them": a candidate the deterministic stages did not produce cannot
appear, and a claim that the code does not support is revised or discarded.

## Run it

Requirements: Python 3.13+ with [uv](https://docs.astral.sh/uv/), Node.js, git.

```bash
cp .env.example .env                       # set LLM_API_KEY to the team key (read from the repository root)
cd analyzer && uv sync && cd ..
cd web && npm install && npm run build && cd ..   # or `npm run build:compat` on a CPU without SSE4.1
cd analyzer && uv run domains serve        # http://127.0.0.1:8090 (opens /domains.html)
```

The page lists the analysed repositories. "New analysis" takes any public GitHub link: the server clones two years
of history into `work/<name>` and runs the pipeline, showing the current stage (LLM budget per analysis from the
page: `DOMAINS_BUDGET_USD`, default 3). `--host` and `--port` change the address.

"Ask about this issue" (on an issue page, and the "Ask" button in the code tour) opens a chat about that issue. The
model knows the issue's facts and review, and it reads the code at the analysed commit with the reviewer's read-only
tools. Its answer streams in, and its `path:line` references link to the tour or GitHub. It needs `domains serve` and
the clone in `work/<name>`. The model is `DOMAINS_CHAT_MODEL` (default `claude-sonnet-5-5`). All chats of one server
process share one budget, `DOMAINS_CHAT_BUDGET_USD` (default 5). Answers are not cached.

CLI, from `analyzer/`:

```bash
git clone --shallow-since=2024-11-29 https://github.com/shopware/shopware ../work/shopware
uv run domains run shopware                # writes web/public/domains-data/shopware.json and index.json
uv run domains run shopware --offline      # no LLM calls; cached answers are still used
uv run domains run myrepo --path /some/clone --budget 2 --no-review --drift-months 0
uv run domains plugins                     # list the language and framework plugins
uv run pytest tests/test_domains.py
```

Other `run` options: `--since` (history window, default `2.years` before the HEAD commit), `--overview-model`
(first pass), `--review-model`, `--model` (code tour), `--detail-model`, `--plugin` (repeatable). Without a key, only cached answers are used and uncached candidates stay unjudged.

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
hand with `uv run domains codedrift <name>`.

## Other tools in this repo

- **Code Quality Radar** (`analyzer/src/radar/`, `web/src/radar/`, `uv run radar ...`): an earlier dashboard that
  scores the structural quality of a monorepo unit by unit over time. Not the submission; its documentation moved to
  [`analyzer/src/radar/README.md`](analyzer/src/radar/README.md).
