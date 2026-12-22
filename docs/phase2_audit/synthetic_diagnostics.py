"""Phase 2 audit: isolated diagnostics on SYNTHETIC data only (no real data, no AI, temporary folders).

Each diagnostic states an expected result computed independently (by hand formula or a separate implementation),
the observed result from the project function, and PASS/FAIL. "FAIL" means the observed behaviour differs from the
expectation that the methodology (eval plan v1/v2.3, CLAUDE.md, handbook) implies; it is evidence for the audit, not a
test-suite failure. D9 runs two unit-sized LightGBM backtests on a 5-item SYNTHETIC panel (the same fixture size the
existing unit tests use); nothing is trained on real data.

Run:  env -u MFA_ROOT PYTHONPATH=. uv run python docs/phase2_audit/synthetic_diagnostics.py
Output: docs/phase2_audit/synthetic_diagnostics.json
"""

from __future__ import annotations

import json
import math
import tempfile
import warnings
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd

OUT = Path(__file__).with_name("synthetic_diagnostics.json")
RESULTS: list[dict[str, Any]] = []


def record(did: str, what: str, expected: Any, observed: Any, ok: bool, note: str = "") -> None:
    RESULTS.append({"id": did, "check": what, "expected": expected, "observed": observed,
                    "result": "PASS" if ok else "FAIL", "note": note})


def r(x: float, k: int = 6) -> float | None:
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), k)


# ----------------------------------------------------------------------------------------------------- D1 metrics
def d1_metrics() -> None:
    from mfa.demand_forecasting import metrics as M

    a = np.array([100.0, 200.0, 0.0, 50.0])
    f = np.array([90.0, 240.0, 10.0, 40.0])
    exp = {  # hand calculation
        "wape": 70 / 350, "accuracy": 1 - 70 / 350, "bias": 30 / 350, "mape": (0.1 + 0.2 + 0.2) / 3,
        "mape_excluded": 1, "mae": 70 / 4, "rmse": math.sqrt((100 + 1600 + 100 + 100) / 4),
        "pinball_q0.9_of_f": float(np.mean([0.9 * 10, -0.1 * -40, -0.1 * -10, 0.9 * 10])),
        "coverage_[f-15,f+15]": 0.75,  # 100 in [75,105], 200 not in [225,255], 0 in [-5,25], 50 in [25,55]
    }
    m, ex = M.mape(a, f)
    obs = {"wape": M.wape(a, f), "accuracy": M.accuracy_pct(a, f), "bias": M.bias(a, f), "mape": m,
           "mape_excluded": ex, "mae": "NOT IMPLEMENTED in metrics.py", "rmse": "NOT IMPLEMENTED in metrics.py",
           "pinball_q0.9_of_f": M.pinball(a, f, 0.9), "coverage_[f-15,f+15]": M.coverage(a, f - 15, f + 15)}
    for k in ("wape", "accuracy", "bias", "mape", "mape_excluded", "pinball_q0.9_of_f", "coverage_[f-15,f+15]"):
        record("D1", f"common example {k}", r(exp[k]), r(obs[k]), abs(exp[k] - obs[k]) < 1e-12)
    record("D1", "MAE / RMSE / sMAPE / MASE / RMSSE / interval width / interval score available",
           "functions exist (eval plan v2.3 section 4.1 lists MAE, RMSSE/MASE, interval width as v2 metrics)",
           "absent from mfa/demand_forecasting/metrics.py (grep: no mae/rmse/rmsse/mase/smape/winkler)", False)
    # edge cases
    z = np.zeros(4)
    record("D1", "all-zero actuals: WAPE undefined", "nan (plan v2 4.2: n/a, never 0% or inf)",
           str(M.wape(z, f)), math.isnan(M.wape(z, f)))
    record("D1", "all-zero actuals: accuracy", "nan", str(M.accuracy_pct(z, f)), math.isnan(M.accuracy_pct(z, f)))
    record("D1", "perfect forecast", {"wape": 0.0, "bias": 0.0, "accuracy": 1.0},
           {"wape": M.wape(a, a), "bias": M.bias(a, a), "accuracy": M.accuracy_pct(a, a)},
           M.wape(a, a) == 0 and M.bias(a, a) == 0 and M.accuracy_pct(a, a) == 1)
    big = a * 10
    record("D1", "extreme over-forecast (10x): accuracy floors at 0, bias +900%",
           {"wape": 9.0, "accuracy": 0.0, "bias": 9.0},
           {"wape": r(M.wape(a, big)), "accuracy": M.accuracy_pct(a, big), "bias": r(M.bias(a, big))},
           abs(M.wape(a, big) - 9) < 1e-12 and M.accuracy_pct(a, big) == 0 and abs(M.bias(a, big) - 9) < 1e-12)
    record("D1", "extreme under-forecast (0): WAPE 1, bias -1", {"wape": 1.0, "bias": -1.0},
           {"wape": M.wape(a, z), "bias": M.bias(a, z)}, M.wape(a, z) == 1 and M.bias(a, z) == -1)
    # single high-volume SKU dominates pooled WAPE
    a2, f2 = np.array([1000.0, 1.0, 1.0, 1.0]), np.array([1000.0, 5.0, 5.0, 5.0])
    record("D1", "one high-volume SKU hides 400% error on three small SKUs",
           {"pooled_wape": 12 / 1003, "mean_of_series_wape": (0 + 4 + 4 + 4) / 4},
           {"pooled_wape": r(M.wape(a2, f2)), "mean_of_series_wape": r(np.mean([abs(x - y) / x for x, y in zip(a2, f2, strict=True)]))},
           abs(M.wape(a2, f2) - 12 / 1003) < 1e-12, "WAPE is volume-weighted by design; small series are invisible")
    nanf = f.copy()
    nanf[1] = np.nan
    record("D1", "missing prediction propagates (no silent drop)", "nan", str(M.wape(a, nanf)),
           math.isnan(M.wape(a, nanf)))
    inff = f.copy()
    inff[1] = np.inf
    record("D1", "infinite prediction", "inf (visible)", str(M.wape(a, inff)), M.wape(a, inff) == np.inf)
    negf = np.array([-10.0, 200.0, 0.0, 50.0])
    record("D1", "negative forecast is scored as given (no clipping inside metrics)", r(110 / 350),
           r(M.wape(a, negf)), abs(M.wape(a, negf) - 110 / 350) < 1e-12,
           "models clip at 0 before scoring (lgbm.predict, statsforecast np.maximum, snaive >= 0)")
    # aggregation level: pooled vs per-group average
    g1a, g1f, g2a, g2f = np.array([100.0]), np.array([150.0]), np.array([10.0]), np.array([10.0])
    pooled = M.wape(np.r_[g1a, g2a], np.r_[g1f, g2f])
    record("D1", "pooled WAPE != average of subgroup WAPEs", {"pooled": r(50 / 110), "avg_of_groups": 0.25},
           {"pooled": r(pooled), "avg_of_groups": r((M.wape(g1a, g1f) + M.wape(g2a, g2f)) / 2)},
           abs(pooled - 50 / 110) < 1e-12, "the project always pools (eval_forecast uses wape on masked cells)")
    # intermittent: MAPE excludes zeros, WAPE does not
    ai, fi = np.array([0.0, 0.0, 3.0, 0.0]), np.array([0.7, 0.7, 0.7, 0.7])
    mi, exi = M.mape(ai, fi)
    record("D1", "intermittent series", {"wape": r((0.7 * 3 + 2.3) / 3),
                                         "mape": r(2.3 / 3), "excluded": 3},
           {"wape": r(M.wape(ai, fi)), "mape": r(mi), "excluded": exi},
           abs(M.wape(ai, fi) - (0.7 * 3 + 2.3) / 3) < 1e-12 and exi == 3)
    record("D1", "FVA sign: WAPE(reference) - WAPE(candidate)", 0.05, r(M.fva(0.30, 0.25)),
           abs(M.fva(0.30, 0.25) - 0.05) < 1e-12)
    # bias sign convention
    record("D1", "bias positive = over-forecast", "> 0 for F > A", r(M.bias(np.array([10.0]), np.array([12.0]))),
           M.bias(np.array([10.0]), np.array([12.0])) > 0)


