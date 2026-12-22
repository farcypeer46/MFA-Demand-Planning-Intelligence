# MFA Phase 2 Evidence Package (read-only audit for Gate 3)

| Item | Value |
|---|---|
| Scope | The Phase 2 code as it exists now: features, segmentation, baselines, LightGBM, intervals, backtest, champion selection, metrics, FVA, bootstrap, inventory simulation, error analysis |
| Type | READ-ONLY audit and evidence collection. No fixes were made, no models were retrained and no thresholds were changed. No revised results were produced |
| Gate decision | **None.** This package does not issue a Gate 3 PASS or FIX. The decision belongs to the independent reviewer |
| Git revision audited | HEAD `bff3e9f1ccdb37f05e07025892322434f7ced96d` on branch `phase0-remediation`. The code is unchanged since `23f1d4f` (ADR-019 / eval plan v2.3) |
| Date | 2026-12-21 |
| Supporting evidence | `docs/phase2_audit/` (scripts, outputs, test log; see section 20.5) |

**Evidence labels used throughout**

| Label | Meaning |
|---|---|
| VERIFIED | Confirmed in this audit by reading code and executing a check (synthetic diagnostic, read-only dev-window query or existing test) |
| DOCUMENTED | Stated in the eval plan, handbook or ADRs; the code agrees, but no separate execution was done here |
| ASSUMED | A modeling or business assumption that the data cannot confirm |
| MISSING | Required by eval plan v2.3, CLAUDE.md or the handbook, and absent from the code or reports |
| CONFLICTING | The code and a document (or two documents) disagree |
| STALE | Once true, but out of date after a later decision (ADR-019, v2.2, v2.3) |
| NOT TESTED | Plausible, but no test or diagnostic exercises it |
| HISTORICAL | A published result from an earlier run (v1 / pre-ADR-019). It is quoted and was not recomputed |

---

## Executive summary

**1. What Phase 2 does.**
- It turns cleaned weekly POS data (item x state x week, 4,836 series) into forecasts for 1 to 8 weeks ahead.
- It builds two sets of models:
  - Track A, no future promo knowledge: naive, seasonal naive, MA8, ETS, Croston, TSB, a planner proxy and one global LightGBM model.
  - Track B, synthetic advance information: signal-adjusted variants.
- It adds 80% intervals (P10/P90) by conformal calibration.
- It picks a champion per demand pattern.
- It scores everything in a rolling-origin backtest: 32 development origins in 4 blocks of 8, with retraining at each block.
- It reports WAPE, accuracy %, bias, MAPE, pinball loss, coverage and FVA.
- It runs a paired series bootstrap.
- It turns forecast errors into SIMULATED safety stock, fill rate and inventory $ using an (R,S) lost-sales simulation.

**2. What works (VERIFIED).**
- **Features are origin-safe.** Every history feature reads only weeks at or before the origin, and training labels are mature (T+h <= block start).
  - Evidence: 7 leakage tests, OS-1..OS-7, real-data OS-1 at 4 origins, and synthetic diagnostic D2.
- **Baselines match their definitions.**
  - Seasonal naive is target-relative (y[T+h-52]).
  - The I0 planner proxy matches the registered rule (max diff 4.4e-15).
  - ETS is genuinely fitted.
- **Metric formulas are correct**, including edge cases: zero denominators give n/a (NaN), missing values propagate, and the FVA sign is right.
- **Within the development window, calibration uses only realized targets.**
- **The inventory ledger balances in every period**, and receipt timing is right (D6, 8-period trace).
- **Statistical forecasts ignore synthetic promo records** (tests A-G).
- **Existing Phase 2 tests:** 77 passed.

**3. What is questionable.**
- **Track A train/serve mismatch.** LightGBM trains on realized target-week price and promo flags, but Track A forecasts are served with "no promo, regular price" (ratio 1, promo 0). The documents describe the serving rule differently: "last price carried forward" (D2).
- **Champion selection is in-sample.** It uses the same cells that are then reported.
- **The bootstrap resamples series only.** On a synthetic example with a common weekly shock, its interval was 58x narrower than a series+week bootstrap (ILLUSTRATIVE). The HISTORICAL champion-over-ETS gap is 1.0-1.5 WAPE points.
- **The inventory comparison is at nominal service levels.** It is not at matched achieved fill rate, so forecast bias confounds the inventory $ comparison.
- **Seasonal naive is weakened by calendar misalignment.** 6 of 14 event weeks in the dev scoring window do not line up with the same event 52 weeks earlier, so FVA versus seasonal naive is flattered.

**4. What is missing (MISSING versus eval plan v2.3).**
- **POS as the scored primary target.** All scoring, selection, calibration and simulation use estimated demand.
- **Metrics:** MAE, RMSSE/MASE, interval width and scaled pinball.
- **Report tables:** an every-horizon table, a price-cut slice, coverage by segment and horizon, a sensitivity analysis excluding stockout weeks, and small-sample flags.
- **Inventory:** the matched-achieved-fill-rate comparison (v2 section 7).
- **Phase 1 deferrals still open:**
  - an NPI launch curve (D13)
  - an event- or fiscal-aligned seasonal naive (D14)
  - a stockout run-length sensitivity (D17)
- **Real-data origin-safety tests** for statsforecast, LightGBM predictions, conformal offsets and outcomes.
- **Independent spot checks.**

**5. Historical claims that cannot be defended as stated** (section 18).
- "Frozen-test interval coverage 80.7%" as an out-of-sample result. The first test block's intervals were calibrated on frozen-test actuals (defect P2-01).
- "Beats today's process." The comparator was a planner proxy with SYNTHETIC promo records (I2), it is an ASSUMED stand-in for a planner, and the README presents it without a label.
- "Needs less inventory for the same fill rate." The fill rates were not matched (96.0% vs 93.0%, HISTORICAL).
- "P10/P50/P90." There is no P50 model: the point forecast is a Tweedie mean.
- Any v2 claim on the frozen test weeks as unseen.
- The dev-report figures, which are STALE: the cohort was 1,061,117 rows, against 1,102,508 eligible cells now.

**6. Top defects** (section 19).

| ID | Severity | One line |
|---|---|---|
| P2-01 | CRITICAL | The final conformal offsets are computed from actuals after the dev end (frozen-test weeks 265-271). They feed the frozen-test intervals (HISTORICAL) and the planning-cycle P10/P90 and $ exposure |
| P2-02 | CRITICAL | The primary target is CONFLICTING. v2.3 says POS units; the code scores, selects, calibrates and simulates on estimated demand |
| P2-03 | HIGH | Development scoring targets use the data-end estimate. Frozen-week POS can change dev actuals (D8, D9; upper bound 6,081 units, 0.19% of scored volume, plus 1,195 runs not yet flagged) |
| P2-04 | HIGH | Track A LightGBM is trained with realized promo and price but served with promo 0 and ratio 1. The documents describe a different serving rule |
| P2-05 | HIGH | The inventory comparison is not at matched achieved fill rate. Initial stock appears free and undocumented. Unit cost and series selection use ex-post information |
| P2-11 | HIGH | The README and handbook carry unlabeled or STALE historical claims (section 18) |

**7. Reviewer decisions needed** (section 20.2). The main ones:
- whether P2-01 invalidates the historical coverage claim
- whether to make POS the scored primary target now
- how to re-specify Track A training (P2-04)
- whether the matched-fill-rate comparison is required for Gate 3
- whether the bootstrap must resample weeks
- which deferred items (D13, D14, D17) are in Phase 2 scope

**8. Cost of correction (ESTIMATE, not measured).**
- **Code fixes:** most are small and local, from one line to tens of lines: P2-01, P2-06, P2-15, the labels, the documentation.
- **Larger work:** POS scoring with dev-end-vintage estimates (P2-02/03), the Track A training re-specification (P2-04), the matched-fill-rate inventory comparison (P2-05) and the missing metric tables (P2-07). These are each roughly half a day to two days of analyst work.
- **Reruns:** every methodological fix needs a dev backtest rerun (`make backtest`) and fresh dev reports. That runtime was not measured here.
- **The frozen test cannot be reused as unseen evidence.** Any v2 result on those weeks must be labeled as already seen.

---

## 1. Business requirements: what Phase 2 must deliver

| Requirement (source) | Phase 2 implementation | Status |
|---|---|---|
| Forecast item x state x week, h = 1-8, at lags 1/2/4 (CLAUDE.md 4 Layer 2; handbook 1.6; `config/context.yaml` horizon 8, report_lags [1,2,4]) | `backtest.py` H = 8, `eval_forecast.by_lag` lags [1,2,4] | VERIFIED for lags 1/2/4. Every-h table MISSING (v2.3 4.1 asks for h = 1..8) |
| Baselines naive, seasonal naive, MA8, ETS, Croston/TSB, planner proxy (CLAUDE.md 4; v1 3) | `baselines.py` | VERIFIED (section 7) |
| Main model: LightGBM global direct multi-horizon, Tweedie point, quantile P10/P90, CQR (CLAUDE.md 4; ADR-005) | `lgbm.py`, `conformal.py`, `backtest.py:261-324` | VERIFIED. The "P50" wording is CONFLICTING (section 9) |
| Selection per segment; fall back to seasonal naive unless better (CLAUDE.md 4) | `select_champion` `backtest.py:349-367` | VERIFIED. In-sample (P2-08) |
| Primary target = observed POS units; estimated demand secondary (v2.3 section 3) | Scoring uses `res.actual` = estimated demand (latest vintage) | CONFLICTING (P2-02) |
| Metrics WAPE, accuracy, MAPE (+ excluded count), bias, TS, pinball, coverage, FVA, PSI (CLAUDE.md 5) | `metrics.py` | VERIFIED |
| v2 metrics MAE, RMSSE/MASE, interval width, scaled pinball; n/a on zero denominators; identical cohorts (v2.3 4.1-4.2) | Only NaN handling and identical cohorts present | MISSING (P2-07) |
| Report by pattern, ABC-XYZ, NPI, category, state, promo weeks (CLAUDE.md 5) | `eval_forecast.by_slice` | VERIFIED. Promo weeks use the hindsight flag (labeled scoring-only). Price-cut slice MISSING |
| Champion must beat seasonal naive and planner proxy (I0 since ADR-019) at a majority of origins (CLAUDE.md 7; v2.3) | `pass_bars` `eval_forecast.py:211-249` | VERIFIED logic. Scored on estimated demand (P2-02) |
| Inventory translation: safety stock + (R,S) simulation, SIMULATED; matched-fill-rate comparison (CLAUDE.md 2b; v2.3 section 7) | `simulate.py`, `tradeoff_table` | Formula and simulation VERIFIED; matched comparison MISSING (P2-05) |
| Error analysis "where it fails", generated, not hand-picked (CLAUDE.md 7) | `eval_forecast.where_it_fails` | VERIFIED (generated). Depth limited (section 14) |
| Gate 3: 5 random outputs spot-checked against source (CLAUDE.md 0) | `run_all.spot_checks` `run_all.py:93-146` | Present, but not independent (P2-12) |
| Results reproducible from one command; manifests with hashes (CLAUDE.md 13) | `make backtest`, run manifests (Phase 1 fixed) | DOCUMENTED (Phase 1 closure). Not re-executed here (forbidden) |

**Business interpretation.** The Phase 2 skeleton covers what a planning leader expects: lagged accuracy, FVA against naive and planner-style baselines, segment views and an inventory translation. The gaps are about **which target is scored**, **how clean the out-of-sample evidence is**, and **whether the inventory comparison is fair**. They are not about whether the engine exists.

---

## 2. Architecture

