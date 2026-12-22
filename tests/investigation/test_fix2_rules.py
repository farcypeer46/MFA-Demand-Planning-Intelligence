"""Phase 3 fix2 regression tests on hand-written evidence (SYNTHETIC values; no database, no API call).

`RULESET` comes from the environment so the same tests can be run against the historical behavior:
    MFA_TEST_RULESET=fix1 pytest tests/investigation/test_fix2_rules.py     (the defect tests must fail)
"""

from __future__ import annotations

import os
from typing import Any

import pytest

from mfa.investigation.arms import rationale_for
from mfa.investigation.assessments import assess, direction_status, revision_status
from mfa.investigation.cards import build_card, format_record, render_markdown
from mfa.investigation.evidence import (
    METRICS,
    EvidenceRegistry,
    FindingClaim,
    InvestigationSubmission,
    StatedFacts,
    make_evidence,
)
from mfa.investigation.settings import default_settings
from mfa.investigation.tools import InvestigationCase, revision_measures, unit_for
from mfa.investigation.verification import VerificationReport, verify

S = default_settings().model_copy(update={"ruleset": os.environ.get("MFA_TEST_RULESET", "fix6")})
C = S.exceptions
FOCAL = ("2024-05-22", "2024-05-28")
PRIOR = ("2024-05-15", "2024-05-21")
NEXT = ("2024-05-29", "2024-06-04")
PEERS = ("peer_count", "peer_median_ratio", "peer_share_same_direction", "peer_share_oos_rise")


def case(direction: str = "down", codes: tuple[str, ...] = ("E1",)) -> InvestigationCase:
    return InvestigationCase.model_validate(
        {
            "case_id": "FRN-S1-P1-W07",
            "dataset": "FRN",
            "product": "product_1",
            "location": "store_1",
            "region": "city_1",
            "week_idx": 7,
            "cutoff_week": 7,
            "period_start": FOCAL[0],
            "period_end": FOCAL[1],
            "investigation_date": FOCAL[1],
            "direction": direction,
            "exception_codes": list(codes),
            "primary_stratum": "x",
            "priority_score": 1.0,
        }
    )


class Book:
    """A registry built from plain numbers; `ids[...]` gives the evidence id to cite."""

    def __init__(self) -> None:
        self.reg = EvidenceRegistry("FRN-S1-P1-W07")
        self.ids: dict[str, str] = {}

    def add(
        self, metric: str, value: float | None, *, week: tuple[str, str] = FOCAL, key: str = "", **kw: Any
    ) -> None:
        peer = metric in PEERS
        r = make_evidence(
            dataset="FRN",
            case_id="FRN-S1-P1-W07",
            tool=kw.pop("tool", "check_availability"),
            role="comparison" if peer else "focal",
            product="product_1",
            location="peers:city_1" if peer else "store_1",
            period_start=week[0],
            period_end=week[1],
            metric=metric,
            value=value,
            unit=unit_for(metric, "FRN"),
            aggregation="x",
            lineage="test",
            params_hash="h",
            **kw,
        )
        self.reg.add([r])
        self.ids[key or metric] = r.evidence_id


def book(
    *,
    change: float | None = 0.30,
    share: float = 0.50,
    prior: float = 0.20,
    material_weeks: float = 5,
    late: float = 3,
    early: float = 2,
    sales: float = 6.0,
    exc: tuple[float | None, float | None] = (8.0, 8.0),
    nxt: tuple[float | None, float | None] | None = (8.0, 7.0),
    peers: tuple[float, float | None, float | None] | None = (10, 1.0, 0.0),
    depth: float = 0.0,
    activity: float = 0.0,
    active: float = 0.0,
) -> Book:
    b = Book()
    b.add("oos_share", prior, week=PRIOR, key="oos_prior")
    b.add("oos_share", share)
    b.add("oos_share_change", change)
    b.add("material_stockout_days", 4)
    b.add("weeks_with_material_stockout", material_weeks)
    b.add("late_stockout_days", late)
    b.add("early_stockout_days", early)
    b.add("weekly_sales", sales, tool="get_sales_history")
    b.add("forecast_pct_error", sales / 8.0 - 1, tool="get_forecast_history")
    b.add("forecast_bias_4wk", 0.3, tool="get_forecast_history")
    for name, week, pair in (("exc", FOCAL, exc), ("next", NEXT, nxt)):
        if pair is None:
            continue
        prev, latest = pair
        d_abs, gap = revision_measures(prev, latest, sales)
        for metric, v in (
            ("forecast_lag2", prev),
            ("forecast_lag1", latest),
            ("forecast_revision_abs", d_abs),
            ("forecast_revision_gap_change", gap),
        ):
            b.add(
                metric,
                v,
                week=week,
                key=f"{name}_{metric}",
                tool="compare_forecast_versions",
                origin=PRIOR[1] if name == "exc" else FOCAL[1],
                target_period=f"{week[0]}..{week[1]}",
            )
    if peers is not None:
        for metric, v in zip(PEERS, (*peers, 0.0), strict=True):
            b.add(metric, v, tool="compare_peer_stores")
    b.add("discount_depth_change", depth, tool="check_promotion_history")
    b.add("activity_share_change", activity, tool="check_promotion_history")
    b.add("activity_share", active, tool="check_promotion_history")
    return b


