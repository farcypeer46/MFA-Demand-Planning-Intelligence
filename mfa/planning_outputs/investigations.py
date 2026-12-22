"""Phase 3 investigations in the planning workflow (ADR-028..035, ADR-037). No model is ever called here.

- M5: each surfaced exception gets the default operational investigator, Arm B (deterministic). Its records are linked
  to the stable exception id and stored in the planning database (M5 only).
- FreshRetailNet (FRN): an independent benchmark shown in its own workbook and export. Recorded Claude outputs of the
  Phase 3 development pilot are replayed offline under the rules they were first verified with, and shown only if they
  also pass the current verification (ADR-039); otherwise the rule-based investigation is shown. FRN never enters the
  planning database, a dollar figure, a proposal or a consensus.

An investigation is advice. It never changes or publishes a forecast.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import duckdb
import pandas as pd
from pydantic import BaseModel, ConfigDict, model_validator

from mfa.config import Config, load_config
from mfa.investigation import arms
from mfa.investigation import runner as rn
from mfa.investigation.arms import FULL_SEQUENCE, gather
from mfa.investigation.cards import CardLine, DecisionCard
from mfa.investigation.evidence import InvestigationSubmission
from mfa.investigation.rulesets import checks_consistency
from mfa.investigation.settings import InvestigationSettings, load_investigation_settings
from mfa.investigation.tools import InvestigationCase, ToolError, frn_open, run_tool
from mfa.investigation.tools_m5 import detect_m5, m5_case, m5_open
from mfa.log import get_logger
from mfa.planning_outputs import investigation_checks as ic
from mfa.planning_outputs.consistency import investigation_conflicts

log = get_logger(__name__)

PILOT = "docs/phase3_remediation/fix1/pilot1/live_ai_progress.jsonl"
CURRENT_CHECK = "docs/phase4_remediation/pilot_current_verification.json"
SAMPLING_MANIFEST = "docs/phase3_remediation/sampling_manifest.json"
DEMO_CASES = (
    "FRN-S781-P151-W05",
    "FRN-S704-P23-W07",
    "FRN-S406-P677-W05",
    "FRN-S140-P345-W09",
    "FRN-S771-P860-W09",
)
CASE_LOOKBACK_WEEKS = 4
# Names of the investigation rule versions, as Phase 3 uses them: fix1 = the rules the recorded answers were first
# verified with (and the rules of this checkout); fix2 and later = the corrected rules.
ORIGINAL_RULESET = "fix1"
VERIFIER_VERSION = {
    "fix1": "1.0"
}  # later versions are named by Phase 3 itself (mfa/investigation/rulesets.py)
Outcome = Literal["accepted", "repaired", "rejected", "not_established", "not_applicable"]
SourceType = Literal["deterministic", "recorded_ai", "recorded_fallback"]
ARM_LABEL = {
    "A": "Simple rules (deterministic)",
    "B": "Advanced rules (deterministic, default investigator)",
    "C": "Claude, fixed evidence package (recorded; comparison arm, missed its criterion in the final fix6 pilot)",
    "D": "Claude, tool-using (recorded; experimental; the arm of the fix6 demonstration cases)",
}
NOTICE_M5 = (
    "Decision support only. It lists evidence and a suggested next step; it never changes the forecast."
)


class EvidenceLine(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    statement: str
    statement_class: str
    evidence_ids: list[str]


class InvestigationRecord(BaseModel):
    """One investigation as the workbook, the database and the UI export show it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    investigation_id: str
    exception_id: str
    case_id: str
    dataset: Literal["M5", "FRN"]
    notice: str
    product_id: str
    location_id: str
    period: str
    forecast_origin: str | None
    exception_types: list[str]
    severity: str
    arm: Literal["A", "B", "C", "D"]
    arm_label: str
    model: str | None
    prompt_version: str | None
    source_type: SourceType
    verification_status: Literal["accepted", "repaired", "rejected"]
    display_status: str
    evidence_sufficient: bool
    facts: list[EvidenceLine]
    explanations: list[EvidenceLine]
    supporting_evidence: list[EvidenceLine]
    contradictory_evidence: list[EvidenceLine]
    missing_information: list[str]
    recommendation: str
    alternatives: list[EvidenceLine]
    changes_if: str
    responsible_function: str
    approval_required: bool
    review_timing: str
    evidence_references: int
    evidence_references_valid: bool
    tool_trace: list[dict[str, Any]]
    human_decision: str | None = None
    # provenance (ADR-039). `verification_status` above decides what is displayed; these say how it came about.
    ruleset_version: str | None = None
    arm_version: str | None = None
    original_verification: Outcome = "not_applicable"
    original_verifier_version: str | None = None
    current_verification: Outcome = "not_applicable"
    current_verifier_version: str | None = None
    current_verification_source: str | None = None
    verification_failures: list[str] = []
    historical_recommendation: str | None = None
    peer_comparison: Literal["available", "unavailable", "not_checked"] = "not_checked"
    peer_count: int | None = None
    peers_needed: int | None = None
    movement: Literal["up", "down", "flat"] | None = None
    conflicts: list[str] = []
    evidence_limitations: list[str] = []
    # contract 1.2 (ADR-045, ruleset fix7 and later; None = not computed under the rules in force)
    peer_status: str | None = None
    availability_status: str | None = None
    bias_status: dict[str, Any] | None = None
    investigated_period_reason: dict[str, Any] | None = None
    card_consistency: dict[str, Any] | None = None
    evidence_as_of: dict[str, Any] | None = None
    claim_verification: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _consistent(self) -> InvestigationRecord:
        ai = self.arm in ("C", "D")
        if ai != (self.source_type in ("recorded_ai", "recorded_fallback")):
            raise ValueError("source type does not match the arm")
        if ai != (self.model is not None):
            raise ValueError("an AI investigation names its model; a deterministic one has none")
        if (self.source_type == "recorded_fallback") != (ai and self.verification_status == "rejected"):
            raise ValueError("a rejected AI output is always shown as the deterministic fallback")
        if self.source_type == "recorded_ai" and self.current_verification == "rejected":
            raise ValueError("an AI answer that fails the current verification is never shown as accepted")
        if self.dataset == "M5" and ai:
            raise ValueError("no AI investigation of M5 exists; it cannot be displayed")
        if not self.evidence_references_valid:
            raise ValueError("evidence references did not re-verify; the investigation is not displayable")
        return self


