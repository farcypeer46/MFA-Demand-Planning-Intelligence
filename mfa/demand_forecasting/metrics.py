"""Planner-facing forecast metrics (formulas in docs/MFA_Solution_Handbook.md § Metric definitions). Pure functions on aligned arrays."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def wape(a: np.ndarray, f: np.ndarray) -> float:
    """Planner-facing WAPE = sum|A - F| / sum A. NaN if sum A == 0."""
    den = float(np.sum(a))
    return float(np.sum(np.abs(a - f)) / den) if den > 0 else float("nan")


def accuracy_pct(a: np.ndarray, f: np.ndarray) -> float:
    """Forecast accuracy % = max(0, 1 - WAPE). NaN only when WAPE is undefined (sum A == 0); an overflowed (+inf)
    WAPE gives 0, as the definition does."""
    w = wape(a, f)
    return float("nan") if np.isnan(w) else float(max(0.0, 1.0 - w))


def mape(a: np.ndarray, f: np.ndarray) -> tuple[float, int]:
    """MAPE over A > 0 only. Returns (mape, rows_excluded)."""
    pos = a > 0
    excluded = int((~pos).sum())
    if not pos.any():
        return float("nan"), excluded
    return float(np.mean(np.abs(a[pos] - f[pos]) / a[pos])), excluded


def bias(a: np.ndarray, f: np.ndarray) -> float:
    """Bias = sum(F - A) / sum A. Positive = over-forecast."""
    den = float(np.sum(a))
    return float(np.sum(f - a) / den) if den > 0 else float("nan")


def pinball(a: np.ndarray, fq: np.ndarray, q: float) -> float:
    """Mean pinball loss for quantile q."""
    d = a - fq
    return float(np.mean(np.maximum(q * d, (q - 1) * d)))


def coverage(a: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> float:
    """Share of actuals inside [lo, hi]."""
    return float(np.mean((a >= lo) & (a <= hi))) if a.size else float("nan")


def tracking_signal(a: np.ndarray, f: np.ndarray) -> np.ndarray:
    """Tracking signal per row over the last axis (trailing window): sum(A - F) / MAD. 0 when MAD == 0."""
    err = a - f
    mad = np.mean(np.abs(err), axis=-1)
    with np.errstate(invalid="ignore", divide="ignore"):
        ts = np.where(mad > 0, np.sum(err, axis=-1) / mad, 0.0)
    return np.asarray(ts)


def fva(wape_previous: float, wape_step: float) -> float:
    """Forecast value added of a step = WAPE(previous) - WAPE(step). Positive = the step helped."""
    return float(wape_previous - wape_step)


def psi(reference: np.ndarray, current: np.ndarray, bins: int = 10, floor: float = 1e-4) -> float:
    """Population stability index with decile bins from the reference distribution."""
    ref = reference[np.isfinite(reference)]
    cur = current[np.isfinite(current)]
    if ref.size == 0 or cur.size == 0:
        return float("nan")
    edges = np.unique(np.quantile(ref, np.linspace(0, 1, bins + 1)))
    if edges.size < 3:
        return 0.0
    edges[0], edges[-1] = -np.inf, np.inf
    r = np.histogram(ref, edges)[0] / ref.size
    c = np.histogram(cur, edges)[0] / cur.size
    r, c = np.maximum(r, floor), np.maximum(c, floor)
    return float(np.sum((c - r) * np.log(c / r)))


@dataclass(frozen=True)
class MetricRow:
    """One line of a metrics table."""

    wape: float
    accuracy: float
    bias: float
    mape: float
    mape_excluded: int
    n: int
    volume: float

    def as_dict(self) -> dict[str, float | int]:
        return {
            "wape": self.wape,
            "accuracy_pct": self.accuracy,
            "bias": self.bias,
            "mape": self.mape,
            "mape_excluded": self.mape_excluded,
            "rows": self.n,
            "volume": self.volume,
        }


def summarize(a: np.ndarray, f: np.ndarray) -> MetricRow:
    """Standard metric bundle for one slice."""
    m, ex = mape(a, f)
    return MetricRow(
        wape=wape(a, f),
        accuracy=accuracy_pct(a, f),
        bias=bias(a, f),
        mape=m,
        mape_excluded=ex,
        n=int(a.size),
        volume=float(np.sum(a)),
    )


# --- eval plan v2.4 14.7 and 14.10 additions (n/a on zero denominators) ------------------------------------------------
def mae(a: np.ndarray, f: np.ndarray) -> float:
    """Mean absolute error (units). NaN with no rows."""
    return float(np.mean(np.abs(a - f))) if a.size else float("nan")


def rmse(a: np.ndarray, f: np.ndarray) -> float:
    """Root mean squared error (units). NaN with no rows."""
    return float(np.sqrt(np.mean((a - f) ** 2))) if a.size else float("nan")


def under_over(a: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> tuple[float, float]:
    """Share of actuals below the lower endpoint and above the upper endpoint."""
    if not a.size:
        return float("nan"), float("nan")
    return float(np.mean(a < lo)), float(np.mean(a > hi))


def pinball_sum(a: np.ndarray, fq: np.ndarray, q: float) -> float:
    """Sum of pinball losses at level q (for the scaled pinball = sum / sum A)."""
    d = a - fq
    return float(np.sum(np.maximum(q * d, (q - 1) * d)))


def winkler_sum(a: np.ndarray, lo: np.ndarray, hi: np.ndarray, alpha: float) -> float:
    """Sum of interval scores: (hi - lo) + 2/alpha (lo - a) if a < lo + 2/alpha (a - hi) if a > hi."""
    width = hi - lo
    pen = (2.0 / alpha) * (np.maximum(lo - a, 0.0) + np.maximum(a - hi, 0.0))
    return float(np.sum(width + pen))


def ratio(num: float, den: float) -> float:
    """num / den, NaN (printed n/a) on a zero or non-finite denominator."""
    return float(num / den) if den and np.isfinite(den) else float("nan")


def interval_summary(
    a: np.ndarray, lo: np.ndarray, hi: np.ndarray, point: np.ndarray, alpha: float = 0.2
) -> dict[str, float]:
    """Interval metrics for one slice (eval plan v2.4 14.7)."""
    sa = float(np.sum(a))
    under, over = under_over(a, lo, hi)
    width = hi - lo
    return {
        "rows": float(a.size),
        "coverage": coverage(a, lo, hi),
        "under": under,
        "over": over,
        "mean_width": float(np.mean(width)) if a.size else float("nan"),
        "relative_width": ratio(float(np.sum(width)), sa),
        "pinball_lo_mean": pinball(a, lo, 0.1) if a.size else float("nan"),
        "pinball_hi_mean": pinball(a, hi, 0.9) if a.size else float("nan"),
        "pinball_lo_scaled": ratio(pinball_sum(a, lo, 0.1), sa),
        "pinball_hi_scaled": ratio(pinball_sum(a, hi, 0.9), sa),
        "winkler_scaled": ratio(winkler_sum(a, lo, hi, alpha), sa),
        "zero_width_share": float(np.mean(width <= 1e-12)) if a.size else float("nan"),
        "point_outside_share": float(np.mean((point < lo) | (point > hi))) if a.size else float("nan"),
    }
