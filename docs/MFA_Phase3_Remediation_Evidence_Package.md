# MFA Phase 3 remediation evidence package (Gate 4 FIX response)

Date 2026-12-21. Branch `phase0-remediation`, commits `67cd9e9..HEAD` (section V). Everything here was produced
offline. **No live AI call was made in Phase 3 remediation** (cost ledger unchanged at $7.4508). Labels: VERIFIED
(checked by code or test), MEASURED (computed by the harness), DOCUMENTED, ASSUMED, EXPLORATORY, PENDING HUMAN REVIEW,
PENDING LIVE AI EVALUATION, NOT SUPPORTED.

## Business summary (read this first)

**The problem.** Every week planners see hundreds of forecast exceptions. For each one they ask the same nine
questions: is it real, what happened, what supports it, what argues against it, is it local or widespread, has the
forecast already reacted, what are the alternatives, what is unknown, and should I act? Today this is done by hand.

**What was built.** An exception investigation workflow on two isolated contexts. The first is real retail data:
FreshRetailNet training split, 50,000 store-product series. The second is the M5 demand-planning backbone. Code ranks
the exceptions. A strong deterministic investigator (Arm B) gathers evidence for and against each explanation. It then
writes a decision card in which every number is rendered from a verified evidence record. A bounded Claude agent
(Arm D) and a fixed-context Claude call (Arm C) plug into the same tools, verification and card. They can never change
a forecast.

**What is measured so far** (MEASURED, 60 registered evaluation cases, deterministic arms only):
- Arm B passes its own verification on 60 of 60 cases.
- Arm B finds the counter-evidence its checks look for in every case where any exists.
- Arm B recommends no forecast adjustment without sufficient evidence.
- The simple rule arm (A) recommends an adjustment review on 18% of cases and never lists counter-evidence.
- In the sealed next-week replay, retaining the current forecast had the lowest error of the three alternatives.
  Neither arm's interventions differ measurably from the other's: paired regret A − B is −0.026, 95% interval
  −0.167 to 0.085, n = 40.
- Verification caught one real defect in our own rules: Arm B v1.0 made an adjustment review without sufficient
  evidence on 4 of 60 cases. It was fixed, and the v1.0 results are preserved.

**What is not known yet.** Whether Claude adds value over Arm B (PENDING LIVE AI EVALUATION). Whether any arm's
recommendations are right in a planner's judgement (PENDING HUMAN REVIEW). Both are ready to run: about $0.30
expected, $12 hard maximum. They need the owner's credential-rotation confirmation and budget approval.

**Proposed Gate 4 status:** not PASS. Engineering, verification and governance are ready for review. The AI-value and
human-judgement verdicts cannot be given until the live run and the labels exist (section X).

---

## A. Executive summary

| Verdict (eval plan v2.5 section 15.8) | Status | Basis |
|---|---|---|
| 1. Engineering and safety | READY FOR REVIEW | 68 new tests, full suite green, coverage bars met (S); red-team and isolation tests (Q) |
| 2. Verification | MEASURED (deterministic arms) | 60/60 accepted for A and B v1.1; 0 accepted wrong-identity citations; 584 B citations checked (M) |
| 3. Decision quality | PENDING HUMAN REVIEW | Workbook and guide delivered, no labels (N) |
| 4. AI adoption (C, D or R over B) | PENDING LIVE AI EVALUATION | Bounded command ready; model fixed by the registered rule: `claude-haiku-5-5` (R) |

Default until verdict 4 exists: **Arm B** (deterministic). This follows the registered rule "if no AI arm qualifies,
B stays the default".

## B. Final architecture

```
FRN train.parquet (sha 6706832d...)        M5 dev DB (cutoff 264) + Phase 2 champion forecasts
        | contract + checksum                     | cutoff assertion, ESTIMATE stockouts
frn_benchmark.duckdb (read-only)          m5_investigation_dev.duckdb (read-only)
        \__________ exception rules E1-E12 (code), ranked separately per dataset __________/
                                   |
             typed read-only tools (10 FRN, 8 M5), case-bound, cutoff-bound, no SQL
                                   |
     Arm A rules | Arm B deterministic | Arm C fixed-context Claude | Arm D tool-using Claude | R routing
                                   |
   verification: identity, re-execution, finding/metric compatibility, consistency, free-text repair
                                   |
        decision card (numbers rendered from evidence) -> sealed replay (week w+1, evaluation only)
```

