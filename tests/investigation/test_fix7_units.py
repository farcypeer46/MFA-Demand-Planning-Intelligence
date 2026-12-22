"""Phase 3 fix7 (ADR-045): each new rule with its opposite, on hand-built evidence (SYNTHETIC; no data, no network)."""

from __future__ import annotations

from typing import Any

import pytest

from mfa.investigation import rulesets
from mfa.investigation.agent import RULES_ONLY_MISSING, _for_ruleset
from mfa.investigation.arms import fluctuation_test_informative, unsupported_action
from mfa.investigation.evidence import (
    EVIDENCE_STATE_FINDINGS,
    MISSING_INFO_DETAIL,
    MISSING_INFO_LABELS,
    FindingClaim,
    InvestigationSubmission,
    missing_info_text,
)
from mfa.investigation.periods import week_offset
from mfa.investigation.tools import noise_band
from mfa.investigation.verification import VerificationReport, verify
from mfa.planning_outputs.investigation_checks import card_consistency
from mfa.planning_outputs.ui_export import _validate_12
from tests.investigation.test_fix2_rules import PRIOR, Book, S, case

FIX7 = S.model_copy(update={"ruleset": "fix7"})
FIX6 = S.model_copy(update={"ruleset": "fix6"})
FIX7_KINDS = {
    "fluctuation_with_persistent_bias",
    "wrong_period_citation",
    "abstention_without_actionable_information",
}


def evidence(band: float = 0.5, pct: float = -0.25) -> Book:
    b = Book()
    b.add("forecast_pct_error", pct, tool="get_forecast_history")
    b.add("forecast_pct_error", -0.10, week=PRIOR, key="pct_prior", tool="get_forecast_history")
    b.add("noise_band_abs_pct_error", band, week=PRIOR, key="band", tool="get_forecast_history")
    b.add("forecast_bias_4wk", 0.30, tool="get_forecast_history")
    b.add("peer_count", 10, tool="compare_peer_stores")
    b.add("peer_median_ratio", 1.0, tool="compare_peer_stores")
    return b


def submit(
    b: Book,
    findings: list[tuple[str, str, tuple[str, ...]]],
    *,
    action: str = "monitor_next_period",
    sufficient: bool = False,
    missing: tuple[str, ...] = ("on_hand_inventory",),
    ruleset: Any = FIX7,
    direction: str = "down",
    codes: tuple[str, ...] = ("E1",),
) -> VerificationReport:
    sub = InvestigationSubmission(
        case_id="FRN-S1-P1-W07",
        findings=[
            FindingClaim.model_validate(
                {"finding": f, "assessment": a, "supporting_evidence": [b.ids[c] for c in cites]}
            )
            for f, a, cites in findings
        ],
        evidence_sufficient=sufficient,
        recommended_action=action,  # type: ignore[arg-type]
        action_supporting_evidence=[b.ids[c] for _, _, cites in findings for c in cites][:8],
        missing_information=list(missing),  # type: ignore[arg-type]
        rationale="The evidence is listed for review.",
    )
    return verify(sub, b.reg, case(direction, codes), settings=ruleset)


def kinds(rep: VerificationReport) -> set[str]:
    return {f.kind for f in rep.failures} & FIX7_KINDS


FLUCT = ("possible_temporary_fluctuation", "plausible_explanation", ("forecast_pct_error", "band"))
BIAS = ("persistent_forecast_bias", "plausible_explanation", ("forecast_bias_4wk",))


# ------------------------------------------------------------------------------------------- registry and band
def test_fix7_is_the_default_and_history_is_kept() -> None:
    assert rulesets.CURRENT_RULESET == "fix7" and S.ruleset in ("fix6", "fix7")
    assert rulesets.VERIFIER_VERSIONS["fix7"] == "2.5" and rulesets.VERIFIER_VERSIONS["fix6"] == "2.4"
    assert rulesets.ARM_VERSIONS["fix7"] == {"A": "1.3", "B": "1.5"}
    assert not rulesets.checks_consistency("fix6") and rulesets.checks_consistency("fix7")
    assert rulesets.band_variant("fix7", "FRN") == "B1"  # the band selection validated M5 only
    assert rulesets.band_variant("fix6", "M5") == "B1"


