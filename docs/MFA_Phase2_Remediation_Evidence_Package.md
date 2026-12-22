# MFA Phase 2 Remediation Evidence Package (Gate 3 FIX)

Prepared for the independent reviewer. Generated from `docs/phase2_remediation/package_template.md` by
`docs/phase2_remediation/build_package.py`; every result number below is filled in from the release run's files in
`docs/phase2_remediation/results/` (run `phase2-dev-20261221T094157629101Z-91c571`). Full tables: `docs/phase2_remediation/results_tables.md`.

Scope: development data only (week_idx <= 264). No frozen-test evaluation, no frozen inbox or answer key, no live AI
call, no new synthetic data, no production cycle, no push. Every inventory number is SIMULATED (a relative comparison
between forecasts, never a saving). Track B numbers carry the label "SYNTHETIC ADVANCE INFORMATION — generated from realized historical prices. Scenario analysis only."

---

## A. Executive summary and business interpretation

**What was wrong (Gate 3 FIX).** The audit found 22 issues and the reviewer added 4 (P2-01..P2-26). The biggest:
- future data reached development numbers: final interval offsets (P2-01) and scoring targets (P2-03);
- the code scored against estimated demand, though the plan says POS (P2-02);
- Track A was trained with promotion inputs it could not have at forecast time (P2-04, P2-23);
- the inventory comparison was not made at equal service (P2-05).

**What was done.** Every registered method in eval plan v2.4 section 14 is implemented, tested and run once from a clean
revision on an isolated development database that physically ends at week_idx 264:
- Rows: 1,102,508 scored cells, 4,836 item x state series, 32 development origins x 8 horizons.
- Run time: 10.6 minutes, peak memory 2.94 GB.

**Headline (Track A, POS, development window).**

| | Value |
|---|---|
| Champion WAPE (accuracy) | 28.36% (71.6%) |
| Champion bias | -0.07% |
| FVA vs seasonal naive | 19.10 WAPE points |
| FVA vs planner proxy I0 | 19.37 WAPE points |
| FVA vs ETS (best statistical baseline) | 0.30 WAPE points |
| FVA vs plain LightGBM reference | -0.32 WAPE points |
| Registered pass criteria 1-3 | PASS |
| P10-P90 coverage (champion) | 79.7% |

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
  | Champion | $224,903 |
  | Seasonal naive | $527,896 |
  | Planner proxy I0 | $529,459 |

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
| P2-12 | Spot checks not independent | Independent script: raw CSV, separate code, no production metric imports | `docs/phase2_remediation/independent_validation.py` | - | N | 11 PASS / 0 FAIL (run phase2-dev-20261221T094157629101Z-91c571) | - | RESOLVED |
| P2-13 | Real-data origin-safety coverage gaps | OS checker extended to FeatureCache rows, every training set, aligned snaive, planner proxy I0; runner sentinel test | `origin_safety_real.py`, `phase2_dev.py` | `test_runner_results_are_blind_to_data_after_the_cutoff`, `test_dev_database_reads_nothing_after_the_cutoff`, `test_sentinels_reach_no_backtest_output` | E, O | Real-data OS run origin-safety-real-20261221T095326723227Z-25d010: 0 unexpected differences at origins 239, 247, 255, 262 | Origins are a sample of 4 of the 32 dev origins | RESOLVED |
| P2-14 | Reliability gaps | Atomic writes; optional-model failures isolated and recorded; cycle substitution flagged for review; feature-schema hash and boosters | `pipeline.py`, `backtest.py`, `champion.py`, `build.py` | `test_phase2_reliability.py` (5 tests) | O, P | Failures visible; registered runs stop on any failure | The reference LightGBM is not isolated (the champion depends on it) | RESOLVED |
| P2-15 | `searchsorted` on an unsorted array | Explicit, versioned segment-code mapping; unknown label raises | `segment.py`, `build.py` | `test_segment_mapping_is_persisted_and_unknown_labels_raise` | O | - | - | RESOLVED |
| P2-16 | Segmentation details (pre-launch zeros, ties, k < 2) | Post-launch window; `inactive_52w`, `insufficient_evidence`, `not_launched`; deterministic ties | `segment.py` | `test_post_launch_segmentation_labels`, `test_xyz_uses_the_post_launch_window_and_mean_zero_is_z`, `test_abc_ties_break_by_item_then_state_and_zero_revenue_is_c` | H | - | New small segments appear in the views (flagged small-sample) | RESOLVED |
| P2-17 | Train/serve feature-vintage skew | `FeatureCache`: rows at origin t from the snapshot at t | `build.py` | `test_training_features_at_t_unchanged_when_data_after_t_changes` | E | - | - | RESOLVED |
| P2-18 | Loss and weighting | Median (L1) challenger; volume concentration reported (no weighted model) | `backtest.py`, `phase2_eval.py` | `test_every_model_carries_track_information_set_history_and_target` | F, I | `lgbm_median` best pooled WAPE, not eligible | Weighting left exploratory (registered) | RESOLVED (result reported) |
| P2-19 | Seasonal naive calendar misalignment | `snaive_fiscal`, `snaive_event` as comparisons only | `baselines.py`, `arrays.py` | `test_aligned_seasonal_naive_sources_and_fallbacks` | G | Fiscal alignment equals the 52-week lag on Walmart weeks; event alignment slightly worse | Comparisons never replace the registered `snaive` | RESOLVED |
| P2-20 | No NPI launch curve | Analogue benchmark (exploratory) | `npi.py` | `test_npi_analogue_matches_an_independent_calculation`, `test_npi_analogue_falls_back_to_ma8_without_enough_analogues` | L | EXPLORATORY: sample below 30 series or 1,000 cells | Sample too small to decide | RESOLVED WITH LIMITATION |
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
  | v2 (v2.4) | `c84f4535f0ee679f825af74a9dd31b6d643b12d47cada06dd41c538d98a9eeef` |
  | v1 (frozen, unchanged) | `38780d24890095cebf7dd6420414e59c9bc20df6455f24ea926fcacc2c5cd1b7` |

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
- Real-data origin safety (perturbation and truncation of all data after each origin, release run `origin-safety-real-20261221T095326723227Z-25d010`,
  git 1f995a1, clean tree). Every forecast input, training matrix, baseline and the planner proxy I0 were compared
  before and after the change. Total unexpected differences: **0**. The last column shows the
  perturbation really changed data after the origin, so a leak would have shown up. Files:
  `docs/phase2_remediation/origin_safety/`.

| Origin position | week_idx | Future-perturbation checks (unexpected diffs) | Truncation checks (unexpected diffs) | Cells changed after the origin (perturbation applied) |
|---|---|---|---|---|
| 239 | 240 | 0 | 0 | 115,352 |
| 247 | 248 | 0 | 0 | 76,798 |
| 255 | 256 | 0 | 0 | 38,164 |
| 262 | 263 | 0 | 0 | 4,754 |

Cohort reconciliation:

| step | cells |
|---|---|
| potential cells (32 origins x series x 8 horizons) | 1,238,016 |
| target after the development cutoff | 135,408 |
| target <= cutoff | 1,102,608 |
| ... not eligible (not on sale, or before launch) | 100 |
| scored cohort (eligible, target <= cutoff) | 1,102,508 |

---

## F. Training experiments (one change at a time, eval plan 14.14)

| ID | Model | Change from reference | Information set |
|---|---|---|---|
| E1/E4 | `lgbm` | reference: POS labels, Tweedie, `FEATURES_A`, quantile bounds | I0 |
| E2 | `lgbm_est` | labels = estimated demand | I0 |
| E3 | `lgbm_avail` | + 3 availability features | I0 |
| E5 | `lgbm_median` | L1 objective | I0 |
| TB | `lgbm_promo_scenario` | + `known_ratio`, `known_promo` (SYNTHETIC records) | I1/I2 |

Fit counts, fallbacks and feature-schema hashes are in section P. Model failures in the run: {}.

---

## G. Primary POS forecasting table (Track A, development window)

