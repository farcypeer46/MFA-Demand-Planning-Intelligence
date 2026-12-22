# Five real worked examples (FreshRetailNet-50K training split)

Drawn at random (seed 20261221) from cases meeting the rules in 02_case_rules.md. Numbers are the publisher's normalized sales (not units, not $). Weeks run Wed-Tue. `oos` = share of 06:00-21:59 hours flagged out of stock. No explanation below is a verified cause: the data has no ground-truth cause labels.

## C1 stockout-associated decline

store 781, product 151, city 0, category 31; exception week 2024-05-08 .. 2024-05-14

| week start | sales | ratio to 4-wk baseline | oos | discount depth | activity |
|---|---|---|---|---|---|
| 2024-04-10 | 3.40 | n/a | 0.14 | 0.07 | 0.00 |
| 2024-04-17 | 3.60 | n/a | 0.20 | 0.02 | 0.00 |
| 2024-04-24 | 2.70 | n/a | 0.13 | 0.00 | 0.00 |
| 2024-05-01 | 1.90 | 0.61 | 0.11 | 0.02 | 0.00 |
| 2024-05-08 **<- exception** | 1.90 | 0.66 | 0.42 | 0.07 | 0.00 |
| 2024-05-15 | 2.30 | 0.91 | 0.39 | 0.08 | 0.00 |

Peers (same city and product, eligible) this week: n=13, median ratio=0.86, declining=0

Store-wide: 113 eligible series in this store-week, 12% declining.

Daily detail, exception week (sales / oos hours of 16 / discount):  05-08 0.40/4/1.00; 05-09 0.10/0/0.92; 05-10 0.20/13/0.92; 05-11 0.30/9/0.92; 05-12 0.40/12/0.92; 05-13 0.30/9/0.92; 05-14 0.20/0/0.92

Cues fired: stockout=True, promo_end=False, localized=False, widespread=False, store_wide=False, persistent_healthy=False

## C2 persistent decline, healthy availability

store 704, product 23, city 0, category 4; exception week 2024-05-22 .. 2024-05-28

| week start | sales | ratio to 4-wk baseline | oos | discount depth | activity |
|---|---|---|---|---|---|
| 2024-04-24 | 7.40 | n/a | 0.10 | 0.00 | 0.00 |
| 2024-05-01 | 7.80 | 1.53 | 0.23 | 0.00 | 0.00 |
| 2024-05-08 | 5.60 | 0.88 | 0.37 | 0.00 | 0.00 |
| 2024-05-15 | 5.30 | 0.79 | 0.06 | 0.00 | 0.00 |
| 2024-05-22 **<- exception** | 4.20 | 0.64 | 0.04 | 0.00 | 0.00 |
| 2024-05-29 | 4.50 | 0.79 | 0.09 | 0.00 | 0.00 |

Peers (same city and product, eligible) this week: n=265, median ratio=0.67, declining=161

Store-wide: 113 eligible series in this store-week, 17% declining.

Daily detail, exception week (sales / oos hours of 16 / discount):  05-22 0.70/0/1.00; 05-23 1.20/4/1.00; 05-24 0.50/0/1.00; 05-25 0.20/0/1.00; 05-26 0.50/0/1.00; 05-27 0.60/0/1.00; 05-28 0.50/0/1.00

Cues fired: stockout=False, promo_end=False, localized=False, widespread=True, store_wide=False, persistent_healthy=True

## C3 localized decline vs peer stores

store 406, product 677, city 0, category 7; exception week 2024-05-08 .. 2024-05-14

| week start | sales | ratio to 4-wk baseline | oos | discount depth | activity |
|---|---|---|---|---|---|
| 2024-04-10 | 4.30 | n/a | 0.16 | 0.00 | 0.00 |
| 2024-04-17 | 4.26 | n/a | 0.10 | 0.00 | 0.00 |
| 2024-04-24 | 2.70 | n/a | 0.00 | 0.00 | 0.00 |
| 2024-05-01 | 2.10 | 0.55 | 0.10 | 0.00 | 0.00 |
| 2024-05-08 **<- exception** | 2.22 | 0.66 | 0.23 | 0.00 | 0.00 |
| 2024-05-15 | 1.55 | 0.55 | 0.13 | 0.00 | 0.00 |

