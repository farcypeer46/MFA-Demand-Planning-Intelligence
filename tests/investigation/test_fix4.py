"""Phase 3 fix4 (controlled recovery): ruled-out hypotheses, findings compared with their signal, cost cap (SYNTHETIC
evidence; no network, no API call)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from mfa.investigation.agent import NOT_HYPOTHESES, submit_tool
from mfa.investigation.cards import build_card, render_markdown
from mfa.investigation.evidence import FindingClaim, InvestigationSubmission, RuledOut
from mfa.investigation.settings import default_settings, settings_for
from mfa.investigation.verification import VerificationReport, verify
from tests.investigation.test_fix2_rules import Book, book, case

S = default_settings()


def signals(**kw: Any) -> Book:
    extra = {
        "store_series_count": kw.pop("series", 40.0),
        "store_share_same_direction": kw.pop("store_share", 0.1),
        "anomalous_discount_days": kw.pop("anomalous", 0.0),
        "promo_field_disagreement_days": kw.pop("disagree", 0.0),
        "sellout_shape_days": kw.pop("sellout", 0.0),
    }
    b = book(**kw)
    for m, v in extra.items():
        b.add(m, v)
    return b


def answer(
    b: Book,
    findings: list[tuple[str, str]] = [("possible_temporary_fluctuation", "forecast_pct_error")],  # noqa: B006
    ruled_out: tuple[tuple[str, str], ...] = (),
    *,
    assessment: str = "observed_pattern",
    codes: tuple[str, ...] = ("E1",),
    ruleset: str = "fix4",
) -> tuple[InvestigationSubmission, VerificationReport]:
    sub = InvestigationSubmission(
        case_id="FRN-S1-P1-W07",
        findings=[
            FindingClaim.model_validate(
                {"finding": f, "assessment": assessment, "supporting_evidence": [b.ids[m]]}
            )
            for f, m in findings
        ],
        evidence_sufficient=False,
        recommended_action="monitor_next_period",
        action_supporting_evidence=[b.ids["forecast_pct_error"]],
        rationale="The planner should look again next week.",
        ruled_out=[
            RuledOut.model_validate({"hypothesis": h, "evidence_against": [b.ids[m]]}) for h, m in ruled_out
        ],
    )
    return sub, verify(sub, b.reg, case(codes=codes), settings=S.model_copy(update={"ruleset": ruleset}))


@pytest.mark.parametrize(
    ("finding", "metric", "without", "with_signal"),
    [
        ("promotion_associated_movement", "activity_share", {}, {"active": 0.4}),
        ("promotion_associated_movement", "activity_share", {}, {"depth": -0.12}),
        ("store_wide_disruption", "store_share_same_direction", {}, {"store_share": 0.6}),
        (
            "store_wide_disruption",
            "store_share_same_direction",
            {"store_share": 0.6, "series": 8},
            {"store_share": 0.6},
        ),
        ("data_quality_concern", "promo_field_disagreement_days", {}, {"disagree": 1.0}),
    ],
)
@pytest.mark.parametrize("assessment", ["observed_pattern", "unconfirmed_hypothesis"])
def test_a_finding_needs_the_signal_it_names(
    finding: str, metric: str, without: dict[str, Any], with_signal: dict[str, Any], assessment: str
) -> None:
    _, bad = answer(signals(**without), [(finding, metric)], assessment=assessment)
    assert bad.state == "rejected" and "finding_without_signal" in bad.counts()
    _, good = answer(signals(**with_signal), [(finding, metric)], assessment=assessment)
    assert good.state == "accepted", good.failures
    _, before = answer(signals(**without), [(finding, metric)], assessment=assessment, ruleset="fix3")
    assert before.state == "accepted"  # the gap this closes


def test_dismissed_hypotheses_are_accepted_only_in_their_own_field() -> None:
    b = signals(change=-0.2, share=0.1, prior=0.3)
    _, ok = answer(
        b,
        ruled_out=(
            ("availability_deterioration", "oos_share_change"),
            ("promotion_associated_movement", "activity_share"),
            ("store_wide_disruption", "store_share_same_direction"),
        ),
    )
    assert ok.state == "accepted", ok.failures
    _, listed = answer(
        b, [("availability_deterioration", "oos_share_change")], assessment="unconfirmed_hypothesis"
    )
    assert listed.state == "rejected"  # nothing is relaxed for findings


@pytest.mark.parametrize(
    ("hypothesis", "metric", "kw", "codes"),
    [
        ("availability_deterioration", "oos_share_change", {}, ("E1",)),
        ("promotion_associated_movement", "discount_depth_change", {"depth": -0.2}, ("E1",)),
        ("localized_movement", "peer_median_ratio", {}, ("E1",)),
        ("widespread_movement", "peer_share_same_direction", {"peers": (10, 0.6, 0.8)}, ("E1",)),
        ("store_wide_disruption", "store_share_same_direction", {"store_share": 0.7}, ("E1",)),
        ("persistent_forecast_bias", "forecast_bias_4wk", {}, ("E1", "E4")),
        ("possible_sales_censoring", "sellout_shape_days", {"sellout": 4.0}, ("E1",)),
        ("data_quality_concern", "anomalous_discount_days", {"anomalous": 2.0}, ("E1",)),
    ],
)
def test_what_the_evidence_shows_cannot_be_ruled_out(
    hypothesis: str, metric: str, kw: dict[str, Any], codes: tuple[str, ...]
) -> None:
    _, rep = answer(signals(**kw), ruled_out=((hypothesis, metric),), codes=codes)
    assert rep.state == "rejected" and "ruled_out_but_shown" in rep.counts(), rep.failures


def test_ruled_out_needs_fitting_registered_evidence_and_no_double_listing() -> None:
    b = signals(change=0.0, share=0.2)
    _, rep = answer(b, ruled_out=(("availability_deterioration", "activity_share"),))
    assert "metric_incompatible_with_finding" in rep.counts()
    _, rep = answer(
        b,
        [("possible_temporary_fluctuation", "forecast_pct_error")],
        (("possible_temporary_fluctuation", "forecast_pct_error"),),
    )
    assert "found_and_ruled_out" in rep.counts()
    sub, _ = answer(b)
    fake = RuledOut(hypothesis="store_wide_disruption", evidence_against=["ev_00000000000000"])
    rep = verify(sub.model_copy(update={"ruled_out": [fake]}), b.reg, case(), settings=S)
    assert "fabricated_evidence_id" in rep.counts()


def test_card_shows_what_was_ruled_out() -> None:
    b = signals()
    sub, rep = answer(b, ruled_out=(("promotion_associated_movement", "activity_share"),))
    assert rep.accepted is not None
    card = build_card(case(), sub, b.reg, status="accepted", arm="D", notice="n")
    text = render_markdown(card)
    assert "- against promotion associated movement (considered and ruled out): activity share = 0%" in text


def test_schema_offers_only_real_hypotheses_and_requires_the_field() -> None:
    schema = submit_tool("", "fix4")["input_schema"]
    assert "ruled_out" in schema["required"]
    names = schema["$defs"]["RuledOut"]["properties"]["hypothesis"]["enum"]
    assert not set(names) & set(NOT_HYPOTHESES) and "promotion_associated_movement" in names


def test_cost_cap_may_only_be_tightened_and_cases_are_the_committed_draw() -> None:
    a, b = settings_for(S, "fix3").agent, settings_for(S, "fix4").agent
    changed = {k for k, v in a.model_dump().items() if getattr(b, k) != v}
    assert changed == {"prompt_version", "fixed_context_prompt_version", "per_case_cost_cap_usd"}
    assert b.per_case_cost_cap_usd == 0.025
    e = S.experiments["fix4"]
    loose = e.model_copy(update={"agent_overrides": {"per_case_cost_cap_usd": 0.5}})
    with pytest.raises(ValueError, match="may not raise"):
        settings_for(S.model_copy(update={"experiments": {"x": loose}}), "x")
    drawn = json.loads(Path("docs/phase3_fix4/development_cases.json").read_text())
    pilot = S.experiments["fix4-pilot1"].cases
    assert pilot == [x["case_id"] for x in drawn["fix4-pilot1"]]
    m = json.loads(Path("docs/phase3_remediation/sampling_manifest.json").read_text())
    assert not {x["case_id"] for k in ("human_sample", "live_ai_sample") for x in m[k]} & set(pilot)


# ------------------------------------------------------------------------ the Store 704 defect (fix3 pilot, arm D)
S704 = "FRN-S704-P23-W07"


def recorded_704() -> dict[str, Any]:
    path = Path("docs/phase3_fix3/live/pilot1/live_ai_progress.jsonl")
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    return next(r for r in rows if r["case_id"] == S704 and r["arm"] == "D")


def test_store_704_record_is_preserved_and_shows_the_defect() -> None:
    row = recorded_704()
    promo = [
        f for f in row["raw_submissions"][-1]["findings"] if f["finding"] == "promotion_associated_movement"
    ]
    assert row["verification"] == "accepted" and promo[0]["assessment"] == "observed_pattern"
    assert (
        "there was no promotion" in row["raw_submissions"][-1]["rationale"]
    )  # right in words, wrong as a finding


def test_store_704_shape_is_rejected_as_a_finding_and_accepted_as_ruled_out() -> None:
    b = signals()
    kept = ("possible_temporary_fluctuation", "forecast_pct_error")
    promo = ("promotion_associated_movement", "activity_share")
    _, wrong = answer(b, [kept, promo])
    assert wrong.state == "rejected" and wrong.counts() == {"finding_without_signal": 1}
    _, right = answer(b, [kept], (promo,))
    assert right.state == "accepted", right.failures


def test_silent_evidence_is_not_read_as_no_promotion() -> None:
    b = book(depth=None, activity=None, active=None)  # type: ignore[arg-type]
    _, rep = answer(
        b, [("promotion_associated_movement", "activity_share")], assessment="unconfirmed_hypothesis"
    )
    assert "finding_without_signal" not in rep.counts()  # missing is unknown, not zero