### 2.1 Data flow (VERIFIED by reading code)

```
DuckDB (mfa.duckdb, Phase 1 tables)
  └─ pipeline.load_arrays ─► build_arrays()            mfa/feature_engineering/arrays.py:128-230
        latest arrays  = weekly_asof(W-1)              (actuals, listed, promo_target, price_target)
        arr.at(T)      = snapshot as of origin T       arrays.py:78-125 (features, training, segments, baselines)
  └─ run_backtest(window = dev | test | cycle)         mfa/demand_forecasting/backtest.py:178-346
        make_windows ─► origins, blocks                backtest.py:49-63
        segments as of each origin                     backtest.py:232-240  (segment.py)
        simple baselines, planner proxies              backtest.py:252-258  (baselines.py)
        statsforecast ETS/Croston/TSB                  baselines.py:101-198
        LightGBM per block: training_matrix ─► train   backtest.py:148-175, 261-290 (lgbm.py)
        CQR per block from previous block              backtest.py:293-324  (conformal.py)
        Track B: add_signal_variant, calibrated_lift   backtest.py (Track B, SYNTHETIC ADVANCE INFORMATION)
  └─ select_champion / assemble_champion               backtest.py:349-449
  └─ eval_forecast (tables, pass bars, FVA)            mfa/model_validation/eval_forecast.py
  └─ eval_robustness (POS view, bootstrap)             mfa/model_validation/eval_robustness.py
  └─ simulate / tradeoff_table (SIMULATED)             mfa/inventory_simulation/simulate.py
  └─ pipeline._step_backtest writes reports/runs       mfa/pipeline.py:232-346
  └─ planning cycle (make cycle)                       mfa/planning_outputs/cycle.py:80-145
```

### 2.2 Two evaluation tracks (ADR-019, eval plan v2.3 section 13)

| Track | Information set | Models | Used for |
|---|---|---|---|
| A (I0) | History at the origin only. No future promo knowledge | naive, snaive, ma8, ets, croston, tsb, planner_proxy_i0, lgbm, champion | Headline FVA, pass bars, champion selection |
| B (I1/I2) | SYNTHETIC calendar or email records as advance information | planner_proxy (I2), lgbm_signal, champion_calendar, champion_signal, champion_signal_ml | Labeled scenarios only |

- VERIFIED: tests A-G (`test_evaluation_tracks.py`) assert that Track A forecasts do not change when synthetic records change.
- DOCUMENTED and labeled: the **planning cycle publishes a Track B forecast** (`champion_signal`, `cycle.py:80-145`). The exceptions, drift and pace tracker all use it. This fits a demo of the planned workflow. But the cycle's numbers then rest on SYNTHETIC advance information, and that must stay labeled (P2-22, LOW).

### 2.3 Architecture observations

| Observation | Evidence | Status |
|---|---|---|
| Deterministic orchestration; no agent decides flow | `pipeline.py`, `cycle.py` | VERIFIED |
| Single global LightGBM (3 boosters per block x 6 blocks incl. warm-up) | `backtest.py:261-290` | VERIFIED |
| Models are not persisted; each run retrains | no model save in `pipeline.py` / `lgbm.py` | VERIFIED (P2-14) |
| The test window inherits `dev.final_offsets` | `pipeline.py:259-261` | VERIFIED (P2-01) |
| The cycle inherits `dev.final_offsets` | `cycle.py` `run_backtest(..., "cycle", initial_offsets=dev.final_offsets, cycle_origin=T)` | VERIFIED (P2-01) |
| `load_arrays` reads full tables (`SELECT *`), so arrays always contain frozen weeks; origin safety relies on masking in code | `pipeline.py` load_arrays; `arrays.py:101-125` | VERIFIED. Root of P2-01 and P2-03 |

---

## 3. Target and training population

### 3.1 What is scored

| Quantity | Definition in code | Evidence | Status |
|---|---|---|---|
| `res.actual` (scoring target) | Latest-vintage weekly estimated demand: POS + imputation as of the data end (`weekly_asof(W-1)`) | `arrays.py:128-230`; `backtest.py:211-225` | VERIFIED |
| POS units | `raw_units_table` in `eval_robustness.py` reports POS as a robustness view only | `eval_robustness.py` | VERIFIED. Secondary, not primary |
| Eval plan v2.3 section 3 | "Primary target = observed POS `units`; estimated demand reported separately; sensitivity excluding stockout weeks" | v2.3 plan | CONFLICTING with code (P2-02) |
| Handbook section 7 model card | Target = `unconstrained_units` | handbook | CONFLICTING with v2.3 (P2-11) |

### 3.2 Who is scored (VERIFIED, dev window, read-only query)

- **Scored cell:** `listed & in_window & inside` (`backtest.py:211-225`), where:
  - `listed` = on sale in the target week, based on the latest arrays;
  - `in_window` = target <= dev end (week_idx 264) and origin not in warm-up;
  - `inside` = target exists in the data.
- **Eligible scored cells now:** **1,102,508**. By h: 154,729 / 149,896 / 145,063 / 140,230 / 135,397 / 130,564 / 125,731 / 120,898.
- **The committed dev report (HISTORICAL)** scored 1,061,117 rows. That is the pre-v2.2 cohort, before the Phase 1 assortment change (on_sale +56,160), so it is STALE.
- **Horizons are ragged.** Origins scored per horizon: 32, 31, ..., 25. Origin 263 (week_idx) scores only h = 1. Cohorts are identical across models, because all models are scored on the same mask (VERIFIED).

### 3.3 Training population (VERIFIED)

`training_matrix` (`backtest.py:148-175`) builds the training set for each block:
- **Snapshot:** `a0 = arr.at(T0)`, taken at block start T0.
- **Training origins:** from max(66, T0-104) up to T0-1, in steps of 2.
- **Horizons:** only those with T+h <= T0, so every label is mature.
- **Labels:** `a0.y`, which is POS plus imputation, as known at T0.
- **Rows kept:** the series must be on sale at the target, with T - launch >= 8.

Measured on the last dev block (start week_idx 256, `dev_window_audit.json: training_matrix_last_block`):

| Measure | Value |
|---|---|
| Rows x features | 1,876,616 x 31 (233 MB float32) |
| Training origins | week_idx 152-254, step 2 |
| Label zero share | 9.37% |
| Label mean / p99 / max | 18.9 / 175 / 761 |
| Labels containing imputation | 12.0% of rows, 3.66% of label volume |
| Top 1% of rows' share of label volume | 12.3% |
| Build time | 1.0 s |

**Business interpretation.**
- The model learns "estimated demand", and 12% of its training labels contain some imputed units. If POS becomes the primary target (v2.3), training and scoring targets must be chosen together.
- HISTORICAL evidence suggests the choice matters. Against POS, the champion's bias was +2.0% (dev) and +3.6% (frozen). Against estimated demand it was -2.5% and -0.6%.

**Limitations.**
- No unweighted versus volume-weighted training comparison exists.
- High-volume rows dominate the Tweedie loss: the top 1% of rows carry 12.3% of label volume.
- NOT TESTED: whether this hurts the C items.

---

## 4. Windows and leakage

### 4.1 Window arithmetic (VERIFIED, `make_windows` `backtest.py:49-63`)

| Item | Value (position = week_idx - 1) |
|---|---|
| Complete weeks W | 277 |
| Warm-up origins | positions 215-230 (2 blocks) |
| Development origins | positions 231-262 = week_idx 232-263 (32 origins, 4 blocks of 8) |
| Block starts | positions 215, 223, 231, 239, 247, 255 |
| Dev end (last scoreable target) | position 263 = week_idx 264 (week starting 2016-02-13; last dev date 2016-02-19) |
| Test origins (frozen, spent) | positions 263-275 = week_idx 264-276; test blocks at positions 263, 271 |

### 4.2 Per-origin table: 32 development origins (VERIFIED; `docs/phase2_audit/dev_origin_table.csv`)

Column meanings:
- **visible:** the last sales week the features can see.
- **retrain:** the block start where the model was last trained.
- **last label:** the latest training-label week.
- **calib.:** the calibration block and its target cap.
- **targets:** the target weeks, T+1..T+8.
- **cells:** the eligible scored cells.
- **excl.:** the grid cells excluded because the target is after the dev end.

| # | Origin wk (start) | visible | retrain | last label | calib. block -> targets <= | targets | h scored | h excl. | cells | excl. |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 232 (2015-07-04) | 232 | 232 | 232 | 224 -> 232 | 233-240 | 1-8 | - | 38,666 | 0 |
| 2 | 233 (2015-07-11) | 233 | 232 | 232 | 224 -> 232 | 234-241 | 1-8 | - | 38,668 | 0 |
| 3 | 234 (2015-07-18) | 234 | 232 | 232 | 224 -> 232 | 235-242 | 1-8 | - | 38,671 | 0 |
| 4 | 235 (2015-07-25) | 235 | 232 | 232 | 224 -> 232 | 236-243 | 1-8 | - | 38,674 | 0 |
| 5 | 236 (2015-08-01) | 236 | 232 | 232 | 224 -> 232 | 237-244 | 1-8 | - | 38,677 | 0 |
| 6 | 237 (2015-08-08) | 237 | 232 | 232 | 224 -> 232 | 238-245 | 1-8 | - | 38,680 | 0 |
| 7 | 238 (2015-08-15) | 238 | 232 | 232 | 224 -> 232 | 239-246 | 1-8 | - | 38,683 | 0 |
| 8 | 239 (2015-08-22) | 239 | 232 | 232 | 224 -> 232 | 240-247 | 1-8 | - | 38,686 | 0 |
| 9 | 240 (2015-08-29) | 240 | 240 | 240 | 232 -> 240 | 241-248 | 1-8 | - | 38,687 | 0 |
| 10 | 241 (2015-09-05) | 241 | 240 | 240 | 232 -> 240 | 242-249 | 1-8 | - | 38,688 | 0 |
| 11 | 242 (2015-09-12) | 242 | 240 | 240 | 232 -> 240 | 243-250 | 1-8 | - | 38,688 | 0 |
| 12 | 243 (2015-09-19) | 243 | 240 | 240 | 232 -> 240 | 244-251 | 1-8 | - | 38,688 | 0 |
| 13 | 244 (2015-09-26) | 244 | 240 | 240 | 232 -> 240 | 245-252 | 1-8 | - | 38,688 | 0 |
| 14 | 245 (2015-10-03) | 245 | 240 | 240 | 232 -> 240 | 246-253 | 1-8 | - | 38,688 | 0 |
| 15 | 246 (2015-10-10) | 246 | 240 | 240 | 232 -> 240 | 247-254 | 1-8 | - | 38,688 | 0 |
| 16 | 247 (2015-10-17) | 247 | 240 | 240 | 232 -> 240 | 248-255 | 1-8 | - | 38,688 | 0 |
| 17 | 248 (2015-10-24) | 248 | 248 | 248 | 240 -> 248 | 249-256 | 1-8 | - | 38,688 | 0 |
| 18 | 249 (2015-10-31) | 249 | 248 | 248 | 240 -> 248 | 250-257 | 1-8 | - | 38,688 | 0 |
| 19 | 250 (2015-11-07) | 250 | 248 | 248 | 240 -> 248 | 251-258 | 1-8 | - | 38,688 | 0 |
| 20 | 251 (2015-11-14) | 251 | 248 | 248 | 240 -> 248 | 252-259 | 1-8 | - | 38,688 | 0 |
| 21 | 252 (2015-11-21) | 252 | 248 | 248 | 240 -> 248 | 253-260 | 1-8 | - | 38,688 | 0 |
| 22 | 253 (2015-11-28) | 253 | 248 | 248 | 240 -> 248 | 254-261 | 1-8 | - | 38,688 | 0 |
| 23 | 254 (2015-12-05) | 254 | 248 | 248 | 240 -> 248 | 255-262 | 1-8 | - | 38,688 | 0 |
| 24 | 255 (2015-12-12) | 255 | 248 | 248 | 240 -> 248 | 256-263 | 1-8 | - | 38,688 | 0 |
| 25 | 256 (2015-12-19) | 256 | 256 | 256 | 248 -> 256 | 257-264 | 1-8 | - | 38,688 | 0 |
| 26 | 257 (2015-12-26) | 257 | 256 | 256 | 248 -> 256 | 258-265 | 1-7 | 8 | 33,852 | 4,836 |
| 27 | 258 (2016-01-02) | 258 | 256 | 256 | 248 -> 256 | 259-266 | 1-6 | 7-8 | 29,016 | 9,672 |
| 28 | 259 (2016-01-09) | 259 | 256 | 256 | 248 -> 256 | 260-267 | 1-5 | 6-8 | 24,180 | 14,508 |
| 29 | 260 (2016-01-16) | 260 | 256 | 256 | 248 -> 256 | 261-268 | 1-4 | 5-8 | 19,344 | 19,344 |
| 30 | 261 (2016-01-23) | 261 | 256 | 256 | 248 -> 256 | 262-269 | 1-3 | 4-8 | 14,508 | 24,180 |
| 31 | 262 (2016-01-30) | 262 | 256 | 256 | 248 -> 256 | 263-270 | 1-2 | 3-8 | 9,672 | 29,016 |
| 32 | 263 (2016-02-06) | 263 | 256 | 256 | 248 -> 256 | 264-271 | 1 | 2-8 | 4,836 | 33,852 |
| | **Total** | | | | | | | | **1,102,508** | **135,408** |

