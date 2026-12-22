"""Business scenarios as executable tests (docs/MFA_Phase4_Final_Business_Acceptance.md). Fixtures are controlled inputs,
never measured business performance. Set MFA_SCENARIO_MATRIX=<file> to write what was executed and how it ended."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
import pytest

from mfa.config import load_config
from mfa.investigation.arms import arm_b
from mfa.investigation.evidence import METRICS, EvidenceRegistry, make_evidence
from mfa.investigation.settings import load_investigation_settings
from mfa.investigation.tools import InvestigationCase, ToolContext, ToolSpec, WindowParams, unit_for
from mfa.planning_outputs.consistency import investigation_conflicts
from mfa.planning_outputs.investigations import ruleset_of

CFG = load_config()


@dataclass(frozen=True)
class Scenario:
    no: int
    title: str
    situation: str
    evidence: str
    missing: str
    expected: str
    forbidden: str
    decision_state: str
    audit: str
    owner: str = "Phase 4"


def scenario(no: int, title: str, *, situation: str, evidence: str, missing: str = "None", expected: str, forbidden: str,
             decision_state: str = "None: advice only", audit: str = "None: nothing is recorded",
             owner: str = "Phase 4") -> Callable[[Any], Any]:  # fmt: skip
    s = Scenario(no, title, situation, evidence, missing, expected, forbidden, decision_state, audit, owner)
    return pytest.mark.scenario(s)


# ------------------------------------------------------------------------------------------- synthetic investigations
WEEK = ("2024-04-22", "2024-04-28")
NEXT = "2024-04-29..2024-05-05"


def investigate(direction: str = "down", codes: tuple[str, ...] = ("E1",), dataset: str = "FRN", settings: Any = None,
                **values: float | None) -> dict[str, Any]:  # fmt: skip
    """The rule-based investigator on hand-made evidence. `values`: metric -> focal-week value;
    `next_revision`: change of the next-week forecast between two versions."""
    s = settings or load_investigation_settings()
    case = InvestigationCase(
        case_id="FIXTURE-1", dataset=dataset, product="product_1", location="store_1", region="r1", week_idx=5,
        cutoff_week=5, period_start=WEEK[0], period_end=WEEK[1], investigation_date=WEEK[1], direction=direction,
        exception_codes=list(codes), primary_stratum=codes[0], priority_score=1.0,
    )  # fmt: skip
    recs = []

    def rec(metric: str, value: float | None, tool: str, target: str | None = None) -> None:
        recs.append(
            (tool, make_evidence(dataset=dataset, case_id=case.case_id, tool=tool, role="focal", product=case.product,
                                 location=case.location, period_start=WEEK[0], period_end=WEEK[1], metric=metric,
                                 value=value, unit=unit_for(metric, dataset), aggregation="week", lineage="fixture",
                                 params_hash=f"{tool}{target}", target_period=target))
        )  # fmt: skip

    where = {"forecast_pct_error": "get_forecast_history", "noise_band_abs_pct_error": "get_forecast_history",
             "forecast_bias_4wk": "get_forecast_history"}  # fmt: skip
    nxt = values.pop("next_revision", None)
    rec("sales_ratio_to_baseline", 0.6 if direction == "down" else 1.6, "get_sales_history")
    for m, v in values.items():
        assert m in METRICS, m
        rec(m, v, where.get(m, "get_sales_history"))
    if nxt is not None:
        rec("forecast_revision_pct", nxt, "compare_forecast_versions", NEXT)
        rec("forecast_lag2", 10.0, "compare_forecast_versions", NEXT)
        rec("forecast_lag1", 10.0 * (1 + nxt), "compare_forecast_versions", NEXT)
        rec("weekly_sales", 6.0 if direction == "down" else 14.0, "get_sales_history")
    by: dict[str, list[Any]] = {}
    for tool, r in recs:
        by.setdefault(tool, []).append(r)
    tools = {t: ToolSpec(t, "fixture", WindowParams, lambda ctx, p, rs=rs: rs) for t, rs in by.items()}
    if "compare_forecast_versions" in tools:
        from mfa.investigation.tools import VersionParams

        rs = by["compare_forecast_versions"]
        tools["compare_forecast_versions"] = ToolSpec(
            "compare_forecast_versions",
            "fixture",
            VersionParams,
            lambda ctx, p: rs if p.target == "next_week" else [],
        )
    ctx = ToolContext(case, None, s, EvidenceRegistry(case.case_id), dataset, "fixture")  # type: ignore[arg-type]
    sub = arm_b(ctx, tools)
    findings = {f.finding: f.assessment for f in sub.findings}
    return {
        "action": sub.recommended_action,
        "sufficient": sub.evidence_sufficient,
        "findings": findings,
        "conflicts": investigation_conflicts(findings, sub.recommended_action, ctx.registry.records.values(), case, s.exceptions),
        "against": sub.action_contradicting_evidence,
        "missing": sub.missing_information,
        "rationale": sub.rationale,
        "ruleset": ruleset_of(s),
    }  # fmt: skip


def needs_phase3(why: str) -> None:
    """The corrected investigation rules are on an unmerged branch: the test waits for them, it does not pass."""
    if ruleset_of(load_investigation_settings()) == "fix1":
        pytest.skip(f"BLOCKED, needs the Phase 3 merge: {why}")


# ------------------------------------------------------------------------------------------------ one series of weeks
def one_series(actual: list[float], forecast: list[float], **over: Any) -> Any:
    """The alert rules on one hand-made product-region (13 weekly misses, a 4-week plan)."""
    import pandas as pd

    from mfa.demand_forecasting.metrics import tracking_signal
    from mfa.planning_outputs import analytics as an
    from mfa.planning_outputs.plan_views import with_advice

    a, f = np.array([actual], float), np.array([forecast], float)
    ok = np.isfinite(a)
    a0, f0 = np.where(ok, a, 0.0), np.where(ok, f, 0.0)
    vol = float(a0.sum())
    perf = pd.DataFrame(
        {
            "item_id": ["P1"], "state_id": ["R1"], "cat_id": ["C1"],
            "recent_wape": [np.abs(a0 - f0).sum() / vol if vol else np.nan],
            "recent_bias": [(f0 - a0).sum() / vol if vol else np.nan],
            "tracking_signal": tracking_signal(a0, f0), "recent_volume": [vol],
            "recent_mean_8w": [a0[0, -8:].mean()], "robust_level_13w": [np.median(a0)],
            "stockout_days_8w": [over.get("stockout_days", 0.0)],
        }
    )  # fmt: skip
    plan = np.full((1, 8), over.get("plan", forecast[-1]))
    fc = {"plan": plan, "p10": plan * 0.8, "p90": plan * 1.25 + over.get("spread", 0.0)}
    e = an.exceptions(
        perf, fc, np.array([over.get("price", 10.0)]), an.ExceptionRules.from_config(CFG), np.array([False])
    )
    if e.empty:
        return None
    from mfa.planning_outputs.actions import ACTIONS

    cause = over.get("cause", "noise_no_action")
    return with_advice(e.assign(cause=cause, action=ACTIONS[cause])).iloc[0]