def check(
    b: Book,
    finding: str = "availability_deterioration",
    assessment: str = "observed_pattern",
    cites: tuple[str, ...] = ("oos_share_change",),
    *,
    against: tuple[str, ...] = (),
    text: str = "Supply should confirm stock before any change is reviewed.",
    action: str = "monitor_next_period",
    sufficient: bool = False,
    direction: str = "down",
    codes: tuple[str, ...] = ("E1",),
    facts: StatedFacts | None = None,
    action_against: tuple[str, ...] = (),
) -> VerificationReport:
    sub = InvestigationSubmission(
        case_id="FRN-S1-P1-W07",
        findings=[
            FindingClaim.model_validate(
                {
                    "finding": finding,
                    "assessment": assessment,
                    "supporting_evidence": [b.ids[c] for c in cites],
                    "contradicting_evidence": [b.ids[c] for c in against],
                }
            )
        ],
        evidence_sufficient=sufficient,
        recommended_action=action,  # type: ignore[arg-type]
        action_supporting_evidence=[b.ids[c] for c in cites],
        action_contradicting_evidence=[b.ids[c] for c in action_against],
        rationale=text,
        stated_facts=facts,
    )
    return verify(sub, b.reg, case(direction, codes), settings=S)


def text_check(b: Book, text: str, direction: str = "down") -> VerificationReport:
    """Only the text can fail: the finding itself is neutral."""
    return check(
        b, "possible_temporary_fluctuation", cites=("forecast_pct_error",), text=text, direction=direction
    )


# ------------------------------------------------------------------------------------------------ A. availability
@pytest.mark.parametrize(
    ("change", "status"),
    [
        (0.15, "worsened"),
        (0.149, "stable"),
        (0.0, "stable"),
        (-0.149, "stable"),
        (-0.15, "improved"),
        (None, "insufficient"),
    ],
)
def test_direction_boundaries(change: float | None, status: str) -> None:
    assert direction_status(change, C.availability_delta) == status


@pytest.mark.parametrize("direction", ["down", "up"])
def test_defect_improved_availability_is_not_deterioration(direction: str) -> None:
    """High-severity claims (S544, S333, S305): recurring stockouts, but the exception week was better."""
    b = book(change=-0.243, share=0.05, prior=0.29)
    rep = check(b, cites=("weeks_with_material_stockout",), codes=("E6",), direction=direction)
    assert rep.state == "rejected" and "availability_direction_contradiction" in rep.counts()


def test_defect_small_improvement_is_not_deterioration() -> None:
    rep = check(book(change=-0.04), cites=("oos_share",))
    assert rep.state == "rejected"


def test_worsening_with_falling_sales_is_accepted() -> None:
    rep = check(book(), action="investigate_availability", text="Stockout share rose while sales fell.")
    assert rep.state == "accepted", rep.failures


@pytest.mark.parametrize(
    ("change", "assessment", "ok"),
    [
        (0.10, "unconfirmed_hypothesis", True),
        (0.10, "observed_pattern", False),
        (0.05, "unconfirmed_hypothesis", False),
    ],
)
def test_defect_small_worsening_is_a_hypothesis_at_most(change: float, assessment: str, ok: bool) -> None:
    assert (check(book(change=change), assessment=assessment).state == "accepted") == ok


