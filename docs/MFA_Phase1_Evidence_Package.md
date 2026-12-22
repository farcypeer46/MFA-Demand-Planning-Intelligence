# MFA Phase 1 evidence package: data quality and preparation (Gate 2 audit)

Prepared 2026-12-20 for the independent reviewer. **Read-only audit. No verdict is issued here.**

| | |
|---|---|
| Code audited | branch `phase0-remediation`, commit `647a45e`, working tree clean (only this file and `docs/phase1_audit/` were added; neither is committed) |
| Plan in force | `docs/MFA_Evaluation_Plan_v2_Revised.md` v2.1 |
| Database audited | `data/processed/mfa.duckdb` (built by run `data-20261221T002601Z`, then `promo_events` added by the signals step at 19:27 local). Opened only with `read_only=True` |
| Method | Source code read line by line; raw files and the database queried read-only; Layer 1 rebuilt **in memory** with the project's own functions and compared with the stored tables; existing tests run (`uv run pytest`: **154 passed**, working tree unchanged afterwards) |
| Not done | No model trained, no backtest or frozen evaluation re-run, no LLM call (ledger unchanged), no code, config, data, threshold or historical result changed. The frozen test inbox, its answer key and the root-cause test cases were not opened |
| Reproduction | Audit scripts and their raw outputs: `docs/phase1_audit/` (`raw_profile.py`, `analyze.py`, `analyze2.py` and the three JSON outputs). They import `mfa`, read only, and write only to their output folder (set `OUT` before running) |

**Evidence labels.** **VERIFIED**: measured or read in code by this audit. **DOCUMENTED**: stated in project documents, not re-measured here. **ASSUMED**: a reasonable reading this audit has not tested. **MISSING**: required but absent. **CONFLICTING**: code, data and documents disagree.

**Severity.** **High**: can change model inputs, targets or reported results, or break a Phase 1 acceptance criterion. **Medium**: weakens validity or robustness, or misstates evidence; bounded effect. **Low**: hygiene, clarity or edge-case risk.

**Scope note on weeks 265-277.** Raw M5 contains the frozen weeks, and `make data` necessarily reads them. Reconciliation totals below cover all 277 weeks; where it matters, history (weeks 1-264) and frozen weeks (265-277) are shown separately. No forecast was scored on any week.

---

## 0. Results at a glance

| Area | Result | Label |
|---|---|---|
| Rebuild from raw | All 5 tables written by `make data` are identical in content to an in-memory rebuild (sales_weekly 1,339,572 x 15: 0 cell mismatches) | VERIFIED |
| Grain | 1,612 items x 3 states = **4,836** series; **277** complete Walmart weeks (2 trailing days dropped) | VERIFIED |
| Unit reconciliation | Daily raw = weekly store = weekly state, exactly, at total, category, state, item and item-store-week level | VERIFIED |
| Stockout imputation | 112,023 runs, 1,509,472 days (6.0% of on-sale store-days), +1,121,661 units (+5.35%); 24.1% of on-sale item-state-weeks contain a flagged day | VERIFIED |
| Stockout formula | `exp(-lambda L)` with lambda = mean daily **units**. 29,218 imputed runs (26%), carrying 16.2% of imputed units, would not be flagged by the occurrence form `(1-p)^L` | VERIFIED |
| Origin safety | **Fails OS-1.** Stockout and assortment-gap labels before an origin change when later data changes (1,106 item-state-weeks in the 8 weeks before origin week 264) | VERIFIED |
| Agent views today | **Fail OS-4/OS-5.** `v_sales_weekly` and `v_prices` show the hindsight `promo_flag`. It differs from the as-of flag on 101 item-state-weeks (weeks 248-264), and the hindsight value depends on prices in weeks 265-266 | VERIFIED |
| Missing values | A missing daily unit value passes every hygiene check and becomes **0 units** in the weekly table | VERIFIED (synthetic probe) |
| Promotion counts | 2,677 episodes = 1,980 temporary + 560 markdown + 137 "censored". **Only 17 of the 137 are at the data end**; 120 are followed by missing prices. The old flag's 44.5% precision reproduces as 3,132 / 7,036 weeks | VERIFIED / CONFLICTING |
| Masking test (96.7% recall) | Real code path; but only on series selling >= 2 units/day (8.7% of the portfolio). Reported day precision 97.2% mixes numerator and denominator; consistent value 95.5%. Supplementary masks on slow series: run recall 24-62% | VERIFIED |
| Manifests (F20, NFR-7) | 3 of 9 required fields complete; processed-table hashes, separate dirty flag, eval-plan v2 hash and label, environment, and all seeds missing | VERIFIED |

---

## 1. Raw data and source understanding

### 1.1 Source inventory

| Source | Purpose in MFA | Provenance | Class | Rows x cols | Size (bytes) | Date range | Grain / key | SHA-256 (first 16) |
|---|---|---|---|---|---|---|---|---|
| `data/raw/sales_train_evaluation.csv` | POS units, the demand signal | Kaggle M5 (Walmart), downloaded by `mfa/ingestion/download.py:15-51`; not redistributable | **Observed** | 30,490 x 1,947 (6 id + `d_1..d_1941`) | 121,736,518 | 2011-01-29 to 2016-05-22 (d_1..d_1941) | item x store, wide by day; key `id` = item+store | `4b4a47c44c38380d` |
| `data/raw/calendar.csv` | Day to Walmart week, events, SNAP | Kaggle M5 | Observed (reference data) | 1,969 x 14 | 103,469 | 2011-01-29 to 2016-06-19 (d_1..d_1969) | day; key `d` (and `date`) | `d12b5914ef03e666` |
| `data/raw/sell_prices.csv` | Weekly shelf price per store; "on sale" indicator | Kaggle M5 | Observed | 6,841,121 x 4 | 203,395,785 | wm_yr_wk 11101 to 11621 | store x item x week | `9da3ad1f8b8ccacd` |
| `data/signals/feeds/retailer_promo_calendar.csv` | Structured planned promotions (ADR-010) | Generated by `mfa/model_validation/feed_gen.py` from REAL M5 price cuts | **SYNTHETIC layout and dates over REAL price facts** | 1,975 x 10 | 156,251 | starts 2011-02-05 to 2016-05-07; published 2011-01-29 to 2016-03-12 | promo row (`promo_id`) x region | `666e00cc0a193079` |
| `data/signals/feeds/item_crosswalk.csv` | Retailer item number to `item_id` | `feed_gen.crosswalk()` (sorted ids to `RI-100001..`) | SYNTHETIC | 1,612 x 2 | 40,808 | n/a | retailer item (1:1) | `3031fbe8852051fb` |
| `data/signals/feeds/feed_key.json` | Answer key of planted staleness and defects | `feed_gen.generate()` | SYNTHETIC | planted: moved 25, missing 27, stale discount 4, cancelled later 6, defects 20 | 9,724 | n/a | n/a | `a32d45feab08dc60` |
| `data/signals/dev/emails.jsonl` + `answer_key.jsonl` | Account-team emails for development | `mfa/model_validation/email_gen.py` (template), reworded by `claude-opus-5-5` (DOCUMENTED, A7) | SYNTHETIC wording over REAL price cuts | 120 emails / 120 keys (159 expected records) | 41,578 / 41,704 | sent 2015-03-07 to 2016-01-30 | `email_id` (0 duplicates) | `916863ccde48a373` / `f9b100e60e2b338e` |
| `data/signals/cycle/emails.jsonl` + `answer_key.jsonl` | Emails for the demo cycle | as above | SYNTHETIC | 41 / 41 (45 expected records) | 12,747 / 12,481 | sent 2016-02-02 to 2016-02-19 | `email_id` | `86b86b8690eb3eb0` / `70bd0d9d318c1525` |
| `data/signals/test/*` | Frozen test inbox | as above | SYNTHETIC | **not opened by this audit** | | | | |
| `data/signals/real/announcements.jsonl` | 12 public retailer announcements (robustness only) | public newsrooms, excerpts <= 125 chars (DOCUMENTED) | Observed text, labels drafted by Claude Code, owner check pending (DOCUMENTED) | 12 | 6,915 | n/a | announcement | `38ca3895bda121e4` |

All raw hashes match the `input_hashes` in `runs/data-20261219T232526Z` and `runs/data-20261221T002601Z` (first 12 characters recorded in Phase 0: `4b4a47c44c38`, `d12b5914ef03`, `9da3ad1f8b8c`). VERIFIED.

No other external data enters ingestion. `config/context.yaml` and `config/settings.yaml` are configuration, not data. VERIFIED (`mfa/ingestion/adapters/m5.py`, `mfa/pipeline.py:54-110`).

### 1.2 Column dictionary (raw)

**sales_train_evaluation.csv** (VERIFIED)

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `id` | str | | `<item_id>_<store_id>_evaluation`; unique (0 duplicates) |
| `item_id` | str | | product, e.g. `HOBBIES_1_001` (prefix = category, dept) |
| `dept_id`, `cat_id` | str | | 7 departments, 3 categories (FOODS 1,437 items, HOBBIES 565, HOUSEHOLD 1,047) |
| `store_id`, `state_id` | str | | 10 stores: CA 4, TX 3, WI 3 |
| `d_1..d_1941` | int64 | units/day | POS units sold. 0 nulls, 0 negatives, 0 non-integers. 68.0% of all cells are zero (73.5% in scope) |

**calendar.csv** (VERIFIED). `date`, `wm_yr_wk` (Walmart year-week, e.g. 11101), `weekday`, `wday`, `month`, `year`, `d`, `event_name_1/2`, `event_type_1/2` (Sporting 18, Cultural 37, National 52, Religious 55 day-events in column 1; 5 second events), `snap_CA/TX/WI` (0/1). 0 nulls outside event columns; 0 duplicate `d` or `date`; 0 date gaps; weekday names agree with dates; first day is a Saturday.

**sell_prices.csv** (VERIFIED). `store_id` str, `item_id` str, `wm_yr_wk` int, `sell_price` float (USD per unit). 0 nulls, 0 non-positive, min 0.01, max 107.32, 0 duplicate store x item x week keys, 30,490 store-item pairs.

### 1.3 Missing-value and duplicate patterns (VERIFIED)

- **Sales:** no nulls. Missingness is structural: every item-store has a full daily row from d_1. Leading zeros before an item's first sale are recorded as 0, not missing. 3,057 of 16,120 in-scope item-stores sell on d_1.
- **Prices:** no null values, but **rows are absent** for store-weeks before an item is first listed. In scope, 3,578,732 of 4,465,240 complete store-weeks (80.1%) have a price. Once a price starts it never stops: 0 gaps between an item-store's first and last price week. M5 therefore never shows delisting.
- **Calendar:** event columns are null on non-event days (1,807 of 1,969).
- **Duplicates:** 0 in every raw key.

### 1.4 Refresh frequency

| Source | Case study | Proposed deployment (ASSUMED, to verify in discovery) |
|---|---|---|
| POS sales | one static download | daily or weekly retailer POS feed |
| Calendar | static | maintained yearly (fiscal calendar, events) |
| Prices | static (weekly grain) | weekly price file |
| Promo calendar | generated once by `make signals` | weekly portal export or EDI |
| Account-team emails | generated once | continuous |

### 1.5 Limitations and relation to the planning problem

POS units are retail sell-through for **one retailer**, not manufacturer shipments or orders (handbook 1.3, DOCUMENTED). State is a regional group of that retailer's stores, not a customer (A1). Prices are shelf prices, not the supplier's invoice price. There is no inventory, no on-shelf availability, no promotion record and no delisting record. Every stockout and promotion label in MFA is therefore **inferred from POS and price behavior** (sections 7-10).

---

