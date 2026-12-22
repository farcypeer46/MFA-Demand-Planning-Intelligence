"""Isolated development input (ADR-020, eval plan v2.4 14.2).

Development experiments never read frozen-week sales or prices:

- the raw sales file is parsed with `usecols` restricted to the day columns up to the last day of the development end
  week (week_idx 264), so later day columns are never parsed;
- sell prices are filtered inside DuckDB's CSV scan (`wm_yr_wk <= cutoff`), so later price rows never reach Python;
- the calendar is read in full: calendar information (events, SNAP, fiscal weeks) is known in advance (A39).

Layer 1 (hygiene, causal availability, price episodes, launch fields) is rebuilt from that input alone and written to a
separate database (`paths.dev_duckdb`). Loading pads the weekly grid to the registered 277 week positions with nothing
observed after the cutoff, so windows never move (`make_windows` sees the registered length) and `arr.at(T)` refuses
any T after the cutoff. `assert_dev_only` is the access guard: it fails loudly if any observed value exists after it.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import duckdb
import numpy as np
import pandas as pd

from mfa.data_contracts.raw import validate_raw
from mfa.feature_engineering.arrays import WeeklyArrays, build_arrays
from mfa.ingestion.adapters.base import RawBundle
from mfa.ingestion.adapters.m5 import ID_COLS, filter_bundle
from mfa.ingestion.build import build_layer1, calendar_alignment
from mfa.ingestion.panel import complete_weeks
from mfa.ingestion.promo import weekly_events
from mfa.log import get_logger

if TYPE_CHECKING:
    from mfa.config import Config
    from mfa.run import RunContext

log = get_logger(__name__)

DEV_TABLES = (
    "sales_weekly",
    "calendar_weekly",
    "availability_runs",
    "availability_run_weeks",
    "price_episodes",
    "dev_window_meta",
)


class DevWindowViolation(RuntimeError):
    """Observed data after the development cutoff reached a development input."""


@dataclass(frozen=True)
class DevCutoff:
    """The development cutoff in every unit the inputs use."""

    week_idx: int  # last development week (1-based), 264 for M5
    position: int  # week_idx - 1
    wm_yr_wk: int
    last_day: str  # name of the last daily column read, e.g. d_1848
    last_date: str
    day_columns: tuple[str, ...]


def dev_cutoff_week_idx(cfg: Config) -> int:
    """Registered development end: registered week positions minus the frozen test weeks (277 - 13 = 264)."""
    b = cfg.settings.backtest
    return int(b.registered_weeks - b.test_weeks)


def resolve_cutoff(calendar: pd.DataFrame, sales_day_columns: list[str], cutoff_week_idx: int) -> DevCutoff:
    """Map the cutoff week to its Walmart week and to the daily columns of complete weeks up to it.

    Weeks are numbered exactly as Layer 1 numbers them: complete 7-day weeks over the days that have sales columns."""
    days = calendar[calendar["d"].isin(sales_day_columns)].reset_index(drop=True)
    weeks, day_week = complete_weeks(days)
    if cutoff_week_idx < 1 or cutoff_week_idx > len(weeks):
        raise ValueError(f"cutoff week_idx {cutoff_week_idx} outside 1..{len(weeks)}")
    wk = int(weeks[cutoff_week_idx - 1])
    last_pos = int(np.nonzero(day_week == cutoff_week_idx - 1)[0].max())
    keep = days.loc[:last_pos, "d"].tolist()
    return DevCutoff(
        week_idx=cutoff_week_idx,
        position=cutoff_week_idx - 1,
        wm_yr_wk=wk,
        last_day=str(keep[-1]),
        last_date=str(pd.Timestamp(str(days.loc[last_pos, "date"])).date()),
        day_columns=tuple(keep),
    )


def read_dev_raw(
    raw_dir: Path, categories: tuple[str, ...], cutoff_week_idx: int
) -> tuple[RawBundle, DevCutoff]:
    """Truncated raw read (see module docstring). Returns the in-scope bundle and the resolved cutoff."""
    sales_path = raw_dir / "sales_train_evaluation.csv"
    cal_path = raw_dir / "calendar.csv"
    price_path = raw_dir / "sell_prices.csv"
    for p in (sales_path, cal_path, price_path):
        if not p.exists():
            raise FileNotFoundError(f"Missing M5 file {p}. Run `make data` first.")
    calendar = pd.read_csv(cal_path)
    header = pd.read_csv(sales_path, nrows=0).columns.tolist()  # column names only, no sales values
    day_cols = [c for c in header if c.startswith("d_")]
    cut = resolve_cutoff(calendar, day_cols, cutoff_week_idx)
    sales = pd.read_csv(
        sales_path, usecols=[*ID_COLS, *cut.day_columns], dtype={c: "string" for c in ID_COLS}
    )
    sales = sales[[*ID_COLS, *cut.day_columns]]
    sales[ID_COLS] = sales[ID_COLS].astype(object)
    with duckdb.connect() as con:
        prices = con.execute(
            "SELECT store_id, item_id, wm_yr_wk, sell_price FROM read_csv_auto(?, header=true) WHERE wm_yr_wk <= ?",
            [str(price_path), cut.wm_yr_wk],
        ).df()
    prices["store_id"] = prices["store_id"].astype(object)
    prices["item_id"] = prices["item_id"].astype(object)
    validate_raw(sales, calendar, prices, "M5 raw files (development window)")
    calendar["date"] = pd.to_datetime(calendar["date"])
    bundle = filter_bundle(sales, calendar, prices, categories)
    return bundle, cut


def full_calendar_weekly(raw_dir: Path, registered_weeks: int) -> pd.DataFrame:
    """Calendar for all registered week positions (calendar information only; A39)."""
    calendar = pd.read_csv(raw_dir / "calendar.csv")
    header = pd.read_csv(raw_dir / "sales_train_evaluation.csv", nrows=0).columns.tolist()
    day_cols = [c for c in header if c.startswith("d_")]
    days = calendar[calendar["d"].isin(day_cols)].reset_index(drop=True)
    days["date"] = pd.to_datetime(days["date"])
    weeks, _ = complete_weeks(days)
    if len(weeks) != registered_weeks:
        raise ValueError(f"calendar has {len(weeks)} complete weeks, registered {registered_weeks}")
    return calendar_alignment(weekly_events(days, weeks))


def bundle_identity(bundle: RawBundle) -> str:
    """SHA-256 of the development raw content actually read (sales, prices, calendar), in a canonical order."""
    h = hashlib.sha256()
    for frame, keys in (
        (bundle.sales, ["item_id", "store_id"]),
        (bundle.prices, ["item_id", "store_id", "wm_yr_wk"]),
        (bundle.calendar, ["d"]),
    ):
        f = frame.sort_values(keys).reset_index(drop=True)
        h.update(pd.util.hash_pandas_object(f, index=False).to_numpy().tobytes())
        h.update("|".join(map(str, f.columns)).encode())
    return h.hexdigest()


def observed_revenue_weekly(store_weeks: pd.DataFrame, sales_weekly: pd.DataFrame) -> np.ndarray:
    """State-level observed revenue per item x state x week, aligned to `sales_weekly` rows (P2-25)."""
    g = store_weeks.groupby(["item_id", "state_id", "wm_yr_wk"], as_index=False)["revenue"].sum()
    m = sales_weekly[["item_id", "state_id", "wm_yr_wk"]].merge(
        g, on=["item_id", "state_id", "wm_yr_wk"], how="left", validate="1:1"
    )
    return m["revenue"].fillna(0.0).to_numpy(dtype=float)


def build_dev_database(cfg: Config, run: RunContext | None = None) -> dict[str, Any]:
    """Truncated raw read -> Layer 1 -> development database. Returns a summary (recorded in the run manifest)."""
    raw = cfg.path("raw")
    cutoff_idx = dev_cutoff_week_idx(cfg)
    bundle, cut = read_dev_raw(raw, tuple(cfg.context.categories_in_scope), cutoff_idx)
    out = build_layer1(bundle, cfg)
    sw = out.sales_weekly.copy()
    W_dev = int(sw["week_idx"].max())
    if W_dev != cutoff_idx:
        raise DevWindowViolation(f"development Layer 1 has {W_dev} weeks, expected {cutoff_idx}")
    sw["observed_revenue"] = observed_revenue_weekly(out.store_weeks, sw)
    cal = full_calendar_weekly(raw, cfg.settings.backtest.registered_weeks)
    if not (cal.loc[: W_dev - 1, "wm_yr_wk"].to_numpy() == np.sort(sw["wm_yr_wk"].unique())).all():
        raise DevWindowViolation("development weeks do not line up with the registered calendar")
    identity = bundle_identity(bundle)
    meta = pd.DataFrame(
        {
            "key": [
                "cutoff_week_idx",
                "cutoff_wm_yr_wk",
                "last_day_column_read",
                "last_date_read",
                "day_columns_read",
                "registered_weeks",
                "raw_dev_content_sha256",
            ],
            "value": [
                str(cut.week_idx),
                str(cut.wm_yr_wk),
                cut.last_day,
                cut.last_date,
                str(len(cut.day_columns)),
                str(cfg.settings.backtest.registered_weeks),
                identity,
            ],
        }
    )
    frames = {
        "sales_weekly": sw,
        "calendar_weekly": cal,
        "availability_runs": out.availability_runs,
        "availability_run_weeks": out.availability_run_weeks,
        "price_episodes": out.price_episodes,
        "dev_window_meta": meta,
    }
    path = cfg.path("dev_duckdb")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.duckdb")
    tmp.unlink(missing_ok=True)
    with duckdb.connect(str(tmp)) as con:
        for name, df in frames.items():
            con.register("_df", df)
            con.execute(f"CREATE TABLE {name} AS SELECT * FROM _df")
            con.unregister("_df")
        if run is not None:
            for name in frames:
                run.record_table_written(con, name)
    tmp.replace(path)
    summary = {
        "cutoff_week_idx": cut.week_idx,
        "cutoff_wm_yr_wk": cut.wm_yr_wk,
        "last_day_column_read": cut.last_day,
        "last_date_read": cut.last_date,
        "day_columns_read": len(cut.day_columns),
        "raw_dev_content_sha256": identity,
        "series": int(sw[["item_id", "state_id"]].drop_duplicates().shape[0]),
        "weeks_observed": W_dev,
        "registered_weeks": cfg.settings.backtest.registered_weeks,
        "units_observed": float(sw["units"].sum()),
        "availability_runs": len(out.availability_runs),
        "database": str(path.relative_to(cfg.root)) if path.is_relative_to(cfg.root) else path.name,
    }
    log.info("dev_database_built", **{k: v for k, v in summary.items() if k != "database"})
    return summary


def pad_weekly(
    sales_weekly: pd.DataFrame, calendar_weekly: pd.DataFrame, registered_weeks: int
) -> pd.DataFrame:
    """Extend the weekly grid to the registered positions. Added weeks hold nothing observed: NaN units, price and
    revenue; not on sale; no price cut. Series attributes (ids, launch censoring) are repeated."""
    W = int(sales_weekly["week_idx"].max())
    if registered_weeks <= W:
        return sales_weekly
    keys = sales_weekly.drop_duplicates(["item_id", "state_id"])[
        ["item_id", "dept_id", "cat_id", "state_id", "launch_left_censored"]
    ]
    weeks = calendar_weekly[calendar_weekly["week_idx"] > W][["week_idx", "wm_yr_wk"]]
    pad = keys.merge(weeks, how="cross")
    for col in sales_weekly.columns:
        if col in pad:
            continue
        dtype = sales_weekly[col].dtype
        if pd.api.types.is_bool_dtype(dtype):
            pad[col] = False
        elif pd.api.types.is_float_dtype(dtype):
            pad[col] = np.nan
        elif pd.api.types.is_integer_dtype(dtype):
            pad[col] = 0
        else:
            pad[col] = None
    pad = pad[sales_weekly.columns]
    return (
        pd.concat([sales_weekly, pad], ignore_index=True)
        .sort_values(["item_id", "state_id", "week_idx"], kind="stable")
        .reset_index(drop=True)
    )


def assert_dev_only(arr: WeeklyArrays, cutoff_position: int) -> None:
    """Access guard (ADR-020): no observed value after the cutoff position may exist in development arrays."""
    after = slice(cutoff_position + 1, None)
    problems = []
    if np.isfinite(arr.y_raw[:, after]).any():
        problems.append("units")
    if np.isfinite(arr.price[:, after]).any():
        problems.append("price")
    if arr.on_sale[:, after].any():
        problems.append("on_sale")
    if arr.price_cut[:, after].any():
        problems.append("price_cut")
    if np.abs(arr.stockout_days[:, after]).sum() > 0 or np.abs(arr.extended_zero_days[:, after]).sum() > 0:
        problems.append("availability")
    if np.isfinite(arr.y_est[:, after]).any():
        problems.append("estimated demand")
    if arr.revenue.size and np.isfinite(arr.revenue[:, after]).any():
        problems.append("revenue")
    if arr.observed_until != cutoff_position:
        problems.append(f"observed_until={arr.observed_until}")
    if problems:
        raise DevWindowViolation(f"observed values after position {cutoff_position}: {', '.join(problems)}")


def load_dev_frames(cfg: Config, run: RunContext | None = None) -> dict[str, pd.DataFrame]:
    """Read the development database (read-only) and check that no table holds a week after the cutoff."""
    path = cfg.path("dev_duckdb")
    if not path.exists():
        raise FileNotFoundError(f"{path} missing: run `make dev-data` first")
    cutoff = dev_cutoff_week_idx(cfg)
    with duckdb.connect(str(path), read_only=True) as con:
        frames = {t: con.execute(f"SELECT * FROM {t}").df() for t in DEV_TABLES}
        if run is not None:
            for t in DEV_TABLES:
                run.record_table_read(con, t)
    meta = dict(zip(frames["dev_window_meta"]["key"], frames["dev_window_meta"]["value"], strict=True))
    if int(meta["cutoff_week_idx"]) != cutoff:
        raise DevWindowViolation(f"database cutoff {meta['cutoff_week_idx']} != registered {cutoff}")
    for t, col in (("sales_weekly", "week_idx"), ("availability_run_weeks", "week_idx")):
        mx = frames[t][col].max()
        if pd.notna(mx) and int(mx) > cutoff:
            raise DevWindowViolation(f"{t} holds week_idx {int(mx)} > cutoff {cutoff}")
    ep = frames["price_episodes"]
    if len(ep) and int(ep["start_week_idx"].max()) > cutoff:
        raise DevWindowViolation("price_episodes start after the cutoff")
    return frames


def load_dev_arrays(
    cfg: Config,
    run: RunContext | None = None,
    max_run_days: int | None = None,
    history: str | None = None,
    frames: dict[str, pd.DataFrame] | None = None,
) -> WeeklyArrays:
    """Development arrays padded to the registered positions, guarded (see module docstring).

    max_run_days: stockout-run sensitivity (eval plan v2.4 14.12); default from config."""
    fr = frames if frames is not None else load_dev_frames(cfg, run)
    fz = cfg.settings.false_zero
    cutoff = dev_cutoff_week_idx(cfg)
    sw = pad_weekly(fr["sales_weekly"], fr["calendar_weekly"], cfg.settings.backtest.registered_weeks)
    arr = build_arrays(
        sw,
        fr["calendar_weekly"],
        fr["availability_runs"],
        fr["availability_run_weeks"],
        fr["price_episodes"],
        fz.method,
        fz.max_run_days if max_run_days is None else int(max_run_days),
        list(fz.impute_strata),
        history=history or cfg.settings.forecast.history_input,
        observed_until=cutoff - 1,
    )
    assert_dev_only(arr, cutoff - 1)
    return arr
