"""Portfolio segmentation at a forecast origin, using only data known at the origin (eval plan v2.4 14.5, ADR-025).

Two views: demand pattern (Syntetos-Boylan, drives model choice) and ABC-XYZ (business view, drives review priority).

Demand pattern at origin T uses the post-launch part of the trailing window, [max(T - window + 1, launch), T]:
- `not_launched`: no sale observed by T;
- `inactive_52w`: no sale in the window (no discontinuation is claimed);
- `insufficient_evidence`: exactly one selling week in the window;
- otherwise Syntetos-Boylan: ADI = window weeks / selling weeks, CV^2 = (population std / mean)^2 of non-zero sizes.

Categorical codes for the model come from the explicit, versioned mapping SEGMENT_CODES; an unknown label raises.
"""

from __future__ import annotations

import math

import numpy as np

PATTERNS = np.array(["smooth", "erratic", "intermittent", "lumpy"])  # Syntetos-Boylan classes (codes 0-3)
SEGMENT_CODES: dict[str, int] = {
    "smooth": 0,
    "erratic": 1,
    "intermittent": 2,
    "lumpy": 3,
    "insufficient_evidence": 4,
    "inactive_52w": 5,
    "not_launched": 6,
}
SEGMENT_CODE_VERSION = "v2.4-2026-12-21"
ABC_BASIS_OBSERVED = "observed_store_revenue"
ABC_BASIS_LEGACY = "legacy_estimated_demand_x_mean_price"


class UnknownSegmentError(ValueError):
    """A segment label that the persisted categorical mapping does not know."""


def encode_segments(labels: np.ndarray) -> np.ndarray:
    """Model codes for segment labels via the persisted mapping (never a sort order). Unknown labels raise."""
    flat = np.asarray(labels).ravel()
    unknown = sorted({str(v) for v in flat} - set(SEGMENT_CODES))
    if unknown:
        raise UnknownSegmentError(f"segment labels without a registered code: {unknown}")
    lut = {k: float(v) for k, v in SEGMENT_CODES.items()}
    return np.array([lut[str(v)] for v in flat], dtype=float).reshape(np.shape(labels))


def post_launch_window(
    y: np.ndarray, launch: np.ndarray, T: int, window: int
) -> tuple[np.ndarray, np.ndarray]:
    """POS values of the post-launch trailing window ending at T, as (values with NaN outside, in-window mask)."""
    lo = max(0, T - window + 1)
    cols = np.arange(lo, T + 1)
    w = y[:, lo : T + 1]
    inside = cols[None, :] >= launch[:, None]
    return np.where(inside, w, np.nan), inside


