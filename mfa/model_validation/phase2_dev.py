"""Phase 2 remediation development experiments E1-E15 and TB (eval plan v2.4 14.14). Development data only.

One run, from a clean committed revision (release mode), on the isolated development database (ADR-020). Nothing here
reads frozen sales, frozen prices, frozen inboxes or answer keys, and nothing calls an AI model.

Reuse rule: features, baselines and snapshots are shared only where data, feature set, target, fit cutoff,
configuration and information set are identical (one feature cache per availability setting; one backtest result for
the reference setting).

Outputs: small result tables in docs/phase2_remediation/results/ (committed evidence) and the full result pickle in
runs/<run_id>/ (local, gitignored).
"""

from __future__ import annotations

import json
import pickle
import resource
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from mfa.config import Config
from mfa.demand_forecasting.backtest import (
    CHALLENGERS,
    BacktestResult,
    add_signal_variant,
    lgbm_forecasts,
    make_windows,
    require_complete,
    run_backtest,
)
from mfa.demand_forecasting.champion import forward_champion
from mfa.demand_forecasting.segment import SEGMENT_CODE_VERSION
from mfa.feature_engineering.build import FeatureCache, make_codes
from mfa.ingestion.dev_window import load_dev_arrays, load_dev_frames
from mfa.inventory_simulation import simulate as inv
from mfa.log import get_logger
from mfa.model_validation import phase2_eval as ev
from mfa.run import RunContext, atomic_write_json
from mfa.store import connect, tables

log = get_logger(__name__)

RESULTS_DIR = Path("docs/phase2_remediation/results")
INVENTORY_MODELS = ["snaive", "planner_proxy_i0", "lgbm", "champion"]
FAMILY = [
    ("snaive", "champion"),
    ("planner_proxy_i0", "champion"),
    ("champion", "lgbm_est"),
    ("champion", "lgbm_avail"),
    ("champion", "lgbm_median"),
]


def peak_memory_gb() -> float:
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return float(r / 1e9 if sys.platform == "darwin" else r / 1e6)


def load_track_b_records(cfg: Config, run: RunContext) -> pd.DataFrame | None:
    """SYNTHETIC calendar and email records generated only from prices up to the development end (`dev_cutoff_ok`),
    filtered in SQL; records generated from later prices are never read. Track B only."""
    if not cfg.path("duckdb").exists():
        return None
    with connect(cfg.path("duckdb"), read_only=True) as con:
        if "promo_events" not in tables(con):
            return None
        cols = {r[0] for r in con.execute("DESCRIBE promo_events").fetchall()}
        if "dev_cutoff_ok" not in cols:
            raise RuntimeError(
                "promo_events lacks dev_cutoff_ok: cannot prove the development cutoff for Track B"
            )
        df = con.execute("SELECT * FROM promo_events WHERE dev_cutoff_ok").df()
        run.record_table_read(con, "promo_events")
    return df


class Writer:
    """Writes result tables (atomic) to the run folder; release runs (clean committed tree) also write the committed
    results folder, so a development run on a dirty tree can never be mistaken for evidence."""

    def __init__(self, cfg: Config, run: RunContext) -> None:
        self.run = run
        self.dirs = [run.dir]
        if run.release:
            res_dir = cfg.root / RESULTS_DIR
            res_dir.mkdir(parents=True, exist_ok=True)
            self.dirs.append(res_dir)
        self.files: list[str] = []

    def csv(self, name: str, df: pd.DataFrame) -> None:
        for d in self.dirs:
            p = d / f"{name}.csv"
            tmp = p.with_suffix(".csv.tmp")
            df.to_csv(tmp, index=False)
            tmp.replace(p)
        self.run.record_output_file(self.dirs[-1] / f"{name}.csv")
        self.files.append(f"{name}.csv")

    def json(self, name: str, obj: Any) -> None:
        for d in self.dirs:
            atomic_write_json(d / f"{name}.json", obj)
        self.run.record_output_file(self.dirs[-1] / f"{name}.json")
        self.files.append(f"{name}.json")


