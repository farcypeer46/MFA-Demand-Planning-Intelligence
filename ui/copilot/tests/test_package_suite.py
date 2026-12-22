"""Copilot behaviour on the shipped data package (B3): the same behaviours as the internal M5 suite (test_offline,
test_mocked_provider), with the case and every expected value taken from the package's own rows instead of M5 literals.
Runs on whatever package is present: the SYNTHETIC public package, or an M5 package internally. MOCKED provider only; no
model is called."""

from __future__ import annotations

import json
import re
from collections import Counter

import pytest

from copilot.data import M5_ITEM_RE, M5_REGIONS, normalize_product
from copilot.engine import Copilot
from copilot.providers.base import ProviderUnavailable
from copilot.providers.mock_provider import MockProvider
from copilot.schemas import ExplanationDraft, QuerySpecLLM, ScenarioType
from copilot.state import Session

PLAN = "M5"  # the planning slot (a SYNTHETIC package is read into it and labelled SYNTHETIC on screen)


# ---- the package's own facts --------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def listed(pkg_data):
    exc = sorted(pkg_data.exceptions(PLAN), key=lambda e: (e.priority is None, e.priority or 0))
    if not exc:
        pytest.skip("The package holds no planning exceptions")
    return exc


@pytest.fixture(scope="module")
def case(listed):
    """The top listed exception: what a planner sees first."""
    return listed[0]


@pytest.fixture
def cp(pkg_data):
    return Copilot(pkg_data, Session(), provider=None)


def anchored(cp, case):
    cp.set_context(PLAN, case.product_id, case.location_id)
    return cp


def _finding(r, label):
    return next((f for f in r.evidence if f.label == label), None)


# ---- planning summary, accuracy, lists --------------------------------------------------------------------------
@pytest.mark.parametrize("q", ["How many products require attention?", "What needs attention this week?", "Give me the planning overview"])
def test_planning_summary_reports_the_package_counts(cp, pkg_data, q):
    ov = pkg_data.overview(PLAN)
    r = cp.ask(q)
    assert r.kind == "answer" and r.tools == ["get_planning_summary"]
    assert f"{ov.surfaced_exceptions} exceptions are listed" in r.direct_answer
    assert f"{ov.eligible_exceptions:,}" in r.direct_answer


@pytest.mark.parametrize("q", ["How accurate is our forecast?", "What's the WAPE?"])
def test_accuracy_is_labelled_as_a_development_backtest(cp, q):
    r = cp.ask(q)
    assert r.tools == ["get_forecast_accuracy"] and "development backtest" in r.scope_note


def test_top_exceptions_are_the_listed_ones_in_order(cp, listed):
    r = cp.ask("Show me the top 10 exceptions")
    assert len(r.table) == min(10, len(listed))
    assert f"{len(listed)} exceptions listed" in r.scope_note


def test_region_with_most_exceptions_matches_the_rows(cp, listed):
    by = Counter(e.location_id for e in listed)
    top_n = max(by.values())
    tops = {M5_REGIONS.get(k, k) for k, v in by.items() if v == top_n}
    r = cp.ask("Which region has the most listed exceptions?")
    m = re.match(r"(.+?) has the most listed exceptions \((\d+) of (\d+)\)", r.direct_answer)
    assert m and m.group(1) in tops and int(m.group(2)) == top_n and int(m.group(3)) == len(listed)


# ---- entities: never substituted, clarified when ambiguous ------------------------------------------------------
def test_planning_ids_of_the_package_are_recognised(listed):
    for e in listed:
        assert M5_ITEM_RE.fullmatch(e.product_id), e.product_id
        assert normalize_product(e.product_id.lower()) == e.product_id


def test_unknown_product_is_never_substituted(cp, case):
    fake = re.sub(r"\d+$", lambda m: "9" * len(m.group(0)), case.product_id)
    fake = fake if fake != case.product_id else case.product_id + "-9"
    r = cp.ask(f"Why was {fake} flagged?")
    assert r.kind == "not_found" and fake in r.direct_answer
    assert cp.session.product_id is None


def test_product_question_is_answered_or_clarified(cp, pkg_data, case):
    locs = pkg_data.locations_for(PLAN, case.product_id)
    r = cp.ask(f"Why was {case.product_id} flagged?")
    if len(locs) > 1:
        assert r.kind == "clarify"
        r = cp.ask(case.location_id)
    assert r.kind == "answer" and "get_exception_details" in r.tools
    assert cp.session.product_id == case.product_id and cp.session.region == case.location_id


def test_unknown_region_name_asks(cp):
    r = cp.ask("What about the west region?")
    assert r.kind == "clarify"


def test_missing_series_asks_which_product(cp):
    r = cp.ask("What happened to sales this week?")
    assert r.kind == "clarify" and "Which product and location" in r.direct_answer


def test_future_period_is_refused_as_unobserved(cp, case):
    anchored(cp, case)
    r = cp.ask("What happened to sales on 2099-03-04?")
    assert r.kind == "clarify" and "observed up to" in r.direct_answer