Reading the table:
- No origin sees a sales week after itself.
- No model trains on a label after its block start.
- Within the dev window, calibration uses only targets at or before the current block start.
- **The leak sits outside this table.** After the last dev block, `final_offsets` is computed from the last block's rows **with no target cap** (`backtest.py:318`). It therefore uses the 28 of 64 (origin, h) pairs whose targets fall in week_idx 265-271, which are the frozen-test weeks. By h this is 0, 1, 2, ..., 7 pairs, up to 135,408 cells (`dev_window_audit.json: final_offsets_exposure`). That is defect P2-01.

### 4.3 Leakage checklist

| # | Leakage path | Code | Evidence | Status |
|---|---|---|---|---|
| L1 | History features read only weeks <= T | `build.py:96-166`; `arrays.py:101-125` snapshot masks weeks > T | D2 (lag0..3, m4..m52, sd13, ly_t, ly_win, growth all match hand values; max week read = T); OS-1..OS-7; real OS-1 0 differences at 4 origins | VERIFIED |
| L2 | Imputation used in features is as of T | `snapshot()` y = y_raw + imputed as of T | OS tests; `origin_safety_real.py` | VERIFIED |
| L3 | Training labels mature | `training_matrix` T+h <= T0 | `test_leakage.py`; table above ("last label" = block start) | VERIFIED |
| L4 | Segments as of the origin | `backtest.py:232-240` uses `arr.at(T)` | `test_origin_safety.py` | VERIFIED |
| L5 | Calendar and SNAP at the target week | `build.py` ev_*, snap_t, woy_t | public calendar known in advance | DOCUMENTED (ASSUMED that SNAP dates are known ahead, which is true for public schedules) |
| L6 | Future price at inference (Track A) | `statistical_known` ratio 1, promo 0 | D2 | VERIFIED origin-safe; CONFLICTING wording (P2-04) |
| L7 | Future price/promo in training | `realized_known` uses realized target price / reference and `a0.promo` (as of T0) | code | VERIFIED origin-safe for training (targets <= T0); creates train/serve mismatch (P2-04) |
| L8 | Synthetic records cannot reach Track A | tests A-G | `test_evaluation_tracks.py` | VERIFIED |
| L9 | Track B records usable only from `known_from` | `build_known` `backtest.py:118-145` | `test_signal_lift.py`, OS tests | VERIFIED |
| L10 | Statsforecast fitted on as-of history | `refit_asof_histories` `baselines.py:157-198` | code; D10 | VERIFIED by reading. NOT TESTED on real data (real OS-1 does not cover statsforecast) |
| L11 | Dev-block CQR uses only realized targets <= block start | `backtest.py:302` `(tgt <= b)` | table above | VERIFIED |
| L12 | **Final offsets** used by the test window and the cycle | `backtest.py:317-324`, no `tgt <= dev_end` | D9: final offsets changed from [2.20 .. 2.70] to [2.82 .. 71.96] when only post-dev-end actuals were perturbed; cycle P10/P90 changed by 100.7 | **VERIFIED LEAK (P2-01)** |
| L13 | **Scoring target vintage** | `res.actual` = estimate as of the data end | D8 ([14,14,14] -> [0,0,0]); D9 (24 scored dev actuals changed); real upper bound 6,081 units | **VERIFIED dependence (P2-03)** |
| L14 | Inventory sigma realized by T | `rolling_sigma` non-fallback branch | D7 o = 8 unchanged | VERIFIED |
| L15 | Inventory sigma fallback | `simulate.py:43-45` reads `res.actual[:, o-13:o+1, 0]`, which includes origin o's own T+1 target | D7 sigma 3.2787 -> 11.5542 | **VERIFIED LEAK (P2-06)**, active only when < 4 realized errors |
| L16 | Inventory unit cost | mean target-week price over the simulation period x (1 - 0.35) | code | Ex-post input (P2-05). Affects $ only, not fill rate |
| L17 | Inventory population | series listed for the whole simulation period (4,304 HISTORICAL) | code | Ex-post selection (P2-05) |
| L18 | Champion selection | lowest WAPE on the scored dev cells | `backtest.py:349-367` | In-sample (P2-08). Not leakage from the test |
| L19 | Feature vintage in training | training features at origin t come from the T0 snapshot, not a t snapshot | `training_matrix` | Train/serve vintage skew (P2-17, LOW). Not leakage into scoring |

**Business interpretation.**
- The point forecasts the backtest scores are clean. The leaks found sit in three places:
  1. the **interval calibration handed forward** (test window and planning cycle);
  2. **which version of "actual demand" is used as the answer key**;
  3. a **rarely used fallback** in the inventory simulation.
- None of these changes a forecast number. The first changes interval width and the $ exposure that is derived from it. The second changes the answer key slightly.

---

## 5. Feature dictionary (31 features, `build.py:19-51`, built in `origin_rows` `build.py:96-166`)

y = weekly estimated demand from the snapshot at the origin T; t = T + h; C = cumulative sums for windowed means.

| # | Feature | Formula / source | Time reference | Status |
|---|---|---|---|---|
| 1 | h | horizon 1-8 | - | VERIFIED |
| 2-5 | lag0..lag3 | y[T], y[T-1], y[T-2], y[T-3] (0 if before start) | <= T | VERIFIED (D2) |
| 6-10 | m4, m8, m13, m26, m52 | windowed mean of y ending at T (`_wmean`) | <= T | VERIFIED (D2) |
| 11 | sd13 | population std of y[T-12..T] | <= T | VERIFIED (D2) |
| 12 | zero13 | share of zero weeks in y[T-12..T] | <= T | VERIFIED |
| 13 | ly_t | y[t-52] | t-52 <= T-44 | VERIFIED (D2) |
| 14 | ly_win | mean of y over the 3 weeks around t-52 (`_wmean(C, t-51, 3)`) | <= T-43 | VERIFIED (D2) |
| 15 | growth | m13 / (13-week mean a year earlier); NaN if the earlier mean is 0 | <= T | VERIFIED (D2: 2.2381) |
| 16 | woy_t | week of year of the target (extrapolated past the data) | calendar | VERIFIED |
| 17-20 | ev_sporting, ev_cultural, ev_national, ev_religious | event-type flags in the target week | calendar | DOCUMENTED |
| 21 | snap_t | SNAP days in the target week for the state | public schedule | DOCUMENTED (ASSUMED known ahead) |
| 22 | log_ref_price | log of the 8-week reference price (max price over T-7..T, `ref_price` `build.py:87-93`) | <= T | VERIFIED |
| 23 | cur_ratio | price[T] / reference | <= T | VERIFIED (D2: 0.8) |
| 24 | known_ratio | target-week price / reference. Training: realized (`realized_known`); Track A inference: 1.0 (`statistical_known`); Track B: from records (`build_known`) | see P2-04 | VERIFIED; CONFLICTING wording |
| 25 | known_promo | target-week promo flag. Training: `a0.promo` (confirmed-historical promo, as of T0); Track A inference: 0; Track B: from records | see P2-04 | VERIFIED; train/serve mismatch |
| 26 | weeks_since_launch | clip(T - launch, -1, 260) | <= T | VERIFIED |
| 27 | stockout_last | stockout days in week T (as of T) | <= T | VERIFIED |
| 28-30 | cat, dept, state | integer codes (categorical) | static | VERIFIED |
| 31 | segment | demand-pattern code via `np.searchsorted(PATTERNS, seg)` (`build.py:124`) | as of T | VERIFIED; fragile (P2-15) |

- **Not a feature:** item_id. The model is global, with no item identity. This is DOCUMENTED (ADR-005); it limits item-specific seasonality.
- **HISTORICAL importance, top features** (dev report): m4, lag0, m8, m52, m26, m13, ly_win, lag1, known_ratio.
- **Limitation:** no price-elasticity feature beyond the ratios, and no hierarchy features (for example the state x dept mean).

---

## 6. Segmentation

| View | Code | Rule | Status |
|---|---|---|---|
| Demand pattern (Syntetos-Boylan) | `segment.py:13-35` `demand_pattern` | ADI = weeks / non-zero weeks; CV^2 of non-zero sizes (population std); cutoffs ADI 1.32, CV^2 0.49; fewer than 2 non-zero weeks -> lumpy | VERIFIED (D4: 7 hand series correct) |
| NPI override | `backtest.py:232-240` | < 26 weeks since launch -> `npi` (champion segment only); left-censored series are never NPI | VERIFIED |
| ABC | `segment.py:38-49` | trailing-52-week revenue; stable sort; class by cumulative share *before* the item (< 0.80 -> A, < 0.95 -> B, else C) | VERIFIED (D4). Ties broken by row order ([30, 30, 40] -> A, B, A) |
| XYZ | `segment.py:52-57` | CV of weekly demand on all weeks incl. zeros; X < 0.5, Y 0.5-1.0, Z > 1.0; zero mean -> Z | VERIFIED (D4) |

Portfolio at the first and last dev origins (VERIFIED, `dev_window_audit.json: segments`):

| Segment | Series @232 (% series / % 52-wk volume) | Series @263 (% series / % 52-wk volume) |
|---|---|---|
| smooth | 3,851 (79.6% / 91.3%) | 4,141 (85.6% / 95.2%) |
| intermittent | 697 | 464 |
| erratic | 174 | 153 |
| lumpy | 94 | 75 |
| npi | 20 (0.06% volume, all XYZ = Z) | 3 |

At week 232:
- ABC: A 1,893 series (72.1% of volume), B 1,458, C 1,485.
- XYZ: X 2,347, Y 1,989, Z 500.
- 2,080 series (43%) are left-censored, meaning they were already selling in week 1.
- 3 series with no sale yet are labeled npi; 16 series have zero revenue.

