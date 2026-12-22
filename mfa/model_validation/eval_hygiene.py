"""Hygiene and false-zero evals on planted defects (SYNTHETIC injections into a copy of the data).

- Hygiene: plant known defects of every deterministic type, run each check, and measure recall and precision
  against detections on the clean copy (pre-existing issues in real data are not counted against precision).
- False zeros: zero out real sales for 7-21 consecutive on-sale days in high-velocity series, run the detector,
  and measure run/day detection and imputation WAPE vs. the true masked units (baseline: no correction = zeros).
"""

from __future__ import annotations

import dataclasses
from typing import Any

import numpy as np
import pandas as pd

from mfa.frames import cell, rows
from mfa.ingestion import hygiene as hy
from mfa.ingestion.adapters.base import RawBundle
from mfa.ingestion.panel import DailyPanel, build_panel, day_columns, to_weekly
from mfa.ingestion.unconstrain import detect_false_zeros

Key = tuple[str, str, str, str]  # check, item_id, store_id, period


def _keys(issues: pd.DataFrame) -> set[Key]:
    return {(r.check, str(r.item_id), str(r.store_id), str(r.period)) for r in rows(issues)}


def sample_bundle(bundle: RawBundle, n_series: int, seed: int) -> RawBundle:
    """Random subset of item x store rows (keeps the eval fast on full M5)."""
    if len(bundle.sales) <= n_series:
        return bundle
    sales = bundle.sales.sample(n=n_series, random_state=seed).reset_index(drop=True)
    keys = set(zip(sales["item_id"], sales["store_id"], strict=True))
    prices = bundle.prices[
        [k in keys for k in zip(bundle.prices["item_id"], bundle.prices["store_id"], strict=True)]
    ]
    return RawBundle(sales=sales, calendar=bundle.calendar, prices=prices.reset_index(drop=True))


