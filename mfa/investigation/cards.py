"""Planner decision card (the Phase 3 output interface Phase 4 will consume): typed record + plain-language Markdown.

Every number on the card is rendered from a verified evidence record, never from model text. Statements carry their
class: OBSERVED FACT, DERIVED MEASURE, PLAUSIBLE EXPLANATION, UNCONFIRMED HYPOTHESIS, MISSING INFORMATION.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from mfa.investigation.assessments import Assessment, Revision, assess, competing_explanations
from mfa.investigation.evidence import (
    ACTIONS,
    MISSING_INFO_LABELS,
    EvidenceRecord,
    EvidenceRegistry,
    InvestigationSubmission,
    missing_info_text,
)
from mfa.investigation.rulesets import CURRENT_RULESET, checks_consistency, derives_conflict, is_corrected
from mfa.investigation.settings import InvestigationSettings, default_settings
from mfa.investigation.tools import InvestigationCase

Status = Literal["accepted", "repaired", "ai_rejected_fallback_to_arm_b", "incomplete", "deterministic"]


class CardLine(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    statement_class: str
    text: str
    evidence_ids: list[str]


class DecisionCard(BaseModel):
    """Typed, machine-readable card. Fields follow the reviewer's Section 18 list."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    investigation_id: str
    dataset: str
    notice: str
    product: str
    location: str
    investigation_date: str
    relevant_period: str
    exception_type: list[str]
    priority: float
    priority_basis: str
    observed_sales: CardLine | None
    eligible_forecast: CardLine | None
    forecast_deviation: CardLine | None
    historical_comparison: CardLine | None
    availability: CardLine | None
    peer_comparison: CardLine | None
    promotional_evidence: CardLine | None
    supporting_evidence: list[CardLine]
    contradictory_evidence: list[CardLine]
    missing_information: list[CardLine]
    plausible_explanations: list[CardLine]
    alternative_actions: list[CardLine]
    recommended_next_step: str
    suggested_business_owner: str
    approval_required: bool
    suggested_review: str
    conditions_that_change_it: str
    source_references: list[str]
    investigation_status: Status
    arm: str
    model: str | None = None
    prompt_version: str | None = None
    group_id: str | None = None
    member_case_ids: list[str] = []
    # fix2 (optional; absent on a historical card): computed status lines and the ruleset that produced the card
    ruleset: str = ""
    availability_status: CardLine | None = None
    peer_status: CardLine | None = None
    forecast_revisions: list[CardLine] = []
    stockout_duration: CardLine | None = None  # fix3


# fix2 wording added after the metric name (the name itself is unchanged: other layers match on it)
QUALIFIERS = {
    "late_stockout_days": " (first sold out at or after midday; time of day, not day of week)",
    "early_stockout_days": " (first sold out before midday; time of day, not day of week)",
    "sellout_shape_days": " (sold out until closing; time of day, not day of week)",
    "full_day_stockout_days": " (all 16 trading hours)",
    "partial_day_stockout_days": " (some trading hours, not all)",
    "full_day_stockout_days_window": " (all 16 trading hours)",
    "forecast_revision_gap_change": " (negative = moved toward exception-week sales)",
    "oos_share_change": " (positive = worse, negative = better)",
}
SIGNED = {"forecast_revision_abs", "forecast_revision_gap_change", "forecast_bias_4wk_units"}


def format_record(r: EvidenceRecord, ruleset: str = CURRENT_RULESET) -> str:
    fix2 = is_corrected(ruleset)
    name = r.metric.replace("_", " ") + (QUALIFIERS.get(r.metric, "") if fix2 else "")
    if r.value is None:
        return f"{name}: not available ({r.note or 'no data'})"
    v = r.value
    if r.unit == "ratio" and ("pct" in r.metric or "bias" in r.metric):
        s = f"{100 * v:+.0f}%"
    elif r.unit == "ratio":
        s = f"{v:.2f}x"
    elif r.unit.startswith("share") and r.unit != "share_points":
        s = f"{100 * v:.0f}%"
    elif r.unit == "share_points":
        s = f"{100 * v:+.0f} pts"
    elif r.unit in ("days", "weeks", "count", "hours", "store_days", "week_index"):
        s = f"{v:.0f}"
    else:
        s = f"{v:{'+' if r.metric in SIGNED else ''},.2f} {r.unit.replace('_', ' ')}"
    when = r.period_start if r.period_start == r.period_end else f"{r.period_start}..{r.period_end}"
    where = "" if r.role == "focal" else f" [{r.location}]"
    tgt = f" for target {r.target_period}" if r.target_period and r.target_period != when else ""
    note = f" ({r.note})" if r.note and r.value is not None and "SIMULATED" in r.note else ""
    return f"{name} = {s}{tgt}, {when}{where}{note}"


