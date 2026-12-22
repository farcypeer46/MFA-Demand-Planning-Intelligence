"""Causal stockout and extended-zero status with known-from days (ADR-016). Observed POS is never modified.

Eligible days: store-days with an observed price, trading status `open`, inside complete weeks. Closed, unknown,
unpriced and partial-week days are skipped (they neither extend nor break a zero run).

For a zero run that starts on eligible day s, the trailing statistics use only the `trailing_days` eligible days
before s (at least `min_history_days`, with at least `min_positive_days` positive days):
    lambda = units / days          (mean units per eligible day; also the imputation estimate, = p x m)
    p      = positive days / days  (sale-occurrence probability)
    m      = units / positive days (mean size of a positive sale)
As of day d the run's observed length is l(d) = eligible zero days from s to d. The run is *unusual* once
P(l) < p_threshold and l >= min_run_days, where
    Poisson benchmark (historical):  P(l) = exp(-lambda * l)
    occurrence challenger:           P(l) = (1 - p) ** l
l* = the smallest such l (the detection length). Status as of d:
    l(d) <  l*                    -> not flagged
    l* <= l(d) <= max_run_days    -> suspected_stockout (imputed at lambda unless its velocity stratum is withheld)
    l(d) > max_run_days, l(d)>=l* -> suspected_assortment_gap (extended zero-sales period; not imputed)
Day 28 -> 29: as of the 28th zero day the whole run is a suspected stockout; as of the 29th it becomes an extended
zero-sales period and the imputation is withdrawn for every day of the run. Status at an origin uses l at that origin
only, so later days can never change what an earlier origin saw. P is a screening statistic under independence, not
the probability that a stockout happened.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

if TYPE_CHECKING:
    from mfa.config import Config

METHODS = ("poisson", "occurrence")
STRATUM_LABELS = ("lt_0.25", "0.25_0.50", "0.50_1.00", "1.00_2.00", "ge_2.00")
NEVER = np.inf


@dataclass(frozen=True)
class DetectionParams:
    """Thresholds of the detector (config/settings.yaml: false_zero)."""

    min_run_days: int
    trailing_days: int
    min_history_days: int
    min_positive_days: int
    p_threshold: float
    max_run_days: int
    strata_edges: tuple[float, ...] = (0.25, 0.50, 1.00, 2.00)

    @classmethod
    def from_config(cls, cfg: Config) -> DetectionParams:
        f = cfg.settings.false_zero
        return cls(
            f.min_run_days,
            f.trailing_days,
            f.min_history_days,
            f.min_positive_days,
            f.p_threshold,
            f.max_run_days,
            tuple(f.velocity_strata),
        )


def velocity_stratum(
    rate: float | np.ndarray, edges: Sequence[float] = (0.25, 0.50, 1.00, 2.00)
) -> np.ndarray:
    """Stratum label of a mean units-per-eligible-day rate."""
    idx = np.searchsorted(np.asarray(edges), np.atleast_1d(rate), side="right")
    return np.asarray(STRATUM_LABELS)[idx]


def _first_length(prob_at: float, base: float, params: DetectionParams) -> float:
    """Smallest l >= min_run_days with base**l < p_threshold (base = e^-lambda or 1-p); inf if never."""
    if base <= 0.0:
        return float(params.min_run_days)
    if base >= 1.0:
        return NEVER
    c = math.log(params.p_threshold) / math.log(base)  # base**c == threshold
    ell = max(params.min_run_days, math.floor(c) + 1)
    while ell > params.min_run_days and prob_at ** (ell - 1) < params.p_threshold:
        ell -= 1
    while prob_at**ell >= params.p_threshold:
        ell += 1
    return float(ell)


def detection_length_poisson(lam: float, params: DetectionParams) -> float:
    """l* for the Poisson test exp(-lambda l) < threshold (same arithmetic as the historical detector)."""
    if lam <= 0:
        return NEVER
    ell = max(params.min_run_days, math.floor(-math.log(params.p_threshold) / lam) + 1)
    while ell > params.min_run_days and math.exp(-lam * (ell - 1)) < params.p_threshold:
        ell -= 1
    while math.exp(-lam * ell) >= params.p_threshold:
        ell += 1
    return float(ell)


def detection_length_occurrence(p: float, params: DetectionParams) -> float:
    """l* for the occurrence test (1-p)**l < threshold. p = 1 -> min_run_days; p = 0 -> never."""
    if p <= 0:
        return NEVER
    q = 1.0 - p
    return _first_length(q, q, params)


@dataclass(frozen=True)
class SeriesRun:
    """One zero run on a series' eligible days that becomes unusual under at least one method by its final length."""

    start_pos: int  # position in the series' eligible-day sequence
    days: np.ndarray  # calendar day indices of the run's eligible zero days (as observed up to the data end)
    open_at_end: bool  # the run reaches the last eligible day (still open: censored)
    n_window: int
    units_window: float
    positive_days_window: int
    lam: float
    p_hat: float
    m_hat: float
    lstar: dict[str, float]

    @property
    def length(self) -> int:
        return int(self.days.size)

    def length_at(self, day: int) -> int:
        """Observed run length as of calendar day `day` (eligible zero days on or before it)."""
        return int(np.searchsorted(self.days, day, side="right"))

    def status_at(self, day: int, method: str, max_run: int) -> str:
        ell = self.length_at(day)
        if ell == 0 or ell < self.lstar[method]:
            return "none"
        return "suspected_stockout" if ell <= max_run else "suspected_assortment_gap"