def display_status(
    source: str,
    verification: str,
    sufficient: bool,
    original: str = "not_applicable",
    current: str = "not_applicable",
    peers_unavailable: bool = False,
    conflicting: bool = False,
    unresolved: bool = False,
) -> str:
    """One wording for the workbook, the benchmark workbook and the export."""
    if unresolved:  # ADR-045 R6: never shown as a conclusion, whatever the investigation found
        inner = display_status(
            source, verification, sufficient, original, current, peers_unavailable, conflicting
        )
        return ic.UNRESOLVED_PREFIX + inner + ")"
    if source == "recorded_fallback":
        if original in ("accepted", "repaired"):
            return "Recorded AI output REJECTED by the current verification (accepted originally); rule-based fallback shown"
        return "Recorded AI output REJECTED by verification; rule-based fallback shown"
    if source == "recorded_ai":
        base = "Recorded AI, accepted under the original verification" + (
            " after repair" if original == "repaired" else ""
        )
        base += (
            " and under the current verification"
            if current in ("accepted", "repaired")
            else " ONLY; not checked under the current rules"
        )
    else:
        base = "Rule-based, evidence verified" + (" after repair" if verification == "repaired" else "")
    if sufficient:
        return base + ("; NOT A CONCLUSION: its own evidence conflicts (see limits)" if conflicting else "")
    return base + (
        "; NO CONCLUSION: regional comparison not available"
        if peers_unavailable
        else "; INSUFFICIENT EVIDENCE for a conclusion"
    )


@dataclass(frozen=True)
class AiCheck:
    """Both verification outcomes of one recorded AI answer. Without a current result it stays `not_established`."""

    original: Outcome
    current: Outcome = "not_established"
    current_version: str | None = None
    source: str | None = None
    failures: list[str] = field(default_factory=list)
    recommendation: str | None = None


def answer_sha256(submission: dict[str, Any]) -> str:
    """Identity of a recorded answer: a current check counts only for exactly this text."""
    return hashlib.sha256(json.dumps(submission, sort_keys=True).encode()).hexdigest()


