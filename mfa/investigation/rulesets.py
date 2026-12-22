"""Investigation rulesets: which version of the rules, verifier and evidence layout is in force.

`fix1` is the historical behavior (the v1 and fix1 experiments), `fix2` the first correction (the failed fix2 pilot). Both
exist only so that recorded outputs replay exactly as they were first verified. `fix3` added stockout-duration evidence
and checks, and the M5 peer rule for two regions (its pilot is recorded). `fix4` added ruled-out hypotheses to the answer
and compares more findings with their evidence (its pilot is recorded). `fix5` reads "without a rise in stockouts" as a
negation (its pilot is recorded). `fix6` derives conflicting evidence, returns both forecast weeks and the peer status with
their evidence, and checks revision statements clause by clause (its pilot is recorded). `fix7` (ADR-045, plan v2.13) makes the
rule-based investigator consistent: fluctuation and persistent bias are exclusive, a fluctuation test must be able to fail,
citations stay in their period, missing information is actionable, no action rests on an observed pattern alone, and the
bias is also shown in units. It is the default everywhere else.
"""

from __future__ import annotations

from typing import Literal

Ruleset = Literal["fix1", "fix2", "fix3", "fix4", "fix5", "fix6", "fix7"]
HISTORICAL_RULESET: Ruleset = "fix1"
CURRENT_RULESET: Ruleset = "fix7"
ARM_VERSIONS: dict[str, dict[str, str]] = {
    "fix1": {"A": "1.0", "B": "1.1"},
    "fix2": {"A": "1.1", "B": "1.2"},
    "fix3": {"A": "1.2", "B": "1.3"},
    "fix4": {"A": "1.2", "B": "1.3"},
    "fix5": {"A": "1.2", "B": "1.3"},
    "fix6": {"A": "1.3", "B": "1.4"},
    "fix7": {"A": "1.3", "B": "1.5"},
}
VERIFIER_VERSIONS: dict[str, str] = {
    "fix1": "1.0",
    "fix2": "2.0",
    "fix3": "2.1",
    "fix4": "2.2",
    "fix5": "2.3",
    "fix6": "2.4",
    "fix7": "2.5",
}
# Prompts written for the historical schema; they never go live again
HISTORICAL_PROMPTS = frozenset({"v1", "v2"})


def is_corrected(ruleset: str) -> bool:
    """fix2 and later: computed availability, revision and peer statuses, typed statements, claim checks."""
    return ruleset != "fix1"


def checks_duration(ruleset: str) -> bool:
    """fix3 and later: stockout-duration evidence and checks, and the M5 two-region peer rule."""
    return ruleset not in ("fix1", "fix2")


def separates_ruled_out(ruleset: str) -> bool:
    """fix4 and later: hypotheses the evidence speaks against have their own field, and are checked as such."""
    return ruleset not in ("fix1", "fix2", "fix3")


def reads_leading_negation(ruleset: str) -> bool:
    """fix5 and later: a negator directly before "a rise in stockouts" negates it."""
    return ruleset not in ("fix1", "fix2", "fix3", "fix4")


def derives_conflict(ruleset: str) -> bool:
    """fix6 and later: code derives conflicting evidence, one version call returns both weeks, the peer status comes with
    the peer evidence, and forecast-revision statements are checked clause by clause."""
    return ruleset not in ("fix1", "fix2", "fix3", "fix4", "fix5")


def _before_fix7(ruleset: str) -> bool:
    return ruleset in ("fix1", "fix2", "fix3", "fix4", "fix5", "fix6")


def checks_consistency(ruleset: str) -> bool:
    """fix7 and later (ADR-045): R1 fluctuation/bias exclusion, R2 informative fluctuation test, R4 citation periods,
    R7 actionable missing information, R8 no action on an observed pattern alone; verifier 2.5."""
    return not _before_fix7(ruleset)


def units_bias(ruleset: str) -> bool:
    """fix7 and later (R9): the 4-week bias is also recorded in units. Earlier rulesets keep their evidence layout."""
    return not _before_fix7(ruleset)


# The noise band of fix7 on M5, chosen by the registered selection of ADR-045 section 4 (B1 = all prior misses, B2 = prior
# misses in the case direction). FreshRetailNet always keeps B1 (the selection validated M5 only).
FIX7_M5_BAND: Literal["B1", "B2"] = "B1"


def band_variant(ruleset: str, dataset: str) -> Literal["B1", "B2"]:
    return FIX7_M5_BAND if dataset == "M5" and not _before_fix7(ruleset) else "B1"