@pytest.mark.parametrize(
    ("errors", "direction", "band", "n"),
    [
        ([-1.0, -1.0, 0.2, -0.1, 0.4, -0.3], None, 1.0, 6),
        ([-1.0, -1.0, 0.2, -0.1, 0.4, -0.3], "up", None, 2),  # two upward misses: fewer than 4
        (
            [-1.0, -1.0, 0.2, -0.1, 0.4, -0.3, 0.0],
            "down",
            1.0,
            4,
        ),  # an exact zero belongs to neither direction
        ([0.1, 0.2, 0.3], None, None, 3),
    ],
)
def test_noise_band_variants(errors: list[float], direction: str | None, band: float | None, n: int) -> None:
    got, used = noise_band(errors, 0.9, 4, direction)
    assert used == n
    assert got == (pytest.approx(band) if band is not None else None)


def test_b1_band_is_the_historical_band() -> None:
    errors = [0.5, -0.2, 1.0, -1.0, 0.1]
    import numpy as np

    assert noise_band(errors, 0.9, 4)[0] == float(np.quantile([abs(e) for e in errors], 0.9))


# --------------------------------------------------------------------------------- R1 and R2 (verifier 2.5)
def test_r1_fluctuation_and_bias_together_are_rejected_under_fix7_only() -> None:
    b = evidence()
    assert "fluctuation_with_persistent_bias" in kinds(submit(b, [FLUCT, BIAS], codes=("E1", "E4")))
    assert "fluctuation_with_persistent_bias" not in kinds(submit(b, [FLUCT], codes=("E1", "E4")))
    assert not kinds(submit(b, [FLUCT, BIAS], codes=("E1", "E4"), ruleset=FIX6))


@pytest.mark.parametrize(("band", "direction", "informative"), [(1.0, "down", False), (1.4, "down", False),
                                                              (0.99, "down", True), (1.0, "up", True),
                                                              (None, "down", False)])  # fmt: skip
def test_r2_a_downward_miss_against_a_band_of_100_pct_cannot_be_called_normal(
    band: float | None, direction: str, informative: bool
) -> None:
    assert fluctuation_test_informative(band, direction) is informative


# --------------------------------------------------------------------------------------------- R4 and D7
def test_r4_a_fluctuation_claim_cites_its_week_and_its_reference_window_only() -> None:
    b = evidence()
    ok = ("possible_temporary_fluctuation", "plausible_explanation", ("forecast_pct_error", "band"))
    late = ("possible_temporary_fluctuation", "plausible_explanation", ("pct_prior", "band"))
    assert "wrong_period_citation" not in kinds(
        submit(b, [ok])
    )  # the band window ends before w by definition
    assert "wrong_period_citation" in kinds(submit(b, [late]))  # an earlier week's miss is not this week's
    assert "wrong_period_citation" not in kinds(submit(b, [late], ruleset=FIX6))


def test_r4_bias_may_cite_its_four_week_window() -> None:
    b = evidence()
    b.add("forecast_pct_error", -0.3, week=PRIOR, key="bias_week", tool="get_forecast_history")
    rep = submit(b, [("persistent_forecast_bias", "plausible_explanation", ("forecast_bias_4wk", "bias_week"))],
                 codes=("E1", "E4"))  # fmt: skip
    assert "wrong_period_citation" not in kinds(rep)
    assert week_offset(PRIOR[1], "2024-05-28") == -1


# --------------------------------------------------------------------------------------------- R7 and R8
def test_r7_an_abstention_names_what_is_missing() -> None:
    b = evidence()
    assert "abstention_without_actionable_information" in kinds(submit(b, [FLUCT], missing=()))
    assert "abstention_without_actionable_information" not in kinds(submit(b, [FLUCT]))


