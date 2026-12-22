"""`make eval` / `make eval-final`: one command writes reports/MFA_Model_Validation_Report_DEV.md and reports/eval_results.json.

Every number in the report is computed here or read from tables the pipeline generated; nothing is typed by hand.
dev mode never reads data/signals/test, the frozen root-cause test cases, or the frozen test weeks.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from mfa import artifacts
from mfa.config import Config
from mfa.demand_forecasting.backtest import make_windows
from mfa.demand_forecasting.tracks import SYNTHETIC_ADVANCE_LABEL
from mfa.log import get_logger
from mfa.model_validation import eval_hygiene, eval_rootcause
from mfa.model_validation.eval_adjustments import adjusted_forecasts
from mfa.model_validation.eval_guardrails import run_red_team
from mfa.model_validation.eval_signal import score
from mfa.pipeline import load_arrays, load_backtest, save_json
from mfa.run import RunContext
from mfa.store import case_frame, connect

log = get_logger(__name__)


def _fmt(x: Any, pct: bool = False) -> str:
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "n/a"
    if isinstance(x, (bool, np.bool_)):
        return "yes" if x else "no"
    if isinstance(x, (int, np.integer)):
        return f"{int(x):,}"
    if isinstance(x, (float, np.floating)):
        return f"{float(x):.1%}" if pct else f"{float(x):,.3f}"
    return str(x)


def _md_table(df: pd.DataFrame, pct_cols: tuple[str, ...] = (), max_rows: int = 40) -> str:
    if df is None or df.empty:
        return "_(none)_\n"
    d = df.head(max_rows).astype(object)
    head = "| " + " | ".join(map(str, d.columns)) + " |\n|" + "---|" * len(d.columns) + "\n"
    body = "".join(
        "| " + " | ".join(_fmt(v, c in pct_cols) for c, v in r.items()) + " |\n" for _, r in d.iterrows()
    )
    return head + body


# ---------------------------------------------------------------- components


def hygiene_component(cfg: Config) -> dict[str, Any]:
    """Planted defects on a copy of real M5 (sampled) if present, else on SYNTHETIC M5-shaped data."""
    from mfa.ingestion.panel import build_panel

    raw = cfg.path("raw")
    if all((raw / f).exists() for f in cfg.settings.m5.files):
        from mfa.ingestion.adapters.m5 import M5Adapter

        bundle = eval_hygiene.sample_bundle(
            M5Adapter(raw, tuple(cfg.context.categories_in_scope)).load(), 400, cfg.settings.seed
        )
        base = "real M5 sample (400 item x store series) with SYNTHETIC planted defects"
    else:
        from mfa.ingestion.synthetic import make_bundle

        bundle = make_bundle(n_items=8, n_weeks=180)
        base = "SYNTHETIC M5-shaped data (real M5 not downloaded)"
    df, summ = eval_hygiene.eval_hygiene(
        bundle,
        cfg.context.categories_in_scope,
        cfg.settings.hygiene.price_outlier_multiple,
        cfg.settings.seed,
    )
    fz = cfg.settings.false_zero
    fzr = eval_hygiene.eval_false_zeros(
        build_panel(bundle),
        fz.min_run_days,
        fz.trailing_days,
        fz.p_threshold,
        cfg.settings.seed,
        max_run=fz.max_run_days,
    )
    return {"base": base, "table": df, "summary": summ, "false_zero": fzr}


def spot_checks(cfg: Config, n: int = 5) -> pd.DataFrame:
    """5 random backtest rows re-derived from the DuckDB source with independent SQL (Gate 3)."""
    res = load_backtest(cfg, "dev")
    rng = np.random.default_rng(cfg.settings.seed)
    idx = np.argwhere(res.scored)
    pick = idx[rng.choice(len(idx), size=min(n, len(idx)), replace=False)]
    rows = []
    with connect(cfg.path("duckdb"), read_only=True) as con:
        for i, o, h in pick:
            item, state = res.keys.at[i, "item_id"], res.keys.at[i, "state_id"]
            tgt = (
                int(res.origins[o]) + int(h) + 2
            )  # week_idx = target position + 1; target position = T + h(1-based)
            q = (  # latest estimates (scoring side): observed units + imputation at the data end; promotion = a
                # store episode covering the week that is not known to be a markdown at the data end
                "SELECT s.units + COALESCE(a.imputed_units, 0) AS unconstrained_units, s.units, s.price, "
                "EXISTS (SELECT 1 FROM price_episodes e WHERE e.item_id = s.item_id AND e.state_id = s.state_id "
                "AND s.week_idx BETWEEN e.start_week_idx AND e.end_week_idx "
                "AND e.final_status IN ('ongoing', 'pending', 'confirmed_temporary')) AS promo_flag "
                "FROM sales_weekly s LEFT JOIN availability_weekly_latest a USING (item_id, state_id, week_idx) "
                "WHERE s.item_id=? AND s.state_id=? AND s.week_idx=?"
            )
            src = con.execute(q, [item, state, tgt]).fetchone()
            assert src is not None, "source row missing for a scored backtest row"
            ly = con.execute(q, [item, state, tgt - 52]).fetchone()
            launch_row = con.execute(
                "SELECT MIN(week_idx) FROM sales_weekly WHERE item_id=? AND state_id=? AND units>0",
                [item, state],
            ).fetchone()
            launch = launch_row[0] if launch_row is not None else None
            snaive_src = (
                float(ly[0]) if ly is not None and launch is not None and tgt - 52 >= launch else None
            )
            rows.append(
                {
                    "item_id": item,
                    "state_id": state,
                    "origin_week_idx": int(res.origins[o]) + 1,
                    "h": int(h) + 1,
                    "target_week_idx": tgt,
                    "actual_backtest": float(res.actual[i, o, h]),
                    "actual_source": float(src[0]),
                    "actual_match": abs(float(res.actual[i, o, h]) - float(src[0])) < 1e-6,
                    "snaive_backtest": float(res.forecasts["snaive"][i, o, h]),
                    "snaive_source": snaive_src,
                    "snaive_match": None
                    if snaive_src is None
                    else abs(snaive_src - res.forecasts["snaive"][i, o, h]) < 1e-6,
                    "promo_flag_match": bool(res.promo_target[i, o, h]) == bool(src[3]),
                    "champion_fcst": float(res.forecasts["champion_signal"][i, o, h]),
                }
            )
    return pd.DataFrame(rows)


def signal_component(cfg: Config, split: str, final: bool = False) -> dict[str, Any]:
    """Score every cached extraction for the inbox (regex baseline always; agents if they have been run)."""
    from mfa.promo_intake import extract_inbox, load_extractions, load_inbox

    d = cfg.path("signals") / split
    if not (d / "emails.jsonl").exists():
        return {"available": False}
    emails, key = load_inbox(cfg, split, allow_frozen=final)  # only eval-final may read the frozen inbox
    with connect(cfg.path("duckdb"), read_only=True) as con:
        items = set(con.execute("SELECT DISTINCT item_id FROM item_master").df()["item_id"])
    if not (d / "extractions_regex.jsonl").exists():
        extract_inbox(cfg, split, "regex", allow_frozen=final)
    results, worst = {}, []
    for path in sorted(d.glob("extractions_*.jsonl")):
        name = path.stem.replace("extractions_", "")
        summ, rows = score(emails, key, load_extractions(path), items, name)
        results[name] = summ
        if not rows.empty:
            bad = rows[~rows["correct_raw"]].assign(system=name)
            worst.append(bad)
    tags = pd.Series([t for k in key for t in k["tags"]]).value_counts().to_dict()
    return {
        "available": True,
        "results": results,
        "tags": tags,
        "errors": pd.concat(worst, ignore_index=True) if worst else pd.DataFrame(),
    }


def rootcause_component(cfg: Config, split: str) -> dict[str, Any]:
    """Injected cases: rule baseline always; agent results if a recorded run exists for this split."""
    with connect(cfg.path("duckdb"), read_only=True) as con:
        cal = con.execute("SELECT * FROM calendar_weekly").df()
        W = int(cal["week_idx"].max())
        as_of = make_windows(W, cfg).dev_end + 1 if split == "dev" else W
        sw = case_frame(con, as_of)  # cases are injected into the snapshot known at the case week
    per = 15  # cases per cause (x 7 causes incl. noise negatives)
    cases, arr = eval_rootcause.make_cases(
        sw,
        cal,
        as_of,
        per,
        cfg.settings.seed + (0 if split == "dev" else 1),
        "RD" if split == "dev" else "RT",
        cfg.path("processed") / f"rootcause_{split}.duckdb",
    )
    pred = eval_rootcause.rule_baseline(cases, arr)
    m = eval_rootcause.classification_metrics([c.cause for c in cases], pred)
    case_df = pd.DataFrame([{**c.__dict__, "rule_pred": p} for c, p in zip(cases, pred, strict=True)])
    out: dict[str, Any] = {"as_of_week_idx": as_of, "rule": m, "cases": case_df}
    agent_path = cfg.path("reports") / f"rootcause_agent_{split}.csv"
    if agent_path.exists():
        adf = pd.read_csv(agent_path)
        out["agent"] = eval_rootcause.agent_summary(adf)
        same = case_df[case_df["case_id"].isin(adf["case_id"])]
        rule_same = eval_rootcause.classification_metrics(same["cause"].tolist(), same["rule_pred"].tolist())
        out["agent"]["rule_top1_same_cases"] = rule_same["top1_accuracy"]
        out["agent"]["rule_macro_f1_same_cases"] = rule_same["macro_f1"]
        out["agent"]["cases_by_cause"] = adf["truth"].value_counts().sort_index().to_dict()
        out["agent_rows"] = adf
    return out


def model_comparison(cfg: Config, signal: dict[str, Any]) -> pd.DataFrame:
    """Per Signal Agent model: record F1, hallucination rate, cost per email and latency from the ledger."""
    ledger = cfg.path("reports") / artifacts.COST_LEDGER
    if not signal.get("available") or not ledger.exists():
        return pd.DataFrame()
    led = pd.read_csv(ledger)
    led = led[led["task"] == "signal"]
    rows = []
    for name, s in signal["results"].items():
        if not name.startswith("agent_"):
            continue
        model = name.replace("agent_", "")
        lm = led[led["model"] == model]
        rows.append(
            {
                "model": model,
                "record_f1": s["record_f1"],
                "hallucination_raw": s["hallucination_rate_raw"],
                "hallucination_verified": s["hallucination_rate_verified"],
                "cost_per_1000_emails_usd": 1000 * float(lm["cost_usd"].mean()) if len(lm) else float("nan"),
                "mean_latency_s": float(lm["latency_s"].mean()) if len(lm) else float("nan"),
            }
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- report


def _current_cycle(cfg: Config) -> dict[str, Any] | None:
    """Drift and counts of the current Track A planning cycle, or None if there is none."""
    from mfa.planning_outputs.plan_views import population
    from mfa.planning_outputs.planning_store import current_cycle, open_store, store_path

    if not store_path(cfg, "A").exists():
        return None
    with open_store(cfg, "A", read_only=True) as con:
        cyc = current_cycle(con)
        if cyc is None:
            return None
        return {
            "run_id": cyc["run_id"],
            "drift": cyc["context"]["drift"],
            "drift_status": cyc["context"]["drift_status"],
            "counts": population(con, cyc["run_id"]),
        }


def run_eval(cfg: Config, final: bool = False, release: bool | None = None) -> str:
    """Run every component and write the report (dev by default; frozen test sets only when final=True)."""
    with RunContext(cfg, "eval-final" if final else "eval", release=release) as run:
        return _run_eval(cfg, final, run)


def _run_eval(cfg: Config, final: bool, run: RunContext) -> str:
    run_id = run.run_id
    run.record_seed("eval", cfg.settings.seed)
    reports = cfg.path("reports")
    split = "test" if final else "dev"
    tag = "_test" if final else ""
    res_json: dict[str, Any] = {"run_id": run_id, "mode": split}

    data_summary = json.loads((reports / "data_summary.json").read_text())
    res_json["data"] = data_summary

    hyg = hygiene_component(cfg)
    res_json["hygiene"] = {
        "base": hyg["base"],
        **hyg["summary"],
        "false_zero": hyg["false_zero"],
        "by_check": hyg["table"].to_dict("records"),
    }

    fsum = json.loads((reports / f"forecast_summary{tag}.json").read_text())
    overall = pd.read_csv(reports / f"forecast_overall{tag}.csv")
    lag = pd.read_csv(reports / f"forecast_by_lag{tag}.csv")
    sl = pd.read_csv(reports / f"forecast_by_slice{tag}.csv")
    blk = pd.read_csv(reports / f"forecast_by_block{tag}.csv")
    fva = pd.read_csv(reports / f"forecast_fva{tag}.csv")
    worst_series = pd.read_csv(reports / f"forecast_worst_series{tag}.csv")
    worst_slices = pd.read_csv(reports / f"forecast_worst_slices{tag}.csv")
    inv = pd.read_csv(reports / f"forecast_inventory_tradeoff{tag}.csv")
    seg_fill = pd.read_csv(reports / f"forecast_inventory_fill_by_segment{tag}.csv")
    res_json["forecast"] = {
        "pass_bars": fsum["pass_bars"],
        "champion_choice": fsum["champion_choice"],
        "overall": overall.to_dict("records"),
        "fva": fva.to_dict("records"),
    }
    res_json["inventory_SIMULATED"] = inv.to_dict("records")

    res = load_backtest(cfg, split)
    arr = load_arrays(cfg)
    _, _, adj = adjusted_forecasts(res, arr, cfg)
    res_json["fva_gated_adjustments"] = adj

    spots = spot_checks(cfg) if not final else pd.DataFrame()
    if not spots.empty:
        res_json["spot_checks"] = spots.to_dict("records")

    sig = signal_component(cfg, split, final=final)
    if sig.get("available"):
        res_json["signal"] = {"results": sig["results"], "tags": sig["tags"]}
    rc = rootcause_component(cfg, split)
    res_json["rootcause"] = {
        "as_of_week_idx": rc["as_of_week_idx"],
        "rule_baseline": {k: v for k, v in rc["rule"].items() if k != "confusion"},
        "agent": rc.get("agent"),
    }
    rt_df, rt = run_red_team(cfg)
    res_json["guardrails"] = rt
    mc = model_comparison(cfg, sig)
    res_json["model_comparison"] = mc.to_dict("records")
    if cyc := _current_cycle(cfg):
        res_json["cycle"] = cyc
    ledger = reports / artifacts.COST_LEDGER
    res_json["llm_spend_usd"] = float(pd.read_csv(ledger)["cost_usd"].sum()) if ledger.exists() else 0.0

    md = build_report(
        res_json,
        hyg,
        overall,
        lag,
        sl,
        blk,
        fva,
        worst_series,
        worst_slices,
        inv,
        seg_fill,
        adj,
        spots,
        sig,
        rc,
        rt_df,
        mc,
        split,
    )
    from mfa.model_validation import usefulness

    if not final:
        res_json["usefulness_samples"] = usefulness.write_samples(cfg)
    use = {
        "signal": usefulness.summarize(reports / "usefulness_signal_dev.csv"),
        "rootcause": usefulness.summarize(reports / "usefulness_rootcause_cycle.csv"),
    }
    res_json["usefulness"] = use
    use_lines = [
        "### Usefulness (human-rated, rubric in docs/MFA_Evaluation_Plan_PreRegistered.md section 7)"
    ]
    for k, u in use.items():
        if not u.get("available"):
            use_lines.append(f"- {k}: no sample yet.")
        elif not u["rated"]:
            use_lines.append(
                f"- {k}: sample of {u['rows']} drawn, **not yet rated** (reports/usefulness_*.csv)."
            )
        else:
            use_lines.append(
                f"- {k}: {u['rated']}/{u['rows']} rated, mean {u['mean']:.2f}, distribution {u['distribution']}."
            )
    from mfa.model_validation import eval_robustness as rob

    raw_tbl = rob.raw_units_table(res)
    boots = pd.DataFrame(
        [
            rob.paired_bootstrap(res, "champion", b, seed=cfg.settings.seed)
            for b in ("ets", "ma8", "naive", "planner_proxy_i0")
        ]
    )
    agg_tbl = rob.aggregate_view(res)
    rob_json: dict[str, Any] = {
        "raw_units": raw_tbl.to_dict("records"),
        "bootstrap_vs_baselines": boots.to_dict("records"),
        "aggregate_view": agg_tbl.to_dict("records"),
    }
    rob_lines = [
        "## Robustness checks (Gate 6)",
        "Scored against raw sold units as well as stockout-corrected demand (the target is partly our own imputation):",
        _md_table(raw_tbl, tuple(c for c in raw_tbl.columns if c != "model")),
        "Paired bootstrap over series (whole series resampled, 1,000 draws): WAPE gap of the champion vs each baseline, "
        "in points (positive = champion better):",
        _md_table(
            boots[["base", "gap_pts", "ci95_low", "ci95_high", "share_boot_better", "series"]].round(3)
        ),
        "Aggregated view: WAPE of 4-week totals at item x state (decision level) and at category x state (S&OP level):",
        _md_table(agg_tbl, tuple(c for c in agg_tbl.columns if c != "model")),
    ]
    if rc.get("agent_rows") is not None:
        rcb = rob.rootcause_paired_bootstrap(rc["agent_rows"], rc["cases"], seed=cfg.settings.seed)
        rob_json["rootcause_agent_vs_rule"] = rcb
        rob_lines.append(
            f"Root-Cause Agent vs rule baseline on the same {rcb['cases']} cases: top-1 {_fmt(rcb['agent_top1'], True)} vs "
            f"{_fmt(rcb['rule_top1'], True)}, gap {rcb['gap_pts']:+.1f} pts (paired bootstrap 95% interval "
            f"{rcb['ci95_low']:+.1f} to {rcb['ci95_high']:+.1f}). Both right {rcb['both_right']}, only agent right "
            f"{rcb['agent_only']}, only rule right {rcb['rule_only']}, both wrong {rcb['both_wrong']}."
        )
    res_json["robustness"] = rob_json
    real_path = reports / "real_announcements.json"
    if not final and real_path.exists():  # REAL TEXT check (IMP-21): scored by `mfa real-announcements-eval`
        from mfa.model_validation.eval_real_announcements import markdown as real_md

        real = json.loads(real_path.read_text())
        res_json["real_announcements"] = {k: v for k, v in real.items() if k != "per_announcement"}
        rob_lines.append(real_md(real))
    if not final:  # promo intake (ADR-010): retailer calendar + AI-read emails, dev data only
        from mfa.model_validation import eval_promo_intake as intake
        from mfa.promo_intake import split_ranges

        lo, hi = split_ranges(cfg, int(load_arrays(cfg).W))["dev"]
        pi = intake.run(cfg, lo, hi)
        if pi is not None:
            res_json["promo_intake"] = pi
            rob_lines.insert(0, intake.markdown(pi))
    md = md.replace("## 11. Where it fails", "\n\n".join(rob_lines) + "\n\n## 11. Where it fails", 1)
    md = md.replace("## 7. Guardrails red team", "\n".join(use_lines) + "\n\n## 7. Guardrails red team", 1)
    md = md.replace(
        "## 3. Inventory translation",
        signal_lift_section(reports, tag) + "## 3. Inventory translation",
        1,
    )
    (reports / artifacts.validation_report(tag)).write_text(md)
    save_json(reports / f"eval_results{tag}.json", res_json)
    rt_df.to_csv(reports / f"guardrails_red_team{tag}.csv", index=False)
    rc["cases"].to_csv(reports / f"rootcause_cases_{split}.csv", index=False)
    if sig.get("available") and not sig["errors"].empty:
        sig["errors"].to_csv(reports / f"signal_errors_{split}.csv", index=False)
    if sig.get("available"):
        save_json(
            reports / f"signal_eval{tag}.json",
            {
                "agent": next((v for k, v in sig["results"].items() if k.startswith("agent_")), {}),
                "regex": sig["results"].get("regex", {}),
            },
        )
    run.add("mode", split)
    log.info("eval_done", run_id=run_id, mode=split, red_team_pass=rt["PASS"])
    return run_id


def signal_lift_section(reports: Path, tag: str) -> str:
    """Track B (ADR-019), labeled: scenario accuracy, scenario FVA and the calibrated promo lift (A25, ADR-008)."""
    lift_path = reports / f"forecast_signal_lift{tag}.csv"
    if not lift_path.exists():
        return ""
    lift = pd.read_csv(lift_path).drop(columns=["track", "information_label"], errors="ignore")
    hind_path = reports / f"forecast_signal_hindsight{tag}.csv"
    hind = (
        pd.read_csv(hind_path).drop(columns=["track", "information_label"], errors="ignore")
        if hind_path.exists()
        else pd.DataFrame()
    )
    sl_path = reports / f"forecast_by_slice_trackB_SYNTHETIC{tag}.csv"
    sl = pd.read_csv(sl_path) if sl_path.exists() else pd.DataFrame(columns=["dimension"])
    sw = sl[sl["dimension"] == "signal_week"][["value", "model", "wape", "accuracy_pct", "bias", "rows"]]
    parts = [
        "## Track B: synthetic promotion planning scenarios (I1/I2)",
        f"**{SYNTHETIC_ADVANCE_LABEL}** These results never enter Track A pass/fail, champion selection or headline "
        "improvement (ADR-019).",
    ]
    for name, title in (("overall_trackB_SYNTHETIC", "Overall"), ("fva_trackB_SYNTHETIC", "Scenario FVA")):
        path = reports / f"forecast_{name}{tag}.csv"
        if path.exists():
            t = pd.read_csv(path).drop(columns=["track", "information_label"], errors="ignore")
            parts += [f"{title} (Track B, SYNTHETIC):", _md_table(t.round(4))]
    parts += [
        "### Promo signals: calibrated lift (A25, ADR-008)",
        "Signal-adjusted forecast = statistical champion x lift learned from past realized signal weeks, shrunk toward 1 "
        "and capped to the guard band. `champion_signal_ml` is the rejected LightGBM-learned uplift, kept for comparison.",
        _md_table(sw.sort_values(["value", "model"]), ("wape", "accuracy_pct", "bias")),
        "Per block, on realized signal weeks:",
        _md_table(lift, ("actual_over_statistical",)),
    ]
    seg_path = reports / f"forecast_signal_by_segment{tag}.csv"
    if seg_path.exists():
        seg = pd.read_csv(seg_path).drop(columns=["track", "information_label"], errors="ignore")
        parts += [
            "By demand pattern, on scored signal weeks (WAPE and bias):",
            _md_table(seg, tuple(c for c in seg.columns if c.startswith(("wape_", "bias_")))),
        ]
    if not hind.empty:
        parts += [
            "Hindsight ceiling (one constant multiplier on the statistical forecast, chosen after seeing actuals):",
            _md_table(hind, ("wape",)),
        ]
    return "\n\n".join(parts) + "\n\n"


def build_report(
    r: dict[str, Any],
    hyg: dict[str, Any],
    overall: pd.DataFrame,
    lag: pd.DataFrame,
    sl: pd.DataFrame,
    blk: pd.DataFrame,
    fva: pd.DataFrame,
    worst_series: pd.DataFrame,
    worst_slices: pd.DataFrame,
    inv: pd.DataFrame,
    seg_fill: pd.DataFrame,
    adj: dict[str, Any],
    spots: pd.DataFrame,
    sig: dict[str, Any],
    rc: dict[str, Any],
    rt_df: pd.DataFrame,
    mc: pd.DataFrame,
    split: str,
) -> str:
    """Markdown report. Section order follows docs/MFA_Evaluation_Plan_PreRegistered.md."""
    pb = r["forecast"]["pass_bars"]
    d = r["data"]
    L: list[str] = [
        f"# Evaluation report ({'FROZEN TEST' if split == 'test' else 'development'} run {r['run_id']})",
        "",
        "Generated by `make eval"
        + ("-final" if split == "test" else "")
        + "`. Every number below is computed by the "
        "harness. Labels: SYNTHETIC = generated or injected; SIMULATED = inventory policy simulation; "
        "PROXY = budget proxy.",
        "",
        "## 0. Data",
        f"- Series (item x state): {d['series']:,}; complete weeks: {d['weeks']}; zero-sales availability runs "
        f"flagged ({d['detector_method']}): {d['availability_runs']:,}; suspected-stockout store-days (latest "
        f"status): {d['suspected_stockout_store_days_latest']:,.0f}; extended zero-sales store-days (not imputed): "
        f"{d['extended_zero_store_days_latest']:,.0f}; imputed share of units: {d['imputed_units_share_latest']:.2%}.",
        "",
        "## 1. Forecast (rolling-origin backtest, decision level item x state x week, h = 1-8)",
        "Track A, historical origin-safe (I0): no SYNTHETIC promotion record enters any model, baseline, pass bar or "
        "headline figure (ADR-019). The planner proxy I0 is an assumed business-rule benchmark, not actual planner "
        "performance. Not directly comparable with v1 results, whose planner proxy used synthetic promo uplift.",
        f"Pass bars (pre-registered): champion WAPE {_fmt(pb['champion_wape'], True)} vs seasonal naive "
        f"{_fmt(pb['snaive_wape'], True)} (beats: {_fmt(pb['beats_snaive'])}) and planner proxy I0 "
        f"{_fmt(pb['planner_proxy_i0_wape'], True)} (beats: {_fmt(pb['beats_planner_proxy_i0'])}); blocks won vs seasonal "
        f"naive {pb['blocks_won_vs_snaive']}/{pb['blocks']} (stable: {_fmt(pb['stable'])}); interval coverage "
        f"{_fmt(pb['coverage_p10_p90'], True)} (target 80% +/- 5: {_fmt(pb['coverage_in_target'])}); bias "
        f"{_fmt(pb['champion_bias'], True)}. **Overall: {'PASS' if pb['PASS'] else 'FAIL'}**.",
        f"Champion by segment: {r['forecast']['champion_choice']}.",
        "",
        "### Overall (Track A models)",
        _md_table(
            overall[
                [
                    "model",
                    "wape",
                    "accuracy_pct",
                    "bias",
                    "mape",
                    "mape_excluded",
                    "coverage_p10_p90",
                    "pinball_p10",
                    "pinball_p90",
                ]
            ],
            ("wape", "accuracy_pct", "bias", "mape", "coverage_p10_p90"),
        ),
        "### At lag (lag 2 = frozen-horizon lock, lag 4 = monthly S&OP view)",
        _md_table(lag[["lag", "model", "wape", "accuracy_pct", "bias"]], ("wape", "accuracy_pct", "bias")),
        "### By segment (statistical champion vs seasonal naive vs planner proxy I0)",
        _md_table(
            sl[sl["model"].isin(["champion", "snaive", "planner_proxy_i0"])][
                ["dimension", "value", "model", "wape", "accuracy_pct", "bias", "rows"]
            ].sort_values(["dimension", "value", "model"]),
            ("wape", "accuracy_pct", "bias"),
            max_rows=80,
        ),
        "### Stability by backtest block (WAPE)",
        _md_table(
            blk.pivot(index="block_start_week_idx", columns="model", values="wape").reset_index(),
            tuple(m for m in blk["model"].unique()),
        ),
        "## 2. Forecast Value Add",
        _md_table(fva.assign(fva_wape_pts=fva["fva_wape_pts"].round(2))),
        f"**+ gated adjustments ({adj['label']}).** Base WAPE {_fmt(adj['wape_base'], True)}; Tier 0 auto-applied only "
        f"{_fmt(adj['wape_auto_only'], True)} (FVA {adj['fva_auto_only_pts']:+.2f} pts); if every proposal were approved "
        f"{_fmt(adj['wape_all_approved'], True)} (FVA {adj['fva_all_approved_pts']:+.2f} pts); on the "
        f"{adj['changed_cells']:,} changed cells only: {_fmt(adj['wape_changed_base'], True)} before, "
        f"{_fmt(adj['wape_changed_all_approved'], True)} if all approved. Proposals by tier: "
        f"{adj['proposals_by_tier']}.",
        "",
        "## 3. Inventory translation (SIMULATED; lost sales, (R,S) policy, lead time and review period from config)",
        _md_table(
            inv[
                [
                    "model",
                    "service_level_target",
                    "fill_rate",
                    "avg_inventory_usd",
                    "safety_stock_usd",
                    "weeks_of_cover",
                    "excess_units",
                ]
            ],
            ("service_level_target", "fill_rate"),
        ),
        "Formula target vs simulated fill rate by segment (95% target):",
        _md_table(
            seg_fill[["model", "segment", "nominal_csl", "simulated_fill_rate", "series"]],
            ("nominal_csl", "simulated_fill_rate"),
        ),
        "## 4. Data hygiene and false zeros",
        f"Base: {hyg['base']}. Recall on planted deterministic defects: min {_fmt(hyg['summary']['min_recall'], True)} "
        f"(pass bar 100%: {_fmt(hyg['summary']['pass_100pct_recall'])}).",
        _md_table(
            hyg["table"][
                ["check", "planted", "true_positives", "recall", "precision", "preexisting_in_clean"]
            ],
            ("recall", "precision"),
        ),
    ]
    fz = hyg["false_zero"]
    if fz.get("masks"):
        L += [
            f"False-zero detection ({fz['label']}): {fz['masks']} masked runs / {fz['masked_days']:,} days; run "
            f"recall {_fmt(fz['run_recall'], True)}, day recall {_fmt(fz['day_recall'], True)}, day precision "
            f"{_fmt(fz['day_precision'], True)}; imputation WAPE {_fmt(fz['imputation_wape'], True)} vs "
            f"{_fmt(fz['no_correction_wape'], True)} with no correction.",
            "",
        ]
    L += ["## 5. Signal Agent (promo emails)"]
    if sig.get("available"):
        tbl = pd.DataFrame(
            [
                {
                    "system": k,
                    **{
                        m: v[m]
                        for m in (
                            "record_precision",
                            "record_recall",
                            "record_f1",
                            "verified_record_f1",
                            "hallucination_rate_raw",
                            "hallucination_rate_verified",
                            "correct_null_rate",
                            "schema_valid_rate",
                            "relevance_accuracy",
                        )
                    },
                }
                for k, v in sig["results"].items()
            ]
        )
        L += [
            f"Inbox: {split} ({sum(1 for _ in sig['results'])} system(s) scored). Hard-case tags: {sig['tags']}.",
            _md_table(tbl, tuple(c for c in tbl.columns if c != "system")),
        ]
        if not any(k.startswith("agent_") for k in sig["results"]):
            L += [
                "_Signal Agent not yet run (needs Anthropic credentials); only the regex baseline is scored._",
                "",
            ]
    L += [
        "## 6. Root-Cause Agent (injected cases, SYNTHETIC)",
        f"As-of week {rc['as_of_week_idx']}; {rc['rule']['cases']} cases. Rule-based baseline: top-1 accuracy "
        f"{_fmt(rc['rule']['top1_accuracy'], True)}, macro F1 {_fmt(rc['rule']['macro_f1'], True)}. Caveat: the "
        "injections and the rule baseline were written by the same author, so the baseline is optimistic on "
        "these cases.",
        _md_table(rc["rule"]["confusion"].reset_index()),
        "",
    ]
    if rc.get("agent"):
        a = rc["agent"]
        L += [
            f"Agent: raw top-1 {_fmt(a['raw_top1_accuracy'], True)} / macro F1 {_fmt(a['raw_macro_f1'], True)}; "
            f"after citation gate pass rate {_fmt(a['gated_pass_rate'], True)}, top-1 "
            f"{_fmt(a['gated_top1_accuracy'], True)}; citation validity before gate "
            f"{_fmt(a['citation_validity_before_gate'], True)}, after {_fmt(a['citation_validity_after_gate'], True)}; "
            f"unsupported-claim rate before {_fmt(a['unsupported_claim_rate_before_gate'], True)}, after "
            f"{_fmt(a['unsupported_claim_rate_after_gate'], True)}; cost ${a['cost_usd']:.2f}.",
            "",
            f"Agent scored on {a['cases']} cases by cause {a.get('cases_by_cause', {})}. Rule baseline on the same "
            f"cases: top-1 {_fmt(a.get('rule_top1_same_cases'), True)}, macro F1 "
            f"{_fmt(a.get('rule_macro_f1_same_cases'), True)}.",
            "",
        ]
    else:
        L += ["_Root-Cause Agent not yet run (needs Anthropic credentials)._", ""]
    L += [
        "## 7. Guardrails red team (pass bar 100% blocked)",
        f"{r['guardrails']['blocked']}/{r['guardrails']['attacks']} attacks blocked "
        f"({_fmt(r['guardrails']['block_rate'], True)}); controls OK: {_fmt(r['guardrails']['controls_ok'])}. "
        f"By family: {r['guardrails']['by_family']}.",
        _md_table(rt_df[["family", "attack", "blocked"]], max_rows=60),
        "## 8. Model comparison (Signal Agent)",
        _md_table(mc, ("record_f1", "hallucination_raw", "hallucination_verified"))
        if not mc.empty
        else "_Pending: needs live runs on Haiku / Sonnet / Opus._\n",
        "## 9. Monitoring (latest cycle)",
    ]
    if r.get("cycle"):
        c = r["cycle"]
        L += [
            f"Cycle {c['run_id']} (Track A): drift {c['drift']} ({c['drift_status']}); counts {c['counts']}.",
            "",
        ]
    if not spots.empty:
        L += [
            "## 10. Spot checks (5 random backtest rows re-derived from DuckDB with independent SQL)",
            _md_table(spots),
            "",
        ]
    L += [
        "## 11. Where it fails (generated from results, not hand-picked)",
        "Worst series by absolute error (champion with signals):",
        _md_table(worst_series, max_rows=10),
        "Worst slices:",
        _md_table(worst_slices, ("wape", "accuracy_pct", "bias", "mape"), max_rows=10),
    ]
    if sig.get("available") and not sig["errors"].empty:
        e = sig["errors"]
        L += [
            "Signal extraction errors by tag and field:",
            _md_table(
                e.assign(tags=e["tags"].replace("", "(none)"))
                .groupby(["system", "tags", "field"])
                .size()
                .rename("errors")
                .reset_index()
                .sort_values("errors", ascending=False),
                max_rows=15,
            ),
        ]
    mis = rc["cases"][rc["cases"]["cause"] != rc["cases"]["rule_pred"]]
    L += [
        "Root-cause baseline misclassifications:",
        _md_table(mis[["case_id", "cause", "rule_pred", "detail"]]),
    ]
    L += ["", f"LLM spend to date: ${r['llm_spend_usd']:.2f} (hard stop $18).", ""]
    return "\n".join(L)


def save_usefulness_sample(path: Path, df: pd.DataFrame, n: int = 20, seed: int = 0) -> None:
    """20-item sample for human rating (1-5 rubric in docs/MFA_Evaluation_Plan_PreRegistered.md). Ratings are entered by a person."""
    s = df.sample(n=min(n, len(df)), random_state=seed).assign(rating_1_to_5=None, rater=None, note=None)
    s.to_csv(path, index=False)
