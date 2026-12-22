"""Phase 2 audit, real development data, READ-ONLY (no model fitting, no forecasting experiment, no AI).

Reads DuckDB read-only and only rows with week_idx <= 264 (the development end): frozen-week sales never leave the
database. Calendar metadata (dates, events) is read for every week, as the audit instruction permits for target-week
boundaries. Builds dev-truncated weekly arrays and reports:

  1. the 32-row development origin table (index arithmetic + eligible-cell counts);
  2. the conformal `final_offsets` exposure to targets after the development end (index arithmetic only);
  3. segment counts and shares at the first and last development origin (as-of snapshots);
  4. launch-age / cold-start counts;
  5. origin price state (how often the origin week is itself a price cut, how often the origin price is missing);
  6. an upper bound on development-target cells whose data-end imputation could depend on frozen weeks;
  7. calendar alignment of the 52-week seasonal naive on scored target weeks;
  8. the training matrix of one retrain block (dimensions, zero share, imputed-label share, runtime) - built, NOT fit.

Run:  env -u MFA_ROOT uv run python docs/phase2_audit/dev_window_audit.py
Output: docs/phase2_audit/dev_window_audit.json
"""

from __future__ import annotations

import json
import resource
import time
from pathlib import Path

import numpy as np
import pandas as pd

from mfa.config import load_config
from mfa.demand_forecasting.backtest import make_windows, training_matrix
from mfa.demand_forecasting.segment import abc_class, xyz_class
from mfa.feature_engineering.arrays import build_arrays
from mfa.feature_engineering.build import FEATURES, make_codes, ref_price, segment_at
from mfa.ingestion.availability import AvailabilityIndex
from mfa.store import connect

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).with_name("dev_window_audit.json")
W_FULL = 277  # complete weeks in M5 (calendar metadata; verified below from calendar_weekly)
DEV_END_WEEK_IDX = 264