@pytest.mark.parametrize(
    ("finding", "change", "weeks", "ok"),
    [
        ("recurring_availability_disruption", -0.24, 5, True),
        ("recurring_availability_disruption", 0.30, 1, False),
        ("availability_improvement", -0.24, 5, True),
        ("availability_improvement", 0.24, 5, False),
        ("stable_availability", 0.05, 5, True),
        ("stable_availability", 0.30, 5, False),
        ("insufficient_availability_evidence", None, 0, True),
        ("insufficient_availability_evidence", 0.30, 0, False),
    ],
)
def test_defect_separate_availability_findings(
    finding: str, change: float | None, weeks: float, ok: bool
) -> None:
    rep = check(book(change=change, material_weeks=weeks), finding, cites=("oos_share",))
    assert (rep.state == "accepted") == ok, rep.failures


def test_defect_recurrence_supports_a_supply_check_and_text_does_not_say_worse() -> None:
    b = book(change=-0.24)
    rep = check(
        b,
        "recurring_availability_disruption",
        cites=("weeks_with_material_stockout",),
        against=("oos_share_change",),
        action="investigate_availability",
        codes=("E6",),
    )
    assert rep.state == "accepted", rep.failures
    f = [
        FindingClaim(finding=x, assessment="observed_pattern", supporting_evidence=["a"])
        for x in ("recurring_availability_disruption", "availability_improvement")
    ]
    text = rationale_for("investigate_availability", f, S.ruleset)
    assert "improved" in text and "worsened" not in text


@pytest.mark.parametrize(
    ("text", "change", "ok"),
    [
        ("Sales fell while stockout hours rose.", 0.30, True),
        ("Sales fell while stockout hours rose.", -0.30, False),
        ("Sales rose as stockouts eased.", -0.30, True),
        ("Sales rose as stockouts eased.", 0.30, False),
        ("Sales rose as availability recovered.", 0.02, False),
        ("Stockout share did not rise.", 0.02, True),
        ("Stockout share did not rise.", 0.30, False),
        ("Availability recovered after April and sales followed.", 0.06, True),  # another period
        ("Stockouts rose at most peers.", -0.30, True),  # another place
    ],
)
def test_defect_direction_statements_in_text(text: str, change: float, ok: bool) -> None:
    rep = text_check(book(change=change), text)
    assert ("availability_direction_contradiction" not in rep.counts()) == ok, rep.failures


# ------------------------------------------------------------------------------------------------ B. timing
@pytest.mark.parametrize(
    "text",
    [
        "Stockouts were concentrated late in the week.",
        "Stockouts were concentrated late in the latest week.",
        "Late-week stockouts may hide demand.",
        "Out-of-stock hours rose at the end of the week.",
        "Stockouts fell mostly on the weekend.",
        "Trading-hour stockouts rose and were concentrated early in the week.",
    ],
)
def test_defect_within_week_timing_is_rejected(text: str) -> None:
    rep = text_check(book(), text)
    assert rep.state == "rejected" and "within_week_timing_unsupported" in rep.counts()


@pytest.mark.parametrize(
    ("text", "late", "early", "ok"),
    [
        ("Stockouts mostly began in the afternoon.", 5, 0, True),
        ("Stockouts mostly began in the morning.", 5, 0, False),
        ("Stockouts mostly began in the morning.", 0, 5, True),
        ("Stockouts mostly began in the afternoon.", 0, 5, False),
        ("Stockout share rose in the latest week.", 5, 0, True),
        ("Final-week stockout share rose well above baseline.", 5, 0, True),
    ],
)
def test_defect_time_of_day_follows_the_hours(text: str, late: float, early: float, ok: bool) -> None:
    assert (text_check(book(late=late, early=early), text).state == "accepted") == ok


def test_defect_timing_metrics_are_defined_as_hour_of_day() -> None:
    b = book()
    for m in ("late_stockout_days", "early_stockout_days"):
        assert "Hour of the day only" in METRICS[m].description
        line = format_record(b.reg.records[b.ids[m]], S.ruleset)
        assert line.startswith(m.replace("_", " ")) and "not day of week" in line