def current_check(root: Path, row: dict[str, Any]) -> AiCheck:
    """The stored result of checking a recorded answer again under the corrected rules (`CURRENT_CHECK`). It was made by
    the Phase 3 fix2 code, which is not part of this checkout; the file names its commit. A missing file, a missing row
    or another answer text gives `not_established`, never acceptance."""
    raw = row["raw_submissions"][-1]
    base = AiCheck(
        row["verification"], recommendation=str(raw.get("recommended_action", "")).replace("_", " ")
    )
    path = root / CURRENT_CHECK
    if not path.is_file():
        return base
    doc = json.loads(path.read_text())
    for r in doc["answers"]:
        if (r["case_id"], r["arm"]) != (row["case_id"], row["arm"]):
            continue
        if r["answer_sha256"] != answer_sha256(raw) or r["original"] != row["verification"]:
            return base
        return AiCheck(base.original, r["current"], doc["verifier_version"], doc["source"], r["failures"],
                       base.recommendation)  # fmt: skip
    return base


def ruleset_of(s: InvestigationSettings) -> str:
    """The rule version in force. This checkout predates the setting, so its rules are the original ones."""
    return str(getattr(s, "ruleset", ORIGINAL_RULESET))


def original_rules(s: InvestigationSettings) -> InvestigationSettings:
    """Settings under which recorded answers replay exactly. Nothing to change until versioned rules are merged."""
    return s.model_copy(update={"ruleset": ORIGINAL_RULESET}) if hasattr(s, "ruleset") else s


def verifier_version(ruleset: str) -> str:
    """The verifier of a rule version, as Phase 3 names it; before that branch is merged only fix1 exists here."""
    try:
        known = importlib.import_module("mfa.investigation.rulesets").VERIFIER_VERSIONS
    except ModuleNotFoundError:
        known = VERIFIER_VERSION
    return str(known[ruleset])


def peers_required(s: InvestigationSettings, dataset: str) -> int:
    """How many comparable locations the rules in force ask for. From fix3 on, M5 has its own two-region rule."""
    regions = getattr(s.m5, "peer_min_regions", None)
    if dataset == "M5" and regions is not None and ruleset_of(s) not in ("fix1", "fix2"):
        return int(regions)
    return s.exceptions.peer_min


def peer_status(
    res: rn.InvestigationResult, s: InvestigationSettings
) -> tuple[Literal["available", "unavailable", "not_checked"], list[str], int | None]:
    """Whether the comparison with other regions or stores could be used, and what its absence did to the result."""
    n = [r.value for r in res.registry.records.values() if r.metric == "peer_count" and r.value is not None]
    if not n:
        return "not_checked", [], None
    need, have = peers_required(s, res.case.dataset), int(n[-1])
    if have >= need:
        return "available", [], have
    if res.case.dataset != "M5":
        text = f"Comparison with similar stores not available: {have} comparable store(s), at least {need} needed."
    else:
        text = (
            f"Comparison with other regions not available: the rule needs {need} comparable regions, this product has "
            f"{have}, and this data can never have more than 2."
        )
    names = {f.finding for f in res.decision.findings} if res.decision else set()
    if "insufficient_evidence" in names and ruleset_of(s) in ("fix1", "fix2"):
        text += (
            " Under the current rule this alone ends the investigation without a conclusion and sets the next step to "
            "monitoring. It is not a finding about this product; the evidence listed still stands."
        )
    return "unavailable", [text], have


