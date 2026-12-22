"""Phase 2 remediation, Checkpoint L: independent numerical validation (P2-12).

Recomputes key numbers of a phase2-dev run from the raw M5 CSVs with separate code. It imports no production metric,
feature, baseline or segmentation function. The only project import is the BacktestResult class, needed to unpickle
the run's forecasts (the object under test).

Data access: sales columns d_1..d_1848 only (week_idx <= 264); sell prices filtered in the DuckDB CSV scan to
wm_yr_wk <= 11603; the calendar (allowed metadata) in full. No frozen sales or prices are read.

Run:  env -u MFA_ROOT PYTHONPATH=. uv run python docs/phase2_remediation/independent_validation.py runs/<phase2-dev run id>
Output: docs/phase2_remediation/independent_validation.json
"""

from __future__ import annotations

import json
import math
import pickle
import sys
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"
OUT = Path(__file__).with_name("independent_validation.json")
DEV_WEEKS = 264  # week_idx 1..264 = positions 0..263
DEV_DAYS = DEV_WEEKS * 7  # d_1..d_1848
DEV_LAST_WK = 11603
CATS = ("HOBBIES", "HOUSEHOLD")
ROWS: list[dict[str, Any]] = []


def check(cid: str, what: str, expected: Any, observed: Any, ok: bool, note: str = "") -> None:
    ROWS.append({"id": cid, "check": what, "expected": expected, "observed": observed, "result": "PASS" if ok else "FAIL", "note": note})


def rnd(x: float, k: int = 9) -> float:
    return round(float(x), k)


# --- raw data (development part only) -------------------------------------------------------------------------------
def load_raw() -> dict[str, Any]:
    head = pd.read_csv(RAW / "sales_train_evaluation.csv", nrows=0).columns
    ids = ["id", "item_id", "dept_id", "cat_id", "store_id", "state_id"]
    dcols = [f"d_{k}" for k in range(1, DEV_DAYS + 1)]
    assert all(c in head for c in dcols)
    sales = pd.read_csv(RAW / "sales_train_evaluation.csv", usecols=ids + dcols)
    sales = sales[sales["cat_id"].isin(CATS)].reset_index(drop=True)
    cal = pd.read_csv(RAW / "calendar.csv")
    con = duckdb.connect()
    prices = con.execute(
        f"SELECT store_id, item_id, wm_yr_wk, sell_price FROM read_csv_auto('{RAW / 'sell_prices.csv'}') "
        f"WHERE wm_yr_wk <= {DEV_LAST_WK}"
    ).df()
    con.close()
    weeks_all = np.sort(cal["wm_yr_wk"].unique())  # 277 registered positions
    pos_of_wk = {int(w): i for i, w in enumerate(weeks_all)}
    d2wk = dict(zip(cal["d"], cal["wm_yr_wk"], strict=True))
    day_pos = np.array([pos_of_wk[int(d2wk[c])] for c in dcols])
    assert day_pos.max() == DEV_WEEKS - 1 and (np.bincount(day_pos) == 7).all()
    units_d = sales[dcols].to_numpy(dtype=float)
    units_w = np.add.reduceat(units_d, np.arange(0, DEV_DAYS, 7), axis=1)  # store-item x 264
    # store-week prices (NaN when not listed)
    sales_key = sales["store_id"] + "|" + sales["item_id"]
    row_of = {k: i for i, k in enumerate(sales_key)}
    price_w = np.full(units_w.shape, np.nan)
    pk = prices["store_id"] + "|" + prices["item_id"]
    keep = pk.isin(row_of)
    rr = pk[keep].map(row_of).to_numpy()
    cc = prices.loc[keep, "wm_yr_wk"].map(pos_of_wk).to_numpy()
    price_w[rr, cc] = prices.loc[keep, "sell_price"].to_numpy()
    revenue_w = np.where(np.isfinite(price_w), units_w * np.nan_to_num(price_w), 0.0)
    psum_w = np.nan_to_num(price_w)
    listed_w = np.isfinite(price_w)
    # item x state aggregation
    g = sales[["item_id", "state_id"]].copy()
    keys = g.drop_duplicates().sort_values(["item_id", "state_id"]).reset_index(drop=True)
    gi = g.merge(keys.reset_index(), on=["item_id", "state_id"], how="left")["index"].to_numpy()
    n = len(keys)

    def agg(x: np.ndarray) -> np.ndarray:
        out = np.zeros((n, x.shape[1]))
        np.add.at(out, gi, x)
        return out

    pcnt = agg(listed_w.astype(float))
    with np.errstate(invalid="ignore", divide="ignore"):
        price_state = np.where(pcnt > 0, agg(psum_w) / np.where(pcnt > 0, pcnt, 1), np.nan)
    return {"keys": keys, "y": agg(units_w), "revenue": agg(revenue_w), "on_sale": pcnt > 0, "price_state": price_state,
            "n_store_rows": len(sales), "price_rows": len(prices), "max_price_wk": int(prices["wm_yr_wk"].max())}