**Business interpretation.**
- The portfolio is overwhelmingly **smooth**: over 90% of the volume.
- Per-segment model choice therefore has little room to matter, and the headline WAPE is essentially the smooth segment's WAPE.
- The NPI segment is too small to support any claim. HISTORICAL dev: 1,944 scored rows.

**Limitations (LOW, P2-16).**
- ADI and XYZ count pre-launch zeros inside the 52-week window. D4 row 7 shows a smooth new item classed as intermittent.
- ABC ties depend on row order.
- Fewer than 2 non-zero weeks gives lumpy.
- Series with no sale yet are labeled npi.

---

## 7. Baselines

| Baseline | Code | Formula | Evidence | Status |
|---|---|---|---|---|
| naive | `baselines.py:26-43` | y[T] for every h | D3 flat | VERIFIED |
| seasonal naive | `baselines.py:26-43` | y[T+h-52] (target-relative); MA8 before launch + 52 | D3 all cells match | VERIFIED |
| ma8 | `baselines.py` `_ma` | mean y[T-7..T] | code | VERIFIED |
| ETS | `baselines.py:101-154` | statsforecast AutoETS(season_length=1, "ZNN") = simple exponential smoothing with automatic error type | D10: fitted, components ANNN, alpha 0.0001 on the test series | VERIFIED |
| Croston | same | CrostonOptimized (fitted) | D10 | VERIFIED |
| TSB | same | TSB alpha_d = 0.1, alpha_p = 0.1 (fixed) | D10 | VERIFIED; parameters ASSUMED |
| planner proxy I0 (Track A) | `baselines.py:79-98` | snaive x clip(sum y[T-12..T] / sum y[T-64..T-52], 0.5, 2.0); growth 1 if the last-year sum = 0 | D3 max diff 4.4e-15; worked example below | VERIFIED |
| planner proxy I2 (Track B) | `baselines.py:57-76` | I0 x (1 + 0.30) in weeks with a SYNTHETIC promo record | code | VERIFIED; Track B |

**Worked example (D3, synthetic):**
- current 13-week sum = 562; same 13 weeks last year = 633;
- growth = 562 / 633 = 0.8878 (inside the clip);
- h = 1: y[t-52] = 35, so 35 x 0.8878 = **31.07**.

**Observations.**
- **Eligibility.** Statsforecast models run only for series launched at least 16 weeks before the first origin. Others get the MA8 forecast.
- **Silent fallback.** Statsforecast NaN forecasts silently become MA8 (`baselines.py:151-153`), with no count of how often this happens (P2-14).
- **Clipping.** All baselines are clipped at >= 0.
- **Calendar alignment (D14, open; P2-19).** Seasonal naive uses exactly 52 weeks back. In the dev scoring window, 6 of 14 event target weeks do not line up with the same event a year earlier:
  - week 234 Eid al-Fitr
  - week 241 Labor Day
  - week 243 Eid al-Adha
  - week 249 Halloween
  - week 255 Chanukah End
  - week 263 Lent Start / Super Bowl
- **53-week year.** FY2013 has 53 weeks, and Dec 25 falls in weeks 48, 100, 152, 204 and 256. This weakens the seasonal naive and planner-proxy comparators, which flatters FVA against them.
- **Planner proxy is ASSUMED (A9).** It is a documented proxy, not an observed planner process. Calling it "today's process" (README lines 71, 93) overstates it (P2-11).
- **Business rules text is STALE.** It still lists the planner proxy as x1.30 without the Track A/B distinction (handbook section 6; P2-11).

---

## 8. LightGBM

### 8.1 Configuration (VERIFIED, `lgbm.py:29-63`, `config/settings.yaml`)

| Parameter | Point model | Quantile models |
|---|---|---|
| Objective | Tweedie, variance power 1.2 | quantile alpha 0.1 and 0.9 |
| Rounds | 400 | max(100, 400 // 2) = 200 |
| num_leaves / learning_rate / min_data_in_leaf | 63 / 0.05 / 100 | same |
| feature_fraction / bagging_fraction / bagging_freq | 0.8 / 0.8 / 1 | same |
| seed / deterministic / force_row_wise / num_threads | 42 / True / True / 0 | same |
| Early stopping / validation set / sample weights | none / none / none | none |
| Categorical features | cat, dept, state, segment | same |
| Library | lightgbm 4.7.0 (uv.lock) | |

- **Structure:** one global direct multi-horizon model per block, with h as a feature. There are 3 boosters per block (point, P10, P90) across 6 blocks, 2 of them warm-up.
- **Training data:** as in section 3.3.
- **Execution:** D9 trained the real `train()` on a 5-item synthetic panel. It ran deterministically and the dev forecasts reproduced exactly (VERIFIED). No real-data training was run (forbidden).

### 8.2 Observations

| Finding | Evidence | Status |
|---|---|---|
| Point forecast is a Tweedie **mean**; WAPE is minimized by the **median**. ADR-005 documents the choice | ADR-005; `lgbm.py` | DOCUMENTED (P2-18, LOW / OPPORTUNITY) |
| `predict()` docstring claims "P10 <= point <= P90 ordering", but `predict` only clips at 0; ordering is enforced later in `apply_offsets` | `lgbm.py:22-26`; `conformal.py:26-33` | CONFLICTING docstring (P2-10) |
| Hyperparameters are fixed (no search); not tuned on the test set | config | VERIFIED. Not tuned at all: ASSUMED adequate |
| Train/serve mismatch on known_ratio / known_promo for Track A | section 5 #24-25 | VERIFIED code; impact NOT TESTED (P2-04) |
| No sample weights; high-volume rows dominate the loss | section 3.3 | VERIFIED (P2-18) |
| Feature-schema version is not stored with forecasts | `pipeline.py` | VERIFIED (P2-14) |

**Business interpretation.**
- The configuration is conventional and maintainable.
- The material issue is P2-04, not the hyperparameters. Track A LightGBM learns how demand responds to a promotion, but it is always told "no promotion" when it forecasts. It therefore forecasts a no-promo baseline.
- That may be the right *statistical forecast* definition, which a planner then adjusts. But it is not the I0 conditional-mean forecast the documents describe. Which of the two is intended is a reviewer decision.

---

## 9. Prediction intervals

### 9.1 Method (VERIFIED)

1. **Raw intervals.** Raw P10 and P90 come from the quantile boosters.
2. **Offsets (CQR).** For each horizon h, from the **previous** block's realized rows with target <= current block start (`backtest.py:302`):
   - q_h = the empirical quantile, at level ceil((n+1) x 0.8) / n, of max(lo - y, y - hi) (`conformal.py:8-23`; D5: [4.0, 0.0] as expected).
   - A horizon with no rows gets offset 0.
3. **Apply.** `apply_offsets` (`conformal.py:26-33`):
   - P10 = max(0, min(lo - q, point));
   - P90 = max(hi + q, point).
   - The point is forced inside the interval.
4. **First block.** The first scored block uses `initial_offsets`, if given, or zeros.
5. **Champion intervals.** The champion point plus or minus the LightGBM interval widths, recentered on the champion (`backtest.py:446-449`).
6. **Final offsets.** Computed from the last block's rows **with no target cap** (`backtest.py:317-324`). They are passed to the test window (`pipeline.py:259-261`) and the planning cycle (`cycle.py`). This is **P2-01**.

### 9.2 Findings

| Finding | Evidence | Status |
|---|---|---|
| CQR arithmetic correct | D5 | VERIFIED |
| A narrowing offset with the point outside the raw band collapses the interval to zero width ((7, 7) in D5); zero-width cells are not counted or reported | D5 | VERIFIED (P2-10) |
| Because the point is forced inside, [P10, P90] is not a pure quantile pair | D5 | VERIFIED (P2-10) |
| Coverage is reported overall and by lag; **interval width, coverage by segment / horizon / promo weeks are MISSING** | `eval_forecast.py` | MISSING (P2-07) |
| "P10/P50/P90" wording (CLAUDE.md lines 152, 379, 536; handbook lines 412, 1720) | no P50 model; point is a Tweedie mean | CONFLICTING (P2-10) |
| Final offsets leak post-dev-end actuals into test-window block 1 and the cycle | D9; section 4.3 L12 | **VERIFIED (P2-01)** |
| Historical code (`git show 8edb904`) has the same final-offsets mask and the same `init = dev.final_offsets` | git history | VERIFIED: the HISTORICAL frozen-test coverage (80.7%) was partly calibrated on frozen-test actuals (week_idx 265-271) |

**Business interpretation.**
- In development, the 80% interval is honestly calibrated, block by block.
- The interval handed to the planner in the cycle, and the frozen-test first block, were sized using weeks the planner could not have seen.
- Upward and downward exposure $ = (P90 - P10) x price inherits this. On D9's synthetic panel, the cycle P10/P90 moved by 100.7 units when only post-dev weeks were changed.
- On real data the size of the effect is NOT TESTED. Measuring it would need a retrain, which is forbidden in this audit.

---

## 10. Backtesting and champion selection

### 10.1 Design (VERIFIED)
- **Origins and blocks:** rolling origin, 32 dev origins, retraining every 8 origins (4 blocks), plus 2 warm-up blocks for calibration.
- **Horizons:** 1-8.
- **Scoring:** on identical cohorts across models (section 3.2).
- **Pass bars (`eval_forecast.py:211-249`):**
  - champion WAPE < seasonal naive WAPE;
  - champion WAPE < planner_proxy_i0 WAPE;
  - the champion wins at >= ceil(0.75 x 4) = 3 of 4 blocks.
  - Coverage and bias are reported but are not part of PASS.
  - Everything is computed against `res.actual` (estimated demand, P2-02).
- **MLflow:** best-effort logging.

### 10.2 Champion selection (`select_champion` `backtest.py:349-367`)
- For each segment (demand pattern or npi), the champion is the candidate with the lowest dev WAPE on the scored cells.
- If no candidate beats seasonal naive strictly, seasonal naive is chosen.
- **HISTORICAL choice:** lgbm for smooth, erratic, intermittent and lumpy; naive for npi.

| Finding | Status |
|---|---|
| Selection and reporting use the same cells, so the champion's reported dev WAPE is optimistically biased (winner's curse) | VERIFIED (P2-08). Likely small, because lgbm wins four of five segments; the npi choice (naive) rests on ~1,944 rows (HISTORICAL) |
| No nested or forward selection (choose on blocks 1..k, score on block k+1) | MISSING (P2-08) |
| Champion/challenger rule in CLAUDE.md 13 (WAPE **and** bias; no segment worse by > 2 points; majority of origins) is not encoded as a function | MISSING (P2-08) |
| Stability over origins: per-block WAPE table exists (`by_block`) | VERIFIED |

### 10.3 HISTORICAL headline results (quoted, not recomputed)

| Run | Champion WAPE (accuracy, bias) | snaive | planner proxy | ETS | Coverage | Blocks won |
|---|---|---|---|---|---|---|
| DEV `eval-20261220T100231Z` / `backtest-dev-20261221T002719Z` | 24.47% (75.5%, -2.5%) | 42.70% | 42.97% (I2, Track B) | 26.0% | 79.9% | 4/4 |
| FINAL `eval-final-20261220T070949Z` (v1, spent) | 23.9% (76.1%, -0.6%) | 38.6% | 42.2% (I2) | 24.9% | 80.7% (see P2-01) | 2/2 (descriptive) |

All are against estimated demand. HISTORICAL POS view:
- DEV: champion 27.2% / +2.0% bias; ETS 28.9% / +4.0%.
- FINAL: champion 26.5% / +3.6%; snaive 40.4%; planner proxy 44.7%.