# Plain planning words for the investigation metrics (display only; the evidence records keep their own names).
PLAIN = (
    ("weekly sales", "sales that week"),
    ("baseline sales that week", "average weekly sales, 4 weeks before"),
    ("sales ratio to baseline", "sales versus the 4-week average"),
    ("sales change vs prior week", "sales versus the week before"),
    ("forecast lag1", "latest forecast"),
    ("forecast lag2", "forecast one version earlier"),
    ("forecast pct error", "sales versus the forecast"),
    ("forecast bias 4wk units", "forecast bias in units, last 4 weeks (forecast minus sales)"),
    ("forecast bias 4wk", "forecast bias, last 4 weeks"),
    ("noise band abs pct error", "usual size of forecast misses"),
    ("forecast revision pct", "change between forecast versions"),
    ("forecast revision abs", "change between forecast versions (units)"),
    ("forecast revision gap change", "change in the gap to exception-week sales"),
    ("oos share baseline", "usual out-of-stock share"),
    ("oos share change", "change in out-of-stock share"),
    ("oos share", "out-of-stock share"),
    ("material stockout days", "days mostly out of stock"),
    ("late stockout days", "days sold out from midday"),
    ("early stockout days", "days out of stock from the morning"),
    ("sellout shape days", "days sold out until closing"),
    ("max consecutive oos hours", "longest out-of-stock stretch (hours)"),
    ("weeks with material stockout", "weeks with major stockouts"),
    ("first availability drop week", "first week availability fell (week number)"),
    ("estimated stockout store days", "estimated empty-shelf store-days"),
    ("first decline week", "first week sales fell (week number)"),
    ("peer count", "comparable locations"),
    ("peer median ratio", "comparable locations versus their own average"),
    ("peer share held", "comparable locations not moving"),
    ("full day stockout days window", "days out of stock in all trading hours, whole period shown"),
    ("full day stockout days", "days out of stock in all trading hours"),
    ("partial day stockout days", "days out of stock in some trading hours"),
    ("availability days observed", "days with a complete stock record"),
    ("peer share same direction", "comparable locations moving the same way"),
    ("store share same direction", "other products in the store moving the same way"),
    ("discount depth mean", "average discount depth"),
    ("discount depth change", "change in discount depth"),
    ("activity share change", "change in days on promotion"),
    ("activity share", "share of days on promotion"),
    ("promo field disagreement days", "days on which the promotion fields disagree"),
    ("scenario forecast", "next-week forecast"),
)


def plain(text: str) -> str:
    for raw, words in PLAIN:
        text = text.replace(raw, words)
    text = re.sub(r" \[peer_regions:[^\]]*\]", " (other regions)", text)
    text = re.sub(r" \[peers:[^\]]*\]", " (comparable stores)", text)
    text = re.sub(r" \[store_\d+:other_products\]", " (other products in this store)", text)
    return re.sub(r"(\d{4}-\d\d-\d\d)\.\.(\d{4}-\d\d-\d\d)", r"\1 to \2", text)


def _line(c: CardLine) -> EvidenceLine:
    return EvidenceLine(
        statement=plain(c.text), statement_class=c.statement_class, evidence_ids=c.evidence_ids
    )


def _facts(card: DecisionCard) -> list[EvidenceLine]:
    lines = [
        card.observed_sales,
        card.eligible_forecast,
        card.forecast_deviation,
        card.historical_comparison,
        card.availability,
        card.peer_comparison,
        card.promotional_evidence,
    ]
    return [_line(c) for c in lines if c is not None and c.text]


def severity(deviation: float | None) -> str:
    """Plain label from the size of the week's deviation from the forecast (display only, not a policy rule)."""
    if deviation is None:
        return "not available"
    medium, high = load_config().settings.cycle.severity_bands
    return "high" if abs(deviation) >= high else "medium" if abs(deviation) >= medium else "low"


def _deviation(res: rn.InvestigationResult) -> float | None:
    vals = [
        r.value
        for r in res.registry.records.values()
        if r.metric == "forecast_pct_error" and r.period_end == res.case.period_end
    ]
    return vals[-1] if vals else None


def _origin(res: rn.InvestigationResult) -> str | None:
    vals = [
        r.origin
        for r in res.registry.records.values()
        if r.metric == "forecast_lag1" and r.period_end == res.case.period_end and r.origin
    ]
    return vals[-1] if vals else None


