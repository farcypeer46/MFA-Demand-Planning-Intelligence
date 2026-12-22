"""Data hygiene checks on raw inputs. Errors stop the pipeline; warnings are flagged for the planner.

Each check returns rows of an issue table: check, severity, item_id, store_id, period, value, detail.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from mfa.data_contracts.raw import ContractViolation
from mfa.frames import rows
from mfa.ingestion.adapters.base import RawBundle
from mfa.ingestion.panel import DailyPanel, day_columns

ISSUE_COLUMNS = ["check", "severity", "item_id", "store_id", "period", "value", "detail"]
ERROR_CHECKS = (
    "duplicate_key",
    "negative_units",
    "non_integer_units",
    "unknown_id",
    "calendar_gap",
    "weekly_reconcile",
)
WARNING_CHECKS = ("sold_without_price", "price_outlier")


# One exception type for every hard contract (raw files and hygiene issue table).


def _issues(rows: Sequence[dict[str, object]]) -> pd.DataFrame:
    return pd.DataFrame(list(rows), columns=ISSUE_COLUMNS)


def check_duplicate_keys(sales: pd.DataFrame) -> pd.DataFrame:
    """Each item x store must appear once."""
    dup = sales[sales.duplicated(["item_id", "store_id"], keep="first")]
    return _issues(
        [
            {
                "check": "duplicate_key",
                "severity": "error",
                "item_id": r.item_id,
                "store_id": r.store_id,
                "period": "",
                "value": np.nan,
                "detail": "duplicate item x store row",
            }
            for r in rows(dup)
        ]
    )


def check_units(panel: DailyPanel) -> pd.DataFrame:
    """Units must be non-negative integers."""
    rows: list[dict[str, object]] = []
    d = panel.days["d"].to_numpy()
    neg_r, neg_c = np.nonzero(panel.units < 0)
    for r, c in zip(neg_r, neg_c, strict=True):
        rows.append(
            {
                "check": "negative_units",
                "severity": "error",
                "item_id": panel.index.at[r, "item_id"],
                "store_id": panel.index.at[r, "store_id"],
                "period": d[c],
                "value": panel.units[r, c],
                "detail": "negative units",
            }
        )
    frac = np.abs(panel.units - np.round(panel.units)) > 1e-9
    fr_r, fr_c = np.nonzero(frac)
    for r, c in zip(fr_r, fr_c, strict=True):
        rows.append(
            {
                "check": "non_integer_units",
                "severity": "error",
                "item_id": panel.index.at[r, "item_id"],
                "store_id": panel.index.at[r, "store_id"],
                "period": d[c],
                "value": panel.units[r, c],
                "detail": "non-integer units",
            }
        )
    return _issues(rows)


def check_unknown_ids(sales: pd.DataFrame, prices: pd.DataFrame, categories: Sequence[str]) -> pd.DataFrame:
    """Categories must be in scope, and a series that SOLD must exist in the price master. A series with no sale and
    no price row yet (listed, not yet ranged; e.g. data cut before a launch) is allowed."""
    known_items = set(prices["item_id"].unique())
    known_stores = set(prices["store_id"].unique())
    dcols = day_columns(sales)
    sold = sales[dcols].to_numpy(dtype=float).sum(axis=1) > 0 if dcols else np.zeros(len(sales), dtype=bool)
    bad = sales[
        ((~sales["item_id"].isin(known_items) | ~sales["store_id"].isin(known_stores)) & sold)
        | ~sales["cat_id"].isin(categories)
    ]
    return _issues(
        [
            {
                "check": "unknown_id",
                "severity": "error",
                "item_id": r.item_id,
                "store_id": r.store_id,
                "period": "",
                "value": np.nan,
                "detail": "item/store not in price master or category out of scope",
            }
            for r in rows(bad)
        ]
    )


def check_calendar(sales: pd.DataFrame, calendar: pd.DataFrame) -> pd.DataFrame:
    """Calendar dates must be consecutive and cover every sales day column."""
    rows: list[dict[str, object]] = []
    dates = pd.to_datetime(calendar["date"]).sort_values().reset_index(drop=True)
    gaps = dates.diff().dt.days.fillna(1).to_numpy()
    for i in np.nonzero(gaps != 1)[0]:
        rows.append(
            {
                "check": "calendar_gap",
                "severity": "error",
                "item_id": "",
                "store_id": "",
                "period": str(dates[i].date()),
                "value": float(gaps[i]),
                "detail": "non-consecutive dates",
            }
        )
    missing = sorted(set(day_columns(sales)) - set(calendar["d"]), key=lambda c: int(c[2:]))
    for d in missing:
        rows.append(
            {
                "check": "calendar_gap",
                "severity": "error",
                "item_id": "",
                "store_id": "",
                "period": d,
                "value": np.nan,
                "detail": "sales day missing from calendar",
            }
        )
    return _issues(rows)


def check_sold_without_price(panel: DailyPanel) -> pd.DataFrame:
    """Units sold in a store-week that has no sell price (master-data gap)."""
    sold = panel.units > 0
    bad = sold & ~panel.on_sale_day & (panel.day_week >= 0)[None, :]
    rows: list[dict[str, object]] = []
    seen: set[tuple[int, int]] = set()
    for r, c in zip(*np.nonzero(bad), strict=True):
        wk = int(panel.weeks[panel.day_week[c]])
        if (r, wk) in seen:
            continue
        seen.add((r, wk))
        rows.append(
            {
                "check": "sold_without_price",
                "severity": "warning",
                "item_id": panel.index.at[r, "item_id"],
                "store_id": panel.index.at[r, "store_id"],
                "period": str(wk),
                "value": np.nan,
                "detail": "units sold in a week with no price",
            }
        )
    return _issues(rows)


def check_price_outliers(panel: DailyPanel, multiple: float) -> pd.DataFrame:
    """Store-week price above `multiple` x the item's median price across stores and weeks."""
    item = panel.index["item_id"].to_numpy()
    med = pd.DataFrame(panel.price).groupby(item).median().stack().groupby(level=0).median()
    item_med = med.reindex(item).to_numpy()
    with np.errstate(invalid="ignore"):
        bad = panel.price > multiple * item_med[:, None]
    return _issues(
        [
            {
                "check": "price_outlier",
                "severity": "warning",
                "item_id": panel.index.at[r, "item_id"],
                "store_id": panel.index.at[r, "store_id"],
                "period": str(int(panel.weeks[c])),
                "value": float(panel.price[r, c]),
                "detail": f"price > {multiple}x item median",
            }
            for r, c in zip(*np.nonzero(bad), strict=True)
        ]
    )


