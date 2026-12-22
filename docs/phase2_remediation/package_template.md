# MFA Phase 2 Remediation Evidence Package (Gate 3 FIX)

Prepared for the independent reviewer. Generated from `docs/phase2_remediation/package_template.md` by
`docs/phase2_remediation/build_package.py`; every result number below is filled in from the release run's files in
`docs/phase2_remediation/results/` (run `{{V:run_id}}`). Full tables: `docs/phase2_remediation/results_tables.md`.

Scope: development data only (week_idx <= 264). No frozen-test evaluation, no frozen inbox or answer key, no live AI
call, no new synthetic data, no production cycle, no push. Every inventory number is SIMULATED (a relative comparison
between forecasts, never a saving). Track B numbers carry the label "{{V:tb_label}}"

---

## A. Executive summary and business interpretation

**What was wrong (Gate 3 FIX).** The audit found 22 issues and the reviewer added 4 (P2-01..P2-26). The biggest:
- future data reached development numbers: final interval offsets (P2-01) and scoring targets (P2-03);
- the code scored against estimated demand, though the plan says POS (P2-02);
- Track A was trained with promotion inputs it could not have at forecast time (P2-04, P2-23);
- the inventory comparison was not made at equal service (P2-05).

**What was done.** Every registered method in eval plan v2.4 section 14 is implemented, tested and run once from a clean
revision on an isolated development database that physically ends at week_idx 264:
- Rows: {{V:scored_cells}} scored cells, {{V:series}} item x state series, 32 development origins x 8 horizons.
- Run time: {{V:runtime_min}} minutes, peak memory {{V:peak_gb}} GB.

**Headline (Track A, POS, development window).**

| | Value |
|---|---|
| Champion WAPE (accuracy) | {{V:wape_champion}} ({{V:acc_champion}}) |
| Champion bias | {{V:bias_champion}} |
| FVA vs seasonal naive | {{V:fva_champion_vs_snaive}} WAPE points |
| FVA vs planner proxy I0 | {{V:fva_champion_vs_pp}} WAPE points |
| FVA vs ETS (best statistical baseline) | {{V:fva_champion_vs_ets}} WAPE points |
| FVA vs plain LightGBM reference | {{V:fva_champion_vs_lgbm}} WAPE points |
| Registered pass criteria 1-3 | {{V:pass_1_3}} |
| P10-P90 coverage (champion) | {{V:cov_champion}} |

**Business reading.**
- The forecast beats the two simple references a planner would use by a wide margin.
- Against a well-tuned statistical method (ETS), the gain is small. Seasonal naive is a weak reference on this
  intermittent, non-food portfolio.
- The forward-selected champion does not beat the plain LightGBM reference, and the median-oriented LightGBM is the most
  accurate model by pooled WAPE. It is **not eligible** under the registered five-condition challenger rule (section I).
  It therefore stays a challenger: promotion is a reviewer decision.
- SIMULATED inventory, at a matched 95% achieved fill rate:

  | Model | Average inventory (SIMULATED) |
  |---|---|
  | Champion | {{V:inv95_champion}} |
  | Seasonal naive | {{V:inv95_snaive}} |
  | Planner proxy I0 | {{V:inv95_planner_proxy_i0}} |

  This is a relative comparison on retailer POS, not a saving at any company.

---

## B. Findings P2-01 to P2-26: correction, evidence and disposition

"Tests" name the test functions (files in `tests/`). "Evidence" points to sections of this package. Disposition:
RESOLVED (fixed and tested), RESOLVED WITH LIMITATION, or OPEN (needs a reviewer decision).