# ------------------------------------------------------------------------------------------------- D2 features
def _toy_arrays(n: int = 2, W: int = 120) -> Any:
    from mfa.feature_engineering.arrays import WeeklyArrays

    t = np.arange(W, dtype=float)
    y = np.stack([t + 100 * i for i in range(n)])
    price = np.full((n, W), 10.0)
    price[:, 98:101] = 8.0  # a price cut covering the origin week 100
    keys = pd.DataFrame({"item_id": [f"I{i}" for i in range(n)], "dept_id": "D", "cat_id": "C",
                         "state_id": ["CA", "TX"][:n]})
    return WeeklyArrays(keys=keys, y=y, y_raw=y.copy(), price=price, promo=np.zeros((n, W), bool),
                        price_cut=np.zeros((n, W), bool), on_sale=np.ones((n, W), bool),
                        stockout_days=np.zeros((n, W)), launch=np.zeros(n, dtype=int), events=np.zeros((W, 4)),
                        snap=np.zeros((n, W)), week_of_year=(np.arange(W) % 52) + 1, wm_yr_wk=np.arange(W),
                        censored=np.ones(n, bool))


def d2_features() -> None:
    from mfa.feature_engineering.build import FEATURES, make_codes, origin_rows, statistical_known

    arr = _toy_arrays()
    T, hs = 100, [1, 8]
    C = arr.cumsum()
    ratio, promo = statistical_known(arr, hs)
    X = origin_rows(arr, C, make_codes(arr), T, hs, np.array(["smooth", "smooth"]), ratio, promo)
    row = dict(zip(FEATURES, X[0].tolist(), strict=True))  # series 0, h = 1
    row8 = dict(zip(FEATURES, X[1].tolist(), strict=True))  # series 0, h = 8
    y = arr.y[0]
    exp = {
        "lag0": y[T], "lag3": y[T - 3], "m4": y[T - 3 : T + 1].mean(), "m13": y[T - 12 : T + 1].mean(),
        "m52": y[T - 51 : T + 1].mean(), "sd13": y[T - 12 : T + 1].std(), "ly_t(h=1)": y[T + 1 - 52],
        "ly_win(h=1)": y[T + 1 - 53 : T + 1 - 50].mean(), "growth": y[T - 12 : T + 1].mean() / y[T - 64 : T - 51].mean(),
        "cur_ratio": 8.0 / 10.0, "known_ratio": 1.0, "ly_t(h=8)": y[T + 8 - 52],
    }
    obs = {"lag0": row["lag0"], "lag3": row["lag3"], "m4": row["m4"], "m13": row["m13"], "m52": row["m52"],
           "sd13": row["sd13"], "ly_t(h=1)": row["ly_t"], "ly_win(h=1)": row["ly_win"], "growth": row["growth"],
           "cur_ratio": row["cur_ratio"], "known_ratio": row["known_ratio"], "ly_t(h=8)": row8["ly_t"]}
    for k in exp:
        record("D2", f"feature {k} at origin T=100 (series 0)", r(exp[k], 4), r(obs[k], 4), abs(exp[k] - obs[k]) < 1e-3)
    latest = max(T, T + 1 - 50 - 1, T + 8 - 52)
    record("D2", "latest week position read by any history feature", f"<= T ({T})", latest, latest <= T,
           "lag0 and every rolling mean INCLUDE the origin week T, which is observed at the end of week T")
    record("D2", "statistical inference ratio: carried-forward last price vs reference price",
           "v1 plan 1 / ADR-004 / A6: 'last observed price carried forward' -> ratio 0.80 here",
           f"known_ratio = {row['known_ratio']} (8-week reference price, i.e. regular price assumed to return)",
           False, "CONFLICTING wording; real-data impact: 0.36% of on-sale origins (dev_window_audit.json)")


