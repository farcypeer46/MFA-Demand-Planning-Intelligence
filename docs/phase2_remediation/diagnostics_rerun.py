"""Phase 2 remediation, Checkpoint J: re-run the 9 diagnostics that FAILED in the Phase 2 audit, on SYNTHETIC data.

Same fixtures and expectations as docs/phase2_audit/synthetic_diagnostics.py (historical; its JSON is never
overwritten), ported to the remediated API. Where v2.4 changed the method so that the original check no longer
applies, the row says SUPERSEDED and names the registered decision; it is not counted as PASS.

Run:  env -u MFA_ROOT PYTHONPATH=. uv run python docs/phase2_remediation/diagnostics_rerun.py
Output: docs/phase2_remediation/diagnostics_rerun.json
"""

from __future__ import annotations

import json
import math
import tempfile
import warnings
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

OUT = Path(__file__).with_name("diagnostics_rerun.json")
RESULTS: list[dict[str, Any]] = []


def record(did: str, what: str, expected: Any, observed: Any, status: str, note: str = "") -> None:
    RESULTS.append({"id": did, "check": what, "expected": expected, "observed": observed, "result": status, "note": note})


def ok(b: bool) -> str:
    return "PASS" if b else "FAIL"


def r(x: float, k: int = 6) -> float | None:
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), k)


# D1: metric set -----------------------------------------------------------------------------------------------------
def d1() -> None:
    from mfa.demand_forecasting import metrics as M
    from mfa.model_validation import phase2_eval

    a = np.array([100.0, 200.0, 0.0, 50.0])
    f = np.array([90.0, 240.0, 10.0, 40.0])
    lo, hi = f - 15, f + 15
    exp_mae = 70 / 4
    exp_rmse = math.sqrt((100 + 1600 + 100 + 100) / 4)
    # Winkler (alpha 0.2): width 30 per row + (2/0.2) x distance outside: row 2 actual 200 < lo 225 -> 10 x 25
    exp_winkler = 4 * 30 + 10 * 25
    s = M.interval_summary(a, lo, hi, f, 0.2)
    obs = {"mae": M.mae(a, f), "rmse": M.rmse(a, f), "winkler_sum": M.winkler_sum(a, lo, hi, 0.2),
           "mean_width": s["mean_width"], "scaled_errors": hasattr(phase2_eval, "scaled_errors")}
    exp = {"mae": exp_mae, "rmse": exp_rmse, "winkler_sum": exp_winkler, "mean_width": 30.0, "scaled_errors": True}
    good = all(abs(float(obs[k]) - float(exp[k])) < 1e-9 for k in ("mae", "rmse", "winkler_sum", "mean_width")) and obs["scaled_errors"]
    record("D1", "MAE / RMSE / interval width / interval score / RMSSE-MASE available and correct on the hand example",
           exp, {k: (r(v) if isinstance(v, float) else v) for k, v in obs.items()}, ok(good),
           "sMAPE is not a registered metric (v2.3 4.1 / v2.4 14.10) and is not implemented")


# D2: statistical inference price ratio -------------------------------------------------------------------------------
def d2() -> None:
    from mfa.feature_engineering.build import FEATURES_A, SCENARIO_FEATURES

    absent = not ({"known_ratio", "known_promo"} & set(FEATURES_A))
    record("D2", "statistical inference ratio: carried-forward last price vs reference price",
           "Track A carries no target-week price covariate (v2.4 14.4, ADR-022)",
           {"known_ratio_in_FEATURES_A": not absent, "known_ratio_only_in_scenario_model": "known_ratio" in SCENARIO_FEATURES},
           "SUPERSEDED" if absent else "FAIL",
           "the original conflict (carried-forward vs reference price at I0) no longer arises: the Track A models have "
           "no target-week price feature; the price at the origin enters only as cur_ratio (observed at T)")


# D6: initial inventory ---------------------------------------------------------------------------------------------
def d6(res: Any, arr: Any, cfg: Any) -> None:
    from mfa.inventory_simulation import simulate as inv

    st = inv.settings_from(cfg)
    pop = inv.population(arr, res, st)
    T0 = int(res.origins[pop.steps[0]])
    hist = arr.at(T0).y_raw[:, T0 - st.history_weeks + 1 : T0 + 1]
    exp = (st.lead_time + st.review) * np.nanmean(hist, axis=1) * st.opening_multiplier
    c = pop.series
    same = bool(np.allclose(pop.opening[c], exp[c]))
    documented = "Opening on-hand" in (inv.__doc__ or "")
    value = inv.opening_value(pop)
    record("D6", "initial inventory", "explicit, documented, model-independent opening state, valued in the ledger",
           {"opening_matches_formula": same, "documented_in_module_docstring": documented,
            "opening_value_usd_SIMULATED": r(value, 2), "cohort_series": int(c.sum())},
           ok(same and documented and value > 0),
           "opening = (L + R) x mean POS of history_weeks before the start x multiplier (A40); identical for every model")