def align(raw: dict[str, Any], res: Any) -> np.ndarray:
    k = raw["keys"].reset_index().merge(res.keys[["item_id", "state_id"]].reset_index(names="r"), on=["item_id", "state_id"], how="right")
    assert k["index"].notna().all() and len(k) == len(raw["keys"])
    return k["index"].to_numpy(dtype=int)  # raw row for each result row


# --- checks ---------------------------------------------------------------------------------------------------------
def v_hand_example() -> None:
    A, F = [100.0, 200.0, 0.0, 50.0], [90.0, 240.0, 10.0, 40.0]
    abs_err = sum(abs(a - f) for a, f in zip(A, F, strict=True))
    sa = sum(A)
    signed = sum(f - a for a, f in zip(A, F, strict=True))
    mae = abs_err / len(A)
    rmse = math.sqrt(sum((a - f) ** 2 for a, f in zip(A, F, strict=True)) / len(A))
    got = {"abs_error_sum": abs_err, "actual_sum": sa, "wape": abs_err / sa, "accuracy": 1 - abs_err / sa,
           "signed_error": signed, "bias": signed / sa, "mae": mae, "rmse": rmse}
    exp = {"abs_error_sum": 70, "actual_sum": 350, "wape": 0.20, "accuracy": 0.80, "signed_error": 30,
           "bias": 30 / 350, "mae": 17.5, "rmse": math.sqrt(475)}
    check("L1", "hand-calculated metric example (plan v2.4 14.10)", exp, got, all(abs(got[k] - exp[k]) < 1e-12 for k in exp))


def v_actuals(raw: dict[str, Any], res: Any, rows: np.ndarray) -> np.ndarray:
    y = raw["y"][rows]
    tgt = res.origins[:, None] + np.arange(1, res.H + 1)[None, :]
    inside = tgt <= DEV_WEEKS - 1
    A = np.where(inside[None], y[:, np.minimum(tgt, DEV_WEEKS - 1)], np.nan)
    m = res.scored
    diff = float(np.max(np.abs(A[m] - res.actual[m])))
    check("L2", "scored POS targets equal an independent store-day to item-state-week aggregation of the raw CSV", 0.0, diff, diff == 0.0,
          f"{int(m.sum()):,} scored cells")
    return A


def v_cohort(raw: dict[str, Any], res: Any, rows: np.ndarray) -> None:
    dev = res.window == "dev"
    O, n, H = int(dev.sum()), len(rows), res.H
    tgt = res.origins[dev][:, None] + np.arange(1, H + 1)[None, :]
    after = tgt > DEV_WEEKS - 1
    y = raw["y"][rows]
    on = raw["on_sale"][rows]
    sold = y > 0
    eligible = np.zeros((n, O, H), dtype=bool)
    for o in range(O):
        launch_v = np.where(sold.any(axis=1), sold.argmax(axis=1), 10**6)  # as known at the dev end (scoring vintage)
        for h in range(H):
            t = int(tgt[o, h])
            if t <= DEV_WEEKS - 1:
                eligible[:, o, h] = on[:, t] & (t >= launch_v)
    potential = O * n * H
    n_after = int(after.sum()) * n
    in_range = potential - n_after
    scored = int(eligible.sum())
    exp = {"potential": 1_238_016, "after_cutoff": 135_408, "in_range": 1_102_608, "scored": 1_102_508}
    got = {"potential": potential, "after_cutoff": n_after, "in_range": in_range, "scored": scored,
           "ineligible": in_range - scored, "result_scored": int(res.scored.sum())}
    check("L3", "cohort counts recomputed from raw (on sale = listed in any store of the state; target >= launch)",
          exp, got, all(got[k] == exp[k] for k in exp) and scored == got["result_scored"])


