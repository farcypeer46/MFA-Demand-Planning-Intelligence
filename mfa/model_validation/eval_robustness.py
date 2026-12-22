"""Robustness checks a skeptical reviewer asks for (Gate 6). All computed from saved results; no model is refit.

- Accuracy against raw sold units, not only stockout-corrected demand (the target is partly our own imputation).
- Paired bootstrap over series for WAPE gaps between models (is +1.5 points over ETS real or noise?).
- An aggregated S&OP view: 4-week buckets at category x state, next to the decision-level number.
- Paired bootstrap for Root-Cause Agent vs rule baseline on the same cases (35 cases is a small sample).
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from mfa.demand_forecasting.backtest import BacktestResult
from mfa.demand_forecasting.tracks import require_primary

# Track A (I0) only: robustness and significance views are primary evidence (ADR-019)
KEY_MODELS = ("champion", "ets", "naive", "ma8", "snaive", "planner_proxy_i0")


def _wape(a: np.ndarray, f: np.ndarray) -> float:
    s = np.abs(a).sum()
    return float(np.abs(a - f).sum() / s) if s > 0 else float("nan")


def raw_units_table(res: BacktestResult, models: tuple[str, ...] = KEY_MODELS) -> pd.DataFrame:
    """WAPE and bias against stockout-corrected demand (the training target) and against raw sold units."""
    m = res.scored & np.isfinite(res.actual_raw)
    a, r = res.actual[m], res.actual_raw[m]
    out = []
    for k in models:
        if k not in res.forecasts:
            continue
        f = res.forecasts[k][m]
        out.append(
            {
                "model": k,
                "wape_vs_demand": _wape(a, f),
                "wape_vs_raw_units": _wape(r, f),
                "bias_vs_demand": float((f - a).sum() / a.sum()),
                "bias_vs_raw_units": float((f - r).sum() / r.sum()),
            }
        )
    return pd.DataFrame(out)


def paired_bootstrap(
    res: BacktestResult, better: str, base: str, n_boot: int = 1000, seed: int = 0
) -> dict[str, Any]:
    """WAPE(base) - WAPE(better) in points, resampling whole series with replacement (keeps each series' weeks
    together, so autocorrelation does not shrink the interval). Positive = `better` really is better.
    A significance comparison is primary evidence, so both models must be Track A (I0) models (ADR-019)."""
    require_primary((better, base))
    m = res.scored
    a = np.where(m, res.actual, 0.0)
    e_b = np.where(m, np.abs(res.actual - res.forecasts[better]), 0.0)
    e_0 = np.where(m, np.abs(res.actual - res.forecasts[base]), 0.0)
    A, EB, E0 = a.sum(axis=(1, 2)), np.nansum(e_b, axis=(1, 2)), np.nansum(e_0, axis=(1, 2))
    rng = np.random.default_rng(seed)
    n = len(A)
    idx = rng.integers(0, n, size=(n_boot, n))
    diffs = (E0[idx].sum(axis=1) - EB[idx].sum(axis=1)) / A[idx].sum(axis=1) * 100
    point = (E0.sum() - EB.sum()) / A.sum() * 100
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    return {
        "better": better,
        "base": base,
        "gap_pts": float(point),
        "ci95_low": float(lo),
        "ci95_high": float(hi),
        "share_boot_better": float((diffs > 0).mean()),
        "series": int(n),
        "n_boot": n_boot,
    }


def aggregate_view(res: BacktestResult, models: tuple[str, ...] = KEY_MODELS, weeks: int = 4) -> pd.DataFrame:
    """WAPE of the next-`weeks` total per origin, at item x state (decision level, bucketed) and at category x state
    (the level an S&OP meeting reads). Only origins whose whole bucket is scored count."""
    full = res.scored[:, :, :weeks].all(axis=2)  # (n, O)
    cat = res.keys["cat_id"].to_numpy()
    st = res.keys["state_id"].to_numpy()
    a = np.where(full, res.actual[:, :, :weeks].sum(axis=2), 0.0)
    rows = []
    for k in models:
        if k not in res.forecasts:
            continue
        f = np.where(full, res.forecasts[k][:, :, :weeks].sum(axis=2), 0.0)
        g = pd.DataFrame(
            {
                "cat": np.repeat(cat, a.shape[1]),
                "st": np.repeat(st, a.shape[1]),
                "o": np.tile(np.arange(a.shape[1]), len(cat)),
                "a": a.ravel(),
                "f": f.ravel(),
            }
        )
        agg = g.groupby(["cat", "st", "o"], as_index=False)[["a", "f"]].sum()
        rows.append(
            {
                "model": k,
                f"wape_item_state_{weeks}wk": _wape(a[full], f[full]),
                f"wape_category_state_{weeks}wk": _wape(agg["a"].to_numpy(), agg["f"].to_numpy()),
            }
        )
    return pd.DataFrame(rows)


def rootcause_paired_bootstrap(
    agent_rows: pd.DataFrame, cases: pd.DataFrame, n_boot: int = 5000, seed: int = 0
) -> dict[str, Any]:
    """Top-1 accuracy of agent (raw) vs rule baseline on the same cases, with a paired bootstrap 95% interval."""
    m = agent_rows.merge(cases[["case_id", "rule_pred"]], on="case_id")
    ag = (m["agent_raw"] == m["truth"]).to_numpy(dtype=float)
    ru = (m["rule_pred"] == m["truth"]).to_numpy(dtype=float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(m), size=(n_boot, len(m)))
    d = (ag[idx].mean(axis=1) - ru[idx].mean(axis=1)) * 100
    lo, hi = np.percentile(d, [2.5, 97.5])
    return {
        "cases": len(m),
        "agent_top1": float(ag.mean()),
        "rule_top1": float(ru.mean()),
        "gap_pts": float((ag.mean() - ru.mean()) * 100),
        "ci95_low": float(lo),
        "ci95_high": float(hi),
        "both_right": int(((ag == 1) & (ru == 1)).sum()),
        "agent_only": int(((ag == 1) & (ru == 0)).sum()),
        "rule_only": int(((ag == 0) & (ru == 1)).sum()),
        "both_wrong": int(((ag == 0) & (ru == 0)).sum()),
    }
