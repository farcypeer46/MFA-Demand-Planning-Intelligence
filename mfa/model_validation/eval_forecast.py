"""Forecast evaluation tables from a BacktestResult (pre-registered in docs/MFA_Evaluation_Plan_PreRegistered.md).

Two tracks (ADR-019, evaluation plan v2.3): Track A tables (overall, lag, slice, block, FVA, pass bars) hold I0 models
only and are the primary evidence. Track B tables (`*_track_b`, signal tables) hold the SYNTHETIC promotion scenarios
and carry the SYNTHETIC ADVANCE INFORMATION label on every row."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from mfa.demand_forecasting.backtest import BacktestResult
from mfa.demand_forecasting.metrics import coverage, fva, pinball, summarize, wape
from mfa.demand_forecasting.tracks import TRACK_A_MODELS, TRACK_B_MODELS, label_track_b, require_primary

TRACKS = {"A": TRACK_A_MODELS, "B": TRACK_B_MODELS}


def _models(res: BacktestResult, track: str = "A") -> list[str]:
    return [m for m in TRACKS[track] if m in res.forecasts]


def overall_table(res: BacktestResult, mask: np.ndarray | None = None, track: str = "A") -> pd.DataFrame:
    """Pooled h1-8 metrics per model on scored rows (optionally intersected with `mask`), for one track's models.
    Track B rows carry the SYNTHETIC label."""
    m = res.scored if mask is None else res.scored & mask
    a = res.actual[m]
    rows = []
    for model in _models(res, track):
        f = res.forecasts[model][m]
        row: dict[str, Any] = {"model": model, **summarize(a, f).as_dict()}
        if model in res.p10:
            row["coverage_p10_p90"] = coverage(a, res.p10[model][m], res.p90[model][m])
            row["pinball_p10"] = pinball(a, res.p10[model][m], 0.1)
            row["pinball_p90"] = pinball(a, res.p90[model][m], 0.9)
        rows.append(row)
    out = pd.DataFrame(rows)
    return label_track_b(out) if track == "B" else out


def by_lag(res: BacktestResult, lags: list[int], models: list[str]) -> pd.DataFrame:
    """WAPE / accuracy / bias at each reported lag."""
    rows = []
    for h in lags:
        m = res.scored[:, :, h - 1]
        a = res.actual[:, :, h - 1][m]
        for model in models:
            f = res.forecasts[model][:, :, h - 1][m]
            rows.append({"lag": h, "model": model, **summarize(a, f).as_dict()})
    return pd.DataFrame(rows)


PROMO_SLICE, SIGNAL_SLICE = "promo_week", "signal_week"
SLICE_CONCEPT = {  # OS-7: every promotion slice states the concept that defines it
    PROMO_SLICE: "episodes-v2 store-level cut not known to be a markdown at the data end (hindsight; scoring only)",
    SIGNAL_SLICE: "promo_planned: SYNTHETIC calendar or email record known at the origin",
}


def by_slice(res: BacktestResult, models: list[str], signal_slice: bool = False) -> pd.DataFrame:
    """Metrics by demand pattern/NPI, ABC, XYZ, category, state and promo vs. non-promo weeks. The signal-week slice is
    defined by SYNTHETIC records, so it exists only in the Track B view (`signal_slice=True`, labeled)."""
    shape = res.scored.shape
    slices: dict[str, np.ndarray] = {
        "segment": np.broadcast_to(res.segment[:, :, None], shape),
        "abc": np.broadcast_to(res.abc[:, :, None], shape),
        "xyz": np.broadcast_to(res.xyz[:, :, None], shape),
        "category": np.broadcast_to(res.keys["cat_id"].to_numpy()[:, None, None], shape),
        "state": np.broadcast_to(res.keys["state_id"].to_numpy()[:, None, None], shape),
        # OS-7: each promotion slice names its concept
        PROMO_SLICE: np.where(res.promo_target, "promo", "non-promo"),
    }
    if signal_slice:
        slices[SIGNAL_SLICE] = np.where(res.known_promo, "verified signal", "no signal")
    rows = []
    for dim, labels in slices.items():
        for val in sorted(set(labels[res.scored].tolist())):
            m = res.scored & (labels == val)
            a = res.actual[m]
            for model in models:
                rows.append(
                    {
                        "dimension": dim,
                        "value": val,
                        "model": model,
                        **summarize(a, res.forecasts[model][m]).as_dict(),
                        "concept": SLICE_CONCEPT.get(dim, ""),
                    }
                )
    out = pd.DataFrame(rows)
    return label_track_b(out) if signal_slice else out


def by_block(res: BacktestResult, models: list[str]) -> pd.DataFrame:
    """WAPE per retrain block (stability check: champion must win >= 3 of 4 blocks vs seasonal naive)."""
    rows = []
    for b in sorted(set(res.block[res.window != "warmup"].tolist())):
        m = res.scored & (res.block == b)[None, :, None]
        a = res.actual[m]
        for model in models:
            rows.append(
                {"block_start_week_idx": int(b) + 1, "model": model, "wape": wape(a, res.forecasts[model][m])}
            )
    return pd.DataFrame(rows)


def fva_table(res: BacktestResult) -> pd.DataFrame:
    """Track A FVA (headline): statistical champion vs seasonal naive, then vs every I0 baseline (ADR-019)."""
    m = res.scored
    a = res.actual[m]
    w = {k: wape(a, res.forecasts[k][m]) for k in _models(res, "A")}
    rows = [
        {
            "step": "statistical champion vs seasonal naive",
            "from": "snaive",
            "to": "champion",
            "fva_wape_pts": fva(w["snaive"], w["champion"]) * 100,
        },
    ]
    for base in ("naive", "snaive", "ma8", "ets", "croston", "tsb", "planner_proxy_i0"):
        if base in w:
            rows.append(
                {
                    "step": f"champion vs {base}",
                    "from": base,
                    "to": "champion",
                    "fva_wape_pts": fva(w[base], w["champion"]) * 100,
                }
            )
    return pd.DataFrame(rows)


def fva_table_track_b(res: BacktestResult) -> pd.DataFrame:
    """Track B scenario FVA (labeled): what SYNTHETIC calendar and email records would add on top of the statistical
    champion, the rejected ML uplift, and the historical planner proxy. Never a pass bar or headline figure."""
    m = res.scored
    a = res.actual[m]
    w = {k: wape(a, res.forecasts[k][m]) for k in ("champion", *_models(res, "B"))}
    rows = []
    if "champion_signal" in w and "champion_calendar" in w:  # promo sources split (ADR-010, dev window)
        rows += [
            {
                "step": "+ retailer promo calendar (structured feed, no AI)",
                "from": "champion",
                "to": "champion_calendar",
                "fva_wape_pts": fva(w["champion"], w["champion_calendar"]) * 100,
            },
            {
                "step": "+ account-team emails read by the AI, reconciled with the calendar",
                "from": "champion_calendar",
                "to": "champion_signal",
                "fva_wape_pts": fva(w["champion_calendar"], w["champion_signal"]) * 100,
            },
        ]
    if "champion_signal" in w:
        rows.append(
            {
                "step": "+ signals (all promo sources)",
                "from": "champion",
                "to": "champion_signal",
                "fva_wape_pts": fva(w["champion"], w["champion_signal"]) * 100,
            }
        )
    if "champion_signal_ml" in w:
        rows.append(
            {
                "step": "+ signals, ML-learned uplift (rejected, A25; for comparison)",
                "from": "champion",
                "to": "champion_signal_ml",
                "fva_wape_pts": fva(w["champion"], w["champion_signal_ml"]) * 100,
            }
        )
    if "champion_signal" in w and "planner_proxy" in w:
        rows.append(
            {
                "step": "champion_signal vs planner_proxy (historical definition, synthetic uplift)",
                "from": "planner_proxy",
                "to": "champion_signal",
                "fva_wape_pts": fva(w["planner_proxy"], w["champion_signal"]) * 100,
            }
        )
    cols = ["step", "from", "to", "fva_wape_pts"]
    return label_track_b(pd.DataFrame(rows, columns=cols))


def where_it_fails(res: BacktestResult, model: str, top: int = 10) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Worst slices and worst series by share of total absolute error (generated, not hand-picked)."""
    m = res.scored
    err = np.where(m, np.abs(res.actual - res.forecasts[model]), 0.0)
    vol = np.where(m, res.actual, 0.0)
    total = err.sum()
    per_series = pd.DataFrame(
        {
            "item_id": res.keys["item_id"],
            "state_id": res.keys["state_id"],
            "cat_id": res.keys["cat_id"],
            "abs_error": err.sum(axis=(1, 2)),
            "volume": vol.sum(axis=(1, 2)),
        }
    )
    per_series["error_share"] = per_series["abs_error"] / total if total > 0 else 0.0
    per_series["wape"] = per_series["abs_error"] / per_series["volume"].replace(0, np.nan)
    worst_series = per_series.sort_values("abs_error", ascending=False).head(top)
    sl = by_slice(res, [model])
    worst_slices = sl[sl["rows"] >= 50].sort_values("wape", ascending=False).head(top)
    return worst_series.reset_index(drop=True), worst_slices.reset_index(drop=True)