| Model | Training target / fit | Evaluation target | Info set | Eligible rows | Actual units | WAPE | Accuracy | Bias | MAE | RMSE | RMSSE (rev-wtd) | P10-P90 coverage | FVA vs snaive (pp) | FVA vs planner proxy I0 (pp) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `champion` | per-segment forward choice among registered candidates | POS | I0 | 1,102,508 | 21,538,547 | 28.36% | 71.6% | -0.07% | 5.540 | 11.819 | 0.947 | 79.7% | 19.10 | 19.37 |
| `lgbm` | POS (approach A), Tweedie | POS | I0 | 1,102,508 | 21,538,547 | 28.04% | 72.0% | -5.18% | 5.477 | 12.048 | 0.926 | 80.1% | 19.42 | 19.69 |
| `lgbm_median` | POS (approach A), L1 (median) | POS | I0 | 1,102,508 | 21,538,547 | 27.41% | 72.6% | -5.32% | 5.355 | 11.425 | 0.917 | n/a | 20.05 | 20.32 |
| `lgbm_avail` | POS + 3 availability features (approach C), Tweedie | POS | I0 | 1,102,508 | 21,538,547 | 27.84% | 72.2% | -4.69% | 5.439 | 11.762 | 0.923 | n/a | 19.62 | 19.89 |
| `lgbm_est` | estimated demand (approach B), Tweedie | POS | I0 | 1,102,508 | 21,538,547 | 28.09% | 71.9% | -0.86% | 5.488 | 11.801 | 0.922 | n/a | 19.37 | 19.64 |
| `ets` | POS history, AutoETS per series | POS | I0 | 1,102,508 | 21,538,547 | 28.66% | 71.3% | 0.02% | 5.599 | 11.958 | 0.959 | n/a | 18.80 | 19.07 |
| `tsb` | POS history, TSB per series | POS | I0 | 1,102,508 | 21,538,547 | 29.92% | 70.1% | -0.59% | 5.845 | 12.145 | 0.973 | n/a | 17.54 | 17.81 |
| `croston` | POS history, Croston per series | POS | I0 | 1,102,508 | 21,538,547 | 29.99% | 70.0% | 0.20% | 5.858 | 12.078 | 0.984 | n/a | 17.47 | 17.74 |
| `ma8` | POS history (no fit) | POS | I0 | 1,102,508 | 21,538,547 | 29.77% | 70.2% | 0.45% | 5.816 | 12.260 | 0.980 | n/a | 17.69 | 17.96 |
| `naive` | POS history (no fit) | POS | I0 | 1,102,508 | 21,538,547 | 33.21% | 66.8% | -0.05% | 6.489 | 13.466 | 1.106 | n/a | 14.24 | 14.52 |
| `snaive` | POS history (no fit) | POS | I0 | 1,102,508 | 21,538,547 | 47.46% | 52.5% | -14.26% | 9.271 | 20.403 | 1.582 | n/a | 0.00 | 0.27 |
| `snaive_fiscal` | POS history, fiscal-week aligned (comparison only) | POS | I0 | 1,102,508 | 21,538,547 | 47.46% | 52.5% | -14.26% | 9.271 | 20.403 | 1.582 | n/a | 0.00 | 0.27 |
| `snaive_event` | POS history, event aligned (comparison only) | POS | I0 | 1,102,508 | 21,538,547 | 47.51% | 52.5% | -14.36% | 9.281 | 20.412 | 1.584 | n/a | -0.05 | 0.22 |
| `planner_proxy_i0` | POS history, LY x growth (no uplift) | POS | I0 | 1,102,508 | 21,538,547 | 47.73% | 52.3% | -3.35% | 9.324 | 21.695 | 1.589 | n/a | -0.27 | 0.00 |

RMSSE and MASE (series-level, revenue-weighted and median):

| model | series_used | series_excluded_zero_scale | rmsse_revenue_weighted | rmsse_median | mase_revenue_weighted | mase_median |
|---|---|---|---|---|---|---|
| naive | 4833 | 3 | 1.106 | 1.019 | 1.171 | 1.059 |
| snaive | 4833 | 3 | 1.582 | 1.127 | 1.934 | 1.186 |
| ma8 | 4833 | 3 | 0.980 | 0.819 | 1.076 | 0.871 |
| ets | 4833 | 3 | 0.959 | 0.813 | 1.026 | 0.858 |
| croston | 4833 | 3 | 0.984 | 0.811 | 1.114 | 0.868 |
| tsb | 4833 | 3 | 0.973 | 0.801 | 1.097 | 0.859 |
| planner_proxy_i0 | 4833 | 3 | 1.589 | 1.188 | 1.898 | 1.228 |
| lgbm | 4833 | 3 | 0.926 | 0.788 | 1.009 | 0.836 |
| champion | 4833 | 3 | 0.947 | 0.806 | 1.019 | 0.854 |
| snaive_fiscal | 4833 | 3 | 1.582 | 1.127 | 1.934 | 1.186 |
| snaive_event | 4833 | 3 | 1.584 | 1.125 | 1.940 | 1.189 |
| lgbm_est | 4833 | 3 | 0.922 | 0.793 | 1.006 | 0.844 |
| lgbm_avail | 4833 | 3 | 0.923 | 0.787 | 1.008 | 0.836 |
| lgbm_median | 4833 | 3 | 0.917 | 0.792 | 0.986 | 0.827 |

Secondary target, estimated demand as known at the dev end (E10):

| Model | Training target / fit | Evaluation target | Info set | Eligible rows | Actual units | WAPE | Accuracy | Bias | MAE | RMSE | RMSSE (rev-wtd) | P10-P90 coverage | FVA vs snaive (pp) | FVA vs planner proxy I0 (pp) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `champion` | per-segment forward choice among registered candidates | est. demand (dev-end vintage) | I0 | 1,102,508 | 22,260,280 | 26.67% | 73.3% | -3.31% | 5.385 | 11.467 | n/a | n/a | 19.62 | 19.49 |
| `lgbm` | POS (approach A), Tweedie | est. demand (dev-end vintage) | I0 | 1,102,508 | 22,260,280 | 26.61% | 73.4% | -8.25% | 5.373 | 11.813 | n/a | n/a | 19.68 | 19.56 |
| `lgbm_median` | POS (approach A), L1 (median) | est. demand (dev-end vintage) | I0 | 1,102,508 | 22,260,280 | 26.09% | 73.9% | -8.39% | 5.268 | 11.157 | n/a | n/a | 20.20 | 20.07 |
| `lgbm_avail` | POS + 3 availability features (approach C), Tweedie | est. demand (dev-end vintage) | I0 | 1,102,508 | 22,260,280 | 26.41% | 73.6% | -7.78% | 5.332 | 11.519 | n/a | n/a | 19.88 | 19.76 |
| `lgbm_est` | estimated demand (approach B), Tweedie | est. demand (dev-end vintage) | I0 | 1,102,508 | 22,260,280 | 26.20% | 73.8% | -4.07% | 5.290 | 11.444 | n/a | n/a | 20.09 | 19.97 |
| `ets` | POS history, AutoETS per series | est. demand (dev-end vintage) | I0 | 1,102,508 | 22,260,280 | 26.89% | 73.1% | -3.22% | 5.430 | 11.557 | n/a | n/a | 19.40 | 19.28 |
| `tsb` | POS history, TSB per series | est. demand (dev-end vintage) | I0 | 1,102,508 | 22,260,280 | 28.22% | 71.8% | -3.82% | 5.698 | 11.807 | n/a | n/a | 18.07 | 17.95 |
| `croston` | POS history, Croston per series | est. demand (dev-end vintage) | I0 | 1,102,508 | 22,260,280 | 28.23% | 71.8% | -3.05% | 5.699 | 11.702 | n/a | n/a | 18.07 | 17.94 |
| `ma8` | POS history (no fit) | est. demand (dev-end vintage) | I0 | 1,102,508 | 22,260,280 | 27.92% | 72.1% | -2.80% | 5.638 | 11.851 | n/a | n/a | 18.37 | 18.24 |
| `naive` | POS history (no fit) | est. demand (dev-end vintage) | I0 | 1,102,508 | 22,260,280 | 31.52% | 68.5% | -3.29% | 6.365 | 13.133 | n/a | n/a | 14.77 | 14.64 |
| `snaive` | POS history (no fit) | est. demand (dev-end vintage) | I0 | 1,102,508 | 22,260,280 | 46.29% | 53.7% | -17.04% | 9.347 | 20.485 | n/a | n/a | 0.00 | -0.13 |
| `snaive_fiscal` | POS history, fiscal-week aligned (comparison only) | est. demand (dev-end vintage) | I0 | 1,102,508 | 22,260,280 | 46.29% | 53.7% | -17.04% | 9.347 | 20.485 | n/a | n/a | 0.00 | -0.13 |
| `snaive_event` | POS history, event aligned (comparison only) | est. demand (dev-end vintage) | I0 | 1,102,508 | 22,260,280 | 46.33% | 53.7% | -17.14% | 9.354 | 20.497 | n/a | n/a | -0.03 | -0.16 |
| `planner_proxy_i0` | POS history, LY x growth (no uplift) | est. demand (dev-end vintage) | I0 | 1,102,508 | 22,260,280 | 46.17% | 53.8% | -6.49% | 9.321 | 21.615 | n/a | n/a | 0.13 | 0.00 |

