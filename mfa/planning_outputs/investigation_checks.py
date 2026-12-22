"""Checks between an investigation and the exception card it explains (ADR-045, ruleset fix7). No model is called here.

- R3 `period_check`: which week was investigated and why; when it is not the card week, the trigger of a change-type step is
  re-evaluated at the card week with the registered exception rule (`tools_m5.m5_screen`). A trigger that no longer holds
  turns the result into monitoring with missing information (`downgrade`).
- R5 / R6 `card_consistency`: the card's screening cause against the investigation's findings. A conflict is shown as
  unresolved, the recommendation is not authoritative and no proposal is generated for the exception.
- Contract 1.2 status fields (R9, R10): bias in units with a low-base flag, evidence as-of dates, claim verification.

Every value comes from existing deterministic functions and the investigation's own evidence; an absent value means
"not computed", never a guess.
"""

from __future__ import annotations

from typing import Any, Literal

import duckdb

from mfa.investigation import arms
from mfa.investigation.assessments import assess
from mfa.investigation.evidence import InvestigationSubmission
from mfa.investigation.settings import InvestigationSettings
from mfa.investigation.tools import InvestigationCase
from mfa.investigation.tools_m5 import m5_screen
from mfa.investigation.verification import VerificationReport

ADJUST = ("review_downward_adjustment", "review_upward_adjustment")
# The registered exception code behind each change-type step (R3). Steps that claim nothing (retain, monitor, request
# information, escalate a conflict) have no trigger to re-check.
UNRESOLVED_PREFIX = (
    "UNRESOLVED: the exception card and the investigation disagree; recommendation not authoritative ("
)


def inner_status(text: object) -> str:
    """The investigation's own display status, without the ADR-045 R6 unresolved wrapper (1.1 meanings are kept)."""
    t = str(text or "")
    return t[len(UNRESOLVED_PREFIX) : -1] if t.startswith(UNRESOLVED_PREFIX) and t.endswith(")") else t


TRIGGERS: dict[str, str] = {
    "review_downward_adjustment": "E4",
    "review_upward_adjustment": "E4",
    "investigate_availability": "E5",
    "review_promotional_assumptions": "E9",
}
FLUCTUATION = "possible_temporary_fluctuation"
Cause = Literal["consistent", "conflicting", "not_assessed"]


def period_check(
    con: duckdb.DuckDBPyConnection,
    s: InvestigationSettings,
    case: InvestigationCase,
    card_week_idx: int,
    action: str,
) -> dict[str, Any]:
    """`investigated_period_reason` (R3). Reads the card week, which is never after the cycle's as-of week."""
    item, state = case.product, case.location.removeprefix("state_")
    same = case.week_idx == card_week_idx
    screen = m5_screen(con, s, (card_week_idx, card_week_idx))
    row = screen[(screen.item_id == item) & (screen.state_id == state)]
    r = None if row.empty else row.iloc[0]
    ratio = None
    if r is not None and r["f1"] == r["f1"] and r["f1"] > 0:
        ratio = float(r["units"]) / float(r["f1"])
    trigger = None if same else TRIGGERS.get(action)
    holds: bool | None = None
    if trigger is not None:
        holds = bool(r is not None and r[trigger])
        if holds and trigger == "E4" and r is not None:  # the one-way miss must still point the same way
            holds = (float(r["sf4"]) > float(r["sa4"])) == (case.direction == "down")
    return {
        "reason": "as_of_week_deviation" if same else "latest_deviation_in_lookback",
        "investigated_week": case.period_end,
        "card_week": None if r is None else str(r["week_end"])[:10],
        "card_week_sales_to_forecast": ratio,
        "trigger": trigger,
        "trigger_holds_at_card_week": holds,
    }


def downgrade(sub: InvestigationSubmission, case: InvestigationCase, ruleset: str) -> InvestigationSubmission:
    """R3: the trigger no longer holds at the card week. Same findings and evidence; insufficient; monitor next period;
    the first missing items say what would settle it."""
    names: list[str] = [f.finding for f in sub.findings]
    first = ("confirmation_in_current_week", "next_week_sales")
    return sub.model_copy(
        update={
            "evidence_sufficient": False,
            "recommended_action": "monitor_next_period",
            "missing_information": arms._missing(names, case.dataset, first),
            "rationale": arms.rationale_for("monitor_next_period", list(sub.findings), ruleset),
        }
    )