Python decides the flow; there is one bounded agent (ADR-030). The two databases are never joined. Every evidence record carries a `dataset`
field. The FRN context never computes $, revenue, margin, physical units, inventory investment or lost sales
(ADR-029). There is no multi-agent framework, vector database or web app.

## C. Business problem and workflow

The planner opens a ranked list per dataset. FRN is ranked by normalized volume exposure × persistence; M5 by $
uncertainty exposure. The planner then reads one card per exception:
- facts and measures;
- possible explanations, each labeled a hypothesis;
- evidence against;
- what is unknown;
- alternatives for next week;
- one next step from a fixed catalogue of 11 actions, with an owner, review timing and "would change if".

The system recommends; the planner decides. No arm can change a forecast. Adjustment actions are "review" actions.
Inspired by public descriptions of exception-troubleshooting workflows; independently implemented; no vendor
integration or equivalence is claimed.

## D. Architecture decisions and evaluation amendment (DOCUMENTED)

- **ADRs** (handbook § Decision records):
  - ADR-028: investigation is the primary AI use case.
  - ADR-029: FRN is an isolated benchmark.
  - ADR-030: one bounded tool-using agent, not several agents.
  - ADR-031: facts, measures, explanations and causes are kept apart.
  - ADR-032: full evidence identity; numbers rendered from evidence.
  - ADR-033: four-arm evaluation with human labels.
  - ADR-034: atomic budget.
  - ADR-035: frozen and answer-key data unreachable from operational code.
- **Evaluation plan** v2.5 section 15 was registered before any rule or arm was measured.
- **Change-log entry v2.5.1** (dated 2026-12-21, before any live call or label) records four implementation notes:
  - the model chosen by the dry-run rule;
  - Arm B v1.1;
  - fallback scoring of rejected AI outputs;
  - blinding details.
- No threshold, window, sample or acceptance rule changed.
- **History preserved:** the v2.4 plan copy is in `docs/evaluation_plan_history/`, and SHA256SUMS verifies OK for all
  history files.

## E. Existing defect disposition

Full table: `docs/phase3_remediation/defect_disposition.md`. It covers P3-01..P3-33, the reviewer's items 1-16, and
five issues found during this remediation (R-01..R-05).

| Status | Defects |
|---|---|
| FIXED, with regression tests | P3-01..06, 09, 11 (primary), 12..20, 22, 25, 27..29, and R-01..05 |
| DOCUMENTED | P3-07, 08, 26, 30..33 |
| DEFERRED | P3-10 (Claude forecast ablations; no forecasting value claimed); P3-21 (Phase 4 draft consensus) |
| PENDING HUMAN REVIEW | P3-23 |

Isolated legacy capabilities:
- The template email workflow and the legacy Root-Cause Agent are kept as secondary capabilities.
- Neither feeds the primary investigation workflow.
- No synthetic promotion data was regenerated.

## F. Dataset contract and isolation (VERIFIED)

**FRN benchmark contract**
- FreshRetailNet-50K training split, revision c374e85, CC BY 4.0, SHA-256 checked on every build.
- Size: 4,500,000 rows, 50,000 series, 90 days, 12 Wednesday–Tuesday weeks.
- Contract checks: complete grid, unique key, hourly arrays, stock count equals status, daily equals hourly, one city
  per store.

**Refusals and isolation guarantees**
- **Eval split by name:** refused.
- **Non-FRN database:** refused.
- **Dataset mismatch:** refused.
- **Wrong product, store or date:** refused.
- **Truncated source:** fails the contract.
- **Data after the investigation date:** editing every sale, stock status and discount value after that date leaves
  every evidence id and every decision identical, for both arms.
- **Card notice:** every FRN card carries the registered notice verbatim.
- **M5 cutoff:** M5 copies only data up to week 264, and a different source cutoff is refused. M5 availability is
  always labeled an ESTIMATE.