Sensitivity, POS excluding weeks with a flagged stockout (E11; removed 255,345 cells, 3,101,017 units):

| Model | Training target / fit | Evaluation target | Info set | Eligible rows | Actual units | WAPE | Accuracy | Bias | MAE | RMSE | RMSSE (rev-wtd) | P10-P90 coverage | FVA vs snaive (pp) | FVA vs planner proxy I0 (pp) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `champion` | per-segment forward choice among registered candidates | POS excl. stockout weeks | I0 | 847,163 | 18,437,530 | 25.72% | 74.3% | -3.43% | 5.597 | 12.159 | n/a | n/a | 19.94 | 19.51 |
| `lgbm` | POS (approach A), Tweedie | POS excl. stockout weeks | I0 | 847,163 | 18,437,530 | 25.77% | 74.2% | -8.65% | 5.609 | 12.613 | n/a | n/a | 19.88 | 19.45 |
| `lgbm_median` | POS (approach A), L1 (median) | POS excl. stockout weeks | I0 | 847,163 | 18,437,530 | 25.10% | 74.9% | -8.43% | 5.463 | 11.780 | n/a | n/a | 20.55 | 20.13 |
| `lgbm_avail` | POS + 3 availability features (approach C), Tweedie | POS excl. stockout weeks | I0 | 847,163 | 18,437,530 | 25.53% | 74.5% | -8.14% | 5.556 | 12.244 | n/a | n/a | 20.12 | 19.70 |
| `lgbm_est` | estimated demand (approach B), Tweedie | POS excl. stockout weeks | I0 | 847,163 | 18,437,530 | 25.31% | 74.7% | -4.88% | 5.509 | 12.173 | n/a | n/a | 20.34 | 19.92 |
| `ets` | POS history, AutoETS per series | POS excl. stockout weeks | I0 | 847,163 | 18,437,530 | 25.88% | 74.1% | -3.47% | 5.632 | 12.222 | n/a | n/a | 19.77 | 19.35 |
| `tsb` | POS history, TSB per series | POS excl. stockout weeks | I0 | 847,163 | 18,437,530 | 27.30% | 72.7% | -4.08% | 5.941 | 12.479 | n/a | n/a | 18.35 | 17.93 |
| `croston` | POS history, Croston per series | POS excl. stockout weeks | I0 | 847,163 | 18,437,530 | 27.48% | 72.5% | -3.09% | 5.980 | 12.418 | n/a | n/a | 18.17 | 17.75 |
| `ma8` | POS history (no fit) | POS excl. stockout weeks | I0 | 847,163 | 18,437,530 | 26.94% | 73.1% | -3.21% | 5.862 | 12.539 | n/a | n/a | 18.71 | 18.29 |
| `naive` | POS history (no fit) | POS excl. stockout weeks | I0 | 847,163 | 18,437,530 | 30.06% | 69.9% | -3.40% | 6.542 | 13.830 | n/a | n/a | 15.59 | 15.17 |
| `snaive` | POS history (no fit) | POS excl. stockout weeks | I0 | 847,163 | 18,437,530 | 45.65% | 54.3% | -17.12% | 9.935 | 21.971 | n/a | n/a | 0.00 | -0.42 |
| `snaive_fiscal` | POS history, fiscal-week aligned (comparison only) | POS excl. stockout weeks | I0 | 847,163 | 18,437,530 | 45.65% | 54.3% | -17.12% | 9.935 | 21.971 | n/a | n/a | 0.00 | -0.42 |
| `snaive_event` | POS history, event aligned (comparison only) | POS excl. stockout weeks | I0 | 847,163 | 18,437,530 | 45.66% | 54.3% | -17.24% | 9.938 | 21.964 | n/a | n/a | -0.01 | -0.44 |
| `planner_proxy_i0` | POS history, LY x growth (no uplift) | POS excl. stockout weeks | I0 | 847,163 | 18,437,530 | 45.23% | 54.8% | -6.33% | 9.843 | 23.110 | n/a | n/a | 0.42 | 0.00 |

---

## H. Results by horizon, lag, block and segment

| View | Level | Rows | Units | Small sample | WAPE champion | WAPE lgbm | WAPE ets | WAPE snaive | WAPE planner_proxy_i0 | Bias champion |
|---|---|---|---|---|---|---|---|---|---|---|
| horizon | h1 | 154,729 | 3,031,964 |  | 24.39% | 24.55% | 24.31% | 47.20% | 45.24% | -0.89% |
| horizon | h2 | 149,896 | 2,936,235 |  | 25.92% | 25.95% | 26.04% | 47.32% | 46.29% | -0.87% |
| horizon | h3 | 145,063 | 2,839,787 |  | 27.26% | 27.11% | 27.44% | 47.38% | 47.06% | -0.68% |
| horizon | h4 | 140,230 | 2,745,114 |  | 28.23% | 28.09% | 28.55% | 47.44% | 47.73% | -0.33% |
| horizon | h5 | 135,397 | 2,642,933 |  | 29.32% | 28.90% | 29.76% | 47.52% | 48.37% | 0.28% |
| horizon | h6 | 130,564 | 2,545,336 |  | 30.32% | 29.75% | 30.81% | 47.58% | 48.91% | 0.54% |
| horizon | h7 | 125,731 | 2,447,054 |  | 31.14% | 30.36% | 31.66% | 47.65% | 49.36% | 0.87% |
| horizon | h8 | 120,898 | 2,350,124 |  | 31.90% | 30.93% | 32.46% | 47.68% | 49.86% | 1.03% |
| lag | lag2 | 149,896 | 2,936,235 |  | 25.92% | 25.95% | 26.04% | 47.32% | 46.29% | -0.87% |
| lag | lag4 | 140,230 | 2,745,114 |  | 28.23% | 28.09% | 28.55% | 47.44% | 47.73% | -0.33% |
| block | 231 | 309,405 | 6,246,353 |  | 27.58% | 28.23% | 27.52% | 47.67% | 48.57% | -2.24% |
| block | 239 | 309,503 | 6,060,522 |  | 28.95% | 27.93% | 29.18% | 47.91% | 47.53% | 2.09% |
| block | 247 | 309,504 | 5,795,120 |  | 29.06% | 28.22% | 29.71% | 48.35% | 47.78% | 2.67% |
| block | 255 | 174,096 | 3,436,552 |  | 27.55% | 27.55% | 28.04% | 44.78% | 46.46% | -4.54% |

| View | Level | Rows | Units | Small sample | WAPE champion | WAPE lgbm | WAPE ets | WAPE snaive | WAPE planner_proxy_i0 | Bias champion |
|---|---|---|---|---|---|---|---|---|---|---|
| pattern | erratic | 45,951 | 593,301 |  | 46.64% | 46.64% | 53.87% | 72.68% | 71.36% | -8.29% |
| pattern | inactive_52w | 1,805 | 2,697 |  | 100.00% | 124.67% | 100.00% | 100.00% | 100.00% | -100.00% |
| pattern | insufficient_evidence | 196 | 4,433 |  | 43.16% | 40.87% | 42.34% | 78.84% | 78.68% | -25.87% |
| pattern | intermittent | 130,201 | 1,245,765 |  | 43.64% | 42.71% | 44.62% | 89.37% | 85.38% | -7.83% |
| pattern | lumpy | 20,298 | 159,994 |  | 59.20% | 59.20% | 59.29% | 109.54% | 97.93% | -9.89% |
| pattern | not_launched | 108 | 6,508 |  | 100.00% | 87.77% | 100.00% | 100.00% | 100.00% | -100.00% |
| pattern | smooth | 903,949 | 19,525,849 |  | 26.54% | 26.24% | 26.59% | 43.48% | 44.17% | 0.81% |
| champion_segment | erratic | 45,847 | 589,298 |  | 46.56% | 46.56% | 53.80% | 72.74% | 71.41% | -8.11% |
| champion_segment | inactive_52w | 1,805 | 2,697 |  | 100.00% | 124.67% | 100.00% | 100.00% | 100.00% | -100.00% |
| champion_segment | insufficient_evidence | 172 | 2,816 |  | 42.29% | 38.68% | 43.04% | 100.50% | 100.25% | -31.42% |
| champion_segment | intermittent | 130,193 | 1,245,692 |  | 43.64% | 42.70% | 44.62% | 89.37% | 85.38% | -7.82% |
| champion_segment | lumpy | 20,266 | 157,869 |  | 58.83% | 58.83% | 58.97% | 109.90% | 98.13% | -8.87% |
| champion_segment | not_launched | 108 | 6,508 |  | 100.00% | 87.77% | 100.00% | 100.00% | 100.00% | -100.00% |
| champion_segment | npi | 1,836 | 62,199 |  | 42.71% | 42.71% | 42.51% | 42.51% | 42.51% | -24.93% |
| champion_segment | smooth | 902,281 | 19,471,468 |  | 26.50% | 26.20% | 26.55% | 43.49% | 44.18% | 0.88% |
| abc | A | 426,178 | 15,374,675 |  | 24.49% | 24.31% | 24.65% | 42.62% | 42.52% | 0.49% |
| abc | B | 337,558 | 4,328,683 |  | 33.63% | 32.94% | 33.68% | 55.29% | 56.11% | -0.35% |
| abc | C | 338,772 | 1,835,189 |  | 48.37% | 47.67% | 50.43% | 69.53% | 71.57% | -4.09% |
| xyz | X | 544,565 | 16,141,819 |  | 24.08% | 23.90% | 24.11% | 37.65% | 38.85% | 0.95% |
| xyz | Y | 466,744 | 4,582,334 |  | 39.19% | 38.56% | 39.91% | 74.51% | 72.38% | -1.71% |
| xyz | Z | 91,199 | 814,394 |  | 52.28% | 50.80% | 55.63% | 89.67% | 85.09% | -10.87% |
| npi | npi | 1,836 | 62,199 |  | 42.71% | 42.71% | 42.51% | 42.51% | 42.51% | -24.93% |
| npi | not_npi | 1,100,672 | 21,476,348 |  | 28.32% | 27.99% | 28.62% | 47.47% | 47.74% | 0.01% |
| high_revenue | top10pct | 110,352 | 6,491,058 |  | 22.38% | 22.68% | 22.55% | 40.06% | 41.71% | 1.01% |
| high_revenue | rest | 992,156 | 15,047,489 |  | 30.94% | 30.35% | 31.30% | 50.65% | 50.33% | -0.53% |