Cautions:
- The DEV numbers predate ADR-019 and the v2.2 assortment cohort, so they are STALE.
- No current Track A run with planner_proxy_i0 as the comparator exists. Producing one was forbidden here.

**Business interpretation.**
- The strongest honest comparison is champion versus **ETS**. HISTORICAL WAPE was 24.5% vs 26.0% (dev) and 23.9% vs 24.9% (frozen).
- So the gain over a well-tuned simple statistical method is about 1-1.5 WAPE points. It is not the 15-18 points the seasonal-naive and planner-proxy comparisons suggest.
- A planning leader will ask this question first.

---

## 11. Metrics

### 11.1 Implementation (`mfa/demand_forecasting/metrics.py`; VERIFIED by D1 and 14 unit tests)

| Metric | Formula | Edge handling | Status |
|---|---|---|---|
| WAPE | sum\|A-F\| / sum\|A\| | sum A = 0 -> NaN | VERIFIED |
| Accuracy % | max(0, 1 - WAPE) | floors at 0 | VERIFIED |
| MAPE | mean(\|A-F\|/\|A\|) over A > 0, returns excluded count | | VERIFIED |
| Bias | sum(F-A) / sum(A) | positive = over-forecast | VERIFIED |
| Pinball | mean of q x max(A-F, 0) + (1-q) x max(F-A, 0) | | VERIFIED |
| Coverage | share of A in [P10, P90] | | VERIFIED |
| Tracking signal | sum(A-F) / MAD, trailing 13 weeks | | VERIFIED (unit tests) |
| FVA | WAPE(reference) - WAPE(candidate) | positive = value added | VERIFIED (D1: 0.05) |
| PSI | binned PSI, 13 vs 52 weeks | | VERIFIED (unit tests) |
| MAE, RMSE, sMAPE, MASE, RMSSE, interval width, interval (Winkler) score, scaled pinball | - | - | **MISSING** (P2-07) |

### 11.2 Common worked example (D1, synthetic, VERIFIED; `synthetic_diagnostics.py` `d1_metrics`)

Inputs: actuals A = [100, 200, 0, 50]; forecasts F = [90, 240, 10, 40]. For coverage, the interval is F - 15 to F + 15.

| Metric | Hand calculation | Code result |
|---|---|---|
| Absolute errors | \|A - F\| = 10, 40, 10, 10 -> sum 70; sum A = 350 | - |
| **WAPE** | 70 / 350 | **0.2** |
| **Accuracy %** | 1 - 0.2 | **0.8** |
| **Bias** | sum(F - A) = -10 + 40 + 10 - 10 = 30 -> 30 / 350 | **0.085714** (over-forecast) |
| **MAPE** | mean(10/100, 40/200, 10/50) over A > 0 = (0.1 + 0.2 + 0.2) / 3; the A = 0 row is excluded | **0.166667**, 1 row excluded |
| **Pinball, q = 0.9, on F** | A - F = 10, -40, -10, 10 -> 0.9 x 10, 0.1 x 40, 0.1 x 10, 0.9 x 10 = 9, 4, 1, 9 -> mean | **5.75** |
| **Coverage** | 100 in [75, 105] yes; 200 in [225, 255] no; 0 in [-5, 25] yes; 50 in [25, 55] yes | **0.75** |
| MAE | 70 / 4 = 17.5 | **not implemented** (MISSING) |
| RMSE | sqrt((100 + 1600 + 100 + 100) / 4) = 21.79 | **not implemented** (MISSING) |

The code results match the hand values to within 1e-12, all PASS.

### 11.3 Edge cases (D1, VERIFIED)

| Case | Result |
|---|---|
| All-zero actuals | WAPE and accuracy NaN (n/a, as v2 4.2 requires) |
| Perfect forecast | WAPE 0, bias 0, accuracy 1 |
| 10x over-forecast | WAPE 9, accuracy 0 (floor), bias +900% |
| Zero forecast | WAPE 1, bias -1 |
| One large SKU plus three small SKUs with 400% error | pooled WAPE 1.2%, mean of series WAPE 300%. Volume weighting hides small items by design |
| Pooled vs average of groups | 0.4545 vs 0.25. The project always pools |
| Intermittent series | WAPE 1.4667, MAPE 0.7667 with 3 rows excluded |
| Missing prediction | NaN propagates (no silent drop) |
| Infinite prediction | inf stays visible |
| Negative forecast | scored as given (models clip at 0 before scoring) |

**Business interpretation.**
- The core planner metrics are right.
- What is missing is the scale-free and interval-width set. That set lets a reviewer compare across segments of very different volume (RMSSE/MASE) and judge whether the 80% interval is usefully narrow (width), not just correctly wide (coverage).

---

## 12. FVA and bootstrap

### 12.1 FVA (VERIFIED)
- **Track A** (`fva_table`): FVA of each model versus seasonal naive, naive and planner_proxy_i0. The steps follow the CLAUDE.md order.
- **Track B** (`fva_table_track_b`): labeled SYNTHETIC ADVANCE INFORMATION.
- **The "+ approved agent adjustments" step** uses Track A champion by default (`eval_adjustments.py`).
- **Sign:** verified (D1).
- **Limitations:**
  - FVA versus seasonal naive is flattered by calendar misalignment (P2-19).
  - FVA is computed on estimated demand (P2-02).

### 12.2 Bootstrap (`eval_robustness.paired_bootstrap` `eval_robustness.py:49-76`)
- **Method:** paired; resamples whole series with replacement; 1,000 draws; 95% percentile CI.
- **Statistic:** WAPE(base) - WAPE(champion), in percentage points. Positive means the champion is better.
- **HISTORICAL results (champion vs ETS, 4,836 series):**
  - dev: gap 1.527 points (95% CI 1.376-1.675), 100% of draws favour the champion (`MFA_Model_Validation_Report_DEV.md:417`);
  - frozen test: gap 1.034 points (95% CI 0.814-1.245), 100% of draws favour the champion (`MFA_Model_Validation_Report_FINAL.md:351`).
- **Minor:** absolute errors are summed with `np.nansum`, so a NaN forecast would drop out of the bootstrap silently. Not observed; NOT TESTED.

| Finding | Evidence | Status |
|---|---|---|
| Resamples series only; all origins of a series stay together, but a common weekly shock across series is treated as independent information | code; D11 synthetic: series-only CI width 0.0037 vs series+week 0.2157 (58x) | VERIFIED method; magnitude ILLUSTRATIVE (P2-09) |
| 32 overlapping origins (h up to 8) create autocorrelated errors within a series; series resampling handles this, week resampling would need blocks | design | DOCUMENTED |
| No multiple-comparison adjustment (champion compared with ~9 baselines and several segments) | code | MISSING (P2-09) |
| v2 challenger rule "with bootstrap" not encoded | v2.3 4.2 | MISSING (P2-08/09) |

**Business interpretation.**
- A narrow interval reads as "the win is certain".
- If weeks are correlated across items, and holiday weeks are, the true uncertainty is wider.
- The HISTORICAL champion-over-ETS gap fell from 1.53 points (dev) to 1.03 points (frozen test). Both CIs exclude zero under series-only resampling. Whether they still would under a series x week resampling is NOT TESTED.

---

## 13. Inventory simulation (SIMULATED)

### 13.1 Method (VERIFIED, `simulate.py`)

| Element | Implementation | Status |
|---|---|---|
| Policy | periodic review (R, S), lost sales, single echelon; L = 2, R = 1 (`context.yaml`) | VERIFIED |
| Order-up-to S | forecast over T+1..T+L+R + SS | VERIFIED |
| Safety stock | z(service) x sigma x sqrt(L + R) | VERIFIED (unit test: z 1.645, sigma 5, L+R 9 -> 24.7) |
| sigma | std of lag-2 errors realized by T, last 26 errors (`rolling_sigma` `simulate.py:30-46`) | VERIFIED (D7 o = 8) |
| sigma fallback (< 4 errors) | sqrt(mean of res.actual[:, o-13:o+1, 0]), which includes origin o's T+1 target | **LEAK (P2-06)**, D7 3.2787 -> 11.5542 |
| Initial on-hand | S at step 0, with no order and no cost; not in the docstring | VERIFIED, undocumented (P2-05) |
| Receipt timing | order at the end of week T arrives at the end of T+L | VERIFIED (D6) |
| Demand | `res.actual` (latest estimated demand) | VERIFIED (P2-02, P2-05) |
| Warm-up | first 4 steps excluded from metrics | VERIFIED |
| Unit cost | mean target-week price over the simulation period x (1 - 0.35 margin) | ex-post input (P2-05); margin ASSUMED |
| Population | series listed for the whole period (4,304, HISTORICAL) | ex-post selection (P2-05) |
| Comparison | at nominal service levels 0.90 / 0.95 / 0.98 | **matched achieved fill rate MISSING** (P2-05; v2.3 section 7) |
| Carrying cost | `annual_carrying_rate` 0.25 validated in config but never used; A11 says it "scales holding cost" | CONFLICTING / unused (P2-05) |
| Excess | on-hand above 8 weeks of cover | VERIFIED |

### 13.2 Worked example: 8 periods (D6, synthetic, VERIFIED against `simulate()`)

- **Parameters:** L = 2, R = 1, z = 1, sigma = 2, forecast = 10 per week.
- **Safety stock:** SS = 1 x 2 x sqrt(3) = **3.464**.
- **Order-up-to level:** S = 3 x 10 + 3.464 = **33.464**.
- **Ordering rule:** inventory position = end on-hand + on order; order = S - position.

| Step | Begin | Receipt | Available | Demand | Served | Lost | End | Order | On order |
|---|---|---|---|---|---|---|---|---|---|
| 0 | 33.464 | 0 | 33.464 | 10 | 10 | 0 | 23.464 | 0 | 0 |
| 1 | 23.464 | 0 | 23.464 | 12 | 12 | 0 | 11.464 | 10 | 10 |
| 2 | 11.464 | 0 | 11.464 | 8 | 8 | 0 | 3.464 | 12 | 22 |
| 3 | 3.464 | 10 | 13.464 | 15 | 13.464 | 1.536 | 0 | 8 | 20 |
| 4 | 0 | 12 | 12 | 9 | 9 | 0 | 3 | 13.464 | 21.464 |
| 5 | 3 | 8 | 11 | 11 | 11 | 0 | 0 | 9 | 22.464 |
| 6 | 0 | 13.464 | 13.464 | 30 | 13.464 | 16.536 | 0 | 11 | 20 |
| 7 | 0 | 9 | 9 | 5 | 5 | 0 | 4 | 13.464 | 24.464 |

- **Balance:** begin + receipt - served - end = 0 in every period.
- **Fill rate (all 8 steps):** 81.928 / 100 = **0.819**.
- **Average on-hand:** **5.674**. An independent ledger matched `simulate()` exactly on both (D6).
- **Step 0:** order 0, because inventory starts at S without being ordered or paid for. That is the undocumented initial-stock assumption.
- **Step 6:** a demand spike of 30 against a forecast of 10 loses 16.5 units. This is the lost-sales mechanism working.

### 13.3 HISTORICAL inventory results at 95% nominal service (SIMULATED, quoted)

| Run | Champion fill / inventory $ | Planner proxy fill / $ | Seasonal naive fill / $ |
|---|---|---|---|
| DEV | 97.1% / $197,893 | 93.2% / $338,160 | 89.1% / $239,279 |
| FINAL | 96.0% / $197,973 | 93.0% / $329,099 | 89.8% / $216,513 |