# ------------------------------------------------------------------------------------- D3 baselines (synthetic panel)
def _panel(root: Path, bundle: Any) -> Any:
    from mfa.config import load_config
    from mfa.pipeline import load_arrays, step_data

    cfg = load_config(root=root)
    step_data(cfg, download=False, bundle=bundle)
    return load_arrays(cfg), cfg


def d3_baselines(arr: Any) -> None:
    from mfa.demand_forecasting import baselines as bl

    origins = [130, 140]
    fc = bl.simple_baselines(arr, origins, 8)
    pp = bl.planner_proxy_i0(arr, origins, 8, fc["snaive"], 13, [0.5, 2.0])
    ok_s, ok_p, worst = True, True, 0.0
    ex: dict[str, Any] = {}
    for o, T in enumerate(origins):
        a = arr.at(T)
        for i in range(arr.n):
            ma8_lo = max(T - 7, min(int(a.launch[i]), T))
            ma8 = a.y[i, ma8_lo : T + 1].mean()
            cur = a.y[i, T - 12 : T + 1].sum()
            ly = a.y[i, T - 64 : T - 51].sum()
            g = 1.0 if ly <= 0 else min(2.0, max(0.5, cur / ly))
            for h in range(1, 9):
                src = T + h - 52
                want = a.y[i, src] if src >= a.launch[i] else ma8
                ok_s &= abs(fc["snaive"][i, o, h - 1] - want) < 1e-9
                ok_p &= abs(pp[i, o, h - 1] - want * g) < 1e-9
                worst = max(worst, abs(pp[i, o, h - 1] - want * g))
                if i == 0 and o == 0 and h in (1, 8):
                    ex[f"h{h}"] = {"target_pos": T + h, "source_pos_t_minus_52": src, "y_src": r(a.y[i, src], 3),
                                   "growth_cur_13wk_sum": r(cur, 3), "growth_ly_13wk_sum": r(ly, 3),
                                   "growth_clipped": r(g, 4), "planner_proxy_i0": r(pp[i, o, h - 1], 4)}
    record("D3", "seasonal naive = y[target - 52] (target-relative), MA8 fallback before launch", "all cells match",
           "all cells match" if ok_s else "mismatch", ok_s)
    record("D3", "planner_proxy_i0 = snaive x clip(sum y[T-12..T] / sum y[T-64..T-52], 0.5, 2.0); 1 if LY sum = 0",
           "all cells match", f"max abs diff {worst:.2e}", ok_p, json.dumps(ex))
    # pre-launch denominator inflation: an item launched inside the LY window gets growth near the 2.0 cap
    from mfa.feature_engineering.arrays import WeeklyArrays  # noqa: F401  (documentation import)
    record("D3", "naive forecast = y[T] for every h", "flat", "flat" if np.allclose(
        fc["naive"][:, 0, :], arr.at(130).y[:, 130][:, None]) else "not flat",
           np.allclose(fc["naive"][:, 0, :], arr.at(130).y[:, 130][:, None]))


