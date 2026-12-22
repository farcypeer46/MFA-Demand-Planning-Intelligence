"""Inventory translation, SIMULATED (Layer 2b; eval plan v2.4 14.13, ADR-026).

Periodic review (R, S), lost sales, single echelon, Track A forecasts only. Common settings for every model:
population, demand path (observed POS), opening state, L, R, cost, warm-up and window.

- Decision origins = the dev origins (positions 231..262). Demand week of decision T = T + 1 (observed POS).
- Opening on-hand = (L + R) x mean POS of the `history_weeks` weeks to the start (model-independent; no pipeline).
- Order-up-to S(T) = forecast for T+1..T+L+R + SS(T); SS = z x sigma x sqrt(L + R). Orders placed at the end of week
  T are usable from week T+L+1.
- Sigma (P2-06): std of matured lag-L POS errors (T' + L <= T) over the last `sigma_window` matured origins. With fewer
  than `sigma_min_errors`: sqrt(mean POS of the history weeks to T), from history as known at T.
- Unit cost = last observed price at the start (8-week reference price if missing) x (1 - assumed margin).
- Inputs are validated (P2-26): L + R <= forecast horizon, consecutive origins, finite forecasts and finite
  non-negative demand on cohort cells, positive costs. Invalid values raise; nothing is converted to 0.

Matched achieved fill rate (P2-05): every model runs on a nominal CSL grid; average inventory $ is compared at common
ACHIEVED fill rates (interpolated linearly in z inside the observed range, validated by a direct run).
Every value is SIMULATED: a relative comparison between forecasts, never an actual saving or cash release.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import NormalDist
from typing import Any

import numpy as np
import pandas as pd

from mfa.demand_forecasting.backtest import BacktestResult
from mfa.feature_engineering.arrays import WeeklyArrays
from mfa.feature_engineering.build import ref_price

LABEL = "SIMULATED"


class InventoryInputError(ValueError):
    """Invalid simulation input (P2-26): the run stops instead of converting values to 0."""


def z_value(service_level: float) -> float:
    """Standard normal quantile for a cycle service level (e.g. 0.95 -> 1.645)."""
    return float(NormalDist().inv_cdf(service_level))


def safety_stock(z: float, sigma: np.ndarray, lead_time: int, review: int) -> np.ndarray:
    """SS = z x sigma x sqrt(L + R) (units)."""
    return np.asarray(z * sigma * np.sqrt(lead_time + review))


@dataclass(frozen=True)
class InvSettings:
    """Common simulation settings (identical for every model in one comparison)."""

    lead_time: int
    review: int
    warmup: int
    margin: float
    carrying_rate: float
    history_weeks: int
    sigma_window: int
    sigma_min: int
    opening_multiplier: float
    min_weeks_since_launch: int
    excess_cover: int

    def with_(self, **kw: Any) -> InvSettings:
        return InvSettings(**{**self.__dict__, **kw})


def settings_from(cfg: Any) -> InvSettings:
    inv, fin = cfg.context.inventory, cfg.context.finance
    return InvSettings(
        lead_time=inv.lead_time_weeks,
        review=inv.review_period_weeks,
        warmup=inv.warmup_weeks,
        margin=fin.assumed_gross_margin_pct,
        carrying_rate=fin.annual_carrying_rate,
        history_weeks=inv.history_weeks,
        sigma_window=inv.sigma_window_weeks,
        sigma_min=inv.sigma_min_errors,
        opening_multiplier=inv.opening_cover_multiplier,
        min_weeks_since_launch=inv.min_weeks_since_launch,
        excess_cover=inv.excess_cover_weeks,
    )


@dataclass(frozen=True)
class Population:
    """Cohort, decision steps and model-independent opening state."""

    series: np.ndarray  # bool (n,)
    steps: np.ndarray  # indices into res.origins (decision origins)
    unit_cost: np.ndarray  # (n,)
    opening: np.ndarray  # (n,) opening on-hand units
    no_price_weeks: (
        int  # cohort series-weeks whose demand week has no observed price (demand = POS, policy continues)
    )


def population(arr: WeeklyArrays, res: BacktestResult, st: InvSettings, window: str = "dev") -> Population:
    """Cohort: on sale at the simulation start with a positive origin price, launched >= min weeks before it."""
    steps = np.nonzero(res.window == window)[0]
    if steps.size == 0:
        raise InventoryInputError(f"no {window} origins")
    T0 = int(res.origins[steps[0]])
    a = arr.at(T0)
    price0 = a.price[:, T0]
    cohort = (
        a.on_sale[:, T0] & np.isfinite(price0) & (price0 > 0) & (T0 - a.launch >= st.min_weeks_since_launch)
    )
    cost_price = np.where(np.isfinite(price0) & (price0 > 0), price0, ref_price(a, T0))
    unit_cost = cost_price * (1 - st.margin)
    lo = T0 - st.history_weeks + 1
    mean_hist = np.nanmean(a.y_raw[:, lo : T0 + 1], axis=1)
    opening = (st.lead_time + st.review) * mean_hist * st.opening_multiplier
    tgt = res.origins[steps] + 1
    no_price = int((~arr.on_sale[:, tgt] & cohort[:, None]).sum())
    return Population(
        series=cohort, steps=steps, unit_cost=unit_cost, opening=opening, no_price_weeks=no_price
    )


def validate(res: BacktestResult, models: list[str], pop: Population, st: InvSettings) -> None:
    """P2-26 input checks. Raises InventoryInputError; never converts a value to 0."""
    P = st.lead_time + st.review
    if P > res.H:
        raise InventoryInputError(f"L + R = {P} exceeds the forecast horizon {res.H}")
    org = res.origins[pop.steps]
    if not np.array_equal(np.diff(org), np.ones(len(org) - 1, dtype=org.dtype)):
        raise InventoryInputError("decision origins must be consecutive weeks")
    c = pop.series
    if not c.any():
        raise InventoryInputError("empty cohort")
    demand = res.actual[c][:, pop.steps, 0]
    if not np.isfinite(demand).all() or (demand < 0).any():
        raise InventoryInputError("demand must be finite and non-negative on every cohort cell")
    for m in models:
        f = res.forecasts[m][c][:, pop.steps, :P]
        if not np.isfinite(f).all():
            raise InventoryInputError(f"model {m!r}: non-finite forecast on cohort cells")
    if not (np.isfinite(pop.unit_cost[c]).all() and (pop.unit_cost[c] > 0).all()):
        raise InventoryInputError("unit costs must be positive and finite on the cohort")
    if not np.isfinite(pop.opening[c]).all():
        raise InventoryInputError("opening on-hand must be finite on the cohort")


def matured_sigma(
    res: BacktestResult, arr: WeeklyArrays, model: str, lag: int, steps: np.ndarray, st: InvSettings
) -> tuple[np.ndarray, np.ndarray]:
    """(n, len(steps)) sigma at each decision origin and (n, len(steps)) fallback flags (module docstring, P2-06).

    Errors use eligible cells only (target on sale and launched); lag-L error of origin T' matures at T' + L."""
    n = res.actual.shape[0]
    err = res.actual[:, :, lag - 1] - res.forecasts[model][:, :, lag - 1]
    elig = res.eligible[:, :, lag - 1] if res.eligible is not None else np.isfinite(err)
    err = np.where(elig & np.isfinite(err), err, np.nan)
    sig = np.zeros((n, len(steps)))
    fb = np.zeros((n, len(steps)), dtype=bool)
    mature_at = res.origins + lag
    for k, o in enumerate(steps):
        T = int(res.origins[o])
        avail = np.nonzero(mature_at <= T)[0][-st.sigma_window :]
        e = err[:, avail]
        cnt = np.isfinite(e).sum(axis=1)
        with np.errstate(invalid="ignore"):
            s = np.nanstd(e, axis=1) if avail.size else np.full(n, np.nan)
        hist = arr.y_raw[:, T - st.history_weeks + 1 : T + 1]  # observed POS up to T (known at T)
        fallback = np.sqrt(np.maximum(np.nanmean(hist, axis=1), 0.0))
        use_fb = (cnt < st.sigma_min) | ~np.isfinite(s)
        sig[:, k] = np.where(use_fb, fallback, s)
        fb[:, k] = use_fb
    return sig, fb


@dataclass
class SimResult:
    """Simulated outcomes per cohort series over the scored weeks (SIMULATED)."""

    demand: np.ndarray
    served: np.ndarray
    avg_on_hand: np.ndarray
    avg_inventory_usd: np.ndarray
    avg_safety_stock_usd: np.ndarray
    no_loss_weeks: np.ndarray
    scored_weeks: int
    excess_units: np.ndarray
    ledger: pd.DataFrame = field(default_factory=pd.DataFrame)

    def totals(self, st: InvSettings) -> dict[str, float]:
        d, s = float(self.demand.sum()), float(self.served.sum())
        inv = float(self.avg_inventory_usd.sum())
        n = len(self.demand)
        return {
            "fill_rate": s / d if d > 0 else float("nan"),
            "cycle_service": float(self.no_loss_weeks.sum() / (n * self.scored_weeks))
            if n and self.scored_weeks
            else float("nan"),
            "avg_inventory_usd": inv,
            "carrying_cost_usd": inv * st.carrying_rate * self.scored_weeks / 52.0,
            "safety_stock_usd": float(self.avg_safety_stock_usd.sum()),
            "weeks_of_cover": float(
                self.avg_on_hand.sum() / max(float(self.demand.sum()) / max(self.scored_weeks, 1), 1e-12)
            ),
            "excess_units": float(self.excess_units.sum()),
            "lost_units": d - s,
            "series": float(n),
            "scored_weeks": float(self.scored_weeks),
        }


def simulate(
    res: BacktestResult,
    model: str,
    z: float,
    pop: Population,
    sigma: np.ndarray,
    st: InvSettings,
    ledger: bool = False,
) -> SimResult:
    """(R, S) lost-sales simulation for the cohort (module docstring). `sigma` is (n, steps)."""
    c = pop.series
    idx = np.nonzero(c)[0]
    n = len(idx)
    P = st.lead_time + st.review
    cost = pop.unit_cost[idx]
    on_hand = pop.opening[idx].copy()
    pipeline: dict[int, np.ndarray] = {}
    served_sum, demand_sum, oh_sum = np.zeros(n), np.zeros(n), np.zeros(n)
    inv_usd, ss_usd, no_loss = np.zeros(n), np.zeros(n), np.zeros(n)
    hist: list[np.ndarray] = []
    led: list[dict[str, float]] = []
    scored = 0
    for k, o in enumerate(pop.steps):
        begin = on_hand.copy()
        fc = res.forecasts[model][idx, o, :P].sum(axis=1)
        ss = safety_stock(z, sigma[idx, k], st.lead_time, st.review)
        order = np.zeros(n)
        if k % st.review == 0:
            ip = on_hand + sum(pipeline.values(), np.zeros(n))
            order = np.maximum(0.0, fc + ss - ip)
            due = k + st.lead_time + 1
            pipeline[due] = pipeline.get(due, np.zeros(n)) + order
        receipt = pipeline.pop(k + 1, np.zeros(n))
        on_hand = on_hand + receipt
        d = res.actual[idx, o, 0]
        sv = np.minimum(on_hand, d)
        on_hand = on_hand - sv
        if ledger:
            led.append(
                {
                    "step": k,
                    "origin_position": int(res.origins[o]),
                    "demand_position": int(res.origins[o]) + 1,
                    "on_hand_begin": float(begin.sum()),
                    "order_up_to": float((fc + ss).sum()),
                    "order": float(order.sum()),
                    "receipt": float(receipt.sum()),
                    "demand": float(d.sum()),
                    "served": float(sv.sum()),
                    "lost": float((d - sv).sum()),
                    "on_hand_end": float(on_hand.sum()),
                    "inventory_usd_end": float((on_hand * cost).sum()),
                    "scored": bool(k >= st.warmup),
                }
            )
        if k >= st.warmup:
            scored += 1
            served_sum += sv
            demand_sum += d
            oh_sum += on_hand
            inv_usd += on_hand * cost
            ss_usd += ss * cost
            no_loss += (d - sv) <= 1e-12
            hist.append(on_hand.copy())
    weeks = max(scored, 1)
    avg_d = demand_sum / weeks
    excess = (
        np.maximum(0.0, np.stack(hist, axis=1) - st.excess_cover * avg_d[:, None]).mean(axis=1)
        if hist
        else np.zeros(n)
    )
    return SimResult(
        demand=demand_sum,
        served=served_sum,
        avg_on_hand=oh_sum / weeks,
        avg_inventory_usd=inv_usd / weeks,
        avg_safety_stock_usd=ss_usd / weeks,
        no_loss_weeks=no_loss,
        scored_weeks=scored,
        excess_units=excess,
        ledger=pd.DataFrame(led),
    )


def opening_value(pop: Population) -> float:
    """Opening inventory value (units x unit cost) over the cohort, shown in the ledger (A40)."""
    c = pop.series
    return float((pop.opening[c] * pop.unit_cost[c]).sum())


def grid_runs(
    res: BacktestResult,
    arr: WeeklyArrays,
    models: list[str],
    grid: list[float],
    st: InvSettings,
    window: str = "dev",
) -> tuple[pd.DataFrame, Population, dict[str, np.ndarray]]:
    """Every model at every nominal CSL of the grid on the common population."""
    pop = population(arr, res, st, window)
    validate(res, models, pop, st)
    sigmas: dict[str, np.ndarray] = {}
    rows_: list[dict[str, Any]] = []
    for m in models:
        sig, fb = matured_sigma(res, arr, m, st.lead_time, pop.steps, st)
        sigmas[m] = sig
        for csl in grid:
            r = simulate(res, m, z_value(csl), pop, sig, st)
            rows_.append(
                {
                    "model": m,
                    "nominal_csl": csl,
                    "z": z_value(csl),
                    **r.totals(st),
                    "sigma_fallback_share": float(fb[pop.series].mean()),
                    "label": LABEL,
                }
            )
    return pd.DataFrame(rows_), pop, sigmas


def match_fill_rate(grid: pd.DataFrame, target: float) -> dict[str, Any]:
    """Interpolate z and inventory at an achieved fill rate (linear in z, first bracketing pair, no extrapolation)."""
    g = grid.sort_values("z").reset_index(drop=True)
    f, z, inv = g["fill_rate"].to_numpy(), g["z"].to_numpy(), g["avg_inventory_usd"].to_numpy()
    monotone = bool(np.all(np.diff(f) >= -1e-12))
    out: dict[str, Any] = {
        "target": target,
        "monotone_grid": monotone,
        "min_fill": float(f.min()),
        "max_fill": float(f.max()),
    }
    if target < f.min() or target > f.max():
        return {**out, "available": False, "reason": "target outside the achieved range (no extrapolation)"}
    for i in range(len(f) - 1):
        lo, hi = f[i], f[i + 1]
        if min(lo, hi) <= target <= max(lo, hi):
            w = 0.0 if hi == lo else (target - lo) / (hi - lo)
            return {
                **out,
                "available": True,
                "bracket_non_monotone": bool(hi < lo),
                "z": float(z[i] + w * (z[i + 1] - z[i])),
                "interpolated_inventory_usd": float(inv[i] + w * (inv[i + 1] - inv[i])),
                "bracket_z": [float(z[i]), float(z[i + 1])],
                "bracket_fill": [float(lo), float(hi)],
            }
    return {**out, "available": False, "reason": "no bracketing pair"}


def matched_table(
    res: BacktestResult,
    arr: WeeklyArrays,
    models: list[str],
    grid: list[float],
    targets: list[float],
    st: InvSettings,
    tolerance_pp: float,
    window: str = "dev",
) -> tuple[pd.DataFrame, pd.DataFrame, Population]:
    """Grid runs plus, per model and target, the interpolated z, the direct-run check and its inventory."""
    g, pop, sigmas = grid_runs(res, arr, models, grid, st, window)
    rows_: list[dict[str, Any]] = []
    for m in models:
        for t in targets:
            mt = match_fill_rate(g[g["model"] == m], t)
            row: dict[str, Any] = {
                "model": m,
                **{k: v for k, v in mt.items() if k not in ("bracket_z", "bracket_fill")},
            }
            if mt.get("available"):
                r = simulate(res, m, mt["z"], pop, sigmas[m], st).totals(st)
                row.update(
                    {
                        "direct_fill_rate": r["fill_rate"],
                        "direct_minus_target_pp": 100 * (r["fill_rate"] - t),
                        "direct_within_tolerance": bool(abs(100 * (r["fill_rate"] - t)) <= tolerance_pp),
                        "direct_avg_inventory_usd": r["avg_inventory_usd"],
                        "direct_carrying_cost_usd": r["carrying_cost_usd"],
                        "direct_cycle_service": r["cycle_service"],
                        "direct_weeks_of_cover": r["weeks_of_cover"],
                        "direct_safety_stock_usd": r["safety_stock_usd"],
                    }
                )
            row["label"] = LABEL
            rows_.append(row)
    return g, pd.DataFrame(rows_), pop


def tradeoff_table(
    res: BacktestResult,
    arr: WeeklyArrays,
    models: list[str],
    service_levels: list[float],
    st: InvSettings,
    window: str = "dev",
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Nominal-service-level table (reporting compatibility) plus simulated fill rate by segment at nominal 95%.

    Comparisons between models must use `matched_table` (common achieved fill rate), never this table alone."""
    g, pop, sigmas = grid_runs(res, arr, models, service_levels, st, window)
    g = g.rename(columns={"nominal_csl": "service_level_target"})
    seg_rows: list[dict[str, Any]] = []
    first_seg = res.segment[:, pop.steps[0]]
    idx = np.nonzero(pop.series)[0]
    for m in models:
        r = simulate(res, m, z_value(0.95), pop, sigmas[m], st)
        for sgm in sorted({str(x) for x in first_seg[idx]}):
            mm = first_seg[idx] == sgm
            d, s_ = r.demand[mm].sum(), r.served[mm].sum()
            seg_rows.append(
                {
                    "model": m,
                    "segment": sgm,
                    "nominal_csl": 0.95,
                    "simulated_fill_rate": float(s_ / d) if d > 0 else np.nan,
                    "series": int(mm.sum()),
                    "label": LABEL,
                }
            )
    return g, pd.DataFrame(seg_rows)