| View | Level | Rows | Units | Small sample | WAPE champion | WAPE lgbm | WAPE ets | WAPE snaive | WAPE planner_proxy_i0 | Bias champion |
|---|---|---|---|---|---|---|---|---|---|---|
| category | HOBBIES | 386,460 | 6,278,848 |  | 28.92% | 29.15% | 29.42% | 51.18% | 51.35% | -1.01% |
| category | HOUSEHOLD | 716,048 | 15,259,699 |  | 28.13% | 27.58% | 28.35% | 45.92% | 46.24% | 0.32% |
| state | CA | 367,508 | 9,879,328 |  | 25.63% | 25.23% | 25.88% | 43.86% | 43.85% | 0.50% |
| state | TX | 367,464 | 6,170,283 |  | 31.19% | 30.80% | 31.41% | 50.49% | 51.83% | -0.20% |
| state | WI | 367,536 | 5,488,936 |  | 30.09% | 29.97% | 30.57% | 50.54% | 50.12% | -0.93% |
| price_cut_target | yes | 9,215 | 130,467 |  | 56.07% | 52.59% | 61.41% | 86.55% | 81.42% | 10.34% |
| price_cut_target | no | 1,093,293 | 21,408,080 |  | 28.19% | 27.89% | 28.46% | 47.22% | 47.52% | -0.13% |
| promo_confirmation_proxy_hindsight | yes | 4,078 | 41,901 |  | 58.06% | 57.91% | 72.94% | 86.11% | 80.81% | 22.48% |
| promo_confirmation_proxy_hindsight | no | 1,098,430 | 21,496,646 |  | 28.30% | 27.98% | 28.57% | 47.38% | 47.67% | -0.11% |
| stockout_target | yes | 255,345 | 3,101,017 |  | 44.08% | 41.48% | 45.21% | 58.20% | 62.61% | 19.95% |
| stockout_target | no | 847,163 | 18,437,530 |  | 25.72% | 25.77% | 25.88% | 45.65% | 45.23% | -3.43% |
| event_target | event | 512,602 | 9,827,008 |  | 28.92% | 28.21% | 29.34% | 47.72% | 48.12% | 1.62% |
| event_target | non_event | 589,906 | 11,711,539 |  | 27.89% | 27.89% | 28.09% | 47.24% | 47.41% | -1.48% |
| moving_holiday | moving_holiday | 203,098 | 4,016,928 |  | 27.87% | 28.03% | 28.01% | 47.97% | 48.77% | -0.41% |
| moving_holiday | other | 899,410 | 17,521,619 |  | 28.47% | 28.04% | 28.81% | 47.34% | 47.49% | 0.01% |

ABC x XYZ:

| View | Level | Rows | Units | Small sample | WAPE champion | WAPE lgbm | WAPE snaive | Bias champion |
|---|---|---|---|---|---|---|---|---|
| abc_xyz | AX | 329,897 | 12,916,697 |  | 22.45% | 22.38% | 36.05% | 0.94% |
| abc_xyz | AY | 82,081 | 2,054,666 |  | 32.36% | 31.92% | 76.84% | 0.18% |
| abc_xyz | AZ | 14,200 | 403,312 |  | 49.53% | 47.32% | 78.73% | -12.23% |
| abc_xyz | BX | 171,091 | 2,790,292 |  | 29.75% | 29.15% | 43.40% | 1.12% |
| abc_xyz | BY | 149,645 | 1,387,579 |  | 40.02% | 39.22% | 73.40% | -3.12% |
| abc_xyz | BZ | 16,822 | 150,812 |  | 46.46% | 45.14% | 108.81% | -1.98% |
| abc_xyz | CX | 43,577 | 434,830 |  | 35.95% | 35.28% | 48.36% | -0.06% |
| abc_xyz | CY | 235,018 | 1,140,089 |  | 50.47% | 49.71% | 71.67% | -3.39% |
| abc_xyz | CZ | 60,177 | 260,270 |  | 59.92% | 59.48% | 95.54% | -13.92% |

Where it fails (generated, not hand-picked): worst series by absolute error, then worst slices (not small-sample) by WAPE.

| item_id | state_id | abs_error | units | wape |
|---|---|---|---|---|
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | |

| dimension | level | rows | units | wape | bias |
|---|---|---|---|---|---|
| pattern | inactive_52w | 1,805 | 2,697 | 100.00% | -100.00% |
| champion_segment | inactive_52w | 1,805 | 2,697 | 100.00% | -100.00% |
| champion_segment | not_launched | 108 | 6,508 | 100.00% | -100.00% |
| pattern | not_launched | 108 | 6,508 | 100.00% | -100.00% |
| abc_xyz | CZ | 60,177 | 260,270 | 59.92% | -13.92% |
| pattern | lumpy | 20,298 | 159,994 | 59.20% | -9.89% |
| champion_segment | lumpy | 20,266 | 157,869 | 58.83% | -8.87% |
| promo_confirmation_proxy_hindsight | yes | 4,078 | 41,901 | 58.06% | 22.48% |
| price_cut_target | yes | 9,215 | 130,467 | 56.07% | 10.34% |
| xyz | Z | 91,199 | 814,394 | 52.28% | -10.87% |
| abc_xyz | CY | 235,018 | 1,140,089 | 50.47% | -3.39% |
| abc_xyz | AZ | 14,200 | 403,312 | 49.53% | -12.23% |
| abc | C | 338,772 | 1,835,189 | 48.37% | -4.09% |
| pattern | erratic | 45,951 | 593,301 | 46.64% | -8.29% |
| champion_segment | erratic | 45,847 | 589,298 | 46.56% | -8.11% |

---

## I. Champion-selection history and challenger decisions

Choices at each block boundary (forward, matured cells only):

| Boundary (position) | _portfolio | erratic | inactive_52w | insufficient_evidence | intermittent | lumpy | not_launched | npi | smooth |
|---|---|---|---|---|---|---|---|---|---|
| 215 | snaive |  |  |  |  |  |  |  |  |
| 223 | lgbm | lgbm | lgbm | lgbm | ets | lgbm | lgbm | lgbm | lgbm |
| 231 | ets | lgbm | ets | ets | ets | lgbm | ets | lgbm | ets |
| 239 | ets | lgbm | snaive | ets | ets | lgbm | ets | lgbm | ets |
| 247 | ets | lgbm | snaive | ets | lgbm | lgbm | ets | lgbm | ets |
| 255 | lgbm | lgbm | snaive | lgbm | lgbm | lgbm | lgbm | lgbm | lgbm |
| 263 | lgbm | lgbm | snaive | lgbm | lgbm | lgbm | lgbm | lgbm | lgbm |

Final choice at the dev end: _portfolio: `lgbm`, erratic: `lgbm`, inactive_52w: `snaive`, insufficient_evidence: `lgbm`, intermittent: `lgbm`, lumpy: `lgbm`, not_launched: `lgbm`, npi: `lgbm`, smooth: `lgbm`.

FVA steps (Track A):