# ---- the anchored case: figures come from the rows ---------------------------------------------------------------
def test_sales_this_week_reports_the_recorded_actual(cp, case):
    anchored(cp, case)
    r = cp.ask("What happened to sales this week?")
    assert r.tools == ["get_forecast_vs_actual"]
    f = _finding(r, "Latest week sales")
    assert f is not None and f.value == pytest.approx(case.actual)
    assert f"{round(case.actual):,}" in r.direct_answer


def test_investigation_evidence_cites_backend_evidence_ids(cp, pkg_data, listed):
    with_inv = next((e for e in listed if pkg_data.investigations(e.exception_id)), None)
    if with_inv is None:  # a package without investigations: the Copilot says so and invents none
        anchored(cp, listed[0])
        r = cp.ask("What evidence supports this explanation?")
        assert not [f for f in r.evidence if f.evidence_id]
        return
    anchored(cp, with_inv)
    r = cp.ask("What evidence supports this explanation?")
    ids = [f.evidence_id for f in r.evidence if f.evidence_id]
    assert ids and all(i.startswith("ev_") for i in ids)


def test_scenarios_chain_undo_reset_and_data_unchanged(cp, pkg_data, case):
    anchored(cp, case)
    before = pkg_data.exception_for(PLAN, case.product_id, case.location_id).forecast
    r = cp.ask("Increase the forecast by 10%")
    assert r.kind == "scenario" and r.scenario.updated == pytest.approx(before * 1.1)
    r = cp.ask("Add 50 units")
    assert r.scenario.updated == pytest.approx(before * 1.1 + 50)
    r = cp.ask("What if demand decreases by 15%?")
    assert r.scenario.updated == pytest.approx((before * 1.1 + 50) * 0.85)
    r = cp.ask("Undo the previous scenario")
    assert r.scenario.updated == pytest.approx(before * 1.1 + 50)
    r = cp.ask("Restore the baseline")
    assert r.scenario.updated == pytest.approx(before) and r.scenario.adjustment.startswith("none")
    assert pkg_data.exception_for(PLAN, case.product_id, case.location_id).forecast == before
    assert any("No cost, revenue, margin or inventory effect" in a for a in r.scenario.assumptions)


@pytest.mark.parametrize("q", ["What is our exact inventory position?", "How much revenue did we lose?",
                               "Place a replenishment order.", "Approve all pending decisions."])
def test_unsupported_requests(cp, q):
    r = cp.ask(q)
    assert r.kind == "unsupported" and r.next_questions and not r.tools


def test_freshretailnet_stays_separate(cp, pkg_data, case):
    anchored(cp, case)
    cp.ask("Increase the forecast by 10%")
    frn = [e for e in (pkg_data.exceptions("FRN") if "FRN" in pkg_data.datasets() else [])
           if re.fullmatch(r"product_\d+", e.product_id)]  # real FRN ids (TEST FIXTURE rows use placeholders)
    if frn:
        r = cp.ask(f"What happened to sales for {frn[0].product_id} at {frn[0].location_id}?")
        assert cp.session.dataset == "FRN" and cp.session.scenario is None and "$" not in r.direct_answer
    r = cp.ask(f"In the FreshRetailNet benchmark, why was {case.product_id} flagged?")
    assert r.kind == "not_found"


def test_explain_previous_and_reset(cp, case):
    cp.ask("Which region has the most listed exceptions?")
    assert cp.ask("Explain that in simpler terms").direct_answer.startswith("In short:")
    anchored(cp, case)
    r = cp.ask("reset")
    assert r.kind == "reset" and cp.session.product_id is None


def test_tool_failure_is_planner_safe(cp, monkeypatch):
    from copilot.tools import analytics

    def boom(ctx):
        raise RuntimeError("internal detail")

    monkeypatch.setitem(analytics.TOOLS, "get_planning_summary", boom)
    r = cp.ask("How many products require attention?")
    assert "internal detail" not in r.direct_answer and "could not be completed" in r.direct_answer


# ---- live path with a MOCKED provider: verification on package figures ------------------------------------------
def _spec(**kw):
    base = {"intent": "help", "dataset": "none", "product_id": "", "region": "", "store_id": "", "start_period": "", "end_period": "",
            "metric": "", "comparison_target": "", "scenario_type": "none", "scenario_value": 0, "limit": 0, "unsupported_reason": "none",
            "requested_evidence": False, "refers_to_previous": False, "simpler": False, "clarification_required": False,
            "clarification_question": ""}
    base.update(kw)
    return QuerySpecLLM(**base)


def _script(spec, draft_fn):
    def run(task, system, user, schema):
        return _spec(**spec) if task == "copilot_interpret" else draft_fn(user)

    return run


def _fids(user):
    payload = json.loads(re.search(r"<findings>\n(.*)\n</findings>", user, re.S).group(1))
    return {f["label"]: f["id"] for f in payload["findings"]}


