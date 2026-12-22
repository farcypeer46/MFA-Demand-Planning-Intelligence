"""Small typed helpers for DataFrame rows (pandas-stubs types itertuples() fields as a broad scalar union)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pandas as pd


def rows(df: pd.DataFrame) -> Iterator[Any]:
    """`df.itertuples()` with fields typed as Any; values are validated by the data contracts upstream."""
    yield from df.itertuples()


def cell(df: pd.DataFrame, i: int, col: str) -> Any:
    """`df.at[i, col]` typed as Any."""
    return df.at[i, col]
