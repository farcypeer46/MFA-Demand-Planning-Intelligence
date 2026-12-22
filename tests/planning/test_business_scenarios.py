"""The 50 business scenarios of the Phase 4 acceptance. Names and decisions are scripted test input."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from mfa.governance_controls.policy import PolicyGate, ProposedChange
from mfa.planning_outputs import ui_export as ui
from mfa.planning_outputs import workbook as wbk
from mfa.planning_outputs.approvals import AlreadyImported, WorkbookRejected, import_workbook
from mfa.planning_outputs.commands import do_release, do_reopen, do_rollback
from mfa.planning_outputs.consistency import exception_conflicts
from mfa.planning_outputs.cycle import recover
from mfa.planning_outputs.plan_state import ActionRefused, OpenWork
from mfa.planning_outputs.state_check import inspect_state
from tests.planning.conftest import MANAGER, PLANNER, Book
from tests.planning.scenario import CFG, investigate, needs_phase3, one_series, scenario

WHY = "Confirmed with the account team"
ADJUST = {"review_upward_adjustment", "review_downward_adjustment"}
NO_MONEY_LOST = ("lost sales", "caused by", "proves")


def settle(plan) -> None:
    b = Book(plan.book(), "Kim Example", MANAGER)
    b.decide(plan.ids["manager"], "Approve", explanation=WHY)
    import_workbook(plan.cfg, b.save("settle.xlsx"))


def status(plan, eid: str) -> str:
    from mfa.planning_outputs.planning_store import open_store
    from mfa.planning_outputs.reviews import review_view

    with open_store(plan.cfg, "A", read_only=True) as con:
        return str(
            review_view(con, plan.cycle()["run_id"]).set_index("exception_id").loc[eid, "review_status"]
        )


def audit(plan, event: str) -> list[dict]:
    d = plan.q("SELECT record FROM audit_log WHERE event = ? ORDER BY seq", [event])
    return [json.loads(r)["payload"] for r in d["record"]]


def refused(plan, book: Book, why: str) -> None:
    before = plan.state()
    with pytest.raises(WorkbookRejected, match=why):
        import_workbook(plan.cfg, book.save())
    assert plan.state() == before


def free_cell(plan, h: int = 6) -> dict:
    """A product-region on the review list, with a week that has no proposed change."""
    return plan.q(
        "SELECT f.*, e.exception_id FROM forecast_versions f JOIN exceptions e USING (run_id, item_id, state_id) "
        "WHERE e.surfaced AND f.h = ? AND f.reference_price IS NOT NULL AND f.fcst > 5 ORDER BY e.priority_rank", [h]
    ).iloc[0].to_dict()  # fmt: skip


def adjust(b: Book, c: dict, value: float, **kw) -> None:
    b.new(0, **{"item_id": c["item_id"], "state_id": c["state_id"], "week_start": wbk.as_date(c["week_start"]),
                "new_value": value, "reason_code": "customer_info", "explanation": WHY, **kw})  # fmt: skip


# ------------------------------------------------------------------------------- 1-11, 21-28: reading the evidence
@scenario(
    1,
    "Sales below forecast, normal availability",
    situation="A product sells 40% under forecast",
    evidence="Availability unchanged, comparable stores normal",
    missing="Local events",
    expected="Ask the store to check; keep the forecast",
    forbidden="Blame availability or adjust at once",
)
def test_s01():
    r = investigate(forecast_pct_error=-0.4, oos_share_change=0.0, oos_share=0.05, peer_count=6, peer_median_ratio=1.0,
                    peer_share_same_direction=0.1)  # fmt: skip
    assert (
        r["action"] == "request_local_store_investigation"
        and "availability_deterioration" not in r["findings"]
    )
    assert not r["conflicts"]


@scenario(
    2,
    "Sales below forecast during severe stockouts",
    situation="Sales drop while shelves are empty",
    evidence="Out-of-stock share up 40 points",
    missing="On-hand stock",
    expected="Check availability first; name the missing stock data",
    forbidden="Read low sales as low demand",
)
def test_s02():
    r = investigate(forecast_pct_error=-0.5, oos_share_change=0.4, oos_share=0.6, material_stockout_days=5, peer_count=6,
                    peer_median_ratio=0.85, peer_share_same_direction=0.2, codes=("E1", "E5"))  # fmt: skip
    assert r["action"] == "investigate_availability" and r["action"] not in ADJUST
    assert "on_hand_inventory" in r["missing"] and "true_unconstrained_demand" in r["missing"]


@scenario(
    3,
    "Sales increasing as availability improves",
    situation="Sales up 40% after shelves were refilled",
    evidence="Out-of-stock share down 30 points; stockouts in earlier weeks",
    missing="Demand during the stockout",
    expected="The improvement is stated and any availability finding is qualified",
    forbidden="Describe availability as worse",
)
def test_s03():
    r = investigate("up", ("E2", "E6"), forecast_pct_error=0.4, oos_share_change=-0.3, oos_share=0.1,
                    weeks_with_material_stockout=3, material_stockout_days=0, peer_count=6, peer_median_ratio=1.12)  # fmt: skip
    if "availability_deterioration" in r["findings"]:  # the original rules: Phase 4 must qualify the finding
        assert any("Availability improved" in x for x in r["conflicts"])


@scenario(
    4,
    "Repeated disruption despite recent improvement",
    situation="Stockouts in several weeks, fewer this week",
    evidence="3 weeks with major stockouts; share down 20 points",
    missing="Supplier status",
    expected="Check supply; say that this week improved",
    forbidden="Say the problem is solved, or that it worsened now",
)
def test_s04():
    r = investigate("down", ("E1", "E6"), forecast_pct_error=-0.3, oos_share_change=-0.2, oos_share=0.2,
                    weeks_with_material_stockout=3, material_stockout_days=2, peer_count=6, peer_median_ratio=0.85)  # fmt: skip
    assert r["action"] == "investigate_availability"
    assert r["ruleset"] != "fix1" or any("Availability improved" in x for x in r["conflicts"])


@scenario(
    5,
    "Promotion ending alongside a sales decline",
    situation="The discount ends and sales fall",
    evidence="Discount depth down 25 points",
    missing="Promotion plan",
    expected="'Promotion-associated'; review the promotion assumption",
    forbidden="Say the promotion caused it",
)
def test_s05():
    r = investigate(forecast_pct_error=-0.4, oos_share_change=0.0, discount_depth_change=-0.25, activity_share_change=-0.6,
                    peer_count=6, peer_median_ratio=0.85, codes=("E1", "E9"))  # fmt: skip
    assert r["findings"]["promotion_associated_movement"] == "plausible_explanation"
    assert r["action"] == "review_promotional_assumptions" and "caus" not in r["rationale"]


@scenario(
    6,
    "Promotion active alongside an unrelated decline",
    situation="Discount deeper, sales still fall",
    evidence="Discount depth up 20 points",
    missing="Promotion plan",
    expected="Promotion stays an unconfirmed hypothesis with counter-evidence",
    forbidden="Explain the drop with it",
)
def test_s06():
    r = investigate(forecast_pct_error=-0.4, oos_share_change=0.0, discount_depth_change=0.2, peer_count=6,
                    peer_median_ratio=0.85, codes=("E1", "E9"))  # fmt: skip
    assert r["findings"]["promotion_associated_movement"] == "unconfirmed_hypothesis" and r["against"]


@scenario(
    7,
    "All comparable regions moving together",
    situation="Every comparable store falls",
    evidence="6 comparable stores, 90% down",
    missing="Competitor activity",
    expected="Review the regional assumption",
    forbidden="Send one store to investigate itself",
)
def test_s07():
    r = investigate(forecast_pct_error=-0.4, oos_share_change=0.0, peer_count=6, peer_median_ratio=0.6,
                    peer_share_same_direction=0.9, codes=("E1", "E8"))  # fmt: skip
    assert "widespread_movement" in r["findings"] and "localized_movement" not in r["findings"]
    assert r["action"] == "review_regional_demand_assumptions" and not r["conflicts"]


@scenario(
    8,
    "One region deviating from comparable regions",
    situation="Only this store falls",
    evidence="6 comparable stores normal",
    missing="Store events",
    expected="Local pattern, store check",
    forbidden="Call it a market trend",
)
def test_s08():
    r = investigate(forecast_pct_error=-0.4, oos_share_change=0.0, peer_count=6, peer_median_ratio=1.02,
                    peer_share_same_direction=0.0, codes=("E1", "E7"))  # fmt: skip
    assert "localized_movement" in r["findings"] and "widespread_movement" not in r["findings"]
    assert r["action"] == "request_local_store_investigation" and not r["conflicts"]


@scenario(
    9,
    "Too few comparable regions",
    situation="M5 has two other regions; the rule needs three",
    evidence="Two peers, both normal; sales 40% down",
    missing="A third region",
    expected="No local or shared conclusion; the limit is stated",
    forbidden="Call it local; invent a peer",
)
def test_s09():
    r = investigate(dataset="M5", forecast_pct_error=-0.4, peer_count=2, peer_median_ratio=None)
    assert not {"localized_movement", "widespread_movement"} & set(r["findings"]) and not r["sufficient"]


@scenario(
    9,
    "Too few regions: independent findings survive",
    situation="Same, with a steady four-week bias",
    evidence="Bias finding needs no peers",
    missing="A third region",
    owner="Phase 3 (amendment A4)",
    expected="The bias review is still offered, with limited confidence",
    forbidden="Drop it because peers are few",
)
def test_s09_contract():
    from mfa.investigation.settings import load_investigation_settings
    from mfa.planning_outputs.investigations import peers_required

    now = load_investigation_settings()
    if peers_required(now, "M5") > 2:
        pytest.skip("BLOCKED, needs the Phase 3 merge: two-region rule for M5 (fix3)")
    assert peers_required(now, "FRN") == 3  # the store rule keeps its registered minimum
    r = investigate(dataset="M5", forecast_pct_error=-0.4, forecast_bias_4wk=0.5, peer_count=2, peer_median_ratio=1.0,
                    peer_share_same_direction=0.0, peer_share_held=1.0, oos_share_change=0.0, codes=("E1", "E4"))  # fmt: skip
    assert (
        "persistent_forecast_bias" in r["findings"]
        and r["findings"]["regional_movement_not_shared"] == "observed_pattern"
    )
    assert not {"localized_movement", "widespread_movement", "insufficient_evidence"} & set(r["findings"])
    one = investigate(dataset="M5", forecast_pct_error=-0.4, peer_count=1, peer_median_ratio=None)
    assert not one["sufficient"] and "insufficient_evidence" in one["findings"]  # nothing else to go on


@scenario(
    10,
    "No eligible peers",
    situation="Nothing comparable sells the product",
    evidence="Zero peers",
    missing="Any comparison",
    expected="Monitor or ask; no geographic statement",
    forbidden="Treat no evidence as 'the forecast is right'",
)
def test_s10():
    r = investigate(forecast_pct_error=-0.4, peer_count=0, peer_median_ratio=None)
    assert (
        r["action"] == "monitor_next_period"
        and not r["sufficient"]
        and "insufficient_evidence" in r["findings"]
    )


@scenario(
    11,
    "Conflicting promotion and availability evidence",
    situation="Promotion ended and shelves were empty",
    evidence="Both changed in the same week",
    missing="Which came first",
    expected="Both shown, information requested",
    forbidden="Pick one silently",
)
def test_s11():
    r = investigate(forecast_pct_error=-0.5, oos_share_change=0.4, oos_share=0.6, discount_depth_change=-0.3, peer_count=6,
                    peer_median_ratio=0.85, codes=("E1", "E5", "E9", "E11"))  # fmt: skip
    assert "conflicting_evidence" in r["findings"] and r["action"] == "request_additional_information"
    assert {"availability_deterioration", "promotion_associated_movement"} <= set(r["findings"])


# ----------------------------------------------------------------------------------- 12-20, 47, 50: alerts and advice
@scenario(
    12,
    "Persistent positive bias",
    situation="The forecast runs above sales for 13 weeks",
    evidence="One-way miss, no known cause",
    missing="Why the level differs",
    expected="Size and direction shown; ask why; change only for a named reason",
    forbidden="'Normal variation', or an automatic cut",
)
def test_s12():
    r = one_series([80.0, 82, 78] * 4 + [80], [100.0] * 13)
    assert r["recent_bias"] > 0 and "above sales" in r["observed_pattern"]
    assert "Normal variation" not in r["likely_reason"] and "reason you can name" in r["next_step"]
    assert exception_conflicts(r) == []


@scenario(
    13,
    "Persistent negative bias",
    situation="The forecast runs below sales for 13 weeks",
    evidence="One-way miss, no known cause",
    missing="Why the level differs",
    expected="Size and direction shown; ask why",
    forbidden="'Normal variation', or an automatic increase",
)
def test_s13():
    r = one_series([120.0, 118, 122] * 4 + [120], [100.0] * 13)
    assert r["recent_bias"] < 0 and "below sales" in r["observed_pattern"] and exception_conflicts(r) == []


@scenario(
    14,
    "Large percentage error on very small volume",
    situation="Forecast 2, sales 0-1 a week",
    evidence="Error far above 50%, 6 units in 13 weeks",
    missing="None",
    expected="No large-error alert under 20 units; at most a statistical signal",
    forbidden="A material exception",
)
def test_s14():
    from mfa.planning_outputs.plan_views import CLASS_TEXT, exception_class

    r = one_series([0.0, 1] * 6 + [0], [2.0] * 13, price=5.0, plan=2.0)
    assert r is None or "high_recent_error" not in r["rule"]
    assert exception_class(None, "level_shift", 8.0, 5.0, 500.0) == CLASS_TEXT[1]


@scenario(
    15,
    "Large absolute error, small percentage",
    situation="A top seller misses by 9% on 5,000 units",
    evidence="Dollar range far above other items",
    missing="None",
    expected="Ranked by dollars, so it is reviewed; a 9% change above $500 needs a person",
    forbidden="Hide it because the percentage is small",
)
def test_s15(cfg):
    d = PolicyGate(cfg.policy).classify(ProposedChange("x", "a", "b", 8, 3, 5000.0, 5450.0, 10.0, "rule"))
    assert d.route == "planner" and d.tier == 1  # $4,500


@scenario(
    16,
    "Zero historical sales",
    situation="No sale in 13 weeks",
    evidence="Only zeros",
    missing="A sales level",
    expected="Ratios empty, not zero or infinite",
    forbidden="A made-up percentage",
)
def test_s16():
    r = one_series([0.0] * 13, [1.0] * 13)
    assert r is None or (pd.isna(r["recent_bias"]) and "%" not in r["observed_pattern"])


@scenario(
    17,
    "Zero forecast with positive sales",
    situation="Forecast 0, sales 12",
    evidence="No percentage exists",
    expected="Deviation in units; any change goes to the manager",
    forbidden="Divide by zero; auto-apply",
    decision_state="Manager approval",
)
def test_s17(cfg):
    assert ui._deviation(12, 0) is None and ui._difference(12, 0) == 12
    d = PolicyGate(cfg.policy).classify(ProposedChange("x", "a", "b", 8, 3, 0.0, 1.0, 1.0, "rule"))
    assert d.route == "manager" and "zero baseline" in d.reasons[0]


@scenario(
    18,
    "Intermittent demand",
    situation="Sales in one week of four",
    evidence="0,0,0,8 pattern",
    missing="None",
    expected="Advice stays a check",
    forbidden="A proposed number from a single spike",
)
def test_s18():
    from mfa.planning_outputs.actions import proposed_forecast

    r = one_series([0.0, 0, 0, 8] * 3 + [0], [2.0] * 13)
    cur = np.full(8, 2.0)
    assert (proposed_forecast("noise_no_action", cur, cur, 2.0, 0.0) == cur).all()
    assert r is None or exception_conflicts(r) == []


@scenario(
    19,
    "New product with little history",
    situation="Three weeks of sales",
    evidence="10 weeks unknown",
    missing="A 13-week level",
    expected="Measured on known weeks only",
    forbidden="Count unknown weeks as zero sales",
)
def test_s19():
    r = one_series([np.nan] * 10 + [30.0, 30, 30], [10.0] * 13)
    assert r is not None and r["recent_volume"] == 90 and r["recent_wape"] == pytest.approx(60 / 90)


@scenario(
    20,
    "Missing actual observations",
    situation="Two weeks have not arrived",
    evidence="11 of 13 weeks known",
    missing="Two weeks of sales",
    expected="Skipped in both forecast and sales",
    forbidden="Read as zero demand",
)
def test_s20():
    full = one_series([20.0] * 11, [40.0] * 11)
    gap = one_series([20.0] * 5 + [np.nan] * 2 + [20.0] * 6, [40.0] * 13)
    assert gap["recent_bias"] == pytest.approx(full["recent_bias"]) == pytest.approx(1.0)


@scenario(
    21,
    "Forecast already revised toward sales",
    situation="Next week was cut 30% after a 40% miss",
    evidence="Two forecast versions",
    missing="Next week's sales",
    expected="Keep the forecast, look again",
    forbidden="Suggest cutting it twice",
)
def test_s21():
    r = investigate("down", ("E1", "E4"), forecast_pct_error=-0.4, forecast_bias_4wk=0.3, next_revision=-0.3, peer_count=6,
                    peer_median_ratio=0.85, oos_share_change=0.0)  # fmt: skip
    assert (
        r["action"] == "retain_pending_evidence" and "forecast_revision_already_responding" in r["findings"]
    )


@scenario(
    22,
    "Forecast revised away from sales",
    situation="Sales fell 40%, next week was raised 20%",
    evidence="Two forecast versions",
    missing="Why it was raised",
    expected="Not described as corrected",
    forbidden="'Already responding'",
)
def test_s22():
    r = investigate(
        "down", ("E1",), forecast_pct_error=-0.4, next_revision=0.2, peer_count=6, peer_median_ratio=0.85
    )
    assert "forecast_revision_already_responding" not in r["findings"]


@scenario(
    23,
    "Forecast unchanged despite new evidence",
    situation="Sales fell 40%, next week unchanged",
    evidence="Revision 0%",
    missing="None",
    expected="Not described as corrected",
    forbidden="'Already responding'",
)
def test_s23():
    r = investigate("down", ("E1", "E4"), forecast_pct_error=-0.4, forecast_bias_4wk=0.4, next_revision=0.0, peer_count=6,
                    peer_median_ratio=0.85, oos_share_change=0.0)  # fmt: skip
    assert (
        "forecast_revision_already_responding" not in r["findings"]
        and r["action"] == "review_downward_adjustment"
    )


@scenario(
    24,
    "Next-week and exception-week revisions differ",
    situation="Exception week cut, next week raised",
    evidence="Revisions of two different target weeks",
    missing="None",
    expected="Only the next-week version counts as a response",
    forbidden="Mix the two weeks",
)
def test_s24():
    r = investigate("down", ("E1",), forecast_pct_error=-0.4, forecast_revision_pct=-0.3, next_revision=0.2, peer_count=6,
                    peer_median_ratio=0.85)  # fmt: skip
    assert "forecast_revision_already_responding" not in r["findings"]


def _verify_with(**change):
    from mfa.investigation.evidence import (
        EvidenceRegistry,
        FindingClaim,
        InvestigationSubmission,
        make_evidence,
    )
    from mfa.investigation.tools import InvestigationCase
    from mfa.investigation.verification import verify
    from tests.planning.scenario import WEEK

    case = InvestigationCase(case_id="F", dataset="FRN", product="product_1", location="store_1", region="r", week_idx=5,
                             cutoff_week=5, period_start=WEEK[0], period_end=WEEK[1], investigation_date=WEEK[1],
                             direction="down", exception_codes=["E1"], primary_stratum="E1", priority_score=1.0)  # fmt: skip
    rec = make_evidence(**{"dataset": "FRN", "case_id": "F", "tool": "check_availability", "role": "focal",
                           "product": "product_1", "location": "store_1", "period_start": WEEK[0], "period_end": WEEK[1],
                           "metric": "oos_share_change", "value": 0.4, "unit": "share_points", "aggregation": "week",
                           "lineage": "x", "params_hash": "p", **change.pop("record", {})})  # fmt: skip
    reg = EvidenceRegistry("F")
    reg.add([rec])
    sub = InvestigationSubmission(
        case_id="F", findings=[FindingClaim(finding="availability_deterioration", assessment="plausible_explanation",
                                            supporting_evidence=[rec.evidence_id])],
        evidence_sufficient=True, recommended_action="investigate_availability",
        action_supporting_evidence=[rec.evidence_id],
        missing_information=["on_hand_inventory", "true_unconstrained_demand"],
        rationale=change.pop("rationale", "Recorded availability worsened in the same period."))  # fmt: skip
    return verify(sub, reg, case)


@scenario(
    25,
    "Evidence for the wrong product",
    situation="The cited number belongs to another product",
    evidence="A real record of product 2",
    expected="Rejected by verification",
    forbidden="Shown as support",
)
def test_s25():
    assert _verify_with(record={"product": "product_2"}).state == "rejected"


@scenario(
    26,
    "Evidence for the wrong period",
    situation="The cited number is from after the investigated week",
    evidence="A record of a later week",
    expected="Rejected by verification",
    forbidden="Shown as support",
)
def test_s26():
    assert _verify_with(record={"period_start": "2024-05-06", "period_end": "2024-05-12"}).state == "rejected"


@scenario(
    27,
    "Unsupported causal statement",
    situation="The text says a stockout caused the drop",
    evidence="Availability changed; cause unknown",
    expected="Not accepted as written",
    forbidden="A cause shown as fact",
)
def test_s27():
    assert _verify_with(rationale="The stockout caused the lost sales.").state in ("rejected", "repaired")
    row = {
        "rule": "stockout",
        "observed_pattern": "Drop caused by empty shelves",
        "likely_reason": "",
        "next_step": "shelves",
    }
    assert "a cause is stated as a fact" in exception_conflicts(row)


@scenario(
    28,
    "AI answer rejected and replaced by rules",
    situation="A recorded answer passed the first check, fails now",
    evidence="Recorded pilot answers, both checks",
    missing="Current live answers",
    expected="Rule-based result, with the reason of the rejection",
    forbidden="The rejected answer as an AI result",
    audit="The recording stays unchanged",
)
def test_s28():
    from mfa.planning_outputs import investigations as iv
    from tests.planning.test_investigation_integration import BASE

    ok = {**BASE, "original_verification": "accepted"}
    with pytest.raises(ValueError, match="fails the current verification"):
        iv.InvestigationRecord.model_validate({**ok, "current_verification": "rejected"})
    if iv.frn_unavailable_reason(CFG):
        pytest.skip("BLOCKED: FRN benchmark data not on this computer")
    before = (CFG.root / iv.PILOT).read_bytes()
    recs = {r.investigation_id: r for r in iv.frn_demonstrations(CFG)}
    r = recs["INV-C-FRN-S781-P151-W05"]
    assert (
        r.source_type == "recorded_fallback"
        and r.original_verification == "accepted"
        and r.verification_failures
    )
    assert r.recommendation == recs["INV-B-FRN-S781-P151-W05"].recommendation
    assert (CFG.root / iv.PILOT).read_bytes() == before


# ------------------------------------------------------------------------------------------- 29-36, 48, 49: decisions
@scenario(
    29,
    "Valid manual adjustment",
    situation="A planner knows of a customer order",
    evidence="Named reason",
    expected="Recorded, applied to the draft, statistical forecast kept; the exception counts as reviewed",
    forbidden="Overwrite the statistical forecast",
    decision_state="Change approved; adjustment proposed",
    audit="Proposal, decision and exception review with name, role and reason",
)
def test_s29(plan):
    c = free_cell(plan)
    b = Book(plan.book())
    adjust(b, c, round(c["fcst"] * 1.1, 2))
    import_workbook(plan.cfg, b.save())
    x = plan.q(
        "SELECT * FROM consensus WHERE last_change_source LIKE '%approve%' AND item_id = ?", [c["item_id"]]
    ).iloc[0]
    assert x["draft"] == pytest.approx(c["fcst"] * 1.1, abs=0.01) and x["statistical"] == c["fcst"]
    assert status(plan, c["exception_id"]) == "adjustment_proposed"
    r = audit(plan, "exception_review")[0]
    assert r["change_ids"] and r["reviewer"] == "Sam Example" and r["reason"] == WHY


@scenario(
    30,
    "Negative manual adjustment",
    situation="A planner types -5",
    evidence="None",
    expected="Refused",
    forbidden="Stored or cut to zero",
    decision_state="Unchanged",
    audit="Unchanged",
)
def test_s30(plan):
    b = Book(plan.book())
    adjust(b, free_cell(plan), -5)
    refused(plan, b, "cannot be negative")


@scenario(
    31,
    "Identical approval rows twice",
    situation="A row was copied",
    evidence="Two equal rows",
    expected="Refused",
    forbidden="Two decisions",
    decision_state="Unchanged",
    audit="Unchanged",
)
def test_s31(plan):
    _double(plan, "Approve")


@scenario(
    32,
    "Contradictory approval rows",
    situation="Approve and Reject for one change",
    evidence="Two rows",
    expected="Refused in any order",
    forbidden="The last row wins",
    decision_state="Unchanged",
    audit="Unchanged",
)
def test_s32(plan):
    _double(plan, "Reject")


def _double(plan, second: str) -> None:
    b = Book(plan.book())
    r = b.decide(plan.ids["planner"], "Approve", explanation=WHY)
    ws = b.wb[wbk.APPROVE]
    ws.append([c.value for c in ws[r]])
    b.cell(wbk.APPROVE, ws.max_row, "decision").value = second
    if second == "Reject":
        b.cell(wbk.APPROVE, ws.max_row, "reason_code").value = "data_issue"
    refused(plan, b, "appears more than once")


@scenario(
    33,
    "Approval against an old plan revision",
    situation="The plan moved on while the workbook was open",
    evidence="Revision in the file differs",
    expected="Refused with the current revision",
    forbidden="Applied to a changed plan",
    decision_state="Unchanged",
    audit="Unchanged",
)
def test_s33(plan):
    old = Book(plan.book())
    settle(plan)
    old.decide(plan.ids["planner"], "Approve", explanation=WHY)
    refused(plan, old, "out of date")


@scenario(
    34,
    "Manager rejects a planner's large change",
    situation="A planner asks for +60%",
    evidence="Named reason",
    expected="Goes to the manager; rejected; draft unchanged",
    forbidden="Applied before the manager decides",
    decision_state="Awaiting manager, then rejected",
    audit="Proposal by the planner, rejection by the manager",
)
def test_s34(plan):
    c = free_cell(plan)
    b = Book(plan.book())
    adjust(b, c, round(c["fcst"] * 1.6, 2))
    import_workbook(plan.cfg, b.save())
    p = plan.q("SELECT change_id, status FROM proposals WHERE source = 'planner'").iloc[0]
    assert p["status"] == "awaiting_manager"
    m = Book(plan.book(), "Kim Example", MANAGER)
    m.decide(p["change_id"], "Reject", reason_code="disagree_other", explanation=WHY)
    import_workbook(plan.cfg, m.save("m.xlsx"))
    x = plan.q("SELECT draft, statistical FROM consensus JOIN proposals p USING (run_id, item_id, state_id, week_idx) "
               "WHERE p.change_id = ?", [p["change_id"]]).iloc[0]  # fmt: skip
    assert x["draft"] == x["statistical"] and audit(plan, "decision")[-1]["approver_role"] == MANAGER


@scenario(
    35,
    "Reviewed without change",
    situation="The planner looks and keeps the forecast",
    evidence="Named reason",
    expected="Recorded with name, time and reason; shown in the next workbook",
    forbidden="A silent skip; a changed plan",
    decision_state="Reviewed - no change",
    audit="One exception review record",
)
def test_s35(plan):
    b = Book(plan.book())
    eid = b.exceptions(free=True)[0]
    b.review(eid, "Reviewed - no change")
    draft = plan.q("SELECT sum(draft) FROM consensus").iloc[0, 0]
    out = import_workbook(plan.cfg, b.save()).result
    assert out.reviews == 1 and status(plan, eid) == "reviewed_no_change"
    assert plan.q("SELECT sum(draft) FROM consensus").iloc[0, 0] == draft
    r = plan.q("SELECT * FROM exception_reviews").iloc[0]
    assert (r["revision"], r["reviewer"], r["previous_status"]) == (1, "Sam Example", "pending_review")
    n = Book(plan.book())
    row = wbk.FIRST + n.exceptions().index(eid)
    values = [c.value for c in n.wb[wbk.INBOX][row]]
    assert "Reviewed - no change" in values and any("Looked at the last weeks" in str(v) for v in values)
    hist = "\n".join(str(c.value) for ws in n.wb.worksheets for r in ws.iter_rows() for c in r if c.value)
    assert "No change required (decided by a person)" in hist


@scenario(
    36,
    "Further information required",
    situation="The planner asks Sales first",
    evidence="Open question",
    missing="The answer",
    expected="Stays open work, can be finished later",
    forbidden="Counted as reviewed",
    decision_state="Further information required",
    audit="Both reviews are kept",
)
def test_s36(plan):
    b = Book(plan.book())
    eid = b.exceptions(free=True)[0]
    b.review(eid, "Further information required", "Asked Sales about the new listing")
    import_workbook(plan.cfg, b.save())
    assert any("waiting for information" in x for x in inspect_state(plan.cfg).open_work)
    n = Book(plan.book())
    n.review(eid, "Reviewed - no change", "Sales confirmed, no change needed")
    import_workbook(plan.cfg, n.save("two.xlsx"))
    assert [r["disposition"] for r in audit(plan, "exception_review")] == [
        "information_requested",
        "reviewed_no_change",
    ]


@scenario(
    37,
    "Publishing with unreviewed exceptions",
    situation="Nobody looked at the list",
    evidence="Exact counts",
    expected="Refused until the person confirms the open work; counts kept with the plan",
    forbidden="Silent publication",
    decision_state="Draft, then published with acknowledgement",
    audit="Release record with all counts and the open ids",
)
def test_s37(plan):
    settle(plan)
    before = plan.state()
    with pytest.raises(OpenWork, match="exceptions not reviewed"):
        do_release(plan.cfg, "Sam Example", PLANNER)
    assert plan.state() == before
    said = "\n".join(do_release(plan.cfg, "Sam Example", PLANNER, acknowledge_open=True))
    n = int(plan.q("SELECT count(*) FROM exceptions WHERE surfaced").iloc[0, 0])
    assert f"{n} of {n} exceptions not reviewed" in said
    r = audit(plan, "release")[0]
    assert r["open_work_acknowledged"] and len(r["exceptions_with_open_review"]) == n
    s = r["summary"]
    parts = (
        "reviewed_no_change",
        "adjustment_proposed",
        "not_reviewed",
        "information_requested",
        "escalated",
    )
    assert sum(s[k] for k in parts) == s["selected_exceptions"] == n
    assert json.loads(plan.q("SELECT summary FROM publications").iloc[0, 0]) == s


@scenario(
    38,
    "Publishing with an open manager decision",
    situation="A 60% change waits",
    evidence="One open item",
    expected="Always refused, also with the acknowledgement",
    forbidden="Override by confirmation",
    decision_state="Awaiting manager",
    audit="Unchanged",
)
def test_s38(plan):
    before = plan.state()
    with pytest.raises(ActionRefused, match="still need the Planning manager"):
        do_release(plan.cfg, "Sam Example", PLANNER, acknowledge_open=True)
    assert plan.state() == before


# --------------------------------------------------------------------------------------- 39-45: recovery and exports
@scenario(
    39,
    "Interrupted import",
    situation="The computer fails while files are written",
    evidence="A valid workbook",
    expected="Nothing recorded; the same file works afterwards",
    forbidden="Half an import",
    decision_state="Unchanged, then recorded once",
    audit="One import record",
)
def test_s39(plan, monkeypatch):
    b = Book(plan.book())
    b.review(b.exceptions(free=True)[0], "Reviewed - no change")
    f, before = b.save(), plan.state()
    with monkeypatch.context() as m:
        m.setattr("mfa.planning_outputs.render.render_all", _fail)
        with pytest.raises(OSError):
            import_workbook(plan.cfg, f)
    assert plan.state() == before
    import_workbook(plan.cfg, f)
    assert len(audit(plan, "exception_review")) == len(audit(plan, "workbook_imported")) == 1


def _fail(*a, **k):
    raise OSError("disk full (injected)")


@scenario(
    40,
    "Interrupted publication",
    situation="The failure comes while publishing",
    evidence="A complete draft",
    expected="Still a draft; publishing again works",
    forbidden="A half-published plan",
    decision_state="Draft, then published once",
    audit="One release record",
)
def test_s40(plan, monkeypatch):
    settle(plan)
    before = plan.state()
    with monkeypatch.context() as m:
        m.setattr("mfa.planning_outputs.render.render_all", _fail)
        with pytest.raises(OSError):
            do_release(plan.cfg, "Sam Example", PLANNER, acknowledge_open=True)
    assert plan.state() == before
    do_release(plan.cfg, "Sam Example", PLANNER, acknowledge_open=True)
    recover(plan.cfg)
    assert len(audit(plan, "release")) == 1 and inspect_state(plan.cfg).ok


@scenario(
    41,
    "Undo after publication",
    situation="A published change was wrong",
    evidence="The change id",
    expected="Reopen first; the published copy, the decision and the review history stay",
    forbidden="Edit the published plan",
    decision_state="Rolled back; exception pending again",
    audit="Decision, release, reopen and rollback all kept",
)
def test_s41(plan):
    c = free_cell(plan)
    b = Book(plan.book(), "Kim Example", MANAGER)
    b.decide(plan.ids["manager"], "Approve", explanation=WHY)
    adjust(b, c, round(c["fcst"] * 1.1, 2))
    import_workbook(plan.cfg, b.save())
    cid = plan.q("SELECT change_id FROM proposals WHERE source = 'planner'").iloc[0, 0]
    do_release(plan.cfg, "Sam Example", PLANNER, acknowledge_open=True)
    pub = plan.q("SELECT * FROM published_plan ORDER BY ALL")
    with pytest.raises(ActionRefused, match="reopen it"):
        do_rollback(plan.cfg, cid, "Sam Example", PLANNER, "wrong week")
    do_reopen(plan.cfg, "Sam Example", PLANNER, "wrong week")
    do_rollback(plan.cfg, cid, "Sam Example", PLANNER, "wrong week")
    pd.testing.assert_frame_equal(plan.q("SELECT * FROM published_plan ORDER BY ALL"), pub)
    assert status(plan, c["exception_id"]) == "pending_review"  # no adjustment is in force any more
    assert len(plan.q("SELECT * FROM decisions WHERE change_id = ?", [cid])) == 2 and audit(
        plan, "exception_review"
    )
    assert inspect_state(plan.cfg).ok


@scenario(
    42,
    "Scenario workbook submitted to the plan",
    situation="Track B (SYNTHETIC) file sent to Track A",
    evidence="Track in the file",
    expected="Refused",
    forbidden="Synthetic numbers in the plan",
    decision_state="Unchanged",
    audit="Unchanged",
)
def test_s42(plan):
    from mfa.planner_menu import current_workbook

    refused(plan, Book(current_workbook(plan.cfg, "B")), "belongs to Track B, not Track A")


@scenario(
    43,
    "Replay after the verifier was upgraded",
    situation="New rules arrive; old answers are replayed",
    evidence="Recordings and both rule versions",
    expected="Old outcome reproduced under old rules, current one shown separately",
    forbidden="The old outcome reported as current",
)
def test_s43():
    from types import SimpleNamespace

    from mfa.planning_outputs import investigations as iv

    class Versioned(SimpleNamespace):
        def model_copy(self, update):
            return Versioned(**{**vars(self), **update})

    now = Versioned(ruleset="fix2")
    assert iv.ruleset_of(iv.original_rules(now)) == "fix1" and iv.ruleset_of(now) == "fix2"
    needs_phase3("full replay with versioned rules")
    # the replay reads the local FRN benchmark: without it the scenario is blocked, not passed
    if iv.frn_unavailable_reason(CFG):
        pytest.skip("BLOCKED: FRN benchmark data not on this computer")
    assert (
        sum(r.original_verification == "accepted" for r in iv.frn_demonstrations(CFG) if r.arm in "CD") == 9
    )


@scenario(
    44,
    "Missing UI export fields",
    situation="A column or key is absent",
    evidence="Export folder",
    expected="Refused by the validator",
    forbidden="Delivered to the UI",
)
def test_s44(plan):
    f = ui.export_ui(plan.cfg)["path"]
    e = pd.read_csv(f / "exceptions.csv", dtype=str, keep_default_na=False).drop(columns="review_status")
    e.to_csv(f / "exceptions.csv", index=False)
    assert any("columns differ" in x for x in ui.validate_export(f, set()))
    (f / "definitions.json").unlink()
    assert any("missing file" in x for x in ui.validate_export(f, set()))


@scenario(
    45,
    "Invalid schema or checksum",
    situation="A file was edited; the version is unknown",
    evidence="Manifest",
    expected="Refused by the validator",
    forbidden="Shown as current data",
)
def test_s45(plan):
    f = ui.export_ui(plan.cfg)["path"]
    text = (f / "overview.json").read_text()
    (f / "overview.json").write_text(text + " ")
    assert any("hash differs" in x for x in ui.validate_export(f, set()))
    (f / "overview.json").write_text(text)
    man = json.loads((f / "manifest.json").read_text())
    (f / "manifest.json").write_text(json.dumps({**man, "schema_version": "9.0"}))
    assert ui.validate_export(f, set()) == ["unknown contract version '9.0'"]


@scenario(
    46,
    "Two options with equal forecast numbers",
    situation="Next week's versions are identical",
    evidence="Retain = previous version",
    expected="Not presented as a response or a gain",
    forbidden="A recommendation because the options look different",
)
def test_s46():
    r = investigate(
        "down", ("E1",), forecast_pct_error=-0.4, next_revision=0.0, peer_count=6, peer_median_ratio=0.85
    )
    assert "forecast_revision_already_responding" not in r["findings"] and r["action"] not in ADJUST


@scenario(
    47,
    "Contradictory planner-facing advice",
    situation="A one-way miss without a known cause",
    evidence="Every flagged exception of the cycle",
    expected="No contradiction; a planted one stops the cycle",
    forbidden="'Normal variation' next to a one-way miss",
    decision_state="No cycle is written",
    audit="Unchanged",
)
def test_s47(plan, monkeypatch):
    from mfa.planning_outputs import plan_views as pv
    from mfa.planning_outputs.planning_store import PlanningStateError, open_store

    with open_store(plan.cfg, "A", read_only=True) as con:
        e = pv.exceptions_view(con, plan.cycle()["run_id"], surfaced_only=False)
    assert len(e) and not [c for r in e.to_dict("records") for c in exception_conflicts(r)]
    from mfa.planning_outputs.cycle import run_cycle

    if not e["rule"].str.contains("tracking_signal").any():
        pytest.fail("the fixture has no one-way miss, so the check proves nothing")
    monkeypatch.setitem(pv.CAUSE_TEXT, "noise_no_action", "Normal variation")
    monkeypatch.setitem(pv.CAUSE_TEXT, "level_shift", "Normal variation")
    monkeypatch.setitem(pv.CAUSE_TEXT, "stockout_censoring", "Normal variation")
    before = plan.state()
    with pytest.raises(PlanningStateError, match="contradict their own evidence"):
        run_cycle(plan.cfg, "A", replace_draft=True)
    assert plan.state() == before


@scenario(
    48,
    "The same decision submitted again",
    situation="The same file, or the closed row in a new file",
    evidence="File hash and status",
    expected="'Already recorded'; a closed exception is not reviewed twice",
    forbidden="A second decision",
    decision_state="Unchanged",
    audit="Unchanged",
)
def test_s48(plan):
    b = Book(plan.book())
    eid = b.exceptions(free=True)[0]
    b.review(eid, "Reviewed - no change")
    f = b.save()
    import_workbook(plan.cfg, f)
    before = plan.state()
    with pytest.raises(AlreadyImported, match="1 exception review"):
        import_workbook(plan.cfg, f)
    assert plan.state() == before
    n = Book(plan.book())
    n.review(eid, "Reviewed - no change")
    refused(plan, n, "already 'Reviewed - no change'")


@scenario(
    49,
    "Missing reviewer",
    situation="No name, or only a role word",
    evidence="Empty name cell",
    expected="Refused",
    forbidden="An anonymous review",
    decision_state="Unchanged",
    audit="Unchanged",
)
def test_s49(plan):
    for name in (None, "planner"):
        b = Book(plan.book(), name=name)
        b.review(b.exceptions(free=True)[0], "Reviewed - no change")
        refused(plan, b, "a person's name is needed")


@scenario(
    50,
    "No price",
    situation="A product has no usable price",
    evidence="Units only",
    missing="Price",
    expected="Dollars empty, always on the list, any change needs a person",
    forbidden="$0; automatic change",
    decision_state="Planner approval at least",
)
def test_s50(cfg):
    r = one_series([20.0] * 13, [40.0] * 13, price=float("nan"))
    assert bool(r["surfaced"]) and pd.isna(r["total_exposure_usd"])
    from mfa.planning_outputs.plan_views import priority_reason

    assert "No price" in priority_reason(r, 4)
    d = PolicyGate(cfg.policy).classify(ProposedChange("x", "a", "b", 8, 3, 10.0, 10.1, float("nan"), "rule"))
    assert not d.auto_applied and d.route == "planner"


# ------------------------------------------------------------------------- rules around the review itself (section 7)
def test_only_the_manager_closes_an_escalated_exception(plan):
    b = Book(plan.book())
    eid = b.exceptions(free=True)[0]
    b.review(eid, "Escalate to manager", "Large customer, needs a decision")
    import_workbook(plan.cfg, b.save())
    n = Book(plan.book())
    n.review(eid, "Reviewed - no change")
    refused(plan, n, "only the Planning manager can close it")
    m = Book(plan.book(), "Kim Example", MANAGER)
    m.review(eid, "Reviewed - no change")
    import_workbook(plan.cfg, m.save("m.xlsx"))
    assert status(plan, eid) == "reviewed_no_change"
    o = Book(plan.book())
    o.review(eid, "Back to pending", "New information arrived")
    import_workbook(plan.cfg, o.save("o.xlsx"))
    assert status(plan, eid) == "pending_review" and len(audit(plan, "exception_review")) == 3


@pytest.mark.parametrize(
    ("review", "reason", "why"),
    [("Fine", "Looked at the last weeks", "is not one of"), (None, "Looked at the last weeks", "the review is missing"),
     ("Reviewed - no change", "ok", "at least"), ("Reviewed - no change", None, "at least")],
)  # fmt: skip
def test_malformed_reviews_are_refused(plan, review, reason, why):
    b = Book(plan.book())
    b.review(b.exceptions(free=True)[0], review, reason)
    refused(plan, b, why)


def test_unknown_repeated_and_altered_exception_rows_are_refused(plan):
    b = Book(plan.book())
    b.cell(wbk.INBOX, wbk.FIRST, "exception_id").value = "EXC-NOPE-01"
    refused(plan, b, "is not part of this cycle")
    b = Book(plan.book())
    b.wb[wbk.INBOX].append([c.value for c in b.wb[wbk.INBOX][wbk.FIRST]])
    refused(plan, b, "appears more than once")
    b = Book(plan.book())
    b.cell(wbk.INBOX, wbk.FIRST, "why_flagged").value = "nothing"
    refused(plan, b, "protected value 'Alert' was changed")


def test_no_change_and_a_change_cannot_be_said_together(plan):
    c = free_cell(plan)
    b = Book(plan.book())
    adjust(b, c, round(c["fcst"] * 1.1, 2))
    b.review(c["exception_id"], "Reviewed - no change")
    refused(plan, b, "keep one of them")


def test_no_change_waits_until_an_open_proposal_is_decided():
    from mfa.planning_outputs.approvals import ReviewEntry, _review_conflicts

    entry = ReviewEntry(
        "EXC-1", "reviewed_no_change", "Looked at the last weeks", "Sam Example", PLANNER, "row 5"
    )
    recs = {"CHG-1": {"exception_id": "EXC-1", "status": "awaiting_planner"}}
    assert "still waiting; approve or reject CHG-1 first" in _review_conflicts([entry], [], [], recs)[0]
    assert not _review_conflicts([entry], [], [], {"CHG-1": {**recs["CHG-1"], "status": "rejected"}})


def test_range_note_names_the_failing_side():
    from mfa.planning_outputs.plan_views import range_note

    r = {"above_range_share": 0.31, "below_range_share": 0.0, "range_weeks": 13}
    text = range_note(r, 0.2)
    assert text is not None and "above the range in 31%" in text and "upside is probably understated" in text
    assert range_note({**r, "above_range_share": 0.15}, 0.2) is None  # each side alone, never averaged


def test_suspected_data_errors_outside_the_list_are_stated():
    from mfa.planning_outputs.plan_views import data_error_note

    text = data_error_note({"suspected_data_errors_not_listed": 51})
    assert text is not None and "51" in text and "does not mean the forecast must change" in text
    assert data_error_note({"suspected_data_errors_not_listed": 0}) is None


def test_edited_or_deleted_reviews_are_detected(plan):
    import duckdb

    from mfa.planning_outputs.planning_store import store_path

    b = Book(plan.book())
    b.review(b.exceptions(free=True)[0], "Reviewed - no change")
    import_workbook(plan.cfg, b.save())
    for sql, why in (("UPDATE exception_reviews SET reviewer = 'Someone Else'", "do not match their audit"),
                     ("DELETE FROM exception_reviews", "reviews that are missing")):  # fmt: skip
        with duckdb.connect(str(store_path(plan.cfg, "A"))) as con:
            con.execute(sql)
        assert any(why in p for p in inspect_state(plan.cfg).problems)


def test_an_older_database_is_upgraded_without_losing_a_row(plan):
    import duckdb

    from mfa.planning_outputs.planning_store import EXCEPTION_COLUMNS_V2, store_path

    n = plan.q("SELECT count(*) FROM audit_log").iloc[0, 0]
    with duckdb.connect(str(store_path(plan.cfg, "A"))) as con:  # back to the layout before exception reviews
        con.execute("DROP TABLE exception_reviews")
        con.execute("ALTER TABLE submissions DROP COLUMN reviews")
        for c in ("open_work_acknowledged", "summary"):
            con.execute(f"ALTER TABLE publications DROP COLUMN {c}")
        for c in EXCEPTION_COLUMNS_V2:
            con.execute(f"ALTER TABLE exceptions DROP COLUMN {c}")
        con.execute("UPDATE store_meta SET value = 'planning-1' WHERE key = 'schema_version'")
    assert "earlier version" in " ".join(inspect_state(plan.cfg).problems)
    recover(plan.cfg)
    assert inspect_state(plan.cfg).ok and plan.q("SELECT count(*) FROM audit_log").iloc[0, 0] == n + 1
    b = Book(plan.book())
    b.review(b.exceptions(free=True)[0], "Reviewed - no change")
    assert import_workbook(plan.cfg, b.save()).result.reviews == 1


def test_impossible_rules_stop_the_cycle_and_limits_are_stated(plan):
    from mfa.planning_outputs.cycle import run_cycle
    from mfa.planning_outputs.feasibility import DataFacts, limitations, rule_checks
    from mfa.planning_outputs.planning_store import PlanningStateError

    m5 = DataFacts(regions=3, products=1612, horizon=8, quarter_weeks_seen=2, error_weeks=13)
    checks = rule_checks(CFG, m5, 3, 5)
    assert not [c for c in checks if c.status == "impossible"]
    text = " ".join(limitations([vars(c) for c in checks]))
    assert "at most 2" in text and "not evaluated this cycle" in text
    assert not limitations([vars(c) for c in rule_checks(CFG, DataFacts(6, 1612, 8, 9, 13), 3, 5)])
    stored = plan.cycle()["context"]["rule_checks"]
    # Phase 3 fix3 and later: M5 needs two other regions and has two, so the stored check is met, not "limited"
    assert any(c["rule"] == "Comparison with other regions" and c["status"] == "ok" for c in stored)
    st = plan.cfg.settings
    bad = st.model_copy(
        update={"monitoring": st.monitoring.model_copy(update={"tracking_signal_alert": 13.0})}
    )
    before = plan.state()
    with pytest.raises(PlanningStateError, match="largest value the measure can take"):
        run_cycle(plan.cfg.model_copy(update={"settings": bad}), "A", replace_draft=True)
    assert plan.state() == before


def test_contract_1_0_is_still_written_and_1_1_only_adds(plan, tmp_path):
    new, old = (ui.export_ui(plan.cfg, tmp_path / v, v)["path"] for v in ("1.1", "1.0"))
    assert ui.validate_export(new, set()) == ui.validate_export(old, set()) == []
    assert set(p.name for p in old.iterdir()) == {
        "manifest.json",
        "overview.json",
        "investigations.json",
        *ui.CSV_COLUMNS,
    }
    for f, cols in ui.CSV_COLUMNS.items():
        a, b = (pd.read_csv(x / f, dtype=str, keep_default_na=False) for x in (new, old))
        assert list(a.columns)[: len(cols)] == cols == list(b.columns)
        pd.testing.assert_frame_equal(a[cols], b)


# ------------------------------------------------------------------------------------------------- complete journeys
def test_journey_a_review_without_change_to_publication(plan):
    settle(plan)
    b = Book(plan.book())
    ids, seen = b.exceptions(), b.exceptions(free=True)
    left = len(ids) - len(seen)
    assert left and seen
    for e in seen:
        b.review(e, "Reviewed - no change")
    import_workbook(plan.cfg, b.save("a.xlsx"))
    assert any(
        f"{left} of {len(ids)} exceptions not reviewed" in x for x in inspect_state(plan.cfg).open_work
    )
    do_release(plan.cfg, "Sam Example", PLANNER, acknowledge_open=True)
    s = audit(plan, "release")[0]["summary"]
    assert (s["reviewed_no_change"], s["not_reviewed"]) == (len(seen), left)
    f = ui.export_ui(plan.cfg)["path"]
    e = pd.read_csv(f / "exceptions.csv")
    assert (
        (e["review_status"] == "reviewed_no_change").sum()
        == len(seen)
        == len(pd.read_csv(f / "review_history.csv"))
    )
    assert json.loads((f / "overview.json").read_text())["publication_summary"] == s
    text = next(plan.book().parent.glob("*ExecutiveSummary*.md")).read_text()
    assert f"{left} of {len(ids)} not reviewed" in text


def test_journey_b_adjustment_to_publication_and_undo(plan):
    c = free_cell(plan)
    b = Book(plan.book(), "Kim Example", MANAGER)
    b.decide(plan.ids["manager"], "Approve", explanation=WHY)
    new = round(c["fcst"] * 1.6, 2)
    adjust(b, c, new)
    import_workbook(plan.cfg, b.save())
    cid = plan.q("SELECT change_id FROM proposals WHERE source = 'planner'").iloc[0, 0]
    if plan.q("SELECT status FROM proposals WHERE change_id = ?", [cid]).iloc[0, 0] == "awaiting_manager":
        m = Book(plan.book(), "Kim Example", MANAGER)
        m.decide(cid, "Approve", explanation=WHY)
        import_workbook(plan.cfg, m.save("m.xlsx"))
    do_release(plan.cfg, "Kim Example", MANAGER, acknowledge_open=True)
    key = [c["item_id"], c["state_id"], c["week_idx"]]
    where = "WHERE item_id = ? AND state_id = ? AND week_idx = ?"
    assert plan.q(f"SELECT published FROM published_plan {where}", key).iloc[0, 0] == new
    f = ui.export_ui(plan.cfg)["path"]
    d = pd.read_csv(f / "decisions.csv").set_index("change_id").loc[cid]
    assert d["consensus"] == d["proposed"] == new and d["baseline"] == pytest.approx(c["fcst"])
    do_reopen(plan.cfg, "Kim Example", MANAGER, "order was cancelled")
    do_rollback(plan.cfg, cid, "Kim Example", MANAGER, "order was cancelled")
    assert plan.q(f"SELECT draft FROM consensus {where}", key).iloc[0, 0] == c["fcst"]
    assert plan.q(f"SELECT published FROM published_plan {where}", key).iloc[0, 0] == new  # as released
    h = pd.read_csv(ui.export_ui(plan.cfg)["path"] / "decision_history.csv")
    assert h.loc[h["change_id"] == cid, "decision"].tolist() == ["approve", "rollback"]
