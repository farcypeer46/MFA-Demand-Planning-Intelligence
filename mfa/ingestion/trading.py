"""Trading-day status per store and day: open / closed / unknown (ADR-016).

M5 has no store-opening calendar. December 25 is ASSUMED closed (chain-wide sales of 11-20 units each Christmas
against about 30,000 on the days either side). Store-days listed in `trading_calendar.unknown_store_days` had
store-wide sales below 10% of the surrounding median; their cause is not observable. Closed and unknown days are not
eligible for stockout detection: they never extend a zero run, never enter the rate estimates and are never imputed.
Observed units on them are kept.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

OPEN, CLOSED, UNKNOWN = 0, 1, 2
STATUS_NAMES = {OPEN: "open", CLOSED: "closed", UNKNOWN: "unknown"}


def trading_status(
    days: pd.DataFrame,
    stores: Sequence[str],
    closed_month_days: Sequence[str],
    unknown_store_days: Sequence[tuple[str, str]],
) -> np.ndarray:
    """(n_stores, n_days) int8 status codes for the panel's days (in panel day order)."""
    dates = pd.to_datetime(days["date"])
    md = dates.dt.strftime("%m-%d").to_numpy()
    iso = dates.dt.strftime("%Y-%m-%d").to_numpy()
    stores = list(stores)
    status = np.zeros((len(stores), len(days)), dtype=np.int8)
    closed = np.isin(md, list(closed_month_days))
    status[:, closed] = CLOSED
    pos = {s: i for i, s in enumerate(stores)}
    for store, date in unknown_store_days:
        if store in pos:
            status[pos[store], iso == date] = UNKNOWN
    return status


def trading_days_frame(days: pd.DataFrame, stores: Sequence[str], status: np.ndarray) -> pd.DataFrame:
    """Long table of the non-open store-days (open days are the default and not listed)."""
    r, c = np.nonzero(status != OPEN)
    return pd.DataFrame(
        {
            "store_id": np.asarray(list(stores))[r],
            "d": days["d"].to_numpy()[c],
            "date": pd.to_datetime(days["date"]).to_numpy()[c],
            "status": [STATUS_NAMES[int(v)] for v in status[r, c]],
        }
    )
