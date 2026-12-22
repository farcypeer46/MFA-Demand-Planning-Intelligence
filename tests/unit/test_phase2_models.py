"""Phase 2 remediation, Checkpoints C and D (eval plan v2.4 14.3-14.5, 14.9; ADR-021/022/025). SYNTHETIC data only."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from mfa.config import load_config
from mfa.demand_forecasting import baselines as bl
from mfa.demand_forecasting.backtest import CHALLENGERS, REFERENCE, SCENARIO, model_registry, training_matrix
from mfa.demand_forecasting.npi import npi_analogue
from mfa.demand_forecasting.segment import abc_class, champion_segment, high_revenue, pattern_at, xyz_class
from mfa.feature_engineering.build import (
    AVAILABILITY_FEATURES,
    FEATURES_A,
    FEATURES_C,
    LEGACY_FEATURES,
    SCENARIO_FEATURES,
    make_codes,
)
from mfa.ingestion.synthetic import make_bundle
from mfa.pipeline import load_arrays, step_data

H = 8


def staggered_launches(bundle, launches: dict[int, int]):
    """Items (by order) launched at the given weeks: no sale and no price before the launch week (not censored)."""
    from mfa.ingestion.adapters.base import RawBundle

    sales, prices = bundle.sales.copy(), bundle.prices.copy()
    dcols = [c for c in sales.columns if c.startswith("d_")]
    items = list(dict.fromkeys(sales["item_id"]))
    first_wk = int(bundle.calendar["wm_yr_wk"].min())
    for k, wk in launches.items():
        rows = sales["item_id"] == items[k]
        sales.loc[rows, dcols[: wk * 7]] = 0.0
        prices = prices[~((prices["item_id"] == items[k]) & (prices["wm_yr_wk"] < first_wk + wk))]
    return RawBundle(sales=sales, calendar=bundle.calendar, prices=prices.reset_index(drop=True))


@pytest.fixture(scope="module")
def npi_arr(tmp_path_factory):
    cfg = load_config(root=Path(tmp_path_factory.mktemp("npi")))
    b = make_bundle(n_items=8, n_weeks=130, seed=23, partial_days=2)
    step_data(cfg, download=False, bundle=staggered_launches(b, {1: 20, 2: 30, 3: 40, 4: 50, 5: 60}))
    return load_arrays(cfg)


@pytest.fixture(scope="module")
def arr(tmp_path_factory):
    cfg = load_config(root=Path(tmp_path_factory.mktemp("models")))
    step_data(cfg, download=False, bundle=make_bundle(n_items=6, n_weeks=130, seed=21, partial_days=2))
    return load_arrays(cfg)


# --- C: feature sets and information sets ---------------------------------------------------------------------------
def test_feature_sets_match_the_registered_lists():
    assert len(FEATURES_A) == 30 and len(set(FEATURES_A)) == 30
    for removed in ("known_ratio", "known_promo", "stockout_last"):
        assert removed not in FEATURES_A and removed in LEGACY_FEATURES
    assert {"price_cut_last", "promo_share_13"} <= set(FEATURES_A)
    assert [*FEATURES_A, *AVAILABILITY_FEATURES] == FEATURES_C and len(AVAILABILITY_FEATURES) == 3
    assert [*FEATURES_A, "known_ratio", "known_promo"] == SCENARIO_FEATURES


def test_training_approaches_differ_by_exactly_one_registered_change(arr):
    cfg = load_config()
    codes = make_codes(arr)
    T0 = 110
    Xa, ya = training_matrix(arr, None, codes, T0, cfg, REFERENCE)
    Xb, yb = training_matrix(arr, None, codes, T0, cfg, CHALLENGERS["lgbm_est"])
    Xc, yc = training_matrix(arr, None, codes, T0, cfg, CHALLENGERS["lgbm_avail"])
    Xs, ys = training_matrix(arr, None, codes, T0, cfg, SCENARIO)
    assert np.array_equal(Xa, Xb, equal_nan=True)  # B: same features
    assert np.array_equal(Xa, Xc[:, : len(FEATURES_A)], equal_nan=True) and Xc.shape[1] == len(FEATURES_C)
    assert np.array_equal(ya, yc) and np.array_equal(ya, ys)  # A and C: POS labels
    assert (yb >= ya).all() and np.isfinite(yb).all()  # B labels = POS + imputation as known at T0
    assert Xs.shape[1] == len(SCENARIO_FEATURES)
    assert CHALLENGERS["lgbm_median"].objective == "l1" and REFERENCE.objective == "tweedie"


def test_every_model_carries_track_information_set_history_and_target():
    cfg = load_config()
    names = [
        "lgbm",
        "lgbm_est",
        "lgbm_avail",
        "lgbm_median",
        "lgbm_signal",
        "lgbm_promo_baseline",
        "snaive",
        "npi_analogue",
    ]
    reg = model_registry(names, cfg)
    assert (
        reg["lgbm"]["track"] == "A"
        and reg["lgbm_signal"]["track"] == "B"
        and reg["lgbm_promo_baseline"]["track"] == "B"
    )
    assert reg["lgbm_est"]["training_target"].startswith("estimated demand")
    assert reg["lgbm_median"]["objective"] == "l1"
    assert all(v["history_input"] == "pos" for v in reg.values())


# --- D: segmentation (P2-16), ABC (P2-25), aligned seasonal naive (P2-19), NPI analogue (P2-20) ----------------------
def test_post_launch_segmentation_labels():
    T, window = 60, 52
    y = np.zeros((5, 61))
    launch = np.array([51, 61, 0, 0, 0])  # 61 > T: not launched
    y[0, 51:61] = 4.0  # launched 10 weeks ago, sells every week: smooth (pre-launch zeros are not periods)
    y[2, 30] = 3.0  # one selling week in the window
    y[4, 9:61:2] = [1.0, 9.0] * 13  # alternating sizes: intermittent-lumpy territory
    lab = pattern_at(y, launch, T, window, 1.32, 0.49)
    assert lab[0] == "smooth" and lab[1] == "not_launched" and lab[2] == "insufficient_evidence"
    assert lab[3] == "inactive_52w" and lab[4] in ("lumpy", "intermittent")
    seg = champion_segment(lab, launch, np.array([False, False, True, True, True]), T, 26)
    assert seg[0] == "npi" and seg[2] == "insufficient_evidence"


def test_xyz_uses_the_post_launch_window_and_mean_zero_is_z():
    w = np.array([[0.0, 0.0, 5.0, 5.0], [0.0, 0.0, 0.0, 0.0]])
    inside = np.array([[False, False, True, True], [True, True, True, True]])
    assert xyz_class(w, [0.5, 1.0], inside).tolist() == ["X", "Z"]


def test_abc_ties_break_by_item_then_state_and_zero_revenue_is_c():
    rev = np.array([10.0, 10.0, 80.0, 0.0])
    item = np.array(["B", "A", "C", "D"])
    state = np.array(["CA", "CA", "TX", "WI"])
    # order: C (80), A (10, tie broken by item), B (10), D (0). Shares before: 0, 0.8, 0.9, 1.0
    assert abc_class(rev, [0.80, 0.95], item, state).tolist() == ["B", "B", "A", "C"]
    assert high_revenue(rev, 0.10, item, state).tolist() == [
        False,
        False,
        True,
        False,
    ]  # ceil(0.4) = 1 series


def test_aligned_seasonal_naive_sources_and_fallbacks(arr):
    T = 100
    src = np.full(arr.W, -1)
    src[T + 1] = T + 1 - 53  # a different last-year week for h = 1
    src[T + 2] = T + 5  # a future source falls back to t - 52
    out = bl.snaive_aligned(arr, [T], H, src)
    a = arr.at(T)
    launched = a.launch <= T + 1 - 53
    np.testing.assert_allclose(out[launched, 0, 0], a.y[launched, T + 1 - 53])
    snaive = bl.simple_baselines(arr, [T], H)["snaive"]
    np.testing.assert_allclose(
        out[:, 0, 1:], snaive[:, 0, 1:]
    )  # missing / future sources: t - 52 (MA8 pre-launch)


def test_npi_analogue_matches_an_independent_calculation(npi_arr):
    arr = npi_arr
    cfg = load_config().settings.forecast.npi_analogue.model_copy(update={"min_analogues": 1})
    new = int(np.argmax(arr.launch))  # the synthetic NPI item (launches 20 weeks before the end)
    L = int(arr.launch[new])
    T = L + 3
    fc, info = npi_analogue(arr, [T], H, cfg, 26)
    assert info.npi_series_cells >= 1 and info.fallback_ma8 == 0
    assert np.isnan(fc[0, 0, 0])  # a left-censored series is not NPI: no analogue forecast
    a = arr.at(T)
    k = T - L + 1
    need = k - 1 + H
    keys = arr.keys
    same = (keys["dept_id"] == keys["dept_id"][new]) & (keys["state_id"] == keys["state_id"][new])
    pool = [j for j in range(arr.n) if j != new and not a.censored[j] and a.launch[j] + need <= T and same[j]]
    assert pool
    prof = np.mean([[a.y_raw[j, a.launch[j] + age] for age in range(need + 1)] for j in pool], axis=0)
    s_ = sum(a.y_raw[new, L : L + k]) / sum(prof[:k])
    s_ = min(max(s_, 0.2), 5.0)
    w = k / (k + 4)
    want = [prof[k - 1 + h] * (1 + w * (s_ - 1)) for h in range(1, H + 1)]
    np.testing.assert_allclose(fc[new, 0], want)


def test_npi_analogue_falls_back_to_ma8_without_enough_analogues(npi_arr):
    arr = npi_arr
    cfg = load_config().settings.forecast.npi_analogue.model_copy(update={"min_analogues": 10_000})
    new = int(np.argmax(arr.launch))
    T = int(arr.launch[new]) + 5
    fc, info = npi_analogue(arr, [T], H, cfg, 26)
    a = arr.at(T)
    lo = max(T - 7, int(a.launch[new]))
    assert info.fallback_ma8 >= 1 and fc[new, 0, 0] == pytest.approx(float(np.mean(a.y_raw[new, lo : T + 1])))
