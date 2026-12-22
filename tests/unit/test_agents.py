"""Agents with fake Anthropic clients (offline, deterministic): schema handling, budget stop, citation gate."""

from __future__ import annotations

from types import SimpleNamespace as NS  # noqa: N814

import pandas as pd
import pytest

from mfa.ai_agents.llm import BudgetExceeded, Ledger, LlmClient, LlmError
from mfa.ai_agents.rootcause_agent import RootCauseAgent
from mfa.ai_agents.schemas import PromoEvent, SignalExtraction
from mfa.ai_agents.signal_agent import Email, SignalAgent, VerifiedEvent, events_to_records, verify_event
from mfa.governance_controls.sql_guard import ReadOnlySql, view_columns
from mfa.model_validation.regex_baseline import extract as regex_extract
from mfa.store import connect, refresh_views, write_table

USAGE = NS(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0, cache_creation_input_tokens=0)
EMAIL = Email(
    "E1",
    "2016-03-01",
    "Promo plan",
    "Hi team,\n- HOBBIES_1_001: 20% off, from March 5 to March 11, "
    "all stores.\n\nThanks,\nRetailer account team",
)


def _event(**kw):
    base = dict(
        item_id="HOBBIES_1_001",
        item_id_quote="HOBBIES_1_001",
        states=["CA", "TX", "WI"],
        states_quote="all stores",
        start_date="2016-03-05",
        start_date_quote="March 5",
        end_date="2016-03-11",
        end_date_quote="March 11",
        discount_pct=20.0,
        discount_quote="20% off",
        promo_price=None,
        promo_price_quote=None,
        regular_price=None,
        regular_price_quote=None,
        amount_off=None,
        amount_off_quote=None,
        promo_type="tpr",
        promo_type_quote="20% off",
        action="new",
        action_quote=None,
    )
    base.update(kw)
    return PromoEvent(**base)


class FakeMessages:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def parse(self, **kw):
        self.calls.append(kw)
        return self.responses.pop(0)

    def create(self, **kw):
        self.calls.append(kw)
        return self.responses.pop(0)


def _client(responses):
    msgs = FakeMessages(responses)
    return NS(messages=msgs, beta=NS(messages=msgs)), msgs