| from | to | wape_from | wape_to | fva_pp |
|---|---|---|---|---|
| snaive | lgbm | 47.46% | 28.04% | 19.42 |
| snaive | champion | 47.46% | 28.36% | 19.10 |
| planner_proxy_i0 | champion | 47.73% | 28.36% | 19.37 |
| lgbm | champion | 28.04% | 28.36% | -0.32 |

Challenger rule (all five must hold; eligibility only, the reviewer decides):

| Challenger | WAPE champion | WAPE challenger | abs bias champion | abs bias challenger | 1 lower WAPE | 2 lower abs bias | 3 no segment worse > 2 pts | 4 majority of blocks | 5 bootstrap CI > 0 | Segments worse | ELIGIBLE |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `lgbm_est` | 28.36% | 28.09% | 0.07% | 0.86% | True | False | False | True (3/4) | True (0.07 to 0.47 pp) | erratic, inactive_52w | False |
| `lgbm_avail` | 28.36% | 27.84% | 0.07% | 4.69% | True | False | False | True (3/4) | True (0.33 to 0.71 pp) | inactive_52w, insufficient_evidence | False |
| `lgbm_median` | 28.36% | 27.41% | 0.07% | 5.32% | True | False | False | True (4/4) | True (0.80 to 1.11 pp) | inactive_52w | False |

Segment detail:

| Challenger | Segment | Rows | Units | Applicable | Challenger - champion (pp) |
|---|---|---|---|---|---|
| lgbm_est | erratic | 45,951 | 593,301 | True | 2.80 |
| lgbm_est | inactive_52w | 1,805 | 2,697 | True | 29.41 |
| lgbm_est | insufficient_evidence | 196 | 4,433 | True | -8.30 |
| lgbm_est | intermittent | 130,201 | 1,245,765 | True | -0.98 |
| lgbm_est | lumpy | 20,298 | 159,994 | True | 0.18 |
| lgbm_est | not_launched | 108 | 6,508 | True | -10.41 |
| lgbm_est | smooth | 903,949 | 19,525,849 | True | -0.32 |
| lgbm_avail | erratic | 45,951 | 593,301 | True | 0.50 |
| lgbm_avail | inactive_52w | 1,805 | 2,697 | True | 24.14 |
| lgbm_avail | insufficient_evidence | 196 | 4,433 | True | 6.90 |
| lgbm_avail | intermittent | 130,201 | 1,245,765 | True | -1.42 |
| lgbm_avail | lumpy | 20,298 | 159,994 | True | 0.05 |
| lgbm_avail | not_launched | 108 | 6,508 | True | -11.59 |
| lgbm_avail | smooth | 903,949 | 19,525,849 | True | -0.50 |
| lgbm_median | erratic | 45,951 | 593,301 | True | 0.46 |
| lgbm_median | inactive_52w | 1,805 | 2,697 | True | 68.91 |
| lgbm_median | insufficient_evidence | 196 | 4,433 | True | -2.71 |
| lgbm_median | intermittent | 130,201 | 1,245,765 | True | -1.82 |
| lgbm_median | lumpy | 20,298 | 159,994 | True | 0.24 |
| lgbm_median | not_launched | 108 | 6,508 | True | -4.44 |
| lgbm_median | smooth | 903,949 | 19,525,849 | True | -0.95 |

---

## J. Calibration and prediction intervals

| model | bounds | dimension | level | rows | coverage | under | over | mean_width | relative_width | pinball_lo_scaled | pinball_hi_scaled | winkler_scaled | zero_width_share | point_outside_share | crossed_collapsed_share |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| lgbm | calibrated | overall | all | 1,102,508 | 80.1% | 8.7% | 11.2% | 17.065 | 0.874 | 0.059 | 0.071 | 1.301 | 0.1% | 0.2% | 0.0% |
| lgbm | raw | overall | all | 1,102,508 | 79.6% | 9.1% | 11.3% | 17.037 | 0.872 | 0.059 | 0.071 | 1.302 | 0.1% | 0.2% | n/a |
| champion | calibrated | overall | all | 1,102,508 | 79.7% | 9.9% | 10.4% | 17.135 | 0.877 | 0.064 | 0.074 | 1.372 | 0.1% | 0.1% | 0.0% |
| champion | raw | overall | all | 1,102,508 | 77.9% | 11.3% | 10.8% | 16.908 | 0.865 | 0.064 | 0.074 | 1.374 | 0.1% | 0.2% | n/a |

By horizon (calibrated):

| model | bounds | dimension | level | rows | coverage | under | over | mean_width | relative_width | pinball_lo_scaled | pinball_hi_scaled | winkler_scaled | zero_width_share | point_outside_share | crossed_collapsed_share |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| lgbm | calibrated | horizon | h1 | 154,729 | 80.4% | 9.0% | 10.6% | 16.092 | 0.821 | 0.053 | 0.061 | 1.138 | 0.2% | 0.4% | 0.0% |
| lgbm | calibrated | horizon | h2 | 149,896 | 79.9% | 9.0% | 11.1% | 16.235 | 0.829 | 0.055 | 0.066 | 1.209 | 0.1% | 0.3% | 0.0% |
| lgbm | calibrated | horizon | h3 | 145,063 | 79.5% | 9.3% | 11.1% | 16.554 | 0.846 | 0.057 | 0.069 | 1.262 | 0.0% | 0.1% | 0.0% |
| lgbm | calibrated | horizon | h4 | 140,230 | 80.2% | 8.3% | 11.5% | 17.051 | 0.871 | 0.059 | 0.072 | 1.307 | 0.0% | 0.1% | 0.0% |
| lgbm | calibrated | horizon | h5 | 135,397 | 80.0% | 8.8% | 11.2% | 17.398 | 0.891 | 0.061 | 0.074 | 1.343 | 0.0% | 0.0% | 0.0% |
| lgbm | calibrated | horizon | h6 | 130,564 | 80.2% | 8.3% | 11.5% | 17.727 | 0.909 | 0.062 | 0.075 | 1.377 | 0.0% | 0.1% | 0.0% |
| lgbm | calibrated | horizon | h7 | 125,731 | 80.4% | 8.2% | 11.4% | 17.912 | 0.920 | 0.063 | 0.077 | 1.405 | 0.0% | 0.1% | 0.0% |
| lgbm | calibrated | horizon | h8 | 120,898 | 80.3% | 8.2% | 11.5% | 18.001 | 0.926 | 0.065 | 0.079 | 1.434 | 0.0% | 0.1% | 0.0% |
| champion | calibrated | horizon | h1 | 154,729 | 80.5% | 9.2% | 10.3% | 16.049 | 0.819 | 0.054 | 0.062 | 1.160 | 0.2% | 0.3% | 0.2% |
| champion | calibrated | horizon | h2 | 149,896 | 80.0% | 9.3% | 10.6% | 16.239 | 0.829 | 0.057 | 0.067 | 1.245 | 0.2% | 0.3% | 0.1% |
| champion | calibrated | horizon | h3 | 145,063 | 79.6% | 9.7% | 10.6% | 16.602 | 0.848 | 0.060 | 0.071 | 1.311 | 0.0% | 0.1% | 0.0% |
| champion | calibrated | horizon | h4 | 140,230 | 79.6% | 9.8% | 10.6% | 17.100 | 0.874 | 0.063 | 0.074 | 1.369 | 0.0% | 0.1% | 0.0% |
| champion | calibrated | horizon | h5 | 135,397 | 79.3% | 10.5% | 10.2% | 17.462 | 0.895 | 0.066 | 0.076 | 1.419 | 0.0% | 0.0% | 0.0% |
| champion | calibrated | horizon | h6 | 130,564 | 79.4% | 10.4% | 10.2% | 17.828 | 0.914 | 0.069 | 0.078 | 1.473 | 0.0% | 0.0% | 0.0% |
| champion | calibrated | horizon | h7 | 125,731 | 79.6% | 10.3% | 10.1% | 18.067 | 0.928 | 0.071 | 0.080 | 1.519 | 0.0% | 0.1% | 0.0% |
| champion | calibrated | horizon | h8 | 120,898 | 79.6% | 10.4% | 10.0% | 18.234 | 0.938 | 0.074 | 0.083 | 1.568 | 0.0% | 0.1% | 0.0% |

By champion segment (calibrated):