def _zero_runs(is_zero: np.ndarray) -> list[tuple[int, int]]:
    padded = np.concatenate([[False], is_zero, [False]])
    diff = np.diff(padded.astype(np.int8))
    starts = np.nonzero(diff == 1)[0]
    ends = np.nonzero(diff == -1)[0]
    return [(int(s), int(e - s)) for s, e in zip(starts, ends, strict=True)]


def series_runs(units_row: np.ndarray, eligible_row: np.ndarray, params: DetectionParams) -> list[SeriesRun]:
    """Every zero run of one series that is unusual under some method at its final observed length."""
    elig = np.nonzero(eligible_row)[0]
    if elig.size == 0:
        return []
    vals = units_row[elig]
    csum = np.concatenate([[0.0], np.cumsum(vals)])
    cpos = np.concatenate([[0], np.cumsum(vals > 0)])
    out: list[SeriesRun] = []
    for start, length in _zero_runs(vals == 0):
        if length < params.min_run_days or start < params.min_history_days:
            continue
        lo = max(0, start - params.trailing_days)
        n = start - lo
        units = float(csum[start] - csum[lo])
        npos = int(cpos[start] - cpos[lo])
        if npos < params.min_positive_days or units <= 0:
            continue
        lam, p = units / n, npos / n
        lstar = {
            "poisson": detection_length_poisson(lam, params),
            "occurrence": detection_length_occurrence(p, params),
        }
        if min(lstar.values()) > length:
            continue
        out.append(
            SeriesRun(
                start_pos=start,
                days=elig[start : start + length],
                open_at_end=start + length == vals.size,
                n_window=n,
                units_window=units,
                positive_days_window=npos,
                lam=lam,
                p_hat=p,
                m_hat=units / npos,
                lstar=lstar,
            )
        )
    return out


def eligible_days(
    on_sale_day: np.ndarray, trading: np.ndarray, store_row: np.ndarray, day_week: np.ndarray
) -> np.ndarray:
    """(n_series, n_days) eligible mask: observed price, open store-day, inside a complete week."""
    out: np.ndarray = on_sale_day & (trading[store_row] == 0) & (day_week >= 0)[None, :]
    return out


