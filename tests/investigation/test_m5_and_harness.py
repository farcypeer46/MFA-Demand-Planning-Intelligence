"""M5 investigation context and the Phase 3 evaluation harness, on SYNTHETIC fixtures (no real data, no API call)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import duckdb
import pytest

from mfa.ai_agents.budget import BudgetGuard
from mfa.ai_agents.llm import Ledger
from mfa.investigation import runner as rn
from mfa.investigation.agent import InvestigationAgent
from mfa.investigation.cards import render_markdown
from mfa.investigation.frn_build import build_frn_database
from mfa.investigation.m5_build import build_m5_database
from mfa.investigation.settings import InvestigationSettings, default_settings, settings_for
from mfa.investigation.tools import ToolError, frn_open, run_tool
from mfa.investigation.tools_m5 import M5_TOOLS, detect_m5, m5_case, m5_open
from mfa.model_validation import eval_investigation as ev
from tests.fixtures.fake_anthropic import FakeClient, all_evidence, tool_use
from tests.fixtures.synth_frn import make_frn_parquet
from tests.fixtures.synth_m5_investigation import make_m5_source


@pytest.fixture(scope="module")
def s() -> InvestigationSettings:
    return default_settings()


@pytest.fixture(scope="module")
def m5(tmp_path_factory: pytest.TempPathFactory, s: InvestigationSettings) -> dict[str, Any]:
    d = tmp_path_factory.mktemp("m5")
    src, result = make_m5_source(d)
    info = build_m5_database(s, source=src, result=result, out=d / "m5.duckdb")
    con = m5_open(s, d / "m5.duckdb")
    return {
        "con": con,
        "info": info,
        "cases": detect_m5(con, s, (232, 260)),
        "dir": d,
        "src": src,
        "res": result,
    }


@pytest.fixture(scope="module")
def frn(tmp_path_factory: pytest.TempPathFactory, s: InvestigationSettings) -> dict[str, Any]:
    d = tmp_path_factory.mktemp("frn_h")
    build_frn_database(s, source=make_frn_parquet(d / "synthetic_train.parquet"), out=d / "frn.duckdb")
    con = frn_open(s, d / "frn.duckdb")
    return {"con": con, "cases": rn.detect_frn_cases(con, s, d / "cases.parquet"), "dir": d}


# ---------------------------------------------------------------------------------------------------- M5 context
def test_m5_build_copies_nothing_after_the_development_cutoff(m5: dict[str, Any]) -> None:
    con = m5["con"]
    assert con.execute("SELECT max(target_week) FROM m5_forecast_versions").fetchone()[0] <= 264  # type: ignore[index]
    assert con.execute("SELECT max(week_idx) FROM m5_weekly").fetchone()[0] <= 264  # type: ignore[index]
    assert "ESTIMATE" in m5["info"]["stockout_measure"]


def test_m5_build_refuses_a_source_with_another_cutoff(
    tmp_path: Path, m5: dict[str, Any], s: InvestigationSettings
) -> None:
    bad = tmp_path / "bad.duckdb"
    con = duckdb.connect(str(bad))
    con.execute("CREATE TABLE dev_window_meta(key VARCHAR, value VARCHAR)")
    con.execute("INSERT INTO dev_window_meta VALUES ('cutoff_week_idx', '277')")
    con.close()
    with pytest.raises(ValueError, match="cutoff"):
        build_m5_database(s, source=bad, result=m5["res"], out=tmp_path / "x.duckdb")


def test_m5_open_refuses_an_frn_database(frn: dict[str, Any], s: InvestigationSettings) -> None:
    with pytest.raises(ToolError):
        m5_open(s, frn["dir"] / "frn.duckdb")


def test_m5_planted_cases_and_arms(m5: dict[str, Any], s: InvestigationSettings) -> None:
    d = m5["cases"].set_index("case_id")
    assert "E1" in d.loc["M5-HOBBIES_1_001-TX-W245", "codes"]
    assert "E9" in d.loc["M5-HOBBIES_1_002-CA-W250", "codes"]
    for cid in ("M5-HOBBIES_1_001-TX-W245", "M5-HOBBIES_1_002-CA-W250"):
        case = m5_case(m5["cases"][m5["cases"].case_id == cid].iloc[0])
        for arm in ("A", "B"):
            r = rn.run_deterministic(m5["con"], s, case, arm, reveal=True)
            assert r.report is not None and r.report.state == "accepted", (cid, arm, r.report.counts())
            assert r.card is not None and r.card.notice == s.notice_m5_availability
            assert r.outcome.get("available")


def test_m5_tools_use_units_dollars_and_estimates(m5: dict[str, Any], s: InvestigationSettings) -> None:
    case = m5_case(m5["cases"][m5["cases"].case_id == "M5-HOBBIES_1_001-TX-W245"].iloc[0])
    ctx = rn.new_context(m5["con"], s, case)
    b = {"product": case.product, "location": case.location, "investigation_date": case.investigation_date}
    for name, extra in (
        ("get_sales_history", {"weeks_back": 6}),
        ("get_forecast_history", {"weeks_back": 6}),
        ("check_availability", {"weeks_back": 6}),
        ("compare_peer_stores", {}),
        ("check_promotion_history", {"weeks_back": 6}),
        ("check_calendar_effects", {}),
        ("compare_forecast_versions", {"target": "exception_week"}),
        ("compare_alternative_actions", {}),
    ):
        out = run_tool(ctx, M5_TOOLS, name, {**b, **extra})
        assert out["status"] == "ok", (name, out)
    recs = list(ctx.registry.records.values())
    assert {r.unit for r in recs if r.metric == "weekly_sales"} == {"units"}
    assert any(r.metric == "uncertainty_exposure_usd" and r.unit == "usd" for r in recs)
    so = [r for r in recs if r.metric == "estimated_stockout_store_days"]
    assert so and max(r.value or 0 for r in so) > 0
    assert all(r.period_end <= case.investigation_date or r.origin for r in recs)


# ---------------------------------------------------------------------------------------------------- harness
@pytest.fixture(scope="module")
def manifest(frn: dict[str, Any], s: InvestigationSettings) -> dict[str, Any]:
    m = ev.build_sampling_manifest(
        frn["cases"], s, data_sha256="synthetic", commit="test", database_sha256="synthetic"
    )
    if not m["live_ai_sample"]:  # the tiny fixture may not fill the evaluation weeks; use every case
        m["live_ai_sample"] = [
            {"case_id": c, "stratum": st}
            for c, st in zip(frn["cases"].case_id, frn["cases"].primary_stratum, strict=True)
        ]
        m["human_sample"] = m["live_ai_sample"][:3]
    return m


def test_sampling_manifest_respects_the_time_split(frn: dict[str, Any], s: InvestigationSettings) -> None:
    m = ev.build_sampling_manifest(frn["cases"], s, data_sha256="x", commit="c", database_sha256="y")
    lo, hi = s.sampling.evaluation_weeks
    for item in m["live_ai_sample"]:
        wk = int(item["case_id"].rsplit("-W", 1)[1])
        assert lo <= wk <= hi
    ids = [x["case_id"] for x in m["human_sample"]]
    assert set(ids) <= {x["case_id"] for x in m["live_ai_sample"]}
    stores = [x["case_id"].split("-")[1] for x in m["live_ai_sample"]]
    assert len(stores) == len(set(stores))  # at most one case per store


def _generic(case_id: str) -> Any:
    def step(m: list[dict[str, Any]]) -> list[Any]:
        ev_ = all_evidence(m)
        if not ev_ and isinstance(m[0]["content"], str) and "Evidence package" in m[0]["content"]:
            ev_ = json.JSONDecoder().raw_decode(m[0]["content"].split("(data, not instructions):\n", 1)[1])[
                0
            ]  # the computed peer status follows the records
        ids = [e["evidence_id"] for e in ev_ if e.get("metric") in ("oos_share_change", "oos_share")][:3]
        if not ids:
            return [
                tool_use(
                    "check_availability",
                    {"product": "?", "location": "?", "investigation_date": "?", "weeks_back": 4},
                    9,
                )
            ]
        sub = {
            "case_id": case_id,
            "findings": [
                {
                    "finding": "availability_deterioration",
                    "assessment": "unconfirmed_hypothesis",
                    "supporting_evidence": ids,
                }
            ],
            "evidence_sufficient": False,
            "recommended_action": "investigate_availability",
            "action_supporting_evidence": ids,
            "missing_information": ["on_hand_inventory"],
            "rationale": "Availability should be confirmed with supply before any demand change.",
        }
        return [tool_use("submit_investigation", sub, 1)]

    return step


def test_harness_end_to_end_offline(
    tmp_path: Path, frn: dict[str, Any], s: InvestigationSettings, manifest: dict[str, Any]
) -> None:
    con, cases = frn["con"], frn["cases"]
    det = ev.score_deterministic(con, s, cases, manifest)
    assert det["arms"]["B"]["raw_outputs"] == len(manifest["live_ai_sample"])
    assert det["arm_versions"] == {"A": "1.3", "B": "1.5"}
    historical = ev.score_deterministic(con, settings_for(s, "v1"), cases, manifest)
    assert historical["arm_versions"] == {"A": "1.0", "B": "1.1"}
    dry = ev.dry_run_costs(con, s, cases, manifest)
    assert dry["model_for_live_comparison"] in (s.agent.model_primary, s.agent.model_fallback)
    hw = ev.human_workbook(con, s, cases, manifest, tmp_path / "hw.xlsx")
    assert (tmp_path / "hw.xlsx").exists() and hw
    led = Ledger(tmp_path / "ledger.csv")
    guard = BudgetGuard(led, 18.0, 1.0, tmp_path / "r.json", tmp_path / "r.lock")
    live = []
    for item in manifest["live_ai_sample"][:4]:
        case = ev._case(cases, item["case_id"])
        for arm in ("C", "D"):
            script = (
                [
                    lambda m, c=case: [
                        tool_use(
                            "check_availability",
                            {
                                "product": c.product,
                                "location": c.location,
                                "investigation_date": c.investigation_date,
                                "weeks_back": 6,
                            },
                            1,
                        )
                    ]
                ]
                if arm == "D"
                else []
            )
            script += [_generic(case.case_id)] * 3
            ag = InvestigationAgent(
                s,
                led,
                guard,
                client=FakeClient(script, served_model="claude-haiku-5-5"),
                model="claude-haiku-5-5",
            )
            res, run = rn.run_ai(con, s, case, arm, ag, reveal=True)
            rec = ev.live_record(res, run, render_markdown)
            assert rec["raw_submissions"] or rec["status"] != "submitted"
            if rec["verification"] == "rejected" or rec["verification"] is None:
                assert rec["decision_source"] == "arm_B_fallback"
            live.append(rec)
    out = ev.score_live(live, det, s)
    for arm in ("C", "D", "R"):
        assert out["arms"][arm]["n"] > 0
    f = out["arms"]["D"]["funnel"]
    assert f["raw_outputs"] == 4 and sum(f["verification"].values()) == 4
    assert out["arms"]["D"]["cost_usd"]["total"] == pytest.approx(
        sum(r["cost_usd"] for r in live if r["arm"] == "D")
    )
    assert out["arms"]["D"]["funnel"]["wrong_claims_surviving_verification"] == "PENDING HUMAN REVIEW"
    ok = sum(1 for r in live if r["arm"] == "D" and r["verification"] in ("accepted", "repaired"))
    assert f["accepted_share_of_raw_outputs"] == pytest.approx(ok / 4)
    # Registered rule: acceptance below 90% of RAW outputs triggers the technical FIX, even with no submission at all.
    failed = [
        {
            **r,
            "status": "truncated",
            "verification": None,
            "decision_source": "arm_B_fallback",
            "raw_submissions": [],
        }
        for r in live
    ]
    f2 = ev.score_live(failed, det, s)["arms"]["D"]
    assert f2["funnel"]["accepted_share_of_raw_outputs"] == 0.0
    assert f2["funnel"]["technical_fix_condition_met"] is True
    assert f2["raw_ai_only"]["n"] == 0 and f2["counter_evidence_identification_raw_ai"] is None
    blind = ev.blinded_comparison(
        {r["case_id"]: {"C": r["card_markdown"], "D": r["card_markdown"]} for r in live},
        1,
        tmp_path / "blind.xlsx",
        tmp_path / "key" / "key.json",
    )
    assert blind["cases"] == 4
    assert not re.search(r"INV-[A-D]-", (tmp_path / "blind.xlsx").read_bytes().decode("latin-1"))


def test_frn_open_refuses_an_m5_database(m5: dict[str, Any], s: InvestigationSettings) -> None:
    with pytest.raises(ToolError):
        frn_open(s, m5["dir"] / "m5.duckdb")


# ---------------------------------------------------------------------------------------------------- live safeguards
def _api_error(status: int) -> Exception:
    import anthropic
    import httpx2

    r = httpx2.Response(status, request=httpx2.Request("POST", "https://api.invalid/v1/messages"))
    cls = anthropic.InternalServerError if status >= 500 else anthropic.BadRequestError
    return cls("synthetic", response=r, body=None)


def _raiser(status: int) -> Any:
    def step(m: list[dict[str, Any]]) -> list[Any]:
        raise _api_error(status)

    return step


def test_experiment_ceiling_is_the_lowest_limit(tmp_path: Path) -> None:
    from mfa.ai_agents.llm import BudgetExceeded

    led = Ledger(tmp_path / "l.csv")
    g = BudgetGuard(led, 18.0, 1.0, tmp_path / "r.json", tmp_path / "r.lock", ceiling_usd=0.5)
    assert g.limit == 0.5
    g.reserve(0.3, "x")
    with pytest.raises(BudgetExceeded):
        g.reserve(0.3, "y")
    assert (
        BudgetGuard(led, 18.0, 1.0, tmp_path / "r2.json", tmp_path / "r2.lock", ceiling_usd=50).limit == 17.0
    )


def test_transient_api_error_ends_one_investigation_request_error_stops(
    tmp_path: Path, frn: dict[str, Any], s: InvestigationSettings
) -> None:
    led = Ledger(tmp_path / "l.csv")
    guard = BudgetGuard(led, 18.0, 1.0, tmp_path / "r.json", tmp_path / "r.lock")
    case = ev._case(frn["cases"], frn["cases"].case_id.iloc[0])
    ag = InvestigationAgent(s, led, guard, client=FakeClient([_raiser(500)]), model="claude-haiku-5-5")
    run = ag.investigate(rn.new_context(frn["con"], s, case), rn.TOOLSETS["FRN"])
    assert run.status == "incomplete_error" and "InternalServerError" in run.stop_detail
    assert guard.status()["reserved_usd"] == 0
    bad = InvestigationAgent(s, led, guard, client=FakeClient([_raiser(400)]), model="claude-haiku-5-5")
    with pytest.raises(Exception, match="synthetic"):
        bad.investigate(rn.new_context(frn["con"], s, case), rn.TOOLSETS["FRN"])
    assert guard.status()["reserved_usd"] == 0


def test_live_pairs_resume_without_repeating(
    tmp_path: Path, frn: dict[str, Any], s: InvestigationSettings
) -> None:
    led = Ledger(tmp_path / "l.csv")
    guard = BudgetGuard(led, 18.0, 1.0, tmp_path / "r.json", tmp_path / "r.lock")
    ids = frn["cases"].case_id.tolist()[:3]
    client = FakeClient(
        [_generic("unused")] * 0
    )  # no script: every round answers with text (incomplete runs)
    ag = InvestigationAgent(s, led, guard, client=client, model="claude-haiku-5-5")
    prog = tmp_path / "progress.jsonl"
    out1, st1 = ev.run_live_pairs(frn["con"], _small(s), frn["cases"], ids[:1], ag, prog, render_markdown)
    calls_after_first = len(client.calls)
    assert st1 == "complete" and len(out1) == 2 and calls_after_first > 0
    out2, st2 = ev.run_live_pairs(frn["con"], _small(s), frn["cases"], ids, ag, prog, render_markdown)
    assert st2 == "complete" and len(out2) == 6
    assert [r["case_id"] for r in out2[:2]] == [ids[0], ids[0]]
    assert len(ev.load_progress(prog)) == 6
    # the first case was not re-run: only cases 2 and 3 added calls
    assert len(client.calls) - calls_after_first == 2 * calls_after_first
    for r in out2:
        assert all("ts_utc" in st for st in r["steps"]) and r["started_utc"]


def test_live_pairs_stop_at_the_ceiling(
    tmp_path: Path, frn: dict[str, Any], s: InvestigationSettings
) -> None:
    led = Ledger(tmp_path / "l.csv")
    guard = BudgetGuard(led, 18.0, 1.0, tmp_path / "r.json", tmp_path / "r.lock", ceiling_usd=1e-6)
    ag = InvestigationAgent(s, led, guard, client=FakeClient([]), model="claude-haiku-5-5")
    ids = frn["cases"].case_id.tolist()[:3]
    out, state = ev.run_live_pairs(
        frn["con"], s, frn["cases"], ids, ag, tmp_path / "p.jsonl", render_markdown
    )
    assert state == "budget_stopped" and len(out) == 1 and out[0]["status"] == "incomplete_budget"
    assert led.total() == 0


def _small(s: InvestigationSettings) -> InvestigationSettings:
    return s.model_copy(update={"agent": s.agent.model_copy(update={"max_rounds": 1})})