# D7: sigma uses only matured errors ------------------------------------------------------------------------------------
def d7(res: Any, arr: Any, cfg: Any) -> None:
    from mfa.inventory_simulation import simulate as inv

    st = inv.settings_from(cfg)
    pop = inv.population(arr, res, st)
    model = "lgbm"
    base, _ = inv.matured_sigma(res, arr, model, st.lead_time, pop.steps, st)
    k = 3
    o = int(pop.steps[k])
    pert_actual = res.actual.copy()
    pert_actual[:, o, 0] = 500.0  # week T+1 target of origin o: not realized at T
    for lag in range(st.lead_time):  # every target of origins whose lag-L error has not matured by T
        late = np.nonzero(res.origins + st.lead_time > res.origins[o])[0]
        pert_actual[:, late, lag] = 500.0
    saved = res.actual
    res.actual = pert_actual
    try:
        pert, _ = inv.matured_sigma(res, arr, model, st.lead_time, pop.steps, st)
    finally:
        res.actual = saved
    d = float(np.max(np.abs(base[:, k] - pert[:, k])))
    record("D7", "inventory sigma at decision origin T must not use any error unrealized at T (fallback included)",
           0.0, r(d, 9), ok(d == 0.0), "rolling_sigma replaced by matured_sigma (P2-06): T' + L <= T; fallback from POS up to T")
    # control (the check can fail): a matured lag-L error of an earlier origin must move sigma at step k
    matured_o = int(np.nonzero(res.origins + st.lead_time <= res.origins[o])[0][-1])
    ctrl = res.actual.copy()
    ctrl[:, matured_o, st.lead_time - 1] += 300.0
    res.actual = ctrl
    try:
        moved, fb = inv.matured_sigma(res, arr, model, st.lead_time, pop.steps, st)
    finally:
        res.actual = saved
    non_fb = ~fb[:, k] & pop.series
    dc = float(np.max(np.abs(base[non_fb, k] - moved[non_fb, k]))) if non_fb.any() else 0.0
    record("D7", "control: a matured error does move sigma (the check is not vacuous)", "> 0", r(dc, 6),
           ok(dc > 0), f"{int(non_fb.sum())} cohort series outside the fallback at step {k}")


# D8: scoring target as of the dev end ---------------------------------------------------------------------------------
def d8() -> None:
    from mfa.ingestion.availability import AvailabilityIndex

    keys = pd.DataFrame({"item_id": ["I"], "dept_id": ["D"], "cat_id": ["C"], "state_id": ["CA"]})
    W, dev_end = 20, 15

    def idx(run_weeks: list[tuple[int, int, float, float]]) -> AvailabilityIndex:
        rw = pd.DataFrame(run_weeks, columns=["run_id", "week_idx", "days", "cum_len"]).assign(item_id="I", state_id="CA")
        runs = pd.DataFrame({"run_id": [1, 2], "lam": [2.0, 2.0], "stratum": ["ge_2.00"] * 2, "lstar_poisson": [7.0, 7.0]})
        return AvailabilityIndex.build(runs, rw, keys, W, "poisson", 28, ["ge_2.00"])

    base = idx([(1, 14, 7, 7), (1, 15, 7, 14), (1, 16, 7, 21)])
    pert = idx([(1, 14, 7, 7), (1, 15, 7, 14), (1, 16, 7, 21), (1, 17, 7, 28), (1, 18, 7, 35)])
    dev_weeks = slice(13, 16)
    b, p = base.weekly_asof(dev_end)[0][0, dev_weeks], pert.weekly_asof(dev_end)[0][0, dev_weeks]
    record("D8", "dev-week scoring target (as the remediated backtest computes it: estimate as of the dev end) unaffected by post-dev-end zeros",
           b.tolist(), p.tolist(), ok(bool(np.array_equal(b, p))),
           "primary target is now observed POS (ADR-021); the secondary estimate uses the dev-end vintage (P2-03)")
    base2 = idx([(2, 16, 3, 3)])
    pert2 = idx([(2, 16, 3, 3), (2, 17, 7, 10)])
    b2, p2 = float(base2.weekly_asof(dev_end)[0][0, 15]), float(pert2.weekly_asof(dev_end)[0][0, 15])
    record("D8", "not-yet-flagged run at the dev end: later zeros add no imputation to a dev week (dev-end vintage)",
           b2, p2, ok(b2 == p2))


# D9: end-to-end post-dev-end perturbation -----------------------------------------------------------------------------
def _cfg(root: Path, W: int) -> Any:
    from mfa.config import load_config

    cfg = load_config(root=root)
    bt = cfg.settings.backtest.model_copy(update={"registered_weeks": W})
    return cfg.model_copy(update={"settings": cfg.settings.model_copy(update={"backtest": bt})})