def stockout_sensitivity(
    res: BacktestResult,
    cfg: Config,
    frames: dict[str, pd.DataFrame],
    writer: Writer,
    timings: dict[str, float],
) -> pd.DataFrame:
    """E12: max_run_days 21 and 42 (28 = reference in `res`): approaches B and C retrained; E10 and E11 recomputed."""
    W = cfg.settings.backtest.registered_weeks
    win = make_windows(W, cfg)
    origins = [int(t) for t in res.origins]
    blocks = sorted({int(b) for b in res.block})
    dev_blocks = [b for b in blocks if b >= win.dev[0]]
    sg = cfg.settings.segmentation
    H = res.H
    m = res.scored
    rows_: list[dict[str, Any]] = []
    tgt = res.target_positions()
    tc = np.minimum(tgt, W - 1)
    e = cfg.settings.evaluation
    for mr in sorted({*e.stockout_sensitivity_days, cfg.settings.false_zero.max_run_days}):
        t0 = time.perf_counter()
        if mr == cfg.settings.false_zero.max_run_days:
            alt_fc = {"lgbm_est": res.forecasts["lgbm_est"], "lgbm_avail": res.forecasts["lgbm_avail"]}
            v = load_dev_arrays(cfg, frames=frames).at(win.dev_end)
            note = "reference (same run)"
        else:
            alt = load_dev_arrays(cfg, frames=frames, max_run_days=mr)
            cache = FeatureCache(alt, make_codes(alt), sg.window_weeks, sg.adi_cutoff, sg.cv2_cutoff, H)
            alt_fc = {}
            for name in ("lgbm_est", "lgbm_avail"):
                p, _, _, _ = lgbm_forecasts(alt, cache, cfg, CHALLENGERS[name], origins, blocks, dev_blocks)
                alt_fc[name] = p[name]
            v = alt.at(win.dev_end)
            del cache
            note = "retrained at this setting"
        inside = tgt <= win.dev_end
        est = np.where(inside[None], v.y_est[:, tc], np.nan)
        so = np.where(inside[None], v.stockout_days[:, tc] > 0, False)
        excl = m & ~so
        require_complete(alt_fc, m, list(alt_fc))
        for model, f in [*alt_fc.items(), *((k, res.forecasts[k]) for k in ("lgbm", "champion", "snaive"))]:
            for target, mask, A in (
                ("pos", m, res.actual),
                ("est_secondary", m, est),
                ("pos_excluding_stockout_weeks", excl, res.actual),
            ):
                rows_.append(
                    {
                        "max_run_days": mr,
                        "model": model,
                        "target": target,
                        "setting_note": note,
                        **ev.metric_row(A[mask], f[mask], e),
                    }
                )
            for lvl, mask in (("stockout_target_week", m & so), ("non_stockout_target_week", excl)):
                rows_.append(
                    {
                        "max_run_days": mr,
                        "model": model,
                        "target": f"pos_slice_{lvl}",
                        "setting_note": note,
                        **ev.metric_row(res.actual[mask], f[mask], e),
                    }
                )
        rows_.append(
            {
                "max_run_days": mr,
                "model": "_cohort",
                "target": "removed_by_stockout_exclusion",
                "setting_note": note,
                "rows": int((m & so).sum()),
                "units": float(res.actual[m & so].sum()),
            }
        )
        timings[f"e12_mr{mr}_s"] = time.perf_counter() - t0
    df = pd.DataFrame(rows_)
    writer.csv("E12_stockout_run_sensitivity", df)
    return df


def inventory_experiments(res: BacktestResult, arr: Any, cfg: Config, writer: Writer) -> dict[str, Any]:
    """E15: matched achieved fill rate, direct-run validation, sensitivity and ledgers (SIMULATED)."""
    ic = cfg.context.inventory
    st = inv.settings_from(cfg)
    grid, matched, pop = inv.matched_table(
        res, arr, INVENTORY_MODELS, list(ic.nominal_grid), list(ic.fill_targets), st, ic.match_tolerance_pp
    )
    writer.csv("E15_inventory_grid_SIMULATED", grid)
    writer.csv("E15_inventory_matched_SIMULATED", matched)
    sens = []
    variants: list[tuple[str, inv.InvSettings]] = [("reference", st)]
    variants += [(f"lead_time_{L}", st.with_(lead_time=L)) for L in ic.sensitivity_lead_times]
    variants += [(f"warmup_{w}", st.with_(warmup=w)) for w in ic.sensitivity_warmup_weeks]
    variants += [
        (f"opening_x{m_}", st.with_(opening_multiplier=m_)) for m_ in ic.sensitivity_opening_multipliers
    ]
    for name, s in variants:
        _, mt, _ = inv.matched_table(
            res, arr, INVENTORY_MODELS, list(ic.nominal_grid), [0.95], s, ic.match_tolerance_pp
        )
        sens.append(mt.assign(variant=name))
    writer.csv("E15_inventory_sensitivity_SIMULATED", pd.concat(sens, ignore_index=True))
    # ledgers: champion at its matched 95% z (aggregate) and one deterministic series (independent check)
    row = matched[(matched["model"] == "champion") & (matched["target"] == 0.95)].iloc[0]
    z = float(row["z"]) if bool(row.get("available", False)) else inv.z_value(0.95)
    sig, _ = inv.matured_sigma(res, arr, "champion", st.lead_time, pop.steps, st)
    agg = inv.simulate(res, "champion", z, pop, sig, st, ledger=True)
    writer.csv("E15_inventory_ledger_champion_aggregate_SIMULATED", agg.ledger)
    one = int(np.nonzero(pop.series)[0][0])
    solo = inv.Population(
        series=np.arange(arr.n) == one,
        steps=pop.steps,
        unit_cost=pop.unit_cost,
        opening=pop.opening,
        no_price_weeks=0,
    )
    led1 = inv.simulate(res, "champion", z, solo, sig, st, ledger=True).ledger
    writer.csv(
        "E15_inventory_ledger_one_series_SIMULATED",
        led1.assign(
            series_index=one,
            item_id=arr.keys["item_id"][one],
            state_id=arr.keys["state_id"][one],
            z=z,
            sigma=list(sig[one]),
            unit_cost=float(pop.unit_cost[one]),
            opening_units=float(pop.opening[one]),
        ),
    )
    return {
        "cohort_series": int(pop.series.sum()),
        "decision_steps": len(pop.steps),
        "opening_value_usd_SIMULATED": inv.opening_value(pop),
        "no_price_cohort_series_weeks": pop.no_price_weeks,
        "ledger_series_index": one,
        "champion_matched_95_z": z,
    }


