"""Causal stockout and extended-zero status (ADR-016): detection math, boundaries, closures and origin safety."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from mfa.ingestion.availability import (
    NEVER,
    AvailabilityIndex,
    DetectionParams,
    detect_panel,
    detection_length_occurrence,
    detection_length_poisson,
    series_runs,
    velocity_stratum,
)
from mfa.ingestion.trading import CLOSED, OPEN, UNKNOWN, trading_status
from mfa.ingestion.unconstrain import detect_false_zeros

P = DetectionParams(
    min_run_days=7,
    trailing_days=28,
    min_history_days=14,
    min_positive_days=1,
    p_threshold=0.01,
    max_run_days=28,
)
STRATA = ["lt_0.25", "0.25_0.50", "0.50_1.00", "1.00_2.00", "ge_2.00"]


def _panel(units: np.ndarray, eligible: np.ndarray | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    n, d = units.shape
    elig = np.ones_like(units, dtype=bool) if eligible is None else eligible
    day_week = np.arange(d) // 7
    index = pd.DataFrame({"item_id": [f"I{i}" for i in range(n)], "store_id": "S_1", "state_id": "CA"})
    days = pd.DataFrame({"date": pd.date_range("2011-01-29", periods=d)})
    return detect_panel(units, elig, day_week, index, days, P)


def test_detection_lengths_match_closed_forms():
    lam = 3.0
    ell = detection_length_poisson(lam, P)
    assert math.exp(-lam * ell) < 0.01 and (ell == 7 or math.exp(-lam * (ell - 1)) >= 0.01)
    assert detection_length_poisson(0.1, P) == 47  # exp(-0.1 x 46) = 0.0101 >= 0.01; exp(-0.1 x 47) < 0.01
    p = 0.3
    lo = detection_length_occurrence(p, P)
    assert (1 - p) ** lo < 0.01 and (1 - p) ** (lo - 1) >= 0.01
    assert detection_length_occurrence(1.0, P) == 7  # p = 1: any zero is improbable; minimum length rules
    assert detection_length_occurrence(0.0, P) == NEVER  # p = 0: never flagged
    assert detection_length_poisson(0.0, P) == NEVER


def test_occurrence_does_not_assume_single_unit_sales():
    """Same mean (lambda = 1) but sold in lumps on 10% of days: Poisson flags a 7-day gap, occurrence does not."""
    assert detection_length_poisson(1.0, P) == 7
    assert detection_length_occurrence(0.1, P) == 44


def test_velocity_strata_edges():
    assert velocity_stratum(np.array([0.1, 0.25, 0.49, 0.5, 1.99, 2.0])).tolist() == [
        "lt_0.25", "0.25_0.50", "0.25_0.50", "0.50_1.00", "1.00_2.00", "ge_2.00",
    ]  # fmt: skip


def _status_series(units_row: np.ndarray, method: str = "poisson") -> list[str]:
    run = series_runs(units_row, np.ones_like(units_row, dtype=bool), P)[0]
    return [run.status_at(int(d), method, P.max_run_days) for d in run.days]


def test_day_6_to_7_and_day_28_to_29_transitions():
    units = np.full(100, 3.0)
    units[40:80] = 0  # 40-day zero run
    st = _status_series(units)
    assert st[5] == "none" and st[6] == "suspected_stockout"  # 6th zero day: not yet; 7th: flagged
    assert st[27] == "suspected_stockout" and st[28] == "suspected_assortment_gap"  # day 28 -> 29


def test_status_at_an_origin_never_uses_the_eventual_run_length():
    short, long_ = np.full(100, 3.0), np.full(100, 3.0)
    short[40:50] = 0  # 10-day stockout
    long_[40:80] = 0  # same start, becomes an extended zero period
    r_short = series_runs(short, np.ones(100, dtype=bool), P)[0]
    r_long = series_runs(long_, np.ones(100, dtype=bool), P)[0]
    for d in range(40, 50):  # identical status on every day both runs have observed
        assert r_short.status_at(d, "poisson", 28) == r_long.status_at(d, "poisson", 28)


def test_runs_need_history_and_a_positive_day():
    units = np.zeros(60)
    units[:10] = 3.0
    units[10:30] = 0  # only 10 history days < 14
    assert series_runs(units, np.ones(60, dtype=bool), P) == []
    units2 = np.zeros(60)
    assert series_runs(units2, np.ones(60, dtype=bool), P) == []  # no positive day: lambda = 0


def test_ineligible_days_neither_extend_nor_break_a_run():
    units = np.full(80, 3.0)
    units[40:47] = 0
    elig = np.ones(80, dtype=bool)
    elig[43] = False  # a closed day inside the run (its units are not zero-tested)
    units_with_sale_on_closed = units.copy()
    units_with_sale_on_closed[43] = 5.0  # sales on a closed/unknown day do not break the run either
    for u in (units, units_with_sale_on_closed):
        runs = series_runs(u, elig, P)
        assert len(runs) == 0 or runs[0].length == 6  # 6 eligible zero days: below the 7-day minimum
    units[47] = 0
    run = series_runs(units, elig, P)[0]
    assert run.length == 7 and 43 not in run.days.tolist()


def test_lambda_is_p_times_m():
    units = np.tile([0.0, 0.0, 6.0, 0.0], 20)  # p = 0.25, m = 6, lambda = 1.5
    units[40:60] = 0
    run = series_runs(units, np.ones(80, dtype=bool), P)[0]
    assert math.isclose(run.lam, run.p_hat * run.m_hat)


def test_final_poisson_status_reproduces_the_historical_detector():
    """Closures disabled: the causal detector's status at the data end equals the historical Poisson detector."""
    rng = np.random.default_rng(3)
    units = rng.poisson(rng.uniform(0.2, 4, size=(40, 1)), size=(40, 400)).astype(float)
    for i in range(0, 40, 3):
        s = int(rng.integers(30, 300))
        units[i, s : s + int(rng.integers(7, 60))] = 0
    on_sale = rng.random((40, 400)) > 0.02
    hist = detect_false_zeros(units, on_sale, 7, 28, 0.01, 28)
    runs, _rw = _panel(units, on_sale)
    final = runs[runs["detect_day_poisson"] >= 0]
    stock = final[final["length"] <= 28]
    got = sorted(zip(stock["series"], stock["start_day"], stock["length"], strict=True))
    want = sorted((i, s, ln) for i, s, ln, _lam, _p in hist.runs)
    assert got == want
    assert len(final[final["length"] > 28]) == hist.inactive_runs
    for (i, s, _ln), lam in zip(want, [r[3] for r in sorted(hist.runs)], strict=True):
        row = stock[(stock["series"] == i) & (stock["start_day"] == s)]
        assert math.isclose(float(row["lam"].iloc[0]), lam)


