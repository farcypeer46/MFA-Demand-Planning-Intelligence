"""Build the isolated FRN benchmark database (ADR-029) from the verified training split.

Tables (all keyed by store_id x product_id; `dataset` = 'FRN' in frn_meta):
- frn_meta: provenance (repo, revision, SHA-256, license, citation, build time, quality report).
- frn_series: hierarchy per series.
- frn_daily: one row per series-day with trading-hour availability measures and validated discount.
- frn_weekly: series x week aggregates for the 12 complete Wed-Tue weeks.
- frn_forecast_versions: statistical baseline forecasts (eval plan v2.5 section 15.2), lag 1 and lag 2, by origin.

The eval split is never read. The database is written to a temporary file and renamed (atomic).
"""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from mfa.data_contracts.frn import FrnContractError, check_schema, validate
from mfa.investigation.settings import InvestigationSettings
from mfa.log import get_logger
from mfa.run import sha256_file

log = get_logger(__name__)
SCALARS = [
    "city_id",
    "store_id",
    "management_group_id",
    "first_category_id",
    "second_category_id",
    "third_category_id",
    "product_id",
    "dt",
    "sale_amount",
    "stock_hour6_22_cnt",
    "discount",
    "holiday_flag",
    "activity_flag",
]


def _hourly(table: Any, name: str) -> np.ndarray:
    col = table.column(name).combine_chunks()
    lens = np.diff(col.offsets.to_numpy())
    if not np.all(lens == 24):
        raise FrnContractError(f"{name}: hourly arrays are not all length 24")
    return np.asarray(col.flatten().to_numpy()).reshape(-1, 24)


def availability_measures(status: np.ndarray, start: int, end: int, late_hour: int) -> dict[str, np.ndarray]:
    """Per-day trading-hour availability measures from the hourly stock status (1 = out of stock).

    - first_oos_hour: first out-of-stock trading hour (-1 if none);
    - max_consecutive_oos: longest run of out-of-stock trading hours;
    - block_to_close: every out-of-stock trading hour forms one block ending at the last trading hour (sell-out shape);
    - late_stockout / early_stockout: first out-of-stock hour >= late_hour / < late_hour.
    """
    h = status[:, start:end].astype(np.int8)
    any_oos = h.any(1)
    first = np.where(any_oos, h.argmax(1) + start, -1)
    run = np.zeros(len(h), dtype=np.int16)
    best = np.zeros(len(h), dtype=np.int16)
    for j in range(h.shape[1]):
        run = np.where(h[:, j] == 1, run + 1, 0).astype(np.int16)
        best = np.maximum(best, run)
    tail = np.cumprod(h[:, ::-1], axis=1).sum(1)
    total = h.sum(1)
    return {
        "first_oos_hour": first.astype(np.int16),
        "max_consecutive_oos": best,
        "block_to_close": any_oos & (tail == total),
        "late_stockout": any_oos & (first >= late_hour),
        "early_stockout": any_oos & (first < late_hour),
    }