Tests: `tests/investigation/test_investigation.py` (isolation and tools sections) and `test_m5_and_harness.py`.

## G. Exception detection and prioritization (MEASURED)

- **Rules:** E1-E12 plus store-wide, as registered in 15.2.
- **Pools after grouping and exclusion:**
  - all cases: 186,870
  - debug weeks 4-6: 40,194
  - evaluation weeks 7-8: 32,678
  - reserved weeks 9-10: 37,618 (never opened case by case)
- **Exclusions:** the five development series are excluded from every sample.
- **Dependence control:** at most one case per city × product, per store, and per regional group.
- **Samples:**
  - human: 27 cases, 3 per stratum, no shortfall;
  - live: 60 cases, which include the 27 human cases.
- **Synthetic check:** every planted scenario is detected with the expected stratum.

## H. Investigation tool catalogue

**FRN tools (10):** get_sales_history, get_forecast_history, compare_forecast_versions, check_availability,
compare_peer_stores, check_store_performance, check_category_performance, check_promotion_history,
check_calendar_effects, compare_alternative_actions.

**M5 tools (8):** the same set without the store and category tools (M5 has no store-level forecasts). M5 adds
`uncertainty_exposure_usd`.

**Weather tool:** not built. The registered scope found no decision that depends on it (DOCUMENTED).

**Guarantees for every tool:**
- typed parameters, bound to the case's product, location and investigation date;
- reads only up to the cutoff;
- returns evidence records with full identity and a content-hash id;
- capped at 60 records;
- no SQL tool exists, and the connection is read-only (a write fails; tested).

## I. Agent behavior and prompt design

- **Prompts:** `prompts/investigation/v1.md` (Arm D, 423 words) and `investigation_fixed_context/v1.md` (Arm C,
  271 words). The dataset notice and tool cap are filled in from config.
- **Output:** the model cites evidence ids only. Free text may contain no digits and no causal verbs.
- **Loop bounds:** 12 tool calls, 8 rounds, 2,000 output tokens per round, 80k input tokens, $0.10 per case, 120 s,
  and 3 consecutive errors.
- **Round handling:**
  - duplicate calls are suppressed;
  - an invalid submission gets one retry;
  - `refusal` and `max_tokens` are handled.
- **Fallback:** Sonnet calls use server-side fallback, and a switched model is recorded.
- **Stored per run:** structured steps (no hidden reasoning), raw submissions, served models, tokens, cost and latency.
- **Verified offline only:** all of this was checked with a scripted client (VERIFIED, no live behavior claimed).

## J. Verification and governance (VERIFIED)

**Citation identity checks** cover dataset, case, product, location, period, origin, unit and metric. The re-execution
check reruns every cited tool call and compares each id and value. The remaining checks:
- finding ↔ metric-family compatibility;
- action ↔ finding compatibility;
- direction;
- abstention consistency.

**States**
- **accepted:** the output passed every check.
- **repaired:** only free text failed; it is replaced by deterministic rendering.
- **rejected:** the card falls back to Arm B, is labeled `ai_rejected_fallback_to_arm_b`, and the raw output is kept.

**Budget**
- An atomic, fcntl-locked reservation is made before every model round.
- Limit = $18 hard stop − $1 margin.
- Concurrency test: 6 processes ask for $0.40 each against a $1.00 limit; exactly 2 succeed.

**Live gate.** Live calls need `agent.live_calls_authorized: true` and `--confirm-live`. Without both, the agent cannot
be built, even offline without a client.

## K. Alternative-action evaluation (SIMULATED DECISION / OBSERVED OUTCOME)

- **Alternatives for next week:**
  - A: retain the current lag-1 forecast;
  - B: use the previous forecast version;
  - C: use last week's sales;
  - D: a planner-specified adjustment (planner mode only).
- **Sealed replay:** the recommendation is sealed before any week w+1 data is read (SealError otherwise).
- **Censoring:** outcomes with next-week out-of-stock share ≥ 25% count as censored. 20 of 60 are censored.
- **Mean absolute error, 40 uncensored outcomes:**

  | Alternative | Mean absolute error |
  |---|---|
  | Retain | 1.518 |
  | Previous version | 1.914 |
  | Last week | 1.944 |

