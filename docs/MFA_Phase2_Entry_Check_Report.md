# MFA Phase 2 entry checks

Scope: the six entry checks requested after the Gate 2 PASS. No development backtest, no `make eval-final`, no
production cycle, no live AI calls, no access to frozen inboxes or answer keys, no regeneration of synthetic data, no
change to forecasting methodology, thresholds or business rules. Model execution happened only inside the isolated
integration test. Final clean revision: `dda91de`.

**Proposed decision: BLOCKED on one decision (check 3c).** Every other check passes. The backtest can use synthetic
promotion records generated from prices realized after the forecast origin (100% of the records it uses). Fixing this
changes methodology, so it needs the reviewer's choice (options below).

## 1. Integration validation: PASS after 3 minimal fixes

**Safety confirmed before running**
- Isolation: `tests/integration/test_pipeline.py` builds a synthetic 6-item bundle in a pytest temp folder. All paths
  resolve through `cfg.root`; the CLI steps get the temp root via `MFA_ROOT`.
- No live AI: signals use the regex extractor and the cycle runs with agents off. The eval reads only cached files in
  the temp root, and the red team uses its own temp directories.
- Belt and braces: the test was also run with `ANTHROPIC_API_KEY=""` and an unreachable `ANTHROPIC_BASE_URL`.
- No frozen data read: the synthetic test inbox is generated inside the temp root, and the real `data/signals/test` is
  never read.
- No overwrite: size and mtime snapshots of the 418 files under `reports/`, `data/processed`, `data/signals`,
  `data/eval`, `runs/` and `mlruns/` were identical before and after every run.

**Command:**
`env -u MFA_ROOT ANTHROPIC_API_KEY="" ANTHROPIC_BASE_URL=http://127.0.0.1:9 uv run pytest -q tests/integration/test_pipeline.py`

**Root cause of the failures.** Phase 1 renamed fields, and three consumers still used the old names.

| Failure | Fix |
|---|---|
| `KeyError: 'false_zero_runs'` in the eval report. The cycle one-pager and console read the same stale keys through `.get(..., 0)`, so they would silently show **0 runs and 0.0% restored** | Read the current keys `availability_runs`, `suspected_stockout_store_days_latest`, `extended_zero_store_days_latest` and `imputed_units_share_latest` (`run_all.py`, `cycle_views.py`, `cycle.py`) |
| `price_cut_flag` column not found in the promo-intake scorer | Read `price_cut_state_v1 AS price_cut_flag`, the rule the SYNTHETIC calendar was generated from. Inbox generation uses the same alias. |
| The test asserted the old flat manifest keys | The test now asserts all nine manifest-v2 fields (`manifest_completeness`), which is stricter |

**Result:** 7/7 pass.

## 2. Coverage: 90% overall (target 75%)

**Command:** `uv run pytest --cov=mfa tests` (unit, governance and integration). Result: 270 passed.

There are no coverage exclusions and no `pragma: no cover`, and no test was added for coverage. The earlier 66% came
from running without the integration test.

| Area | Module coverage |
|---|---|
| Data | ingestion/build 98%, reconcile 100%, unconstrain 98%, promo_episodes 98%, promo 85% |
| Forecasting | backtest 96%, metrics 97%, feature_engineering/arrays 94% |
| Promotion | promo_intake 90%, promo_reconciliation 99%, adapters/promo_feed 96%, eval_promo_intake 99% |
| Governance | audit 94%, citations 91%, policy 100%, quote_check 90%, sql_guard 94%, verify_demo 97% |
| Persistence | store 96%, table_hash 96%, run (manifests) 84% |
| Phase 1 evaluation | stockout_masking 97%, origin_safety_real 97%, planning_outputs/analytics 94% |

## 3. Promotion records

Evidence: `docs/phase2_entry/promo_entry_checks.py` (read-only) writes `promo_entry_checks.json`.

**a. 2,205 to 2,047 at as-of week 264.** The categories are mutually exclusive and assigned in order:

