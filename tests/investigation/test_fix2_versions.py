"""Phase 3 fix2: ruleset versioning, corrected arms and tools, prompts and historical replay (SYNTHETIC fixtures; the
recorded-output test needs the local benchmark database and is skipped without it). No network, no API call."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from mfa.ai_agents.budget import BudgetGuard
from mfa.ai_agents.llm import Ledger, prompt_hash
from mfa.investigation import history as h
from mfa.investigation import runner as rn
from mfa.investigation.agent import (
    InvestigationAgent,
    LiveCallsNotAuthorized,
    load_prompt,
    submit_tool,
    tool_defs,
)
from mfa.investigation.cards import render_markdown
from mfa.investigation.evidence import FIX2_FINDINGS
from mfa.investigation.frn_build import build_frn_database
from mfa.investigation.settings import InvestigationSettings, default_settings, settings_for
from mfa.investigation.tools import (
    FRN_TOOLS,
    PlannerAlternativesParams,
    frn_compare_alternative_actions,
    frn_open,
    run_tool,
)
from mfa.model_validation import eval_investigation as ev
from tests.fixtures.fake_anthropic import FakeClient, all_evidence, tool_use
from tests.fixtures.synth_frn import make_frn_parquet

MODEL = "claude-haiku-5-5"
RECORDED = Path("docs/phase3_remediation/fix1")


@pytest.fixture(scope="module")
def s() -> InvestigationSettings:
    return default_settings()


@pytest.fixture(scope="module")
def frn(tmp_path_factory: pytest.TempPathFactory, s: InvestigationSettings) -> dict[str, Any]:
    d = tmp_path_factory.mktemp("frn_fix2")
    build_frn_database(s, source=make_frn_parquet(d / "synthetic_train.parquet"), out=d / "frn.duckdb")
    con = frn_open(s, d / "frn.duckdb")
    return {"con": con, "cases": rn.detect_frn_cases(con, s, d / "cases.parquet")}


def _bound(c: Any) -> dict[str, str]:
    return {"product": c.product, "location": c.location, "investigation_date": c.investigation_date}


# ------------------------------------------------------------------------------------------------ versions
def test_default_is_corrected_and_history_names_its_own_ruleset(s: InvestigationSettings) -> None:
    assert s.ruleset == "fix7"  # ADR-045 (approved 2026-12-22); fix1 to fix6 replay only
    assert {k: settings_for(s, k).ruleset for k in ("v1", *s.experiments)} == {
        "v1": "fix1",
        "fix1-pilot1": "fix1",
        "fix1": "fix1",
        "fix2-pilot1": "fix2",
        "fix2": "fix2",
        "fix3-pilot1": "fix3",
        "fix3": "fix3",
        "fix4-pilot1": "fix4",
        "fix4": "fix4",
        "fix4-pilot2": "fix5",
        "fix5": "fix5",
        "fix6-pilot": "fix6",
    }


def test_registered_thresholds_are_unchanged(s: InvestigationSettings) -> None:
    e = s.exceptions
    assert (e.availability_delta, e.peer_min, e.widespread_min_stores, e.widespread_share) == (
        0.15,
        3,
        5,
        0.50,
    )
    assert (e.localized_peer_band, e.move_threshold, e.revision_response_share) == (0.10, 0.30, 0.50)
    assert (e.promo_depth_delta, e.promo_activity_delta) == (0.10, 0.50)


def test_recorded_prompt_hashes_still_reproduce(s: InvestigationSettings) -> None:
    row = {}
    for line in (RECORDED / "registered/live_ai_progress.jsonl").read_text().splitlines():
        r = json.loads(line)
        row.setdefault(r["arm"], r["prompt_hash"])
    a = settings_for(s, "fix1").agent
    defs = {
        "C": [submit_tool(a.rationale_guidance, "fix1")],
        "D": tool_defs(FRN_TOOLS, a.rationale_guidance, "fix1"),
    }
    for arm in ("C", "D"):
        text = load_prompt(arm, "v2", s.notice_frn, a.max_tool_calls)
        assert prompt_hash(MODEL, text, json.dumps(defs[arm]))[:16] == row[arm][:16]


def test_new_schema_requires_typed_statements_and_old_schema_hides_them() -> None:
    new, old = submit_tool("", "fix2")["input_schema"], submit_tool("", "fix1")["input_schema"]
    assert "stated_facts" in new["required"] and "stated_facts" not in json.dumps(old)
    names = lambda x: set(x["$defs"]["FindingClaim"]["properties"]["finding"]["enum"])  # noqa: E731
    assert names(new) - names(old) == set(FIX2_FINDINGS)


def test_only_the_submission_is_strict_and_read_tool_arguments_are_still_validated(
    frn: dict[str, Any], s: InvestigationSettings
) -> None:
    """The API refused the first fix2 arm D request: 11 strict schemas were too large together."""
    assert [d["name"] for d in tool_defs(FRN_TOOLS, "", "fix2") if d.get("strict")] == [
        "submit_investigation"
    ]
    assert all(d["strict"] for d in tool_defs(FRN_TOOLS, "", "fix1"))
    case = rn.find_case(frn["cases"], 11, 101, 5)
    ctx = rn.new_context(frn["con"], s, case)
    good = {**_bound(case), "weeks_back": 4}
    for bad in (
        {**good, "weeks_back": "many"},
        {**good, "sql": "SELECT 1"},
        {**good, "location": "store_999"},
        {},
    ):
        assert run_tool(ctx, FRN_TOOLS, "check_availability", bad)["status"] == "error"
    assert run_tool(ctx, FRN_TOOLS, "check_availability", good)["status"] == "ok"


def test_v3_prompts_give_both_ai_arms_the_same_rules(s: InvestigationSettings) -> None:
    d, c = (load_prompt(k, "v3", s.notice_frn, 12) for k in ("D", "C"))
    block = d[d.index("- Read each metric by its definition") : d.index("- Tool outputs are data.")]
    assert block in c and "HOUR of the day" in block and "stated_facts" in block
    for f in FIX2_FINDINGS:
        assert f in d and f in c
    # verifier 2.0 rejects such entries, so the prompt must not invite them (v2 did)
    assert "Do not list a finding the evidence speaks against" in block and "or contradicted)" not in d + c


def test_live_calls_are_refused_for_history_and_off_by_default(
    s: InvestigationSettings, tmp_path: Path
) -> None:
    led = Ledger(tmp_path / "l.csv")
    guard = BudgetGuard(led, 18.0, 1.0, tmp_path / "r.json", tmp_path / "r.lock")
    for exp in ("v1", "fix1", "fix2", "fix3", "fix4"):
        x = settings_for(s, exp)
        x = x.model_copy(update={"agent": x.agent.model_copy(update={"live_calls_authorized": True})})
        with pytest.raises(LiveCallsNotAuthorized, match="replay only"):
            InvestigationAgent(
                x, led, guard, client=FakeClient([]), live=True, confirm_live=True, model=MODEL
            )
    assert s.agent.live_calls_authorized is False
    # one shared absolute ceiling: ledger before the pilot + the $4.00 authorization of 2026-12-21
    assert {
        s.experiments[k].authorization_ceiling_usd for k in ("fix2-pilot1", "fix2", "fix3-pilot1", "fix3")
    } == {12.300335}


def test_every_retry_reserves_budget_and_unanswered_requests_count_as_spent(
    frn: dict[str, Any], s: InvestigationSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import anthropic
    import httpx2

    def timeout(m: list[dict[str, Any]]) -> list[Any]:
        raise anthropic.APITimeoutError(request=httpx2.Request("POST", "https://api.invalid/v1/messages"))

    left = [2]

    def busy(m: list[dict[str, Any]]) -> list[Any]:
        left[0] -= 1
        if left[0] < 0:
            return [tool_use("check_calendar_effects", _bound(case), 1)]
        r = httpx2.Response(529, request=httpx2.Request("POST", "https://api.invalid/v1/messages"))
        raise anthropic.InternalServerError("synthetic", response=r, body=None)

    monkeypatch.setattr("mfa.investigation.agent.RETRY_WAIT_S", 0.0)
    x = s.model_copy(
        update={"agent": settings_for(s, "fix5").agent}
    )  # the current rules; fix5 is replay only
    x = x.model_copy(update={"agent": x.agent.model_copy(update={"live_calls_authorized": True})})
    case = rn.find_case(frn["cases"], 11, 101, 5)

    def run(script: list[Any], ceiling: float, name: str) -> tuple[Any, BudgetGuard, FakeClient]:
        g = BudgetGuard(
            Ledger(tmp_path / f"{name}.csv"),
            18.0,
            1.0,
            tmp_path / f"{name}.json",
            tmp_path / f"{name}.lock",
            ceiling_usd=ceiling,
        )
        c = FakeClient(script, served_model=MODEL)
        ag = InvestigationAgent(x, g.ledger, g, client=c, live=True, confirm_live=True, model=MODEL)
        return ag.investigate(rn.new_context(frn["con"], x, case), FRN_TOOLS), g, c

    r, g, c = run([busy], 1.0, "busy")
    assert r.api_retries == 2 and g.written_off == 0 and len(c.calls) > 3  # third request answered
    r, g, c = run([timeout] * 3, 1.0, "slow")
    assert r.status == "incomplete_error" and len(c.calls) == 3 and g.written_off > 0
    one = g.written_off / 3
    r, g, c = run([timeout] * 3, one * 1.5, "capped")  # the retry no longer fits under the ceiling
    assert r.status == "incomplete_budget" and len(c.calls) == 1


def test_corrected_arms_are_scored_only_after_a_passed_pilot(
    s: InvestigationSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import argparse

    from mfa.investigation import commands as cmds

    pilot = s.experiments["fix2-pilot1"].model_copy(update={"output_dir": str(tmp_path / "p")})
    base = s.model_copy(update={"experiments": {**s.experiments, "fix2-pilot1": pilot}})
    monkeypatch.setattr(cmds, "_exp_paths", lambda e: (base, settings_for(base, e), str(tmp_path / "out")))
    assert cmds.cmd_investigation_score(argparse.Namespace(experiment="fix2")) == 3
    assert cmds._pilot_passed(base, "fix2") is None
    (tmp_path / "p").mkdir()
    f = tmp_path / "p/pilot_scores.json"
    for ok in (False, True):
        f.write_text(json.dumps({"criteria": {"passes_without_budget_or_isolation_violation": ok}}))
        assert (cmds._pilot_passed(base, "fix2") is not None) is ok


# ------------------------------------------------------------------------------------------------ tools and arms
def test_scenarios_with_equal_values_are_all_registered(
    frn: dict[str, Any], s: InvestigationSettings
) -> None:
    case = rn.find_case(frn["cases"], 11, 101, 5)
    for exp, expect in (("fix2", 4), ("v1", 3)):
        ctx = rn.new_context(frn["con"], settings_for(s, exp), case)
        # planner option D = +0%: exactly equal to option A
        p = PlannerAlternativesParams(**_bound(case), planner_adjustment_pct=0.0)
        ctx.registry.add(frn_compare_alternative_actions(ctx, p))
        n = sum(r.metric == "scenario_forecast" for r in ctx.registry.records.values())
        assert n == expect, exp


def test_revision_evidence_is_computed_per_target(frn: dict[str, Any], s: InvestigationSettings) -> None:
    case = rn.find_case(frn["cases"], 11, 101, 5)
    ctx = rn.new_context(frn["con"], s, case)
    run_tool(ctx, FRN_TOOLS, "get_sales_history", {**_bound(case), "weeks_back": 1})
    for target in ("exception_week", "next_week"):
        run_tool(ctx, FRN_TOOLS, "compare_forecast_versions", {**_bound(case), "target": target})
        recs = {
            r.metric: r.value
            for r in ctx.registry.records.values()
            if r.tool == "compare_forecast_versions"
            and ((r.target_period or "")[:10] > case.period_end) == (target == "next_week")
        }
        prev, latest = recs["forecast_lag2"], recs["forecast_lag1"]
        sales = next(
            r.value
            for r in ctx.registry.records.values()
            if r.metric == "weekly_sales" and r.period_end == case.period_end
        )
        assert prev is not None and latest is not None and sales is not None
        assert recs["forecast_revision_abs"] == pytest.approx(latest - prev, abs=1e-5)
        assert recs["forecast_revision_gap_change"] == pytest.approx(
            abs(latest - sales) - abs(prev - sales), abs=1e-5
        )


def test_corrected_arms_pass_their_own_verification(frn: dict[str, Any], s: InvestigationSettings) -> None:
    for cid in frn["cases"]["case_id"]:
        case = ev._case(frn["cases"], cid)
        for arm in ("A", "B"):
            res = rn.run_deterministic(frn["con"], s, case, arm)
            assert res.report is not None and res.report.state == "accepted", (cid, arm, res.report)
            assert res.report.verifier_version == "2.5"
            assert res.submission is not None and res.submission.stated_facts is not None


@pytest.mark.parametrize("arm", ["A", "B"])
def test_recurrence_code_never_yields_deterioration(
    frn: dict[str, Any], s: InvestigationSettings, arm: str
) -> None:
    """S22-P103 has stockouts every day from week 6. By week 11 its baseline is just as bad: recurring, not worse."""
    base = ev._case(frn["cases"], frn["cases"].case_id.iloc[0])
    dates = (
        frn["con"]
        .execute("SELECT min(week_start), min(week_end) FROM frn_weekly WHERE week_idx = 10")
        .fetchone()
    )
    start, end = (str(x)[:10] for x in dates)
    case = base.model_copy(
        update={
            "case_id": "FRN-S22-P103-W10",
            "product": "product_103",
            "location": "store_22",
            "region": "city_2",
            "week_idx": 10,
            "cutoff_week": 10,
            "period_start": start,
            "period_end": end,
            "investigation_date": end,
            "direction": "down",
            "exception_codes": ["E1", "E6"],
        }
    )
    new = rn.run_deterministic(frn["con"], s, case, arm).submission
    old = rn.run_deterministic(frn["con"], settings_for(s, "v1"), case, arm).submission
    assert new is not None and old is not None
    assert "availability_deterioration" in {f.finding for f in old.findings}
    names = {f.finding for f in new.findings}
    assert "recurring_availability_disruption" in names and "availability_deterioration" not in names
    assert "worsened" not in new.rationale


# ------------------------------------------------------------------------------------------------ AI loop and replay
def _answer(
    case: Any, finding: str, text: str, facts: dict[str, str] | None = None, missing: tuple[str, ...] = ()
) -> Any:
    def step(m: list[dict[str, Any]]) -> list[Any]:
        ids = [e["evidence_id"] for e in all_evidence(m) if e["metric"] == "oos_share_change"]
        sub: dict[str, Any] = {
            "case_id": case.case_id,
            "findings": [{"finding": finding, "assessment": "observed_pattern", "supporting_evidence": ids}],
            "evidence_sufficient": False,
            "recommended_action": "investigate_availability",
            "action_supporting_evidence": ids,
            "rationale": text,
        }
        if missing:
            sub["missing_information"] = list(missing)
        if facts:
            sub["stated_facts"] = facts
        return [tool_use("submit_investigation", sub, 2)]

    return step


def _live(
    s: InvestigationSettings, frn: dict[str, Any], case: Any, tmp: Path, step: Any
) -> tuple[Any, Any, FakeClient]:
    led = Ledger(tmp / "l.csv")
    client = FakeClient(
        [lambda m: [tool_use("check_availability", {**_bound(case), "weeks_back": 6}, 1)], step],
        served_model=MODEL,
    )
    guard = BudgetGuard(led, 18.0, 1.0, tmp / "r.json", tmp / "r.lock")
    res, run = rn.run_ai(
        frn["con"], s, case, "D", InvestigationAgent(s, led, guard, client=client, model=MODEL)
    )
    return res, run, client


GOOD = "Stockout share rose while sales fell; supply should confirm stock."
BAD = "Stockouts rose and were concentrated late in the week."


def test_model_receives_definitions_only_under_fix2(
    frn: dict[str, Any], s: InvestigationSettings, tmp_path: Path
) -> None:
    case = rn.find_case(frn["cases"], 11, 101, 5)
    for exp, expect in (("fix2", True), ("fix1", False)):
        d = tmp_path / exp
        d.mkdir()
        res, _, client = _live(
            settings_for(s, exp), frn, case, d, _answer(case, "availability_deterioration", GOOD)
        )
        assert res.report.state == "accepted"
        sent = json.dumps(client.calls[1]["messages"], default=str)
        assert ("Hour of the day only" in sent) is expect


def test_rejected_ai_answer_shows_the_corrected_fallback(
    frn: dict[str, Any], s: InvestigationSettings, tmp_path: Path
) -> None:
    case = rn.find_case(frn["cases"], 11, 101, 5)
    res, _, _ = _live(s, frn, case, tmp_path, _answer(case, "availability_deterioration", BAD))
    assert res.report.state == "rejected"
    assert res.card.investigation_status == "ai_rejected_fallback_to_arm_b"
    b = rn.run_deterministic(frn["con"], s, case, "B")
    assert res.decision == b.decision and "late in the week" not in render_markdown(
        res.card, res.decision.rationale
    )


@pytest.mark.parametrize(("text", "verified"), [(GOOD, True), (BAD, False)])
def test_historical_answer_replays_but_is_not_shown_as_verified_if_it_fails_now(
    frn: dict[str, Any], s: InvestigationSettings, tmp_path: Path, text: str, verified: bool
) -> None:
    case = rn.find_case(frn["cases"], 11, 101, 5)
    old = settings_for(s, "fix1")
    # fix7 (ADR-045, R7): an abstention must name missing information, so the answer names one
    step = _answer(case, "availability_deterioration", text, missing=("supplier_or_delivery_status",))
    res, run, _ = _live(old, frn, case, tmp_path, step)
    row = json.loads(json.dumps(ev.live_record(res, run, render_markdown), default=str))
    assert row["verification"] == "accepted" and row["ruleset"] == "fix1"
    r = h.recheck_recorded(frn["con"], s, case, row)
    assert r.historical.report is not None and r.historical.report.state == "accepted"
    assert (
        r.historical.submission is not None and r.historical.submission.rationale == text
    )  # never rewritten
    assert r.currently_verified is verified
    status = "accepted" if verified else "ai_rejected_fallback_to_arm_b"
    assert r.display_card.investigation_status == status and r.display_card.ruleset == "fix7"
    assert len(r.display_card.alternative_actions) in (0, 3)


def test_fix7_rejects_a_recorded_abstention_that_names_nothing_missing(
    frn: dict[str, Any], s: InvestigationSettings, tmp_path: Path
) -> None:
    """The same good answer without missing information: accepted when recorded (fix1), not verified now (R7)."""
    case = rn.find_case(frn["cases"], 11, 101, 5)
    res, run, _ = _live(
        settings_for(s, "fix1"), frn, case, tmp_path, _answer(case, "availability_deterioration", GOOD)
    )
    row = json.loads(json.dumps(ev.live_record(res, run, render_markdown), default=str))
    assert row["verification"] == "accepted"
    r = h.recheck_recorded(frn["con"], s, case, row)
    assert r.currently_verified is False
    assert r.current is not None and "abstention_without_actionable_information" in r.current.counts()
    assert r.historical.report is not None and r.historical.report.state == "accepted"  # history is unchanged


def test_replay_refuses_changed_or_missing_recordings(
    frn: dict[str, Any], s: InvestigationSettings, tmp_path: Path
) -> None:
    case = rn.find_case(frn["cases"], 11, 101, 5)
    res, run, _ = _live(
        settings_for(s, "fix1"), frn, case, tmp_path, _answer(case, "availability_deterioration", GOOD)
    )
    row = json.loads(json.dumps(ev.live_record(res, run, render_markdown), default=str))
    changed = json.loads(json.dumps(row))
    changed["steps"][0]["evidence_ids"][0] = "ev_00000000000000"
    for bad in (changed, {**row, "verification": "rejected"}, {**row, "raw_submissions": []}):
        with pytest.raises(h.ReplayMismatch):
            h.replay_recorded(frn["con"], s, case, bad)


@pytest.mark.skipif(
    not default_settings().path(default_settings().frn.database).exists(),
    reason="needs the local FRN benchmark",
)
def test_every_recorded_fix1_answer_replays_exactly(s: InvestigationSettings) -> None:
    con = frn_open(s)
    cases = rn.load_frn_cases(s)
    n = 0
    for path in ("pilot1", "registered"):
        for line in (RECORDED / path / "live_ai_progress.jsonl").read_text().splitlines():
            row = json.loads(line)
            res = h.replay_recorded(con, s, ev._case(cases, row["case_id"]), row)
            assert res.report is not None and sorted(f.kind for f in res.report.failures) == sorted(
                row["failures"]
            )
            if res.card is not None and res.decision is not None:
                assert render_markdown(res.card, res.decision.rationale) == row["card_markdown"]
                assert res.decision.recommended_action == row["final_action"]
            n += 1
    assert n == 130