# ------------------------------------------------------------------------------------------------- D4 segmentation
def d4_segmentation() -> None:
    from mfa.demand_forecasting.segment import abc_class, demand_pattern, xyz_class

    w = np.array([[5, 5, 5, 5, 5, 5, 5, 5],      # smooth: ADI 1, CV2 0
                  [1, 9, 2, 8, 1, 9, 2, 8],      # erratic: ADI 1, CV2 high
                  [0, 0, 4, 0, 0, 4, 0, 4],      # intermittent: ADI 8/3=2.67, CV2 0
                  [0, 0, 1, 0, 0, 9, 0, 2],      # lumpy
                  [0, 0, 0, 0, 0, 0, 0, 3],      # 1 non-zero: forced lumpy
                  [0, 0, 0, 0, 0, 0, 0, 0],      # all zero: lumpy
                  [0, 0, 0, 0, 5, 5, 5, 5]],     # launched mid-window: pre-launch zeros make it "intermittent"
                 dtype=float)
    got = demand_pattern(w, 1.32, 0.49).tolist()
    exp = ["smooth", "erratic", "intermittent", "lumpy", "lumpy", "lumpy", "intermittent"]
    record("D4", "Syntetos-Boylan classes on hand series", exp, got, got == exp,
           "row 7 shows pre-launch zeros counted in ADI (a smooth new item becomes intermittent); NPI override "
           "only for < 26 weeks and only in the champion segment, not in the LightGBM 'segment' feature")
    nz = w[1][w[1] > 0]
    record("D4", "CV^2 uses population std (ddof=0) of non-zero sizes", r((nz.std() / nz.mean()) ** 2, 4),
           "same formula in segment.py:25-26", True)
    rev = np.array([50.0, 30.0, 10.0, 5.0, 3.0, 2.0, 0.0, 0.0])
    got_abc = abc_class(rev, [0.80, 0.95]).tolist()
    exp_abc = ["A", "A", "B", "B", "C", "C", "C", "C"]  # share before: 0, .5, .8, .9, .95, .98, 1, 1
    record("D4", "ABC: item crossing a cutoff stays in the higher class; zero revenue = C", exp_abc, got_abc,
           got_abc == exp_abc, "share-before-item < 0.80 -> A; the 30-unit item crosses 0.80 and stays A")
    ties = abc_class(np.array([30.0, 30.0, 40.0]), [0.65, 0.95]).tolist()
    record("D4", "ABC ties broken by input order (stable sort)", ["A", "B", "A"], ties, ties == ["A", "B", "A"],
           "two items with identical revenue (30) land in A and B depending on row order")
    x = xyz_class(np.array([[2, 2, 2, 2], [0, 0, 0, 8], [0, 0, 0, 0]], dtype=float), [0.5, 1.0]).tolist()
    record("D4", "XYZ on all weeks incl. zeros; zero mean -> Z", ["X", "Z", "Z"], x, x == ["X", "Z", "Z"])


# --------------------------------------------------------------------------------------------- D5 conformal (CQR)
def d5_conformal() -> None:
    from mfa.demand_forecasting.conformal import apply_offsets, cqr_offsets

    y = np.array([10.0, 12.0, 8.0, 15.0, 9.0])
    lo, hi = np.full(5, 9.0), np.full(5, 11.0)
    h = np.ones(5, dtype=int)
    score = np.maximum(lo - y, y - hi)  # [-1, 1, 1, 4, 0]
    level = min(1.0, math.ceil((5 + 1) * 0.8) / 5)  # ceil(4.8)/5 = 1.0
    exp_q = float(np.quantile(score, level))
    got = cqr_offsets(y, lo, hi, h, 2, 0.8)
    record("D5", "CQR offset = empirical quantile of max(lo-y, y-hi) at ceil((n+1)c)/n", [exp_q, 0.0],
           got.tolist(), np.allclose(got, [exp_q, 0.0]), "horizon with no calibration rows gets offset 0 (no widening)")
    nl, nh = apply_offsets(np.array([5.0]), np.array([6.0]), np.array([7.0]), np.array([0]), np.array([-2.0]))
    record("D5", "narrowing offset with the point above the raw band: ordering kept, interval collapses",
           {"p10": 7.0, "p90": 7.0, "width": 0.0}, {"p10": float(nl[0]), "p90": float(nh[0]),
                                                     "width": float(nh[0] - nl[0])},
           nl[0] == 7.0 and nh[0] == 7.0,
           "P10 = min(lo - q, point) -> 7; P90 = max(hi + q, point) -> 7: a zero-width 'interval'. The point is "
           "forced inside, so [P10, P90] is not a pure quantile pair; zero-width cells are not counted anywhere")
    nl2, _ = apply_offsets(np.array([1.0]), np.array([6.0]), np.array([4.0]), np.array([0]), np.array([3.0]))
    record("D5", "P10 floored at 0", 0.0, float(nl2[0]), nl2[0] == 0.0)