## 2. Dataset selection and filtering

### 2.1 How the scope is applied (VERIFIED)

- `config/context.yaml:12` sets `categories_in_scope: [HOBBIES, HOUSEHOLD]`.
- `mfa/ingestion/adapters/m5.py:35`: `sales = sales[sales["cat_id"].isin(self.categories)]` (row filter on the sales file).
- `m5.py:37-42`: prices are read with DuckDB `WHERE item_id LIKE 'HOBBIES\_%' ESCAPE '\' OR item_id LIKE 'HOUSEHOLD\_%' ...`. This filters on the item-id prefix, not on a join to the retained sales rows.
- FOODS is excluded at load and never reaches the panel. The filter is silent: no excluded-row count is logged or stored (MISSING, defect D11).

### 2.2 Reconciliation (VERIFIED)

| Measure | Full M5 | Retained | Note |
|---|---|---|---|
| Items | 3,049 | 1,612 (HOBBIES 565, HOUSEHOLD 1,047) | 52.9% |
| Stores | 10 | 10 | |
| Item-store rows | 30,490 | 16,120 | |
| Categories / departments | 3 / 7 | 2 / 4 (HOBBIES_1, HOBBIES_2, HOUSEHOLD_1, HOUSEHOLD_2) | |
| Price rows | 6,841,121 | 3,659,332 read; 80,600 of them are weeks 11617-11621 (after the sales data) and are dropped silently by the reindex in `panel.py:74` | |
| Days | 1,941 | 1,939 modeled (d_1..d_1939, 2011-01-29 to 2016-05-20) | d_1940-d_1941 form a partial week (11617, 2 days) and are dropped (`panel.py:49-58`) |
| Weeks | 282 in the calendar | **277** complete weeks (11101..11616) | |
| Item-state series | | **4,836** = 1,612 x 3 (every item has rows in every state) | |
| Units, all days | 66,927,173 | 21,004,746 (31.4%) | |
| Units, modeled weeks | | **20,968,456** | 36,290 units (0.17%) sit in the 2 dropped days |
| Retail sales value, modeled weeks | | **$80,284,293** (store units x store price) | State-mean price x state units gives $80,300,694 (+$16,401, +0.02%) |

### 2.3 Exceptions, incomplete histories, inactive combinations (VERIFIED)

- 2,760 of 4,836 series have their first sale after week 1 (later listings); 2,076 sell in week 1. 3 series launch in week 232 or later (dev window); none after week 264.
- 0 item-stores never sell.
- Not-on-sale item-state-weeks: 301,282 of 1,339,572 (22.5%). They include pre-listing weeks and 56,160 state-weeks removed by the assortment-gap rule (section 7).
- 241 item-stores have their last sale 8 or more weeks before the data end but still carry a price at the end (possible discontinuation; M5 cannot confirm it).

### 2.4 Why this subset, and its limits

DOCUMENTED (CLAUDE.md section 3; handbook 1.6): non-food categories are closest to durable consumer goods. Limits:

- Walmart store POS for non-food is retail sell-through, not a manufacturer's demand signal.
- Units per series are low: median store-level on-sale rate 0.39 units/day; 75th percentile 0.85 (VERIFIED).
- Promotions are rare: 0.30% of on-sale weeks under the ADR-011 rule (section 10).
- One retailer, three states, no customer dimension.

---

## 3. Data pipeline and transformation lineage

### 3.1 Execution flow of `make data` (VERIFIED)

`Makefile:12-13` runs `uv run python -m mfa.cli data`. `mfa/cli.py:31-35` (`cmd_data`) calls `mfa.pipeline.step_data` (`pipeline.py:54-110`).

```
raw CSV (3 files)
  |  M5Adapter.load()                      m5.py:24-44      category filter; prices by item prefix
  v
RawBundle(sales 16,120 x 1,947 | calendar 1,969 x 14 | prices 3,659,332 x 4)
  |  build_panel()                         panel.py:61-82   calendar.set_index("d").loc[d_1..d_1941]; complete weeks;
  |                                                         price pivot store-item x week (drop_duplicates keep="last")
  v
DailyPanel  units 16,120 x 1,941 | price 16,120 x 277 | day_week (1,939 days in weeks, 2 days -> -1)
  |  run_raw_checks()                      hygiene.py:218-231   6 checks on raw data
  |  to_weekly() + check_weekly_reconcile  panel.py:85-90, hygiene.py:196-215
  |  enforce()                             hygiene.py:234-239   error-severity issue -> ContractViolation
  v
  |  detect_false_zeros()                  unconstrain.py:40-85  item x store x day; flagged / inactive / unconstrained
  |  inactive store-weeks -> price NaN     build.py:86-92
  |  to_weekly(unconstrained, flagged)     build.py:93-94
  v
store x week arrays (16,120 x 277)
  |  _state_aggregate(sum|mean|any)        build.py:36-55, 96-100   item x state
  |  promo_flags() / temporary_promo_flags()  promo.py:61-98         price_cut_flag, promo_flag (hindsight)
  |  first_sale, weeks_since_launch, npi   build.py:104-129
  |  weekly_events()                       promo.py:125-145
  |  validate(SALES_WEEKLY)                build.py:130, schemas.py:8-39
  v
DuckDB temp file: sales_weekly 1,339,572 | calendar_weekly 277 | item_master 4,836 | hygiene_issues 79 | false_zero_runs 112,023
  |  refresh_views(as_of = dev_end + 1 = week 264)   pipeline.py:91-93, store.py:74-106
  |  tmp.replace(db)                       pipeline.py:94      atomic swap: replaces the WHOLE database
  v
data/processed/mfa.duckdb  + runs/data-<ts>/manifest.json + reports/data_summary.json
```

Later steps add tables: `make signals` adds `promo_events`, `promo_reconciliation` and `promo_feed_issues` (`promo_intake.py:279-284`, written in place). `make cycle` adds cycle tables and `promo_asof`. `make approvals` adds `planner_decisions` (`cli.py:111`).

### 3.2 Step table (VERIFIED; counts from the in-memory rebuild of the current raw files)

| # | Step (function, file:lines) | Input grain, rows | Output grain, rows | Join / key | Rows dropped or created | Validation and error handling |
|---|---|---|---|---|---|---|
| 1 | `M5Adapter.load` m5.py:24-44 | 30,490 sales rows; 6,841,121 price rows | 16,120; 3,659,332 | none | 14,370 FOODS sales rows; 3,181,789 FOODS price rows, silently | `FileNotFoundError` if a file is missing |
| 2 | `build_panel` panel.py:61-82 | wide sales, calendar, prices | units 16,120 x 1,941; price 16,120 x 277 | calendar `.loc[dcols]` on `d` (1:1); price pivot on `item|store` x `wm_yr_wk`, reindexed to sales keys and complete weeks (left join) | 80,600 out-of-range price rows dropped; duplicate price keys resolved `keep="last"` without warning (0 observed) | A sales day missing from the calendar raises `KeyError` before the hygiene check can report it |
| 3 | `run_raw_checks` hygiene.py:218-231 | panel + bundle | issue table, 79 rows (`price_outlier`, warning) | | | section 6 |
| 4 | `to_weekly` panel.py:85-90 | 16,120 x 1,941 days | 16,120 x 277 | `np.add.at` by `day_week` | 2 partial days (36,290 units) | `check_weekly_reconcile` (tautological in production, section 6) |
| 5 | `detect_false_zeros` unconstrain.py:40-85 | 16,120 x 1,941 | `flagged`, `inactive`, `unconstrained` (same shape); 112,023 runs | per series, on-sale days only | none (raw units untouched) | none |
| 6 | Inactive to price NaN, build.py:86-92 | price 16,120 x 277 | `price_eff` | | sets price NaN where all days of a store-week are inactive: 56,160 state-weeks lose `on_sale` | none |
| 7 | `_state_aggregate` build.py:36-55 | 16,120 store rows | 4,836 item-state keys x 277 | dict on (item_id, state_id); keys from `drop_duplicates` on (item, dept, cat, state) | none | none: if an item had inconsistent dept/cat across stores, rows would be mis-assigned silently (0 observed) |
| 8 | `promo_flags`, `temporary_promo_flags` promo.py:61-98 | state price 4,836 x 277 | bool 4,836 x 277 | | | pandera: promo implies price cut |
| 9 | NPI, build.py:104-129 | state units | `weeks_since_launch`, `npi` | | | pandera types |
| 10 | DataFrame + `validate(SALES_WEEKLY)` build.py:110-130 | arrays | 1,339,572 rows | `np.repeat`/`np.tile` (complete grid by construction) | | pandera lazy validation; raises `ValueError` naming the contract |
| 11 | `weekly_events` promo.py:125-145 | 1,939 days | 277 weeks | group by `wm_yr_wk` | | none |
| 12 | `write_table`, `refresh_views`, atomic replace, pipeline.py:65-94 | DataFrames | 5 tables, 4 views | | the previous database is discarded whole | temp file then `os.replace` |

### 3.3 Where rows could multiply, units duplicate, records go missing or aggregation go wrong

| Risk | Where | Guard today | Observed |
|---|---|---|---|
| Duplicate price key gives the wrong price | `panel.py:72` `drop_duplicates(keep="last")` | **none** (silent resolution) | 0 duplicates in M5 (VERIFIED) |
| Duplicate calendar day duplicates sales | `panel.py:64` | `check_calendar` (date step = 0 counts as a gap) | 0 |
| Duplicate item-store sales row double-counts | adapter | `check_duplicate_keys` (error) | 0 |
| Missing daily value becomes 0 | `to_weekly` propagates NaN; `_state_aggregate` uses `np.nan_to_num` (build.py:43) | **none** (defect D3) | 0 nulls in M5; probe: silently 0 |
| Partial week included | `complete_weeks` | 7-day rule | 1 partial week dropped |
| Store rows assigned to the wrong state key | `_state_aggregate` | none | VERIFIED totals reconcile exactly (section 5) |
| Mean price shifted by store composition | `_state_aggregate(..., "mean")` | none | 260 state "cuts" with no store cut (section 10) |
| Grid incomplete | `build_arrays` (arrays.py:57-58), `promo_as_of_frame` | raises `ValueError` | complete |

---

## 4. Database and data model

### 4.1 Tables and views in `data/processed/mfa.duckdb` (VERIFIED, read-only connection)

| Object | Type | Rows | Business grain / key | Created by | Persisted? | Agent access | Time content |
|---|---|---|---|---|---|---|---|
| `sales_weekly` | table | 1,339,572 | item x state x week; unique (`item_id`,`state_id`,`week_idx`) (pandera) | `step_data` | yes | via views only | weeks 1-277, **includes frozen weeks 265-277** and hindsight columns (`promo_flag`; full-history `unconstrained_units`, `stockout_days`, `on_sale`, `price`) |
| `calendar_weekly` | table | 277 | week (`week_idx`, `wm_yr_wk`) | `step_data` | yes | via `v_events` | calendar facts, known in advance |
| `item_master` | table | 4,836 | item x state | `step_data` | yes | no | static |
| `hygiene_issues` | table | 79 | issue row | `step_data` | yes | no | |
| `false_zero_runs` | table | 112,023 | flagged store run (`series` row index, `start_day`, `length`, `lam`, `p_value`, `item_id`, `store_id`, `start_date`) | `step_data` | yes | no | full history |
| `view_settings` | table | 1 | `as_of_week_idx` = **264** | `refresh_views` | yes | used in view filters | |
| `promo_events` | table | 2,205 | promo record (`item_id`,`state_id`,`start_idx`,`end_idx`,`known_from_idx`,`source`,`split`...); 38 duplicates on (item, state, start, known_from, source) | `step_signals` | yes | via `v_promo` | splits: calendar 1,955 (starts 2-276), dev 185, cycle 65; **no test split** |
| `promo_reconciliation` | table | 2,083 | reconciliation decision | `step_signals` | yes | no | |
| `promo_feed_issues` | table | 20 | rejected feed row (5 each of 4 planted defects) | `step_signals` | yes | no | |
| `v_sales_weekly` | view | 1,276,704 | `sales_weekly` cut at `week_idx <= 264` | `refresh_views` | derived | **yes** | shows hindsight `promo_flag` today (section 12) |
| `v_prices` | view | 1,276,704 | item, state, week, price, promo_flag; cut at 264 | | derived | **yes** | same issue |
| `v_events` | view | 277 | calendar, **not** cut (known in advance) | | derived | **yes** | |
| `v_promo` | view | 2,190 | `promo_events` with `known_from_idx <= 264` | | derived | **yes** | includes 46 calendar records that start in weeks 265-272 |
| `v_forecast`, `v_exceptions` | views | **absent** | need `cycle_forecast` and `exceptions` | `make cycle` | | | absent since the data step replaced the database |
| `promo_asof`, cycle tables, `planner_decisions` | tables | **absent** | | `make cycle`, `make approvals` | | | absent (stale register, Phase 0 B) |

