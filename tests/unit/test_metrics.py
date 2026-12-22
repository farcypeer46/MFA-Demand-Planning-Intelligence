"""Metric tests: hand-computed fixtures (same numbers as the worked examples in docs/MFA_Solution_Handbook.md § Metric definitions) + properties."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.extra.numpy import arrays

from mfa.demand_forecasting import metrics as m

A = np.array([10.0, 0.0, 5.0, 20.0])
F = np.array([12.0, 1.0, 5.0, 15.0])


def test_wape_hand_computed():
    # |A-F| = 2 + 1 + 0 + 5 = 8 ; sum A = 35
    assert m.wape(A, F) == pytest.approx(8 / 35)
    assert m.accuracy_pct(A, F) == pytest.approx(1 - 8 / 35)


def test_mape_excludes_zero_actuals_and_counts_them():
    val, excluded = m.mape(A, F)
    assert excluded == 1
    assert val == pytest.approx(np.mean([2 / 10, 0 / 5, 5 / 20]))


def test_bias_sign_positive_when_over_forecast():
    # sum(F - A) = 33 - 35 = -2
    assert m.bias(A, F) == pytest.approx(-2 / 35)
    assert m.bias(np.array([10.0]), np.array([12.0])) > 0


def test_pinball_and_coverage():
    a = np.array([10.0, 10.0])
    assert m.pinball(a, np.array([8.0, 12.0]), 0.9) == pytest.approx((0.9 * 2 + 0.1 * 2) / 2)
    assert m.coverage(
        np.array([1.0, 5.0, 9.0]), np.array([0.0, 6.0, 8.0]), np.array([2.0, 7.0, 10.0])
    ) == pytest.approx(2 / 3)


def test_accuracy_floors_at_zero():
    assert m.accuracy_pct(np.array([1.0]), np.array([5.0])) == 0.0


def test_fva_positive_when_step_improves():
    assert m.fva(0.30, 0.25) == pytest.approx(0.05)


def test_tracking_signal_flags_persistent_under_forecast():
    a = np.tile(np.array([10.0] * 13), (1, 1))
    f = a - 3.0
    ts = m.tracking_signal(a, f)
    assert abs(ts[0]) > 4


def test_psi_zero_for_same_distribution_and_large_for_shift():
    rng = np.random.default_rng(0)
    x = rng.normal(size=5000)
    assert m.psi(x, x) == pytest.approx(0.0, abs=1e-9)
    assert m.psi(x, x + 2.0) > 0.25


pos = arrays(
    np.float64, st.integers(1, 30), elements=st.floats(0, 1e4, allow_nan=False, allow_subnormal=False)
)


@settings(max_examples=60, deadline=None)
@given(pos, st.floats(0, 1e3))
def test_wape_non_negative(a, shift):
    f = a + shift
    w = m.wape(a, f)
    assert np.isnan(w) or w >= 0


@settings(max_examples=60, deadline=None)
@given(pos, pos)
def test_bias_sign_flips_when_roles_swap(a, f):
    n = min(len(a), len(f))
    a, f = a[:n], f[:n]
    if a.sum() > 0 and f.sum() > 0:
        assert np.sign(m.bias(a, f)) == -np.sign(m.bias(f, a)) or m.bias(a, f) == 0


@settings(max_examples=60, deadline=None)
@given(pos)
def test_perfect_forecast_scores_perfectly(a):
    if a.sum() > 0:
        assert m.wape(a, a) == 0 and m.accuracy_pct(a, a) == 1 and m.bias(a, a) == 0


def test_wape_overflow_only_at_near_zero_actuals_and_stays_visible():
    # Root cause of the intermittent property-test RuntimeWarning: the `pos` strategy can draw the smallest normal
    # float (~2.2e-308) as total "actual units"; error / that total exceeds the float maximum. The overflow is
    # reported (warning + inf), never hidden or turned into 0 or NaN.
    tiny = np.finfo(float).tiny
    a, f = np.array([tiny]), np.array([tiny + 1000.0])
    with pytest.warns(RuntimeWarning, match="overflow"):
        assert m.wape(a, f) == np.inf
    with pytest.warns(RuntimeWarning, match="overflow"):
        assert m.bias(a, f) == np.inf
    with pytest.warns(RuntimeWarning, match="overflow"):
        assert m.accuracy_pct(a, f) == 0.0  # max(0, 1 - inf) = 0 by definition


def test_accuracy_is_nan_only_when_wape_is_undefined():
    assert np.isnan(m.accuracy_pct(np.zeros(3), np.ones(3)))  # sum A == 0: undefined, not 0


def test_no_overflow_at_realistic_unit_scale():
    # smallest positive real input is 0.5 units (imputed) / 1 unit (sold); even a 1e12-unit error stays finite
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        w = m.wape(np.array([0.5]), np.array([0.5 + 1e12]))
        b = m.bias(np.array([0.5]), np.array([0.5 + 1e12]))
    assert np.isfinite(w) and np.isfinite(b) and m.accuracy_pct(np.array([0.5]), np.array([1e12])) == 0.0


def test_registered_hand_example_eval_plan_v2_4_14_10():
    """A = [100, 200, 0, 50], F = [90, 240, 10, 40]: abs error 70, actual 350, WAPE 0.20, accuracy 0.80, bias 30/350,
    MAE 17.5, RMSE sqrt(475)."""
    from mfa.demand_forecasting.metrics import accuracy_pct, bias, mae, rmse, wape

    a = np.array([100.0, 200.0, 0.0, 50.0])
    f = np.array([90.0, 240.0, 10.0, 40.0])
    assert wape(a, f) == pytest.approx(0.20)
    assert accuracy_pct(a, f) == pytest.approx(0.80)
    assert bias(a, f) == pytest.approx(30 / 350)
    assert mae(a, f) == pytest.approx(17.5)
    assert rmse(a, f) == pytest.approx(np.sqrt(475))


def test_interval_summary_hand_case():
    from mfa.demand_forecasting.metrics import interval_summary

    a = np.array([5.0, 0.0, 12.0, 7.0])
    lo = np.array([4.0, 0.0, 6.0, 7.0])
    hi = np.array([8.0, 2.0, 10.0, 7.0])
    point = np.array([6.0, 3.0, 8.0, 7.0])
    s = interval_summary(a, lo, hi, point, alpha=0.2)
    assert s["coverage"] == pytest.approx(0.75) and s["under"] == 0 and s["over"] == pytest.approx(0.25)
    assert s["mean_width"] == pytest.approx((4 + 2 + 4 + 0) / 4)
    assert s["relative_width"] == pytest.approx(10 / 24)
    # Winkler: widths 10 + 2/0.2 x (12 - 10) = 10 + 20 = 30; scaled by sum A = 24
    assert s["winkler_scaled"] == pytest.approx(30 / 24)
    assert s["zero_width_share"] == pytest.approx(0.25) and s["point_outside_share"] == pytest.approx(0.25)
