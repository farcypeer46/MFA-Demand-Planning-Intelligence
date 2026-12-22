# Phase 2 remediation: progress log (resumable)

Instruction: Gate 3 FIX, independent reviewer, 2026-12-21. Methodology: eval plan v2.4 section 14, ADR-020..027.
Start revision: bff3e9f (branch phase0-remediation). Never push. Stage explicit paths only.

## Checkpoint status
| Checkpoint | Status | Commit |
|---|---|---|
| A. Register methodology (v2.4, ADR-020..027, A39-A46, reviewer decisions, audit evidence) | DONE | see git log |
| B. Temporal leakage (P2-01, P2-03, P2-06, P2-17, P2-13) | DONE (code + tests); engine parts of C-F and H landed in the same commit because they share the rewritten backtest | see git log |
| C. Targets and information sets (P2-02, P2-04, P2-23) | DONE (code + tests; runs in K) | pending commit |
| D. Baselines and segmentation (P2-15, P2-16, P2-25, P2-19, P2-20) | DONE (code + tests; NPI analogue added) | pending commit |
| E. Forward selection and objective (P2-08, P2-18) | DONE (code + tests; challenger rule in phase2_eval) | pending commit |
| F. Intervals (P2-10, P2-24) | DONE (code + tests; interval metric set) | pending commit |
| G. Metrics and uncertainty (P2-07, P2-09) | DONE (code + tests; views, reconciliation, bootstraps) | pending commit |
| H. Inventory (P2-05, P2-06, P2-26) | DONE (code + tests; sensitivities wired in the runner) | pending commit |
| I. Reliability and governance (P2-14, P2-22) | DONE (code + tests; cycle not run) | pending commit |
| J. Pre-experiment validation | DONE | 72665b7 + docs commit |
| K. Development experiments | DONE (release run phase2-dev-20261221T094157629101Z-91c571) | 1f995a1 |
| L. Independent numerical validation (P2-12) | DONE (11/11 PASS) | 1f995a1 |
| M. Documentation and claims (P2-10, P2-11) | DONE (README, handbook, CLAUDE.md, claims register) | final docs commit |
| Final evidence package | DONE (docs/MFA_Phase2_Remediation_Evidence_Package.md) | final docs commit |

## Decisions implemented
- v2.3 preserved: docs/evaluation_plan_history/v2.3_before_phase2_remediation_bff3e9f.md (sha256 8818185a6a6ff4a3...).
- Checkpoint B (code): `mfa/ingestion/dev_window.py` (truncated raw read: sales usecols to d_1848, prices filtered in the
  DuckDB CSV scan to wm_yr_wk <= 11603, full calendar; Layer 1 rebuilt; `data/processed/mfa_dev.duckdb`; padding to 277;
  `assert_dev_only` guard; `arr.at(T)` refuses T > 263). `make dev-data`. Dev DB equals the production DB on weeks <= 264
  (1,276,704 rows, 0 mismatches; 150,072 closed stockout runs, 0 mismatches; SQL-filtered comparison, no frozen week read).
- Shared maturity rule `conformal.matured` (T + h <= c): block calibration, final offsets (c = 263, P2-01), forward
  selection, inventory sigma (P2-06), Track B lift history.
- Scoring vintage (P2-03): `actual` = observed POS; `actual_est` = estimate as of the dev end (`arr.at(263)`).
- Feature vintage (P2-17): `FeatureCache` rows per origin from the snapshot at that origin.
- Engine parts also implemented (to be completed and tested at their checkpoints): POS history (A46), FEATURES_A /
  FEATURES_C / SCENARIO_FEATURES, LgbmSpec for approaches A/B/C and L1, isolated Track B scenario model
  (`lgbm_signal`, `lgbm_promo_baseline`), explicit segment codes, post-launch segmentation, observed-revenue ABC,
  high-revenue slice, `snaive_fiscal` / `snaive_event`, forward champion module (`champion.py`), CQR without point
  forcing with sparse pooling, inventory rewrite (cohort, opening state, validation, matched achieved fill rate).