AVAILABILITY_WORDS = {
    "worsened": "worse than the 4 weeks before",
    "improved": "better than the 4 weeks before",
    "stable": "no material change from the 4 weeks before",
    "insufficient": "not enough evidence to compare with the 4 weeks before",
}
SCOPE_WORDS = {
    "this_location": "; most comparable stores did not get worse",
    "shared_with_peers": "; comparable stores also got worse",
    "unknown": "",
}
REVISION_WORDS = {
    "toward_sales": "moved toward exception-week sales",
    "away_from_sales": "moved away from exception-week sales",
    "equal_distance": "changed, but is as far from exception-week sales as before",
    "unchanged": "unchanged",
    "unavailable": "cannot be compared (a version is missing)",
}
PEER_WORDS = {
    "localized": "comparable stores did not move the same way",
    "widespread": "most comparable stores moved the same way",
    "mixed": "comparable stores moved partly the same way (neither local nor widespread)",
    "insufficient": "too few comparable stores to judge",
    # M5: two other regions at most. Limited evidence, and the regions are not independent of each other
    "regions_shared": "both other regions moved the same way (limited evidence)",
    "regions_not_shared": "neither other region moved the same way (limited evidence)",
    "regions_disagree": "the other two regions show no clear pattern, so they support no conclusion",
}
DURATION_WORDS = {
    "full_days": "at least one day was out of stock for the full trading day",
    "partial_days_only": "stockouts covered part of the day only, never a full trading day",
    "none": "no out-of-stock time in the exception week",
    "insufficient": "some days have no complete record, so the duration is not known",
}


def _status_lines(
    reg: EvidenceRegistry, a: Assessment
) -> tuple[CardLine | None, CardLine | None, list[CardLine]]:
    """(availability, peers, forecast revisions) in words computed from evidence; None or empty if not gathered."""
    av = a.availability
    avail = None
    if av.status != "not_checked":
        words = AVAILABILITY_WORDS[av.status] + ("; stockouts recur" if av.recurring else "")
        avail = _line(reg, "DERIVED MEASURE", list(av.evidence_ids), f"{words}{SCOPE_WORDS[av.scope]}: ")
    peers = None
    if a.peers.status != "not_checked":
        peers = _line(reg, "DERIVED MEASURE", list(a.peers.evidence_ids), f"{PEER_WORDS[a.peers.status]}: ")

    def rev(r: Revision, week: str) -> CardLine:
        return _line(
            reg, "DERIVED MEASURE", list(r.evidence_ids), f"{week} forecast {REVISION_WORDS[r.status]}: "
        )

    revs = [
        rev(r, week)
        for r, week in ((a.exception_revision, "exception-week"), (a.next_revision, "next-week"))
        if r.status != "not_checked"
    ]
    return avail, peers, revs


def _duration_line(reg: EvidenceRegistry, a: Assessment) -> CardLine | None:
    """How much of the day the stockouts covered, in words computed from evidence (fix3)."""
    d = a.duration
    if d.status == "not_checked":
        return None
    return _line(reg, "OBSERVED FACT", list(d.evidence_ids), f"{DURATION_WORDS[d.status]}: ")


def _line(
    reg: EvidenceRegistry, cls: str, ids: list[str], prefix: str = "", ruleset: str = CURRENT_RULESET
) -> CardLine:
    recs = [reg.records[i] for i in ids if i in reg.records]
    return CardLine(
        statement_class=cls,
        text=(prefix + "; ".join(format_record(r, ruleset) for r in recs)).strip(),
        evidence_ids=[r.evidence_id for r in recs],
    )


