"""Evidence records with full identity (ADR-032), the fixed finding / action / missing-information catalogues, and the
investigation output schema shared by every arm.

The model never writes numbers: it cites evidence ids. Decision cards render numbers from these records.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Dataset = Literal["FRN", "M5"]
Role = Literal["focal", "comparison", "context"]
StatementClass = Literal["OBSERVED_FACT", "DERIVED_MEASURE"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


@dataclass(frozen=True)
class MetricSpec:
    """Registered metric: unit, statement class and the finding families it may support."""

    unit: str
    statement_class: StatementClass
    families: frozenset[str]
    description: str


_SALES = frozenset({"sales"})
_FCST = frozenset({"forecast"})
_AVAIL = frozenset({"availability"})
_PEER = frozenset({"peer"})
_STORE = frozenset({"store"})
_CAT = frozenset({"category"})
_PROMO = frozenset({"promotion"})
_CAL = frozenset({"calendar"})
_DQ = frozenset({"data_quality"})
_SCEN = frozenset({"scenario"})

METRICS: dict[str, MetricSpec] = {
    # sales history
    "weekly_sales": MetricSpec("normalized_units|units", "OBSERVED_FACT", _SALES, "Observed weekly sales"),
    "baseline_weekly_sales": MetricSpec(
        "normalized_units|units", "DERIVED_MEASURE", _SALES, "Mean weekly sales of the 4 prior weeks"
    ),
    "sales_ratio_to_baseline": MetricSpec("ratio", "DERIVED_MEASURE", _SALES, "Week sales / 4-week baseline"),
    "sales_change_vs_prior_week": MetricSpec("ratio", "DERIVED_MEASURE", _SALES, "Week sales / prior week"),
    "first_decline_week": MetricSpec(
        "week_index", "DERIVED_MEASURE", _SALES | _AVAIL, "First week of the window with ratio <= 0.70"
    ),
    # forecasts
    "forecast_lag1": MetricSpec(
        "normalized_units|units", "DERIVED_MEASURE", _FCST, "Latest eligible forecast"
    ),
    "forecast_lag2": MetricSpec(
        "normalized_units|units", "DERIVED_MEASURE", _FCST, "Previous version, same target"
    ),
    "forecast_error": MetricSpec("normalized_units|units", "DERIVED_MEASURE", _FCST, "Actual - forecast"),
    "forecast_pct_error": MetricSpec("ratio", "DERIVED_MEASURE", _FCST, "(Actual - forecast) / forecast"),
    "forecast_bias_4wk": MetricSpec("ratio", "DERIVED_MEASURE", _FCST, "sum(F - A) / sum(A), 4 weeks"),
    "forecast_bias_4wk_units": MetricSpec(
        "normalized_units|units",
        "DERIVED_MEASURE",
        _FCST,
        "sum(F - A), 4 weeks: the bias in units (fix7; same weeks as the ratio, never capped)",
    ),
    "noise_band_abs_pct_error": MetricSpec(
        "ratio", "DERIVED_MEASURE", _FCST, "90th percentile of prior lag-1 absolute % errors"
    ),
    "forecast_revision_pct": MetricSpec(
        "ratio", "DERIVED_MEASURE", _FCST, "(latest - previous) / previous for the same target week"
    ),
    "forecast_revision_abs": MetricSpec(
        "normalized_units|units",
        "DERIVED_MEASURE",
        _FCST,
        "Latest - previous forecast for the same target week",
    ),
    "forecast_revision_gap_change": MetricSpec(
        "normalized_units|units",
        "DERIVED_MEASURE",
        _FCST,
        "Change in the distance between forecast and exception-week sales after the revision "
        "(negative = the forecast moved toward sales, positive = away)",
    ),
    "forecast_interval_width": MetricSpec("units", "DERIVED_MEASURE", _FCST, "P90 - P10 (M5)"),
    "uncertainty_exposure_usd": MetricSpec(
        "usd",
        "DERIVED_MEASURE",
        _FCST,
        "Forecast uncertainty exposure (P90 - P10) x price, h1-4 (M5; exposure)",
    ),
    # availability
    "oos_share": MetricSpec(
        "share_of_trading_hours|share_of_store_days", "OBSERVED_FACT", _AVAIL, "Out-of-stock share"
    ),
    "oos_share_baseline": MetricSpec(
        "share_of_trading_hours|share_of_store_days",
        "DERIVED_MEASURE",
        _AVAIL,
        "Mean out-of-stock share, 4 prior weeks",
    ),
    "oos_share_change": MetricSpec(
        "share_points",
        "DERIVED_MEASURE",
        _AVAIL,
        "Out-of-stock share, exception week minus the mean of the 4 prior weeks "
        "(positive = availability worsened, negative = improved)",
    ),
    "material_stockout_days": MetricSpec(
        "days", "OBSERVED_FACT", _AVAIL, "Days out of stock for at least 8 of the 16 trading hours"
    ),
    "late_stockout_days": MetricSpec(
        "days",
        "OBSERVED_FACT",
        _AVAIL,
        "Days whose first out-of-stock hour was at or after 12:00. Hour of the day only: it does not say which "
        "days of the week",
    ),
    "early_stockout_days": MetricSpec(
        "days",
        "OBSERVED_FACT",
        _AVAIL,
        "Days whose first out-of-stock hour was before 12:00. Hour of the day only: it does not say which days of "
        "the week",
    ),
    "sellout_shape_days": MetricSpec(
        "days",
        "OBSERVED_FACT",
        _AVAIL,
        "Days on which the product went out of stock and stayed out until closing time (hour of the day only)",
    ),
    # fix3: how much of the day a stockout covered (never inferred from the longest run or the weekly share)
    "full_day_stockout_days": MetricSpec(
        "days", "OBSERVED_FACT", _AVAIL, "Exception-week days out of stock in ALL 16 trading hours"
    ),
    "partial_day_stockout_days": MetricSpec(
        "days",
        "OBSERVED_FACT",
        _AVAIL,
        "Exception-week days out of stock in some trading hours but not all (not a full-day stockout)",
    ),
    "full_day_stockout_days_window": MetricSpec(
        "days",
        "OBSERVED_FACT",
        _AVAIL,
        "Days out of stock in ALL 16 trading hours, over the whole window shown",
    ),
    "availability_days_observed": MetricSpec(
        "days",
        "OBSERVED_FACT",
        _AVAIL,
        "Exception-week days with a complete hourly record. A day without one is unknown, not a stockout",
    ),
    "max_consecutive_oos_hours": MetricSpec("hours", "OBSERVED_FACT", _AVAIL, "Longest out-of-stock run"),
    "weeks_with_material_stockout": MetricSpec(
        "weeks",
        "DERIVED_MEASURE",
        _AVAIL,
        "Weeks of the window with at least one material stockout day (recurrence, not direction)",
    ),
    "first_availability_drop_week": MetricSpec(
        "week_index", "DERIVED_MEASURE", _AVAIL | _SALES, "First week with oos change >= 0.15"
    ),
    "estimated_stockout_store_days": MetricSpec(
        "store_days", "DERIVED_MEASURE", _AVAIL, "M5 suspected-stockout store-days (ESTIMATE, ADR-016)"
    ),
    # peers / store / category
    "peer_count": MetricSpec("count", "DERIVED_MEASURE", _PEER, "Eligible peer locations"),
    "peer_median_ratio": MetricSpec(
        "ratio", "DERIVED_MEASURE", _PEER, "Median of peer sales / their own forecast"
    ),
    "peer_ratio_iqr": MetricSpec("ratio", "DERIVED_MEASURE", _PEER, "Interquartile range of peer ratios"),
    "peer_share_same_direction": MetricSpec(
        "share", "DERIVED_MEASURE", _PEER, "Peers moving >= 30% same way"
    ),
    "peer_share_held": MetricSpec(
        "share", "DERIVED_MEASURE", _PEER, "Peer regions that moved less than 10% the same way (M5 only)"
    ),
    "peer_share_oos_rise": MetricSpec(
        "share", "DERIVED_MEASURE", _PEER | _AVAIL, "Peers with oos change >= 0.15"
    ),
    "store_series_count": MetricSpec("count", "DERIVED_MEASURE", _STORE, "Eligible series in the store-week"),
    "store_share_same_direction": MetricSpec(
        "share", "DERIVED_MEASURE", _STORE, "Store series moving same way"
    ),
    "store_median_ratio": MetricSpec("ratio", "DERIVED_MEASURE", _STORE, "Median ratio across the store"),
    "store_oos_share": MetricSpec(
        "share_of_trading_hours|share_of_store_days", "DERIVED_MEASURE", _STORE | _AVAIL, "Store availability"
    ),
    "category_series_count": MetricSpec(
        "count", "DERIVED_MEASURE", _CAT, "Related products (same store, category)"
    ),
    "category_median_ratio": MetricSpec("ratio", "DERIVED_MEASURE", _CAT, "Median ratio of related products"),
    "category_share_opposite_direction": MetricSpec(
        "share",
        "DERIVED_MEASURE",
        _CAT,
        "Related products moving >= 30% the other way (not confirmed substitution)",
    ),
    # promotion
    "discount_depth_mean": MetricSpec("share", "OBSERVED_FACT", _PROMO, "Mean valid discount depth"),
    "discount_depth_change": MetricSpec("share_points", "DERIVED_MEASURE", _PROMO, "Depth - baseline depth"),
    "activity_share": MetricSpec("share_of_days", "OBSERVED_FACT", _PROMO, "Days with the activity flag"),
    "activity_share_change": MetricSpec(
        "share_points", "DERIVED_MEASURE", _PROMO, "Activity share - baseline"
    ),
    "anomalous_discount_days": MetricSpec("days", "OBSERVED_FACT", _DQ | _PROMO, "discount = 0.0 or > 1.0"),
    "promo_field_disagreement_days": MetricSpec(
        "days", "OBSERVED_FACT", _DQ | _PROMO, "Discount and activity disagree"
    ),
    "price_cut_weeks": MetricSpec(
        "weeks", "OBSERVED_FACT", _PROMO, "M5 observed price-cut weeks (origin-safe)"
    ),
    # calendar
    "holiday_days": MetricSpec(
        "days", "OBSERVED_FACT", _CAL, "Holiday-flag days (weekends + public holidays)"
    ),
    "holiday_days_baseline": MetricSpec("days", "DERIVED_MEASURE", _CAL, "Mean holiday days, 4 prior weeks"),
    "event_days": MetricSpec("days", "OBSERVED_FACT", _CAL, "M5 calendar event days"),
    # scenario (no outcomes)
    "scenario_forecast": MetricSpec(
        "normalized_units|units", "DERIVED_MEASURE", _SCEN, "Alternative forecast"
    ),
    "scenario_difference_vs_retain": MetricSpec(
        "normalized_units|units", "DERIVED_MEASURE", _SCEN, "Alternative - retained forecast"
    ),
    # data sufficiency
    "baseline_weeks_available": MetricSpec(
        "weeks", "DERIVED_MEASURE", _DQ | _SALES, "Complete baseline weeks"
    ),
}

FindingType = Literal[
    "availability_deterioration",
    "possible_sales_censoring",
    "localized_movement",
    "widespread_movement",
    "store_wide_disruption",
    "promotion_associated_movement",
    "persistent_forecast_bias",
    "emerging_demand_change",
    "possible_temporary_fluctuation",
    "forecast_revision_already_responding",
    "conflicting_evidence",
    "data_quality_concern",
    "insufficient_evidence",
    # fix2: availability direction and recurrence are separate findings (never offered under the historical schema)
    "recurring_availability_disruption",
    "availability_improvement",
    "stable_availability",
    "insufficient_availability_evidence",
    # fix3, M5 only: two regions give limited corroboration (never offered to the AI arms, which run on FRN only)
    "regional_movement_shared",
    "regional_movement_not_shared",
]
M5_FINDINGS = ("regional_movement_shared", "regional_movement_not_shared")
FIX2_FINDINGS = (
    "recurring_availability_disruption",
    "availability_improvement",
    "stable_availability",
    "insufficient_availability_evidence",
)
# Which metric families can support each finding (verification: metric/finding compatibility, ADR-032)
FINDING_FAMILIES: dict[str, frozenset[str]] = {
    "availability_deterioration": _AVAIL,
    "possible_sales_censoring": _AVAIL,
    "localized_movement": _PEER,
    "widespread_movement": _PEER,
    "store_wide_disruption": _STORE,
    "promotion_associated_movement": _PROMO,
    "persistent_forecast_bias": _FCST,
    "emerging_demand_change": _SALES | _FCST,
    "possible_temporary_fluctuation": _FCST | _SALES,
    "forecast_revision_already_responding": _FCST,
    "conflicting_evidence": _AVAIL | _PEER | _PROMO | _STORE | _SALES | _FCST,
    "data_quality_concern": _DQ,
    "insufficient_evidence": _DQ | _PEER | _SALES,
    "recurring_availability_disruption": _AVAIL,
    "availability_improvement": _AVAIL,
    "stable_availability": _AVAIL,
    "insufficient_availability_evidence": _AVAIL,
    "regional_movement_shared": _PEER,
    "regional_movement_not_shared": _PEER,
}
Assessment = Literal["observed_pattern", "plausible_explanation", "unconfirmed_hypothesis"]

ActionCode = Literal[
    "retain_pending_evidence",
    "review_downward_adjustment",
    "review_upward_adjustment",
    "investigate_availability",
    "request_local_store_investigation",
    "review_regional_demand_assumptions",
    "review_promotional_assumptions",
    "escalate_data_quality",
    "monitor_next_period",
    "escalate_to_planning_manager",
    "request_additional_information",
]


@dataclass(frozen=True)
class ActionSpec:
    """Controlled business-action catalogue entry (generic functions; no names, no org chart)."""

    label: str
    owner_function: str
    approval_required: bool
    review_timing: str
    compatible_findings: frozenset[str]
    changes_if: str


_ANY = frozenset(FINDING_FAMILIES)
ACTIONS: dict[str, ActionSpec] = {
    "retain_pending_evidence": ActionSpec(
        "Retain the current forecast pending further evidence",
        "Demand planning",
        False,
        "Next weekly review",
        _ANY,
        "The next week deviates again in the same direction, or availability or promotion evidence changes",
    ),
    "review_downward_adjustment": ActionSpec(
        "Review a potential downward adjustment",
        "Demand planning",
        True,
        "Next demand review",
        frozenset(
            {
                "persistent_forecast_bias",
                "emerging_demand_change",
                "widespread_movement",
                "localized_movement",
            }
        ),
        "Availability explains the shortfall, peers recover, or the latest forecast already moved",
    ),
    "review_upward_adjustment": ActionSpec(
        "Review a potential upward adjustment",
        "Demand planning",
        True,
        "Next demand review",
        frozenset(
            {
                "persistent_forecast_bias",
                "emerging_demand_change",
                "widespread_movement",
                "localized_movement",
                "possible_sales_censoring",
            }
        ),
        "The increase is promotion-driven and the promotion ended, or the next week returns to baseline",
    ),
    "investigate_availability": ActionSpec(
        "Investigate product availability",
        "Supply / replenishment",
        False,
        "Within 2 business days",
        frozenset(
            {
                "availability_deterioration",
                "recurring_availability_disruption",
                "possible_sales_censoring",
                "conflicting_evidence",
            }
        ),
        "Availability recovers and sales stay low (then demand, not supply, is the question)",
    ),
    "request_local_store_investigation": ActionSpec(
        "Request a local store investigation",
        "Store operations",
        False,
        "Within 2 business days",
        frozenset({"localized_movement", "store_wide_disruption", "conflicting_evidence"}),
        "Comparable stores show the same movement",
    ),
    "review_regional_demand_assumptions": ActionSpec(
        "Review regional demand assumptions",
        "Demand planning",
        True,
        "Next demand review",
        frozenset({"widespread_movement", "emerging_demand_change"}),
        "The movement turns out to be limited to a few stores, or reverses next week",
    ),
    "review_promotional_assumptions": ActionSpec(
        "Review promotional assumptions",
        "Commercial / promotions",
        False,
        "Next demand review",
        frozenset({"promotion_associated_movement", "data_quality_concern"}),
        "Promotion fields are found to be wrong, or the movement persists without a promotion change",
    ),
    "escalate_data_quality": ActionSpec(
        "Escalate a data-quality issue",
        "Data management",
        False,
        "Within 2 business days",
        frozenset({"data_quality_concern"}),
        "The data owner confirms the values are correct",
    ),
    "monitor_next_period": ActionSpec(
        "Monitor the next observation period",
        "Demand planning",
        False,
        "Next weekly review",
        _ANY,
        "The next week confirms the movement",
    ),
    "escalate_to_planning_manager": ActionSpec(
        "Escalate to a planning manager",
        "Planning manager",
        True,
        "Next demand review",
        frozenset({"conflicting_evidence", "widespread_movement", "store_wide_disruption"}),
        "Additional information resolves the conflict",
    ),
    "request_additional_information": ActionSpec(
        "Request additional information",
        "Demand planning",
        False,
        "Within 2 business days",
        _ANY,
        "The requested information arrives",
    ),
}

MissingInfo = Literal[
    "on_hand_inventory",
    "supplier_or_delivery_status",
    "store_events_or_closures",
    "promotion_mechanics_and_plans",
    "competitor_activity",
    "product_quality_or_listing_changes",
    "price_information",
    "true_unconstrained_demand",
    "longer_history_for_seasonality",
    "planner_override_history",
    "next_week_sales",  # fix7 (R7)
    "confirmation_in_current_week",  # fix7 (R3)
]
MISSING_INFO_LABELS: dict[str, str] = {
    "on_hand_inventory": "On-hand inventory and replenishment records",
    "supplier_or_delivery_status": "Supplier or delivery status",
    "store_events_or_closures": "Store events, closures or local disruptions",
    "promotion_mechanics_and_plans": "Promotion mechanics and future promotion plans",
    "competitor_activity": "Competitor activity",
    "product_quality_or_listing_changes": "Product quality issues or listing changes",
    "price_information": "Selling prices (not in FreshRetailNet)",
    "true_unconstrained_demand": "Demand that was not met during stockouts",
    "longer_history_for_seasonality": "More than 90 days of history to judge seasonality",
    "planner_override_history": "Past planner overrides and their reasons",
    "next_week_sales": "Next week's sales against the forecast",
    "confirmation_in_current_week": "Confirmation that the pattern behind the next step still holds in the current week",
}


@dataclass(frozen=True)
class MissingInfoDetail:
    """What a missing item would settle and who provides it (fix7, R7). `findings`: the hypotheses it bears on; `owner`:
    a function from the action catalogue's owners."""

    findings: frozenset[str]
    settles: str
    owner: str