| ID | Original issue | Correction | Files | Tests | Evidence | Result | Limitations | Disposition |
|---|---|---|---|---|---|---|---|---|
| P2-01 | Final conformal offsets used post-dev-end actuals | One maturity rule (T + h <= c); final offsets use c = dev end (position 263) | `conformal.py`, `backtest.py` (`calibrate_blocks`) | `test_final_offsets_and_cycle_intervals_identical_under_post_cutoff_perturbation`, `test_regression_old_final_offset_mask_used_unmatured_cells`, `test_calibration_detects_unmatured_residuals` | E, N (D9) | Offsets and cycle P10/P90 bit-identical under post-cutoff perturbation | Historical frozen coverage (80.7%) stays HISTORICAL, not out-of-sample (Q) | RESOLVED |
| P2-02 | Primary target conflicting (code scored estimated demand) | `actual` = observed POS; history input POS (A46); training-label approaches A (POS), B (estimate), C (POS + availability) | `backtest.py`, `arrays.py`, `build.py` | `test_training_approaches_differ_by_exactly_one_registered_change`, origin-safety tests | F, G | POS primary end to end; estimate reported as secondary (E10) | Secondary target still depends on the stockout model | RESOLVED |
| P2-03 | Dev scoring targets used the data-end estimate | Scoring vintage = dev end (`arr.at(263)`) | `backtest.py` | `test_dev_targets_identical_under_post_cutoff_perturbation`, `test_regression_latest_vintage_estimates_differ_from_dev_end_vintage` | E, N (D8, D9) | Dev targets identical under post-cutoff perturbation | - | RESOLVED |
| P2-04 | Track A target-week covariates: train/serve mismatch | `FEATURES_A` has no target-week price or promotion covariate; Track B scenario model separate | `build.py`, `backtest.py` | `test_feature_sets_match_the_registered_lists`, evaluation-track tests A-G | D, N (D2 superseded) | Track A uses I0 only | Track A cannot react to a planned promotion (by design; Track B shows the scenario) | RESOLVED |
| P2-05 | Inventory not compared at matched achieved fill rate | Nominal-CSL grid per model, interpolation in z, direct-run validation within 0.5 pp | `simulate.py` | `test_match_interpolates_in_z_and_never_extrapolates` | M | Matched comparison at 92/95/98% where reachable | Targets outside a model's achieved range are reported unavailable, never extrapolated | RESOLVED |
| P2-06 | Sigma fallback read origin o's own T+1 actual | `matured_sigma`: matured lag-L errors only; fallback from POS up to T | `simulate.py` | `test_sigma_at_T_unchanged_when_the_T_plus_1_actual_changes`, `test_sigma_fallback_uses_history_known_at_T_only` | N (D7 + control, L10) | Unrealized errors never enter sigma | - | RESOLVED |
| P2-07 | v2.3 metric and reporting set incomplete | MAE, RMSE, RMSSE/MASE, under/over, pinball and Winkler (scaled), interval width, small-sample flags, all registered views | `metrics.py`, `phase2_eval.py` | `test_registered_hand_example_eval_plan_v2_4_14_10`, `test_interval_summary_hand_case`, `test_phase2_eval.py` | G, H, J | Full set reported | sMAPE not registered, not implemented | RESOLVED |
| P2-08 | In-sample champion selection; challenger rule not encoded | Forward selection on matured cells at each block boundary; five-condition challenger rule as code | `champion.py`, `phase2_eval.py` | `test_selection_at_b_unchanged_when_unmatured_outcomes_change`, `test_perfect_challenger_meets_all_five_criteria`, `test_one_segment_worse_by_more_than_tolerance_blocks_replacement` | I | Champion chosen forward; challenger eligibility computed | Champion underperforms plain LightGBM (section I) | RESOLVED (result reported) |
| P2-09 | Bootstrap ignored cross-series correlation and multiplicity | Series (registered), time-block (L = 8) and two-way bootstraps; Bonferroni 99% for m = 5 | `phase2_eval.py` | `test_series_bootstrap_matches_an_independent_resample`, `test_bootstrap_family_point_and_interval_properties` | K, N (L8) | Robust-superiority flag per comparison | 32 origins give few time blocks; time-block intervals are wide | RESOLVED |
| P2-10 | Interval labeling; points forced inside; zero-width intervals | Point labeled "mean, not P50"; no point forcing; crossings collapse to a counted zero-width interval | `conformal.py`, docs | `test_offsets_never_force_the_point_and_collapse_crossings`, `test_sparse_horizons_use_the_pooled_quantile` | J | Zero-width share and point-outside share reported | Endpoints are calibrated bounds, not exact conditional quantiles | RESOLVED |
| P2-11 | Stale or unlabeled claims in README and handbook | Claims register; HISTORICAL labels; model card and business rules to v2.4; README results replaced by this run | `README.md`, handbook, `CLAUDE.md` | - | Q | Every stale claim labeled or replaced | - | RESOLVED |
| P2-12 | Spot checks not independent | Independent script: raw CSV, separate code, no production metric imports | `docs/phase2_remediation/independent_validation.py` | - | N | {{V:independent_summary}} | - | RESOLVED |
| P2-13 | Real-data origin-safety coverage gaps | OS checker extended to FeatureCache rows, every training set, aligned snaive, planner proxy I0; runner sentinel test | `origin_safety_real.py`, `phase2_dev.py` | `test_runner_results_are_blind_to_data_after_the_cutoff`, `test_dev_database_reads_nothing_after_the_cutoff`, `test_sentinels_reach_no_backtest_output` | E, O | Real-data OS run {{V:os_run}}: {{V:os_total}} unexpected differences at origins {{V:os_origins}} | Origins are a sample of 4 of the 32 dev origins | RESOLVED |
| P2-14 | Reliability gaps | Atomic writes; optional-model failures isolated and recorded; cycle substitution flagged for review; feature-schema hash and boosters | `pipeline.py`, `backtest.py`, `champion.py`, `build.py` | `test_phase2_reliability.py` (5 tests) | O, P | Failures visible; registered runs stop on any failure | The reference LightGBM is not isolated (the champion depends on it) | RESOLVED |
| P2-15 | `searchsorted` on an unsorted array | Explicit, versioned segment-code mapping; unknown label raises | `segment.py`, `build.py` | `test_segment_mapping_is_persisted_and_unknown_labels_raise` | O | - | - | RESOLVED |
| P2-16 | Segmentation details (pre-launch zeros, ties, k < 2) | Post-launch window; `inactive_52w`, `insufficient_evidence`, `not_launched`; deterministic ties | `segment.py` | `test_post_launch_segmentation_labels`, `test_xyz_uses_the_post_launch_window_and_mean_zero_is_z`, `test_abc_ties_break_by_item_then_state_and_zero_revenue_is_c` | H | - | New small segments appear in the views (flagged small-sample) | RESOLVED |
| P2-17 | Train/serve feature-vintage skew | `FeatureCache`: rows at origin t from the snapshot at t | `build.py` | `test_training_features_at_t_unchanged_when_data_after_t_changes` | E | - | - | RESOLVED |
| P2-18 | Loss and weighting | Median (L1) challenger; volume concentration reported (no weighted model) | `backtest.py`, `phase2_eval.py` | `test_every_model_carries_track_information_set_history_and_target` | F, I | `lgbm_median` best pooled WAPE, not eligible | Weighting left exploratory (registered) | RESOLVED (result reported) |
| P2-19 | Seasonal naive calendar misalignment | `snaive_fiscal`, `snaive_event` as comparisons only | `baselines.py`, `arrays.py` | `test_aligned_seasonal_naive_sources_and_fallbacks` | G | Fiscal alignment equals the 52-week lag on Walmart weeks; event alignment slightly worse | Comparisons never replace the registered `snaive` | RESOLVED |
| P2-20 | No NPI launch curve | Analogue benchmark (exploratory) | `npi.py` | `test_npi_analogue_matches_an_independent_calculation`, `test_npi_analogue_falls_back_to_ma8_without_enough_analogues` | L | {{V:npi_status}} | Sample too small to decide | RESOLVED WITH LIMITATION |
| P2-21 | No stockout run-length sensitivity | `max_run_days` 21 / 28 / 42; B and C retrained | `phase2_dev.py` | `test_runner_writes_every_registered_table` | L | Sensitivity table | - | RESOLVED |
| P2-22 | Cycle publishes a Track B forecast | Every cycle output carries the Track B label | `cycle.py`, `excel_export.py`, `tracks.py` | `test_cycle_basis_label_names_the_synthetic_information` | O | Labeled; cycle not run | A Track A cycle view is not offered (reviewer option) | RESOLVED (labeling) |
| P2-23 | Track A and Track B shared one model | Separate Track B scenario model (`SCENARIO_FEATURES`) | `backtest.py` | evaluation-track tests F | TB | Separate fits recorded | Scenario model trained on realized historical promotions (A45) | RESOLVED |
| P2-24 | Champion inherited LightGBM interval widths | Champion bounds recalibrated per horizon on the champion's own matured errors (ADR-024) | `champion.py` | `test_calibration_detects_unmatured_residuals` | J | Coverage on target | Width shape still from LightGBM quantiles | RESOLVED WITH LIMITATION |
| P2-25 | ABC used estimated demand x average price | Observed store revenue, origin-safe 52-week window, ties by (item, state) | `dev_window.py`, `segment.py`, `backtest.py` | `test_observed_revenue_reconciles_to_independent_raw_revenue` | N (L9) | Independent ABC matches | - | RESOLVED |
| P2-26 | Inventory input defects | Validation raises (no silent zero); L + R <= horizon; consecutive origins; costs > 0 | `simulate.py` | `test_validation_raises_instead_of_converting_to_zero` | M | - | - | RESOLVED |