View SQL (verbatim from `duckdb_views()`):
```sql
CREATE VIEW v_sales_weekly AS SELECT item_id, dept_id, cat_id, state_id, week_idx, wm_yr_wk, units, unconstrained_units,
  stockout_days, price, on_sale, promo_flag, npi FROM sales_weekly WHERE (week_idx <= (SELECT as_of_week_idx FROM view_settings));
CREATE VIEW v_prices AS SELECT item_id, state_id, week_idx, price, promo_flag FROM sales_weekly
  WHERE (week_idx <= (SELECT as_of_week_idx FROM view_settings));
CREATE VIEW v_promo AS SELECT item_id, state_id, start_idx, end_idx, discount_pct, promo_type, known_from_idx, source_email_id
  FROM promo_events WHERE (known_from_idx <= (SELECT as_of_week_idx FROM view_settings));
CREATE VIEW v_events AS SELECT week_idx, wm_yr_wk, week_start, event_names, event_days, ev_sporting, ev_cultural, ev_national,
  ev_religious FROM calendar_weekly;
```

No primary or foreign keys are declared in DuckDB; uniqueness is enforced only by pandera before writing (`schemas.py:26`). VERIFIED.

### 4.2 Entity relationships (plain text)

```
item_master (item_id, state_id) 1 ──< sales_weekly (item_id, state_id, week_idx) >── 1 calendar_weekly (week_idx | wm_yr_wk)
                                                          │
                       false_zero_runs (item_id, store_id, start_day)  ··· store-level detail of sales_weekly.stockout_days
                       hygiene_issues  (item_id, store_id, period)     ··· raw-level issues (period = d_N or wm_yr_wk)
item_master (item_id, state_id) 1 ──< promo_events (item_id, state_id, start_idx..end_idx, known_from_idx)
                                          start_idx / end_idx / known_from_idx ──> calendar_weekly.week_idx
promo_events ──< promo_reconciliation (calendar_row / email_id)        promo_feed_issues (rejected feed rows; no FK)
view_settings (as_of_week_idx) ──> filters v_sales_weekly, v_prices, v_promo
```

### 4.3 Single source of truth, and consistency

- **Design (DOCUMENTED, P4):** one DuckDB file. **In practice (VERIFIED):** derived data (sales_weekly and others), generated synthetic records (`promo_events`) and human decisions (`planner_decisions`, when present) live in the same file, and `make data` replaces the file whole (`pipeline.py:94`). A data rebuild therefore deletes signal, cycle and approval tables without warning (defect D9). Today `promo_asof`, cycle tables and `planner_decisions` are absent; `v_forecast` and `v_exceptions` cannot be created.
- **Promotion definition:** the stored `sales_weekly.price_cut_flag` and `promo_flag` equal what the current ADR-011 code produces (rebuild: 0 mismatches). VERIFIED.
- **Hindsight exposure:** the views expose the hindsight `promo_flag`, because `step_data` calls `refresh_views` without `promo_asof` (`pipeline.py:91-93`) and `step_signals` calls `refresh_views(con)` (`promo_intake.py:284`). Section 12.

---

## 5. Calendar and weekly aggregation

### 5.1 Calendar logic (VERIFIED)

| Topic | Implementation | Observed |
|---|---|---|
| Walmart week | `wm_yr_wk` from calendar.csv; weeks run Saturday to Friday | all 277 `week_start` values are Saturdays |
| d_N mapping | `calendar.set_index("d").loc[d_1..d_1941]` (panel.py:64) | d_1 = 2011-01-29 (Sat); d_1941 = 2016-05-22 (Sun) |
| Complete weeks | `complete_weeks()` keeps `wm_yr_wk` with 7 days (panel.py:49-58) | 277 complete; week 11617 has 2 days (d_1940-1941) and is dropped |
| Sequential index | `week_idx` = 1..277 in calendar order (`weekly_events`, promo.py:144); feature arrays use position = `week_idx - 1` | 1 = 11101 (2011-01-29); 264 = dev end / as-of; 265-277 = frozen; 277 = 11616 (2016-05-14) |
| 52 vs 53 weeks | No special handling. Walmart years 111, 112, 114, 115 have 52 weeks; **113 has 53**; 116 has 16 complete weeks in the data | `week_of_year` feature = ISO week of the Saturday start (arrays.py:70-71); 1 ISO week 53 occurs |
| Missing days | `check_calendar` (consecutive dates; every sales day in the calendar) | 0 gaps |
| Events | `weekly_events`: event-day counts by type, names, SNAP days by state per week (promo.py:125-145) | 162 event days |
| Fiscal assumptions | `context.yaml: calendar.week_start: Saturday, fiscal_quarter_weeks: 13` | the 53-week year breaks a fixed 13 x 4 quarter (used by the budget gap, Phase 4) |

### 5.2 Weekly reconciliation (VERIFIED, exact)

| Level | Raw daily units, d_1..d_1939 | Dropped days d_1940-1941 | `sales_weekly.units` | Difference |
|---|---|---|---|---|
| Overall | 20,968,456 | 36,290 | 20,968,456 | 0 |
| HOBBIES | 6,230,043 | 10,613 | 6,230,043 | 0 |
| HOUSEHOLD | 14,738,413 | 25,677 | 14,738,413 | 0 |
| CA | 9,643,566 | 17,288 | 9,643,566 | 0 |
| TX | 6,046,137 | 10,162 | 6,046,137 | 0 |
| WI | 5,278,753 | 8,840 | 5,278,753 | 0 |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | |

Category x state also reconciles exactly in all six cells (`docs/phase1_audit/analysis.json`, `recon_cat_state`).

*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*

### 5.3 Can a 52-week seasonal lag misalign events? Yes (VERIFIED)

`baselines.py:13` sets `SEASON = 52`; seasonal naive uses position `t - 52`, always exactly 364 days earlier. Only **67 of 108** event weeks after week 52 have the same event 52 weeks earlier.

| Event | week_idx occurrences | Gaps |
|---|---|---|
| Thanksgiving | 43, 95, 148, 200, 252 | 52, **53**, 52, 52 |
| Christmas (Dec 25) | 48, 100, 152, 204, 256 | 52 each |
| Easter (incl. Orthodox) | 13/14, 63/64, 114/119, 169, 219/220, 270/275 | moves 50-55 weeks |
| SuperBowl | 2, 54, 106, 158, 210, 263 | 52 x 4, **53** |
| IndependenceDay, LaborDay, Halloween | | 52 x 3, then **53** |

Seasonal naive and the `ly_t` / `ly_win` features (`build.py:128-129`) therefore compare different holiday positions in some years. Event-count features for the target week (`ev_*`) partly compensate in the model, but not in seasonal naive or the planner proxy.

---

## 6. Data contracts and hygiene

### 6.1 Every check, with observed violations (VERIFIED unless stated)

| Check | Business reason | Exact rule | On failure | Where | Test coverage | Observed on M5 |
|---|---|---|---|---|---|---|
| `duplicate_key` | one row per item-store | `sales.duplicated(["item_id","store_id"])` | **error, run stops** | hygiene.py:37-53 | planted eval; no unit test | 0 |
| `negative_units` | units cannot be negative | `units < 0` | error | hygiene.py:56-72 | `test_hygiene_detects_negative_and_enforce_raises`; planted | 0 |
| `non_integer_units` | POS counts are whole | `abs(u - round(u)) > 1e-9` | error | hygiene.py:73-86 | planted | 0 |
| `unknown_id` | item and store must exist in the price master; category in scope | not in price items or stores, or `cat_id` not in scope | error | hygiene.py:90-112 | planted | 0 (category branch can never fire: the adapter already filtered) |
| `calendar_gap` | continuous days | date step != 1 day; sales day missing from calendar | error | hygiene.py:115-145 | planted | 0 (a missing day raises `KeyError` in `build_panel` first, see 3.2) |
| `sold_without_price` | master-data gap | units > 0 on a day whose week has no price | warning | hygiene.py:148-170 | planted | 0 |
| `price_outlier` | catch keying errors | store-week price > 3 x the item's median (median over stores of per-store medians, full history) | warning | hygiene.py:173-193 | planted | **79** |
| `weekly_reconcile` | aggregation integrity | weekly = sum of daily units | error | hygiene.py:196-215 | planted | 0; **tautological** in production: it recomputes the same `np.add.at` sum that produced the weekly array (build.py:63-64) |
| Pandera `SALES_WEEKLY` | layer contract | types; `state_id` in {CA,TX,WI}; `week_idx >= 1`; `units`, `unconstrained_units`, `stockout_days >= 0`; `price > 0` nullable; unique keys; `unconstrained >= units`; `promo_flag` implies `price_cut_flag`; `coerce=False`, `strict=False` | `ValueError`, run stops | schemas.py:8-39, build.py:130 | `test_layer1_end_to_end_contract` | passes |
| Pandera `PROMO_EVENTS` | promo records | types; `discount_pct` 0-90 nullable; `end >= start` | stops | schemas.py:57-68, promo_intake.py:270 | indirect | passes |
| Pandera `FORECASTS` | forecast contract | `h = target - origin` etc. | | schemas.py:41-55 | **defined but never called** (`grep validate(` finds only SALES_WEEKLY and PROMO_EVENTS) | n/a |
| Promo-feed checks | bad portal rows | duplicate row id; unknown retailer item; unknown region; dates outside calendar; end < start; price missing or <= 0; promo >= regular; discount > 90% | row rejected and logged; missing column stops the run | promo_feed.py:54-117 | `test_feed_checks_reject_each_defect_with_a_reason`, `test_feed_with_a_missing_column_stops_loudly` | 20 rejected (5 x 4 planted types) |
| Readiness checks (11) | modeling table fit for use | below | `make inspect` exits non-zero | data_inspection.py:54-137 | `test_readiness_checks_catch_broken_tables` | 11 of 11 pass |

### 6.2 The 11 inspection checks (`reports/data_inspection.json`, VERIFIED)

| # | Check | Rule | Found |
|---|---|---|---|
| 1 | complete_grid | rows = series x weeks | 1,339,572 = 4,836 x 277 |
| 2 | unique_keys | no duplicate item x state x week | 0 |
| 3 | no_missing_units | units and unconstrained never null | 0 |
| 4 | valid_units | whole, non-negative | 0 |
| 5 | weeks_continuous | no missing week; every week has calendar data | 0, 0 |
| 6 | price_consistent | price present iff `on_sale`; price > 0 | 0, 0 |
| 7 | no_sales_without_price | | 0 |
| 8 | no_sales_before_launch | units > 0 with `weeks_since_launch < 0` | 0 |
| 9 | repair_only_adds | unconstrained >= units | 0 |
| 10 | npi_flag_consistent | npi = 0 <= weeks_since_launch < 26 | 0 |
| 11 | promo_is_price_cut | | 0 |

