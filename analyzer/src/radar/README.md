<!-- Moved from the repository README on 2026-11-29. Commands are run from the repository root unless stated otherwise. -->

# Code Quality Radar

A web dashboard that scores the **structural** quality of a large polyglot monorepo, unit by unit, and shows how those
scores move over time. One recursive **level** view runs at every zoom level: the repository is split into units
(services, frontends, libraries), each unit that is worth it is split into its parts (feature modules, layers, ...),
and so on, as deep as is meaningful. Every level is ranked, and every problem is counted once at the finest level and
rolled up through all levels above it. Built for the CHECK24 challenge at hackaTUM 2026.

## Run it

```bash
cp .env.example .env              # add the team key (LLM grouping and naming of units)
cd analyzer && uv sync && cd ..
cd web && npm install && npm run build:compat && cd ..   # or `npm run build` on a CPU with SSE4.1
scripts/radar-server.sh start     # http://localhost:8080  (stop | restart | status; log: radar-data/server.log)
```

Open the dashboard, pick a repository in the header or add one with **+ GitHub repo** (any public
`https://github.com/owner/repo`). Adding clones the full history and analyses the current commit first,
then about one commit per month across the whole range, then the rest (daily for the last 3 months, weekly before),
so the charts fill in progressively. Artemis is preloaded.

CLI (same engine, from `analyzer/`): `uv run radar add <github-url>`, `radar run <name> --path <clone>`,
`radar work <name>`, `radar rescore <name>`, `radar serve`. Settings: `RADAR_HISTORY_YEARS` (default 0 = full history),
`RADAR_LLM_BUDGET` (USD per server run, default 30), `RADAR_MODEL` (default `claude-opus-5-5`), `RADAR_PORT`.

**Pausing the code structure analysis** (snapshots, splits, LLM, rescores) for all repositories:
`uv run radar structure pause|resume`, `POST /api/structure {"paused": true}`, or the link in a repository's status
banner. Git history is still mined while paused, so the change coupling view works; queued jobs continue on resume.

**More history for an existing clone:** `uv run radar deepen <repo>` fetches the full history of a shallow clone
(or `--since YYYY-MM-DD`) and queues re-mining; no extra code structure snapshots are planned.

**Scope:** hidden folders and files (anything starting with a dot: `.github`, `.claude`, `.agents`, `.storybook`,
`.eslintrc.js` ...), vendored code and minified bundles are never analysed. After a scope rule changes,
`uv run radar prune <repo>` removes the files that are now out of scope from the stored snapshots and queues a rescore.

CI hook: `POST /api/r/<repo>/hooks/merge {"sha": "..."}` queues a merge commit ahead of any backfill work.

## What the LLM does (and does not)

Deterministic analysis produces every fact, edge, finding and score. The LLM only **splits a scope into units, names
the level and judges depth**: for one scope it gets the folder tree (counts, lines, languages), the candidate services
from build manifests and deployment files, a summary of the import graph between folders, where the scope sits in the
hierarchy, the previous split and human edits, never file contents. It returns the units (name, purpose, globs), a
label for the level ("Services", "Feature modules", "Layers", ...) and, per unit, whether a further split is
meaningful. It runs three times; the majority split is kept (its agreement is shown as confidence) and each unit's
depth decision is a majority of the three runs as well. Every answer is validated (each file in exactly one unit,
directory-prefix globs, unit-count bounds; out of bounds it is asked once more) and cached in `cache/radar-llm/`.

**When the LLM runs.** A structural trigger (a build or deployment file or a top folder added or removed, more than
10% of lines unassigned) re-asks it only if the current split no longer fits the files (more than 5% unassigned, or a
sizeable new service folder); otherwise the split is kept. The repository level is split with the first snapshot;
below it, only the twelve biggest scopes that are split further get an LLM split (`llm.refine_top`), the rest use the
folder structure. **Re-run LLM split** asks again for any level. An LLM split is never replaced by a folder split
when the LLM fails or the budget is used up.

**How deep.** For every unit, in this order: a human **stop here** / **go deeper** edit; the deterministic floor (less
than 8 KLOC of production code, fewer than 3 parts with at least 0.3 KLOC, or more than 4 levels deep: stop); the
ceiling (60 KLOC or more: split); the LLM's judgement; otherwise split from 20 KLOC. So the LLM only judges the middle
band. The table and the unit drawer show each decision with its source and reason. Thresholds are in
`analyzer/src/radar/views/level.yaml`.

