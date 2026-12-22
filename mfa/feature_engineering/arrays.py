"""Planning-level arrays (series x week) built from the store. Shared by features, baselines and evaluation.

Two kinds of WeeklyArrays (ADR-016/017; ADR-020/021 for v2.4):
- the *latest* arrays (`as_of is None`): every estimate as known at the data end. Used ONLY for scoring targets and
  outcome-side reporting.
- an *as-of* snapshot `arr.at(T)`: what was known at the end of week position T. Observed arrays (units, price,
  price cut, on sale) are masked after T (NaN / False); the demand estimate `y_est`, stockout days, the promotion flag
  and the launch week are recomputed from data up to T only. Calendar arrays (events, SNAP, week of year) are known
  in advance and kept. Features, training inputs, segmentation, baselines and agent views read snapshots.

History input (eval plan v2.4 14.3, A46): `y` is the series every Track A model reads as history. With
`history="pos"` (registered) it is observed POS; with `history="est"` (legacy / imputed-history variant) it is the
estimated demand `y_est`. `y_est` is always the estimated demand as known at `as_of` (the secondary target).

`observed_until` (ADR-020): last week position holding observed data. Development arrays are padded to the registered
277 positions with nothing observed after position 263; `at(T)` refuses T > observed_until.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from mfa.ingestion import promo_episodes as pe
from mfa.ingestion.availability import AvailabilityIndex
from mfa.ingestion.promo import EVENT_TYPES

CACHE_SIZE = 6


@dataclass(frozen=True)
class AsOfSource:
    """What `WeeklyArrays.at` needs: the availability index and the state-level episode table."""

    availability: AvailabilityIndex
    episodes: pd.DataFrame  # columns series (state position), k, j, recovery_pos, window_missing, window_end
    cache: OrderedDict[int, WeeklyArrays] = field(default_factory=OrderedDict, compare=False, repr=False)


@dataclass(frozen=True)
class WeeklyArrays:
    """All arrays are indexed [series, week_position] with week_position 0 .. W-1 (week_idx - 1).

    y: history input (observed POS when history == "pos"; estimated demand when "est"). y_est: demand estimate
    (observed POS + causal stockout imputation as known at `as_of`; latest arrays: at the data end).
    y_raw: observed POS. price: mean observed store price (NaN when no store prices the item).
    revenue: observed revenue = sum over the state's stores of store units x store price (empty when the source
    table predates v2.4; then `revenue_basis` names the legacy fallback). extended_zero_days: store-days in an
    extended zero-sales period as known at `as_of`.
    promo: price-cut episode not known to be a markdown as of `as_of` (ongoing, pending or confirmed).
    price_cut: at least one store cuts (store-level rule, past prices only). on_sale: a store has a price.
    launch: week position of the first observed sale (W if none known). events: (W, k) event-day counts by type.
    """

    keys: pd.DataFrame
    y: np.ndarray
    y_raw: np.ndarray
    price: np.ndarray
    promo: np.ndarray
    price_cut: np.ndarray
    on_sale: np.ndarray
    stockout_days: np.ndarray
    launch: np.ndarray
    events: np.ndarray
    snap: np.ndarray
    week_of_year: np.ndarray
    wm_yr_wk: np.ndarray
    censored: np.ndarray = field(
        default_factory=lambda: np.zeros(0, dtype=bool)
    )  # launch left-censored (week 1)
    y_est: np.ndarray = field(default_factory=lambda: np.zeros((0, 0)))
    extended_zero_days: np.ndarray = field(default_factory=lambda: np.zeros((0, 0)))
    revenue: np.ndarray = field(default_factory=lambda: np.zeros((0, 0)))
    revenue_basis: str = "observed"
    history: str = "pos"
    observed_until: int | None = None
    fiscal_ly: np.ndarray = field(
        default_factory=lambda: np.zeros(0, dtype=int)
    )  # (W,) same fiscal week LY, -1
    event_ly: np.ndarray = field(
        default_factory=lambda: np.zeros(0, dtype=int)
    )  # (W,) event-aligned LY week, -1
    as_of: int | None = None
    source: AsOfSource | None = field(default=None, compare=False, repr=False)

    @property
    def n(self) -> int:
        return int(self.y.shape[0])

    @property
    def W(self) -> int:
        return int(self.y.shape[1])

    def cumsum(self) -> np.ndarray:
        """Cumulative sum of y with a leading zero column, for O(1) window means (NaN after `as_of`)."""
        return np.concatenate([np.zeros((self.n, 1)), np.cumsum(self.y, axis=1)], axis=1)

    def at(self, T: int) -> WeeklyArrays:
        """Snapshot as known at the end of week position T (see module docstring)."""
        if self.as_of is not None and self.as_of < T:
            raise ValueError(f"cannot look forward: snapshot at {self.as_of}, asked for {T}")
        if self.observed_until is not None and self.observed_until < T:
            raise ValueError(
                f"no observed data after position {self.observed_until} (development cutoff); asked for {T}"
            )
        src = self.source
        if src is None:
            raise ValueError("these arrays have no as-of source; build them with build_arrays")
        T = int(T)
        if T in src.cache:
            src.cache.move_to_end(T)
            return src.cache[T]
        snap = snapshot(self, src, T)
        src.cache[T] = snap
        while len(src.cache) > CACHE_SIZE:
            src.cache.popitem(last=False)
        return snap


def with_history(arr: WeeklyArrays, history: str) -> WeeklyArrays:
    """Latest arrays with another history input (`pos` or `est`), with their own snapshot cache.

    Snapshots are cached per as-of source, so each history variant gets a fresh source: a cached POS snapshot is never
    served as an estimated-demand snapshot or the other way round."""
    if history not in ("pos", "est"):
        raise ValueError(f"history must be 'pos' or 'est', got {history!r}")
    if arr.as_of is not None:
        raise ValueError("switch the history on latest arrays, then take snapshots")
    src = replace(arr.source, cache=OrderedDict()) if arr.source is not None else None
    y = arr.y_raw if history == "pos" else arr.y_est
    return replace(arr, y=y, history=history, source=src)


def promo_flags_asof(episodes: pd.DataFrame, shape: tuple[int, int], T: int) -> np.ndarray:
    """State-level promotion flags as known at T: weeks k..min(j, T) of episodes not known to be markdowns."""
    return pe.weekly_flags(episodes, shape, T, pe.PROMO_SO_FAR)


def snapshot(arr: WeeklyArrays, src: AsOfSource, T: int) -> WeeklyArrays:
    """Recompute every time-varying array from data at positions <= T."""
    n, W = arr.y_raw.shape
    after = np.arange(W) > T
    y_raw = np.where(after[None, :], np.nan, arr.y_raw)
    imputed, so_days, ext = src.availability.weekly_asof(T)
    y_est = np.where(after[None, :], np.nan, np.nan_to_num(y_raw) + imputed)
    y = y_raw if arr.history == "pos" else y_est
    price = np.where(after[None, :], np.nan, arr.price)
    on_sale = arr.on_sale & ~after[None, :]
    price_cut = arr.price_cut & ~after[None, :]
    sold = np.nan_to_num(y_raw) > 0
    launch = np.where(sold.any(axis=1), sold.argmax(axis=1), W)
    revenue = np.where(after[None, :], np.nan, arr.revenue) if arr.revenue.size else arr.revenue
    return replace(
        arr,
        y=y,
        y_est=y_est,
        y_raw=y_raw,
        revenue=revenue,
        extended_zero_days=np.where(after[None, :], 0.0, ext),
        price=price,
        promo=promo_flags_asof(src.episodes, (n, W), T),
        price_cut=price_cut,
        on_sale=on_sale,
        stockout_days=np.where(after[None, :], 0.0, so_days),
        launch=launch,
        as_of=T,
        source=src,
    )


def build_arrays(
    sales_weekly: pd.DataFrame,
    calendar_weekly: pd.DataFrame,
    runs: pd.DataFrame | None = None,
    run_weeks: pd.DataFrame | None = None,
    episodes: pd.DataFrame | None = None,
    method: str = "poisson",
    max_run_days: int = 28,
    impute_strata: list[str] | None = None,
    history: str = "pos",
    observed_until: int | None = None,
) -> WeeklyArrays:
    """Pivot the long weekly table into aligned latest arrays, with an as-of source when the estimate tables exist."""
    sw = sales_weekly.sort_values(["item_id", "state_id", "week_idx"])
    keys = sw[["item_id", "dept_id", "cat_id", "state_id"]].drop_duplicates().reset_index(drop=True)
    W = int(sw["week_idx"].max())
    n = len(keys)
    if len(sw) != n * W:
        raise ValueError("sales_weekly must be a complete item x state x week grid")

    def grid(col: str, dtype: type = float) -> np.ndarray:
        return sw[col].to_numpy(dtype=dtype).reshape(n, W)

    y_raw = grid("units")
    sold = y_raw > 0
    launch = np.where(sold.any(axis=1), sold.argmax(axis=1), W)
    if "launch_left_censored" in sw:
        censored = grid("launch_left_censored", bool)[:, 0]
    else:  # known at week 1: a sale or a price in the first week
        censored = sold[:, 0] | grid("on_sale", bool)[:, 0]
    cal = calendar_weekly.sort_values("week_idx")
    events = cal[[f"ev_{t.lower()}" for t in EVENT_TYPES]].to_numpy(dtype=float)
    snap_cols = {s: cal[f"snap_{s}"].to_numpy(dtype=float) for s in ("CA", "TX", "WI")}
    snap = np.stack([snap_cols[s] for s in keys["state_id"]])
    woy = pd.to_datetime(cal["week_start"]).dt.isocalendar().week.to_numpy(dtype=int)
    fiscal_ly, event_ly = calendar_sources(cal)
    strata = impute_strata if impute_strata is not None else []
    if runs is None or run_weeks is None:  # no estimate tables: observed POS only, nothing imputed
        runs = pd.DataFrame(
            {
                "run_id": pd.Series(dtype=int),
                "lam": pd.Series(dtype=float),
                "stratum": pd.Series(dtype=str),
                f"lstar_{method}": pd.Series(dtype=float),
            }
        )
        run_weeks = pd.DataFrame(
            {
                "run_id": pd.Series(dtype=int),
                "week_idx": pd.Series(dtype=int),
                "days": pd.Series(dtype=float),
                "cum_len": pd.Series(dtype=float),
                "item_id": pd.Series(dtype=str),
                "state_id": pd.Series(dtype=str),
            }
        )
    if episodes is None:  # no episode table: no promotion is known
        episodes = pd.DataFrame(
            {
                c: pd.Series(dtype=int)
                for c in ("start_week_idx", "end_week_idx", "recovery_week_idx", "window_end_week_idx")
            }
        ).assign(
            item_id=pd.Series(dtype=str),
            state_id=pd.Series(dtype=str),
            window_missing_price=pd.Series(dtype=bool),
        )
    idx = AvailabilityIndex.build(runs, run_weeks, keys, W, method, max_run_days, strata)
    pos = {(a, b): i for i, (a, b) in enumerate(zip(keys["item_id"], keys["state_id"], strict=True))}
    ep = pd.DataFrame(
        {
            "series": np.array(
                [pos[(a, b)] for a, b in zip(episodes["item_id"], episodes["state_id"], strict=True)],
                dtype=np.int64,
            ),
            "k": episodes["start_week_idx"].to_numpy(dtype=np.int64) - 1,
            "j": episodes["end_week_idx"].to_numpy(dtype=np.int64) - 1,
            "recovery_pos": np.where(
                episodes["recovery_week_idx"] > 0, episodes["recovery_week_idx"] - 1, -1
            ),
            "window_missing": episodes["window_missing_price"].to_numpy(dtype=bool),
            "window_end": episodes["window_end_week_idx"].to_numpy(dtype=np.int64) - 1,
        }
    )
    src = AsOfSource(availability=idx, episodes=ep)
    if history not in ("pos", "est"):
        raise ValueError(f"history must be 'pos' or 'est', not {history!r}")
    last = W - 1 if observed_until is None else int(observed_until)
    imputed, stockout, ext = idx.weekly_asof(last)
    y_est = y_raw + imputed
    promo = promo_flags_asof(ep, (n, W), last)
    if "observed_revenue" in sw:
        revenue, basis = grid("observed_revenue"), "observed"
    else:  # pre-v2.4 table: no store revenue; ABC falls back to the legacy basis (labeled)
        revenue, basis = np.zeros((0, 0)), "legacy_estimated_demand_x_mean_price"
    return WeeklyArrays(
        keys=keys,
        y=y_raw if history == "pos" else y_est,
        y_est=y_est,
        y_raw=y_raw,
        revenue=revenue,
        revenue_basis=basis,
        extended_zero_days=ext,
        history=history,
        observed_until=observed_until,
        price=grid("price"),
        promo=promo,
        price_cut=grid("price_cut_observed", bool),
        on_sale=grid("on_sale", bool),
        stockout_days=stockout,
        launch=launch,
        events=events,
        snap=snap,
        week_of_year=woy,
        wm_yr_wk=cal["wm_yr_wk"].to_numpy(dtype=int),
        censored=censored,
        fiscal_ly=fiscal_ly,
        event_ly=event_ly,
        as_of=None,
        source=src,
    )


def calendar_sources(cal: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Per week position: the same fiscal week of the previous fiscal year and the event-aligned last-year week
    (ADR-018), as 0-based positions, -1 where none exists (e.g. fiscal week 53). Calendar information known in advance
    (A39). Empty arrays when the calendar table predates the fiscal columns."""
    if not {"fiscal_year", "fiscal_week", "event_aligned_ly_week_idx"} <= set(cal.columns):
        return np.zeros(0, dtype=int), np.zeros(0, dtype=int)
    c = cal.sort_values("week_idx")
    by_fw = {
        (int(y), int(w)): int(i) - 1
        for y, w, i in zip(c["fiscal_year"], c["fiscal_week"], c["week_idx"], strict=True)
    }
    fiscal = np.array(
        [
            by_fw.get((int(y) - 1, int(w)), -1)
            for y, w in zip(c["fiscal_year"], c["fiscal_week"], strict=True)
        ],
        dtype=int,
    )
    ev = c["event_aligned_ly_week_idx"]
    event = np.where(ev.isna(), 0, ev.fillna(0).astype(int)).astype(int) - 1
    return fiscal, event


