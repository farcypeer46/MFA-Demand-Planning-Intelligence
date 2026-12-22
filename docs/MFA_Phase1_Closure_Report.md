# MFA Phase 1 closure report (evaluation tracks, ADR-019)

**Scope.** This closes Gate 2 after the reviewer approved Option 2. Nothing else was run: no development backtest, no
`make eval-final`, no production cycle, no live AI call, no new synthetic promotion data, no threshold tuning and no
API-key access. Models were trained only on synthetic panels inside isolated tests.

- Validated clean revision: `23f1d4f`.
- Active evaluation plan: **v2.3** (sha256 `8818185a6a6ff4a3…`, read by `mfa.run.evaluation_plans`). v1 is still
  v1.7, frozen.

**Proposed verdict: Gate 2 PASS.** One condition is outstanding and user-owned: API key rotation (section 9).

## 1. Methodology amendment

**Registered before any revised forecast result was measured**
- ADR-019 in `docs/MFA_Solution_Handbook.md`.
- Evaluation plan v2.3, section 13, plus notes in section 6.1 and a change-log entry.
- Assumptions A8 (revised) and A38 (new).
- v2.2 preserved as an exact copy: `docs/evaluation_plan_history/v2.2_before_track_split_a979422.md`. Its sha256 was
  added to `SHA256SUMS.txt`, and all three checksums verify.

**What was found.** At the 32 dev origins, all 1,163 governing record-origin uses came from synthetic records generated
from prices realized after that origin.

**Why it got through**
- `known_from_idx` is the record's synthetic publication week. The source outcome (end week + 2) is when the prices it
  was generated from actually existed. The backtest filtered on `known_from_idx` only.
- The development-end cutoff removes records whose outcome falls after the development *end*. Any record for a
  promotion inside a forecast horizon comes from prices after the *origin* by construction, so that cutoff could not
  catch it.

**Why Option 2**
- Option 1 (label only) would leave hindsight in the planner-proxy pass bar.
- Option 3 (strict per-origin cutoff) would remove all 1,163 uses, leaving no promotion scenario to study.
- Option 2 keeps the primary evidence clean and keeps the AI workflow as a labeled scenario.

**What genuine advance promotions would need.** Calendars and emails archived with their receipt timestamps and never
edited, with revisions kept as new versions. That is only possible prospectively (eval plan v2 section 5, V3 shadow
test).

## 2. Historical vs revised benchmark

| | Historical (v1, kept) | Revised (Track A pass bar) |
|---|---|---|
| Name | `planner_proxy` | `planner_proxy_i0` |
| Rule | same week LY x trailing 13-week YoY growth (clip 0.5-2) x **1.30 in weeks a synthetic record covers** | same week LY x trailing 13-week YoY growth (clip 0.5-2); **no promotion input, no uplift** |
| Information set | I1/I2 (hindsight-derived) | I0 |
| Role now | Track B scenario only | Comparator for the unchanged pass bars |
| Meaning | assumed Excel process | assumed business-rule benchmark, **not actual planner performance** |

- Pass thresholds and windows are unchanged.
- v1 results are not re-scored. Scorecard rows that show them are labeled "HISTORICAL v1 methodology, pre-ADR-019".
- The v1 and revised planner-proxy figures are not comparable, and no output compares them.

## 3. Information-set matrix

| Use | Track A (I0, primary) | Track B (I1/I2, scenario) |
|---|---|---|
| Models | naive, snaive, MA8, ETS, Croston, TSB, `planner_proxy_i0`, LightGBM, statistical champion | `planner_proxy`, `lgbm_signal`, `champion_calendar`, `champion_signal`, `champion_signal_ml` |
| Synthetic calendar / email records | never | yes, labeled |
| Origin-safe price and promotion history (price at origin, `price_cut_observed`, as-of confirmed promos) | yes | yes |
| Pass/fail, champion selection, paired bootstrap | **only here** | refused (`IneligibleInformationSetError`) |
| Headline metrics and FVA, where-it-fails, robustness, SIMULATED inventory, gated-adjustment FVA | **only here** | no |
| Scenario FVA (calendar, emails, regex / Claude / oracle arms), signal lift, signal-week slice | no | yes: `forecast_*_trackB_SYNTHETIC.csv`, `forecast_signal_*.csv`, report section "Track B", one-pager line |
| Label on every output | none needed | "SYNTHETIC ADVANCE INFORMATION — generated from realized historical prices. Scenario analysis only." |

