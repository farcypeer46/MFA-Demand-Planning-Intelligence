"""Phase 3 fix6: conflicting evidence derived by code, both forecast weeks in one call, the computed peer status, and
revision statements read clause by clause. Each failure mechanism with its opposite (SYNTHETIC; no network, no API)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from mfa.ai_agents.budget import BudgetGuard
from mfa.ai_agents.llm import Ledger
from mfa.investigation import runner as rn
from mfa.investigation.agent import (
    InvestigationAgent,
    computed_peers,
    load_prompt,
    submit_tool,
    tool_defs,
    visible,
)
from mfa.investigation.assessments import competing_explanations
from mfa.investigation.frn_build import build_frn_database
from mfa.investigation.settings import default_settings
from mfa.investigation.tools import FRN_TOOLS, frn_open, run_tool
from mfa.investigation.tools_m5 import M5_TOOLS, detect_m5, m5_case, m5_open
from mfa.investigation.verification import VerificationReport
from tests.fixtures.fake_anthropic import FakeClient, all_evidence, tool_use
from tests.fixtures.synth_frn import make_frn_parquet
from tests.investigation.test_fix2_rules import Book, book, case, check, text_check
from tests.investigation.test_fix3 import m5_path, s  # noqa: F401  (fixtures)
from tests.investigation.test_fix4 import answer, signals

S = default_settings()
OLD = S.model_copy(update={"ruleset": "fix5"})
AVAILABILITY = {"change": 0.30, "share": 0.5, "prior": 0.2}
CALM = {"change": 0.02, "share": 0.2, "prior": 0.18}


@pytest.fixture(scope="module")
def frn(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    d = tmp_path_factory.mktemp("frn_fix6")
    build_frn_database(S, source=make_frn_parquet(d / "synthetic_train.parquet"), out=d / "frn.duckdb")
    con = frn_open(S, d / "frn.duckdb")
    return {"con": con, "case": rn.find_case(rn.detect_frn_cases(con, S, d / "c.parquet"), 11, 101, 5)}


def _bound(c: Any) -> dict[str, str]:
    return {"product": c.product, "location": c.location, "investigation_date": c.investigation_date}


def rivals(b: Book, direction: str = "down") -> set[str]:
    return set(competing_explanations(list(b.reg.records.values()), case(direction), S.exceptions))


# ------------------------------------------------------------------------------------- 1. conflicting evidence
@pytest.mark.parametrize(
    ("evidence", "expected"),
    [
        (
            {**AVAILABILITY, "sales": 5.0, "peers": (10, 1.0, 0.0)},
            {"availability_deterioration", "localized_movement"},
        ),
        ({**AVAILABILITY, "depth": -0.2}, {"availability_deterioration", "promotion_associated_movement"}),
        ({**AVAILABILITY}, set()),  # one explanation
        ({**CALM, "sales": 5.0, "peers": (10, 1.0, 0.0)}, set()),
        ({**CALM}, set()),  # none
        ({**CALM, "peers": (10, 0.7, 0.9), "depth": -0.2}, set()),  # a promotion can move every store
        (
            {**AVAILABILITY, "sales": 6.0, "peers": (10, 1.0, 0.0)},
            set(),
        ),  # the movement is below the threshold
        (
            {**AVAILABILITY, "sales": 5.0, "peers": (2, 1.0, 0.0)},
            set(),
        ),  # two stores are too few to say "localized"
    ],
)
def test_conflict_is_computed_from_the_evidence(evidence: dict[str, Any], expected: set[str]) -> None:
    assert rivals(signals(**{"peers": (10, 0.85, 0.4), **evidence})) == expected


def _claim(
    evidence: dict[str, Any], sufficient: bool, action: str = "monitor_next_period"
) -> VerificationReport:
    return check(
        signals(**evidence), sufficient=sufficient, action=action, assessment="plausible_explanation"
    )


def test_sufficient_evidence_is_rejected_only_when_code_finds_a_conflict() -> None:
    clash = {**AVAILABILITY, "sales": 5.0, "peers": (10, 1.0, 0.0)}
    bad = _claim(clash, sufficient=True)
    assert bad.state == "rejected" and "abstention_inconsistent" in bad.counts()
    assert _claim(clash, sufficient=False, action="investigate_availability").state == "accepted"
    assert _claim({**AVAILABILITY, "peers": (10, 0.85, 0.4)}, sufficient=True).state == "accepted"


def test_abstention_stays_possible_and_escalation_needs_no_submitted_conflict() -> None:
    thin = [("insufficient_evidence", "peer_count")]
    b = signals(**CALM, peers=(1, None, None))
    assert answer(b, thin, ruleset="fix6")[1].state == "accepted"
    for action, sufficient, ok in (
        ("escalate_to_planning_manager", False, True),
        ("escalate_to_planning_manager", True, False),
        ("request_additional_information", False, True),
    ):
        rep = check(b, "insufficient_evidence", cites=("peer_count",), action=action, sufficient=sufficient)
        assert (rep.state == "accepted") is ok, (action, sufficient, rep.failures)


def test_the_model_can_no_longer_submit_the_conflict() -> None:
    for rules, offered in (("fix5", True), ("fix6", False)):
        text = json.dumps(submit_tool("", rules)["input_schema"])
        assert ("conflicting_evidence" in text) is offered
        assert "insufficient_evidence" in text


# ------------------------------------------------------------------------------------- 2. both forecast weeks
def test_one_call_returns_both_weeks_with_their_targets(frn: dict[str, Any]) -> None:
    c = frn["case"]
    one, two = rn.new_context(frn["con"], S, c), rn.new_context(frn["con"], S, c)
    res = run_tool(one, FRN_TOOLS, "compare_forecast_versions", _bound(c))
    assert res["status"] == "ok" and not res["truncated"]
    for target in ("exception_week", "next_week"):
        run_tool(two, FRN_TOOLS, "compare_forecast_versions", {**_bound(c), "target": target})
    assert list(one.registry.records) == list(two.registry.records)  # same records, same ids
    shown = [visible(one, r) for r in one.registry.records.values()]
    assert {r["target_week"] for r in shown} == {"exception_week", "next_week"}
    assert all((r["target_period"][:10] > c.period_end) == (r["target_week"] == "next_week") for r in shown)
    # nothing known only after the investigation date: every forecast origin is on or before it
    assert all(
        r.origin is not None and r.origin <= c.investigation_date for r in one.registry.records.values()
    )
    # verification re-executes the logged call and gets the same ids
    call = one.registry.calls[-1]
    again = rn.rerun_fn(frn["con"], S, c)(call["tool"], call["params"])
    assert [r.evidence_id for r in again] == call["evidence_ids"]


def test_the_cutoff_still_holds_and_old_rules_still_need_a_target(frn: dict[str, Any]) -> None:
    c = frn["case"]
    late = {**_bound(c), "investigation_date": "2030-01-01"}
    ctx = rn.new_context(frn["con"], S, c)
    assert run_tool(ctx, FRN_TOOLS, "compare_forecast_versions", late)["status"] == "error"
    assert not ctx.registry.records
    old = rn.new_context(frn["con"], OLD, c)
    assert run_tool(old, FRN_TOOLS, "compare_forecast_versions", _bound(c))["status"] == "error"


def test_the_model_is_not_asked_for_a_target() -> None:
    for tools in (FRN_TOOLS, M5_TOOLS):
        for rules, asked in (("fix5", True), ("fix6", False)):
            d = next(x for x in tool_defs(tools, "", rules) if x["name"] == "compare_forecast_versions")
            assert ("target" in d["input_schema"]["properties"]) is asked
            assert ("target" in d["input_schema"]["required"]) is asked


# ------------------------------------------------------------------------------------- 3. peer status
@pytest.mark.parametrize(
    ("n", "median", "share", "status"),
    [
        (10, 0.897145, 0.4, "mixed"),  # shown as 0.90, but below the band: not localized
        (10, 0.900001, 0.0, "localized"),
        (3, 1.0, 0.0, "localized"),
        (2, 1.0, 0.0, "insufficient"),
        (10, 0.7, 0.9, "widespread"),
    ],
)
def test_peer_status_comes_from_stored_values(n: int, median: float, share: float, status: str) -> None:
    b = signals(**CALM, peers=(n, median, share))
    ctx: Any = type("Ctx", (), {"registry": b.reg, "case": case(), "settings": S})()
    out = computed_peers(ctx)
    assert out["peer_pattern"] == status and out["meaning"] != "not checked"


def test_each_dataset_keeps_its_own_peer_minimum() -> None:
    assert S.exceptions.peer_min == 3 and S.m5.peer_min_regions == 2


# ------------------------------------------------------------------------------------- 4. clause by clause
UP_THEN_DOWN = {"sales": 6.0, "exc": (8.0, 8.2), "nxt": (8.0, 7.5)}  # +0.2 away from sales, -0.5 toward them
PILOT = "The latest exception-week forecast moved up, away from sales, while the next-week forecast already moved down toward them."
WRONG, AMBIGUOUS = "revision_direction_contradiction", "revision_period_ambiguous"


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        (PILOT, None),
        ("The next-week forecast moved down toward sales, but the exception-week forecast moved up.", None),
        ("For the next week, the forecast moved down.", None),
        # the opposite of each true clause is still a contradiction
        ("The exception-week forecast moved down, while the next-week forecast moved down.", WRONG),
        ("The exception-week forecast moved up, while the next-week forecast moved up.", WRONG),
        ("The exception-week forecast moved toward sales.", WRONG),
        ("Both forecasts moved down toward sales.", WRONG),
        # no week named, and the two weeks differ
        ("The latest forecast moved down toward sales.", AMBIGUOUS),
        ("The forecast was revised upward.", AMBIGUOUS),
        # false for either week: a contradiction, not an ambiguity
        ("The forecast was not revised.", WRONG),
    ],
)
def test_each_clause_is_checked_against_its_own_week(text: str, kind: str | None) -> None:
    rep = text_check(book(**UP_THEN_DOWN), text)
    if kind is None:
        assert rep.state == "accepted", rep.failures
    else:
        assert rep.state == "rejected" and kind in rep.counts(), rep.failures


def test_an_unnamed_week_is_fine_when_both_weeks_agree() -> None:
    down = book(sales=6.0, exc=(8.0, 7.5), nxt=(8.0, 7.5))
    for text in ("The latest forecast moved down toward sales.", "Both forecasts moved down toward sales."):
        rep = text_check(down, text)
        assert rep.state == "accepted", rep.failures


def test_a_week_without_evidence_cannot_be_described() -> None:
    rep = text_check(book(nxt=None), "The next-week forecast moved down.")
    assert rep.state != "accepted" and "unsupported_factual_statement" in rep.counts()


# ------------------------------------------------------------------------------------- earlier corrections
def test_promotion_ending_and_negation_corrections_hold() -> None:
    promo = ("promotion_associated_movement", "activity_share_change")
    ended = signals(**CALM, activity=-0.5, depth=-0.12, active=0.0)
    assert answer(ended, [promo], assessment="plausible_explanation", ruleset="fix6")[1].state == "accepted"
    assert "ruled_out_but_shown" in answer(ended, ruled_out=(promo,), ruleset="fix6")[1].counts()
    for change, ok in ((-0.14, True), (0.30, False)):
        b = book(change=change, share=0.4, prior=0.4 - change)
        rep = text_check(b, "Sales fell without a rise in stockouts.")
        assert ("availability_direction_contradiction" not in rep.counts()) is ok


def test_prompt_v7_keeps_the_earlier_rules_and_older_prompts_are_untouched() -> None:
    for arm, folder in (("C", "investigation_fixed_context"), ("D", "investigation")):
        new = load_prompt(arm, "v7", S.notice_frn, 14)
        assert "conflicting_evidence" not in new and "peer_pattern" in new
        old = Path(f"mfa/ai_agents/prompts/{folder}/v6.md").read_text()
        kept = [x for x in old.splitlines() if "ended" in x or "ending" in x]
        assert kept and all(x in Path(f"mfa/ai_agents/prompts/{folder}/v7.md").read_text() for x in kept)


def test_a_submitted_conflict_is_sent_back_once(frn: dict[str, Any], tmp_path: Path) -> None:
    c = frn["case"]
    agent = S.agent.model_copy(
        update={"live_calls_authorized": True, "prompt_version": "v7", "fixed_context_prompt_version": "v7"}
    )
    x = S.model_copy(update={"agent": agent})

    def submit(finding: str) -> Any:
        def step(messages: list[dict[str, Any]]) -> list[Any]:
            i = next(r["evidence_id"] for r in all_evidence(messages) if r["metric"] == "forecast_lag1")
            claim = {"finding": finding, "assessment": "observed_pattern", "supporting_evidence": [i]}
            return [
                tool_use(
                    "submit_investigation",
                    {
                        "case_id": c.case_id,
                        "findings": [claim],
                        "evidence_sufficient": False,
                        "recommended_action": "monitor_next_period",
                        "action_supporting_evidence": [i],
                        "rationale": "The planner should look again next week.",
                    },
                )
            ]

        return step

    # a stray target is ignored: the call still returns both weeks
    fetch = [tool_use("compare_forecast_versions", {**_bound(c), "target": "exception_week"})]
    client = FakeClient(
        [lambda _: fetch, submit("conflicting_evidence"), submit("possible_temporary_fluctuation")],
        served_model="claude-haiku-5-5",
    )
    guard = BudgetGuard(Ledger(tmp_path / "l.csv"), 18.0, 1.0, tmp_path / "r.json", tmp_path / "r.lock")
    ag = InvestigationAgent(
        x, guard.ledger, guard, client=client, live=True, confirm_live=True, model="claude-haiku-5-5"
    )
    run = ag.investigate(rn.new_context(frn["con"], x, c), FRN_TOOLS)
    shown = all_evidence(client.calls[1]["messages"])
    assert {r["target_week"] for r in shown} == {"exception_week", "next_week"}
    assert run.status == "submitted" and run.invalid_submissions == 1 and run.submission is not None
    assert [f.finding for f in run.submission.findings] == ["possible_temporary_fluctuation"]


def test_m5_returns_both_weeks_and_its_two_region_status(m5_path: Path) -> None:  # noqa: F811
    con = m5_open(S, m5_path)
    c = m5_case(detect_m5(con, S, (245, 245)).iloc[0])
    ctx = rn.new_context(con, S, c)
    for tool in ("compare_forecast_versions", "compare_peer_stores"):
        assert run_tool(ctx, M5_TOOLS, tool, _bound(c))["status"] == "ok"
    weeks = {visible(ctx, r).get("target_week") for r in ctx.registry.records.values() if r.target_period}
    assert weeks == {"exception_week", "next_week"}
    count = next(r.value for r in ctx.registry.records.values() if r.metric == "peer_count")
    status = computed_peers(ctx)["peer_pattern"]
    # two regions are enough on M5 (FreshRetailNet needs three stores), and never read as "localized"
    assert count == 2 and status in ("regions_shared", "regions_not_shared", "regions_disagree")
    con.close()
