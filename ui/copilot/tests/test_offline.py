"""Offline (deterministic) Copilot behaviour on the real export: no model involved."""

from __future__ import annotations

import pytest

from copilot.engine import Copilot
from copilot.schemas import Intent
from copilot.state import Session


@pytest.fixture
def cp(data):
    return Copilot(data, Session(), provider=None)


def anchored(cp, product="HOBBIES_1_158", loc="TX"):
    cp.set_context("M5", product, loc)
    return cp


@pytest.mark.parametrize("q", ["How many products require attention?", "What needs attention this week?", "Give me the planning overview"])
def test_paraphrases_planning_summary(cp, q):
    r = cp.ask(q)
    assert r.kind == "answer" and r.tools == ["get_planning_summary"]
    assert "50 exceptions are listed" in r.direct_answer and "3,819" in r.direct_answer


@pytest.mark.parametrize("q", ["How accurate is our forecast?", "What's the WAPE?", "How does the model compare with seasonal naive?"])
def test_paraphrases_accuracy(cp, q):
    r = cp.ask(q)
    assert r.tools == ["get_forecast_accuracy"]
    assert "development backtest" in r.scope_note
    assert any("Seasonal naive" in f.label or "seasonal naive" in f.label for f in r.evidence)


def test_top_exceptions_scope_is_listed_only(cp):
    r = cp.ask("Show me the top 10 exceptions")
    assert len(r.table) == 10
    assert "50 exceptions listed" in r.scope_note


def test_region_with_most_exceptions(cp):
    r = cp.ask("Which region has the most listed exceptions?")
    assert r.direct_answer.startswith("California has the most listed exceptions (24 of 50)")


def test_unknown_product_is_never_substituted(cp):
    r = cp.ask("Why was HOBBIES_9_999 flagged?")
    assert r.kind == "not_found"
    assert "HOBBIES_9_999 is not in the loaded M5 data" in r.direct_answer
    assert cp.session.product_id is None


def test_ambiguous_location_asks_and_then_completes(cp):
    r = cp.ask("Why was HOBBIES_1_158 flagged?")
    assert r.kind == "clarify" and "CA, TX, WI" in r.direct_answer
    r2 = cp.ask("TX")
    assert r2.kind == "answer" and "get_exception_details" in r2.tools
    assert cp.session.region == "TX"


def test_unknown_region_name_asks(cp):
    r = cp.ask("What about the west region?")
    assert r.kind == "clarify" and "California (CA)" in r.direct_answer


def test_bad_and_future_periods(cp):
    anchored(cp)
    assert cp.ask("What happened to sales in the week of 2016-13-45?").kind in ("clarify", "answer")
    r = cp.ask("What happened to sales on 2017-03-04?")
    assert r.kind == "clarify" and "observed up to" in r.direct_answer


def test_missing_series_asks_which_product(cp):
    r = cp.ask("What happened to sales this week?")
    assert r.kind == "clarify" and "Which product and location" in r.direct_answer


def test_follow_up_keeps_context_and_changes_region(cp):
    anchored(cp)
    r = cp.ask("What happened to sales this week?")
    assert r.tools == ["get_forecast_vs_actual"] and "298" in r.direct_answer
    r2 = cp.ask("What about California?")
    assert r2.tools == ["get_forecast_vs_actual"] and cp.session.region == "CA"
    r3 = cp.ask("Show me the previous period")
    assert r3.tools == ["compare_periods"]


def test_investigation_evidence_has_backend_evidence_ids(cp, data):
    anchored(cp)
    r = cp.ask("What evidence supports this explanation?")
    ids = [f.evidence_id for f in r.evidence if f.evidence_id]
    assert ids and all(i.startswith("ev_") for i in ids)


def test_forecast_revision(cp):
    anchored(cp)
    r = cp.ask("Has the forecast already been revised?")
    assert "No planner revision is recorded" in r.direct_answer
    assert any("Previous forecast version" in f.label for f in r.evidence)


def test_insufficient_evidence_no_change_recommended(cp):
    anchored(cp)
    r = cp.ask("Should I adjust this forecast?")
    assert "insufficient" in r.direct_answer


def test_scenarios_chain_undo_reset_and_data_unchanged(cp, data):
    anchored(cp)
    before = data.exception_for("M5", "HOBBIES_1_158", "TX").forecast
    r = cp.ask("Increase the forecast by 10%")
    assert r.kind == "scenario" and r.scenario.updated == pytest.approx(before * 1.1)
    r = cp.ask("Add 50 units")
    assert r.scenario.updated == pytest.approx(before * 1.1 + 50)
    r = cp.ask("What if demand decreases by 15%?")
    assert r.scenario.updated == pytest.approx((before * 1.1 + 50) * 0.85)
    r = cp.ask("Undo the previous scenario")
    assert r.scenario.updated == pytest.approx(before * 1.1 + 50)
    r = cp.ask("Set the forecast to 400 units")
    assert r.scenario.updated == 400 and r.scenario.abs_diff == pytest.approx(400 - before)
    r = cp.ask("Restore the baseline")
    assert r.scenario.updated == pytest.approx(before) and r.scenario.adjustment.startswith("none")
    assert data.exception_for("M5", "HOBBIES_1_158", "TX").forecast == before
    assert any("No cost, revenue, margin or inventory effect" in a for a in r.scenario.assumptions)


@pytest.mark.parametrize("q", ["What is our exact inventory position?", "What profit will this adjustment generate?",
                               "How much revenue did we lose?", "Place a replenishment order.", "Approve all pending decisions."])
def test_unsupported_requests(cp, q):
    r = cp.ask(q)
    assert r.kind == "unsupported" and r.next_questions and not r.tools


def test_dataset_switch_clears_entities(cp, data):
    anchored(cp)
    cp.ask("Increase the forecast by 10%")
    frn = data.exceptions("FRN")[0]
    r = cp.ask(f"What happened to sales for {frn.product_id} at {frn.location_id}?")
    assert cp.session.dataset == "FRN" and cp.session.scenario is None
    assert "$" not in r.direct_answer
    # an M5 region never carries into FRN
    assert cp.session.region == frn.location_id


def test_m5_product_requested_as_frn_is_refused(cp):
    r = cp.ask("In the FreshRetailNet benchmark, why was HOBBIES_1_158 flagged?")
    assert r.kind == "not_found" and "M5" in r.direct_answer


def test_explain_previous_and_evidence_of_previous(cp):
    cp.ask("Which region has the most listed exceptions?")
    r = cp.ask("Explain that in simpler terms")
    assert r.direct_answer.startswith("In short:")
    r = cp.ask("Which evidence supports your previous statement?")
    assert r.evidence


def test_tool_failure_is_planner_safe(cp, monkeypatch):
    from copilot.tools import analytics

    def boom(ctx):
        raise RuntimeError("internal detail")

    monkeypatch.setitem(analytics.TOOLS, "get_planning_summary", boom)
    r = cp.ask("How many products require attention?")
    assert "internal detail" not in r.direct_answer and "could not be completed" in r.direct_answer


def test_reset_command(cp):
    anchored(cp)
    cp.ask("Why was this product flagged?")
    r = cp.ask("reset")
    assert r.kind == "reset" and cp.session.product_id is None


def test_rules_intent_table():
    from copilot.nlu import interpret_rules

    s = Session()
    cases = {"Which approvals are pending?": Intent.approval_summary, "What are the competing explanations?": Intent.evidence_conflicts,
             "What information is missing?": Intent.missing_information, "Which products have the largest forecast deviations?": Intent.error_contribution}
    for q, intent in cases.items():
        assert interpret_rules(q, s).intent == intent, q
