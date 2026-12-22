"""Build the isolated M5 investigation database (ADR-029: M5 stays the backbone; this is a read-only copy for the
investigation tools, never joined with FRN).

Sources (both development-only, both already registered):
- `mfa_dev.duckdb` (sales to week 264; the frozen test weeks are not in it);
- the Phase 2 development backtest result (champion, seasonal-naive forecasts, P10/P90): read, never retrained.

Only forecasts whose TARGET week is <= the development cutoff are copied, so no forecast for a frozen test week and no
outcome after the cutoff enters the database. The suspected-stockout measure is an ESTIMATE (ADR-016): store-days of
a zero run whose length so far has reached max(7, L*) and is still <= 28 days, where L* = ln(100) / lambda from the
28 eligible days before the run. It is known at the end of the week; it is not a recorded stockout.
"""

from __future__ import annotations

import glob
import hashlib
import math
import os
import pickle
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from mfa.investigation.settings import InvestigationSettings
from mfa.log import get_logger

log = get_logger(__name__)
MAX_LAG = 4
SUSPECT_MIN_DAYS = 7
EXTENDED_AFTER_DAYS = 28


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def latest_phase2_result(s: InvestigationSettings) -> Path:
    hits = sorted(glob.glob(str(s.path(s.m5.phase2_run_glob))))
    if not hits:
        raise FileNotFoundError(f"no Phase 2 development result matches {s.m5.phase2_run_glob}")
    return Path(hits[-1])


def _stockout_estimate(src: duckdb.DuckDBPyConnection, max_week: int) -> pd.DataFrame:
    """Suspected-stockout store-days per item x state x week (ESTIMATE, origin-safe at the week's end)."""
    rw = src.execute(
        "SELECT w.item_id, w.state_id, w.week_idx, w.days, w.cum_len, r.lstar_poisson "
        "FROM availability_run_weeks w JOIN availability_runs r USING (run_id) WHERE w.week_idx <= ?",
        [max_week],
    ).df()
    lstar = rw["lstar_poisson"].to_numpy(dtype=float)
    lo = np.maximum(SUSPECT_MIN_DAYS, np.where(np.isfinite(lstar), np.ceil(lstar), np.inf))
    first = rw["cum_len"].to_numpy() - rw["days"].to_numpy() + 1
    last = rw["cum_len"].to_numpy()
    n = np.clip(np.minimum(last, EXTENDED_AFTER_DAYS) - np.maximum(first, lo) + 1, 0, None)
    rw["est_days"] = np.where(np.isfinite(n), n, 0)
    out: pd.DataFrame = rw.groupby(["item_id", "state_id", "week_idx"], as_index=False).agg(
        est_days=("est_days", "sum")
    )
    return out


def _forecast_rows(res: Any, model: str, max_week: int) -> pd.DataFrame:
    """Long table of (item, state, origin_week, target_week, lag, fcst, p10, p90, snaive, price) for lags 1..4."""
    keys = res.keys.reset_index(drop=True)
    org = np.asarray(res.origins)  # week positions (week_idx - 1)
    out = []
    for h in range(1, MAX_LAG + 1):
        target = (
            org + h + 1
        )  # week_idx of the target (backtest convention: position T + h -> week_idx T + h + 1)
        ok = target <= max_week
        for o in np.flatnonzero(ok):
            out.append(
                pd.DataFrame(
                    {
                        "item_id": keys.item_id,
                        "state_id": keys.state_id,
                        "origin_week": int(org[o] + 1),
                        "target_week": int(target[o]),
                        "lag": h,
                        "fcst": res.forecasts[model][:, o, h - 1],
                        "fcst_p10": res.p10[model][:, o, h - 1] if model in res.p10 else np.nan,
                        "fcst_p90": res.p90[model][:, o, h - 1] if model in res.p90 else np.nan,
                        "snaive": res.forecasts["snaive"][:, o, h - 1],
                        "planned_price": res.price_target[:, o, h - 1],
                    }
                )
            )
    df = pd.concat(out, ignore_index=True)
    kept: pd.DataFrame = df[np.isfinite(df["fcst"].to_numpy(dtype=float))]
    return kept


