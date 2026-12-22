"""Contracts of the operational planning tables (P4-14): checked on the frames before they reach the database, whose
own constraints check them a second time (`mfa/planning_outputs/planning_store.py`)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pandera.pandas as pa
from pandera.pandas import Check, Column, DataFrameSchema

KEY = ["item_id", "state_id", "week_idx"]
EXPOSURES = ("upside_exposure_usd", "downside_exposure_usd", "total_exposure_usd")

FORECAST_VERSIONS = DataFrameSchema(
    {
        "item_id": Column(str),
        "state_id": Column(str),
        "week_idx": Column(int, Check.ge(1)),
        "h": Column(int, Check.ge(1)),
        "fcst": Column(float, Check.ge(0)),
        "p10": Column(float, Check.ge(0)),
        "p90": Column(float, Check.ge(0)),
        "reference_price": Column(float, Check.gt(0), nullable=True),
        "model": Column(str),
        "information_set": Column(str),
    },
    unique=KEY,
    checks=[
        Check(lambda d: (d["p90"] >= d["p10"]).all(), error="P90 >= P10"),
        Check(
            lambda d: d.groupby(["item_id", "state_id"]).size().nunique() == 1,
            error="every series has every week",
        ),
        Check(
            lambda d: d["model"].nunique() == 1 and d["information_set"].nunique() == 1,
            error="one model per cycle",
        ),
    ],
)

EXCEPTIONS = DataFrameSchema(
    {
        "exception_id": Column(str, Check.str_startswith("EXC-")),
        "item_id": Column(str),
        "state_id": Column(str),
        "rule": Column(str, Check.str_length(min_value=1)),
        "surfaced": Column(bool),
        "first_seen_week": Column(int, Check.ge(1)),
        "weeks_open": Column(int, Check.ge(0)),
        **{c: Column(float, Check.ge(0), nullable=True) for c in EXPOSURES},
    },
    unique=["exception_id"],
    checks=[
        Check(
            lambda d: d["total_exposure_usd"].isna().equals(d["reference_price"].isna()),
            error="exposure is empty exactly when the price is missing (never zero)",
        ),
        Check(
            lambda d: bool(
                np.isclose(
                    d["upside_exposure_usd"].fillna(0) + d["downside_exposure_usd"].fillna(0),
                    d["total_exposure_usd"].fillna(0),
                ).all()
            ),
            error="upside + downside = total exposure",
        ),
    ],
)


class PlanningContractError(ValueError):
    """An operational frame breaks its contract; the cycle stops before anything planner-facing is written."""


def check(schema: DataFrameSchema, df: pd.DataFrame, name: str) -> pd.DataFrame:
    try:
        out: pd.DataFrame = schema.validate(df, lazy=True)
    except pa.errors.SchemaErrors as e:
        raise PlanningContractError(
            f"{name}: {e.failure_cases[['column', 'check']].drop_duplicates().head(5).to_dict('records')}"
        ) from e
    return out