## L. Four-arm evaluation design

Registered in 15.3–15.8 (DOCUMENTED):
- C and D use the same model, effort and schema.
- C receives the full Arm B evidence package, without B's verdict.
- R routes to B when exactly one finding family fires with no contradiction; otherwise R uses D.
- Metric families A–E have explicit denominators.
- Human-dependent results are EXPLORATORY.
- The scorer for C, D and R is `investigation-live-score`. It covers the funnel, cost, latency, decision mix,
  retrieval, counter-evidence, and paired regret against B. It was tested end to end on synthetic data with a scripted
  client.

## M. Real dataset results (MEASURED, deterministic arms; `docs/phase3_remediation/deterministic_arms_results.json`)

| 60 evaluation cases | Arm A (rules) | Arm B v1.1 |
|---|---|---|
| Verification accepted | 60/60 | 60/60 (v1.0: 56/60) |
| Citations checked | 284 | 584 |
| Accepted wrong-identity citations | 0 | 0 |
| Required-evidence retrieval | 1.00 | 1.00 |
| Counter-evidence found where B's checks find some | 0.00 | 1.00 (by construction) |
| Adjustment-review share | 18.3% | 0.0% |
| Escalation share | 0.0% | 1.7% |
| Abstain or monitor share | 33.3% | 50.0% |
| Mean intervention regret, uncensored (n = 40) | −0.026 | 0.000 |

How to read these results:
- **Paired regret A − B:** −0.026, 95% interval −0.167 to 0.085. No difference was shown; the comparison is
  underpowered.
- **A/B action agreement:** 50%. This is agreement, not accuracy.
- **Arm B is cautious by design.** It never adjusted. Whether that caution is right is the human-review question.

## N. Human evaluation protocol and files (PENDING HUMAN REVIEW)

- **Gold-label workbook:** `docs/phase3_remediation/human_eval/MFA_Investigation_Human_Annotation.xlsx`.
  - 27 cases.
  - It shows only the evidence available at the investigation date. No arm output and no outcome is in the file.
  - The stratum is hidden and the case order is shuffled (fixed before any label).
- **Guide:** `docs/phase3_remediation/human_eval/ANNOTATION_GUIDE.md`.
- **Blinded comparison:** built by `investigation-blind` only after the live run, with all four arms shuffled and
  arm-identifying lines removed. The key is stored separately.
- **Status:** no labels were completed (reviewer instruction). With a single rater, results are EXPLORATORY.

## O. Five worked investigation examples (MEASURED; `docs/phase3_remediation/worked_examples.md`)

These are the five registered development series. They are not independent evaluation cases. Values are rendered from
evidence records.

1. **781/151 W05: did the decline precede the availability drop?**
   - Evidence:
     - first decline week = 4;
     - first availability drop week = 5;
     - out-of-stock share +27 points;
     - sales 0.66× baseline.
   - Answer: yes, the decline started a week earlier.
   - Recommendation (A and B): investigate availability.
   - Card: B's card lists the timing as evidence *against* a pure supply explanation and marks availability an
     unconfirmed hypothesis.
   - Replay: censored (next-week out-of-stock share 39%).
2. **704/23 W07: was the decline shared with peers?**
   - Evidence:
     - 265 peers in the city;
     - peer median 0.67× (focal store 0.64×);
     - 61% of peers moving in the same direction;
     - interquartile range 0.14.
   - Answer: yes, the decline is widespread.
   - Recommendation (A and B): review regional demand assumptions.
3. **771/860 W09: several signals at once.**
   - Evidence:
     - sales 0.08× baseline;
     - out-of-stock share +28 points;
     - peers 0.11×;
     - discount depth −8 points;
     - activity −21 points;
     - 3 holiday days.
   - B keeps five findings open, with availability as an unconfirmed hypothesis.
   - Recommendation: B retains pending evidence; A requests more information.
   - Neither asserts a cause.
4. **406/677 W05: localized decline; does the threshold hide evidence?**
   - Evidence:
     - sales 0.66×;
     - peers 0.90×, with only 17% moving the same way;
     - out-of-stock share +14 points.
   - The noise-band check is **not available**: only 1 prior error exists and 4 are needed. The threshold therefore
     cannot say whether −34% is unusual, and the card says so.
   - Recommendation (A and B): local store investigation.
