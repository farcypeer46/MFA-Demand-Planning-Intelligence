"""Deterministic orchestration for one investigation: case -> arm -> verification -> card -> sealed replay.

Python decides the flow (ADR-030). The AI arms (C, D) plug into the same path through `agent.py`; this module
never calls a model.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from mfa.investigation import exceptions as ex
from mfa.investigation.arms import arm_a, arm_b
from mfa.investigation.cards import DecisionCard, Status, build_card
from mfa.investigation.evidence import EvidenceRecord, EvidenceRegistry, InvestigationSubmission
from mfa.investigation.replay import SealedInvestigation, frn_outcome, m5_outcome
from mfa.investigation.settings import InvestigationSettings
from mfa.investigation.tools import FRN_TOOLS, InvestigationCase, ToolContext, ToolSpec, call_tool
from mfa.investigation.tools_m5 import M5_TOOLS
from mfa.investigation.verification import VerificationReport, verify

CASES_FILE = "data/processed/frn_exception_cases.parquet"
TOOLSETS: dict[str, dict[str, ToolSpec]] = {"FRN": FRN_TOOLS, "M5": M5_TOOLS}
DETERMINISTIC_ARMS: dict[str, Callable[[ToolContext, dict[str, ToolSpec]], InvestigationSubmission]] = {
    "A": arm_a,
    "B": arm_b,
}


@dataclass
class InvestigationResult:
    case: InvestigationCase
    arm: str
    submission: InvestigationSubmission | None
    report: VerificationReport | None
    card: DecisionCard | None
    registry: EvidenceRegistry
    outcome: dict[str, Any] = field(default_factory=dict)
    decision: InvestigationSubmission | None = (
        None  # the submission the card shows (AI accepted, or the B fallback)
    )


def detect_frn_cases(
    con: duckdb.DuckDBPyConnection, s: InvestigationSettings, out: Path | None = None
) -> pd.DataFrame:
    """Run the registered exception rules over the whole benchmark and cache the case table (git-ignored)."""
    panel = ex.load_panel(con, s.frn.n_weeks)
    cases = ex.detect(panel, s.exceptions)
    path = out or s.path(CASES_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.parquet")
    cases.to_parquet(tmp, index=False)
    tmp.replace(path)
    return cases


def load_frn_cases(s: InvestigationSettings, path: Path | None = None) -> pd.DataFrame:
    return pd.read_parquet(path or s.path(CASES_FILE))


def find_case(cases: pd.DataFrame, store: int, product: int, week: int) -> InvestigationCase:
    hit = cases[(cases.store_id == store) & (cases.product_id == product) & (cases.week_idx == week)]
    if hit.empty:
        raise KeyError(f"no registered exception for store {store} product {product} week {week}")
    row = hit.iloc[0]
    members: list[str] = []
    if row.get("group_id") is not None and isinstance(row["group_id"], str):
        members = sorted(cases.loc[cases.group_id == row["group_id"], "case_id"].tolist())
    return ex.to_case(row, members)


def new_context(
    con: duckdb.DuckDBPyConnection, s: InvestigationSettings, case: InvestigationCase
) -> ToolContext:
    """The connection's dataset comes from its own meta table, never from the case (isolation check)."""
    meta = "frn_meta" if case.dataset == "FRN" else "m5_meta"
    try:
        row = con.execute(f"SELECT value FROM {meta} WHERE key = 'dataset'").fetchone()
    except duckdb.Error:
        row = None
    ds = row[0] if row else "unknown"
    db = s.frn.database if case.dataset == "FRN" else s.m5.database
    return ToolContext(
        case=case,
        con=con,
        settings=s,
        registry=EvidenceRegistry(case.case_id),
        dataset_of_connection=ds,
        lineage_db=db,
    )


def rerun_fn(
    con: duckdb.DuckDBPyConnection, s: InvestigationSettings, case: InvestigationCase
) -> Callable[[str, dict[str, Any]], list[EvidenceRecord]]:
    """Re-execute a logged tool call in a fresh session (verification re-execution)."""
    tools = TOOLSETS[case.dataset]

    def _rerun(name: str, params: dict[str, Any]) -> list[EvidenceRecord]:
        ctx = new_context(con, s, case)
        return call_tool(ctx, tools[name], params)[0]

    return _rerun


