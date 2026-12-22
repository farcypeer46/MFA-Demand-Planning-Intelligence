"""Root-cause eval cases: known causes injected into a COPY of real weekly data (SYNTHETIC injections).

Cases are injected into the AS-OF snapshot of the data at the case week (`store.case_frame`), never into hindsight
columns. Each case = one item x state series with one planted cause in the 8 weeks up to the as-of week, plus noise
negatives (no change). Series are chosen with steady volume and no natural promo/stockout in the window, so the
planted cause is the ground truth. dev cases sit in dev weeks; test cases in the frozen test weeks (eval-final only).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from mfa.frames import rows
from mfa.store import connect, refresh_views, register_artifact, write_table

CAUSES = [
    "data_error",
    "stockout_censoring",
    "promo_missing_or_misforecast",
    "price_change",
    "event_holiday",
    "level_shift",
    "noise_no_action",
]
WINDOW = 8


@dataclass(frozen=True)
class Case:
    case_id: str
    item_id: str
    state_id: str
    cause: str
    as_of_week_idx: int
    detail: str


def eligible_series(sw: pd.DataFrame, as_of: int, min_mean: float = 3.0) -> pd.DataFrame:
    """Series on sale all of the last 26 weeks, mean >= min_mean, no price cut or stockout in the last 8 weeks."""
    recent = sw[(sw["week_idx"] > as_of - 26) & (sw["week_idx"] <= as_of)]
    last8 = recent[recent["week_idx"] > as_of - WINDOW]
    g = recent.groupby(["item_id", "state_id"]).agg(mean=("units", "mean"), on=("on_sale", "all"))
    g8 = last8.groupby(["item_id", "state_id"]).agg(
        promo=("price_cut_flag", "any"), so=("stockout_days", "sum")
    )
    j = g.join(g8)
    ok = j[(j["mean"] >= min_mean) & j["on"] & ~j["promo"] & (j["so"] == 0)]
    return ok.reset_index()


def build_cases(
    sw: pd.DataFrame, cal: pd.DataFrame, as_of: int, per_cause: int, seed: int, prefix: str
) -> tuple[pd.DataFrame, pd.DataFrame, list[Case]]:
    """Return (injected sales_weekly, injected calendar_weekly, cases). Input frames are not modified."""
    rng = np.random.default_rng(seed)
    sw = sw.copy()
    cal = cal.copy()
    elig = eligible_series(sw, as_of)
    n_needed = per_cause * len(CAUSES)
    take = elig.sample(n=min(n_needed, len(elig)), random_state=seed).reset_index(drop=True)
    per = max(1, len(take) // len(CAUSES))
    window = list(range(as_of - WINDOW + 1, as_of + 1))
    # event week: the most recent window week with an event, else plant a SYNTHETIC event 3 weeks before as-of
    ev_weeks = cal[(cal["week_idx"].isin(window)) & (cal["event_days"] > 0)]["week_idx"].tolist()
    if ev_weeks:
        ev_week = int(ev_weeks[-1])
    else:
        ev_week = as_of - 2
        m = cal["week_idx"] == ev_week
        cal.loc[m, "event_names"] = "SYNTHETIC event"
        cal.loc[m, "event_days"] = 1
        cal.loc[m, "ev_national"] = 1
    cases: list[Case] = []
    for k, r in enumerate(rows(take)):
        cause = CAUSES[min(k // per, len(CAUSES) - 1)]
        m = (sw["item_id"] == r.item_id) & (sw["state_id"] == r.state_id)
        w = sw["week_idx"]
        if cause == "data_error":
            wk = int(rng.choice(window[2:-1]))
            sel = m & (w == wk)
            sw.loc[sel, ["units", "unconstrained_units"]] = (
                sw.loc[sel, ["units", "unconstrained_units"]] * 8 + 20
            )
            detail = f"one-week spike x8+20 in week {wk}"
        elif cause == "stockout_censoring":
            wks = window[-3:-1]
            sel = m & w.isin(wks)
            sw.loc[sel, "units"] = 0
            sw.loc[sel, "stockout_days"] = 7
            detail = f"zero sales with 7 stockout days in weeks {wks}"
        elif cause == "promo_missing_or_misforecast":
            wks = window[-3:-1]
            sel = m & w.isin(wks)
            sw.loc[sel, "price"] = sw.loc[sel, "price"] * 0.75
            sw.loc[sel, ["price_cut_flag", "promo_flag"]] = True
            sw.loc[sel, ["units", "unconstrained_units"]] = np.round(
                sw.loc[sel, ["units", "unconstrained_units"]] * 2.5
            )
            detail = f"25% price cut, promo flag, units x2.5 in weeks {wks}"
        elif cause == "price_change":
            wks = window[-4:]
            sel = m & (w >= wks[0])  # lasting: from here on, including later weeks
            sw.loc[sel, "price"] = sw.loc[sel, "price"] * 1.15
            sel4 = m & w.isin(wks)
            sw.loc[sel4, ["units", "unconstrained_units"]] = np.round(
                sw.loc[sel4, ["units", "unconstrained_units"]] * 0.7
            )
            detail = f"regular price +15% from week {wks[0]}, units x0.7"
        elif cause == "event_holiday":
            sel = m & (w == ev_week)
            sw.loc[sel, ["units", "unconstrained_units"]] = np.round(
                sw.loc[sel, ["units", "unconstrained_units"]] * 3
            )
            detail = f"units x3 in event week {ev_week}"
        elif cause == "level_shift":
            wks = window[-6:]
            sel = m & w.isin(wks)
            sw.loc[sel, ["units", "unconstrained_units"]] = np.round(
                sw.loc[sel, ["units", "unconstrained_units"]] * 1.7
            )
            detail = f"sustained level x1.7 over weeks {wks[0]}-{wks[-1]}"
        else:
            detail = "no change (noise negative)"
        cases.append(Case(f"{prefix}{k + 1:03d}", r.item_id, r.state_id, cause, as_of, detail))
    return sw, cal, cases


def write_case_db(
    path: Path, sw: pd.DataFrame, cal: pd.DataFrame, cases: list[Case], as_of_week_idx: int
) -> None:
    """DuckDB copy for the agent: the injected as-of snapshot (`sw`, built by `store.case_frame`), an exceptions
    table of the cases, and views cut at the as-of week from that explicit snapshot (fail-closed contract)."""
    if path.exists():
        path.unlink()
    exc = pd.DataFrame(
        {
            "exception_id": [c.case_id for c in cases],
            "item_id": [c.item_id for c in cases],
            "state_id": [c.state_id for c in cases],
            "rule": "review",
            "revenue_at_risk_usd": np.nan,
            "under_risk_usd": np.nan,
            "over_risk_usd": np.nan,
            "recent_wape": np.nan,
            "recent_bias": np.nan,
            "tracking_signal": np.nan,
        }
    )
    with connect(path) as con:
        write_table(con, "sales_weekly", sw)
        write_table(con, "calendar_weekly", cal)
        write_table(con, "exceptions", exc)
        register_artifact(con, "exceptions", "rootcause-case-db")
        refresh_views(
            con, as_of_week_idx=as_of_week_idx, asof_snapshot=sw.assign(known_as_of_week_idx=as_of_week_idx)
        )
