"""Historical replay (eval plan v2.5 section 15.5 D): reveal the next week's observed sales only AFTER the
investigation is sealed, and score the deterministic alternatives against it.

The outcome reader is separate from the investigation tools; the tools cannot reach week w+1 sales. Observed sales in
stockout-affected outcome weeks are not unconstrained demand: such outcomes are flagged `censored`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import duckdb

from mfa.investigation.evidence import InvestigationSubmission
from mfa.investigation.tools import InvestigationCase

CENSORED_OOS = 0.25


class SealError(RuntimeError):
    """Outcomes requested before the investigation was sealed."""


@dataclass
class SealedInvestigation:
    """An investigation whose recommendation is frozen before any outcome is read."""

    case: InvestigationCase
    arm: str
    submission: InvestigationSubmission
    sealed: bool = False

    def seal(self) -> SealedInvestigation:
        self.sealed = True
        return self


def frn_outcome(con: duckdb.DuckDBPyConnection, inv: SealedInvestigation) -> dict[str, Any]:
    """OBSERVED OUTCOME for week w+1 and the SIMULATED DECISION alternatives scored against it."""
    if not inv.sealed:
        raise SealError("seal the investigation before revealing outcomes")
    c = inv.case
    store, prod = int(c.location.removeprefix("store_")), int(c.product.removeprefix("product_"))
    t = c.week_idx + 1
    row = con.execute(
        "SELECT sales, oos_share FROM frn_weekly WHERE store_id = ? AND product_id = ? AND week_idx = ?",
        [store, prod, t],
    ).fetchone()
    if row is None:
        return {"available": False}
    actual, oos = float(row[0]), float(row[1])

    def f(lag: int, method: str = "mean_last_4_weeks") -> float | None:
        r = con.execute(
            "SELECT fcst FROM frn_forecast_versions WHERE store_id = ? AND product_id = ? AND target_week = ? AND lag = ? "
            "AND method = ?",
            [store, prod, t, lag, method],
        ).fetchone()
        return None if r is None or r[0] is None else float(r[0])

    alts = {"A_retain": f(1), "B_previous_version": f(2), "C_last_week": f(1, "last_week")}
    return _score(inv, actual, oos, alts, "OBSERVED OUTCOME (week w+1) / SIMULATED DECISION")


def m5_outcome(con: duckdb.DuckDBPyConnection, inv: SealedInvestigation) -> dict[str, Any]:
    """M5 week w+1 units (development data only; w+1 <= the development cutoff) vs the alternatives."""
    if not inv.sealed:
        raise SealError("seal the investigation before revealing outcomes")
    c = inv.case
    item, state = c.product, c.location.removeprefix("state_")
    t = c.week_idx + 1
    row = con.execute(
        "SELECT units, est_oos_share FROM m5_weekly WHERE item_id = ? AND state_id = ? AND week_idx = ?",
        [item, state, t],
    ).fetchone()
    if row is None:
        return {"available": False}
    actual, oos = float(row[0]), float(row[1])

    def f(lag: int, col: str = "fcst") -> float | None:
        r = con.execute(
            f"SELECT {col} FROM m5_forecast_versions WHERE item_id = ? AND state_id = ? AND target_week = ? "
            "AND lag = ?",
            [item, state, t, lag],
        ).fetchone()
        return None if r is None or r[0] is None else float(r[0])

    alts = {"A_retain": f(1), "B_previous_version": f(2), "C_seasonal_naive": f(1, "snaive")}
    return _score(inv, actual, oos, alts, "OBSERVED OUTCOME (M5 week w+1, units; availability ESTIMATE)")


def _score(
    inv: SealedInvestigation, actual: float, oos: float, alts: dict[str, float | None], label: str
) -> dict[str, Any]:
    """Absolute errors, FVA vs retain, bias, and intervention regret of the alternative the recommendation implies."""
    ae = {k: (None if v is None else abs(actual - v)) for k, v in alts.items()}
    a_ae = ae["A_retain"]
    action = inv.submission.recommended_action
    adopted = "A_retain"
    cands = {k: v for k, v in alts.items() if k != "A_retain" and v is not None}
    base = alts["A_retain"]
    if action == "review_downward_adjustment" and base is not None and cands:
        k, v = min(cands.items(), key=lambda kv: kv[1])
        adopted = k if v < base else "A_retain"
    elif action == "review_upward_adjustment" and base is not None and cands:
        k, v = max(cands.items(), key=lambda kv: kv[1])
        adopted = k if v > base else "A_retain"
    chosen = ae[adopted]
    regret = None if a_ae is None or chosen is None else chosen - a_ae
    return {
        "available": True,
        "label": label,
        "outcome_week": inv.case.week_idx + 1,
        "observed_sales": actual,
        "outcome_oos_share": oos,
        "censored": oos >= CENSORED_OOS,
        "forecasts": alts,
        "abs_errors": ae,
        "fva_vs_retain": {
            k: (None if a_ae is None or v is None else a_ae - v) for k, v in ae.items() if k != "A_retain"
        },
        "bias": {k: (None if v is None else v - actual) for k, v in alts.items()},
        "adopted_alternative": adopted,
        "intervention_regret": regret,
    }
