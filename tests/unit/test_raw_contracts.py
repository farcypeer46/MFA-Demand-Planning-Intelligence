"""Raw data contracts and the independent reconciliation (ADR-015): planted corruptions on SYNTHETIC data."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from mfa.data_contracts.raw import ContractViolation, assert_join_cardinality, check_crosswalk, validate_raw
from mfa.ingestion.adapters.base import RawBundle
from mfa.ingestion.adapters.m5 import filter_bundle
from mfa.ingestion.build import build_layer1
from mfa.ingestion.panel import build_panel
from mfa.ingestion.reconcile import enforce_reconciliation, reconcile


def _v(sales: pd.DataFrame, cal: pd.DataFrame, prices: pd.DataFrame) -> None:
    validate_raw(sales, cal, prices, "test")


def test_clean_synthetic_bundle_passes(bundle):
    _v(bundle.sales, bundle.calendar, bundle.prices)


CORRUPTIONS = {
    "sales_value_missing": lambda s, c, p: (s.assign(d_5=s["d_5"].where(s.index != 0, np.nan)), c, p),
    "non_finite_sales_value": lambda s, c, p: (s.assign(d_5=s["d_5"].where(s.index != 0, np.inf)), c, p),
    "negative_units": lambda s, c, p: (s.assign(d_5=s["d_5"].where(s.index != 0, -1.0)), c, p),
    "fractional_units": lambda s, c, p: (s.assign(d_5=s["d_5"].where(s.index != 0, 1.5)), c, p),
    "missing_id": lambda s, c, p: (s.assign(store_id=s["store_id"].where(s.index != 0, None)), c, p),
    "malformed_item_id": lambda s, c, p: (s.assign(item_id=s["item_id"].where(s.index != 0, "bad")), c, p),
    "state_id_mismatch": lambda s, c, p: (s.assign(state_id=s["state_id"].where(s.index != 0, "TX")), c, p),
    "duplicate_sales_key": lambda s, c, p: (pd.concat([s, s.iloc[:1]], ignore_index=True), c, p),
    "duplicate_price_key": lambda s, c, p: (s, c, pd.concat([p, p.iloc[:1]], ignore_index=True)),
    "price_value_missing": lambda s, c, p: (
        s,
        c,
        p.assign(sell_price=p["sell_price"].where(p.index != 0, np.nan)),
    ),
    "price_non_positive": lambda s, c, p: (
        s,
        c,
        p.assign(sell_price=p["sell_price"].where(p.index != 0, 0.0)),
    ),
    "price_non_finite": lambda s, c, p: (
        s,
        c,
        p.assign(sell_price=p["sell_price"].where(p.index != 0, np.inf)),
    ),
    "duplicate_calendar_day": lambda s, c, p: (s, pd.concat([c, c.iloc[:1]], ignore_index=True), p),
    "calendar_gap": lambda s, c, p: (s, c.drop(index=10).reset_index(drop=True), p),
    "sales_day_not_in_calendar": lambda s, c, p: (s, c[c["d"] != "d_3"].reset_index(drop=True), p),
    "price_without_sales_series": lambda s, c, p: (
        s,
        c,
        pd.concat([p, p.iloc[:1].assign(item_id="HOBBIES_1_999")], ignore_index=True),
    ),
    "price_week_not_in_calendar": lambda s, c, p: (s, c, pd.concat([p, p.iloc[:1].assign(wm_yr_wk=99999)])),
    "empty_input": lambda s, c, p: (s.iloc[:0], c, p),
}


@pytest.mark.parametrize("rule", list(CORRUPTIONS))
def test_each_corruption_is_rejected_with_its_rule(bundle, rule):
    s, c, p = CORRUPTIONS[rule](bundle.sales.copy(), bundle.calendar.copy(), bundle.prices.copy())
    with pytest.raises(ContractViolation) as exc:
        _v(s, c, p)
    assert rule in str(exc.value)


def test_missing_sales_is_never_read_as_zero(bundle):
    s = bundle.sales.copy()
    s.loc[0, "d_5"] = np.nan
    with pytest.raises(ContractViolation, match="sales_value_missing"):
        _v(s, bundle.calendar, bundle.prices)


def test_absent_price_row_is_allowed_and_distinct_from_missing_value(bundle):
    p = bundle.prices.iloc[1:].reset_index(drop=True)  # no row at all = item not priced that week (allowed)
    _v(bundle.sales, bundle.calendar, p)
    p2 = bundle.prices.copy()
    p2.loc[0, "sell_price"] = np.nan  # row present, value missing = broken record
    with pytest.raises(ContractViolation, match="price_value_missing"):
        _v(bundle.sales, bundle.calendar, p2)


def test_duplicates_are_never_resolved_by_keep_last(bundle):
    p = pd.concat([bundle.prices, bundle.prices.iloc[:1].assign(sell_price=99.0)], ignore_index=True)
    bad = RawBundle(sales=bundle.sales, calendar=bundle.calendar, prices=p)
    with pytest.raises(ContractViolation):
        build_panel(bad)


def test_crosswalk_rejects_ambiguous_mappings():
    ok = pd.DataFrame({"retailer_item": ["A", "B"], "item_id": ["X", "Y"]})
    check_crosswalk(ok, ("retailer_item",), "item_id")
    with pytest.raises(ContractViolation, match="duplicate_crosswalk_key"):
        check_crosswalk(
            pd.DataFrame({"retailer_item": ["A", "A"], "item_id": ["X", "Y"]}), ("retailer_item",), "item_id"
        )
    with pytest.raises(ContractViolation, match="duplicate_crosswalk_value"):
        check_crosswalk(
            pd.DataFrame({"retailer_item": ["A", "B"], "item_id": ["X", "X"]}), ("retailer_item",), "item_id"
        )


def test_join_cardinality_check():
    left = pd.DataFrame({"k": [1, 1, 2]})
    assert_join_cardinality(left, pd.DataFrame({"k": [1, 2]}), ["k"], "m:1", "ok")
    with pytest.raises(ContractViolation):
        assert_join_cardinality(left, pd.DataFrame({"k": [1, 1]}), ["k"], "m:1", "bad")
    with pytest.raises(ContractViolation):
        assert_join_cardinality(left, pd.DataFrame({"k": [1, 2]}), ["k"], "1:1", "bad")


def test_category_filter_ledger_records_exclusions(bundle):
    foods = bundle.sales.iloc[:4].assign(cat_id="FOODS", dept_id="FOODS_1")
    foods["item_id"] = foods["item_id"].str.replace("HOBBIES", "FOODS")
    foods["id"] = foods["item_id"] + "_" + foods["store_id"] + "_evaluation"
    sales = pd.concat([bundle.sales, foods], ignore_index=True)
    out = filter_bundle(sales, bundle.calendar, bundle.prices, ("HOBBIES", "HOUSEHOLD"))
    led = out.ledger.set_index("stage")
    assert led.at["raw_sales", "rows"] == len(sales)
    assert led.at["excluded_out_of_scope_category", "rows"] == 4
    assert led.at["in_scope_sales", "rows"] == len(bundle.sales)
    d = [c for c in sales.columns if c.startswith("d_")]
    assert led.at["excluded_out_of_scope_category", "units"] == foods[d].to_numpy().sum()


# ---------------------------------------------------------------- independent reconciliation


@pytest.fixture(scope="module")
def built(bundle, cfg):
    return build_layer1(bundle, cfg)


def test_reconciliation_matches_at_every_level(bundle, built):
    rec = reconcile(
        bundle, built.store_weeks, built.sales_weekly[["item_id", "state_id", "wm_yr_wk", "units"]]
    )
    assert rec.ok, rec.levels
    assert set(rec.levels["level"]) == {
        "store_week",
        "item_state_week",
        "category",
        "state",
        "item",
        "overall",
    }
    d = [c for c in bundle.sales.columns if c.startswith("d_")]
    assert rec.totals["units_all_days"] == bundle.sales[d].to_numpy().sum()
    assert (
        rec.totals["units_complete_weeks"] + rec.totals["units_excluded_partial_weeks"]
        == rec.totals["units_all_days"]
    )
    enforce_reconciliation(rec, None)


def test_reconciliation_detects_a_corrupted_store_week(bundle, built):
    sw = built.store_weeks.copy()
    sw.loc[5, "units"] += 1
    rec = reconcile(bundle, sw, built.sales_weekly[["item_id", "state_id", "wm_yr_wk", "units"]])
    assert not rec.ok
    with pytest.raises(ContractViolation):
        enforce_reconciliation(rec, None)


def test_reconciliation_detects_revenue_from_state_mean_price(bundle, built):
    sw = built.store_weeks.copy()
    sw["revenue"] = sw["revenue"] * 1.01  # e.g. units x a mean price instead of each store's own price
    assert not reconcile(bundle, sw, built.sales_weekly[["item_id", "state_id", "wm_yr_wk", "units"]]).ok


def test_reconciliation_detects_a_corrupted_planning_row(bundle, built):
    st = built.sales_weekly[["item_id", "state_id", "wm_yr_wk", "units"]].copy()
    st.loc[0, "units"] += 2
    rec = reconcile(bundle, built.store_weeks, st)
    bad = rec.levels.set_index("level")
    assert bad.at["item_state_week", "unit_mismatches"] == 1 and bad.at["store_week", "unit_mismatches"] == 0


def test_expected_totals_mismatch_fails(bundle, built):
    rec = reconcile(
        bundle, built.store_weeks, built.sales_weekly[["item_id", "state_id", "wm_yr_wk", "units"]]
    )
    with pytest.raises(ContractViolation, match="items: expected"):
        enforce_reconciliation(rec, {"items": 12345.0})