def v_snaive(raw: dict[str, Any], res: Any, rows: np.ndarray) -> None:
    y = raw["y"][rows]
    sold = y > 0
    W = 277
    F = np.zeros(res.actual.shape)
    for o, T in enumerate(res.origins):
        T = int(T)
        launch = np.where(sold[:, : T + 1].any(axis=1), sold[:, : T + 1].argmax(axis=1), W)
        lo = np.maximum(np.maximum(T - 7, np.minimum(launch, T)), 0)
        ma8 = np.array([y[i, lo[i] : T + 1].mean() for i in range(len(rows))])
        for h in range(1, res.H + 1):
            src = T + h - 52
            F[:, o, h - 1] = np.where(src >= launch, y[:, src], ma8) if 0 <= src <= T else ma8
    m = res.scored
    d = float(np.max(np.abs(F[m] - res.forecasts["snaive"][m])))
    check("L4", "seasonal naive recomputed independently (same week last year; post-launch MA8 fallback)", 0.0, rnd(d), d < 1e-9)


def wape(a: np.ndarray, f: np.ndarray) -> float:
    return float(np.abs(a - f).sum() / a.sum())


def v_metrics(res: Any, A: np.ndarray, run: Path) -> None:
    views = pd.read_csv(run / "E6_E7_views_pos_primary.csv")
    ov = views[(views["dimension"] == "overall") & (views["level"] == "all")].set_index("model")
    m = res.scored
    worst = 0.0
    got = {}
    for model in ("champion", "lgbm", "snaive", "planner_proxy_i0", "ets"):
        a, f = A[m], res.forecasts[model][m]
        mine = {"wape": wape(a, f), "bias": float((f - a).sum() / a.sum()), "mae": float(np.abs(a - f).mean()),
                "rmse": float(np.sqrt(((a - f) ** 2).mean()))}
        got[model] = {k: rnd(v, 6) for k, v in mine.items()}
        for k, v in mine.items():
            worst = max(worst, abs(v - float(ov.loc[model, k])))
    check("L5", "overall WAPE, bias, MAE, RMSE (POS primary) match the run's E6 table", "max |diff| < 1e-9", rnd(worst, 12), worst < 1e-9, json.dumps(got))
    # by block (pass criterion 3)
    pc = json.loads((run / "E8_pass_criteria.json").read_text())
    blocks = sorted({int(b) for b in res.block[res.window == "dev"]})
    mine_b = {}
    for b in blocks:
        mm = m & (res.block == b)[None, :, None]
        mine_b[b] = (wape(A[mm], res.forecasts["champion"][mm]), wape(A[mm], res.forecasts["snaive"][mm]))
    won = sum(c < s for c, s in mine_b.values())
    ok = won == pc["blocks_won_vs_snaive"] and all(abs(mine_b[b][0] - pc["block_wape_champion"][str(b)]) < 1e-9 for b in blocks)
    check("L6", "block WAPEs and blocks won vs seasonal naive (criterion 3) match the run", pc["blocks_won_vs_snaive"], won, ok)
    # coverage
    lo, hi = res.p10["champion"][m], res.p90["champion"][m]
    cov = float(((A[m] >= lo) & (A[m] <= hi)).mean())
    check("L7", "champion interval coverage matches the run", rnd(pc["coverage_champion_interval"], 9), rnd(cov, 9), abs(cov - pc["coverage_champion_interval"]) < 1e-12)