def to_record(
    res: rn.InvestigationResult,
    *,
    exception_id: str,
    source_type: SourceType,
    verification: str,
    trace: list[dict[str, Any]],
    model: str | None = None,
    prompt_version: str | None = None,
    arm: str | None = None,
    settings: InvestigationSettings,
    check: AiCheck | None = None,
    period: dict[str, Any] | None = None,
    card_cause: str | None = None,
) -> InvestigationRecord:
    """Card + evidence registry -> display record. Every cited id must exist in the re-executed registry. Under fix7
    (ADR-045) the record also carries the contract 1.2 fields; `period` and `card_cause` exist for M5 cycle cases only."""
    card, sub = res.card, res.decision
    if card is None or sub is None or res.report is None:
        raise ValueError(f"{res.case.case_id}: no verified card to show")
    c = res.case
    arm_ = arm or res.arm
    peers, limits, n_peers = peer_status(res, settings)
    conflicts = investigation_conflicts(
        {f.finding: f.assessment for f in sub.findings},
        sub.recommended_action,
        res.registry.records.values(),
        c,
        settings.exceptions,
    )
    rules = ruleset_of(settings)
    extra: dict[str, Any] = {}
    notes: list[str] = []
    unresolved = False
    if checks_consistency(rules):
        recs = list(res.registry.records.values())
        peer_st, avail_st = ic.statuses(c, recs, settings)
        bias = ic.bias_status(c, recs, settings.exceptions.min_forecast_volume)
        same = period is None or period["reason"] == "as_of_week_deviation"
        cc = ic.card_consistency(
            card_cause, {f.finding: f.assessment for f in sub.findings}, sub.recommended_action, same
        )
        if cc is not None:
            unresolved = bool(cc["unresolved"])
            cc["recommendation_authoritative"] = sub.evidence_sufficient and not unresolved and not conflicts
        extra = {
            "peer_status": peer_st,
            "availability_status": avail_st,
            "bias_status": bias,
            "investigated_period_reason": period,
            "card_consistency": cc,
            "evidence_as_of": ic.evidence_as_of(c, recs),
            "claim_verification": ic.claim_verification(sub, res.report),
        }
        notes = limitation_notes(period, cc, bias)
    cited = (
        {i for f in sub.findings for i in (*f.supporting_evidence, *f.contradicting_evidence)}
        | set(sub.action_supporting_evidence)
        | set(sub.action_contradicting_evidence)
    )
    return InvestigationRecord.model_validate(
        {
            "investigation_id": f"INV-{arm_}-{c.case_id}",
            "exception_id": exception_id,
            "case_id": c.case_id,
            "dataset": c.dataset,
            "notice": card.notice if c.dataset == "FRN" else NOTICE_M5,
            "product_id": c.product,
            "location_id": c.location.removeprefix("state_"),
            "period": f"{c.period_start}/{c.period_end}",
            "forecast_origin": _origin(res),
            "exception_types": c.exception_codes,
            "severity": severity(_deviation(res)),
            "arm": arm_,
            "arm_label": ARM_LABEL[arm_],
            "model": model,
            "prompt_version": prompt_version,
            "source_type": source_type,
            "verification_status": verification,
            "display_status": display_status(
                source_type,
                verification,
                sub.evidence_sufficient,
                check.original if check else "not_applicable",
                check.current if check else "not_applicable",
                peers == "unavailable" and c.dataset == "M5",
                bool(conflicts),
                unresolved,
            ),
            "evidence_sufficient": sub.evidence_sufficient,
            "facts": _facts(card),
            "explanations": [_line(x) for x in card.plausible_explanations],
            "supporting_evidence": [_line(x) for x in card.supporting_evidence if x.text],
            "contradictory_evidence": [_line(x) for x in card.contradictory_evidence if x.text],
            "missing_information": [x.text for x in card.missing_information],
            "recommendation": card.recommended_next_step,
            "alternatives": [_line(x) for x in card.alternative_actions],
            "changes_if": card.conditions_that_change_it,
            "responsible_function": card.suggested_business_owner,
            "approval_required": card.approval_required,
            "review_timing": card.suggested_review,
            "evidence_references": len(cited),
            "evidence_references_valid": bool(cited) and cited <= set(res.registry.records),
            "tool_trace": trace,
            "ruleset_version": rules,
            "arm_version": {"A": arms.ARM_A_VERSION, "B": arms.ARM_B_VERSION}.get(arm_),
            "original_verification": check.original if check else "not_applicable",
            "original_verifier_version": verifier_version(ORIGINAL_RULESET if check else rules),
            "current_verification": check.current if check else "not_applicable",
            "current_verifier_version": check.current_version if check else None,
            "current_verification_source": check.source if check else None,
            "verification_failures": check.failures if check else [],
            "historical_recommendation": check.recommendation if check else None,
            "peer_comparison": peers,
            "peer_count": n_peers,
            "peers_needed": peers_required(settings, c.dataset),
            "movement": c.direction,
            "conflicts": conflicts,
            "evidence_limitations": [*conflicts, *limits, *notes],
            **extra,
        }
    )


