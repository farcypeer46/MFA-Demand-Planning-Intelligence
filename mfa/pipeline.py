"""Deterministic pipeline steps (Python orchestrates; agents are bounded tools). Each step is idempotent."""

from __future__ import annotations

import json
import pickle
from pathlib import Path
from typing import Any

import pandas as pd

from mfa.config import Config
from mfa.demand_forecasting.backtest import (
    BacktestResult,
    add_signal_variant,
    make_windows,
    run_backtest,
)
from mfa.demand_forecasting.champion import fixed_champion, forward_champion
from mfa.feature_engineering.arrays import WeeklyArrays, build_arrays
from mfa.frames import rows
from mfa.ingestion.adapters.base import RawBundle
from mfa.ingestion.adapters.m5 import M5Adapter
from mfa.ingestion.build import build_layer1
from mfa.ingestion.download import download_m5
from mfa.ingestion.reconcile import enforce_reconciliation, reconcile
from mfa.log import get_logger
from mfa.run import RunContext, atomic_write_json
from mfa.store import DATA_OWNED_TABLES, connect, set_view_method, tables, transactional_refresh

log = get_logger(__name__)


def atomic_write_csv(path: Path, df: pd.DataFrame) -> None:
    """Write a CSV atomically (temp file in the same folder, then rename), so a failed run never leaves half a file."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    df.to_csv(tmp, index=False)
    tmp.replace(path)


def save_json(path: Path, obj: Any) -> None:
    """Write JSON atomically (temp file, then rename)."""
    atomic_write_json(path, obj)


def _hygiene_frame(issues: pd.DataFrame) -> pd.DataFrame:
    return issues.astype(
        {
            "value": float,
            "check": str,
            "severity": str,
            "item_id": str,
            "store_id": str,
            "period": str,
            "detail": str,
        }
    )


def step_data(
    cfg: Config, download: bool = True, bundle: RawBundle | None = None, release: bool | None = None
) -> str:
    """Raw M5 -> raw contracts -> hygiene -> causal availability -> store episodes -> DuckDB (single source of truth).

    Only the tables `make data` owns are replaced, in one transaction (ADR-014); promotion records, cycle outputs and
    planner decisions are never touched. `bundle` lets tests and CI run the same step on SYNTHETIC M5-shaped data."""
    with RunContext(cfg, "data", release=release) as run:
        raw = cfg.path("raw")
        expected: dict[str, float] | None = None
        if bundle is None:
            if download:
                download_m5(cfg)
            adapter = M5Adapter(raw, tuple(cfg.context.categories_in_scope))
            for p in adapter.paths():
                run.record_raw_file(p)
            bundle = adapter.load()
            expected = cfg.settings.reconciliation.expected_m5
        else:
            run.add("input_note", "in-memory bundle (SYNTHETIC or test data); no raw files read")
        out = build_layer1(bundle, cfg)
        rec = reconcile(
            bundle, out.store_weeks, out.sales_weekly[["item_id", "state_id", "wm_yr_wk", "units"]]
        )
        enforce_reconciliation(rec, expected)
        fz = cfg.settings.false_zero
        frames: dict[str, pd.DataFrame] = {
            "sales_weekly": out.sales_weekly,
            "calendar_weekly": out.calendar_weekly,
            "item_master": out.item_master,
            "hygiene_issues": _hygiene_frame(out.hygiene_issues),
            "false_zero_runs": out.false_zero_runs,
            "availability_runs": out.availability_runs,
            "availability_run_weeks": out.availability_run_weeks,
            "availability_weekly_latest": out.availability_weekly_latest,
            "price_episodes": out.price_episodes,
            "trading_days": out.trading_days,
            "row_count_ledger": out.ledger.astype({"stage": str, "detail": str}),
            "reconciliation": rec.levels,
            "view_method": set_view_method(fz.method, fz.max_run_days, fz.impute_strata),
        }
        W = int(out.sales_weekly["week_idx"].max())
        result = transactional_refresh(
            cfg.path("duckdb"),
            frames,
            DATA_OWNED_TABLES,
            data_version="auto",
            run_id=run.run_id,
            as_of_week_idx=make_windows(W, cfg).dev_end + 1,  # dev default; frozen weeks hidden
        )
        hashes: dict[str, str] = result["hashes"]  # type: ignore[assignment]
        for name, digest in hashes.items():
            run.record_table_hash(name, digest, written=True)
        lat = out.availability_weekly_latest
        summary = {
            "series": int(out.item_master.shape[0]),
            "weeks": W,
            "hygiene_issues": out.hygiene_issues.groupby("check").size().to_dict(),
            "availability_runs": len(out.availability_runs),
            "detector_method": fz.method,
            "suspected_stockout_store_days_latest": float(lat["suspected_stockout_days"].sum()),
            "extended_zero_store_days_latest": float(lat["extended_zero_days"].sum()),
            "imputed_units_latest": float(lat["imputed_units"].sum()),
            "imputed_units_share_latest": float(
                lat["imputed_units"].sum() / max(out.sales_weekly["units"].sum(), 1)
            ),
            "price_episodes_by_status": out.price_episodes["final_status"].value_counts().to_dict(),
            "closures": out.closure_report,
            "reconciliation_ok": rec.ok,
            "reconciliation_totals": rec.totals,
            "stale_outputs_marked": result["stale_marked"],
        }
        run.add("data_version", hashes["sales_weekly"])
        run.add("row_count_ledger", out.ledger.to_dict(orient="records"))
        run.add("summary", summary)
        path = cfg.path("reports") / "data_summary.json"
        save_json(path, {"run_id": run.run_id, **summary})
        run.record_output_file(path)
        log.info("data_done", run_id=run.run_id, runs=summary["availability_runs"], reconciliation_ok=rec.ok)
        return run.run_id


LOADED_TABLES = (
    "sales_weekly",
    "calendar_weekly",
    "availability_runs",
    "availability_run_weeks",
    "price_episodes",
)


def load_arrays(cfg: Config, run: RunContext | None = None) -> WeeklyArrays:
    """Read the weekly table and the estimate tables into latest arrays with an as-of source (`arr.at(T)`).

    With `run`, the logical hash of every table read is recorded in its manifest."""
    with connect(cfg.path("duckdb"), read_only=True) as con:
        frames = {t: con.execute(f"SELECT * FROM {t}").df() for t in LOADED_TABLES}
        if run is not None:
            for t in LOADED_TABLES:
                run.record_table_read(con, t)
    fz = cfg.settings.false_zero
    return build_arrays(
        frames["sales_weekly"],
        frames["calendar_weekly"],
        frames["availability_runs"],
        frames["availability_run_weeks"],
        frames["price_episodes"],
        fz.method,
        fz.max_run_days,
        list(fz.impute_strata),
    )


def load_signals(cfg: Config) -> pd.DataFrame | None:
    """Verified promo records (from the Signal Agent) if present."""
    with connect(cfg.path("duckdb"), read_only=True) as con:
        if "promo_events" not in tables(con):
            return None
        return con.execute("SELECT * FROM promo_events").df()


def backtest_path(cfg: Config, window: str) -> Path:
    return cfg.path("processed") / f"backtest_{window}.pkl"


def save_backtest(cfg: Config, res: BacktestResult, window: str, run_dir: Path) -> None:
    """Persist a backtest result (internal artifact) to the run folder and the processed pointer."""
    for p in (run_dir / f"backtest_{window}.pkl", backtest_path(cfg, window)):
        tmp = p.with_suffix(".tmp")
        with tmp.open("wb") as fh:
            pickle.dump(res, fh)
        tmp.replace(p)


# Module paths before the 2026-12-20 rename to company-style package names. Backtest results saved earlier (including
# the frozen test run) were pickled under the old paths; this map lets them load unchanged.
RENAMED_MODULES = {
    "mfa.data": "mfa.ingestion",
    "mfa.features": "mfa.feature_engineering",
    "mfa.forecast": "mfa.demand_forecasting",
    "mfa.inventory": "mfa.inventory_simulation",
    "mfa.agents": "mfa.ai_agents",
    "mfa.guardrails": "mfa.governance_controls",
    "mfa.outputs": "mfa.planning_outputs",
    "mfa.eval": "mfa.model_validation",
    "mfa.contracts": "mfa.data_contracts",
    "mfa.signals": "mfa.promo_intake",
    "mfa.reconcile": "mfa.promo_reconciliation",
}


def renamed_module(module: str) -> str:
    """New module path for a pre-rename one (unchanged if it was not renamed)."""
    for old, new in RENAMED_MODULES.items():
        if module == old or module.startswith(old + "."):
            return new + module[len(old) :]
    return module


class _RenamingUnpickler(pickle.Unpickler):
    def find_class(self, module: str, name: str) -> Any:
        return super().find_class(renamed_module(module), name)


def load_backtest(cfg: Config, window: str) -> BacktestResult:
    with backtest_path(cfg, window).open("rb") as fh:
        res: BacktestResult = _RenamingUnpickler(fh).load()
    return res


DEV_INPUTS = ("isolated", "synthetic_full")


def step_backtest(
    cfg: Config,
    window: str = "dev",
    with_statsforecast: bool = True,
    release: bool | None = None,
    dev_input: str = "isolated",
) -> str:
    """Rolling-origin backtest, champion selection (dev only), forecast + inventory evaluation tables.

    dev_input: 'isolated' (registered; the development database of ADR-020) or 'synthetic_full' (the SYNTHETIC demo
    panel only, which has no frozen test and no raw files)."""
    if dev_input not in DEV_INPUTS:
        raise ValueError(f"dev_input must be one of {DEV_INPUTS}")
    with RunContext(cfg, f"backtest-{window}", release=release) as run:
        run.add("dev_input", dev_input)
        return _step_backtest(cfg, window, with_statsforecast, dev_input, run)


def _step_backtest(
    cfg: Config, window: str, with_statsforecast: bool, dev_input: str, run: RunContext
) -> str:
    from mfa.demand_forecasting.tracks import SYNTHETIC_ADVANCE_LABEL
    from mfa.ingestion.dev_window import load_dev_arrays
    from mfa.inventory_simulation.simulate import settings_from, tradeoff_table
    from mfa.model_validation.eval_forecast import (
        by_block,
        by_lag,
        by_slice,
        fva_table,
        fva_table_track_b,
        overall_table,
        pass_bars,
        signal_by_segment_table,
        signal_hindsight_table,
        signal_lift_table,
        where_it_fails,
    )

    run_id, run_dir = run.run_id, run.dir
    run.record_seed("lightgbm", cfg.settings.seed)
    # ADR-020: the development backtest reads only the isolated development database (no frozen sales or prices)
    arr = load_dev_arrays(cfg, run) if window == "dev" and dev_input == "isolated" else load_arrays(cfg, run)
    signals = load_signals(cfg)
    if signals is not None and window == "dev" and "dev_cutoff_ok" in signals:
        # strict development cutoff (ADR-017): records generated from prices after the development end are excluded
        signals = signals[signals["dev_cutoff_ok"].astype(bool)].reset_index(drop=True)
    init = None
    dev = None
    choice_path = cfg.path("processed") / "champion_choice.json"
    if window == "test":
        dev = load_backtest(cfg, "dev")
        init = dev.final_offsets
    res = run_backtest(arr, cfg, window, signals, with_statsforecast, initial_offsets=init)
    win = make_windows(arr.W, cfg)
    if window == "dev":
        choice = forward_champion(
            res, cfg, win.dev_end, allow_missing=not with_statsforecast
        )  # final choice: model for a future cycle (v2.4 14.6)
        save_json(choice_path, choice)
    else:
        choice = json.loads(choice_path.read_text())
        fixed_champion(res, cfg, choice, history=dev)
    if window == "dev" and signals is not None and "source" in signals:
        calendar_only = signals[signals["source"] == "retailer_feed"]
        add_signal_variant(res, arr, calendar_only, "champion_calendar", cfg.settings.forecast.signal_lift)
    save_backtest(cfg, res, window, run_dir)

    reports = cfg.path("reports")
    tag = "" if window == "dev" else "_test"
    # Track A (I0, primary; ADR-019): headline tables keep their file names and hold I0 models only
    key_models = ["snaive", "planner_proxy_i0", "lgbm", "champion"]
    # Track B (SYNTHETIC I1/I2 scenarios): separate, labeled files; never pass/fail or headline
    key_models_b = ["champion", "planner_proxy", "champion_signal_ml", "champion_signal"]
    overall = overall_table(res)
    tables_out = {
        "overall": overall,
        "by_lag": by_lag(res, cfg.context.planning.report_lags, key_models),
        "by_slice": by_slice(res, key_models),
        "by_block": by_block(res, key_models),
        "fva": fva_table(res),
        "overall_trackB_SYNTHETIC": overall_table(res, track="B"),
        "by_slice_trackB_SYNTHETIC": by_slice(res, key_models_b, signal_slice=True),
        "fva_trackB_SYNTHETIC": fva_table_track_b(res),
        "signal_lift": signal_lift_table(res),
        "signal_hindsight": signal_hindsight_table(res),
        "signal_by_segment": signal_by_segment_table(res),
    }
    worst_series, worst_slices = where_it_fails(res, "champion")
    tables_out["worst_series"] = worst_series
    tables_out["worst_slices"] = worst_slices
    inv = cfg.context.inventory
    trade, seg_fill = tradeoff_table(
        res,
        arr,
        ["snaive", "planner_proxy_i0", "champion"],
        inv.service_levels,
        settings_from(cfg),
        window=window,
    )
    tables_out["inventory_tradeoff"] = trade
    tables_out["inventory_fill_by_segment"] = seg_fill
    for name, df in tables_out.items():
        atomic_write_csv(reports / f"forecast_{name}{tag}.csv", df)
        atomic_write_csv(run_dir / f"forecast_{name}.csv", df)
    bars = pass_bars(res)
    raw_m = res.scored
    from mfa.demand_forecasting.metrics import wape

    bars["champion_wape_vs_raw_units"] = wape(res.actual_raw[raw_m], res.forecasts["champion"][raw_m])
    summary = {
        "run_id": run_id,
        "window": window,
        "champion_choice": choice,
        "pass_bars": bars,
        "scored_rows": int(res.scored.sum()),
        "series": int(res.actual.shape[0]),
        "tracks": {
            "A_I0_primary": "pass bars, champion selection, headline metrics and FVA; no SYNTHETIC promotion record",
            "B_synthetic_scenario": SYNTHETIC_ADVANCE_LABEL,
        },
        "track_b_synthetic_records_available": 0 if signals is None else len(signals),
        "feature_importance_top": dict(sorted(res.feature_importance.items(), key=lambda kv: -kv[1])[:12]),
    }
    save_json(reports / f"forecast_summary{tag}.json", summary)
    run.record_output_file(reports / f"forecast_summary{tag}.json")
    run.add("summary", summary)
    run.add("feature_schema", res.feature_schema)  # P2-14
    run.add("model_failures", res.model_failures)
    run.add("fallback_counts", res.fallbacks)
    _log_mlflow(cfg, run_id, window, overall, bars)
    log.info(
        "backtest_done",
        run_id=run_id,
        window=window,
        champion_wape=bars["champion_wape"],
        snaive_wape=bars["snaive_wape"],
        PASS=bars["PASS"],
    )
    return run_id


def _log_mlflow(cfg: Config, run_id: str, window: str, overall: pd.DataFrame, bars: dict[str, Any]) -> None:
    """Log backtest metrics to the local MLflow file store (best effort; never breaks the pipeline)."""
    try:
        import os

        os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
        os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
        import mlflow

        mlflow.set_tracking_uri((cfg.root / "mlruns").as_uri())
        mlflow.set_experiment("mfa-backtest")
        with mlflow.start_run(run_name=run_id):
            mlflow.log_params({"window": window, "config_hash": cfg.hash()})
            for r in rows(overall):
                mlflow.log_metric(f"wape_{r.model}", float(r.wape))
            mlflow.log_metric("champion_bias", float(bars["champion_bias"]))
    except Exception as exc:
        log.warning("mlflow_skipped", error=str(exc))
