# Stockout masking experiment (DEVELOPMENT data, SYNTHETIC masks)

Run `stockout-masking-20261221T025756211776Z-461748`. Protocol: evaluation plan v2.2 section 3b (pre-registered 2026-12-20, before measuring).
Data: development window only, last day 2016-02-19 (week 264); frozen weeks were cut from the raw files before any array was built.

**What this shows and does not show.** The masks are artificial: real sales were set to 0 and each method was asked to find and refill them. This measures detection of *artificial* zero runs. It does not establish how accurately real historical stockouts are identified (M5 has no availability records). P(zero run) is a screening statistic, not the probability that a stockout happened.

## Masks

Seed 42; 4,557 draws; masks per stratum: lt_0.25 400, 0.25_0.50 400, 0.50_1.00 400, 1.00_2.00 400, ge_2.00 400; rejected draws: length_past_window 30, stratum_full 2,127, series_used 83, no_artificial_day 317.

| Stratum (units/eligible day) | Portfolio weight | Eligible store-days | Natural flag rate Poisson | Natural flag rate occurrence |
|---|---|---|---|---|
| lt_0.25 | 39.4% | 9,089,424 | 29.2% | 28.2% |
| 0.25_0.50 | 20.4% | 4,698,247 | 7.5% | 5.9% |
| 0.50_1.00 | 18.4% | 4,242,153 | 6.3% | 4.8% |
| 1.00_2.00 | 12.1% | 2,792,799 | 3.0% | 2.6% |
| ge_2.00 | 9.7% | 2,241,781 | 1.5% | 1.4% |

Weights: share of the 23,064,404 eligible development store-days with 28 eligible days of history, each classed by its own trailing-28 mean (451,220 days with less history are not classed). Natural flag rate: share of those days flagged in the real (unmasked) data at the end of their own week; its truth is unknown.

## Detection. Primary: status at the end of each day's own week

| Method | Stratum | Masks | Artificial days | TP | FN | FP | Precision | Recall | F1 | FP per 1,000 days | Run recall | >=50% found | Delay median (days) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| poisson | lt_0.25 | 400 | 1,215 | 416 | 799 | 1,618 | 20.5% | 34.2% | 25.6% | 2.60 | 41.2% | 41.2% | 10.0 |
| poisson | 0.25_0.50 | 400 | 1,988 | 1,246 | 742 | 1,056 | 54.1% | 62.7% | 58.1% | 1.63 | 82.5% | 82.5% | 9.0 |
| poisson | 0.50_1.00 | 400 | 3,171 | 2,705 | 466 | 553 | 83.0% | 85.3% | 84.1% | 0.89 | 99.2% | 99.2% | 6.0 |
| poisson | 1.00_2.00 | 400 | 4,174 | 3,507 | 667 | 233 | 93.8% | 84.0% | 88.6% | 0.37 | 100.0% | 100.0% | 6.0 |
| poisson | ge_2.00 | 400 | 5,819 | 4,844 | 975 | 120 | 97.6% | 83.2% | 89.8% | 0.19 | 100.0% | 100.0% | 6.0 |
| poisson | all_masks_pooled | 2000 | 16,367 | 12,718 | 3,649 | 3,580 | 78.0% | 77.7% | 77.9% | 1.14 | 84.6% | 84.6% | 6.0 |
| poisson | **portfolio-weighted** | | | | | | **55.2%** | **60.2%** | 56.9% | 1.58 | 73.1% | | |
| occurrence | lt_0.25 | 400 | 1,215 | 377 | 838 | 1,622 | 18.9% | 31.0% | 23.5% | 2.61 | 37.0% | 37.0% | 10.0 |
| occurrence | 0.25_0.50 | 400 | 1,988 | 1,160 | 828 | 1,037 | 52.8% | 58.4% | 55.4% | 1.60 | 76.8% | 76.8% | 9.0 |
| occurrence | 0.50_1.00 | 400 | 3,171 | 2,581 | 590 | 579 | 81.7% | 81.4% | 81.5% | 0.93 | 96.2% | 96.2% | 6.0 |
| occurrence | 1.00_2.00 | 400 | 4,174 | 3,477 | 697 | 226 | 93.9% | 83.3% | 88.3% | 0.36 | 99.8% | 99.8% | 6.0 |
| occurrence | ge_2.00 | 400 | 5,819 | 4,842 | 977 | 128 | 97.4% | 83.2% | 89.8% | 0.20 | 99.8% | 99.8% | 6.0 |
| occurrence | all_masks_pooled | 2000 | 16,367 | 12,437 | 3,930 | 3,592 | 77.6% | 76.0% | 76.8% | 1.14 | 81.9% | 81.9% | 6.0 |
| occurrence | **portfolio-weighted** | | | | | | **54.0%** | **57.3%** | 54.9% | 1.59 | 69.7% | | |

