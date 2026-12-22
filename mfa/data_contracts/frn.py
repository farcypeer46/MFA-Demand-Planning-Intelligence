"""Data contract for the FreshRetailNet-50K training split (ADR-029). Fails loudly on any violation.

The contract describes the publisher's file as downloaded (revision c374e85). Quirks that are real properties of the
data (discount = 0.0, discount > 1.0, activity/discount disagreement) are counted and reported, never "fixed".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa

EXPECTED_SCHEMA: dict[str, str] = {
    "city_id": "int64",
    "store_id": "int64",
    "management_group_id": "int64",
    "first_category_id": "int64",
    "second_category_id": "int64",
    "third_category_id": "int64",
    "product_id": "int64",
    "dt": "string",
    "sale_amount": "double",
    "hours_sale": "list<element: double>",
    "stock_hour6_22_cnt": "int32",
    "hours_stock_status": "list<element: int64>",
    "discount": "double",
    "holiday_flag": "int32",
    "activity_flag": "int32",
    "precpt": "double",
    "avg_temperature": "double",
    "avg_humidity": "double",
    "avg_wind_level": "double",
}
PRIMARY_KEY = ("store_id", "product_id", "dt")
COLUMN_DEFINITIONS: dict[str, str] = {
    "city_id": "Encoded city id (publisher encoding)",
    "store_id": "Encoded store id; each store belongs to exactly one city",
    "management_group_id": "Encoded top level of the product hierarchy",
    "first_category_id": "Encoded category level 1",
    "second_category_id": "Encoded category level 2",
    "third_category_id": "Encoded category level 3",
    "product_id": "Encoded product id (no names are published)",
    "dt": "Calendar date (string in the file)",
    "sale_amount": "Daily sales quantity after global normalization (multiplied by an undisclosed coefficient): "
    "NOT units, NOT money",
    "hours_sale": "24 hourly normalized sales; their sum equals sale_amount",
    "stock_hour6_22_cnt": "Out-of-stock hours between 06:00 and 21:59 (16 trading hours)",
    "hours_stock_status": "24 hourly flags; 1 = out of stock. Overnight hours are often flagged and are not used",
    "discount": "Discount rate, 1.0 = no discount, 0.9 = 10% off. 0.0 and > 1.0 occur and are treated as anomalous",
    "holiday_flag": "1 on weekends and public holidays",
    "activity_flag": "Promotional activity indicator; can disagree with discount",
    "precpt": "Total precipitation (not used by the investigation tools)",
    "avg_temperature": "Average temperature (not used)",
    "avg_humidity": "Average humidity (not used)",
    "avg_wind_level": "Average wind force (not used)",
}


class FrnContractError(RuntimeError):
    """The FRN file violates its data contract."""


@dataclass
class FrnQualityReport:
    """What the contract checked, with counts (stored in frn_meta and the run manifest)."""

    rows: int = 0
    series: int = 0
    dates: int = 0
    date_min: str = ""
    date_max: str = ""
    stores: int = 0
    products: int = 0
    cities: int = 0
    discount_zero_rows: int = 0
    discount_above_one_rows: int = 0
    activity_discount_disagreement_rows: int = 0
    checks: dict[str, bool] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def check_schema(schema: pa.Schema) -> None:
    """Column names and types must match the published contract exactly."""
    got = {f.name: str(f.type) for f in schema}
    missing = sorted(set(EXPECTED_SCHEMA) - set(got))
    extra = sorted(set(got) - set(EXPECTED_SCHEMA))
    wrong = sorted(c for c in EXPECTED_SCHEMA if c in got and got[c] != EXPECTED_SCHEMA[c])
    if missing or extra or wrong:
        raise FrnContractError(f"schema mismatch: missing={missing} extra={extra} wrong_type={wrong}")


def validate(
    df: pd.DataFrame,
    status: np.ndarray,
    hourly_sales: np.ndarray,
    *,
    expected_rows: int | None,
    expected_series: int | None,
    days_per_series: int,
    trading_start: int,
    trading_end: int,
) -> FrnQualityReport:
    """Validate one loaded split. `status` and `hourly_sales` are (rows, 24) arrays aligned with `df`."""
    r = FrnQualityReport()
    n = len(df)
    r.rows = n
    r.series = int(df.groupby(["store_id", "product_id"]).ngroups) if n else 0
    r.dates = int(df["dt"].nunique())
    r.date_min, r.date_max = str(df["dt"].min()), str(df["dt"].max())
    r.stores, r.products, r.cities = (int(df[c].nunique()) for c in ("store_id", "product_id", "city_id"))
    checks = r.checks
    checks["row_count"] = expected_rows is None or n == expected_rows
    checks["series_count"] = expected_series is None or r.series == expected_series
    per = df.groupby(["store_id", "product_id"]).size()
    checks["complete_grid"] = bool((per == days_per_series).all()) and r.dates == days_per_series
    checks["unique_primary_key"] = not bool(df.duplicated(list(PRIMARY_KEY)).any())
    checks["no_nulls"] = not bool(df.isna().any().any())
    checks["non_negative_sales"] = bool((df["sale_amount"] >= 0).all()) and bool((hourly_sales >= 0).all())
    checks["hourly_shape"] = status.shape == (n, 24) and hourly_sales.shape == (n, 24)
    checks["status_binary"] = bool(np.isin(status, (0, 1)).all())
    checks["stock_count_matches_status"] = bool(
        (status[:, trading_start:trading_end].sum(1) == df["stock_hour6_22_cnt"].to_numpy()).all()
    )
    checks["daily_equals_hourly"] = bool(
        (np.abs(hourly_sales.sum(1) - df["sale_amount"].to_numpy()) < 1e-6).all()
    )
    checks["store_in_one_city"] = bool((df.groupby("store_id")["city_id"].nunique() == 1).all())
    checks["discount_non_negative"] = bool((df["discount"] >= 0).all())
    disc = df["discount"].to_numpy()
    r.discount_zero_rows = int((disc == 0).sum())
    r.discount_above_one_rows = int((disc > 1).sum())
    valid_disc = (disc > 0) & (disc < 1)
    act = df["activity_flag"].to_numpy() == 1
    r.activity_discount_disagreement_rows = int((valid_disc & ~act).sum() + (act & (disc == 1)).sum())
    failed = [k for k, ok in checks.items() if not ok]
    if failed:
        raise FrnContractError(f"FRN contract violated: {failed}")
    return r
