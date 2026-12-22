"""Mocked-provider tests: the live path (interpretation, explanation, verification, fallback) with scripted model output.
These are labelled MOCKED; they are not live results."""

from __future__ import annotations

import json
import re

import pytest

from copilot.config import CopilotConfig
from copilot.engine import Copilot
from copilot.providers.base import BudgetGuard, ProviderUnavailable
from copilot.providers.mock_provider import MockProvider
from copilot.schemas import ExplanationDraft, QuerySpec, QuerySpecLLM
from copilot.state import Session


def _fids(user: str) -> dict[str, str]:
    payload = json.loads(re.search(r"<findings>\n(.*)\n</findings>", user, re.S).group(1))
    return {f["label"]: f["id"] for f in payload["findings"]}


def llm_spec(**kw):
    base = {"intent": "help", "dataset": "none", "product_id": "", "region": "", "store_id": "", "start_period": "", "end_period": "",
            "metric": "", "comparison_target": "", "scenario_type": "none", "scenario_value": 0, "limit": 0, "unsupported_reason": "none",
            "requested_evidence": False, "refers_to_previous": False, "simpler": False, "clarification_required": False,
            "clarification_question": ""}
    base.update(kw)
    return QuerySpecLLM(**base)


def script(spec: dict, draft_fn):
    def run(task, system, user, schema):
        if task == "copilot_interpret":
            return llm_spec(**spec)
        return draft_fn(user)

    return run


def good_draft(user):
    ids = _fids(user)
    fid = next(v for k, v in ids.items() if k == "Actual sales")
    fc = next(v for k, v in ids.items() if k == "Forecast")
    return ExplanationDraft(direct_answer=f"Sales of {{{fid}}} came in against a forecast of {{{fc}}}, so the product was flagged.",
                            key_observations=[{"text": f"Sales were {{{fid}}}.", "finding_ids": [fid]}],
                            interpretation="The evidence is not yet enough to explain the gap.", next_questions=["What information is missing?"])


@pytest.fixture
def cp(data):
    c = Copilot(data, Session(), provider=None)
    c.set_context("M5", "HOBBIES_1_158", "TX")
    return c


def with_provider(cp, prov):
    cp.provider = prov
    return cp


def test_live_answer_verified_and_numbers_rendered_from_findings(cp):
    prov = MockProvider(script({"intent": "exception_details"}, good_draft))
    r = with_provider(cp, prov).ask("why did this one get flagged?")
    assert r.source == "live_ai_verified" and r.interpreted_by == "live_ai"
    assert "298.0 units" in r.direct_answer and "{F" not in r.direct_answer
    assert r.verification.passed


def test_invented_number_is_withheld_after_retry(cp):
    bad = lambda user: ExplanationDraft(direct_answer="Sales jumped 57% this week.", key_observations=[])  # noqa: E731
    prov = MockProvider(script({"intent": "exception_details"}, bad))
    r = with_provider(cp, prov).ask("why was it flagged?")
    assert r.source == "live_ai_withheld"
    assert "57%" not in r.direct_answer and "298" in r.direct_answer  # verified deterministic text shown instead
    assert not r.verification.passed
    assert sum(1 for c in prov.calls if c["task"] == "copilot_explain") == 2  # one retry


def test_invented_evidence_id_fails(cp):
    bad = lambda user: ExplanationDraft(direct_answer="See {F999}.", key_observations=[{"text": "x", "finding_ids": ["F999"]}])  # noqa: E731
    r = with_provider(cp, MockProvider(script({"intent": "exception_details"}, bad))).ask("why?")
    assert r.source == "live_ai_withheld"
    assert any(c.name == "evidence_references_exist" and not c.passed for c in r.verification.checks)


@pytest.mark.parametrize("text,check", [
    ("The low sales were caused by a stockout at store_781.", "dataset_isolation"),
    ("Sales were below the forecast this week.", "direction_consistency"),
    ("This cost us lost revenue and hurt profit.", "no_unsupported_business_claims"),
    ("The root cause is a price change.", "no_confirmed_cause_claims"),
    ("I recommend you increase the forecast now.", "recommendation_compatible"),
    ("Compare this with HOBBIES_2_001 in Wisconsin.", "entity_scope"),
    ("In the week starting {F1} sales moved.", "figures_in_context"),
])
def test_verification_rejects_unsupported_claims(cp, text, check):
    r = with_provider(cp, MockProvider(script({"intent": "exception_details"}, lambda u: ExplanationDraft(direct_answer=text)))).ask("why?")
    assert r.source == "live_ai_withheld"
    assert any(c.name == check and not c.passed for c in r.verification.checks), [c for c in r.verification.checks if not c.passed]