# ------------------------------------------------------------------------------------------------ C. revisions
@pytest.mark.parametrize(
    ("prev", "latest", "sales", "status"),
    [
        (4.50, 4.05, 5.70, "away_from_sales"),
        (10.50, 11.12, 13.0, "toward_sales"),
        (5.95, 6.22, 3.80, "away_from_sales"),
        (8.0, 4.0, 6.0, "equal_distance"),
        (8.0, 8.0, 6.0, "unchanged"),
        (0.0, 2.0, 6.0, "toward_sales"),  # a zero forecast is a value, not missing
        (2.0, 0.0, 0.0, "toward_sales"),
        (None, 5.0, 6.0, "unavailable"),
        (5.0, 6.0, None, "unavailable"),
    ],
)
def test_revision_status(prev: float | None, latest: float | None, sales: float | None, status: str) -> None:
    d_abs, gap = revision_measures(prev, latest, sales)
    assert revision_status(d_abs, gap, C.revision_unchanged_abs) == status


RESPONDING = "forecast_revision_already_responding"


def test_defect_revision_away_from_sales_is_not_responding() -> None:
    """High-severity claim (S305): next week 4.50 -> 4.05 while sales were 5.70."""
    b = book(sales=5.70, exc=(4.2, 4.5), nxt=(4.50, 4.05))
    rep = check(b, RESPONDING, cites=("next_forecast_lag1",), direction="up")
    assert rep.state == "rejected" and "revision_direction_contradiction" in rep.counts()


def test_revision_toward_sales_is_responding() -> None:
    assert check(book(), RESPONDING, cites=("next_forecast_lag1",)).state == "accepted"


def test_defect_wrong_target_week_is_rejected() -> None:
    rep = check(book(exc=(9.0, 8.0)), RESPONDING, cites=("exc_forecast_lag1",))
    assert "revision_target_mismatch" in rep.counts()


def test_defect_missing_next_week_version_cannot_respond() -> None:
    rep = check(book(nxt=(None, 7.0)), RESPONDING, cites=("next_forecast_lag1",))
    assert rep.state == "rejected"


@pytest.mark.parametrize(
    ("text", "nxt", "ok"),
    [
        ("The forecast was not revised.", (10.50, 11.12), False),
        ("The forecast was not revised.", (8.0, 8.0), True),
        ("The latest forecast was revised down.", (8.0, 7.0), True),
        ("The latest forecast was revised upward.", (8.0, 7.0), False),
        ("The forecast already moved toward the latest level.", (4.5, 5.0), False),
        ("Product sales have stepped up.", (8.0, 7.0), True),  # not about the forecast
    ],
)
def test_defect_revision_statements_in_text(text: str, nxt: tuple[float, float], ok: bool) -> None:
    rep = text_check(book(sales=4.0, exc=nxt, nxt=nxt), text)  # both weeks agree: no ambiguity about the week
    assert (rep.state == "accepted") == ok, rep.failures
    assert ("revision_direction_contradiction" not in rep.counts()) == ok, rep.failures


# ------------------------------------------------------------------------------------------------ D. peers
@pytest.mark.parametrize(
    ("peers", "direction", "status"),
    [
        ((10, 0.91, 0.1), "down", "localized"),
        ((10, 0.90, 0.1), "down", "mixed"),
        ((10, 1.40, 0.0), "down", "localized"),  # peers moved the other way
        ((10, 0.04, 1.0), "down", "widespread"),
        ((3, 0.60, 0.67), "down", "mixed"),  # fewer than 5 stores in total
        ((4, 0.60, 0.50), "down", "widespread"),
        ((2, None, None), "down", "insufficient"),
        ((10, 1.09, 0.1), "up", "localized"),
        ((10, 1.24, 0.3), "up", "mixed"),
        (None, "down", "not_checked"),
    ],
)
def test_peer_status_boundaries(peers: Any, direction: str, status: str) -> None:
    a = assess(book(peers=peers).reg.records.values(), case(direction), C)
    assert a.peers.status == status


@pytest.mark.parametrize("peers", [(14, 0.04, 1.0), (10, 0.74, 0.40), (8, 0.49, 0.62)])
def test_defect_localized_with_moving_peers_is_rejected(peers: Any) -> None:
    rep = check(book(peers=peers), "localized_movement", cites=("peer_count",))
    assert rep.state == "rejected" and "peer_evidence_contradiction" in rep.counts()


