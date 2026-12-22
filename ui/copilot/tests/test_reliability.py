"""Reliability corrections: figure-to-metric binding, planner wording, and the withheld forecast-revision answer.
Offline / mocked only; no network."""

from __future__ import annotations

import pytest

from copilot.engine import Copilot, number_findings
from copilot.providers.mock_provider import MockProvider
from copilot.schemas import ExplanationDraft, Finding
from copilot.state import Session
from copilot.tests.test_mocked_provider import _fids, script
from copilot.verification.checks import binding_problem, binding_problems, negated


def F(fid, label, display, scope="M5 · HOBBIES_1_158 · TX", period="2016-02-06", value=None):
    return Finding(fid=fid, label=label, display=display, scope=scope, period=period, value=value)


SALES = F("F1", "Actual sales", "298.0 units", value=298)
FCST = F("F2", "Forecast", "236.7 units", value=236.7)
DEV = F("F3", "Deviation (actual vs forecast)", "+25.9%", value=25.9)
TOTAL_F = F("F4", "Total forecast, 8 weeks", "1,830.0 units", period="2015-12-19 to 2016-02-06")
CA_COUNT = F("F5", "Listed exceptions in California", "24 exceptions", scope="M5 · CA", period=None)
PORT = F("F6", "Portfolio forecast error (WAPE)", "28.4%", scope="M5 · all series", period=None)
CUR = F("F7", "Current period: total sales", "1,200.0 units", period="2016-01-16 to 2016-02-06")
ALL = [SALES, FCST, DEV, TOTAL_F, CA_COUNT, PORT, CUR]


# ---- 1. binding ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "Sales were {F1} against a forecast of {F2}, a deviation of {F3}.",
    "Actual sales ({F1}) ran above the forecast ({F2}).",
    "California has the most flagged items, with {F5} listed.",
    "The portfolio forecast error is {F6}.",
    "Over the window the total forecast was {F4}.",
    "Sales came in {F3} above the forecast.",
    "In the current period sales totalled {F7}.",
])
def test_correct_bindings_pass(text):
    assert binding_problems(text, ALL) == []


@pytest.mark.parametrize("text,why", [
    ("The forecast was {F1}.", "described as forecast"),  # sales value shown as the forecast
    ("Sales were {F2}.", "described as sales"),  # forecast value shown as sales
    ("Forecast accuracy improved by {F3}.", "described as"),  # deviation shown as an accuracy gain
    ("For HOBBIES_1_354 sales were {F1}.", "belongs to HOBBIES_1_158"),  # wrong product
    ("In Wisconsin sales were {F1}.", "covers TX"),  # wrong location
    ("Texas has {F5} listed exceptions.", "covers CA"),  # regional count moved to another region
    ("In Texas the error is {F6}.", "covers all locations"),  # portfolio figure presented as one region's
    ("On 2015-11-07 sales were {F1}.", "is for 2016-02-06"),  # wrong period
    ("In the previous period sales totalled {F7}.", "current period"),
    ("The forecast was 298.0 units.", "described as forecast"),  # typed number bound through its finding
])
def test_misbound_figures_fail(text, why):
    probs = binding_problems(text, ALL)
    assert probs and why in probs[0], probs


def test_composite_figure_may_be_described_by_any_of_its_measures():
    comp = F("F9", "#2 HOBBIES_1_158 TX: actual vs forecast", "actual 298 units vs forecast 237 units (+26%)")
    assert binding_problem(comp, "In Texas, actual ") is None
    assert binding_problem(comp, "the forecast ") is None
    assert binding_problem(comp, "accuracy of ") is not None


def test_binding_failure_withholds_live_answer(data):
    cp = Copilot(data, Session(), provider=None)
    cp.set_context("M5", "HOBBIES_1_158", "TX")

    def swapped(user):
        ids = _fids(user)
        return ExplanationDraft(direct_answer=f"The forecast was {{{ids['Actual sales']}}} and sales were {{{ids['Forecast']}}}.")

    cp.provider = MockProvider(script({"intent": "exception_details"}, swapped))
    r = cp.ask("why was it flagged?")
    assert r.source == "live_ai_withheld"
    assert any(c.name == "figures_bound_to_metric" and not c.passed for c in r.verification.checks)