def run_phase2_dev(cfg: Config, release: bool | None = None) -> str:
    """Run every registered development experiment; returns the run id."""
    with RunContext(cfg, "phase2-dev", release=release) as run:
        t_start = time.perf_counter()
        timings: dict[str, float] = {}
        writer = Writer(cfg, run)
        run.record_seed("lightgbm", cfg.settings.seed)
        run.record_seed("bootstrap", cfg.settings.evaluation.bootstrap_seed)
        frames = load_dev_frames(cfg, run)
        meta = dict(zip(frames["dev_window_meta"]["key"], frames["dev_window_meta"]["value"], strict=True))
        arr = load_dev_arrays(cfg, frames=frames)
        win = make_windows(arr.W, cfg)
        signals = load_track_b_records(cfg, run)
        timings["load_s"] = time.perf_counter() - t_start

        # E1/E4 reference, E2/E3/E5 challengers, E6 baselines, E7 aligned seasonal naive, E13 NPI analogue, TB scenario
        res = run_backtest(
            arr, cfg, "dev", signals, with_statsforecast=True, track_b=True, challengers=CHALLENGERS
        )
        timings.update({f"backtest_{k}": v for k, v in res.timings.items()})
        # E8 forward champion, E9 champion intervals; TB lift variants
        final_choice = forward_champion(res, cfg, win.dev_end)
        if signals is not None and "source" in signals:
            add_signal_variant(
                res,
                arr,
                signals[signals["source"] == "retailer_feed"],
                "champion_calendar",
                cfg.settings.forecast.signal_lift,
            )
        timings["champion_s"] = time.perf_counter() - t_start
        if res.model_failures:  # registered runs stop: every registered model must be present (P2-14)
            raise RuntimeError(f"registered experiment models failed: {res.model_failures}")
        models = ev.track_a_models(res)
        require_complete(res.forecasts, res.scored, list(models))

        writer.csv("cohort_reconciliation", ev.cohort_reconciliation(res, win.dev_end))
        writer.csv("E6_E7_views_pos_primary", ev.views_table(res, models, cfg, "pos"))
        writer.csv("E10_views_est_secondary_dev_end_vintage", ev.views_table(res, models, cfg, "est"))
        if res.stockout_target is None:
            raise RuntimeError("backtest result lacks stockout target flags (E11)")
        excl = res.scored & ~res.stockout_target
        writer.csv(
            "E11_views_pos_excluding_stockout_weeks", ev.views_table(res, models, cfg, "pos", cohort=excl)
        )
        so_t = res.stockout_target
        writer.json(
            "E11_removed_cells",
            {
                "rows": int((res.scored & so_t).sum()),
                "units": float(res.actual[res.scored & so_t].sum()),
                "rule": "target week with any flagged stockout day as known at the dev end",
            },
        )
        writer.csv("scaled_errors_rmsse_mase", ev.scaled_errors(res, arr, models, win.dev[0]))
        writer.json("E8_pass_criteria", ev.pass_criteria(res, cfg))
        writer.json(
            "E8_champion_choices",
            {
                "final_choice_dev_end": final_choice,
                "by_boundary": {str(k): v for k, v in res.champion_choices.items()},
            },
        )
        writer.csv("E8_selection_log", pd.DataFrame(res.selection_log))
        writer.csv(
            "E8_fva_track_a",
            ev.fva_rows(
                res,
                [
                    ("snaive", "lgbm"),
                    ("snaive", "champion"),
                    ("planner_proxy_i0", "champion"),
                    ("lgbm", "champion"),
                ],
                res.scored,
            ),
        )
        writer.json(
            "E2_E3_E5_challenger_rule", {c: ev.challenger_rule(res, c, cfg) for c in ev.CHALLENGER_NAMES}
        )
        writer.csv("E9_intervals", ev.interval_table(res, ["lgbm", "champion"]))
        writer.csv("E9_calibration_by_block", pd.DataFrame(res.calibration))
        writer.json("E9_final_offsets_c263", res.final_offset_detail)
        writer.json("E13_npi_analogue", ev.npi_table(res, cfg))
        timings["tables_s"] = time.perf_counter() - t_start
        writer.csv("E14_bootstrap_family", ev.bootstrap_family(res, FAMILY, cfg))
        timings["bootstrap_s"] = time.perf_counter() - t_start
        writer.csv("TB_track_b_SYNTHETIC_ADVANCE_INFORMATION", ev.track_b_table(res, cfg))
        ws, wsl = ev.where_it_fails(res, "champion", cfg)
        writer.csv("where_it_fails_series", ws)
        writer.csv("where_it_fails_slices", wsl)
        writer.json("weighting_concentration_exploratory", ev.concentration(res))
        writer.csv(
            "feature_importance_lgbm_gain",
            pd.DataFrame(
                sorted(res.feature_importance.items(), key=lambda kv: -kv[1]), columns=["feature", "gain"]
            ),
        )
        stockout_sensitivity(res, cfg, frames, writer, timings)
        timings["e12_done_s"] = time.perf_counter() - t_start
        inv_summary = inventory_experiments(res, arr, cfg, writer)
        timings["inventory_done_s"] = time.perf_counter() - t_start

        for name, text in res.boosters.items():  # last block boosters: run folder only (never committed)
            (run.dir / f"booster_{name}_last_block.txt").write_text(text)
        with (run.dir / "phase2_dev_result.pkl").open("wb") as fh:
            pickle.dump(res, fh)
        summary = {
            "run_id": run.run_id,
            "method_version": res.method_version,
            "dev_window_meta": meta,
            "registered_positions": arr.W,
            "dev_end_position": win.dev_end,
            "origins": {"warmup": [win.warmup[0], win.warmup[-1]], "dev": [win.dev[0], win.dev[-1]]},
            "block_starts": win.block_starts,
            "scoring_vintage": res.scoring_vintage,
            "scored_cells": int(res.scored.sum()),
            "series": int(arr.n),
            "models": sorted(res.forecasts),
            "model_info": res.model_info,
            "fit_counts": res.fit_counts,
            "fallbacks": res.fallbacks,
            "abc_basis": res.abc_basis,
            "category_codes": res.category_codes,
            "segment_codes_version": SEGMENT_CODE_VERSION,
            "feature_schema": res.feature_schema,
            "model_failures": res.model_failures,
            "boosters_saved": sorted(res.boosters),
            "track_b_records_used": 0 if signals is None else len(signals),
            "inventory": inv_summary,
            "timings_s": {k: round(v, 1) for k, v in timings.items()},
            "release_run": run.release,
            "runtime_s": round(time.perf_counter() - t_start, 1),
            "peak_memory_gb": round(peak_memory_gb(), 2),
            "output_files": writer.files,
            "effective_parameters": {
                "lgbm": cfg.settings.forecast.lgbm.model_dump(),
                "quantiles": list(cfg.settings.forecast.quantiles),
                "selection": cfg.settings.forecast.selection.model_dump(),
                "calibration": cfg.settings.forecast.calibration.model_dump(),
                "evaluation": cfg.settings.evaluation.model_dump(),
                "inventory": cfg.context.inventory.model_dump(),
                "finance": cfg.context.finance.model_dump(),
                "false_zero_max_run_days": cfg.settings.false_zero.max_run_days,
                "history_input": cfg.settings.forecast.history_input,
            },
            "prohibited_actions_confirmed_absent": [
                "frozen-test evaluation",
                "frozen sales or prices read",
                "frozen inboxes or answer keys",
                "live AI calls",
                "new synthetic data",
                "production cycle",
            ],
        }
        writer.json("phase2_dev_summary", summary)
        run.add(
            "phase2_dev",
            {
                k: summary[k]
                for k in ("scored_cells", "fit_counts", "runtime_s", "peak_memory_gb", "output_files")
            },
        )
        log.info(
            "phase2_dev_done",
            run_id=run.run_id,
            runtime_s=summary["runtime_s"],
            peak_gb=summary["peak_memory_gb"],
        )
        return run.run_id


def main() -> None:  # pragma: no cover - CLI entry
    from mfa.config import load_config

    print(json.dumps({"run_id": run_phase2_dev(load_config())}))
