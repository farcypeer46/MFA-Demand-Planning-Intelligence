"""Phase 3 fix3: stockout duration, the M5 two-region peer rule, versions and the schema preflight (SYNTHETIC evidence and
fixtures; no network, no API call)."""

from __future__ import annotations

import argparse
import itertools
import json
from pathlib import Path
from typing import Any

import duckdb
import pytest

from mfa.ai_agents.budget import BudgetGuard
from mfa.ai_agents.llm import Ledger
from mfa.investigation import runner as rn
from mfa.investigation.agent import InvestigationAgent, submit_tool
from mfa.investigation.assessments import assess
from mfa.investigation.cards import render_markdown
from mfa.investigation.evidence import M5_FINDINGS, M5_PEER_STATUSES
from mfa.investigation.frn_build import build_frn_database
from mfa.investigation.settings import InvestigationSettings, default_settings, settings_for
from mfa.investigation.tools import FRN_TOOLS, InvestigationCase, frn_open, run_tool
from mfa.investigation.tools_m5 import detect_m5, m5_case, m5_open
from tests.fixtures.fake_anthropic import FakeClient, tool_use
from tests.fixtures.synth_frn import make_frn_parquet
from tests.investigation.test_fix2_rules import Book, C, book, case, check, text_check

MODEL = "claude-haiku-5-5"


@pytest.fixture(scope="module")
def s() -> InvestigationSettings:
    return default_settings()


@pytest.fixture(scope="module")
def frn(tmp_path_factory: pytest.TempPathFactory, s: InvestigationSettings) -> dict[str, Any]:
    d = tmp_path_factory.mktemp("frn_fix3")
    build_frn_database(s, source=make_frn_parquet(d / "synthetic_train.parquet"), out=d / "frn.duckdb")
    con = frn_open(s, d / "frn.duckdb")
    return {"con": con, "cases": rn.detect_frn_cases(con, s, d / "cases.parquet"), "path": d / "frn.duckdb"}


# ------------------------------------------------------------------------------------------------ stockout duration
def counted(
    full: float | None, partial: float | None, *, window: float | None = None, seen: float = 7, **kw: Any
) -> Book:
    b = book(**kw)
    b.add("full_day_stockout_days", full)
    b.add("partial_day_stockout_days", partial)
    b.add("full_day_stockout_days_window", full if window is None else window)
    b.add("availability_days_observed", seen)
    b.add("sellout_shape_days", 0)
    return b


@pytest.mark.parametrize(
    ("full", "partial", "seen", "status"),
    [
        (0, 5, 7, "partial_days_only"),  # 13 of 16 hours is a partial day
        (2, 1, 7, "full_days"),
        (0, 0, 7, "none"),
        (0, 0, 5, "insufficient"),  # two unrecorded days are unknown, not available and not stockouts
        (1, 0, 5, "full_days"),
        (None, None, 0, "insufficient"),
    ],
)
def test_duration_status(full: Any, partial: Any, seen: float, status: str) -> None:
    a = assess(counted(full, partial, seen=seen).reg.records.values(), case(), C)
    assert a.duration.status == status


# (text, full days, partial days, supported)
STATEMENTS = [
    # full days
    ("Stockouts rose, with several full-day sellouts in the week.", 0, 5, False),
    ("Stockouts rose, with several full-day sellouts in the week.", 3, 1, True),
    ("Stockouts rose, with several full-day sellouts in the week.", 1, 4, False),
    ("The product was out of stock for a full trading day.", 0, 3, False),
    ("The product was out of stock for a full trading day.", 1, 0, True),
    ("There were two full-day stockouts.", 2, 0, True),
    ("There were two full-day stockouts.", 5, 0, False),
    ("The item was unavailable from opening to closing on some days.", 0, 4, False),
    ("The item was unavailable from opening to closing on some days.", 2, 2, True),
    ("Shelves had no stock throughout the trading day.", 0, 2, False),
    ("Out-of-stock time covered all trading hours on most days.", 3, 2, False),
    ("Out-of-stock time covered all trading hours on most days.", 4, 2, True),
    ("Stockouts rose, lasting the entire day.", 0, 6, False),
    ("Sales fell on days the item was sold out all day.", 0, 6, False),
    ("The product was not available all day.", 0, 4, False),
    # the whole week and continuous stockouts
    ("The product was out of stock all week.", 6, 1, False),
    ("The product was out of stock all week.", 7, 0, True),
    ("The product was continuously out of stock.", 2, 5, False),
    ("The store had an uninterrupted stockout.", 7, 0, True),
    ("Stockouts occurred every day.", 1, 6, True),
    ("Stockouts occurred every day.", 1, 4, False),
    # negated and partial
    ("There were no full-day stockouts.", 0, 5, True),
    ("There were no full-day stockouts.", 1, 5, False),
    ("Stockouts covered part of the day, never a full day.", 0, 5, True),
    ("Only partial-day stockouts were recorded.", 0, 5, True),
    ("There were several partial-day stockouts.", 3, 0, False),
    # in stock
    ("The product stayed in stock all week.", 0, 3, False),
]


