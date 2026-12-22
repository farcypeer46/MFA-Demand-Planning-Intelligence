"""Which investigation is shown first: a recorded AI answer only when the current verification accepts it."""

from __future__ import annotations

from dataclasses import replace

from adapters.evidence_provider import CommittedEvidenceProvider
from services import case as cs

CASE = "FRN-S781-P151-W05"


def test_ai_answer_without_a_current_check_is_not_the_default() -> None:
    invs = CommittedEvidenceProvider().investigations_for(CASE)
    assert cs.default_arm(invs) == "B"


def test_ai_answer_accepted_now_is_the_default_and_rejected_now_is_not() -> None:
    invs = dict(CommittedEvidenceProvider().investigations_for(CASE))
    c = invs["C"]
    invs["C"] = replace(c, source_type="recorded_ai", verification_status="accepted",
                        ext={"original_verification": "accepted", "current_verification": "accepted"})
    assert cs.default_arm(invs) == "C"
    invs["C"] = replace(c, source_type="recorded_ai", verification_status="accepted",
                        ext={"original_verification": "accepted", "current_verification": "rejected"})
    assert cs.default_arm(invs) != "C"