def arrays_from_snapshot(frame: pd.DataFrame, calendar_weekly: pd.DataFrame, as_of: int) -> WeeklyArrays:
    """Arrays from a frame that already IS an as-of snapshot at week position `as_of` (agent case databases):
    y = unconstrained_units, stockout_days and promo_flag as given. Weeks after `as_of` are masked. The result
    cannot look further back with `.at` (it has no source)."""
    sw = frame[frame["week_idx"] <= as_of + 1].sort_values(["item_id", "state_id", "week_idx"])
    keys = sw[["item_id", "dept_id", "cat_id", "state_id"]].drop_duplicates().reset_index(drop=True)
    W = int(calendar_weekly["week_idx"].max())
    n = len(keys)
    pos = {(a, b): i for i, (a, b) in enumerate(zip(keys["item_id"], keys["state_id"], strict=True))}
    r = np.array([pos[(a, b)] for a, b in zip(sw["item_id"], sw["state_id"], strict=True)])
    c = sw["week_idx"].to_numpy(dtype=int) - 1

    def grid(col: str, fill: float | bool, dtype: type = float) -> np.ndarray:
        out: np.ndarray = np.full((n, W), fill, dtype=dtype)
        out[r, c] = sw[col].to_numpy(dtype=dtype)
        return out

    y_raw = grid("units", np.nan)
    sold = np.nan_to_num(y_raw) > 0
    cal = calendar_weekly.sort_values("week_idx")
    snap_cols = {s: cal[f"snap_{s}"].to_numpy(dtype=float) for s in ("CA", "TX", "WI")}
    return WeeklyArrays(
        keys=keys,
        y=grid("unconstrained_units", np.nan),
        y_est=grid("unconstrained_units", np.nan),
        history="est",
        revenue_basis="legacy_estimated_demand_x_mean_price",
        y_raw=y_raw,
        price=grid("price", np.nan),
        promo=grid("promo_flag", False, bool),
        price_cut=grid("price_cut_flag", False, bool)
        if "price_cut_flag" in sw
        else np.zeros((n, W), dtype=bool),
        on_sale=grid("on_sale", False, bool),
        stockout_days=grid("stockout_days", 0.0),
        launch=np.where(sold.any(axis=1), sold.argmax(axis=1), W),
        events=cal[[f"ev_{t.lower()}" for t in EVENT_TYPES]].to_numpy(dtype=float),
        snap=np.stack([snap_cols[s] for s in keys["state_id"]]),
        week_of_year=pd.to_datetime(cal["week_start"]).dt.isocalendar().week.to_numpy(dtype=int),
        wm_yr_wk=cal["wm_yr_wk"].to_numpy(dtype=int),
        censored=np.zeros(n, dtype=bool),
        as_of=as_of,
        source=None,
    )
