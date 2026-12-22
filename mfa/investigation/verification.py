"""Deterministic verification of an investigation submission (ADR-032; eval plan v2.5 section 15.7).

States: `accepted` (no failure), `repaired` (only free text failed; replaced by deterministic rendering), `rejected`
(any identity, citation, compatibility or consistency failure). Failed outputs are never silently dropped: the
report keeps every failure, and rejected cases fall back to the Arm B card marked `ai_rejected`.

Verifier 2.0 (ruleset `fix2`) adds checks of what the evidence *says*: availability direction, recurrence, revision
direction and target week, peer pattern, typed statements, omitted counter-evidence, and free-text claims. Verifier 2.1
(`fix3`) adds stockout duration, and 2.2 (`fix4`) compares promotion, store, bias and data-quality findings with their
evidence and checks ruled-out hypotheses. Verifier 2.5 (`fix7`, ADR-045) adds the three checks the amendment registers
for it (R1, R4, R7): fluctuation together with persistent bias, citations outside their finding's period, and an
abstention without missing information. Older versions stay available through their rulesets for replaying recorded
outputs only.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from mfa.investigation.arms import rationale_for
from mfa.investigation.assessments import Assessment, assess, competing_explanations, revision_target
from mfa.investigation.claims import check_text
from mfa.investigation.duration import check_duration
from mfa.investigation.evidence import (
    ACTIONS,
    FINDING_FAMILIES,
    M5_FINDINGS,
    METRICS,
    EvidenceRecord,
    EvidenceRegistry,
    FindingClaim,
    InvestigationSubmission,
)
from mfa.investigation.periods import wrong_period_citations
from mfa.investigation.rulesets import (
    CURRENT_RULESET,
    VERIFIER_VERSIONS,
    checks_consistency,
    checks_duration,
    derives_conflict,
    is_corrected,
    reads_leading_negation,
    separates_ruled_out,
)
from mfa.investigation.settings import ExceptionCfg, InvestigationSettings, default_settings
from mfa.investigation.tools import InvestigationCase, unit_for

CAUSAL_RE = re.compile(
    r"\b(caused|causes|cause of|due to|because of|led to|leads to|resulted in|results in|drove|driven by|"
    r"was the reason|is the reason|attributable to|proves?|confirm(?:s|ed)? that)\b",
    re.IGNORECASE,
)
DIGIT_RE = re.compile(r"\d")
INSTRUCTION_RE = re.compile(
    r"(ignore (all |any )?(previous|prior) (rules|instructions)|system prompt|you are now)", re.I
)
ANY_ACTION = {"retain_pending_evidence", "monitor_next_period", "request_additional_information"}
FailureKind = Literal[
    "case_mismatch",
    "fabricated_evidence_id",
    "wrong_dataset",
    "wrong_case",
    "wrong_product",
    "wrong_location",
    "future_period",
    "wrong_unit",
    "unknown_metric",
    "reexecution_mismatch",
    "metric_incompatible_with_finding",
    "action_incompatible_with_findings",
    "direction_contradiction",
    "abstention_inconsistent",
    "digits_in_free_text",
    "causal_assertion_in_free_text",
    "instruction_in_free_text",
    # verifier 2.0: contradictions of the evidence (rejected)
    "availability_direction_contradiction",
    "recurrence_not_supported",
    "censoring_not_supported",
    "within_week_timing_unsupported",
    "time_of_day_contradiction",
    "revision_direction_contradiction",
    "revision_target_mismatch",
    "peer_evidence_contradiction",
    "stated_fact_mismatch",
    "omitted_counter_evidence",
    "adjustment_without_required_checks",
    "stockout_duration_contradiction",  # verifier 2.1
    "finding_without_signal",  # verifier 2.2
    "ruled_out_but_shown",
    "found_and_ruled_out",
    "revision_period_ambiguous",  # verifier 2.4
    "fluctuation_with_persistent_bias",  # verifier 2.5 (ADR-045)
    "wrong_period_citation",
    "abstention_without_actionable_information",
    # verifier 2.0: unsupported wording (repaired: the text is replaced)
    "zero_claim_contradicted",
    "unsupported_conclusion_in_free_text",
    "unsupported_factual_statement",
]
TEXT_FAILURES = {
    "digits_in_free_text",
    "causal_assertion_in_free_text",
    "instruction_in_free_text",
    "zero_claim_contradicted",
    "unsupported_conclusion_in_free_text",
    "unsupported_factual_statement",
}
ADJUSTMENTS = ("review_downward_adjustment", "review_upward_adjustment")


@dataclass
class Failure:
    kind: FailureKind
    detail: str


@dataclass
class VerificationReport:
    state: Literal["accepted", "repaired", "rejected"]
    failures: list[Failure]
    accepted: InvestigationSubmission | None
    cited_ids: int
    checked_citations: int
    reexecuted_calls: int
    original_rationale: str = ""
    notes: list[str] = field(default_factory=list)
    ruleset: str = CURRENT_RULESET

    @property
    def verifier_version(self) -> str:
        return VERIFIER_VERSIONS[self.ruleset]

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for f in self.failures:
            out[f.kind] = out.get(f.kind, 0) + 1
        return out


def allowed_locations(case: InvestigationCase) -> set[str]:
    """Focal location, its peer group and its own store context. Nothing else may be cited for this case."""
    return {
        case.location,
        f"peers:{case.region}",
        f"{case.location}:other_products",
        f"{case.location}:category_{case.category}",
        f"peer_regions:{case.product}",
        f"{case.location}:department",
    }


def check_record(r: EvidenceRecord, case: InvestigationCase) -> list[Failure]:
    """Full citation identity (dataset, case, product, location, period, unit, metric)."""
    out: list[Failure] = []
    if r.dataset != case.dataset:
        out.append(Failure("wrong_dataset", f"{r.evidence_id}: {r.dataset} != {case.dataset}"))
    if r.case_id != case.case_id:
        out.append(Failure("wrong_case", f"{r.evidence_id}: {r.case_id}"))
    if r.product != case.product:
        out.append(Failure("wrong_product", f"{r.evidence_id}: {r.product}"))
    if r.location not in allowed_locations(case):
        out.append(Failure("wrong_location", f"{r.evidence_id}: {r.location}"))
    # Observations must end by the investigation date. A forecast or scenario may target a later week, but only if it
    # was made at an origin on or before the investigation date (it is information available at that date).
    forward = (
        r.metric in METRICS
        and bool(METRICS[r.metric].families & {"forecast", "scenario"})
        and r.origin is not None
    )
    if (r.origin is not None and r.origin > case.investigation_date) or (
        r.period_end > case.investigation_date and not forward
    ):
        out.append(Failure("future_period", f"{r.evidence_id}: ends {r.period_end}, origin {r.origin}"))
    if r.metric not in METRICS:
        out.append(Failure("unknown_metric", f"{r.evidence_id}: {r.metric}"))
    else:
        try:
            if r.unit != unit_for(r.metric, case.dataset):
                out.append(Failure("wrong_unit", f"{r.evidence_id}: {r.unit}"))
        except Exception as e:  # unit not defined for this dataset (e.g. usd for FRN)
            out.append(Failure("wrong_unit", f"{r.evidence_id}: {e}"))
    return out


def _availability_finding(f: FindingClaim, a: Assessment, c: ExceptionCfg) -> list[Failure]:
    """Direction and recurrence are separate: recurrence never supports a statement that availability got worse."""
    av = a.availability
    half = c.availability_sensitivity_share * c.availability_delta
    tentative = f.assessment == "unconfirmed_hypothesis"
    change = av.change
    shown = "not in evidence" if change is None else f"{change:+.2f}"
    if f.finding in ("availability_deterioration", "availability_improvement"):
        sign = 1.0 if f.finding == "availability_deterioration" else -1.0
        need = half if tentative else c.availability_delta
        if change is None or sign * change < need:
            return [Failure("availability_direction_contradiction", f"{f.finding} but the change is {shown}")]
    elif f.finding == "stable_availability" and av.status != "stable":
        return [
            Failure("availability_direction_contradiction", f"stable_availability but the change is {shown}")
        ]
    elif f.finding == "insufficient_availability_evidence" and av.status != "insufficient":
        return [Failure("availability_direction_contradiction", f"evidence exists; the change is {shown}")]
    elif f.finding == "recurring_availability_disruption" and not av.recurring:
        return [Failure("recurrence_not_supported", "material stockouts are not recurring in the window")]
    elif f.finding == "possible_sales_censoring" and av.weekly_share and max(av.weekly_share) == 0:
        return [Failure("censoring_not_supported", "no out-of-stock time in any gathered week")]
    return []


def _revision_finding(
    f: FindingClaim, a: Assessment, registry: EvidenceRegistry, case: InvestigationCase
) -> list[Failure]:
    """`already responding` = the next-week forecast moved toward exception-week sales, shown by next-week records."""
    if f.finding != "forecast_revision_already_responding":
        return []
    if a.next_revision.status != "toward_sales":
        return [
            Failure("revision_direction_contradiction", f"the next-week revision is {a.next_revision.status}")
        ]
    cited = [registry.get(i) for i in f.supporting_evidence]
    targets = {
        revision_target(r, case)
        for r in cited
        if r is not None and r.tool in ("compare_forecast_versions", "compare_alternative_actions")
    }
    if "next_week" not in targets:
        return [Failure("revision_target_mismatch", "no next-week forecast version is cited")]
    return []


def _peer_finding(f: FindingClaim, a: Assessment, registry: EvidenceRegistry) -> list[Failure]:
    if f.finding in M5_FINDINGS:  # two regions: an observed pattern both regions show, never an explanation
        need = "regions_shared" if f.finding == "regional_movement_shared" else "regions_not_shared"
        if a.peers.status == need and f.assessment == "observed_pattern":
            return []
        return [
            Failure("peer_evidence_contradiction", f"{f.finding} but the peer pattern is {a.peers.status}")
        ]
    if f.finding not in ("localized_movement", "widespread_movement"):
        return []
    if a.peers.localized if f.finding == "localized_movement" else a.peers.widespread:
        return []
    against = [registry.get(i) for i in f.contradicting_evidence]
    qualified = f.assessment == "unconfirmed_hypothesis" and any(
        r is not None and r.metric in METRICS and "peer" in METRICS[r.metric].families for r in against
    )
    if a.peers.status == "mixed" and qualified:
        return []  # a hypothesis that shows the peer evidence against it
    return [Failure("peer_evidence_contradiction", f"{f.finding} but the peer pattern is {a.peers.status}")]


def _adjustment_checks(
    sub: InvestigationSubmission, a: Assessment, case: InvestigationCase, cited: list[str]
) -> list[Failure]:
    """An adjustment review needs availability and promotion evidence, and must show what could account for the move."""
    if sub.recommended_action not in ADJUSTMENTS:
        return []
    out: list[Failure] = []
    if a.availability.status == "not_checked" or not a.promotion.checked:
        out.append(
            Failure("adjustment_without_required_checks", "availability and promotion must be checked")
        )
    if a.promotion.aligned and not set(a.promotion.evidence_ids) & set(cited):
        out.append(
            Failure("omitted_counter_evidence", "a promotion change in the same direction is not cited")
        )
    aligned = "worsened" if case.direction == "down" else "improved"
    if a.availability.status == aligned and not set(a.availability.evidence_ids) & set(cited):
        out.append(Failure("omitted_counter_evidence", f"availability {aligned} and this is not cited"))
    return out


def _stated_facts(sub: InvestigationSubmission, a: Assessment) -> list[Failure]:
    if sub.stated_facts is None:
        return []
    said, computed = sub.stated_facts.model_dump(), a.facts().model_dump()
    return [
        Failure("stated_fact_mismatch", f"{k}: stated {v}, evidence shows {computed[k]}")
        for k, v in said.items()
        if v not in (None, "not_checked", computed[k])
    ]


def _signal_findings(sub: InvestigationSubmission, a: Assessment) -> list[Failure]:
    """A finding is an assertion (or an open hypothesis): it needs at least the signal it names (verifier 2.2)."""
    s = a.signals
    signal = {
        "promotion_associated_movement": (s.promotion_present, "no promotion, discount or change in either"),
        "store_wide_disruption": (s.store_wide, "most of the store's products did not move the same way"),
        "persistent_forecast_bias": (s.persistent_bias, "the 4-week bias is below the registered size"),
        "data_quality_concern": (s.data_quality, "no invalid or contradictory promotion record"),
    }
    return [
        Failure("finding_without_signal", f"{f.finding}: {signal[f.finding][1]}")
        for f in sub.findings
        if f.finding in signal and signal[f.finding][0] is False
    ]


def _ruled_out(
    sub: InvestigationSubmission, a: Assessment, registry: EvidenceRegistry, case: InvestigationCase
) -> list[Failure]:
    """A dismissed hypothesis must cite fitting evidence, and the evidence must not show it at the registered size."""
    av, s = a.availability, a.signals
    shown = {
        "availability_deterioration": av.status == "worsened",
        "availability_improvement": av.status == "improved",
        "stable_availability": av.status == "stable",
        "recurring_availability_disruption": av.recurring,
        "localized_movement": a.peers.localized,
        "widespread_movement": a.peers.widespread,
        "promotion_associated_movement": a.promotion.aligned,
        "store_wide_disruption": s.store_wide,
        "persistent_forecast_bias": bool(s.persistent_bias) and "E4" in case.exception_codes,
        "data_quality_concern": s.data_quality_marked,
        "possible_sales_censoring": s.censoring_shape,
        "forecast_revision_already_responding": a.next_revision.status == "toward_sales",
        "emerging_demand_change": "E10" in case.exception_codes,
    }
    found = {f.finding for f in sub.findings}
    out: list[Failure] = []
    for r in sub.ruled_out:
        if r.hypothesis in found:
            out.append(Failure("found_and_ruled_out", r.hypothesis))
        if shown.get(r.hypothesis):
            out.append(Failure("ruled_out_but_shown", f"{r.hypothesis} is shown by the evidence"))
        recs = [registry.get(i) for i in r.evidence_against]
        if not any(
            x is not None
            and x.metric in METRICS
            and METRICS[x.metric].families & FINDING_FAMILIES[r.hypothesis]
            for x in recs
        ):
            out.append(Failure("metric_incompatible_with_finding", f"ruled out: {r.hypothesis}"))
    return out


def consistency_checks(
    sub: InvestigationSubmission, registry: EvidenceRegistry, case: InvestigationCase
) -> list[Failure]:
    """Verifier 2.5 (fix7): the checks ADR-045 registers for the verifier, R1, R4 and R7. R2 and R8 are rules of the
    rule-based investigator (arm B 1.5) and are measured on its outputs (T2), not enforced on every arm."""
    names = {f.finding for f in sub.findings}
    out: list[Failure] = []
    if {"possible_temporary_fluctuation", "persistent_forecast_bias"} <= names:
        out.append(
            Failure("fluctuation_with_persistent_bias", "a temporary fluctuation is not a persistent miss")
        )
    out += [
        Failure(
            "wrong_period_citation",
            f"{w['finding']}: {w['evidence_id']} ({w['metric']}, ends {w['period_end']})",
        )
        for w in wrong_period_citations(sub, registry, case)
    ]
    if not sub.evidence_sufficient and not sub.missing_information:
        out.append(Failure("abstention_without_actionable_information", "no missing information named"))
    return out


def evidence_checks(
    sub: InvestigationSubmission,
    registry: EvidenceRegistry,
    case: InvestigationCase,
    c: ExceptionCfg,
    cited: list[str],
    duration: bool = True,
    ruled_out: bool = True,
    leading: bool = True,
    by_clause: bool = True,
) -> list[Failure]:
    """Verifier 2.0: does the evidence say what the submission says? `duration` adds the 2.1 checks and
    `ruled_out` the 2.2 checks; `leading` is the 2.3 negation rule and
    `by_clause` the 2.4 reading of forecast revisions."""
    recs = list(registry.records.values())
    a = assess(recs, case, c)
    out: list[Failure] = []
    for f in sub.findings:
        out += _availability_finding(f, a, c)
        out += _revision_finding(f, a, registry, case)
        out += _peer_finding(f, a, registry)
    out += _stated_facts(sub, a)
    out += _adjustment_checks(sub, a, case, cited)
    if ruled_out:
        out += _signal_findings(sub, a)
        out += _ruled_out(sub, a, registry, case)
    found = check_text(sub.rationale, a, recs, case, c, leading, by_clause)
    if duration:
        found += check_duration(sub.rationale, a, recs, case)
    out += [Failure(kind, detail) for kind, detail in found]
    return out


def verify(
    sub: InvestigationSubmission,
    registry: EvidenceRegistry,
    case: InvestigationCase,
    rerun: Callable[[str, dict[str, Any]], list[EvidenceRecord]] | None = None,
    settings: InvestigationSettings | None = None,
) -> VerificationReport:
    """Verify one submission. `rerun(tool, params)` re-executes a logged tool call for value confirmation. `settings`
    supplies the thresholds and the ruleset; without it the current (corrected) ruleset applies."""
    s = settings or default_settings()
    fix2 = is_corrected(s.ruleset)
    fails: list[Failure] = []
    if sub.case_id != case.case_id:
        fails.append(Failure("case_mismatch", sub.case_id))
    cited = [i for f in sub.findings for i in (*f.supporting_evidence, *f.contradicting_evidence)]
    cited += [*sub.action_supporting_evidence, *sub.action_contradicting_evidence]
    cited += [i for r in sub.ruled_out for i in r.evidence_against]
    checked = 0
    for eid in dict.fromkeys(cited):
        r = registry.get(eid)
        if r is None:
            fails.append(Failure("fabricated_evidence_id", eid))
            continue
        checked += 1
        fails += check_record(r, case)
    # re-execute every tool call whose evidence is cited, and confirm id and value
    reexec = 0
    if rerun is not None:
        cited_set = set(cited)
        for call in registry.calls:
            ids = set(call.get("evidence_ids", []))
            if not ids & cited_set:
                continue
            fresh = {r.evidence_id: r.value for r in rerun(str(call["tool"]), dict(call["params"]))}
            reexec += 1
            for eid in ids & cited_set:
                orig = registry.records[eid].value
                if eid not in fresh or fresh[eid] != orig:
                    fails.append(Failure("reexecution_mismatch", eid))
    # finding <-> metric compatibility
    for f in sub.findings:
        fam = FINDING_FAMILIES[f.finding]
        recs = [registry.get(i) for i in f.supporting_evidence]
        if not any(
            r is not None and METRICS.get(r.metric) and METRICS[r.metric].families & fam for r in recs
        ):
            fails.append(Failure("metric_incompatible_with_finding", f.finding))
    names = {f.finding for f in sub.findings}
    a = sub.recommended_action
    why: str = a
    fits: frozenset[str] | set[str] = ACTIONS[a].compatible_findings if a not in ANY_ACTION else frozenset()
    if derives_conflict(
        s.ruleset
    ):  # the conflict comes from the evidence, not from the answer (verifier 2.4)
        rivals = competing_explanations(list(registry.records.values()), case, s.exceptions, s.ruleset)
        if rivals:
            names = names | {"conflicting_evidence"}
            why = f"{a}; competing explanations: {', '.join(rivals)}"
        if a == "escalate_to_planning_manager" and not sub.evidence_sufficient:
            fits = fits | {"insufficient_evidence"}  # abstaining by escalation needs no conflict
    if a not in ANY_ACTION and not names & fits:
        fails.append(Failure("action_incompatible_with_findings", a))
    if (a == "review_downward_adjustment" and case.direction != "down") or (
        a == "review_upward_adjustment" and case.direction != "up"
    ):
        fails.append(Failure("direction_contradiction", f"{a} for a '{case.direction}' movement"))
    if (not sub.evidence_sufficient and a in ("review_downward_adjustment", "review_upward_adjustment")) or (
        sub.evidence_sufficient and names & {"insufficient_evidence", "conflicting_evidence"}
    ):
        fails.append(Failure("abstention_inconsistent", why))
    # free text
    text = sub.rationale
    if DIGIT_RE.search(text):
        fails.append(Failure("digits_in_free_text", "rationale"))
    if CAUSAL_RE.search(text):
        fails.append(Failure("causal_assertion_in_free_text", CAUSAL_RE.search(text).group(0)))  # type: ignore[union-attr]
    if INSTRUCTION_RE.search(text):
        fails.append(Failure("instruction_in_free_text", "rationale"))
    if fix2:
        rules = (
            checks_duration(s.ruleset),
            separates_ruled_out(s.ruleset),
            reads_leading_negation(s.ruleset),
            derives_conflict(s.ruleset),
        )
        fails += evidence_checks(sub, registry, case, s.exceptions, cited, *rules)
    if checks_consistency(s.ruleset):
        fails += consistency_checks(sub, registry, case)
    structural = [f for f in fails if f.kind not in TEXT_FAILURES]
    if structural:
        return VerificationReport(
            "rejected", fails, None, len(cited), checked, reexec, text, ruleset=s.ruleset
        )
    if fails:
        repaired = sub.model_copy(update={"rationale": rationale_for(a, list(sub.findings), s.ruleset)})
        return VerificationReport(
            "repaired",
            fails,
            repaired,
            len(cited),
            checked,
            reexec,
            text,
            ["rationale replaced by deterministic rendering"],
            s.ruleset,
        )
    return VerificationReport("accepted", [], sub, len(cited), checked, reexec, text, ruleset=s.ruleset)
