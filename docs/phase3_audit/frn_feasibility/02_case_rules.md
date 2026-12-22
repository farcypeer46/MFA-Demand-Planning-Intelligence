# Case selection rules (fixed before measuring, 2026-12-21)

Written after the data profile (01_profile.json) and before any case was counted. Thresholds are
analyst choices for a feasibility check, not tuned and not industry standards. All on the real
FreshRetailNet-50K **training split**; the eval split is never read.

## Panel
- Series = store_id x product_id (50,000). Days 1-90 = 2024-03-28 .. 2024-06-25.
- Weeks: 12 complete 7-day weeks counted back from the last day (days 7-90); day 1-6 dropped.
- Trading-hour availability: `oos_w` = sum(stock_hour6_22_cnt) / (16 x 7) for the week
  (06:00-21:59; overnight hours excluded because they are mostly flagged out of stock).
- Discount depth `disc_w` = mean(1 - discount); `act_w` = mean(activity_flag).
- **Origin-safe baseline** for week w = mean of weeks w-4..w-1 (sales, oos, disc, act).
  Eligible series-weeks: w = 4..11 (8 weeks x 50,000 = 400,000) with baseline sales >= 2.0 normalized
  units per week (removes near-zero series; the unit is the publisher's normalized quantity).
- Sales ratio `r_w` = sales_w / baseline_sales_w.

## Exception (the thing an investigation starts from)
- **Decline exception**: `r_w <= 0.70`.

## Case rules (applied to decline exceptions unless stated)
- **C1 Stockout-associated decline**: `oos_w - base_oos >= 0.15` (availability fell by >= 15 pts of trading hours).
- **C2 Persistent decline despite healthy availability**: weeks w and w+1 both have sales <= 0.70 x the
  week-w baseline; `oos <= 0.10` in both weeks and `oos - base_oos <= 0.05`; `disc_w - base_disc >= -0.05`
  (no promotion ended). Eligible w = 4..10.
- **C3 Localized vs peers**: >= 3 peer stores (same city, same product, eligible baseline) in week w; focal
  is a decline exception and the peer median `r_w >= 0.90`.
- **C4 Widespread**: (a) product x city: >= 5 eligible stores and >= 50% have `r_w <= 0.70`;
  (b) store-wide: >= 20 eligible series in the store-week and >= 50% have `r_w <= 0.70`.
- **C5 Promotional sales change** (all eligible series-weeks, not only declines):
  promo start = `disc_w - base_disc >= 0.10`; promo end = `disc_w - base_disc <= -0.10`.
  Report the share of starts with `r_w >= 1.30` and of ends with `r_w <= 0.70`.
- **C6 Recurring stockouts** (series level): a material stockout day has `stock_hour6_22_cnt >= 8`
  (half of trading hours). Recurring = material stockout days in >= 6 of the 12 weeks.
  Also split stockout hours into early (starts before 12:00) vs late sell-out (starts 12:00 or later).
- **C7 Conflicting evidence**: a decline exception where >= 2 of these cues fire:
  stockout cue (C1), promotion-ended cue (`disc_w - base_disc <= -0.10`), widespread cue (C4a),
  with the localized cue (C3) counted as contradicting the widespread cue. Separately counted:
  **Unexplained** = decline exception with none of stockout, promo-ended, widespread, store-wide cues.

## Worked examples
One per class C1, C2, C3, C5 (promo end) and C7, drawn at random (seed 20261221) from qualifying
cases, not hand-picked. Every number printed comes from the data.