**Business interpretation.**
- At the same *nominal* 95% target, the champion reached a *higher* fill rate with *less* simulated inventory. That points in the right direction.
- But the models did not reach the same fill rate, so "same service, less inventory" is not what was measured.
- The seasonal naive under-fills (about 89-90%) because its bias is -14.9% (HISTORICAL). That is partly a bias effect, not a pure accuracy effect.
- v2.3 section 7 requires the comparison at matched achieved fill rates of 92, 95 and 98%, over a service-level grid. It is MISSING.
- All dollars are SIMULATED, relative and margin-ASSUMED.
- Modeling POS as replenishment demand is an ASSUMED limitation: M5 has no orders or shipments.

---

## 14. Error analysis

| Item | Code / evidence | Status |
|---|---|---|
| "Where it fails" is generated from results (worst slices / series), not hand-picked | `eval_forecast.where_it_fails` | VERIFIED |
| Slices: segment, ABC, XYZ, category, state, promo week (hindsight `promo_target`, labeled scoring-only) | `by_slice` | VERIFIED |
| Lags 1 / 2 / 4 | `by_lag` | VERIFIED; every h MISSING |
| Per block | `by_block` | VERIFIED |
| Price-cut slice (`price_cut_observed`) | - | MISSING (P2-07) |
| Coverage / width by slice | - | MISSING (P2-07) |
| Sensitivity excluding stockout weeks (v2.3 section 3) | - | MISSING (P2-07) |
| Small-sample flags (for example NPI 1,944 rows) | - | MISSING (P2-07) |
| Event-week errors and calendar misalignment | `dev_window_audit.json: calendar_alignment` (6/14 misaligned) | VERIFIED exposure; error impact NOT TESTED |
| HISTORICAL lag profile (champion, frozen): lag 1 21.6%, lag 2 22.5%, lag 4 24.1% | eval report | HISTORICAL |
| HISTORICAL NPI slice: champion 41.4% on 1,944 rows | dev report | HISTORICAL; small sample |

**Business interpretation.** The error analysis answers "which segment is worst", but not three other questions:
1. Is the model worse in price-cut weeks? Those are the weeks where planners intervene.
2. Is the interval too wide or too narrow by segment?
3. How much of the error is the answer key (imputation) rather than the forecast?

---

## 15. Deferred and open items

| ID | Item | Evidence | Status | Business effect |
|---|---|---|---|---|
| D13 | NPI launch curve (category x state) | ADR-018, A36; NPI = 20 series at week 232, 3 at week 263, 0.06% volume; champion for npi = naive (HISTORICAL) | MISSING by decision (deferred) | Negligible volume in M5 dev; matters for a real seasonal launch calendar. OPPORTUNITY (P2-20) |
| D14 | 52-week misalignment; event-aligned or fiscal-week seasonal naive | Phase 1 prepared columns; 6/14 event target weeks misaligned; 53-week FY2013 | MISSING | Weakens seasonal naive and planner proxy comparators; flatters FVA (P2-19, MEDIUM) |
| D17 | Stockout imputation `max_run_days` sensitivity (28 days) | Phase 1 D17; D8 shows the day-28 cliff | MISSING | Answer key and training labels depend on an untested threshold (P2-21, MEDIUM) |
| - | Real-data origin-safety tests beyond OS-1 (statsforecast, LightGBM predictions, conformal, outcome side) | `origin_safety_real.py` covers snapshot, features, training, simple baselines at 4 origins | MISSING (P2-13) | These tests would have caught P2-01 and P2-03 |
| - | Availability-indicator challenger (stockout-aware model) | v2 plan | MISSING / NOT TESTED | Unknown |
| - | POS versus imputed-target comparison for the champion (side by side) | partial: POS robustness table | MISSING as a primary comparison (P2-02) | |
| - | Phase 2 entry figures on stockout detection (portfolio-weighted strict precision 58.4%, recall 34.0%, imputation WAPE 83.9%, bias -79.2%; coverage 40.2%) | `docs/MFA_Phase2_Entry_Check_Report.md` | DOCUMENTED (synthetic masking; does not establish real stockout accuracy) | Supports treating estimated demand as secondary (P2-02) |

---

## 16. Production reliability

| Area | Finding | Evidence | Status |
|---|---|---|---|
| Atomic writes | Forecast CSVs written with plain `to_csv` | `pipeline.py:313-314` | VERIFIED non-atomic (P2-14). JSON uses atomic `save_json` |
| Failure accounting | Statsforecast NaN -> MA8 silently, no count | `baselines.py:151-153` | VERIFIED (P2-14) |
| Failure isolation | An empty training matrix raises; no per-model isolation | `backtest.py` | VERIFIED by reading (P2-14). NOT TESTED |
| Model persistence | Boosters not saved; cycle and test retrain | `pipeline.py`, `lgbm.py` | VERIFIED (P2-14) |
| Feature schema version | Not stored with forecasts | `pipeline.py` | VERIFIED (P2-14) |
| MLflow | best-effort (errors swallowed) | `pipeline.py` | VERIFIED |
| Determinism | seed 42, deterministic True, force_row_wise | `lgbm.py`; D9 reproducible | VERIFIED (synthetic) |
| Memory / time | Last-block training matrix 1.88 M rows x 31 = 233 MB; audit script peak RSS ~2.1 GB, 5.9 s without training | `dev_window_audit.json` | VERIFIED (audit script only). Full backtest runtime not measured (forbidden) |
| Manifests | Phase 1 fixed hashes and environment versions | Phase 1 closure report | DOCUMENTED |

---

## 17. Tests and diagnostics

### 17.1 Existing tests executed (read-only, no restricted data, no full training)
- **Command:** pytest on `test_metrics`, `test_inventory`, `test_leakage`, `test_origin_safety`, `test_robustness`, `test_signal_lift`, `test_evaluation_tracks`, `test_budget_gap_origin_safety`.
- **Result:** **77 passed**, 1 pre-existing pandas FutureWarning (`test_origin_safety.py:223`), 63 s. Log: `docs/phase2_audit/existing_phase2_tests.txt`.

### 17.2 What the existing tests do and do not cover

| Area | Covered | Not covered |
|---|---|---|
| Metrics | formulas, hypothesis invariants | v2 metrics (absent) |
| Leakage / origin safety | features, labels, snapshots, segments, simple baselines (synthetic); OS-1 real at 4 origins | final offsets; scoring-target vintage; statsforecast and LightGBM on real data |
| Inventory | safety-stock hand case, z values | `simulate()`, `rolling_sigma`, initial stock, timing |
| Tracks | Track A immune to synthetic records | Track A train/serve covariate mismatch |
| Bootstrap | runs, pairing, seed | dependence structure |

Passing tests do not prove the method is correct. Every defect below P2-01 to P2-06 sits in an area the tests do not reach.

### 17.3 New audit diagnostics (this audit)

| Script | Data | Result |
|---|---|---|
| `docs/phase2_audit/synthetic_diagnostics.py` | synthetic only, temp directories; D9 trains unit-sized LightGBM on a 5-item synthetic panel | **59 PASS, 9 FAIL**; every FAIL is a finding (D1 missing metrics; D2 serving-rule conflict; D6 initial stock; D7 sigma fallback; D8 x 2 vintage; D9 x 3 final offsets / dev actuals / cycle intervals) |
| `docs/phase2_audit/dev_window_audit.py` | read-only DuckDB, sales rows with week_idx <= 264 only (calendar metadata for all weeks); no model fitted | window table, exposure counts, segments, training-matrix profile, calendar alignment |

---

## 18. Historical claims register

| # | Claim (where) | Source run | Status | Why |
|---|---|---|---|---|
| C1 | Champion WAPE 23.9%, accuracy 76.1%, bias -0.6% on the frozen test (README "headline") | FINAL (v1) | HISTORICAL; README label STALE | Valid as a v1 historical result against estimated demand. Not unseen for any v2 result. README does not label it v1/HISTORICAL |
| C2 | Interval coverage 80.7% on the frozen test | FINAL | **Indefensible as out-of-sample** | First test block calibrated with `dev.final_offsets`, which used frozen-test actuals week_idx 265-271 (P2-01, verified in historical commit 8edb904) |
| C3 | "Beats today's process" / planner proxy 42.2% (README lines 71, 93) | FINAL | **Indefensible as stated** | Comparator was the I2 proxy with SYNTHETIC promo records; the proxy is an ASSUMED stand-in (A9); since ADR-019 the comparator is `planner_proxy_i0` |
| C4 | Beats seasonal naive (38.6%) at all blocks | FINAL / DEV | HISTORICAL; valid but flattered | snaive weakened by calendar misalignment (P2-19) |
| C5 | Champion needs less inventory for the same fill rate | FINAL / DEV SIMULATED | **Not supported as stated** | Fill rates differ (96.0% vs 93.0% vs 89.8%); matched comparison MISSING (P2-05) |
| C6 | Bootstrap: champion beats ETS by 1.527 WAPE points (CI 1.376-1.675) dev; 1.034 (CI 0.814-1.245) frozen | DEV / FINAL | HISTORICAL; CI likely too narrow | Series-only resampling (P2-09) |
| C7 | Dev champion 24.47%, snaive 42.70%, planner proxy 42.97%; 1,061,117 scored rows | DEV | STALE | Pre-ADR-019 comparator; pre-v2.2 cohort (now 1,102,508 eligible cells) |
| C8 | "P10/P50/P90" forecasts (CLAUDE.md 152, 379, 536; handbook 412, 1720) | docs | CONFLICTING | No P50 model; point = Tweedie mean (P2-10) |
| C9 | Model card target = unconstrained units (handbook section 7) | docs | CONFLICTING with v2.3 POS primary (P2-02, P2-11) |
| C10 | Statistical forecast uses the last observed price carried forward (v1 plan, ADR-004, A6) | docs | CONFLICTING | Code uses the 8-week reference price (ratio 1); differs at 0.36% of on-sale origins (P2-04) |
| C11 | 5 random outputs spot-checked against source (Gate 3 historical review) | `run_all.spot_checks` | Weak | Re-derives actuals from the same pipeline imputation table; checks only the snaive value; prints champion_signal unverified (P2-12) |
| C12 | Business rule: planner proxy = x1.30 uplift; assortment gap = "not on sale" (handbook section 6) | docs | STALE | Track A/B split and Phase 1 assortment change (P2-11) |
| C13 | Lag accuracy: 21.6% / 22.5% / 24.1% (lag 1/2/4, frozen) | FINAL | HISTORICAL | Estimated-demand target |
| C14 | POS robustness: champion 26.5% (+3.6% bias) vs snaive 40.4%, planner proxy 44.7% | FINAL | HISTORICAL | Closest to the v2 primary target; worth surfacing, labeled |

---

## 19. Defect register

Severity scale: CRITICAL (invalidates a primary claim or leaks future data into a published number), HIGH (materially changes a headline or a required v2 deliverable), MEDIUM (weakens evidence or reliability), LOW (local, small), OPPORTUNITY (improvement, not a defect). One entry per root cause.