def check_weekly_reconcile(panel: DailyPanel, weekly: np.ndarray) -> pd.DataFrame:
    """Weekly totals must equal the sum of their daily units (aggregation integrity)."""
    valid = panel.day_week >= 0
    expected = np.zeros_like(weekly)
    np.add.at(expected.T, panel.day_week[valid], panel.units[:, valid].T)
    diff = np.abs(expected - weekly) > 1e-6
    return _issues(
        [
            {
                "check": "weekly_reconcile",
                "severity": "error",
                "item_id": panel.index.at[r, "item_id"],
                "store_id": panel.index.at[r, "store_id"],
                "period": str(int(panel.weeks[c])),
                "value": float(weekly[r, c] - expected[r, c]),
                "detail": "weekly total != sum of daily units",
            }
            for r, c in zip(*np.nonzero(diff), strict=True)
        ]
    )


def run_raw_checks(
    bundle: RawBundle, panel: DailyPanel, categories: Sequence[str], price_outlier_multiple: float
) -> pd.DataFrame:
    """All checks that run on raw inputs (before weekly aggregation)."""
    parts = [
        check_duplicate_keys(bundle.sales),
        check_units(panel),
        check_unknown_ids(bundle.sales, bundle.prices, categories),
        check_calendar(bundle.sales, bundle.calendar),
        check_sold_without_price(panel),
        check_price_outliers(panel, price_outlier_multiple),
    ]
    parts = [p for p in parts if not p.empty]
    return pd.concat(parts, ignore_index=True) if parts else _issues([])


def enforce(issues: pd.DataFrame) -> None:
    """Stop the run if any error-severity issue exists (fail loudly on contract violations)."""
    errors = issues[issues["severity"] == "error"]
    if not errors.empty:
        summary = errors.groupby("check").size().to_dict()
        raise ContractViolation(f"Raw data broke hard contracts: {summary}. See hygiene_issues for rows.")
