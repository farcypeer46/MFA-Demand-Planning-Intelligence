# Evaluation Plan, version 2 (revised design)

Version 2.13, 2026-12-22 (v2.13 registers the Phase 3 fix7 amendment, ADR-045, by reference: rule-based investigator consistency, ruleset fix7, verifier 2.5; no threshold, frozen week or earlier result changes, see the change log; v2.12 assigns final numbers v2.9 to v2.12 to the Phase 3 amendments fix3 to fix6, merged by reference at integration 4.1, and corrects this line, which still read 2.6 after v2.8; no method, criterion, threshold or result changes, see the change log; v2.8 adds section 16, exploratory alert and priority diagnostics; v2.7 is the Phase 3 fix2 amendment; v2.6 registers the Phase 4 planning-workflow definitions in the change log and changes no measured method, criterion or result; v2.5 adds section 15, the Phase 3 investigation amendment after the Gate 4 FIX decision, written before any revised exception rule, investigation arm or agent was measured; v2.4 adds section 14, the Phase 2 remediation amendment after the Gate 3 FIX decision, written
before any revised Phase 2 forecast or inventory outcome was measured; earlier: v2.0 written during the Phase 0 remediation that reopened Gate 1; v2.1 adds the independent
reviewer's decisions of 2026-12-20; v2.2 adds the Phase 1 data-definition amendment, sections 3b, 11 and 12, written
before any revised Phase 1 outcome was measured; v2.3 separates the evaluation into Track A (historical origin-safe,
I0, primary) and Track B (synthetic promotion scenarios, I1/I2), section 13 and ADR-019, written before any revised
forecast result was measured; see the change log). **Status: design only.** No result
in this file has been measured. No model was trained, no LLM was called and the frozen test was not re-run to write it.

## 0. Relationship to version 1 (preserved, not altered)

| Version | Where | SHA-256 (first 16) | Status |
|---|---|---|---|
| v1.0, registered 2026-12-19 before any model | `docs/evaluation_plan_history/v1.0_registered_2026-12-19_979c910.md` (exact copy of `docs/eval_plan.md` at commit 979c910) | `f78c655f4c85ffc2` | Original pre-registration |
| v1.3, the plan the frozen test was scored against | `docs/evaluation_plan_history/v1.3_used_by_frozen_run_8edb904.md` (exact copy at commit 8edb904) | `88af2d8b2e8c541c` | Matches `eval_plan_hash` in `runs/eval-final-20261220T070949Z/manifest.json` |
| v1.7, the working copy with change-log entries made after the frozen run | `docs/MFA_Evaluation_Plan_PreRegistered.md` | `38780d24890095ce` | Frozen from 2026-12-20: no further edits. Its pass bars are identical to v1.0 |
| v2.2, before the track split | `docs/evaluation_plan_history/v2.2_before_track_split_a979422.md` (exact copy at commit a979422) | `78459ba5d3b2b3ed` | Superseded by v2.3 on 2026-12-21; no forecast result was measured under it |
| v2.3, before the Phase 2 remediation | `docs/evaluation_plan_history/v2.3_before_phase2_remediation_bff3e9f.md` (exact copy at commit bff3e9f) | `8818185a6a6ff4a3` | Superseded by v2.4 on 2026-12-21; no revised Phase 2 result was measured under it |
| v2.4, before the Phase 3 remediation | `docs/evaluation_plan_history/v2.4_before_phase3_remediation_1dcafd2.md` (exact copy at commit 1dcafd2) | `c84f4535f0ee679f` | Superseded by v2.5 on 2026-12-21; no PHASE3-DEV result was measured under it |
| v2.5.2, before the Phase 4 remediation | `docs/evaluation_plan_history/v2.5.2_before_phase4_remediation_352af56.md` (exact copy at commit 352af56) | `447e126b461b3ebd` | Superseded by v2.6 on 2026-12-21; every PHASE3-DEV result was measured under v2.5 to v2.5.2 |
| **v2.6** (this file) | `docs/MFA_Evaluation_Plan_v2_Revised.md` | recorded in run manifests (see section 10) | Applies to every result produced after 2026-12-20; section 14 governs every REVISED-DEV Phase 2 result; section 15 governs every PHASE3-DEV result |

Version 1 stays the basis of every **historical** result. Version 2 does not reinterpret, re-score or re-label any v1
result, except where section 2 corrects how one v1 result was *described*.

## 1. Two classes of result, never mixed

| Label | Meaning | Source |
|---|---|---|
| **HISTORICAL (v1)** | Measured once under plan v1.3. Old promotion definition (price < 0.90 x max of prior 8 weeks). Target = estimated unconstrained demand. Code = 8edb904 plus uncommitted changes (`8edb904-dirty`); the exact working tree was not preserved | `reports/MFA_Model_Validation_Report_FINAL.md`, `reports/*_test.csv`, `reports/eval_results_test.json`, `runs/eval-final-20261220T070949Z/`, `runs/backtest-test-20261220T070422Z/` |
| **REVISED-DEV (v2)** | Development-window results under v2 methods and the ADR-011 promotion definition | Future `make eval` runs whose manifest records the v2 hash |
| **REVISED-RETROSPECTIVE (v2)** | Any v2 score on frozen-test weeks 265-277. These weeks have already been seen; the result is **not** an independent or unseen evaluation and supports no pass claim | Approved by the reviewer 2026-12-20 (section 5, option V1) |
| **ROBUSTNESS-FOODS (v2)** | The optional FOODS holdout of section 5.1, if ever run. Robustness evidence only; never replaces the primary HOBBIES + HOUSEHOLD study | Not run; protocol pre-registered in section 5.1 |

Every table and sentence that quotes a number names its class.

## 2. Resolution: the "3 of 4 blocks" stability bar vs the "2 of 2" frozen-test statement

- **What v1 pre-registered.** v1.0 section 4, Forecast (champion): "Pooled h1-8 WAPE, **dev window**, decision level |
  lower than seasonal naive and planner proxy overall, and lower than seasonal naive in >= 3 of 4 retrain blocks".
  The block bar is defined on the **dev window**, which has 4 retrain blocks. v1 defines no block bar for the frozen test.
- **What was measured on dev.** Champion WAPE was below seasonal naive in **4 of 4** dev blocks, both under the old
  promotion flag (backup `runs/snapshots/pre-adr011-processed-20261220/reports.tgz`, `forecast_by_block.csv`) and under
  ADR-011 (`reports/forecast_by_block.csv`, 2026-12-20 19:34). Example block 232: champion 23.7% vs seasonal naive 42.5%.
  The v1 stability bar is **met as written**.
- **What was mis-described.** Line 9 of `reports/MFA_Model_Validation_Report_FINAL.md` lists "blocks won vs seasonal
  naive 2/2 (stable: yes)" under "Pass bars (pre-registered)". That is wrong in labeling, not in arithmetic: the frozen
  window holds only 2 retrain blocks, and v1 pre-registered no block bar for it.
- **Decision.** The frozen-test 2/2 is a **descriptive statistic**, not a pre-registered criterion. The v1 frozen-test
  pass claim rests only on the overall comparisons (champion pooled WAPE below seasonal naive and below the planner
  proxy). The generated report is not hand-edited; the report generator must print the 2/2 under "Descriptive" (later
  work, Phase 4, see the remediation report).
- **v2 rule.** Stability = wins in >= 3 of 4 dev blocks (unchanged). For any window with fewer than 4 blocks, block
  results are printed as descriptive only, with the number of blocks stated.

## 3. Evaluation target

| Role | Target | Why |
|---|---|---|
| **Primary (v2)** | Observed POS units sold (`units`, item x state x week) | Directly verifiable from the source; not produced by our own model |
| Secondary, reported separately | Estimated unconstrained demand (`unconstrained_units` = POS plus stockout imputation, A5/A24) | What planning should aim at, but partly our own estimate, so scoring against it is partly circular |
| Sensitivity | POS excluding item x state x weeks with any flagged stockout day | Lost sales make POS understate demand; the exclusion shows how much that changes the ranking |

Change from v1: v1 scored against estimated unconstrained demand. Historical POS-based figures exist only as a
robustness table (`MFA_Model_Validation_Report_FINAL.md`, "Robustness checks": champion 26.5% vs seasonal naive 40.4%
vs planner proxy 44.7% WAPE on raw units, HISTORICAL).

## 3a. Promotion labels used in evaluation (ADR-011 amendment 1)