| model | bounds | dimension | level | rows | coverage | under | over | mean_width | relative_width | pinball_lo_scaled | pinball_hi_scaled | winkler_scaled | zero_width_share | point_outside_share | crossed_collapsed_share |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| lgbm | calibrated | champion_segment | erratic | 45,847 | 79.9% | 9.9% | 10.3% | 17.967 | 1.398 | 0.094 | 0.133 | 2.267 | 0.0% | 0.3% | 0.0% |
| lgbm | calibrated | champion_segment | inactive_52w | 1,805 | 87.0% | 9.6% | 3.4% | 2.989 | 2.000 | 0.100 | 0.963 | 10.625 | 5.6% | 12.1% | 0.9% |
| lgbm | calibrated | champion_segment | insufficient_evidence | 172 | 80.8% | 12.2% | 7.0% | 23.358 | 1.427 | 0.087 | 0.100 | 1.868 | 0.6% | 1.7% | 0.0% |
| lgbm | calibrated | champion_segment | intermittent | 130,193 | 78.8% | 9.5% | 11.7% | 12.039 | 1.258 | 0.083 | 0.121 | 2.045 | 0.3% | 0.6% | 0.0% |
| lgbm | calibrated | champion_segment | lumpy | 20,266 | 77.1% | 12.8% | 10.1% | 12.409 | 1.593 | 0.105 | 0.210 | 3.154 | 0.1% | 0.3% | 0.0% |
| lgbm | calibrated | champion_segment | not_launched | 108 | 50.0% | 0.0% | 50.0% | 27.139 | 0.450 | 0.100 | 0.666 | 7.664 | 0.0% | 0.0% | 0.0% |
| lgbm | calibrated | champion_segment | npi | 1,836 | 73.3% | 6.4% | 20.3% | 26.496 | 0.782 | 0.073 | 0.175 | 2.473 | 0.0% | 0.3% | 0.0% |
| lgbm | calibrated | champion_segment | smooth | 902,281 | 80.4% | 8.4% | 11.2% | 17.856 | 0.827 | 0.056 | 0.064 | 1.202 | 0.0% | 0.1% | 0.0% |
| champion | calibrated | champion_segment | erratic | 45,847 | 81.3% | 8.8% | 10.0% | 18.150 | 1.412 | 0.093 | 0.133 | 2.265 | 0.0% | 0.2% | 0.0% |
| champion | calibrated | champion_segment | inactive_52w | 1,805 | 96.5% | 0.0% | 3.5% | 2.574 | 1.723 | 0.100 | 0.956 | 10.562 | 10.7% | 5.3% | 10.7% |
| champion | calibrated | champion_segment | insufficient_evidence | 172 | 86.0% | 0.0% | 14.0% | 20.883 | 1.276 | 0.085 | 0.108 | 1.929 | 1.2% | 1.2% | 1.2% |
| champion | calibrated | champion_segment | intermittent | 130,193 | 79.3% | 8.5% | 12.2% | 11.788 | 1.232 | 0.095 | 0.130 | 2.244 | 0.2% | 0.6% | 0.1% |
| champion | calibrated | champion_segment | lumpy | 20,266 | 81.2% | 8.9% | 9.8% | 12.542 | 1.610 | 0.105 | 0.210 | 3.147 | 0.1% | 0.3% | 0.0% |
| champion | calibrated | champion_segment | not_launched | 108 | 50.0% | 0.0% | 50.0% | 15.751 | 0.261 | 0.100 | 0.754 | 8.544 | 0.0% | 0.0% | 0.0% |
| champion | calibrated | champion_segment | npi | 1,836 | 73.5% | 6.4% | 20.2% | 26.614 | 0.786 | 0.073 | 0.174 | 2.470 | 0.0% | 0.3% | 0.0% |
| champion | calibrated | champion_segment | smooth | 902,281 | 79.7% | 10.2% | 10.1% | 17.967 | 0.833 | 0.060 | 0.066 | 1.268 | 0.0% | 0.1% | 0.0% |

Calibration per block and horizon (first rows; full file `results/E9_calibration_by_block.csv`):

| model | block | source | n | pooled | q |
|---|---|---|---|---|---|
| lgbm | 215 | none (zeros) | [0, 0, 0, 0, 0, 0, 0, 0] | [False, False, False, False, False, False, False, False] | [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0] |
| lgbm | 223 | block 215 matured <= 223 | [38635, 33811, 28986, 24156, 19326, 14496, 9664, 4832] | [False, False, False, False, False, False, False, False] | [3.542033076445798e-05, 0.01194857829699098, 0.01833869343632446, 0.01826564589290552, 0.027306588241451765, 0.027671781382571627, 0.08241271922522267, 0.12527881249068212] |
| lgbm | 231 | block 223 matured <= 231 | [38659, 33827, 28995, 24163, 19331, 14499, 9666, 4833] | [False, False, False, False, False, False, False, False] | [0.0, 0.0, 0.0, 0.0, 2.1784833805921802e-05, 0.0037541783951317094, 0.037303344276545324, 0.0] |
| lgbm | 239 | block 231 matured <= 239 | [38666, 33833, 29000, 24167, 19334, 14501, 9668, 4835] | [False, False, False, False, False, False, False, False] | [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.01378724704069424, 0.06471300085393246] |
| lgbm | 247 | block 239 matured <= 247 | [38687, 33852, 29016, 24180, 19344, 14508, 9672, 4836] | [False, False, False, False, False, False, False, False] | [0.0, 0.0, 0.0, 0.0, 0.012357131022106742, 0.011977482008134022, 0.0500342436980319, 0.1079029387956963] |
| lgbm | 255 | block 247 matured <= 255 | [38688, 33852, 29016, 24180, 19344, 14508, 9672, 4836] | [False, False, False, False, False, False, False, False] | [0.0, 0.0, 1.9268820487997758e-08, 0.00011100231062967903, 0.0411346603771561, 0.0792194610560309, 0.15218816148963984, 0.3075313393354324] |
| champion | 215 | none (zeros) | [0, 0, 0, 0, 0, 0, 0, 0] | [False, False, False, False, False, False, False, False] | [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0] |
| champion | 223 | block 215 matured <= 223 | [38635, 33811, 28986, 24156, 19326, 14496, 9664, 4832] | [False, False, False, False, False, False, False, False] | [3.522432490160844, 3.503350805092459, 3.5059296643560276, 3.3269186699390634, 3.2501999669770107, 3.121330396726597, 3.1354485252328543, 3.1456763219066213] |
| champion | 231 | block 223 matured <= 231 | [38659, 33827, 28995, 24163, 19331, 14499, 9666, 4833] | [False, False, False, False, False, False, False, False] | [0.0, 0.0, 0.0, 0.0, 2.2885540781949676e-06, 0.00642155479055619, 0.04719473153393565, 0.0] |
| champion | 239 | block 231 matured <= 239 | [38666, 33833, 29000, 24167, 19334, 14501, 9668, 4835] | [False, False, False, False, False, False, False, False] | [0.0, 0.0, 0.0, 0.0, 0.0, 0.065948319645161, 0.1385986206777983, 0.2850776630443007] |
| champion | 247 | block 239 matured <= 247 | [38687, 33852, 29016, 24180, 19344, 14508, 9672, 4836] | [False, False, False, False, False, False, False, False] | [0.0, 0.05568563994402857, 0.1345281783731087, 0.15074633471854335, 0.20319918982556812, 0.24319357780055015, 0.3830580269041167, 0.5386554116842408] |
| champion | 255 | block 247 matured <= 255 | [38688, 33852, 29016, 24180, 19344, 14508, 9672, 4836] | [False, False, False, False, False, False, False, False] | [0.02064391051960308, 0.10395477124106467, 0.20304338786530143, 0.26838289436962304, 0.45690956342767497, 0.5734339207037358, 0.8364971100187336, 1.4228141875265836] |

---

## K. Statistical uncertainty and bootstrap comparisons

Statistic: WAPE(base) - WAPE(other) in percentage points (positive favors `other`). Robust superiority requires the
series and time-block 95% intervals and the series Bonferroni interval to exclude zero.

| base | other | point_pp | point_relative | series_ci95_lo | series_ci95_hi | series_bonferroni_lo | series_bonferroni_hi | time_block_ci95_lo | time_block_ci95_hi | time_block_bonferroni_lo | time_block_bonferroni_hi | two_way_ci95_lo | two_way_ci95_hi | two_way_bonferroni_lo | two_way_bonferroni_hi | robust_superiority |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| snaive | champion | 19.099 | 0.402 | 17.943 | 20.176 | 17.564 | 20.563 | 18.175 | 19.740 | 17.885 | 19.883 | 17.714 | 20.494 | 17.261 | 20.824 | True |
| planner_proxy_i0 | champion | 19.370 | 0.406 | 18.239 | 20.525 | 17.928 | 20.950 | 18.653 | 20.337 | 18.572 | 20.649 | 17.917 | 20.862 | 17.510 | 21.368 | True |
| champion | lgbm_est | 0.269 | 0.009 | 0.068 | 0.472 | -0.014 | 0.538 | -0.145 | 0.622 | -0.231 | 0.715 | -0.225 | 0.715 | -0.420 | 0.855 | False |
| champion | lgbm_avail | 0.520 | 0.018 | 0.333 | 0.706 | 0.220 | 0.776 | -0.043 | 1.027 | -0.179 | 1.155 | -0.143 | 1.107 | -0.317 | 1.208 | False |
| champion | lgbm_median | 0.949 | 0.033 | 0.795 | 1.113 | 0.763 | 1.174 | 0.584 | 1.270 | 0.525 | 1.353 | 0.549 | 1.346 | 0.450 | 1.432 | True |