_AVAIL_F = frozenset(
    {
        "availability_deterioration",
        "availability_improvement",
        "recurring_availability_disruption",
        "insufficient_availability_evidence",
        "possible_sales_censoring",
    }
)
MISSING_INFO_DETAIL: dict[str, MissingInfoDetail] = {
    "on_hand_inventory": MissingInfoDetail(_AVAIL_F, "whether stock limited sales", "Supply / replenishment"),
    "supplier_or_delivery_status": MissingInfoDetail(
        _AVAIL_F, "whether a supply problem explains the stockouts", "Supply / replenishment"
    ),
    "true_unconstrained_demand": MissingInfoDetail(
        frozenset({"possible_sales_censoring", "availability_deterioration"}),
        "how much demand went unmet during stockouts",
        "Demand planning",
    ),
    "store_events_or_closures": MissingInfoDetail(
        frozenset({"localized_movement", "store_wide_disruption", "regional_movement_not_shared"}),
        "whether a local event or closure explains the movement",
        "Store operations",
    ),
    "product_quality_or_listing_changes": MissingInfoDetail(
        frozenset({"localized_movement", "store_wide_disruption", "emerging_demand_change"}),
        "whether a listing or quality change explains the movement",
        "Store operations",
    ),
    "promotion_mechanics_and_plans": MissingInfoDetail(
        frozenset({"promotion_associated_movement", "data_quality_concern"}),
        "whether a promotion explains the movement",
        "Commercial / promotions",
    ),
    "competitor_activity": MissingInfoDetail(
        frozenset(
            {
                "widespread_movement",
                "emerging_demand_change",
                "persistent_forecast_bias",
                "regional_movement_shared",
            }
        ),
        "whether a market-wide change explains the movement",
        "Commercial / promotions",
    ),
    "price_information": MissingInfoDetail(
        frozenset({"promotion_associated_movement", "emerging_demand_change"}),
        "whether a price change explains the movement",
        "Commercial / promotions",
    ),
    "longer_history_for_seasonality": MissingInfoDetail(
        frozenset({"possible_temporary_fluctuation", "emerging_demand_change", "persistent_forecast_bias"}),
        "whether the movement is seasonal",
        "Data management",
    ),
    "planner_override_history": MissingInfoDetail(
        frozenset({"persistent_forecast_bias"}),
        "whether past overrides explain a one-way miss",
        "Demand planning",
    ),
    "next_week_sales": MissingInfoDetail(
        frozenset(
            {
                "possible_temporary_fluctuation",
                "persistent_forecast_bias",
                "emerging_demand_change",
                "regional_movement_shared",
                "regional_movement_not_shared",
            }
        ),
        "whether the movement repeats (persistent) or reverses (temporary)",
        "Demand planning",
    ),
    "confirmation_in_current_week": MissingInfoDetail(
        frozenset(
            {
                "persistent_forecast_bias",
                "emerging_demand_change",
                "availability_deterioration",
                "promotion_associated_movement",
            }
        ),
        "whether the next step is still warranted now",
        "Demand planning",
    ),
}