| Estimator | lt_0.25 | 0.25_0.50 | 0.50_1.00 | 1.00_2.00 | ge_2.00 | Pooled | Portfolio-weighted |
|---|---|---|---|---|---|---|---|
| none | 100.0% / -100.0% | 100.0% / -100.0% | 100.0% / -100.0% | 100.0% / -100.0% | 100.0% / -100.0% | 100.0% / -100.0% | 100.0% / -100.0% |
| poisson_mean | 97.2% / -97.2% | 83.2% / -83.2% | 62.7% / -62.3% | 57.8% / -45.5% | 58.1% / -25.5% | 61.3% / -39.0% | 79.4% / -74.7% |
| occurrence_mean | 97.6% / -97.6% | 84.3% / -84.3% | 64.3% / -63.9% | 58.1% / -45.9% | 58.1% / -25.5% | 61.6% / -39.3% | 80.2% / -75.5% |
| occurrence_weekday | 97.8% / -97.8% | 83.8% / -83.5% | 67.2% / -62.9% | 61.1% / -44.2% | 59.1% / -24.4% | 63.1% / -38.2% | 81.1% / -74.8% |
| oracle_mean | 90.8% / -90.8% | 74.7% / -74.7% | 56.5% / -56.5% | 49.7% / -35.3% | 50.1% / -9.7% | 53.5% / -26.1% | 72.3% / -66.6% |
| oracle_weekday | 90.5% / -90.5% | 74.2% / -74.0% | 59.5% / -55.5% | 53.5% / -34.2% | 51.5% / -9.6% | 55.4% / -25.7% | 73.2% / -66.0% |

Cells: WAPE / bias on artificial days. Oracle rows know every masked day (imputation ceiling, not deployable).

## Detection. Status as of the mask's last day

| Method | Stratum | Masks | Artificial days | TP | FN | FP | Precision | Recall | F1 | FP per 1,000 days | Run recall | >=50% found | Delay median (days) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| poisson | lt_0.25 | 400 | 1,215 | 620 | 595 | 819 | 43.1% | 51.0% | 46.7% | 1.32 | 41.2% | 41.2% | 11.0 |
| poisson | 0.25_0.50 | 400 | 1,988 | 1,792 | 196 | 668 | 72.8% | 90.1% | 80.6% | 1.03 | 82.5% | 82.5% | 9.0 |
| poisson | 0.50_1.00 | 400 | 3,171 | 3,163 | 8 | 360 | 89.8% | 99.7% | 94.5% | 0.58 | 99.2% | 99.2% | 6.0 |
| poisson | 1.00_2.00 | 400 | 4,174 | 4,174 | 0 | 197 | 95.5% | 100.0% | 97.7% | 0.31 | 100.0% | 100.0% | 6.0 |
| poisson | ge_2.00 | 400 | 5,819 | 5,819 | 0 | 68 | 98.8% | 100.0% | 99.4% | 0.11 | 100.0% | 100.0% | 6.0 |
| poisson | all_masks_pooled | 2000 | 16,367 | 15,568 | 799 | 2,112 | 88.1% | 95.1% | 91.5% | 0.67 | 84.6% | 84.6% | 6.0 |
| poisson | **portfolio-weighted** | | | | | | **69.5%** | **78.6%** | 73.7% | 0.88 | 73.1% | | |
| occurrence | lt_0.25 | 400 | 1,215 | 551 | 664 | 863 | 39.0% | 45.3% | 41.9% | 1.39 | 37.0% | 37.0% | 10.0 |
| occurrence | 0.25_0.50 | 400 | 1,988 | 1,711 | 277 | 704 | 70.8% | 86.1% | 77.7% | 1.09 | 76.8% | 76.8% | 9.0 |
| occurrence | 0.50_1.00 | 400 | 3,171 | 3,111 | 60 | 365 | 89.5% | 98.1% | 93.6% | 0.58 | 96.2% | 96.2% | 6.0 |
| occurrence | 1.00_2.00 | 400 | 4,174 | 4,171 | 3 | 196 | 95.5% | 99.9% | 97.7% | 0.31 | 99.8% | 99.8% | 6.0 |
| occurrence | ge_2.00 | 400 | 5,819 | 5,814 | 5 | 68 | 98.8% | 99.9% | 99.4% | 0.11 | 99.8% | 99.8% | 6.0 |
| occurrence | all_masks_pooled | 2000 | 16,367 | 15,358 | 1,009 | 2,196 | 87.5% | 93.8% | 90.6% | 0.70 | 81.9% | 81.9% | 6.0 |
| occurrence | **portfolio-weighted** | | | | | | **67.4%** | **75.3%** | 71.1% | 0.92 | 69.7% | | |