def v_bootstrap(res: Any, A: np.ndarray, run: Path, cfg: dict[str, Any]) -> None:
    ev = cfg["evaluation"]
    m = res.scored
    a = np.where(m, A, 0.0).sum(axis=(1, 2))
    eb = np.where(m, np.abs(A - res.forecasts["snaive"]), 0.0).sum(axis=(1, 2))
    ec = np.where(m, np.abs(A - res.forecasts["champion"]), 0.0).sum(axis=(1, 2))
    rng = np.random.default_rng(ev["bootstrap_seed"])
    n = len(a)
    draws = []
    for _ in range(ev["bootstrap_draws"]):
        idx = rng.integers(0, n, n)
        draws.append(100 * (eb[idx].sum() - ec[idx].sum()) / a[idx].sum())
    lo, hi = np.percentile(draws, [2.5, 97.5])
    t = pd.read_csv(run / "E14_bootstrap_family.csv")
    row = t[(t["base"] == "snaive") & (t["other"] == "champion")].iloc[0]
    ok = abs(lo - row["series_ci95_lo"]) < 1e-9 and abs(hi - row["series_ci95_hi"]) < 1e-9
    check("L8", "series bootstrap 95% interval, snaive minus champion (pp), recomputed by index resampling",
          [rnd(row["series_ci95_lo"], 6), rnd(row["series_ci95_hi"], 6)], [rnd(lo, 6), rnd(hi, 6)], ok)


def v_abc(raw: dict[str, Any], res: Any, rows: np.ndarray, cfg: dict[str, Any]) -> None:
    sg = cfg["segmentation"]
    cut = sg["abc_cutoffs"]
    o = int(np.nonzero(res.window == "dev")[0][0])
    T = int(res.origins[o])
    lo = max(0, T - sg["window_weeks"] + 1)
    rev = raw["revenue"][rows][:, lo : T + 1].sum(axis=1)
    keys = res.keys
    order = sorted(range(len(rev)), key=lambda i: (-rev[i], str(keys["item_id"].iat[i]), str(keys["state_id"].iat[i])))
    total = rev.sum()
    cls = np.empty(len(rev), dtype="<U1")
    run_sum = 0.0
    for i in order:
        share_before = run_sum / total
        cls[i] = "C" if rev[i] <= 0 else ("A" if share_before < cut[0] else ("B" if share_before < cut[1] else "C"))
        run_sum += rev[i]
    got = res.abc[:, o].astype(str)
    mism = int((cls != got).sum())
    counts = {c: int((cls == c).sum()) for c in "ABC"}
    check("L9", f"ABC at the first dev origin (position {T}) from observed store revenue (units x store price), ties by (item, state)",
          0, mism, mism == 0, f"independent class counts {counts}; revenue window positions {lo}-{T}")


