"""Data contracts (pandera) for every layer boundary. A violation stops the run with a clear message."""

from __future__ import annotations

import pandera.pandas as pa
from pandera.pandas import Check, Column, DataFrameSchema

SALES_WEEKLY = DataFrameSchema(
    {
        # observed facts (ADR-016): never modified by estimates
        "item_id": Column(str),
        "dept_id": Column(str),
        "cat_id": Column(str),
        "state_id": Column(str, Check.isin(["CA", "TX", "WI"])),
        "week_idx": Column(int, Check.ge(1)),
        "wm_yr_wk": Column(int),
        "units": Column(float, Check.ge(0)),
        "price": Column(float, Check.gt(0), nullable=True),
        "on_sale": Column(bool),
        "stores_listed": Column(int, Check.ge(1)),
        "stores_with_price": Column(int, Check.ge(0)),
        # store-level price cuts (ADR-017); depth columns are null when no store cuts
        "stores_with_price_cut": Column(int, Check.ge(0)),
        "promotion_store_share": Column(float, Check.in_range(0, 1)),
        "mean_discount_depth": Column(float, Check.in_range(0, 1), nullable=True),
        "max_discount_depth": Column(float, Check.in_range(0, 1), nullable=True),
        "weighted_discount_depth": Column(float, Check.in_range(0, 1), nullable=True),
        "price_cut_observed": Column(bool),
        "price_cut_state_v1": Column(bool),
        "promo_confirmed_hindsight": Column(
            bool
        ),  # status at the data end: scoring and history only, never a feature
        # launch (ADR-018)
        "first_sale_week": Column(int, Check.ge(1)),
        "launch_left_censored": Column(bool),
        "weeks_since_launch": Column(int, Check.ge(-1)),
        "npi": Column(bool),
    },
    unique=["item_id", "state_id", "week_idx"],
    checks=[
        Check(
            lambda d: (d["stores_with_price"] <= d["stores_listed"]).all(),
            error="priced stores <= listed stores",
        ),
        Check(
            lambda d: (d["stores_with_price_cut"] <= d["stores_with_price"]).all(),
            error="cutting stores <= priced stores",
        ),
        Check(
            lambda d: (d["on_sale"] == (d["stores_with_price"] > 0)).all(),
            error="on_sale = a store has a price",
        ),
        Check(lambda d: (d["price"].notna() == d["on_sale"]).all(), error="price observed iff on_sale"),
        Check(
            lambda d: (~d["promo_confirmed_hindsight"] | d["price_cut_observed"]).all(),
            error="a confirmed promotion week must be a store-level price-cut week",
        ),
        Check(
            lambda d: (~d["npi"] | ~d["launch_left_censored"]).all(),
            error="npi excludes left-censored series",
        ),
    ],
    strict=False,
    coerce=False,
)

AVAILABILITY_RUNS = DataFrameSchema(
    {
        "run_id": Column(int),
        "item_id": Column(str),
        "store_id": Column(str),
        "start_day": Column(int, Check.ge(0)),
        "length": Column(int, Check.ge(1)),
        "lam": Column(float, Check.gt(0)),
        "p_hat": Column(float, Check.in_range(0, 1, include_min=False)),
        "m_hat": Column(float, Check.ge(1)),
    },
    unique=["run_id"],
    checks=[
        Check(lambda d: (abs(d["lam"] - d["p_hat"] * d["m_hat"]) < 1e-9).all(), error="lambda = p x m"),
        Check(lambda d: (d["n_window"] >= 1).all(), error="window has eligible days"),
    ],
    strict=False,
)

FORECASTS = DataFrameSchema(
    {
        "item_id": Column(str),
        "state_id": Column(str),
        "origin_idx": Column(int),
        "target_idx": Column(int),
        "h": Column(int, Check.in_range(1, 52)),
        "model": Column(str),
        "fcst": Column(float, Check.ge(0)),
    },
    checks=[
        Check(lambda d: (d["target_idx"] - d["origin_idx"] == d["h"]).all(), error="h = target - origin")
    ],
    strict=False,
)

PROMO_EVENTS = DataFrameSchema(
    {
        "item_id": Column(str),
        "state_id": Column(str),
        "start_idx": Column(int),
        "end_idx": Column(int),
        "discount_pct": Column(float, Check.in_range(0, 90), nullable=True),
        "known_from_idx": Column(int),
    },
    checks=[Check(lambda d: (d["end_idx"] >= d["start_idx"]).all(), error="end >= start")],
    strict=False,
)


def validate(schema: DataFrameSchema, df: object, name: str) -> None:
    """Validate and raise a readable error naming the boundary."""
    try:
        schema.validate(df, lazy=True)  # type: ignore[arg-type]
    except pa.errors.SchemaErrors as exc:
        raise ValueError(f"Data contract '{name}' failed:\n{exc.failure_cases.head(20)}") from exc