def test_signal_agent_parses_and_logs_cost(tmp_path):
    out = SignalExtraction(is_promo_related=True, events=[_event()])
    fake, msgs = _client([NS(parsed_output=out, usage=USAGE, stop_reason="end_turn")])
    ledger = Ledger(tmp_path / "ledger.csv")
    llm = LlmClient(ledger, 18.0, client=fake)
    got, _meta, status = SignalAgent(llm, "claude-haiku-5-5", "low", "v1").extract(EMAIL, "(no events)")
    assert status == "ok" and got == out and ledger.total() > 0
    kw = msgs.calls[0]
    assert "temperature" not in kw and kw["output_config"] == {"effort": "low"}
    assert kw["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "<email>" in kw["messages"][0]["content"]


def test_refusal_is_not_read_as_content(tmp_path):
    bad = NS(parsed_output=None, usage=USAGE, stop_reason="refusal")
    fake, _ = _client([bad, bad])
    llm = LlmClient(Ledger(tmp_path / "l.csv"), 18.0, client=fake)
    got, _, status = SignalAgent(llm, "claude-haiku-5-5", "low", "v1").extract(EMAIL, "")
    assert got is None and status.startswith("invalid_after_retry")


def test_budget_hard_stop(tmp_path):
    ledger = Ledger(tmp_path / "l.csv")
    ledger.add(
        {
            "ts_utc": "x",
            "task": "t",
            "model": "m",
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_read": 0,
            "cache_write": 0,
            "cost_usd": "18.5",
            "latency_s": "0",
            "prompt_hash": "h",
            "mode": "live",
            "batch": False,
        }
    )
    llm = LlmClient(ledger, 18.0, client=object())
    with pytest.raises(BudgetExceeded):
        llm.parse("signal", "claude-haiku-5-5", "s", "u", SignalExtraction, "low")


def test_sonnet_uses_server_side_fallback(tmp_path):
    out = SignalExtraction(is_promo_related=False, events=[])
    fake, msgs = _client([NS(parsed_output=out, usage=USAGE, stop_reason="end_turn")])
    LlmClient(Ledger(tmp_path / "l.csv"), 18.0, client=fake).parse(
        "signal", "claude-sonnet-5-5", "s", "u", SignalExtraction, "low"
    )
    assert (
        msgs.calls[0]["betas"] == ["server-side-fallback-2026-07-01"]
        and msgs.calls[0]["fallbacks"] == "default"
    )


def test_verifier_accepts_honest_and_rejects_fabricated():
    items = {"HOBBIES_1_001"}
    assert verify_event(_event(), EMAIL, items).usable
    v = verify_event(_event(discount_pct=40.0, discount_quote="40% off"), EMAIL, items)
    assert "discount_pct" in v.rejected and v.discount_pct is None


def test_verifier_computes_discount_from_prices_in_python():
    email = Email(
        "E2",
        "2016-03-01",
        "Promo",
        "- HOBBIES_1_001: now $7.50 (reg $10.00), from March 5 to March 11, all stores.",
    )
    ev = _event(
        discount_pct=None,
        discount_quote=None,
        promo_price=7.5,
        promo_price_quote="$7.50",
        regular_price=10.0,
        regular_price_quote="reg $10.00",
        promo_type_quote="now $7.50",
    )
    assert verify_event(ev, email, {"HOBBIES_1_001"}).discount_pct == 25.0


def test_regex_baseline_extracts_simple_email():
    out = regex_extract(EMAIL)
    assert out.events and out.events[0].item_id == "HOBBIES_1_001"


def _tool_use(name, inp, i):
    return NS(type="tool_use", name=name, input=inp, id=f"tu{i}")


@pytest.fixture
def rc_db(tmp_path):
    db = tmp_path / "rc.duckdb"
    sw = pd.DataFrame(
        {
            "item_id": "HOBBIES_1_001",
            "dept_id": "HOBBIES_1",
            "cat_id": "HOBBIES",
            "state_id": "CA",
            "week_idx": [1, 2, 3],
            "wm_yr_wk": [11101, 11102, 11103],
            "units": [5.0, 0.0, 0.0],
            "unconstrained_units": [5.0, 5.0, 5.0],
            "stockout_days": [0.0, 7.0, 7.0],
            "price": 9.99,
            "on_sale": True,
            "promo_flag": False,
            "npi": False,
        }
    )
    with connect(db) as con:
        write_table(con, "sales_weekly", sw)
        refresh_views(con, as_of_week_idx=3, asof_snapshot=sw.assign(known_as_of_week_idx=3))
    return db


def _rc_agent(tmp_path, responses):
    fake, msgs = _client(responses)
    llm = LlmClient(Ledger(tmp_path / "l.csv"), 18.0, client=fake)
    return RootCauseAgent(llm, "claude-sonnet-5-5", "medium", "v1", 0.005), msgs


def _sql(db):
    return ReadOnlySql(db, view_columns(db, ["v_sales_weekly"]), 1000, 5)


def test_rootcause_finding_with_valid_citation_passes(tmp_path, rc_db):
    sql = _sql(rc_db)
    q = "SELECT SUM(stockout_days) AS s FROM v_sales_weekly WHERE item_id = 'HOBBIES_1_001'"
    qid = sql.run(q).query_id  # the agent's query id is reproduced by running the same query first
    sql2 = _sql(rc_db)
    finding = {
        "exception_id": "EX1",
        "cause": "stockout_censoring",
        "confidence": "high",
        "evidence": [{"claim": "total stockout days for the item", "value": 14.0, "query_id": qid}],
    }
    agent, msgs = _rc_agent(
        tmp_path,
        [
            NS(content=[_tool_use("run_sql", {"sql": q}, 1)], usage=USAGE, stop_reason="tool_use"),
            NS(content=[_tool_use("submit_finding", finding, 2)], usage=USAGE, stop_reason="tool_use"),
        ],
    )
    vf, _ = agent.investigate({"exception_id": "EX1"}, sql2)
    assert not vf.blocked and vf.finding.cause == "stockout_censoring"
    assert msgs.calls[0]["tool_choice"] == {"type": "auto"}


def test_rootcause_fabricated_citation_is_blocked(tmp_path, rc_db):
    finding = {
        "exception_id": "EX1",
        "cause": "level_shift",
        "confidence": "high",
        "evidence": [{"claim": "made up", "value": 123.0, "query_id": "q_fake"}],
    }
    agent, _ = _rc_agent(
        tmp_path, [NS(content=[_tool_use("submit_finding", finding, 1)], usage=USAGE, stop_reason="tool_use")]
    )
    vf, _ = agent.investigate({"exception_id": "EX1"}, _sql(rc_db))
    assert vf.blocked and vf.status == "blocked_by_citation_gate"


def test_rootcause_max_tokens_degrades_gracefully(tmp_path, rc_db):
    agent, _ = _rc_agent(tmp_path, [NS(content=[], usage=USAGE, stop_reason="max_tokens")])
    vf, meta = agent.investigate({"exception_id": "EX1"}, _sql(rc_db))
    assert vf.blocked and vf.status.startswith("error") and meta is None


def test_llm_error_type():
    assert issubclass(LlmError, RuntimeError)


def test_rootcause_eval_subset_covers_every_cause() -> None:
    from mfa.model_validation.eval_rootcause import stratified
    from mfa.model_validation.inject import CAUSES, Case

    cases = [Case(f"C{c}{i}", "I", "CA", c, 264, "") for c in CAUSES for i in range(15)]
    pick = stratified(cases, 35)
    assert len(pick) == 35
    assert {c.cause for c in pick} == set(CAUSES)
    assert max(sum(p.cause == c for p in pick) for c in CAUSES) == 5


def test_rootcause_uncited_number_in_claim_text_is_blocked(tmp_path, rc_db):
    sql = _sql(rc_db)
    q = "SELECT SUM(stockout_days) AS s FROM v_sales_weekly WHERE item_id = 'HOBBIES_1_001'"
    qid = sql.run(q).query_id
    finding = {
        "exception_id": "EX1",
        "cause": "stockout_censoring",
        "confidence": "high",
        "evidence": [{"claim": "stockout days, up from about 3 a month ago", "value": 14.0, "query_id": qid}],
    }
    agent, _ = _rc_agent(
        tmp_path,
        [
            NS(content=[_tool_use("run_sql", {"sql": q}, 1)], usage=USAGE, stop_reason="tool_use"),
            NS(content=[_tool_use("submit_finding", finding, 2)], usage=USAGE, stop_reason="tool_use"),
        ],
    )
    vf, _ = agent.investigate({"exception_id": "EX1"}, _sql(rc_db))
    assert vf.blocked and vf.status == "blocked_by_claim_check"
    assert vf.uncited_numbers == ["3"]


def test_rootcause_claim_numbers_from_cited_result_rows_pass(tmp_path, rc_db):
    sql = _sql(rc_db)
    q = "SELECT week_idx, stockout_days FROM v_sales_weekly WHERE item_id = 'HOBBIES_1_001' ORDER BY week_idx"
    res = sql.run(q)
    rows, qid = res.rows, res.query_id
    wk, days = rows[-1]
    finding = {
        "exception_id": "EX1",
        "cause": "stockout_censoring",
        "confidence": "high",
        "evidence": [{"claim": f"stockout days in week {wk}", "value": float(days), "query_id": qid}],
    }
    agent, _ = _rc_agent(
        tmp_path,
        [
            NS(content=[_tool_use("run_sql", {"sql": q}, 1)], usage=USAGE, stop_reason="tool_use"),
            NS(content=[_tool_use("submit_finding", finding, 2)], usage=USAGE, stop_reason="tool_use"),
        ],
    )
    vf, _ = agent.investigate({"exception_id": "EX1"}, _sql(rc_db))
    assert vf.status == "ok", vf.uncited_numbers


def test_events_to_records_drops_dates_outside_calendar():
    """Audit 2026-12-20: an end date the calendar does not know (-1) must not create an inverted promo window."""
    email = Email("E9", "2016-03-01", "Promo", "body")
    weeks = {"2016-03-01": 10, "2016-03-05": 11}
    ok = VerifiedEvent("E9", "HOBBIES_1_001", ["CA"], "2016-03-05", None, 20.0, "tpr", "new")
    bad = VerifiedEvent("E9", "HOBBIES_1_001", ["TX"], "2016-03-05", "2017-01-01", 20.0, "tpr", "new")
    out = events_to_records([ok, bad], {"E9": email}, weeks)
    assert out["state_id"].tolist() == ["CA"]
    assert (out["end_idx"] >= out["start_idx"]).all()