def daily_frame(s: InvestigationSettings, df: pd.DataFrame, status: np.ndarray) -> pd.DataFrame:
    """Series-day table with validated discount and availability measures (no imputation)."""
    f = s.frn
    out = df[
        [
            "store_id",
            "product_id",
            "city_id",
            "dt",
            "sale_amount",
            "stock_hour6_22_cnt",
            "discount",
            "activity_flag",
            "holiday_flag",
        ]
    ].copy()
    out = out.rename(
        columns={"sale_amount": "sales", "stock_hour6_22_cnt": "oos_hours", "discount": "discount_raw"}
    )
    out["dt"] = pd.to_datetime(out["dt"]).dt.date
    dates = sorted(out["dt"].unique())
    day_of = {d: i for i, d in enumerate(dates)}
    out["day_idx"] = out["dt"].map(day_of).astype("int16")
    first = f.first_week_day_index
    out["week_idx"] = np.where(out["day_idx"] >= first, (out["day_idx"] - first) // 7, -1).astype("int16")
    out["weekday"] = pd.to_datetime(out["dt"]).dt.dayofweek.astype("int8")
    disc = out["discount_raw"].to_numpy()
    valid = (disc > 0) & (disc <= 1)
    out["discount_valid"] = valid
    out["discount_depth"] = np.where(valid, 1 - disc, np.nan)
    out["material_stockout"] = out["oos_hours"] >= f.material_stockout_hours
    for k, v in availability_measures(
        status, f.trading_hour_start, f.trading_hour_end, f.late_stockout_hour
    ).items():
        out[k] = v
    return out


def weekly_frame(daily: pd.DataFrame, trading_hours: int) -> pd.DataFrame:
    """Series x week aggregates for complete weeks (week_idx >= 0)."""
    d = daily[daily["week_idx"] >= 0].copy()
    d["disagree"] = (d["discount_valid"] & (d["discount_raw"] < 1) & (d["activity_flag"] == 0)) | (
        (d["activity_flag"] == 1) & (d["discount_raw"] == 1)
    )
    g = d.groupby(["store_id", "product_id", "week_idx"], sort=True)
    w = g.agg(
        city_id=("city_id", "first"),
        week_start=("dt", "min"),
        week_end=("dt", "max"),
        days=("dt", "size"),
        sales=("sales", "sum"),
        oos_hours=("oos_hours", "sum"),
        material_stockout_days=("material_stockout", "sum"),
        late_stockout_days=("late_stockout", "sum"),
        early_stockout_days=("early_stockout", "sum"),
        sellout_shape_days=("block_to_close", "sum"),
        max_consecutive_oos=("max_consecutive_oos", "max"),
        valid_discount_days=("discount_valid", "sum"),
        mean_discount_depth=("discount_depth", "mean"),
        activity_share=("activity_flag", "mean"),
        holiday_days=("holiday_flag", "sum"),
        disagreement_days=("disagree", "sum"),
    ).reset_index()
    w["oos_share"] = w["oos_hours"] / (trading_hours * w["days"])
    w["anomalous_discount_days"] = w["days"] - w["valid_discount_days"]
    return w


def forecast_versions(weekly: pd.DataFrame, baseline_weeks: int) -> pd.DataFrame:
    """Statistical baseline forecasts: at origin o (end of week o) the forecast for o+1 (lag 1) and o+2 (lag 2) is the
    mean weekly sales of weeks o-(baseline_weeks-1)..o. Also the last-week baseline (sales of week o) for o+1.
    Labeled 'statistical baseline forecast (FRN benchmark)'; never a planner forecast."""
    w = weekly.sort_values(["store_id", "product_id", "week_idx"])
    roll = w.groupby(["store_id", "product_id"])["sales"].transform(
        lambda x: x.rolling(baseline_weeks, min_periods=baseline_weeks).mean()
    )
    base = w[["store_id", "product_id", "week_idx"]].assign(fcst=roll, last_week=w["sales"])
    base = base.dropna(subset=["fcst"]).rename(columns={"week_idx": "origin_week"})
    rows = []
    for lag in (1, 2):
        rows.append(
            base.assign(target_week=base["origin_week"] + lag, lag=lag, method="mean_last_4_weeks")[
                ["store_id", "product_id", "origin_week", "target_week", "lag", "method", "fcst"]
            ]
        )
    lw = base.assign(target_week=base["origin_week"] + 1, lag=1, method="last_week", fcst=base["last_week"])[
        ["store_id", "product_id", "origin_week", "target_week", "lag", "method", "fcst"]
    ]
    rows.append(lw)
    return pd.concat(rows, ignore_index=True)


def load_and_validate(
    s: InvestigationSettings, path: Path | None = None
) -> tuple[pd.DataFrame, np.ndarray, dict[str, Any]]:
    """Read the training split, verify its checksum and contract; return scalars, hourly status, quality report."""
    p = path or s.path(s.frn.train_file)
    if "eval" in p.name.lower():
        raise FrnContractError("refusing to read the FRN eval split (ADR-029)")
    digest = sha256_file(p)
    if path is None and digest != s.frn.train_sha256:
        raise FrnContractError(f"checksum mismatch: {digest} != registered {s.frn.train_sha256}")
    pf = pq.ParquetFile(p)
    check_schema(pf.schema_arrow)
    tbl = pq.read_table(p)
    df = tbl.select(SCALARS).to_pandas()
    status = _hourly(tbl, "hours_stock_status")
    hourly_sales = _hourly(tbl, "hours_sale")
    q = validate(
        df,
        status,
        hourly_sales,
        expected_rows=s.frn.expected_rows if path is None else None,
        expected_series=s.frn.expected_series if path is None else None,
        days_per_series=s.frn.days_per_series,
        trading_start=s.frn.trading_hour_start,
        trading_end=s.frn.trading_hour_end,
    )
    order = np.lexsort((df["dt"].to_numpy(), df["product_id"].to_numpy(), df["store_id"].to_numpy()))
    df = df.iloc[order].reset_index(drop=True)
    return df, status[order], {"sha256": digest, **q.as_dict()}


def build_frn_database(
    s: InvestigationSettings, source: Path | None = None, out: Path | None = None
) -> dict[str, Any]:
    """Validate the training split and write the isolated benchmark database atomically."""
    df, status, quality = load_and_validate(s, source)
    daily = daily_frame(s, df, status)
    trading_hours = s.frn.trading_hour_end - s.frn.trading_hour_start
    weekly = weekly_frame(daily, trading_hours)
    fv = forecast_versions(weekly, s.exceptions.baseline_weeks)
    series = df.drop_duplicates(["store_id", "product_id"])[
        [
            "store_id",
            "product_id",
            "city_id",
            "management_group_id",
            "first_category_id",
            "second_category_id",
            "third_category_id",
        ]
    ].reset_index(drop=True)
    meta = {
        "dataset": "FRN",
        "dataset_id": s.frn.dataset_id,
        "hf_repo": s.frn.hf_repo,
        "revision": s.frn.revision,
        "version": s.frn.version,
        "license": s.frn.license,
        "citation": s.frn.citation,
        "split": "train",
        "notice": s.notice_frn,
        "built_utc": dt.datetime.now(dt.UTC).isoformat(),
        "quality": quality,
    }
    target = out or s.path(s.frn.database)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".building.duckdb")
    if tmp.exists():
        tmp.unlink()
    con = duckdb.connect(str(tmp))
    try:
        con.execute("CREATE TABLE frn_meta(key VARCHAR, value VARCHAR)")
        con.executemany(
            "INSERT INTO frn_meta VALUES (?, ?)",
            [(k, v if isinstance(v, str) else json.dumps(v, default=str)) for k, v in meta.items()],
        )
        for name, frame in (
            ("frn_series", series),
            ("frn_daily", daily),
            ("frn_weekly", weekly),
            ("frn_forecast_versions", fv),
        ):
            con.register("_tmp", frame)
            con.execute(f"CREATE TABLE {name} AS SELECT * FROM _tmp")
            con.unregister("_tmp")
        con.execute("CREATE INDEX idx_weekly ON frn_weekly(store_id, product_id, week_idx)")
        con.execute("CREATE INDEX idx_daily ON frn_daily(store_id, product_id, day_idx)")
    finally:
        con.close()
    os.replace(tmp, target)
    log.info("frn_database_built", path=str(target), rows=quality["rows"], series=quality["series"])
    return {"database": str(target), **meta}