- statsforecast fit frame now ends at the last origin (zero padding after); fits never see a later week.
- `make backtest` (dev) reads the isolated dev DB; the SYNTHETIC demo passes `dev_input="synthetic_full"` explicitly.

## Tests executed
- Baseline before changes: 292 passed, coverage 90%.
- After Checkpoint B code: full suite 314 passed (305 + 9 rerun after fixes), 0 failed; coverage 86% (to be investigated
  at Checkpoint J). New: tests/unit/test_phase2_leakage.py (16 tests: acceptance tests 1, 2, 4, 5, 6, 9, 10, 11; calibration
  mutation; P2-01 and P2-03 regressions), 5 new inventory tests (acceptance test 3, P2-26 validation, hand ledger, matching).
- ruff check, ruff format, mypy: clean.

## Run IDs
- dev-data build: development run on a dirty tree (manifest under runs/; not evidence). Rebuilt from the clean revision
  at Checkpoint J/K.
- Smoke backtest on dev data (dirty tree, NOT evidence): 1,238,016 potential cells - 135,408 with a target after the
  cutoff = 1,102,608; minus 100 ineligible (not on sale or before launch) = 1,102,508 scored cells (corrected 2026-12-21:
  an earlier line here equated 1,102,508 with the subtraction). Runtime 4 min, peak 2.2 GB.

## Checkpoints C-I (after B), implemented 2026-12-21
- C/D: `mfa/demand_forecasting/npi.py` (NPI analogue benchmark, exploratory; group levels dept+state, dept, cat, all;
  analogues observed through the needed age; shrinkage k/(k+4); MA8 fallback counted). Wired into the backtest as
  `npi_analogue` (NPI cells only, never a candidate). tests/unit/test_phase2_models.py (9 tests).
- E/F/G: `mfa/model_validation/phase2_eval.py`: metric rows (WAPE, accuracy, bias, MAE, RMSE, MAPE with exclusions,
  small-sample flag), every registered view, cohort reconciliation, RMSSE/MASE, registered pass criteria 1-3 (4, 5
  reported), challenger rule (5 conditions, series bootstrap), bootstrap family (series, time block L = 8, two-way;
  Bonferroni 99% for m = 5), interval table (raw and calibrated), NPI table, FVA, Track B table (labeled), weighting
  concentration, where-it-fails. metrics.py: mae, rmse, under_over, pinball_sum, winkler_sum, ratio, interval_summary.
  tests/unit/test_phase2_eval.py (12 tests, expected values computed independently), test_metrics.py additions.
- K runner: `mfa/model_validation/phase2_dev.py`, `make phase2-dev` (release mode). Track B records read with
  `WHERE dev_cutoff_ok` in SQL. Committed results are written only by release runs. Integration test
  tests/integration/test_phase2_dev.py: the runner end to end on two SYNTHETIC dev databases that differ only after the
  cutoff gives identical tables (the experiment path itself, not a scoring mask).
- I (P2-14): optional models isolated (statsforecast, challengers, Track B scenario): failure recorded in
  `model_failures`, logged, put in the manifest; registered runs then stop (IncompleteForecastError / runner check); the
  reference LightGBM is not isolated (the champion depends on it). Cycle degradation: a failed chosen model is replaced
  by seasonal naive with "needs planner review" recorded. Feature-schema hash per LightGBM model in results and
  manifests; last-block boosters saved to the run folder only. Atomic CSV writes with an interrupted-write test.
  tests/unit/test_phase2_reliability.py (5 tests).
- I (P2-22): cycle outputs labeled `CYCLE_FORECAST_BASIS` (Track B demo, SYNTHETIC advance information): cycle_forecast
  table column, IBP-style CSV column, Power BI forecast sheet column, Excel Forecast sheet note, console line, manifest.
  The cycle was not run.