---

## L. Stockout sensitivity and new products

| model | target | WAPE max_run=21 | WAPE max_run=28 | WAPE max_run=42 |
|---|---|---|---|---|
| champion | est_secondary | 26.86% | 26.67% | 26.49% |
| champion | pos | 28.36% | 28.36% | 28.36% |
| champion | pos_excluding_stockout_weeks | 26.21% | 25.72% | 25.19% |
| champion | pos_slice_non_stockout_target_week | 26.21% | 25.72% | 25.19% |
| champion | pos_slice_stockout_target_week | 43.27% | 44.08% | 44.64% |
| lgbm | est_secondary | 26.77% | 26.61% | 26.44% |
| lgbm | pos | 28.04% | 28.04% | 28.04% |
| lgbm | pos_excluding_stockout_weeks | 26.22% | 25.77% | 25.29% |
| lgbm | pos_slice_non_stockout_target_week | 26.22% | 25.77% | 25.29% |
| lgbm | pos_slice_stockout_target_week | 40.64% | 41.48% | 42.13% |
| lgbm_avail | est_secondary | 26.63% | 26.41% | 26.38% |
| lgbm_avail | pos | 27.91% | 27.84% | 27.97% |
| lgbm_avail | pos_excluding_stockout_weeks | 26.05% | 25.53% | 25.21% |
| lgbm_avail | pos_slice_non_stockout_target_week | 26.05% | 25.53% | 25.21% |
| lgbm_avail | pos_slice_stockout_target_week | 40.77% | 41.59% | 42.16% |
| lgbm_est | est_secondary | 26.28% | 26.20% | 25.99% |
| lgbm_est | pos | 27.91% | 28.09% | 28.14% |
| lgbm_est | pos_excluding_stockout_weeks | 25.68% | 25.31% | 24.75% |
| lgbm_est | pos_slice_non_stockout_target_week | 25.68% | 25.31% | 24.75% |
| lgbm_est | pos_slice_stockout_target_week | 43.33% | 44.61% | 45.56% |
| snaive | est_secondary | 46.42% | 46.29% | 46.15% |
| snaive | pos | 47.46% | 47.46% | 47.46% |
| snaive | pos_excluding_stockout_weeks | 46.10% | 45.65% | 45.12% |
| snaive | pos_slice_non_stockout_target_week | 46.10% | 45.65% | 45.12% |
| snaive | pos_slice_stockout_target_week | 56.84% | 58.20% | 59.46% |

Cells with a flagged stockout target week at each setting:

| max_run_days | rows | units |
|---|---|---|
| 21 | 204,465 | 2,717,292 |
| 28 | 255,345 | 3,101,017 |
| 42 | 315,548 | 3,511,353 |

NPI analogue benchmark (E13):

| Field | Value |
|---|---|
| series | 20 |
| cells | 1836 |
| units | 62199.0 |
| wape_npi_analogue | 47.31% |
| bias_npi_analogue | -20.05% |
| wape_champion | 42.71% |
| bias_champion | -24.93% |
| wape_naive | 42.70% |
| bias_naive | -15.27% |
| ci95_pp_champion_minus_npi_analogue | [-16.020710246075932, 1.3731294955195026] |
| bootstrap_undefined_draws_champion | 0 |
| ci95_pp_naive_minus_npi_analogue | [-14.80791386081668, 5.807129167990772] |
| bootstrap_undefined_draws_naive | 0 |
| adequate | False |
| status | EXPLORATORY: sample below 30 series or 1,000 cells |

---

## M. SIMULATED inventory at matched achieved fill rate

Cohort 4,832 series; opening inventory value $715,487 (SIMULATED, identical for every model).

| model | target | available | z | direct_fill_rate | direct_within_tolerance | direct_avg_inventory_usd | direct_carrying_cost_usd | direct_weeks_of_cover | direct_cycle_service | reason |
|---|---|---|---|---|---|---|---|---|---|---|
| snaive | 0.92 | True | 2.153 | 92.00% | True | $406,159 | $54,675 | 1.51 | 89.8% |  |
| snaive | 0.95 | True | 2.893 | 95.00% | True | $527,896 | $71,063 | 1.98 | 93.9% |  |
| snaive | 0.98 | False | n/a | n/a |  | n/a | n/a | n/a | n/a | target outside the achieved range (no extrapolation) |
| planner_proxy_i0 | 0.92 | True | 1.471 | 92.01% | True | $396,641 | $53,394 | 1.52 | 88.6% |  |
| planner_proxy_i0 | 0.95 | True | 2.164 | 95.00% | True | $529,459 | $71,273 | 2.04 | 93.5% |  |
| planner_proxy_i0 | 0.98 | False | n/a | n/a |  | n/a | n/a | n/a | n/a | target outside the achieved range (no extrapolation) |
| lgbm | 0.92 | True | 0.763 | 92.01% | True | $167,059 | $22,489 | 0.61 | 80.6% |  |
| lgbm | 0.95 | True | 1.314 | 95.00% | True | $219,462 | $29,543 | 0.81 | 88.1% |  |
| lgbm | 0.98 | True | 2.342 | 98.00% | True | $337,407 | $45,420 | 1.27 | 95.7% |  |
| champion | 0.92 | True | 0.505 | 92.01% | True | $171,357 | $23,067 | 0.63 | 78.8% |  |
| champion | 0.95 | True | 0.985 | 95.02% | True | $224,903 | $30,275 | 0.84 | 86.5% |  |
| champion | 0.98 | True | 1.867 | 98.00% | True | $345,073 | $46,452 | 1.30 | 94.8% |  |

Sensitivity at the 95% target (lead time 1 / 4, warm-up 8, opening x0.5 / x1.5):

| variant | model | available | direct_fill_rate | direct_avg_inventory_usd |
|---|---|---|---|---|
| reference | snaive | True | 95.00% | $527,896 |
| reference | planner_proxy_i0 | True | 95.00% | $529,459 |
| reference | lgbm | True | 95.00% | $219,462 |
| reference | champion | True | 95.02% | $224,903 |
| lead_time_1 | snaive | True | 95.02% | $369,197 |
| lead_time_1 | planner_proxy_i0 | True | 95.00% | $364,652 |
| lead_time_1 | lgbm | True | 95.01% | $147,533 |
| lead_time_1 | champion | True | 95.01% | $148,850 |
| lead_time_4 | snaive | False | n/a | n/a |
| lead_time_4 | planner_proxy_i0 | True | 95.01% | $882,577 |
| lead_time_4 | lgbm | True | 95.00% | $384,441 |
| lead_time_4 | champion | True | 95.01% | $398,063 |
| warmup_8 | snaive | True | 95.01% | $526,625 |
| warmup_8 | planner_proxy_i0 | True | 95.00% | $521,105 |
| warmup_8 | lgbm | True | 95.00% | $217,279 |
| warmup_8 | champion | True | 95.02% | $224,537 |
| opening_x0.5 | snaive | True | 95.01% | $534,302 |
| opening_x0.5 | planner_proxy_i0 | True | 95.00% | $532,067 |
| opening_x0.5 | lgbm | True | 95.01% | $219,796 |
| opening_x0.5 | champion | True | 95.01% | $224,047 |
| opening_x1.5 | snaive | True | 95.01% | $535,293 |
| opening_x1.5 | planner_proxy_i0 | True | 95.00% | $533,560 |
| opening_x1.5 | lgbm | True | 95.00% | $223,992 |
| opening_x1.5 | champion | True | 95.02% | $228,778 |

---

## N. Independent numerical spot checks

Independent validation (`independent_validation.py`; raw CSV, separate code): 11 PASS / 0 FAIL (run phase2-dev-20261221T094157629101Z-91c571).

