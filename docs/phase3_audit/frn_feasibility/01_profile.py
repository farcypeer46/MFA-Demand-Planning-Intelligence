"""Step 1: provenance, dimensions, field semantics and data quality of the FreshRetailNet-50K training split.

Run: uv run python -I docs/phase3_audit/frn_feasibility/01_profile.py
Writes outputs/01_profile.json. Read-only on data; no AI calls.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frn_common import EXPECTED_SHA256, TRAIN, dump, load


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    r: dict[str, object] = {}
    digest = sha256(TRAIN)
    r["sha256"] = digest
    r["sha256_matches_publisher"] = digest == EXPECTED_SHA256
    df, hs, hst = load()
    assert hs is not None and hst is not None
    n = len(df)
    key = ["store_id", "product_id"]
    r["rows"] = n
    r["series"] = int(df.groupby(key).ngroups)
    for c in [
        "city_id",
        "store_id",
        "product_id",
        "management_group_id",
        "first_category_id",
        "second_category_id",
        "third_category_id",
    ]:
        r[f"n_{c}"] = int(df[c].nunique())
    r["date_min"], r["date_max"] = str(df.dt.min().date()), str(df.dt.max().date())
    r["n_dates"] = int(df.dt.nunique())
    per = df.groupby(key).size()
    r["days_per_series"] = {"min": int(per.min()), "max": int(per.max())}
    r["duplicate_keys"] = int(df.duplicated(key + ["dt"]).sum())
    r["store_in_multiple_cities"] = int((df.groupby("store_id").city_id.nunique() > 1).sum())
    r["nulls"] = {c: int(v) for c, v in df.isna().sum().items() if v}
    r["hourly_nan"] = {"hours_sale": int(np.isnan(hs).sum())}
    r["negatives"] = {"sale_amount": int((df.sale_amount < 0).sum()), "hours_sale": int((hs < 0).sum())}

    # Daily vs hourly reconciliation
    diff = np.abs(hs.sum(1) - df.sale_amount.to_numpy())
    r["daily_eq_sum_hourly_share_tol_1e6"] = float((diff < 1e-6).mean())
    r["daily_vs_hourly_absdiff_max"] = float(diff.max())

    # Normalized quantities: granularity of positive values
    pos = df.sale_amount[df.sale_amount > 0].to_numpy()
    r["sale_amount_positive_share"] = float((df.sale_amount > 0).mean())
    r["sale_amount_quantiles"] = {q: float(np.quantile(df.sale_amount, q)) for q in [0.5, 0.9, 0.99, 1.0]}
    r["sale_amount_min_positive"] = float(pos.min())
    hpos = hs[hs > 0]
    r["hours_sale_min_positive"] = float(hpos.min())
    r["hours_sale_10_smallest_distinct"] = [float(x) for x in np.unique(np.round(hpos, 8))[:10]]

    # Stock status semantics
    r["hours_stock_status_values"] = {int(v): int(c) for v, c in zip(*np.unique(hst, return_counts=True))}
    s622 = hst[:, 6:22].sum(1)
    s623 = hst[:, 6:23].sum(1)
    cnt = df.stock_hour6_22_cnt.to_numpy()
    r["stock_cnt_eq_sum_status_6_21"] = float((s622 == cnt).mean())
    r["stock_cnt_eq_sum_status_6_22"] = float((s623 == cnt).mean())
    r["stock_hour6_22_cnt_range"] = [int(cnt.min()), int(cnt.max())]
    # If 1 = out of stock, sales in status-1 hours should be rare
    st1 = hst == 1
    r["share_hours_status1"] = float(st1.mean())
    r["share_hours_status1_within_6_21"] = float(st1[:, 6:22].mean())
    r["share_status1_hours_with_sales"] = float((hs[st1] > 0).mean())
    r["share_status0_hours_with_sales"] = float((hs[~st1] > 0).mean())
    r["share_sales_volume_in_status1_hours"] = float(hs[st1].sum() / hs.sum())
    r["share_days_any_stockout_6_21"] = float((cnt > 0).mean())
    r["share_days_full_stockout_6_21"] = float((cnt >= 16).mean())
    r["hour_profile_status1_share"] = [float(x) for x in st1.mean(0)]
    r["hour_profile_sales_share"] = [float(x) for x in hs.sum(0) / hs.sum()]
    # Series-level stockout incidence
    df["so_day"] = cnt > 0
    so_share = df.groupby(key).so_day.mean()
    r["series_stockout_day_share_quantiles"] = {
        q: float(so_share.quantile(q)) for q in [0.1, 0.25, 0.5, 0.75, 0.9]
    }
    r["series_never_stockout"] = int((so_share == 0).sum())
    r["series_always_stockout_some_hour"] = int((so_share == 1).sum())
    tot = df.groupby(key).sale_amount.sum()
    r["series_zero_total_sales"] = int((tot == 0).sum())

    # Covariates
    r["discount_range"] = [float(df.discount.min()), float(df.discount.max())]
    r["discount_lt_1_share"] = float((df.discount < 1).mean())
    r["discount_gt_1_rows"] = int((df.discount > 1).sum())
    r["activity_flag_share"] = float(df.activity_flag.mean())
    r["holiday_flag_share"] = float(df.holiday_flag.mean())
    r["activity_vs_discount_crosstab"] = {
        f"activity={a},discounted={d}": int(v)
        for (a, d), v in df.groupby([df.activity_flag, df.discount < 1]).size().items()
    }
    # Is discount constant within a series? Within a store-date across products? (promotion design)
    r["series_with_any_discount_change"] = int((df.groupby(key).discount.nunique() > 1).sum())
    r["weather_constant_within_city_date"] = float(
        (df.groupby(["city_id", "dt"]).avg_temperature.nunique() == 1).mean()
    )
    r["holiday_constant_within_date"] = float((df.groupby("dt").holiday_flag.nunique() == 1).mean())
    # Peer structure: how many stores carry each product within a city
    peers = (
        df.drop_duplicates(["city_id", "store_id", "product_id"]).groupby(["city_id", "product_id"]).size()
    )
    r["stores_per_city_product_quantiles"] = {
        q: float(peers.quantile(q)) for q in [0.1, 0.25, 0.5, 0.75, 0.9]
    }
    r["series_with_ge5_peer_stores_same_city"] = int(
        df.drop_duplicates(key)
        .merge(peers.rename("np").reset_index(), on=["city_id", "product_id"])
        .query("np >= 6")
        .shape[0]
    )
    r["absent_fields"] = [
        "price",
        "cost",
        "inventory on hand",
        "orders/shipments",
        "replenishment/lead time",
        "store open/closed",
        "promotion type or mechanics beyond discount and activity_flag",
        "product names (all IDs encoded)",
    ]
    dump("01_profile.json", r)


if __name__ == "__main__":
    main()