@pytest.mark.parametrize(("text", "full", "partial", "ok"), STATEMENTS)
def test_duration_statements_follow_the_evidence(text: str, full: int, partial: int, ok: bool) -> None:
    rep = text_check(counted(full, partial), text)
    assert ("stockout_duration_contradiction" not in rep.counts()) is ok, rep.failures
    assert (rep.state != "rejected") is ok


@pytest.mark.parametrize(
    "text",
    [
        # other subjects may be continuous, daily or full
        "Sales rose under continuous promotion while few stockouts occurred.",
        "The store ran activity on every day of that week, and stockouts were low.",
        "The stockout share rose, so observed sales may not reflect full demand.",
        "A full review of stock records is needed.",
        "Stockouts rose in one continuous stretch of hours.",
        "Check whether the product was out of stock all day.",
    ],
)
def test_no_duration_claim_is_read_into_other_wording(text: str) -> None:
    rep = text_check(counted(0, 5), text)
    assert "stockout_duration_contradiction" not in rep.counts(), rep.failures


def test_unsettled_or_hedged_duration_is_repaired_not_accepted() -> None:
    claim = "The product was out of stock for a full day."
    for b in (book(), counted(0, 3, seen=5)):  # never gathered; two days without a record
        rep = text_check(b, claim)
        assert rep.state == "repaired" and rep.accepted is not None and claim not in rep.accepted.rationale
    assert text_check(counted(0, 5), "The product may have been out of stock all day.").state == "repaired"
    assert text_check(counted(0, 5), "Peer stores were sold out all day.").state == "repaired"


def test_earlier_weeks_are_checked_against_the_window() -> None:
    text = "Recent weeks had full-day stockouts."
    assert text_check(counted(0, 5, window=4), text).state == "accepted"
    assert text_check(counted(0, 5, window=0), text).state == "rejected"


def test_most_trading_hours_needs_more_than_half() -> None:
    text = "The product was out of stock for most trading hours."
    assert text_check(counted(2, 3, share=0.6), text).state == "accepted"
    assert text_check(counted(2, 3, share=0.4), text).state == "rejected"


def test_typed_duration_must_match() -> None:
    b = counted(0, 5)
    good = assess(b.reg.records.values(), case(), C).facts()
    assert good.stockout_duration == "partial_days_only"
    assert check(b, facts=good).state == "accepted"
    rep = check(b, facts=good.model_copy(update={"stockout_duration": "full_days"}))
    assert rep.state == "rejected" and "stated_fact_mismatch" in rep.counts()


def test_counts_come_from_the_daily_records_and_missing_days_are_not_stockouts(
    frn: dict[str, Any], s: InvestigationSettings, tmp_path: Path
) -> None:
    c = rn.find_case(frn["cases"], 11, 101, 5)
    bound = {"product": c.product, "location": c.location, "investigation_date": c.investigation_date}
    path = tmp_path / "edited.duckdb"
    path.write_bytes(frn["path"].read_bytes())
    where = "store_id = 11 AND product_id = 101 AND week_idx = 5"
    rw = duckdb.connect(str(path))
    rw.execute(f"UPDATE frn_daily SET oos_hours = 0 WHERE {where}")
    rw.execute(f"UPDATE frn_daily SET oos_hours = 16 WHERE {where} AND weekday = 1")
    rw.execute(f"UPDATE frn_daily SET oos_hours = 15 WHERE {where} AND weekday = 2")
    rw.close()

    def counts() -> dict[str, float | None]:
        con = frn_open(s, path)
        ctx = rn.new_context(con, s, c)
        assert run_tool(ctx, FRN_TOOLS, "check_availability", {**bound, "weeks_back": 1})["status"] == "ok"
        con.close()
        return {r.metric: r.value for r in ctx.registry.records.values() if "_day" in r.metric}

    got = counts()
    assert (got["full_day_stockout_days"], got["partial_day_stockout_days"]) == (1, 1)
    assert got["availability_days_observed"] == 7
    rw = duckdb.connect(str(path))
    rw.execute(f"UPDATE frn_daily SET oos_hours = NULL WHERE {where} AND weekday = 1")
    rw.close()
    got = counts()
    assert (got["full_day_stockout_days"], got["availability_days_observed"]) == (0, 6)