# ------------------------------------------------------------------------------------------ D6 inventory ledger
def d6_inventory() -> dict[str, Any]:
    from mfa.inventory_simulation.simulate import simulate

    O, H, L, R = 8, 8, 2, 1
    demand = np.array([10.0, 12.0, 8.0, 15.0, 9.0, 11.0, 30.0, 5.0])
    res = SimpleNamespace(actual=demand.reshape(1, O, 1).repeat(H, axis=2),
                          forecasts={"m": np.full((1, O, H), 10.0)}, origins=np.arange(100, 100 + O))
    z, sigma = 1.0, np.full((1, O), 2.0)
    sim = simulate(res, "m", z, L, R, sigma, np.array([6.5]), np.arange(O), 0, 8)  # type: ignore[arg-type]
    # independent ledger: decision at end of week T_s (step s); order placed at step s is usable for demand of
    # step s + L (i.e. week T_s + L + 1); demand of step s = week T_s + 1.
    ss = z * 2.0 * math.sqrt(L + R)
    S = 10.0 * (L + R) + ss
    oh = S  # initial stock assumption of simulate(): order-up-to level at step 0
    orders: dict[int, float] = {}
    trace = []
    served = dem = oh_sum = 0.0
    for s in range(O):
        begin = oh
        # the code orders first (inventory position = on hand + every order not yet received, incl. the receipt
        # due this step), then receives, then serves
        ip_code = oh + sum(q for k, q in orders.items() if k + L >= s)
        q = max(0.0, S - ip_code) if s % R == 0 else 0.0
        orders[s] = q
        rec = orders.get(s - L, 0.0) if s - L >= 0 else 0.0
        avail = begin + rec
        sv = min(avail, demand[s])
        lost = demand[s] - sv
        oh = avail - sv
        served += sv
        dem += demand[s]
        oh_sum += oh
        trace.append({"step": s, "week_of_demand": f"T{s}+1", "begin_on_hand": r(begin, 3), "receipt": r(rec, 3),
                      "available": r(avail, 3), "demand": demand[s], "served": r(sv, 3), "lost_sales": r(lost, 3),
                      "end_on_hand": r(oh, 3), "order_placed_end_of_week": r(q, 3),
                      "on_order_after_step": r(sum(v for k, v in orders.items() if k + L > s), 3),
                      "inventory_position_used_for_order": r(ip_code, 3), "order_up_to_S": r(S, 3),
                      "balance_check(begin+receipt-served-end)": r(begin + rec - sv - oh, 9)})
    record("D6", "independent ledger vs simulate(): fill rate", r(served / dem), r(float(sim.fill_rate[0])),
           abs(served / dem - float(sim.fill_rate[0])) < 1e-9)
    record("D6", "independent ledger vs simulate(): average on-hand", r(oh_sum / O), r(float(sim.avg_on_hand[0])),
           abs(oh_sum / O - float(sim.avg_on_hand[0])) < 1e-9)
    bal = max(abs(t["balance_check(begin+receipt-served-end)"]) for t in trace)
    record("D6", "stock balance reconciles every period; on-hand never negative", "0 and >= 0",
           {"max_balance_error": bal, "min_end_on_hand": min(t["end_on_hand"] for t in trace)},
           bal < 1e-9 and min(t["end_on_hand"] for t in trace) >= 0)
    record("D6", "receipt timing: order placed end of week T arrives end of week T+L (usable week T+L+1)",
           "first non-initial receipt at step L=2 equals order placed at step 0",
           {"order_step0": trace[0]["order_placed_end_of_week"], "receipt_step2": trace[2]["receipt"]},
           trace[0]["order_placed_end_of_week"] == trace[2]["receipt"])
    record("D6", "initial inventory", "explicit, documented assumption",
           "on_hand = S (forecast over L+R + SS) at step 0, with no order and no cost; not in the docstring",
           False, "inventory appears without an order at step 0; the 4-week warm-up hides it from scoring")
    return {"trace": trace, "params": {"L": L, "R": R, "z": z, "sigma": 2.0, "forecast_per_week": 10.0,
                                       "safety_stock": r(ss, 4), "S": r(S, 4)}}