---

## C. Evaluation-plan amendments and registration evidence

- v2.4 (section 14) was registered at commit `9cb564f` before any revised Phase 2 outcome was measured. v2.3 is preserved
  in `docs/evaluation_plan_history/v2.3_before_phase2_remediation_bff3e9f.md`.
- Decision records: ADR-020..027. Assumptions: A39-A46. Reviewer decisions: `docs/phase2_remediation/REVIEWER_DECISIONS.md`.
- Plan hashes recorded in the run manifest:

  | Plan | sha256 |
  |---|---|
  | v2 ({{V:plan_v2_version}}) | `{{V:plan_v2_sha}}` |
  | v1 (frozen, unchanged) | `{{V:plan_v1_sha}}` |

- No threshold, window, cohort or segment rule was changed after measurement. The applicability rule for challenger
  segments (>= 500 cells, >= 1,000 units) was applied as registered, although it lets a tiny segment block every
  challenger (section R).

---

## D. Final architecture and information sets

```
raw M5 CSV --(dev read: d_1..d_1848, prices <= wm_yr_wk 11603)--> mfa_dev.duckdb (Layer 1 rebuilt, padded to 277)
      |                                                              |
      |                                         WeeklyArrays (guard: at(T) refuses T > 263)
      |                                                              |
      |                     +----------------- Track A (I0) -------------------+
      |                     | FeatureCache (snapshot per origin) -> FEATURES_A  |
      |                     | lgbm (A), lgbm_est (B), lgbm_avail (C), median   |
      |                     | baselines (POS history), planner_proxy_i0         |
      |                     | forward champion -> CQR (matured, c = 263)        |
      |                     +---------------------------------------------------+
      |                                                              |
promo_events (SYNTHETIC; WHERE dev_cutoff_ok) --> Track B only: scenario model, planner_proxy, lift variants (labeled)
                                                                     |
                      phase2_eval (views, criteria, bootstraps)  +  SIMULATED inventory (Track A only)
```