def test_defect_qualified_hypothesis_needs_counter_evidence_and_a_mixed_pattern() -> None:
    def run(peers: Any, against: tuple[str, ...]) -> str:
        return check(
            book(peers=peers),
            "localized_movement",
            "unconfirmed_hypothesis",
            ("peer_count",),
            against=against,
        ).state

    assert run((10, 0.80, 0.30), ("peer_median_ratio",)) == "accepted"
    assert run((10, 0.80, 0.30), ()) == "rejected"
    assert run((10, 0.49, 0.62), ("peer_median_ratio",)) == "rejected"


@pytest.mark.parametrize(
    ("finding", "peers", "ok"),
    [
        ("localized_movement", (10, 1.0, 0.0), True),
        ("widespread_movement", (10, 0.5, 0.8), True),
        ("widespread_movement", (10, 1.0, 0.0), False),
        ("localized_movement", (2, None, None), False),
    ],
)
def test_defect_peer_findings_match_the_pattern(finding: str, peers: Any, ok: bool) -> None:
    assert (check(book(peers=peers), finding, cites=("peer_count",)).state == "accepted") == ok


def test_defect_local_availability_is_not_local_sales() -> None:
    b = book(peers=(10, 0.5, 0.8))
    a = assess(b.reg.records.values(), case(), C)
    assert a.availability.scope == "this_location" and a.peers.status == "widespread"
    assert text_check(b, "The stockout problem is specific to this store.").state == "accepted"
    assert text_check(b, "The drop is confined to this store.").state == "rejected"


# ------------------------------------------------------------------------------------------------ E. causes, precision
@pytest.mark.parametrize(
    ("text", "direction", "change", "ok"),
    [
        ("The drop mostly reflects censored sales rather than lower demand.", "down", 0.3, False),
        ("The drop may reflect censored sales rather than lower demand.", "down", 0.3, True),
        ("The baseline holds a promotion-driven spike.", "down", 0.3, False),
        ("The baseline may hold a promotion-driven spike.", "down", 0.3, True),
        ("The promotion explains the rise.", "up", 0.0, False),
        ("The promotion may explain the rise.", "up", 0.0, True),
        ("The rise reflects recovered availability.", "up", -0.3, False),
        ("The rise may partly reflect recovered availability.", "up", -0.3, True),
        ("Stockouts have fallen, so availability does not explain the rise.", "up", -0.3, False),
        ("Stockouts are stable, so availability does not explain the rise.", "up", 0.0, True),
        ("Stockouts have fallen, so availability does not explain the drop.", "down", -0.3, True),
        ("This is a permanent change.", "down", 0.0, False),
        ("One week is not enough to call it a permanent change.", "down", 0.0, True),
        ("Demand was lost.", "down", 0.3, False),
    ],
)
def test_defect_conclusions_need_qualification(text: str, direction: str, change: float, ok: bool) -> None:
    rep = text_check(book(change=change), text, direction)
    assert (rep.state == "accepted") == ok, rep.failures
    if not ok:  # the wording is replaced, the verified findings stay, the original is kept
        assert rep.state == "repaired" and rep.accepted is not None
        assert rep.accepted.rationale != text and rep.original_rationale == text


@pytest.mark.parametrize(
    ("text", "share", "prior", "active", "ok"),
    [
        ("Sales fell over two weeks while stockout hours were zero.", 0.0, 0.036, 0.0, False),
        ("Sales fell over two weeks while stockout hours were zero.", 0.0, 0.0, 0.0, True),
        ("There were no stockouts in the latest week.", 0.0, 0.3, 0.0, True),
        ("There were no stockouts in the latest week.", 0.01, 0.3, 0.0, False),
        ("No promotion was recorded.", 0.0, 0.0, 0.14, False),
        ("No promotion was recorded.", 0.0, 0.0, 0.0, True),
        ("No stockout or promotion explains the drop.", 0.2, 0.2, 0.5, True),
    ],
)
def test_defect_zero_means_zero(text: str, share: float, prior: float, active: float, ok: bool) -> None:
    rep = text_check(book(change=share - prior, share=share, prior=prior, active=active), text)
    assert ("zero_claim_contradicted" not in rep.counts()) == ok, rep.failures