# --------------------------------------------------------------------------------- D7 rolling sigma fallback
def d7_rolling_sigma() -> None:
    from mfa.inventory_simulation.simulate import rolling_sigma

    rng = np.random.default_rng(0)
    O, H = 10, 8
    act = rng.poisson(10, size=(1, O, H)).astype(float)
    res = SimpleNamespace(actual=act, forecasts={"m": np.zeros((1, O, H))}, origins=np.arange(100, 100 + O))
    base = rolling_sigma(res, "m", 2, 26)  # type: ignore[arg-type]
    act2 = act.copy()
    act2[0, 3, 0] = 500.0  # actual of week T+1 for origin 3: NOT known at origin 3
    pert = rolling_sigma(SimpleNamespace(actual=act2, forecasts=res.forecasts, origins=res.origins), "m", 2, 26)  # type: ignore[arg-type]
    record("D7", "rolling_sigma fallback at origin o must not use the week-T+1 actual (unrealized at T)",
           f"sigma[o=3] unchanged ({r(base[0, 3], 4)})", f"sigma[o=3] = {r(pert[0, 3], 4)}",
           abs(base[0, 3] - pert[0, 3]) < 1e-12,
           "fallback branch (fewer than 4 realized errors) reads res.actual[:, o-13:o+1, 0], which includes origin o's "
           "own lag-1 target; outside the fallback the realized-by-T rule is correct (checked at o=8 below)")
    act3 = act.copy()
    act3[0, 8, 1] = 500.0  # lag-2 target of origin 8 (week T+2), not realized at T
    pert3 = rolling_sigma(SimpleNamespace(actual=act3, forecasts=res.forecasts, origins=res.origins), "m", 2, 26)  # type: ignore[arg-type]
    record("D7", "non-fallback branch uses only errors realized by T", f"sigma[o=8] unchanged ({r(base[0, 8], 4)})",
           f"sigma[o=8] = {r(pert3[0, 8], 4)}", abs(base[0, 8] - pert3[0, 8]) < 1e-12)


# ------------------------------------------------------------------------- D8 data-end imputation vs dev end
def d8_data_end_imputation() -> None:
    from mfa.ingestion.availability import AvailabilityIndex

    keys = pd.DataFrame({"item_id": ["I"], "dept_id": ["D"], "cat_id": ["C"], "state_id": ["CA"]})
    W, dev_end = 20, 15  # positions; dev_end = position 15 (week_idx 16); data end = position 19

    def idx(run_weeks: list[tuple[int, int, float, float]]) -> AvailabilityIndex:
        rw = pd.DataFrame(run_weeks, columns=["run_id", "week_idx", "days", "cum_len"]).assign(item_id="I",
                                                                                              state_id="CA")
        runs = pd.DataFrame({"run_id": [1, 2], "lam": [2.0, 2.0], "stratum": ["ge_2.00"] * 2,
                             "lstar_poisson": [7.0, 7.0]})
        return AvailabilityIndex.build(runs, rw, keys, W, "poisson", 28, ["ge_2.00"])

    # run 1: zero run in dev weeks 14-16 (21 days); base: sales resume in week 17; perturbed: run continues 2 weeks
    base = idx([(1, 14, 7, 7), (1, 15, 7, 14), (1, 16, 7, 21)])
    pert = idx([(1, 14, 7, 7), (1, 15, 7, 14), (1, 16, 7, 21), (1, 17, 7, 28), (1, 18, 7, 35)])
    dev_weeks = slice(13, 16)
    b_dev, p_dev = base.weekly_asof(dev_end)[0][0, dev_weeks], pert.weekly_asof(dev_end)[0][0, dev_weeks]
    b_end, p_end = base.weekly_asof(W - 1)[0][0, dev_weeks], pert.weekly_asof(W - 1)[0][0, dev_weeks]
    record("D8", "dev-week estimate as of the dev end is unaffected by later weeks", b_dev.tolist(), p_dev.tolist(),
           np.array_equal(b_dev, p_dev))
    record("D8", "dev-week scoring target (data-end estimate, as the backtest uses) unaffected by post-dev-end zeros",
           b_end.tolist(), p_end.tolist(), np.array_equal(b_end, p_end),
           "the run passes 28 days only in post-dev weeks; on day 29 imputation is withdrawn for EVERY day of the run, "
           "including the dev weeks (A24) - so frozen-week POS changes development scoring targets")
    # run 2: 3 zero days at the end of dev week 16 (below l* = 7); continues 7 days into week 17
    base2 = idx([(2, 16, 3, 3)])
    pert2 = idx([(2, 16, 3, 3), (2, 17, 7, 10)])
    record("D8", "not-yet-flagged run at the dev end: later zeros add imputation to a dev week",
           base2.weekly_asof(W - 1)[0][0, 15].tolist(), pert2.weekly_asof(W - 1)[0][0, 15].tolist(),
           base2.weekly_asof(W - 1)[0][0, 15] == pert2.weekly_asof(W - 1)[0][0, 15])