def test_r7_every_missing_item_says_what_it_settles_and_who_provides_it() -> None:
    assert set(MISSING_INFO_DETAIL) == set(MISSING_INFO_LABELS)
    text = missing_info_text("next_week_sales", {"persistent_forecast_bias"})
    assert "persistent forecast bias" in text and "Provided by: Demand planning" in text
    general = missing_info_text("on_hand_inventory", set())
    assert "whether stock limited sales" in general and "Supply / replenishment" in general


def test_r7_an_evidence_state_is_never_named_as_a_hypothesis_to_confirm_or_rule_out() -> None:
    """Session 3 P1: five M5 cards read "Would confirm or rule out: insufficient evidence"."""
    for d in MISSING_INFO_DETAIL.values():
        assert not d.findings & EVIDENCE_STATE_FINDINGS
    for item, d in MISSING_INFO_DETAIL.items():
        for state in EVIDENCE_STATE_FINDINGS:
            alone = missing_info_text(item, {state})
            assert state.replace("_", " ") not in alone
            assert f"Would confirm or rule out: {d.settles}." in alone  # falls back to what the item settles
    mixed = missing_info_text("next_week_sales", {"insufficient_evidence", "persistent_forecast_bias"})
    assert "Would confirm or rule out: persistent forecast bias." in mixed


def test_r8_a_claiming_step_needs_more_than_an_observed_pattern() -> None:
    def claim(name: str, assessment: str) -> list[FindingClaim]:
        return [
            FindingClaim.model_validate(
                {"finding": name, "assessment": assessment, "supporting_evidence": ["x"]}
            )
        ]

    act = "request_local_store_investigation"
    assert unsupported_action(act, claim("localized_movement", "observed_pattern"))
    assert not unsupported_action(act, claim("localized_movement", "plausible_explanation"))
    assert not unsupported_action("monitor_next_period", claim("localized_movement", "observed_pattern"))
    # recorded material stockouts in several weeks are direct evidence for a supply check (business scenario 4)
    assert not unsupported_action(
        "investigate_availability", claim("recurring_availability_disruption", "observed_pattern")
    )
    assert unsupported_action(
        "review_regional_demand_assumptions", claim("widespread_movement", "observed_pattern")
    )


def test_verifier_25_enforces_only_its_registered_checks() -> None:
    """R2 and R8 are arm B rules: an unchanged arm A output that acts on an observed pattern still verifies."""
    local = ("localized_movement", "observed_pattern", ("peer_count", "peer_median_ratio"))
    rep = submit(evidence(), [local], action="request_local_store_investigation")
    assert not kinds(rep)


def test_fix7_missing_items_never_reach_the_ai_schema() -> None:
    schema = _for_ruleset(InvestigationSubmission.model_json_schema(), "fix7")
    gaps = schema["properties"]["missing_information"]["items"]["enum"]
    assert not set(RULES_ONLY_MISSING) & set(gaps)


# ------------------------------------------------------------------------------------------------ R5 and R6
@pytest.mark.parametrize(
    ("cause", "findings", "action", "expected"),
    [
        ("level_shift", {"possible_temporary_fluctuation"}, "retain_pending_evidence", "conflicting"),
        ("level_shift", {"persistent_forecast_bias"}, "review_upward_adjustment", "consistent"),
        ("level_shift", {"regional_movement_shared"}, "monitor_next_period", "not_assessed"),
        (
            "event_holiday",
            {"possible_temporary_fluctuation"},
            "retain_pending_evidence",
            "not_assessed",
        ),  # D4
        ("price_change", {"persistent_forecast_bias"}, "review_upward_adjustment", "not_assessed"),
        ("stockout_censoring", {"availability_deterioration"}, "investigate_availability", "consistent"),
        ("stockout_censoring", {"availability_improvement"}, "monitor_next_period", "conflicting"),
        ("noise_no_action", {"persistent_forecast_bias"}, "review_downward_adjustment", "conflicting"),
        ("noise_no_action", set(), "monitor_next_period", "consistent"),
        ("data_error", {"data_quality_concern"}, "escalate_data_quality", "consistent"),
    ],
)
def test_r5_card_consistency(cause: str, findings: set[str], action: str, expected: str) -> None:
    got = card_consistency(cause, dict.fromkeys(findings, "plausible_explanation"), action, True)
    assert got is not None
    assert got["cause"] == expected and got["unresolved"] == (expected == "conflicting")
    assert got["card_cause_role"] == "screening_signal" and got["period"] == "same_week"
    assert card_consistency(None, {}, action, True) is None


