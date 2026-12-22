"""Product language: planner-facing names for backend codes. Presentation only; the underlying codes and their meaning are
unchanged, and every screen that shows a label can still show the original classification on demand (tooltip or detail)."""

from __future__ import annotations

import re
from typing import Any

from services import formatting as fmt

# Exception class rank (from the backend's "N Name") -> review focus.
CLASS_LABELS = {
    1: "Monitor forecast deviation",
    2: "Cause not established",
    3: "Investigation recommended",
    4: "Change awaiting approval",
}

# Investigation sources ("arms").
ARM_LABELS = {
    "A": "Simple rules",
    "B": "Rule-based investigation",
    "C": "AI investigation with predefined evidence",
    "D": "AI investigation with evidence retrieval",
    "R": "Routed investigation",
}
ARM_SHORT = {
    "A": "Simple rules",
    "B": "Rule-based",
    "C": "AI · predefined evidence",
    "D": "AI · evidence retrieval",
    "R": "Routed",
}

CHECK_PASSED = "Passed automated evidence checks"
CHECK_WITHHELD = "Recommendation withheld"
RECORDED_RUN = "Recorded AI run"
CAUSE_NOT_ESTABLISHED = "Cause not established"
DATA_SOURCE = "Planning data source"
LIBRARY_DATASET = "FreshRetailNet · Normalized sales data"
PRACTICE = "Practice scenario"
SCENARIO_PREVIEW = "Scenario preview · No changes saved"
M5_DATA = "M5 retail sales"
SYNTHETIC_DATA = "SYNTHETIC demonstration data"
SYNTHETIC_BANNER = "SYNTHETIC demonstration data, not M5 observations"
HISTORICAL_BENCHMARK = "Historical benchmark: M5 development backtest"


# "M5" in planning text, except where it names the real M5 benchmark or observations.
_PLANNING_M5 = re.compile(r"\bM5\b(?! (?:historical benchmark|development backtest|observations|aggregate backtest))")


def synthetic_relabel(text: str) -> str:
    """Planning text as shown for a SYNTHETIC planning dataset: 'M5' becomes 'SYNTHETIC'; the M5 benchmark keeps its name."""
    return _PLANNING_M5.sub("SYNTHETIC", text) if text else text


def practice_base(synthetic_data: bool) -> str:
    """What the practice scenario's SYNTHETIC advance information was applied to."""
    return "SYNTHETIC demonstration data (not M5 observations)" if synthetic_data else "real M5 data"


def planning_data(synthetic: bool) -> str:
    """Name of the planning dataset: SYNTHETIC demonstration data, or M5 retail sales."""
    return SYNTHETIC_DATA if synthetic else M5_DATA


def review_focus(raw_class: str | None) -> str:
    """'3 Material, with a specific check' -> 'Investigation recommended'. Unknown classes keep their own name."""
    if not raw_class:
        return ""
    return CLASS_LABELS.get(fmt.class_rank(raw_class), fmt.class_label(raw_class))


def arm(code: str | None) -> str:
    return ARM_LABELS.get(code or "", code or "")


def arm_short(code: str | None) -> str:
    return ARM_SHORT.get(code or "", code or "")


def check_word(status: str | None) -> str:
    """A verification result in product language: accepted/repaired -> passed, rejected -> withheld."""
    s = (status or "").lower()
    if s in ("accepted", "repaired"):
        return "Passed" + (" after one correction" if s == "repaired" else "")
    if s == "rejected":
        return "Withheld"
    if s in ("", "none", "not_applicable"):
        return "Not applicable"
    return fmt.humanize(s)


def investigation_status(inv: Any, invs: dict[str, Any] | None = None) -> str:
    """One status for an investigation as the planner sees it."""
    from services import case as cs

    if inv is None:
        return "Not investigated"
    if inv.source_type == "recorded_fallback":
        return f"AI {CHECK_WITHHELD.lower()} · rule-based shown"
    if inv.arm in ("C", "D") and cs.currently_accepted(inv):
        return f"AI · {CHECK_PASSED.lower()}"
    if inv.recommendation.evidence_sufficient is False:
        return CAUSE_NOT_ESTABLISHED
    if invs and any(i.source_type == "recorded_fallback" for i in invs.values()):
        return f"Rule-based · AI {CHECK_WITHHELD.lower()}"
    return "Rule-based"


FINDING_WORDS = {"insufficient evidence": CAUSE_NOT_ESTABLISHED}


def finding(label: str | None) -> str:
    """A backend finding label in product language ("insufficient evidence" reads "Cause not established")."""
    raw = (label or "").strip()
    return FINDING_WORDS.get(raw.lower(), raw)


SOURCE_TYPE_LABELS = {
    "deterministic": "Rule-based (fixed checks, no AI)",
    "recorded_ai": "Recorded AI run (replayed, no live model call)",
    "recorded_fallback": "Recorded AI run, withheld · rule-based result shown",
}


def source_type(raw: str | None) -> str:
    """How the shown investigation was produced, in product language (the raw code stays in the audit trail)."""
    return SOURCE_TYPE_LABELS.get((raw or "").lower(), fmt.humanize(raw) if raw else "Not recorded")