# States of the evidence, not hypotheses: a missing item cannot "confirm or rule out" them, so the card never names them as
# what it would settle (Session 3 P1: "Would confirm or rule out: insufficient evidence").
EVIDENCE_STATE_FINDINGS = frozenset({"insufficient_evidence", "conflicting_evidence"})


def missing_info_text(item: str, findings: set[str]) -> str:
    """Card wording of one missing item under fix7: what it is, which of this case's hypotheses it would confirm or rule
    out (or what it settles in general), and who provides it. Evidence states (EVIDENCE_STATE_FINDINGS) are never named
    as hypotheses."""
    d = MISSING_INFO_DETAIL[item]
    hit = sorted((d.findings & findings) - EVIDENCE_STATE_FINDINGS)
    about = ", ".join(h.replace("_", " ") for h in hit) if hit else d.settles
    return f"{MISSING_INFO_LABELS[item]}. Would confirm or rule out: {about}. Provided by: {d.owner}."


class EvidenceRecord(_Strict):
    """One number with full identity (ADR-032). `value` None = not available (never imputed)."""

    evidence_id: str
    dataset: Dataset
    case_id: str
    tool: str
    role: Role
    product: str
    location: str
    period_start: str
    period_end: str
    origin: str | None = None
    target_period: str | None = None
    metric: str
    value: float | None
    unit: str
    aggregation: str
    statement_class: StatementClass
    lineage: str
    params_hash: str
    note: str | None = None
    scenario: str | None = None  # fix2: A / B / C / D, part of the id so equal values stay distinct


