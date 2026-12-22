"""DuckDB store: one file is the single source of truth (pattern P4). Agents see only governed views.

Ownership (ADR-014):
- `make data` owns DATA_OWNED_TABLES and refreshes them in ONE transaction from a staging database
  (`transactional_refresh`); a failure rolls back and leaves the last valid state. It never touches other tables.
- Operational state (promotion records, cycle outputs, `planner_decisions`, consensus versions) is never deleted by a
  data rebuild.
- Derived outputs register in `artifact_registry` with the data version they were built from. A data refresh with a
  new data version marks older outputs `stale` (rows kept). Views over stale outputs are not created.

Views (ADR-016/017) fail closed: the as-of views (`v_sales_weekly`, `v_prices`, `v_promo`) are built only from the
table `sales_asof`, which `refresh_views` computes itself for one as-of week (production) or takes from an explicit
`asof_snapshot` whose `known_as_of_week_idx` equals that week (fixture databases). Without an as-of week they are
dropped, never served from hindsight columns.
"""

from __future__ import annotations

import datetime as dt
import os
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

DATA_OWNED_TABLES = (
    "sales_weekly",
    "calendar_weekly",
    "item_master",
    "hygiene_issues",
    "false_zero_runs",
    "availability_runs",
    "availability_run_weeks",
    "availability_weekly_latest",
    "price_episodes",
    "trading_days",
    "row_count_ledger",
    "reconciliation",
    "view_method",
)
SIGNAL_OWNED_TABLES = ("promo_events", "promo_reconciliation", "promo_feed_issues")
DERIVED_VIEWS = {"v_forecast": "cycle_forecast", "v_exceptions": "exceptions"}
ASOF_VIEWS = ("v_sales_weekly", "v_prices", "v_promo")
ASOF_COLUMNS = (
    "item_id",
    "dept_id",
    "cat_id",
    "state_id",
    "week_idx",
    "wm_yr_wk",
    "units",
    "unconstrained_units",
    "stockout_days",
    "price",
    "on_sale",
    "promo_flag",
    "npi",
)

VIEW_SQL: dict[str, tuple[str, str]] = {
    # view name: (required table, SELECT body). Columns here are the allowlist documented in the data dictionary.
    "v_sales_weekly": (
        "sales_asof",
        """
        SELECT item_id, dept_id, cat_id, state_id, week_idx, wm_yr_wk, units, unconstrained_units,
               stockout_days, price, on_sale, promo_flag, npi FROM sales_asof""",
    ),
    "v_prices": ("sales_asof", "SELECT item_id, state_id, week_idx, price, promo_flag FROM sales_asof"),
    "v_events": (
        "calendar_weekly",
        """
        SELECT week_idx, wm_yr_wk, week_start, event_names, event_days, ev_sporting, ev_cultural,
               ev_national, ev_religious FROM calendar_weekly""",
    ),
    "v_forecast": (
        "cycle_forecast",
        """
        SELECT item_id, state_id, origin_idx, target_idx, h, fcst, fcst_p10, fcst_p90, model
        FROM cycle_forecast""",
    ),
    "v_promo": (
        "promo_events",
        """
        SELECT item_id, state_id, start_idx, end_idx, discount_pct, promo_type, known_from_idx, source_email_id
        FROM promo_events
        WHERE known_from_idx <= (SELECT as_of_week_idx FROM view_settings)
          AND ((SELECT synthetic_advance_info FROM view_settings)
               OR source_outcome_week_idx <= (SELECT as_of_week_idx FROM view_settings))""",
    ),
    "v_exceptions": (
        "exceptions",
        """
        SELECT exception_id, item_id, state_id, rule, revenue_at_risk_usd, under_risk_usd, over_risk_usd,
               recent_wape, recent_bias, tracking_signal FROM exceptions""",
    ),
}


def tables(con: duckdb.DuckDBPyConnection, schema: str = "main") -> set[str]:
    """Names of base tables in a schema of the connection's own database (default: main)."""
    rows = con.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_type='BASE TABLE' AND table_schema=? "
        "AND table_catalog=current_database()",
        [schema],
    ).fetchall()
    return {r[0] for r in rows}


def write_table(con: duckdb.DuckDBPyConnection, name: str, df: pd.DataFrame) -> None:
    """Replace a table with the contents of `df`."""
    con.register("_tmp_df", df)
    con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM _tmp_df")
    con.unregister("_tmp_df")


def _now() -> str:
    return dt.datetime.now(dt.UTC).isoformat()