| Information set | Content | Used by |
|---|---|---|
| I0 | POS and prices up to the origin; calendar metadata for target weeks (A39) | Every Track A model, pass criteria, champion, inventory |
| I1 / I2 (SYNTHETIC) | Calendar / email promotion records generated from realized prices | Track B scenario model and lift variants only |

---

## E. Forecast origin and target-maturity verification

- Isolated input: the dev database reads only `d_1..d_1848` and prices to wm_yr_wk 11603 (`read_dev_raw`). Registered
  positions stay at 277, so truncation does not move the cutoff or reserve another 13 weeks
  (`test_registered_positions_do_not_move_with_truncated_input`).
- The experiment path itself is blind to post-cutoff data. Two SYNTHETIC databases that differ only after the cutoff give
  identical result tables through `run_phase2_dev` (`tests/integration/test_phase2_dev.py`), not only after a scoring mask.
- Maturity rule T + h <= c everywhere: block calibration, final offsets (c = 263), forward selection, inventory sigma, Track B lift history.
- Real-data origin safety (perturbation and truncation of all data after each origin, release run `{{V:os_run}}`,
  git 1f995a1, clean tree). Every forecast input, training matrix, baseline and the planner proxy I0 were compared
  before and after the change. Total unexpected differences: **{{V:os_total}}**. The last column shows the
  perturbation really changed data after the origin, so a leak would have shown up. Files:
  `docs/phase2_remediation/origin_safety/`.