## Checkpoint J (pre-experiment validation), 2026-12-21
- Full suite: 345 passed, 0 failed (4 min 10 s); coverage 91% overall (after B it was 86%: new Phase 2 modules had no
  tests; now phase2_eval 98%, npi 100%, phase2_dev 92%, backtest 96%, champion 99%, simulate 98%). Registered floors:
  governance_controls >= 90% (lowest quote_check 90%), metrics.py 96%. Lowest module: cli.py 58% (command wrappers).
- ruff check, ruff format, mypy (strict, 94 files): clean.
- The 9 diagnostics that failed in the audit, re-run on SYNTHETIC data (docs/phase2_remediation/diagnostics_rerun.py,
  code 72665b7): 8 PASS + 1 control PASS, D2 SUPERSEDED (Track A has no target-week price covariate, v2.4 14.4).
  The historical audit JSON is unchanged.
- Code commit for C-I: 72665b7.
- Development (dirty-tree) run of the runner on real dev data, NOT evidence: 11.5 min, peak 2.66 GB, every table
  written; independent validation script 11/11 against it (script check only; the evidence run follows in K).

## Checkpoints K-M, 2026-12-21
- K: `make dev-data` and `make phase2-dev` in release mode from clean revision 7d7bbc1.
  - dev-data run `dev-data-20261221T094130873824Z-575fa6`: raw dev content sha256 91399fbd..., unchanged from the first build.
  - phase2-dev run `phase2-dev-20261221T094157629101Z-91c571`: 634 s, peak 2.94 GB, no model failures, 2,047 Track B
    records read (dev_cutoff_ok). The manifest is copied to results/.
  - All 20 result CSVs are byte-identical to the earlier dirty development run on the first dev database
    (reproducibility check).
- L: `independent_validation.py` against the release run: 11/11 PASS.
- Real-data origin safety (P2-13), release mode, reports redirected to docs/phase2_remediation/origin_safety/ so the
  Phase 1 report in reports/ is not overwritten. Run `origin-safety-real-20261221T095326723227Z-25d010` (git 1f995a1,
  clean): origins 239/247/255/262, 0 unexpected differences; the future perturbations changed 115,352 / 76,798 /
  38,164 / 4,754 cells after each origin, so the test had something to detect. Manifest copied to that folder.
- M: README results replaced (current v2.4 development table, older runs labeled HISTORICAL; "today's process" wording
  removed; unmatched inventory comparisons labeled). Handbook: business rules, model card, Gate 3 re-review (proposed
  PASS, reviewer decides). CLAUDE.md: point forecast labeled as a mean. Claims register: package section Q.
- Final verification on commit a1ef50c (clean tree): 345 passed, 0 failed, 3 min 24 s; coverage 91% overall
  (governance_controls 90-100%, metrics.py 96%, phase2_eval 98%, phase2_dev 92%, npi 100%, backtest 96%, champion 99%);
  ruff, format and mypy strict clean. No frozen-test evaluation, no live AI calls, no push.

## Known failures
(none)

## Remaining by checkpoint (after B)
- C: tests for FEATURES_A content and scenario-model isolation; label-approach runs happen in K.
- D: NPI analogue benchmark (P2-20); segmentation label tests; aligned seasonal naive tests.
- E: challenger rule evaluation (eval module).
- F: interval metrics (coverage, under/over, width, relative width, pinball raw and scaled, Winkler, zero width).
- G: metric set (MAE, RMSE, RMSSE, MASE), all views, small-sample flags, count reconciliation table, bootstraps.
- H: sensitivity runs (L 1/4, warm-up 8, opening x0.5/x1.5) in the experiment runner.
- I: P2-14 reliability items; P2-22 Track B labels in the cycle outputs.
- J-M and the final package.

## Exact next step if interrupted
Phase 2 complete. Stop: Gate 3 decision belongs to the independent reviewer. Do not begin Phase 3.