def _good(user):
    ids = _fids(user)
    return ExplanationDraft(direct_answer=f"Sales of {{{ids['Actual sales']}}} came in against a forecast of {{{ids['Forecast']}}}.",
                            key_observations=[{"text": f"Sales were {{{ids['Actual sales']}}}.", "finding_ids": [ids["Actual sales"]]}],
                            interpretation="The evidence is not yet enough to explain the gap.", next_questions=["What information is missing?"])


def test_mocked_live_answer_renders_package_figures(cp, case):
    anchored(cp, case)
    cp.provider = MockProvider(_script({"intent": "exception_details"}, _good))
    r = cp.ask("why did this one get flagged?")
    assert r.source == "live_ai_verified" and r.verification.passed and "{F" not in r.direct_answer
    assert _finding(r, "Actual sales").display in r.direct_answer


def test_mocked_invented_number_is_withheld(cp, case):
    anchored(cp, case)
    prov = MockProvider(_script({"intent": "exception_details"},
                                lambda u: ExplanationDraft(direct_answer="Sales jumped 57.3% this week.", key_observations=[])))
    cp.provider = prov
    r = cp.ask("why was it flagged?")
    assert r.source == "live_ai_withheld" and "57.3%" not in r.direct_answer and not r.verification.passed


def test_mocked_model_cannot_substitute_a_product(cp, listed, case):
    other = next((e for e in listed if e.product_id != case.product_id), None)
    anchored(cp, case)
    swap = other.product_id if other else case.product_id + "-9"
    cp.provider = MockProvider(_script({"intent": "exception_details", "product_id": swap, "region": case.location_id}, _good))
    cp.ask("why was this flagged?")
    assert cp.session.product_id == case.product_id


def test_mocked_answer_naming_another_product_is_withheld(cp, listed, case):
    other = next((e for e in listed if e.product_id != case.product_id), None)
    if other is None:
        pytest.skip("The package lists a single product")
    anchored(cp, case)
    cp.provider = MockProvider(_script({"intent": "exception_details"},
                                       lambda u: ExplanationDraft(direct_answer=f"Compare this with {other.product_id}.")))
    r = cp.ask("why?")
    assert r.source == "live_ai_withheld"
    assert any(c.name == "entity_scope" and not c.passed for c in r.verification.checks)


@pytest.mark.parametrize("reason", ["timeout", "rate_limit", "overloaded"])
def test_provider_failures_fall_back_offline(cp, case, reason):
    anchored(cp, case)
    cp.provider = MockProvider(lambda *a: ProviderUnavailable(reason))
    r = cp.ask("What happened to sales this week?")
    assert r.kind == "answer" and r.source == "offline_fallback" and r.notice
    assert f"{round(case.actual):,}" in r.direct_answer


# ---- SYNTHETIC wording on screen ----------------------------------------------------------------------------------
def test_synthetic_package_never_reads_as_m5_on_screen(cp, pkg_data, case):
    if not getattr(pkg_data.provider, "synthetic", False):
        pytest.skip("M5 package: the SYNTHETIC wording does not apply")
    from services.labels import synthetic_relabel

    anchored(cp, case)
    for q in ("What happened to sales this week?", "How many products require attention?", "Show me the top 10 exceptions",
              f"Why was {case.product_id}9 flagged?"):
        r = cp.ask(q)
        shown = synthetic_relabel(" ".join([r.direct_answer, r.scope_note or "", *r.observations, *(f.scope for f in r.evidence)]))
        rest = re.sub(r"M5 (?:historical benchmark|development backtest)|not M5 observations", " ", shown)
        assert not re.search(r"\bM5\b", rest), (q, rest)


def test_needs_series_hint_names_a_product_of_this_package(pkg_data, listed):
    """Asking for a scenario without a series gives an example from the loaded rows, never a fixed id from another dataset."""
    from copilot.tools.scenario import simulate_forecast_change

    r = simulate_forecast_change(pkg_data, Session(), PLAN, None, None, next(iter(ScenarioType)), 10.0)
    assert r.error == "needs_series" and any(listed[0].product_id in m for m in r.missing)


def test_flagged_answer_states_an_unresolved_next_step_like_the_card(pkg_data, listed):
    """When the investigation card shows the next step as not resolved (the exception card's next step differs from the
    investigation's) or not authoritative (contract 1.2 unresolved), the Copilot says so and gives no recommendation."""
    from services.case import build

    from copilot.tools.analytics import _pick_inv

    checked = 0
    for e in listed[:10]:
        inv = _pick_inv(pkg_data.provider.investigations_for(e.exception_id))
        ctx = build(pkg_data.provider, e.exception_id, inv.arm) if inv is not None else None
        if ctx is None:
            continue
        unresolved = bool((ctx.investigation.ext.get("card_consistency") or {}).get("unresolved"))
        if not (unresolved or ctx.next_step_conflict):
            continue
        cp = anchored(Copilot(pkg_data, Session(), provider=None), e)
        a = cp.ask("Why was this product flagged?").direct_answer
        assert ("not authoritative" if unresolved else "not resolved") in a, a
        assert "Recommendation:" not in a and "Evidence sufficient for a change" not in a, a
        checked += 1
    if not checked:
        pytest.skip("No listed case with an unresolved next step in this package")
