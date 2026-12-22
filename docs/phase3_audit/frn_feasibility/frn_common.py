"""Shared loader for the FreshRetailNet-50K feasibility check (training split only).

Read-only. Reads the public training split downloaded to data/raw/freshretailnet50k/ (git-ignored).
Never reads the eval split. No AI calls, no network.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[3]
TRAIN = ROOT / "data" / "raw" / "freshretailnet50k" / "train.parquet"
OUT = Path(__file__).resolve().parent / "outputs"
EXPECTED_SHA256 = (
    "6706832db892bbae4969c19d87e07975d2543d2ba7d7d4756360654785de5a3d"  # HF LFS oid, rev c374e85
)
SCALAR = [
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
    "precpt",
    "avg_temperature",
    "avg_humidity",
    "avg_wind_level",
]


def load(with_hours: bool = True) -> tuple[pd.DataFrame, np.ndarray | None, np.ndarray | None]:
    """Load the training split sorted by store, product, date. Hourly arrays are (n_rows, 24)."""
    if "eval" in TRAIN.name:  # guard: this check must never touch the eval split
        sys.exit("refusing to read eval split")
    cols = SCALAR + (["hours_sale", "hours_stock_status"] if with_hours else [])
    tbl = pq.read_table(TRAIN, columns=cols)
    df = tbl.select(SCALAR).to_pandas()
    hs = hst = None
    if with_hours:
        hs_col = tbl.column("hours_sale").combine_chunks()
        st_col = tbl.column("hours_stock_status").combine_chunks()
        lens = np.diff(hs_col.offsets.to_numpy())
        lens2 = np.diff(st_col.offsets.to_numpy())
        if not (np.all(lens == 24) and np.all(lens2 == 24)):
            sys.exit(f"hourly arrays not length 24: {np.unique(lens)}, {np.unique(lens2)}")
        hs = hs_col.flatten().to_numpy().reshape(-1, 24)
        hst = st_col.flatten().to_numpy().reshape(-1, 24)
    df["dt"] = pd.to_datetime(df["dt"])
    order = np.lexsort((df["dt"].to_numpy(), df["product_id"].to_numpy(), df["store_id"].to_numpy()))
    df = df.iloc[order].reset_index(drop=True)
    if with_hours:
        assert hs is not None and hst is not None
        hs, hst = hs[order], hst[order]
    return df, hs, hst


def dump(name: str, obj: object) -> None:
    OUT.mkdir(exist_ok=True)
    (OUT / name).write_text(
        json.dumps(obj, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o))
    )