### P2-01 CRITICAL: Final conformal offsets use post-dev-end actuals
- **Evidence:** `backtest.py:317-324` `prev = (block_of == last_b) & realized` (no `tgt <= dev_end`); `realized = listed & inside` (295). Consumers: `pipeline.py:259-261` (test window block 1), `cycle.py` (planning cycle). D9: offsets [2.20 .. 2.70] -> [2.82 .. 71.96]; cycle P10/P90 moved 100.7. Real exposure: 28 of 64 pairs, target week_idx 265-271, up to 135,408 cells. Same code in historical commit 8edb904.
- **Root cause:** the dev-block calibration applies a target cap, but the hand-off calibration does not.
- **Affected calculations:** test-window block 1 P10/P90 and coverage; cycle P10/P90; upward and downward exposure $; Risk page; one-page summary.
- **Business impact:** the interval and $ exposure a planner sees depend on weeks that would not yet exist; the HISTORICAL frozen coverage (80.7%) is not out-of-sample.
- **Existing safeguards:** none (OS tests cover features and labels, not offsets).
- **Recommended correction:** add `& (tgt <= dev_end_position)[None]` to the final-offsets mask (equivalently, use the same cap rule as dev blocks), so only the h-specific rows realized by the dev end count.
- **Acceptance test:** perturb only post-dev-end actuals (D9) and assert final offsets and cycle P10/P90 are bit-identical; add to the origin-safety suite on real data.
- **Historical results affected:** yes (FINAL coverage, cycle exposure). **Changes methodology:** no (restores the documented rule). **Reviewer approval:** yes, for relabeling C2.

### P2-02 CRITICAL: Primary target CONFLICTING (POS in v2.3; estimated demand in code)
- **Evidence:** v2.3 section 3; `backtest.py:211-225` `actual` from latest estimated-demand arrays; used by `pass_bars`, `select_champion`, FVA, bootstrap, `by_*` tables, CQR, `simulate`. Training labels are estimated demand (12.0% of rows contain imputation, 3.66% of volume). HISTORICAL bias vs POS +2.0 to +3.6 points.
- **Root cause:** v2.3 re-defined the primary target after the code was written; the code was not updated.
- **Affected:** every headline metric, pass bar, champion choice, interval calibration, inventory simulation.
- **Business impact:** the headline is scored against an answer key that is partly model-made (imputation with portfolio-weighted imputation WAPE 83.9% in synthetic masking); a reviewer cannot tell forecast skill from imputation choices.
- **Safeguards:** POS robustness table (secondary).
- **Correction:** score, select and pass-bar on POS `units`; report estimated demand as a labeled secondary view (dev-end vintage, see P2-03); decide the training label explicitly (reviewer).
- **Acceptance test:** all Track A tables carry `target = pos_units`; a test asserts the scoring array equals raw POS on scored cells; estimated-demand tables are labeled.
- **Historical affected:** yes (all headline numbers would be restated; the frozen test cannot be re-scored as unseen). **Changes methodology:** yes (implements v2.3). **Reviewer approval:** yes.

### P2-03 HIGH: Development scoring targets use the data-end estimate (frozen weeks change dev actuals)
- **Evidence:** `arrays.py:128-230` latest arrays = `weekly_asof(W-1)`; `availability.py` uses the full run length up to the data end; day 28 -> 29 withdraws imputation for the whole run (A24). D8: [14,14,14] -> [0,0,0]; a not-yet-flagged run gained 6 units. D9: 24 scored dev actuals changed. Real upper bound: 3,206 runs touch week 264 (1,195 not yet flagged at the dev end); 6,081 imputed units in scored weeks from touching runs (about 0.19% of 3.13 M scored volume); 1,934 series-weeks.
- **Root cause:** the v2.2 rule "scoring uses estimates as of the data end" includes frozen weeks in "data end".
- **Affected:** dev actuals, selection, pass bars, calibration targets (estimated-demand view).
- **Business impact:** small in volume, but it means dev evidence is not fully separated from the frozen weeks.
- **Safeguards:** none.
- **Correction:** for dev, use estimates as of the dev end (`weekly_asof(dev_end)`); the POS primary target (P2-02) removes the issue for the headline.
- **Acceptance test:** D8/D9-style perturbation on frozen weeks leaves every dev scoring target unchanged.
- **Historical affected:** yes (dev numbers, slightly). **Changes methodology:** yes (amends a v2.2 rule). **Reviewer approval:** yes.

### P2-04 HIGH: Track A covariates: train/serve mismatch and conflicting documentation
- **Evidence:** training uses `realized_known` (`build.py:169-186`: realized target price / reference, `a0.promo`); Track A inference uses `statistical_known` (`build.py:189-191`: ratio 1, promo 0). Docs (v1 plan, ADR-004, A6) say "last observed price carried forward"; D2 shows ratio 1.0 vs 0.8; real difference at 552 of 154,726 on-sale origins (0.36%).
- **Root cause:** the statistical forecast was defined as "no promo knowledge" at inference, while training kept realized covariates.
- **Affected:** Track A LightGBM and the champion (headline).
- **Business impact:** the Track A model forecasts a no-promo, regular-price baseline, not the I0 expected value; promo weeks are under-forecast by design; the size is NOT TESTED (needs retraining).
- **Safeguards:** Track B adds promo knowledge from records (synthetic); tests A-G protect against synthetic leakage but not against this.
- **Correction (reviewer choice):** (a) train Track A with the same I0 covariates it is served with (ratio 1 / promo 0 or omit the columns), or (b) keep the design, rename the Track A forecast "statistical baseline (no promo)" and fix the docs.
- **Acceptance test:** for the chosen option, a test asserts training and serving covariate rules are identical for Track A; promo-week bias reported.
- **Historical affected:** yes if (a). **Changes methodology:** yes if (a). **Reviewer approval:** yes.

### P2-05 HIGH: Inventory comparison not at matched achieved fill rate; undocumented and ex-post simulation inputs
- **Evidence:** `tradeoff_table` compares at nominal 0.90/0.95/0.98; v2.3 section 7 requires matched achieved fill rates (92/95/98%) over a grid. D6: initial on-hand = S with no order or cost. `annual_carrying_rate` unused. Unit cost from the mean target-period price; population = series listed for the whole period; demand = estimated demand.
- **Root cause:** v1 design carried into v2 without the section 7 revision.
- **Affected:** all SIMULATED inventory $ and fill-rate claims (C5).
- **Business impact:** "less inventory for the same service" is not what was measured; bias confounds it.
- **Safeguards:** SIMULATED labels; relative-only reading.
- **Correction:** service-level grid per model, interpolate inventory $ at matched achieved fill rates; document or remove initial free stock (or extend warm-up and report it); use origin-time prices; include series listed at the start of the period; decide holding cost use.
- **Acceptance test:** each model's reported point sits within +/- 0.5 pp of the target fill rate; a hand ledger test for `simulate()` (D6) in the unit suite.
- **Historical affected:** yes (C5). **Changes methodology:** yes (implements v2.3 section 7). **Reviewer approval:** yes.

### P2-06 MEDIUM: rolling_sigma fallback reads origin o's own T+1 actual
- **Evidence:** `simulate.py:43-45` `res.actual[:, max(0, o-13):o+1, 0]` (lag-1 targets of origins up to and including o); D7 sigma 3.2787 -> 11.5542. Active only with < 4 realized lag-2 errors: not at dev origins after warm-up, active at the first test-window origins (HISTORICAL inventory).
- **Root cause:** off-by-one in the fallback window.
- **Affected:** safety stock in the first simulation steps of a window (within the 4-step warm-up in most cases).
- **Business impact:** small; conditional.
- **Safeguards:** warm-up 4 steps.
- **Correction:** use `o-13 : o` minus the unrealized target (only targets <= T).
- **Acceptance test:** D7 (sigma at o unchanged when the week T+1 actual changes).
- **Historical affected:** marginally (frozen inventory). **Methodology:** no. **Reviewer approval:** no.

### P2-07 HIGH: v2.3 metric and reporting set incomplete
- **Evidence:** `metrics.py` lacks MAE, RMSSE/MASE, interval width, scaled pinball (D1); `eval_forecast` has lags 1/2/4 only, no price-cut slice, no coverage/width by slice, no stockout-excluded sensitivity, no small-sample flags.
- **Root cause:** v2 additions specified after the code.
- **Affected:** reporting only.
- **Business impact:** reviewers cannot compare across volume tiers or judge interval usefulness; price-cut weeks (where planners intervene) are not reported.
- **Safeguards:** none.
- **Correction:** add the functions with hand-computed tests; add the tables.
- **Acceptance test:** unit tests on D1-style fixtures; table golden files.
- **Historical affected:** no (additive). **Methodology:** no (implements pre-registered v2). **Reviewer approval:** no.

### P2-08 MEDIUM: In-sample champion selection; challenger rule not encoded
- **Evidence:** `select_champion` picks on the same scored cells that are reported; npi choice on ~1,944 rows (HISTORICAL); CLAUDE.md 13 rule (WAPE and bias, no segment worse by > 2 points, majority of origins) not a function.
- **Root cause:** simplicity.
- **Affected:** champion WAPE (optimistic), segment choices.
- **Business impact:** likely small (lgbm wins four of five segments) but unmeasured.
- **Safeguards:** fallback to snaive; per-block table.
- **Correction:** forward selection (choose on earlier blocks, score on the next), or report selection-adjusted WAPE; encode the challenger rule.
- **Acceptance test:** reported champion WAPE comes only from cells not used for its selection.
- **Historical affected:** yes (slightly). **Methodology:** yes. **Reviewer approval:** yes.

### P2-09 MEDIUM: Bootstrap ignores cross-series weekly correlation and multiple comparisons
- **Evidence:** `eval_robustness.py:49-76`; D11 illustrative 58x width difference.
- **Root cause:** series-only resampling.
- **Affected:** C6 and any "significant" wording.
- **Business impact:** over-confident claims of superiority.
- **Safeguards:** none.
- **Correction:** two-way (series x origin-block) or block bootstrap; state the comparison family.
- **Acceptance test:** synthetic common-shock test (D11) widens the interval as expected.
- **Historical affected:** yes (C6 wording). **Methodology:** yes. **Reviewer approval:** yes.

### P2-10 MEDIUM: Interval labeling and degenerate intervals
- **Evidence:** "P50" in CLAUDE.md and handbook; Tweedie mean point; champion intervals recentered; zero-width intervals possible (D5); `lgbm.predict` docstring claims ordering it does not enforce.
- **Root cause:** documentation drift; point forced inside the band.
- **Affected:** labels, coverage interpretation, exposure $ (zero-width cells give $0).
- **Business impact:** a planner may read the point as a median; zero-width cells understate risk.
- **Safeguards:** coverage reported.
- **Correction:** rename to "point (mean), P10, P90"; count and report zero-width cells; fix the docstring.
- **Acceptance test:** grep check on docs; zero-width count in reports.
- **Historical affected:** labels only. **Methodology:** no. **Reviewer approval:** no.

### P2-11 HIGH: Stale or unlabeled claims in README and handbook
- **Evidence:** section 18 (C1, C3, C7, C9, C12); README lines 55-112.
- **Root cause:** documents not updated after ADR-019, v2.2 and v2.3.
- **Affected:** the write-up and demo (every number there must come from `reports/`).
- **Business impact:** integrity risk in front of reviewers.
- **Safeguards:** CLAUDE.md integrity rules.
- **Correction:** label HISTORICAL/v1; remove "today's process"; update model card target and business rules; regenerate dev reports after fixes.
- **Acceptance test:** claim-to-report check for every number in README and the write-up.
- **Historical affected:** labels only. **Methodology:** no. **Reviewer approval:** yes (wording of historical claims).

### P2-12 MEDIUM: Spot checks are not independent
- **Evidence:** `run_all.py:93-146` re-derives actuals from `availability_weekly_latest` (the same pipeline imputation), checks only the snaive value, prints champion_signal without verifying it.
- **Root cause:** convenience.
- **Affected:** Gate 3 requirement "5 random outputs spot-checked against source".
- **Correction:** recompute 5 random cells from raw daily M5 (POS units) and recompute the champion forecast inputs; compare with tolerances.
- **Acceptance test:** spot check reads raw tables only and covers the champion.
- **Historical affected:** no. **Methodology:** no. **Reviewer approval:** no.