## Using the dashboard

- **Header:** on the left the repository picker as the start of the path (repo › unit › part; ⌂ goes back to the top
  level; "+ Add GitHub repo…" is the last entry of the picker), in the centre the *Code structure / Teams & authors*
  switch, on the right the commit picker (latest, a date, or search by sha, message or author), the time range (last
  month, last year, full history, custom) and ⚙ settings. History is always shown with today's split applied to
  every past commit, so the lines stay comparable.
- **Problems | Graph** (main card, Problems first). *Problems* groups the problems between the units of the level by
  category (cycles, layer/rule violations, coupling, duplication, change coupling), shows which one dominates (a
  share bar of penalty points, one row per category with its kinds) and expands a category into its problems, with
  the edges or files involved and links into the code. *Graph* shows the dependency graph (size = KLOC, colour =
  score, edge style = type, red = inside a cycle, *cut* = cheapest edge to remove) next to the list of dependency
  problems (cycles, too many relationships, rule and layer violations): by default every affected unit is ringed in
  red; picking one problem highlights only its units and dependencies, optionally hiding all other edges.
- **Clicking a unit** in the graph or in *Problems over time* opens the same page: its own level if it is split
  further, otherwise its **unit page**, which shows only the *Problems* widget with that unit's problems (findings in
  its files and its problems with other units), with links into the code.
- **Problems over time** (relative or absolute, rank position or problem points; the highest rank = most problems, on top;
  every unit labelled, highlighted ones in colour, the worst highlighted by default; hover shows the commit, clicking
  the background jumps to that commit, clicking a line or label opens that unit; the legend's "other units" menu adds a highlight,
  clicking a coloured name removes it).
- **Change coupling** tab: a weighted graph between all code files for the last week, month or year before the
  selected commit, or all time (the whole history). Every commit adds 1 between each pair of files it touches. Left out: bot commits, commits with more
  than N code files (selectable 5–200, default 50) and, optionally, commits whose message starts like a refactoring
  (refactor, rename, move, migrate, clean up, bump, upgrade, reformat, lint ...); the info line lists what was left out.
  Test code is always ignored here (tests, test utilities, fixtures, mocks, benchmarks, test runner configs, e2e) as
  are generated code, tool configuration (`eslint.config.mjs`, `vite.config.ts`, lint rules ...) and hidden folders; in n8n tests are about half of all code files. File pairs are weighted by Jaccard similarity (shared commits / commits that touch
  either file; pairs need at least 2 shared commits to group), so a file that changes with everything is close to
  nothing in particular. Grouping is selectable: *average linkage* (merge the two groups whose file pairs are on
  average most similar, as long as that average reaches the threshold, so one strong pair cannot chain two large
  groups together; computed in the browser) or *Louvain* communities (dense inside, sparse outside; resolution slider,
  fixed seed; computed on the server: `GET /api/r/<repo>/cochange/louvain`);
  edges between nodes show the max, average or sum (switch) of the pair similarities across them, as width.
  The *activity* slider hides nodes changed in fewer commits than set (distinct commits touching any of the node's
  files, so a commit that changes several files of one group counts once). Clicking a node lists its files and the
  nodes it changes together with.
  All nodes are shown (fcose layout; names of single files appear when zooming in). It needs only the mined git
  history, so it also works while the code structure analysis is paused, and it counts any common source language
  (Rust, C/C++, Swift, ...), not just the five the structure analysis parses.
  Data: `GET /api/r/<repo>/cochange?period=week|month|year|all`; grouping and aggregation run in the browser.