| Category | Records | By source |
|---|---|---|
| A. known_from after week 264 (not yet known) | 67 | cycle email 43, cycle reconcile-cancel 9, calendar 15. All 67 also have a source outcome after 264. known_from weeks 265-269. Actions: 47 new, 5 revise, 15 cancel |
| B. known by 264, but source outcome after 264 | 91 | calendar 61, dev email 13, cycle email 12, dev reconcile 4, cycle reconcile 1 |
| C. visible | 2,047 | calendar 1,879, dev email 155, dev reconcile 13 |
| Total | 2,205 | C equals the `v_promo` row count in the database |

**b. Dates, cancellations and revision order behave correctly**
- `record_id` is unique.
- For all 2,205 records, the week of `known_from_date` equals `known_from_idx`.
- For all 2,205 records, `source_outcome_week_idx` = end + 2, and `dev_cutoff_ok` is consistent with it.
- No record ends before it starts, and none is known after its promotion starts.
- Cancellations: all 45 have an earlier or same-week record for the same key. No revise or cancel is known before its
  original, and none exists without an original.
- `revision_rank` matches `revision_order`.
- The production `build_known` output equals an independent loop-based re-implementation at all 48 warm-up and dev
  origins (3,106 known promo cells).

**c. Per-origin cutoff: NOT satisfied.**
- *What the filters do.* The backtest removes the 158 records whose source outcome falls after the development end
  (`dev_cutoff_ok`). At each origin it then filters only on `known_from <= origin`.
- *The measurement.* Across the 32 dev origins, the governing records used in the 8-week horizon total 1,163
  record-origin uses. **All 1,163 (100%)** were generated from prices realized after that origin
  (`source_outcome_week_idx > origin + 1`). This is inherent: a record for a promotion in the forecast horizon was
  generated from the promotion's realized prices, which lie after the origin.
- *Who is affected.* The **planner-proxy baseline** (promo uplift in known promo weeks), `lgbm_signal`, and the
  champion signal and calendar variants.
- *Who is not affected.* naive, seasonal naive, MA8, ETS, Croston, TSB and the statistical LightGBM, which use no
  records.

**Options (reviewer decision):**

| Option | Effect |
|---|---|
| 1. Keep as is and label | Every result that uses records is labeled "SYNTHETIC advance information (I1/I2), generated from realized prices", with a dated v2 entry. No code change, but the planner-proxy pass bar keeps hindsight inputs. |
| 2. Origin-safe pass bars (recommended) | The planner proxy and every pass bar use no synthetic records (I0). Signal variants are reported only as a separately labeled what-if, never in pass bars or the headline FVA. This is a small backtest change plus a dated v2 amendment, so it changes methodology. |
| 3. Strict per-origin cutoff | Removes all 1,163 uses. The signal step and the planner promo uplift become empty, so signal value cannot be measured on this data. |

## 4. Operational stockout policy (existing dev masks; SYNTHETIC)

Evidence: `docs/phase2_entry/stockout_operational_policy.py` writes `stockout_operational_policy.json`.

**Inputs and method**
- Sources: the masks of run `stockout-masking-20261221T025756211776Z-461748` and `reports/stockout_masking_dev.json`.
- Policy: Poisson detector. Imputation only in 0.50-1.00, 1.00-2.00 and >= 2.00 units per eligible day; withheld
  below 0.50.
- In withheld strata, nothing is imputed: TP = FP = 0, every artificial day is a false negative, and the estimate is 0.
- Primary time: own week.
- Nothing was re-drawn, re-tuned or re-run.
- Check: the per-stratum values reproduce the registered rule 2 exactly (precision 83.0/93.8/97.6%, WAPE
  62.7/57.8/58.1%).

| Metric | Pooled counts (2,000 masks, 400 per stratum) | Portfolio-weighted (by eligible store-days) |
|---|---|---|
| TP / FP / FN (days) | 11,056 / 906 / 5,311 | n/a (counts) |
| Precision | 92.4% | 89.8% (imputed strata only, weights rescaled; undefined where nothing is imputed) |
| Precision, stricter definition (flags on masked zero days also count against it) | 62.2% | 58.4% |
| Recall (days) | 67.6% | 34.0% |
| Run recall (at least one day imputed, measured at mask end) | 59.9% | 40.1% |
| FP per 1,000 outside days | 0.29 | 0.23 |
| Imputation WAPE | 62.4% | 83.9% |
| Imputation bias | -40.0% | -79.2% |