# ------------------------------------------------------------- D9 end-to-end: post-dev-end perturbation backtest
def d9_backtest_perturbation(tmp: Path) -> Any:
    from mfa.demand_forecasting.backtest import make_windows, run_backtest, select_champion
    from mfa.ingestion.adapters.base import RawBundle
    from mfa.ingestion.synthetic import make_bundle

    bundle = make_bundle(n_items=5, n_weeks=170, seed=7, partial_days=2)
    W = 170
    dcols = [c for c in bundle.sales.columns if c.startswith("d_")]
    wk = np.arange(len(dcols)) // 7
    sales = bundle.sales.copy()
    ca = sales.index[sales["store_id"] == "CA_1"]
    tgt_row = int(sales.loc[ca, dcols].mean(axis=1).idxmax())  # fastest CA_1 seller (imputed stratum)
    in_dev_run = [c for c, w in zip(dcols, wk, strict=True) if 154 <= w <= 156]  # positions 154-156 (dev_end = 156)
    sales.loc[tgt_row, in_dev_run] = 0.0  # 21-day zero run inside the dev window, in BOTH versions
    base_b = RawBundle(sales=sales, calendar=bundle.calendar, prices=bundle.prices)
    post = [c for c, w in zip(dcols, wk, strict=True) if w >= 157]  # after dev_end = position 156
    s2 = sales.copy()
    s2.loc[:, post] = (s2.loc[:, post] * 3).round()
    ext = [c for c, w in zip(dcols, wk, strict=True) if 157 <= w <= 158]
    s2.loc[tgt_row, ext] = 0.0  # the dev-window zero run continues 14 days into post-dev weeks
    pert_b = RawBundle(sales=s2, calendar=bundle.calendar, prices=bundle.prices)
    (arr_b, cfg_b), (arr_p, _) = _panel(tmp / "base", base_b), _panel(tmp / "pert", pert_b)
    win = make_windows(W, cfg_b)
    rb = run_backtest(arr_b, cfg_b, "dev", None, with_statsforecast=False)
    rp = run_backtest(arr_p, cfg_b, "dev", None, with_statsforecast=False)
    fc_diff = max(float(np.nanmax(np.abs(rb.forecasts[k] - rp.forecasts[k]))) for k in rb.forecasts)
    pi_diff = max(float(np.nanmax(np.abs(rb.p10[k] - rp.p10[k]))) + float(np.nanmax(np.abs(rb.p90[k] - rp.p90[k])))
                  for k in rb.p10)
    record("D9", "post-dev-end perturbation: every dev/warm-up forecast unchanged", 0.0, fc_diff, fc_diff == 0.0)
    record("D9", "post-dev-end perturbation: dev P10/P90 unchanged", 0.0, pi_diff, pi_diff == 0.0)
    record("D9", "post-dev-end perturbation: scoring mask unchanged", True, bool(np.array_equal(rb.scored, rp.scored)),
           bool(np.array_equal(rb.scored, rp.scored)))
    m = rb.scored
    nd = int((np.abs(rb.actual[m] - rp.actual[m]) > 1e-9).sum())
    record("D9", "post-dev-end perturbation: scored dev actuals (latest-array target) unchanged", 0, nd, nd == 0,
           "CONFIRMS D8 end-to-end: dev scoring/selection targets depend on post-dev-end POS")
    fo = {k: (rb.final_offsets[k].round(4).tolist(), rp.final_offsets[k].round(4).tolist()) for k in rb.final_offsets}
    same = all(np.allclose(rb.final_offsets[k], rp.final_offsets[k]) for k in rb.final_offsets)
    record("D9", "final_offsets (initial calibration for the test window and the planning cycle) unchanged",
           "identical", {"lgbm base vs perturbed": fo["lgbm"]}, same,
           "the final-offsets mask has no tgt <= dev_end term (backtest.py:318); targets 157-163 enter")
    cb, cp = select_champion(rb), select_champion(rp)
    record("D9", "champion choice under the perturbation", cb, cp, cb == cp,
           "selection uses the latest-array target; with a 5-item panel the choice may or may not move")
    # the planning cycle at the dev end inherits the contaminated offsets
    T = win.dev_end
    cyc_b = run_backtest(arr_b.at(T), cfg_b, "cycle", None, False, initial_offsets=rb.final_offsets, cycle_origin=T)
    cyc_p = run_backtest(arr_p.at(T), cfg_b, "cycle", None, False, initial_offsets=rp.final_offsets, cycle_origin=T)
    d_pt = float(np.max(np.abs(cyc_b.forecasts["lgbm"] - cyc_p.forecasts["lgbm"])))
    d_int = float(np.max(np.abs(cyc_b.p90["lgbm"] - cyc_p.p90["lgbm"])) + np.max(np.abs(cyc_b.p10["lgbm"] -
                                                                                      cyc_p.p10["lgbm"])))
    record("D9", "planning cycle at the dev end: point forecast unchanged", 0.0, d_pt, d_pt == 0.0)
    record("D9", "planning cycle at the dev end: P10/P90 unchanged by post-dev-end actuals", 0.0, r(d_int, 4),
           d_int == 0.0, "cycle intervals (and $ exposure = (P90-P10) x price) depend on weeks after the as-of week")
    return arr_b


