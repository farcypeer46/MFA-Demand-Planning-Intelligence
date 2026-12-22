"""Cause -> action rule table and deterministic proposed changes. Agents cannot invent actions or numbers."""

from __future__ import annotations

import numpy as np

ACTIONS: dict[str, str] = {
    "data_error": "Exclude the anomalous week from history and re-run the statistical forecast",
    "stockout_censoring": "Use unconstrained demand (stockout-corrected) as history; check supply with replenishment",
    "promo_missing_or_misforecast": "Add or correct the promo record and apply the signal-adjusted forecast",
    "price_change": "Confirm the new regular price with the account team; re-baseline at the new price level",
    "event_holiday": "Tag the event in the planning calendar so next year's forecast includes it",
    "level_shift": "Confirm with Sales whether the new level is real; the model already tracks recent levels, so no automatic change (planner edits if needed)",
    "noise_no_action": "No change; keep monitoring",
}


def advice(
    rule: str,
    cause: str,
    action: str,
    bias: float | None,
    tracking_signal: float | None,
    wape: float | None,
    stockout_days: float | None,
) -> tuple[str, str]:
    """(what was observed, what to do next) for one exception, in planner words.

    The alert is statistical, the cause rule looks for one known reason in the last 8 weeks. "No cause found" therefore
    never means "nothing is wrong", and a one-way miss never means "adjust": in the development weeks the next miss went
    the same way about half the time (plan v2.8 section 16). A change always needs a business reason."""
    flags = set(rule.split(";"))
    seen: list[str] = []
    level = ""
    if "tracking_signal" in flags and bias is not None and tracking_signal is not None:
        level = f"{abs(bias):.0%} {'below' if tracking_signal > 0 else 'above'} sales"
        seen.append(f"Forecast ran {level} over 13 weeks, mostly one way")
    if "high_recent_error" in flags and wape is not None:
        seen.append(f"Misses add up to {wape:.0%} of 13-week sales")
    if "pace" in flags:
        seen.append("Season-to-date sales are well off the forecast")
    if "stockout" in flags and stockout_days is not None:
        seen.append(f"About {stockout_days:.0f} estimated empty-shelf days in 8 weeks")
    observed = "; ".join(seen) or "not available"
    close = "otherwise record 'Reviewed - no change'"
    if cause == "noise_no_action":
        if level:
            step = f"Ask what could explain it. Change the forecast only for a reason you can name; {close}"
        elif "pace" in flags:
            step = f"Compare the season with the plan. Change the forecast only for a reason you can name; {close}"
        else:
            step = f"No cause and no steady direction found. Look at the last weeks; {close}"
    elif level and cause == "level_shift":
        step = f"Ask Sales whether the new level will last. If yes, adjust the forecast; {close}"
    else:
        step = f"{action}. This is a check, not a proposed change"
    if "stockout" in flags and cause != "stockout_censoring":
        step += ". Check for empty shelves first: low sales may not mean low demand"
    return observed, step


def proposed_forecast(
    cause: str, current: np.ndarray, signal_adjusted: np.ndarray, recent_mean: float, robust_mean: float
) -> np.ndarray:
    """New forecast for the next weeks implied by the cause (all arithmetic here, in Python).

    data_error -> robust (median-based) level; promo -> signal-adjusted forecast; other causes, level_shift included,
    -> unchanged (their action is a review or a process/data fix, not a number change). level_shift stopped proposing
    the 8-week mean at Gate 6 (ADR-009): on the backtest that re-level raised WAPE on the changed cells.
    `recent_mean` is kept in the signature so callers and the audit payload stay unchanged.
    """
    del recent_mean
    if cause == "data_error":
        return np.full_like(current, robust_mean, dtype=float)
    if cause == "promo_missing_or_misforecast":
        return signal_adjusted.astype(float)
    return current.astype(float)
