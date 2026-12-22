"""Stockout "false zero" detection and unconstrained demand.

A zero run of length L >= min_run_days on on-sale days is flagged as a likely stockout when the trailing
`trailing_days` mean daily rate lambda makes such a run very unlikely under Poisson demand:
P(run) = exp(-lambda * L) < p_threshold. Flagged days are imputed at lambda into `unconstrained_units`.
Raw units are never modified.

Runs longer than `max_run_days` are not stockouts but assortment gaps (item not ranged in the store even though M5
still lists a price): they are marked `inactive`, not imputed, and treated as "not on sale" downstream (A5, A24).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class FalseZeroResult:
    """unconstrained: units with flagged days imputed; flagged: bool mask of imputed days;
    runs: list of (series_idx, start_day, length, lambda, p_value) for flagged runs."""

    unconstrained: np.ndarray
    flagged: np.ndarray
    runs: list[tuple[int, int, int, float, float]]
    inactive: np.ndarray | None = None
    inactive_runs: int = 0


def _zero_runs(is_zero: np.ndarray) -> list[tuple[int, int]]:
    """Return (start, length) of consecutive True runs."""
    padded = np.concatenate([[False], is_zero, [False]])
    diff = np.diff(padded.astype(np.int8))
    starts = np.nonzero(diff == 1)[0]
    ends = np.nonzero(diff == -1)[0]
    return [(int(s), int(e - s)) for s, e in zip(starts, ends, strict=True)]


def detect_false_zeros(
    units: np.ndarray,
    on_sale: np.ndarray,
    min_run_days: int,
    trailing_days: int,
    p_threshold: float,
    max_run_days: int | None = None,
) -> FalseZeroResult:
    """Flag improbable zero runs on on-sale days and impute them at the trailing rate.

    Only days where the item is on sale are considered (pre-launch and delisted days are not stockouts).
    lambda uses the `trailing_days` on-sale days before the run; at least half of that window must exist.
    """
    n, _ = units.shape
    unconstrained = units.astype(float).copy()
    flagged = np.zeros(units.shape, dtype=bool)
    inactive = np.zeros(units.shape, dtype=bool)
    n_inactive = 0
    runs: list[tuple[int, int, int, float, float]] = []
    min_hist = max(1, trailing_days // 2)
    for i in range(n):
        sale_idx = np.nonzero(on_sale[i])[0]
        if sale_idx.size == 0:
            continue
        vals = units[i, sale_idx]
        csum = np.concatenate([[0.0], np.cumsum(vals)])
        for start, length in _zero_runs(vals == 0):
            if length < min_run_days or start < min_hist:
                continue
            lo = max(0, start - trailing_days)
            lam = (csum[start] - csum[lo]) / (start - lo)
            if lam <= 0:
                continue
            p = float(np.exp(-lam * length))
            if p < p_threshold:
                cols = sale_idx[start : start + length]
                if max_run_days is not None and length > max_run_days:
                    inactive[i, cols] = True
                    n_inactive += 1
                    continue
                unconstrained[i, cols] = lam
                flagged[i, cols] = True
                runs.append((i, int(cols[0]), length, float(lam), p))
    return FalseZeroResult(
        unconstrained=unconstrained, flagged=flagged, runs=runs, inactive=inactive, inactive_runs=n_inactive
    )
