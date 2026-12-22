"""Planner wording for internal status values. A raw code (e.g. ``not_investigated``) is never shown as a value.

Review statuses use the export's own definitions (definitions.json ``review_status``); evidence sufficiency and finding
labels use the workspace's existing product language (services.labels).
"""

from __future__ import annotations

from typing import Any

from services import labels as lb

EVIDENCE_SUFFICIENCY = {
    "insufficient": "Not enough evidence for a forecast change",
    "sufficient": "Enough evidence for a forecast change",
    "not_investigated": "Not investigated yet",
}
DEFAULT_REVIEW = {"pending_review": "Pending review", "reviewed_no_change": "Reviewed - no change",
                  "information_requested": "Further information required", "adjustment_proposed": "Adjustment proposed",
                  "escalated": "Escalated", "not_applicable": "Not part of the plan"}


def _humanize(v: str) -> str:
    s = v.replace("_", " ").strip()
    return s[:1].upper() + s[1:] if s else s


def status(field: str, value: Any, definitions: dict[str, Any] | None = None) -> str:
    """Planner wording for one exported status value of ``field``."""
    v = str(value or "").strip()
    if not v:
        return "Not stated"
    key = v.lower()
    if field == "review_status":
        defs = (definitions or {}).get("review_status") or {}
        return str(defs.get(key) or DEFAULT_REVIEW.get(key) or _humanize(v))
    if field == "evidence_sufficiency":
        return EVIDENCE_SUFFICIENCY.get(key, _humanize(v))
    if "_" in v and " " not in v:  # any other bare code
        return _humanize(v)
    return v


def finding_label(label: str) -> str:
    """'insufficient evidence' reads 'Cause not established' (same wording as the investigation page)."""
    return lb.finding(label)
