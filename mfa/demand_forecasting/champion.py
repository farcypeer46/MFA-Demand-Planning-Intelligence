"""Forward champion selection, champion intervals and the challenger rule (eval plan v2.4 14.6 and 14.7, ADR-023/024).

Selection at boundary b uses only matured cells (origin T in [first origin, b), T + h <= b, target eligible). Each cell
is grouped by the champion segment the series had at that cell's origin. Per segment with >= min_cells cells and >=
min_units POS units: the candidate with the lowest pooled POS WAPE if strictly better than snaive, else snaive (ties go
to the earlier candidate). Smaller segments take the portfolio-level choice (same rule on all matured cells); with no
matured cells the choice is snaive. The choice is frozen for the block [b, b + 8). The choice at the final boundary
(dev end) is the model choice for a future planning cycle.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from mfa.config import CalibrationCfg, Config, SelectionCfg, SignalLiftCfg
from mfa.demand_forecasting.backtest import (
    BacktestResult,
    IncompleteForecastError,
    calibrate_blocks,
    calibrated_lift,
    lift_stats,
)
from mfa.demand_forecasting.conformal import matured
from mfa.demand_forecasting.tracks import require_primary
from mfa.log import get_logger

log = get_logger(__name__)

PORTFOLIO = "_portfolio"
FALLBACK = "snaive"


def _wape(a: np.ndarray, f: np.ndarray) -> float:
    den = float(a.sum())
    return float(np.abs(a - f).sum() / den) if den > 0 else float("nan")


def choose(
    actual: np.ndarray, forecasts: dict[str, np.ndarray], candidates: list[str]
) -> tuple[str, dict[str, float]]:
    """Lowest pooled WAPE, kept only if strictly better than snaive, else snaive; ties go to the earlier candidate."""
    if actual.size == 0 or float(actual.sum()) <= 0:
        return FALLBACK, {}
    scores = {c: _wape(actual, forecasts[c]) for c in candidates}
    best = candidates[0]
    for c in candidates[1:]:
        if scores[c] < scores[best]:
            best = c
    return (best if scores[best] < scores[FALLBACK] else FALLBACK), scores


def choice_at(
    res: BacktestResult, b: int, candidates: list[str], sel: SelectionCfg
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Choice per champion segment at boundary b from matured cells only (module docstring)."""
    require_primary(candidates)
    if FALLBACK not in candidates:
        raise ValueError("snaive must be a candidate (fallback rule)")
    eligible = res.eligible if res.eligible is not None else np.isfinite(res.actual)
    mask = (
        (res.origins < b)[None, :, None]
        & matured(res.origins, res.H, b)[None]
        & eligible
        & np.isfinite(res.actual)
    )
    for c in candidates:
        bad = mask & ~np.isfinite(res.forecasts[c])
        if bad.any():
            raise IncompleteForecastError(
                f"candidate {c!r}: {int(bad.sum())} matured cells without a forecast at b={b}"
            )
    seg3 = np.broadcast_to(res.segment[:, :, None], res.actual.shape)
    a_all = res.actual[mask]
    fc_all = {c: res.forecasts[c][mask] for c in candidates}
    portfolio, pscores = choose(a_all, fc_all, candidates)
    out = {PORTFOLIO: portfolio}
    log_rows = [
        {
            "boundary": b,
            "segment": PORTFOLIO,
            "cells": int(mask.sum()),
            "units": float(a_all.sum()),
            "qualifies": True,
            "choice": portfolio,
            **{f"wape_{k}": v for k, v in pscores.items()},
        }
    ]
    seg_cells = seg3[mask]
    for sgm in sorted({str(x) for x in seg_cells}):
        m = seg_cells == sgm
        cells, units = int(m.sum()), float(a_all[m].sum())
        qualifies = cells >= sel.min_cells and units >= sel.min_units
        if qualifies:
            pick, scores = choose(a_all[m], {c: fc_all[c][m] for c in candidates}, candidates)
        else:
            pick, scores = portfolio, {}
        out[sgm] = pick
        log_rows.append(
            {
                "boundary": b,
                "segment": sgm,
                "cells": cells,
                "units": units,
                "qualifies": qualifies,
                "choice": pick,
                **{f"wape_{k}": v for k, v in scores.items()},
            }
        )
    return out, log_rows