## 4. Files changed

All in commit `23f1d4f`, from parent `23fdde4`: 23 files, +1,440 / −109.

| Area | Files |
|---|---|
| Track register and enforcement | `mfa/demand_forecasting/tracks.py` (new) |
| Benchmark | `mfa/demand_forecasting/baselines.py` (`planner_proxy_i0`), `mfa/demand_forecasting/backtest.py` (computes both proxies; `select_champion` guard) |
| Evaluation tables | `mfa/model_validation/eval_forecast.py` (Track A tables, `fva_table_track_b`, labeled Track B tables, I0 pass bars), `eval_robustness.py` (Track A models; bootstrap guard), `eval_adjustments.py` (statistical champion base), `run_all.py` (Track A headline, labeled Track B section) |
| Outputs | `mfa/pipeline.py` (Track A files keep their names; `*_trackB_SYNTHETIC` files), `mfa/planning_outputs/cycle.py`, `sop_onepager.py`, `scorecards.py` (historical labels) |
| Metric correction | `mfa/demand_forecasting/metrics.py` (`accuracy_pct`, section 7) |
| Tests | `tests/unit/test_evaluation_tracks.py` (new), `tests/unit/test_metrics.py`, `tests/unit/test_robustness.py`, `tests/integration/test_pipeline.py` |
| Docs | `docs/MFA_Evaluation_Plan_v2_Revised.md`, `docs/MFA_Solution_Handbook.md`, `CLAUDE.md` (two pointers), `docs/evaluation_plan_history/` (v2.2 copy and checksum), `docs/phase1_closure/track_eligibility_audit.py` and `.json` |

## 5. Regression tests (`tests/unit/test_evaluation_tracks.py`, 17 tests; all pass)

**Setup**
- Each test runs the real `run_backtest`, champion selection and assembly on a synthetic 5-item, 170-week panel in a
  temporary root.
- Four record sets: none; base (calendar records plus email revisions and cancellations); every discount, date,
  revision and cancellation changed; every `known_from` moved to week 1.
- "Track A identical" covers:
  - every Track A forecast;
  - P10/P90 for LightGBM and the champion;
  - calibration offsets and LightGBM feature importance (training);
  - scoring mask, segments, ABC/XYZ and promo target;
  - champion choice, pass bars, FVA, overall, slice and block tables.

| Req. | Test | Result |
|---|---|---|
| A | no records vs base records → Track A identical | pass |
| B | base vs changed discounts, dates, revisions and cancels → Track A identical (Track B inputs differ) | pass |
| C | artificially early `known_from` → Track A identical (it exposes Track B cells the base set lacks) | pass |
| D | `planner_proxy_i0` equals the no-promo rule whatever the uplift, is identical across all four record sets, and equals the historical proxy outside promo cells; the historical proxy gets exactly ×1.30 inside them | pass |
| E | `build_known` follows calendar → revision (dates extended, discount 35%) → cancel (removed); the historical proxy follows the cells; Track B tables change with the records and carry the label on every row | pass |
| F | Track B forecasts overwritten with 1e6 leave pass bars, FVA, overall table and champion choice unchanged. Track A tables contain only Track A models and no signal slice. Selection and the bootstrap reject each of the 5 Track B models | pass |
| G | `I1`, `I2` and `I1+I2` are rejected for primary evaluation, unregistered models are rejected, and pass bars refuse a pre-ADR-019 result | pass |

**Mutation check.** Feeding the synthetic uplift into `planner_proxy_i0` made A, B, C and D fail. The code was then
restored.

**End to end.** The integration test now asserts the following on the full synthetic pipeline:
- headline files hold Track A models only, with no signal slice;
- Track B files carry the label;
- the eval report has the labeled Track B section;
- the one-pager quotes Track A and labels the promo line;
- the bootstrap compares only the statistical champion.

## 6. All-origin eligibility counts (real dev data, read-only, no training)

Evidence: `docs/phase1_closure/track_eligibility_audit.py` writes `track_eligibility_audit.json` (deterministic). It
uses the production functions that build each track's inputs.

**Denominators:** 32 dev origins (positions 231-262) × 4,836 series × 8 weeks = 1,238,016 cells. The database holds
2,205 records, of which the dev backtest receives 2,047.

