"""Source adapter interface (pattern P8): every data source maps into one standard raw bundle."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

import pandas as pd

LEDGER_COLUMNS = ["stage", "rows", "items", "item_stores", "units", "detail"]


@dataclass(frozen=True)
class RawBundle:
    """Standard raw inputs for the pipeline.

    sales: one row per item x store with id columns and daily unit columns `d_1..d_N` (POS units).
    calendar: one row per day with `d`, `date`, `wm_yr_wk`, events and SNAP flags.
    prices: weekly sell price per store x item x `wm_yr_wk`.
    ledger: row-count ledger of the adapter's filters (stage, rows, items, item_stores, units, detail).
    """

    sales: pd.DataFrame
    calendar: pd.DataFrame
    prices: pd.DataFrame
    ledger: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=LEDGER_COLUMNS))


def ledger_row(stage: str, sales: pd.DataFrame, dcols: list[str], detail: str) -> dict[str, object]:
    """Row-count ledger entry for a sales frame (rows = item x store rows, units = sum of its daily units)."""
    return {
        "stage": stage,
        "rows": len(sales),
        "items": int(sales["item_id"].nunique()),
        "item_stores": len(sales),
        "units": float(sales[dcols].to_numpy(dtype=float).sum()) if len(sales) else 0.0,
        "detail": detail,
    }


class SourceAdapter(Protocol):
    """Anything that can produce a RawBundle (M5 files, an SAP IBP export, a retailer portal feed)."""

    name: str

    def load(self) -> RawBundle:
        """Read the source and return the standard bundle."""
        ...
