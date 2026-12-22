"""Cycle analytics: recent performance, $-ranked exceptions, rule-based cause classifier, budget gap, pace, drift."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from mfa.config import Config
from mfa.demand_forecasting.backtest import BacktestResult
from mfa.demand_forecasting.metrics import psi, tracking_signal
from mfa.feature_engineering.arrays import WeeklyArrays
from mfa.frames import rows
from mfa.planning_outputs.finance import budget_summary, directional_exposure, usable


def nanmax_rows(a: np.ndarray, axis: int = -1) -> np.ndarray:
    """Max ignoring NaN; NaN where a row has no price at all (item not on sale), without a numpy warning."""
    a = np.asarray(a, dtype=float)
    has = np.isfinite(a).any(axis=axis)
    out = np.where(np.isfinite(a), a, -np.inf).max(axis=axis, initial=-np.inf)
    return np.where(has, out, np.nan)


SEASON = 52


@dataclass(frozen=True)
class ExceptionRules:
    """Flag thresholds and the review-queue size (all from config; P4-16/22)."""

    tracking_signal_alert: float
    top_n: int
    exposure_weeks: int
    high_error_wape: float
    high_error_min_units: float
    stockout_min_days: float

    @classmethod
    def from_config(cls, cfg: Config) -> ExceptionRules:
        c = cfg.settings.cycle
        return cls(
            cfg.settings.monitoring.tracking_signal_alert,
            c.exceptions_top_n,
            c.exposure_weeks,
            c.high_error_wape,
            c.high_error_min_units,
            c.stockout_min_days,
        )


def recent_performance(
    dev: BacktestResult, arr: WeeklyArrays, as_of: int, model: str, weeks: int = 13
) -> pd.DataFrame:
    """Per series: lag-1 actual vs forecast over the last `weeks` realized weeks up to `as_of` (positions)."""
    o_idx = np.nonzero((dev.origins + 1 <= as_of) & (dev.origins + 1 > as_of - weeks))[0]
    a = dev.actual[:, o_idx, 0]
    f = dev.forecasts[model][:, o_idx, 0]
    valid = ~np.isnan(a)
    a0, f0 = np.where(valid, a, 0.0), np.where(valid, f, 0.0)
    vol = a0.sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        w = np.where(vol > 0, np.abs(a0 - f0).sum(axis=1) / vol, np.nan)
        b = np.where(vol > 0, (f0 - a0).sum(axis=1) / vol, np.nan)
    ts = tracking_signal(a0, f0)
    last8 = arr.y[:, max(0, as_of - 7) : as_of + 1]
    return pd.DataFrame(
        {
            "item_id": arr.keys["item_id"],
            "state_id": arr.keys["state_id"],
            "cat_id": arr.keys["cat_id"],
            "recent_wape": w,
            "recent_bias": b,
            "tracking_signal": ts,
            "recent_volume": vol,
            "recent_mean_8w": last8.mean(axis=1),
            "robust_level_13w": np.median(arr.y[:, max(0, as_of - 12) : as_of + 1], axis=1),
            "stockout_days_8w": arr.stockout_days[:, max(0, as_of - 7) : as_of + 1].sum(axis=1),
        }
    )


def range_reliability(dev: BacktestResult, as_of: int, model: str) -> pd.DataFrame:
    """How often sales landed above P90 and below P10, per series, over every known one-week-ahead forecast. 10% each is
    expected. Shown next to the dollar range it qualifies; it changes no forecast."""
    o = np.nonzero(dev.origins + 1 <= as_of)[0]
    a = dev.actual[:, o, 0]
    ok = np.isfinite(a)
    n = ok.sum(axis=1)
    above = (ok & (a > dev.p90[model][:, o, 0])).sum(axis=1)
    below = (ok & (a < dev.p10[model][:, o, 0])).sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        return pd.DataFrame(
            {
                "range_weeks": n,
                "above_range_share": np.where(n > 0, above / n, np.nan),
                "below_range_share": np.where(n > 0, below / n, np.nan),
            }
        )


def exceptions(
    perf: pd.DataFrame,
    fc: dict[str, np.ndarray],
    price: np.ndarray,
    rules: ExceptionRules,
    pace_flags: np.ndarray,
) -> pd.DataFrame:
    """Every flagged series (the eligible exception population), largest exposure first; `surfaced` marks the top N.

    fc: dict with 'plan' (the draft consensus the exposure is measured against), 'p10', 'p90' arrays (n, H).
    Exposure covers the first `exposure_weeks` weeks. A flagged series without a usable price has no dollar rank: it is
    listed after the ranked ones and always surfaced, so a missing price never hides an exception."""
    h = slice(0, rules.exposure_weeks)
    up, down = directional_exposure(fc["plan"][:, h], fc["p10"][:, h], fc["p90"][:, h], price)
    df = perf.copy()
    df["reference_price"] = usable(price)
    df["upside_exposure_usd"], df["downside_exposure_usd"] = up.sum(axis=1), down.sum(axis=1)
    df["total_exposure_usd"] = df["upside_exposure_usd"] + df["downside_exposure_usd"]
    df["ranking_exposure_usd"] = df["total_exposure_usd"]
    df["forecast_units_ranked"] = fc["plan"][:, h].sum(axis=1)
    flags: list[str] = []
    for r, pf in zip(rows(df), pace_flags, strict=True):
        hits = []
        if abs(r.tracking_signal) > rules.tracking_signal_alert:
            hits.append("tracking_signal")
        if (
            np.isfinite(r.recent_wape)
            and r.recent_wape > rules.high_error_wape
            and r.recent_volume >= rules.high_error_min_units
        ):
            hits.append("high_recent_error")
        if pf:
            hits.append("pace")
        if r.stockout_days_8w >= rules.stockout_min_days:
            hits.append("stockout")
        flags.append(";".join(hits))
    df["rule"] = flags
    out = df[df["rule"] != ""].sort_values(
        ["total_exposure_usd", "item_id", "state_id"], ascending=[False, True, True], na_position="last"
    )
    out = out.reset_index(drop=True)
    priced = out["total_exposure_usd"].notna()
    out["priority_rank"] = np.where(priced, np.arange(1, len(out) + 1), np.nan)
    out["surfaced"] = (out["priority_rank"] <= rules.top_n) | ~priced
    return out


def rule_based_cause(arr: WeeklyArrays, i: int, as_of: int) -> str:
    """Deterministic baseline classifier over the last 8 weeks (also the fallback when agents are off)."""
    w = slice(max(0, as_of - 7), as_of + 1)
    y = arr.y_raw[i, w]
    hist = arr.y[i, max(0, as_of - 60) : max(1, as_of - 7)]
    mu = float(hist.mean()) if hist.size else float(y.mean())
    sd = float(hist.std()) if hist.size else 1.0
    if arr.stockout_days[i, w].sum() > 0 and (y == 0).any():
        return "stockout_censoring"
    if arr.promo[i, w].any() and y[arr.promo[i, w]].mean() > mu + 1.5 * max(sd, 1.0):
        return "promo_missing_or_misforecast"
    ev = arr.events[w].sum(axis=1) > 0
    if ev.any() and y[ev].mean() > mu + 1.5 * max(sd, 1.0):
        return "event_holiday"
    pr = arr.price[i, w]
    ref = float(nanmax_rows(arr.price[i, max(0, as_of - 20) : max(1, as_of - 7)])) if as_of > 8 else np.nan
    recent = pr[-4:][np.isfinite(pr[-4:])]
    if np.isfinite(ref) and recent.size and recent.mean() > 1.05 * ref and not arr.promo[i, w].any():
        return "price_change"
    z = (y - mu) / max(sd, 1.0)
    if (np.abs(z) > 4).sum() == 1:
        return "data_error"
    if mu > 0 and abs(y.mean() / mu - 1) > 0.3 and (np.abs(z) > 4).sum() <= 1:
        return "level_shift"
    return "noise_no_action"


def fiscal_year(wm_yr_wk: np.ndarray) -> np.ndarray:
    """Walmart fiscal year code from wm_yr_wk (e.g. 11613 -> 116)."""
    return np.asarray(wm_yr_wk // 100)


def budget_proxy(arr: WeeklyArrays, growth_window: int, clip: list[float]) -> np.ndarray:
    """(n, W) PROXY budget: for each fiscal year, last-year same week x trailing growth at fiscal-year start
    (the planner-proxy method frozen at the start of the year; assumption A9). NaN without a prior year."""
    fy = fiscal_year(arr.wm_yr_wk)
    budget = np.full(arr.y.shape, np.nan)
    C = arr.cumsum()
    for year in np.unique(fy):
        weeks = np.nonzero(fy == year)[0]
        start = int(weeks[0]) - 1
        if start - SEASON - growth_window + 1 < 0:
            continue
        cur = C[:, start + 1] - C[:, start + 1 - growth_window]
        ly = C[:, start + 1 - SEASON] - C[:, start + 1 - SEASON - growth_window]
        with np.errstate(invalid="ignore", divide="ignore"):
            g = np.clip(np.where(ly > 0, cur / ly, 1.0), clip[0], clip[1])
        for t in weeks:
            budget[:, t] = arr.y[:, t - SEASON] * g
    return budget


def budget_gap(
    arr: WeeklyArrays,
    budget: np.ndarray,
    as_of: int,
    fcst: np.ndarray,
    quarter_weeks: int,
    known_promo: np.ndarray,
    forecast_price: np.ndarray | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Quarter gap = (actuals to date + forecast for the rest of the quarter - budget) x price, bridged by cause.

    Cause per week (first match): promo (realized or known), event, price change (>3% vs quarter-start reference),
    level shift (series |13w vs LY| > 30%), other. Weeks beyond the 8-week horizon use the last horizon forecast.
    `fcst` is the selected plan (draft consensus). Forecast weeks are valued at `forecast_price` (the reference price
    used everywhere else) or, if not given, at the as-of week's price. A missing budget or price leaves the gap empty.
    """
    fy = fiscal_year(arr.wm_yr_wk)
    fy_weeks = np.nonzero(fy == fy[min(as_of + 1, arr.W - 1)])[0]
    q_index = np.arange(len(fy_weeks)) // quarter_weeks
    pos_in_fy = int(np.searchsorted(fy_weeks, min(as_of + 1, arr.W - 1)))
    q = q_index[min(pos_in_fy, len(q_index) - 1)]
    qweeks = fy_weeks[q_index == q]
    price_ref = (
        nanmax_rows(arr.price[:, max(0, qweeks[0] - 8) : qweeks[0]], axis=1)
        if qweeks[0] > 0
        else nanmax_rows(arr.price[:, : as_of + 1], axis=1)  # prices after the as-of week are never read
    )
    C = arr.cumsum()
    lvl = np.zeros(arr.n, dtype=bool)
    if as_of - SEASON - 12 >= 0:
        cur = (C[:, as_of + 1] - C[:, as_of - 12]) / 13
        ly = (C[:, as_of + 1 - SEASON] - C[:, as_of - 12 - SEASON]) / 13
        with np.errstate(invalid="ignore", divide="ignore"):
            lvl = np.where(ly > 0, np.abs(cur / ly - 1) > 0.3, False)
    rows = []
    for t in qweeks:
        h = t - as_of
        if t <= as_of:
            plan = arr.y[:, t]
            basis = "actual"
        else:
            plan = fcst[:, min(h, fcst.shape[1]) - 1]
            basis = "forecast"
        # forecast weeks use the origin price carried forward (ADR-004); realized later prices are never read
        origin_price = arr.price[:, as_of] if forecast_price is None else forecast_price
        price = usable(arr.price[:, t] if t <= as_of else origin_price)
        promo = arr.promo[:, t] if t <= as_of else known_promo[:, min(h, known_promo.shape[1]) - 1]
        event = (arr.events[min(t, arr.W - 1)].sum() > 0) if t < arr.W else False
        with np.errstate(invalid="ignore", divide="ignore"):
            pchg = np.abs(price / price_ref - 1) > 0.03
        cause = np.where(
            promo,
            "promo",
            np.where(event, "event", np.where(pchg, "price_change", np.where(lvl, "level_shift", "other"))),
        )
        # units sold in a week without an observed price cannot be valued; zero units need no price
        price = np.where(np.isnan(price) & (plan == 0) & (budget[:, t] == 0), 0.0, price)
        gap_units = plan - budget[:, t]
        rows.append(
            pd.DataFrame(
                {
                    "item_id": arr.keys["item_id"],
                    "state_id": arr.keys["state_id"],
                    "cat_id": arr.keys["cat_id"],
                    "week_idx": t + 1,
                    "basis": basis,
                    "plan_units": plan,
                    "budget_units": budget[:, t],
                    "gap_units": gap_units,
                    "price": price,
                    "gap_usd": gap_units * price,
                    "cause": cause,
                }
            )
        )
    df = pd.concat(rows, ignore_index=True)
    summary = {
        "quarter_weeks_idx": [int(qweeks[0] + 1), int(qweeks[-1] + 1)],
        "weeks_beyond_horizon": int(sum(t - as_of > fcst.shape[1] for t in qweeks)),
        **budget_summary(df),
    }
    return df, summary