def detect_panel(
    units: np.ndarray,
    eligible: np.ndarray,
    day_week: np.ndarray,
    index: pd.DataFrame,
    days: pd.DataFrame,
    params: DetectionParams,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Run table (one row per run that ever becomes unusual) and run-week table (eligible zero days per week)."""
    runs: list[dict[str, object]] = []
    weeks: list[tuple[int, int, int, int]] = []
    rid = 0
    dates = pd.to_datetime(days["date"]).to_numpy()
    for i in range(units.shape[0]):
        for r in series_runs(units[i], eligible[i], params):
            wk = day_week[r.days]
            u, cnt = np.unique(wk, return_counts=True)
            cum = np.cumsum(cnt)
            for w, c, cl in zip(u, cnt, cum, strict=True):
                weeks.append((rid, int(w) + 1, int(c), int(cl)))
            lp, lo_ = r.lstar["poisson"], r.lstar["occurrence"]
            runs.append(
                {
                    "run_id": rid,
                    "series": i,
                    "item_id": index.at[i, "item_id"],
                    "store_id": index.at[i, "store_id"],
                    "state_id": index.at[i, "state_id"],
                    "start_day": int(r.days[0]),
                    "start_date": dates[r.days[0]],
                    "end_day": int(r.days[-1]),
                    "length": r.length,
                    "open_at_end": r.open_at_end,
                    "n_window": r.n_window,
                    "units_window": r.units_window,
                    "positive_days_window": r.positive_days_window,
                    "lam": r.lam,
                    "p_hat": r.p_hat,
                    "m_hat": r.m_hat,
                    "stratum": str(velocity_stratum(r.lam, params.strata_edges)[0]),
                    "lstar_poisson": lp,
                    "lstar_occurrence": lo_,
                    "detect_day_poisson": int(r.days[int(lp) - 1]) if lp <= r.length else -1,
                    "detect_day_occurrence": int(r.days[int(lo_) - 1]) if lo_ <= r.length else -1,
                    "extend_day": int(r.days[params.max_run_days]) if r.length > params.max_run_days else -1,
                    "p_final_poisson": math.exp(-r.lam * r.length),
                    "p_final_occurrence": (1 - r.p_hat) ** r.length,
                }
            )
            rid += 1
    run_df = pd.DataFrame(runs)
    if run_df.empty:
        run_df = pd.DataFrame(columns=RUN_COLUMNS)
    rw = pd.DataFrame(weeks, columns=["run_id", "week_idx", "days", "cum_len"])
    if not run_df.empty:
        key = run_df.set_index("run_id")[["item_id", "store_id", "state_id", "start_day"]]
        rw = rw.join(key, on="run_id")
    else:
        rw = rw.assign(
            item_id=pd.Series(dtype=str),
            store_id=pd.Series(dtype=str),
            state_id=pd.Series(dtype=str),
            start_day=pd.Series(dtype=int),
        )
    return run_df, rw


RUN_COLUMNS = [
    "run_id", "series", "item_id", "store_id", "state_id", "start_day", "start_date", "end_day", "length",
    "open_at_end", "n_window", "units_window", "positive_days_window", "lam", "p_hat", "m_hat", "stratum",
    "lstar_poisson", "lstar_occurrence", "detect_day_poisson", "detect_day_occurrence", "extend_day",
    "p_final_poisson", "p_final_occurrence",
]  # fmt: skip


def run_status_frame(
    runs: pd.DataFrame, run_weeks: pd.DataFrame, as_of_week_idx: int, method: str, max_run: int
) -> pd.DataFrame:
    """Per run-week row up to the as-of week: the run's status as known at the end of that week."""
    rw = run_weeks[run_weeks["week_idx"] <= as_of_week_idx]
    if rw.empty:
        return rw.assign(status=pd.Series(dtype=str))
    ell = rw.groupby("run_id")["cum_len"].max().rename("ell")
    r = runs.set_index("run_id").join(ell, how="inner")
    unusual = r["ell"] >= r[f"lstar_{method}"]
    status = np.where(
        ~unusual, "none", np.where(r["ell"] <= max_run, "suspected_stockout", "suspected_assortment_gap")
    )
    st = pd.DataFrame(
        {"status": status, "lam": r["lam"].to_numpy(), "stratum": r["stratum"].to_numpy()}, index=r.index
    )
    return rw.join(st, on="run_id")


def availability_asof(
    runs: pd.DataFrame,
    run_weeks: pd.DataFrame,
    as_of_week_idx: int,
    method: str,
    max_run: int,
    impute_strata: Sequence[str],
) -> pd.DataFrame:
    """Item x state x week estimates as known at the end of `as_of_week_idx` (weeks up to it only).

    Columns: stockout_days, extended_zero_days, imputed_units, withheld_days (store-days and units summed to state).
    """
    cols = [
        "item_id",
        "state_id",
        "week_idx",
        "stockout_days",
        "extended_zero_days",
        "imputed_units",
        "withheld_days",
    ]
    s = run_status_frame(runs, run_weeks, as_of_week_idx, method, max_run)
    if s.empty:
        return pd.DataFrame(columns=cols)
    so = s["status"].eq("suspected_stockout")
    withheld = ~s["stratum"].isin(list(impute_strata))
    s = s.assign(
        stockout_days=np.where(so, s["days"], 0.0),
        extended_zero_days=np.where(s["status"].eq("suspected_assortment_gap"), s["days"], 0.0),
        imputed_units=np.where(so & ~withheld, s["days"] * s["lam"], 0.0),
        withheld_days=np.where(so & withheld, s["days"], 0.0),
    )
    g = s.groupby(["item_id", "state_id", "week_idx"], as_index=False)[cols[3:]].sum()
    return g[(g[cols[3:]] != 0).any(axis=1)].reset_index(drop=True)


@dataclass(frozen=True)
class AvailabilityIndex:
    """Numpy form of the run tables for fast as-of arrays at many origins (WeeklyArrays.at)."""

    n: int
    W: int
    row_run: np.ndarray  # per run-week row: run index
    row_week: np.ndarray  # week position (0-based)
    row_series: np.ndarray  # item x state series index
    row_days: np.ndarray
    row_cum: np.ndarray
    run_lstar: np.ndarray  # per run, detection length of the production method (inf = never)
    run_lam: np.ndarray
    run_withheld: np.ndarray
    max_run: int

    @classmethod
    def build(
        cls,
        runs: pd.DataFrame,
        run_weeks: pd.DataFrame,
        keys: pd.DataFrame,
        W: int,
        method: str,
        max_run: int,
        impute_strata: Sequence[str],
    ) -> AvailabilityIndex:
        pos = {(a, b): i for i, (a, b) in enumerate(zip(keys["item_id"], keys["state_id"], strict=True))}
        r = runs.sort_values("run_id").reset_index(drop=True)
        rpos = {int(x): i for i, x in enumerate(r["run_id"])}
        rw = run_weeks
        return cls(
            n=len(keys),
            W=W,
            row_run=np.array([rpos[int(x)] for x in rw["run_id"]], dtype=np.int64),
            row_week=rw["week_idx"].to_numpy(dtype=np.int64) - 1,
            row_series=np.array(
                [pos[(a, b)] for a, b in zip(rw["item_id"], rw["state_id"], strict=True)], dtype=np.int64
            ),
            row_days=rw["days"].to_numpy(dtype=float),
            row_cum=rw["cum_len"].to_numpy(dtype=float),
            run_lstar=r[f"lstar_{method}"].to_numpy(dtype=float),
            run_lam=r["lam"].to_numpy(dtype=float),
            run_withheld=~r["stratum"].isin(list(impute_strata)).to_numpy(),
            max_run=max_run,
        )

    def weekly_asof(self, T: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(imputed_units, stockout_days, extended_zero_days), each (n, W), as known at the end of week position T.
        Weeks after T are 0 (nothing is known about them)."""
        imp = np.zeros((self.n, self.W))
        so = np.zeros((self.n, self.W))
        ext = np.zeros((self.n, self.W))
        m = self.row_week <= T
        if not m.any() or self.run_lstar.size == 0:
            return imp, so, ext
        ell = np.zeros(self.run_lstar.size)
        np.maximum.at(ell, self.row_run[m], self.row_cum[m])
        run = self.row_run[m]
        unusual = (ell[run] >= self.run_lstar[run]) & (ell[run] > 0)
        is_so = unusual & (ell[run] <= self.max_run)
        is_ext = unusual & (ell[run] > self.max_run)
        s, w, d = self.row_series[m], self.row_week[m], self.row_days[m]
        np.add.at(so, (s[is_so], w[is_so]), d[is_so])
        np.add.at(ext, (s[is_ext], w[is_ext]), d[is_ext])
        imp_m = is_so & ~self.run_withheld[run]
        np.add.at(imp, (s[imp_m], w[imp_m]), d[imp_m] * self.run_lam[run][imp_m])
        return imp, so, ext