def _record(**kw: Any) -> dict[str, Any]:
    base = {
        "investigation_id": "INV-B-M5-X-CA-W263",
        "dataset": "M5",
        "source_type": "deterministic",
        "display_status": "Rule-based, evidence verified",
        "peer_status": "regions_shared",
        "availability_status": "stable",
        "bias_status": {"status": "none"},
        "investigated_period_reason": {"reason": "as_of_week_deviation"},
        "card_consistency": {
            "cause": "consistent",
            "period": "same_week",
            "unresolved": False,
            "recommendation_authoritative": True,
        },
        "evidence_as_of": {"case_cutoff": "2016-05-01"},
        "claim_verification": {"findings": [{"status": "verified"}]},
    }
    return base | kw


def test_r6_contract_refuses_an_unresolved_disagreement_shown_as_authoritative() -> None:
    assert _validate_12([_record()]) == []
    bad = {
        "cause": "conflicting",
        "period": "same_week",
        "unresolved": True,
        "recommendation_authoritative": True,
    }
    assert _validate_12([_record(card_consistency=bad)])
    hidden = bad | {"recommendation_authoritative": False}
    assert _validate_12([_record(card_consistency=hidden)])  # the status must also say UNRESOLVED
    from mfa.planning_outputs.investigation_checks import UNRESOLVED_PREFIX

    shown = _record(
        card_consistency=hidden, display_status=UNRESOLVED_PREFIX + "Rule-based, evidence verified)"
    )
    assert _validate_12([shown]) == []


def test_contract_12_presence_rules() -> None:
    assert _validate_12([_record(card_consistency=None)])  # an M5 investigation needs it
    frn = _record(dataset="FRN", investigated_period_reason=None, card_consistency=None)
    assert _validate_12([frn]) == []
    ai = _record(dataset="FRN", source_type="recorded_ai", peer_status=None, availability_status=None,
                 bias_status=None, evidence_as_of=None, claim_verification=None, investigated_period_reason=None,
                 card_consistency=None)  # fmt: skip
    assert _validate_12([ai]) == []  # a recorded AI answer keeps its own rules
    assert _validate_12([_record(peer_status="somewhere")])


def test_unresolved_wrapper_keeps_the_1_1_meanings_of_the_exception_columns() -> None:
    """ADR-045 D6: the wrapper flags the disagreement; evidence_sufficiency still says how far the investigation got."""
    from mfa.planning_outputs.investigations import display_status
    from mfa.planning_outputs.plan_views import adjustment_text
    from mfa.planning_outputs.ui_export import _sufficiency

    for sufficient, expected in ((True, "sufficient"), (False, "insufficient")):
        plain = display_status("deterministic", "accepted", sufficient)
        wrapped = display_status("deterministic", "accepted", sufficient, unresolved=True)
        assert wrapped.startswith("UNRESOLVED") and plain in wrapped
        assert _sufficiency(plain) == _sufficiency(wrapped) == expected
        assert "disagree" in adjustment_text(None, None, wrapped)
        assert "disagree" not in adjustment_text(None, None, plain)
    assert adjustment_text("awaiting_planner", None, wrapped) == "Change waiting for the planner"
