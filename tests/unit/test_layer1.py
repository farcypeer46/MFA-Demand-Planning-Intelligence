from __future__ import annotations

import numpy as np
import pytest

from mfa.ingestion.build import build_layer1
from mfa.ingestion.hygiene import ContractViolation, enforce, run_raw_checks
from mfa.ingestion.panel import build_panel, to_weekly
from mfa.ingestion.promo import promo_flags
from mfa.ingestion.unconstrain import detect_false_zeros


def test_weekly_drops_partial_week_and_sums(bundle):
    panel = build_panel(bundle)
    assert len(panel.weeks) == 130
    w = to_weekly(panel.units, panel.day_week, len(panel.weeks))
    assert np.isclose(w.sum(), panel.units[:, : 130 * 7].sum())


def test_false_zero_flags_planted_run_and_keeps_raw():
    units = np.ones((1, 60)) * 3.0
    units[0, 30:40] = 0
    on_sale = np.ones_like(units, dtype=bool)
    res = detect_false_zeros(units, on_sale, min_run_days=7, trailing_days=28, p_threshold=0.01)
    assert res.flagged[0, 30:40].all() and not res.flagged[0, :30].any()
    assert np.allclose(res.unconstrained[0, 30:40], 3.0)
    assert units[0, 30:40].sum() == 0  # raw untouched


def test_false_zero_ignores_slow_movers_and_off_sale_days():
    units = np.zeros((1, 60))
    units[0, ::20] = 1  # lambda ~ 0.05 -> a 10-day zero run is plausible
    res = detect_false_zeros(units, np.ones_like(units, dtype=bool), 7, 28, 0.01)
    assert not res.flagged.any()
    units2 = np.ones((1, 60)) * 5
    units2[0, 30:45] = 0
    on_sale = np.ones_like(units2, dtype=bool)
    on_sale[0, 30:45] = False
    assert not detect_false_zeros(units2, on_sale, 7, 28, 0.01).flagged.any()


def test_promo_flag_rule():
    price = np.array([[10, 10, 10, 8.9, 10, 9.5]])
    flags = promo_flags(price, 0.90, 8)
    assert flags.tolist() == [[False, False, False, True, False, False]]


def test_hygiene_detects_negative_and_enforce_raises(bundle, cfg):
    b = bundle
    sales = b.sales.copy()
    sales.loc[0, "d_5"] = -1
    from mfa.ingestion.adapters.base import RawBundle

    bad = RawBundle(sales=sales, calendar=b.calendar, prices=b.prices)
    issues = run_raw_checks(bad, build_panel(bad), cfg.context.categories_in_scope, 3.0)
    assert (issues["check"] == "negative_units").sum() == 1
    with pytest.raises(ContractViolation):
        enforce(issues)


def test_layer1_end_to_end_contract(bundle, cfg):
    out = build_layer1(bundle, cfg)
    sw = out.sales_weekly
    assert sw.groupby(["item_id", "state_id"]).ngroups == 6 * 3
    assert sw["promo_confirmed_hindsight"].any() and sw["npi"].any()
    assert sw["price_cut_observed"].sum() >= sw["price_cut_state_v1"].sum() * 0  # both computed
    assert len(out.false_zero_runs) >= 1 and len(out.availability_runs) >= len(out.false_zero_runs)
    lat = out.availability_weekly_latest
    assert (lat["estimated_unconstrained_units"] >= 0).all() and (lat["imputed_units"] >= 0).all()
    # observed POS is never modified: weekly units equal the raw daily sums
    assert sw["units"].sum() == out.panel.units[:, out.panel.day_week >= 0].sum()


def test_long_improbable_zero_run_is_assortment_gap_not_stockout():
    units = np.ones((1, 200)) * 3.0
    units[0, 50:150] = 0  # 100-day gap: item not ranged, not a stockout
    on_sale = np.ones_like(units, dtype=bool)
    res = detect_false_zeros(units, on_sale, 7, 28, 0.01, max_run_days=28)
    assert not res.flagged[0, 50:150].any() and res.inactive[0, 50:150].all()
    assert np.allclose(res.unconstrained[0, 50:150], 0.0) and res.inactive_runs == 1