def _pick(
    reg: EvidenceRegistry,
    case: InvestigationCase,
    metric: str,
    cls: str,
    *,
    tool: str | None = None,
    ruleset: str,
) -> CardLine | None:
    recs = [r for r in reg.records.values() if r.metric == metric and (tool is None or r.tool == tool)]
    focal = [r for r in recs if r.period_end == case.period_end] or recs
    if not focal:
        return None
    r = focal[-1]
    return CardLine(
        statement_class=cls if r.statement_class == "DERIVED_MEASURE" else "OBSERVED FACT",
        text=format_record(r, ruleset),
        evidence_ids=[r.evidence_id],
    )


def build_card(
    case: InvestigationCase,
    sub: InvestigationSubmission,
    reg: EvidenceRegistry,
    *,
    status: Status,
    arm: str,
    notice: str,
    model: str | None = None,
    prompt_version: str | None = None,
    settings: InvestigationSettings | None = None,
) -> DecisionCard:
    s = settings or default_settings()
    rs = s.ruleset
    status_of = assess(reg.records.values(), case, s.exceptions)
    avail_line, peer_line, revision_lines = (
        _status_lines(reg, status_of) if is_corrected(rs) else (None, None, [])
    )
    spec = ACTIONS[sub.recommended_action]
    expl = [
        _line(
            reg,
            "PLAUSIBLE EXPLANATION"
            if f.assessment == "plausible_explanation"
            else "UNCONFIRMED HYPOTHESIS"
            if f.assessment == "unconfirmed_hypothesis"
            else "OBSERVED PATTERN",
            f.supporting_evidence,
            f"{f.finding.replace('_', ' ')}: ",
            rs,
        )
        for f in sub.findings
    ]
    if derives_conflict(rs) and "conflicting_evidence" not in {f.finding for f in sub.findings}:
        rivals = competing_explanations(list(reg.records.values()), case, s.exceptions, rs)
        if rivals:
            ids = [i for v in rivals.values() for i in v]
            expl.append(_line(reg, "OBSERVED PATTERN", ids, "conflicting evidence (found by code): ", rs))
    contra = [
        _line(
            reg,
            "CONTRADICTING EVIDENCE",
            f.contradicting_evidence,
            f"against {f.finding.replace('_', ' ')}: ",
            rs,
        )
        for f in sub.findings
        if f.contradicting_evidence
    ]
    contra += [
        _line(
            reg,
            "CONTRADICTING EVIDENCE",
            r.evidence_against,
            f"against {r.hypothesis.replace('_', ' ')} (considered and ruled out): ",
            rs,
        )
        for r in sub.ruled_out
    ]
    if sub.action_contradicting_evidence:
        contra.append(
            _line(
                reg, "CONTRADICTING EVIDENCE", sub.action_contradicting_evidence, "against the action: ", rs
            )
        )
    alts = [
        CardLine(
            statement_class="SIMULATED DECISION", text=format_record(r, rs), evidence_ids=[r.evidence_id]
        )
        for r in reg.records.values()
        if r.tool == "compare_alternative_actions" and r.metric == "scenario_forecast"
    ]
    refs = sorted({f"{r.evidence_id} <- {r.tool} ({r.lineage})" for r in reg.records.values()})
    return DecisionCard(
        investigation_id=f"INV-{arm}-{case.case_id}",
        dataset=case.dataset,
        notice=notice,
        product=case.product,
        location=case.location,
        investigation_date=case.investigation_date,
        relevant_period=f"{case.period_start}..{case.period_end}",
        exception_type=case.exception_codes,
        priority=round(case.priority_score, 4),
        priority_basis=(
            "normalized volume exposure x (1 + 0.25 x persistence weeks); FRN ranking only"
            if case.dataset == "FRN"
            else "forecast uncertainty exposure in $ ((P90 - P10) x planned price, h1-4); exposure, not loss"
        ),
        observed_sales=_pick(reg, case, "weekly_sales", "OBSERVED FACT", ruleset=rs),
        eligible_forecast=_pick(
            reg, case, "forecast_lag1", "DERIVED MEASURE", tool="get_forecast_history", ruleset=rs
        ),
        forecast_deviation=_pick(reg, case, "forecast_pct_error", "DERIVED MEASURE", ruleset=rs),
        historical_comparison=_pick(reg, case, "sales_ratio_to_baseline", "DERIVED MEASURE", ruleset=rs),
        availability=_pick(reg, case, "oos_share_change", "DERIVED MEASURE", ruleset=rs),
        peer_comparison=_pick(reg, case, "peer_median_ratio", "DERIVED MEASURE", ruleset=rs),
        promotional_evidence=_pick(reg, case, "discount_depth_change", "DERIVED MEASURE", ruleset=rs),
        supporting_evidence=[_line(reg, "SUPPORTING EVIDENCE", sub.action_supporting_evidence, "", rs)],
        contradictory_evidence=contra,
        missing_information=[
            CardLine(
                statement_class="MISSING INFORMATION",
                text=missing_info_text(m, {f.finding for f in sub.findings})
                if checks_consistency(rs)
                else MISSING_INFO_LABELS[m],
                evidence_ids=[],
            )
            for m in sub.missing_information
        ],
        plausible_explanations=expl,
        alternative_actions=alts,
        recommended_next_step=spec.label,
        suggested_business_owner=spec.owner_function,
        approval_required=spec.approval_required,
        suggested_review=spec.review_timing,
        conditions_that_change_it=spec.changes_if,
        source_references=refs[:40],
        investigation_status=status,
        arm=arm,
        model=model,
        prompt_version=prompt_version,
        group_id=case.group_id,
        member_case_ids=case.member_case_ids,
        ruleset=rs,
        availability_status=avail_line,
        peer_status=peer_line,
        forecast_revisions=revision_lines,
        stockout_duration=_duration_line(reg, status_of),
    )