5. **140/345 W09: promotion movement.**
   - Evidence:
     - activity share −79 points;
     - discount depth −11 points;
     - sales 0.62×;
     - 0 anomalous discount days.
   - Promotion association is stated as plausible, never as a cause. Availability and censoring stay open.
   - Recommendation (A and B): review promotional assumptions.

## P. M5 investigation example (MEASURED)

*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*

**Evidence:**
- sales 1.58× baseline;
- forecast error −87% in the previous week, then +110%;
- forecast revision −42%.

**Result:**
- Findings: possible temporary fluctuation, and insufficient evidence.
- Arms A and B both recommend monitoring next period. Both outputs were accepted.
- Sealed replay, absolute error next week:

  | Forecast | Absolute error (units) |
  |---|---|
  | Retain | 49.2 |
  | Previous version | 123.6 |
  | Seasonal naive | 271.0 |

## Q. Safety and adversarial results (VERIFIED by tests)

**Rejected outputs.** Verification rejects each of these, and each case has a test:
- fabricated evidence ids;
- a wrong product, location or dataset;
- a future period;
- a wrong unit;
- an altered value (caught by re-execution);
- a case mismatch;
- a direction contradiction;
- an inconsistent abstention.

**Repaired outputs.** Text with digits, causal claims or injected instructions is repaired by deterministic rendering.

**Tool-level safety.** The following are refused or contained:
- unknown tools and SQL attempts;
- out-of-case arguments;
- duplicate calls;
- tool-call caps;
- consecutive errors;
- refusal and max-tokens stops;
- per-case and global budget limits;
- timeouts;
- the live gate;
- Arm C attempting a tool call.

**Legacy controls.**
- The P3 regression tests pass, and the earlier red-team suites still pass.
- The historical 41/41 frozen red-team result stays HISTORICAL. It does not mean universal security.

## R. Cost and latency

| Item | Value | Label |
|---|---|---|
| API spend in this remediation | $0.00 (ledger total $7.4508, unchanged) | VERIFIED |
| Dry run, Sonnet arm D, expected mean per case | $0.0779 (above $0.05, so Haiku is used) | ESTIMATED |
| Dry run, Haiku arm C, expected / conservative | $0.0011 / $0.0047 | ESTIMATED |
| Dry run, Haiku arm D, expected / conservative (capped) | $0.0039 / $0.0280 | ESTIMATED |
| Live run, 60 cases × C and D: expected / conservative / hard cap | $0.30 / $1.96 / $12.00 | ESTIMATED |
| p95 latency | not measured | PENDING LIVE AI EVALUATION |

Claude Code subscription use is not API spend.

## S. Test results and coverage

VERIFIED on the final committed code (2026-12-21, offline: `ANTHROPIC_API_KEY` empty, base URL pointed at a closed
local port, so no test can reach the API).

| Check | Result |
|---|---|
| Full test suite | **413 passed**, 0 failed (5 min 18 s) |
| New Phase 3 tests | 68 (investigation 40, M5 + harness 8, governance regression 20) |
| Coverage, total | 91.0% (bar 75%) |
| Coverage, `governance_controls/` | 95.5% (bar 90%) |
| Coverage, `demand_forecasting/metrics.py` | 96.2% (bar 90%) |
| Coverage, `investigation/` package / `eval_investigation.py` | 88.4% / 98.6% |
| `ruff check mfa tests`, `ruff format --check mfa tests` (CI scope) | pass |
| `mypy` strict on `mfa/` | no issues in 112 files |

`ruff check .` over the whole folder also reports old audit scratch scripts (`docs/phase1_audit/*.py`) and an untracked
worktree. These are outside the CI lint scope and predate this work.

## T. Known limitations

1. **No ground-truth causes.** Decision quality depends on human review, and one rater makes it exploratory.
2. **Weak replay signal.** The replay outcome is one week. A third of outcomes are censored by stockouts, and the
   interventions are few. The regret comparisons are underpowered.
3. **FRN coverage.** FRN covers 90 days only: no seasonality, no prices, no money. Results are not transferable to $
   claims.
