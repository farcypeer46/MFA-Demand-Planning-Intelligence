"""Retailer promo calendar adapter, reconciliation and the temporary-vs-markdown rule (ADR-010)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from mfa.config import FeedSpec
from mfa.ingestion.adapters.promo_feed import FeedLayoutError, load_feed
from mfa.model_validation.feed_gen import price_cut_episodes
from mfa.promo_reconciliation import calendar_events_only, governing_records, reconcile

WEEK_OF = {f"2016-01-{d:02d}": 1 + (d - 1) // 7 for d in range(1, 32)} | {
    f"2016-02-{d:02d}": 5 + (d - 1) // 7 for d in range(1, 29)
}


def _cal(
    start: int, end: int, disc: float = 20.0, known: int = 1, sid: str = "PC-1", action: str = "new"
) -> dict:
    return {
        "item_id": "HOBBIES_1_001",
        "state_id": "CA",
        "start_idx": start,
        "end_idx": end,
        "discount_pct": disc,
        "promo_type": "tpr",
        "action": action,
        "known_from_idx": known,
        "source": "retailer_feed",
        "source_id": sid,
        "retailer": "R",
    }


def _email(
    start: int, end: int, disc: float | None = 20.0, known: int = 5, eid: str = "C0001", action: str = "new"
) -> dict:
    return {
        "item_id": "HOBBIES_1_001",
        "state_id": "CA",
        "start_idx": start,
        "end_idx": end,
        "discount_pct": np.nan if disc is None else disc,
        "promo_type": "tpr",
        "action": action,
        "known_from_idx": known,
        "source_email_id": eid,
        "split": "cycle",
        "extractor": "agent",
    }


def _run(cal: list[dict], em: list[dict]) -> tuple[pd.DataFrame, pd.DataFrame]:
    return reconcile(pd.DataFrame(cal), pd.DataFrame(em), window_weeks=2, tol_pp=1.0)


def test_email_confirming_the_calendar_fills_a_missing_discount():
    ev, rec = _run([_cal(8, 8)], [_email(8, 8, disc=None)])
    assert rec.loc[rec["email_id"] == "C0001", "status"].item() == "confirmed"
    assert not ev["conflict"].any()
    assert (
        ev.loc[ev["source"] == "email", "discount_pct"].item() == 20.0
    )  # taken from the calendar, not guessed


def test_email_moving_a_promo_is_a_conflict_and_retires_the_old_weeks_only_from_its_arrival():
    ev, rec = _run([_cal(9, 9)], [_email(8, 8, known=6)])
    assert rec.loc[rec["email_id"] == "C0001", "status"].item() == "email_changes_calendar"
    retire = ev[(ev["source"] == "reconcile") & (ev["start_idx"] == 9)]
    assert len(retire) == 1 and retire["action"].item() == "cancel" and retire["known_from_idx"].item() == 6
    before = governing_records(ev, T=4, targets=[8, 9])  # email not known yet: calendar version drives week 9
    assert (
        set(before) == {("HOBBIES_1_001", "CA", 9)}
        and before[("HOBBIES_1_001", "CA", 9)].source == "retailer_feed"
    )
    after = governing_records(ev, T=6, targets=[8, 9])  # email known: week 8 from the email, flagged conflict
    assert set(after) == {("HOBBIES_1_001", "CA", 8)} and bool(after[("HOBBIES_1_001", "CA", 8)].conflict)


def test_email_with_a_different_discount_is_a_conflict():
    _, rec = _run([_cal(8, 8, disc=20.0)], [_email(8, 8, disc=30.0)])
    assert rec.loc[rec["email_id"] == "C0001", "status"].item() == "email_changes_calendar"


def test_email_cancel_removes_the_calendar_promo_and_is_flagged():
    ev, rec = _run([_cal(8, 8)], [_email(8, 8, disc=None, action="cancel")])
    assert rec.loc[rec["email_id"] == "C0001", "status"].item() == "cancelled_by_email"
    assert governing_records(ev, T=10, targets=[8]) == {}


def test_email_only_and_calendar_only():
    ev, rec = _run([_cal(20, 20, sid="PC-9")], [_email(8, 8)])
    assert set(rec["status"]) == {"email_only", "calendar_only"}
    assert not ev["conflict"].any()


def test_calendar_row_published_after_the_email_is_not_matched():
    _, rec = _run([_cal(8, 8, known=7)], [_email(8, 8, known=5)])
    assert rec.loc[rec["email_id"] == "C0001", "status"].item() == "email_only"


def _write_feed(
    tmp_path, columns: dict[str, str], rows: list[dict], crosswalk: list[tuple[str, str]]
) -> FeedSpec:
    pd.DataFrame(rows).to_csv(tmp_path / "feed.csv", index=False)
    pd.DataFrame(crosswalk, columns=["retailer_sku", "item_id"]).to_csv(tmp_path / "xw.csv", index=False)
    return FeedSpec(
        name="test_feed",
        retailer="Test retailer",
        kind="test",
        enabled=True,
        path="feed.csv",
        crosswalk="xw.csv",
        columns=columns,
        cancelled_values=["REJECTED"],
        region_map={"West": "CA"},
    )


MARKETPLACE = {
    "feed_row_id": "deal_id",
    "retailer_item": "asin",
    "region": "ship_region",
    "start_date": "deal_start",
    "end_date": "deal_end",
    "promo_price": "deal_price",
    "regular_price": "list_price",
    "promo_type": "deal_type",
    "status": "approval_status",
    "published_date": "approved_on",
}


def _deal(
    i: str,
    asin: str = "B01",
    start: str = "2016-02-06",
    end: str = "2016-02-12",
    price: str = "8.00",
    status: str = "APPROVED",
) -> dict:
    return {
        "deal_id": i,
        "asin": asin,
        "ship_region": "West",
        "deal_start": start,
        "deal_end": end,
        "deal_price": price,
        "list_price": "10.00",
        "deal_type": "LIGHTNING",
        "approval_status": status,
        "approved_on": "2016-01-09",
    }


def test_second_retailer_layout_loads_from_config_alone_and_computes_the_discount(tmp_path):
    spec = _write_feed(
        tmp_path, MARKETPLACE, [_deal("D1"), _deal("D2", status="REJECTED")], [("B01", "HOBBIES_1_001")]
    )
    out = load_feed(spec, tmp_path, {"CA", "TX", "WI"}, WEEK_OF)
    assert out.issues.empty
    assert out.records["discount_pct"].tolist() == [20.0, 20.0]  # computed from the prices by code
    assert out.records["action"].tolist() == ["new", "cancel"]
    assert out.records["state_id"].tolist() == ["CA", "CA"] and out.records["start_idx"].tolist() == [5, 5]


def test_feed_checks_reject_each_defect_with_a_reason(tmp_path):
    rows = [
        _deal("D1"),
        _deal("D1"),  # duplicate id
        _deal("D3", asin="UNKNOWN"),
        _deal("D4", end="2016-02-01"),  # end before start
        _deal("D5", price="10.50"),  # promo price not below regular
        _deal("D6", price="0.50"),  # 95% off
        _deal("D7", start="2030-01-01"),  # outside the calendar
    ]
    spec = _write_feed(tmp_path, MARKETPLACE, rows, [("B01", "HOBBIES_1_001")])
    out = load_feed(spec, tmp_path, {"CA"}, WEEK_OF)
    assert len(out.records) == 1
    reasons = dict(zip(out.issues["feed_row_id"], out.issues["issue"], strict=True))
    assert reasons["D1"] == "duplicate feed row id"
    assert reasons["D3"] == "retailer item not in the crosswalk"
    assert reasons["D4"] == "end date before start date"
    assert reasons["D5"] == "promo price not below regular price"
    assert reasons["D6"].startswith("discount above 90%")
    assert "outside the calendar" in reasons["D7"]


def test_feed_with_a_missing_column_stops_loudly(tmp_path):
    row = _deal("D1")
    del row["list_price"]
    spec = _write_feed(tmp_path, MARKETPLACE, [row], [("B01", "HOBBIES_1_001")])
    with pytest.raises(FeedLayoutError, match="list_price"):
        load_feed(spec, tmp_path, {"CA"}, WEEK_OF)


def test_temporary_reduction_vs_permanent_markdown():
    def series(prices: list[float]) -> pd.DataFrame:
        ref = pd.Series(prices).shift(1).rolling(8, 1).max()
        flag = (pd.Series(prices) < 0.9 * ref).fillna(False)
        return pd.DataFrame(
            {
                "item_id": "A",
                "state_id": "CA",
                "week_idx": range(1, len(prices) + 1),
                "units": 1.0,
                "price": prices,
                "price_cut_flag": flag.astype(int),
            }
        )

    tpr = price_cut_episodes(series([10.0] * 6 + [8.0] + [10.0] * 4), 8, 2, 0.95)
    markdown = price_cut_episodes(series([10.0] * 6 + [7.0] * 6), 8, 2, 0.95)
    assert tpr["temporary"].tolist() == [True]
    assert markdown["temporary"].tolist() == [False]


def test_email_running_a_promo_the_calendar_cancelled_is_a_conflict():
    """Audit 2026-12-20: the retailer cancelled the row (week 3) before the email confirmed it (week 5)."""
    cal = [_cal(8, 8, known=1), _cal(8, 8, known=3, action="cancel")]
    _, rec = _run(cal, [_email(8, 8, known=5)])
    row = rec[rec["email_id"] == "C0001"]
    assert row["status"].item() == "email_changes_calendar" and bool(row["conflict"].item())
    # a cancel published after the email does not change how the email was read when it arrived
    _, rec2 = _run([_cal(8, 8, known=1), _cal(8, 8, known=7, action="cancel")], [_email(8, 8, known=5)])
    assert rec2.loc[rec2["email_id"] == "C0001", "status"].item() == "confirmed"


def test_kill_switch_keeps_only_calendar_records():
    ev, _ = _run([_cal(9, 9)], [_email(8, 8, known=6), _email(12, 12, known=6, eid="C0002")])
    assert {"email", "reconcile"} <= set(ev["source"])  # the move added a reconcile cancel
    kept = calendar_events_only(ev)
    assert set(kept["source"]) == {"retailer_feed"}
    assert set(governing_records(kept, T=10, targets=[8, 9, 12])) == {("HOBBIES_1_001", "CA", 9)}
    assert calendar_events_only(None) is None