These checks verify the processed table against its own construction rules. Checks 8-11 are true by construction and cannot fail unless the code changes. None of them checks the processed table against raw data.

### 6.3 The eight planted defect types (`reports/eval_results.json` "hygiene", VERIFIED)

Base: real M5 sample of 400 item-store series (`sample_bundle`, seed 42), 1,941 days. 3 defects planted per type; calendar gaps produce 2 issue keys per dropped day. TP = planted and detected; "new" = detected on the defective copy and not on the clean copy.

| Type | How planted (`eval_hygiene.py`) | Planted | Detected new | TP | FN | FP (new, not planted) | Recall | Precision | Pre-existing in clean |
|---|---|---|---|---|---|---|---|---|---|
| duplicate_key | append 3 copied sales rows | 3 | 3 | 3 | 0 | 0 | 100% | 100% | 0 |
| negative_units | flip sign of 3 positive cells | 3 | 3 | 3 | 0 | 0 | 100% | 100% | 0 |
| non_integer_units | add 0.5 to 3 positive cells | 3 | 3 | 3 | 0 | 0 | 100% | 100% | 0 |
| unknown_id | 3 rows with item `<cat>_9_9xx` | 3 | 3 | 3 | 0 | 0 | 100% | 100% | 0 |
| calendar_gap | drop 3 interior calendar days | 6 | 6 | 6 | 0 | 0 | 100% | 100% | 0 |
| sold_without_price | delete price of 3 sold store-weeks | 3 | 3 | 3 | 0 | 0 | 100% | 100% | 0 |
| price_outlier | multiply 3 prices by 10 | 3 | 3 | 3 | 0 | 0 | 100% | 100% | 0 |
| weekly_reconcile | add 3 units to 3 weekly cells | 3 | 3 | 3 | 0 | 0 | 100% | 100% | 0 |

**What this does not show.** Each check is tested only against the defect it was written for, at an easy magnitude (x10 price, +0.5 units), with n = 3. 100% recall here shows the checks are wired correctly. It is **not** evidence that real data-quality problems would be found: see the gaps below.

### 6.4 Gaps against the requested check list

| Requested check | Status | Evidence |
|---|---|---|
| Missing values (sales) | **MISSING, High (D3).** Probe on SYNTHETIC M5-shaped data: one `NaN` unit gives 0 hygiene issues, `build_layer1` passes, and the day enters the weekly total as 0 (`np.nan_to_num`, build.py:43) | VERIFIED |
| Duplicates (prices, crosswalk) | MISSING: resolved silently (`keep="last"`; `dict(zip())` in promo_feed.py:65). Probe: a duplicate price key raised only a coincidental `price_outlier` because the duplicate was x5 | VERIFIED |
| Unexpected data types | Raw: none (a text value in a day column fails at `to_numpy(dtype=float)` with an unhelpful error; ASSUMED). Processed: pandera `coerce=False` | VERIFIED (processed) |
| Negative or non-integer units | present | VERIFIED |
| Missing prices | treated as "not on sale"; only `sold_without_price` warns | VERIFIED |
| Invalid prices (<= 0) | **MISSING at raw level.** Probe: a zero store price passes; pandera checks only the state mean | VERIFIED |
| Price outliers | warning only | VERIFIED |
| Unknown item or store IDs | sales vs price master only; price rows for unknown items are dropped silently | VERIFIED |
| Calendar gaps | present | VERIFIED |
| Join cardinality | **MISSING**: no row-count assertions at any join | VERIFIED |
| Inconsistent historical totals | `weekly_reconcile` is tautological; **no store-to-state reconciliation in code**. This audit reconciled exactly (section 5) | VERIFIED |
| Unexpected categories | filtered silently by the adapter; check unreachable | VERIFIED |
| Empty inputs | **MISSING**. Probe: empty sales raises `IndexError` (not a `ContractViolation`) | VERIFIED |
| Incorrect crosswalks | unknown retailer item rejected; duplicate or many-to-one crosswalk entries not checked | VERIFIED |

---

## 7. Active products, zero sales and missing data

### 7.1 How each state is identified (VERIFIED)

| State | Implemented rule | Count | Reliable in M5? |
|---|---|---|---|
| On sale (store-day) | the store-week has a sell price (`panel.on_sale_day`, panel.py:34-40) | 25,051,124 on-sale store-days | M5 prices start at an item-store's first listing and never stop |
| On sale (item-state-week) | any store in the state has a price after assortment-gap removal (`_state_aggregate(price_eff, "any")`) | 1,038,290 of 1,339,572 | |
| Pre-launch | before the first price, so not on sale | 116 item-stores priced before their first sale (1,441 priced zero store-weeks); first sale never precedes first price; 16,004 start the same week | partly: M5 seems to start prices at first sale |
| Launch date | first week with units > 0 at item-state level, over the full history (build.py:104-107; arrays.py:65) | 2,760 series launch after week 1 | only the first **sale** is observed, not the listing date |
| True zero sales | on sale, units 0, not in a flagged run | 52,474 on-sale item-state-weeks with 0 units (5.2% of on-sale weeks, ≤ week 264: `zeros.share_on_sale` 5.17%) | indistinguishable from short unavailability |
| Suspected stockout | zero run of 7-28 on-sale days with `exp(-lambda L) < 0.01` (section 8) | 112,023 store runs, 1,509,472 days | inferred |
| Temporary unavailability or assortment gap | zero run > 28 days with `exp(-lambda L) < 0.01`: marked `inactive`, not imputed; store-weeks fully inside lose their price (build.py:86-92) | 40,333 runs, 3,570,573 store-days; 56,160 item-state-weeks lose `on_sale` | inferred; real long stockouts are mislabeled (A24, DOCUMENTED) |
| Discontinued | not modeled. Trailing zeros become an assortment gap if improbable | 241 item-stores with last sale >= 8 weeks before the end and still priced | cannot be identified |
| Intermittent | Syntetos-Boylan on the trailing 52 weeks at each origin (segment.py) | at week 264 on unconstrained units: smooth 4,209, erratic 128, intermittent 442, lumpy 57 | |
| Missing observation | none exist in M5; the code has no concept of one (D3) | 0 | |

### 7.2 Price availability as the activity indicator

It is used (`on_sale`). It is justified for **listing start**, since prices begin with the first sale in 99.3% of item-stores. It is **not** justified for **listing end**: M5 keeps prices after delisting (0 price gaps after first listing). The project replaces the missing end signal with the inferred assortment-gap rule (A24, DOCUMENTED). That rule uses **future observations**: the zero run's full length (section 12).

### 7.3 Future observations used for earlier activity status (VERIFIED)

- `inactive` (and so `price`, `on_sale`, `price_cut_flag`) at week t depends on how long the zero run continues after t. At origin week 264, 14,334 store-days before the origin are inactive under full history but not when the data is cut at the origin.
- `launch` = first sale over full history. At an origin before the first sale, the feature `weeks_since_launch = clip(T - launch, -1, 260)` is -1. That implicitly tells the model a launch will come, but such rows are excluded from training (`T - launch >= 8`, backtest.py:150-152). The scoring cohort also requires `target >= launch` (backtest.py:197): outcome side, acceptable, but it is a hindsight cohort definition.
- `npi` in `sales_weekly` is **left-censored**: the 2,076 series selling in week 1 are flagged NPI in weeks 1-26 although they existed before the data starts (63,584 NPI rows in weeks 1-26). The backtest recomputes NPI at each origin (backtest.py:215) and is unaffected; the `npi` column in `v_sales_weekly` is wrong for those weeks (D12).

### 7.4 What M5 cannot identify

True delisting date, store closures and closed days (Christmas: section 8.6), on-shelf availability, distribution changes, product transitions, and the difference between a real demand drop and an assortment change.

---

## 8. Stockout detection and demand imputation

### 8.1 Implemented equations (VERIFIED, `mfa/ingestion/unconstrain.py:40-85`)

For each item-store i, let S_i be its on-sale days in order, and v_i the units on those days (non-sale days are removed, so windows count **on-sale days**, not calendar days).

```
for every maximal run of zeros in v_i, starting at on-sale position s, of length L:
    skip if L < min_run_days (7)                                   line 67
    skip if s < min_hist = trailing_days // 2 (14)                 line 59, 67
    lo     = max(0, s - trailing_days)        trailing_days = 28   line 69
    lambda = sum(v_i[lo:s]) / (s - lo)                             line 70   [units per on-sale day]
    skip if lambda <= 0                                            line 71
    P      = exp(-lambda * L)                                      line 73
    if P < p_threshold (0.01):
        if L > max_run_days (28): inactive[days] = True; not imputed      lines 76-79
        else: unconstrained[days] = lambda; flagged[days] = True          lines 80-82
weekly: unconstrained_units = max(sum of store unconstrained, units); stockout_days = sum of flagged days   build.py:93-98, 120-121
```

Parameters: `config/settings.yaml: false_zero` (`min_run_days 7, trailing_days 28, p_threshold 0.01, max_run_days 28`).