{{TABLE:E_origin_safety}}

Cohort reconciliation:

{{TABLE:cohort}}

---

## F. Training experiments (one change at a time, eval plan 14.14)

| ID | Model | Change from reference | Information set |
|---|---|---|---|
| E1/E4 | `lgbm` | reference: POS labels, Tweedie, `FEATURES_A`, quantile bounds | I0 |
| E2 | `lgbm_est` | labels = estimated demand | I0 |
| E3 | `lgbm_avail` | + 3 availability features | I0 |
| E5 | `lgbm_median` | L1 objective | I0 |
| TB | `lgbm_promo_scenario` | + `known_ratio`, `known_promo` (SYNTHETIC records) | I1/I2 |

Fit counts, fallbacks and feature-schema hashes are in section P. Model failures in the run: {{V:model_failures}}.

---

## G. Primary POS forecasting table (Track A, development window)

{{TABLE:G_primary}}

RMSSE and MASE (series-level, revenue-weighted and median):

{{TABLE:G_scaled}}

Secondary target, estimated demand as known at the dev end (E10):

{{TABLE:G_secondary_est}}

Sensitivity, POS excluding weeks with a flagged stockout (E11; removed {{V:e11_removed_rows}} cells, {{V:e11_removed_units}} units):

{{TABLE:G_pos_excl_stockout}}

---

## H. Results by horizon, lag, block and segment

{{TABLE:H_horizon_lag_block}}

{{TABLE:H_segments}}

{{TABLE:H_business}}

ABC x XYZ:

{{TABLE:H_abc_xyz}}

Where it fails (generated, not hand-picked): worst series by absolute error, then worst slices (not small-sample) by WAPE.

{{TABLE:fail_series}}

{{TABLE:fail_slices}}

---

## I. Champion-selection history and challenger decisions

Choices at each block boundary (forward, matured cells only):

{{TABLE:I_choices}}

Final choice at the dev end: {{V:final_choice}}.

FVA steps (Track A):

{{TABLE:I_fva}}

Challenger rule (all five must hold; eligibility only, the reviewer decides):

{{TABLE:I_challengers}}

Segment detail:

{{TABLE:I_challenger_segments}}

---

## J. Calibration and prediction intervals

{{TABLE:J_intervals_overall}}

By horizon (calibrated):

{{TABLE:J_intervals_horizon}}

By champion segment (calibrated):

{{TABLE:J_intervals_segment}}

Calibration per block and horizon (first rows; full file `results/E9_calibration_by_block.csv`):

{{TABLE:J_calibration}}

---

## K. Statistical uncertainty and bootstrap comparisons

Statistic: WAPE(base) - WAPE(other) in percentage points (positive favors `other`). Robust superiority requires the
series and time-block 95% intervals and the series Bonferroni interval to exclude zero.

{{TABLE:K_bootstrap}}

---

## L. Stockout sensitivity and new products

{{TABLE:L_stockout}}

Cells with a flagged stockout target week at each setting:

{{TABLE:L_stockout_cohort}}

NPI analogue benchmark (E13):

{{TABLE:L_npi}}

---

## M. SIMULATED inventory at matched achieved fill rate

Cohort {{V:inv_cohort}} series; opening inventory value {{V:inv_opening_usd}} (SIMULATED, identical for every model).

{{TABLE:M_matched}}

Sensitivity at the 95% target (lead time 1 / 4, warm-up 8, opening x0.5 / x1.5):

{{TABLE:M_sensitivity}}