- **Domain violations** tab: where the domains the change history shows and the folder structure disagree. It is
  built on the change-coupling graph, not on the import graph (`analyzer/src/radar/violations.py`):
  - *Window:* the newest 10 % of the human (non-bot) commits before the selected commit, at least 200. The filters
    are those of the change-coupling tab, with refactor-like commits skipped and at most 50 code files per commit.
  - *Domains:* Louvain communities on the Jaccard-weighted graph (pairs with ≥ 2 shared commits), tuned per
    repository. The activity threshold starts at 2 commits and rises until at most 1,500 files remain. The resolution
    is the one from a fixed list whose domain count (communities of ≥ 3 files) comes closest to one domain per
    20 active files, clamped to 4–80.
  - *Results on the repos here:* flask 3, microservices-demo 3, turnierplaner 9, keycloak 42, shopware 56, artemis 60,
    n8n 69 (activity ≥ 3) and rust 74 (activity ≥ 9).
  - *Folders:* the first meaningful directory of each path, split deeper when large (`domains.cluster.module_keys`).
  - *Candidates,* up to 8 per kind:
    - *misplaced files* live in one folder but change almost only with files of another folder, which dominates
      their domain;
    - a *scattered domain* is spread over three or more folders;
    - *entangled folders* belong to different domains but still change together in many commits.
  - *Verdicts:* an LLM (Opus, about $0.40 per repository and commit) judges each candidate from the counted facts and
    the subjects of the shared commits. Its answer is likely violation, unclear or intended, plus a title, an
    explanation and a fix. Answers are cached in `cache/domains/llm`.
  - *Detail view:* the files as a graph boxed by folder, with cross-folder links in red. It also lists the shared
    commits, the strongest file pairs and the files.
  - *Co-change + imports* (default; switch at the top right). The static imports of the commit at the window's end
    come from the `/web` language plugins (Java, TypeScript, Python, PHP; cached per blob in
    `cache/domains/facts.sqlite`). They are mixed into the graph between the active files as
    0.3 × import + 0.7 × Jaccard, and edges of hub files (the most imported 1 %) are damped by 1 / log2(2 + fan-in).
    The imports are also evidence for each candidate: *into internals*, *via public API*, *none*, or *unknown* when
    no parser covers the files (Rust, `.vue`). The rank is multiplied by 1, 0.6, 0.35 or 1. The LLM sees the import
    counts and examples.
  - *How the weights were chosen:* the window's commits were split at random into two halves. Domains were built on
    one half and scored on the other half's co-change graph with modularity (Q, higher = the domains predict
    future co-change). Stability between the two halves was measured with ARI. Results (Q A→B / Q B→A / ARI):

    | repo | co-change only | 0.6/0.4 like /web | **0.3/0.7** | 0.6/0.4 incl. import-only files |
    |---|---|---|---|---|
    | turnierplaner | .27 / .18 / .18 | .15 / .17 / .23 | **.30 / .31 / .57** | .29 / .42 / .54 (coverage .48) |
    | artemis | .65 / .67 / .30 | .56 / .54 / .36 | **.64 / .65 / .42** | .26 / .32 / .39 (coverage .88) |
    | keycloak | .69 / .74 / .50 | .70 / .75 / .52 | **.72 / .80 / .65** | .52 / .40 / .36 |
    | shopware | .67 / .69 / .77 | .70 / .69 / .82 | **.70 / .68 / .77** | .58 / .34 / .50 |
    | n8n | .68 / .69 / .35 | .57 / .59 / .54 | **.68 / .68 / .50** | .51 / .52 / .56 |

    With 0.3/0.7, the domains predict co-change as well as co-change alone or better, and they are clearly more stable.
    The /web weights (0.6/0.4) predict worse on artemis and n8n. Adding files that only have imports covers more code,
    but static structure then dominates and Q drops. Excluding imports into public APIs from the clustering made no
    difference.
  - *Effect on the verdicts* (likely violations of 24 candidates, before → after): artemis 8 → 13, keycloak 0 → 5,
    shopware 0 → 2, n8n 0 → 0. In n8n, the cross-package imports go into the published `@n8n/api-types`, so its
    candidates stay intended. Examples of new findings in keycloak: Infinispan cluster classes import the concrete
    JPA event store, and OIDC-specific code sits in a generic `util` folder.
  - *API:* `GET /api/r/<repo>/violations?snapshot=&llm=true&graph=hybrid|cochange`. Without `llm`, only cached verdicts are used. The page
    loads that fast version first, then asks for the missing verdicts.
- **Code structure / Teams & authors** tabs in the header. *Teams & authors* is a placeholder (TODO in
  `web/src/radar/PeopleView.tsx`) for an analysis on the team and author level.
- **⚙ Settings** (far right of the header) opens a popup with two tabs for the current level:
  **Discovered units** and **Scoring weights**.
- **Discovered units:** paths and purpose of each unit; rename, move a folder, add, merge, set kind/layer/purpose, add
  an explicit dependency (architect review), re-run the LLM split, edit history with revert, split versions with
  lineage (same / split / merge / new / retired).
