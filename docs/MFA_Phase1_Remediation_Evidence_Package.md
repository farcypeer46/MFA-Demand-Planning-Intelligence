# Phase 1 remediation: consolidated evidence package (for independent Gate 2 review)

Date 2026-12-20. Scope: Phase 1 (data quality and preparation) only. Phase 2 has not been started.
No forecasting model was trained. `make backtest`, `make cycle` and `make eval-final` were not run. No frozen-test
inbox, label or agent case was read. No live LLM call was made (spend unchanged at $7.451). Nothing was pushed.

Every number below is copied from a generated, committed file: `reports/` (run outputs) or
`docs/phase1_remediation/evidence.json` (produced by the read-only script `docs/phase1_remediation/evidence.py`).
v1 figures are HISTORICAL and were not re-scored.

**Summary.**
- **Origin safety:** all OS checks show **zero unexpected differences**: the 25 fixture tests, plus the real-data
  check at 4 development origins (perturbation and truncation).
- **Reconciliation:** the data rebuild reconciles at all six levels and matches every expected audit total exactly.
- **Reproducibility:** two release rebuilds give identical logical hashes for all 13 tables.
- **Detectors:** the stockout detectors were compared on identical SYNTHETIC masks under the pre-registered rules.
  Poisson stays. Imputation is withheld for slow sellers.
- **Open limits:** see section 11. The main ones:
  - the end-to-end integration test was deliberately not run, because it trains models;
  - overall test coverage is below target without that test;
  - two documented items are deferred to Phase 2.

---

## 1. Defects D1-D21: before and after

D1-D18 come from the Phase 1 audit (`docs/MFA_Phase1_Evidence_Package.md` section 14). D19-D21 were added during the
remediation. N1 was found during the remediation.