def eval_hygiene(
    bundle: RawBundle, categories: list[str], multiple: float, seed: int, per_type: int = 3
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Plant `per_type` defects of each type; return per-type recall/precision and a summary."""
    rng = np.random.default_rng(seed)
    panel = build_panel(bundle)
    n, d = panel.units.shape
    planted: dict[str, set[Key]] = {}
    results: dict[str, tuple[set[Key], set[Key]]] = {}  # check -> (clean detections, defective detections)

    def pick_cells(mask: np.ndarray, k: int) -> list[tuple[int, int]]:
        r, c = np.nonzero(mask)
        idx = rng.choice(len(r), size=min(k, len(r)), replace=False)
        return [(int(r[i]), int(c[i])) for i in idx]

    ident = panel.index
    dnames = panel.days["d"].to_numpy()

    # duplicate keys
    dup_rows = rng.choice(len(bundle.sales), size=per_type, replace=False)
    sales_dup = pd.concat([bundle.sales, bundle.sales.iloc[dup_rows]], ignore_index=True)
    planted["duplicate_key"] = {
        ("duplicate_key", r.item_id, r.store_id, "") for r in rows(bundle.sales.iloc[dup_rows])
    }
    results["duplicate_key"] = (
        _keys(hy.check_duplicate_keys(bundle.sales)),
        _keys(hy.check_duplicate_keys(sales_dup)),
    )

    # negative and non-integer units
    units = panel.units.copy()
    neg = pick_cells(units > 0, per_type)
    for r, c in neg:
        units[r, c] = -units[r, c]
    frac = pick_cells((units > 0) & (panel.units > 0), per_type)
    for r, c in frac:
        units[r, c] = units[r, c] + 0.5
    bad_panel = dataclasses.replace(panel, units=units)
    planted["negative_units"] = {
        ("negative_units", cell(ident, r, "item_id"), cell(ident, r, "store_id"), dnames[c]) for r, c in neg
    }
    planted["non_integer_units"] = {
        ("non_integer_units", cell(ident, r, "item_id"), cell(ident, r, "store_id"), dnames[c])
        for r, c in frac
    }
    clean_u, bad_u = _keys(hy.check_units(panel)), _keys(hy.check_units(bad_panel))
    for chk in ("negative_units", "non_integer_units"):
        results[chk] = ({k for k in clean_u if k[0] == chk}, {k for k in bad_u if k[0] == chk})

    # unknown ids
    extra = bundle.sales.iloc[rng.choice(len(bundle.sales), size=per_type, replace=False)].copy()
    extra["item_id"] = [f"{c}_9_{900 + i}" for i, c in enumerate(extra["cat_id"])]
    sales_unk = pd.concat([bundle.sales, extra], ignore_index=True)
    planted["unknown_id"] = {("unknown_id", r.item_id, r.store_id, "") for r in rows(extra)}
    results["unknown_id"] = (
        _keys(hy.check_unknown_ids(bundle.sales, bundle.prices, categories)),
        _keys(hy.check_unknown_ids(sales_unk, bundle.prices, categories)),
    )

    # calendar gaps (drop interior days)
    cal = bundle.calendar.copy()
    in_sales = set(day_columns(bundle.sales))
    cand = [i for i in range(10, len(cal) - 10) if cal.iloc[i]["d"] in in_sales]
    drop = sorted(rng.choice(cand[::7], size=per_type, replace=False))
    cal_gap = cal.drop(cal.index[drop]).reset_index(drop=True)
    planted["calendar_gap"] = set()
    for i in drop:
        nxt = pd.Timestamp(cal.iloc[i + 1]["date"]).date()
        planted["calendar_gap"].add(("calendar_gap", "", "", str(nxt)))
        planted["calendar_gap"].add(("calendar_gap", "", "", str(cal.iloc[i]["d"])))
    results["calendar_gap"] = (
        _keys(hy.check_calendar(bundle.sales, cal)),
        _keys(hy.check_calendar(bundle.sales, cal_gap)),
    )

    # sold without price (remove the price of store-weeks with sales)
    price = panel.price.copy()
    sold_w = to_weekly(panel.units, panel.day_week, len(panel.weeks)) > 0
    cells = pick_cells(sold_w & ~np.isnan(price), per_type)
    for r, c in cells:
        price[r, c] = np.nan
    planted["sold_without_price"] = {
        (
            "sold_without_price",
            cell(ident, r, "item_id"),
            cell(ident, r, "store_id"),
            str(int(panel.weeks[c])),
        )
        for r, c in cells
    }
    results["sold_without_price"] = (
        _keys(hy.check_sold_without_price(panel)),
        _keys(hy.check_sold_without_price(dataclasses.replace(panel, price=price))),
    )

    # price outliers (x10)
    price2 = panel.price.copy()
    cells = pick_cells(~np.isnan(price2), per_type)
    for r, c in cells:
        price2[r, c] *= 10
    planted["price_outlier"] = {
        ("price_outlier", cell(ident, r, "item_id"), cell(ident, r, "store_id"), str(int(panel.weeks[c])))
        for r, c in cells
    }
    results["price_outlier"] = (
        _keys(hy.check_price_outliers(panel, multiple)),
        _keys(hy.check_price_outliers(dataclasses.replace(panel, price=price2), multiple)),
    )

    # weekly reconcile (corrupt the weekly aggregate)
    weekly = to_weekly(panel.units, panel.day_week, len(panel.weeks))
    w2 = weekly.copy()
    cells = pick_cells(np.ones_like(w2, dtype=bool), per_type)
    for r, c in cells:
        w2[r, c] += 3
    planted["weekly_reconcile"] = {
        ("weekly_reconcile", cell(ident, r, "item_id"), cell(ident, r, "store_id"), str(int(panel.weeks[c])))
        for r, c in cells
    }
    results["weekly_reconcile"] = (
        _keys(hy.check_weekly_reconcile(panel, weekly)),
        _keys(hy.check_weekly_reconcile(panel, w2)),
    )

    out_rows = []
    for chk, truth in planted.items():
        clean, bad = results[chk]
        new = bad - clean
        tp = len(truth & bad)
        out_rows.append(
            {
                "check": chk,
                "planted": len(truth),
                "detected_new": len(new),
                "true_positives": tp,
                "recall": tp / len(truth) if truth else np.nan,
                "precision": len(truth & new) / len(new) if new else np.nan,
                "preexisting_in_clean": len(clean),
                "label": "SYNTHETIC planted defects",
            }
        )
    df = pd.DataFrame(out_rows)
    summary = {
        "series": int(n),
        "days": int(d),
        "min_recall": float(df["recall"].min()),
        "pass_100pct_recall": bool((df["recall"] == 1.0).all()),
    }
    return df, summary


def eval_false_zeros(
    panel: DailyPanel,
    min_run: int,
    trailing: int,
    p_thr: float,
    seed: int,
    n_masks: int = 200,
    min_rate: float = 2.0,
    max_run: int | None = None,
) -> dict[str, Any]:
    """Mask real sales in high-velocity series and test detection + imputation (SYNTHETIC injection)."""
    rng = np.random.default_rng(seed)
    on_sale = panel.on_sale_day
    units = panel.units.copy()
    rate = np.where(
        on_sale.sum(axis=1) > 0, (units * on_sale).sum(axis=1) / np.maximum(on_sale.sum(axis=1), 1), 0
    )
    fast = np.nonzero(rate >= min_rate)[0]
    if fast.size == 0:
        return {"masks": 0, "note": "no series above the velocity threshold"}
    masked = np.zeros(units.shape, dtype=bool)
    truth = units.copy()
    runs = []
    for _ in range(n_masks):
        i = int(rng.choice(fast))
        sale_idx = np.nonzero(on_sale[i])[0]
        L = int(rng.integers(7, 22))
        if sale_idx.size < trailing + L + 10:
            continue
        s = int(rng.integers(trailing, sale_idx.size - L))
        cols = sale_idx[s : s + L]
        if masked[i, cols].any() or units[i, cols].sum() == 0:
            continue
        units[i, cols] = 0
        masked[i, cols] = True
        runs.append((i, cols))
    clean = detect_false_zeros(panel.units, on_sale, min_run, trailing, p_thr, max_run)
    res = detect_false_zeros(units, on_sale, min_run, trailing, p_thr, max_run)
    new_flag = res.flagged & ~clean.flagged
    detected_runs = sum(res.flagged[i, cols].mean() >= 0.5 for i, cols in runs)
    tp_days = int((res.flagged & masked).sum())
    true_units = truth[masked].sum()
    return {
        "label": "SYNTHETIC masking of real sales",
        "masks": len(runs),
        "masked_days": int(masked.sum()),
        "run_recall": detected_runs / len(runs) if runs else float("nan"),
        "day_recall": tp_days / masked.sum() if masked.sum() else float("nan"),
        "day_precision": tp_days / new_flag.sum() if new_flag.sum() else float("nan"),
        "imputation_wape": float(np.abs(res.unconstrained[masked] - truth[masked]).sum() / true_units),
        "no_correction_wape": 1.0,
        "series_above_velocity": int(fast.size),
    }
