"""Can every configured planning rule actually be met by this data? (ADR-039)

Run before a cycle writes anything. `impossible`: the rule contradicts another rule or can never fire or pass, so the
cycle stops. `limited`: the rule is valid, but this data or this week cannot satisfy it; the cycle runs and every output
states the consequence. Nothing here changes a threshold.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from mfa.config import Config

Status = Literal["ok", "limited", "impossible"]


@dataclass(frozen=True)
class DataFacts:
    """What the planning data offers."""

    regions: int
    products: int
    horizon: int
    quarter_weeks_seen: int  # weeks of the current season with a forecast made one week earlier
    error_weeks: int  # realized weekly misses available for the 13-week measures


@dataclass(frozen=True)
class RuleCheck:
    rule: str
    status: Status
    detail: str
    owner: str = "Planning policy"


def rule_checks(
    cfg: Config, f: DataFacts, peer_min: int | None, widespread_min: int | None
) -> list[RuleCheck]:
    """`peer_min` and `widespread_min` come from the investigation configuration (None: not available)."""
    s, t, p = cfg.settings, cfg.policy.tiers, cfg.policy
    out: list[RuleCheck] = []

    def add(rule: str, ok: bool, bad: Status, detail: str, owner: str = "Planning policy") -> None:
        out.append(RuleCheck(rule, "ok" if ok else bad, "" if ok else detail, owner))

    add("Approval percentages", 0 <= t.tier0_max_pct < t.tier1_max_pct, "impossible",
        "the automatic limit is not below the planner limit, so one approval level can never apply")  # fmt: skip
    add("Approval dollars", 0 <= t.tier0_max_usd < t.tier1_max_usd, "impossible",
        "the automatic limit is not below the planner limit, so one approval level can never apply")  # fmt: skip
    add("Materiality floors", max(t.tier0_materiality_floor_usd, t.frozen_hold_below_usd) <= t.tier0_max_usd, "impossible",
        "a small-change floor is above the automatic dollar limit, so the limit has no effect")  # fmt: skip
    add("Automatic change cap", p.cycle_auto_apply_cap_usd >= t.tier0_max_usd, "impossible",
        "the cycle cap is below one automatic change, so eligible changes can never apply")  # fmt: skip
    add("Locked weeks", t.frozen_horizon_weeks < f.horizon, "impossible",
        "every forecast week is locked, so every change needs the manager")  # fmt: skip
    add("Large-event rule", f.products > t.tier2_max_skus, "limited",
        f"an event would need more than {t.tier2_max_skus} products; this plan has {f.products}")  # fmt: skip
    add(
        "Review list length",
        s.cycle.exceptions_top_n >= 1,
        "impossible",
        "the review list would always be empty",
    )
    add("Exposure window", 1 <= s.cycle.exposure_weeks <= f.horizon, "impossible",
        "the ranking uses more weeks than the forecast covers")  # fmt: skip
    # |sum of misses| / mean absolute miss can never exceed the number of weeks
    add("One-way miss alert", s.monitoring.tracking_signal_alert < s.monitoring.current_weeks, "impossible",
        "the alert limit is at or above the largest value the measure can take")  # fmt: skip
    add("One-way miss history", f.error_weeks >= s.monitoring.current_weeks, "limited",
        f"only {f.error_weeks} of {s.monitoring.current_weeks} weeks of misses are available")  # fmt: skip
    add(
        "Season pace limits",
        s.pace.low < 1 < s.pace.high,
        "impossible",
        "a season exactly on plan would be flagged",
    )
    add("Season pace alert", f.quarter_weeks_seen >= s.pace.min_season_weeks, "limited",
        f"not evaluated this cycle: {f.quarter_weeks_seen} week(s) of the season are known, {s.pace.min_season_weeks} "
        "are needed")  # fmt: skip
    if peer_min is not None:
        add("Comparison with other regions", f.regions - 1 >= peer_min, "limited",
            f"needs {peer_min} comparable regions, but this data has {f.regions} regions, so at most {f.regions - 1}. An "
            "investigation can therefore not say whether a movement is local or shared",
            "Phase 3 investigation rules")  # fmt: skip
    if widespread_min is not None:
        add("Widespread movement", f.regions >= widespread_min, "limited",
            f"needs {widespread_min} regions moving together; this data has {f.regions}",
            "Phase 3 investigation rules")  # fmt: skip
    return out


def limitations(checks: list[dict[str, str]]) -> list[str]:
    """Planner-facing lines of the stored checks."""
    return [f"{c['rule']}: {c['detail']}." for c in checks if c["status"] == "limited"]