def test_defect_stated_facts_are_compared_exactly() -> None:
    good = assess(book().reg.records.values(), case(), C).facts()
    assert good.model_dump() == {
        "availability_direction": "worsened",
        "exception_week_revision": "unchanged",
        "next_week_revision": "toward_sales",
        "peer_pattern": "localized",
        "stockout_duration": "not_checked",
    }
    assert check(book(), facts=good).state == "accepted"
    assert check(book(), facts=good.model_copy(update={"peer_pattern": "not_checked"})).state == "accepted"
    for wrong in ({"availability_direction": "improved"}, {"next_week_revision": "away_from_sales"}):
        rep = check(book(), facts=good.model_copy(update=wrong))
        assert rep.state == "rejected" and "stated_fact_mismatch" in rep.counts()


# ------------------------------------------------------------------------------------------------ F. adjustments, ids
def adjust(b: Book, *, against: tuple[str, ...] = (), direction: str = "down") -> VerificationReport:
    return check(
        b,
        "persistent_forecast_bias",
        cites=("forecast_bias_4wk",),
        action=f"review_{direction}ward_adjustment",
        sufficient=True,
        direction=direction,
        action_against=against,
    )


def test_defect_adjustment_must_show_the_promotion_withdrawal() -> None:
    """Card row 22 (S624): a downward review that left out a promotion ending in the same weeks."""
    b = book(change=0.0, depth=-0.18, activity=-0.43)
    rep = adjust(b)
    assert rep.state == "rejected" and "omitted_counter_evidence" in rep.counts()
    assert adjust(b, against=("discount_depth_change",)).state == "accepted"
    assert adjust(book(change=0.0, depth=0.18)).state == "accepted"  # promotion moved the other way


def test_defect_adjustment_must_show_an_availability_change() -> None:
    assert adjust(book(change=0.30)).state == "rejected"
    assert adjust(book(change=0.30), against=("oos_share_change",)).state == "accepted"
    assert adjust(book(change=-0.30), direction="up").state == "rejected"


def test_defect_adjustment_needs_both_checks() -> None:
    b = book(change=0.0)
    b.reg.records = {k: r for k, r in b.reg.records.items() if r.tool != "check_promotion_history"}
    assert "adjustment_without_required_checks" in adjust(b).counts()


def test_defect_conflicting_promotion_and_availability_signals_are_both_shown() -> None:
    b = book(change=0.30, depth=-0.18)
    assert adjust(b, against=("discount_depth_change",)).state == "rejected"  # availability still missing
    both = adjust(b, against=("discount_depth_change", "oos_share_change"))
    # fix6: two competing explanations are conflicting evidence, so an adjustment cannot rest on "sufficient" evidence
    assert both.state == "rejected" and set(both.counts()) == {"abstention_inconsistent"}


def test_equal_scenarios_keep_their_own_ids_and_stay_visible() -> None:
    b = book()
    for sc in "ABC":
        b.add(
            "scenario_forecast",
            9.0,
            week=NEXT,
            key=sc,
            tool="compare_alternative_actions",
            origin=FOCAL[1],
            target_period=f"{NEXT[0]}..{NEXT[1]}",
            scenario=sc,
            note=f"{sc} option; SIMULATED DECISION",
        )
    assert len({b.ids[x] for x in "ABC"}) == 3
    rep = check(b)
    assert rep.accepted is not None
    card = build_card(case(), rep.accepted, b.reg, status="accepted", arm="C", notice="n", settings=S)
    assert [x.text.split("(")[1][0] for x in card.alternative_actions] == ["A", "B", "C"]


def test_defect_card_shows_computed_status_lines() -> None:
    b = book(change=-0.24, nxt=(4.5, 4.05), sales=5.7)
    rep = check(b, "possible_temporary_fluctuation", cites=("forecast_pct_error",))
    assert rep.accepted is not None
    card = build_card(case(), rep.accepted, b.reg, status="accepted", arm="C", notice="n", settings=S)
    md = render_markdown(card)
    assert "better than the 4 weeks before; stockouts recur" in md
    assert "next-week forecast moved away from exception-week sales" in md
