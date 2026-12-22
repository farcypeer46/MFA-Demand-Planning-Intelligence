# Phase 3: FreshRetailNet-50K feasibility check (investigation agent)

**Date:** 2026-12-21. **Status:** read-only feasibility assessment. Nothing was implemented. There were no AI
calls and no API spend, and nothing was committed. **Data:** real FreshRetailNet-50K, **training split only**.
The eval split was never downloaded. **Labels:** every number comes from `docs/phase3_audit/frn_feasibility/outputs/`.
Case classes are rule-based **cues**, not verified causes: the data has no cause labels.

## 1. Data findings (VERIFIED from the file)

| Item | Finding |
|---|---|
| Source and license | Hugging Face `Dingdong-Inc/FreshRetailNet-50K`, revision `c374e85`, v1.0 (2025-05-08), **CC BY 4.0** (commercial use allowed with attribution; cite arXiv 2505.16319). Ungated. |
| Integrity | `train.parquet` SHA-256 `6706832d…5a3d` matches the publisher's LFS hash. Stored in `data/raw/freshretailnet50k/` (git-ignored). |
| Dimensions | 4,500,000 rows = 50,000 store × product series × 90 days (2024-03-28 to 2024-06-25, complete grid). 18 cities, 898 stores, 865 products, 4-level category tree (7/32/84/233). City 0 holds 290 of the 898 stores. |
| Quality | 0 nulls, 0 duplicate keys, 0 negatives. Daily sales equal the sum of the 24 hourly values on 100% of rows. |
| Stockout indicator | `hours_stock_status` 1 = out of stock. `stock_hour6_22_cnt` equals the count of status-1 hours **06:00-21:59** on 100% of rows. Only 2.9% of status-1 hours have sales (vs 28.6% of status-0 hours), and they hold 2.5% of volume. Overnight hours are about 40% "out of stock", so only 06:00-21:59 is used. |
| Stockout incidence | 44.3% of days have ≥1 out-of-stock trading hour; 17.5% have ≥8 of 16 (material); 4.0% are out all day. Every series has stockouts. |
| Stockout shape | Of 1,992,006 days with a stockout, 68.4% start at or after 12:00, and **86.4% are one block running to close** (a sell-out shape). |
| Sales unit | `sale_amount` is **globally normalized** (multiplied by an undisclosed coefficient; smallest values 0.04, 0.059 …). Not units, and **no price field**, so **no $ is possible**. |
| Promotion fields | `discount` < 1 on 51.5% of days and varies in 48,423 series. `activity_flag` on 37.8%. They disagree on 692,708 days. **Anomalies:** `discount = 0.0` on 16,039 rows (implausible 100% off) and > 1.0 on 34 rows. |
| Calendar | `holiday_flag` = weekends plus public holidays (dates match the PRC calendar: Apr 4-6, May 1-5, Jun 10; this is an inference). Weather varies by store and date. |
| Peers | Stores per city × product: median 4, but at least 25% of groups have only one store. 46,240 series have ≥5 same-city peer stores. |
| Absent | Price, cost, on-hand inventory, orders or shipments, lead time, store closures, promotion mechanics, product names, cause labels. Only 90 days: no annual seasonality and no year-over-year. |

## 2. Natural occurrence of investigation cases

The rules were written in `frn_feasibility/02_case_rules.md` before counting (analyst thresholds, not tuned):
- **Exception:** weekly sales ≤ 0.70 × the mean of the prior 4 weeks (origin-safe).
- **Eligible:** 8 weeks per series, baseline ≥ 2.0 normalized.
- **Size:** 393,106 eligible series-weeks give **44,628 decline exceptions (11.4%)**.

Cues can overlap.