| Question | Answer (VERIFIED from code unless noted) |
|---|---|
| Lookback | the 28 **on-sale** days before the run (fewer near series start, minimum 14) |
| lambda | **mean daily units**, zeros included: an expected unit-sales rate in units per day, **not** a probability. A5 says "lambda = trailing 28-day mean" (DOCUMENTED, consistent). CLAUDE.md section 4 says "trailing 28-day non-zero rate lambda" (**CONFLICTING** wording) |
| Distribution | daily units ~ Poisson(lambda), independent days: P(0 units on a day) = e^(-lambda); P(L consecutive zero days) = e^(-lambda L) |
| How L is set | the **full** observed zero run, including days after any forecast origin |
| Minimum history | 14 on-sale days before the run |
| Threshold | P < 0.01 means lambda x L > 4.605: for L = 7, lambda > 0.658/day; for L = 28, lambda > 0.164/day |
| Intermittent protection | only through P: a slow item needs a long run. No segment-specific rule |
| Imputed quantity | lambda units on every flagged day (the trailing mean) |
| Weekends, promotions, seasonality | **not treated**: same lambda for every weekday (flags are spread evenly over weekdays: 211,538-217,987 per weekday), no seasonal or promotion adjustment, no holiday or closure calendar |
| Overlapping runs | runs are maximal and disjoint by construction; no overlap |
| Future dependence | **yes**: L uses days after the origin; runs at the data end are censored (344 imputed runs end at a series' last on-sale day) |
| Original units | preserved (`units` untouched; imputation only in `unconstrained_units`) |

### 8.2 Is `exp(-lambda L)` valid? Occurrence vs rate

- **Expected daily units** mu = E[units per day] (what the code calls lambda).
- **Sale-occurrence probability** p = P(units > 0 on a day).
- **Conditional size** m = E[units | units > 0], so mu = p x m.

Under Poisson, p = 1 - e^(-mu), so (1 - p)^L = e^(-mu L): the two forms agree. Retail POS is **over-dispersed**: units come in clumps (multi-unit baskets). Then p < 1 - e^(-mu), and the rate form understates how likely a long zero run is. It flags more runs as improbable than the data support. The occurrence form P = (1 - p_hat)^L, with p_hat the share of non-zero days in the same window, avoids assuming Poisson sizes (it still assumes independent days).

**Measured on the full in-scope panel** (VERIFIED, `analysis.json` `fz_formula`; every candidate run: L >= 7, s >= 14, lambda > 0):

| | Count |
|---|---|
| Candidate runs | 531,963 |
| Improbable under the rate form (implemented) | 152,356 (112,023 imputed, 40,333 inactive) |
| Improbable under the occurrence form | 129,338 |
| Both | 121,069 |
| Rate form only | 31,287 |
| Occurrence form only | 8,269 (items selling exactly 1 unit on most days) |
| **Imputed runs not supported by the occurrence form** | **29,218 of 112,023 (26.1%)**: 361,882 days, **181,741 units (16.2% of imputed units)** |
| Median over imputed runs | lambda 0.607 units/day; p_hat 0.393; conditional size m = 1.50 units |

The rate form is internally consistent with its stated Poisson assumption (A5), but the data violate that assumption (m = 1.5, not the ~1.3 Poisson implies at mu = 0.6). Classification: the formula matches its documentation, but the assumption is **not supported by the data** (D4).

### 8.3 Worked examples (VERIFIED; daily store data, windows in on-sale days; recompute by hand from the window units)

| # | Item, store | Run (L) | 28-day window units (sum, non-zero days) | lambda = sum/28 | P_rate = e^(-lambda L) | p_hat | P_occ = (1-p_hat)^L | Result | Imputed |
|---|---|---|---|---|---|---|---|---|---|
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | | | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | | | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | | | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | | | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | | | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | | | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | | | | | | |

*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*

Example 1 starts on **Christmas Day**. Example 6 shows a 34-day "assortment gap" for an item that sells again the next day: an inferred delisting that may be a long stockout.

### 8.4 Portfolio effect (VERIFIED)

112,023 imputed runs (length 7-28; median 12), 1,509,472 flagged store-days = **6.0% of on-sale store-days**. lambda: median 0.607, 79% of runs below 1 unit/day. +1,121,661 units = **+5.35%** of POS. 250,021 of 1,038,290 on-sale item-state-weeks (24.1%) contain at least one flagged day.

### 8.5 Treatment of the run at the end of the data

Runs reaching the last on-sale day are scored on their observed (truncated) length: 344 imputed (2,760 units) and 357 inactive. The two dropped days (d_1940-1941) still count toward run length, although their units never enter the weekly table.

### 8.6 Store closures (VERIFIED)

On Dec 25 of every year, all of M5 (3 categories, 10 stores) sold 11-20 units in total: the stores are closed. The detector treats the closure as a zero-sales day. 5,338 imputed runs contain a Christmas day; **371 runs reach the 7-day minimum only because of it**. Imputation adds lambda units on a day the store was closed: 50,767 units are imputed on runs that contain a Christmas day (D8).

---

## 9. Stockout validation experiment (the reported 96.7% recall)

### 9.1 Design as implemented (VERIFIED, `mfa/model_validation/eval_hygiene.py:193-245`, called from `run_all.py:58-90`)

| Element | Value |
|---|---|
| Data | real M5 sample of **400 item-store series** (`sample_bundle(..., 400, seed=42)`, run_all.py:66-67) |
| Eligible series | store-level on-sale mean >= **2.0 units/day**: **42 of 400** (10.5%). In the full portfolio, 8.7% of item-stores meet this (median rate of eligible series 2.65, max 9.33) |
| Seed | `settings.seed` = 42 (`np.random.default_rng(42)`) |
| Masks | 200 attempts; 17 rejected (overlap with an earlier mask, or a window that already sold 0); **183 masked runs on 42 series, 2,593 masked days** |
| Length | uniform integer 7-21 on-sale days (distribution in `analysis2.json` `masking.L_counts`: 7-21 each 7-18 times) |
| Position | uniformly after the first 28 on-sale days |
| Segments | HOUSEHOLD 114, HOBBIES 69 masks; TX 82, CA 79, WI 22 |
| Ground truth | the real units on the masked days (sum 9,870); masking = setting real sales to 0 |
| Scoring unit | **day** (TP/FP/FN) and **run** (a masked run counts as detected if >= 50% of its days are flagged) |

### 9.2 Results (VERIFIED by re-running the same code path in memory; identical to the stored values where stored)

| Metric | Value |
|---|---|
| TP days | 2,495 |
| FP days (newly flagged, not masked) | 117 |
| FN days | 98 |
| TN days (on-sale, not masked, not newly flagged) | 615,775 |
| Day recall | 2,495 / 2,593 = **96.2%** |
| Day precision, as **reported** | 97.2% = 2,495 / 2,566. **Inconsistent**: the numerator includes 46 masked days already flagged on the clean data; the denominator counts only new flags |
| Day precision, consistent | 2,495 / (2,495 + 117) = **95.5%** (or 2,449 / 2,566 = 95.4% on new flags only) |
| Day F1 | 95.9% |
| Run recall | 177 / 183 = **96.7%** |
| Masked days classified inactive (masked run merged with natural zeros past 28 days) | 82 |
| Imputation WAPE (detector + lambda) | **67.9%**; MAE 2.58 units/day; bias -4.3% |
| No correction | WAPE 100%; MAE 3.81 |
| Oracle trailing-28-day mean (every masked day known) | 67.3% |
| Oracle trailing-7-day mean | 68.2% |
| Same day last year | 99.4% |

### 9.3 Supplementary audit check (not a project result; seed 7; same detector and sample; 182-272 masks per band)

| Store-level rate band (units/day) | Series in sample | Run recall | Day precision | Natural flags on clean data (share of on-sale days) |
|---|---|---|---|---|
| < 0.25 | 144 | **23.6%** | 74.3% | 5.4% |
| 0.25-0.5 | 95 | 62.2% | 86.9% | 8.5% |
| 0.5-1.0 | 78 | 84.4% | 93.6% | 6.0% |
| 1.0-2.0 | 41 | 89.3% | 95.9% | 4.8% |
| >= 2.0 | 42 | 94.9% | 98.6% | 3.5% |

### 9.4 Assessment

- **Selection bias.** The reported test uses only the fastest ~9-10% of series, where long zero runs are rare and easy to see. The headline does not describe the portfolio: on slow series, recall falls to 24-62%.
- **Unrealistic masks.** Masks are placed uniformly in time, end abruptly, and replace real sales with zeros. Real stockouts cluster around promotions and peaks, and often start with partial-availability days.
- **Imputation baseline.** The method's WAPE (67.9%) almost equals an oracle that knows every masked day (67.3%). The number mostly measures how well a trailing mean predicts the masked sales, not the value of detection.
- **What it validates.** Masking real sales shows that the detector finds **artificial** zero runs in fast series. It cannot show how many of the 112,023 flagged historical runs are genuine stockouts, because M5 has no availability data. Those flags have **no ground truth** (A5, DOCUMENTED).
- **Run criterion.** ">= 50% of days flagged" counts partly detected runs as detected; day-level numbers are the more conservative view.

---

## 10. Price features and promotion definitions

### 10.1 Construction (VERIFIED)

| Element | Implementation |
|---|---|
| State price | mean of store prices that exist that week, after assortment-gap removal (`_state_aggregate(price_eff, "mean")`, build.py:99) |
| Reference price | `reference_price(price, 8)`: max of the 8 prior weeks' state prices, current week excluded, NaN ignored; NaN if all 8 are NaN (promo.py:49-58) |
| Price cut | `price_t < 0.90 x ref_t`, both finite (promo.py:61-68) |
| Episode | maximal run of consecutive cut weeks k..j (promo.py:89-91) |
| Recovery test | `max(finite prices in weeks j+1 .. j+2) >= 0.95 x ref_k` (promo.py:92-94) |
| Resolution | `resolved = j + 2 <= last` (promo.py:95) |
| Label | promotion if returned **or not yet resolved**; otherwise markdown (promo.py:96-97) |

### 10.2 The three concepts as built

| Concept (ADR-011 am. 1) | Column today | Formula | Business meaning | Earliest availability | Permitted uses (design) | As-built gap |
|---|---|---|---|---|---|---|
| `price_cut_observed` | `sales_weekly.price_cut_flag` | price_t < 0.90 x max(price_{t-8..t-1}) | any >= 10% cut vs the recent regular price: TPRs **and** markdowns | end of week t | features from the next origin; scoring slice | not used directly as a feature; `cur_ratio` = price_T / max(price_{T-7..T}) carries the same information (build.py:120-122) |
| `promo_confirmed_historical` | `sales_weekly.promo_flag` (hindsight); `promo_as_of()` / `promo_asof` table (as-of) | episode whose price returns to >= 95% of ref_k within 2 weeks **after the episode's last cut week** | promotion **proxy** inferred from prices | end of week j+2 (or the first recovery week) | scoring slice; feature only where confirmed by the origin | as-of logic labels **unresolved** cuts as promotions (provisional), so no separate "confirmed" status exists yet |
| `promo_planned` | `promo_events` with `known_from_idx` | calendar row or verified email record | promotion announced in advance | `known_from_idx` (publish week or email week); usable when `known_from_idx - 1 <= T` (backtest.py:116) | signal-adjusted forecast; planner proxy (I2) | publication dates SYNTHETIC (A31) |

### 10.3 Ambiguity A vs B, resolved: the code implements **B** (VERIFIED)

`after = price[i, j + 1 : min(j + 1 + return_weeks, last + 1)]` (promo.py:92): the 2-week recovery window starts **after the episode ends** (week j, the last consecutive cut week), and the test compares with the reference at the episode's **first** week (`ref[i, k]`). `feed_gen.price_cut_episodes` (feed_gen.py:61-64) and `email_gen.promo_episodes` use the same episode definition. ADR-011 and plan v2 section 3a say "within the 2 following weeks", which reads naturally as A; the wording should say "within 2 weeks after the last cut week" (CONFLICTING wording, no numeric conflict).

### 10.4 Edge cases (VERIFIED)

| Case | Behavior |
|---|---|
| Multiple consecutive decreases | one episode while price stays < 0.90 x the rolling reference; depth measured at the first week |
| Long discounts | the reference is a rolling 8-week max, so after 8 weeks at the same low price the reference equals the cut price and the flag switches off: **episodes are capped at about 8 weeks** unless the price keeps falling. 297 episodes last exactly 8 weeks; 38 last 9-18 weeks (further drops) |
| Permanent markdowns | flagged as cuts for up to ~8 weeks (`test_lasting_markdown_is_not_a_promotion`), then classified markdown (no recovery) |
| Repeated reductions | each new crossing starts a new episode; recovery is judged against each episode's own `ref_k` |
| Missing price after an episode | NaN prices are dropped from the recovery window. With none finite and the window over: **markdown** in `temporary_promo_flags`, but **censored** in `feed_gen` (section 10.5) |
| Zero prices | none in M5 (min $0.01); no rule |
| Censored at data end | as-of logic: unresolved episodes count as promotions. Applied to full history, **17 episodes (34 weeks) at the end of the data are labeled promotions in the hindsight `promo_flag`** although their outcome is unknown |
| Price aggregation across stores | state mean; section 10.6 |
| Store-specific vs state promotions | not distinguished |

### 10.5 Reconciling 2,677 = 1,980 + 560 + 137 (VERIFIED; CONFLICTING description)

`data/signals/feeds/feed_key.json` comes from `feed_gen.price_cut_episodes()`. Re-running that function on the current `sales_weekly` reproduces it exactly: 2,677 episodes, 1,980 temporary, 560 markdowns, 137 censored. This audit's independent episode scan agrees.

| Class | feed_gen | `temporary_promo_flags` (hindsight label) | Why they differ |
|---|---|---|---|
| Temporary | 1,980 | 1,980 promotion | same rule |
| Markdown | 560 | 680 markdown | |
| "Censored" | 137 | 120 counted as markdown + 17 counted as **promotion** | feed_gen calls an episode censored when the 2 weeks after it have **no finite price**. That happens for **120 episodes mid-data** (the item loses its price: assortment gap or listing end) and **17 at the data end** |

Handbook A4/A28 and the Phase 0 register describe the 137 as "too close to the data end to tell" (**CONFLICTING**: true for 17 of 137). The two modules classify the same 120 episodes differently (D6).

Episode lengths: 1 week 1,571; 2 weeks 346; 3: 147; 4: 86; 5: 33; 6: 53; 7: 106; 8: 297; 9+: 38. Median length: temporary 1, markdown 8. Median depth: temporary 16.6%, markdown 13.1%.

**The 44.5% "original promotion precision"** (VERIFIED). Weeks inside temporary episodes / all `price_cut_flag` weeks = **3,132 / 7,036 = 44.51%** (all 277 weeks). For comparison, the hindsight `promo_flag` share is 3,166 / 7,036 = 45.0%: it adds the 34 weeks of the 17 unresolved end-of-data episodes. On weeks <= 264 it is 3,051 / 6,805 = 44.8%. The precision is measured against a **price-based proxy**, not authoritative promotion records.

Related claims, VERIFIED from `reports/data_inspection.json` (weeks <= 264): 60.0% of price-cut weeks have a price no lower than the prior week; price-cut weeks have median series lift 0.809 (-19.1%); promotion weeks 0.892 (-10.8%, 1,008 series).

### 10.6 Store-level vs state-level cuts (VERIFIED)

| Measure | Count |
|---|---|
| Store-level cut weeks (same rule on store prices) | 21,109 |
| Item-state-weeks with at least one store cutting | 14,615 |
| ... of which no state-level cut | **7,839 (53.6%)** |
| State-level cut weeks | 7,036 |
| ... where every priced store cut | 1,257 |
| ... with no store-level cut at all (mean shifted by which stores have a price) | 260 |

State averaging hides more than half of store-level price cuts and creates a few artificial ones. TX HOUSEHOLD holds 1,729 of the 3,166 promotion weeks (54.6%).

**Temporary price reductions are inferred from prices. They are a promotion proxy, not confirmed commercial promotions** (ADR-011 amendment 1, DOCUMENTED; this audit treats them that way throughout).

---

## 11. Promotion calendar and email data

| Topic | Implementation (VERIFIED) |
|---|---|
| Selecting real price reductions | Calendar: every `temporary` episode from `price_cut_episodes()` over the **full** `sales_weekly` (weeks 1-277, including frozen weeks), one row per item x state (feed_gen.py:113-127). Emails: `email_gen.promo_episodes()` per split window, ranked by revenue, grouped across states with the same item, start and end (email_gen.py:72-123) |
| Answer keys | written by `email_gen.generate`, before extraction (`answer_key.jsonl`). Calendar key `feed_key.json` written before reconciliation (feed_gen.py:269-283) |
| Publication dates | calendar: `start - 8 weeks` (`publish_lead_weeks`, feed_gen.py:207-209). Email: `week_start[start - lead]` + 0-4 days, `lead` uniform 1-3 weeks (email_gen.py:218-221). Cycle emails sent after the as-of week are **moved back** to the as-of week end (promo_intake.py:88-94) |
| Staleness planted | only for promos that a dev or cycle email covers: 25% dates shifted +1 week, 25% removed, 50% of revisions keep the draft discount, `cancel_setup` rows added (feed_gen.py:135-196). Seed 44. Planted: moved 25, missing 27, stale discount 4, cancelled later 6 |
| Cancellations and revisions | email tags `revision` (draft then final discount), `cancellation`, `cancel_setup` (dev: 8, 3, 3; cycle: 5, 3, 3) |
| Incorrect information | 20 planted calendar defects (unknown retailer item, end < start, promo price >= regular, duplicate row: 5 each), all rejected by the adapter. Emails: typos (13 dev), prompt injection (6 dev), irrelevant (12 dev) |
| Duplicate prevention | calendar keyed by (item, state, start) in a dict; planted duplicate rows rejected by `promo_id`. `promo_events` holds 38 rows duplicated on (item, state, start, known_from, source) (not analyzed further: revisions and splits) |
| Retailer item mapping | `RI-100001..` assigned to sorted item ids, 1:1 (1,612 rows, 0 duplicates); feed rows mapped by `dict(zip())` |
| Regional promotions | calendar rows are per state; the region column (TX 1,429, WI 341, CA 205 rows) passes through `region_map` |
| Inbox separation | `split_ranges` (promo_intake.py:62-71): dev = promo starts weeks 217-264 (warm-up start + 2 to dev end + 1); cycle = 265-272; test = 265-277. Seeds dev 11, cycle 22, test 33; sizes 120 / 40 / 80 |

### Future information in the synthetic generation (VERIFIED)

1. **Selection on the outcome.** The calendar lists only cuts whose price **later recovered**: that is what "temporary" means here. Every listed promotion happened. This is the hindsight caveat of A31 / plan v2 6.1 (DOCUMENTED).
2. **Frozen-week facts in development-time data.** 61 calendar rows start in weeks >= 265; 46 of them are known by week 264 and are **visible in `v_promo` at the development as-of week**. 11 rows start in weeks 263-264, and their "temporary" status depends on prices in weeks 265-266.
3. **The cycle inbox overlaps the frozen test window.** Cycle promos start in weeks 265-272, the same weeks as the test inbox (265-277), built from the same real episodes with different seeds and wording. Not used for any development decision found in code; noted for the independent-validation discussion.
4. **Effect on the baseline and features.** The statistical forecast uses no promo record (`statistical_known`, build.py:189-191; `test_statistical_forecast_has_no_future_promo_knowledge`). LightGBM training rows use `promo_as_of(arr, rule, T0)` (backtest.py:136-138), not the calendar. The calendar and emails enter only the signal-adjusted forecast and the planner proxy (`k_promo`, backtest.py:228-231, information set I2). Synthetic hindsight therefore does not reach the statistical champion's features (VERIFIED), but it does reach the planner proxy and the "+ signals" arms.

---

## 12. Leakage and as-of information audit

### 12.1 Retrospective transformations applied to the full history before any origin split (VERIFIED)

| Transformation | Uses data after week t? | Feeds |
|---|---|---|
| Stockout detection and imputation (`unconstrained_units`, `stockout_days`) | **Yes**: full run length L | target `y` (training labels, scoring), all lag and rolling features (`lag0-3`, `m4..m52`, `sd13`, `zero13`, `ly_*`, `growth`), `stockout_last`, segmentation, ABC revenue, agent views |
| Assortment gap (`inactive` to price NaN) | **Yes**: run length > 28 | `price`, `on_sale`, `price_cut_flag`, reference price, `cur_ratio`, `log_ref_price`, training mask `ok`, scoring cohort, views |
| Hindsight `promo_flag` | **Yes**: recovery up to 2 weeks after the episode | stored; scoring slice; **current agent views**; default of `realized_known` when `promo_flags=None` (build.py:175) |
| Launch, `weeks_since_launch`, `npi` | first sale over full history | NPI segment, `weeks_since_launch` feature (clipped at -1), scoring cohort |
| Price-outlier median | full history | warning only |
| Synthetic calendar and emails | full history including frozen weeks | `promo_events` (section 11) |

### 12.2 Does changing data after an origin change what is available at that origin? Yes (VERIFIED)

Method: re-run `detect_false_zeros` on data cut at the end of the origin week and compare with the stored full-history result for the same days.

| Origin | Store-days whose stockout flag differs | Store-days inactive in full history but not as-of | Item-state-weeks whose `unconstrained_units` changes | ... in the 8 weeks before the origin | Series affected | Units changed (abs) |
|---|---|---|---|---|---|---|
| week 231 (first dev block, position 230) | 7,364 (3,650 full-only, 3,714 as-of-only) | 14,680 | 1,233 | 1,233 | 667 | 3,787 |
| week 264 (dev end, view as-of) | 6,612 (3,646 / 2,966) | 14,334 | 1,106 | 1,106 | 645 | 3,369 |

Every change falls in the last 8 weeks before the origin: exactly the weeks that drive `lag0-lag3`, `m4`, `m8` and `stockout_last`. Small in total units, but it violates OS-1, and it reaches the training label of the newest rows in every retrain block.

Promotion flags: as-of flags never depend on later prices (`test_as_of_flags_never_depend_on_later_prices`, VERIFIED). But in the **current database**, the agent views show the hindsight flag (section 12.4).

### 12.3 Information availability by item

| Item | Earliest legitimate availability | As built | Label |
|---|---|---|---|
| Raw sales | end of the day / week | lags use positions <= T | VERIFIED safe |
| Observed prices | end of the week | `price[:, T]`, ref over T-7..T | safe, except the inactive edit (12.1) |
| Price-cut features | end of the week | via `cur_ratio`; flag column not a feature | safe, except via inactive |
| Confirmed historical promotions | recovery week | as-of in training and cycle; hindsight in stored table and current views | **FAIL in current views** |
| Planned promotion records | `known_from` | `known_from_idx - 1 <= T` | VERIFIED safe (timing SYNTHETIC) |
| Stockout detection and imputation | needs L, so not knowable until the run ends | full history | **FAIL** |
| Launch dates | first sale | full history, clipped | low risk |
| Active-product status | needs run length | full history | **FAIL** |
| Demand segmentation | trailing 52 weeks at the origin | `segment_at(arr, T, ...)` on `y` | inherits the stockout leak |
| Rolling features | <= T | `_wmean(C, T, k)` | inherits the stockout leak |
| Agent views | as-of week | rows cut at <= 264; content from full history | **FAIL** (promo_flag, unconstrained, on_sale) |

### 12.4 Origin-safe tests OS-1..OS-7

| Test | Required behavior | Existing implementation | Existing tests | Missing | Failure modes observed | Recommended correction |
|---|---|---|---|---|---|---|
| OS-1 Perturbation | features at T identical when data after T changes | promo as-of: yes. Stockout, inactive: **no** | `test_as_of_flags_never_depend_on_later_prices` (promo only) | a whole-matrix perturbation test (change or remove all data after T; compare `origin_rows`, `training_matrix`, segmentation, views) | **fails**: 1,106 item-state-weeks at T = 263 | compute stockout and inactive labels as of each origin (truncate at T, or a causal online rule), or freeze per-origin snapshots; then add the perturbation test |
| OS-2 Confirmation availability | `promo_confirmed_historical` unavailable before the recovery week; "markdown" not before t+2 | as-of logic never shows "markdown" before `j + 2 <= last` (promo.py:95). There is no "confirmed" status: unresolved cuts are labeled promotions | `test_unresolved_cut_counts_as_promotion_at_as_of` asserts the provisional label | a 3-state status (unconfirmed / confirmed / markdown) and tests at each week of the window | the current views show "markdown" (hindsight False) for 101 cuts before it was knowable | split the columns as ADR-011 am. 1 says; test each state's availability |
| OS-3 Planned records | not usable before `known_from`, including revisions and cancellations | `build_known` (backtest.py:94-124); `governing_records` in reconciliation | `test_signal_used_only_from_known_from_week`, `test_cancel_removes_promo_and_latest_revision_wins`, `test_calendar_row_published_after_the_email_is_not_matched`, `test_email_moving_a_promo_..._only_from_its_arrival` | a multi-origin test that a later cancel or revision does not change earlier origins | none observed | add the multi-origin test |
| OS-4 Hindsight label isolation | base `promo_flag` used only in scoring and history reports | training: as-of (backtest.py:136); cycle replaces `arr.promo` (cycle.py:103). **But** `build_arrays` loads hindsight into `arr.promo` by default; `realized_known` falls back to it (build.py:175); views use it when `promo_asof` is absent | none asserting isolation | a test that feature matrices, cycle inputs and every view are unchanged when the base `promo_flag` column is scrambled | **fails in the current database** (views) | rename the base column (`promo_confirmed_hindsight`); never load it into `WeeklyArrays.promo`; make views require an as-of table |
| OS-5 Governed views at as-of T | no actuals after T; no status not known at T | row filter <= `as_of_week_idx`; `promo_asof` join when present | `test_views_show_promo_as_known_at_as_of` | a test on a database built by `make data` (not a hand-made table); checks on `unconstrained_units`, `on_sale`, `stockout_days`, `npi` | **fails**: hindsight promo (101 weeks), full-history stockout and inactive content, left-censored `npi` | build view content as of T; fail closed if `promo_asof` is missing |
| OS-6 Statistical price input | last price observed at T | `statistical_known` gives ratio 1, no promo; `cur_ratio`, `log_ref_price` from <= T | `test_statistical_forecast_has_no_future_promo_knowledge` | test that `price[:, T]` is unchanged when post-T data changes | `price_eff` at T can be NaN only because of a future-length zero run | fix with OS-1 |
| OS-7 Slice labeling | every scoring slice names its promotion concept | `promo_target = arr.promo` (hindsight) in backtest.py:206; slice names "promo" | none | label and test | MISSING | name slices by concept (`price_cut_observed` / `promo_confirmed_historical` / `promo_planned`) |

---

## 13. Reproducibility and run manifests

### 13.1 Manifest generation paths (VERIFIED)

There is a single writer, `mfa/run.py:49-65` (`write_manifest`). It is called by:
- `step_data`: pipeline.py:107 (adds `input_hashes`, `summary`);
- `step_backtest`: pipeline.py:266 (adds `summary`);
- `cmd_eval` / `cmd_eval_final`: cli.py (adds `mode`);
- `run_cycle`: cycle.py (adds `summary`).

Run folders are created by `new_run` (run.py:39-46) **before** work starts.

### 13.2 Required fields (plan v2 section 10) vs implementation

| # | Field | Status | Source | Example value | Missing behavior | Required change |
|---|---|---|---|---|---|---|
| 1 | Run ID | Implemented | `new_run`: `<kind>-<UTC second>` | `data-20261221T002601Z` | second resolution with `mkdir(exist_ok=True)`: two runs in the same second share a folder | add a random suffix; fail if the folder exists |
| 2 | Git revision + dirty status, separate fields | **Partial** | `git_commit()`: `rev-parse --short` + `-dirty` suffix | `bfc475e-dirty` | one concatenated string; no list of dirty files; no refusal for release runs | fields `git_revision`, `git_dirty` (bool), `dirty_paths`; a `--release` mode that refuses a dirty tree |
| 3 | SHA-256 of every raw input | **Partial**: data runs only | `file_hash` (first 16 hex) | `4b4a47c44c38380d` | backtest, eval and cycle runs record none; promo feed, crosswalk and inboxes are never hashed; 64-bit truncation | full SHA-256 of every file read, in every run kind |
| 4 | SHA-256 of every processed table read | **Missing** | | | no evidence links a backtest to the database it read (only timestamps: data 19:26, backtest 19:27-19:34) | deterministic logical table hash (13.3) for each table read |
| 5 | Configuration hash | Implemented | `Config.hash()`: SHA-256 of `model_dump_json` of the parsed config | `eefd9e2c9a08924c` | hashes the parsed object, not the YAML files: code defaults changing the parsed config change the hash; comments do not | keep; also hash the raw YAML files |
| 6 | Eval-plan hash and version label (v1 and v2) | **Partial** | `file_hash(docs/MFA_Evaluation_Plan_PreRegistered.md)` | `38780d24890095ce` (v1.7) | v2 plan not hashed; no version label | hash both plans and record their version strings |
| 7 | Environment: Python, `uv.lock` hash, OS, architecture | **Missing** | | | | `sys.version`, `platform.platform()`, `platform.machine()`, SHA-256 of `uv.lock`, key package versions |
| 8 | Random seeds | **Partial** | `settings.seed` | `42` | feed seed 44, inbox seeds 11/22/33, masking and sampling seeds not recorded | record every seed actually used |
| 9 | Model IDs and prompt versions | Implemented (always) | `settings.llm` | `claude-haiku-5-5`, signal `v1` | written even for runs that call no LLM (misleading in data runs) | record only when used, with the actual model returned |

Additional findings:
- `runs/eval-20261221T003443Z/` is an empty folder from the interrupted `make eval`: no manifest and no status marker distinguish a failed run from a running one (VERIFIED).
- 3 of 9 fields are complete; NFR-7 is not met.

### 13.3 Deterministic table hashing (recommendation)

- **Row order:** sort by the declared key (`item_id`, `state_id`, `week_idx`), with a stable sort and full-row tie-break.
- **Column order:** a fixed declared order (or sorted names); include the schema (name:type list) in the hash.
- **Nulls:** one explicit token, distinct from empty string and from `NaN`-as-value. Choose and document whether float NaN and NULL are the same.
- **Types:** hash a canonical type name (int64, float64, bool, string, timestamp[ns, UTC]) to catch silent type drift.
- **Floats:** either exact IEEE-754 bytes (right for "same code, same machine") or values rounded to a fixed precision (e.g. 9 decimals) for cross-platform comparison. Record which; never `str(float)`.
- **Encoding:** UTF-8, and a fixed timezone for timestamps.

This audit hashed all five data-step tables this way (sorted columns and rows; floats rounded to 9 decimals). Stored and rebuilt tables gave identical hashes: `sales_weekly` 6f6c02651ec2326d, `calendar_weekly` 73b456286a12c242, `item_master` 051fae8d3cacd87e, `hygiene_issues` db91a8d45cbe6940, `false_zero_runs` b71602b20199da92.

**Byte-identical files vs identical logical content.** A DuckDB file's bytes depend on block layout, write order, version and free space, so two correct builds can differ byte-for-byte. F1's acceptance text says "byte-identically". Logical content identity is the achievable and meaningful target. The Phase 0 RTM row for F1 ("5 of 5 tables identical") is now **VERIFIED as logical identity**. Byte identity of the database file was not tested and should not be claimed.

### 13.4 Atomic writes, interruptions, stale artifacts (VERIFIED)

| Write | Atomic? |
|---|---|
| `mfa.duckdb` by `make data` | yes (temp file + `os.replace`, pipeline.py:66-94) |
| `promo_events` and two other tables by `make signals` | **no**: in place, three statements, no transaction (promo_intake.py:279-284) |
| `manifest.json`, `signals_summary.json`, `data_inspection.json` | **no** (`write_text`) |
| `data_summary.json`, backtest pickles, inspection report | yes (temp + replace) |

Interrupted runs leave folders without manifests. `make data` deletes later-stage tables (D9). Stale or absent: `promo_asof`, cycle tables, `planner_decisions`, `v_forecast`, `v_exceptions`; dev validation report and cycle outputs (Phase 0 register B, DOCUMENTED).

---

## 14. Business reconciliation and materiality

### 14.1 Units by category and state, all 277 weeks (VERIFIED)

| Category | State | POS units | Unconstrained | Imputed | Imputed % | On-sale item-state-weeks | Weeks with a stockout day | Share | Stockout store-days | Price-cut weeks | Promotion weeks | NPI rows |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| HOBBIES | CA | 3,090,372 | 3,270,932 | 180,560 | 5.84% | 124,560 | 36,585 | 29.4% | 228,599 | 597 | 128 | 14,690 |
| HOBBIES | TX | 1,621,147 | 1,750,707 | 129,560 | 7.99% | 122,654 | 31,969 | 26.1% | 191,238 | 792 | 359 | 14,690 |
| HOBBIES | WI | 1,518,524 | 1,628,497 | 109,973 | 7.24% | 122,819 | 29,013 | 23.6% | 173,365 | 649 | 226 | 14,690 |
| HOUSEHOLD | CA | 6,553,194 | 6,853,551 | 300,357 | 4.58% | 226,551 | 59,832 | 26.4% | 369,713 | 1,854 | 355 | 27,222 |
| HOUSEHOLD | TX | 4,424,990 | 4,633,441 | 208,451 | 4.71% | 220,392 | 48,043 | 21.8% | 283,415 | 2,213 | 1,729 | 27,222 |
| HOUSEHOLD | WI | 3,760,229 | 3,952,991 | 192,762 | 5.13% | 221,314 | 44,579 | 20.1% | 263,142 | 931 | 369 | 27,222 |
| **Total** | | **20,968,456** | **22,090,117** | **1,121,661** | **5.35%** | **1,038,290** | **250,021** | **24.1%** | **1,509,472** | **7,036 (0.68%)** | **3,166 (0.30%)** | **125,736** |

| Period | POS units | Unconstrained | Change |
|---|---|---|---|
| Weeks 1-264 (history) | 19,694,002 | 20,758,632 | +5.41% |
| Weeks 265-277 (frozen) | 1,274,454 | 1,331,485 | +4.47% |

| Reconciliation item | Units |
|---|---|
| Raw POS, all 1,941 days, in scope | 21,004,746 |
| Excluded: 2 partial-week days | 36,290 |
| "Cleaned" POS (`units`) | 20,968,456 (no unit is changed by cleaning) |
| Imputed | +1,121,661 |
| Estimated unconstrained demand | 22,090,117 |
| Units in assortment-gap weeks (removed from on-sale) | 0 (by construction those weeks sold nothing) |

NPI: 2,760 series launch after week 1; 125,736 NPI rows, of which 63,584 in weeks 1-26 include left-censored series (section 7.3).

### 14.2 Does preparation change the planning problem?

- **Level.** +5.35% overall, but uneven: HOBBIES TX +8.0% vs HOUSEHOLD CA +4.6%. The secondary target (and today's **training** target, `y = unconstrained_units`, arrays.py:63) is inflated most for slow, lumpy categories.
- **Direction of bias.** The rate-form detector over-flags slow, over-dispersed series (section 8.2: 16.2% of imputed units unsupported by the occurrence form), and imputes on Christmas closures (50,767 units on runs containing Dec 25). Both raise estimated demand. Long real stockouts (> 28 days) are not imputed (A24), which lowers it. The net bias cannot be measured without availability data.
- **Coverage.** 24.1% of on-sale item-state-weeks contain an imputed day. A model trained on `unconstrained_units` learns partly from the detector's own estimate. Plan v2 makes POS the primary **evaluation** target (section 3), but training still uses the imputed series: a design choice to confirm in Phase 2.
- **Promotions.** At 0.30% of on-sale weeks, and with state averaging hiding 54% of store-level cuts, promotion effects are a minor part of this dataset's planning problem (consistent with ADR-011's finding of ~0.97x promo-week lift, DOCUMENTED).

---

## 15. Defect register, traceability and assessment

### 15.1 Unresolved defects

| ID | Severity | Finding | Evidence | Label | Recommended change |
|---|---|---|---|---|---|
| D1 | **High** | Stockout imputation and the assortment-gap rule use the full zero-run length, so `unconstrained_units`, `stockout_days`, `price`, `on_sale` and `price_cut_flag` before an origin depend on later data | 12.2: 1,106 item-state-weeks / 645 series in the 8 weeks before week 264 | VERIFIED | as-of (truncated or causal) detection per origin, or per-origin snapshots; OS-1 perturbation test |
| D2 | **High** | Agent views in the current database expose the hindsight `promo_flag` (and full-history stockout and on-sale content). 101 item-state-weeks (248-264) show a markdown outcome that depends on prices in weeks 265-266 | 4.1, 12.4; `pipeline.py:91`, `promo_intake.py:284` | VERIFIED | data and signals steps write as-of flags or drop `promo_flag` from views; views fail closed without `promo_asof` |
| D3 | **High** | A missing daily unit value passes all hygiene checks and becomes 0 units | 6.4 probe; `build.py:43` (`np.nan_to_num`) | VERIFIED | explicit null check (error) on raw units, prices and keys before any aggregation |
| D4 | Medium | The rate-form test assumes Poisson units; data are over-dispersed. 29,218 imputed runs (16.2% of imputed units) are not supported by the occurrence form | 8.2 | VERIFIED | occurrence-based or over-dispersed (negative binomial / zero-inflated) test; weekday and closure calendar; validate on portfolio-representative masks |
| D5 | Medium | The masking validation covers only series >= 2 units/day (8.7% of the portfolio); reported day precision uses inconsistent numerator and denominator (97.2% vs 95.5%); the imputation score is close to an oracle trailing mean; there is no ground truth for historical flags | 9 | VERIFIED | stratified masks across rate bands and segments; fix the precision formula; report by band; state that historical flags are unvalidated |
| D6 | Medium | Episode classification differs between `feed_gen` (137 censored) and `temporary_promo_flags` (120 markdown + 17 promotion). Docs say the 137 are "too close to the data end"; only 17 are. 17 unresolved end-of-data episodes are labeled promotions in the hindsight flag | 10.5 | VERIFIED / CONFLICTING | one shared episode classifier with an explicit censored or unknown state; correct A4, A28 and the Phase 0 register |
| D7 | Medium | State-mean price hides 7,839 of 14,615 store-level cut item-state-weeks and creates 260 composition-only cuts | 10.6 | VERIFIED | detect cuts at store level, then aggregate (share of stores, unit-weighted depth); document as a proxy |
| D8 | Medium | Christmas store closures count as zero-sales days: 371 runs exist only because of Dec 25; units imputed on closed days | 8.6 | VERIFIED | closure calendar in config; exclude closed days from runs and imputation |
| D9 | Medium | `make data` replaces the whole database, deleting `promo_events`, cycle tables and `planner_decisions` (human decisions) without warning; `v_forecast` and `v_exceptions` absent today | 3.1, 4.3; `pipeline.py:94` | VERIFIED | separate files (or schemas) for derived data vs decisions and audit; rebuild only derived tables; refuse to drop decision tables |
| D10 | Medium | Manifests miss processed-table hashes, a separate dirty flag, v2 plan hash and label, environment, all seeds; non-data runs miss input hashes | 13.2 | VERIFIED | implement plan v2 section 10 (F20) |
| D11 | Low | Silent filtering and dropping: FOODS rows, 80,600 out-of-range price rows, duplicate price and crosswalk keys (keep last), price rows for unknown items. Empty input raises `IndexError`; zero or negative store prices unchecked; `weekly_reconcile` tautological; no store-to-state reconciliation; join cardinalities unchecked; `FORECASTS` contract never called | 2.1, 3.3, 6.4 | VERIFIED | row-count ledger per step; explicit checks raising `ContractViolation`; state-level reconciliation against raw |
| D12 | Low | `npi` left-censored for 2,076 series in weeks 1-26 (stored table and views) | 7.3 | VERIFIED | treat launches in week 1 as "existing"; `npi` only for first sale after a minimum observed history |
| D13 | Low | NPI "category x state launch-curve fallback" (CLAUDE.md 1b) has no implementation (`grep curve mfa` finds nothing) | | CONFLICTING | implement or remove the claim (Phase 2 scope) |
| D14 | Low | The fixed 52-week lag misaligns moving events (67 of 108 event weeks align; 53-week year 2013) | 5.3 | VERIFIED | event-aligned seasonal naive or 52/53 alignment by fiscal week; report the effect by event |
| D15 | Low | Run folders created before work; interrupted runs leave unmarked folders; run-ID collision overwrites; several non-atomic writes; the signals step writes three tables without a transaction | 13.2, 13.4 | VERIFIED | status file (running / complete / failed); transactions; atomic writes |
| D16 | Low | Calendar and cycle inbox are built from realized prices including frozen weeks; 46 calendar records starting in weeks 265-272 are visible at the dev as-of; the cycle inbox shares promo weeks 265-272 with the test inbox | 11 | VERIFIED | state in plan v2 6.1 and the handbook; restrict development-time generation to weeks <= dev end + horizon, with the frozen boundary explicit |
| D17 | Low | The assortment-gap rule (> 28 days) removes 56,160 item-state-weeks from on-sale, including runs followed immediately by sales (likely long stockouts) | 7.1, example 6 | VERIFIED; A24 DOCUMENTED | sensitivity analysis on `max_run_days`; flag gaps followed by immediate recovery for review |
| D18 | Low | Wording: CLAUDE.md "non-zero rate lambda" vs code (mean units); ADR-011 and plan "within the 2 following weeks" vs code (after the episode end) | 8.1, 10.3 | CONFLICTING | correct the wording (documentation only) |

No Critical defect was found: no evidence that a frozen-test outcome entered model training. The High items break Phase 1 acceptance criteria (F2, F24 / OS-1, OS-4, OS-5).

### 15.2 Requirements traceability

| Req. | Acceptance criterion | Evidence from this audit | Assessment |
|---|---|---|---|
| F1 | one command builds processed data reproducibly | `make data` path traced (3.1); all 5 tables identical in content to an in-memory rebuild (13.3); raw hashes match manifests | Implemented; **logical** reproducibility VERIFIED. Byte identity not tested and not a sensible target (13.3). No processed-table hash in manifests (D10) |
| F2 | ingestion validation fails loudly on contract violations; planted recall 100% | 8 planted types 100% recall (n = 3 each); pandera on `sales_weekly` | Implemented **partially**: null values (D3), empty input, invalid prices, duplicate price keys and join cardinality are not caught (6.4, D11). The planted-recall bar is met but tests only the checks that exist |
| F3 | stockout zero runs detected and imputed; masking eval reported | detector traced (8.1); masking eval reproduced (9.2) | Implemented and reported. Validity **limited**: Poisson assumption not supported (D4), validation unrepresentative (D5), origin-unsafe (D1), closures (D8) |
| F20 | complete manifests (9 fields), clean commits for evidence | 13.2 | **Not implemented** (3 of 9 fields complete) |
| F24 | promotion concepts origin-safe; OS-1..OS-7 pass | 12.4 | **Not implemented**. OS-1, OS-4, OS-5 fail on current code or data; OS-2 provisional; OS-3 mostly covered; OS-6 partial; OS-7 missing |

### 15.3 Assessment against NFR-3 and NFR-7

- **NFR-3 (reproducibility): partly met.** Data: VERIFIED logical rebuild from raw. Statistical metrics to 1e-9 and LLM steps from cache were not tested in this audit (out of Phase 1 data scope). The frozen run stays non-reproducible (Phase 0, DOCUMENTED). Missing processed-table and environment hashes prevent proving which inputs any backtest used.
- **NFR-7 (manifest completeness): not met.** See D10 and 13.2.

### 15.4 Recommended changes, in the order they unblock Phase 1

1. **Manifests (F20, D10, D15):** all nine fields, logical table hashes, separate dirty flag, status file; release mode refuses a dirty tree.
2. **Origin safety (D1, D2, F24):** as-of stockout and assortment-gap labels (or per-origin snapshots); three promotion columns with availability; views fail closed; OS-1..OS-7 tests, including a perturbation test on a database built by `make data`.
3. **Contracts (D3, D11):** null, empty, price-validity, duplicate-key and cardinality checks as errors; a row-count ledger and a store-to-state reconciliation in code.
4. **Stockout model (D4, D5, D8, D17):** occurrence or over-dispersed test, closure calendar, stratified masking, corrected precision, sensitivity on `max_run_days`. Thresholds and the definition are a **design change requiring a dated plan v2 entry and owner approval**: not changed by this audit.
5. **Data separation (D9):** derived tables separate from human decisions and audit data.
6. **Documentation (D6, D13, D18, D16):** correct the 137-censored description, the recovery-window wording, the lambda wording and the NPI fallback claim; add the frozen-week generation note.

Items 1-3 are implementation within the existing design. Item 4 changes a data definition that results depend on, and needs approval before work starts.

### 15.5 Data lineage (summary diagram)

```
                         ┌───────────── OBSERVED (Kaggle M5) ─────────────┐
 sales_train_evaluation ─┤ M5Adapter: HOBBIES+HOUSEHOLD ├─► DailyPanel (item x store x day, 1,939 days in 277 weeks)
 calendar.csv ───────────┤                               │        │
 sell_prices.csv ────────┘                               │        ├─► hygiene (6 raw checks) ──► hygiene_issues
                                                         │        ├─► false zeros ──► flagged / inactive / unconstrained   [ESTIMATED, full-history]
                                                         │        └─► weekly sums (store) ──► state aggregation
                                                         ▼
                                     sales_weekly (item x state x week): units [OBSERVED], unconstrained_units / stockout_days [ESTIMATED],
                                     price / on_sale [OBSERVED, edited by inactive rule], price_cut_flag [DERIVED], promo_flag [DERIVED, hindsight],
                                     weeks_since_launch / npi [DERIVED]
                                                         │
   feed_gen (SYNTHETIC over REAL cuts, full history) ──► retailer_promo_calendar.csv ─┐
   email_gen (+ Opus rewording, SYNTHETIC) ───────────► dev / cycle inbox ─► Signal Agent or regex ─► verified records ─┤
                                                                                                                    ▼
                                                                              promo_reconciliation ─► promo_events (known_from_idx)
                                                         │                                                          │
                                                         ▼                                                          ▼
                                     governed views (as-of week 264): v_sales_weekly, v_prices, v_events, v_promo  ──► agents (read-only)
                                     WeeklyArrays ──► features (origin_rows) / training_matrix / baselines / backtest
```

---

## Appendix: commands and queries used (all read-only)

- Raw profile: `uv run python docs/phase1_audit/raw_profile.py` (pandas `read_csv`; DuckDB in-memory `read_csv_auto` on `sell_prices.csv`).
- Rebuild and measurements: `uv run python docs/phase1_audit/analyze.py` and `analyze2.py`. They call `M5Adapter.load`, `build_layer1`, `detect_false_zeros`, `promo_flags`, `temporary_promo_flags`, `price_cut_episodes` and `eval_hygiene.sample_bundle`, and open the database with `duckdb.connect(..., read_only=True)`.
- Database inventory: `SELECT table_name, table_type FROM information_schema.tables`; `SELECT view_name, sql FROM duckdb_views() WHERE NOT internal`; `SELECT * FROM view_settings`.
- Hygiene: `SELECT "check", severity, count(*) FROM hygiene_issues GROUP BY ALL` gives price_outlier / warning / 79.
- Promo records: `SELECT split, source, count(*), min(start_idx), max(start_idx), min(known_from_idx), max(known_from_idx) FROM promo_events GROUP BY ALL` gives calendar / retailer_feed 1,955 (2-276, known 1-268); dev email 168 + reconcile 17; cycle email 55 + reconcile 10.
- Tests: `uv run pytest -q` gives 154 passed in 34 s. Data and leakage subset (`test_leakage.py`, `test_layer1.py`, `test_data_inspection.py`, `test_promo_intake.py`): 33 passed. `git status --porcelain` was empty before and after.
- Synthetic probes (NaN unit, duplicate price key, empty sales, zero price): in memory on `mfa.ingestion.synthetic.make_bundle(n_items=4, n_weeks=60)`; nothing written.
