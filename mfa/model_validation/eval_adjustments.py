"""FVA step '+ gated adjustments' on the backtest (no real planner overrides exist: known gap).

At every scored origin: screen exceptions ($-ranked), classify the cause (rule-based baseline, or recorded agent
causes when available), compute the rule-table change in Python, and pass it through the tiered gate.
Two views are reported, both labeled as backtest simulations:
- auto_only: only Tier 0 changes applied (what happens with no planner action);
- all_approved: every proposed change applied (upper bound if the planner approved everything).
"""

from __future__ import annotations

from typing import Any

import numpy as np

from mfa.config import Config
from mfa.demand_forecasting.backtest import BacktestResult
from mfa.demand_forecasting.metrics import wape
from mfa.feature_engineering.arrays import WeeklyArrays
from mfa.frames import rows
from mfa.governance_controls.policy import PolicyGate, ProposedChange
from mfa.planning_outputs.actions import proposed_forecast
from mfa.planning_outputs.analytics import ExceptionRules, exceptions, recent_performance, rule_based_cause


def adjusted_forecasts(
    res: BacktestResult, arr: WeeklyArrays, cfg: Config, model: str = "champion"
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Return (auto_only, all_approved) forecast arrays shaped like res.forecasts[model] and a summary.
    The FVA step is applied to the Track A statistical champion by default (ADR-019)."""
    s = cfg.settings
    base = res.forecasts[model]
    auto, allap = base.copy(), base.copy()
    price_all = res.price_target
    tiers: dict[int | str, int] = {0: 0, 1: 0, 2: 0, "held": 0}
    scored_origins = np.nonzero(res.scored.any(axis=(0, 2)))[0]
    for o in scored_origins:
        T = int(res.origins[o])
        perf = recent_performance(res, arr, T, model, s.monitoring.current_weeks)
        fc = {"plan": base[:, o, :], "p10": res.p10[model][:, o, :], "p90": res.p90[model][:, o, :]}
        price = price_all[:, o, 0]
        exc = exceptions(perf, fc, price, ExceptionRules.from_config(cfg), np.zeros(arr.n, dtype=bool))
        exc = exc[exc["surfaced"]]
        gate = PolicyGate(cfg.policy)
        pos = {(r.item_id, r.state_id): i for i, r in enumerate(rows(arr.keys))}
        for r in rows(exc):
            i = pos[(r.item_id, r.state_id)]
            cause = rule_based_cause(arr, i, T)
            cur = base[i, o, :]
            new = proposed_forecast(cause, cur, cur, float(r.recent_mean_8w), float(r.robust_level_13w))
            for j in np.nonzero(np.abs(new - cur) > 1e-6)[0]:
                d = gate.classify(
                    ProposedChange(
                        f"{o}-{i}-{j}",
                        r.item_id,
                        r.state_id,
                        int(T + 2 + j),
                        T + 1,
                        float(cur[j]),
                        float(new[j]),
                        float(price[i]),
                        "rootcause",
                    )
                )
                if d.held:  # frozen week, immaterial: never applied
                    tiers["held"] += 1
                    continue
                tiers[d.tier] += 1
                allap[i, o, j] = new[j]
                if d.auto_applied:
                    auto[i, o, j] = new[j]
    m = res.scored
    a = res.actual[m]
    changed = m & (np.abs(allap - base) > 1e-6)
    ac = res.actual[changed]
    summary = {
        "model": model,
        "label": "BACKTEST SIMULATION (no real planner decisions)",
        "wape_base": wape(a, base[m]),
        "wape_auto_only": wape(a, auto[m]),
        "wape_all_approved": wape(a, allap[m]),
        "fva_auto_only_pts": (wape(a, base[m]) - wape(a, auto[m])) * 100,
        "fva_all_approved_pts": (wape(a, base[m]) - wape(a, allap[m])) * 100,
        "proposals_by_tier": tiers,
        "changed_cells": int(changed.sum()),
        "wape_changed_base": wape(ac, base[changed]) if changed.any() else float("nan"),
        "wape_changed_all_approved": wape(ac, allap[changed]) if changed.any() else float("nan"),
    }
    return auto, allap, summary