def finalize(
    con: duckdb.DuckDBPyConnection,
    s: InvestigationSettings,
    case: InvestigationCase,
    arm: str,
    sub: InvestigationSubmission | None,
    ctx: ToolContext,
    *,
    model: str | None = None,
    prompt_version: str | None = None,
    reveal: bool = False,
) -> InvestigationResult:
    """Verify, render the card, seal; reveal the w+1 outcome only when asked (replay evaluation)."""
    if sub is None:
        return InvestigationResult(case, arm, None, None, None, ctx.registry)
    rep = verify(sub, ctx.registry, case, rerun=rerun_fn(con, s, case), settings=s)
    card = None
    if rep.accepted is not None:
        status: Status = "deterministic" if arm in DETERMINISTIC_ARMS else rep.state  # type: ignore[assignment]
        notice = s.notice_frn if case.dataset == "FRN" else s.notice_m5_availability
        card = build_card(
            case,
            rep.accepted,
            ctx.registry,
            status=status,
            arm=arm,
            notice=notice,
            model=model,
            prompt_version=prompt_version,
            settings=s,
        )
    res = InvestigationResult(case, arm, sub, rep, card, ctx.registry, decision=rep.accepted)
    final = rep.accepted or sub
    sealed = SealedInvestigation(case, arm, final).seal()
    if reveal:
        res.outcome = frn_outcome(con, sealed) if case.dataset == "FRN" else m5_outcome(con, sealed)
    return res


def run_deterministic(
    con: duckdb.DuckDBPyConnection,
    s: InvestigationSettings,
    case: InvestigationCase,
    arm: str,
    *,
    reveal: bool = False,
) -> InvestigationResult:
    ctx = new_context(con, s, case)
    sub = DETERMINISTIC_ARMS[arm](ctx, TOOLSETS[case.dataset])
    return finalize(con, s, case, arm, sub, ctx, reveal=reveal)


def evidence_package(
    con: duckdb.DuckDBPyConnection, s: InvestigationSettings, case: InvestigationCase
) -> list[EvidenceRecord]:
    """Arm C input: every record the Arm B tool sequence gathers, WITHOUT Arm B's findings or action."""
    from mfa.investigation.arms import FULL_SEQUENCE, gather

    ctx = new_context(con, s, case)
    return gather(ctx, TOOLSETS[case.dataset], FULL_SEQUENCE).records


def run_ai(
    con: duckdb.DuckDBPyConnection,
    s: InvestigationSettings,
    case: InvestigationCase,
    arm: str,
    agent: Any,
    *,
    reveal: bool = False,
) -> tuple[InvestigationResult, Any]:
    """Arm C or D through the bounded agent; verification decides acceptance. A rejected or incomplete AI
    investigation falls back to the Arm B card, labelled as such (never silently passed through)."""
    if arm not in ("C", "D"):
        raise ValueError(arm)
    ctx = new_context(con, s, case)
    package = evidence_package(con, s, case) if arm == "C" else None
    run = agent.investigate(ctx, TOOLSETS[case.dataset], arm=arm, package=package)
    res = finalize(
        con,
        s,
        case,
        arm,
        run.submission,
        ctx,
        model=agent.model,
        prompt_version=run.prompt_version,
        reveal=reveal,
    )
    if res.card is None:
        fb = run_deterministic(con, s, case, "B", reveal=reveal)
        # the operational decision is now arm B's: score that (the raw AI outcome is kept separately)
        res.outcome = {**fb.outcome, "decision_source": "arm_B_fallback", "raw_ai_outcome": res.outcome}
        res.decision = fb.report.accepted if fb.report is not None else None
        if fb.card is not None:
            res.card = fb.card.model_copy(
                update={
                    "investigation_status": "ai_rejected_fallback_to_arm_b",
                    "investigation_id": f"INV-{arm}-{case.case_id}",
                }
            )
    return res, run


def single_family_without_contradiction(res: InvestigationResult) -> bool:
    """Routing rule R (section 15.3): Arm B decides when exactly one finding family fires and nothing contradicts."""
    from mfa.investigation.evidence import FINDING_FAMILIES

    sub = res.report.accepted if res.report is not None else None
    if sub is None:
        return False
    informative = [
        f for f in sub.findings if f.finding not in ("insufficient_evidence", "conflicting_evidence")
    ]
    fams = {fam for f in informative for fam in FINDING_FAMILIES[f.finding]}
    contra = any(f.contradicting_evidence for f in sub.findings) or bool(sub.action_contradicting_evidence)
    return len(informative) == 1 and len(fams) == 1 and not contra and sub.evidence_sufficient


def run_routed(
    con: duckdb.DuckDBPyConnection,
    s: InvestigationSettings,
    case: InvestigationCase,
    agent: Any | None,
    *,
    reveal: bool = False,
) -> tuple[InvestigationResult, str]:
    """Arm R: B first; D only when B is ambiguous. Without an agent the ambiguous case is reported as routed."""
    b = run_deterministic(con, s, case, "B", reveal=reveal)
    if single_family_without_contradiction(b):
        return b, "B"
    if agent is None:
        return b, "routed_to_D_pending_live"
    d, _ = run_ai(con, s, case, "D", agent, reveal=reveal)
    return d, "D"