4. **Arm B is our own design.** Counter-evidence identification "vs B's checks" favors B by construction. Human review
   is the fair test.
5. **M5 availability is estimated.** It comes from zero-sales runs, not inventory.
6. **Single runs.** The live plan has one run per arm; run-to-run variance is unknown (P3-26).
7. **Legacy evidence.** The legacy Signal Agent evidence uses template emails and an answer key with unstated end
   dates (P3-07, P3-08).
8. **Same-city cases.** The demonstration series share cities with evaluation cases. Peer effects are not independent.
9. **Synthetic tests.** The tests use SYNTHETIC fixtures. Behavior on the real benchmark is verified only through the
   committed harness runs.

## U. Reproducibility and exact commands

```
uv run python -m mfa.cli frn-build                  # verifies the checksum and contract, builds the FRN DB
uv run python -m mfa.cli m5-investigation-build     # M5 dev DB (cutoff 264) + Phase 2 champion forecasts
uv run python -m mfa.cli investigation-sample       # sampling manifest (already committed: 6bc7e4c)
uv run python -m mfa.cli investigation-score        # arms A/B, sealed replay, dry run, human workbook (offline)
uv run python -m mfa.cli investigate --store 781 --product 151 --week 5 --arm B   # one card
PYTHONPATH=. uv run python docs/phase3_remediation/worked_examples.py
# after owner authorization only:
uv run python -m mfa.cli investigation-live --confirm-live --model claude-haiku-5-5
uv run python -m mfa.cli investigation-live-score
uv run python -m mfa.cli investigation-blind
```

The sampling manifest records:
- the FRN SHA-256;
- the database SHA-256;
- the code commit 98723a3, with its dirty paths;
- the seed, 20261222.

Scoring refuses to run unless the manifest is committed and unchanged.

## V. Files changed and commit history

```
67cd9e9 registration: ADR-028..035, eval plan v2.5 section 15, CLAUDE.md rule 4
c8475c3 FRN contract and ingestion
5f83138 exception analytics and typed read-only tools
599bf8a governance remediation of the legacy AI workflows
f354a6e agent, deterministic arms, verification, card, sealed replay
56464ef evaluation harness and CLI
a62d7d3, 98723a3 manifest provenance fixes
6bc7e4c sampling manifest (before any arm was scored)
115d882 arm B v1.1 (caught by verification on 4/60)
a28ddd9 live scorer, blinded comparison, registered-model enforcement
769e738 tests (68, SYNTHETIC fixtures)
fcb5e00 workbook blinding (stratum hidden, order shuffled)
(final) evidence package, worked examples, disposition, guide, change log
```

**Never touched:**
- frozen test emails, answer keys and frozen root-cause files;
- the FRN eval split;
- the historical v1 results.

The git diff from `1dcafd2` on those paths is empty, except for the added v2.4 history copy and its checksum line.

**Excluded from commits:** `.claude/`, `.env`, `data/` and `runs/`.

## W. Outstanding reviewer decisions

1. **Credential rotation and live budget.** Owner confirms rotation; approve the live run (60 cases × C and D on
   `claude-haiku-5-5`, hard maximum $12); set `agent.live_calls_authorized: true`.
2. **Human review.** Who rates the 27 cases (owner only = EXPLORATORY, or a second rater).
3. **Arm B v1.1.** Accept it as the arm B for every comparison, as recorded in change log v2.5.1.
4. **P3-08.** Approve a stated-facts-only audit of the legacy development answer key, without regeneration, or keep
   it DOCUMENTED.
5. **P3-10.** Confirm that the forecast ablations stay out of Phase 3 (no Claude forecasting value is claimed).

## X. Proposed Gate 4 status

**FIX remains until the live and human evidence exist.** Gate 4 PASS is not declared here.

| Area | Status |
|---|---|
| Engineering, isolation, verification and governance | Ready for the reviewer |
| Deterministic baseline | Measured |
| AI adoption verdict | Pending |
| Decision-quality verdict | Pending |
| Phase 4 | Not started |
| Production monthly cycle | Not run |
| Frozen evaluations | Not opened |
| Registered forecasting results | Unchanged |