def v_ledger(raw: dict[str, Any], res: Any, rows: np.ndarray, run: Path) -> None:
    """Replay the one-series SIMULATED ledger from raw POS, the run's forecasts and the registered settings."""
    ctx = yaml.safe_load((ROOT / "config" / "context.yaml").read_text())
    inv, fin = ctx["inventory"], ctx["finance"]
    L, R, P = inv["lead_time_weeks"], inv["review_period_weeks"], inv["lead_time_weeks"] + inv["review_period_weeks"]
    led = pd.read_csv(run / "E15_inventory_ledger_one_series_SIMULATED.csv")
    i = int(led["series_index"].iat[0])
    y = raw["y"][rows][i]
    z = float(led["z"].iat[0])
    steps = [int(np.nonzero(res.origins == t)[0][0]) for t in led["origin_position"]]
    T0 = int(res.origins[steps[0]])
    # opening state and unit cost (A40): mean POS of history weeks to T0; last state price at T0 x (1 - margin)
    opening = P * y[T0 - inv["history_weeks"] + 1 : T0 + 1].mean() * inv["opening_cover_multiplier"]
    price0 = raw["price_state"][rows][i, T0]
    cost = price0 * (1 - fin["assumed_gross_margin_pct"])
    # sigma: matured lag-L errors only (T' + L <= T), eligible cells, last sigma_window; fallback sqrt(mean POS)
    err = res.actual[i, :, L - 1] - res.forecasts["champion"][i, :, L - 1]
    elig = res.eligible[i, :, L - 1]
    sig = []
    for o in steps:
        T = int(res.origins[o])
        avail = [k for k in range(len(res.origins)) if res.origins[k] + L <= T][-inv["sigma_window_weeks"]:]
        e = np.array([err[k] for k in avail if elig[k] and np.isfinite(err[k])])
        if len(e) >= inv["sigma_min_errors"]:
            sig.append(float(e.std()))
        else:
            sig.append(math.sqrt(max(float(y[T - inv["history_weeks"] + 1 : T + 1].mean()), 0.0)))
    # replay
    on_hand, pipeline, rows_ = opening, {}, []
    for k, o in enumerate(steps):
        begin = on_hand
        S = float(res.forecasts["champion"][i, o, :P].sum()) + z * sig[k] * math.sqrt(L + R)
        order = 0.0
        if k % R == 0:
            order = max(0.0, S - (on_hand + sum(pipeline.values())))
            pipeline[k + L + 1] = pipeline.get(k + L + 1, 0.0) + order
        receipt = pipeline.pop(k + 1, 0.0)
        avail_units = on_hand + receipt
        d = y[int(res.origins[o]) + 1]
        served = min(avail_units, d)
        on_hand = avail_units - served
        rows_.append({"on_hand_begin": begin, "order_up_to": S, "order": order, "receipt": receipt, "demand": d,
                      "served": served, "lost": d - served, "on_hand_end": on_hand, "sigma": sig[k]})
    mine = pd.DataFrame(rows_)
    diffs = {c: float(np.max(np.abs(mine[c].to_numpy() - led[c].to_numpy()))) for c in mine.columns}
    extra = {"opening_units": abs(opening - float(led["opening_units"].iat[0])), "unit_cost": abs(cost - float(led["unit_cost"].iat[0]))}
    worst = max([*diffs.values(), *extra.values()])
    check("L10", "inventory ledger (one series, SIMULATED) replayed from raw POS: opening, unit cost, matured sigma, S, orders, receipts, lost sales",
          "max |diff| < 1e-9", {k: rnd(v, 12) for k, v in {**diffs, **extra}.items()}, worst < 1e-9,
          f"series {led['item_id'].iat[0]} {led['state_id'].iat[0]}, {len(led)} steps, z = {z:.4f}")


def main() -> None:
    run = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if run is None or not (run / "phase2_dev_result.pkl").exists():
        raise SystemExit("usage: independent_validation.py runs/<phase2-dev run id>")
    cfg = yaml.safe_load((ROOT / "config" / "settings.yaml").read_text())
    raw = load_raw()
    check("L0", "raw access limited to the development window", {"max_sales_day": f"d_{DEV_DAYS}", "max_price_wk": DEV_LAST_WK},
          {"max_sales_day": f"d_{DEV_DAYS}", "max_price_wk": raw["max_price_wk"]}, raw["max_price_wk"] <= DEV_LAST_WK)
    with (run / "phase2_dev_result.pkl").open("rb") as fh:
        res = pickle.load(fh)  # noqa: S301 - our own run artifact
    rows = align(raw, res)
    v_hand_example()
    A = v_actuals(raw, res, rows)
    v_cohort(raw, res, rows)
    v_snaive(raw, res, rows)
    v_metrics(res, A, run)
    v_bootstrap(res, A, run, cfg)
    v_abc(raw, res, rows, cfg)
    v_ledger(raw, res, rows, run)
    summary = {"PASS": sum(r["result"] == "PASS" for r in ROWS), "FAIL": sum(r["result"] == "FAIL" for r in ROWS)}
    OUT.write_text(json.dumps({"label": "Independent numerical validation (P2-12); development data only",
                               "run": run.name, "summary": summary, "checks": ROWS}, indent=2, default=str))
    for r in ROWS:
        print(f"{r['result']}  {r['id']}  {r['check']}")  # noqa: T201
    print(summary)  # noqa: T201


if __name__ == "__main__":
    main()