def make_evidence(
    *,
    dataset: str,
    case_id: str,
    tool: str,
    role: str,
    product: str,
    location: str,
    period_start: str,
    period_end: str,
    metric: str,
    value: float | None,
    unit: str,
    aggregation: str,
    lineage: str,
    params_hash: str,
    origin: str | None = None,
    target_period: str | None = None,
    note: str | None = None,
    scenario: str | None = None,
) -> EvidenceRecord:
    """Build a record; the id is a content hash, so re-execution reproduces the same id (verification)."""
    spec = METRICS[metric]
    v = None if value is None else round(float(value), 6)
    identity: list[Any] = [
        dataset,
        case_id,
        tool,
        role,
        product,
        location,
        period_start,
        period_end,
        origin,
        target_period,
        metric,
        v,
        unit,
        aggregation,
    ]
    if scenario is not None:  # absent in the historical layout, so historical ids are unchanged
        identity.append(scenario)
    payload = json.dumps(identity, default=str)
    eid = "ev_" + hashlib.sha256(payload.encode()).hexdigest()[:14]
    return EvidenceRecord(
        evidence_id=eid,
        dataset=dataset,
        case_id=case_id,
        tool=tool,
        role=role,
        product=product,
        location=location,
        period_start=period_start,
        period_end=period_end,
        origin=origin,
        target_period=target_period,
        metric=metric,
        value=v,
        unit=unit,
        aggregation=aggregation,
        statement_class=spec.statement_class,
        lineage=lineage,
        params_hash=params_hash,
        note=note,
        scenario=scenario,
    )