def d9(tmp: Path) -> tuple[Any, Any, Any]:
    from mfa.demand_forecasting.backtest import make_windows, run_backtest
    from mfa.demand_forecasting.champion import fixed_champion, forward_champion
    from mfa.ingestion.adapters.base import RawBundle
    from mfa.ingestion.synthetic import make_bundle
    from mfa.pipeline import load_arrays, step_data

    W = 170
    bundle = make_bundle(n_items=5, n_weeks=W, seed=7, partial_days=2)
    dcols = [c for c in bundle.sales.columns if c.startswith("d_")]
    wk = np.arange(len(dcols)) // 7
    sales = bundle.sales.copy()
    ca = sales.index[sales["store_id"] == "CA_1"]
    tgt_row = int(sales.loc[ca, dcols].mean(axis=1).idxmax())
    sales.loc[tgt_row, [c for c, w in zip(dcols, wk, strict=True) if 154 <= w <= 156]] = 0.0
    base_b = RawBundle(sales=sales, calendar=bundle.calendar, prices=bundle.prices)
    s2 = sales.copy()
    post = [c for c, w in zip(dcols, wk, strict=True) if w >= 157]
    s2.loc[:, post] = (s2.loc[:, post] * 3).round()
    s2.loc[tgt_row, [c for c, w in zip(dcols, wk, strict=True) if 157 <= w <= 158]] = 0.0
    pert_b = RawBundle(sales=s2, calendar=bundle.calendar, prices=bundle.prices)
    out = []
    for name, b in (("base", base_b), ("pert", pert_b)):
        cfg = _cfg(tmp / name, W)
        step_data(cfg, download=False, bundle=b)
        arr = load_arrays(cfg)
        res = run_backtest(arr, cfg, "dev", None, with_statsforecast=False, track_b=False)
        forward_champion(res, cfg, make_windows(W, cfg).dev_end, allow_missing=True)
        out.append((arr, cfg, res))
    (arr_b, cfg_b, rb), (arr_p, _, rp) = out
    m = rb.scored
    nd = int((np.abs(rb.actual[m] - rp.actual[m]) > 1e-9).sum())
    nd_est = int((np.abs(rb.actual_est[m] - rp.actual_est[m]) > 1e-9).sum())
    record("D9", "post-dev-end perturbation: scored dev targets unchanged (POS primary and dev-end estimate)",
           {"pos": 0, "estimate": 0}, {"pos": nd, "estimate": nd_est}, ok(nd == 0 and nd_est == 0))
    same = all(np.array_equal(rb.final_offsets[k], rp.final_offsets[k]) for k in rb.final_offsets)
    record("D9", "final_offsets (initial calibration for the test window and the planning cycle) unchanged",
           "identical", {k: bool(np.array_equal(rb.final_offsets[k], rp.final_offsets[k])) for k in rb.final_offsets},
           ok(same), "final offsets use matured cells only, c = dev end (P2-01)")
    T = make_windows(W, cfg_b).dev_end
    cyc = []
    for arr, res in ((arr_b, rb), (arr_p, rp)):
        c = run_backtest(arr.at(T), cfg_b, "cycle", None, with_statsforecast=False, initial_offsets=res.final_offsets,
                         cycle_origin=T, track_b=False)
        fixed_champion(c, cfg_b, res.champion_choices[T], history=res)
        cyc.append(c)
    d_int = max(float(np.nanmax(np.abs(cyc[0].p10[k] - cyc[1].p10[k])) + np.nanmax(np.abs(cyc[0].p90[k] - cyc[1].p90[k])))
                for k in ("lgbm", "champion"))
    record("D9", "planning cycle at the dev end: P10/P90 unchanged by post-dev-end actuals", 0.0, r(d_int, 9), ok(d_int == 0.0))
    return rb, arr_b, cfg_b


def main() -> None:
    warnings.filterwarnings("ignore")
    d1()
    d2()
    d8()
    with tempfile.TemporaryDirectory() as t:
        res, arr, cfg = d9(Path(t))
        d6(res, arr, cfg)
        d7(res, arr, cfg)
    order = {"D1": 0, "D2": 1, "D6": 2, "D7": 3, "D8": 4, "D9": 5}
    RESULTS.sort(key=lambda x: order[x["id"]])
    summary = {k: sum(x["result"] == k for x in RESULTS) for k in ("PASS", "FAIL", "SUPERSEDED")}
    OUT.write_text(json.dumps({"label": "SYNTHETIC diagnostics re-run (Phase 2 remediation, Checkpoint J)",
                               "original": "docs/phase2_audit/synthetic_diagnostics.json (9 FAIL rows; unchanged)",
                               "summary": summary, "results": RESULTS}, indent=2, default=str))
    for x in RESULTS:
        print(f"{x['result']:10s} {x['id']} {x['check']}")  # noqa: T201
    print(summary)  # noqa: T201


if __name__ == "__main__":
    main()
