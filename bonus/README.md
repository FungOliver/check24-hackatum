# codedrift — Bonus Challenge: "Better or Worse After AI?"

Self-contained analyzer (`bonus/analyzer/`) and interactive Apple-style web viewer (`bonus/web/`) for the CHECK24 @ hackaTUM 2026 Bonus Challenge, comparing snapshots **before vs. after March 2025**.

## Quick start

```bash
cd bonus/analyzer
uv sync
uv run codedrift clone artemis         # clones into bonus/work/artemis (or reuses root work/ if present)
uv run codedrift analyze artemis       # deterministic analysis -> bonus/out/artemis/
# Optional: add --llm (requires LLM_API_KEY in bonus/.env or root .env)

cd ../web
npm install
npm run dev                            # open the printed URL
```

Analyze all configured repos (`artemis`, `backstage`, `keycloak`):

```bash
cd bonus/analyzer && uv run codedrift all
```

## Methodology

- **Paired equal windows:** Compares the last commit before `2025-03-01` against `HEAD` (or pinned `sha`), each using an equal 12-month history window, normalized per KLOC / per 100 KLOC / per 100 commits. Comparable-module boundary leaks and `api/` adoption share ensure adopting public API boundaries never looks like a false regression.
- **Provenance-aware drift ("Drift isn't automatically bad"):** Separates changes into `healthy` (broken cycles, fixed foundation leaks, adopted `api/` boundaries, clean modules), `restructuring` (pre-existing edges surfaced when monoliths split), `risky` (genuinely net-new cycles, leaks, or violations), and `neutral` (clean dependency growth), grouped into module-pair **Drift Stories**.
- **Forward rename tracking:** Walks `before..after` chronologically and cross-checks `git diff -M50%`, so renamed files stay tracked across restructurings.
- **Historical back-test:** Evaluates the pre-March-2025 top-10/20 hotspots against actual bugfix commits in the following 12 months (`precision@10`, `bugfix lift`, bugfix capture share, and exact hypergeometric p-value).
- **Time-matched & file-controlled AI risk:** Attributes AI commits via agent author accounts, `Co-authored-by`/`Generated-by` trailers, and explicit attribution lines (avoiding false positives on commits implementing AI features). Compares against **time-matched** unmarked commits from the same calendar span, plus **within-file** 30-day rework deltas on shared files with Wilson 95% confidence intervals and a 30-day right-censoring guard.

## Determinism check

```bash
cd bonus/analyzer
uv run codedrift analyze artemis --out ../out/artemis
uv run codedrift analyze artemis --out /tmp/codedrift_run2
diff -rq ../out/artemis /tmp/codedrift_run2 && echo "BYTE-IDENTICAL"
```

## In the main app (Domains page)

The Domains page (`web/domains.html`) shows this analysis as the **Code drift** tab of every analysed repository
(`?repo=<name>&page=codedrift`, code in `web/src/domains/codedrift/`). It runs only when that tab is opened and no
result exists yet: the page asks the analysis server (`cd analyzer && uv run domains serve`) to run it, shows the
progress, and loads `web/public/domains-data/codedrift/<name>/drift.json` when done. By hand:
`cd analyzer && uv run domains codedrift <name>`.

Repositories with a config in `bonus/repos/` use it; any other repository gets one derived from its paths (Java and
TypeScript production files, grouped into the Domains folder modules). The LLM verdict uses Haiku, with a $1 budget
per run (`DOMAINS_CODEDRIFT_BUDGET_USD`).
