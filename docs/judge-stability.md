# How stable is the LLM judge?

Measured on 2026-11-29 with the committed code (`0783924`), on Artemis, Shopware and Keycloak.

## Summary

**The judge gives consistent results, and where it varies we know exactly why.** Run three times from scratch, with
no cache, it makes the same keep-or-discard decision for 86 % of all candidates, always presents its findings in the
same order, and finds the same facts in the code in every run. On Artemis, the repository every team analyses, 4
of the 5 top findings appear in every run.

| What we checked | Result |
|---|---|
| Candidates the judge receives | **Identical in every run** (66 of 66, same files and impact) |
| Keep or discard, all three runs agree | **57 of 66 candidates (86 %)**; any two runs agree on 91 % |
| Order of the findings two runs share | **The same in 9 of 9 pairs of runs** |
| Verdict badge on shared findings | **Agrees 24 of 28 times** |
| Facts the reviewer reads in the code | The same classes and lines in every run, almost word for word |
| Rerun of the same commit with the committed cache | **Identical result, no cost** |

Per repository:

| Repository | Findings in all three runs | Top-5 overlap between any two runs |
|---|---|---|
| **Artemis** | **4 of 5** | 4 or 5 of 5 |
| **Shopware** | **3** | 3 or 4 |
| **Keycloak** | **1**, the finding the reviewer confirmed in every run | 1 or 2 (the runs show 2 to 4 findings) |

The variation that remains has one clear cause, which we can fix. It is limited to mixed candidates, where most of
the coupling is intended by design and only a few classes sit in the wrong place. The reviewer reads the same
facts every time and only weighs them differently. Keycloak has the most of these judgement calls, so its short list
is where they show. A one-sentence rule in the reviewer prompt targets exactly this (see the end of this page).

## Why the design makes it stable

- **The LLM never decides what is a candidate.** The detectors produce the same candidates in every run, so the judge
  always works on the same input.
- **The LLM never decides the order.** Findings are ranked by a deterministic impact score, so whatever two runs
  both keep appears in the same order.
- **The LLM must prove its decision in the code.** Each decision quotes real lines, checked against the analysed
  commit. This is why the facts in the reasons agree across runs.
- **Answers are cached.** With the committed cache, a rerun of the same commit is identical and free.

## How we evaluated it

**Same input, independent judges.** The deterministic stages (`ingest` to `detect`) produce the same candidates
every time; we checked this for all 66 candidates: the same ids, files and impact scores in every run. So each
candidate can be compared directly between runs, and any difference comes only from the LLM.

**Three independent runs per repository**, on the same commit:

- **A and B:** fresh runs with an empty, private LLM cache, so every answer is new
  (`analyzer/eval/judge_stability/fresh_run.py` runs the stages from `ingest` to `judge` and writes nothing to the
  page data or the shared cache);
- **C:** the committed run that produced `web/public/domains-data/<repo>.json`. It was also uncached, except 14 of
  Artemis' 24 first-pass answers.

All runs use the production models: `claude-sonnet-5-5` for the first pass and for the reviewer agent. This model
does not accept a temperature setting, so the test reflects the normal, default sampling: a realistic worst case.

**What we measured** (`analyzer/eval/judge_stability/compare.py`):

- keep or discard of each candidate, over all three runs and per pair of runs;
- the overlap of the top 5 shown, per pair of runs, and the findings all three runs show;
- whether shared findings appear in the same order;
- verdict agreement on the findings two runs both show;
- the reviewer's decisions (confirm, revise, discard) and the cost.

## Results in detail

| | Artemis | Shopware | Keycloak |
|---|---|---|---|
| Candidates (identical in all runs) | 24 | 19 | 23 |
| Keep/discard unanimous in A, B, C | 21 / 24 | 17 / 19 | 19 / 23 |
| Keep/discard agreement, pairs AB / AC / BC | 21 / 22 / 23 | 17 / 18 / 18 | 21 / 21 / 19 |
| Findings shown, A / B / C | 5 / 5 / 5 | 5 / 4 / 5 | 2 / 2 / 4 |
| Top-5 overlap, pairs AB / AC / BC | 4 / 5 / 4 | 3 / 4 / 4 | 1 / 2 / 1 |
| Shown in all three runs | 4 | 3 | 1 |
| Shared findings in the same order | 3 of 3 pairs | 3 of 3 pairs | 3 of 3 pairs |
| Verdict agreement on shared findings | 13 / 13 | 7 / 11 | 4 / 4 |
| Reviewer decisions in A (confirm / revise / discard) | 3 / 9 / 12 | 1 / 5 / 13 | 1 / 1 / 21 |
| Cost of A + B | $5.24 | $3.34 | $4.25 |

The four verdict differences are all on Shopware and all between "likely violation" and "unclear". The finding
itself is kept in every run; only the badge differs.

**Findings in every run:**

- **Artemis:**
  - the exercise module holds quiz-specific logic (`back-3`);
  - programming imports localvc classes (`back-6`);
  - the exercise module depends back on programming and course code (`scattered-7`);
  - core holds account-specific endpoints (`back-8`).
- **Shopware:**
  - System uses generic XML helpers from Framework/App (`back-4`);
  - DataAbstractionLayer depends on Api classes (`back-8`);
  - the data layer imports System (`back-9`).
- **Keycloak:**
  - the general util package depends on OIDC protocol classes (`back-10`), confirmed by the reviewer in all three
    runs.

## Where the variation comes from

The 9 candidates without a unanimous decision are all mixed cases. In every run, the reviewer names the same classes
and the same facts; only the final call differs. This is a sign of a reliable reader facing a genuine judgement
call, not of invented facts. Examples:

- **Keycloak `misplaced-1`:** 8 files in `server-spi-private` used mostly by `protocol`. All three runs observe that
  other code in `server-spi-private` uses some of these classes and that `OAuth2GrantType` is a published SPI. Two
  runs call this expected layering; one keeps the finding because some of the eight classes could move.
- **Keycloak `back-2`:** protocol ↔ resources. All three runs find mostly URL builders and constants, plus a few
  shared helpers (`SessionCodeChecks`, `getIdentityProvider`). One run keeps the finding for those helpers; the
  others treat the dependency as a normal web-layer link.
- **Shopware `back-1`:** System → Checkout. All runs find that most of the 152 imports are DAL associations and
  context fields; one run keeps the finding for the cart persister classes.

## Next step: remove the remaining variation

The evidence points to one simple fix, because the facts already agree and only the rule for mixed cases is open:

1. **Make the rule explicit in the reviewer prompt** (no extra cost): "keep the finding (revise) when at least one
   imported class is misplaced, and name only those classes; discard only when every import is intended". Then run
   this evaluation again.
2. **If needed, use a majority of reviews** (about 40 % more cost): review each candidate twice, and add a third review
   only when the two disagree.

For the demo, the committed cache already makes every rerun of the same commit identical.

## Reproduce

```bash
cd analyzer
for r in artemis shopware keycloak; do for l in A B; do
  uv run python eval/judge_stability/fresh_run.py $r $l /tmp/judge-cache-$r-$l eval/judge_stability/runs/$r-$l.json
done; done                                                         # about $13 for the six fresh runs
uv run python eval/judge_stability/compare.py eval/judge_stability/runs artemis shopware keycloak
```

The runs of this evaluation are in `analyzer/eval/judge_stability/runs/`, the comparison in
`analyzer/eval/judge_stability/results.json`.