def definitions_for(records: list[EvidenceRecord]) -> dict[str, str]:
    """Exact metric definitions sent to the model once per result (not repeated on every record)."""
    return {m: METRICS[m].description for m in dict.fromkeys(r.metric for r in records)}


@dataclass
class EvidenceRegistry:
    """Every evidence record returned to one investigation, keyed by id. Only ids registered here can be cited."""

    case_id: str
    records: dict[str, EvidenceRecord] = field(default_factory=dict)
    calls: list[dict[str, Any]] = field(default_factory=list)

    def add(self, recs: list[EvidenceRecord]) -> None:
        for r in recs:
            if r.case_id != self.case_id:
                raise ValueError("evidence from another investigation cannot be registered")
            self.records[r.evidence_id] = r

    def get(self, eid: str) -> EvidenceRecord | None:
        return self.records.get(eid)


class FindingClaim(_Strict):
    """One finding with the evidence that supports and contradicts it (ids only; no numbers in text)."""

    finding: FindingType
    assessment: Assessment
    supporting_evidence: list[str] = Field(max_length=8)
    contradicting_evidence: list[str] = Field(default_factory=list, max_length=8)


class RuledOut(_Strict):
    """A hypothesis the investigator considered and dismissed, with the evidence against it (fix4). It is not a finding."""

    hypothesis: FindingType
    evidence_against: list[str] = Field(min_length=1, max_length=4)


