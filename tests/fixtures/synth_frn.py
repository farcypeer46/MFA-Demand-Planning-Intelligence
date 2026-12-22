"""SYNTHETIC test fixture: a tiny FreshRetailNet-shaped parquet with planted investigation scenarios.

Not real data. Used only by software tests (the real benchmark is never needed in CI). Layout: 2 cities x 5 stores
x 3 products x 90 days from 2024-03-28 (so week 0 starts on day index 6 = 2024-04-03, as in the real benchmark).

Planted scenarios (week index w covers days 6 + 7w .. 12 + 7w):
- S11-P101 week 5: decline with a same-week availability drop (stockout 12:00-21:59 every day).
- S12-P101 week 7: decline, peers normal, no stockout (localized).
- city 2 x P102 week 7: every store declines (widespread).
- S21-P103 week 9: deeper discount + activity flag + increase (promotion-associated).
- S22-P103: decline from week 4, availability drop only from week 6 (decline precedes the stockout).
- S13-P103: tiny volume, dropping in week 8 (insufficient volume).
- S14-P101 week 6: anomalous discount values 0.0 and 1.5 (data quality).
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

DAYS = 90
START = dt.date(2024, 3, 28)
CITIES = {1: [11, 12, 13, 14, 15], 2: [21, 22, 23, 24, 25]}
PRODUCTS = [101, 102, 103]
TRADING = (6, 22)


def week_days(w: int) -> range:
    return range(6 + 7 * w, 13 + 7 * w)


def _series(store: int, city: int, prod: int, rng: np.random.Generator) -> list[dict[str, object]]:
    base = 1.2 if (store, prod) != (13, 103) else 0.02
    mult = np.ones(DAYS)
    oos_from = np.full(DAYS, 99)  # first out-of-stock hour of the day (99 = none)
    disc = np.full(DAYS, 1.0)
    act = np.zeros(DAYS, dtype=int)
    if (store, prod) == (13, 103):
        for d in week_days(8):
            mult[d] = 0.1
    if (store, prod) == (14, 101):  # anomalous discount values (0.0 and > 1.0) in week 6
        for d in list(week_days(6))[:2]:
            disc[d] = 0.0
        disc[list(week_days(6))[2]] = 1.5
    if (store, prod) == (11, 101):
        for d in week_days(5):
            mult[d], oos_from[d] = 0.3, 12
    if (store, prod) == (12, 101):
        for d in week_days(7):
            mult[d] = 0.3
    if city == 2 and prod == 102:
        for d in week_days(7):
            mult[d] = 0.35
    if (store, prod) == (21, 103):
        for d in week_days(9):
            mult[d], disc[d], act[d] = 2.0, 0.6, 1
    if (store, prod) == (22, 103):
        for w in range(4, 12):
            for d in week_days(w):
                mult[d] = 0.4
        for w in range(6, 12):
            for d in week_days(w):
                oos_from[d] = 10
    rows = []
    for d in range(DAYS):
        status = [1 if (TRADING[0] <= h < TRADING[1] and h >= oos_from[d]) else 0 for h in range(24)]
        hours = []
        for h in range(24):
            if TRADING[0] <= h < TRADING[1] and not status[h]:
                hours.append(round(float(base * mult[d] * (0.8 + 0.4 * rng.random())), 4))
            else:
                hours.append(0.0)
        rows.append(
            {
                "city_id": city,
                "store_id": store,
                "management_group_id": 1,
                "first_category_id": 1,
                "second_category_id": 1,
                "third_category_id": 7,
                "product_id": prod,
                "dt": (START + dt.timedelta(days=d)).isoformat(),
                "sale_amount": float(round(sum(hours), 4)),
                "hours_sale": hours,
                "stock_hour6_22_cnt": int(sum(status[TRADING[0] : TRADING[1]])),
                "hours_stock_status": status,
                "discount": float(disc[d]),
                "holiday_flag": int((d % 7) in (2, 3)),
                "activity_flag": int(act[d]),
                "precpt": 0.0,
                "avg_temperature": 20.0,
                "avg_humidity": 50.0,
                "avg_wind_level": 1.0,
            }
        )
    return rows


def make_frn_parquet(path: Path, seed: int = 7) -> Path:
    """Write the SYNTHETIC parquet with the registered FRN schema."""
    rng = np.random.default_rng(seed)
    rows = [
        r
        for city, stores in CITIES.items()
        for st in stores
        for p in PRODUCTS
        for r in _series(st, city, p, rng)
    ]
    i64, i32, f64 = pa.int64(), pa.int32(), pa.float64()
    schema = pa.schema(
        [
            ("city_id", i64),
            ("store_id", i64),
            ("management_group_id", i64),
            ("first_category_id", i64),
            ("second_category_id", i64),
            ("third_category_id", i64),
            ("product_id", i64),
            ("dt", pa.string()),
            ("sale_amount", f64),
            ("hours_sale", pa.list_(f64)),
            ("stock_hour6_22_cnt", i32),
            ("hours_stock_status", pa.list_(i64)),
            ("discount", f64),
            ("holiday_flag", i32),
            ("activity_flag", i32),
            ("precpt", f64),
            ("avg_temperature", f64),
            ("avg_humidity", f64),
            ("avg_wind_level", f64),
        ]
    )
    tbl = pa.Table.from_pylist(rows, schema=schema)
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(tbl, path)
    return path