# ------------------------------------------------------------------------------------------------ FRN unchanged
def test_frn_arms_keep_their_findings_and_actions(frn: dict[str, Any], s: InvestigationSettings) -> None:
    """fix3 to fix6 leave FRN findings and actions as fix2 had them. fix7 changes FRN arm B on purpose (ADR-045, D1:
    fluctuation and bias are exclusive there too); its cards must still verify and show the stockout duration."""
    old = settings_for(s, "fix2")
    s7, s = s, s.model_copy(update={"ruleset": "fix6"})
    n = 0
    for _, row in frn["cases"].head(25).iterrows():
        c = rn.find_case(frn["cases"], int(row.store_id), int(row.product_id), int(row.week_idx))
        for arm in ("A", "B"):
            a, b = (rn.run_deterministic(frn["con"], x, c, arm) for x in (old, s))
            assert a.submission is not None and b.submission is not None and b.report is not None
            skip = {"stated_facts", *(["evidence_sufficient"] if arm == "A" else [])}
            assert a.submission.model_dump(exclude=skip) == b.submission.model_dump(exclude=skip)
            # fix6: evidence with competing explanations is never called sufficient
            assert a.submission.evidence_sufficient or not b.submission.evidence_sufficient
            assert b.report.state == "accepted" and b.card is not None and a.card is not None
            assert "Stockout duration" in render_markdown(b.card)
            assert "Stockout duration" not in render_markdown(a.card)
            c7 = rn.run_deterministic(frn["con"], s7, c, arm)
            assert c7.report is not None and c7.report.state == "accepted" and c7.card is not None
            assert "Stockout duration" in render_markdown(c7.card)
            n += 1
    assert n >= 10


def test_ai_schema_adds_duration_and_never_offers_the_m5_values() -> None:
    for rules in ("fix1", "fix2", "fix3", "fix4", "fix5", "fix6"):
        text = json.dumps(submit_tool("", rules)["input_schema"])
        assert not any(x in text for x in (*M5_FINDINGS, *M5_PEER_STATUSES))
        assert ("stockout_duration" in text) is (rules in ("fix3", "fix4", "fix5", "fix6"))
        assert ("ruled_out" in text) is (rules in ("fix4", "fix5", "fix6"))


def test_only_output_limit_and_prompt_changed(s: InvestigationSettings) -> None:
    a, b = (settings_for(s, e).agent.model_dump() for e in ("fix2", "fix3"))
    changed = {k for k in a if a[k] != b[k]}
    assert changed == {"max_output_tokens", "prompt_version", "fixed_context_prompt_version"}
    assert b["max_output_tokens"] == 8192 and b["effort"] == "medium"
    assert b["adoption_p95_latency_s"] == 30 and b["live_calls_authorized"] is False
    assert s.experiments["fix3-pilot1"].cases == s.experiments["fix2-pilot1"].cases
    assert s.exceptions.peer_min == 3


# ------------------------------------------------------------------------------------------------ M5 peers
ITEM = "HOBBIES_1_001"  # TX falls to 30% of its forecast in week 245


@pytest.fixture(scope="module")
def m5_path(tmp_path_factory: pytest.TempPathFactory, s: InvestigationSettings) -> Path:
    from mfa.investigation.m5_build import build_m5_database
    from tests.fixtures.synth_m5_investigation import make_m5_source

    d = tmp_path_factory.mktemp("m5_fix3")
    src, result = make_m5_source(d)
    build_m5_database(s, source=src, result=result, out=d / "m5.duckdb")
    return d / "m5.duckdb"


COUNTER = itertools.count()


def region(state: str, week: int = 245, **cols: Any) -> str:
    sets = ", ".join(f"{k} = {'NULL' if v is None else v}" for k, v in cols.items())
    return (
        f"UPDATE m5_weekly SET {sets} WHERE item_id = '{ITEM}' AND state_id = '{state}' AND week_idx = {week}"
    )