| ID | Check | Result | Observed |
|---|---|---|---|
| L0 | raw access limited to the development window | PASS | {"max_sales_day": "d_1848", "max_price_wk": 11603} |
| L1 | hand-calculated metric example (plan v2.4 14.10) | PASS | {"abs_error_sum": 70.0, "actual_sum": 350.0, "wape": 0.2, "accuracy": 0.8, "signed_error": 30.0, "bias": 0.08571428571428572, "mae": 17.5, "rmse": 21.7944947177 |
| L2 | scored POS targets equal an independent store-day to item-state-week aggregation of the raw CSV | PASS | 0.0 |
| L3 | cohort counts recomputed from raw (on sale = listed in any store of the state; target >= launch) | PASS | {"potential": 1238016, "after_cutoff": 135408, "in_range": 1102608, "scored": 1102508, "ineligible": 100, "result_scored": 1102508} |
| L4 | seasonal naive recomputed independently (same week last year; post-launch MA8 fallback) | PASS | 0.0 |
| L5 | overall WAPE, bias, MAE, RMSE (POS primary) match the run's E6 table | PASS | 0.0 |
| L6 | block WAPEs and blocks won vs seasonal naive (criterion 3) match the run | PASS | 4 |
| L7 | champion interval coverage matches the run | PASS | 0.797229589 |
| L8 | series bootstrap 95% interval, snaive minus champion (pp), recomputed by index resampling | PASS | [17.942528, 20.175966] |
| L9 | ABC at the first dev origin (position 231) from observed store revenue (units x store price), ties by (item, state) | PASS | 0 |
| L10 | inventory ledger (one series, SIMULATED) replayed from raw POS: opening, unit cost, matured sigma, S, orders, receipts, lost sales | PASS | {"on_hand_begin": 0.0, "order_up_to": 0.0, "order": 0.0, "receipt": 0.0, "demand": 0.0, "served": 0.0, "lost": 0.0, "on_hand_end": 0.0, "sigma": 0.0, "opening_u |

The 9 diagnostics that failed in the audit, re-run (9 PASS, 0 FAIL, 1 SUPERSEDED):

| ID | Check | Result |
|---|---|---|
| D1 | MAE / RMSE / interval width / interval score / RMSSE-MASE available and correct on the hand example | PASS |
| D2 | statistical inference ratio: carried-forward last price vs reference price | SUPERSEDED |
| D6 | initial inventory | PASS |
| D7 | inventory sigma at decision origin T must not use any error unrealized at T (fallback included) | PASS |
| D7 | control: a matured error does move sigma (the check is not vacuous) | PASS |
| D8 | dev-week scoring target (as the remediated backtest computes it: estimate as of the dev end) unaffected by post-dev-end zeros | PASS |
| D8 | not-yet-flagged run at the dev end: later zeros add no imputation to a dev week (dev-end vintage) | PASS |
| D9 | post-dev-end perturbation: scored dev targets unchanged (POS primary and dev-end estimate) | PASS |
| D9 | final_offsets (initial calibration for the test window and the planning cycle) unchanged | PASS |
| D9 | planning cycle at the dev end: P10/P90 unchanged by post-dev-end actuals | PASS |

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
| Run | `phase2-dev-20261221T094157629101Z-91c571` (release (clean tree)) |
| Git revision | `7d7bbc14afeafe542b491236fd5e421a81c815f9` (dirty: False) |
| Config sha256 | `19d1e6a05c8fd43647dd9e3fb31bd5cc2395800f6de5d15c9d8a0a5d63cea27b` |
| uv.lock sha256 | `b64a9216e411279c8e54fa207fe0fa18e3ec9cd461b8c1783c521e707deefd9a` |
| Track B records read (`dev_cutoff_ok`) | 2,047 |

Tables read:

| Table | sha256 |
|---|---|
| sales_weekly | e79ae4dcdef1dad29cca7449e17fafffac9b5877ddb710654c4032db2ddb0e07 |
| calendar_weekly | cad83b0d2d3ca53937c96c2e249a9a2463e9414286cde5a91cd1368574e7c5d1 |
| availability_runs | 59778e109217b87dd00643cd9eddb2a4c097d04d0235157224c6002ac3f38d59 |
| availability_run_weeks | d04675b9259319d328e8d2876cecfe187229f1d17c202852a887f9dd38313a0e |
| price_episodes | 53e78359c2ae7ca890c89fa54bf762a1afac102c435d16232f61619fe498c488 |
| dev_window_meta | 95dd8a6131a6bfd6a78b03900c72cc47110233f823f46391811ccf18f244460f |
| promo_events | f881f04cc84084b054d7912824df90618a15942cded3469a4b19ef8038e0b0ed |

| Model | Fits |
|---|---|
| lgbm | 18 |
| lgbm_est | 4 |
| lgbm_avail | 4 |
| lgbm_median | 4 |
| lgbm_promo_scenario | 6 |

| Counter | Value |
|---|---|
| ets_fallback_ma8_cells | 30,336 |
| croston_fallback_ma8_cells | 30,336 |
| tsb_fallback_ma8_cells | 30,336 |
| statsforecast_fitted_series | 4,757 |
| statsforecast_ineligible_series | 79 |
| npi_analogue_series_origins | 1,505 |
| npi_analogue_fallback_ma8 | 0 |
| npi_analogue_group_dept_id+state_id | 1,505 |
| npi_analogue_group_dept_id | 0 |
| npi_analogue_group_cat_id | 0 |
| npi_analogue_group_all | 0 |

| Model | Feature-schema sha256 |
|---|---|
| lgbm | b1eaaf295f60f3794505e168f2d3c637eacae285643d8870a6a449d00c52d7e3 |
| lgbm_est | b1eaaf295f60f3794505e168f2d3c637eacae285643d8870a6a449d00c52d7e3 |
| lgbm_avail | 8ca584a87158790c038011cff1bd6104135993f4e7c880196d044341a4c0b163 |
| lgbm_median | b1eaaf295f60f3794505e168f2d3c637eacae285643d8870a6a449d00c52d7e3 |
| lgbm_promo_scenario | 4ec45a0863187f7d15a9653f0a99c10ccd986d0cad46ebc0c2f8358b62e02ec9 |

| Step | Seconds (cumulative) |
|---|---|
| load_s | 2.8 |
| backtest_outcomes_s | 0.0 |
| backtest_segments_s | 2.1 |
| backtest_baselines_s | 58.5 |
| backtest_lgbm_s | 205.0 |
| backtest_lgbm_est_s | 247.9 |
| backtest_lgbm_avail_s | 292.8 |
| backtest_lgbm_median_s | 348.6 |
| backtest_track_b_s | 422.0 |
| backtest_total_s | 422.1 |
| champion_s | 426.1 |
| tables_s | 437.2 |
| bootstrap_s | 438.1 |
| e12_mr21_s | 93.6 |
| e12_mr28_s | 1.1 |
| e12_mr42_s | 96.2 |
| e12_done_s | 630.0 |
| inventory_done_s | 633.0 |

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

1. **The champion does not beat plain LightGBM** (-0.32 WAPE points). The cause shows in the
   section I table:
   - at boundaries 231-247, forward selection picked ETS for the smooth segment and the portfolio, because ETS led on
     the matured cells at those boundaries;
   - it switched to LightGBM later.
   The registered rules were followed. Whether to simplify the champion is a reviewer decision.
2. **The most accurate model is not eligible.** `lgbm_median` has the lowest pooled WAPE and its gain over the champion
   is robust in the bootstrap family (section K). It fails two registered conditions:
   - absolute bias (criterion 2);
   - the segment condition, decided by the small `inactive_52w` segment, which meets the registered applicability floor.
3. **The gain over ETS is small** (0.30 points). ETS is not in the registered bootstrap family,
   so this gain has no registered interval.
4. **Intervals.** Coverage is on target, but the champion's width shape comes from LightGBM quantiles (P2-24).
5. **Few time blocks.** 32 origins limit the time-block bootstrap; some comparisons are not robust.
6. **NPI evidence too small.** NPI: EXPLORATORY: sample below 30 series or 1,000 cells.
7. **Inventory is SIMULATED** on retailer POS with assumed lead time, review period, cost and opening stock (A40-A42).
8. **Track B rests on SYNTHETIC records** generated from realized prices; it is scenario analysis only.
9. **The frozen test is spent.** No v2 result on it may be called unseen. No v2.4 result was measured on it.

---

## S. Registered PASS/FAIL criteria with observed values

Forecasting pass criteria (v2.4 14.6, unchanged from v1/v2.3):

| # | Criterion (registered, unchanged) | Observed | Result |
|---|---|---|---|
| 1 | Champion pooled dev WAPE < seasonal naive (POS) | 28.36% vs 47.46% | PASS |
| 2 | Champion pooled dev WAPE < planner proxy I0 | 28.36% vs 47.73% | PASS |
| 3 | Beats seasonal naive in >= 3 of 4 dev blocks | 4 of 4 | PASS |
| 4 | Interval coverage 80% +/- 5 (reported target, not a pass condition) | 79.7% | IN BAND |
| 5 | abs(bias) within target (reported target, not a pass condition) | -0.07% | WITHIN |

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
