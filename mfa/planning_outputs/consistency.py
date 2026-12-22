"""No planner-facing recommendation may contradict its own evidence (ADR-039).

`exception_conflicts` runs on every flagged exception when a cycle is built, and a conflict stops the cycle.
`investigation_conflicts` runs on every investigation before it is shown. The investigation rules belong to Phase 3, so a
conflict there is not corrected here: it is stated next to the result, which then no longer counts as a conclusion.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

ONE_WAY = "tracking_signal"
SETTLED = re.compile(r"normal variation|no change needed|forecast is (fine|correct|appropriate)", re.I)
CAUSAL = re.compile(r"\b(caused by|because of|due to|proves?|proven|confirmed cause|lost sales)\b", re.I)
ADJUST = ("review_upward_adjustment", "review_downward_adjustment")


def exception_conflicts(r: Mapping[str, Any]) -> list[str]:
    """Contradictions between an exception's alerts, observed pattern, cause check and next step."""
    flags = set(str(r["rule"]).split(";"))
    text = " ".join(str(r[k]) for k in ("observed_pattern", "likely_reason", "next_step"))
    out = []
    if flags & {ONE_WAY, "pace"} and SETTLED.search(text):
        out.append("a one-way miss is described as settled or normal")
    ts, bias = r.get("tracking_signal"), r.get("recent_bias")
    if ONE_WAY in flags and ts is not None and bias is not None and bias == bias and bias != 0:
        said = "below sales" if "below sales" in str(r["observed_pattern"]) else "above sales"
        if said != ("below sales" if bias < 0 else "above sales"):
            out.append("the stated direction differs from the measured bias")
    if CAUSAL.search(text):
        out.append("a cause is stated as a fact")
    if (
        "stockout" in flags
        and "stockout" not in str(r["next_step"]).lower()
        and "shel" not in str(r["next_step"]).lower()
    ):
        out.append("estimated empty shelves are not mentioned in the next step")
    return out


def _last(records: Iterable[Any], metric: str, end: str | None = None) -> float | None:
    v = [
        r.value
        for r in records
        if r.metric == metric and r.value is not None and (end is None or r.period_end == end)
    ]
    return None if not v else float(v[-1])


def investigation_conflicts(
    findings: Mapping[str, str], action: str, records: Iterable[Any], case: Any, limits: Any
) -> list[str]:
    """`findings`: finding -> assessment. `limits`: the registered exception settings (no threshold is defined here)."""
    recs, end, down = list(records), case.period_end, case.direction == "down"
    out = []
    change = _last(recs, "oos_share_change", end)
    if "availability_deterioration" in findings and change is not None and change < 0:
        out.append(
            "Availability improved in the investigated week. The availability finding refers to repeated stockouts over "
            "several weeks, not to a worsening."
        )
    med, share, n = (
        _last(recs, m, end) for m in ("peer_median_ratio", "peer_share_same_direction", "peer_count")
    )
    if "localized_movement" in findings:
        if n is None or n < limits.peer_min or med is None:
            out.append("Too few comparable locations: this does not show that the movement is local.")
        elif share is not None and share >= limits.widespread_share:
            out.append("Many comparable locations moved the same way, so the movement may not be local.")
    if "widespread_movement" in findings and (n is None or n < limits.peer_min):
        out.append("Too few comparable locations: this does not show that the movement is shared.")
    pct = _last(recs, "forecast_pct_error", end)
    nxt = [
        r.value for r in recs
        if r.metric == "forecast_revision_pct" and r.value is not None and (r.target_period or "")[:10] > end
    ]  # fmt: skip
    if pct and nxt and nxt[-1]:
        toward = (nxt[-1] < 0) == (pct < 0)
        if not toward and "forecast_revision_already_responding" in findings:
            out.append("The next-week forecast moved away from recent sales, so it has not been corrected.")
        if toward and abs(nxt[-1]) >= limits.revision_response_share * abs(pct) and action in ADJUST:
            out.append(
                "The next-week forecast already moved toward recent sales. Check it before another change."
            )
    if (
        action == "review_downward_adjustment"
        and down
        and any(
            (_last(recs, m, end) or 0) > 0
            for m in ("material_stockout_days", "estimated_stockout_store_days")
        )
    ):
        out.append("There were stockouts in this week, so low sales do not prove low demand.")
    return out
