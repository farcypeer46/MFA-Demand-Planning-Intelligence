"""What the evidence shows, computed by code (fix2; docs/phase3_fix2 technical amendment).

One shared reading of availability, forecast revisions, peers and promotions. The deterministic arms use it to choose
findings, the verifier uses it to check every arm (including Claude), and the card uses it for its status lines. Each
status is computed only from evidence records of the investigation; missing evidence gives an explicit status, never a guess.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from mfa.investigation.evidence import (
    AvailabilityStatus,
    EvidenceRecord,
    PeerStatus,
    RevisionStatus,
    StatedFacts,
    StockoutDuration,
)
from mfa.investigation.rulesets import CURRENT_RULESET, checks_duration
from mfa.investigation.settings import ExceptionCfg
from mfa.investigation.tools import InvestigationCase, revision_measures

Target = Literal["exception_week", "next_week"]
STOCKOUT_COUNTS = ("material_stockout_days", "estimated_stockout_store_days")
DAYS_PER_WEEK = 7
MARKED_DISAGREEMENT_DAYS = 4  # as in arm B
MARKED_SELLOUT_DAYS = 3  # as in arm B
Scope = Literal["this_location", "shared_with_peers", "unknown"]


@dataclass(frozen=True)
class Availability:
    """Direction (exception week vs the mean of the 4 prior weeks) kept apart from recurrence and from scope."""

    status: AvailabilityStatus
    change: float | None
    recurring: bool
    scope: Scope
    weekly_share: tuple[float, ...]  # oldest to newest, exception week last; empty if not gathered
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class Revision:
    """One target week: previous -> latest forecast, and whether that moved toward exception-week sales."""

    target: Target
    status: RevisionStatus
    absolute: float | None
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class Peers:
    status: PeerStatus
    localized: bool
    widespread: bool
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class Promotion:
    """`aligned`: a registered-size promotion change in the direction of the sales movement (it could account for it)."""

    checked: bool
    aligned: bool
    active_share: float | None
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class Duration:
    """How much of the trading day the exception-week stockouts covered. A day without a record is unknown."""

    status: StockoutDuration
    full: float | None
    partial: float | None
    window_full: float | None
    observed: float | None
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class Signals:
    """Whether the evidence shows a hypothesis at its registered size (True), shows it does not (False), or is silent."""

    promotion_present: bool | None  # any activity, discount or change in either
    store_wide: bool | None
    persistent_bias: bool | None
    data_quality: bool | None  # any invalid or contradictory promotion record
    data_quality_marked: bool | None  # at the size arm B reports
    censoring_shape: bool | None


@dataclass(frozen=True)
class Assessment:
    availability: Availability
    exception_revision: Revision
    next_revision: Revision
    peers: Peers
    promotion: Promotion
    duration: Duration
    signals: Signals

    def facts(self) -> StatedFacts:
        return StatedFacts(
            availability_direction=self.availability.status,
            exception_week_revision=self.exception_revision.status,
            next_week_revision=self.next_revision.status,
            peer_pattern=self.peers.status,
            stockout_duration=self.duration.status,
        )


def _focal(recs: list[EvidenceRecord], metric: str, week_end: str) -> EvidenceRecord | None:
    hits = [r for r in recs if r.metric == metric and r.period_end == week_end]
    return hits[-1] if hits else None


def _ids(*recs: EvidenceRecord | None) -> tuple[str, ...]:
    return tuple(r.evidence_id for r in recs if r is not None)


def direction_status(change: float | None, threshold: float) -> AvailabilityStatus:
    """+ = more hours out of stock (worse). The registered availability threshold applies in both directions."""
    if change is None:
        return "insufficient"
    if change >= threshold:
        return "worsened"
    return "improved" if change <= -threshold else "stable"


def assess_availability(recs: list[EvidenceRecord], case: InvestigationCase, c: ExceptionCfg) -> Availability:
    change = _focal(recs, "oos_share_change", case.period_end)
    share = _focal(recs, "oos_share", case.period_end)
    base = next((r for r in recs if r.metric == "oos_share_baseline"), None)
    weekly = {r.period_end: r.value for r in recs if r.metric == "oos_share" and r.value is not None}
    weeks = _focal(recs, "weeks_with_material_stockout", case.period_end)
    if weeks is not None and weeks.value is not None:
        n_weeks = int(weeks.value)
    else:  # M5 has no such record: count the weeks that show stockouts
        n_weeks = len({r.period_end for r in recs if r.metric in STOCKOUT_COUNTS and (r.value or 0) > 0})
    status: AvailabilityStatus = (
        "not_checked"
        if change is None and share is None
        else direction_status(None if change is None else change.value, c.availability_delta)
    )
    rise, n = (
        _focal(recs, "peer_share_oos_rise", case.period_end),
        _focal(recs, "peer_count", case.period_end),
    )
    scope: Scope = "unknown"
    if status == "worsened" and rise is not None and rise.value is not None and n is not None:
        scope = "shared_with_peers" if rise.value >= c.widespread_share else "this_location"
    return Availability(
        status=status,
        change=None if change is None else change.value,
        recurring="E6" in case.exception_codes or n_weeks >= c.recurrence_min_weeks,
        scope=scope,
        weekly_share=tuple(v for _, v in sorted(weekly.items())),
        evidence_ids=_ids(change, share, base, weeks),
    )


def assess_duration(recs: list[EvidenceRecord], case: InvestigationCase) -> Duration:
    """Counted from full trading days only: the longest run or the weekly share never stands in for a full day."""
    hits = [
        _focal(recs, m, case.period_end)
        for m in (
            "full_day_stockout_days",
            "partial_day_stockout_days",
            "full_day_stockout_days_window",
            "availability_days_observed",
        )
    ]
    full, partial, window, observed = (None if r is None else r.value for r in hits)
    status: StockoutDuration
    if hits[0] is None:
        status = "not_checked"
    elif full:
        status = "full_days"
    elif full is None or (observed or 0) < DAYS_PER_WEEK:
        status = "insufficient"
    else:
        status = "partial_days_only" if partial else "none"
    return Duration(status, full, partial, window, observed, _ids(*hits))


def revision_status(absolute: float | None, gap_change: float | None, tol: float) -> RevisionStatus:
    """`gap_change` < 0: the forecast ended closer to exception-week sales. Equal distances are neither."""
    if absolute is None:
        return "unavailable"
    if abs(absolute) < tol:
        return "unchanged"
    if gap_change is None:
        return "unavailable"
    if abs(gap_change) < tol:
        return "equal_distance"
    return "toward_sales" if gap_change < 0 else "away_from_sales"


def _reference_sales(recs: list[EvidenceRecord], case: InvestigationCase) -> float | None:
    """Exception-week sales, observed directly or as eligible forecast + forecast error."""
    sales = _focal(recs, "weekly_sales", case.period_end)
    if sales is not None:
        return sales.value
    history = [r for r in recs if r.tool == "get_forecast_history"]
    f, e = (
        _focal(history, "forecast_lag1", case.period_end),
        _focal(history, "forecast_error", case.period_end),
    )
    if f is None or e is None or f.value is None or e.value is None:
        return None
    return f.value + e.value


def assess_revision(
    recs: list[EvidenceRecord], case: InvestigationCase, c: ExceptionCfg, target: Target
) -> Revision:
    def hit(metric: str) -> EvidenceRecord | None:
        found = [
            r
            for r in recs
            if r.metric == metric
            and r.tool == "compare_forecast_versions"
            and revision_target(r, case) == target
        ]
        return found[-1] if found else None

    prev, latest = hit("forecast_lag2"), hit("forecast_lag1")
    if prev is None and latest is None and target == "next_week":
        # the scenario tool shows the same two versions for next week: A = latest, B = previous
        named = {r.scenario: r for r in recs if r.metric == "scenario_forecast" and r.scenario}
        prev, latest = named.get("B"), named.get("A")
    if prev is None and latest is None:
        return Revision(target, "not_checked", None, ())
    d_abs, gap = hit("forecast_revision_abs"), hit("forecast_revision_gap_change")
    absolute, gap_value = (d_abs.value if d_abs else None), (gap.value if gap else None)
    if d_abs is None and prev and latest and prev.value is not None and latest.value is not None:
        # no direction record for these versions: same arithmetic from the versions and exception-week sales
        absolute = latest.value - prev.value
        gap_value = revision_measures(prev.value, latest.value, _reference_sales(recs, case))[1]
    return Revision(
        target,
        revision_status(absolute, gap_value, c.revision_unchanged_abs),
        absolute,
        _ids(prev, latest, hit("forecast_revision_pct"), d_abs, gap),
    )


def revision_target(r: EvidenceRecord, case: InvestigationCase) -> Target | None:
    """Which week a forecast record is for (exception week or the week after); None if it names no target."""
    if not r.target_period:
        return None
    return "exception_week" if r.target_period[:10] <= case.period_end else "next_week"


def assess_peers(recs: list[EvidenceRecord], case: InvestigationCase, c: ExceptionCfg) -> Peers:
    """Registered E7 band and E8 share. `localized` = peers did not move >= 10% the same way."""
    n, med = _focal(recs, "peer_count", case.period_end), _focal(recs, "peer_median_ratio", case.period_end)
    share = _focal(recs, "peer_share_same_direction", case.period_end)
    ids = _ids(med, share, n)
    if n is None:
        return Peers("not_checked", False, False, ids)
    held = _focal(recs, "peer_share_held", case.period_end)
    if held is not None and held.value is not None and share is not None and share.value is not None:
        # M5 two-region rule: both regions must agree; never the localized / widespread status of the store rule
        regional: PeerStatus = "regions_disagree"
        if share.value == 1:
            regional = "regions_shared"
        elif held.value == 1:
            regional = "regions_not_shared"
        return Peers(regional, False, False, _ids(med, share, held, n))
    if (n.value or 0) < c.peer_min or med is None or med.value is None:
        return Peers("insufficient", False, False, ids)
    band = c.localized_peer_band
    localized = {
        "down": med.value > 1 - band,
        "up": med.value < 1 + band,
        "flat": abs(med.value - 1) < band,
    }[case.direction]
    widespread = "E8" in case.exception_codes or (
        share is not None
        and (share.value or 0) >= c.widespread_share
        and (n.value or 0) + 1 >= c.widespread_min_stores
    )
    status: PeerStatus = "mixed"
    if localized != widespread:
        status = "localized" if localized else "widespread"
    return Peers(status, localized, widespread, ids)


def competing_explanations(
    recs: list[EvidenceRecord], case: InvestigationCase, c: ExceptionCfg, ruleset: str = CURRENT_RULESET
) -> dict[str, tuple[str, ...]]:
    """Conflicting evidence, derived by code (fix6) with arm B's registered rule: at least two explanations are each
    plausible at the registered size and could account for the movement on their own. A widespread movement together
    with a promotion is not a conflict. Returns the competing explanations with their evidence; empty = no conflict."""

    def rec(metric: str, tool: str | None = None) -> EvidenceRecord | None:
        hits = [r for r in recs if r.metric == metric and (tool is None or r.tool == tool)]
        focal = [r for r in hits if r.period_end == case.period_end]
        found = focal or hits
        return found[-1] if found else None

    def val(metric: str, tool: str | None = None) -> float | None:
        r = rec(metric, tool)
        return None if r is None else r.value

    down = case.direction == "down"
    peers, promo = assess_peers(recs, case, c), assess_promotion(recs, case, c)
    n, med, share = val("peer_count"), val("peer_median_ratio"), val("peer_share_same_direction")
    regional = case.dataset == "M5" and checks_duration(ruleset)  # regions corroborate; they never explain
    stores_ok = not regional and n is not None and n >= c.peer_min and med is not None
    out: dict[str, tuple[str, ...]] = {}

    first_fall, first_drop = val("first_decline_week"), val("first_availability_drop_week")
    against = (
        (first_fall is not None and first_drop is not None and first_fall < first_drop)
        or (n is not None and n >= c.peer_min and med is not None and down and med <= 1 - c.move_threshold)
        or (down and peers.status == "regions_shared")
    )
    if (val("oos_share_change") or 0) >= c.availability_delta and not against:
        out["availability_deterioration"] = _ids(rec("oos_share_change"))
    if (
        stores_ok
        and peers.localized
        and abs(val("forecast_pct_error", "get_forecast_history") or 0) >= c.move_threshold
    ):
        out["localized_movement"] = _ids(rec("peer_median_ratio"))
    if stores_ok and (share or 0) >= c.widespread_share and (n or 0) + 1 >= c.widespread_min_stores:
        out["widespread_movement"] = _ids(rec("peer_share_same_direction"))
    if (val("store_series_count") or 0) >= c.store_min_series and (
        val("store_share_same_direction") or 0
    ) >= c.store_share:
        out["store_wide_disruption"] = _ids(rec("store_share_same_direction"))
    if promo.aligned:
        out["promotion_associated_movement"] = promo.evidence_ids
    if len(out) < 2 or set(out) <= {"widespread_movement", "promotion_associated_movement"}:
        return {}
    return out


def assess_promotion(recs: list[EvidenceRecord], case: InvestigationCase, c: ExceptionCfg) -> Promotion:
    depth = _focal(recs, "discount_depth_change", case.period_end)
    activity = _focal(recs, "activity_share_change", case.period_end)
    share = _focal(recs, "activity_share", case.period_end)
    sign = {"down": -1.0, "up": 1.0, "flat": 0.0}[case.direction]
    aligned = any(
        r is not None and r.value is not None and sign * r.value >= limit
        for r, limit in ((depth, c.promo_depth_delta), (activity, c.promo_activity_delta))
    )
    return Promotion(
        checked=depth is not None or activity is not None,
        aligned=aligned,
        active_share=None if share is None else share.value,
        evidence_ids=_ids(depth, activity),
    )


def assess_signals(recs: list[EvidenceRecord], case: InvestigationCase, c: ExceptionCfg) -> Signals:
    def val(metric: str) -> float | None:
        r = _focal(recs, metric, case.period_end)
        return None if r is None else r.value

    promo = [
        v
        for m in (
            "activity_share",
            "discount_depth_mean",
            "discount_depth_change",
            "activity_share_change",
            "price_cut_weeks",
        )
        if (v := val(m)) is not None
    ]
    n, share, bias = val("store_series_count"), val("store_share_same_direction"), val("forecast_bias_4wk")
    bad = [
        v for m in ("anomalous_discount_days", "promo_field_disagreement_days") if (v := val(m)) is not None
    ]
    sellout, late = val("sellout_shape_days"), val("late_stockout_days")
    return Signals(
        promotion_present=any(v != 0 for v in promo) if promo else None,
        store_wide=None if n is None or share is None else n >= c.store_min_series and share >= c.store_share,
        persistent_bias=None if bias is None else abs(bias) >= c.bias_threshold,
        data_quality=any(v > 0 for v in bad) if bad else None,
        data_quality_marked=(val("anomalous_discount_days") or 0) >= 1
        or (val("promo_field_disagreement_days") or 0) >= MARKED_DISAGREEMENT_DAYS
        if bad
        else None,
        censoring_shape=None
        if sellout is None or late is None
        else sellout >= MARKED_SELLOUT_DAYS and late >= MARKED_SELLOUT_DAYS,
    )


def assess(records: Iterable[EvidenceRecord], case: InvestigationCase, c: ExceptionCfg) -> Assessment:
    recs = list(records)
    return Assessment(
        availability=assess_availability(recs, case, c),
        exception_revision=assess_revision(recs, case, c, "exception_week"),
        next_revision=assess_revision(recs, case, c, "next_week"),
        peers=assess_peers(recs, case, c),
        promotion=assess_promotion(recs, case, c),
        duration=assess_duration(recs, case),
        signals=assess_signals(recs, case, c),
    )
