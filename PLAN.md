# CHECK24 @ hackaTUM 2026: "Visualise and judge a codebase" (v2)

## Immediate next step: key hygiene (approved scope of this execution)
The user decided to keep the team API key out of git. Do only this now; nothing from the build plan below.
1. `.gitignore`: `.env`, `.venv/`, `__pycache__/`, `node_modules/`, `work/` (cloned target repos).
2. `.env.example` (committed):
   - `LLM_API_KEY=your-team-key`
   - `ANTHROPIC_BASE_URL=https://llm.hackatum.check24.de/api/v1/proxy/anthropic/auto`
   - a comment saying to set `ANTHROPIC_AUTH_TOKEN` to the same key.
3. `.env` (local only) with the real key, the same three entries as `.env.example`.
4. Copy this updated plan to `PLAN.md` (it adds the Bedrock and `usage.cost` notes).
5. Commit **only** `.gitignore`, `.env.example` and `PLAN.md`, then push to `origin/main`. The staged PDF stays uncommitted.

Checks before pushing:
- `git check-ignore -v .env` shows that `.env` is ignored;
- `git show --stat HEAD` lists only the 3 files;
- `git show HEAD | grep -c 'sk-'` returns 0.

## Context
CHECK24 merged 122 repos into 1 and now ships 65% more PRs, many of them AI-assisted. Nobody can tell whether the code is
getting better or worse. The challenge is to build a tool that **visualises** a codebase and **judges** its quality.

- **Repos:** `ls1intum/Artemis` plus 2 of our choice (at least 2 years old, 300k+ LOC excluding assets).
- **Deliverables per repo:** an interactive visualisation and a quality report.
- **Reference pipeline:** Repository → Parse → Model → Visualize → Analyze (deterministic) → LLM Judge → Explain.
  The key slide: *"The LLM sits on top of facts, not instead of them."*
- **Judging criteria:**
  - **Actionability:** the report opens with the top things to fix.
  - **Traceability:** clicking a finding lands on the graph and the exact code lines.
  - **Understandability:** a newcomer gets the module structure in minutes.
  - **Robustness:** two runs give the same top findings.
  - **Efficiency:** AI is used only where needed.
  - Their rule: "Two judge dimensions with real evidence beat nine with vague LLM text."
- **Bonus / tiebreaker:** compare snapshots from before and after March 2025 (drift, emerging hotspots, AI-generated risk; "drift isn't automatically bad").
- **LLM access:** 150 USD/day per team through the proxy, which passes through the native Anthropic and OpenAI APIs.
- **Decisions:** Python analyzer + static React/TS site · Anthropic SDK through the proxy · repos 2 and 3 are 1 Java + 1 TS · 4 people.

## Core idea (what v1 got wrong)
v1 was a broad catalogue: 6 metric types, 3 views, grades, the bonus. That is exactly the "nine vague dimensions" the organizers warn against.
It ranked findings with incomparable per-category percentiles, and it never checked whether a finding is *right*.

v2 rests on three ideas:
1. **Rank by developer pain.** Ugly code nobody touches doesn't matter. Every finding is weighted by how often people
   actually change the code involved, so findings of different kinds share one ranking.
2. **Issues, not warnings.** Related findings (a cycle, the layer violations and the hidden coupling between the same two modules) collapse into one
   **issue** with several pieces of evidence. The report shows about 10 issues.
3. **Prove the ranking means something.** Hand-calibrate the ranking with a CHECK24 mentor, then back-test it against history:
   did the hotspots we would have flagged in early 2025 attract the bug fixes afterwards?

## Scope cut line
**MVP** (demoable on all 3 repos by about hour 20):
- **Three finding types:**
  1. Hotspots
  2. Tangles: module cycles plus layer/boundary violations
  3. Hidden coupling: files that change together but have no static dependency
- **One main view:** a layered module map + the "fix first" issue list + a code panel, plus a Markdown report export.
- **LLM:** a one-line purpose per module and a judgment on each of the top issues.

**Stretch, in this order:**
1. bonus diff + back-test
2. Artemis client↔server REST links
3. DSM matrix
4. god-class cohesion
5. duplication (`jscpd`)

## Repo layout
```
analyzer/src/codejudge/
  cli.py · ingest.py · history.py         git, rename map, churn, co-change, bug-fix commits
  parse/java.py                           tree-sitter: imports + same-package type references
  parse/ts.py                             runs dependency-cruiser and loads its JSON
  model.py                                file → package → module; foundation modules; client/server pairing
  findings/{hotspots,tangles,cochange}.py
  rank.py · issues.py                     pain score, grouping into issues, stable IDs
  judge/{client,prompts,schema,cache,budget,grounding}.py
  report.py (JSON + Markdown) · diff.py (bonus)
repos/<name>.yaml     url, pinned SHA, ignore globs, module rule, layer order
schemas/*.json        frozen in hour 2 (contract between analyzer and site)
web/                  Vite + React + TS: ModuleMap (ELK layered), IssueList, CodePanel, Drift
out/<repo>/           precomputed outputs; the site deploys to GitHub Pages
.env (gitignored)     LLM_API_KEY; never committed, never in the frontend
.env.example          committed with a placeholder value; the real key is shared privately
```
- **Python libraries:** `tree-sitter`, `tree-sitter-language-pack`, `networkx`, `lizard`, `pydantic`, `anthropic`, `typer`.
- **Node:** `dependency-cruiser`, which resolves tsconfig paths, barrel files and `.vue` files, so we don't write our own TS resolver.
- **Web:** `cytoscape` + `cytoscape-elk` (layered, deterministic), `shiki`.