---

## N. Independent numerical spot checks

Independent validation (`independent_validation.py`; raw CSV, separate code): {{V:independent_summary}}.

{{TABLE:N_independent}}

The 9 diagnostics that failed in the audit, re-run ({{V:diagnostics_summary}}):

{{TABLE:N_diagnostics}}

---

## O. Testing, coverage and failure injection

Final run on commit a1ef50c (clean tree, no API key, API base URL pointed at a closed local port so no live call can
succeed): **345 passed, 0 failed** (3 min 24 s). Coverage 91% overall; `governance_controls` 90-100% per module;
`metrics.py` 96%; new modules `phase2_eval.py` 98%, `phase2_dev.py` 92%, `npi.py` 100%, `backtest.py` 96%,
`champion.py` 99%. ruff, ruff format and mypy (strict, 94 files) clean. Details: `docs/phase2_remediation/PROGRESS.md`.

Failure injection:
- statsforecast crash: isolated, recorded, selection refuses to proceed;
- failed chosen model in the cycle: seasonal-naive substitution, flagged for review;
- interrupted CSV write: the previous file survives;
- unmatured residual in calibration: detected;
- missing or non-finite predictions: refused;
- unknown segment label: refused;
- inventory inputs: validation raises.

---

## P. Reproducibility

| Item | Value |
|---|---|
| Run | `{{V:run_id}}` ({{V:evidence_class}}) |
| Git revision | `{{V:git_revision}}` (dirty: {{V:git_dirty}}) |
| Config sha256 | `{{V:config_sha}}` |
| uv.lock sha256 | `{{V:uv_lock_sha}}` |
| Track B records read (`dev_cutoff_ok`) | {{V:track_b_records}} |

Tables read:

{{TABLE:P_tables_read}}

{{TABLE:P_fit_counts}}

{{TABLE:P_fallbacks}}

{{TABLE:P_schema}}

{{TABLE:P_timings}}

---

## Q. Historical claim correction register