def limitation_notes(
    period: dict[str, Any] | None, cc: dict[str, Any] | None, bias: dict[str, Any]
) -> list[str]:
    """Plain-language limits added by fix7 (R3, R6, D5)."""
    out = []
    if period is not None and period["reason"] == "latest_deviation_in_lookback":
        r = period["card_week_sales_to_forecast"]
        ratio = "not available" if r is None else f"{r:.2f}"
        out.append(
            f"The week investigated ({period['investigated_week']}) is earlier than the card week ({period['card_week']}): "
            f"the card week did not deviate enough on its own (sales / forecast = {ratio})."
        )
        if period["trigger_holds_at_card_week"] is False:
            out.append(
                f"The pattern behind the step ({period['trigger']}) was checked again at the card week and no longer holds, "
                "so the step is monitoring until it is confirmed."
            )
    if cc is not None and cc["unresolved"]:
        out.append(
            "UNRESOLVED: the exception card's screening signal and the investigation disagree. The recommendation is not "
            "authoritative and no proposal is generated; a planner must review it."
        )
    if bias.get("low_base"):
        out.append(
            f"Low base: units sold in the 4 weeks = {bias['units_sold_4wk']:,.0f}. The bias ratio is shown uncapped; read it "
            f"together with the bias in units ({bias['bias_units']:+,.1f} units)."
        )
    return out


def _trace(calls: list[tuple[str, int, str]]) -> list[dict[str, Any]]:
    return [
        {"step": i, "tool": t, "evidence_records": n, "status": st} for i, (t, n, st) in enumerate(calls, 1)
    ]


def _deterministic_trace(res: rn.InvestigationResult) -> list[dict[str, Any]]:
    counts: dict[str, int] = {}
    for r in res.registry.records.values():
        counts[r.tool] = counts.get(r.tool, 0) + 1
    return _trace([(t, n, "ok") for t, n in counts.items()])


# --------------------------------------------------------------------------------------------------------------- M5
def m5_settings(cfg: Config) -> InvestigationSettings:
    return load_investigation_settings(root=cfg.root)


def m5_unavailable_reason(cfg: Config, evidence_run_id: str, result_sha256: str | None) -> str | None:
    """None if the M5 investigation database was built from exactly the forecasts this cycle uses."""
    s = m5_settings(cfg)
    if not s.path(s.m5.database).exists():
        return "the M5 investigation database is not built (`mfa m5-investigation-build`)"
    try:
        con = m5_open(s)
    except ToolError as e:
        return str(e)
    meta = dict(con.execute("SELECT key, value FROM m5_meta").fetchall())
    con.close()
    if meta.get("phase2_result") != evidence_run_id or (
        result_sha256 is not None and meta.get("phase2_result_sha256") != result_sha256
    ):
        return "the M5 investigation database was built from other forecasts than this cycle's"
    return None