| Count | Track A | Track B |
|---|---|---|
| Input functions that accept records | 0 of 2 (`statistical_known`, `planner_proxy_i0`) | n/a |
| Synthetic governing record-origin uses | **0** | 1,163 (all from prices after the origin) |
| Feature promo cells from records / price-ratio cells ≠ 1 | **0 / 0** | 1,879 known promo cells |
| Hindsight-derived uplift cells (planner proxy) | **0** | 1,447 |

**Reconciliation**
- Track B's 1,163 uses are the same records, origins and governing rule as the entry check, so there is no difference
  to explain. Track A receives none of them.
- Of the 1,879 known cells, 432 have a zero no-promo forecast, so ×1.30 changes nothing: 1,447 + 432 = 1,879.

## 7. Overflow investigation

**Source.** `wape()` (`metrics.py:13`, and `bias()` likewise) divides the summed error by the summed actuals.
`test_wape_non_negative` generates actuals that can be as small as the smallest normal float (about 2.2e-308) and adds a
shift of up to 1,000 per row. When error / actuals exceeds 1.8e308, IEEE division returns +inf with a RuntimeWarning.
Which inputs Hypothesis draws is random, so the warning appeared only in some runs.

**Risk: none on real data.** Real actuals are at least 1 sold unit, or 0.5 imputed units, whenever positive, and sums of
non-negative values never fall below their largest term. An overflow would need an error above about 1e307 units, so
this is exclusively a property-test input artifact.

**Correction (minimal, definitional).** `accuracy_pct` returned NaN for an infinite WAPE. By its definition
max(0, 1 − WAPE) the value is 0, and NaN is now reserved for an undefined WAPE (sum of actuals = 0). The metric
definitions are unchanged and no warning is suppressed.

**Regression tests**
- At near-zero actuals the warning is raised and the result is +inf; accuracy is 0.
- An undefined WAPE stays NaN.
- A 1e12-unit error at real unit scale gives no warning.

## 8. Final checks (clean revision `23f1d4f`)

**Results**
- ruff check and format: clean (128 files). mypy: clean (89 files).
- `pytest tests` (unit, governance, track and integration): **292 passed**. Integration: 8/8.
- Coverage: **91% overall** (target 75%). Changed modules: tracks 100%, eval_forecast 99%, metrics 97%, backtest 96%,
  eval_robustness 96%, eval_adjustments 93%, pipeline 92%, baselines 90%, run_all 86%, cycle 86%, sop_onepager 100%,
  scorecards 100%.
- One warning remains: a pre-existing pandas `FutureWarning` in `tests/unit/test_origin_safety.py`.

**Run conditions**
- Every run used `ANTHROPIC_API_KEY=""` and an unreachable API base URL, so no live AI call was possible.
- No real output changed: size and mtime snapshots of `reports/`, `data/processed`, `data/signals`, `data/eval`, `runs/`
  and `mlruns/` were identical before and after.

**Historical artifacts**
- Since `23fdde4`, nothing under `reports/` or in the v1 plan changed. `evaluation_plan_history/` gained only the v2.2
  copy and its checksum line; existing lines are unchanged.
- The baseline database sha256 starts `4a9ae3aed442f01c`, as before.
- The frozen-test run is unmodified (mtime 2026-12-20 02:10).

## 9. Outstanding limitations

1. **The committed reports still hold pre-ADR-019 development numbers.** No backtest was run. The next Phase 2
   backtest writes the Track A and Track B files; until then, `make eval` on the old pickle stops with an explicit
   "re-run the backtest" error instead of reporting stale numbers under the new method.
2. **SIMULATED inventory is computed for Track A models only.** Track B has no inventory table.
3. **The I0 benchmark is weaker than a real planner in promotion weeks**, because real planners know some promotions
   in advance (A38). FVA against it is not FVA against today's planners.
4. **Track B remains an upper-bound scenario.** Every announced promotion happened. Genuine advance information needs
   timestamped archives (section 1).
5. **The production cycle still plans with `champion_signal`.** Its synthetic promo inputs are labeled in the
   one-pager, but the cycle was not run in this task.
6. **Security, user-owned and open:** rotate the Anthropic key in `.env` and revoke the OpenAI key pasted earlier. No
   key was read or used.