| # | Claim (where) | Status now | Action |
|---|---|---|---|
| C1 | Champion WAPE 23.9% / 23.8% on the frozen test (README) | HISTORICAL (v1, estimated-demand target) | Labeled HISTORICAL in README; never called unseen for v2 |
| C2 | Interval coverage 80.7% on the frozen test | Not out-of-sample (P2-01) | Labeled in README |
| C3 | "Beats today's process" / planner proxy 42.2% | Indefensible as stated | Removed; comparator is `planner_proxy_i0` (an assumed rule, not today's process) |
| C4 | Beats seasonal naive at all blocks | HISTORICAL | Labeled |
| C5 | Champion needs less inventory for the same fill rate | Not supported then (fill rates differed) | Replaced by the matched comparison (M) |
| C6 | Bootstrap gain vs ETS | HISTORICAL, interval likely too narrow | Labeled HISTORICAL; the v2.4 family (K) does not include ETS, so the current gain vs ETS is a point value only |
| C7 | Dev champion 24.47% etc. | STALE | Replaced by this run (G) |
| C8 | "P10/P50/P90" | CONFLICTING | Point labeled as a mean (CLAUDE.md, handbook) |
| C9 | Model card target = unconstrained units | CONFLICTING | Model card updated (POS primary) |
| C10 | Last price carried forward (statistical forecast) | CONFLICTING | Superseded: Track A has no target-week price covariate |
| C11 | 5 random spot checks | Weak | Replaced by the independent validation (N) |
| C12 | Business rules (x1.30 proxy, assortment gap) | STALE | Business rules updated (Track A / B proxy; extended zero-sales period) |
| C13 | Lag accuracy 21.6% / 22.5% / 24.1% (frozen) | HISTORICAL | Labeled |
| C14 | POS robustness on the frozen test | HISTORICAL | Labeled |

---

## R. Known weaknesses and unresolved limitations

1. **The champion does not beat plain LightGBM** ({{V:fva_champion_vs_lgbm}} WAPE points). The cause shows in the
   section I table:
   - at boundaries 231-247, forward selection picked ETS for the smooth segment and the portfolio, because ETS led on
     the matured cells at those boundaries;
   - it switched to LightGBM later.
   The registered rules were followed. Whether to simplify the champion is a reviewer decision.
2. **The most accurate model is not eligible.** `lgbm_median` has the lowest pooled WAPE and its gain over the champion
   is robust in the bootstrap family (section K). It fails two registered conditions:
   - absolute bias (criterion 2);
   - the segment condition, decided by the small `inactive_52w` segment, which meets the registered applicability floor.
3. **The gain over ETS is small** ({{V:fva_champion_vs_ets}} points). ETS is not in the registered bootstrap family,
   so this gain has no registered interval.
4. **Intervals.** Coverage is on target, but the champion's width shape comes from LightGBM quantiles (P2-24).
5. **Few time blocks.** 32 origins limit the time-block bootstrap; some comparisons are not robust.
6. **NPI evidence too small.** NPI: {{V:npi_status}}.
7. **Inventory is SIMULATED** on retailer POS with assumed lead time, review period, cost and opening stock (A40-A42).
8. **Track B rests on SYNTHETIC records** generated from realized prices; it is scenario analysis only.
9. **The frozen test is spent.** No v2 result on it may be called unseen. No v2.4 result was measured on it.

---

## S. Registered PASS/FAIL criteria with observed values

Forecasting pass criteria (v2.4 14.6, unchanged from v1/v2.3):

{{TABLE:S_pass}}

Acceptance tests registered before measurement (v2.4 14.15):

| # | Acceptance test | Evidence | Result |
|---|---|---|---|
| 1 | Final offsets and cycle P10/P90 identical under post-cutoff perturbation | `test_final_offsets_and_cycle_intervals_identical_under_post_cutoff_perturbation`; diagnostics D9 | PASS |
| 2 | Dev scoring targets identical under post-cutoff perturbation | `test_dev_targets_identical_under_post_cutoff_perturbation`; D9 | PASS |
| 3 | Inventory sigma at T unchanged when the T+1 actual changes | `test_sigma_at_T_unchanged_when_the_T_plus_1_actual_changes`; D7 + control | PASS |
| 4 | Training features at t unchanged when data after t changes | `test_training_features_at_t_unchanged_when_data_after_t_changes` | PASS |
| 5 | Selection at b unchanged when unmatured outcomes change | `test_selection_at_b_unchanged_when_unmatured_outcomes_change` | PASS |
| 6 | Dev loader rejects post-cutoff values; sentinels reach no output | `test_loader_guard_rejects_observed_values_after_the_cutoff`, `test_sentinels_reach_no_backtest_output`, `test_runner_results_are_blind_to_data_after_the_cutoff` | PASS |
| 7 | Track A unchanged when SYNTHETIC records change | evaluation-track tests A-G (`test_evaluation_tracks.py`) | PASS |
| 8 | Hand example and inventory ledger reproduced by independent code | independent validation L1, L10 | see N |
| 9 | Missing or non-finite eligible predictions fail | `test_missing_or_non_finite_eligible_predictions_fail` | PASS |
| 10 | Categorical mapping persisted; unknown label raises | `test_segment_mapping_is_persisted_and_unknown_labels_raise` | PASS |
| 11 | ABC revenue reconciles to raw dev revenue | `test_observed_revenue_reconciles_to_independent_raw_revenue`; independent validation L9 | PASS |

---

## T. Decisions required from the independent reviewer

1. **Gate 3 verdict.** Proposed: PASS on the registered criteria 1-3, with the weaknesses in section R recorded as known
   limitations. The reviewer decides.
2. **Champion form.** Keep forward per-segment selection (registered), or register a simpler champion (global LightGBM)
   for Phase 3+. This is a methodology change and needs a dated v2 amendment before any use.
3. **`lgbm_median`.** Not eligible under the registered rule. Decide whether the segment-applicability floor should be
   revisited for future work (never retroactively).
4. **Cycle view (P2-22).** Labeling only, or also offer a Track A cycle view.
5. **User-owned security action:** API key rotation remains outstanding unless the owner confirms it.