def pass_bars(res: BacktestResult) -> dict[str, Any]:
    """Evaluate the pre-registered forecast pass bars on Track A only (ADR-019): statistical champion vs seasonal naive
    and vs the origin-safe planner proxy (planner_proxy_i0). Thresholds are unchanged."""
    m = res.scored
    a = res.actual[m]
    final = "champion"
    compared = ("snaive", "planner_proxy_i0", final)
    require_primary(compared)
    missing = [k for k in compared if k not in res.forecasts]
    if missing:
        raise KeyError(f"backtest result lacks {missing}; it predates ADR-019, re-run the backtest")
    w = {k: wape(a, res.forecasts[k][m]) for k in compared}
    blk = by_block(res, ["snaive", final])
    wins = 0
    nblocks = 0
    for _, g in blk.groupby("block_start_week_idx"):
        d = g.set_index("model")["wape"]
        nblocks += 1
        wins += int(d[final] < d["snaive"])
    cov = coverage(a, res.p10[final][m], res.p90[final][m])
    return {
        "champion_wape": w[final],
        "snaive_wape": w["snaive"],
        "planner_proxy_i0_wape": w["planner_proxy_i0"],
        "beats_snaive": w[final] < w["snaive"],
        "beats_planner_proxy_i0": w[final] < w["planner_proxy_i0"],
        "blocks_won_vs_snaive": wins,
        "blocks": nblocks,
        "stable": wins >= max(1, int(np.ceil(0.75 * nblocks))),
        "coverage_p10_p90": cov,
        "coverage_in_target": abs(cov - 0.80) <= 0.05,
        "champion_bias": float(np.sum(res.forecasts[final][m] - a) / np.sum(a)),
        "track": "A_I0_primary",
        "PASS": bool(
            w[final] < w["snaive"]
            and w[final] < w["planner_proxy_i0"]
            and wins >= max(1, int(np.ceil(0.75 * nblocks)))
        ),
    }


