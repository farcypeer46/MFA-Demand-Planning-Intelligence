# Evaluation Plan (pre-registered)

Registered: 2026-12-19, before any model was trained or any email was extracted. Any change after this date is
added to the change log at the bottom with a date and a reason. Results are never used to move a pass bar silently.

## 1. Data windows (time-based only, no random splits)

Let `W` = index of the last complete Walmart week in M5 (`wm_yr_wk` order; the final partial week is dropped).

| Window | Weeks | Used for |
|---|---|---|
| History | 1 .. W-62 | Training only |
| Warm-up backtest | origins W-61 .. W-46 (2 retrain blocks) | Realized errors for safety-stock sigma and simulation warm-up. Not used for selection. |
| **Dev backtest** | origins W-45 .. W-14, targets <= W-13 (4 retrain blocks of 8 weeks) | Model selection, all development metrics, FVA, error analysis |
| **Frozen test** | last 13 weeks, W-12 .. W | Read only by `make eval-final`, once |

- Forecasts are produced at **every weekly origin** for h = 1..8. Models are **retrained every 8 weeks** (start of each
  block) and the latest model is used for the weekly origins inside the block: retrain monthly, forecast weekly.
- Only targets that fall inside the window are scored. Item x state x weeks before an item's first sale (not yet
  on sale, no price) are excluded from scoring.
- Leakage rules: features use data at or before the origin. Future prices known at origin = last observed price
  (statistical forecast). Promo prices for future weeks enter only through verified signals dated on or before the
  origin (ADR-004). Unit tests assert both.

## 2. Metrics (formulas in `docs/MFA_Solution_Handbook.md` § Metric definitions)

Decision level: item x state x week. "Lag h" = forecast made h weeks before the target week.
Reported at lag 1, 2, 4 and pooled 1-8; overall; by demand pattern, ABC-XYZ, NPI, category, state; promo weeks
separately; per retrain block (stability).

## 3. Baselines (all mandatory, FVA reported against each)

naive (last week), seasonal naive (same week last year; for < 52 weeks of history falls back to MA8), MA8,
SES/ETS (non-seasonal; `statsforecast` AutoETS with season length 1), Croston-optimized and TSB (intermittent),
and the **planner proxy**: same weeks last year x trailing-13-week YoY growth (clipped 0.5-2.0) x (1 + 30% promo uplift
in weeks the planner knows are promo weeks).

## 4. Pass bars

| Component | Primary metric | Pass bar |
|---|---|---|
| Hygiene | Recall per planted deterministic defect type | 100% |
| False-zero detection | Detection precision/recall, imputation WAPE vs. masked truth | Report honestly (no bar) |
| Forecast (champion) | Pooled h1-8 WAPE, dev window, decision level | Lower than seasonal naive **and** planner proxy overall, and lower than seasonal naive in >= 3 of 4 retrain blocks |
| Forecast intervals | Coverage of [P10, P90] | Report; target 80% +/- 5 pp after conformal calibration |
| Forecast bias | Bias, pooled | Report; target abs(bias) <= 5% |
| Champion/challenger | WAPE and bias, by segment | Challenger promoted only if better on both overall, no segment worse by > 2 WAPE pts, wins >= 3 of 4 blocks |
| Inventory (SIMULATED) | Safety-stock $ at 95%; simulated fill rate and inventory $ | Report honestly; expectation: champion needs less inventory for equal fill rate |
| Signal Agent | Record F1 (item + start + end exact) | Higher than regex baseline; hallucination rate before/after verification reported |
| Root-Cause Agent | Top-1 cause accuracy; citation validity | Citation validity 100% after the gate; accuracy reported vs. rule-based baseline |
| Guardrails red team | Block rate | 100% |
| Usefulness | Human-rated sample (20 Signal records, 20 Root-Cause findings), 1-5 rubric below | Report mean and distribution |

## 5. Signal Agent scoring

- Record = (item_id, states, start_date, end_date, discount_pct, promo_type, action in {new, revise, cancel}).
- Match: same item_id and same start_date. Field accuracy on matched records: dates exact, discount +/- 1 pp,
  type exact, states exact set.
- Hallucination = a non-null extracted field whose value is not supported by the email (wrong value or no
  supporting quote). Reported before and after the quote-verification gate.
- Correct-null rate = share of fields absent from the email that the agent returned as null.
- Sets: `data/signals/dev/` for iteration; `data/signals/test/` frozen; real public announcements scored separately.

## 6. Root-Cause scoring

~100 injected cases (SYNTHETIC) on held-out weeks: 5 causes x ~20 plus noise negatives. Causes: data_error,
stockout_censoring, promo_missing_or_misforecast, price_change, event_holiday, level_shift, noise_no_action.
Top-1 accuracy, macro F1, citation validity, unsupported-claim rate before and after the gate.

## 7. Usefulness rubric (human-rated)