# ----------------------------------------------------------------------------------------- D10 statsforecast
def d10_statsforecast() -> None:
    from statsforecast.models import TSB, AutoETS, CrostonOptimized

    rng = np.random.default_rng(1)
    y = rng.poisson(5, 80).astype(float)
    m = AutoETS(season_length=1, model="ZNN").fit(y)
    par = m.model_.get("par") if hasattr(m, "model_") else None
    comp = m.model_.get("components") if hasattr(m, "model_") else None
    record("D10", "AutoETS(ZNN) is genuinely fitted (parameters estimated)", "alpha estimated by likelihood",
           {"components": str(comp), "par": None if par is None else [r(v, 4) for v in np.ravel(par).tolist()[:3]]},
           par is not None, "ZNN = no trend, no seasonality: simple exponential smoothing with automatic error type")
    out: dict[str, Any] = {}
    for name, mdl in (("AutoETS", AutoETS(season_length=1, model="ZNN")), ("CrostonOptimized", CrostonOptimized()),
                      ("TSB(0.1,0.1)", TSB(alpha_d=0.1, alpha_p=0.1))):
        for label, series in (("all_zero_after_launch", np.zeros(60)), ("long_inactivity", np.r_[rng.poisson(3, 30),
                                                                                                  np.zeros(40)])):
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    f = mdl.forecast(y=series.astype(float), h=3)["mean"]
                out[f"{name}/{label}"] = [r(v, 4) for v in np.asarray(f).tolist()]
            except Exception as exc:  # noqa: BLE001 - recording behaviour is the point
                out[f"{name}/{label}"] = f"raises {type(exc).__name__}: {str(exc)[:80]}"
    record("D10", "behaviour on all-zero and long-inactive series (no per-series try/except in baselines.py)",
           "finite forecast or a counted failure", out, all(not isinstance(v, str) for v in out.values()),
           "a raise inside cross_validation would abort the whole baseline step; NaN cells become MA8 silently "
           "(baselines.py:151-153), with no failure count")


# ---------------------------------------------------------------------------------- D11 bootstrap dependence
def d11_bootstrap() -> None:
    rng = np.random.default_rng(3)
    n, O = 400, 32
    c = rng.normal(0, 3.0, O)  # a common weekly shock in the error gap (holiday, event, data issue)
    d = 0.5 + c[None, :] + rng.normal(0, 1.0, (n, O))
    A = np.full((n, O), 10.0)
    E0, EB = d.clip(min=None), np.zeros_like(d)  # gap per cell = d (illustrative)
    gap = lambda idx_s, idx_o: (E0[np.ix_(idx_s, idx_o)].sum() - EB[np.ix_(idx_s, idx_o)].sum()) / A[np.ix_(idx_s, idx_o)].sum()  # noqa: E731
    B = 1000
    s_only = [gap(rng.integers(0, n, n), np.arange(O)) for _ in range(B)]
    two_way = [gap(rng.integers(0, n, n), rng.integers(0, O, O)) for _ in range(B)]
    w1 = np.percentile(s_only, 97.5) - np.percentile(s_only, 2.5)
    w2 = np.percentile(two_way, 97.5) - np.percentile(two_way, 2.5)
    record("D11", "series-only bootstrap interval vs series+origin bootstrap under a common weekly shock",
           "series-only interval narrower (ignores cross-series correlation within a week)",
           {"series_only_width": r(w1, 4), "series_and_origin_width": r(w2, 4), "ratio": r(w2 / w1, 2)}, w1 < w2,
           "ILLUSTRATIVE SYNTHETIC: eval_robustness.paired_bootstrap resamples series only (32 overlapping origins kept "
           "together per series)")


# --------------------------------------------------------------------------------------------- D12 misc
def d12_misc() -> None:
    from mfa.demand_forecasting.segment import PATTERNS

    codes = np.searchsorted(PATTERNS, PATTERNS).tolist()
    record("D12", "segment feature codes from np.searchsorted on the UNSORTED PATTERNS array", "distinct codes",
           dict(zip(PATTERNS.tolist(), codes, strict=True)), len(set(codes)) == 4,
           "searchsorted requires a sorted array; codes are distinct here only by accident (fragile, LOW)")


def main() -> None:
    import os

    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    d1_metrics()
    d2_features()
    d4_segmentation()
    d5_conformal()
    inv = d6_inventory()
    d7_rolling_sigma()
    d8_data_end_imputation()
    with tempfile.TemporaryDirectory(prefix="mfa_phase2_audit_") as td:
        arr_b = d9_backtest_perturbation(Path(td))
        d3_baselines(arr_b)
    d10_statsforecast()
    d11_bootstrap()
    d12_misc()
    out = {"results": RESULTS, "inventory_worked_example": inv,
           "summary": {"PASS": sum(x["result"] == "PASS" for x in RESULTS),
                       "FAIL": sum(x["result"] == "FAIL" for x in RESULTS)}}
    OUT.write_text(json.dumps(out, indent=2, default=str))
    for x in RESULTS:
        print(f"{x['id']:4} {x['result']:4} {x['check']}")
        if x["result"] == "FAIL":
            print(f"          expected={x['expected']}\n          observed={x['observed']}")
    print(out["summary"])


if __name__ == "__main__":
    main()