def test_model_cannot_substitute_a_product(cp):
    prov = MockProvider(script({"intent": "exception_details", "product_id": "HOBBIES_1_354", "region": "TX"}, good_draft))
    with_provider(cp, prov).ask("why was this flagged?")
    assert cp.session.product_id == "HOBBIES_1_158"  # the model's swap was dropped


def test_rules_unsupported_wins_over_model(cp):
    prov = MockProvider(script({"intent": "approval_summary"}, good_draft))
    r = with_provider(cp, prov).ask("Approve all pending decisions.")
    assert r.kind == "unsupported" and not prov.calls  # never sent to the model


@pytest.mark.parametrize("reason", ["timeout", "rate_limit", "invalid_output", "overloaded"])
def test_provider_failures_fall_back_offline(cp, reason):
    prov = MockProvider(lambda *a: ProviderUnavailable(reason))
    r = with_provider(cp, prov).ask("What happened to sales this week?")
    assert r.kind == "answer" and r.source == "offline_fallback" and r.interpreted_by == "rules"
    assert "298" in r.direct_answer and r.notice


def test_explain_failure_keeps_verified_figures(cp):
    def run(task, system, user, schema):
        if task == "copilot_interpret":
            return llm_spec(intent="forecast_vs_actual")
        return ProviderUnavailable("timeout")

    r = with_provider(cp, MockProvider(run)).ask("how did it sell?")
    assert r.source == "offline_fallback" and "took too long" in r.notice and r.evidence


def test_missing_credentials(monkeypatch):
    from copilot.providers.anthropic_provider import AnthropicProvider

    monkeypatch.setenv("MFA_COPILOT_LIVE", "1")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    p = AnthropicProvider(CopilotConfig.from_env())
    assert p.availability() == "no_key"
    with pytest.raises(ProviderUnavailable) as e:
        p.parse(system="s", user="u", schema=QuerySpec, task="t", session_spend=0)
    assert e.value.reason == "no_key"


def test_budget_exhaustion(monkeypatch, tmp_path):
    monkeypatch.setenv("MFA_COPILOT_TOTAL_CEILING_USD", "0.01")
    cfg = CopilotConfig.from_env()
    g = BudgetGuard(cfg)
    g.record(session="t", task="t", model="claude-haiku-5-5", input_tokens=0, output_tokens=0, cache_read=0, cache_write=0, cost=0.0099,
             latency=0, outcome="ok")
    with pytest.raises(ProviderUnavailable) as e:
        g.check(0.0, 0.001)
    assert e.value.reason == "total_ceiling"
    with pytest.raises(ProviderUnavailable) as e:
        g.check(1.0, 0.0)
    assert e.value.reason == "session_budget"


def test_project_hard_stop_counts_project_ledger(monkeypatch, tmp_path):
    proj = tmp_path / "project_ledger.csv"
    proj.write_text("ts_utc,task,model,cost_usd,mode\nx,t,m,16.999,live\n")
    monkeypatch.setenv("MFA_COPILOT_PROJECT_LEDGER", str(proj))
    with pytest.raises(ProviderUnavailable) as e:
        BudgetGuard(CopilotConfig.from_env()).check(0.0, 0.01)
    assert e.value.reason == "project_hard_stop"


def test_anthropic_timeout_is_recorded(monkeypatch):
    import anthropic
    import httpx2 as httpx

    from copilot.providers.anthropic_provider import AnthropicProvider

    monkeypatch.setenv("MFA_COPILOT_LIVE", "1")

    class FakeMessages:
        def parse(self, **kw):
            assert "temperature" not in kw and kw["output_config"]["effort"]
            raise anthropic.APITimeoutError(request=httpx.Request("POST", "https://example.invalid"))

    class FakeClient:
        messages = FakeMessages()

    cfg = CopilotConfig.from_env()
    p = AnthropicProvider(cfg, client=FakeClient())
    with pytest.raises(ProviderUnavailable) as e:
        p.parse(system="s", user="u", schema=QuerySpec, task="t", session_spend=0)
    assert e.value.reason == "timeout"
    assert "timeout" in cfg.ledger_path.read_text()


def test_invalid_llm_output_schema_rejected():
    prov = MockProvider(lambda *a: {"intent": "run_sql", "sql": "DROP TABLE"})
    with pytest.raises(ProviderUnavailable):
        prov.parse(system="", user="", schema=QuerySpec, task="copilot_interpret", session_spend=0)


def test_restated_known_gap_is_not_a_claim(cp):
    txt = "To explain it we would need on-hand inventory and replenishment records."
    r = with_provider(cp, MockProvider(script({"intent": "missing_information"}, lambda u: ExplanationDraft(direct_answer=txt)))).ask("what is missing?")
    assert r.source == "live_ai_verified", r.verification