- **Scoring weights:** category weights, k, language normalisation, forbidden-direction rules, and **calibration**:
  rank units the way engineers would, see Spearman's ρ against the current ranking and apply suggested weights (a
  deterministic hill-climb on ρ from the current weights, so a suggestion never agrees less than today's weights).
- Every edit needs an author and a reason, is versioned, can be reverted, and triggers a rescore of all history from
  stored facts (no re-scan). There is no access control between editors, as decided in the plan.

## How the plan maps to the code

| Plan | Code |
|---|---|
| View = scope + partitioner + edge extractors + analyser set + scoring config | one recursive `analyzer/src/radar/views/level.yaml` (`child: self`), stored versioned in `view_def`; scope = level path |
| Levels: depth judged per unit, floor/ceiling, human stop/deeper | `pipeline.depth_decision`, `pipeline.score_level`, override kinds `stop` / `deeper` |
| Snapshot scheduler: day (last 3 months), week (3–24 months), month (older), every merge | `history.plan_snapshots`, `pipeline.add_merge` |
| Extractors, analyse once per file | `extract.py`: lizard (complexity, all languages), tree-sitter imports (TS/JS, Python, Java/Kotlin, Go, PHP; C# by regex), contracts, manifests, duplication fingerprints |
| Content-hash cache, incremental history | git blob id is the cache key (`file_version`); a snapshot only extracts unseen blobs |
| File facts store | `db.py`: the plan's tables (`snapshot`, `file_version`, `snapshot_file`, `file_metric`, `file_edge`, `finding`, `view_def`, `partition`, `unit`, `unit_lineage`, `unit_score`) plus `override`, `audit`, `job`, `git_commit`, `git_change` |
| Edge types: import, build, API, messaging, shared DB, manual | `resolve.py`; heuristic edges carry a confidence; manual edges from `radar-edges.yaml` in the repo or `repos/<name>.edges.yaml` |
| Partitioner steps 1–3, majority of 3 LLM runs, cache by structural input | `partition.py` |
| Structural trigger, previous split as hint, human overrides, lineage (same/split/merge/new/retired) | `partition.ensure_partition`, `partition.lineage`, `override` table |
| Re-projection of history | every past commit is scored with today's split (`unit_score.mode` = `reprojected`) |
| Graph problems on one common graph: cycles (Tarjan SCC, cheapest cut), hubs, unstable foundations, forbidden directions, layer rules | `graph.py` |
| File-level problems C4–C8 | `findings.py` |
| Absolute / relative score, cross-unit split, roll-up, test and generated sub-scores, language normalisation | `scoring.py` |
| API + web dashboard, one View page | `api.py`, `web/radar.html`, `web/src/radar/` |
| Versioned, revertible edits with author and reason, no access control | `POST /api/override`, `/api/override/{id}/revert`, `PUT /api/config/{view}`, `/api/config/{view}/revert/{v}`, `audit` |

### Scoring

```
P_u = Σ_c w_c · s_{u,c}          absolute: penalty points
R_u = P_u / (KLOC_u + k)         relative: points per 1,000 normalised lines, k = 2
```

Severities are count-like (≈1 per typical instance). Cycles and change coupling are split equally across the units
involved; duplication is split between the two files' units; hubs, coupling and rule violations count fully against
their unit. A unit's score includes the graph problems of every level inside it (found once at the finest level and
rolled up through all levels above). Tests and
generated code are scored separately (a unit of test code only is scored entirely in its test sub-score). The highest rank (N of N) =
most structural debt, rank 1 = least.

## Status against the roadmap

| Phase | Software | Gate (needs people) |
|---|---|---|
| 0 Pilot setup | categories C1–C9 fixed in code; repo size is collected with every snapshot | agree pilots per language |
| 1 Analyser evaluation | polyglot layer: lizard + tree-sitter + own duplication fingerprints + own git mining; per-language resolvers | run the external candidates on pilots and fill the coverage matrix |
| 2 Core pipeline | done: scheduler, extractors, facts store, content-hash cache, job queue, multi-repo worker | |
| 3 Partitioning and graph | done: discovery (build files + LLM), five edge types + manual edges, cycles, validation, overrides, lineage | **architects confirm the graph** (manual edges and rules are in the UI) |
| 4 Scoring and calibration | done: weights, k, language factors, percentile thresholds, calibration against an expert ranking | engineers provide their rankings |
| 5 History and dashboard | done: progressive backfill, one recursive level view, GitHub links | CTO review, rollout |

