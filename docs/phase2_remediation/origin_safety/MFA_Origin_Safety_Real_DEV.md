# Origin safety on real development data (OS-1)

Run `origin-safety-real-20261221T095326723227Z-25d010`. Real M5 development window only (last day 2016-02-19, week 264); frozen weeks were cut from the raw files first. 4,836 item x state series. For each origin the full Layer 1 was rebuilt with everything after the origin perturbed, and again with it removed. Every number below is a count of differing cells; the expected value is 0.

**Total unexpected differences: 0.**

## Origin week 240 (position 239); cells changed after the origin by the perturbation: 115,352

| Check | Perturbation | Truncation |
|---|---|---|
| y | 0 | 0 |
| y_raw | 0 | 0 |
| price | 0 | 0 |
| promo | 0 | 0 |
| price_cut | 0 | 0 |
| on_sale | 0 | 0 |
| stockout_days | 0 | 0 |
| launch | 0 | 0 |
| censored | 0 | 0 |
| segmentation | 0 | not compared |
| features_33cols | 0 | not compared |
| training_X_lgbm | 0 | not compared |
| training_y_lgbm | 0 | not compared |
| training_X_lgbm_est | 0 | not compared |
| training_y_lgbm_est | 0 | not compared |
| training_X_lgbm_avail | 0 | not compared |
| training_y_lgbm_avail | 0 | not compared |
| training_X_lgbm_promo_scenario | 0 | not compared |
| training_y_lgbm_promo_scenario | 0 | not compared |
| baseline_naive | 0 | not compared |
| baseline_snaive | 0 | not compared |
| baseline_ma8 | 0 | not compared |
| baseline_snaive_fiscal | 0 | not compared |
| baseline_snaive_event | 0 | not compared |
| planner_proxy_i0 | 0 | not compared |
| width | not compared | 0 |

## Origin week 248 (position 247); cells changed after the origin by the perturbation: 76,798

| Check | Perturbation | Truncation |
|---|---|---|
| y | 0 | 0 |
| y_raw | 0 | 0 |
| price | 0 | 0 |
| promo | 0 | 0 |
| price_cut | 0 | 0 |
| on_sale | 0 | 0 |
| stockout_days | 0 | 0 |
| launch | 0 | 0 |
| censored | 0 | 0 |
| segmentation | 0 | not compared |
| features_33cols | 0 | not compared |
| training_X_lgbm | 0 | not compared |
| training_y_lgbm | 0 | not compared |
| training_X_lgbm_est | 0 | not compared |
| training_y_lgbm_est | 0 | not compared |
| training_X_lgbm_avail | 0 | not compared |
| training_y_lgbm_avail | 0 | not compared |
| training_X_lgbm_promo_scenario | 0 | not compared |
| training_y_lgbm_promo_scenario | 0 | not compared |
| baseline_naive | 0 | not compared |
| baseline_snaive | 0 | not compared |
| baseline_ma8 | 0 | not compared |
| baseline_snaive_fiscal | 0 | not compared |
| baseline_snaive_event | 0 | not compared |
| planner_proxy_i0 | 0 | not compared |
| width | not compared | 0 |

## Origin week 256 (position 255); cells changed after the origin by the perturbation: 38,164

| Check | Perturbation | Truncation |
|---|---|---|
| y | 0 | 0 |
| y_raw | 0 | 0 |
| price | 0 | 0 |
| promo | 0 | 0 |
| price_cut | 0 | 0 |
| on_sale | 0 | 0 |
| stockout_days | 0 | 0 |
| launch | 0 | 0 |
| censored | 0 | 0 |
| segmentation | 0 | not compared |
| features_33cols | 0 | not compared |
| training_X_lgbm | 0 | not compared |
| training_y_lgbm | 0 | not compared |
| training_X_lgbm_est | 0 | not compared |
| training_y_lgbm_est | 0 | not compared |
| training_X_lgbm_avail | 0 | not compared |
| training_y_lgbm_avail | 0 | not compared |
| training_X_lgbm_promo_scenario | 0 | not compared |
| training_y_lgbm_promo_scenario | 0 | not compared |
| baseline_naive | 0 | not compared |
| baseline_snaive | 0 | not compared |
| baseline_ma8 | 0 | not compared |
| baseline_snaive_fiscal | 0 | not compared |
| baseline_snaive_event | 0 | not compared |
| planner_proxy_i0 | 0 | not compared |
| width | not compared | 0 |

## Origin week 263 (position 262); cells changed after the origin by the perturbation: 4,754

| Check | Perturbation | Truncation |
|---|---|---|
| y | 0 | 0 |
| y_raw | 0 | 0 |
| price | 0 | 0 |
| promo | 0 | 0 |
| price_cut | 0 | 0 |
| on_sale | 0 | 0 |
| stockout_days | 0 | 0 |
| launch | 0 | 0 |
| censored | 0 | 0 |
| segmentation | 0 | not compared |
| features_33cols | 0 | not compared |
| training_X_lgbm | 0 | not compared |
| training_y_lgbm | 0 | not compared |
| training_X_lgbm_est | 0 | not compared |
| training_y_lgbm_est | 0 | not compared |
| training_X_lgbm_avail | 0 | not compared |
| training_y_lgbm_avail | 0 | not compared |
| training_X_lgbm_promo_scenario | 0 | not compared |
| training_y_lgbm_promo_scenario | 0 | not compared |
| baseline_naive | 0 | not compared |
| baseline_snaive | 0 | not compared |
| baseline_ma8 | 0 | not compared |
| baseline_snaive_fiscal | 0 | not compared |
| baseline_snaive_event | 0 | not compared |
| planner_proxy_i0 | 0 | not compared |
| width | not compared | 0 |

Not compared on real data (covered by the fixture tests): agent views (OS-5), promotion records and information sets (OS-3), and features after truncation (the truncated build has no calendar after the origin).