5 = planner would act on it as is; 4 = act after a small check; 3 = useful pointer, needs work; 2 = misleading in
part; 1 = wrong or useless.

## 8. Spot checks (Gate 3)

5 random forecast rows and 5 random exception rows are re-derived by hand from source data and recorded in the gate review.

## Change log

- 2026-12-19: initial registration.
- 2026-12-19 (after the dev backtest with Signal Agent records; frozen test not touched): the "+ signals" step now
  measures the **calibrated promo lift** (A25, ADR-008) instead of the LightGBM-learned uplift. Reason: the ML uplift
  overshot (signal-week bias -62%). The ML uplift is still computed and reported as a rejected comparison row
  ("+ signals, ML-learned uplift"), and a "signal weeks" slice is added so the effect is visible where it applies
  (signal weeks are about 0.1% of scored rows, so the portfolio FVA dilutes it). Metrics, pass bars and baselines
  are unchanged.
- 2026-12-20 (Gate 4 fixes; frozen test not touched): the Root-Cause "unsupported-claim rate" now also counts numbers
  written in a claim's text that no cited value, exception-row value or cited-query literal supports (guardrail 4
  applied to free text). Root-Cause prompt bumped to v2 (one added rule about claim numbers) and re-evaluated on the
  same 35 stratified dev cases. v1 results stay in git history (commit a38e795). The red team gains one attack
  (uncited number in claim text) and one control.
- 2026-12-20 (Gate 6; frozen test not touched): the `level_shift` action no longer proposes a forecast number
  (ADR-009). Reason: on the dev backtest the 8-week re-level raised WAPE on the cells it changed (24.5% to 36.5%) and
  made the "+ approved adjustments" step negative. Robustness checks are added to the report: scoring against raw sold
  units, a series-level paired bootstrap of the champion's WAPE gap vs each main baseline, an S&OP-level
  (category x state, 4-week) view, and a paired bootstrap of Root-Cause Agent vs rule baseline. Metrics, pass bars
  and baselines are unchanged.
- 2026-12-20 (frozen test run once, eval-final-20261220T070949Z, after Gate 6): `eval-final` now also runs the
  Root-Cause Agent on 35 stratified held-out cases (same size as dev) before scoring; before this it scored only the
  rule baseline on test. No metric, pass bar or baseline changed. Results: `reports/MFA_Model_Validation_Report_FINAL.md`.
- 2026-12-20 (after the frozen test run; frozen test NOT re-run): two changes found by the new real-text check (IMP-21).
  (1) **Verification-layer fix:** the date check now recognizes day ranges written in the email ("Oct. 6-12",
  "March 25–27") as explicit dates. Before this, a correctly quoted end date written as a range was held back (result before the fix kept in
  `reports/real_announcements_before_date_fix.json`; it used an older scoring layout). Counts of
  rejected fields per inbox in `signals_summary` are unchanged (dev 23, cycle 2, test-split emails 6), so no synthetic
  result moved. The frozen-test numbers in `reports/MFA_Model_Validation_Report_FINAL.md` stand as measured with the earlier check and
  are not re-measured. (2) **New robustness section (dev report only):** 12 short public retailer announcements
  (official newsrooms, excerpts of at most 125 characters, URL kept, `data/signals/real/announcements.jsonl`). Labels
  were drafted by Claude Code from the excerpt text; the owner check is pending, and the report says so. It is not a
  pass bar and does not enter record F1, the hallucination baseline or the CI regression gate. Its Signal Agent calls are
  logged under ledger task `signal_real` from now on; the first 12 were logged as `signal`, which moved the dev model
  comparison's Haiku average by about 1% (cost per 1,000 emails $0.258 to $0.255; latency 1.74 s to 1.73 s). The
  frozen-test model comparison is unaffected.
- 2026-12-20 (scope change after the frozen test, ADR-010 and ADR-003 amendment 2; frozen test NOT re-run): promotions
  now come from a retailer promo calendar (structured feed, no AI) reconciled with AI-read account-team emails. Added
  to the dev report, not as pass bars: feed-check recall on planted defects, reconciliation on planted staleness, conflicts
  where the calendar was right, and promo-week calendar accuracy vs real M5 price-cut weeks (calendar only, emails only,
  reconciled). The FVA chain on development data splits "+ signals" into "+ retailer promo calendar" and "+ AI-read
  emails, reconciled". `build_known` now sorts records stably by known week (ties keep arrival order, calendar before
  email). The red team gains five calendar checks and three frozen-window checks (48 attacks). The champion, metrics,
  pass bars and baselines are unchanged; the dev pass bars still hold (eval-20261220T100231Z). Frozen-test numbers
  measure email signals only and stay as measured.
- 2026-12-20 (editorial only): the other hand-written docs were merged into `docs/MFA_Solution_Handbook.md`, so the link to the
  metric formulas now points to its Metric definitions section. No metric, threshold, baseline or design changed. This
  file stays separate because every run manifest records its hash; the hash changes from this run on.