def signal_lift_table(res: BacktestResult) -> pd.DataFrame:
    """Per retrain block, how forecasts compare with actuals on SKU-weeks a verified promo signal covered (A25).

    Rows use every realized signal week (warm-up blocks included, since they feed the lift). The last row pools the
    scored (dev or test) signal weeks.
    """
    realized = res.known_promo & np.isfinite(res.actual) & np.isfinite(res.price_target)
    groups = [
        (str(int(b) + 1), realized & (res.block == b)[None, :, None]) for b in sorted(set(res.block.tolist()))
    ]
    groups.append(("all scored", res.scored & res.known_promo))
    out = []
    for label, m in groups:
        if not m.any():
            continue
        a = res.actual[m]
        stat = res.forecasts["champion"][m]
        row: dict[str, object] = {
            "block_start_week_idx": label,
            "signal_cells": int(m.sum()),
            "actual_units": float(a.sum()),
            "statistical_units": float(stat.sum()),
            "ml_uplift_units": float(res.forecasts["champion_signal_ml"][m].sum())
            if "champion_signal_ml" in res.forecasts
            else np.nan,
            "calibrated_units": float(res.forecasts["champion_signal"][m].sum()),
            "actual_over_statistical": float(a.sum() / stat.sum()) if stat.sum() > 0 else np.nan,
            "mean_lift_applied": float(res.signal_lift[m].mean()) if res.signal_lift is not None else np.nan,
        }
        out.append(row)
    return label_track_b(pd.DataFrame(out))


def signal_hindsight_table(
    res: BacktestResult, multipliers: tuple[float, ...] = (0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2)
) -> pd.DataFrame:
    """Ceiling check, not a model: WAPE on scored signal weeks if the statistical forecast were scaled by one
    multiplier chosen with hindsight. Shows how much a perfect, constant lift could have gained."""
    m = res.scored & res.known_promo
    if not m.any():
        return label_track_b(pd.DataFrame(columns=["multiplier", "wape"]))
    a, f = res.actual[m], res.forecasts["champion"][m]
    return label_track_b(pd.DataFrame([{"multiplier": k, "wape": wape(a, k * f)} for k in multipliers]))


def signal_by_segment_table(
    res: BacktestResult, models: tuple[str, ...] = ("champion", "champion_signal_ml", "champion_signal")
) -> pd.DataFrame:
    """WAPE and bias on scored signal weeks by demand pattern, so a pooled gain cannot hide a segment that gets worse."""
    seg = np.broadcast_to(res.segment[:, :, None], res.scored.shape)
    out = []
    for sgm in sorted(set(res.segment.ravel().tolist())):
        m = res.scored & res.known_promo & (seg == sgm)
        if not m.any():
            continue
        a = res.actual[m]
        row: dict[str, object] = {
            "segment": sgm,
            "signal_cells": int(m.sum()),
            "actual_units": float(a.sum()),
        }
        for k in models:
            if k in res.forecasts:
                row[f"wape_{k}"] = wape(a, res.forecasts[k][m])
                row[f"bias_{k}"] = float((res.forecasts[k][m] - a).sum() / a.sum()) if a.sum() > 0 else np.nan
        out.append(row)
    return label_track_b(pd.DataFrame(out))