# ---- 2. planner wording --------------------------------------------------------------------------------------------

RAW_CODES = ("not_investigated", "pending_review", "reviewed_no_change", "insufficient evidence", "not investigated")


def test_no_raw_status_codes_in_tool_output(data):
    cp = Copilot(data, Session(), provider=None)
    texts = []
    for prod, loc in [("HOBBIES_1_354", "TX"), ("HOBBIES_1_158", "TX"), ("HOBBIES_1_354", "CA")]:
        cp.set_context("M5", prod, loc)
        for q in ("Why was this product flagged?", "Is there sufficient evidence to recommend a change?", "Has the forecast already been revised?",
                  "Any similar exceptions?"):
            r = cp.ask(q)
            texts += [r.direct_answer, *[f"{f.label} {f.display}" for f in r.evidence], *[" ".join(row.values()) for row in r.table]]
    texts.append(" ".join(" ".join(row.values()) for row in cp.ask("Show me the top 10 exceptions").table))
    blob = "\n".join(texts)
    for code in RAW_CODES:
        assert code not in blob, code
    assert "Not investigated yet" in blob and "Pending review" in blob
    assert "backend" not in blob.lower()


def test_wording_uses_export_definitions():
    from copilot.wording import status

    assert status("review_status", "information_requested", {"review_status": {"information_requested": "Further information required"}}) == \
        "Further information required"
    assert status("evidence_sufficiency", "insufficient") == "Not enough evidence for a forecast change"
    assert status("other", "some_code") == "Some code"


# ---- 3. withheld forecast-revision answer -------------------------------------------------------------------------
# The live draft was not retained, only the failed check (no_unsupported_business_claims). The old rule counted a
# negation only from a fixed word list anywhere in the sentence; "none"/"nothing" were missing, so a correct
# "None has been approved or applied" read as a claimed action. Negation is now scoped to the clause before the phrase.


@pytest.mark.parametrize("text", [
    "No planner revision is recorded for this series. None has been approved or applied, and the plan is still a draft.",
    "Nothing has been published yet; the change status says a manual change is possible.",
    "No forecast change has been applied for this item.",
])
def test_revision_negations_pass(data, text):
    cp = Copilot(data, Session(), provider=None)
    cp.set_context("M5", "HOBBIES_1_354", "TX")
    cp.provider = MockProvider(script({"intent": "forecast_revision"}, lambda u: ExplanationDraft(direct_answer=text)))
    r = cp.ask("has anyone changed the forecast already?")
    assert r.source == "live_ai_verified", r.verification.failures()


@pytest.mark.parametrize("text", [
    "The forecast change has been applied.",
    "Nothing is missing; the change has been approved.",  # negation in another clause no longer excuses the claim
    "There was no review, but we have approved the change.",
    "No data issue was found and the revision has been published.",  # 'no' too far back / different clause
])
def test_claimed_actions_still_fail(data, text):
    cp = Copilot(data, Session(), provider=None)
    cp.set_context("M5", "HOBBIES_1_354", "TX")
    cp.provider = MockProvider(script({"intent": "forecast_revision"}, lambda u: ExplanationDraft(direct_answer=text)))
    r = cp.ask("has anyone changed the forecast already?")
    assert r.source == "live_ai_withheld"
    assert any(c.name == "no_unsupported_business_claims" and not c.passed for c in r.verification.checks)


def test_negation_scope_is_stricter_than_sentence_wide():
    s = "Nothing is missing, so the change has been approved."
    i = s.index("has been approved")
    assert not negated(s, i, i + len("has been approved"))


def test_number_findings_ids_are_sequential():
    from copilot.schemas import ToolResult

    rs = [ToolResult(tool="a", findings=[F("", "x", "1"), F("", "y", "2")]), ToolResult(tool="b", findings=[F("", "z", "3")])]
    assert [f.fid for f in number_findings(rs)] == ["F1", "F2", "F3"]


