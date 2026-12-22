"""Financial views of the plan (P4-05/13/19/20/21, ADR-037). Every dollar here is a RETAIL SELL-OUT VALUE PROXY.

Price basis: the item's regular reference price, i.e. the highest weekly average observed selling price in the 8 weeks
up to the as-of week (origin-safe). It is not a manufacturer price, cost or margin. Nothing here is a realized loss,
lost revenue, excess inventory or a saving. A missing price or budget gives "not available", never zero.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

VALUE_LABEL = "Retail sell-out value proxy"
PRICE_BASIS = (
    "Regular reference price: highest weekly average observed selling price in the 8 weeks up to the as-of week "
    "(retail price paid by shoppers; not a manufacturer price, cost or margin)"
)
EXPOSURE_NOTE = (
    "Exposure = how far demand could plausibly land from the plan (P10-P90 range), valued at the reference price. It is "
    "not a realized loss, lost revenue or excess inventory. Each week's range is separate, so a sum over items or weeks "
    "is a ranking measure, not an 80% range for the total."
)


def usable(price: np.ndarray) -> np.ndarray:
    """Prices with unusable values (missing, zero, negative, infinite) turned into NaN."""
    p = np.asarray(price, dtype=float)
    return np.where(np.isfinite(p) & (p > 0), p, np.nan)


def directional_exposure(
    plan: np.ndarray, p10: np.ndarray, p90: np.ndarray, price: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """(upside, downside) in $ per cell against the selected plan: max(P90 - plan, 0) x price and
    max(plan - P10, 0) x price. NaN where the price is unusable. price: (n,) or the same shape as plan."""
    p = usable(price)
    if p.ndim == plan.ndim - 1:
        p = p[..., None]
    return np.maximum(p90 - plan, 0.0) * p, np.maximum(plan - p10, 0.0) * p


def budget_summary(cells: pd.DataFrame) -> dict[str, Any]:
    """Signed, gross positive, gross negative and absolute gap of the priced, budgeted cells, netted per item x region
    over the quarter; cells without a price or a budget are counted, never valued at zero."""
    ok = cells["gap_usd"].notna()
    d = cells[ok]
    out: dict[str, Any] = {
        "cells": len(cells),
        "cells_valued": int(ok.sum()),
        "cells_without_budget": int(cells["budget_units"].isna().sum()),
        "cells_without_price": int(cells["price"].isna().sum()),
        "grain": "item x region, netted over the quarter",
        "label": "budget = PROXY (assumption A9), not a finance-approved budget; " + VALUE_LABEL,
    }
    if d.empty:
        return out | dict.fromkeys(
            (
                "plan_usd",
                "budget_usd",
                "signed_gap_usd",
                "gross_over_usd",
                "gross_under_usd",
                "absolute_gap_usd",
            )
        )
    s = d.groupby(["item_id", "state_id"])["gap_usd"].sum()
    out |= {
        "plan_usd": float((d["plan_units"] * d["price"]).sum()),
        "budget_usd": float((d["budget_units"] * d["price"]).sum()),
        "signed_gap_usd": float(s.sum()),
        "gross_over_usd": float(s[s > 0].sum()),
        "gross_under_usd": float(s[s < 0].sum()),
        "absolute_gap_usd": float(s.abs().sum()),
        "gap_by_cause_usd": {str(k): float(v) for k, v in d.groupby("cause")["gap_usd"].sum().items()},
        "gap_by_category_usd": {str(k): float(v) for k, v in d.groupby("cat_id")["gap_usd"].sum().items()},
        "gap_by_region_usd": {str(k): float(v) for k, v in d.groupby("state_id")["gap_usd"].sum().items()},
    }
    return out