def pace(
    dev: BacktestResult,
    arr: WeeklyArrays,
    as_of: int,
    model: str,
    quarter_weeks: int,
    low: float,
    high: float,
    min_weeks: int,
) -> tuple[np.ndarray, np.ndarray]:
    """Season (= fiscal quarter, assumption) to-date actual / lag-1 forecast. Returns (pace, flag)."""
    fy = fiscal_year(arr.wm_yr_wk)
    fy_weeks = np.nonzero(fy == fy[as_of])[0]
    qi = np.arange(len(fy_weeks)) // quarter_weeks
    q = qi[int(np.searchsorted(fy_weeks, as_of))]
    qweeks = fy_weeks[(qi == q)]
    qweeks = qweeks[qweeks <= as_of]
    o_idx = [int(np.nonzero(dev.origins == t - 1)[0][0]) for t in qweeks if (dev.origins == t - 1).any()]
    if len(o_idx) < min_weeks:
        return np.full(arr.n, np.nan), np.zeros(arr.n, dtype=bool)
    a = np.nansum(dev.actual[:, o_idx, 0], axis=1)
    f = np.nansum(dev.forecasts[model][:, o_idx, 0], axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        p = np.where(f > 0, a / f, np.nan)
    return p, np.asarray((p < low) | (p > high))


def drift(
    dev: BacktestResult, arr: WeeklyArrays, as_of: int, model: str, current: int, reference: int, bins: int
) -> dict[str, float]:
    """PSI on scaled weekly errors (performance decay) and on key inputs (units, price ratio, promo share)."""
    scale = np.maximum(np.nanmean(arr.y[:, max(0, as_of - 51) : as_of + 1], axis=1), 1.0)
    err = (dev.actual[:, :, 0] - dev.forecasts[model][:, :, 0]) / scale[:, None]
    realized = dev.origins + 1 <= as_of
    o = np.nonzero(realized)[0]
    cur_o, ref_o = o[-current:], o[:-current][-reference:]
    out = {"psi_errors": psi(err[:, ref_o].ravel(), err[:, cur_o].ravel(), bins)}
    cur_w = slice(as_of - current + 1, as_of + 1)
    ref_w = slice(max(0, as_of - current - reference + 1), as_of - current + 1)
    out["psi_units"] = psi(np.log1p(arr.y[:, ref_w]).ravel(), np.log1p(arr.y[:, cur_w]).ravel(), bins)
    with np.errstate(invalid="ignore", divide="ignore"):
        ref_price = nanmax_rows(arr.price[:, ref_w], axis=1)[:, None]
        out["psi_price_ratio"] = psi(
            (arr.price[:, ref_w] / ref_price).ravel(), (arr.price[:, cur_w] / ref_price).ravel(), bins
        )
    out["promo_share_ref"] = float(arr.promo[:, ref_w].mean())
    out["promo_share_cur"] = float(arr.promo[:, cur_w].mean())
    return out


def planner_decisions_fva(decisions: pd.DataFrame, arr: WeeklyArrays, as_of: int) -> dict[str, Any]:
    """Feedback loop (P10): on weeks now realized, did approved/edited changes beat the forecast they replaced?

    FVA = WAPE(before) - WAPE(after) over decided SKU-weeks with actuals; plus reject rate by cause (threshold tuning).
    """
    if decisions is None or decisions.empty:
        return {"decisions": 0}
    pos = {(r.item_id, r.state_id): i for i, r in enumerate(rows(arr.keys))}
    d = decisions.copy()
    d["i"] = [pos.get((a, b), -1) for a, b in zip(d["item_id"], d["state_id"], strict=True)]
    d = d[(d["i"] >= 0)]
    realized = d[(d["week_idx"] - 1 <= as_of) & (d["week_idx"] - 1 < arr.W)].copy()
    out: dict[str, Any] = {
        "decisions": len(d),
        "reject_rate_by_cause": d.assign(rej=d["decision"] == "Reject")
        .groupby(d["cause"].fillna("unknown"))["rej"]
        .mean()
        .round(3)
        .to_dict(),
    }
    if realized.empty:
        out["realized"] = 0
        return out
    actual = arr.y[realized["i"].to_numpy(), realized["week_idx"].to_numpy() - 1]
    vol = actual.sum()
    if vol <= 0:
        out["realized"] = len(realized)
        return out
    w_before = float(np.abs(actual - realized["before"].to_numpy()).sum() / vol)
    w_after = float(np.abs(actual - realized["after"].to_numpy()).sum() / vol)
    out.update(
        {
            "realized": len(realized),
            "wape_before": w_before,
            "wape_after": w_after,
            "fva_pts": (w_before - w_after) * 100,
        }
    )
    return out