| ID | Before (audit) | After | Evidence | Status |
|---|---|---|---|---|
| D1 | Imputation and the gap rule used the full zero-run length: 1,106 item-state-weeks in 645 series before an origin depended on later data | Run status as of each origin, from the run length observed so far (`availability_runs`, `availability_run_weeks`, `WeeklyArrays.at(T)`) | OS-1 fixture tests; real-data OS-1 at 4 origins: 0 differences (section 8) | Fixed |
| D2 | Views exposed the hindsight `promo_flag` and full-history stockout content (101 item-state-weeks depended on weeks 265-266) | Views are built only from `sales_asof`, computed for one as-of week; with no as-of week they are not created | `test_asof_views_fail_closed`, `test_os5_views_expose_nothing_after_the_as_of_week` | Fixed |
| D3 | A missing daily unit value became 0 | Raw contract rule `sales_value_missing` stops the run before any pivot | `test_missing_sales_is_never_read_as_zero`; 18 corruption cases | Fixed |
| D4 | The Poisson test assumes Poisson units; data are over-dispersed | Occurrence challenger implemented and compared on identical masks. Rule 1 keeps Poisson. Rule 2 withholds imputation in the two slowest strata | Section 6 | Addressed (decided by the pre-registered rule) |
| D5 | Masking covered only >= 2 units/day; inconsistent precision (97.2%); no oracle comparison | Matched experiment: 5 strata x 400 masks; incremental TP/FP/FN/TN; portfolio weights; oracle ceilings. v1 precision corrected to 2,449 / (2,449 + 117) = 95.44% | `reports/MFA_Stockout_Masking_Report_DEV.md` | Fixed |
| D6 | Two episode classifiers; 137 "censored" described as "at the data end" | One versioned classifier `episodes-v2` for build, views and arrays. The 137 are 120 followed by missing prices and 17 at the data end (A4, A28, ADR-017). The SYNTHETIC calendar generator (`feed_gen`) is not re-run: its records are preserved and mapped (section 7) | `test_promo_episodes.py` (10) | Fixed (generator preserved by instruction) |
| D7 | The state-mean price hid store-level cuts | Store-level detection, aggregated as any-store plus store share and depth. 14,615 state-weeks with a store cut (the audit's independent count was 14,615) | Section 7 | Fixed |
| D8 | Dec 25 counted as a zero-sales day | Trading calendar: Dec 25 closed (assumption A33); 2 unknown store-days (A34). Excluded from estimation, run length and imputation | Section 5; `test_trading_status_closed_and_unknown` | Fixed |
| D9 | `make data` replaced the whole database, deleting human decisions | Transactional refresh of owned tables only. Operational tables untouched. Stale outputs are not served | Section 10 | Fixed |
| D10 | Manifests incomplete | All run kinds write running/completed/failed manifests with the 9 fields; release mode refuses a dirty tree | Section 9; `test_manifest.py` (11) | Fixed |
| D11 | Silent filters, keep-last, empty input crash, unchecked prices | Contracts on the full raw files before filtering. Row-count ledger. No keep-last. Join cardinality checks | `test_raw_contracts.py` (30); ledger in section 4 | Fixed |
| D12 | `npi` set for 2,076 left-censored series | `launch_left_censored` (2,080 series: price or sale in week 1) never `npi`; npi weeks 125,736 -> 71,656 | Section 12 | Fixed |
| D13 | NPI launch-curve fallback claimed but absent | Documented as not implemented (ADR-018, A36, CLAUDE.md corrected); the decision is deferred to Phase 2 | commit `00b028d` | **Open, deferred** |
| D14 | Fixed 52-week lag misaligns moving events and 53-week years | Calendar columns `fiscal_week`, `weeks_in_fiscal_year`, `event_aligned_ly_week_idx` prepared; 52-week benchmark kept (A37) | ADR-018 | **Open, deferred** (prepared, not modeled) |
| D15 | Run folders before work, collisions, non-atomic writes, non-transactional signals | `RunContext` lifecycle, `mkdir(exist_ok=False)` ids, atomic writes, one transaction for signals | `test_concurrent_run_ids_never_share_a_folder`, `test_signals_step_is_transactional`, `test_interrupted_run_stays_running` | Fixed |
| D16 | SYNTHETIC calendar and cycle inbox built from frozen-week prices and visible at the dev as-of | Records carry `source_outcome_week_idx`, `dev_cutoff_ok` and `information_set`. The backtest uses the strict cutoff. **`v_promo` now hides records built from outcomes after the as-of week by default** (91 hidden at the dev as-of). Only the demo cycle opts in | `test_promo_view_hides_records_generated_from_later_outcomes`; ADR-017 amendment | Fixed for experiments and views; the cycle demo still uses SYNTHETIC advance information by design (A31) |
| D17 | The > 28-day rule removed observed prices (56,160 on-sale item-state-weeks lost) | Prices are never removed; on-sale 1,038,290 -> 1,094,450 (+56,160). The 28-day cut is a configurable hypothesis (A24); day 28 -> 29 documented and tested | Section 12; `test_day_6_to_7_and_day_28_to_29_transitions` | Fixed; no sensitivity analysis on `max_run_days` yet |
| D18 | Wording: "non-zero rate lambda"; "within the 2 following weeks" | CLAUDE.md and A5 now say mean units per eligible day; ADR-017 defines recovery after the final cut week | commit `00b028d` | Fixed |
| D19 | 32 of 41 cycle email send dates clamped back to the as-of day | Clamp code removed; generated dates restored from `data/signals/cycle/sent_date_provenance.json`; `emails.jsonl` unchanged | commit `a979422`; `promo_intake.availability_dates` | Fixed |
| D20 | 38 "duplicate" promotion records | Not duplicates: distinct emails known in the same week (0 full-row duplicates). Email ids are not in send order, so same-week records are now ordered by the exact known-from date, then record id | Section 7.4; `test_promo_revision_order.py` (5) | Fixed |
| D21 | Partial-week days counted toward run length | Eligible days are inside complete weeks only | `test_partial_week_days_have_no_effect` | Fixed |
| N1 | (Found in remediation) the budget gap priced forecast weeks at realized future prices | Origin price carried forward in every branch | `test_budget_gap_origin_safety.py` fails on the pre-fix code and passes now | Fixed |

## 2. File references

| Area | Files |
|---|---|
| Manifests (ADR-013) | `mfa/run.py`, `mfa/table_hash.py` |
| Store and persistence (ADR-014) | `mfa/store.py` (`transactional_refresh`, `artifact_registry`, `refresh_views`, `compute_asof_snapshot`) |
| Raw contracts and ledger (ADR-015) | `mfa/data_contracts/raw.py`, `mfa/ingestion/adapters/m5.py`, `mfa/ingestion/adapters/base.py`, `mfa/ingestion/panel.py` |
| Reconciliation (ADR-015) | `mfa/ingestion/reconcile.py`, `config/settings.yaml: reconciliation.expected_m5` |
| Availability (ADR-016) | `mfa/ingestion/availability.py`, `mfa/ingestion/trading.py`, `config/settings.yaml: false_zero, trading_calendar` |
| Promotions (ADR-017) | `mfa/ingestion/promo_episodes.py`, `mfa/ingestion/build.py`, `mfa/promo_intake.py`, `mfa/promo_reconciliation.py`, `mfa/demand_forecasting/backtest.py` (`revision_order`) |
| Launch and calendar (ADR-018) | `mfa/ingestion/build.py` (`launch_fields`, `calendar_alignment`) |
| As-of arrays | `mfa/feature_engineering/arrays.py` (`WeeklyArrays.at`), `mfa/demand_forecasting/baselines.py` |
| Masking experiment | `mfa/model_validation/stockout_masking.py`, CLI `stockout-masking` |
| Real-data OS check | `mfa/model_validation/origin_safety_real.py`, CLI `origin-safety-real` |
| Evidence script | `docs/phase1_remediation/evidence.py`, `docs/phase1_remediation/evidence.json` |
| Tests (117 new) | `tests/unit/test_origin_safety.py` (25), `test_raw_contracts.py` (30), `test_availability.py` (15), `test_store_persistence.py` (11), `test_manifest.py` (11), `test_promo_episodes.py` (10), `test_stockout_masking.py` (9), `test_promo_revision_order.py` (5), `test_budget_gap_origin_safety.py` (1) |

## 3. ADRs and the evaluation-plan amendment

Recorded **before** any revised outcome was measured (commit `a979422`, before `e1f74f0` and every run below):
- **ADR-013:** manifests; reproducibility = identical logical table content.
- **ADR-014:** transactional refresh; operational state is never deleted.
- **ADR-015:** raw contracts, ledger and independent reconciliation.
- **ADR-016:** observed POS kept apart from estimates; causal status with known-from dates.
- **ADR-017:** store-level price cuts; one classifier; record provenance.
- **ADR-018:** left-censored launches; calendar alignment prepared.
- **Evaluation plan v2.2:**
  - section 3b: stockout masking protocol and decision rules 1-2, fixed before measuring;
  - section 11: cohort and definition changes;
  - section 12: Phase 2 comparisons.

Dated amendments added after measuring. They record outcomes and corrections; no threshold was changed:
- ADR-016 outcome: the rule 1 and rule 2 results, and the closure figures.
- ADR-017 amendment D20: same-week ordering.
- ADR-017 amendment D16 residual: the `v_promo` outcome cutoff.
- Assumptions A3, A4, A5, A24 and A28 revised; A33-A37 added.
- NFR-1, NFR-3 and NFR-7 status updated.

Evaluation plan v1 and its historical copies are unchanged.

## 4. Reconciliation

Run `data-20261221T031221210849Z-3f892c` (release, clean tree, commit `084df94`). An independent DuckDB path recomputes
the weekly totals from the raw bundle. Units must match exactly; revenue must match within a relative tolerance of 1e-9.
Revenue = store units x store price.

| Level | Rows (build) | Rows (SQL) | Unmatched | Unit mismatches | Revenue mismatches |
|---|---|---|---|---|---|
| store-week | 4,465,240 | 4,465,240 | 0 | 0 | 0 |
| item-state-week | 1,339,572 | 1,339,572 | 0 | 0 | 0 |
| category | 2 | 2 | 0 | 0 | 0 |
| state | 3 | 3 | 0 | 0 | 0 |
| item | 1,612 | 1,612 | 0 | 0 | 0 |
| overall | 1 | 1 | 0 | 0 | 0 |

The run also checked the expected totals from the audit, and all match: 1,612 items; 16,120 item-stores; 4,836
series; 277 weeks; 1,339,572 rows; 20,968,456 units in complete weeks; 36,290 units excluded in partial-week days
(2 days); 0 sold units without a price.

**Row-count ledger:**

| Stage | Rows | Units |
|---|---|---|
| Raw sales | 30,490 | 66,927,173 |
| Excluded FOODS | 14,370 | 45,922,427 |
| In scope | 16,120 | 21,004,746 |
| Partial-week days excluded | 2 days | 36,290 |
| Complete store-weeks | 4,465,240 | 20,968,456 |
| Weekly rows | 1,339,572 | 20,968,456 |

Raw price rows: 6,841,121, of which 3,181,789 belong to excluded categories.

Corruption tests: `test_reconciliation_detects_a_corrupted_store_week`, `..._planning_row`,
`..._revenue_from_state_mean_price`, `test_expected_totals_mismatch_fails`.

## 5. Stockout math (ADR-016)

**Eligible day:** an observed price, an open trading day, and a complete week.

**Run statistics.** For a zero run starting on eligible day s, use the 28 eligible days before s. At least 14 are
required, with at least 1 sale.
- p = positive days / days (sale-occurrence probability)
- m = units / positive days (mean size of a positive sale)
- lambda = units / days = p x m (also the imputation rate)

**Screening tests.** l* = the smallest l >= 7 with P(l) < 0.01:
- Poisson benchmark: P(l) = exp(-lambda l)
- occurrence challenger: P(l) = (1 - p)^l

The occurrence edge cases follow from the formula: p = 1 gives l* = 7, and p = 0 never flags.

**Status as of day d,** with l(d) = the run's eligible zero days up to d:

| l(d) | Status |
|---|---|
| l(d) < l* | not flagged |
| l* <= l(d) <= 28 | `suspected_stockout`, imputed at lambda unless its stratum is withheld |
| l(d) > 28 | `suspected_assortment_gap`, not imputed |

**Boundaries.**
- Day 6 -> 7: no flag before the minimum length.
- Day 28 -> 29: the imputation is withdrawn for the whole run as of day 29.

**What P is not.** P is a screening statistic under independence. It is **not** the posterior probability that a
stockout occurred.

**Status categories kept apart:**
- unknown availability: no price, or a closed or unknown day;
- temporary stockout: `suspected_stockout`;
- extended zero period: `suspected_assortment_gap`;
- pre-listing: before the first price or sale; launch is left-censored in week 1;
- closure: from the trading calendar.

A confirmed delisting cannot be identified in M5.

**Closures (v1 detector, HISTORICAL).**

| Day type | Runs containing one | Units imputed on these days | Units imputed across those runs |
|---|---|---|---|
| Dec 25 (assumed closed) | 5,338 | 3,637 | **50,767** |
| Unknown store-days | 106 | 64 | 828 |

The audit's 50,767 is the across-runs figure for Dec 25. The revised detector skips both kinds of day.

**Tests:** `test_availability.py` (15). They cover:
- closed forms;
- p = 0 and p = 1;
- that lambda = p x m;
- the day 6 -> 7 and day 28 -> 29 transitions;
- invariance to the eventual run length;
- that ineligible days neither extend nor break a run;
- withheld strata;
- a regression against the historical detector.

## 6. Masking experiment

Run `stockout-masking-20261221T025756211776Z-461748`: release mode, clean commit `c427bfd`, seed 42.

**Data and masks.**
- Development data only: the raw files were cut at 2016-02-19 (week 264) before any array was built.
- 2,000 masks (400 per stratum) from 4,557 draws.
- The masks are SYNTHETIC. The experiment measures detection of artificial zero runs. **It does not establish the
  accuracy of real historical stockout identification.**

Primary evaluation time: each day's status at the end of its own week. Portfolio-weighted results:

| Method | Precision | Recall | F1 | Run recall | FP per 1,000 outside days |
|---|---|---|---|---|---|
| Poisson (benchmark) | 55.2% | 60.2% | 56.9% | 73.1% | 1.58 |
| Occurrence (challenger) | 54.0% | 57.3% | 54.9% | 69.7% | 1.59 |

**Poisson, by velocity stratum (units per eligible day; primary time):**

| Stratum | Weight | Precision | Recall | Run recall | Delay (median days) | Imputation WAPE | Oracle mean WAPE |
|---|---|---|---|---|---|---|---|
| < 0.25 | 39.4% | 20.5% | 34.2% | 41.2% | 10 | 97.2% | 90.8% |
| 0.25-0.50 | 20.4% | 54.1% | 62.7% | 82.5% | 9 | 83.2% | 74.7% |
| 0.50-1.00 | 18.4% | 83.0% | 85.3% | 99.2% | 6 | 62.7% | 56.5% |
| 1.00-2.00 | 12.1% | 93.8% | 84.0% | 100.0% | 6 | 57.8% | 49.7% |
| >= 2.00 | 9.7% | 97.6% | 83.2% | 100.0% | 6 | 58.1% | 50.1% |

**Decision rule 1.** Occurrence recall was 2.96 pp lower than Poisson (limit 2.0 pp) and precision 1.15 pp lower.
**Poisson stays.**

**Decision rule 2.** The bar is precision >= 80%, run recall >= 50% and WAPE <= 90%:
- **impute** in 0.50-1.00, 1.00-2.00 and >= 2.00;
- **withhold** in < 0.25 and 0.25-0.50 (precision 20.5% and 54.1%). Suspected stockouts there keep observed POS (A35).

Thresholds were not tuned.

**Reported in full in the report:**
- the evaluation as of the mask end and as of the development end;
- all six estimators, including the weekday-adjusted methods. With the occurrence detector, weekday adjustment
  lowered imputation WAPE only in 0.25-0.50 (83.8% vs 84.3%) and raised it in the other four strata;
- breakdowns by category, state, pattern, intermittency and mask length;
- the natural flag rate on real data;
- a sensitivity check. Counting newly flagged masked days whose original units were 0 as false positives gives
  weighted precision of 33.1% (Poisson) and 32.8% (occurrence).

## 7. Store-level promotions

### 7.1 Classifier

`episodes-v2` works per store:
- **Cut:** strict `<` 0.90 x the max of the prior 8 weeks.
- **Recovery:** price >= 95% of the start reference within 2 weeks after the final cut week.
- **Statuses:** `confirmed_temporary`, `markdown_proxy`, `unknown_missing_price`, `ongoing` and pending (insufficient
  future), each with its known-from week.

The three concepts are kept apart:

| Concept | When it is known | Use |
|---|---|---|
| `price_cut_observed` | at the end of its week | feature |
| `promo_confirmed_hindsight` | at the data end | scoring and history only (OS-4) |
| `promo_planned` | from `known_from` | records |

Regional features: `stores_with_price`, `stores_with_price_cut`, `promotion_store_share`, and mean, max and weighted
depth (weights from the 52 weeks **before** the week).

### 7.2 Counts (`evidence.json: promotion_counts`)

| Measure | v1 (HISTORICAL) | Revised |
|---|---|---|
| Item-state-weeks with a cut | 7,036 (state-mean rule) | 14,615 (any store) |
| v1 rule on observed state prices | 7,036 | 6,871 |
| Hindsight promotion weeks | 3,166 (`promo_flag`) | 5,069 (`promo_confirmed_hindsight`) |
| Episodes | 2,677 at state level: 1,980 temporary, 560 markdowns, 137 not resolvable (120 followed by missing prices + 17 at the data end) | 5,021 at store level: 3,009 confirmed temporary, 1,961 markdown proxies, 51 ongoing, 0 unknown-missing-price |

**Why the v1 rule gives 6,871 instead of 7,036.** v1 removed observed prices inside long zero runs. That changed
85,352 state-price cells, of which 56,160 had been made missing. All **3,775 of 3,775** differing flag cells have a
changed state price in their 9-week window (`state_v1_rule_attribution`).

### 7.3 Preserved SYNTHETIC records mapped to the revised labels (not regenerated)

| Records | Store episode confirmed temporary | Markdown proxy | Inside an earlier episode | No store-level cut |
|---|---|---|---|---|
| Calendar rows (1,955) | 1,822 | 59 | 17 | 57 |
| Dev email answer-key rows (170) | 111 | 49 | 1 | 9 |
| Cycle email answer-key rows (48) | 36 | 3 | 0 | 9 |

### 7.4 D20: same-week records

**The audit's 38 were not duplicates.**
- v1 had 38 extra rows on the audit key, in 37 groups. Every group has two distinct source ids, and there are 0
  full-row duplicates.
- On the rebuilt records the count is 32: restoring the true send dates (D19) moved some emails to other weeks.
- Promotion records: 2,205 before and after, with identical counts by source.

**Why the ordering changed.** Email ids are not in send order (51 inversions in dev, 11 in cycle). The order is now:
1. known_from_idx;
2. source priority;
3. known_from_date;
4. record_id.

*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*

## 8. Origin-safety tests

**Fixture tests (`tests/unit/test_origin_safety.py`, 25 cases, all pass).** Each builds the full Layer 1 twice from
SYNTHETIC M5-shaped data and compares what an origin sees.

| Test | What it checks |
|---|---|
| OS-1 | Snapshot, features, segments, baselines, planner proxy and training inputs are identical under future perturbation at 4 origins. A store built only from data up to T equals the snapshot at T |
| Partial-week days | Changing them has no effect |
| OS-2 | Confirmation and markdown status never appear before they are observable (property test, 60 origins) |
| OS-3 | Planned promotions apply only from known_from, including a revision exactly at the cutoff, later revisions and cancels. I0, I1 and I2 are separate |
| OS-4 | Static scan: the hindsight label is used only in the build, the schema and the history profile |
| OS-5 | Views expose nothing after the as-of week |
| OS-6 | The statistical price input is the last observed price |
| OS-7 | Promotion slices name their concept |
| Also | Launch is unknown before the first sale; statsforecast is refit on as-of histories |

Boundary cases are covered in `test_availability.py` and `test_promo_episodes.py`:
- day 6 -> 7 and day 28 -> 29;
- recovery in week 1 and week 2, and no recovery;
- missing prices, closures and launches;
- the dataset end;
- a revision exactly at the cutoff.

**Real data (`reports/MFA_Origin_Safety_Real_DEV.md`).**
- Run `origin-safety-real-20261221T030125466758Z-d7487d`: release mode, commit `8a2480e`.
- 4,836 series; development window only.
- Origin weeks 240, 248, 256 and 263. At each, the full Layer 1 was rebuilt with everything after the origin perturbed
  (115,352 / 76,798 / 38,164 / 4,754 cells changed after the origin), and again with it removed.

| Compared | Perturbation | Truncation |
|---|---|---|
| y, y_raw, price, promo, price_cut, on_sale, stockout_days, launch, censored | 0 differences | 0 differences |
| Segmentation, features, training X and y, naive / seasonal naive / MA8, planner proxy | 0 differences | not compared (no calendar after the origin) |

**Total unexpected differences: 0.** On real data, OS-3 (records) and OS-5 (views) are covered only by the fixture
tests.

## 9. Manifest example

Excerpt from `runs/data-20261221T031221210849Z-3f892c/manifest.json` (gitignored; the summary is in
`reports/data_summary.json`):
```
manifest_version: manifest-v2      kind: data      status: completed
started_utc 03:12:21  finished_utc 03:12:57      release_mode: true   evidence_class: "release (clean tree)"
git: revision 084df94e..., dirty false, dirty_paths []
inputs.raw_files: sales_train_evaluation.csv sha256 4b4a47c4..., calendar.csv d12b5914..., sell_prices.csv 9da3ad1f...
inputs.processed_tables_read: {}          (inputs kept apart from outputs)
outputs.processed_tables_written: 13 logical hashes, e.g. sales_weekly b3435992... (= data_version)
config: parsed sha256 9eedca4a... and a hash per file   evaluation_plans: v1 (v1.7) and v2 (v2.2) sha256, active v2
environment: python 3.11.15, uv.lock sha256 b64a9216..., key package versions   seeds: settings.seed 42   ai.used: []
```

No secret reaches a manifest (`test_no_secret_reaches_a_manifest`). Interrupted runs stay `running`, and failed runs
are marked `failed`.

**Reproducibility.** The two release rebuilds `data-20261221T031143850564Z-a31ec8` and `...031221210849Z-3f892c` give
identical logical hashes for all **13 / 13** tables. An earlier pair differed only in a ~1e-16 float diagnostic of the
reconciliation table. It was fixed with a single SQL thread and rounding (commit `8023e0d`).

## 10. Persistence tests

`tests/unit/test_store_persistence.py` has 11 tests. All run on temporary databases.

| Test | What it shows |
|---|---|
| `test_planner_decisions_survive_a_rebuild` | Human decisions survive a data rebuild |
| `test_repeated_rebuilds_add_no_duplicate_rows` | Rebuilding twice adds no rows |
| `test_failed_rebuild_leaves_the_last_valid_state` | Injected failure, then rollback |
| `test_refresh_refuses_tables_it_does_not_own` | The data step cannot touch tables it does not own |
| `test_stale_forecast_is_not_served_after_a_data_change` | A stale forecast is not served |
| `test_same_data_rebuild_keeps_outputs_current` | Rebuilding the same data keeps outputs current |
| `test_asof_views_fail_closed` | No as-of week means no views |
| `test_production_views_use_the_computed_asof_snapshot` | Production views use the computed snapshot |
| `test_concurrent_run_ids_never_share_a_folder` | Concurrent runs never share a folder |
| `test_signals_step_is_transactional` | Signals write in one transaction, with a failed manifest on error |
| `test_promo_view_hides_records_generated_from_later_outcomes` | `v_promo` hides records built from later outcomes |

**On the real database after the rebuild:**
- Only `v_events`, `v_prices`, `v_promo` and `v_sales_weekly` exist, cut at week 264.
- `v_promo` serves 2,047 records, 0 of them built from later outcomes.
- No forecast or exception table is served.
- No `planner_decisions` table existed before this work (checked against the preserved baseline,
  `data/processed/baseline_pre_phase1_remediation/`, sha256 4a9ae3ae...), so no human decision was at risk.

## 11. Remaining weaknesses (reported, not hidden)

1. **Integration test not run.** `tests/integration/test_pipeline.py` runs a LightGBM backtest and the cycle, which
   Phase 1 forbids.
   - The edited backtest, cycle and eval code is covered only by unit tests with stubs.
   - **Phase 2 must run it first**, before any result is produced.
2. **Coverage below target.** Overall line coverage without the integration test is 66% (target 75%).
   - `governance_controls` modules are 90-100%, except `verify_demo.py` at 0% (exercised only by integration).
   - `metrics.py` is at 90%.
3. **Stockout detection is weak for slow sellers.** Imputation is withheld below 0.5 units/day, which under-states
   their demand when they really stocked out.
   - Causal detection lags by design: portfolio-weighted recall is 60.2% at the primary time, against 78.6% as of the
     mask end.
   - All of this comes from artificial masks.
4. **Extended zero periods are a hypothesis.** They hold 3,553,506 store-days, more than suspected stockouts
   (1,505,232).
   - The 28-day cut (A24) is not sensitivity-tested.
   - A real stockout longer than 28 days keeps observed POS.
5. **SYNTHETIC records were not regenerated.** 57 calendar rows have no store-level cut, and 59 coincide with
   markdowns.
   - The cycle inbox still shares promotion weeks 265-272 with the frozen test inbox (D16; A31).
   - The demo cycle uses SYNTHETIC advance information by design. It is never genuine advance knowledge.
6. **Real-data OS coverage is partial.** It covers OS-1 only, and truncation compares the snapshot only. OS-3 and OS-5
   rest on the fixture tests.
7. **Deferred to Phase 2.** The launch-curve fallback (D13); event-aligned and 53-week seasonal naive (D14);
   `max_run_days` sensitivity (D17).
8. **Assumed calendar.** Dec 25 closure is an assumption. The 2 unknown store-days come from a heuristic; other
   closures may exist.
9. **The frozen test is spent.** No v2 result on weeks 265-277 may be called unseen. v1 results stay HISTORICAL and
   were not re-scored. Manifests of runs before 2026-12-20 remain incomplete.
10. **Frozen weeks are in the database.** `make data` reads the full raw files and stores all 277 weeks, because
    `eval-final` needs them.
    - Views, the windows and the dev experiments hide weeks 265-277.
    - The masking and real-OS runs cut the raw files before computing anything.
11. **Open security action (NFR-5).** Rotate the Anthropic key and revoke the OpenAI key pasted earlier in chat.
12. **Minor.** One pandas FutureWarning in an OS-3 test (an empty concat).

## 12. Definition and total changes (`evidence.json: definition_and_total_changes`)

| Measure | v1 (HISTORICAL) | Revised | Why |
|---|---|---|---|
| Observed POS units (complete weeks) | 20,968,456 | 20,968,456 | unchanged; never imputed |
| Estimated unconstrained units, as of the data end | 22,090,117 | 21,840,036 | causal status, closures excluded, slow strata withheld, runs > 28 days not imputed |
| Imputed units, as of the data end | 1,121,661 | 871,580 | as above |
| Stockout store-days | 1,509,472 | 1,505,232 suspected stockout + 3,553,506 extended zero | extended zero periods are reported, not imputed |
| Zero runs | 112,023 flagged (v1) | 160,064 unusual under at least one detector; 78,395 in withheld strata | both detectors, all lengths kept |
| On-sale item-state-weeks | 1,038,290 | 1,094,450 | observed prices are never removed |
| NPI item-state-weeks | 125,736 | 71,656 | 2,080 left-censored series excluded |
| Price-cut item-state-weeks | 7,036 | 14,615 (store level) | D7 |
| Hindsight promotion weeks | 3,166 | 5,069 | store-level episodes |

Column changes:
- `unconstrained_units` and `stockout_days` are now as-of values (views, arrays) or data-end values
  (`availability_weekly_latest`).
- `price_cut_flag` became `price_cut_observed`.
- `promo_flag` became `promo_confirmed_hindsight` (scoring only).

The full data dictionary is in handbook section 3.

## 13. Git revision and status

- **Branch:** `phase0-remediation`, local only. Nothing was pushed.
- **HEAD:** `6186a8d` before this package (the package itself is committed on top).
- **Working tree:** clean, apart from gitignored data, runs and `docs/demo/`.
- **Staging:** every commit staged explicit paths only. No data, `runs/`, `.env` or `docs/demo/` was committed.

**Commits since the audit** (oldest first):

| Commit | Content |
|---|---|
| `af54998` | read-only audit |
| `a979422` | ADRs and plan v2.2 (pre-registration) |
| `e1f74f0` | core remediation |
| `c427bfd` | masking experiment code |
| `8a2480e` | rules applied and real OS check |
| `8fd0dc4`, `21a1f43` | evidence: masking and real OS |
| `d900c73` | D20 fix |
| `c6f9c06` | closure split |
| `b2c214f`, `043fb32`, `6ac20fa`, `9c6762a` | evidence: data, signals, inspection |
| `02a3ca8` | evidence script |
| `8023e0d` | deterministic reconciliation |
| `d67d90d` | handbook |
| `084df94`, `0db180c` | reproducibility evidence |
| `eeaaccb` | `v_promo` outcome cutoff |
| `f98fc1e` | totals evidence |
| `00b028d` | CLAUDE.md wording |
| `6186a8d` | budget gap |

**Checks at HEAD:**

| Check | Result |
|---|---|
| `ruff check` | all passed |
| `ruff format --check` | 125 files formatted |
| `mypy mfa` | no issues in 88 files |
| `pytest tests/unit tests/governance_controls` | 263 passed |
| `make inspect` (release) | 11 / 11 checks pass |
| `tests/integration` | deliberately not run (section 11) |

## 14. Proposed Gate 2 verdict

**Proposed: PASS**, with three conditions to meet before any Phase 2 result:
1. Run `tests/integration/test_pipeline.py` and fix whatever it finds.
2. Raise coverage to the 75% target with that test included.
3. Rotate the exposed keys.

The Gate 2 criteria are met with evidence:
- **Contracts documented and enforced:** sections 2 and 4.
- **Ingestion validation passing:** 11 / 11 checks; reconciliation exact.
- **No leakage, confirmed:** OS fixture tests and the real-data OS-1 check, 0 unexpected differences; the budget-gap
  leak fixed.
- **Assumptions register complete:** A1-A37.
- **Data security reviewed:** no secrets in manifests; one open key-rotation action.

The deferred items (D13, D14, the D17 sensitivity) are Phase 2 decisions. They are documented and do not affect the
data layer.

The verdict belongs to the independent reviewer. If the reviewer judges any section 11 item a Phase 1 blocker, the
verdict is FIX for that item.