def demand_pattern(
    window: np.ndarray, adi_cutoff: float, cv2_cutoff: float, inside: np.ndarray | None = None
) -> np.ndarray:
    """Pattern label per row of `window` (series x weeks). `inside` marks the weeks that belong to the window (default:
    all). Labels: Syntetos-Boylan classes, `insufficient_evidence` (one selling week) or `inactive_52w` (none)."""
    ins = np.ones(window.shape, dtype=bool) if inside is None else inside
    vals = np.where(ins, np.nan_to_num(window), 0.0)
    nz = (vals > 0) & ins
    k = nz.sum(axis=1)
    periods = ins.sum(axis=1)
    adi = np.where(k > 0, periods / np.maximum(k, 1), np.inf)
    sizes = np.where(nz, vals, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.nanmean(np.where(k[:, None] > 0, sizes, 0.0), axis=1)
        std = np.nanstd(np.where(k[:, None] > 0, sizes, 0.0), axis=1)
        cv2 = np.where((k >= 2) & (mean > 0), (std / mean) ** 2, np.inf)
    intermittent = adi >= adi_cutoff
    variable = cv2 >= cv2_cutoff
    code = np.where(
        ~intermittent & ~variable,
        0,
        np.where(~intermittent & variable, 1, np.where(intermittent & ~variable, 2, 3)),
    )
    out = np.asarray(PATTERNS[code]).astype(object)
    out[k == 1] = "insufficient_evidence"
    out[k == 0] = "inactive_52w"
    return out


def pattern_at(y: np.ndarray, launch: np.ndarray, T: int, window: int, adi: float, cv2: float) -> np.ndarray:
    """Demand-pattern label per series at origin T (module docstring). `launch` is the launch known at T."""
    w, inside = post_launch_window(y, launch, T, window)
    out = demand_pattern(w, adi, cv2, inside)
    out[launch > T] = "not_launched"
    return out


def champion_segment(
    pattern: np.ndarray, launch: np.ndarray, censored: np.ndarray, T: int, npi_weeks: int
) -> np.ndarray:
    """Segment used for champion selection: `npi` if the launch is observed (not left-censored) and 0 <= T - launch <
    npi_weeks, else the demand pattern."""
    age = T - launch
    npi = (~censored) & (age >= 0) & (age < npi_weeks)
    return np.where(npi, "npi", pattern).astype(object)


def abc_class(
    revenue: np.ndarray,
    cutoffs: list[float],
    item_id: np.ndarray | None = None,
    state_id: np.ndarray | None = None,
) -> np.ndarray:
    """ABC by cumulative revenue share. Ranking: revenue descending, ties by (item_id, state_id) ascending. An item is
    A if the share of revenue ranked above it is < cutoffs[0], B if < cutoffs[1], else C (the crossing item stays in
    the higher class). Zero revenue is C."""
    n = len(revenue)
    rev = np.nan_to_num(np.asarray(revenue, dtype=float))
    if item_id is None or state_id is None:
        order = np.argsort(-rev, kind="stable")
    else:
        order = np.lexsort((np.asarray(state_id).astype(str), np.asarray(item_id).astype(str), -rev))
    total = float(rev.sum())
    if total <= 0:
        return np.full(n, "C")
    before = (np.cumsum(rev[order]) - rev[order]) / total
    cls_sorted = np.where(before < cutoffs[0], "A", np.where(before < cutoffs[1], "B", "C"))
    cls_sorted = np.where(rev[order] > 0, cls_sorted, "C")
    out = np.empty(n, dtype="<U1")
    out[order] = cls_sorted
    return out


def high_revenue(
    revenue: np.ndarray, share: float, item_id: np.ndarray | None = None, state_id: np.ndarray | None = None
) -> np.ndarray:
    """Top `share` of series by revenue (ceil(share x n), same ranking as ABC); zero revenue never qualifies (A44)."""
    n = len(revenue)
    rev = np.nan_to_num(np.asarray(revenue, dtype=float))
    if item_id is None or state_id is None:
        order = np.argsort(-rev, kind="stable")
    else:
        order = np.lexsort((np.asarray(state_id).astype(str), np.asarray(item_id).astype(str), -rev))
    top = np.zeros(n, dtype=bool)
    top[order[: math.ceil(share * n)]] = True
    return np.asarray(top & (rev > 0), dtype=bool)


def xyz_class(window: np.ndarray, cutoffs: list[float], inside: np.ndarray | None = None) -> np.ndarray:
    """XYZ by coefficient of variation of weekly units over the window (zeros included): X < cutoffs[0] <= Y <
    cutoffs[1] <= Z. A mean of 0 (or no week in the window) gives Z."""
    ins = np.ones(window.shape, dtype=bool) if inside is None else inside
    vals = np.where(ins, np.nan_to_num(window), np.nan)
    cnt = ins.sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.where(cnt > 0, np.nansum(vals, axis=1) / np.maximum(cnt, 1), 0.0)
        var = np.where(cnt > 0, np.nansum((vals - mean[:, None]) ** 2, axis=1) / np.maximum(cnt, 1), 0.0)
        cv = np.where(mean > 0, np.sqrt(var) / np.where(mean > 0, mean, 1), np.inf)
    out: np.ndarray = np.where(cv < cutoffs[0], "X", np.where(cv < cutoffs[1], "Y", "Z"))
    return out
