"""Investigations in the planning workflow: honest source labels, fallback, dataset isolation, evidence re-checks. Tests
that need the local benchmark databases are skipped where those files do not exist (CI)."""

from __future__ import annotations

import duckdb
import pytest

from mfa.config import load_config
from mfa.planning_outputs import investigations as iv
from mfa.planning_outputs.planning_store import store_path

CFG = load_config()
needs_frn = pytest.mark.skipif(
    iv.frn_unavailable_reason(CFG) is not None, reason="FRN benchmark not on this machine"
)

LINE = {"statement": "s", "statement_class": "OBSERVED FACT", "evidence_ids": ["ev_1"]}
BASE = {
    "investigation_id": "INV-1", "exception_id": "EXC-1", "case_id": "c", "dataset": "FRN", "notice": "n",
    "product_id": "p", "location_id": "l", "period": "2024-05-08/2024-05-14", "forecast_origin": None,
    "exception_types": ["E1"], "severity": "high", "arm": "C", "arm_label": "x", "model": "m", "prompt_version": "v2",
    "source_type": "recorded_ai", "verification_status": "accepted", "display_status": "d", "evidence_sufficient": True,
    "facts": [LINE], "explanations": [LINE], "supporting_evidence": [LINE], "contradictory_evidence": [],
    "missing_information": [], "recommendation": "r", "alternatives": [], "changes_if": "", "responsible_function": "o",
    "approval_required": True, "review_timing": "", "evidence_references": 1, "evidence_references_valid": True,
    "tool_trace": [],
}  # fmt: skip


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"arm": "B", "model": None}, "source type does not match the arm"),
        ({"model": None}, "names its model"),
        ({"verification_status": "rejected"}, "deterministic fallback"),
        ({"source_type": "recorded_fallback"}, "deterministic fallback"),
        ({"dataset": "M5"}, "no AI investigation of M5 exists"),
        ({"evidence_references_valid": False}, "did not re-verify"),
    ],
)
def test_a_mislabelled_investigation_cannot_be_displayed(change, why):
    iv.InvestigationRecord.model_validate(BASE)
    with pytest.raises(ValueError, match=why):
        iv.InvestigationRecord.model_validate({**BASE, **change})


def test_display_status_names_every_kind():
    f = iv.display_status
    ai = ("recorded_ai", "accepted", True, "accepted")
    kinds = {f("deterministic", "accepted", True), f("deterministic", "accepted", False), f(*ai, "accepted"),
             f(*ai, "not_established"), f("recorded_fallback", "rejected", True, "accepted", "rejected"),
             f("recorded_fallback", "rejected", True, "rejected", "rejected"),
             f("deterministic", "accepted", False, peers_unavailable=True),
             f("deterministic", "accepted", True, conflicting=True)}  # fmt: skip
    assert len(kinds) == 8
    assert "ONLY; not checked under the current rules" in f(*ai, "not_established")
    assert "REJECTED by the current verification" in f(
        "recorded_fallback", "rejected", True, "accepted", "rejected"
    )
    assert "NOT A CONCLUSION" in f("deterministic", "accepted", True, conflicting=True)
    assert "INSUFFICIENT EVIDENCE" in f("deterministic", "accepted", False)


def test_the_planning_database_refuses_benchmark_rows(sandbox):
    with duckdb.connect(str(store_path(sandbox, "A"))) as con, pytest.raises(duckdb.ConstraintException):
        con.execute(
            "INSERT INTO investigations VALUES ('r', 'i', 'e', 'FRN', 'accepted', 'recorded_ai', '{}')"
        )


def test_cycle_without_investigation_data_says_so(plan):
    st = plan.q("SELECT DISTINCT investigation_status FROM exceptions WHERE surfaced")["investigation_status"]
    assert all(s.startswith("Not available:") for s in st)
    assert plan.q("SELECT count(*) FROM investigations").iloc[0, 0] == 0


@needs_frn
def test_recorded_ai_outputs_reproduce_and_the_rejected_one_falls_back():
    recs = {r.investigation_id: r for r in iv.frn_demonstrations(CFG)}
    assert len(recs) == 15 and all(r.dataset == "FRN" and r.evidence_references_valid for r in recs.values())
    bad = recs["INV-D-FRN-S771-P860-W09"]
    rule = recs["INV-B-FRN-S771-P860-W09"]
    assert bad.source_type == "recorded_fallback" and bad.verification_status == "rejected"
    assert bad.recommendation == rule.recommendation and bad.supporting_evidence == rule.supporting_evidence
    ai = [r for r in recs.values() if r.arm in ("C", "D")]
    assert sum(r.original_verification == "accepted" for r in ai) == 9  # history is kept
    shown = {r.investigation_id for r in ai if r.source_type == "recorded_ai"}
    assert shown == {"INV-C-FRN-S771-P860-W09", "INV-C-FRN-S406-P677-W05"}
    assert all(r.current_verification == "accepted" for r in ai if r.source_type == "recorded_ai")
    for r in ai:
        if r.source_type == "recorded_fallback":
            b = recs[f"INV-B-{r.case_id}"]
            assert (
                r.verification_failures
                and r.recommendation == b.recommendation
                and "REJECTED" in r.display_status
            )
    assert not set(iv.DEMO_CASES) & iv.excluded_case_ids(CFG.root)


@needs_frn
def test_a_changed_recorded_answer_is_not_displayed(monkeypatch):
    import json

    from mfa.investigation import runner as rn
    from mfa.investigation.settings import load_investigation_settings
    from mfa.investigation.tools import frn_open

    s = load_investigation_settings(root=CFG.root)
    row = next(json.loads(x) for x in (CFG.root / iv.PILOT).read_text().splitlines() if '"C"' in x)
    case = rn.find_case(rn.load_frn_cases(s), *iv._case_key(row["case_id"]))
    con = frn_open(s)
    try:
        check = iv.current_check(CFG.root, row)
        iv._replay_recorded(con, s, case, row, check)
        forged = json.loads(json.dumps(row))
        forged["raw_submissions"][-1]["action_supporting_evidence"] = ["ev_00000000000000"]
        with pytest.raises(ValueError, match="no longer gives the recorded outcome"):
            iv._replay_recorded(con, s, case, forged, check)
    finally:
        con.close()


@needs_frn
def test_history_stops_at_the_investigated_week_and_has_no_money():
    h = iv.frn_history(CFG)
    ends = {r.investigation_id: r.period.split("/")[0] for r in iv.frn_demonstrations(CFG) if r.arm == "B"}
    for i, g in h.groupby("investigation_id"):
        assert g["period"].max() == ends[i]
    assert not [c for c in h.columns if "usd" in c or "price" in c]


def test_a_current_check_counts_only_for_exactly_the_recorded_answer(tmp_path):
    """No file, no row or another text: `not established`, never acceptance."""
    import json

    row = next(
        json.loads(x) for x in (CFG.root / iv.PILOT).read_text().splitlines() if '"C"' in x and "S771" in x
    )
    assert iv.current_check(CFG.root, row).current == "accepted"
    assert iv.current_check(tmp_path, row).current == "not_established"
    forged = json.loads(json.dumps(row))
    forged["raw_submissions"][-1]["rationale"] = "Another text"
    assert iv.current_check(CFG.root, forged).current == "not_established"
    assert iv.current_check(CFG.root, {**row, "case_id": "FRN-S1-P1-W1"}).current == "not_established"
