"""Citation periods (ADR-045, R4): each finding may cite only records from its own window around the investigated week w.

Reference windows that end before w by definition (noise band, baseline sales, baseline out-of-stock share) are always
allowed. A fluctuation claim cites the exception week and its reference window only (D7). Used by verifier 2.5 and by the
fix7 regression harness.
"""

from __future__ import annotations

from datetime import date
from typing import Any

REFERENCE_METRICS = frozenset(
    {"noise_band_abs_pct_error", "baseline_weekly_sales", "baseline_weeks_available", "oos_share_baseline"}
)
CHANGE = range(
    -4, 1
)  # the exception week against the 4 weeks before it (availability, promotion, sales change)
ALLOWED_WEEKS: dict[str, range] = {
    "persistent_forecast_bias": range(-3, 1),  # the registered 4-week bias window
    "forecast_revision_already_responding": range(0, 2),  # versions for the exception week and the next week
    "availability_deterioration": CHANGE,
    "availability_improvement": CHANGE,
    "insufficient_availability_evidence": CHANGE,
    "recurring_availability_disruption": range(-7, 1),  # weeks with material stockouts over the 8-week window
    "possible_sales_censoring": CHANGE,
    "promotion_associated_movement": CHANGE,
    "data_quality_concern": CHANGE,
    "emerging_demand_change": CHANGE,
}
POINT = range(0, 1)  # every other finding is a statement about the investigated week


def week_offset(end: str, ref: str) -> int:
    """Whole weeks from `ref` to `end` (both ISO dates)."""
    return round((date.fromisoformat(end) - date.fromisoformat(ref)).days / 7)


def wrong_period_citations(sub: Any, registry: Any, case: Any) -> list[dict[str, Any]]:
    """Supporting citations outside their finding's window: [{finding, evidence_id, metric, period_end}]."""
    out = []
    for f in sub.findings:
        for eid in f.supporting_evidence:
            r = registry.get(eid)
            if r is None:
                continue
            if r.metric in REFERENCE_METRICS or week_offset(
                r.period_end, case.period_end
            ) in ALLOWED_WEEKS.get(f.finding, POINT):
                continue
            out.append(
                {"finding": f.finding, "evidence_id": eid, "metric": r.metric, "period_end": r.period_end}
            )
    return out