AvailabilityStatus = Literal["worsened", "improved", "stable", "insufficient", "not_checked"]
RevisionStatus = Literal[
    "toward_sales", "away_from_sales", "equal_distance", "unchanged", "unavailable", "not_checked"
]
PeerStatus = Literal[
    "localized",
    "widespread",
    "mixed",
    "insufficient",
    "not_checked",
    "regions_shared",
    "regions_not_shared",
    "regions_disagree",
]
M5_PEER_STATUSES = ("regions_shared", "regions_not_shared", "regions_disagree")
StockoutDuration = Literal["full_days", "partial_days_only", "none", "insufficient", "not_checked"]


class StatedFacts(_Strict):
    """What the investigator says the evidence shows, as fixed codes. Verification compares each one with the status
    code computes from the same evidence, so a misread direction or week cannot hide in free text."""

    availability_direction: AvailabilityStatus
    exception_week_revision: RevisionStatus
    next_week_revision: RevisionStatus
    peer_pattern: PeerStatus
    stockout_duration: StockoutDuration | None = None  # fix3; None in a fix2 recording


class InvestigationSubmission(_Strict):
    """Output of every arm (A, B, C, D). The decision card is rendered from this plus the evidence registry."""

    case_id: str
    findings: list[FindingClaim] = Field(max_length=6)
    evidence_sufficient: bool
    recommended_action: ActionCode
    action_supporting_evidence: list[str] = Field(max_length=8)
    action_contradicting_evidence: list[str] = Field(default_factory=list, max_length=8)
    missing_information: list[MissingInfo] = Field(default_factory=list, max_length=6)
    rationale: str = Field(max_length=500, description="Plain words, no digits, no causal claims")
    stated_facts: StatedFacts | None = None  # fix2; None in every historical recording
    ruled_out: list[RuledOut] = Field(default_factory=list, max_length=4)  # fix4