def forward_choices(
    res: BacktestResult, sel: SelectionCfg, final_boundary: int | None, allow_missing: bool = False
) -> tuple[dict[int, dict[str, str]], list[dict[str, Any]]]:
    """Choices keyed by block start (first block: snaive, no matured history) plus the final boundary.

    Every registered candidate must have forecasts; `allow_missing` (only for runs without statsforecast, never for
    registered experiments) drops absent candidates and records them in the log."""
    blocks = sorted({int(b) for b in res.block})
    choices: dict[int, dict[str, str]] = {}
    missing = [c for c in sel.candidates if c not in res.forecasts]
    if missing and not allow_missing:
        raise IncompleteForecastError(f"registered candidates without forecasts: {missing}")
    candidates = [c for c in sel.candidates if c in res.forecasts]
    log_rows: list[dict[str, Any]] = (
        [{"boundary": -1, "segment": "candidates_missing", "choice": ",".join(missing)}] if missing else []
    )
    for b in blocks:
        ch, rows_ = choice_at(res, b, candidates, sel)
        choices[b], log_rows = ch, log_rows + rows_
    if final_boundary is not None and final_boundary not in choices:
        ch, rows_ = choice_at(res, final_boundary, candidates, sel)
        choices[final_boundary], log_rows = ch, log_rows + rows_
    return choices, log_rows


def model_for(choice: dict[str, str], segment: str) -> str:
    return choice.get(segment, choice.get(PORTFOLIO, FALLBACK))


def champion_forecast(
    res: BacktestResult, choices: dict[int, dict[str, str]]
) -> tuple[np.ndarray, np.ndarray]:
    """Forward champion forecast: at origin T, the choice frozen for T's block and the series' segment at T.
    Returns (forecast (n, O, H), model name per (n, O))."""
    champ = np.full(res.actual.shape, np.nan)
    used = np.empty(res.segment.shape, dtype=object)
    for o, b in enumerate(res.block):
        ch = choices[int(b)]
        for sgm in {str(x) for x in res.segment[:, o]}:
            rows_ = res.segment[:, o] == sgm
            m = model_for(ch, sgm)
            champ[rows_, o, :] = res.forecasts[m][rows_, o, :]
            used[rows_, o] = m
    return champ, used