| Case | Count | Denominator | Share |
|---|---|---|---|
| C1 Decline with availability down ≥15 pts | 12,597 | 44,628 declines | 28.2% |
| C2 Persistent decline (2 weeks), healthy availability, no promo end | 2,342 | 40,457 declines (weeks 4-10) | 5.8% |
| C3 Localized: peer median ratio ≥ 0.90 (≥3 peers) | 7,153 | 42,412 declines with peers | 16.9% |
| C4a Widespread: ≥50% of ≥5 city stores also declined | 19,418 | 41,832 | 46.4% |
| C4b Store-wide: ≥50% of a store's ≥20 series declined | 165 (3 store-weeks) | 43,070 | 0.4% |
| C5 Promo start → ratio ≥ 1.30 | 15,059 | 29,262 promo-start weeks | 51.5% (median ratio 1.31) |
| C5 Promo end → ratio ≤ 0.70 | 6,229 | 18,753 promo-end weeks | 33.2% (median 0.82; no change: 1.01) |
| C6 Recurring: material stockout in ≥6 of 12 weeks | 40,632 | 50,000 series | 81.3% |
| C7 Conflicting: ≥2 cues (stockout, promo end, widespread, or localized vs widespread) | 9,640 | 44,628 | 21.6% |
| Unexplained: no stockout, promo-end, widespread or store-wide cue | 16,305 | 44,628 | 36.5% |