def card_consistency(
    card_cause: str | None, findings: dict[str, str], action: str, same_week: bool
) -> dict[str, Any] | None:
    """R5: the card's screening cause (rule table, not an established cause) against the investigation. Conflicts are
    checked first. Event and price causes are never assessed: the investigator has no test for them (D4)."""
    if card_cause is None:
        return None
    f = set(findings)
    cause: Cause = "not_assessed"
    if card_cause == "level_shift":
        if FLUCTUATION in f:
            cause = "conflicting"
        elif f & {"persistent_forecast_bias", "emerging_demand_change"}:
            cause = "consistent"
    elif card_cause == "stockout_censoring":
        if "availability_improvement" in f and "possible_sales_censoring" not in f:
            cause = "conflicting"
        elif f & {
            "availability_deterioration",
            "possible_sales_censoring",
            "recurring_availability_disruption",
        }:
            cause = "consistent"
    elif card_cause == "promo_missing_or_misforecast":
        cause = "consistent" if "promotion_associated_movement" in f else "not_assessed"
    elif card_cause == "data_error":
        cause = "consistent" if "data_quality_concern" in f else "not_assessed"
    elif card_cause == "noise_no_action":
        if action in ADJUST:
            cause = "conflicting"
        elif FLUCTUATION in f or action in ("retain_pending_evidence", "monitor_next_period"):
            cause = "consistent"
    return {
        "card_cause": card_cause,
        "card_cause_role": "screening_signal",
        "cause": cause,
        "period": "same_week" if same_week else "earlier_week",
        "unresolved": cause == "conflicting",
    }


def bias_status(case: InvestigationCase, records: list[Any], min_forecast_volume: float) -> dict[str, Any]:
    """R9 / D5: the 4-week bias as the investigation measured it, its value in units, and a display-only low-base flag
    (M5 sales over the 4 weeks below 4 x `min_forecast_volume`; D5 decided it for M5 units, so FreshRetailNet's normalized
    quantities get no flag). The ratio is never capped."""

    def last(metric: str) -> Any:
        hits = [r for r in records if r.metric == metric and r.period_end == case.period_end]
        return hits[-1] if hits else None

    ratio, units = last("forecast_bias_4wk"), last("forecast_bias_4wk_units")
    weeks = {
        r.period_end: r.value
        for r in records
        if r.metric == "weekly_sales" and r.role == "focal" and r.period_end <= case.period_end
    }
    recent = sorted(weeks)[-4:]
    sold = (
        round(float(sum(weeks[k] for k in recent)), 6)
        if len(recent) == 4 and all(weeks[k] is not None for k in recent)
        else None
    )
    if ratio is None or ratio.value is None:
        status = "not_assessed"
    elif "E4" in case.exception_codes:
        status = "persistent_over" if ratio.value > 0 else "persistent_under"
    else:
        status = "none"
    return {
        "status": status,
        "bias_ratio": None if ratio is None else ratio.value,
        "bias_units": None if units is None else units.value,
        "units_sold_4wk": sold,
        "low_base": None if sold is None or case.dataset != "M5" else sold < 4 * min_forecast_volume,
        "evidence_ids": [r.evidence_id for r in (ratio, units) if r is not None],
    }


def evidence_as_of(case: InvestigationCase, records: list[Any]) -> dict[str, Any]:
    observed = [r.period_end for r in records if r.origin is None]
    origins = [r.origin for r in records if r.origin is not None]
    return {
        "case_cutoff": case.investigation_date,
        "last_observation": max(observed) if observed else None,
        "latest_forecast_origin": max(origins) if origins else None,
    }


def claim_verification(sub: InvestigationSubmission, report: VerificationReport) -> dict[str, Any]:
    """Per finding of the displayed result: verified unless a failure of the report names it. A displayed result passed
    verification (accepted, or repaired free text), so findings are normally all verified."""
    by: dict[str, list[str]] = {}
    for fl in report.failures:
        for f in sub.findings:
            if f.finding in fl.detail:
                by.setdefault(f.finding, []).append(fl.kind)
    return {
        "verifier_version": report.verifier_version,
        "state": report.state,
        "text_repaired": report.state == "repaired",
        "findings": [
            {
                "finding": f.finding,
                "status": "rejected" if by.get(f.finding) else "verified",
                "failure_kinds": sorted(set(by.get(f.finding, []))),
            }
            for f in sub.findings
        ],
    }


def statuses(case: InvestigationCase, records: list[Any], s: InvestigationSettings) -> tuple[str, str]:
    """(peer_status, availability_status) as computed by `assessments` from the investigation's own evidence."""
    a = assess(records, case, s.exceptions)
    return a.peers.status, a.availability.status