| Estimator | lt_0.25 | 0.25_0.50 | 0.50_1.00 | 1.00_2.00 | ge_2.00 | Pooled | Portfolio-weighted |
|---|---|---|---|---|---|---|---|
| none | 100.0% / -100.0% | 100.0% / -100.0% | 100.0% / -100.0% | 100.0% / -100.0% | 100.0% / -100.0% | 100.0% / -100.0% | 100.0% / -100.0% |
| poisson_mean | 96.9% / -96.9% | 80.2% / -80.2% | 60.2% / -59.9% | 50.8% / -36.1% | 51.1% / -10.9% | 55.3% / -27.8% | 76.7% / -71.0% |
| occurrence_mean | 97.7% / -97.7% | 81.2% / -81.2% | 60.8% / -60.6% | 50.8% / -36.1% | 51.1% / -10.9% | 55.4% / -28.0% | 77.4% / -71.6% |
| occurrence_weekday | 97.7% / -97.7% | 80.8% / -80.5% | 64.1% / -59.7% | 54.5% / -35.2% | 52.4% / -10.8% | 57.3% / -27.7% | 78.4% / -71.2% |
| oracle_mean | 90.8% / -90.8% | 74.7% / -74.7% | 56.5% / -56.5% | 49.7% / -35.3% | 50.1% / -9.7% | 53.5% / -26.1% | 72.3% / -66.6% |
| oracle_weekday | 90.5% / -90.5% | 74.2% / -74.0% | 59.5% / -55.5% | 53.5% / -34.2% | 51.5% / -9.6% | 55.4% / -25.7% | 73.2% / -66.0% |

Cells: WAPE / bias on artificial days. Oracle rows know every masked day (imputation ceiling, not deployable).

## Detection. Status as of the development end (retrospective)

| Method | Stratum | Masks | Artificial days | TP | FN | FP | Precision | Recall | F1 | FP per 1,000 days | Run recall | >=50% found | Delay median (days) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| poisson | lt_0.25 | 400 | 1,215 | 777 | 438 | 2,480 | 23.9% | 64.0% | 34.7% | 3.99 | 41.2% | 41.2% | 13.0 |
| poisson | 0.25_0.50 | 400 | 1,988 | 1,877 | 111 | 1,665 | 53.0% | 94.4% | 67.9% | 2.57 | 82.5% | 82.5% | 9.5 |
| poisson | 0.50_1.00 | 400 | 3,171 | 3,171 | 0 | 761 | 80.6% | 100.0% | 89.3% | 1.22 | 99.2% | 99.2% | 6.0 |
| poisson | 1.00_2.00 | 400 | 4,174 | 4,174 | 0 | 387 | 91.5% | 100.0% | 95.6% | 0.62 | 100.0% | 100.0% | 6.0 |
| poisson | ge_2.00 | 400 | 5,819 | 5,819 | 0 | 162 | 97.3% | 100.0% | 98.6% | 0.26 | 100.0% | 100.0% | 6.0 |
| poisson | all_masks_pooled | 2000 | 16,367 | 15,818 | 549 | 5,455 | 74.4% | 96.6% | 84.0% | 1.73 | 84.6% | 84.6% | 6.0 |
| poisson | **portfolio-weighted** | | | | | | **55.6%** | **84.7%** | 65.1% | 2.42 | 73.1% | | |
| occurrence | lt_0.25 | 400 | 1,215 | 733 | 482 | 2,692 | 21.4% | 60.3% | 31.6% | 4.33 | 37.0% | 37.0% | 13.0 |
| occurrence | 0.25_0.50 | 400 | 1,988 | 1,812 | 176 | 1,676 | 51.9% | 91.1% | 66.2% | 2.59 | 76.8% | 76.8% | 10.0 |
| occurrence | 0.50_1.00 | 400 | 3,171 | 3,152 | 19 | 807 | 79.6% | 99.4% | 88.4% | 1.29 | 96.2% | 96.2% | 6.0 |
| occurrence | 1.00_2.00 | 400 | 4,174 | 4,171 | 3 | 391 | 91.4% | 99.9% | 95.5% | 0.62 | 99.8% | 99.8% | 6.0 |
| occurrence | ge_2.00 | 400 | 5,819 | 5,819 | 0 | 168 | 97.2% | 100.0% | 98.6% | 0.27 | 99.8% | 99.8% | 6.0 |
| occurrence | all_masks_pooled | 2000 | 16,367 | 15,687 | 680 | 5,734 | 73.2% | 95.8% | 83.0% | 1.82 | 81.9% | 81.9% | 6.0 |
| occurrence | **portfolio-weighted** | | | | | | **54.2%** | **82.4%** | 63.3% | 2.57 | 69.7% | | |

