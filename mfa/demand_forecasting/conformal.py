"""Conformalized quantile regression (CQR) with an explicit maturity rule (eval plan v2.4 14.2 and 14.7, ADR-024).

Shared maturity rule: a (origin T, horizon h) outcome is usable at cutoff c only if T + h <= c. Every calibration,
the final offsets handed to the test window and the planning cycle, forward selection and inventory sigma use it.

Applying offsets: lo' = max(0, lo - q), hi' = hi + q. If lo' > hi' both become max(0, (lo' + hi') / 2) (zero-width,
counted). The point forecast is never forced inside the interval.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def matured(origins: np.ndarray, H: int, cutoff: int) -> np.ndarray:
    """(O, H) True where origin + h <= cutoff (the outcome had been observed by the cutoff)."""
    return np.asarray(np.asarray(origins)[:, None] + np.arange(1, H + 1)[None, :] <= cutoff)


def _level(n: int, coverage: float) -> float:
    return float(min(1.0, np.ceil((n + 1) * coverage) / n))


@dataclass(frozen=True)
class Offsets:
    """Per-horizon offsets with how each was computed."""

    q: np.ndarray  # (H,)
    n: np.ndarray  # rows per horizon
    pooled: np.ndarray  # bool per horizon: horizon had < min_rows and used the pooled quantile


def cqr_offsets(
    actual: np.ndarray,
    lo: np.ndarray,
    hi: np.ndarray,
    h: np.ndarray,
    H: int,
    coverage: float,
    min_rows: int = 0,
) -> Offsets:
    """Per-horizon offset q_h = finite-sample ceil((n+1) x coverage)/n quantile of s = max(lo - y, y - hi).

    Inputs are flat arrays over matured rows only (the caller applies the maturity rule). A horizon with fewer than
    `min_rows` rows uses the quantile pooled over all horizons. No rows at all: offset 0 (flagged by n = 0)."""
    if not (np.isfinite(actual).all() and np.isfinite(lo).all() and np.isfinite(hi).all()):
        raise ValueError("calibration rows must be finite")
    score = np.maximum(lo - actual, actual - hi)
    q = np.zeros(H)
    n = np.array([int((h == k).sum()) for k in range(1, H + 1)])
    pooled = np.zeros(H, dtype=bool)
    pooled_q = float(np.quantile(score, _level(score.size, coverage))) if score.size else 0.0
    for k in range(1, H + 1):
        s = score[h == k]
        if s.size >= max(min_rows, 1):
            q[k - 1] = float(np.quantile(s, _level(s.size, coverage)))
        elif score.size:
            q[k - 1], pooled[k - 1] = pooled_q, True
    return Offsets(q=q, n=n, pooled=pooled)


def apply_interval_offsets(
    lo: np.ndarray, hi: np.ndarray, h_index: np.ndarray, offsets: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Apply per-horizon offsets (module docstring). Returns (lo', hi', crossed) where crossed marks zero-width cells
    created by collapsing a crossing interval."""
    q = np.asarray(offsets)[h_index]
    new_lo = np.maximum(lo - q, 0.0)
    new_hi = hi + q
    crossed = new_lo > new_hi
    mid = np.maximum((new_lo + new_hi) / 2.0, 0.0)
    return np.where(crossed, mid, new_lo), np.where(crossed, mid, new_hi), crossed