def test_withheld_draft_is_retained_for_diagnosis_but_not_rendered(data):
    cp = Copilot(data, Session(), provider=None)
    cp.set_context("M5", "HOBBIES_1_354", "TX")
    cp.provider = MockProvider(script({"intent": "forecast_revision"}, lambda u: ExplanationDraft(direct_answer="The forecast change has been applied.")))
    r = cp.ask("has anyone changed the forecast already?")
    assert r.source == "live_ai_withheld" and "has been applied" in r.withheld_draft
    assert "has been applied" not in r.direct_answer


@pytest.mark.parametrize("text,ok", [
    ("The investigation record states that the cause is not established.", True),  # live Haiku draft, 2026-12-22 demo check
    ("The cause is unknown, so the evidence does not support a change.", True),
    ("The root cause was not yet determined.", True),
    ("The cause is a stockout.", False),
    ("The cause is not a promotion; it is a level shift.", False),
    ("The cause is not established, but the cause was a promotion.", False),
    ("Sales fell and the cause was confirmed as a stockout.", False),
])
def test_cause_not_established_is_not_a_confirmed_cause_claim(data, text, ok):
    cp = Copilot(data, Session(), provider=None)
    cp.set_context("M5", "HOBBIES_1_354", "TX")
    cp.provider = MockProvider(script({"intent": "exception_details"}, lambda u: ExplanationDraft(direct_answer=text)))
    r = cp.ask("why was this flagged?")
    causal = next(c for c in r.verification.checks if c.name == "no_confirmed_cause_claims")
    assert causal.passed is ok, (text, causal.detail)


# ---- live demo check on the fix7 export (2026-12-22): two binding false positives, fixed without loosening the rule --------
RANKED = F("F1", "#1 HOBBIES_1_354 TX: actual vs forecast", "actual 61 units vs forecast 34 units (+79.4%)", scope="M5 · HOBBIES_1_354 · TX", value=79.4)
EXPO = F("F15", "Forecast-range exposure (retail value proxy)", "$21,180", scope="M5 · HOBBIES_1_354 · TX", period=None, value=21180)
WEEKS4 = F("F9", "Weeks in the exposure window", "4 weeks", scope="M5 · HOBBIES_1_354 · TX", period=None, value=4)


@pytest.mark.parametrize("text", [
    "HOBBIES_1_354 ranks first: {F1}.",  # Sonnet draft: the figure is the ranked entry itself
    "It sits at the top of the exception list, ranked by the dollar size of its forecast range over 4 weeks, {F15}, "
    "a retail value proxy used only for ranking.",  # Haiku draft: "4 weeks" is a duration, not a figure
])
def test_rank_entries_and_durations_bind_correctly(text):
    assert binding_problems(text, [RANKED, EXPO, WEEKS4]) == []


@pytest.mark.parametrize("text,why", [
    ("The WAPE for HOBBIES_1_354 is {F1}.", "described as error"),  # a ranked entry is still not an error figure
    ("Over 4 weeks the forecast error was {F15}.", "described as"),  # the duration does not hide a wrong metric
    ("Sales over 4 weeks were {F15}.", "sales"),
])
def test_rank_and_duration_allowances_do_not_hide_misbinding(text, why):
    probs = binding_problems(text, [RANKED, EXPO, WEEKS4])
    assert probs and why in probs[0], probs


@pytest.mark.parametrize("text,ok", [
    ("On {F1} period week, actual sales were {F1} against a forecast of {F2}.", False),  # live Sonnet draft, 2026-12-22
    ("On {F2}, sales were {F1}.", False),
    ("In the {F1} week sales were high.", False),
    ("In the week of 2016-02-06 sales were {F1} against a forecast of {F2}.", True),
    ("On 2016-02-06, sales were {F1}.", True),
    ("Sales rose {F3} week-over-week.", True),
    ("Sales were {F1}. Once again the forecast was {F2}.", True),
])
def test_a_figure_used_as_a_date_is_withheld(data, text, ok):
    cp = Copilot(data, Session(), provider=None)
    cp.set_context("M5", "HOBBIES_1_354", "TX")
    cp.provider = MockProvider(script({"intent": "exception_details"}, lambda u: ExplanationDraft(direct_answer=text)))
    r = cp.ask("why was this flagged?")
    chk = next(c for c in r.verification.checks if c.name == "figures_in_context")
    assert chk.passed is ok, (text, chk.detail)
