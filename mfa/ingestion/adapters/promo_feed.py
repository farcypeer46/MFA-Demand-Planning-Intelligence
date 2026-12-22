"""Structured retailer promo feeds (pattern P8, ADR-010): config-driven adapter, no AI.

Each feed is described by a `FeedSpec` in `config/context.yaml` (file, crosswalk, the feed's column names, which status
values mean cancelled). This adapter maps any such feed into the standard promo record used by reconciliation and the
forecast. Adding a retailer means adding a feed block, not code.

Checks (a failed row is rejected with a reason, never repaired silently):
- the feed has every mapped column (a missing column stops the run: the layout changed);
- retailer item is in the crosswalk; region maps to a planning region;
- dates parse and fall inside the calendar; end on or after start;
- promo price below regular price and above zero;
- feed row id unique (later duplicates rejected).
The discount is computed here from the two prices: no model does arithmetic.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from mfa.config import FEED_FIELDS, FeedSpec

RECORD_COLUMNS = [
    "item_id",
    "state_id",
    "start_idx",
    "end_idx",
    "discount_pct",
    "promo_type",
    "action",
    "known_from_idx",
    "known_from_date",
    "source",
    "source_id",
    "retailer",
]
ISSUE_COLUMNS = ["feed", "feed_row_id", "retailer_item", "start_date", "published_date", "issue"]


class FeedLayoutError(ValueError):
    """The feed file does not have the columns its spec maps: stop, the retailer changed the layout."""


@dataclass(frozen=True)
class FeedLoad:
    """Accepted promo records (standard layout) and rejected rows with reasons."""

    records: pd.DataFrame
    issues: pd.DataFrame


def load_feed(spec: FeedSpec, root: Path, states: set[str], week_of: dict[str, int]) -> FeedLoad:
    """Read one retailer feed, check it, and return standard promo records known from their publish week."""
    missing = [f for f in FEED_FIELDS if f not in spec.columns]
    if missing:
        raise FeedLayoutError(f"feed '{spec.name}': spec maps no column for {missing}")
    raw = pd.read_csv(root / spec.path, dtype=str, keep_default_na=False)
    absent = [c for c in spec.columns.values() if c not in raw.columns]
    if absent:
        raise FeedLayoutError(f"feed '{spec.name}' is missing columns {absent} (layout changed?)")
    df = raw.rename(columns={v: k for k, v in spec.columns.items()})[list(FEED_FIELDS)].copy()
    xw = pd.read_csv(root / spec.crosswalk, dtype=str)
    to_item = dict(zip(xw.iloc[:, 0], xw.iloc[:, 1], strict=True))

    issue = pd.Series("", index=df.index, dtype=object)

    def flag(mask: pd.Series, text: str) -> None:
        hit = mask & (issue == "")
        issue[hit] = text

    flag(df["feed_row_id"].duplicated(keep="first"), "duplicate feed row id")
    df["item_id"] = df["retailer_item"].map(to_item)
    flag(df["item_id"].isna(), "retailer item not in the crosswalk")
    df["state_id"] = df["region"].map(lambda r: spec.region_map.get(r, r))
    flag(~df["state_id"].isin(states), "unknown region")
    for col in ("start_date", "end_date", "published_date"):
        df[col + "_idx"] = df[col].map(week_of)
        flag(df[col + "_idx"].isna(), f"{col.replace('_', ' ')} missing or outside the calendar")
    start = pd.to_datetime(df["start_date"], errors="coerce")
    end = pd.to_datetime(df["end_date"], errors="coerce")
    flag(end < start, "end date before start date")
    pp = pd.to_numeric(df["promo_price"], errors="coerce")
    rp = pd.to_numeric(df["regular_price"], errors="coerce")
    flag(~((pp > 0) & (rp > 0)), "price missing or not positive")
    flag(pp >= rp, "promo price not below regular price")
    flag(100 * (1 - pp / rp) > 90, "discount above 90%: check the prices")

    issues = pd.DataFrame(
        {
            "feed": spec.name,
            "feed_row_id": df["feed_row_id"],
            "retailer_item": df["retailer_item"],
            "start_date": df["start_date"],
            "published_date": df["published_date"],
            "issue": issue,
        }
    )[issue != ""].reset_index(drop=True)
    ok = df[issue == ""]
    cancelled = ok["status"].str.upper().isin([v.upper() for v in spec.cancelled_values])
    rec = pd.DataFrame(
        {
            "item_id": ok["item_id"].astype(str),
            "state_id": ok["state_id"].astype(str),
            "start_idx": ok["start_date_idx"].astype(int),
            "end_idx": ok["end_date_idx"].astype(int),
            "discount_pct": np.round(100 * (1 - pp[ok.index] / rp[ok.index]), 1).astype(float),
            "promo_type": ok["promo_type"].str.lower().replace({"tpr": "tpr"}),
            "action": np.where(cancelled, "cancel", "new"),
            "known_from_idx": ok["published_date_idx"].astype(int),
            "known_from_date": ok["published_date"].astype(str),
            "source": "retailer_feed",
            "source_id": ok["feed_row_id"].astype(str),
            "retailer": spec.retailer,
        }
    )
    return FeedLoad(rec[RECORD_COLUMNS].reset_index(drop=True), issues[ISSUE_COLUMNS])


def load_all(specs: list[FeedSpec], root: Path, states: set[str], week_of: dict[str, int]) -> FeedLoad:
    """Every enabled feed, stacked."""
    loads = [load_feed(s, root, states, week_of) for s in specs if s.enabled and (root / s.path).exists()]
    if not loads:
        return FeedLoad(pd.DataFrame(columns=RECORD_COLUMNS), pd.DataFrame(columns=ISSUE_COLUMNS))
    return FeedLoad(
        pd.concat([x.records for x in loads], ignore_index=True),
        pd.concat([x.issues for x in loads], ignore_index=True),
    )