# ---------------------------------------------------------------- data version and registry


def current_data_version(con: duckdb.DuckDBPyConnection) -> str | None:
    if "data_version" not in tables(con):
        return None
    row = con.execute("SELECT version FROM data_version").fetchone()
    return None if row is None else str(row[0])


def _ensure_registry(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(
        "CREATE TABLE IF NOT EXISTS artifact_registry (table_name VARCHAR, run_id VARCHAR, data_version VARCHAR, "
        "status VARCHAR, registered_utc VARCHAR, stale_since_utc VARCHAR)"
    )


def register_artifact(con: duckdb.DuckDBPyConnection, table_name: str, run_id: str) -> None:
    """Record that `table_name` was (re)written by `run_id` from the current data version. Older entries for the
    same table become `superseded` (kept for provenance)."""
    _ensure_registry(con)
    con.execute(
        "UPDATE artifact_registry SET status='superseded' WHERE table_name=? AND status IN ('current','stale')",
        [table_name],
    )
    con.execute(
        "INSERT INTO artifact_registry VALUES (?, ?, ?, 'current', ?, NULL)",
        [table_name, run_id, current_data_version(con), _now()],
    )


def artifact_is_current(con: duckdb.DuckDBPyConnection, table_name: str) -> bool:
    if "artifact_registry" not in tables(con):
        return False
    dv = current_data_version(con)
    row = con.execute(
        "SELECT COUNT(*) FROM artifact_registry WHERE table_name=? AND status='current' "
        "AND data_version IS NOT DISTINCT FROM ?",
        [table_name, dv],
    ).fetchone()
    return bool(row and row[0] > 0)


def mark_stale(con: duckdb.DuckDBPyConnection, new_version: str) -> int:
    """Mark outputs built from another data version `stale`. Returns the number of entries marked."""
    _ensure_registry(con)
    row = con.execute(
        "SELECT COUNT(*) FROM artifact_registry WHERE status='current' AND data_version IS DISTINCT FROM ?",
        [new_version],
    ).fetchone()
    con.execute(
        "UPDATE artifact_registry SET status='stale', stale_since_utc=? "
        "WHERE status='current' AND data_version IS DISTINCT FROM ?",
        [_now(), new_version],
    )
    return int(row[0]) if row else 0


# ---------------------------------------------------------------- transactional refresh


def transactional_refresh(
    db: Path,
    frames: dict[str, pd.DataFrame],
    owned: Sequence[str],
    data_version: str | None,
    run_id: str,
    as_of_week_idx: int | None = None,
    fail_after: str | None = None,
    hash_tables: bool = True,
    version_table: str = "sales_weekly",
) -> dict[str, object]:
    """Copy `frames` into `db` in one transaction. Only names in `owned` may be written; other tables are untouched.

    The frames are first written to a staging database next to `db`; the copy, the data-version update, the stale
    marking and the view refresh happen inside BEGIN ... COMMIT. Any error rolls back. `fail_after` (tests only)
    raises after that table is copied, to prove the rollback. Logical hashes of the written tables are computed from
    the staging copy (the same reader path as later reads); data_version="auto" uses the hash of `version_table`."""
    bad = set(frames) - set(owned)
    if bad:
        raise ValueError(f"refusing to write tables not owned by this step: {sorted(bad)}")
    db.parent.mkdir(parents=True, exist_ok=True)
    staging = db.with_name(f".{db.stem}.staging-{run_id}.duckdb")
    if staging.exists():
        staging.unlink()
    stale = 0
    views: list[str] = []
    written: dict[str, str] = {}
    try:
        with connect(staging) as st:
            for name, df in frames.items():
                write_table(st, name, df)
            if hash_tables:
                from mfa.table_hash import table_hash

                written = {name: table_hash(st, name) for name in frames}
        if data_version == "auto":
            data_version = written.get(version_table)
        with connect(db) as con:
            con.execute(f"ATTACH '{staging.as_posix()}' AS staging (READ_ONLY)")
            try:
                con.execute("BEGIN TRANSACTION")
                try:
                    for name in frames:
                        con.execute(
                            f"CREATE OR REPLACE TABLE main.{name} AS SELECT * FROM staging.main.{name}"
                        )
                        if fail_after == name:
                            raise RuntimeError(f"injected failure after copying {name}")
                    if data_version is not None:
                        old = current_data_version(con)
                        con.execute(
                            "CREATE OR REPLACE TABLE data_version AS "
                            "SELECT ? AS version, ? AS run_id, ? AS created_utc",
                            [data_version, run_id, _now()],
                        )
                        if old != data_version:
                            stale = mark_stale(con, data_version)
                    views = refresh_views(con, as_of_week_idx=as_of_week_idx)
                    con.execute("COMMIT")
                except BaseException:
                    con.execute("ROLLBACK")
                    raise
            finally:
                con.execute("DETACH staging")
    finally:
        for p in (staging, staging.with_name(staging.name + ".wal")):
            if p.exists():
                p.unlink()
    return {
        "tables": sorted(frames),
        "stale_marked": stale,
        "views": views,
        "hashes": written,
        "data_version": data_version,
    }


# ---------------------------------------------------------------- as-of snapshot and views


def compute_asof_snapshot(con: duckdb.DuckDBPyConnection, as_of_week_idx: int) -> pd.DataFrame | None:
    """Agent-view rows (weeks <= as_of) with every estimate as known at the end of `as_of_week_idx`.

    promo_flag: a store-level price-cut episode covers the week and, as of `as_of`, is ongoing, pending or
    confirmed (a cut not known to be a markdown). stockout_days / unconstrained_units: causal availability status of
    the production method at `as_of` (ADR-016). Returns None when the source tables are missing (fail closed)."""
    from mfa.ingestion import availability as av
    from mfa.ingestion import promo_episodes as pe

    have = tables(con)
    need = {"sales_weekly", "price_episodes", "availability_runs", "availability_run_weeks", "view_method"}
    if not need <= have:
        return None
    T = int(as_of_week_idx)
    sw = con.execute(
        "SELECT item_id, dept_id, cat_id, state_id, week_idx, wm_yr_wk, units, price, on_sale, npi "
        "FROM sales_weekly WHERE week_idx <= ? ORDER BY item_id, state_id, week_idx",
        [T],
    ).df()
    vm = con.execute("SELECT method, max_run_days, impute_strata FROM view_method").fetchone()
    if vm is None:
        return None
    method, max_run, strata = str(vm[0]), int(vm[1]), [x for x in str(vm[2]).split(",") if x]
    runs = con.execute("SELECT * FROM availability_runs").df()
    rw = con.execute("SELECT * FROM availability_run_weeks WHERE week_idx <= ?", [T]).df()
    est = av.availability_asof(runs, rw, T, method, max_run, strata)
    ep = con.execute(
        "SELECT item_id, state_id, start_week_idx - 1 AS k, end_week_idx - 1 AS j, recovery_week_idx, "
        "window_missing_price AS window_missing, window_end_week_idx - 1 AS window_end FROM price_episodes "
        "WHERE start_week_idx <= ?",
        [T],
    ).df()
    ep["recovery_pos"] = np.where(ep["recovery_week_idx"] > 0, ep["recovery_week_idx"] - 1, -1)
    st = pe.status_at(ep, T - 1)
    ep = ep[np.isin(st, list(pe.PROMO_SO_FAR))]
    flag_rows = [
        (a, b, w + 1)
        for a, b, k, j in zip(ep["item_id"], ep["state_id"], ep["k"], ep["j"], strict=True)
        for w in range(int(k), min(int(j), T - 1) + 1)
    ]
    flags = pd.DataFrame(flag_rows, columns=["item_id", "state_id", "week_idx"]).drop_duplicates()
    flags["promo_flag"] = True
    out = sw.merge(flags, on=["item_id", "state_id", "week_idx"], how="left")
    out["promo_flag"] = out["promo_flag"].astype("boolean").fillna(False).astype(bool)
    out = out.merge(
        est[["item_id", "state_id", "week_idx", "stockout_days", "imputed_units"]],
        on=["item_id", "state_id", "week_idx"],
        how="left",
    )
    out["stockout_days"] = out["stockout_days"].astype(float).fillna(0.0)
    out["unconstrained_units"] = out["units"] + out["imputed_units"].astype(float).fillna(0.0)
    return out[list(ASOF_COLUMNS)]


def case_frame(con: duckdb.DuckDBPyConnection, as_of_week_idx: int) -> pd.DataFrame:
    """As-of snapshot plus the store-level price-cut flag (as `price_cut_flag`) for agent case databases."""
    snap = compute_asof_snapshot(con, as_of_week_idx)
    if snap is None:
        raise ValueError("case_frame needs the episode and availability tables (run make data)")
    cut = con.execute(
        "SELECT item_id, state_id, week_idx, price_cut_observed AS price_cut_flag FROM sales_weekly WHERE week_idx <= ?",
        [int(as_of_week_idx)],
    ).df()
    return snap.merge(cut, on=["item_id", "state_id", "week_idx"], how="left")


def refresh_views(
    con: duckdb.DuckDBPyConnection,
    as_of_week_idx: int | None = None,
    asof_snapshot: pd.DataFrame | None = None,
    synthetic_advance_info: bool | None = None,
) -> list[str]:
    """(Re)create every governed view whose source is valid. Returns the views created.

    as_of_week_idx: the week the agent views are cut at (stored in `view_settings`). Without it, the stored week is
    reused; with neither, the as-of views are dropped. asof_snapshot (fixture databases only): rows with the
    ASOF_COLUMNS plus `known_as_of_week_idx`, which must equal the as-of week. Production databases compute the
    snapshot from the episode and availability tables; if those are missing the as-of views are not created.
    Derived views (forecast, exceptions) are created only when the artifact registry marks their table current for
    the current data version.
    synthetic_advance_info: whether `v_promo` may show SYNTHETIC promotion records generated from outcomes after the
    as-of week (A31). Default False (fail closed: development views use the strict cutoff, ADR-017); only the planning
    cycle demo sets True, and its outputs label those records SYNTHETIC. Without it, the stored setting is reused."""
    if "view_settings" in tables(con):
        vs = con.execute("SELECT * FROM view_settings").df()
        stored = vs.iloc[0].to_dict() if len(vs) else {}
        if as_of_week_idx is None and stored.get("as_of_week_idx") is not None:
            as_of_week_idx = int(stored["as_of_week_idx"])
        if synthetic_advance_info is None:
            synthetic_advance_info = bool(stored.get("synthetic_advance_info", False))
    synthetic_advance_info = bool(synthetic_advance_info)
    for v in (*ASOF_VIEWS, *DERIVED_VIEWS, "v_events"):
        con.execute(f"DROP VIEW IF EXISTS {v}")
    snap: pd.DataFrame | None = None
    if as_of_week_idx is not None:
        T = int(as_of_week_idx)
        if asof_snapshot is not None:
            known = asof_snapshot.get("known_as_of_week_idx")
            if known is None or not bool((known == T).all()):
                raise ValueError("asof_snapshot must carry known_as_of_week_idx equal to the as-of week")
            missing = [c for c in ASOF_COLUMNS if c not in asof_snapshot]
            if missing:
                raise ValueError(f"asof_snapshot lacks columns {missing}")
            snap = asof_snapshot.loc[asof_snapshot["week_idx"] <= T, list(ASOF_COLUMNS)]
            source = "fixture snapshot"
        else:
            snap = compute_asof_snapshot(con, T)
            source = "computed" if snap is not None else "unavailable (views not created)"
        write_table(
            con,
            "view_settings",
            pd.DataFrame(
                {
                    "as_of_week_idx": [T],
                    "snapshot_source": [source],
                    "computed_utc": [_now()],
                    "synthetic_advance_info": [synthetic_advance_info],
                }
            ),
        )
    if snap is not None:
        write_table(con, "sales_asof", snap.reset_index(drop=True))
    else:
        con.execute("DROP TABLE IF EXISTS sales_asof")
    existing = tables(con)
    made = []
    for view, (table, body) in VIEW_SQL.items():
        if table not in existing:
            continue
        if view in ASOF_VIEWS and "view_settings" not in existing:
            continue
        if view in DERIVED_VIEWS and not artifact_is_current(con, table):
            continue
        if view == "v_promo":
            promo_cols = set(con.execute("SELECT * FROM promo_events LIMIT 0").df().columns)
            if "source_outcome_week_idx" not in promo_cols:
                continue  # records without provenance cannot be cut by outcome week: not served (fail closed)
        con.execute(f"CREATE VIEW {view} AS {body}")
        made.append(view)
    return made


def set_view_method(method: str, max_run_days: int, impute_strata: Sequence[str]) -> pd.DataFrame:
    """Detector settings the as-of views use (a data-owned table written by `make data`)."""
    return pd.DataFrame(
        {"method": [method], "max_run_days": [int(max_run_days)], "impute_strata": [",".join(impute_strata)]}
    )


@contextmanager
def connect(path: Path, read_only: bool = False) -> Iterator[duckdb.DuckDBPyConnection]:
    """Open the store."""
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path), read_only=read_only)
    try:
        yield con
    finally:
        con.close()


def atomic_replace(tmp: Path, final: Path) -> None:
    """Atomically move a fully written file into place (a failed run never leaves a half-written output)."""
    os.replace(tmp, final)
