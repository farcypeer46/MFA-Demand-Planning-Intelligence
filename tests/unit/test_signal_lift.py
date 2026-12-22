"""Calibrated promo lift (A25): shrinkage, guard band, and origin safety."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from mfa.config import CalibrationCfg, SignalLiftCfg
from mfa.demand_forecasting.backtest import BacktestResult, calibrated_lift, lift_stats
from mfa.demand_forecasting.champion import assemble_champion as _assemble

CAL = CalibrationCfg(min_rows_per_horizon=200)


def assemble_champion(res: BacktestResult, choice: dict[str, str], cfg: SignalLiftCfg) -> None:
    _assemble(res, choice, cfg, CAL, 0.8)


CFG = SignalLiftCfg(lookback_weeks=52, shrink_cells=200, clip=[0.85, 1.15])


def test_no_history_means_no_adjustment() -> None:
    assert calibrated_lift(0.0, 0.0, 0, CFG) == 1.0


def test_shrinkage_hand_computed() -> None:
    # raw = 90/100 = 0.9; w = 200/(200+200) = 0.5; lift = 1 + 0.5 * (0.9 - 1) = 0.95
    assert calibrated_lift(90.0, 100.0, 200, CFG) == pytest.approx(0.95)


def test_guard_band_caps_overshoot() -> None:
    # raw = 0.3 with lots of evidence would cut the forecast by 70%; the band stops it at -15%
    assert calibrated_lift(30.0, 100.0, 100_000, CFG) == pytest.approx(0.85)
    assert calibrated_lift(300.0, 100.0, 100_000, CFG) == pytest.approx(1.15)


def _result(actual: np.ndarray, fcst: np.ndarray, known: np.ndarray, origins: list[int]) -> BacktestResult:
    n, O, H = actual.shape
    keys = pd.DataFrame(
        {"item_id": [f"I{i}" for i in range(n)], "cat_id": "C", "state_id": "S", "dept_id": "D"}
    )
    seg = np.full((n, O), "smooth", dtype=object)
    f = {"lgbm": fcst.copy(), "lgbm_signal": fcst.copy(), "snaive": fcst.copy()}
    return BacktestResult(
        origins=np.array(origins),
        window=np.array(["dev"] * O),
        block=np.zeros(O, dtype=int),
        H=H,
        keys=keys,
        forecasts=f,
        p10={"lgbm": fcst * 0.5, "lgbm_signal": fcst * 0.5},
        p90={"lgbm": fcst * 1.5, "lgbm_signal": fcst * 1.5},
        raw_p10={"lgbm": fcst * 0.5},
        raw_p90={"lgbm": fcst * 1.5},
        actual=actual,
        actual_raw=actual,
        scored=np.isfinite(actual),
        segment=seg,
        abc=seg,
        xyz=seg,
        promo_target=known,
        known_promo=known,
        price_target=np.ones_like(actual),
    )


def test_lift_uses_only_realized_signal_weeks() -> None:
    # origin 10 forecasts weeks 11..12; origin 20 forecasts 21..22. At origin 10 nothing is realized yet.
    n, H = 1, 2
    actual = np.array([[[50.0, 50.0], [100.0, 100.0]]])
    fcst = np.full((n, 2, H), 100.0)
    known = np.ones((n, 2, H), dtype=bool)
    res = _result(actual, fcst, known, [10, 20])
    res.forecasts["champion"] = fcst
    assert lift_stats(res, 10, 52) == (0.0, 0.0, 0)
    # at origin 20 the weeks 11..12 from origin 10 are realized: actual 100 vs forecast 200
    assert lift_stats(res, 20, 52) == (100.0, 200.0, 2)


def test_future_actuals_do_not_change_earlier_lift() -> None:
    n, H = 1, 2
    fcst = np.full((n, 2, H), 100.0)
    known = np.ones((n, 2, H), dtype=bool)
    a1 = np.array([[[50.0, 50.0], [100.0, 100.0]]])
    a2 = a1.copy()
    a2[:, 1, :] = 1_000.0  # change only what origin 20 is trying to forecast
    lifts = []
    for a in (a1, a2):
        res = _result(a, fcst, known, [10, 20])
        assemble_champion(res, {"smooth": "lgbm"}, CFG)
        assert res.signal_lift is not None
        lifts.append(res.signal_lift.copy())
    np.testing.assert_array_equal(lifts[0], lifts[1])
    assert lifts[0][0, 0, 0] == 1.0  # no history at the first origin


def test_lift_applies_only_where_signal_known() -> None:
    n, H = 2, 2
    actual = np.full((n, 2, H), 50.0)
    fcst = np.full((n, 2, H), 100.0)
    known = np.zeros((n, 2, H), dtype=bool)
    known[0] = True
    res = _result(actual, fcst, known, [10, 20])
    assemble_champion(res, {"smooth": "lgbm"}, CFG)
    np.testing.assert_array_equal(res.forecasts["champion_signal"][1], res.forecasts["champion"][1])
    assert res.forecasts["champion_signal"][0, 1, 0] < res.forecasts["champion"][0, 1, 0]
    assert res.forecasts["champion_signal"][0, 1, 0] >= 0.85 * res.forecasts["champion"][0, 1, 0]