def assemble_champion(
    res: BacktestResult,
    choices: dict[int, dict[str, str]] | dict[str, str],
    lift_cfg: SignalLiftCfg,
    cal: CalibrationCfg,
    coverage: float,
    history: BacktestResult | None = None,
    initial_offsets: np.ndarray | None = None,
    final_cutoff: int | None = None,
) -> None:
    """Add the forward champion (Track A) with calibrated intervals, and the Track B variants, in place.

    choices: per-block choices (dev, forward) or one fixed choice (test window, planning cycle: the final dev choice).
    Champion intervals: raw = champion point + (lgbm raw quantile - lgbm point); CQR per block from the champion's own
    matured cells of the previous block; the first block uses `initial_offsets` (handed over) or zeros."""
    blocks = sorted({int(b) for b in res.block})
    per_block: dict[int, dict[str, str]]
    if choices and all(isinstance(k, int) for k in choices):
        per_block = {int(k): v for k, v in choices.items()}  # type: ignore[misc]
    else:
        per_block = {b: dict(choices) for b in blocks}  # type: ignore[arg-type]
    champ, _used = champion_forecast(res, per_block)
    res.forecasts["champion"] = champ
    res.champion_choices = per_block

    lo_raw = np.maximum(champ + (res.raw_p10["lgbm"] - res.forecasts["lgbm"]), 0.0)
    hi_raw = champ + (res.raw_p90["lgbm"] - res.forecasts["lgbm"])
    res.raw_p10["champion"], res.raw_p90["champion"] = lo_raw, hi_raw
    eligible = res.eligible if res.eligible is not None else np.isfinite(res.actual)
    lo_c, hi_c, crossed, info, final = calibrate_blocks(
        res.origins,
        res.block,
        blocks,
        res.actual,
        eligible,
        lo_raw,
        hi_raw,
        res.H,
        coverage,
        cal.min_rows_per_horizon,
        initial_offsets,
        final_cutoff,
        "champion",
    )
    res.p10["champion"], res.p90["champion"], res.crossed["champion"] = lo_c, hi_c, crossed
    res.calibration += info
    if final is not None:
        res.final_offsets["champion"] = final.q
        res.final_offset_detail["champion"] = {
            "q": final.q.tolist(),
            "n": final.n.tolist(),
            "pooled": final.pooled.tolist(),
        }

    # Track B (SYNTHETIC ADVANCE INFORMATION): isolated scenario-model uplift and the calibrated lift on the champion
    if "lgbm_signal" in res.forecasts and "lgbm_promo_baseline" in res.forecasts:
        uplift = res.forecasts["lgbm_signal"] - res.forecasts["lgbm_promo_baseline"]
        res.forecasts["champion_signal_ml"] = np.maximum(champ + uplift, 0.0)
    lift = np.ones_like(champ)
    for o, T in enumerate(res.origins):
        sa, sf, n = lift_stats(res, int(T), lift_cfg.lookback_weeks)
        if history is not None:
            ha, hf, hn = lift_stats(history, int(T), lift_cfg.lookback_weeks)
            sa, sf, n = sa + ha, sf + hf, n + hn
        lift[:, o, :] = calibrated_lift(sa, sf, n, lift_cfg)
    lift = np.where(res.known_promo, lift, 1.0)
    res.signal_lift = lift
    res.forecasts["champion_signal"] = champ * lift
    res.p10["champion_signal"] = res.p10["champion"] * lift
    res.p90["champion_signal"] = res.p90["champion"] * lift


def forward_champion(
    res: BacktestResult, cfg: Config, final_boundary: int, allow_missing: bool = False
) -> dict[str, str]:
    """Dev window: forward choices per block, champion + intervals + Track B variants, final offsets at the final
    boundary. Returns the final choice (the model choice for a future planning cycle)."""
    f = cfg.settings.forecast
    choices, log_rows = forward_choices(res, f.selection, final_boundary, allow_missing)
    res.selection_log = log_rows
    blocks = {b: c for b, c in choices.items() if b in {int(x) for x in res.block}}
    assemble_champion(
        res,
        blocks,
        f.signal_lift,
        f.calibration,
        f.quantiles[1] - f.quantiles[0],
        final_cutoff=final_boundary,
    )
    res.champion_choices = dict(choices)
    return choices[final_boundary]


def fixed_champion(
    res: BacktestResult, cfg: Config, choice: dict[str, str], history: BacktestResult | None = None
) -> None:
    """Test window or planning cycle: the final development choice, with the development final offsets handed over.

    Graceful degradation (P2-14): a chosen model that failed in this run (absent from `res.forecasts`) is replaced
    by the seasonal-naive fallback for its segments, and the substitution is recorded in `res.model_failures`."""
    f = cfg.settings.forecast
    missing = sorted({m for m in choice.values() if m not in res.forecasts})
    if missing:
        choice = {k: (FALLBACK if v in missing else v) for k, v in choice.items()}
        res.model_failures["champion_substituted"] = (
            f"{', '.join(missing)} unavailable in this run: affected segments use {FALLBACK}; needs planner review"
        )
        log.warning("champion_substituted", missing=missing, fallback=FALLBACK)
    init = None if history is None else history.final_offsets.get("champion")
    assemble_champion(
        res,
        choice,
        f.signal_lift,
        f.calibration,
        f.quantiles[1] - f.quantiles[0],
        history=history,
        initial_offsets=init,
    )
