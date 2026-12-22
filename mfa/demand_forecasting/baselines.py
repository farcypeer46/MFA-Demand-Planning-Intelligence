"""Baselines: naive, seasonal naive, MA8 (vectorized), SES/ETS, Croston, TSB (statsforecast), planner proxy.

All functions return arrays shaped (n_series, len(origins), H) with forecasts for targets origin + 1..H.
Each origin T uses the snapshot `arr.at(T)`: history as known at T, never later estimates (ADR-016).
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from mfa.feature_engineering.arrays import WeeklyArrays

SEASON = 52


def _ma(arr: WeeklyArrays, C: np.ndarray, T: int, k: int) -> np.ndarray:
    """Mean of the last k weeks up to T, using only post-launch weeks (at least one)."""
    lo = np.maximum(T - k + 1, np.minimum(arr.launch, T))
    lo = np.maximum(lo, 0)
    return np.asarray((C[:, T + 1] - C[np.arange(arr.n), lo]) / (T + 1 - lo))


def simple_baselines(arr: WeeklyArrays, origins: list[int], H: int) -> dict[str, np.ndarray]:
    """naive (last week), seasonal naive (same week last year, MA8 fallback without a year of history), MA8."""
    O = len(origins)
    out = {k: np.zeros((arr.n, O, H)) for k in ("naive", "snaive", "ma8")}
    for o, T in enumerate(origins):
        a = arr.at(T)
        C = a.cumsum()
        ma8 = _ma(a, C, T, 8)
        out["naive"][:, o, :] = a.y[:, T][:, None]
        out["ma8"][:, o, :] = ma8[:, None]
        for h in range(1, H + 1):
            src = T + h - SEASON
            if src >= 0 and src <= T:
                has_ly = src >= a.launch
                out["snaive"][:, o, h - 1] = np.where(has_ly, a.y[:, src], ma8)
            else:
                out["snaive"][:, o, h - 1] = ma8
    return out


def snaive_aligned(arr: WeeklyArrays, origins: list[int], H: int, source: np.ndarray) -> np.ndarray:
    """Seasonal naive from a calendar-aligned source week (P2-19, eval plan v2.4 14.5; comparisons only).

    source: (W,) source position per target position (-1 where none, e.g. fiscal week 53); a missing or future source
    falls back to t - 52; a source before launch (or no year of history) falls back to MA8, as for `snaive`."""
    O = len(origins)
    out = np.zeros((arr.n, O, H))
    for o, T in enumerate(origins):
        a = arr.at(T)
        C = a.cumsum()
        ma8 = _ma(a, C, T, 8)
        for h in range(1, H + 1):
            t = T + h
            src = int(source[t]) if 0 <= t < len(source) else -1
            if src < 0 or src > T:
                src = t - SEASON
            if 0 <= src <= T:
                out[:, o, h - 1] = np.where(src >= a.launch, a.y[:, src], ma8)
            else:
                out[:, o, h - 1] = ma8
    return out


def growth_factor(arr: WeeklyArrays, C: np.ndarray, T: int, window: int, clip: list[float]) -> np.ndarray:
    """Trailing `window`-week YoY growth: sum of last window / same window last year, clipped; 1 if unknown."""
    if T - SEASON - window + 1 < 0:
        return np.ones(arr.n)
    cur = C[:, T + 1] - C[:, T + 1 - window]
    ly = C[:, T + 1 - SEASON] - C[:, T + 1 - SEASON - window]
    with np.errstate(invalid="ignore", divide="ignore"):
        g = np.where(ly > 0, cur / ly, 1.0)
    return np.clip(g, clip[0], clip[1])


def planner_proxy(
    arr: WeeklyArrays,
    origins: list[int],
    H: int,
    snaive: np.ndarray,
    known_promo: np.ndarray,
    window: int,
    clip: list[float],
    uplift: float,
) -> np.ndarray:
    """Current-state Excel process (PROXY, assumption A8): same week LY x trailing YoY growth x promo uplift.

    known_promo: (n, O, H) promo weeks the planner knows at each origin (from retailer emails).
    """
    out = np.zeros_like(snaive)
    for o, T in enumerate(origins):
        a = arr.at(T)
        g = growth_factor(a, a.cumsum(), T, window, clip)
        out[:, o, :] = snaive[:, o, :] * g[:, None] * (1.0 + uplift * known_promo[:, o, :])
    return out


def planner_proxy_i0(
    arr: WeeklyArrays,
    origins: list[int],
    H: int,
    snaive: np.ndarray,
    window: int,
    clip: list[float],
) -> np.ndarray:
    """Planner proxy, origin-safe (I0; ADR-019): same week LY x trailing YoY growth, NO promotion uplift.

    An ASSUMED historical business-rule benchmark, not actual human planner performance. It takes no promotion input
    at all, so no SYNTHETIC calendar or email record can reach it. The historical definition with the flat uplift in
    known promo weeks is kept as `planner_proxy` (Track B, A8).
    """
    out = np.zeros_like(snaive)
    for o, T in enumerate(origins):
        a = arr.at(T)
        g = growth_factor(a, a.cumsum(), T, window, clip)
        out[:, o, :] = snaive[:, o, :] * g[:, None]
    return out


def statsforecast_baselines(
    arr: WeeklyArrays,
    origins: list[int],
    H: int,
    n_jobs: int = 1,
    counts: dict[str, int] | None = None,
) -> dict[str, np.ndarray]:
    """Non-seasonal AutoETS, optimized Croston and TSB refit at every weekly origin (rolling-origin).

    Series launched less than 2 x H weeks before the first origin get MA8 instead (documented fallback). Fits never
    see a week after `arr.observed_until` (development arrays): those positions are padding for the last cutoffs only.
    `counts` (optional) receives the number of fallback cells per model and the number of fitted series.
    """
    from statsforecast import StatsForecast
    from statsforecast.models import TSB, AutoETS, CrostonOptimized

    first, last = origins[0], origins[-1]
    if origins != list(range(first, last + 1)):
        raise ValueError("statsforecast baselines need consecutive weekly origins")
    eligible = np.nonzero(arr.launch <= first - 2 * H)[0]
    if arr.observed_until is not None and last > arr.observed_until:
        raise ValueError(f"origin {last} after the last observed position {arr.observed_until}")
    end = last  # the fit frame ends at the last cutoff; later positions are zero padding the fits never use
    frames = []
    for i in eligible:
        start = int(arr.launch[i])
        ds = np.arange(start, end + 1)
        frames.append(pd.DataFrame({"unique_id": i, "ds": ds, "y": arr.y[i, start : end + 1]}))
    df = pd.concat(frames, ignore_index=True)
    sf = StatsForecast(
        models=[AutoETS(season_length=1, model="ZNN"), CrostonOptimized(), TSB(alpha_d=0.1, alpha_p=0.1)],
        freq=1,
        n_jobs=n_jobs,
    )
    n_windows = last - first + 1
    # cross_validation windows end at the end of df; pad so the last cutoff equals `last`
    pad = last + H - end
    if pad > 0:
        extra = df.groupby("unique_id").tail(1).copy()
        pads = []
        for p in range(1, pad + 1):
            e = extra.copy()
            e["ds"] = e["ds"] + p
            e["y"] = 0.0
            pads.append(e)
        df = pd.concat([df, *pads], ignore_index=True)
    cv = sf.cross_validation(df=df, h=H, step_size=1, n_windows=n_windows)
    cv = cv.reset_index() if "unique_id" not in cv.columns else cv
    name_map = {"AutoETS": "ets", "CrostonOptimized": "croston", "TSB": "tsb"}
    out = {v: np.full((arr.n, len(origins), H), np.nan) for v in name_map.values()}
    o_idx = (cv["cutoff"].to_numpy() - first).astype(int)
    h_idx = (cv["ds"].to_numpy() - cv["cutoff"].to_numpy() - 1).astype(int)
    s_idx = cv["unique_id"].to_numpy().astype(int)
    for col, key in name_map.items():
        out[key][s_idx, o_idx, h_idx] = np.maximum(cv[col].to_numpy(), 0.0)
    refit_asof_histories(arr, origins, H, eligible, sf, name_map, out)
    ma = simple_baselines(arr, origins, H)["ma8"]
    for key in out:
        if counts is not None:
            counts[f"{key}_fallback_ma8_cells"] = int(np.isnan(out[key]).sum())
        out[key] = np.where(np.isnan(out[key]), ma, out[key])
    if counts is not None:
        counts["statsforecast_fitted_series"] = len(eligible)
        counts["statsforecast_ineligible_series"] = int(arr.n - len(eligible))
    return out


def refit_asof_histories(
    arr: WeeklyArrays,
    origins: list[int],
    H: int,
    eligible: np.ndarray,
    sf: Any,
    name_map: dict[str, str],
    out: dict[str, np.ndarray],
) -> dict[int, int]:
    """Origin safety for the cross-validated baselines (ADR-016).

    cross_validation fits each cutoff on the LATEST demand estimates. Where the history known at an origin differs
    (a stockout status or imputation revised later), that series is refit at that origin on `arr.at(T)` history and
    the forecast replaced. Returns {origin: number of series refit}."""
    refits: dict[int, int] = {}
    for o, T in enumerate(origins):
        a = arr.at(T)
        diff = ~np.all(np.isclose(a.y[eligible, : T + 1], arr.y[eligible, : T + 1], rtol=0, atol=0), axis=1)
        ids = eligible[diff]
        refits[int(T)] = len(ids)
        if not len(ids):
            continue
        hist = pd.concat(
            [
                pd.DataFrame(
                    {
                        "unique_id": i,
                        "ds": np.arange(int(arr.launch[i]), T + 1),
                        "y": a.y[i, int(arr.launch[i]) : T + 1],
                    }
                )
                for i in ids
            ],
            ignore_index=True,
        )
        fc = sf.forecast(df=hist, h=H)
        fc = fc.reset_index() if "unique_id" not in fc.columns else fc
        s_idx = fc["unique_id"].to_numpy().astype(int)
        h_idx = (fc["ds"].to_numpy() - T - 1).astype(int)
        for col, key in name_map.items():
            out[key][s_idx, o, h_idx] = np.maximum(fc[col].to_numpy(), 0.0)
    return refits
