"""Evaluation tracks (ADR-019, evaluation plan v2.3 amendment of 2026-12-21).

Track A, historical origin-safe forecasting (information set I0): the primary evaluation. Pass/fail, champion selection,
significance comparisons, headline metrics and headline FVA use Track A models only. No SYNTHETIC promotion record (the
retailer calendar I1 or the account-team emails I2) reaches a Track A model, baseline, feature, training row, segment,
calibration or scoring mask.

Track B, synthetic promotion planning scenarios (I1/I2): the SYNTHETIC calendar and emails, generated from realized
historical prices, so every record is hindsight-derived. Scenario analysis only; never pass/fail, champion selection
or headline improvement.
"""

from __future__ import annotations

from collections.abc import Iterable

import pandas as pd

PRIMARY_INFORMATION_SET = "I0"
SYNTHETIC_INFORMATION_SETS = ("I1_synthetic_calendar", "I2_synthetic_email")
SYNTHETIC_ADVANCE_LABEL = (
    "SYNTHETIC ADVANCE INFORMATION — generated from realized historical prices. Scenario analysis only."
)
# P2-22: the demo planning cycle publishes the Track B forecast (champion x calibrated promo lift from SYNTHETIC
# calendar and email records). Every cycle output carries this label; it is a workflow demonstration, not evidence.
CYCLE_FORECAST_BASIS = (
    "Track B demo cycle: Track A champion plus promotion adjustments from SYNTHETIC calendar and email records. "
    + SYNTHETIC_ADVANCE_LABEL
)

# Track A: no promotion record of any kind. planner_proxy_i0 is the origin-safe planner-rule benchmark.
# v2.4 (ADR-022..025): challengers lgbm_est / lgbm_avail / lgbm_median, the aligned seasonal-naive comparisons and the
# exploratory NPI analogue benchmark are Track A (I0) models; only the registered candidates can become champion.
TRACK_A_MODELS = (
    "naive",
    "snaive",
    "ma8",
    "ets",
    "croston",
    "tsb",
    "planner_proxy_i0",
    "lgbm",
    "champion",
    "lgbm_est",
    "lgbm_avail",
    "lgbm_median",
    "snaive_fiscal",
    "snaive_event",
    "npi_analogue",
)
# Track B: every model that reads SYNTHETIC promotion records. planner_proxy keeps the historical (v1) definition.
TRACK_B_MODELS = (
    "planner_proxy",
    "lgbm_signal",
    "lgbm_promo_baseline",
    "champion_calendar",
    "champion_signal_ml",
    "champion_signal",
)
MODEL_INFORMATION_SET: dict[str, str] = {
    **dict.fromkeys(TRACK_A_MODELS, PRIMARY_INFORMATION_SET),
    **dict.fromkeys(TRACK_B_MODELS, "I1_synthetic_calendar+I2_synthetic_email"),
}


def model_track(model: str) -> str:
    """'A' (I0, primary), 'B' (SYNTHETIC scenario) or 'unregistered'."""
    if model in TRACK_A_MODELS:
        return "A"
    if model in TRACK_B_MODELS:
        return "B"
    return "unregistered"


class IneligibleInformationSetError(ValueError):
    """A primary (Track A) evaluation was asked to use a SYNTHETIC information set or an unregistered model."""


def require_primary_information_set(information_set: str) -> None:
    """Fail explicitly unless the information set is eligible for the primary evaluation (I0 only)."""
    if information_set != PRIMARY_INFORMATION_SET:
        raise IneligibleInformationSetError(
            f"information set {information_set!r} is not eligible for the primary (Track A) evaluation; only "
            f"{PRIMARY_INFORMATION_SET!r} is. {SYNTHETIC_ADVANCE_LABEL}"
        )


def require_primary(models: Iterable[str]) -> None:
    """Fail explicitly if any model is not a registered Track A (I0) model."""
    for model in models:
        if model not in MODEL_INFORMATION_SET:
            raise IneligibleInformationSetError(
                f"model {model!r} has no registered information set (ADR-019)"
            )
        require_primary_information_set(MODEL_INFORMATION_SET[model])


def label_track_b(df: pd.DataFrame) -> pd.DataFrame:
    """Stamp a Track B table so the label travels with every row (CSV, workbook, report)."""
    return df.assign(track="B_synthetic_scenario", information_label=SYNTHETIC_ADVANCE_LABEL)