Peers (same city and product, eligible) this week: n=30, median ratio=0.90, declining=5

Store-wide: 97 eligible series in this store-week, 15% declining.

Daily detail, exception week (sales / oos hours of 16 / discount):  05-08 0.45/0/1.00; 05-09 0.20/0/1.00; 05-10 0.30/0/1.00; 05-11 0.10/0/1.00; 05-12 0.37/0/1.00; 05-13 0.40/16/1.00; 05-14 0.40/10/1.00

Cues fired: stockout=False, promo_end=False, localized=True, widespread=False, store_wide=False, persistent_healthy=False

## C5 promotion ended, sales fell

store 140, product 345, city 0, category 16; exception week 2024-06-05 .. 2024-06-11

| week start | sales | ratio to 4-wk baseline | oos | discount depth | activity |
|---|---|---|---|---|---|
| 2024-05-08 | 5.20 | 0.92 | 0.36 | 0.13 | 1.00 |
| 2024-05-15 | 7.10 | 1.37 | 0.26 | 0.13 | 1.00 |
| 2024-05-22 | 5.20 | 1.01 | 0.13 | 0.11 | 0.86 |
| 2024-05-29 | 3.70 | 0.68 | 0.11 | 0.04 | 0.29 |
| 2024-06-05 **<- exception** | 3.30 | 0.62 | 0.36 | 0.00 | 0.00 |
| 2024-06-12 | 5.20 | 1.08 | 0.37 | 0.00 | 0.00 |

Peers (same city and product, eligible) this week: n=279, median ratio=0.78, declining=72

Store-wide: 100 eligible series in this store-week, 15% declining.

Daily detail, exception week (sales / oos hours of 16 / discount):  06-05 0.70/6/1.00; 06-06 0.30/0/1.00; 06-07 0.40/6/1.00; 06-08 0.50/12/1.00; 06-09 0.60/4/1.00; 06-10 0.50/12/1.00; 06-11 0.30/0/1.00

Cues fired: stockout=False, promo_end=True, localized=False, widespread=False, store_wide=False, persistent_healthy=False

## C7 conflicting evidence (ambiguous)

store 771, product 860, city 3, category 5; exception week 2024-06-05 .. 2024-06-11

| week start | sales | ratio to 4-wk baseline | oos | discount depth | activity |
|---|---|---|---|---|---|
| 2024-05-08 | 8.60 | 1.62 | 0.13 | 0.29 | 0.71 |
| 2024-05-15 | 0.70 | 0.09 | 0.04 | 0.05 | 0.14 |
| 2024-05-22 | 0.30 | 0.05 | 0.57 | 0.36 | 1.00 |
| 2024-05-29 | 0.50 | 0.10 | 0.14 | 0.15 | 0.71 |
| 2024-06-05 **<- exception** | 0.20 | 0.08 | 0.50 | 0.13 | 0.43 |
| 2024-06-12 | 2.00 | 4.71 | 0.57 | 0.40 | 1.00 |

Peers (same city and product, eligible) this week: n=66, median ratio=0.11, declining=66

Store-wide: 43 eligible series in this store-week, 14% declining.

Daily detail, exception week (sales / oos hours of 16 / discount):  06-05 0.10/10/0.58; 06-06 0.00/16/0.77; 06-07 0.10/13/0.77; 06-08 0.00/16/1.00; 06-09 0.00/1/1.00; 06-10 0.00/0/1.00; 06-11 0.00/0/1.00

Cues fired: stockout=True, promo_end=False, localized=False, widespread=True, store_wide=False, persistent_healthy=False