def build_m5_database(
    s: InvestigationSettings,
    *,
    source: Path | None = None,
    result: Path | None = None,
    out: Path | None = None,
    sandbox_max_week: int | None = None,
) -> dict[str, Any]:
    """Write `m5_investigation_dev.duckdb` atomically; returns build metadata.

    `sandbox_max_week` (SYNTHETIC demonstration package only, never the registered build): the source is an isolated
    SYNTHETIC sandbox database with no development-window record, cut at this week instead of the registered cutoff.
    The database then records `data_origin = SYNTHETIC`. The tools still open it as the M5-shaped context (`dataset`)."""
    sandbox = sandbox_max_week is not None
    if sandbox and (source is None or result is None or out is None):
        raise ValueError("a sandbox build needs an explicit source, result and output path")
    src_path = source or s.path(s.m5.source_dev_database)
    res_path = result or latest_phase2_result(s)
    dst = out or s.path(s.m5.database)
    src = duckdb.connect(str(src_path), read_only=True)
    if sandbox_max_week is not None:
        if any(t == "dev_window_meta" for (t,) in src.execute("SHOW TABLES").fetchall()):
            src.close()
            raise ValueError("a sandbox build refuses a registered development database")
        max_week, meta = sandbox_max_week, dict[str, str]()
    else:
        max_week = s.m5.max_week_idx
        meta = dict(src.execute("SELECT key, value FROM dev_window_meta").fetchall())
        if int(meta["cutoff_week_idx"]) != max_week:
            raise ValueError(f"source cutoff {meta['cutoff_week_idx']} != registered {max_week}")
    weekly = src.execute(
        "SELECT s.item_id, s.dept_id, s.cat_id, s.state_id, s.week_idx, c.week_start, s.units, s.price, "
        "s.stores_listed, s.price_cut_observed, s.mean_discount_depth, s.npi, c.event_days, c.event_names "
        "FROM sales_weekly s JOIN calendar_weekly c USING (week_idx) WHERE s.week_idx <= ? ORDER BY 1, 4, 5",
        [max_week],
    ).df()
    so = _stockout_estimate(src, max_week)
    src.close()
    weekly = weekly.merge(so, on=["item_id", "state_id", "week_idx"], how="left")
    weekly["est_stockout_store_days"] = weekly["est_days"].fillna(0.0)
    weekly = weekly.drop(columns="est_days")
    denom = 7.0 * weekly["stores_listed"].clip(lower=1)
    weekly["est_oos_share"] = weekly["est_stockout_store_days"] / denom
    weekly["week_start"] = pd.to_datetime(weekly["week_start"]).dt.date.astype(str)
    weekly["week_end"] = (pd.to_datetime(weekly["week_start"]) + pd.Timedelta(days=6)).dt.date.astype(str)

    with res_path.open("rb") as fh:
        res = pickle.load(fh)  # our own Phase 2 development artifact
    fv = _forecast_rows(res, s.m5.forecast_model, max_week)
    if int(fv["target_week"].max()) > max_week:
        raise AssertionError("a forecast for a week after the development cutoff was copied")

    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".building.duckdb")
    if tmp.exists():
        tmp.unlink()
    con = duckdb.connect(str(tmp))
    info = {
        "dataset": "M5",
        "source_database": str(src_path.relative_to(s.root))
        if src_path.is_relative_to(s.root)
        else src_path.name,
        "source_cutoff_week_idx": str(max_week),
        "source_raw_dev_content_sha256": meta.get("raw_dev_content_sha256", ""),
        "phase2_result": res_path.parent.name,
        "phase2_result_sha256": _sha256(res_path),
        "forecast_model": s.m5.forecast_model,
        "max_lag": str(MAX_LAG),
        "stockout_measure": "ESTIMATE (ADR-016 approximation, origin-safe); not a recorded stockout",
        "stockout_lstar": f"ln(100)/lambda, min {SUSPECT_MIN_DAYS} days, extended after {EXTENDED_AFTER_DAYS} days",
    }
    if sandbox:
        info["data_origin"] = "SYNTHETIC"  # isolated sandbox: no M5 observation in it
    con.execute("CREATE TABLE m5_meta(key VARCHAR, value VARCHAR)")
    con.executemany("INSERT INTO m5_meta VALUES (?, ?)", list(info.items()))
    con.register("w", weekly)
    con.execute("CREATE TABLE m5_weekly AS SELECT * FROM w")
    con.register("f", fv)
    con.execute("CREATE TABLE m5_forecast_versions AS SELECT * FROM f")
    con.close()
    os.replace(tmp, dst)
    info.update(
        weekly_rows=str(len(weekly)), forecast_rows=str(len(fv)), lstar_check=str(round(math.log(100), 4))
    )
    log.info("m5_investigation_db_built", path=str(dst), weekly=len(weekly), forecasts=len(fv))
    return info