## Pipeline

### 1 · History (correctness matters here more than anywhere)
- **Pin the SHA per repo.** Measure all time windows back from the **pinned commit's date**, not the current date,
  or results drift from day to day and robustness breaks.
- **Track renames.** Use `git log -M --numstat` and build a map from old paths to current paths.
  Without it, every file moved in a package restructuring (Artemis has had large ones) shows no history.
- **Drop noisy commits** from churn and co-change counts:
  - merge commits;
  - bot commits (dependabot, renovate);
  - commits touching more than 50 files (formatting runs, mass moves, license headers).
- **Facts per file over 12 months:** commit count, author count, top-author share, and bug-fix commits
  (message matches `fix|bug|hotfix|regression` or `fixes #N`).

### 2 · Parse
- **Java (tree-sitter):**
  - import edges, each with its line number;
  - same-package edges, matching `type_identifier` nodes only against types that exist in that package, so common names don't create false edges.
- **TS:** dependency-cruiser JSON gives import edges with resolved paths. tree-sitter is only the fallback.
- **Complexity and function length:** `lizard` for both languages.

### 3 · Model
- Build the hierarchy file → package → module. The module rule comes from `repos/*.yaml` and should give about 10–40 modules.
- **Foundation modules:** a module that more than half of all modules depend on (e.g. core, shared) is tagged as foundation.
  It is drawn as a base band, and edges into it are hidden by default. This is the main defence against a hairball.
- **Layer order:** declared in yaml (e.g. web → service → repository → domain). Where nothing is declared, derive it from a topological sort of the module graph.
- **Full-stack repos:** pair server and client modules by feature name (Artemis: `programming` ↔ `app/programming`).

### 4 · Findings (three types)
- **Hotspot:**
  - definition: commit-count percentile × complexity percentile, at file and method level;
  - facts shown: bug-fix commits and author count.
- **Tangle:**
  - definition: each SCC in the module graph, plus every edge that runs against the layer order;
  - proposal: the minimal set of edges to cut, each with its exact import lines.
- **Hidden coupling:**
  - definition: two files changed together in at least 5 commits, with confidence of at least 50%;
  - filters: the files are in different modules, have no static dependency path, and are not a test↔source, i18n or config pair.

### 5 · Rank (one scale for all finding types)
- **Pain** = Σ commit counts over the files involved (last 12 months) × a severity factor per finding type.
  - Severity factors: complexity percentile for hotspots, number of edges to cut for tangles, co-change confidence for hidden coupling.
- **Grouping:** findings that share a module pair or an entity merge into one issue; the issue's pain is the sum of its findings'.
- **Variety:** the top 10 holds at most 4 issues of any one type.
- **Determinism:**
  - issue ID = hash(type + sorted entity IDs);
  - stable sort with ties broken by ID;
  - fixed seeds wherever randomness appears;
  - **the LLM never touches the ranking.**
