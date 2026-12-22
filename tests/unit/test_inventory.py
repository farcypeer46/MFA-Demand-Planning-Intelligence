from __future__ import annotations

import numpy as np
import pytest

from mfa.inventory_simulation.simulate import safety_stock, z_value


def test_safety_stock_hand_case():
    # CLAUDE.md: z = 1.645, sigma = 5, L + R = 9 -> SS = 24.7
    assert float(safety_stock(1.645, np.array([5.0]), 8, 1)[0]) == pytest.approx(24.675, abs=1e-3)


def test_z_values():
    assert z_value(0.95) == pytest.approx(1.645, abs=1e-3)
    assert z_value(0.90) < z_value(0.95) < z_value(0.98)


# --- eval plan v2.4 14.13 (ADR-026): sigma maturity (acceptance test 3), validation (P2-26), hand ledger -----------
from dataclasses import replace  # noqa: E402

import pandas as pd  # noqa: E402

from mfa.demand_forecasting.backtest import BacktestResult  # noqa: E402
from mfa.inventory_simulation.simulate import (  # noqa: E402
    InventoryInputError,
    InvSettings,
    Population,
    match_fill_rate,
    matured_sigma,
    simulate,
    validate,
)

ST = InvSettings(
    lead_time=2,
    review=1,
    warmup=0,
    margin=0.35,
    carrying_rate=0.25,
    history_weeks=3,
    sigma_window=26,
    sigma_min=4,
    opening_multiplier=1.0,
    min_weeks_since_launch=0,
    excess_cover=8,
)


class _Arr:
    """Minimal stand-in exposing observed POS history (all sigma needs for its fallback)."""

    def __init__(self, y_raw: np.ndarray) -> None:
        self.y_raw = y_raw


def _res(actual: np.ndarray, fc: np.ndarray, origins: list[int]) -> BacktestResult:
    n, O, H = actual.shape
    seg = np.full((n, O), "smooth", dtype=object)
    keys = pd.DataFrame(
        {"item_id": [f"I{i}" for i in range(n)], "state_id": "S", "cat_id": "C", "dept_id": "D"}
    )
    return BacktestResult(
        origins=np.array(origins),
        window=np.array(["dev"] * O),
        block=np.zeros(O, dtype=int),
        H=H,
        keys=keys,
        forecasts={"m": fc},
        p10={},
        p90={},
        actual=actual,
        actual_raw=actual,
        scored=np.ones_like(actual, bool),
        segment=seg,
        abc=seg,
        xyz=seg,
        promo_target=np.zeros_like(actual, bool),
        known_promo=np.zeros_like(actual, bool),
        price_target=np.ones_like(actual),
        eligible=np.ones_like(actual, bool),
    )


def test_sigma_at_T_unchanged_when_the_T_plus_1_actual_changes():
    rng = np.random.default_rng(1)
    n, O, H = 3, 30, 8
    origins = list(range(100, 100 + O))
    actual = rng.poisson(5, (n, O, H)).astype(float)
    fc = np.full((n, O, H), 5.0)
    hist = rng.poisson(5, (n, 200)).astype(float)
    k = 20  # decision origin index; T = 120
    s1, _ = matured_sigma(_res(actual, fc, origins), _Arr(hist), "m", 2, np.arange(O), ST)
    a2 = actual.copy()
    a2[:, k, 0] += 100  # the T+1 actual (lag-1 cell of origin T)
    a2[:, k - 1, 1] += 100  # also lag 2 of origin T-1 (matures at T+1)
    s2, _ = matured_sigma(_res(a2, fc, origins), _Arr(hist), "m", 2, np.arange(O), ST)
    np.testing.assert_array_equal(s1[:, : k + 1], s2[:, : k + 1])
    assert not np.array_equal(s1[:, k + 1 :], s2[:, k + 1 :])  # it matures later and is used then


def test_sigma_fallback_uses_history_known_at_T_only():
    n, O, H = 2, 3, 8
    origins = [100, 101, 102]
    actual = np.full((n, O, H), 9.0)
    hist = np.zeros((n, 200))
    hist[:, 98:101] = 4.0  # history weeks 98..100 known at T = 100
    hist[:, 101:] = 1000.0  # later weeks must not reach the fallback at T = 100
    s, fb = matured_sigma(
        _res(actual, np.full((n, O, H), 5.0), origins), _Arr(hist), "m", 2, np.array([0]), ST
    )
    assert fb.all() and np.allclose(s[:, 0], 2.0)