def render_markdown(card: DecisionCard, rationale: str = "") -> str:
    """Short executive summary first; supporting detail below. Plain business language."""

    def line(label: str, cl: CardLine | None) -> str:
        return (
            f"- **{label}** ({cl.statement_class}): {cl.text}"
            if cl and cl.text
            else f"- **{label}**: not available"
        )

    out = [
        f"### {card.investigation_id}",
        f"> {card.notice}" if card.notice else "",
        "",
        f"**{card.product} at {card.location}**, week {card.relevant_period} (investigated {card.investigation_date}). "
        f"Exception codes: {', '.join(card.exception_type)}. Priority {card.priority:,.2f} ({card.priority_basis}).",
        "",
        f"**Recommended next step:** {card.recommended_next_step}. Owner: {card.suggested_business_owner}. "
        f"Approval required: {'yes' if card.approval_required else 'no'}. Review: {card.suggested_review}. "
        f"Would change if: {card.conditions_that_change_it}.",
        f"**Status:** {card.investigation_status} (arm {card.arm}"
        + (f", model {card.model}, prompt {card.prompt_version}" if card.model else ", deterministic, no AI")
        + ").",
        "",
        "**Facts and measures**",
        line("Observed sales", card.observed_sales),
        line("Eligible forecast", card.eligible_forecast),
        line("Forecast deviation", card.forecast_deviation),
        line("Versus the 4-week baseline", card.historical_comparison),
        line("Availability change", card.availability),
        line("Peer stores", card.peer_comparison),
        line("Promotion depth change", card.promotional_evidence),
        *([line("Availability status", card.availability_status)] if card.availability_status else []),
        *([line("Stockout duration", card.stockout_duration)] if card.stockout_duration else []),
        *([line("Peer pattern", card.peer_status)] if card.peer_status else []),
        *[line("Forecast revision", x) for x in card.forecast_revisions],
        "",
        "**Possible explanations** (none is an established cause)",
        *[f"- {c.statement_class}: {c.text}" for c in card.plausible_explanations],
        "",
        "**Evidence against**",
        *([f"- {c.text}" for c in card.contradictory_evidence] or ["- none found by the checks that ran"]),
        "",
        "**What we do not know**",
        *[f"- {c.text}" for c in card.missing_information],
        "",
        "**Alternatives for next week (SIMULATED DECISION, no outcome information)**",
        *([f"- {c.text}" for c in card.alternative_actions] or ["- not available"]),
    ]
    if rationale:
        out += ["", f"**Rationale (verified free text):** {rationale}"]
    if card.member_case_ids:
        out += [
            "",
            f"Regional group {card.group_id}: {len(card.member_case_ids)} member cases (ids in the JSON card).",
        ]
    return "\n".join(x for x in out if x is not None)
