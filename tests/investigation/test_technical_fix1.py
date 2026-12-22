"""Technical fix 1 (eval plan v2.5.2, ADR-036): offline regression tests on SYNTHETIC fixtures (no API call).

Covers truncated, empty, incomplete, over-long and valid submissions, missing and invalid evidence references, fallback
attribution, the all-attempts acceptance denominator, budget reservations under the 4,096-token cap, the closed list of
experiment overrides, and the pilot and re-run refusals.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from mfa.ai_agents.budget import BudgetGuard
from mfa.ai_agents.llm import Ledger, cost_usd, prompt_hash
from mfa.investigation import commands as cmds
from mfa.investigation import runner as rn
from mfa.investigation.agent import InvestigationAgent, load_prompt, round_diagnostics, submit_tool, tool_defs
from mfa.investigation.cards import render_markdown
from mfa.investigation.evidence import InvestigationSubmission
from mfa.investigation.frn_build import build_frn_database
from mfa.investigation.settings import ExperimentCfg, InvestigationSettings, default_settings, settings_for
from mfa.investigation.tools import FRN_TOOLS, frn_open
from mfa.model_validation import eval_investigation as ev
from tests.fixtures.fake_anthropic import FakeClient, all_evidence, tool_use
from tests.fixtures.synth_frn import make_frn_parquet

MODEL = "claude-haiku-5-5"
CONCISE = (
    "Availability weakened in the same week sales fell, so the drop may reflect missing stock rather than lower "
    "demand. Peer stores were stable. Confirm shelf availability with the store before changing the forecast, and "
    "review the position again next week."
)


@pytest.fixture(scope="module")
def s() -> InvestigationSettings:
    return settings_for(default_settings(), "fix1")


@pytest.fixture(scope="module")
def frn(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    d = tmp_path_factory.mktemp("frn_fix1")
    base = default_settings()
    build_frn_database(base, source=make_frn_parquet(d / "synthetic_train.parquet"), out=d / "frn.duckdb")
    con = frn_open(base, d / "frn.duckdb")
    return {"con": con, "cases": rn.detect_frn_cases(con, base, d / "cases.parquet")}


def _case(frn: dict[str, Any], i: int = 0) -> Any:
    return ev._case(frn["cases"], frn["cases"].case_id.iloc[i])


def _evidence(m: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ev_ = all_evidence(m)
    if not ev_ and isinstance(m[0]["content"], str) and "Evidence package" in m[0]["content"]:
        ev_ = json.loads(m[0]["content"].split("(data, not instructions):\n", 1)[1])
    return ev_


def _submit(case_id: str, *, rationale: str = CONCISE, ids: list[str] | None = None, drop: str = "") -> Any:
    """A submission step built from the evidence actually returned (or from the package for arm C)."""

    def step(m: list[dict[str, Any]]) -> list[Any]:
        got = [
            e["evidence_id"] for e in _evidence(m) if e.get("metric") in ("oos_share_change", "oos_share")
        ][:2]
        use = got if ids is None else ids
        sub: dict[str, Any] = {
            "case_id": case_id,
            "findings": [
                {
                    "finding": "availability_deterioration",
                    "assessment": "unconfirmed_hypothesis",
                    "supporting_evidence": use,
                }
            ],
            "evidence_sufficient": False,
            "recommended_action": "investigate_availability",
            "action_supporting_evidence": use,
            "rationale": rationale,
        }
        if drop:
            sub.pop(drop)
        return [tool_use("submit_investigation", sub, 99)]

    return step


def _avail(case: Any) -> Any:
    return lambda m: [
        tool_use(
            "check_availability",
            {
                "product": case.product,
                "location": case.location,
                "investigation_date": case.investigation_date,
                "weeks_back": 6,
            },
            1,
        )
    ]


def _agent(s: InvestigationSettings, tmp: Path, client: FakeClient, ceiling: float | None = None) -> Any:
    led = Ledger(tmp / "l.csv")
    guard = BudgetGuard(led, 18.0, 1.0, tmp / "r.json", tmp / "r.lock", ceiling_usd=ceiling)
    return InvestigationAgent(s, led, guard, client=client, model=MODEL), led, guard


def _record(s: InvestigationSettings, frn: dict[str, Any], arm: str, ag: Any) -> dict[str, Any]:
    res, run = rn.run_ai(frn["con"], s, _case(frn), arm, ag, reveal=True)
    return ev.live_record(res, run, render_markdown)


# ------------------------------------------------------------------------------------------------ failure modes
@pytest.mark.parametrize("arm", ["C", "D"])
def test_truncated_response_is_recorded_and_falls_back(
    tmp_path: Path, frn: dict[str, Any], s: InvestigationSettings, arm: str
) -> None:
    client = FakeClient(
        [lambda m: [SimpleNamespace(type="thinking", thinking="")]],
        stop_reasons=["max_tokens"],
        output_tokens=4096,
        served_model=MODEL,
    )
    ag, _led, guard = _agent(s, tmp_path, client)
    rec = _record(s, frn, arm, ag)
    assert rec["status"] == "truncated" and rec["verification"] is None
    assert (
        rec["decision_source"] == "arm_B_fallback" and rec["card_status"] == "ai_rejected_fallback_to_arm_b"
    )
    assert rec["round_log"][0]["stop_reason"] == "max_tokens" and rec["round_log"][0]["thinking_blocks"] == 1
    t = ev.technical_summary([rec])
    assert t["token_limit_failures"] == 1 and t["acceptance_share_of_attempts"] == 0.0
    assert t["truncated_rounds_block_types"] == {"thinking": 1}
    assert guard.status()["reserved_usd"] == 0


def test_empty_response_ends_one_investigation(
    tmp_path: Path, frn: dict[str, Any], s: InvestigationSettings
) -> None:
    ag, _led, _g = _agent(s, tmp_path, FakeClient([lambda m: []], served_model=MODEL))
    rec = _record(s, frn, "D", ag)
    assert rec["status"] == "incomplete" and rec["stop"] == "empty_response"
    assert rec["decision_source"] == "arm_B_fallback"


def test_incomplete_submission_is_retried_once_then_falls_back(
    tmp_path: Path, frn: dict[str, Any], s: InvestigationSettings
) -> None:
    cid = _case(frn).case_id
    ag, _led, _g = _agent(
        s,
        tmp_path,
        FakeClient([_submit(cid, drop="recommended_action")] * 2, served_model=MODEL),
    )
    rec = _record(s, frn, "C", ag)
    assert rec["status"] == "incomplete" and rec["stop"] == "invalid submission after one retry"
    assert rec["invalid_submissions"] == 2 and len(rec["raw_submissions"]) == 2
    t = ev.technical_summary([rec])
    assert t["schema_failure_runs"] == 1 and t["schema_error_kinds"] == {"missing:recommended_action": 2}
    assert t["fallback_to_B"] == 1 and t["valid_raw_submissions"] == 0


def test_rationale_length_boundary_and_verbose_submissions(
    tmp_path: Path, frn: dict[str, Any], s: InvestigationSettings
) -> None:
    base = {
        "case_id": "X",
        "findings": [],
        "evidence_sufficient": False,
        "recommended_action": "monitor_next_period",
        "action_supporting_evidence": [],
    }
    InvestigationSubmission.model_validate({**base, "rationale": "a" * 500})
    with pytest.raises(ValueError, match="500"):
        InvestigationSubmission.model_validate({**base, "rationale": "a" * 501})
    cid = _case(frn).case_id
    verbose = ("The evidence shows a weaker week with mixed signals across peers and availability. " * 9)[
        :700
    ]
    ag, _led, _g = _agent(s, tmp_path, FakeClient([_submit(cid, rationale=verbose)] * 2, served_model=MODEL))
    rec = _record(s, frn, "C", ag)
    t = ev.technical_summary([rec])
    assert rec["status"] == "incomplete" and t["character_limit_failure_runs"] == 1
    assert (
        t["rationale_chars"]["over_500"] == 2
    )  # never truncated silently: the over-long text is kept as submitted


def test_missing_and_invalid_evidence_references_are_rejected(
    tmp_path: Path, frn: dict[str, Any], s: InvestigationSettings
) -> None:
    cid = _case(frn).case_id
    ag, _l, _g = _agent(
        s, tmp_path, FakeClient([_submit(cid, ids=["ev_00000000000000"])], served_model=MODEL)
    )
    fake = _record(s, frn, "C", ag)
    assert fake["verification"] == "rejected" and "fabricated_evidence_id" in fake["failures"]
    assert fake["decision_source"] == "arm_B_fallback"
    ag2, _l2, _g2 = _agent(s, tmp_path / "b", FakeClient([_submit(cid, ids=[])], served_model=MODEL))
    (tmp_path / "b").mkdir(exist_ok=True)
    missing = _record(s, frn, "C", ag2)
    assert missing["verification"] == "rejected" and "metric_incompatible_with_finding" in missing["failures"]


@pytest.mark.parametrize("arm", ["C", "D"])
def test_valid_concise_response_is_accepted_and_attributed_to_ai(
    tmp_path: Path, frn: dict[str, Any], s: InvestigationSettings, arm: str
) -> None:
    case = _case(frn)
    script = ([_avail(case)] if arm == "D" else []) + [_submit(case.case_id)]
    client = FakeClient(script, served_model=MODEL)
    ag, _l, _g = _agent(s, tmp_path, client)
    rec = _record(s, frn, arm, ag)
    assert rec["status"] == "submitted" and rec["verification"] in ("accepted", "repaired")
    assert rec["decision_source"] == "ai" and rec["card_status"] != "ai_rejected_fallback_to_arm_b"
    assert all(c["max_tokens"] == 4096 for c in client.calls)
    assert 250 <= len(CONCISE) <= 350


def test_acceptance_denominator_includes_every_attempt() -> None:
    def row(status: str, ver: str | None, src: str) -> dict[str, Any]:
        return {
            "arm": "D",
            "status": status,
            "verification": ver,
            "decision_source": src,
            "raw_submissions": [],
            "invalid_submissions": 0,
            "failures": [],
            "latency_s": 1.0,
            "cost_usd": 0.001,
            "tool_calls": 3,
            "input_tokens": 10,
            "output_tokens": 5,
        }

    rows = [
        row("submitted", "accepted", "ai"),
        row("truncated", None, "arm_B_fallback"),
        row("incomplete", None, "arm_B_fallback"),
        row("submitted", "rejected", "arm_B_fallback"),
    ]
    t = ev.technical_summary(rows)
    assert t["attempts"] == 4 and t["acceptance_share_of_attempts"] == 0.25 and t["fallback_to_B"] == 3
    assert t["valid_raw_submissions"] == 2 and t["rejected"] == 1 and t["no_valid_submission"] == 2


# --------------------------------------------------------------------------------------------------- budget
def test_budget_reservation_uses_the_larger_output_cap(
    tmp_path: Path, frn: dict[str, Any], s: InvestigationSettings
) -> None:
    v1 = default_settings()
    ag1, _l, _g = _agent(v1, tmp_path, FakeClient([], served_model=MODEL))
    ag2, led, _g2 = _agent(s, tmp_path / "x", FakeClient([], served_model=MODEL))
    (tmp_path / "x").mkdir(exist_ok=True)
    tin = int(9000 / s.budget.chars_per_token_conservative)
    assert ag2.round_estimate(9000) == pytest.approx(cost_usd(MODEL, tin, 4096) * s.budget.retry_factor)
    assert ag2.round_estimate(9000) > ag1.round_estimate(9000)
    # a ceiling that admits the first 2,000-token round but not the same round at 4,096 tokens: refused before the call
    probe = FakeClient([], served_model=MODEL)
    agp, _lp, _gp = _agent(v1, tmp_path / "p", probe)
    (tmp_path / "p").mkdir(exist_ok=True)
    agp.investigate(rn.new_context(frn["con"], v1, _case(frn)), rn.TOOLSETS["FRN"])
    k = probe.calls[0]
    chars = len(k["system"][0]["text"]) + len(json.dumps(k["tools"])) + len(k["messages"][0]["content"])
    chars += len(json.dumps(tool_defs(FRN_TOOLS, s.agent.rationale_guidance))) - len(json.dumps(k["tools"]))
    v1_est, fix_est = ag1.round_estimate(chars), ag2.round_estimate(chars)
    assert fix_est > v1_est
    client = FakeClient([], served_model=MODEL)
    ag3, led3, g3 = _agent(s, tmp_path / "y", client, ceiling=(v1_est + fix_est) / 2)
    (tmp_path / "y").mkdir(exist_ok=True)
    run = ag3.investigate(rn.new_context(frn["con"], s, _case(frn)), rn.TOOLSETS["FRN"])
    assert run.status == "incomplete_budget" and client.calls == [] and led3.total() == 0
    assert g3.status()["reserved_usd"] == 0 and led.total() == 0


# ------------------------------------------------------------------------------------- configuration guards
def test_v1_configuration_is_unchanged_and_overrides_are_closed() -> None:
    base = default_settings()
    v1 = settings_for(base, "v1")  # same configuration, under the historical ruleset (fix2 amendment)
    assert v1.ruleset == "fix1" and v1.model_copy(update={"ruleset": base.ruleset}) == base
    a = base.agent
    assert (a.max_output_tokens, a.prompt_version, a.fixed_context_prompt_version, a.effort) == (
        2000,
        "v1",
        "v1",
        "medium",
    )
    hd = prompt_hash(
        MODEL, load_prompt("D", "v1", base.notice_frn, a.max_tool_calls), json.dumps(tool_defs(FRN_TOOLS))
    )
    hc = prompt_hash(
        MODEL, load_prompt("C", "v1", base.notice_frn, a.max_tool_calls), json.dumps([submit_tool()])
    )
    assert (hd[:16], hc[:16]) == ("2af79afb857a01a5", "114e50a95eda80fa")  # hashes recorded in the v1 run
    f = settings_for(base, "fix1")
    assert f.agent.model_dump(exclude=set(base.experiments["fix1"].agent_overrides)) == a.model_dump(
        exclude=set(base.experiments["fix1"].agent_overrides)
    )
    assert f.agent.live_calls_authorized is False
    bad = base.model_copy(
        update={
            "experiments": {
                "x": ExperimentCfg(
                    label="x",
                    registered="2026-12-21",
                    output_dir="tmp",
                    purpose="pilot",
                    authorization_ceiling_usd=1.0,
                    agent_overrides={"live_calls_authorized": True, "max_tool_calls": 99},
                )
            }
        }
    )
    with pytest.raises(ValueError, match="outside the registered list"):
        settings_for(bad, "x")
    with pytest.raises(KeyError):
        settings_for(base, "nope")


def test_v2_prompts_treat_both_arms_equally() -> None:
    base = default_settings()
    d = load_prompt("D", "v2", base.notice_frn, 12)
    c = load_prompt("C", "v2", base.notice_frn, 12)
    block = d[d.index("Submission (") : d.index("Finding types:")]
    assert block and block in c
    for p in (d, c):
        assert "250-350 characters (hard maximum 500)" in p and "evidence_id" in p
    assert "maxLength" not in json.dumps(submit_tool("guidance"))


def test_round_diagnostics_reports_observable_shape_only() -> None:
    resp = SimpleNamespace(
        stop_reason="tool_use",
        usage=SimpleNamespace(output_tokens=321),
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text="hello"),
            SimpleNamespace(type="tool_use", name="submit_investigation", input={"a": 1}, id="t"),
        ],
    )
    d = round_diagnostics(resp, 2)
    assert d == {
        "round": 2,
        "stop_reason": "tool_use",
        "output_tokens": 321,
        "block_types": ["thinking", "text", "tool_use"],
        "thinking_blocks": 1,
        "text_chars": 5,
        "tool_input_chars": len(json.dumps({"a": 1})),
        "tool_names": ["submit_investigation"],
    }


# ---------------------------------------------------------------------------------------------- pilot rules
def test_pilot_criteria_follow_the_registered_rule() -> None:
    def row(arm: str, status: str, ver: str | None, failures: list[str] | None = None) -> dict[str, Any]:
        return {"arm": arm, "status": status, "verification": ver, "failures": failures or []}

    good = [row(a, "submitted", "accepted") for a in "CCCCC"] + [
        row(a, "submitted", "accepted") for a in "DDDD"
    ]
    good.append(row("D", "truncated", None))
    c = ev.pilot_criteria(good)
    assert c["passes_without_budget_or_isolation_violation"] and c["valid_submissions"] == 9
    bad = [*good[:-2], row("D", "truncated", None), row("D", "truncated", None)]
    assert not ev.pilot_criteria(bad)["passes_without_budget_or_isolation_violation"]
    ident = [row("C", "submitted", "repaired", ["wrong_product"]), *good[1:]]
    assert not ev.pilot_criteria(ident)["checks"]["no_accepted_wrong_product_or_period"]
    rep = [row(a, "submitted", "repaired") for a in "CCCCCDDDDD"]
    r = ev.pilot_criteria(rep)
    assert r["passes_without_budget_or_isolation_violation"] and not r["passes_with_accepted_only"]


def _ns(**kw: Any) -> argparse.Namespace:
    return argparse.Namespace(
        **{"confirm_live": True, "limit": 0, "model": None, "max_spend_usd": 1.0, "experiment": "fix1-pilot1"}
        | kw
    )


def test_pilot_refuses_protected_and_non_development_cases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = default_settings()
    m = json.loads(base.path(cmds.MANIFEST).read_text())
    for bad_case in (m["human_sample"][0]["case_id"], m["live_ai_sample"][-1]["case_id"], "FRN-S1-P1-W05"):
        e = base.experiments["fix1-pilot1"].model_copy(update={"cases": [bad_case]})
        b2 = base.model_copy(update={"experiments": {**base.experiments, "fix1-pilot1": e}})
        monkeypatch.setattr(
            cmds, "_exp_paths", lambda x, b2=b2: (b2, settings_for(b2, x), str(tmp_path / "pilot"))
        )
        assert cmds.cmd_investigation_pilot(_ns()) == 3
    assert not (tmp_path / "pilot").exists()


def test_registered_rerun_refuses_without_a_passed_pilot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = default_settings()
    e = base.experiments["fix1"]
    pilot_dir = tmp_path / "no_pilot"
    b2 = base.model_copy(
        update={
            "experiments": {
                **base.experiments,
                "fix1-pilot1": base.experiments["fix1-pilot1"].model_copy(
                    update={"output_dir": str(pilot_dir)}
                ),
                "fix1": e,
            }
        }
    )
    monkeypatch.setattr(cmds, "_exp_paths", lambda x: (b2, settings_for(b2, x), str(tmp_path / "reg")))
    assert cmds.cmd_investigation_live(_ns(experiment="fix1")) == 3
    pilot_dir.mkdir()
    (pilot_dir / "pilot_scores.json").write_text(
        json.dumps({"criteria": {"passes_without_budget_or_isolation_violation": False}})
    )
    assert cmds.cmd_investigation_live(_ns(experiment="fix1")) == 3
    assert cmds.cmd_investigation_pilot(_ns(experiment="fix1")) == 3  # a registered run is not a pilot
    assert not (tmp_path / "reg").exists()