def investigate_m5(
    cfg: Config, exceptions: pd.DataFrame, as_of_week_idx: int
) -> tuple[list[InvestigationRecord], dict[str, str]]:
    """Arm B for every surfaced exception whose series has a detected deviation week in the last 4 weeks.

    Returns the records and, for the others, the reason no investigation is shown. The case cutoff is the deviation
    week itself, so nothing after the as-of week is read."""
    s = m5_settings(cfg)
    con = m5_open(s)
    out: list[InvestigationRecord] = []
    why: dict[str, str] = {}
    try:
        cases = detect_m5(con, s, (as_of_week_idx - CASE_LOOKBACK_WEEKS + 1, as_of_week_idx))
        latest = cases.sort_values("week_idx").groupby(["item_id", "state_id"]).tail(1)
        by = {(r["item_id"], r["state_id"]): r for _, r in latest.iterrows()}
        for r in exceptions.to_dict("records"):
            hit = by.get((r["item_id"], r["state_id"]))
            if hit is None:
                why[r["exception_id"]] = (
                    f"No single week in the last {CASE_LOOKBACK_WEEKS} deviated enough to investigate"
                )
                continue
            case = m5_case(hit)
            period = None
            if checks_consistency(
                ruleset_of(s)
            ):  # ADR-045 R3: say which week, and re-check the step at the card week
                ctx = rn.new_context(con, s, case)
                sub = arms.arm_b(ctx, rn.TOOLSETS["M5"])
                period = ic.period_check(con, s, case, as_of_week_idx, sub.recommended_action)
                if period["trigger_holds_at_card_week"] is False:
                    sub = ic.downgrade(sub, case, ruleset_of(s))
                res = rn.finalize(con, s, case, "B", sub, ctx)
            else:
                res = rn.run_deterministic(con, s, case, "B")
            if res.report is None or res.card is None:
                why[r["exception_id"]] = "The investigation did not pass verification"
                continue
            out.append(
                to_record(
                    res,
                    exception_id=r["exception_id"],
                    source_type="deterministic",
                    verification=res.report.state,
                    trace=_deterministic_trace(res),
                    settings=s,
                    period=period,
                    card_cause=r.get("cause"),
                )
            )
    finally:
        con.close()
    log.info("m5_investigations", investigated=len(out), not_investigated=len(why))
    return out, why


# -------------------------------------------------------------------------------------------------------------- FRN
def excluded_case_ids(root: Path) -> set[str]:
    """Human-evaluation and registered AI-evaluation cases: never displayed or exported."""
    m = json.loads((root / SAMPLING_MANIFEST).read_text())
    return {x["case_id"] for k in ("human_sample", "live_ai_sample") for x in m[k]}


def _case_key(case_id: str) -> tuple[int, int, int]:
    m = re.fullmatch(r"FRN-S(\d+)-P(\d+)-W(\d+)", case_id)
    if m is None:
        raise ValueError(f"not an FRN case id: {case_id}")
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def _replay_recorded(
    con: duckdb.DuckDBPyConnection,
    now: InvestigationSettings,
    case: InvestigationCase,
    row: dict[str, Any],
    check: AiCheck,
) -> InvestigationRecord:
    """Rebuild the evidence the recorded run saw (same read-only tools, same parameters) under the original rules, verify
    the recorded answer again, and require the same outcome as recorded. Then show it only if the current verification
    does not reject it. No model call; the recorded file is never written."""
    s = original_rules(now)
    ctx = rn.new_context(con, s, case)
    tools = rn.TOOLSETS["FRN"]
    steps = [x for x in row["steps"] if x.get("tool") in tools]
    calls: list[tuple[str, int, str]] = []
    if row["arm"] == "C":
        n = len(gather(ctx, tools, FULL_SEQUENCE).records)
        calls.append(("fixed evidence package", n, "ok"))
    for x in steps:
        out = run_tool(ctx, tools, x["tool"], x["params"])
        ids = [e["evidence_id"] for e in out.get("evidence", [])]
        if x["status"] == "ok" and ids != x["evidence_ids"]:
            raise ValueError(f"{case.case_id}: recorded evidence of {x['tool']} does not reproduce")
        calls.append((x["tool"], len(ids), x["status"]))
    calls.append(("submit_investigation", 0, row["status"]))
    sub = InvestigationSubmission.model_validate(row["raw_submissions"][-1])
    model, pv = str(row["model_requested"]), str(row["prompt_version"])
    res = rn.finalize(con, s, case, row["arm"], sub, ctx, model=model, prompt_version=pv)
    if res.report is None or res.report.state != row["verification"]:
        raise ValueError(
            f"{case.case_id} arm {row['arm']}: verification no longer gives the recorded outcome"
        )
    if res.report.state == "rejected" or check.current == "rejected":
        fb = rn.run_deterministic(con, now, case, "B")
        return to_record(
            fb,
            exception_id=f"EXC-{case.case_id}",
            source_type="recorded_fallback",
            verification="rejected",
            trace=_trace(calls),
            model=model,
            prompt_version=pv,
            arm=row["arm"],
            settings=now,
            check=check,
        )
    if res.decision is None or res.decision.recommended_action != row["final_action"]:
        raise ValueError(f"{case.case_id} arm {row['arm']}: recommendation differs from the recorded one")
    return to_record(
        res,
        exception_id=f"EXC-{case.case_id}",
        source_type="recorded_ai",
        verification=res.report.state,
        trace=_trace(calls),
        model=model,
        prompt_version=pv,
        settings=s,
        check=check,
    )