def investigate(
    m5_path: Path, tmp: Path, s: InvestigationSettings, *edits: str, codes: tuple[str, ...] | None = None
) -> rn.InvestigationResult:
    path = tmp / f"m5_{next(COUNTER)}.duckdb"
    path.write_bytes(m5_path.read_bytes())
    rw = duckdb.connect(str(path))
    for e in (STOCKOUT, *edits):
        rw.execute(e)
    rw.close()
    con = m5_open(s, path)
    d = detect_m5(con, s, (245, 245))
    c = m5_case(d[d.case_id == f"M5-{ITEM}-TX-W245"].iloc[0])
    if codes is not None:
        c = InvestigationCase.model_validate({**c.model_dump(), "exception_codes": list(codes)})
    r = rn.run_deterministic(con, s, c, "B")
    con.close()
    assert r.report is not None and r.report.state == "accepted", r.report
    return r


def names(r: rn.InvestigationResult) -> dict[str, str]:
    assert r.submission is not None
    return {f.finding: f.assessment for f in r.submission.findings}


NO_STOCKOUT = f"UPDATE m5_weekly SET est_oos_share = 0, est_stockout_store_days = 0 WHERE item_id = '{ITEM}'"
FELL = {"units": 6}
STOCKOUT = region("TX", est_oos_share=0.5, est_stockout_store_days=14)


@pytest.mark.parametrize("missing", [("CA", "WI"), ("CA",)])
def test_zero_or_one_region_is_unavailable_and_blocks_nothing(
    m5_path: Path, tmp_path: Path, s: InvestigationSettings, missing: tuple[str, ...]
) -> None:
    r = investigate(m5_path, tmp_path, s, *[region(x, stores_listed=0) for x in missing])
    assert r.card is not None and r.card.peer_status is not None and r.submission is not None
    assert not set(names(r)) & {*M5_FINDINGS, "insufficient_evidence"}
    assert names(r)["availability_deterioration"] == "plausible_explanation"  # a non-peer finding stands
    assert r.submission.recommended_action == "investigate_availability"
    med = next(x for x in r.registry.records.values() if x.metric == "peer_median_ratio")
    assert med.value is None and "not available" in str(med.note)


def test_two_agreeing_regions_are_limited_evidence_only(
    m5_path: Path, tmp_path: Path, s: InvestigationSettings
) -> None:
    held = investigate(m5_path, tmp_path, s)
    assert names(held)["regional_movement_not_shared"] == "observed_pattern"
    fell = investigate(m5_path, tmp_path, s, region("CA", **FELL), region("WI", **FELL))
    got = names(fell)
    assert got["regional_movement_shared"] == "observed_pattern"
    # evidence against a local availability problem: the hypothesis is weakened, not confirmed or removed
    assert got["availability_deterioration"] == "unconfirmed_hypothesis"
    assert fell.submission is not None and not fell.submission.evidence_sufficient


def test_regions_alone_never_justify_a_conclusion(
    m5_path: Path, tmp_path: Path, s: InvestigationSettings
) -> None:
    r = investigate(m5_path, tmp_path, s, NO_STOCKOUT, region("CA", **FELL), region("WI", **FELL))
    assert set(names(r)) == {"regional_movement_shared", "insufficient_evidence"}
    assert r.submission is not None and not r.submission.evidence_sufficient
    assert r.submission.recommended_action == "monitor_next_period"


def test_two_disagreeing_regions_support_nothing(
    m5_path: Path, tmp_path: Path, s: InvestigationSettings
) -> None:
    r = investigate(m5_path, tmp_path, s, region("CA", **FELL))
    assert not set(names(r)) & set(M5_FINDINGS)
    assert names(r)["availability_deterioration"] == "plausible_explanation"
    assert r.card is not None and r.card.peer_status is not None
    assert "no clear pattern" in r.card.peer_status.text


@pytest.mark.parametrize("gap", [{"price": None}, {"stores_listed": 0, "units": 0}, {"units": None}])
def test_a_missing_observation_is_not_a_movement(
    m5_path: Path, tmp_path: Path, s: InvestigationSettings, gap: dict[str, Any]
) -> None:
    r = investigate(m5_path, tmp_path, s, region("CA", **gap))
    n = next(x for x in r.registry.records.values() if x.metric == "peer_count")
    assert n.value == 1 and not set(names(r)) & set(M5_FINDINGS)


