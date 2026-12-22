"""Recorded AI investigations: exact historical replay, and a separate check under the current rules (fix2). No API call.

- Replay: rebuild the evidence the recorded run saw, under the ruleset it ran with, and reproduce its verification.
- Current check: apply the current verifier to the same unedited answer. This is a diagnostic, not a new AI evaluation.
  An answer that was accepted then but fails now is never shown as verified: the corrected arm B card is shown instead.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import duckdb

from mfa.investigation import runner as rn
from mfa.investigation.arms import FULL_SEQUENCE, gather
from mfa.investigation.cards import DecisionCard, build_card
from mfa.investigation.evidence import EvidenceRecord, EvidenceRegistry, InvestigationSubmission
from mfa.investigation.rulesets import CURRENT_RULESET, HISTORICAL_RULESET
from mfa.investigation.settings import InvestigationSettings
from mfa.investigation.tools import InvestigationCase, run_tool
from mfa.investigation.verification import VerificationReport, verify


class ReplayMismatch(RuntimeError):
    """The recorded evidence or verification did not reproduce; nothing is shown."""


@dataclass
class RecordedReplay:
    """`historical` is what was recorded; `current` is the same answer under the current verifier."""

    historical: rn.InvestigationResult
    current: VerificationReport
    display_card: DecisionCard

    @property
    def currently_verified(self) -> bool:
        return self.current.state != "rejected"


def _with_ruleset(s: InvestigationSettings, ruleset: str) -> InvestigationSettings:
    return s.model_copy(update={"ruleset": ruleset})


def recorded_ruleset(row: dict[str, Any]) -> str:
    """The ruleset an answer was recorded under. v1 and fix1 records do not name one."""
    return str(row.get("ruleset") or HISTORICAL_RULESET)


def replay_recorded(
    con: duckdb.DuckDBPyConnection, s: InvestigationSettings, case: InvestigationCase, row: dict[str, Any]
) -> rn.InvestigationResult:
    """Reproduce a stored answer under the ruleset it was recorded with, or raise ReplayMismatch."""
    old = _with_ruleset(s, recorded_ruleset(row))
    if not row["raw_submissions"]:
        raise ReplayMismatch(f"{case.case_id} arm {row['arm']}: no answer was recorded ({row['status']})")
    ctx = rn.new_context(con, old, case)
    tools = rn.TOOLSETS[case.dataset]
    if row["arm"] == "C":
        for r in rn.evidence_package(con, old, case):
            ctx.registry.records.setdefault(r.evidence_id, r)
    for step in row["steps"]:
        if step.get("status") != "ok":
            continue
        out = run_tool(ctx, tools, step["tool"], step["params"])
        if [e["evidence_id"] for e in out.get("evidence", [])] != step["evidence_ids"]:
            raise ReplayMismatch(f"{case.case_id}: recorded evidence of {step['tool']} does not reproduce")
    sub = InvestigationSubmission.model_validate(row["raw_submissions"][-1])
    res = rn.finalize(
        con,
        old,
        case,
        row["arm"],
        sub,
        ctx,
        model=str(row["model_requested"]),
        prompt_version=str(row["prompt_version"]),
    )
    if res.report is None or res.report.state != row["verification"]:
        raise ReplayMismatch(f"{case.case_id} arm {row['arm']}: the recorded verification does not reproduce")
    return res


def current_evidence(
    con: duckdb.DuckDBPyConnection, s: InvestigationSettings, historical: rn.InvestigationResult
) -> EvidenceRegistry:
    """The recorded records plus the current layout of the same tool calls (adds revision direction and labelled
    scenarios). No tool the recorded run did not use is added: missing evidence stays missing."""
    new = _with_ruleset(s, CURRENT_RULESET)
    ctx = rn.new_context(con, new, historical.case)
    if historical.arm == "C":
        gather(ctx, rn.TOOLSETS[historical.case.dataset], FULL_SEQUENCE)
    for call in historical.registry.calls:
        if "evidence_ids" in call:
            run_tool(ctx, rn.TOOLSETS[historical.case.dataset], str(call["tool"]), dict(call["params"]))
    records: dict[str, EvidenceRecord] = {**ctx.registry.records}
    for eid, r in historical.registry.records.items():
        records.setdefault(eid, r)
    return EvidenceRegistry(historical.case.case_id, records, historical.registry.calls)


def recheck_recorded(
    con: duckdb.DuckDBPyConnection, s: InvestigationSettings, case: InvestigationCase, row: dict[str, Any]
) -> RecordedReplay:
    """Replay a recorded answer, then verify it under the current rules and choose the card that may be shown."""
    old, new = _with_ruleset(s, recorded_ruleset(row)), _with_ruleset(s, CURRENT_RULESET)
    hist = replay_recorded(con, s, case, row)
    assert hist.submission is not None
    registry = current_evidence(con, s, hist)
    report = verify(hist.submission, registry, case, rerun=rn.rerun_fn(con, old, case), settings=new)
    if report.accepted is not None:
        card = build_card(
            case,
            report.accepted,
            _labelled_scenarios(registry),
            status="repaired" if report.state == "repaired" else "accepted",
            arm=str(row["arm"]),
            notice=s.notice_frn,
            model=str(row["model_requested"]),
            prompt_version=str(row["prompt_version"]),
            settings=new,
        )
        return RecordedReplay(hist, report, card)
    fallback = rn.run_deterministic(con, new, case, "B")
    if fallback.card is None:
        raise ReplayMismatch(f"{case.case_id}: the corrected fallback did not pass verification")
    card = fallback.card.model_copy(
        update={
            "investigation_status": "ai_rejected_fallback_to_arm_b",
            "investigation_id": f"INV-{row['arm']}-{case.case_id}",
        }
    )
    return RecordedReplay(hist, report, card)


def _labelled_scenarios(reg: EvidenceRegistry) -> EvidenceRegistry:
    """For the card: list each alternative once (the labelled record), but keep every record that can be cited."""
    labelled = any(r.metric == "scenario_forecast" and r.scenario for r in reg.records.values())
    keep = {
        k: r
        for k, r in reg.records.items()
        if not (labelled and r.metric == "scenario_forecast" and r.scenario is None)
    }
    return EvidenceRegistry(reg.case_id, keep, reg.calls)