def frn_unavailable_reason(cfg: Config) -> str | None:
    s = load_investigation_settings(root=cfg.root)
    need = [s.path(s.frn.database), cfg.root / rn.CASES_FILE, cfg.root / PILOT, cfg.root / SAMPLING_MANIFEST]
    missing = [p.name for p in need if not p.exists()]
    return f"benchmark files missing: {', '.join(missing)}" if missing else None


def frn_demonstrations(cfg: Config) -> list[InvestigationRecord]:
    """Arm B plus the recorded Arm C and D outputs for the five development demonstration cases."""
    if banned := excluded_case_ids(cfg.root) & set(DEMO_CASES):
        raise ValueError(f"demonstration cases belong to an evaluation sample: {sorted(banned)}")
    s = load_investigation_settings(root=cfg.root)
    cases = rn.load_frn_cases(s)
    rec = [json.loads(line) for line in (cfg.root / PILOT).read_text().splitlines() if line.strip()]
    con = frn_open(s)
    out: list[InvestigationRecord] = []
    try:
        for cid in DEMO_CASES:
            case = rn.find_case(cases, *_case_key(cid))
            b = rn.run_deterministic(con, s, case, "B")
            if b.report is None:
                raise ValueError(f"{cid}: deterministic investigation unavailable")
            out.append(
                to_record(
                    b,
                    exception_id=f"EXC-{cid}",
                    source_type="deterministic",
                    verification=b.report.state,
                    trace=_deterministic_trace(b),
                    settings=s,
                )
            )
            out += [
                _replay_recorded(con, s, case, r, current_check(cfg.root, r))
                for r in rec
                if r["case_id"] == cid
            ]
    finally:
        con.close()
    return out


def frn_history(cfg: Config) -> pd.DataFrame:
    """Weekly history of the demonstration series up to each investigation's cutoff week (never later). Quantities are
    normalized; there is no price, dollar or physical inventory in this benchmark."""
    s = load_investigation_settings(root=cfg.root)
    cases = rn.load_frn_cases(s)
    tools = rn.TOOLSETS["FRN"]
    con = frn_open(s)
    rows_: list[dict[str, Any]] = []
    try:
        for cid in DEMO_CASES:
            case = rn.find_case(cases, *_case_key(cid))
            ctx = rn.new_context(con, s, case)
            bound = {
                "product": case.product,
                "location": case.location,
                "investigation_date": case.investigation_date,
            }
            for name in (
                "get_sales_history",
                "get_forecast_history",
                "check_availability",
                "check_promotion_history",
            ):
                run_tool(ctx, tools, name, {**bound, "weeks_back": s.tools.max_weeks_back})
            run_tool(ctx, tools, "compare_peer_stores", bound)
            weeks: dict[str, dict[str, Any]] = {}
            pick = {
                "weekly_sales": "sales",
                "forecast_lag1": "forecast",
                "oos_share": "oos_pct",
                "discount_depth_mean": "discount_pct",
                "peer_median_ratio": "peer_median_ratio",
            }
            for r in ctx.registry.records.values():
                if r.role != "focal" and r.metric != "peer_median_ratio":
                    continue
                if r.metric not in pick or r.period_end > case.period_end:
                    continue
                w = weeks.setdefault(r.period_end, {"period": r.period_start, "forecast_origin": None})
                pct = 100.0 if r.metric in ("oos_share", "discount_depth_mean") else 1.0
                w[pick[r.metric]] = None if r.value is None else r.value * pct
                if r.metric == "forecast_lag1":
                    w["forecast_origin"] = r.origin
            for end in sorted(weeks):
                rows_.append(
                    {
                        "investigation_id": f"INV-B-{cid}",
                        "dataset": "FRN",
                        "product_id": case.product,
                        "location_id": case.location,
                        **weeks[end],
                    }
                )
    finally:
        con.close()
    return pd.DataFrame(rows_)