### P2-13 MEDIUM: Real-data origin-safety coverage gaps
- **Evidence:** `origin_safety_real.py` covers snapshot, features, training, naive/snaive/ma8/planner proxy at origins 239, 247, 255, 262; not statsforecast, LightGBM predictions, conformal offsets or outcome-side vintages.
- **Root cause:** scope of the Phase 1 test.
- **Affected:** assurance (P2-01 and P2-03 were not caught).
- **Correction:** extend OS-1 to offsets and scoring targets (cheap: index-level perturbation, no full training needed for the target side).
- **Acceptance test:** the extended test fails on the current code and passes after P2-01/P2-03.
- **Historical affected:** no. **Methodology:** no. **Reviewer approval:** no.

### P2-14 MEDIUM: Reliability gaps
- **Evidence:** section 16 (non-atomic CSVs `pipeline.py:313-314`; silent NaN -> MA8 `baselines.py:151-153`; no failure isolation; no model persistence; no feature-schema version; MLflow best-effort).
- **Correction:** atomic writes; count and report fallbacks; per-model try/except with a "needs review" flag; save boosters and a feature-schema hash in the manifest.
- **Acceptance test:** kill-mid-write test; fallback count in reports; manifest contains schema hash.
- **Historical affected:** no. **Methodology:** no. **Reviewer approval:** no.

### P2-15 LOW: `np.searchsorted` on the unsorted PATTERNS array
- **Evidence:** `build.py:124`; D12 codes smooth 4, erratic 0, intermittent 2, lumpy 3, distinct only by accident.
- **Correction:** explicit mapping dict. **Acceptance:** unit test on codes. **Historical:** no. **Approval:** no.

### P2-16 LOW: Segmentation details
- **Evidence:** pre-launch zeros in ADI/XYZ (D4 row 7); ABC ties by row order; k < 2 -> lumpy; 3 never-sold series labeled npi.
- **Correction:** compute from launch; deterministic tie-break by item_id; document. **Historical:** marginal. **Approval:** no.

### P2-17 LOW: Train/serve feature-vintage skew
- **Evidence:** training features at origin t come from the T0 snapshot (imputation as known at T0), not as known at t.
- **Impact:** training features slightly "cleaner" than at inference; NOT TESTED.
- **Correction:** document, or build training features from per-origin snapshots (cost: compute). **Approval:** no.

### P2-18 LOW / OPPORTUNITY: Loss and weighting
- **Evidence:** Tweedie mean vs WAPE (median-optimal) (ADR-005); no weights; top 1% of rows = 12.3% of label volume.
- **Opportunity:** compare a median (L1 / quantile 0.5) point and volume-capped weights on dev. **Approval:** yes (methodology).

### P2-19 MEDIUM: Seasonal naive calendar misalignment (D14)
- **Evidence:** 6/14 event target weeks misaligned; 53-week FY2013.
- **Impact:** comparator weakened; FVA vs snaive and planner proxy flattered.
- **Correction:** event- or fiscal-aligned seasonal naive as an additional baseline (columns prepared in Phase 1). **Historical:** affects C4 framing. **Approval:** yes (adds a baseline).

### P2-20 OPPORTUNITY: NPI launch curve (D13)
- 0.06% of volume in dev; deferred by ADR-018. Matters for a real launch calendar. **Approval:** yes (scope).

### P2-21 MEDIUM: No stockout run-length sensitivity (D17)
- **Evidence:** the 28-day rule drives the answer key and 12% of training labels; D8 shows the cliff.
- **Correction:** report key metrics at 21 / 28 / 42 days on dev. **Approval:** yes (scope).

### P2-22 LOW: Planning cycle publishes a Track B forecast
- **Evidence:** `cycle.py:80-145` uses `champion_signal`.
- **Impact:** cycle numbers rest on SYNTHETIC advance information; acceptable for the demo if labeled.
- **Correction:** label in every cycle output, or offer a Track A cycle view. **Approval:** no (labeling) / yes (if switching).

---

## 20. Final deliverable

### 20.1 Top 10 risks

| # | Risk | Defect | Likelihood x impact |
|---|---|---|---|
| 1 | A reviewer finds that frozen-test coverage and cycle intervals used future actuals | P2-01 | High x high |
| 2 | The headline is challenged as "scored against your own imputation" | P2-02, P2-03 | High x high |
| 3 | "Beats today's process" is challenged: the proxy is assumed and used synthetic records | P2-11, C3 | High x high |
| 4 | Track A champion under-forecasts promo weeks by design | P2-04 | Medium x high |
| 5 | Inventory "same service, less stock" claim fails under a matched comparison | P2-05 | Medium x high |
| 6 | Gain over ETS (about 1-1.5 WAPE points, HISTORICAL) is within the true uncertainty | P2-09 | Medium x medium |
| 7 | Missing v2 metrics (MAE, RMSSE, width, price-cut slice) read as incomplete pre-registered work | P2-07 | High x medium |
| 8 | FVA vs seasonal naive flattered by calendar misalignment | P2-19 | Medium x medium |
| 9 | Spot checks shown as independent are not | P2-12 | Medium x medium |
| 10 | A run fails mid-write or silently falls back to MA8 during a demo | P2-14 | Low x medium |

### 20.2 Decision questions for the reviewer
1. **P2-01:** Do you accept that the HISTORICAL frozen-test coverage (80.7%) must be relabeled "first block calibrated with frozen-test actuals; not out-of-sample"? Approve the one-line fix to the final-offsets mask?
2. **P2-02:** Should POS units become the scored primary target (selection, pass bars, FVA, bootstrap, calibration, inventory demand) now, as v2.3 section 3 states? And what should the training label be: POS, or estimated demand as of T0?
3. **P2-03:** For the secondary estimated-demand view, approve "estimates as of the dev end" for dev scoring (amending the v2.2 section 11 wording)?
4. **P2-04:** Option (a), retrain Track A with the same covariates it is served with, or option (b), keep the design, rename it "statistical baseline (no promo)" and fix ADR-004/A6/v1 wording?
5. **P2-05:** Is the matched-achieved-fill-rate comparison (v2.3 section 7) required for Gate 3? Approve removing or documenting the free initial stock, using origin-time prices, and the population rule?
6. **P2-08 / P2-09:** Require forward (out-of-sample) champion selection and a two-way bootstrap before any "significantly better" wording?
7. **P2-19 / P2-21 / P2-20:** Which deferred items are in Phase 2 scope: aligned seasonal naive (D14), stockout run-length sensitivity (D17), NPI curve (D13)?
8. **P2-11:** Approve the relabeling of README and handbook claims listed in section 18?

### 20.3 Remediation sequence (proposed; nothing started)

| Step | Work | Depends on | Rerun needed |
|---|---|---|---|
| 1 | Reviewer decisions 20.2 | - | - |
| 2 | Cheap code fixes with tests: P2-01 mask, P2-06 sigma window, P2-15 mapping, P2-10 docstring, P2-14 atomic writes and fallback counts | 1 | no |
| 3 | Extend real-data origin safety to offsets and scoring targets (P2-13); confirm it fails before step 2 and passes after | 2 | no |
| 4 | Target decisions: POS primary, dev-end vintage secondary (P2-02, P2-03); Track A covariates (P2-04) | 1 | yes |
| 5 | Add v2 metrics and tables (P2-07); forward selection and challenger rule (P2-08); two-way bootstrap (P2-09); aligned snaive (P2-19); D17 sensitivity (P2-21) | 4 | yes |
| 6 | Inventory matched-fill-rate comparison and input fixes (P2-05) | 4 | yes |
| 7 | One dev backtest run (`make backtest`) on a clean committed tree; regenerate dev reports | 2-6 | the run itself |
| 8 | Independent spot checks from raw M5 (P2-12) | 7 | no |
| 9 | Relabel README and handbook claims (P2-11); update model card | 7 | no |
| 10 | New Gate 3 review | 1-9 | - |

The frozen test must not be re-run as unseen. Any v2 view of those weeks must be labeled as already seen.

### 20.4 Git revision and working-tree status
- **Branch:** `phase0-remediation`.
- **HEAD:** `bff3e9f1ccdb37f05e07025892322434f7ced96d`.
- **Working tree:** `git status --short` before this package showed only `?? docs/phase2_audit/`. The only new paths are `docs/phase2_audit/` and `docs/MFA_Phase2_Evidence_Package.md`.
- **Nothing committed, staged or pushed.**

### 20.5 Evidence files created

| File | Content |
|---|---|
| `docs/MFA_Phase2_Evidence_Package.md` | this report |
| `docs/phase2_audit/dev_window_audit.py` | read-only dev-window audit script (sales rows with week_idx <= 264 only; no model fitted) |
| `docs/phase2_audit/dev_window_audit.json` | its output (windows, exposure, segments, training matrix, calendar) |
| `docs/phase2_audit/dev_origin_table.csv` | the 32-row origin table (section 4.2) |
| `docs/phase2_audit/synthetic_diagnostics.py` | synthetic diagnostics D1-D12 (temp directories only) |
| `docs/phase2_audit/synthetic_diagnostics.json` | 68 checks (59 PASS, 9 FAIL as findings) and the inventory worked example |
| `docs/phase2_audit/existing_phase2_tests.txt` | log of 77 passed existing tests |

**Reproduction** (from the repo root; no API calls, no restricted data):
```
env -u MFA_ROOT PYTHONPATH=. ANTHROPIC_API_KEY="" ANTHROPIC_BASE_URL=http://127.0.0.1:9 uv run python docs/phase2_audit/dev_window_audit.py
env -u MFA_ROOT PYTHONPATH=. ANTHROPIC_API_KEY="" ANTHROPIC_BASE_URL=http://127.0.0.1:9 uv run python docs/phase2_audit/synthetic_diagnostics.py
```

### 20.6 Tests and diagnostics executed and not executed

| Executed | Not executed (forbidden or out of scope) |
|---|---|
| 77 existing Phase 2 unit/guardrail tests (no restricted data, no full training) | `make backtest`, `make eval`, `make eval-final`, `make cycle` |
| 68 synthetic diagnostic checks, incl. unit-sized LightGBM on a 5-item synthetic panel | Full model fitting or hyperparameter searches on real data |
| Read-only dev-window query (week_idx <= 264) | New forecasting or inventory experiments on real data |
| `git show 8edb904` (historical code reading) | Live AI calls; frozen-test scoring; FOODS experiments |
| | Measuring the real-data size of P2-01, P2-04, P2-05, P2-08 (would need retraining) |

### 20.7 Inaccessible evidence (by instruction)
- **Frozen weeks' actual sales.** Not read. P2-01 exposure was computed by index arithmetic only.
- **Frozen test emails, answer keys and held-out root-cause cases.** Not accessed.
- **Real-data effect sizes needing retraining.** Unavailable, and marked NOT TESTED.
- **Full backtest runtime and memory.** Not measured.
- **API keys / `.env`.** Not read. **API key rotation remains an outstanding user-owned security action.**

### 20.8 Preservation confirmation
- **No changes:** no application code, tests, configuration, evaluation plans, business rules, historical reports, data, runs or manifests were modified.
- **Scope of writes:** audit scripts wrote only to `docs/phase2_audit/` and temporary directories.
- **Historical integrity:** the v1 plan, the frozen-test results and all recorded human decisions are unchanged.

**This package does not issue a Gate 3 decision. No fix has been implemented and Phase 3 has not been started.**
