"""Deterministic investigation arms (eval plan v2.5 section 15.3).

- Arm A (rules): exception codes -> findings -> action through the fixed catalogue; a minimal fixed tool set.
- Arm B (strong deterministic investigation): every tool in a fixed order plus statistical checks (noise band,
  decline-before-availability timing, forecast-version movement, sell-out censoring, peer / store / promotion checks,
  discount validity), contradiction listing and abstention.

Both return an InvestigationSubmission citing only registered evidence ids, so they pass the same verification and
render the same decision card as the AI arms.

fix2 (arm A 1.1, arm B 1.2): recurrence (E6) is its own finding and never means "worse now"; improvement is listed as
counter-evidence; a revision "already responding" must move the next-week forecast toward sales. The historical
versions still run under the `fix1` ruleset so recorded results replay.

fix3 (arm A 1.2, arm B 1.3): the typed stockout-duration statement, and on M5 the two-region peer rule. FRN findings and
actions are those of fix2.

fix6 (arm A 1.3, arm B 1.4): both take conflicting evidence from the shared rule in assessments.py. Arm B is unchanged by
it; arm A keeps its findings and action but no longer calls such evidence sufficient.

fix7 (arm B 1.5; arm A unchanged at 1.3; ADR-045): temporary fluctuation is never asserted together with the persistent
bias condition (R1) or from a test that cannot fail (R2: a downward miss against a band of 100% or more); no change-type
action rests on observed patterns alone (R8); an insufficient result names what would settle it, starting with next week's
sales (R7); the bias is cited with its value in units (R9).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from mfa.investigation.assessments import Assessment, assess, competing_explanations
from mfa.investigation.evidence import (
    ACTIONS,
    M5_FINDINGS,
    EvidenceRecord,
    FindingClaim,
    InvestigationSubmission,
)
from mfa.investigation.rulesets import (
    ARM_VERSIONS,
    CURRENT_RULESET,
    checks_consistency,
    checks_duration,
    derives_conflict,
    is_corrected,
)
from mfa.investigation.tools import ToolContext, ToolSpec, corrected, run_tool

ARM_A_VERSION = ARM_VERSIONS[CURRENT_RULESET]["A"]
ARM_B_VERSION = ARM_VERSIONS[CURRENT_RULESET]["B"]
FULL_SEQUENCE: tuple[tuple[str, dict[str, Any]], ...] = (
    ("get_sales_history", {"weeks_back": 6}),
    ("get_forecast_history", {"weeks_back": 6}),
    ("compare_forecast_versions", {"target": "exception_week"}),
    ("compare_forecast_versions", {"target": "next_week"}),
    ("check_availability", {"weeks_back": 8}),
    ("compare_peer_stores", {}),
    ("check_store_performance", {}),
    ("check_category_performance", {}),
    ("check_promotion_history", {"weeks_back": 6}),
    ("check_calendar_effects", {}),
    ("compare_alternative_actions", {}),
)
RULES_SEQUENCE = FULL_SEQUENCE[:2] + FULL_SEQUENCE[4:6] + FULL_SEQUENCE[8:9]


@dataclass
class Evidence:
    """Lookup over the records an arm gathered (focal week first)."""

    records: list[EvidenceRecord]
    week_end: str

    def get(
        self, metric: str, *, tool: str | None = None, target: str | None = None, last: bool = True
    ) -> EvidenceRecord | None:
        hits = [
            r
            for r in self.records
            if r.metric == metric
            and (tool is None or r.tool == tool)
            and (target is None or (r.target_period or "").startswith(target))
        ]
        if not hits:
            return None
        focal = [r for r in hits if r.period_end == self.week_end]
        pool = focal or hits
        return pool[-1] if last else pool[0]

    def val(self, metric: str, **kw: Any) -> float | None:
        r = self.get(metric, **kw)
        return None if r is None else r.value

    def ids(self, *metrics: str, **kw: Any) -> list[str]:
        out = []
        for m in metrics:
            r = self.get(m, **kw)
            if r is not None:
                out.append(r.evidence_id)
        return out


def gather(
    ctx: ToolContext, tools: dict[str, ToolSpec], sequence: tuple[tuple[str, dict[str, Any]], ...]
) -> Evidence:
    """Run a fixed tool sequence for the case; tool errors are kept in the registry log, never hidden."""
    c = ctx.case
    bound = {"product": c.product, "location": c.location, "investigation_date": c.investigation_date}
    recs: list[EvidenceRecord] = []
    for name, extra in sequence:
        if name not in tools:  # e.g. store / category context does not exist in M5 (state level)
            ctx.registry.calls.append(
                {"tool": name, "params": extra, "error": "not available for this dataset"}
            )
            continue
        res = run_tool(ctx, tools, name, {**bound, **extra})
        if res["status"] == "ok":
            recs += [ctx.registry.records[e["evidence_id"]] for e in res["evidence"]]
        else:
            ctx.registry.calls.append({"tool": name, "params": extra, "error": res["error"]})
    return Evidence(recs, c.period_end)


def _missing(findings: list[str], dataset: str, first: tuple[str, ...] = ()) -> list[str]:
    """`first`: case-specific items placed ahead of the rest (fix7, R3 and R7), so the cap of 6 never drops them."""
    out: list[str] = list(first)
    f = set(findings)
    if f & {
        "availability_deterioration",
        "possible_sales_censoring",
        "recurring_availability_disruption",
    }:
        out += ["on_hand_inventory", "supplier_or_delivery_status", "true_unconstrained_demand"]
    if f & {"localized_movement", "store_wide_disruption"}:
        out += ["store_events_or_closures", "product_quality_or_listing_changes"]
    if f & {"promotion_associated_movement", "data_quality_concern"}:
        out.append("promotion_mechanics_and_plans")
    if f & {"widespread_movement", "emerging_demand_change", "persistent_forecast_bias"}:
        out.append("competitor_activity")
    if dataset == "FRN":
        out += ["price_information", "longer_history_for_seasonality"]
    else:  # M5 has no inventory records and no real planner overrides
        out += ["on_hand_inventory", "planner_override_history"]
    return list(dict.fromkeys(out))[:6]


_ACTION_TEXT = {
    "retain_pending_evidence": "The movement does not yet justify a change; keep the current forecast and look again next week.",
    "review_downward_adjustment": "Sales stayed below forecast in a pattern that a planner should review before the next demand review.",
    "review_upward_adjustment": "Sales stayed above forecast in a pattern that a planner should review before the next demand review.",
    "investigate_availability": "Recorded availability worsened in the same period; supply should confirm stock before any demand change.",
    "request_local_store_investigation": "Comparable stores did not move the same way; the store should check local conditions.",
    "review_regional_demand_assumptions": "Most comparable stores moved the same way; the regional assumption should be reviewed.",
    "review_promotional_assumptions": "Recorded promotion activity changed in the same period; promotion assumptions should be checked.",
    "escalate_data_quality": "Discount values in this period are invalid or contradictory and should be checked by the data owner.",
    "monitor_next_period": "The evidence is thin; watch the next week before acting.",
    "escalate_to_planning_manager": "The evidence points in different directions and needs a planning manager decision.",
    "request_additional_information": "The evidence points in different directions; more information is needed before acting.",
}


_CONFIRM_STOCK = "supply should confirm stock before any demand change."


def _action_text(action: str, names: set[str]) -> str:
    """fix2: the sentence follows the findings, so it never says availability worsened when only recurrence is shown."""
    if action == "investigate_availability":
        if "availability_deterioration" in names:
            return f"Recorded availability worsened in the same period; {_CONFIRM_STOCK}"
        if "recurring_availability_disruption" in names:
            now = (
                "although availability improved in the exception week"
                if "availability_improvement" in names
                else "without a clear worsening in the exception week"
            )
            return f"Stockouts recur over recent weeks {now}; {_CONFIRM_STOCK}"
        return f"The stockout pattern may be limiting recorded sales; {_CONFIRM_STOCK}"
    if action == "request_local_store_investigation" and "localized_movement" not in names:
        return (
            "Many other products in this store moved the same way; the store should check local conditions."
        )
    return _ACTION_TEXT[action]


def rationale_for(action: str, findings: list[FindingClaim], ruleset: str = CURRENT_RULESET) -> str:
    """Deterministic plain-language rationale (no digits, no causal claims)."""
    names = ", ".join(f.finding.replace("_", " ") for f in findings) or "no explanatory finding"
    text = (
        _action_text(action, {f.finding for f in findings}) if is_corrected(ruleset) else _ACTION_TEXT[action]
    )
    return f"Findings considered: {names}. {text}"[:500]


def _uncited_counter_evidence(a: Assessment, down: bool, cited: list[str]) -> list[str]:
    """Registered-size promotion or availability changes that could account for the movement and are not cited yet."""
    out: list[str] = []
    if a.promotion.aligned and not set(a.promotion.evidence_ids) & set(cited):
        out += a.promotion.evidence_ids
    if a.availability.status == ("worsened" if down else "improved") and not set(
        a.availability.evidence_ids
    ) & set(cited):
        out += a.availability.evidence_ids[:1]
    return out


# Steps that claim something about demand, supply, stores or promotions (R8). Abstaining steps (retain, monitor, request
# information, escalate a conflict) claim nothing, and a data-quality escalation acts on the record error itself.
CLAIMING_ACTIONS = frozenset(
    {
        "review_downward_adjustment",
        "review_upward_adjustment",
        "investigate_availability",
        "request_local_store_investigation",
        "review_regional_demand_assumptions",
        "review_promotional_assumptions",
    }
)
# Observed patterns that are themselves direct evidence for a step: recorded material stockouts in several weeks support a
# supply check (business scenario 4). Any other observed pattern (for example the two M5 regions) supports no step alone.
DIRECT_PATTERNS: dict[str, frozenset[str]] = {
    "investigate_availability": frozenset({"recurring_availability_disruption"}),
}


def unsupported_action(action: str, findings: list[FindingClaim]) -> bool:
    """R8 (fix7): a claiming step whose compatible findings are all observed patterns, none of them direct evidence."""
    if action not in CLAIMING_ACTIONS:
        return False
    basis = [f for f in findings if f.finding in ACTIONS[action].compatible_findings]
    direct = DIRECT_PATTERNS.get(action, frozenset())
    return bool(basis) and all(f.assessment == "observed_pattern" and f.finding not in direct for f in basis)


def fluctuation_test_informative(band: float | None, direction: str) -> bool:
    """R2 (fix7): a downward miss is never below -100%, so against a band of 100% or more the test cannot fail."""
    return band is not None and not (direction == "down" and band >= 1.0)


def arm_a(ctx: ToolContext, tools: dict[str, ToolSpec]) -> InvestigationSubmission:
    """Rules only: exception codes map to findings and one action. No statistical checks, no contradiction search."""
    ev = gather(ctx, tools, RULES_SEQUENCE)
    codes = set(ctx.case.exception_codes)
    down = ctx.case.direction == "down"
    fix2 = corrected(ctx)
    facts = assess(ev.records, ctx.case, ctx.settings.exceptions)
    F: list[FindingClaim] = []

    def add(name: str, assessment: str, sup: list[str], con: list[str] | None = None) -> None:
        if sup:
            F.append(
                FindingClaim(
                    finding=name,
                    assessment=assessment,
                    supporting_evidence=sup,
                    contradicting_evidence=con or [],
                )
            )

    if "E5" in codes:
        add(
            "availability_deterioration",
            "plausible_explanation" if "E1" in codes else "observed_pattern",
            ev.ids("oos_share_change", "oos_share"),
        )
    improved = facts.availability.status == "improved"
    if "E6" in codes:
        add(
            "recurring_availability_disruption" if fix2 else "availability_deterioration",
            "observed_pattern",
            ev.ids("weeks_with_material_stockout", "material_stockout_days"),
            ev.ids("oos_share_change") if fix2 and improved else None,
        )
        if fix2 and improved:
            add("availability_improvement", "observed_pattern", ev.ids("oos_share_change", "oos_share"))
    if "E7" in codes:
        add("localized_movement", "observed_pattern", ev.ids("peer_median_ratio", "peer_count"))
    if "E8" in codes:
        add("widespread_movement", "observed_pattern", ev.ids("peer_share_same_direction", "peer_count"))
    if "E9" in codes:
        add(
            "promotion_associated_movement",
            "observed_pattern",
            ev.ids("discount_depth_change", "activity_share_change"),
        )
    if "E4" in codes:
        add("persistent_forecast_bias", "observed_pattern", ev.ids("forecast_bias_4wk"))
    if "E10" in codes:
        add(
            "emerging_demand_change",
            "observed_pattern",
            ev.ids("sales_ratio_to_baseline", "forecast_pct_error"),
        )
    if "E11" in codes:
        add(
            "conflicting_evidence",
            "observed_pattern",
            ev.ids("oos_share_change", "discount_depth_change", "peer_share_same_direction"),
        )
    if "E12" in codes:
        add("insufficient_evidence", "observed_pattern", ev.ids("peer_count", "baseline_weeks_available"))
    # de-duplicate finding names (keep first)
    seen: set[str] = set()
    F = [f for f in F if not (f.finding in seen or seen.add(f.finding))]  # type: ignore[func-returns-value]
    if "E11" in codes:
        action = "request_additional_information"
    elif "E12" in codes:
        action = "monitor_next_period"
    elif ("E5" in codes and "E1" in codes) or "E6" in codes:
        action = "investigate_availability"
    elif "E8" in codes:
        action = "review_regional_demand_assumptions"
    elif "E7" in codes:
        action = "request_local_store_investigation"
    elif "E9" in codes:
        action = "review_promotional_assumptions"
    elif codes & {"E4", "E10"}:
        action = "review_downward_adjustment" if down else "review_upward_adjustment"
    else:
        action = "monitor_next_period"
    support = [i for f in F for i in f.supporting_evidence][:8] or ev.ids(
        "sales_ratio_to_baseline", "forecast_pct_error"
    )
    sufficient = bool(F) and not (codes & {"E11", "E12"})
    if derives_conflict(ctx.settings.ruleset) and competing_explanations(
        ev.records, ctx.case, ctx.settings.exceptions, ctx.settings.ruleset
    ):
        sufficient = False
        if action in ("review_downward_adjustment", "review_upward_adjustment"):
            action = "monitor_next_period"
    against: list[str] = []
    if fix2 and action in ("review_downward_adjustment", "review_upward_adjustment"):
        against = _uncited_counter_evidence(facts, down, support)[:8]
    return InvestigationSubmission(
        case_id=ctx.case.case_id,
        findings=F[:6],
        evidence_sufficient=sufficient,
        recommended_action=action,
        action_supporting_evidence=support,
        action_contradicting_evidence=against,
        missing_information=_missing([f.finding for f in F], ctx.case.dataset),
        rationale=rationale_for(action, F[:6], ctx.settings.ruleset),
        stated_facts=facts.facts() if fix2 else None,
    )


def arm_b(ctx: ToolContext, tools: dict[str, ToolSpec]) -> InvestigationSubmission:
    """Strong deterministic investigation: all tools, statistical checks, counter-evidence and abstention."""
    s = ctx.settings.exceptions
    ev = gather(ctx, tools, FULL_SEQUENCE)
    c = ctx.case
    down = c.direction == "down"
    codes = set(c.exception_codes)
    fix2 = corrected(ctx)
    facts = assess(ev.records, c, s)
    improved = fix2 and facts.availability.status == "improved"
    improvement_ids = ev.ids("oos_share_change", "oos_share") if improved else []
    F: dict[str, FindingClaim] = {}

    def put(name: str, assessment: str, sup: list[str], con: list[str] | None = None) -> None:
        if sup and name not in F:
            F[name] = FindingClaim(
                finding=name,
                assessment=assessment,
                supporting_evidence=sup[:8],
                contradicting_evidence=(con or [])[:8],
            )

    fix7 = checks_consistency(ctx.settings.ruleset)
    pct = ev.val("forecast_pct_error", tool="get_forecast_history")
    band = ev.val("noise_band_abs_pct_error")
    within_noise = pct is not None and band is not None and abs(pct) <= band
    bias_holds = "E4" in codes and ev.val("forecast_bias_4wk") is not None
    if fix7:  # R2: a downward miss is never below -100%, so a band of 100% or more cannot fail; R1: bias excludes it
        within_noise = within_noise and fluctuation_test_informative(band, c.direction) and not bias_holds
    if within_noise:
        put(
            "possible_temporary_fluctuation",
            "plausible_explanation",
            ev.ids("forecast_pct_error", "noise_band_abs_pct_error", tool="get_forecast_history"),
        )

    # availability, with the timing check (did sales fall before availability did?)
    d_oos = ev.val("oos_share_change")
    fd, fa = ev.val("first_decline_week"), ev.val("first_availability_drop_week")
    peer_med, peer_n = ev.val("peer_median_ratio"), ev.val("peer_count")
    peers_ok = peer_n is not None and peer_n >= s.peer_min and peer_med is not None
    avail_contra: list[str] = []
    if fd is not None and fa is not None and fd < fa:
        avail_contra += ev.ids("first_decline_week", "first_availability_drop_week")
    if peers_ok and down and peer_med is not None and peer_med <= 1 - s.move_threshold:
        avail_contra += ev.ids("peer_median_ratio")
    if down and facts.peers.status == "regions_shared":  # M5: both other regions fell as well
        avail_contra += ev.ids("peer_share_same_direction")
    if d_oos is not None and d_oos >= s.availability_delta:
        put(
            "availability_deterioration",
            "unconfirmed_hypothesis" if avail_contra else "plausible_explanation",
            ev.ids("oos_share_change", "oos_share", "material_stockout_days"),
            avail_contra,
        )
    elif d_oos is not None and down and d_oos >= s.availability_sensitivity_share * s.availability_delta:
        # sensitivity check: availability worsened, but below the exception threshold; shown, never decisive
        put("availability_deterioration", "unconfirmed_hypothesis", ev.ids("oos_share_change", "oos_share"))
    if "E6" in codes:
        put(
            "recurring_availability_disruption" if fix2 else "availability_deterioration",
            "observed_pattern",
            ev.ids("weeks_with_material_stockout", "material_stockout_days"),
            improvement_ids[:1],
        )
        if fix2 and facts.availability.status == "insufficient":
            put("insufficient_availability_evidence", "observed_pattern", ev.ids("oos_share"))
    if improved and ("E6" in codes or not down):
        put("availability_improvement", "observed_pattern", improvement_ids)
    sellout, late = ev.val("sellout_shape_days"), ev.val("late_stockout_days")
    if sellout is not None and late is not None and sellout >= 3 and late >= 3:
        put(
            "possible_sales_censoring",
            "plausible_explanation",
            ev.ids("sellout_shape_days", "late_stockout_days"),
            improvement_ids[:1],
        )

    # revision already responding (next week's latest vs previous version, same target)
    rev = ev.val("forecast_revision_pct", target=None)
    rev_rec = [r for r in ev.records if r.metric == "forecast_revision_pct"]
    rev_next = rev_rec[-1] if rev_rec else None
    if rev_next is not None and rev_next.value is not None and pct is not None and pct != 0:
        rev = rev_next.value
        responding = (rev < 0) == (pct < 0) and abs(rev) >= s.revision_response_share * abs(pct)
        if fix2:  # the next-week version must exist and must have moved toward exception-week sales
            responding = responding and facts.next_revision.status == "toward_sales"
        if responding:
            put(
                "forecast_revision_already_responding",
                "plausible_explanation",
                [rev_next.evidence_id, *ev.ids("forecast_pct_error", tool="get_forecast_history")],
            )

    # peers
    share_same = ev.val("peer_share_same_direction")
    regional = c.dataset == "M5" and checks_duration(ctx.settings.ruleset)
    if regional:  # limited corroboration at most; a missing comparison is not evidence and blocks nothing
        if facts.peers.status == "regions_shared":
            put(
                "regional_movement_shared",
                "observed_pattern",
                ev.ids("peer_share_same_direction", "peer_count"),
            )
        elif facts.peers.status == "regions_not_shared":
            put("regional_movement_not_shared", "observed_pattern", ev.ids("peer_share_held", "peer_count"))
    elif not peers_ok and c.direction != "flat":
        put("insufficient_evidence", "observed_pattern", ev.ids("peer_count"))
    elif peers_ok and peer_med is not None:
        local = peer_med > 1 - s.localized_peer_band if down else peer_med < 1 + s.localized_peer_band
        if fix2:
            local = facts.peers.localized
        if local and abs(pct or 0) >= s.move_threshold:
            put(
                "localized_movement",
                "plausible_explanation",
                ev.ids("peer_median_ratio", "peer_count"),
                ev.ids("store_share_same_direction")
                if (ev.val("store_share_same_direction") or 0) >= s.store_share
                else [],
            )
        if (
            share_same is not None
            and share_same >= s.widespread_share
            and (peer_n or 0) + 1 >= s.widespread_min_stores
        ):
            put(
                "widespread_movement",
                "plausible_explanation",
                ev.ids("peer_share_same_direction", "peer_median_ratio", "peer_count"),
            )
    st_n, st_share = ev.val("store_series_count"), ev.val("store_share_same_direction")
    if st_n is not None and st_share is not None and st_n >= s.store_min_series and st_share >= s.store_share:
        put(
            "store_wide_disruption",
            "plausible_explanation",
            ev.ids("store_share_same_direction", "store_series_count"),
        )

    # promotion and data quality
    dd, da = ev.val("discount_depth_change"), ev.val("activity_share_change")
    anom, dis = ev.val("anomalous_discount_days"), ev.val("promo_field_disagreement_days")
    promo_move = (dd is not None and abs(dd) >= s.promo_depth_delta) or (
        da is not None and abs(da) >= s.promo_activity_delta
    )
    if promo_move:
        signal = dd if dd is not None and abs(dd) >= s.promo_depth_delta else da
        consistent = signal is not None and ((signal > 0) == (not down))
        put(
            "promotion_associated_movement",
            "plausible_explanation" if consistent else "unconfirmed_hypothesis",
            ev.ids("discount_depth_change", "activity_share_change"),
            [] if consistent else ev.ids("discount_depth_change", "activity_share_change"),
        )
    if (anom or 0) >= 1 or (dis or 0) >= 4:
        put(
            "data_quality_concern",
            "observed_pattern",
            ev.ids("anomalous_discount_days", "promo_field_disagreement_days"),
        )

    bias = ev.val("forecast_bias_4wk")
    if "E4" in codes and bias is not None:
        bias_ids = (
            ev.ids("forecast_bias_4wk", "forecast_bias_4wk_units") if fix7 else ev.ids("forecast_bias_4wk")
        )
        put("persistent_forecast_bias", "plausible_explanation", bias_ids)
    if "E10" in codes:
        put(
            "emerging_demand_change",
            "plausible_explanation",
            ev.ids("sales_ratio_to_baseline", "forecast_pct_error", tool=None),
            improvement_ids[:1] if not down else [],
        )
    if "E12" in codes:
        put("insufficient_evidence", "observed_pattern", ev.ids("baseline_weeks_available", "peer_count"))

    if regional and not set(F) - set(M5_FINDINGS):  # nothing but the regions: still not enough to judge
        put("insufficient_evidence", "observed_pattern", ev.ids("sales_ratio_to_baseline", "peer_count"))

    explanatory = {
        "availability_deterioration",
        "promotion_associated_movement",
        "widespread_movement",
        "localized_movement",
        "store_wide_disruption",
    }
    plaus = [f for f in F.values() if f.finding in explanatory and f.assessment == "plausible_explanation"]
    conflict = len({f.finding for f in plaus}) >= 2 and not (
        {f.finding for f in plaus} <= {"widespread_movement", "promotion_associated_movement"}
    )
    if "localized_movement" in F and "widespread_movement" in F:
        conflict = True
    if derives_conflict(ctx.settings.ruleset):
        conflict = bool(competing_explanations(ev.records, c, s, ctx.settings.ruleset))
    if conflict:
        put("conflicting_evidence", "observed_pattern", [i for f in plaus for i in f.supporting_evidence][:8])

    names = set(F)
    contra_all = [i for f in F.values() for i in f.contradicting_evidence]
    if "data_quality_concern" in names and "promotion_associated_movement" in names and (anom or 0) >= 2:
        action = "escalate_data_quality"
    elif "conflicting_evidence" in names:
        action = (
            "escalate_to_planning_manager"
            if "store_wide_disruption" in names
            else "request_additional_information"
        )
    elif "insufficient_evidence" in names:
        action = "monitor_next_period"
    elif "forecast_revision_already_responding" in names or (within_noise and not plaus):
        action = "retain_pending_evidence"
    elif (
        "availability_deterioration" in names
        and F["availability_deterioration"].assessment != "unconfirmed_hypothesis"
    ) or "recurring_availability_disruption" in names:
        action = "investigate_availability"
    elif (
        "promotion_associated_movement" in names
        and F["promotion_associated_movement"].assessment == "plausible_explanation"
    ):
        action = "review_promotional_assumptions"
    elif "store_wide_disruption" in names:
        action = "request_local_store_investigation"
    elif "widespread_movement" in names:
        action = "review_regional_demand_assumptions"
    elif "localized_movement" in names:
        action = "request_local_store_investigation"
    elif "possible_sales_censoring" in names and down:
        action = "investigate_availability"
    elif "promotion_associated_movement" in names:
        action = "review_promotional_assumptions"
    elif names & {"availability_deterioration", "possible_sales_censoring"}:
        # v1.1: an unconfirmed availability or censoring hypothesis competes with a demand explanation, so supply is
        # checked before any demand adjustment is reviewed
        action = "investigate_availability"
    elif names & {"persistent_forecast_bias", "emerging_demand_change"} and not names & {
        "data_quality_concern"
    }:
        action = "review_downward_adjustment" if down else "review_upward_adjustment"
    else:
        action = "monitor_next_period"
    if fix2 and action in ("review_downward_adjustment", "review_upward_adjustment"):
        shown = [i for f in list(F.values())[:6] for i in (*f.supporting_evidence, *f.contradicting_evidence)]
        contra_all += _uncited_counter_evidence(facts, down, shown)
    findings = list(F.values())[:6]
    sufficient = bool(plaus) and not names & {"conflicting_evidence", "insufficient_evidence"}
    if action in ("review_downward_adjustment", "review_upward_adjustment"):
        # v1.1: an adjustment review is only recommended on sufficient evidence (it was rejected by verification as
        # abstention_inconsistent in 4 of 60 v1.0 outputs); a bias pattern alone with nothing against it suffices
        sufficient = not contra_all and not names & {"conflicting_evidence", "insufficient_evidence"}
        if not sufficient:
            action = "monitor_next_period"
    if fix7 and unsupported_action(
        action, findings
    ):  # R8: a change-type step needs more than observed patterns
        action, sufficient = "monitor_next_period", False
    first = (
        ("next_week_sales",) if fix7 and not sufficient else ()
    )  # R7: what would settle it, and who provides it
    support = [i for f in findings for i in f.supporting_evidence][:8] or ev.ids("sales_ratio_to_baseline")
    return InvestigationSubmission(
        case_id=c.case_id,
        findings=findings,
        evidence_sufficient=sufficient,
        recommended_action=action,
        action_supporting_evidence=support,
        action_contradicting_evidence=contra_all[:8],
        missing_information=_missing(list(names), c.dataset, first),
        rationale=rationale_for(action, findings, ctx.settings.ruleset),
        stated_facts=facts.facts() if fix2 else None,
    )