def test_validation_raises_instead_of_converting_to_zero():
    n, O, H = 2, 4, 8
    actual = np.full((n, O, H), 3.0)
    fc = np.full((n, O, H), 3.0)
    pop = Population(
        series=np.ones(n, bool),
        steps=np.arange(O),
        unit_cost=np.ones(n),
        opening=np.ones(n),
        no_price_weeks=0,
    )
    validate(_res(actual, fc, [10, 11, 12, 13]), ["m"], pop, ST)
    bad = fc.copy()
    bad[0, 1, 0] = np.nan
    with pytest.raises(InventoryInputError, match="non-finite"):
        validate(_res(actual, bad, [10, 11, 12, 13]), ["m"], pop, ST)
    neg = actual.copy()
    neg[1, 2, 0] = -1
    with pytest.raises(InventoryInputError, match="non-negative"):
        validate(_res(neg, fc, [10, 11, 12, 13]), ["m"], pop, ST)
    with pytest.raises(InventoryInputError, match="consecutive"):
        validate(_res(actual, fc, [10, 11, 13, 14]), ["m"], pop, ST)
    with pytest.raises(InventoryInputError, match="horizon"):
        validate(_res(actual, fc, [10, 11, 12, 13]), ["m"], pop, replace(ST, lead_time=8))
    with pytest.raises(InventoryInputError, match="unit costs"):
        validate(_res(actual, fc, [10, 11, 12, 13]), ["m"], replace(pop, unit_cost=np.array([1.0, 0.0])), ST)


def test_hand_computed_ledger_one_series():
    """L = 2, R = 1, z = 0 (SS = 0), forecast 10 per week, opening 30, demand 12, 8, 15, 10.
    k0: IP 30, S 30, order 0; demand 12 -> 18. k1: IP 18, S 30, order 12 (usable k3); demand 8 -> 10.
    k2: IP 10 + 12 = 22, order 8 (usable k4); demand 15 -> served 10, lost 5 -> 0.
    k3: receipt 12; IP 12 + 8 = 20, order 10; demand 10 -> 2."""
    actual = np.zeros((1, 4, 8))
    actual[0, :, 0] = [12, 8, 15, 10]
    fc = np.full((1, 4, 8), 10.0)
    pop = Population(
        series=np.array([True]),
        steps=np.arange(4),
        unit_cost=np.array([2.0]),
        opening=np.array([30.0]),
        no_price_weeks=0,
    )
    r = simulate(_res(actual, fc, [0, 1, 2, 3]), "m", 0.0, pop, np.zeros((1, 4)), ST, ledger=True)
    led = r.ledger
    assert led["order"].tolist() == [0.0, 12.0, 8.0, 10.0]
    assert led["receipt"].tolist() == [0.0, 0.0, 0.0, 12.0]
    assert led["served"].tolist() == [12.0, 8.0, 10.0, 10.0]
    assert led["on_hand_end"].tolist() == [18.0, 10.0, 0.0, 2.0]
    t = r.totals(ST)
    assert t["fill_rate"] == pytest.approx(40 / 45)
    assert t["cycle_service"] == pytest.approx(3 / 4)
    assert t["avg_inventory_usd"] == pytest.approx(2.0 * (18 + 10 + 0 + 2) / 4)


def test_match_interpolates_in_z_and_never_extrapolates():
    g = pd.DataFrame(
        {"z": [0.0, 1.0, 2.0], "fill_rate": [0.90, 0.94, 0.98], "avg_inventory_usd": [100.0, 140.0, 200.0]}
    )
    m = match_fill_rate(g, 0.95)
    assert (
        m["available"]
        and m["z"] == pytest.approx(1.25)
        and m["interpolated_inventory_usd"] == pytest.approx(155.0)
    )
    assert not match_fill_rate(g, 0.99)["available"]
    g2 = g.assign(fill_rate=[0.90, 0.96, 0.95])
    assert match_fill_rate(g2, 0.955)["monotone_grid"] is False