| Estimator | lt_0.25 | 0.25_0.50 | 0.50_1.00 | 1.00_2.00 | ge_2.00 | Pooled | Portfolio-weighted |
|---|---|---|---|---|---|---|---|
| none | 100.0% / -100.0% | 100.0% / -100.0% | 100.0% / -100.0% | 100.0% / -100.0% | 100.0% / -100.0% | 100.0% / -100.0% | 100.0% / -100.0% |
| poisson_mean | 97.2% / -97.2% | 83.0% / -83.0% | 65.2% / -65.0% | 52.3% / -38.1% | 52.5% / -13.3% | 57.1% / -30.4% | 78.6% / -73.1% |
| occurrence_mean | 97.7% / -97.7% | 83.8% / -83.8% | 65.4% / -65.2% | 52.4% / -38.2% | 52.5% / -13.3% | 57.2% / -30.5% | 79.1% / -73.5% |
| occurrence_weekday | 97.7% / -97.7% | 83.8% / -83.6% | 68.2% / -64.5% | 55.9% / -37.3% | 53.7% / -13.3% | 58.9% / -30.2% | 80.1% / -73.2% |
| oracle_mean | 90.8% / -90.8% | 74.7% / -74.7% | 56.5% / -56.5% | 49.7% / -35.3% | 50.1% / -9.7% | 53.5% / -26.1% | 72.3% / -66.6% |
| oracle_weekday | 90.5% / -90.5% | 74.2% / -74.0% | 59.5% / -55.5% | 53.5% / -34.2% | 51.5% / -9.6% | 55.4% / -25.7% | 73.2% / -66.0% |

Cells: WAPE / bias on artificial days. Oracle rows know every masked day (imputation ceiling, not deployable).

## Sensitivity: masked days whose original units were 0

These days are part of the artificial run but are neither positives nor negatives (section 3b). Counting their new flags as false positives gives the *literal* precision below (primary evaluation time).

| Method | Zero masked days newly flagged | Precision | Literal precision |
|---|---|---|---|
| poisson | 10,077 | 55.2% (weighted) | 33.1% (weighted) |
| occurrence | 9,608 | 54.0% (weighted) | 32.8% (weighted) |

## Breakdowns (primary time; cells with >= 30 masks)