- **No absolute letter grades** (they'd be arbitrary). Health is shown relative to the other two repos and to the pre-2025 snapshot.

### 6 · LLM (only for meaning that code can't compute)
- **Used for:**
  - (a) a one-line purpose per module, from file and type names plus README excerpts;
  - (b) issue judgments:
    - responsibilities from a **fixed taxonomy enum** (orchestration, persistence, validation, mapping, presentation, integration, auth, config);
    - a root cause and a refactoring suggestion;
  - (c) bonus: the intent behind the commits that caused drift, read from commit messages.
- **Not used for:** parsing, metrics, the graph, or the ranking. The report states this, along with the cost.
- **Grounding:**
  - code is sent with line numbers;
  - every claim must include a **verbatim quote**, which is string-matched against the cited range;
  - claims that fail are dropped, and passing claims get a "verified" mark in the UI.
- **Stability:** enums carry the meaning and free text is secondary. Responses are cached on disk under `hash(model + prompt + file SHAs)`.
- **Client:**
  - `anthropic.Anthropic(base_url="https://llm.hackatum.check24.de/api/v1/proxy/anthropic/auto")`, with the key passed as
    `ANTHROPIC_AUTH_TOKEN` (bearer auth);
  - `client.messages.parse(..., output_format=<Pydantic>)`;
  - model `claude-opus-5-5` with `output_config.effort` set to `high` for judgments and `low` for module lines;
  - `AsyncAnthropic` with about 8 concurrent requests;
  - the proxy sends Claude requests to **Amazon Bedrock** (seen in a test call), where server-side refusal fallbacks
    and probably the Batch API aren't available. Check `stop_reason`, and on a `refusal` skip that annotation;
  - the key was tested against the proxy with `claude-haiku-5-5`: HTTP 200.
- **Budget:**
  - `budget.py` adds up the `usage.cost` field (USD) that the proxy returns on every response, and aborts a run above $15;
  - a full run costs about $5–10;
  - **don't point coding agents at the team key.** The slides say to use personal plans for coding, otherwise the analysis budget drains.

### 7 · Visualize and report
- **Module map:**
  - ELK `layered` layout: entry points at the top, foundation modules at the bottom;
  - **edges that point upward or form cycles are red**, so violations are visible without reading anything;
  - a slider sets the minimum edge weight shown;
  - drill-down goes module → package → ego graph of files.
- **Issue click:** highlights the subgraph and opens CodePanel at the verified lines, plus a GitHub permalink at the pinned SHA.
- **`report.md` per repo**, which prints to PDF:
  - top 10 issues;
  - a module overview;
  - "How AI was used (calls, tokens, $)";
  - the robustness result.
- **Hosting:** precomputed `out/` deployed as a static site. Judges get a link, and the demo needs no network or LLM.

### Bonus: before/after March 2025
- **Snapshots:**
  - the last commit before 2025-03-01 vs the pinned HEAD;
  - an equal 12-month window ending at each;
  - metrics per KLOC, so growth alone doesn't look like decay.
- **Drift:**
  - compare module edges and cycles added or removed;
  - classify each change as healthy (cycle removed, aligned with the layer order) or risky (new cycle, edge running upward);
  - add the LLM's intent label from the commit messages (planned refactoring vs feature workaround).
- **Emerging hotspots:** issues in today's top 10 that were absent before.
- **Back-test:** do the top-10 hotspots from the old snapshot receive a disproportionate share of bug-fix commits afterwards?
  Report precision@10 against a random baseline. This one number makes the whole tool credible.
- **AI-risk indicators** (shown with sample sizes, labelled as indicators):
  - compare commits with AI markers (`Co-authored-by` Copilot/Claude/Cursor, agent bot authors) against unmarked commits from the same period;
  - measures: size, **rework within 30 days**, test lines added.

## Repo selection (hour 0–2, decided by rule)
- **Criteria:** `tokei` shows at least 300k code lines excluding assets; at least 2 years old; **visible AI-assisted commits after March 2025**
  (`git log --format='%an%n%b' | grep -iE 'copilot|claude|devin|cursor|codex'`), so the bonus has something to measure.
- **Java:** Keycloak (backup: ThingsBoard).
- **TS:** Backstage, or cal.com / n8n if either shows clearly more AI-agent commits. dependency-cruiser handles `.vue` files.

## Team (4 people) and timeline
- **A:** history (renames, filters, co-change, bug fixes) + bonus diff and back-test.
- **B:** parsers + model + the 3 finding types.
- **C:** site (ELK map, issue list, code panel, deploy).
- **D:** ranking, issues, LLM, grounding, report, pitch.

Checkpoints (the main branch always produces a working Artemis report from hour 12 onward):
- **h0–2:** check the repos, freeze the schemas, make mock data, **show a mock issue card to a CHECK24 mentor** and ask what they'd act on.
- **h8:** Artemis graph visible in the site.
- **h14:** **calibration.** Hand-review the Artemis top 20 with a mentor, mark false positives, tune the filters. Target: at most 2 false positives in the top 10.
- **h20:** MVP on all 3 repos, deployed. Feature freeze for the MVP. After this: bonus, polish, pitch.
- **Pitch:**
  1. One killer issue per repo that maintainers would agree with.
  2. Click-through to graph and code.
  3. A rerun with identical IDs.
  4. Back-test precision@10.
  5. $ spent.

## Main risks and mitigations
| Risk | Mitigation |
|---|---|
| Hotspots dominated by moved, generated or bulk-edited files | Rename map, ignore globs, 50-file commit filter, h14 calibration |
| Module map is a hairball | Foundation band, edge-weight slider, layered layout, 10–40 modules |
| LLM cites lines that don't support the claim | Verbatim quotes string-matched; failing claims dropped |
| "Nearly the same" top findings across runs | Windows anchored to the pinned date, seeds, stable sort, LLM outside the ranking |
| Integration surprise late in the event | Schemas frozen at h2, mock data, checkpoints, main always demoable |
| Live demo fails (network, budget) | Precomputed outputs on a static host |
| Budget drained by coding agents | Analysis-only key, budget guard, cache |

## Verification
- **Robustness:** clear the cache and run twice per repo. Issue IDs and order must be **100%** identical, because the deterministic part has no excuse for "nearly".
- **Grounding:** report the share of LLM claims that pass the quote check. Only verified claims are shown.
- **Calibration:** at most 2 false positives in the hand-reviewed top 10 per repo.
- **Back-test:** precision@10 above the random baseline (report it honestly either way).
- **Traceability:** a Playwright smoke test clicks each top-10 issue and checks that a highlighted subgraph and a non-empty code range appear.
- **Newcomer test:** someone outside the team explains the Artemis module structure from the map in under 5 minutes.
