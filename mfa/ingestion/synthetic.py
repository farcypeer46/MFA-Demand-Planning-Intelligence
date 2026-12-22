"""SYNTHETIC M5-shaped data for offline tests and CI (real M5 is never committed)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from mfa.ingestion.adapters.base import RawBundle

STORES = [("CA_1", "CA"), ("CA_2", "CA"), ("TX_1", "TX"), ("WI_1", "WI")]


def make_bundle(n_items: int = 6, n_weeks: int = 130, seed: int = 0, partial_days: int = 2) -> RawBundle:
    """Seasonal Poisson demand with price cuts (promo uplift) and one planted stockout run."""
    rng = np.random.default_rng(seed)
    n_days = n_weeks * 7 + partial_days
    start = pd.Timestamp("2011-01-29")  # a Saturday, like M5
    dates = pd.date_range(start, periods=n_days + 28, freq="D")
    cal = pd.DataFrame({"date": dates, "d": [f"d_{i + 1}" for i in range(len(dates))]})
    cal["wm_yr_wk"] = 11101 + (np.arange(len(dates)) // 7)
    cal["weekday"] = cal["date"].dt.day_name()
    xmas = cal["date"].dt.strftime("%m-%d") == "12-25"
    cal["event_name_1"] = pd.Series("Christmas", index=cal.index).where(xmas, None)
    cal["event_type_1"] = pd.Series("National", index=cal.index).where(xmas, None)
    cal["event_name_2"] = None
    cal["event_type_2"] = None
    for s in ("CA", "TX", "WI"):
        cal[f"snap_{s}"] = (cal["date"].dt.day <= 10).astype(int)

    rows, prices = [], []
    for k in range(n_items):
        cat = "HOBBIES" if k % 2 == 0 else "HOUSEHOLD"
        item = f"{cat}_1_{k + 1:03d}"
        base_price = float(rng.uniform(2, 20))
        launch = 0 if k != n_items - 1 else n_weeks - 20  # last item is a new launch (NPI)
        for store, state in STORES:
            level = float(rng.uniform(0.5, 4.0))
            wk_price = np.full(n_weeks + 5, base_price)
            promo_weeks = rng.choice(np.arange(10, n_weeks), size=max(3, n_weeks // 15), replace=False)
            wk_price[promo_weeks] = base_price * 0.7
            day_idx = np.arange(n_days)
            wk = day_idx // 7
            season = 1 + 0.4 * np.sin(2 * np.pi * day_idx / 364.0)
            uplift = np.where(wk_price[np.minimum(wk, n_weeks - 1)] < base_price, 1.8, 1.0)
            lam = level * season * uplift
            u = rng.poisson(lam).astype(float)
            u[wk < launch] = 0
            if k == 0 and store == "CA_1":
                u[400:415] = 0  # planted stockout
            rows.append(
                {
                    "id": f"{item}_{store}_evaluation",
                    "item_id": item,
                    "dept_id": f"{cat}_1",
                    "cat_id": cat,
                    "store_id": store,
                    "state_id": state,
                    **{f"d_{i + 1}": u[i] for i in range(n_days)},
                }
            )
            for w in range(launch, n_weeks + 5):
                prices.append(
                    {
                        "store_id": store,
                        "item_id": item,
                        "wm_yr_wk": 11101 + w,
                        "sell_price": round(float(wk_price[w]), 2),
                    }
                )
    sales = pd.DataFrame(rows)
    return RawBundle(sales=sales, calendar=cal, prices=pd.DataFrame(prices))