def test_independent_evidence_is_enough_without_regions(
    m5_path: Path, tmp_path: Path, s: InvestigationSettings
) -> None:
    gone = (region("CA", stores_listed=0), region("WI", stores_listed=0))
    # the code E4 needs a real bias behind it: forecasts of the last four weeks well above sales
    over = (
        "UPDATE m5_forecast_versions SET fcst = 1.6 * fcst "
        f"WHERE item_id = '{ITEM}' AND state_id = 'TX' AND target_week BETWEEN 242 AND 245"
    )
    r = investigate(m5_path, tmp_path, s, NO_STOCKOUT, over, *gone, codes=("E1", "E4"))
    assert "persistent_forecast_bias" in names(r) and "insufficient_evidence" not in names(r)
    new_item = investigate(m5_path, tmp_path, s, NO_STOCKOUT, *gone, codes=("E1", "E12"))
    assert "insufficient_evidence" in names(new_item)  # the exception's own reason still applies


def test_contradictory_signals_still_abstain(m5_path: Path, tmp_path: Path, s: InvestigationSettings) -> None:
    # estimated availability worsened, and a promotion ended in the same week
    promo = [region("TX", w, price_cut_observed="TRUE", mean_discount_depth=0.3) for w in range(241, 245)]
    r = investigate(m5_path, tmp_path, s, *promo)
    assert "conflicting_evidence" in names(r) and r.submission is not None
    assert not r.submission.evidence_sufficient
    assert r.submission.recommended_action == "request_additional_information"


def test_earlier_rulesets_keep_the_minimum_of_three(
    m5_path: Path, tmp_path: Path, s: InvestigationSettings
) -> None:
    r = investigate(m5_path, tmp_path, settings_for(s, "fix2"))
    assert "insufficient_evidence" in names(r) and not set(names(r)) & set(M5_FINDINGS)


# ------------------------------------------------------------------------------------------------ preflight
def test_preflight_checks_both_schemas_and_blocks_the_pilot(
    s: InvestigationSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mfa.investigation import commands as cmds

    x = s.model_copy(update={"agent": settings_for(s, "fix4-pilot2").agent})
    x = x.model_copy(update={"agent": x.agent.model_copy(update={"live_calls_authorized": True})})
    guard = BudgetGuard(Ledger(tmp_path / "l.csv"), 18.0, 1.0, tmp_path / "r.json", tmp_path / "r.lock")

    def refuse(m: list[dict[str, Any]]) -> list[Any]:
        raise ValueError("compiled grammar is too large")

    client = FakeClient([lambda m: [tool_use("submit_investigation", {}, 1)], refuse], served_model=MODEL)
    ag = InvestigationAgent(x, guard.ledger, guard, client=client, live=True, confirm_live=True, model=MODEL)
    res = ag.preflight(FRN_TOOLS)
    assert res["C"]["accepted"] and not res["D"]["accepted"]
    assert all(c["max_tokens"] == 16 for c in client.calls)
    assert len(client.calls[1]["tools"]) == len(FRN_TOOLS) + 1

    monkeypatch.setattr(cmds, "_exp_paths", lambda e: (s, x, str(tmp_path)))
    args = argparse.Namespace(
        experiment="fix4-pilot2", max_spend_usd=1.0, confirm_live=False, limit=0, model=None
    )
    assert cmds.cmd_investigation_pilot(args) == 3
    (tmp_path / "preflight.json").write_text(json.dumps({"accepted": False}))
    assert cmds.cmd_investigation_pilot(args) == 3


@pytest.mark.parametrize("fix", ["fix2", "fix3", "fix4"])
def test_recorded_prompt_and_schema_hashes_still_reproduce(s: InvestigationSettings, fix: str) -> None:
    from mfa.ai_agents.llm import prompt_hash
    from mfa.investigation.agent import load_prompt, tool_defs

    rows = Path(f"docs/phase3_{fix}/live/pilot1/live_ai_progress.jsonl").read_text().splitlines()
    recorded = {json.loads(x)["arm"]: json.loads(x)["prompt_hash"] for x in rows}
    a = settings_for(s, fix).agent
    defs = {
        "C": [submit_tool(a.rationale_guidance, fix)],
        "D": tool_defs(FRN_TOOLS, a.rationale_guidance, fix),
    }
    for arm in ("C", "D"):
        text = load_prompt(arm, a.prompt_version, s.notice_frn, a.max_tool_calls)
        assert prompt_hash(MODEL, text, json.dumps(defs[arm])) == recorded[arm]
