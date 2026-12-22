"""Tiered approval gate (policy-as-code, ADR-003). Nothing changes a forecast without passing here."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from mfa.config import Policy


@dataclass(frozen=True)
class ProposedChange:
    """One proposed change to a SKU-week forecast."""

    change_id: str
    item_id: str
    state_id: str
    target_idx: int  # week_idx of the target week
    origin_idx: int  # week_idx of the cycle origin
    old: float
    new: float
    price: float
    source: str  # 'calendar' | 'signal' | 'rootcause' | 'planner'
    conflicting_signal: bool = False
    skus_in_proposal: int = 1

    @property
    def change_usd(self) -> float:
        """abs(new - old) x planned price."""
        return abs(self.new - self.old) * self.price

    @property
    def price_known(self) -> bool:
        """A usable planned price. Without one the dollar rules cannot be checked, so the change never auto-applies
        and is never held (a missing price arrives as NaN or 0)."""
        return math.isfinite(self.price) and self.price > 0

    @property
    def change_pct(self) -> float:
        """abs(change) relative to the old forecast. Zero baseline: the percentage is undefined, so any non-zero
        proposal counts as 100% and always exceeds the Tier 1 limit (ADR-037: a new forecast on a zero is a person's
        call, however small)."""
        if self.old == 0:
            return 0.0 if self.new == 0 else 1.0
        return abs(self.new - self.old) / abs(self.old)


@dataclass(frozen=True)
class Decision:
    """Policy decision for one change."""

    change: ProposedChange
    tier: int
    reasons: tuple[str, ...]
    auto_applied: bool
    held: bool = False  # frozen week and immaterial: logged, not applied, not routed to anyone

    @property
    def route(self) -> str:
        """Where the change goes: 'held' (no tier), 'auto_draft', 'planner' or 'manager' (P4-30)."""
        if self.held:
            return "held"
        return "auto_draft" if self.auto_applied else "manager" if self.tier == 2 else "planner"


def processing_order(changes: list[ProposedChange]) -> list[ProposedChange]:
    """Deterministic order for the auto-apply cap (P4-23): smallest dollar change first, unpriced last, then id. The
    cap therefore holds back the largest changes, and the result does not depend on how the proposals were listed."""
    return sorted(
        changes, key=lambda c: (not c.price_known, c.change_usd if c.price_known else 0.0, c.change_id)
    )


@dataclass
class PolicyGate:
    """Applies tiers and the per-cycle auto-apply cap. Stateless except the running cap total."""

    policy: Policy
    auto_applied_usd: float = 0.0
    decisions: list[Decision] = field(default_factory=list)

    def classify(self, c: ProposedChange) -> Decision:
        """Return the tier: 0 auto-apply, 1 planner approval, 2 escalate to the planning manager.

        Tier 2 rules are checked first and always win. Exception: a change whose only Tier 2 reason is the frozen horizon
        and that is worth under frozen_hold_below_usd is held (logged, never applied, not routed). Tier 0 needs
        (<= tier0_max_pct and <= tier0_max_usd) or a dollar change under the materiality floor, and room under the cycle
        cap. A conflict under conflict_escalate_above_usd with no Tier 2 reason goes to the planner. A change with no
        usable price is never auto-applied or held: its dollar impact cannot be checked. A change a planner typed in is
        never automatic: it needs that person's named decision."""
        t = self.policy.tiers
        reasons: list[str] = []
        weeks_ahead = c.target_idx - c.origin_idx
        minor_conflict = (
            c.conflicting_signal and c.price_known and c.change_usd < t.conflict_escalate_above_usd
        )
        if c.conflicting_signal and not minor_conflict:
            reasons.append("conflicting signals")
        if weeks_ahead <= t.frozen_horizon_weeks:
            reasons.append(f"inside frozen horizon ({t.frozen_horizon_weeks} weeks)")
        if c.skus_in_proposal > t.tier2_max_skus:
            reasons.append(f"touches > {t.tier2_max_skus} SKUs")
        if c.change_pct > t.tier1_max_pct:
            reasons.append(
                "zero baseline: percentage undefined" if c.old == 0 else f"change > {t.tier1_max_pct:.0%}"
            )
        if c.change_usd > t.tier1_max_usd:
            reasons.append(f"change > ${t.tier1_max_usd:,.0f}")
        frozen_only = len(reasons) == 1 and weeks_ahead <= t.frozen_horizon_weeks and not c.conflicting_signal
        if frozen_only and c.price_known and c.change_usd < t.frozen_hold_below_usd:
            why = f"inside frozen horizon and under ${t.frozen_hold_below_usd:,.0f}: held, not applied"
            d = Decision(c, 0, (why,), False, held=True)
        elif reasons:
            extra = ("conflicting signals",) if minor_conflict else ()
            d = Decision(c, 2, (*reasons, *extra), False)
        elif minor_conflict:
            why = f"conflicting signals under ${t.conflict_escalate_above_usd:,.0f}: planner review, never automatic"
            d = Decision(c, 1, (why,), False)
        elif not c.price_known:
            d = Decision(c, 1, ("planned price unknown: dollar impact cannot be checked",), False)
        elif (c.change_pct <= t.tier0_max_pct and c.change_usd <= t.tier0_max_usd) or (
            c.change_usd < t.tier0_materiality_floor_usd
        ):
            why = (
                "within auto-apply limits"
                if c.change_pct <= t.tier0_max_pct
                else f"under ${t.tier0_materiality_floor_usd:,.0f} materiality floor"
            )
            if c.source == "planner":
                d = Decision(c, 1, ("entered by a planner: recorded as a named decision",), False)
            elif self.auto_applied_usd + c.change_usd > self.policy.cycle_auto_apply_cap_usd:
                d = Decision(c, 1, ("cycle auto-apply cap reached",), False)
            else:
                self.auto_applied_usd += c.change_usd
                d = Decision(c, 0, (why,), True)
        else:
            d = Decision(c, 1, ("within planner-approval limits",), False)
        self.decisions.append(d)
        return d
