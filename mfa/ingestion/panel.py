"""Daily store-level panel: arrays aligned to the M5 calendar, used for hygiene and stockout detection."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from mfa.data_contracts.raw import assert_join_cardinality
from mfa.ingestion.adapters.base import RawBundle

ID_COLS = ["item_id", "dept_id", "cat_id", "store_id", "state_id"]


@dataclass(frozen=True)
class DailyPanel:
    """Item x store x day units with the matching calendar and weekly prices.

    units: (n_series, n_days) float array of POS units.
    index: n_series rows of id columns.
    days: n_days rows of the calendar (d, date, wm_yr_wk, ...), in day order.
    weeks: complete Walmart weeks in order (wm_yr_wk values).
    day_week: (n_days,) index into `weeks` for each day, -1 for days in incomplete weeks.
    price: (n_series, n_weeks) sell price, NaN when the item is not on sale in that store-week.
    """

    units: np.ndarray
    index: pd.DataFrame
    days: pd.DataFrame
    weeks: np.ndarray
    day_week: np.ndarray
    price: np.ndarray

    @property
    def on_sale_day(self) -> np.ndarray:
        """True on days where the store-item has a price for that week (item is on sale)."""
        mask = np.zeros(self.units.shape, dtype=bool)
        valid = self.day_week >= 0
        mask[:, valid] = ~np.isnan(self.price[:, self.day_week[valid]])
        return mask


def day_columns(sales: pd.DataFrame) -> list[str]:
    """Daily unit columns `d_1..d_N` in numeric order."""
    cols = [c for c in sales.columns if c.startswith("d_")]
    return sorted(cols, key=lambda c: int(c[2:]))


def complete_weeks(days: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Return (weeks, day_week): complete 7-day Walmart weeks and each day's week index (-1 if incomplete)."""
    counts = days.groupby("wm_yr_wk", sort=False)["d"].transform("count").to_numpy()
    complete = counts == 7
    weeks = pd.unique(days.loc[complete, "wm_yr_wk"].to_numpy())
    week_pos = {int(w): i for i, w in enumerate(weeks)}
    day_week = np.array(
        [week_pos[int(w)] if ok else -1 for w, ok in zip(days["wm_yr_wk"], complete, strict=True)], dtype=int
    )
    return np.asarray(weeks, dtype=int), day_week


def build_panel(bundle: RawBundle) -> DailyPanel:
    """Align sales, calendar and prices into a DailyPanel (no cleaning; raw units are kept untouched).

    Run the raw contracts first (mfa.data_contracts.raw.validate_raw): duplicates are rejected there, never resolved."""
    dcols = day_columns(bundle.sales)
    days = bundle.calendar.set_index("d").loc[dcols].reset_index()
    weeks, day_week = complete_weeks(days)
    index = bundle.sales[ID_COLS].reset_index(drop=True)
    units = bundle.sales[dcols].to_numpy(dtype=float)

    key = index["item_id"] + "|" + index["store_id"]
    p = bundle.prices.copy()
    p["key"] = p["item_id"] + "|" + p["store_id"]
    assert_join_cardinality(index.assign(key=key), p, ["key", "wm_yr_wk"], "m:1", "sales x prices")
    wide = p.pivot(
        index="key", columns="wm_yr_wk", values="sell_price"
    )  # raises on duplicates; never keep-last
    wide = wide.reindex(index=key.to_numpy(), columns=weeks)
    return DailyPanel(
        units=units,
        index=index,
        days=days,
        weeks=weeks,
        day_week=day_week,
        price=wide.to_numpy(dtype=float),
    )


def to_weekly(daily: np.ndarray, day_week: np.ndarray, n_weeks: int) -> np.ndarray:
    """Sum daily values into complete weeks. Days in incomplete weeks are dropped."""
    out = np.zeros((daily.shape[0], n_weeks), dtype=float)
    valid = day_week >= 0
    np.add.at(out.T, day_week[valid], daily[:, valid].T)
    return out