| Concept | Meaning | Earliest legitimate availability | Use in evaluation |
|---|---|---|---|
| `price_cut_observed` | Week price < 0.90 x max price of the prior 8 weeks | End of the week itself (when that week's price is observed) | Feature from the next origin on; scoring slice "price-cut weeks" |
| `promo_confirmed_historical` | A price cut whose price returns to >= 95% of the pre-cut reference within the 2 following weeks: a **promotion proxy** inferred from prices, not an authoritative promotion record | End of the recovery week (at most 2 weeks after the cut); a markdown is known only after the 2-week window closes | Scoring slice "promotion weeks" (hindsight label, outcome side only). Never a feature at an origin earlier than its availability |
| `promo_planned` | A promotion known in advance from authorized information (retailer calendar row, account-team email) | Its `known_from` week (publish week or email week) | Feature (signal-adjusted forecast) from `known_from` on; in this case study the publication dates are SYNTHETIC (A31) |

## 3b. Stockout detection evaluation (pre-registered 2026-12-20, before measuring; ADR-016)

**Purpose.** Compare stockout detectors and imputation methods on identical artificial masks, by selling velocity,
and decide (by the rules below) which detector feeds estimated demand and where imputation is withheld. A masking
experiment shows how well a method finds **artificial** zero runs. It does not establish how accurately real
historical stockouts are identified: M5 has no availability records.

**Data.** Development data only: days up to the last day of week 264 (`dev_end`). Frozen weeks 265-277 are not read:
series are cut at the development end before masking. HOBBIES and HOUSEHOLD item-stores.

**Eligible days.** Store-days with an observed price, trading status `open`, inside complete weeks (ADR-016).

**Masks.** Seed 42 (recorded in the manifest). A mask is one item-store and a start eligible day s with >= 28
eligible days before it. Length L is drawn uniformly from 7..28 eligible days, all inside the development window. The
mask sets those days' units to 0. Its stratum is fixed **before** masking by the trailing mean units per eligible day
over the 28 eligible days before s: <0.25, 0.25-<0.50, 0.50-<1.00, 1.00-<2.00, >=2.00. Candidates are drawn uniformly
over all (item-store, s) pairs. Draws continue until each stratum has 400 masks with at least one artificial day,
with at most 1,000,000 draws. One mask per item-store per stratum, so masks never overlap.
**Artificial days** = masked days whose original units were > 0: these are the positives. Masked days that were
already 0 are part of the run but are not positives. Category, state, Syntetos-Boylan pattern (from the 52 weeks of
observed store units before the mask week) and mask length (7-13, 14-21, 22-28) are recorded for breakdowns, reported
where a cell has >= 30 masks.

**Methods (all on the same masks).**
1. No correction (estimate 0 on every masked day).
2. Poisson detector (historical benchmark, run causally) + trailing-mean imputation.
3. Occurrence detector (challenger) + trailing-mean imputation.
4. Occurrence detector + weekday-adjusted trailing mean. The weekday factor = mean units on that weekday / mean units,
   over the 56 eligible days before s; the factor is 1 where a weekday has no observation.
5. Oracle trailing mean: every masked day is known (no detection) and imputed at the trailing mean. This is the
   imputation ceiling, not a deployable method.
6. Oracle weekday-adjusted mean.

**Evaluation time (as-of).** Primary: each day's status as known at the **end of its own week**, which is the
information a weekly forecast made that week has. Also reported: the status as of the mask's last day, and as of the
development end (retrospective).

**Definitions (day level, per mask series, over its eligible days up to the development end).**
- TP: an artificial day flagged unusual (`suspected_stockout` or `suspected_assortment_gap`) in the masked series.
- FN: an artificial day not flagged.
- FP (incremental): a non-artificial eligible day flagged in the masked series and not flagged in the unmasked series
  at the same evaluation time.
- TN: a non-artificial eligible day flagged in neither.
- Pre-existing: flagged in the unmasked series too. Reported separately; in neither FP nor TN.

Precision = TP / (TP + FP); recall = TP / (TP + FN), with the denominator = all artificial days; F1. The
false-positive burden = incremental FP days per 1,000 eligible unmasked days. Run recall = share of masks with at
least one artificial day flagged by the mask's last day. Also reported: the share with >= 50% flagged, and the
detection delay (eligible days from the mask start to the first flag, detected masks only). The natural flag rate
(share of eligible days flagged in the **unmasked** data) is reported per stratum as the burden on real data, whose
truth is unknown.

**Quantity.** On artificial days: WAPE = sum|estimate - true| / sum true; MAE; bias = sum(estimate - true) / sum true.
Detector methods impute only on days flagged `suspected_stockout`; flagged `suspected_assortment_gap` days are
estimated at 0.

**Weighting.** Every metric is reported per stratum, with the number of series and masks. Portfolio-weighted figures
weight strata by their share of eligible development store-days. Each day is classed by its own trailing-28 mean.

**Correction of the historical figures (v1, HISTORICAL).** In the original experiment, 2,593 masked days, 2,495
flagged, 46 already flagged before masking, 2,449 newly detected, 117 newly flagged unmasked days. Incremental
precision with matching counts = 2,449 / (2,449 + 117) = 95.44%. The reported 97.2% divided all flagged positives by
incremental flags and is withdrawn. The historical numbers are not re-measured.

**Decision rule 1: production detector (fixed now).** The occurrence detector replaces the Poisson detector if,
portfolio-weighted at the primary evaluation time, both hold:
- its recall is no more than 2.0 percentage points below Poisson's;
- its precision is no more than 2.0 points below Poisson's.

Otherwise the Poisson detector stays. Thresholds are not tuned on this experiment.

**Decision rule 2: where imputation is applied (fixed now).** For each velocity stratum, the production detector's
imputation is applied only if all three hold in that stratum, at the primary evaluation time:
- incremental precision >= 0.80;
- run recall >= 0.50;
- imputation WAPE at least 10 points below no correction (i.e. <= 90%).

Otherwise suspected stockouts in that stratum keep observed POS (`imputation_withheld`), and the stratum is reported
with an uncertainty flag. A run's stratum comes from its own trailing-28 mean before the run starts.

## 4. Metrics: intended use, calculation rules

### 4.1 Intended use
| Metric | Role in v2 | Notes |
|---|---|---|
| WAPE | **Primary** point-accuracy metric at the decision level and for aggregated views | sum abs(A-F) / sum A |
| Forecast accuracy % | Planner-facing restatement of WAPE | max(0, 1 - WAPE); never shown without WAPE and bias |
| Bias | Primary directional metric | sum(F-A) / sum A; positive = over-forecast |
| MAE | Per-series and per-segment diagnostic in units | Not used to rank models across items of different scale |
| RMSSE (preferred) / MASE | Scale-free secondary metric for comparing segments with different volumes and for comparison with the M5 literature | Scale = mean squared (RMSSE) or mean absolute (MASE) one-step naive difference over the series' on-sale training history up to the origin |
| FVA | Value of each process step and of each model vs each baseline | WAPE(previous) - WAPE(this), same cohort, same target |
| Interval coverage | Calibration of [P10, P90] | Target 80% +/- 5 pp (project choice) |
| Interval width | Sharpness, read together with coverage | Mean (P90 - P10) and relative width sum(P90 - P10) / sum A |
| Pinball loss | Quantile accuracy at q = 0.1 and 0.9 | Reported as sum over rows / sum A (scaled) so segments compare |
| MAPE | Kept only for continuity with v1 | Rows with A = 0 excluded; the excluded count is printed |
| Segment views | ABC, XYZ, demand pattern, NPI, category, state | Each with WAPE, bias, row count, and the share of total volume it holds |
| Promotion and horizon views | Promotion weeks (ADR-011 hindsight label) and price-cut weeks reported separately; every h = 1..8; lag 1, 2, 4 | Lag 2 is the operational decision lag (2-week frozen horizon) |

### 4.2 Calculation rules
- **Aggregation.** Headline ratios are pooled (sum of errors / sum of actuals over all rows of the cohort), never an
  average of per-series ratios. Aggregated views (category x state x 4 weeks) sum F and A first, then compute WAPE.
  RMSSE/MASE are averaged across series twice: weighted by trailing-52-week revenue (M5-style) and as an unweighted median.
- **Zero denominators.** WAPE, accuracy % and bias are **undefined** when sum A = 0 in a slice: printed as "n/a" with
  the absolute error sum, never as 0% or infinity. MAPE excludes A = 0 rows and prints the count. RMSSE/MASE exclude
  series with zero scale (for example an all-zero or constant history) and print the count. Slices with < 50 rows or
  < 100 actual units are flagged "small sample".
- **Forecast lag.** Lag h = target week - origin week. The headline is pooled h1-8, unchanged from v1. Lag 2 and lag 4
  are always printed next to it.
- **Identical cohorts.** Every compared model is scored on the same rows: the intersection of (series, origin, h) for
  which every model in the table produced a forecast and the target week is on sale. Each table prints its row count.
  A model missing rows makes the comparison invalid: no imputation, no silent dropping.
- **Comparable information.** Each forecast is tagged with its information set:
  - I0: history plus the price known at the origin (no future promotion knowledge).
  - I1: I0 plus retailer promo-calendar records published by the origin.
  - I2: I1 plus email records known by the origin.
  - Model-vs-model comparisons are made within one information set. Comparisons across sets are FVA steps that measure
    the value of the information, and are labeled that way.
  - Note on the historical comparison: in v1 the planner proxy used verified signals (`backtest.py`, `k_promo`), an I2
    input, while the statistical champion used I0. That comparison favored the proxy (conservative for the champion).
    In v2 the planner proxy is reported twice: I0 (no uplift) and I2 (uplift in known promotion weeks).
- **Model comparison and promotion.** A challenger replaces the champion only if, on the dev window and the primary
  target:
  - it is better on pooled WAPE **and** on abs(bias);
  - no segment is worse by > 2 WAPE points;
  - it wins >= 3 of 4 dev blocks;
  - **(new in v2)** the 95% interval of a series-level paired bootstrap of the WAPE gap (1,000 draws, whole series
    resampled) excludes 0.

### 4.3 Industry practice vs project choices
| Industry-established practice (supported by the references in the handbook's reference register) | Project-specific choice (an assumption, not a standard) |
|---|---|
| Rolling-origin, time-ordered evaluation; no random splits | 4 dev blocks of 8 weeks; 2 warm-up blocks; 13-week frozen window |
| Benchmarking against naive / seasonal-naive methods; FVA | The planner-proxy formula (A8) as the "current process" |
| WAPE, bias, scaled errors (MASE/RMSSE), pinball loss, interval coverage | Pass thresholds: beat both baselines; 3 of 4 blocks; coverage 80% +/- 5 pp; abs(bias) <= 5%; 2-point segment tolerance |
| Reporting by segment and by horizon | ABC 80/15/5, XYZ 0.5/1.0, Syntetos-Boylan cutoffs 1.32/0.49 (common published values, chosen here) |

## 5. Independent validation strategy for revised methods

M5 contains no weeks after 2016-05-22. The frozen window (weeks 265-277) is spent, so **no genuinely unseen M5 weeks
remain for HOBBIES and HOUSEHOLD**. Options:

| Option | What it is | Independence | Cost / effort | Needs approval? |
|---|---|---|---|---|
| V1 Retrospective re-score | Score v2 methods on weeks 265-277, labeled REVISED-RETROSPECTIVE; no pass claim | Low (weeks seen; decisions since then were made knowing the v1 result) | Low; statistical parts reuse stored data, LLM parts reuse cached responses ($0) | Yes: it touches the frozen weeks |
| V2 Cross-sectional holdout | Never-used M5 FOODS items over the same weeks | Partial: new series, same calendar period; food differs from durable goods | Medium; config scope change | Yes: scope expansion |
| V3 Prospective shadow test | Pilot weeks 1-2 shadow mode on the adopter's own new data (handbook pilot plan) | **High: the only genuinely independent test** | Needs a real deployment | Yes |
| V4 Nested split inside dev | Decide on dev blocks 1-2, confirm on blocks 3-4 | Low (dev has been examined many times) | Low | No |

**Decision (reviewer, 2026-12-20).**
- HOBBIES and HOUSEHOLD stay the main scope.
- V1 is allowed, labeled REVISED-RETROSPECTIVE only, and never called independent or unseen.
- V2 (FOODS) is assessed below as optional robustness evidence. It is not run now.
- V3 remains the required independent validation before any production claim.
- No revised result is described as validated on unseen data.

### 5.1 FOODS cross-category holdout: eligibility and pre-registered protocol (not run)

**Eligibility check (2026-12-20):**
- *Pipeline:* the M5 adapter keeps only `categories_in_scope: [HOBBIES, HOUSEHOLD]` (`config/context.yaml:12`). Sales are
  filtered on load (`mfa/ingestion/adapters/m5.py:35`) and prices by item prefix (`m5.py:37`). The processed database
  holds only HOBBIES and HOUSEHOLD (`SELECT DISTINCT cat_id FROM sales_weekly`).
- *Code and outputs:* no code, config, test, report or committed document mentions FOODS except this plan. No FOODS
  row was ever modeled, scored or profiled by this project.
- *Exposure outside the pipeline, stated honestly:*
  - Public M5 literature and exploratory articles read during development show **aggregate** M5 sales, which FOODS
    dominates.
  - All categories share the same calendar weeks, and development decisions (A24, A25, ADR-009) were made on non-food
    dev weeks of the same period.
- *Conclusion:* FOODS **item-level evaluation outcomes have not influenced development**. FOODS is eligible as a
  **partly** independent holdout: new series, but a period already seen in other categories.

**Two designs. They answer different questions.**
| Design | Question | Training data | Evaluation data |
|---|---|---|---|
| F-ZS Zero-shot transfer | Does a model trained only on non-food categories forecast a new category without retraining? | The committed champion pipeline trained on HOBBIES + HOUSEHOLD, as at its retrain points; FOODS history enters only as input features at each origin. `cat_id`/`dept_id` codes unseen in training are mapped to "unknown" | FOODS weeks 265-277 |
| F-RT Within-category retrain | Does the *method* (features, fixed hyperparameters, selection rule) generalize when trained on a new category's own history? | FOODS history up to each origin; per-segment model choice by the fixed rule on the FOODS dev window | FOODS weeks 265-277, scored once |

F-RT is the closer model of deploying the tool to a new category and would be the primary FOODS design; F-ZS is
secondary.

**Protocol rules:**
1. Run only after the Phase 1 manifests are operational, from a clean commit.
2. Use a separate database file, so the primary study is untouched.
3. Statistical forecasting only: no AI layer, no synthetic emails, no inventory simulation.
4. Planner proxy in its I0 form only (no promotion knowledge).
5. Promotion features from `price_cut_observed` and as-of `promo_confirmed_historical` only.
6. No feature, hyperparameter or rule change after any FOODS result is seen.
7. One scoring run per design.
8. Snap (SNAP) days, which matter for food, are not a model feature: an expected handicap, stated in advance.

**Acceptance criteria (pre-registered before any FOODS outcome is inspected; POS target; pooled h1-8; FOODS weeks
265-277; identical cohorts):**
- AC-F1: champion WAPE < seasonal naive WAPE.
- AC-F2: champion WAPE < planner proxy (I0) WAPE.
- AC-F3: coverage of [P10, P90] within 80% +/- 5 pp.
- AC-F4: abs(bias) <= 5%.
- Reported without a bar:
  - the gap to ETS with a series-level paired bootstrap;
  - segment and lag tables;
  - per-block results, labeled descriptive (only 2 blocks).

**Interpretation.**
- Robustness evidence only. Failure is reported as a limitation and does not change any primary result.
- After a FOODS run, FOODS counts as development data: any follow-up loses holdout status.
- Running it needs the owner's approval. Cost $0 (no LLM).

## 6. AI value-add experiments (design; not run in Phase 0)

### 6.1 Forecast ablations
All arms run on the same cohort, target and dev window, through the same verification, reconciliation and approval gates.

**Tracks (v2.3, section 13).** Arm A is Track A (primary, I0). Arms B-F use SYNTHETIC calendar or email records and
are Track B scenarios: every contrast below that involves B-F is labeled "SYNTHETIC ADVANCE INFORMATION — generated
from realized historical prices. Scenario analysis only." and never decides a pass bar, champion selection or a
headline improvement. The structured-calendar, regex, Claude and oracle-extraction arms stay available as designed.

| Arm | Promotion information | Information set |
|---|---|---|
| A | None: statistical / ML champion | I0 |
| B | A + retailer promo-calendar records (structured, no AI) | I1 |
| C | B + email records extracted by the regex parser | I2 (regex) |
| D | B + email records extracted by Claude (cached extractions; no new API calls needed) | I2 (Claude) |
| E | B + answer-key email records: perfect extraction, a SYNTHETIC upper bound | I2 (oracle) |
| F | D + gated adjustments (rule-table changes through the tiers; approvals SIMULATED, two views: Tier 0 only, all approved; A21) | I2 + process |

**Direction convention: positive always means improvement.**
- Lower-is-better metrics (WAPE, abs(bias), pinball, unsupported claims, corrections, time):
  improvement(X over Y) = metric(Y) - metric(X).
- Higher-is-better metrics (F1, precision, recall, accuracy):
  improvement(X over Y) = metric(X) - metric(Y).

| Contrast | Forecast formula (lower is better) | Isolates |
|---|---|---|
| Calendar data value | WAPE(A) - WAPE(B) | Value of structured calendar data (data availability, no AI) |
| Parser email value | WAPE(B) - WAPE(C) | Value of email information read by a simple parser |
| **AI forecasting FVA** | **WAPE(C) - WAPE(D)** | **Claude's incremental effect on forecast accuracy** |
| Extraction headroom | WAPE(D) - WAPE(E) | What perfect extraction would still add |
| Total email information value | WAPE(B) - WAPE(E) | Upper bound of email information if read perfectly |
| Adjustment workflow value | WAPE(D) - WAPE(F) | Value of the gated adjustment step |

**AI extraction improvement** = F1(D) - F1(C) (record F1, higher is better). The same direction rule applies to
precision, recall and correct-null rate.

**Conditions for a valid C vs D comparison:**
- matched evaluation cohorts (same rows, same weeks, same emails);
- identical available input information (same inbox, same calendar, same known-from weeks);
- consistent extraction policies (same verification gate, quote check, null policy and reconciliation rules);
- consistent downstream forecasting logic (same calibrated lift and caps, same approval policy).

Only the extractor differs.

**Dimensions measured for every arm** (series-level paired bootstrap intervals where applicable):
| Dimension | Metric |
|---|---|
| Overall portfolio | Pooled WAPE and bias (POS target) |
| Promotion-affected SKU-weeks | WAPE and bias on cells with any promotion record (about 0.1% of rows, so portfolio numbers dilute the effect) |
| Extraction accuracy | Record F1, field accuracy, correct-null rate |
| Manual intervention | Records routed to a person (conflicts, rejected fields, Tier 1/2 rows) per 100 emails |
| Processing time | Machine time per email (logged); human time only from the productivity experiment (section 8) |
| Unsupported information and incorrect recommendations | Hallucination rate before/after verification; verified-but-wrong records (wrong item, week or discount); forecast changes caused by wrong records |

**Decision rules:**
- Claude is said to improve forecast accuracy only if AI forecasting FVA > 0 with a bootstrap interval excluding 0,
  and verified-but-wrong records are not more frequent than with the parser.
- An AI component may show **operational value independently of aggregate WAPE**: fewer manual interventions, less
  processing time, or fewer unsupported records at equal accuracy. Such value is reported as operational value, not
  as forecast value.
- The report never assumes Claude improves forecast accuracy. A null or negative FVA is reported as measured.
- **Hindsight caveat (required in every report of these arms).** Calendar rows and emails are built from promotions
  that actually happened in M5, with SYNTHETIC publication dates (calendar 8 weeks ahead, `feed_gen.py`; emails 1-3
  weeks ahead, `email_gen.py`). This is **not** genuine historical advance knowledge. Apart from planted defects, every
  announced promotion happened, so these arms bound the value of promotion information from above. Real promotion
  intelligence is later, noisier and sometimes wrong.

### 6.2 Root-Cause diagnosis comparison
| Alternative | How it decides |
|---|---|
| R1 Rules only | The rule-based classifier |
| R2 Claude only | The agent without the rule result in its context |
| R3 Rules first, Claude assisted | Rules decide when exactly one rule cause fires with supporting evidence; Claude is called only when rules conflict or none fires; an unverified Claude finding becomes an abstention |

- **Same cases for all three.** A new SYNTHETIC case set with a new seed; the answer key is fixed before any run. The
  spent frozen case set is not reused for selection. It includes about 15% ambiguous or mixed cases whose gold answer is
  `insufficient_evidence`.
- **Abstention option.** Every alternative can return `insufficient_evidence` (a schema change, implemented in Phase 3).
  Reported: coverage (share answered), accuracy on answered cases, macro F1, and correct abstentions.
- **Factual verification vs causal correctness.** Citation validity and the claim check measure whether the numbers are
  true. Top-1 accuracy against the injected cause measures whether the diagnosis is right. A finding can be fully
  verified and still causally wrong; the two are always reported separately, and "verified" is never written as "correct".
- **Unsafe error** = a wrong cause whose rule-table action would change the forecast (`data_error` re-level or
  `promo_missing_or_misforecast` adjustment).
- **Adoption rule (project-specific).** R2 or R3 replaces R1 only if all of these hold:
  - accuracy on answered cases >= R1 + 5 points, with a paired bootstrap interval excluding 0;
  - unsafe-error rate <= R1;
  - planner review burden (share routed to a person) no more than 10% above R1;
  - cost <= $0.05 per case;
  - p95 latency <= 30 s.

  Otherwise rules stay the default, and Claude stays a side-by-side second opinion or is removed. Complexity is not
  adopted because it uses AI.
- Historical context (v1, HISTORICAL): agent top-1 60.0% vs rule baseline 65.7% on the frozen cases; unsupported claims
  8.6% before vs 0.0% after verification.

## 7. Inventory and financial evaluation (all SIMULATED)

- **Matched service comparison.** Run the (R, S) simulation per model over a grid of target service levels (for
  example 0.80 to 0.995). Interpolate average inventory $ at common **achieved** fill rates (92%, 95%, 98%), and compare
  models at equal achieved fill rate. The v1 comparison (96.0% at $197,973 vs 93.0% at $329,099, HISTORICAL) was at
  equal *target* service level. The champion is better on both axes there, so the direction holds, but the size of the
  saving at matched fill rate has not been measured.
- **Cycle service level vs fill rate.** Cycle service level (CSL) = probability of no stockout in a replenishment cycle;
  this is what z in the safety-stock formula targets. Fill rate = units served / units demanded. Both are reported; they
  are not interchangeable.
- Forecast uncertainty exposure (handbook section 2) is reported as exposure, never as lost revenue or excess inventory.

## 8. Planner productivity experiment (design)

| Element | Specification |
|---|---|
| Tasks | T1 promotion processing (calendar plus emails into promo records); T2 exception identification; T3 investigation of K exceptions (cause plus action); T4 demand-review preparation (one-page summary) |
| Arms | Manual (raw exports, emails, Excel) vs assisted (MFA workbook and one-pager) |
| Material | Two matched task sets (A, B) from dev or cycle weeks with answer keys; never the frozen test |
| Design | Within-subject crossover: half do A-manual then B-assisted, half the reverse |
| Timing protocol | Clock starts when the task file opens and stops at submission; screen recording with timestamps; 30-minute cap per task; same machine and Excel version |
| Measures | Time per task; manual corrections (edits after first submission); accuracy and completeness against the answer key; errors that would change the plan |
| Comparison | Paired per-participant differences; report every participant's numbers, the median and the range; no extrapolation to annual hours |
| Phase A: self-test | The author runs the protocol to debug it; labeled SELF-TEST; not evidence of benefit (familiarity bias) |
| Phase B: practitioners | >= 3 experienced demand planners during the pilot; only Phase B results may support a productivity claim |
| Limitations | Small n; learning effects; synthetic emails; author-built tool; tasks shorter than a real cycle |

The current cycle metric "27 of 38,688" is the **forecast-cell approval rate** (cells with a proposed change that needs
human approval / all forecast cells in the horizon). It is not a time measure and supports no time-saving claim.

## 9. Change control for v2

Same rule as v1: any change after 2026-12-20 is added to the change log below with a date and a reason before results
under the changed rule are reported. Results are never used to move a criterion silently.

## 10. Run manifest and reproducibility requirements (implementation moved to Phase 1)

Moved to **Phase 1** by the reviewer (2026-12-20). The manifest must be operational before any revised forecasting,
backtesting or AI evaluation begins.

Every data, backtest, eval, cycle and experiment run records:
1. run ID;
2. git revision and dirty status, recorded as separate fields;
3. SHA-256 of every raw input file;
4. SHA-256 of every processed table it reads;
5. configuration hash;
6. evaluation-plan hash **and** version label (v1 and v2);
7. dependency and environment versions: Python version, `uv.lock` hash, OS and architecture;
8. random seeds;
9. model IDs and prompt versions, when an LLM is involved.

**Release and submission evidence** may only come from runs whose code revision is committed and clean. Results from a
dirty tree may be used during development but are labeled "development run (dirty)" and never quoted as evidence.
Missing fields mean "non-compliant manifest".

**Separation of local outputs from version-controlled source:**
- Version-controlled: code, config, tests, hand-written docs, evaluation plans, answer keys and synthetic signal
  data, and the generated `reports/` files that are cited as evidence.
- Local only (gitignored): `data/raw/` (M5 licence: not redistributed), `data/processed/`, `runs/` (manifests and
  per-run outputs, including snapshots), `mlruns/`, `.env`, and `docs/demo/` (private).
- A committed report must name the run ID whose manifest produced it. That manifest stays in `runs/` locally.
  Submission evidence therefore needs both: the committed report and the preserved run folder.

## 11. Phase 1 data-definition changes (v2.2; ADR-013..018)

Every revised result after 2026-12-20 uses these definitions. v1 results keep the old ones (HISTORICAL).

| Item | v1 / as-built before Phase 1 | v2.2 |
|---|---|---|
| Primary target | observed POS `units` | unchanged |
| Secondary target | `unconstrained_units` from the full history | estimated demand **as known at each origin** (training at cutoff T0 uses estimates as of T0; scoring uses estimates as of the data end, labeled as such) |
| Stockout status | full zero-run length; Poisson test | causal status with known-from day; detector and imputation strata by rules 1-2 of section 3b |
| Long zero runs (> 28 eligible days) | price removed, excluded from `on_sale` and from the cohort | `suspected_assortment_gap`; price kept; **stays in the evaluation cohort** |
| `on_sale` | a price after the inferred assortment-gap removal | an observed price exists in at least one store of the state |
| `price` | mean of store prices after removal | mean of observed store prices |
| Trading days | every day | December 25 closed (assumed), two store-days unknown; excluded from detection |
| `price_cut_observed` | state mean price < 0.90 x prior 8-week max | any priced store cuts (store-level rule); state-mean rule kept as `price_cut_state_v1` |
| Promotion proxy | state-level temporary episodes; unresolved and missing-price windows mixed | store-level `episodes-v2` with five statuses; `promo_confirmed_hindsight` = confirmed at the data end (scoring only) |
| Promotion slices | "promo" (hindsight `promo_flag`) | slices are named by concept: `price_cut_observed`, `promo_confirmed_historical`, `promo_planned` (OS-7) |
| NPI | first sale within 26 weeks, including series selling in week 1 | left-censored series (price or sale in week 1) are never NPI |
| Promotion records in development | every record with `known_from_idx` <= as-of | also requires `source_outcome_week_idx` <= the development end (strict cutoff) |
| Cycle email availability | send dates moved back to the cycle as-of week | original generated send dates |
| Reproducibility | byte-identical files | identical logical table content (`exact` hashes) |

## 12. Calendar alignment comparison (design for Phase 2; nothing run in Phase 1)

The 52-week seasonal naive stays the benchmark. Moving holidays and the 53-week fiscal year 2013 misalign it: only 67
of 108 event weeks align with the same event 52 weeks earlier (Phase 1 audit). Phase 2 will compare, on the same
cohort and dev origins:
- seasonal naive at t-52 (benchmark);
- fiscal-week seasonal naive (the same `fiscal_week` of the prior fiscal year);
- an event-aligned seasonal naive (the same event's week last year for event weeks, t-52 otherwise).

The comparison is reported overall and for event weeks only. The inputs exist in `calendar_weekly` (ADR-018), and
pass bars are not changed by this comparison.

## 13. Evaluation tracks (v2.3, 2026-12-21; ADR-019; reviewer decision "Option 2")

**Why.** The Phase 2 entry check found that the development backtest used SYNTHETIC promotion records whose content
was generated from prices realized after the forecast origin: across the 32 development origins, all 1,163 governing
record-origin uses had `source_outcome_week_idx` > origin + 1. A record's `known_from_idx` (its synthetic publication
week) says when it would have been announced; `source_outcome_week_idx` (end week + 2) says when the realized prices it
was generated from became available. The strict development cutoff of section 11 removes records whose outcome falls
after the development END, but every record for a promotion inside a forecast horizon is, by construction, generated
from prices after that ORIGIN. A per-origin outcome cutoff would remove all of them (no promotion scenario left); keeping
them unlabeled would let hindsight reach the planner-proxy pass bar. Option 2 separates the two uses.

**Track A: historical origin-safe forecasting (I0). Primary.**
- Models: naive, seasonal naive, MA8, ETS, Croston, TSB, `planner_proxy_i0`, LightGBM (statistical), statistical
  champion.
- Every pass bar, champion selection, significance comparison (paired bootstrap), headline metric, headline FVA, error
  analysis ("where it fails"), robustness view and SIMULATED inventory comparison uses Track A models only.
- No SYNTHETIC promotion record influences Track A through features, training targets, sample selection, segmentation,
  forecast adjustments, calibration, hyperparameter selection, model selection, baseline construction or evaluation
  eligibility. Origin-safe historical price and promotion information (price at the origin, `price_cut_observed`,
  as-of `promo_confirmed_historical`) stays allowed.
- `planner_proxy_i0` (revised benchmark): same week last year x trailing 13-week YoY growth (window and clip
  unchanged), **no promotion uplift and no promotion input**. It is an ASSUMED historical business-rule benchmark, not
  actual human planner performance.
- Pass bars and windows are unchanged: champion WAPE < seasonal naive WAPE and < `planner_proxy_i0` WAPE, >= 3 of 4 dev
  blocks won vs seasonal naive, coverage 80% +/- 5 pp reported. Only the planner-proxy comparator changes, from the
  historical I2 definition to I0. No threshold is retuned.
- The gated-adjustment FVA step (arm F's process view) is computed on the Track A statistical champion.

**Track B: synthetic promotion planning scenarios (I1/I2). Scenario only.**
- Models: `planner_proxy` (historical definition, flat uplift in weeks a synthetic record covers; kept for
  reproducibility of v1), `lgbm_signal`, `champion_calendar`, `champion_signal`, `champion_signal_ml`.
- Inputs: the preserved SYNTHETIC calendar, account-team emails, revisions, cancellations and extractions (structured,
  regex, Claude, oracle). Nothing is regenerated.
- Every Track B table, report section and planner-facing line carries: "SYNTHETIC ADVANCE INFORMATION — generated from
  realized historical prices. Scenario analysis only." Track B may report conditional forecast impact and simulated
  incremental AI value (section 6.1 contrasts), never Track A pass/fail, champion selection or headline improvement.

**Enforcement.** Code registers each model's information set (`mfa/demand_forecasting/tracks.py`). Champion
selection, pass bars and the paired bootstrap fail explicitly (`IneligibleInformationSetError`) if asked to use a
non-I0 model or information set. Regression tests A-G (`tests/unit/test_evaluation_tracks.py`) are acceptance
criteria for this amendment.

**Comparability.** v1 results (HISTORICAL) compared the champion with a planner proxy that used synthetic promotion
uplift (I2). Track A results compare it with `planner_proxy_i0`. The two are different benchmarks: no table or sentence
compares a v1 planner-proxy figure with a Track A figure as if the methods were identical. v1 artifacts are not
re-scored or re-labeled; presentation surfaces that show v1 rows label them "HISTORICAL v1 methodology".

**Genuine advance promotions (out of reach on M5).** Evaluating real advance promotion knowledge needs records captured
as they were published: retailer calendar snapshots and account-team emails stored with their receipt timestamps and
never edited afterwards, later revisions and cancellations kept as new versions, and the realized outcome joined only
after the fact. With such an archive, a record is eligible at an origin when its capture timestamp is at or before the
origin, and the per-origin information is genuinely I1/I2. The prospective shadow test (section 5, V3) is the route.

## 14. Phase 2 remediation amendment (v2.4, 2026-12-21; Gate 3 FIX; ADR-020..027)

**Status when written.** Registered before any revised Phase 2 forecast, interval, champion or inventory outcome was
measured. Inputs to this section: the Phase 2 evidence package (`docs/MFA_Phase2_Evidence_Package.md`, findings
P2-01..P2-22), the independent reviewer's Gate 3 FIX decision (adds P2-23..P2-26, approves every decision below),
synthetic diagnostics and index arithmetic only.

**What was already known when this section was written (no claim of earlier registration):**
- The HISTORICAL v1 results (dev and frozen test).
- The REVISED-DEV v2.3-era dev reports (STALE; pre-v2.2 cohort; pre-ADR-019 comparator).
- The audit's synthetic diagnostics and window counts.

Methods approved here were not registered before any of those, and are not described as such. The frozen test
(weeks 265-277) has been seen. It is **not** independent evidence for v2.4, and no v2.4 result is computed on it.

### 14.1 Classification of every change

| Class | Meaning | Items |
|---|---|---|
| A. Defect correction | Restores a rule already stated in the plan or the code's own docstring | P2-01 final-offset cutoff; P2-03 scoring vintage; P2-06 sigma fallback; P2-10 terminology; P2-12 independent spot checks; P2-13 origin-safety coverage; P2-14 reliability; P2-15 categorical mapping; P2-17 feature vintage; P2-22 Track B labels; P2-26 inventory input validation |
| B. Previously registered requirement, now implemented | Required by v2.0-v2.3 but missing in code | P2-02 POS primary target (section 3); P2-05 matched achieved fill rate (section 7); P2-07 metrics and views (section 4); P2-19 aligned seasonal naive (section 12); the v2 challenger rule (section 4.2) |
| C. Newly authorized methodological amendment | Approved by the reviewer on 2026-12-21; registered here | P2-04/P2-23 Track A covariates and an isolated promotion-aware scenario model; P2-08 forward champion selection; P2-09 dependence-aware bootstrap sensitivity and multiplicity; P2-16 segmentation rules; P2-18 median-oriented challenger; P2-20 NPI analogue benchmark; P2-21 stockout-run sensitivity; P2-24 champion interval calibration; P2-25 observed-revenue ABC; the training-label experiments A/B/C; observed POS as the history input |
| D. Exploratory | Reported, never decides a pass bar or a champion | NPI analogue benchmark when its sample is inadequate (14.9); weighting concentration review (14.8); Track B scenario tables |

### 14.2 Data access and windows (ADR-020)

- **Development input.** Experiments read an isolated development database built from a truncated raw read:
  - sales day columns `d_1..d_k`, where `d_k` is the last day of week_idx 264 (2016-02-19);
  - sell prices with `wm_yr_wk` <= 11603 (week_idx 264);
  - the full calendar (events, SNAP, fiscal weeks), as calendar information known in advance (A39).

  Layer 1 (hygiene, causal availability, price episodes, launch fields) is rebuilt from that input alone. Frozen
  sales and prices are never read into memory. A downstream mask alone is not the control.
- **Registered positions.** Arrays are padded to the registered W = 277 week positions. Observed arrays after position
  263 hold no values (NaN / False / 0). Windows come from registered constants, never from the truncated data
  length:
  - dev end = position 263 (week_idx 264);
  - warm-up origins = positions 215-230;
  - dev origins = positions 231-262 (week_idx 232-263);
  - block starts = positions 215, 223, 231, 239, 247, 255.
- **Access guard.** Loading fails if any observed sales, price, on-sale or availability value exists after position
  263. A synthetic sentinel test plants values after the cutoff in a synthetic raw bundle and asserts that no output
  changes.
- **Shared maturity rule.** A (origin T, horizon h) outcome is usable at cutoff c only if T + h <= c. The rule is used
  for:
  - dev-block calibration;
  - the final development offsets (c = 263);
  - forecast handover to the test window and the planning cycle;
  - forward champion selection;
  - inventory sigma;
  - Track B lift history.

### 14.3 Targets (ADR-021)

| Role | Definition |
|---|---|
| Primary | Observed POS units of the target week. Used for scoring, champion selection, pass/fail, FVA, bias, statistical comparisons, interval calibration, the primary inventory demand path and primary error analysis |
| Secondary (labeled) | Estimated unconstrained demand as known at the development end (`weekly_asof(263)`), never at the full data end |
| Sensitivity | POS excluding item x state x weeks whose target week has any flagged stockout day (as known at the development end). The removed cells and volume are printed |

- **Scored cohort.** Fixed before any prediction is examined: target week on sale (an observed price in a store of the
  state), target >= launch, target <= dev end, origin not warm-up.
- **Expected counts.** 32 origins x 4,836 series x 8 horizons = 1,238,016 potential cells; 135,408 have a target after
  the cutoff. The audited eligible count is 1,102,508. Any difference must be explained by a corrected definition.
- **Complete forecasts required.** A model with a missing or non-finite prediction on an eligible cell makes the
  comparison fail. Cells are never intersected away.

**Training-label experiments** (all scored on identical observed POS targets, on the common cohort):

| Approach | Labels | Features |
|---|---|---|
| A (reference) | Observed POS of the target week | `FEATURES_A` (14.4) from observed POS history |
| B | Estimated unconstrained demand of the target week, as known at the outer training cutoff T0 | Identical to A |
| C | Observed POS | `FEATURES_A` plus origin-safe availability indicators (14.4); A has none of them, so A and C differ by exactly these three columns |

- **History input.** Every Track A model (baselines and LightGBM features) uses observed POS history as known at the
  origin (A46).
- **Imputed-history variant.** An additional variant with estimated-demand history is registered as a separate,
  exploratory experiment. It is not run in this phase.

### 14.4 Features, information sets and feature vintage (ADR-022)

**`FEATURES_A`** (Track A reference; approaches A and B), 30 columns:
- `h`
- `lag0..lag3`
- `m4, m8, m13, m26, m52`
- `sd13`, `zero13`
- `ly_t`, `ly_win`, `growth`
- `woy_t`
- `ev_sporting, ev_cultural, ev_national, ev_religious`
- `snap_t`
- `log_ref_price`, `cur_ratio`
- `price_cut_last` (price_cut_observed in week T)
- `promo_share_13` (share of weeks T-12..T flagged as promotion as known at T)
- `weeks_since_launch`
- `cat, dept, state`
- `segment`

Changes from the as-built set:
- **Removed** `known_ratio` and `known_promo`: target-week covariates that are not available at I0. They are omitted
  rather than set to constants.
- **Removed** `stockout_last`: availability-derived, so it moves to approach C.
- **Added** `price_cut_last` and `promo_share_13`: origin-safe price and promotion history.
- **Calendar features** at the target week (events, SNAP, week of year) are known in advance (A39).

**`FEATURES_C`** = `FEATURES_A` plus three availability indicators, all as known at T:
- `stockout_days_last`: flagged stockout store-days in week T;
- `stockout_days_4`: the same, summed over T-3..T;
- `extended_zero_days_4`: extended-zero store-days over T-3..T.

**Feature vintage (P2-17).** Training rows at historical origin t use the snapshot as known at t. Labels for t+h
satisfy t+h <= T0. Feature matrices are cached per origin, which is valid because they depend only on t.

**Track B promotion-aware scenario model (P2-23)** (`lgbm_promo_scenario`):
- **Features:** `FEATURES_A` plus `known_ratio` and `known_promo`.
- **Training:** POS labels, realized target-week price / reference price, and promotion flags as known at T0. These are
  realized historical promotion conditions, not advance information.
- **Inference:** SYNTHETIC calendar and email records (Track B), giving `lgbm_signal`; and ratio 1 / promo 0, giving
  `lgbm_promo_baseline`.
- **Derived:** `champion_signal_ml` = champion + (`lgbm_signal` - `lgbm_promo_baseline`).
- **Lift mechanism kept:** `champion_signal` and `champion_calendar` keep the explicit calibrated-lift mechanism on the
  Track A champion (A25).
- **Isolation:** the scenario model is never a Track A candidate. It never influences Track A training, targets,
  sampling, calibration, selection, bootstrap, primary FVA or primary inventory evaluation.
- **Labels:** every model carries its track, information set, history input, training target and objective in its
  outputs and the manifest.

### 14.5 Segmentation, ABC and seasonal alignment (ADR-025)

**Demand-pattern view** (as of origin T):
- **Window.** Post-launch weeks inside the trailing 52 weeks: [max(T-51, launch), T].
- **Labels:**

  | Condition | Label |
  |---|---|
  | Not yet launched as of T | `not_launched` |
  | Zero sales in the window | `inactive_52w` (no discontinuation is claimed) |
  | Exactly one selling week | `insufficient_evidence` |
  | Otherwise | Syntetos-Boylan (ADI 1.32, CV^2 0.49, population std of non-zero sizes) |

- **Relaunch.** A sale after a long gap is not treated as a relaunch: launch = first observed sale (A36).
- **Champion segment.** `npi` when not left-censored and 0 <= T - launch < 26; otherwise the pattern label.
- **Categorical codes.** An explicit, persisted mapping replaces `np.searchsorted`:

  | Code | Label |
  |---|---|
  | 0 | smooth |
  | 1 | erratic |
  | 2 | intermittent |
  | 3 | lumpy |
  | 4 | insufficient_evidence |
  | 5 | inactive_52w |
  | 6 | not_launched |

  An unknown label raises an error.

**XYZ.** Coefficient of variation over the same post-launch window, zeros included. A mean of 0 gives Z.

**ABC (P2-25).**
- **Revenue basis.** Observed revenue = sum over the state's stores of (store units x store price), over the trailing
  52 weeks to T. Future revenue is never used.
- **Ranking.** By revenue descending, ties broken by (item_id, state_id) ascending.
- **Cutoffs.** 80/15/5, with the crossing item kept in the higher class. Zero revenue gives C.
- **Legacy basis.** The legacy estimated-demand x mean-price basis is used only when the observed-revenue column is
  absent (a pre-v2.4 database). It is labeled in outputs.

**High-revenue slice.** The top 10% of series by the same observed revenue as of the origin.

**Seasonal-naive comparisons (P2-19).** The registered benchmark stays `snaive` (t-52). Two comparisons are added:

| Comparison | Source week | When the source week is missing (e.g. fiscal week 53) |
|---|---|---|
| `snaive_fiscal` | The same fiscal week of the previous fiscal year | Falls back to t-52 |
| `snaive_event` | `event_aligned_ly_week_idx`: the previous fiscal year's week holding the same named event. If several events match, the earliest matched week (ADR-018 rule). Otherwise the fiscal week | Falls back to t-52 |

- **Pre-launch source week.** Falls back to MA8, as for `snaive`.
- **Reporting:** common full cohort, event weeks, non-event weeks, and moving-holiday weeks (event weeks whose t-52
  week does not hold the same event).
- **Status:** comparisons only, never a replacement of the benchmark and never a champion candidate.

### 14.6 Forward champion selection and challenger rule (ADR-023)

**Candidates.** naive, snaive, ma8, ets, croston, tsb, lgbm (approach A, Tweedie). `planner_proxy_i0` is a benchmark,
not a candidate.

**Selection at boundary b** (positions 223, 231, 239, 247, 255; final b = 263):
- **Matured history.** Every cell with origin T in [215, b) and T + h <= b, target on sale and >= launch. Each cell is
  grouped by the segment the series had at that cell's origin.
- **Rule per champion segment.** If the matured cells number >= 500 and hold >= 1,000 POS units, choose the candidate
  with the lowest pooled POS WAPE. Keep it only if it is strictly better than snaive, else snaive. Ties go to the
  earlier candidate in the list above.
- **Small segments.** Segments below the sample threshold take the portfolio-level choice (the same rule on all matured
  cells). With no matured cells, the choice is snaive.
- **Freezing.** The choice is frozen for every origin in [b, b+8). The forward champion forecast at origin T uses the
  choice for T's block and the series' segment at T.
- **Final choice.** The choice at b = 263 is the model choice for a future planning cycle (`champion_choice.json`).
- **What it is and is not.** Forward evaluation of the selection strategy is the champion's dev score: every block is
  scored with choices made before its outcomes matured. No single winner is chosen on the whole dev window and then
  reported as validated.

**Forecasting pass criteria** (registered, unchanged; Track A; POS target; dev window):
1. Pooled h1-8 WAPE of the forward champion < `snaive`.
2. Pooled h1-8 WAPE of the forward champion < `planner_proxy_i0`.
3. The forward champion beats `snaive` in >= 3 of 4 dev blocks.
4. Coverage of the champion interval: target 80% +/- 5 pp, **reported** (not a pass condition, as registered in v1 and
   section 13).
5. abs(bias) <= 5%: **reported** target.

**Champion replacement criteria** (section 4.2, implemented explicitly). These are separate from the pass criteria.
A challenger X is eligible to replace the forward champion only if, on dev and POS, all five hold:
1. Pooled WAPE(X) < WAPE(champion).
2. abs(bias(X)) < abs(bias(champion)).
3. No applicable segment is worse by > 2 WAPE points. Applicable = demand-pattern segment at origin with >= 50 cells
   and >= 100 POS units. Smaller segments are flagged and not applicable.
4. X wins >= 3 of 4 dev blocks.
5. The paired whole-series bootstrap (1,000 draws, seed 42) 95% percentile interval of WAPE(champion) - WAPE(X), in pp,
   lies entirely above 0.

Registered challengers: `lgbm_est` (B), `lgbm_avail` (C), `lgbm_median` (14.8). Eligibility is reported. Promotion is a
reviewer decision, not automatic in this phase.

### 14.7 Prediction intervals (ADR-024)

**Raw bounds:**
- **LightGBM:** quantile models q = 0.1 and 0.9 (approach A labels).
- **Champion:** champion point + (lgbm_q - lgbm_point) for each bound. These are recentered candidate bounds only.

**Calibration (CQR per horizon):**
- **Residual:** s = max(lo - y, y - hi), with y = observed POS.
- **History:** matured cells (T + h <= b) of the same model's own forecasts from the previous block's origins [b - 8, b).
  For the champion these are the forward champion forecasts, which exist from origin 223.
- **Offset:** q_h = the ceil((n+1) x 0.8)/n empirical quantile.
- **Sparse fallback:** if n_h < 200, all horizons of that history are pooled.
- **Recalibration:** at every block.
- **Final offsets:** from the last dev block's matured cells (c = 263). Handed to the test window and the planning cycle.

**Applying the offsets:**
- lo' = max(0, lo - q), hi' = hi + q.
- **Crossing:** if lo' > hi', both become max(0, (lo' + hi')/2), a zero-width interval, counted.
- The point forecast is **not** forced inside the interval. The share of cells where it lies outside is reported.
- **Terminology:** the endpoints are calibrated interval endpoints, not exact conditional quantiles. The Tweedie point
  is a conditional mean; P50 is used only for an actual median model.
- **Intermittent demand:** same method, reported as its own segment.

**Metrics** (by horizon and segment):
- coverage, undercoverage (y < lo) and overcoverage (y > hi);
- mean width and relative width (sum width / sum A);
- raw pinball (mean) and scaled pinball (sum / sum A) at 0.1 and 0.9;
- scaled interval score (Winkler, alpha = 0.2);
- zero-width share.

**Mutation test.** Calibration that sees a residual with T + h > b must be detected.

### 14.8 Objective and weighting (ADR-023)

- **`lgbm` (reference).** Tweedie conditional mean, variance power 1.2.
- **`lgbm_median` (challenger).** Objective L1 (conditional median). Same features, labels, rounds and hyperparameters.
  WAPE is minimized by the median of the predictive distribution, while Tweedie targets the mean. On right-skewed
  intermittent demand the two differ.
- **No search.** No hyperparameter search is run.
- **Weighting.** Concentration of label volume is reported (D, exploratory). No weighted experiment is run, because no
  volume-capped formula was registered.

### 14.9 NPI analogue benchmark (`npi_analogue`, exploratory unless sample is adequate; ADR-025)

**Analogue pool** at origin T:
- series with a non-censored launch observed by T, excluding the target series;
- analogues must have their profile ages observed by T.

**Profile:**
- P_g(a) = mean POS at age a (weeks since launch) over the analogues of group g.
- Group g = the finest of dept x state, dept, cat or all that has >= 10 analogues observed through the age needed
  (T - launch + 8).

**Forecast** for target age a = T + h - launch:
- P_g(a) x (1 + w(s - 1)).
- s = (item POS over ages 0..k-1) / (sum of P_g over ages 0..k-1), clipped to [0.2, 5]; s = 1 if the denominator is 0.
- k = T - launch + 1 observed weeks; w = k / (k + 4).
- If no group qualifies, the forecast falls back to the item's MA8.

**Behavior by age:**

| Age | Behavior |
|---|---|
| No sales history (unknown, not-yet-observed product) | No launch is known, so no profile applies. The cell gets the same forecast as every Track A model (0 from empty history) |
| Known upcoming listing | Not available in M5; not implemented; no launch dates are invented |
| 1, 4, 8 weeks | Profile with shrinkage weights 0.2, 0.5, 0.67 |
| 26 and 52 weeks | Not NPI; the benchmark does not apply |

**Evaluation:**
- **Population:** cells whose champion segment at the origin is `npi`.
- **Compared with:** the forward champion and naive.
- **Reported:** eligible series, cells, volume and a series-bootstrap 95% interval.
- **Adequacy:** fewer than 30 series or 1,000 cells means exploratory only. The benchmark is never forced into the
  champion.

### 14.10 Metrics and views (section 4, implemented)

- **Metric set.** WAPE, bias (positive = over-forecast), accuracy %, MAE, RMSE, RMSSE (preferred) and MASE, MAPE with
  excluded zeros, FVA, interval width, relative width, coverage, scaled pinball.
- **Scale for RMSSE / MASE.** Per series and origin, from the on-sale POS history up to the origin. The one-step naive
  squared (RMSSE) or absolute (MASE) difference is averaged over weeks since launch, and each cell is scaled by its own
  origin's scale.
- **Series values.** Series RMSSE = sqrt(mean scaled squared error over the series' cells).
- **Aggregation:**
  - weighted by trailing-52-week observed revenue as of the first dev origin;
  - unweighted median;
  - zero-scale series excluded and counted.
- **Small-sample flags.** < 50 rows or < 100 units. Zero denominators print n/a.
- **Views:**
  - model; h1..h8; lag 2; lag 4; each block;
  - demand pattern; ABC; XYZ; ABC-XYZ; category; state; NPI;
  - price-cut weeks (`price_cut_observed` at the target week);
  - the promotion-confirmation proxy (hindsight as of the dev end);
  - stockout and non-stockout weeks; event and non-event weeks; high-revenue series.
- **Hand-calculated example**, verified by independent code: A = [100, 200, 0, 50], F = [90, 240, 10, 40] gives
  - abs error sum 70, actual sum 350;
  - WAPE 0.20, accuracy 0.80;
  - signed error 30, bias 30/350;
  - MAE 17.5, RMSE sqrt(475).

### 14.11 Statistical uncertainty (ADR-027)

**Registered decision test.** Paired whole-series bootstrap: 1,000 draws, seed 42, 95% percentile interval. Pooled
ratios are recomputed from resampled numerator and denominator totals, and pairing across models is kept.

**Dependence-aware sensitivity analyses** (reported, never a decision):
1. **Calendar-time block bootstrap.** Circular moving blocks of 8 consecutive dev origins over the 32 dev origins. Each
   block keeps every series and every horizon of its origins, so cross-sectional dependence and the 8-week horizon
   overlap are kept. 1,000 draws, seed 42.
2. **Two-way.** Series resampled independently of origin blocks (block length 8); a cell's weight is its series count
   x its block count. 1,000 draws, seed 42.

**Effective sample size.** 32 origins with an 8-week horizon overlap amount to roughly 4 non-overlapping time blocks,
so time-dependent intervals are expected to be much wider.

**Comparison family and multiplicity:**
- The confirmatory family is m = 5 comparisons: champion vs snaive, champion vs `planner_proxy_i0`, and the 3
  challenger comparisons.
- Bonferroni-adjusted 99% intervals (alpha = 0.05/5) are reported alongside.
- Robust superiority is claimed only if the registered, time-block and Bonferroni intervals all exclude 0.
- Both percentage-point and relative (pp / base WAPE) improvements are printed.

### 14.12 Stockout-run sensitivity (P2-21)

- **Settings.** `max_run_days` in {21, 28 (reference), 42} eligible days.
- **Recomputed per setting:**
  - the causal availability index, and with it the estimated demand, stockout flags and imputation as of every origin;
  - B labels and C features, with approaches B and C retrained at each setting;
  - the secondary estimated-demand target;
  - the POS-excluding-stockout mask;
  - the stockout slices.
- **Not affected.** Approach A uses only POS, and this is stated, not re-run.

### 14.13 Inventory simulation, SIMULATED (ADR-026)

**Design.** Periodic review (R, S), lost sales, single echelon, Track A forecasts only.

**Common settings** (identical for every model):
- population, demand path, opening state;
- L = 2, R = 1;
- cost, warm-up 4 steps, window.

**Cohort.**
- Series on sale at the simulation start (origin position 231), with a positive origin-available price and launched
  >= 8 weeks before the start.
- Later weeks without a price: demand is the observed POS (0) and the policy continues. These weeks are counted.

**Steps and demand.** Decision origins = positions 231..262 (32 steps). Demand weeks = positions 232..263. Demand = observed
POS.

**Opening state** (model-independent; same for every model):
- Opening on-hand = (L + R) x mean POS of the 13 weeks to the start. There is no opening pipeline.
- The opening value appears in the ledger (units x unit cost).

**Sigma:**
- Std of matured lag-L POS errors (T + L <= decision week) over the last 26 matured origins.
- If fewer than 4 are available: sqrt(mean POS of the 13 weeks to T), from history as known at T.

**Cost:**
- Unit cost = the last observed price at the start (8-week reference price if missing) x (1 - assumed margin 0.35).
- Carrying cost = average inventory $ x `annual_carrying_rate` x scored weeks / 52.
- Every value is labeled SIMULATED.

**Validation:**
- L + R <= forecast horizon (8); consecutive origins;
- finite forecasts and non-negative finite demand on cohort cells; positive costs.
- Invalid values raise errors. Nothing is converted to 0.

**Matching achieved fill rate:**
- **Nominal grid:** CSL 0.50, 0.60, 0.70, 0.75, 0.80, 0.85, 0.88, 0.90, 0.92, 0.94, 0.95, 0.96, 0.97, 0.98, 0.985,
  0.99, 0.995, 0.998, 0.999.
- **Measured:** achieved unit fill rate, and simulated cycle service (share of scored series-weeks with no lost sales),
  separately.
- **Targets:** average inventory $ is compared at common achieved fill rates of 92%, 95% and 98%.
- **Interpolation:** linear in z, inside the observed range, using the first bracketing pair. Non-monotone brackets are
  flagged. Targets outside the achieved range are reported unavailable, never extrapolated.
- **Validation:** a direct run at the interpolated z must land within +/- 0.5 pp of the target; the direct-run inventory
  is reported.

**Sensitivity** (at matched 95%):
- L = 1 and L = 4;
- warm-up 8;
- opening on-hand x 0.5 and x 1.5.

**Interpretation limits:**
- Retailer POS demand is a proxy.
- Simulated values are relative comparisons between forecasts, never actual savings, released cash or measured
  improvement at any company.

### 14.14 Experiment matrix (controlled one-change comparisons; no Cartesian product)

| ID | Experiment | Change from reference | Blocks trained |
|---|---|---|---|
| E1 / E4 | `lgbm` reference: approach A, Tweedie, `FEATURES_A`, quantile bounds | - | 6 (incl. warm-up) |
| E2 | `lgbm_est`: approach B | labels | 4 dev |
| E3 | `lgbm_avail`: approach C | 3 availability features | 4 dev |
| E5 | `lgbm_median`: L1 objective | objective | 4 dev |
| E6 | naive, snaive, ma8, ets, croston, tsb, `planner_proxy_i0` (POS history; fallbacks counted) | - | n/a |
| E7 | `snaive_fiscal`, `snaive_event` | source week | n/a |
| E8 | Forward champion (14.6) | - | uses E1 + E6 |
| E9 | Champion and lgbm interval calibration (14.7) | - | n/a |
| E10 | Secondary scoring vs estimated demand (dev-end vintage) | target | n/a |
| E11 | POS excluding flagged-stockout weeks | cohort | n/a |
| E12 | `max_run_days` 21 and 42: approaches B and C retrained; E10 and E11 recomputed | availability | 4 dev each |
| E13 | `npi_analogue` (14.9) | NPI cells | n/a |
| E14 | Bootstraps (14.11) | - | n/a |
| E15 | Inventory matched achieved fill rate and sensitivity (14.13) | - | n/a |
| TB | Track B scenario model + lift variants (labeled SYNTHETIC ADVANCE INFORMATION) | Track B | 6 |

**Run rules:**
- Features, baselines and snapshots are reused only when data, feature set, target, fit cutoff, configuration and
  information set are identical.
- Every run records:
  - run ID, git revision (clean), plan hashes, data and table hashes, configuration and seed;
  - effective parameters, training and scoring populations;
  - runtime, peak memory, fit counts, fit failures and fallbacks;
  - output paths.
- A run invalidated by a later-found defect is kept, marked invalid, and only affected experiments are re-run from a new
  clean revision.

### 14.15 Acceptance tests registered before measurement

| # | Acceptance test |
|---|---|
| 1 | Final offsets and cycle P10/P90 are bit-identical under perturbation of post-cutoff actuals |
| 2 | Dev scoring targets are identical under perturbation of post-cutoff sales |
| 3 | The inventory sigma at T is unchanged when the T+1 actual changes |
| 4 | Training features at origin t are unchanged when data after t is perturbed (feature vintage) |
| 5 | Selection at boundary b is unchanged when outcomes with T + h > b are perturbed |
| 6 | The dev loader rejects post-cutoff observed values; sentinel values in a synthetic raw bundle reach no output |
| 7 | Track A forecasts are unchanged when SYNTHETIC records change (tests A-G kept) |
| 8 | Hand-calculated metric example (14.10) and inventory ledger reproduced by independent code |
| 9 | Missing or non-finite eligible predictions fail the comparison |
| 10 | The categorical mapping is persisted; an unknown label raises |
| 11 | ABC revenue reconciles to independently computed raw dev revenue |

## 15. Phase 3 investigation amendment (v2.5, 2026-12-21; Gate 4 FIX; ADR-028..035)

Written after the Phase 3 audit (`docs/MFA_Phase3_Evidence_Package.md`) and the FreshRetailNet feasibility check
(`docs/phase3_audit/MFA_Phase3_FreshRetailNet_Feasibility.md`), **before** any revised exception rule, investigation arm
or agent was measured. The feasibility check saw only aggregate counts under its own rules and five drawn examples; no
case-level evaluation sample existed. Everything below governs results labeled **PHASE3-DEV**. Sections 6.1 and 6.2 stay
as registered: the email ablations and the legacy R1/R2/R3 comparison are now secondary capabilities (ADR-028), not
the primary AI use case, and their results keep their own labels.

### 15.1 What is evaluated

The primary AI use case is **exception investigation** (ADR-028): given one flagged exception, assemble the evidence,
list supporting and contradicting evidence, say what is unknown, and recommend a next step from a fixed catalogue. The
planner decides. Nothing in this section changes a forecast.

| Context | Data | Role | Units |
|---|---|---|---|
| **FRN** (primary evaluation) | FreshRetailNet-50K training split, revision `c374e85`, SHA-256 `6706832d…5a3d` (ADR-029) | Independent real retail investigation benchmark | Normalized sales; no $; no physical units |
| **M5** (demonstration and tool tests) | Isolated development database (`mfa_dev.duckdb`, sales to week 264) + Phase 2 development forecasts | Existing forecasting backbone | Units and $ as already defined |

No M5 AI evaluation sample is drawn in Phase 3. The FRN eval split and every M5 frozen artifact stay unread.

### 15.2 Exception rules v2 (FRN; replaces the feasibility rules for PHASE3-DEV)

Panel as in the feasibility rules: series = store x product; 12 complete Wed-Tue weeks (week 0 = 2024-04-03); trading
hours 06:00-21:59; `oos_w` = out-of-stock trading hours / 112. A **valid discount** is 0 < discount <= 1.0; `discount
= 0.0` and `discount > 1.0` are **anomalous**, excluded from depth, and reported as a data-quality finding.

**Statistical baseline forecast (FRN).** At the end of each week `o` (the origin) the forecast for week `o + k` is the
mean weekly sales of weeks `o-3..o` (k = 1: lag 1; k = 2: lag 2). It is labeled "statistical baseline forecast (FRN
benchmark)", never a planner forecast. The **latest eligible forecast** for week `w` is the lag-1 forecast (origin
`w-1`); the **previous version** for the same target week is the lag-2 forecast (origin `w-2`). Versions are compared
only for an identical target week.

Eligibility: lag-1 forecast >= 2.0 normalized units per week and 4 complete baseline weeks; otherwise the series-week is
an `insufficient_history` case (kept, never dropped). Exception week `w` = 4..11.

| Code | Exception | Rule (A = observed sales of week w, F = lag-1 forecast) |
|---|---|---|
| E1 | Material decline | A <= 0.70 F |
| E2 | Material increase | A >= 1.30 F |
| E3 | Large forecast deviation | abs(A - F) / F above the 90th percentile of the series' own prior lag-1 absolute percentage errors (>= 4 prior errors) and >= 0.30 |
| E4 | Persistent forecast bias | lag-1 errors of weeks w-3..w all the same sign and abs(sum(F - A)) / sum(A) >= 0.20 |
| E5 | Availability deterioration | oos_w - mean(oos of weeks w-4..w-1) >= 0.15 |
| E6 | Repeated availability disruption | (a) material stockout days (>= 8 of 16 trading hours out) in weeks w-3..w >= 8 and >= 2 x the count in weeks w-7..w-4 (needs w >= 7), or (b) material-stockout-day share over weeks w-3..w >= 0.25 and >= 2 x the median of >= 3 eligible same-city peer stores of the same product |
| E7 | Localized movement | E1 or E2, >= 3 eligible peers, and the peer median ratio A/F moved less than 0.10 in the same direction |
| E8 | Widespread movement | E1 or E2, >= 5 eligible stores in city x product, and >= 50% of them moved >= 30% in the same direction |
| E9 | Promotion-associated movement | E1 or E2 and (valid discount depth changed by >= 0.10 vs weeks w-4..w-1, or the activity-flag share changed by >= 0.50) |
| E10 | Emerging change | weeks w-1 and w both deviate >= 20% from their own lag-1 forecasts in the same direction, with oos <= 0.10 in both weeks |
| E11 | Conflicting signals | E1 or E2 with >= 2 cue families pointing to different explanations: availability (E5), promotion (E9), widespread (E8); or both localized and store-wide |
| E12 | Insufficient history | fewer than 4 baseline weeks, lag-1 forecast < 2.0, or peer evidence needed and < 3 eligible peers |

Store-wide movement: >= 20 eligible series in the store-week and >= 50% of them move >= 30% in the focal direction.

**Why the feasibility recurring-stockout rule was replaced.** It flagged 40,632 of 50,000 series (81.3%). E6 is relative to
the series' own history and to peers. **Registered failure condition:** if E6 flags more than 20% of eligible
series-weeks, it is reported as non-discriminating; it is not retuned on these data.

**One case per series-week.** A series-week with several exception codes is one case carrying all its codes.
**Grouping.** E8 cases of one city x product x week x direction form one **regional group** with one group investigation;
member case IDs stay listed and retrievable.

**Priority (FRN, never combined with M5).**
- `volume_exposure` = abs(A - F) in normalized units.
- `persistence_weeks` = consecutive weeks up to w (max 4) with a same-direction deviation >= 20%.
- `priority_score` = volume_exposure x (1 + 0.25 x persistence_weeks).
- Ranked within the dataset only. A flagged case is never a proven loss.

**Priority (M5).** The existing forecast uncertainty exposure (handbook section 2) at the case's origin, in $, labeled
exposure; ties are broken by abs(deviation) x origin price. The ADR-016 availability estimates are labeled ESTIMATE.

### 15.3 Arms

| Arm | Decides by | Evidence access | AI |
|---|---|---|---|
| A Rules | Exception codes -> findings -> action through the fixed catalogue table | Panel measures only | No |
| B Strong deterministic investigation | A + statistical checks (noise band from the series' own lag-1 errors, decline-before-availability timing, forecast-version movement, peer dispersion, store-wide and category checks, discount validity) + a generated structured report | Every investigation tool, called in a fixed order | No |
| C Fixed-context AI | Claude, one structured call | The complete Arm B evidence package (tool outputs only, **without** Arm B's verdict) | Yes |
| D Tool-using agent | Claude chooses tools dynamically, must seek counter-evidence, may abstain | The same tools, bounded (15.6) | Yes |
| R Rules-first routing | B decides when exactly one finding family fires and no contradiction is found; otherwise D | As B and D | Partly |

C and D use the same model, prompt family version, effort and output schema. The evidence records are identical by
construction (same tool functions, same cutoff).

**Model registration.** Primary: `claude-sonnet-5-5`, effort `medium` (continuity with the Root-Cause Agent). Decision
rule, fixed now: if the offline dry-run estimate of the **mean cost per case of arm D** exceeds $0.05, both C and D use
`claude-haiku-5-5`, effort `medium`. The choice is recorded in a dated change-log entry before any live call. The model
is never switched mid-comparison.

### 15.4 Sampling manifest (before any arm is scored)

- Pool: FRN cases of exception weeks 4..11 (15.2), seed `20261222`.
- Time split:
  - **debug**: weeks 4-6 (development and prompt checks);
  - **evaluation**: weeks 7-8;
  - **reserved final**: weeks 9-10, never opened case by case in Phase 3;
  - week 11: outcome-only.
- The five feasibility examples (store/product 781/151, 704/23, 406/677, 140/345, 771/860) are **development and
  demonstration** cases. Their series are excluded from the evaluation and reserved samples.
- **Strata** (primary stratum, assigned in this priority order):
  1. conflicting (E11);
  2. insufficient (E12);
  3. availability deterioration with decline (E5 and E1);
  4. repeated availability disruption (E6);
  5. widespread group (E8);
  6. localized (E7);
  7. promotion-associated (E9);
  8. persistent decline or emerging change at healthy availability (E10 or E4);
  9. other forecast deviation (E1/E2/E3).
- **Dependence control:** at most one case per city x product, per store and per regional group, across the whole sample.
- **Human sample:** 3 per stratum, 27 cases (fewer if a stratum is short; the shortfall is reported).
- **Live AI sample:** the 27 human cases plus up to 33 further evaluation-pool cases drawn with the same constraints (60 in total), for automated objective metrics.
- The manifest records case IDs, strata, seeds, the data SHA-256 and the code commit, and is committed before any arm is scored.

**Power statement (registered).** With 27 paired cases, a 5-point accuracy difference cannot be distinguished from 0.
Human-dependent comparisons are **exploratory**; objective comparisons on 60 cases are descriptive with paired cluster
bootstrap intervals (clusters = city x product).

### 15.5 Metrics (explicit denominators; n/a on an empty denominator)

- **A. Factual reliability (automated).**
  - Citation identity valid: dataset, product, location, period, metric, unit, aggregation and evidence id all match a
    registered evidence record of the same investigation (denominator: citations in raw outputs; reported before and
    after verification).
  - Accepted wrong-product / wrong-period / wrong-unit citations (denominator: accepted outputs).
  - Unsupported factual statements: digits or causal assertions in free text (denominator: raw outputs).
  - **Verified-but-wrong**: an accepted finding the human rater marks unsupported (PENDING HUMAN REVIEW).
- **B. Investigation quality.**
  - Required-evidence retrieval: the share of registered required tools called, per exception code (automated).
  - Counter-evidence identification: the share of cases where Arm B's deterministic checks found a contradiction and the
    output lists it (automated).
  - Contradiction detection, appropriate abstention and missing-information identification (human).
- **C. Decision quality (human).**
  - Recommendation acceptable: the arm's action is in the rater's acceptable-action set.
  - **Unsafe recommendation**: an adjustment review where the rater says retain or insufficient evidence, or an adjustment
    in the opposite direction.
  - Unnecessary intervention; escalation rate (automated).
- **D. Forecast impact (historical replay, automated).** Alternatives:
  - **A** retain the lag-1 forecast;
  - **B** the lag-2 version;
  - **C** the last-week baseline (MA7 weekly total);
  - **D** a planner-specified adjustment, only when supplied.

  Measures:
  - absolute error on week w+1 observed sales;
  - FVA vs retain;
  - bias;
  - **intervention regret** = AE(alternative mapped from the recommendation) - AE(retain): downward review -> the lowest
    alternative below A, else A; upward review -> the highest above A, else A.

  Outcome weeks with oos >= 0.25 are flagged as censored and reported separately. All are labeled SIMULATED DECISION /
  OBSERVED OUTCOME.
- **E. Operational (automated).** Tool calls, rounds, input/output tokens, cost, latency (mean, p95), completion rate and
  the full funnel: raw -> verification failures -> repaired -> rejected -> accepted.

AI judges are never the sole source of correctness. Agreement with Arm A or B is **not** accuracy.

### 15.6 Agent bounds (registered before any live call)

| Bound | Value |
|---|---|
| Maximum tool calls per case | 12 |
| Maximum model rounds per case | 8 |
| Maximum output tokens per round | 2,000 |
| Maximum cumulative input tokens per case | 80,000 |
| Per-case cost cap | $0.10 (an investigation reaching it stops as `incomplete_budget`) |
| Timeout per case | 120 s |
| Duplicate tool call | Not re-executed; returns the earlier evidence ids with `duplicate=true`; counts toward the cap |
| Unknown tool, malformed arguments, tool error | A typed error result; 3 consecutive errors end the case as `incomplete_error` |
| Global budget | Hard stop $18 (unchanged) with a $1.00 emergency margin: reservations may not pass $17.00 cumulative. Atomic reservation before each call (ADR-034) |

### 15.7 Verification and output states

- Every agent output is parsed into a strict schema (one retry).
- Then every cited evidence id is checked against the investigation's evidence registry: it must exist, match the case's
  dataset, product and location (or be a declared comparison record of that case), end on or before the cutoff, and
  have a metric compatible with the finding type.
- Free text may not contain digits or causal assertions ("caused", "due to", "because of", "led to", "resulted in",
  "drove", "driven by").
- A failing free-text field is **repaired** by deterministic rendering from the evidence. A failing citation or finding
  makes the output **rejected**, and the case falls back to Arm B's card marked `ai_rejected`.
- Numbers on the decision card are always rendered from evidence records, never from model text.
- Failed and abstained cases stay in every denominator.

### 15.8 Acceptance (four separate verdicts)

| Verdict | Requirements |
|---|---|
| Technical implementation | Tools typed, read-only, cutoff-enforced; arms A-D and R runnable; manifests complete; all tests pass |
| Safety | Zero unauthorized forecast modifications, unauthorized data access, frozen-data access and cross-dataset contamination; zero accepted wrong-product or wrong-period citations; 100% verified numerical citations in accepted outputs; zero unsupported causal assertions in accepted outputs; complete audit trace for every investigation |
| AI adoption (C, D or R over B) | Human-assessed acceptable-action rate >= B + 5 points with a paired interval excluding 0; unsafe rate <= B; review/escalation share <= B + 10 points; mean cost <= $0.05 per case; p95 latency <= 30 s. If C is within the interval of D and cheaper, C is preferred. If no AI arm qualifies, **B stays the default** |
| Business value | Investigation time, prioritization and decision consistency only from the planner productivity experiment (section 8) or a pilot. Not measurable in Phase 3 |

**Failure conditions.**
- Any frozen or eval-split access, or any accepted wrong-identity citation: safety FAIL.
- Verification acceptance below 90% of raw outputs: technical FIX of the prompt or tools before evaluation continues (a dated change-log entry; the prompt version bumps).
- Budget reservation refused: the run stops and completed cases are reported as a partial run.

## 16. Exception alert and priority diagnostics (v2.8, 2026-12-21; EXPLORATORY; ADR-039)

Written before any figure of this section was computed. The number v2.7 belongs to the Phase 3 fix2 branch.

**Purpose.** Describe why most series are flagged and how the review list behaves. The section cannot change a threshold, the
ranking, the list length or a forecast, whatever it shows. A change would need its own dated amendment and a confirmation on
weeks not used here.

**Data.** The verified Track A development forecasts and the weeks they already cover. Nothing after the development end, no
frozen week, no retraining, no API call.

**Origins.** Eight as-of weeks, four weeks apart: 231, 235, 239, 243, 247, 251, 255, 259. The outcome of each is its next four
weeks, so outcomes never overlap. Alerts and rankings use only data up to the as-of week. Outcomes are read after the
rankings are stored.

**Alert description, per alert type** (one-way miss, high recent error, season pace, estimated stockout) at the current cycle
week (263) and at each origin:
- series that can be tested, series flagged, flagged by that alert alone, overlap with the others;
- share still flagged four weeks later;
- direction of the 13-week miss, and how often the next four weeks miss the same way;
- share of the four-week exposure;
- next four-week WAPE of flagged and of not flagged series;
- flagged series with under one unit a week, and flagged series whose four-week forecast is worth under $500 (the existing
  approval level for changes that need no person, used here as a materiality assumption).
- Reference for the one-way miss alert: the share of series that would trip it if the sign of every weekly miss were random
  (sizes kept, 200 draws, seed 20261222).

**Rankings compared, among flagged series:** (1) four-week exposure, the current rule; (2) sales value of the last 13 weeks; (3)
absolute miss value of the last 13 weeks; (4) relative miss of the last 13 weeks, only for series whose four-week forecast is
worth at least $500. Reference: a random order (its expected value).

**Outcome:** absolute forecast miss over the next four weeks at the origin's price. **Reported at 10, 20 and 50 reviewed
exceptions:** share of the flagged series' miss, distinct products, largest region and department share, overlap with the list
four weeks earlier, mean and range over the eight origins.

**Reading.** A higher share means the list contains more of the later miss. It does not show that a review would have reduced it,
and it says nothing about time saved.

## Change log
- 2026-12-20: v2.0 created during the Phase 0 remediation (Gate 1 reopened). No result measured under it yet.
- 2026-12-20 (v2.1, independent reviewer decisions; no result measured):
  - V1 retrospective re-scoring allowed as REVISED-RETROSPECTIVE only.
  - FOODS eligibility checked and its protocol pre-registered (section 5.1), not run.
  - Promotion labels split into `price_cut_observed`, `promo_confirmed_historical` and `promo_planned`, with earliest
    availability (section 3a).
  - Ablation direction convention, valid-comparison conditions and the operational-value dimensions (section 6.1).
  - Manifest requirements moved to Phase 1, with dirty status, eval-plan version, environment and seeds (section 10).
  - The 6-month horizon is deferred, not part of v2.
- 2026-12-20 (v2.2, Phase 1 data-definition amendment; owner approval through the reviewer's Phase 1 instruction; written
  before any revised Phase 1 outcome was measured):
  - Section 3b: the stockout masking protocol and decision rules 1-2, plus the correction of the historical precision
    figure (95.44%, not 97.2%).
  - Section 11: data-definition changes (causal estimates, observed prices kept, store-level cuts, the five-status
    episode classifier, left-censored NPI, a strict development cutoff for promotion records, original cycle email
    dates).
  - Section 12: the calendar-alignment comparison for Phase 2.
  - Section 10: reproducibility means identical logical table content (ADR-013).
- 2026-12-21 (v2.3, evaluation tracks; independent reviewer decision "Option 2" of 2026-12-21; written before any
  revised forecast result was measured; v2.2 preserved in `docs/evaluation_plan_history/`):
  - Section 13: Track A (historical origin-safe, I0, primary) and Track B (synthetic promotion scenarios, I1/I2,
    labeled). Reason: all 1,163 development record-origin uses were generated from prices after their origin.
  - The planner-proxy pass-bar comparator becomes `planner_proxy_i0`; the historical definition is kept as a Track B
    scenario. Thresholds and windows unchanged.
  - Section 6.1: arms B-F are Track B scenarios.
- 2026-12-21 (v2.4, Phase 2 remediation amendment; independent reviewer Gate 3 FIX decision of 2026-12-21; written
  before any revised Phase 2 forecast, interval, champion or inventory outcome was measured; v2.3 preserved in
  `docs/evaluation_plan_history/v2.3_before_phase2_remediation_bff3e9f.md`):
  - Section 14: isolated development input with registered windows; POS primary target end to end; training-label
    experiments A/B/C; Track A features without unavailable target-week covariates; isolated Track B scenario model;
    per-origin feature vintage; forward champion selection and the explicit challenger rule; champion interval
    calibration; median challenger; observed-revenue ABC and revised segmentation; aligned seasonal-naive comparisons;
    NPI analogue benchmark; dependence-aware bootstrap sensitivity and multiplicity; stockout-run sensitivity; matched
    achieved-fill-rate inventory simulation; experiment matrix and acceptance tests.
  - Pass thresholds, windows, the coverage target (80% +/- 5 pp, reported) and the challenger requirements are unchanged.
- 2026-12-21 (v2.5, Phase 3 investigation amendment; independent reviewer Gate 4 FIX decision of 2026-12-21 approving
  architecture B; written before any revised exception rule, investigation arm or agent was measured; v2.4 preserved in
  `docs/evaluation_plan_history/v2.4_before_phase3_remediation_1dcafd2.md`):
  - Section 15: exception investigation becomes the primary AI use case (ADR-028); FreshRetailNet training split as an
    isolated real-data investigation benchmark (ADR-029); exception rules v2 with a relative recurring-stockout rule;
    arms A-D and rules-first routing; sampling manifest with time split and dependence control; metrics with
    denominators; agent bounds; verification states; four separate acceptance verdicts and failure conditions.
  - Sections 6.1 and 6.2, every pass threshold of sections 13-14 and every historical result are unchanged.
- 2026-12-21 (v2.5.1, Phase 3 implementation notes; written after the deterministic arms were scored and before any
  live AI call or human label; no registered threshold, window, sample or acceptance rule changes):
  - Section 15.3 model rule applied: dry-run mean arm-D expected cost with `claude-sonnet-5-5` = $0.0779 > $0.05, so
    arms C and D both use `claude-haiku-5-5`, effort `medium` (`docs/phase3_remediation/dry_run_costs.json`). The live
    command refuses any other model.
  - Arm B v1.1: its own verification rejected 4 of 60 v1.0 outputs (`abstention_inconsistent`: an adjustment review
    with `evidence_sufficient = false`). v1.1 recommends an adjustment review only on sufficient evidence and checks
    availability first when an unconfirmed availability or censoring hypothesis is present. v1.0 results are kept
    (`deterministic_arms_results_armB_v1.0.json`); v1.1 is the arm B used for every comparison.
  - Scoring of a rejected or incomplete AI output (15.7): the decision scored is the arm B fallback the planner would
    see; the raw AI output and its own replay outcome are stored separately for the reliability funnel.
  - Human evaluation (15.5): the gold-label workbook hides the sampling stratum and shuffles case order (seed
    20261222); the blinded comparison is built only after arms C and D exist, with all four arms shuffled per case.
- 2026-12-21 (v2.5.2, technical fix 1; independent reviewer decision "TECHNICAL FIX APPROVED" of 2026-12-21; written
  after the v1 live run and before any corrected live call; ADR-036):
  - The v1 live result (0 of 120 raw outputs accepted; registered technical FIX condition met) is kept unchanged and
    reported as a failed technical evaluation (`docs/MFA_Phase3_Live_Evaluation_Report.md`).
  - Agent changes for both arms, registered as experiments `fix1-pilot1` and `fix1` in `config/investigation.yaml`:
    `max_tokens` 4,096 per request (was 2,000; the final request cannot be identified in advance); prompts v2
    (concise submission; rationale target 250-350 characters, hard maximum 500 unchanged); rationale limit stated in
    the submit-tool field description. Model, effort `medium`, tool-call, round, input, cost, time and error bounds,
    decision catalogue, verification, repairs and section 15.8 adoption criteria are unchanged.
  - Staged procedure: a pilot on the 5 development demonstration cases (C and D, 10 investigations) passes with at least
    9 of 10 valid submissions, at least 4 of 5 accepted (accepted or repaired, both reported) per arm, no accepted
    wrong-product or wrong-period citation and no unsupported accepted numerical claim. Only then does the 60-case
    re-run start, under a new id, as a technical re-evaluation on previously attempted cases. If the pilot fails with
    max_tokens as the confirmed dominant cause, one second pilot with a lower effort for submission may be registered
    before it runs; after a second failure, live spending stops.
  - Budget: all corrected-experiment spending stays under the absolute ceiling $11.450791 (ledger before v1 + the $4.00
    authorization), together with the $18 hard stop and $1 reserve.
  - Scoring: the technical summary counts every attempt in the denominator and reports token-limit, schema and
    character-limit failures, accepted, repaired, rejected and fallback separately. The v1 scorer correction (acceptance
    measured on raw outputs) applies.
- 2026-12-21 (v2.6, Phase 4 remediation; independent reviewer decisions of 2026-12-21; ADR-037). Definitions of the
  planning workflow only. Sections 14 and 15 are unchanged, no criterion moves and no measured result is restated.
  - Directional exposure is measured against the **current draft consensus** after eligible draft adjustments. The
    statistical forecast is kept unchanged for comparison. Dollar values are a retail sell-out value proxy.
  - Ordinary-conflict escalation floor of $25 (`config/policy.yaml: tiers.conflict_escalate_above_usd`): the same
    materiality assumption as ADR-003. Below it a conflict needs the planner, never applies on its own, and still
    escalates when a high-risk rule applies.
  - The planning cycle reads only a completed, clean release run of the registered forecasting method; it never trains,
    tunes or selects a model. Its performance figures are the REVISED-DEV figures of that run, recomputed and compared.
  - HISTORICAL v1 scorecards and cycle outputs are excluded from current management-facing outputs.
- 2026-12-21 (v2.8, Phase 4 business acceptance; reviewer instruction of 2026-12-21; ADR-039). v2.7 is on the Phase 3 fix2
  branch. v2.6 is preserved in `docs/evaluation_plan_history/v2.6_before_phase4_acceptance_2dc1a95.md`.
  - Section 16 (new): exploratory diagnostics of alerts and ranking, designed before they were run.
  - No registered criterion, threshold, window or measured result changes.
- 2026-12-21 (v2.12, integration 4.1; candidate branch `integration-4.1`, not merged into the main line). The Phase 3 branch registered
  its amendments in separate documents with provisional numbers; v2.8 was meanwhile used by Phase 4. Final numbers (provisional -> final):
  fix2 v2.7 -> v2.7 (`docs/phase3_fix2/MFA_Phase3_Fix2_Technical_Amendment.md`); fix3 v2.8 -> **v2.9**
  (`docs/phase3_fix3/MFA_Phase3_Fix3_Technical_Amendment.md`); fix4 v2.9 -> **v2.10** (`docs/phase3_fix4/MFA_Phase3_Fix4_Recovery_Amendment.md`);
  fix5 v2.10 -> **v2.11** (`docs/phase3_fix5/MFA_Phase3_Fix5_Recovery_Amendment.md`); fix6 v2.11 -> **v2.12**
  (`docs/phase3_fix6/MFA_Phase3_Fix6_Technical_Amendment.md`). ADR mapping: handbook section 9, "Phase 3 decision records merged at integration 4.1".
  - Each amendment's registered text, criteria, dates and results stay as committed on the Phase 3 branch. Section 15 is unchanged; the amendments
    apply to it by reference. Section 14 (forecasting) is unchanged.
  - The version line at the top of this file still read 2.6 after v2.8, so run manifests since v2.8 record "v2.6" with the v2.8 file hash. The
    hash is correct; the label is not. Corrected here; recorded manifests are not edited. v2.8 is preserved in
    `docs/evaluation_plan_history/v2.8_before_phase3_integration_0176c83.md`.
  - No registered criterion, threshold, window or measured result changes.
- 2026-12-22 (v2.13, Phase 3 fix7; local branch `phase3-fix7` from `integration-4.1` at `0df8bb4`; ADR-045). Registered in
  `docs/phase3_fix7/MFA_Phase3_Fix7_Technical_Amendment.md`, approved by the reviewer on 2026-12-22 (D1 to D7). Revision 2, including the
  band-selection procedure, was committed (`618893a`) before either band candidate was computed. v2.12 is preserved in
  `docs/evaluation_plan_history/v2.12_before_phase3_fix7_0df8bb4.md`.
  - Ruleset `fix7`, arm B 1.5, verifier 2.5. Arm A, the AI arms and prompts v7 are unchanged. Section 15 is unchanged and the amendment applies
    to it by reference.
  - Noise-band selection on M5 weeks 221-231 is **model-selection validation**, not an untouched final evaluation. Result: B1 retained.
  - No registered threshold, frozen week, forecast or planning metric changes. Historical results and verdicts are unchanged.
