"""Deterministic logical hashes of tables (ADR-013).

Two correct builds of a DuckDB file can differ byte for byte, so reproducibility is checked on table *content*:

- rows are sorted by the table's key columns (all remaining columns break ties), with a stable sort;
- columns are taken in sorted name order;
- the schema (column name + canonical type) is hashed first, then the row count;
- missing values (SQL NULL, float NaN, None, NaT) are one value, encoded in a separate null mask per column;
- floats are hashed as exact IEEE-754 float64 bytes after mapping -0.0 to 0.0 (mode ``exact``). Mode ``round9``
  rounds floats to 9 decimals first and is labeled tolerance-based equality, never exact equality;
- strings are UTF-8 with a length prefix; booleans one byte; datetimes int64 nanoseconds in UTC; integers int64.

`exact` equality of two hashes means identical logical content; `round9` equality means equal within 1e-9.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

import duckdb
import numpy as np
import pandas as pd

HASH_VERSION = "table-hash-v1"
MODES = ("exact", "round9")

# Declared keys of the tables the pipeline writes. Unknown tables sort by every column.
TABLE_KEYS: dict[str, tuple[str, ...]] = {
    "sales_weekly": ("item_id", "state_id", "week_idx"),
    "calendar_weekly": ("week_idx",),
    "item_master": ("item_id", "state_id"),
    "availability_runs": ("item_id", "store_id", "start_day"),
    "availability_run_weeks": ("item_id", "store_id", "start_day", "week_idx"),
    "price_episodes": ("item_id", "store_id", "start_week_idx"),
    "trading_days": ("store_id", "d"),
    "promo_events": ("record_id",),
}


def _canonical_type(s: pd.Series) -> str:
    if pd.api.types.is_bool_dtype(s):
        return "bool"
    if pd.api.types.is_integer_dtype(s):
        return "int64"
    if pd.api.types.is_float_dtype(s):
        return "float64"
    if pd.api.types.is_datetime64_any_dtype(s):
        return "timestamp[ns, UTC]"
    return "string"


def _column_bytes(s: pd.Series, ctype: str, mode: str) -> tuple[bytes, bytes]:
    """(null mask bytes, value bytes) for one column, in row order."""
    null = s.isna().to_numpy()
    mask = np.packbits(null.astype(np.uint8)).tobytes()
    if ctype == "bool":
        vals = s.fillna(False).to_numpy(dtype=np.uint8)
        return mask, vals.tobytes()
    if ctype == "int64":
        return mask, s.fillna(0).to_numpy(dtype="<i8").tobytes()
    if ctype == "float64":
        v = s.to_numpy(dtype="<f8", na_value=np.nan).copy()
        v[null] = 0.0
        if mode == "round9":
            v = np.round(v, 9)
        v[v == 0.0] = 0.0  # -0.0 -> 0.0
        return mask, v.astype("<f8").tobytes()
    if ctype == "timestamp[ns, UTC]":
        t = pd.to_datetime(s, utc=True)
        return mask, t.fillna(pd.Timestamp(0, tz="UTC")).astype("int64").to_numpy(dtype="<i8").tobytes()
    h = hashlib.sha256()
    for v in s.to_numpy(dtype=object):
        if v is None or (isinstance(v, float) and np.isnan(v)) or v is pd.NA:
            h.update(b"\x00\x00\x00\x00")
            continue
        b = str(v).encode("utf-8")
        h.update(len(b).to_bytes(4, "little") + b)
    return mask, h.digest()


def frame_hash(df: pd.DataFrame, key: Sequence[str] = (), mode: str = "exact") -> str:
    """Full SHA-256 of a DataFrame's logical content (see module docstring)."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    cols = sorted(df.columns)
    key = [k for k in key if k in df.columns]
    order = key + [c for c in cols if c not in key]
    d = df[cols]
    if len(d) > 1 and order:
        d = d.sort_values(order, kind="mergesort", na_position="last").reset_index(drop=True)
    h = hashlib.sha256()
    h.update(f"{HASH_VERSION}|{mode}|rows={len(d)}|".encode())
    types = [(c, _canonical_type(d[c])) for c in cols]
    h.update(repr(types).encode())
    for c, t in types:
        mask, vals = _column_bytes(d[c], t, mode)
        h.update(c.encode() + b"|" + hashlib.sha256(mask).digest() + hashlib.sha256(vals).digest())
    return h.hexdigest()


def table_hash(con: duckdb.DuckDBPyConnection, name: str, mode: str = "exact") -> str:
    """Logical hash of a DuckDB table or view (key from TABLE_KEYS, else every column)."""
    df = con.execute(f'SELECT * FROM "{name}"').df()
    return frame_hash(df, TABLE_KEYS.get(name, ()), mode)


def frames_equal(a: pd.DataFrame, b: pd.DataFrame, key: Sequence[str] = (), mode: str = "exact") -> bool:
    """Logical equality: identical (`exact`) or equal within 1e-9 (`round9`)."""
    return frame_hash(a, key, mode) == frame_hash(b, key, mode)