| Dimension | Value | Method | Masks | Precision | Recall | Run recall | Imputation WAPE | Bias |
|---|---|---|---|---|---|---|---|---|
| cat_id | HOBBIES | poisson | 686 | 73.0% | 75.4% | 80.5% | 67.4% | -46.7% |
| cat_id | HOBBIES | occurrence | 686 | 72.4% | 73.5% | 76.7% | 67.8% | -47.1% |
| cat_id | HOUSEHOLD | poisson | 1314 | 80.3% | 78.7% | 86.8% | 58.9% | -35.9% |
| cat_id | HOUSEHOLD | occurrence | 1314 | 80.0% | 77.1% | 84.6% | 59.2% | -36.3% |
| state_id | CA | poisson | 826 | 80.7% | 79.4% | 87.0% | 58.7% | -37.1% |
| state_id | CA | occurrence | 826 | 80.6% | 78.4% | 84.6% | 58.9% | -37.2% |
| state_id | TX | poisson | 614 | 76.2% | 77.3% | 84.2% | 63.8% | -38.6% |
| state_id | TX | occurrence | 614 | 75.5% | 75.4% | 81.9% | 64.2% | -39.2% |
| state_id | WI | poisson | 560 | 75.8% | 75.3% | 81.4% | 63.0% | -43.0% |
| state_id | WI | occurrence | 560 | 75.0% | 72.6% | 77.9% | 63.5% | -43.5% |
| pattern | erratic | poisson | 55 | 80.1% | 79.7% | 92.7% | 68.6% | -40.5% |
| pattern | erratic | occurrence | 55 | 81.7% | 74.3% | 83.6% | 69.9% | -41.9% |
| pattern | intermittent | poisson | 683 | 59.6% | 69.9% | 68.7% | 67.4% | -43.8% |
| pattern | intermittent | occurrence | 683 | 58.6% | 68.0% | 66.5% | 67.8% | -44.2% |
| pattern | lumpy | poisson | 100 | 55.4% | 67.7% | 83.0% | 77.2% | -68.5% |
| pattern | lumpy | occurrence | 100 | 50.2% | 58.9% | 72.0% | 78.9% | -71.0% |
| pattern | smooth | poisson | 1162 | 87.8% | 80.9% | 93.7% | 58.7% | -36.5% |
| pattern | smooth | occurrence | 1162 | 87.9% | 79.8% | 91.7% | 58.9% | -36.7% |
| intermittent | False | poisson | 1217 | 87.5% | 80.9% | 93.7% | 59.2% | -36.7% |
| intermittent | False | occurrence | 1217 | 87.6% | 79.5% | 91.4% | 59.4% | -36.9% |
| intermittent | True | poisson | 783 | 59.1% | 69.6% | 70.5% | 68.6% | -46.9% |
| intermittent | True | occurrence | 783 | 57.6% | 66.9% | 67.2% | 69.2% | -47.6% |
| length_bin | 14-21 | poisson | 730 | 78.7% | 77.0% | 86.3% | 59.2% | -39.1% |
| length_bin | 14-21 | occurrence | 730 | 78.0% | 75.5% | 83.4% | 59.5% | -39.5% |
| length_bin | 22-28 | poisson | 672 | 81.3% | 83.3% | 91.5% | 61.1% | -34.9% |
| length_bin | 22-28 | occurrence | 672 | 80.6% | 81.9% | 90.3% | 61.3% | -35.2% |
| length_bin | 7-13 | poisson | 598 | 67.4% | 64.3% | 74.7% | 65.8% | -48.8% |
| length_bin | 7-13 | occurrence | 598 | 67.7% | 61.3% | 70.6% | 66.4% | -49.4% |

## Decision rule 1: production detector

Portfolio-weighted at the primary time: Poisson recall 60.2%, precision 55.2%; occurrence recall 57.3%, precision 54.0%. Drop (Poisson minus occurrence): recall 2.96 pp, precision 1.15 pp (limit 2.0 pp each).

**Result: Poisson stays** (production detector: `poisson`).

## Decision rule 2: where imputation is applied

Detector `poisson` + trailing mean, primary time. Impute only if precision >= 80.0%, run recall >= 50.0% and WAPE <= 90.0%.

| Stratum | Precision | Run recall | WAPE | Decision |
|---|---|---|---|---|
| lt_0.25 | 20.5% | 41.2% | 97.2% | withhold (keep observed POS; uncertainty flag) |
| 0.25_0.50 | 54.1% | 82.5% | 83.2% | withhold (keep observed POS; uncertainty flag) |
| 0.50_1.00 | 83.0% | 99.2% | 62.7% | impute |
| 1.00_2.00 | 93.8% | 100.0% | 57.8% | impute |
| ge_2.00 | 97.6% | 100.0% | 58.1% | impute |

**Result:** impute in ['0.50_1.00', '1.00_2.00', 'ge_2.00']; withhold in ['lt_0.25', '0.25_0.50'].

## Historical figure (v1, HISTORICAL, not re-measured)

The v1 experiment reported 97.2% precision; with matching counts it is 2,449 / (2,449 + 117) = 95.44% (withdrawn and corrected in evaluation plan v2.2 section 3b). The two experiments differ in design (v1: Poisson, end-of-data status, high-velocity series only) and are not comparable.