What this means:
- **Stockout does not mean decline.** On material stockout days, sales are a median 0.75× the same weekday's healthy-day level (324,778 days). Only 35.9% fall below 0.5×. Most fresh stockouts are sell-outs: stock ran out because demand came, so the observed sales are a **censored** view of demand, not a demand drop.
- **Recurring stockouts are the norm.** The C6 rule flags 81% of series, so it does not pick out problem series. A relative rule (vs the series' own history or its peers) is needed.
- **Common shocks dominate.** 46% of declines are shared by most same-city stores. The decline rate peaks in the week of 2024-06-05 at 14.2%, around the Jun 10 holiday. A store-level root cause is the minority.
- **Real ambiguity is plentiful:** 21.6% of declines have conflicting cues and 36.5% have none.

## 3. Five real worked examples

Each is a random draw (seed 20261221) from its class, not hand-picked. The full tables are in `frn_feasibility/outputs/03_worked_examples.md`.
- `oos` = share of trading hours out of stock.
- Ratio = week ÷ prior-4-week mean.

1. **C1 stockout-associated (ambiguous on inspection).** Store 781, product 151, week 2024-05-08.
   - Ratio 0.66; oos 0.11 → 0.42.
   - The decline started the week before (ratio 0.61 at oos 0.11).
   - All 13 peers were fine (median ratio 0.86, none declining).
   - So stockouts coincide with the decline but may not cause it. This is not a clean case.
2. **C2 persistent decline, healthy availability.** Store 704, product 23, week 2024-05-22.
   - Ratios 0.64 and 0.79 at oos 0.04 and 0.09, with no discount.
   - But 161 of 265 city peers also declined (median 0.67).
   - So this is a market-wide drop, not a store problem: the rules flag it as both persistent and widespread.
3. **C3 localized vs peers.** Store 406, product 677, week 2024-05-08.
   - Ratio 0.66 for the second straight week (0.55 before). oos 0.23 vs a baseline of about 0.09, just under the 15-pt stockout cue; 16 and 10 out-of-stock hours on the last two days.
   - 30 peers had a median of 0.90, and 5 declined.
   - A store-specific drop with no cause in the data (shelf, quality or assortment would need a human).
4. **C5 promotion ended.** Store 140, product 345, week 2024-06-05.
   - Discount depth 0.13 → 0.11 → 0.04 → 0.00; activity 1.00 → 0.86 → 0.29 → 0.00.
   - Sales 7.1 → 5.2 → 3.7 → 3.3 (ratio 0.62), then back to 5.2 at ratio 1.08.
   - A textbook post-promotion dip.
5. **C7 conflicting evidence.** Store 771, product 860, city 3, week 2024-06-05.
   - Ratio 0.08 after weeks of 0.09, 0.05 and 0.10; oos 0.50.
   - Discounts are on and off, and all 66 city peers collapsed too (median 0.11).
   - Then a rebound to ratio 4.71.
   - Stockouts, discounts and a city-wide collapse all fire together. It looks like a supply or listing disruption, but nothing in the data confirms that. A human must investigate.

## 4. Forecast feasibility (origin-safe, simple baselines, no training)

- **Design:** 5 rolling origins (2024-05-21 … 06-18), horizon 1-7 days.
- **Inputs:** each forecast uses only data up to its origin. Future discounts are not used: they are realized values, not known plans.
- **Scoring:** on observed (censored) sales. WAPE is the mean over origins.

| Baseline | Daily WAPE | Weekly WAPE | Bias | WAPE, healthy days | Bias on stockout days |
|---|---|---|---|---|---|
| Naive (last day) | 43.6% | 32.6% | −6.4% | 42.8% | +27.4% |
| Seasonal naive (7-day) | 42.1% | 20.4% | −2.4% | 41.5% | +32.1% |
| **Moving average 7** | **36.3%** | 20.4% | −2.4% | 35.0% | +31.9% |
| Moving average 28 | 38.1% | 23.4% | −3.6% | 36.8% | +34.0% |
| Same-weekday mean, 4 weeks | 38.6% | 23.4% | −3.6% | 37.6% | +35.2% |
| Same, healthy reference days only | 40.2% | 23.9% | +0.2% | 38.0% | +43.9% |

- MA7 beats seasonal naive on daily WAPE at 5 of 5 origins. Weekly totals of MA7 and seasonal naive are identical by construction.
- **Censoring is visible:** every baseline over-forecasts observed sales on stockout days by 27-44%. The availability-aware variant removes total bias, but it scores worse against censored sales. Whether it is closer to *demand* cannot be tested on the training split, because latent demand is not observed.

**Forecast → investigation** (origin 2024-06-18, target week 06-19..25, same-weekday baseline, 49,252 series with forecast ≥ 2):
- 4,173 under-forecast misses (actual ≤ 0.70× forecast) and 13,928 over-misses (≥ 1.30×).
- Of the under-misses: 36.2% have a stockout cue, 12.0% a promo-end cue, 47.7% a widespread cue, 21.2% ≥2 cues, and 26.7% no cue.
- Of the over-misses, 22.3% have a promo-start cue.

**Conclusion:** the data supports a coherent *forecast → miss → investigate* flow in normalized units at store × product × day or week. It does **not** support $ ranking, S&OP monthly lags, or seasonality.

## 5. What each investigation activity needs

| Activity | Python / SQL | Statistics | Tool-using AI agent | Human judgment |
|---|---|---|---|---|
| Flag exceptions, compute ratios, availability, discount change | ✔ (all of §2) | | | |
| Peer and store-wide comparison, sell-out vs early-stockout shape | ✔ | | | |
| Is the drop beyond normal noise; persistent shift vs blip | | ✔ (series' own error spread, change-point) | | |
| Demand behind censored sales | | ✔ (censored-demand estimation; the dataset's purpose) | | |
| Choose which evidence to pull when cues conflict (C7, about 22%) and write a cited, structured finding | (rule tree can do a fixed order) | | **Candidate**: value unproven | |
| Facts not in the data (supplier shortage, store event, quality, listing change) and the decision on any forecast change | | | | ✔ |

- **Strong deterministic baseline (R1):** the cue rules in `02_case_rules.md` as a priority tree (store-wide → widespread → stockout → promo end/start → localized). It returns `insufficient_evidence` when ≥2 cues conflict or none fire. It is free and instant. The 18,683 declines (41.9%) that are neither conflicting nor unexplained (44,628 − 9,640 − 16,305) carry a non-conflicting cue it can route directly.
- **R2 = R1 + statistics:** noise bands and a censoring adjustment.
- AI is **not assumed necessary**. The only testable increment is on conflicting or unexplained cases, together about 58%.

## 6. Recommended architecture: **B** (M5 and FreshRetailNet as separate demonstrations)

**Why not A (M5 only):** M5's stockouts are *inferred* (ADR-016). FreshRetailNet has *recorded* hourly stock status, so stockout evidence can be cited, not guessed. That is a real gain for an investigation demo.

**Why not C (FreshRetailNet end-to-end):**
- It has no price, so it breaks the project's $-ranked exceptions, budget gap and SIMULATED inventory story.
- It has 90 days only, so no seasonality, which is central to the target role.
- It is fresh e-grocery, not seasonal, retailer-driven durable goods.
- M5 stays the forecasting, finance and approval backbone.

**Why not D:** no alternative tested here beats B. The "rules first, agent only on the residual" design (§5) is the shape of the investigation module inside B, not a different data architecture.

**The shape of B:**
- M5 keeps the existing pipeline unchanged.
- A separate, clearly labelled module covers FreshRetailNet investigation: normalized units, no $.
- It uses the same governance as M5: read-only views, SQL guard, citation re-check, fixed cause list with `insufficient_evidence`, and the planner decides.

### Proposed agent tools (read-only, deterministic, each result gets a `query_id`)

1. `series_window`: daily and weekly sales, oos, discount, activity and holiday for a series and date range.
2. `hourly_profile`: hourly sales and stock status (sell-out vs early stockout).
3. `peer_compare`: same city and product ratios, number of peers, share declining.
4. `store_wide_check`: share of the store's series declining that week, and store oos.
5. `category_siblings`: same store and category, to test substitution.
6. `forecast_vs_actual`: baseline forecasts, errors and censoring bias at an origin.
7. `submit_finding`: a cause from a fixed list (stockout_censoring, sellout_high_demand, promo_start/end, widespread_shift, localized_store_issue, store_wide_disruption, data_issue, noise, insufficient_evidence), the rule-table action, and cited `query_id`s.

### Measurable AI evaluation criteria (to pre-register before any build)

- **Ground truth:** blinded human labels on a pre-registered random sample of exceptions from a held-out week, labelled before any agent run. The data has no cause labels, so agreement with R1 is **not** accuracy.
- **Arms:** R1, R2, agent, and rules-first + agent (agent only where R1 says `insufficient_evidence`). Each arm is stratified by single-cue, conflicting and unexplained cases.
- **Adoption bar**, reusing eval plan v2 §6.2 unchanged:
  - top-1 cause accuracy ≥ R2 + 5 pts, with a paired CI excluding 0;
  - unsafe errors ≤ R2;
  - planner review share ≤ +10 pts;
  - citation validity 100% after verification;
  - ≤ $0.05 per case; p95 latency ≤ 30 s.
- **Also report:**
  - `insufficient_evidence` calibration (abstains where labellers disagree);
  - verified-but-wrong rate;
  - repeat-run stability.

## 7. Major limitations

- **No cause ground truth.** Every class in §2 is a cue, so any AI accuracy claim needs new human labels.
- **No price; normalized quantities.** No $ exposure, so ranking is by normalized volume only.
- **90 days, one spring season.** No annual seasonality; `holiday_flag` mixes weekends and holidays.
- **Domain mismatch.** Perishable e-grocery with daily sell-outs, vs seasonal retailer-driven consumer products.
- **Forecast scores are against censored sales.** Demand accuracy cannot be checked on the training split.
- **Field quirks.** `discount = 0.0` on 16,039 rows; promo fields disagree on 692,708 days; overnight stock-status meaning is unclear; at least 25% of city × product groups have no peer.
- **Rules are analyst choices.** They were set after the profile and before counting, are not tuned, and are not externally validated. Cues overlap, so shares do not add to 100%. City 0 dominates (290 of 898 stores).
- **Project rules.** CLAUDE.md rule 4 (one backbone dataset) and the frozen-test rules mean a build needs explicit approval, an ADR, a data contract and a CLAUDE.md update. The FreshRetailNet eval split must stay unread until a pre-registered final evaluation.
- **Timing.** If the 2026-12-22 submission date still holds, a build to project standards is not feasible before it. Treat this as post-submission work.

## 8. Decision: **CONDITIONAL GO** (architecture B)

Conditions:
1. Reviewer approval to add the dataset (ADR, data contract, CLAUDE.md rule 4 amendment).
2. The investigation evaluation is pre-registered first: blinded human labels, R1/R2 baselines, adoption bars as in §6.
3. Normalized units only, no $, labelled as such.
4. The eval split stays untouched until the final run.
5. Built after the current submission unless the deadline has moved.

It would be a **NO GO** if the demo must show $ impact from FreshRetailNet, or if no human labelling capacity exists. Without labels, AI value over R1/R2 cannot be measured.

## Files (all untracked; nothing committed)

- This report: `docs/phase3_audit/MFA_Phase3_FreshRetailNet_Feasibility.md`.
- Scripts (run in order with `uv run python -I docs/phase3_audit/frn_feasibility/<script>`): `frn_common.py`, `01_profile.py`, `02_case_rules.md` (fixed rules), `02_cases.py`, `04_forecast.py`.
- Outputs: `docs/phase3_audit/frn_feasibility/outputs/` (`01_profile.json`, `02_cases.json`, `03_worked_examples.md`, `03_worked_examples.json`, `04_forecast.json`).
- Data: `data/raw/freshretailnet50k/train.parquet` and `README_datacard.md` (git-ignored, not to be redistributed beyond CC BY 4.0 terms).