def main() -> None:
    cfg = load_config(root=ROOT)
    s = cfg.settings
    H = cfg.context.planning.horizon_weeks
    t0 = time.time()
    with connect(cfg.path("duckdb"), read_only=True) as con:
        cal_all = con.execute("SELECT * FROM calendar_weekly ORDER BY week_idx").df()  # metadata only
        sw = con.execute("SELECT * FROM sales_weekly WHERE week_idx <= ? ORDER BY item_id, state_id, week_idx",
                         [DEV_END_WEEK_IDX]).df()
        rw = con.execute("SELECT * FROM availability_run_weeks WHERE week_idx <= ?", [DEV_END_WEEK_IDX]).df()
        runs = con.execute(
            "SELECT run_id, lam, stratum, lstar_poisson, lstar_occurrence FROM availability_runs "
            "WHERE run_id IN (SELECT DISTINCT run_id FROM availability_run_weeks WHERE week_idx <= ?)",
            [DEV_END_WEEK_IDX],
        ).df()
        ep = con.execute("SELECT * FROM price_episodes WHERE start_week_idx <= ?", [DEV_END_WEEK_IDX]).df()
        max_sales_week_read = int(sw["week_idx"].max())
    assert max_sales_week_read == DEV_END_WEEK_IDX
    assert int(cal_all["week_idx"].max()) == W_FULL
    cal = cal_all[cal_all["week_idx"] <= DEV_END_WEEK_IDX].reset_index(drop=True)
    fz = s.false_zero
    arr = build_arrays(sw, cal, runs, rw, ep, fz.method, fz.max_run_days, list(fz.impute_strata))
    n = arr.n
    win = make_windows(W_FULL, cfg)  # windows are defined on the FULL week count, exactly as the backtest does
    out: dict = {
        "read_scope": {"sales_weekly_max_week_idx_read": max_sales_week_read, "calendar_weeks_read": len(cal_all)},
        "windows": {
            "W_full_weeks": W_FULL,
            "warmup_origin_positions": [win.warmup[0], win.warmup[-1]],
            "dev_origin_positions": [win.dev[0], win.dev[-1]],
            "n_dev_origins": len(win.dev),
            "dev_end_position": win.dev_end,
            "dev_end_week_idx": win.dev_end + 1,
            "test_origin_positions": [win.test[0], win.test[-1]],
            "block_start_positions": win.block_starts,
            "test_block_start_positions": win.test_block_starts,
        },
        "series": n,
    }
    assert win.dev_end + 1 == DEV_END_WEEK_IDX

    # 1. the 32-row origin table
    week_start = dict(zip(cal_all["week_idx"], pd.to_datetime(cal_all["week_start"]).dt.date.astype(str), strict=True))
    blocks = win.block_starts
    listed_all = arr.on_sale & (np.arange(arr.W)[None, :] >= arr.launch[:, None])  # outcome-side eligibility
    rows = []
    for T in win.dev:
        b = max(x for x in blocks if x <= T)
        bi = blocks.index(b)
        hs_in = [h for h in range(1, H + 1) if T + h <= win.dev_end]
        hs_out = [h for h in range(1, H + 1) if T + h > win.dev_end]
        elig = int(sum(listed_all[:, T + h].sum() for h in hs_in))
        rows.append(
            {
                "origin_pos": T,
                "origin_week_idx": T + 1,
                "origin_week_start": week_start[T + 1],
                "last_sales_week_idx_visible": T + 1,
                "retrain_block_start_week_idx": b + 1,
                "last_training_label_week_idx": b + 1,
                "calibration_from_block_start_week_idx": blocks[bi - 1] + 1 if bi > 0 else None,
                "calibration_targets_up_to_week_idx": b + 1,
                "first_target_week_idx": T + 2,
                "last_target_week_idx": T + H + 1,
                "last_target_week_start": week_start.get(T + H + 1),
                "horizons_scored": f"1-{max(hs_in)}" if hs_in else "none",
                "horizons_excluded": f"{min(hs_out)}-{max(hs_out)}" if hs_out else "none",
                "eligible_scored_cells": elig,
                "excluded_grid_cells": n * len(hs_out),
            }
        )
    tbl = pd.DataFrame(rows)
    out["origin_table"] = tbl.to_dict("records")
    out["origin_table_totals"] = {
        "eligible_scored_cells": int(tbl["eligible_scored_cells"].sum()),
        "excluded_grid_cells": int(tbl["excluded_grid_cells"].sum()),
        "scored_cells_by_h": {h: int(sum(listed_all[:, T + h].sum() for T in win.dev if T + h <= win.dev_end))
                              for h in range(1, H + 1)},
        "origins_scored_by_h": {h: sum(1 for T in win.dev if T + h <= win.dev_end) for h in range(1, H + 1)},
    }

    # 2. conformal final_offsets: (origin, h) pairs of the last dev block whose target is after the dev end
    last_b = blocks[-1]
    last_origins = [T for T in win.warmup + win.dev if max(x for x in blocks if x <= T) == last_b]
    by_h = {h: sum(1 for T in last_origins if T + h > win.dev_end) for h in range(1, H + 1)}
    out["final_offsets_exposure"] = {
        "last_block_start_week_idx": last_b + 1,
        "last_block_origin_week_idx": [T + 1 for T in last_origins],
        "pairs_total": len(last_origins) * H,
        "pairs_with_target_after_dev_end": sum(by_h.values()),
        "pairs_after_dev_end_by_h": by_h,
        "post_dev_end_target_week_idx": sorted({T + h + 1 for T in last_origins for h in range(1, H + 1)
                                                if T + h > win.dev_end}),
        "max_cells_if_all_series_listed": sum(by_h.values()) * n,
        "note": "realized = listed & inside (backtest.py:295); the final-offsets mask (backtest.py:318) has no "
        "tgt <= dev_end term, so these targets' latest actuals enter cqr_offsets. Index arithmetic only; no frozen "
        "actual was read by this audit.",
    }

    # 3. segments at the first and last dev origin (as-of snapshots, same functions as run_backtest)
    sg = s.segmentation
    seg_out = {}
    for T in (win.dev[0], win.dev[-1]):
        a = arr.at(T)
        pat = segment_at(a, T, sg.window_weeks, sg.adi_cutoff, sg.cv2_cutoff)
        npi = ((T - a.launch) < sg.npi_weeks) & ~a.censored
        seg = np.where(npi, "npi", pat)
        lo = max(0, T - sg.window_weeks + 1)
        vol = np.nansum(a.y[:, lo : T + 1], axis=1)
        rev = np.nansum(a.y[:, lo : T + 1] * np.nan_to_num(a.price[:, lo : T + 1]), axis=1)
        abc = abc_class(rev, sg.abc_cutoffs)
        xyz = xyz_class(a.y[:, lo : T + 1], sg.xyz_cutoffs)
        not_launched = a.launch > T
        def share(lbl: np.ndarray, sub: np.ndarray | None = None) -> dict:
            v = vol if sub is None else vol[sub]
            return {
                str(k): {"series": int((lbl == k).sum()), "pct_series": round(float((lbl == k).mean()) * 100, 2),
                         "pct_volume_52w": round(float(v[lbl == k].sum() / max(vol.sum(), 1e-9)) * 100, 2)}
                for k in sorted(set(lbl.tolist()))
            }
        ages = T - a.launch
        age_bucket = np.select(
            [not_launched, a.censored, ages == 0, ages <= 3, ages <= 7, ages <= 25, ages <= 51],
            ["no_sale_yet", "left_censored", "0_first_sale_this_week", "1-3", "4-7", "8-25", "26-51"],
            "52+",
        )
        seg_out[f"origin_week_idx_{T + 1}"] = {
            "segment_used_for_champion": share(seg),
            "demand_pattern_raw": share(pat),
            "abc": share(abc),
            "xyz": share(xyz),
            "pattern_x_abc": pd.crosstab(seg, abc).to_dict(),
            "launch_age_bucket": share(age_bucket),
            "not_launched_series_classified_as": share(seg[not_launched], not_launched) if not_launched.any() else {},
            "npi_series_xyz": share(xyz[npi], npi) if npi.any() else {},
            "zero_revenue_series": int((rev <= 0).sum()),
            "lgbm_training_eligible_series(T-launch>=8)": int((T - a.launch >= s.forecast.min_history_weeks).sum()),
        }
    out["segments"] = seg_out

    # 5. origin price state over the 32 dev origins
    cut, missing, onsale, n_cells = 0, 0, 0, 0
    for T in win.dev:
        a = arr.at(T)
        rp = ref_price(a, T)
        with np.errstate(invalid="ignore", divide="ignore"):
            r = a.price[:, T] / rp
        listed_T = a.on_sale[:, T]
        onsale += int(listed_T.sum())
        cut += int((listed_T & (r < 0.90)).sum())
        missing += int((~listed_T & (a.launch <= T)).sum())
        n_cells += n
    out["origin_price_state"] = {
        "series_origins": n_cells,
        "on_sale_at_origin": onsale,
        "origin_price_below_0.90_of_8wk_reference": cut,
        "pct_of_on_sale": round(cut / onsale * 100, 3),
        "launched_but_no_price_at_origin": missing,
        "meaning": "statistical_known() sets the target-week price ratio to 1.0 (= 8-week reference price), not the "
        "last observed price; this is the share of origins where the two differ by more than 10%",
    }

    # 6. upper bound: runs touching the dev-end week (their data-end status may use frozen-week zeros)
    last_wk = rw.groupby("run_id")["week_idx"].max()
    touching = last_wk[last_wk == DEV_END_WEEK_IDX].index
    keys = arr.keys
    idx_all = AvailabilityIndex.build(runs, rw, keys, arr.W, fz.method, fz.max_run_days, list(fz.impute_strata))
    rw_t = rw[rw["run_id"].isin(touching)]
    runs_t = runs[runs["run_id"].isin(touching)]
    idx_t = AvailabilityIndex.build(runs_t, rw_t, keys, arr.W, fz.method, fz.max_run_days, list(fz.impute_strata))
    imp_t, so_t, _ = idx_t.weekly_asof(win.dev_end)
    imp_all, _, _ = idx_all.weekly_asof(win.dev_end)
    scored_week = np.zeros(arr.W, dtype=bool)
    scored_week[win.dev[0] + 1 : win.dev_end + 1] = True  # target positions 232..263 (week_idx 233..264)
    ell_t = rw_t.groupby("run_id")["cum_len"].max()
    lst = runs_t.set_index("run_id")[f"lstar_{fz.method}"]
    flagged = (ell_t >= lst.reindex(ell_t.index)) & (ell_t > 0)
    y_dev = arr.at(win.dev_end).y
    scored_vol = float((y_dev[:, scored_week] * listed_all[:, scored_week]).sum())
    out["data_end_imputation_exposure_upper_bound"] = {
        "runs_touching_dev_end_week": int(len(touching)),
        "of_which_flagged_as_of_dev_end": int(flagged.sum()),
        "of_which_not_yet_flagged_as_of_dev_end": int((~flagged).sum()),
        "store_days_in_scored_weeks_flagged_stockout_as_of_dev_end": float(so_t[:, scored_week].sum()),
        "imputed_units_in_scored_weeks_as_of_dev_end_from_touching_runs": float(imp_t[:, scored_week].sum()),
        "imputed_units_in_scored_weeks_as_of_dev_end_all_runs": float(imp_all[:, scored_week].sum()),
        "scored_volume_dev_end_estimate": scored_vol,
        "series_weeks_touched": int(((so_t[:, scored_week] > 0) | (imp_t[:, scored_week] > 0)).sum()),
        "note": "Upper bound only: a run touching the dev-end week may or may not continue into frozen weeks. The "
        "backtest scores against the DATA-END estimate (weekly_asof(W-1)); these runs' status there uses frozen-week "
        "zero days. The real difference was NOT measured (it needs frozen data).",
    }

    # 7. calendar alignment on scored target weeks (metadata only)
    c = cal_all.set_index("week_idx")
    tw = range(win.dev[0] + 2, win.dev_end + 2)  # scored target week_idx 233..264
    ev_weeks = [w for w in tw if int(c.at[w, "event_days"]) > 0]
    mis = [w for w in ev_weeks if pd.notna(c.at[w, "event_aligned_ly_week_idx"])
           and int(c.at[w, "event_aligned_ly_week_idx"]) != w - 52]
    out["calendar_alignment_scored_targets"] = {
        "scored_target_weeks": len(tw),
        "event_weeks": len(ev_weeks),
        "event_weeks_where_t_minus_52_is_not_the_same_event_week": len(mis),
        "misaligned_event_week_idx": mis,
        "misaligned_event_names": {int(w): str(c.at[w, "event_names"]) for w in mis},
        "weeks_in_fiscal_year_values_all_data": sorted(set(cal_all["weeks_in_fiscal_year"].dropna().astype(int))),
        "fiscal_years_with_53_weeks": sorted(
            set(cal_all.loc[cal_all["weeks_in_fiscal_year"] == 53, "fiscal_year"].astype(int).tolist())),
        "dec25_week_idx": [int(w) for w, d in zip(cal_all["week_idx"], pd.to_datetime(cal_all["week_start"]),
                                                  strict=True)
                           if any((d + pd.Timedelta(days=k)).strftime("%m-%d") == "12-25" for k in range(7))],
    }

    # 8. training matrix of the last dev retrain block (built, not fit)
    codes = make_codes(arr)
    tm0 = time.time()
    X, y = training_matrix(arr, None, codes, blocks[-1], cfg)
    tm = time.time() - tm0
    a0 = arr.at(blocks[-1])
    hcol = X[:, FEATURES.index("h")]
    # imputed share of labels: rebuild the label mask on y_raw (same targets, same mask order)
    yr_parts = []
    b = s.backtest
    lo_T = max(53 + 13, blocks[-1] - b.train_origin_lookback_weeks)
    for T in range(lo_T, blocks[-1], b.train_origin_step):
        hs = [h for h in range(1, H + 1) if T + h <= blocks[-1]]
        tgt = np.array([[T + h for h in hs]] * n)
        ok = a0.on_sale[np.arange(n)[:, None], tgt].ravel() & np.repeat(
            T - a0.launch >= s.forecast.min_history_weeks, len(hs))
        yr_parts.append(np.nan_to_num(a0.y_raw[np.arange(n)[:, None], tgt].ravel())[ok])
    y_raw = np.concatenate(yr_parts)
    assert len(y_raw) == len(y)
    out["training_matrix_last_block"] = {
        "block_start_week_idx": blocks[-1] + 1,
        "training_origins_week_idx": [lo_T + 1, blocks[-1] - 1],
        "train_origin_step_weeks": b.train_origin_step,
        "rows": int(len(y)),
        "features": int(X.shape[1]),
        "bytes_X": int(X.nbytes),
        "rows_by_h": {int(h): int((hcol == h).sum()) for h in range(1, H + 1)},
        "label_zero_share": round(float((y == 0).mean()), 4),
        "label_mean": round(float(y.mean()), 4),
        "label_p99": round(float(np.quantile(y, 0.99)), 3),
        "label_max": round(float(y.max()), 3),
        "labels_with_imputation_share": round(float((y > y_raw + 1e-9).mean()), 5),
        "imputed_units_share_of_label_volume": round(float((y - y_raw).sum() / y.sum()), 5),
        "top_1pct_rows_share_of_label_volume": round(
            float(np.sort(y)[::-1][: max(1, len(y) // 100)].sum() / y.sum()), 4),
        "build_seconds": round(tm, 1),
    }
    out["runtime_seconds"] = round(time.time() - t0, 1)
    out["max_rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6, 1)  # macOS: bytes
    OUT.write_text(json.dumps(out, indent=2, default=str))
    tbl.to_csv(OUT.with_name("dev_origin_table.csv"), index=False)
    print(json.dumps({k: v for k, v in out.items() if k not in ("origin_table", "segments")}, indent=1, default=str))


if __name__ == "__main__":
    main()