**Eligible portfolio coverage**
- 9,276,733 of 23,064,404 classified dev store-days are in imputed strata: **40.2%**.
- That is 39.4% of all 23,515,624 eligible store-days, because the 451,220 unclassified days are never imputed.

**How to read the two columns**
- Pooled counts give each stratum equal weight, so they over-represent fast movers.
- The weighted view reflects the portfolio: most store-days are slow movers, where nothing is imputed by design.

**Limitations**
- False positives are attributed to the mask's stratum, the same assignment the registered rule used. Production
  assigns by the velocity before each run.
- These are synthetic-masking results, not evidence about real historical stockouts.

## 5. Final revision consistency: PASS

**Changes after `084df94`**
- Data tables and features: no code changed in ingestion, build, features or promo intake. The only code changes are
  in `store.py`, `analytics.py`, `cycle.py`, `cycle_views.py`, `run_all.py` and `eval_promo_intake.py`.
- Views: the `v_promo` outcome cutoff (`eeaaccb`). At the dev default (as-of 264) visible records go from 2,138 to
  2,047. The cycle opts in to synthetic advance information, so cycle content is unchanged. The backtest reads
  `promo_events`, not `v_promo`.
- Downstream calculations:
  - `budget_gap` no longer reads prices after the as-of week (`6186a8d`, unit-tested).
  - Today's fixes change report and console wording and the promo-intake scorer source column. That scorer crashed
    before, so no prior result changes.

**Isolated rebuild at clean `dda91de` (release mode)**
- Setup: scratch root, raw files linked read-only. Commands: `MFA_ROOT=<iso> mfa --release data --no-download`, then
  `signals --extractor cached`. The cached signals run made 0 model calls, and an empty placeholder kept the frozen
  test inbox out.
- Data: **13/13 data tables identical** to the `084df94` release rebuild (`data-20261221T031221210849Z-3f892c`).
  Raw-file hashes, config hash and the data summary are identical too.
- Promotion tables: **promo_events, promo_reconciliation and promo_feed_issues identical** to the clean signals run
  `signals-20261221T031618944051Z-ed8a14` (`eeaaccb`).
- Views: **all 4 governed views identical** in row count and logical hash to the repository database: `v_sales_weekly`,
  `v_prices`, `v_events`, and `v_promo` (2,047 rows).
- Runs: `data-20261221T041625302565Z-168b1c` and `signals-20261221T041811516441Z-3ebd06` (outside the repo).

**Historical artifacts**
- No change since `084df94` to `docs/evaluation_plan_history/`, the v1 plan, `reports/*_test*`, the eval baseline or
  the cost ledger. `reports/data_summary.json` changed only its run-id pointer.
- The baseline database sha256 starts `4a9ae3aed442f01c`, as before.
- The frozen-test run folder `runs/eval-final-20261220T070949Z` was not modified (mtime 2026-12-20 02:10).

## 6. Security

No key was read, displayed, rotated or transmitted. **Outstanding, user-owned:** rotate the Anthropic API key in
`.env`, and revoke the OpenAI key that was pasted in an earlier session. Recorded as open until the user confirms.

## Changes made

Commit `dda91de`:
- Integration fixes in `run_all.py`, `cycle_views.py`, `cycle.py` and `eval_promo_intake.py`.
- Updated assertion in `tests/integration/test_pipeline.py`.
- Evidence scripts and JSON in `docs/phase2_entry/`.

The commit after it adds this report.

## Remaining risks

1. **Check 3c**: synthetic advance information in the planner proxy and signal variants. Needs a decision before any
   Phase 2 backtest.
2. The integration test proves the wiring on a 6-item synthetic panel, not runtime or behavior at full scale.
3. Operational stockout metrics carry the FP-stratum approximation and are synthetic-mask evidence only.
4. A pre-existing `RuntimeWarning` (overflow) appears in a `metrics.py` property test. The tests pass.
5. The data manifest records raw-file paths relative to the root used, so the isolated run lists bare names. The hashes
   are identical.
6. Key rotation is outstanding (section 6).