## Deliberate differences from the plan

- **SQLite instead of Postgres** (`radar-data/<repo>.sqlite`): same tables, portable types, one file per repository.
- **Duplication** uses our own line-window fingerprints (polyglot, cached per file) instead of jscpd/PMD CPD.
- **Dead modules (C7)** are reported for TS/JS, Python and Java/Kotlin only; Go, PHP and C# resolve at package or
  namespace level, where "nothing imports this file" is not meaningful.
- **No lineage view.** The plan's optional toggle to show history with the split as it was at each commit was
  dropped; history is always re-projected onto today's split. Split versions and how units were split or merged
  are still listed under Settings → Discovered units.
- **Language line factors** (jvm 0.75, C# 0.8, Go 0.85, PHP 0.95, others 1.0) are placeholders until calibration.
- **No server-side refusal fallback**: the hackathon proxy rejects that beta; a refused or invalid LLM answer falls
  back to the deterministic split instead. Some proxy backends reject structured outputs; those calls are retried with
  plain JSON validated against the same schema.

## Capacity

Measured on this machine (4-core AMD Phenom II):

| Repo | Size | First snapshot | Later snapshots | Rescore |
|---|---|---|---|---|
| GoogleCloudPlatform/microservices-demo | 184 files in scope, 5 languages, 2,678 commits | 3 s | < 1 s each; 138 snapshots (2018–2026) in 16 s total | 138 snapshots in 2.5 s |
| ls1intum/Artemis (Java + TypeScript, modular monolith) | 12,557 files in scope, 3,620 commits in two years, 36 units (LLM) | 155 s incl. the LLM split | 27–92 s each (1–4k changed files between sampled commits) | ~10 s per snapshot |
| grafana/grafana (Go + TypeScript) | 20,619 files in scope, 2.9M lines (incl. tests and generated), 20,918 commits since 2025, 116 units, ~311k file edges | 166 s (4 workers) | 30–35 s each (300–400 changed files per day) | ~7 s per snapshot |

**Recursive levels on Artemis** (95 analysed commits, measured on this machine): a rescore of all history visits about
about 5,100 level scopes for all 183 sampled commits (~28 per commit) and takes 271 s, about 1.5 s per commit, against about 2.6 s for the earlier fixed two-level version. Moving to levels
cost no LLM calls for history (the existing splits still fit); labelling the root and refining the twelve biggest
scopes cost about $3.30 (36 calls). Artemis ends up with up to five levels, e.g. repository › webapp › course-lecture ›
course › manage.

The plan estimated 30–60 min for the first snapshot and 5–10 min for later ones at 2M lines; measured times are well
inside that. A full sampled backfill of ~220 snapshots at Grafana size is roughly 2 hours on this machine, and a
rescore of all of them about 25 minutes. The facts store is ~400 MB for Grafana, most of it duplication fingerprints
stored with each file version; moving them into their own table is the first thing to do if storage matters.
API responses on Grafana: view 1–4 s (unit graph built from file edges on request), series and meta < 0.1 s.

## Known limitations

- **"Stop here" lowers a unit's score.** Problems between a unit's parts (cycles, layer violations, hubs) only exist when
  the unit is split, so stopping a unit removes them from its score; file-level problems still count. Every stop is a
  versioned edit with author and reason and shows up in the unit's depth decision, so it cannot happen silently.
- The LLM keeps the names of the previous split where it can, so a folder fallback's catch-all unit ("other") can
  survive as a group name in a later LLM split; rename it (versioned) if it bothers.

- Units come from build files, the folder structure and the LLM. Without the LLM, a large app without inner build
  files is split by folders only (a unit above 20% of all lines and 20k lines is split along its folder structure).
- The facts store keeps duplication fingerprints with each file version (~400 MB for Grafana); moving them to their
  own table is the first step if storage matters.
- There is no login. The server listens on all interfaces (port 8080) so other machines on the network can open it;
  set `RADAR_HOST=127.0.0.1` to keep it local.
- `vite build` and `oxlint` need a CPU with SSE4.1 (WebAssembly SIMD). On older CPUs `npm run build:compat` builds
  the same dashboard with esbuild after `tsc -b` type-checks it.