def _index(
    runs: pd.DataFrame, rw: pd.DataFrame, n: int, W: int, method: str = "poisson"
) -> AvailabilityIndex:
    keys = pd.DataFrame({"item_id": [f"I{i}" for i in range(n)], "state_id": "CA"})
    return AvailabilityIndex.build(runs, rw, keys, W, method, 28, STRATA)


def test_weekly_asof_is_invariant_to_future_data():
    rng = np.random.default_rng(5)
    base = rng.poisson(2.0, size=(6, 280)).astype(float)
    base[0, 100:112] = 0
    base[1, 150:200] = 0
    for T in (14, 15, 16, 21, 28, 33):  # weeks around both runs
        cut = (T + 1) * 7
        alt = base.copy()
        alt[:, cut:] = rng.poisson(0.3, size=alt[:, cut:].shape)  # different future
        alt[:, cut : cut + 30] = 0  # extend every series with a long zero run after the origin
        a = _index(*_panel(base), 6, 40).weekly_asof(T)
        b = _index(*_panel(alt), 6, 40).weekly_asof(T)
        for x, y in zip(a, b, strict=True):
            assert np.array_equal(x[:, : T + 1], y[:, : T + 1])
            assert not x[:, T + 1 :].any() and not y[:, T + 1 :].any()


def test_imputation_withdrawn_once_the_run_exceeds_28_days():
    units = np.full((1, 280), 3.0)
    units[0, 70:120] = 0  # starts week 10, day 29 of the run falls in week 14
    idx = _index(*_panel(units), 1, 40)
    imp13, so13, ext13 = idx.weekly_asof(13)
    assert imp13[0, 10:14].sum() > 0 and so13[0, 10:14].sum() == 28 and ext13.sum() == 0
    imp14, so14, ext14 = idx.weekly_asof(14)
    assert imp14.sum() == 0 and so14.sum() == 0 and ext14[0, 10:15].sum() == 35
    # the earlier snapshot is not rewritten by the later transition
    assert np.array_equal(idx.weekly_asof(13)[0], imp13)


def test_withheld_strata_keep_observed_pos():
    units = np.full((1, 280), 3.0)
    units[0, 70:84] = 0
    runs, rw = _panel(units)
    keys = pd.DataFrame({"item_id": ["I0"], "state_id": "CA"})
    withheld = AvailabilityIndex.build(runs, rw, keys, 40, "poisson", 28, [])
    imp, so, _ = withheld.weekly_asof(39)
    assert imp.sum() == 0 and so.sum() == 14  # status still reported, imputation withheld


def test_trading_status_closed_and_unknown():
    days = pd.DataFrame(
        {"date": pd.to_datetime(["2015-12-24", "2015-12-25", "2015-03-24"]), "d": ["a", "b", "c"]}
    )
    st = trading_status(days, ["TX_2", "CA_1"], ["12-25"], [("TX_2", "2015-03-24")])
    assert st.tolist() == [[OPEN, CLOSED, UNKNOWN], [OPEN, CLOSED, OPEN]]


@pytest.mark.parametrize("method", ["poisson", "occurrence"])
def test_both_methods_produce_known_from_days(method):
    units = np.full((1, 280), 3.0)
    units[0, 70:90] = 0
    runs, _ = _panel(units)
    d = int(runs[f"detect_day_{method}"].iloc[0])
    assert 70 + 6 <= d < 90  # never before the 7th zero day
