"""Price-cut, promotion and event flags at the planning level.

Two flags, because a price cut is not always a promotion (assumption A4, ADR-011):
- price_cut_flag: price < threshold x max price of the prior `lookback` weeks. Any cut: temporary promotions AND
  permanent markdowns (clearance, price repositioning). Uses only past prices.
- promo_flag: a temporary price reduction, the kind a retailer plans and shares: a run of price-cut weeks after which
  the price returns to >= `return_share` x the pre-cut reference within `return_weeks` weeks. A cut that stays down
  is a markdown, not a promotion.
Whether a cut was temporary is only known once the return window has passed. `temporary_promo_flags(..., as_of=T)`
uses prices up to week T only, so models, cycles and agents never see the future: a cut whose return window is not
over yet at T counts as a promotion (it is a current price cut and may still come back).
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

if TYPE_CHECKING:
    from mfa.config import Config

EVENT_TYPES = ["Sporting", "Cultural", "National", "Religious"]


@dataclass(frozen=True)
class PromoRule:
    """The configured price-cut and temporary-promotion rule (config/settings.yaml: promo, promo_feed)."""

    threshold: float
    lookback: int
    return_weeks: int
    return_share: float

    @classmethod
    def from_config(cls, cfg: Config) -> PromoRule:
        s = cfg.settings
        return cls(
            threshold=s.promo.discount_threshold,
            lookback=s.promo.lookback_weeks,
            return_weeks=s.promo_feed.temporary_return_weeks,
            return_share=s.promo_feed.temporary_return_share,
        )


def reference_price(price: np.ndarray, lookback: int) -> np.ndarray:
    """Regular-price reference per week: max price of the prior `lookback` weeks (current week excluded)."""
    n, w = price.shape
    ref = np.full((n, w), np.nan)
    for t in range(1, w):
        window = price[:, max(0, t - lookback) : t]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            ref[:, t] = np.where(np.all(np.isnan(window), axis=1), np.nan, np.nanmax(window, axis=1))
    return ref


def promo_flags(price: np.ndarray, threshold: float, lookback: int) -> np.ndarray:
    """Price-cut week = price < threshold x max price of the prior `lookback` weeks (any cut, incl. markdowns).

    price: (n_series, n_weeks), NaN when not on sale. The current week is excluded from the reference max.
    """
    ref = reference_price(price, lookback)
    with np.errstate(invalid="ignore"):
        return np.asarray((price < threshold * ref) & ~np.isnan(price) & ~np.isnan(ref))


def temporary_promo_flags(
    price: np.ndarray, cut: np.ndarray, rule: PromoRule, as_of: int | None = None
) -> np.ndarray:
    """Promotion weeks = price-cut runs whose price comes back within the return window, judged at `as_of`.

    price, cut: (n_series, n_weeks). as_of: last week position whose prices may be used (None = all data).
    Weeks after `as_of` are False. A run is a promotion if any price in the `return_weeks` weeks after it is
    >= return_share x the reference price at the run's first week; if the return window is not over at `as_of`
    and no return has been seen yet, the run still counts as a promotion; if it is over without a return, the run
    is a markdown.
    """
    n, w = price.shape
    last = w - 1 if as_of is None else min(as_of, w - 1)
    out = np.zeros((n, w), dtype=bool)
    if last < 0:
        return out
    ref = reference_price(price[:, : last + 1], rule.lookback)
    c = cut[:, : last + 1].astype(int)
    for i in np.flatnonzero(c.any(axis=1)):
        d = np.diff(np.r_[0, c[i], 0])
        for k, j in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1) - 1, strict=True):
            after = price[i, j + 1 : min(j + 1 + rule.return_weeks, last + 1)]
            after = after[np.isfinite(after)]
            returned = bool(after.size) and bool(after.max() >= rule.return_share * ref[i, k])
            resolved = j + rule.return_weeks <= last
            if returned or not resolved:
                out[i, k : j + 1] = True
    return out


def promo_as_of_frame(sales: pd.DataFrame, rule: PromoRule, as_of_week_idx: int) -> pd.DataFrame:
    """Promotion flag per item x state x week as known at `as_of_week_idx` (1-based), for weeks up to it.

    Feeds the governed views, so an agent querying weeks before the as-of week never sees whether a recent cut
    later turned out to be temporary."""
    sw = sales[sales["week_idx"] <= as_of_week_idx].sort_values(["item_id", "state_id", "week_idx"])
    keys = sw[["item_id", "state_id"]].drop_duplicates().reset_index(drop=True)
    weeks = np.sort(sw["week_idx"].unique())
    shape = (len(keys), len(weeks))
    if sw.empty or len(sw) != shape[0] * shape[1]:
        raise ValueError("sales_weekly must be a complete item x state x week grid")
    price = sw["price"].to_numpy(dtype=float).reshape(shape)
    cut = sw["price_cut_flag"].to_numpy(dtype=bool).reshape(shape)
    flags = temporary_promo_flags(price, cut, rule)
    return pd.DataFrame(
        {
            "item_id": np.repeat(keys["item_id"].to_numpy(), len(weeks)),
            "state_id": np.repeat(keys["state_id"].to_numpy(), len(weeks)),
            "week_idx": np.tile(weeks, len(keys)),
            "promo_flag": flags.ravel(),
        }
    )


def weekly_events(days: pd.DataFrame, weeks: np.ndarray) -> pd.DataFrame:
    """One row per complete week: count of event days by type, event names, SNAP days by state, week start date."""
    d = days[days["wm_yr_wk"].isin(weeks)].copy()
    rows = []
    for wk, g in d.groupby("wm_yr_wk", sort=False):
        names = sorted({n for n in pd.concat([g["event_name_1"], g["event_name_2"]]).dropna()})
        types = pd.concat([g["event_type_1"], g["event_type_2"]]).dropna()
        row: dict[str, object] = {
            "wm_yr_wk": int(str(wk)),
            "week_start": pd.to_datetime(g["date"]).min(),
            "event_names": ";".join(names),
            "event_days": int(types.size),
        }
        for t in EVENT_TYPES:
            row[f"ev_{t.lower()}"] = int((types == t).sum())
        for s in ("CA", "TX", "WI"):
            row[f"snap_{s}"] = int(g[f"snap_{s}"].sum()) if f"snap_{s}" in g else 0
        rows.append(row)
    out = pd.DataFrame(rows)
    out["week_idx"] = np.arange(1, len(out) + 1)
    return out
