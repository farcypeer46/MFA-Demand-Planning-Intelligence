"""Phase 2 remediation evaluation tables (eval plan v2.4 14.3, 14.6, 14.7, 14.9-14.11; ADR-021, ADR-023, ADR-024, ADR-027).

Every table is computed on the fixed scored cohort (`res.scored`) with the observed POS target unless a table says
otherwise. Zero denominators print n/a (NaN). Slices with < 50 rows or < 100 units are flagged small-sample.
Track A models only, except the labeled Track B scenario table.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from mfa.config import Config
from mfa.demand_forecasting.backtest import BacktestResult, require_complete
from mfa.demand_forecasting.metrics import interval_summary, mae, mape, ratio, rmse
from mfa.demand_forecasting.tracks import SYNTHETIC_ADVANCE_LABEL, TRACK_A_MODELS, require_primary
from mfa.feature_engineering.arrays import WeeklyArrays

PRIMARY = ["naive", "snaive", "ma8", "ets", "croston", "tsb", "planner_proxy_i0", "lgbm", "champion"]
COMPARISONS = ["snaive_fiscal", "snaive_event"]
CHALLENGER_NAMES = ["lgbm_est", "lgbm_avail", "lgbm_median"]


# --- core metric row ------------------------------------------------------------------------------------------------
def metric_row(a: np.ndarray, f: np.ndarray, ev: Any) -> dict[str, Any]:
    """WAPE, accuracy %, bias, MAE, RMSE, MAPE (zeros excluded), rows, units, small-sample flag."""
    sa = float(np.sum(a))
    err = float(np.sum(np.abs(a - f)))
    w = ratio(err, sa)
    mp, excl = mape(a, f) if a.size else (float("nan"), 0)
    return {
        "rows": int(a.size),
        "units": sa,
        "wape": w,
        "accuracy_pct": float("nan") if np.isnan(w) else max(0.0, 1.0 - w),
        "bias": ratio(float(np.sum(f - a)), sa),
        "mae": mae(a, f),
        "rmse": rmse(a, f),
        "mape": mp,
        "mape_rows_excluded_zero_actual": excl,
        "abs_error_sum": err,
        "small_sample": bool(a.size < ev.small_sample_rows or sa < ev.small_sample_units),
    }


def _broadcast(x: np.ndarray, shape: tuple[int, ...]) -> np.ndarray:
    if x.ndim == 2 and x.shape == shape[:2]:
        return np.broadcast_to(x[:, :, None], shape)
    if x.ndim == 2 and x.shape == shape[1:]:
        return np.broadcast_to(x[None], shape)
    return np.broadcast_to(x, shape)


def slice_masks(res: BacktestResult) -> dict[str, dict[str, np.ndarray]]:
    """Registered views (14.10): dimension -> {level -> mask} on the (n, O, H) grid (before the cohort mask)."""
    shp = res.actual.shape
    out: dict[str, dict[str, np.ndarray]] = {}
    h = np.broadcast_to(np.arange(1, res.H + 1)[None, None, :], shp)
    out["horizon"] = {f"h{k}": h == k for k in range(1, res.H + 1)}
    out["lag"] = {"lag2": h == 2, "lag4": h == 4}
    blk = _broadcast(np.asarray(res.block)[None, :].repeat(shp[0], 0), shp)
    out["block"] = {str(b): blk == b for b in sorted({int(x) for x in res.block[res.window != "warmup"]})}
    for dim, arr in (
        ("pattern", res.pattern),
        ("champion_segment", res.segment),
        ("abc", res.abc),
        ("xyz", res.xyz),
    ):
        if arr is None:
            continue
        a3 = _broadcast(arr, shp)
        out[dim] = {str(v): a3 == v for v in sorted({str(x) for x in np.unique(arr)})}
    abcxyz = _broadcast(np.char.add(res.abc.astype(str), res.xyz.astype(str)), shp)
    out["abc_xyz"] = {v: abcxyz == v for v in sorted(set(np.unique(abcxyz)))}
    keys = res.keys
    for dim, col in (("category", "cat_id"), ("state", "state_id")):
        vals = keys[col].to_numpy().astype(str)
        out[dim] = {v: _broadcast((vals == v)[:, None].repeat(shp[1], 1), shp) for v in sorted(set(vals))}
    seg3 = _broadcast(res.segment, shp)
    out["npi"] = {"npi": seg3 == "npi", "not_npi": seg3 != "npi"}
    for dim, x in (
        ("price_cut_target", res.price_cut_target),
        ("promo_confirmation_proxy_hindsight", res.promo_target),
        ("stockout_target", res.stockout_target),
    ):
        if x is not None:
            out[dim] = {"yes": x.astype(bool), "no": ~x.astype(bool)}
    if res.event_target is not None:
        ev = _broadcast(res.event_target, shp)
        out["event_target"] = {"event": ev, "non_event": ~ev}
        if res.moving_holiday is not None:
            mh = _broadcast(res.moving_holiday, shp)
            out["moving_holiday"] = {"moving_holiday": mh, "other": ~mh}
    if res.high_revenue is not None:
        hr = _broadcast(res.high_revenue, shp)
        out["high_revenue"] = {"top10pct": hr, "rest": ~hr}
    return out


def views_table(
    res: BacktestResult, models: list[str], cfg: Config, target: str = "pos", cohort: np.ndarray | None = None
) -> pd.DataFrame:
    """Overall and every registered view for each model (14.10). target: 'pos' (primary) or 'est' (secondary)."""
    ev = cfg.settings.evaluation
    A = res.actual if target == "pos" else res.actual_est
    if A is None:
        raise ValueError("no secondary target in this result")
    base = res.scored if cohort is None else cohort
    require_complete(res.forecasts, base, models)
    if not np.isfinite(A[base]).all():
        raise ValueError(f"non-finite {target} target on cohort cells")
    rows_: list[dict[str, Any]] = []
    masks = {"overall": {"all": np.ones(res.actual.shape, dtype=bool)}, **slice_masks(res)}
    for dim, levels in masks.items():
        for lvl, m in levels.items():
            mm = base & m
            for model in models:
                rows_.append(
                    {
                        "dimension": dim,
                        "level": lvl,
                        "model": model,
                        "target": target,
                        **metric_row(A[mm], res.forecasts[model][mm], ev),
                    }
                )
    return pd.DataFrame(rows_)


# --- cohort accounting (14.3) ---------------------------------------------------------------------------------------
def cohort_reconciliation(res: BacktestResult, dev_end: int) -> pd.DataFrame:
    """Potential -> eligible cell counts for the dev window, step by step."""
    dev = res.window == "dev"
    n, H = res.actual.shape[0], res.H
    O = int(dev.sum())
    tgt = res.target_positions()[dev]
    after = tgt > dev_end
    elig = res.eligible[:, dev, :] if res.eligible is not None else np.isfinite(res.actual[:, dev, :])
    in_range = np.broadcast_to(~after[None], elig.shape)
    rows_ = [
        ("potential cells (32 origins x series x 8 horizons)", O * n * H),
        ("target after the development cutoff", int(after.sum()) * n),
        ("target <= cutoff", int(in_range.sum())),
        ("... not eligible (not on sale, or before launch)", int((in_range & ~elig).sum())),
        ("scored cohort (eligible, target <= cutoff)", int(res.scored.sum())),
    ]
    return pd.DataFrame(rows_, columns=["step", "cells"])


# --- RMSSE / MASE (14.10) -------------------------------------------------------------------------------------------
def scaled_errors(
    res: BacktestResult, arr: WeeklyArrays, models: list[str], first_dev_origin: int
) -> pd.DataFrame:
    """Series RMSSE and MASE per model: each cell scaled by its own origin's naive one-step scale from the post-launch
    POS history up to the origin; weighted by trailing-52-week observed revenue at the first dev origin, and the
    unweighted median. Zero-scale series are excluded and counted."""
    y = np.nan_to_num(arr.y_raw)
    n = arr.n
    d = np.diff(y, axis=1)  # d[:, t-1] = y_t - y_{t-1}
    launch = arr.launch
    W = y.shape[1]
    t_idx = np.arange(1, W)
    valid = t_idx[None, :] > launch[:, None]  # both weeks on or after launch
    sq = np.where(valid, d**2, 0.0).cumsum(axis=1)
    ab = np.where(valid, np.abs(d), 0.0).cumsum(axis=1)
    cnt = valid.cumsum(axis=1)
    O = len(res.origins)
    msd = np.full((n, O), np.nan)
    mad = np.full((n, O), np.nan)
    for o, T in enumerate(res.origins):
        c = cnt[:, T - 1]
        with np.errstate(invalid="ignore", divide="ignore"):
            msd[:, o] = np.where(c > 0, sq[:, T - 1] / c, np.nan)
            mad[:, o] = np.where(c > 0, ab[:, T - 1] / c, np.nan)
    T0 = int(first_dev_origin)
    a0 = arr.at(T0)
    lo = max(0, T0 - 51)
    rev = (
        np.nansum(a0.revenue[:, lo : T0 + 1], axis=1)
        if a0.revenue.size
        else np.nansum(
            np.nan_to_num(a0.y_raw[:, lo : T0 + 1]) * np.nan_to_num(a0.price[:, lo : T0 + 1]), axis=1
        )
    )
    m = res.scored
    rows_ = []
    for model in models:
        e = res.actual - res.forecasts[model]
        s2 = np.where(m, e**2 / msd[:, :, None], np.nan)
        s1 = np.where(m, np.abs(e) / mad[:, :, None], np.nan)
        zero_scale = m & ~(np.isfinite(s2) & np.isfinite(s1))
        series_zero = zero_scale.any(axis=(1, 2))
        has = m.any(axis=(1, 2)) & ~series_zero
        with np.errstate(invalid="ignore"):
            rmsse_s = np.sqrt(np.nanmean(np.where(zero_scale, np.nan, s2).reshape(n, -1), axis=1))
            mase_s = np.nanmean(np.where(zero_scale, np.nan, s1).reshape(n, -1), axis=1)
        w = rev[has]
        rows_.append(
            {
                "model": model,
                "series_used": int(has.sum()),
                "series_excluded_zero_scale": int((m.any(axis=(1, 2)) & series_zero).sum()),
                "rmsse_revenue_weighted": ratio(float(np.sum(rmsse_s[has] * w)), float(np.sum(w))),
                "rmsse_median": float(np.median(rmsse_s[has])) if has.any() else float("nan"),
                "mase_revenue_weighted": ratio(float(np.sum(mase_s[has] * w)), float(np.sum(w))),
                "mase_median": float(np.median(mase_s[has])) if has.any() else float("nan"),
            }
        )
    return pd.DataFrame(rows_)


# --- pass criteria and challenger rule (14.6) -----------------------------------------------------------------------
def _wape(a: np.ndarray, f: np.ndarray) -> float:
    return ratio(float(np.abs(a - f).sum()), float(a.sum()))


def _bias(a: np.ndarray, f: np.ndarray) -> float:
    return ratio(float((f - a).sum()), float(a.sum()))


def block_wapes(res: BacktestResult, model: str, cohort: np.ndarray) -> dict[int, float]:
    out = {}
    for b in sorted({int(x) for x in res.block[res.window == "dev"]}):
        m = cohort & (res.block == b)[None, :, None]
        out[b] = _wape(res.actual[m], res.forecasts[model][m])
    return out


def pass_criteria(res: BacktestResult, cfg: Config) -> dict[str, Any]:
    """Registered forecasting pass criteria (14.6; unchanged), Track A, POS, dev window."""
    ev = cfg.settings.evaluation
    m = res.scored
    require_complete(res.forecasts, m, ["champion", "snaive", "planner_proxy_i0"])
    a = res.actual[m]
    w = {k: _wape(a, res.forecasts[k][m]) for k in ("champion", "snaive", "planner_proxy_i0")}
    bc, bs = block_wapes(res, "champion", m), block_wapes(res, "snaive", m)
    won = sum(bc[b] < bs[b] for b in bc)
    cov = float(np.mean((a >= res.p10["champion"][m]) & (a <= res.p90["champion"][m])))
    bias = _bias(a, res.forecasts["champion"][m])
    c1, c2, c3 = w["champion"] < w["snaive"], w["champion"] < w["planner_proxy_i0"], won >= ev.min_blocks_won
    return {
        "champion_wape": w["champion"],
        "snaive_wape": w["snaive"],
        "planner_proxy_i0_wape": w["planner_proxy_i0"],
        "criterion_1_beats_snaive": bool(c1),
        "criterion_2_beats_planner_proxy_i0": bool(c2),
        "blocks_won_vs_snaive": int(won),
        "blocks": len(bc),
        "criterion_3_majority_of_blocks": bool(c3),
        "block_wape_champion": bc,
        "block_wape_snaive": bs,
        "coverage_champion_interval": cov,
        "coverage_target": ev.coverage_target,
        "coverage_tolerance": ev.coverage_tolerance,
        "criterion_4_coverage_reported_in_band": bool(abs(cov - ev.coverage_target) <= ev.coverage_tolerance),
        "bias_champion": bias,
        "criterion_5_abs_bias_reported_within_target": bool(abs(bias) <= ev.bias_target),
        "PASS_registered_criteria_1_to_3": bool(c1 and c2 and c3),
        "note": "criteria 4 and 5 are reported targets, not pass conditions (v1 and v2.3 section 13, preserved)",
    }


def series_bootstrap_diff(
    res: BacktestResult, base: str, other: str, cohort: np.ndarray, draws: int, seed: int
) -> np.ndarray:
    """Paired whole-series bootstrap draws of WAPE(base) - WAPE(other) in percentage points (pooled ratios)."""
    a = np.where(cohort, res.actual, 0.0)
    eb = np.where(cohort, np.abs(res.actual - res.forecasts[base]), 0.0).sum(axis=(1, 2))
    eo = np.where(cohort, np.abs(res.actual - res.forecasts[other]), 0.0).sum(axis=(1, 2))
    sa = a.sum(axis=(1, 2))
    rng = np.random.default_rng(seed)
    n = len(sa)
    out = np.empty(draws)
    for k in range(draws):
        w = np.bincount(rng.integers(0, n, n), minlength=n)
        den = float(w @ sa)
        out[k] = 100 * (w @ eb - w @ eo) / den if den > 0 else np.nan  # zero-unit draw: undefined, counted
    return out


def challenger_rule(res: BacktestResult, challenger: str, cfg: Config) -> dict[str, Any]:
    """Champion replacement criteria (14.6, section 4.2): all five must hold. Eligibility only (reviewer decides)."""
    require_primary([challenger])
    ev = cfg.settings.evaluation
    m = res.scored
    require_complete(res.forecasts, m, ["champion", challenger])
    a = res.actual[m]
    fc, fx = res.forecasts["champion"][m], res.forecasts[challenger][m]
    wc, wx = _wape(a, fc), _wape(a, fx)
    bc_, bx_ = _bias(a, fc), _bias(a, fx)
    seg_rows = []
    worse = []
    if res.pattern is None:
        raise ValueError("challenger rule needs the demand pattern at each origin")
    pat = _broadcast(res.pattern, res.actual.shape)
    for sgm in sorted({str(x) for x in np.unique(res.pattern)}):
        mm = m & (pat == sgm)
        rows_, units = int(mm.sum()), float(res.actual[mm].sum())
        applicable = rows_ >= ev.applicable_segment_rows and units >= ev.applicable_segment_units
        d = (
            100
            * (
                _wape(res.actual[mm], res.forecasts[challenger][mm])
                - _wape(res.actual[mm], res.forecasts["champion"][mm])
            )
            if units > 0
            else float("nan")
        )
        seg_rows.append(
            {
                "segment": sgm,
                "rows": rows_,
                "units": units,
                "applicable": applicable,
                "challenger_minus_champion_pp": d,
            }
        )
        if applicable and d > ev.segment_tolerance_pts:
            worse.append(sgm)
    bxw, bcw = block_wapes(res, challenger, m), block_wapes(res, "champion", m)
    won = sum(bxw[b] < bcw[b] for b in bxw)
    boot = series_bootstrap_diff(res, "champion", challenger, m, ev.bootstrap_draws, ev.bootstrap_seed)
    lo, hi = np.percentile(boot, [2.5, 97.5])
    c = {
        "1_lower_wape": wx < wc,
        "2_lower_abs_bias": abs(bx_) < abs(bc_),
        "3_no_applicable_segment_worse_by_more_than_2pts": not worse,
        "4_wins_majority_of_blocks": won >= ev.min_blocks_won,
        "5_bootstrap_ci_above_zero": bool(lo > 0),
    }
    return {
        "challenger": challenger,
        "wape_champion": wc,
        "wape_challenger": wx,
        "bias_champion": bc_,
        "bias_challenger": bx_,
        "blocks_won": int(won),
        "block_wape_challenger": bxw,
        "segments_worse": worse,
        "bootstrap_ci_pp_champion_minus_challenger": [float(lo), float(hi)],
        "criteria": c,
        "ELIGIBLE_for_replacement": bool(all(c.values())),
        "segments": seg_rows,
        "note": "eligibility only; promotion is a reviewer decision",
    }


# --- uncertainty (14.11) ----------------------------------------------------------------------------------------------
def _totals(
    res: BacktestResult, model: str, cohort: np.ndarray, origins_idx: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    e = np.where(cohort, np.abs(res.actual - res.forecasts[model]), 0.0)[:, origins_idx, :].sum(axis=2)
    a = np.where(cohort, res.actual, 0.0)[:, origins_idx, :].sum(axis=2)
    return e, a


def bootstrap_family(res: BacktestResult, comparisons: list[tuple[str, str]], cfg: Config) -> pd.DataFrame:
    """Registered series bootstrap plus calendar-time block and two-way sensitivities, with Bonferroni 99% intervals.

    Statistic: WAPE(base) - WAPE(other) in pp (positive favors `other`) and relative to WAPE(base)."""
    ev = cfg.settings.evaluation
    m = res.scored
    dev_idx = np.nonzero(res.window == "dev")[0]
    O = len(dev_idx)
    L = ev.block_length
    rows_ = []
    alpha_b = 0.05 / ev.family_size
    for base, other in comparisons:
        require_primary([base, other])
        eb, sa = _totals(res, base, m, dev_idx)
        eo, _ = _totals(res, other, m, dev_idx)
        n = eb.shape[0]
        point = 100 * (eb.sum() - eo.sum()) / sa.sum()
        base_w = 100 * eb.sum() / sa.sum()
        draws: dict[str, np.ndarray] = {}
        for kind in ("series", "time_block", "two_way"):
            rng = np.random.default_rng(ev.bootstrap_seed)
            out = np.empty(ev.bootstrap_draws)
            for k in range(ev.bootstrap_draws):
                ws = (
                    np.bincount(rng.integers(0, n, n), minlength=n).astype(float)
                    if kind in ("series", "two_way")
                    else np.ones(n)
                )
                if kind in ("time_block", "two_way"):
                    starts = rng.integers(0, O, int(np.ceil(O / L)))
                    idx = (starts[:, None] + np.arange(L)[None, :]).ravel()[:O] % O
                    wo = np.bincount(idx, minlength=O).astype(float)
                else:
                    wo = np.ones(O)
                out[k] = 100 * (ws @ (eb - eo) @ wo) / (ws @ sa @ wo)
            draws[kind] = out
        row: dict[str, Any] = {
            "base": base,
            "other": other,
            "point_pp": point,
            "point_relative": point / base_w if base_w else float("nan"),
            "base_wape_pct": base_w,
        }
        for kind, d in draws.items():
            lo95, hi95 = np.percentile(d, [2.5, 97.5])
            lo99, hi99 = np.percentile(d, [100 * alpha_b / 2, 100 * (1 - alpha_b / 2)])
            row.update(
                {
                    f"{kind}_ci95_lo": lo95,
                    f"{kind}_ci95_hi": hi95,
                    f"{kind}_bonferroni_lo": lo99,
                    f"{kind}_bonferroni_hi": hi99,
                }
            )
        row["robust_superiority"] = bool(
            row["series_ci95_lo"] > 0 and row["time_block_ci95_lo"] > 0 and row["series_bonferroni_lo"] > 0
        )
        rows_.append(row)
    return pd.DataFrame(rows_)


# --- intervals (14.7) -----------------------------------------------------------------------------------------------
def interval_table(res: BacktestResult, models: list[str], alpha: float = 0.2) -> pd.DataFrame:
    """Interval metrics overall, by horizon and by champion segment, for calibrated and raw bounds."""
    m = res.scored
    rows_ = []
    seg3 = _broadcast(res.segment, res.actual.shape)
    h3 = np.broadcast_to(np.arange(1, res.H + 1)[None, None, :], res.actual.shape)
    for model in models:
        for kind, lo_d, hi_d in (("calibrated", res.p10, res.p90), ("raw", res.raw_p10, res.raw_p90)):
            if model not in lo_d:
                continue
            lo, hi = lo_d[model], hi_d[model]
            groups = [("overall", "all", m)]
            groups += [("horizon", f"h{k}", m & (h3 == k)) for k in range(1, res.H + 1)]
            groups += [
                ("champion_segment", str(s), m & (seg3 == s))
                for s in sorted({str(x) for x in np.unique(res.segment)})
            ]
            for dim, lvl, mm in groups:
                s = interval_summary(res.actual[mm], lo[mm], hi[mm], res.forecasts[model][mm], alpha)
                crossed = res.crossed.get(model)
                rows_.append(
                    {
                        "model": model,
                        "bounds": kind,
                        "dimension": dim,
                        "level": lvl,
                        **s,
                        "crossed_collapsed_share": float(crossed[mm].mean())
                        if (kind == "calibrated" and crossed is not None and mm.any())
                        else float("nan"),
                    }
                )
    return pd.DataFrame(rows_)


# --- NPI benchmark (14.9) -------------------------------------------------------------------------------------------
def npi_table(res: BacktestResult, cfg: Config) -> dict[str, Any]:
    ev = cfg.settings.evaluation
    nc = cfg.settings.forecast.npi_analogue
    seg3 = _broadcast(res.segment, res.actual.shape)
    m = res.scored & (seg3 == "npi")
    require_complete(res.forecasts, m, ["npi_analogue", "champion", "naive"])
    a = res.actual[m]
    series = int(m.any(axis=(1, 2)).sum())
    out: dict[str, Any] = {"series": series, "cells": int(m.sum()), "units": float(a.sum())}
    for k in ("npi_analogue", "champion", "naive"):
        out[f"wape_{k}"] = _wape(a, res.forecasts[k][m])
        out[f"bias_{k}"] = _bias(a, res.forecasts[k][m])
    for other in ("champion", "naive"):
        d = series_bootstrap_diff(res, other, "npi_analogue", m, ev.bootstrap_draws, ev.bootstrap_seed)
        out[f"ci95_pp_{other}_minus_npi_analogue"] = [float(x) for x in np.nanpercentile(d, [2.5, 97.5])]
        out[f"bootstrap_undefined_draws_{other}"] = int(np.isnan(d).sum())
    out["adequate"] = bool(series >= nc.min_series_adequate and out["cells"] >= nc.min_cells_adequate)
    out["status"] = (
        "evaluated (adequate sample)"
        if out["adequate"]
        else "EXPLORATORY: sample below 30 series or 1,000 cells"
    )
    return out


# --- FVA, Track B, concentration, failures --------------------------------------------------------------------------
def fva_rows(res: BacktestResult, steps: list[tuple[str, str]], cohort: np.ndarray) -> pd.DataFrame:
    a = res.actual[cohort]
    rows_ = []
    for prev, nxt in steps:
        require_primary([prev, nxt])
        wp, wn = _wape(a, res.forecasts[prev][cohort]), _wape(a, res.forecasts[nxt][cohort])
        rows_.append({"from": prev, "to": nxt, "wape_from": wp, "wape_to": wn, "fva_pp": 100 * (wp - wn)})
    return pd.DataFrame(rows_)


def track_b_table(res: BacktestResult, cfg: Config) -> pd.DataFrame:
    """Track B scenario rows (SYNTHETIC ADVANCE INFORMATION), labeled on every row; never pass/fail or selection."""
    ev = cfg.settings.evaluation
    m = res.scored
    rows_ = []
    for model in (
        "champion",
        "planner_proxy",
        "champion_signal_ml",
        "champion_signal",
        "champion_calendar",
        "lgbm_signal",
        "lgbm_promo_baseline",
    ):
        if model not in res.forecasts:
            continue
        for lvl, mm in (("all", m), ("signal_week", m & res.known_promo)):
            rows_.append(
                {"model": model, "level": lvl, **metric_row(res.actual[mm], res.forecasts[model][mm], ev)}
            )
    return pd.DataFrame(rows_).assign(track="B_synthetic_scenario", information_label=SYNTHETIC_ADVANCE_LABEL)


def concentration(res: BacktestResult) -> dict[str, Any]:
    """Label-volume concentration (weighting review, exploratory D)."""
    m = res.scored
    s = np.where(m, res.actual, 0.0).sum(axis=(1, 2))
    order = np.sort(s)[::-1]
    tot = float(order.sum())
    n = len(order)
    return {
        f"top_{int(p * 100)}pct_series_share_of_units": float(
            order[: max(1, int(np.ceil(p * n)))].sum() / tot
        )
        for p in (0.01, 0.05, 0.10, 0.20)
    } | {"series": n}


def where_it_fails(
    res: BacktestResult, model: str, cfg: Config, top: int = 15
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Worst series by absolute error (units) and worst applicable slices by WAPE, generated from results."""
    m = res.scored
    e = np.where(m, np.abs(res.actual - res.forecasts[model]), 0.0).sum(axis=(1, 2))
    a = np.where(m, res.actual, 0.0).sum(axis=(1, 2))
    df = res.keys.assign(abs_error=e, units=a, wape=np.where(a > 0, e / np.where(a > 0, a, 1), np.nan))
    worst_series = df.sort_values("abs_error", ascending=False).head(top)
    v = views_table(res, [model], cfg)
    worst = (
        v[(v["dimension"] != "overall") & ~v["small_sample"]].sort_values("wape", ascending=False).head(top)
    )
    return worst_series, worst


def track_a_models(res: BacktestResult) -> list[str]:
    return [m for m in PRIMARY + COMPARISONS + CHALLENGER_NAMES if m in res.forecasts and m in TRACK_A_MODELS]
