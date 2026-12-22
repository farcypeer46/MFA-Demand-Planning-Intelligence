"""Builds the Phase 2 remediation evidence package from generated results only (no number typed by hand).

Reads a phase2-dev release run's result files (docs/phase2_remediation/results/), the independent validation and
diagnostics JSON, and fills `package_template.md`: `{{TABLE:name}}` becomes a generated markdown table and
`{{V:name}}` a generated value. Writes docs/MFA_Phase2_Remediation_Evidence_Package.md and
docs/phase2_remediation/results_tables.md (every table, for reviewers).

Run:  uv run python docs/phase2_remediation/build_package.py [results_dir]
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PACKAGE = ROOT / "docs" / "MFA_Phase2_Remediation_Evidence_Package.md"

TRAINING = {
    "lgbm": ("POS (approach A), Tweedie", "I0"),
    "lgbm_est": ("estimated demand (approach B), Tweedie", "I0"),
    "lgbm_avail": ("POS + 3 availability features (approach C), Tweedie", "I0"),
    "lgbm_median": ("POS (approach A), L1 (median)", "I0"),
    "champion": ("per-segment forward choice among registered candidates", "I0"),
    "naive": ("POS history (no fit)", "I0"),
    "snaive": ("POS history (no fit)", "I0"),
    "ma8": ("POS history (no fit)", "I0"),
    "ets": ("POS history, AutoETS per series", "I0"),
    "croston": ("POS history, Croston per series", "I0"),
    "tsb": ("POS history, TSB per series", "I0"),
    "planner_proxy_i0": ("POS history, LY x growth (no uplift)", "I0"),
    "snaive_fiscal": ("POS history, fiscal-week aligned (comparison only)", "I0"),
    "snaive_event": ("POS history, event aligned (comparison only)", "I0"),
}
ORDER = [
    "champion",
    "lgbm",
    "lgbm_median",
    "lgbm_avail",
    "lgbm_est",
    "ets",
    "tsb",
    "croston",
    "ma8",
    "naive",
    "snaive",
    "snaive_fiscal",
    "snaive_event",
    "planner_proxy_i0",
]


def pct(x: Any, k: int = 2) -> str:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return "n/a"
    return "n/a" if v != v else f"{100 * v:.{k}f}%"


def num(x: Any, k: int = 2) -> str:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return "n/a"
    return "n/a" if v != v else f"{v:,.{k}f}"


def intc(x: Any) -> str:
    try:
        return f"{round(float(x)):,}"
    except (TypeError, ValueError):
        return "n/a"


def md(df: pd.DataFrame) -> str:
    cols = [str(c) for c in df.columns]
    out = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    out += ["| " + " | ".join(str(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join(out)


class Results:
    def __init__(self, d: Path) -> None:
        self.d = d

    def csv(self, name: str) -> pd.DataFrame:
        return pd.read_csv(self.d / f"{name}.csv")

    def json(self, name: str) -> Any:
        return json.loads((self.d / f"{name}.json").read_text())


def overall(v: pd.DataFrame) -> pd.DataFrame:
    return v[(v["dimension"] == "overall") & (v["level"] == "all")].set_index("model")


def primary_table(R: Results, view: str, target_label: str) -> tuple[str, dict[str, Any]]:
    v = overall(R.csv(view))
    sc = R.csv("scaled_errors_rmsse_mase").set_index("model")
    iv = R.csv("E9_intervals")
    ivo = iv[(iv["dimension"] == "overall") & (iv["bounds"] == "calibrated")].set_index("model")
    w_sn, w_pp = float(v.loc["snaive", "wape"]), float(v.loc["planner_proxy_i0", "wape"])
    rows, vals = [], {}
    for m in [x for x in ORDER if x in v.index]:
        r = v.loc[m]
        tr, info = TRAINING[m]
        rows.append(
            {
                "Model": f"`{m}`",
                "Training target / fit": tr,
                "Evaluation target": target_label,
                "Info set": info,
                "Eligible rows": intc(r["rows"]),
                "Actual units": intc(r["units"]),
                "WAPE": pct(r["wape"]),
                "Accuracy": pct(r["accuracy_pct"], 1),
                "Bias": pct(r["bias"]),
                "MAE": num(r["mae"], 3),
                "RMSE": num(r["rmse"], 3),
                "RMSSE (rev-wtd)": num(sc.loc[m, "rmsse_revenue_weighted"], 3)
                if m in sc.index and view.startswith("E6")
                else "n/a",
                "P10-P90 coverage": pct(ivo.loc[m, "coverage"], 1)
                if m in ivo.index and view.startswith("E6")
                else "n/a",
                "FVA vs snaive (pp)": num(100 * (w_sn - float(r["wape"])), 2),
                "FVA vs planner proxy I0 (pp)": num(100 * (w_pp - float(r["wape"])), 2),
            }
        )
        vals[m] = r
    return md(pd.DataFrame(rows)), vals


def slice_table(R: Results, dims: list[str], models: list[str]) -> str:
    v = R.csv("E6_E7_views_pos_primary")
    v = v[v["dimension"].isin(dims) & v["model"].isin(models)]
    rows = []
    for (dim, lvl), g in v.groupby(["dimension", "level"], sort=False):
        g = g.set_index("model")
        first = g.iloc[0]
        row = {
            "View": dim,
            "Level": lvl,
            "Rows": intc(first["rows"]),
            "Units": intc(first["units"]),
            "Small sample": "yes" if bool(first["small_sample"]) else "",
        }
        for m in models:
            if m in g.index:
                row[f"WAPE {m}"] = pct(g.loc[m, "wape"])
        if "champion" in g.index:
            row["Bias champion"] = pct(g.loc["champion", "bias"])
        rows.append(row)
    return md(pd.DataFrame(rows))


def tables(R: Results) -> tuple[dict[str, str], dict[str, str]]:
    T: dict[str, str] = {}
    V: dict[str, str] = {}
    summ = R.json("phase2_dev_summary")
    man_candidates = [
        R.d / f"manifest_{summ['run_id']}.json",
        R.d / "manifest.json",
        ROOT / "runs" / summ["run_id"] / "manifest.json",
    ]
    man_path = next((p for p in man_candidates if p.exists()), None)
    man = json.loads(man_path.read_text()) if man_path else {}
    V["run_id"] = summ["run_id"]
    V["runtime_min"] = num(summ["runtime_s"] / 60, 1)
    V["peak_gb"] = num(summ["peak_memory_gb"], 2)
    V["scored_cells"] = intc(summ["scored_cells"])
    V["series"] = intc(summ["series"])
    V["track_b_records"] = intc(summ["track_b_records_used"])
    V["model_failures"] = json.dumps(summ.get("model_failures", {}))
    V["release_run"] = str(summ.get("release_run"))

    # cohort
    T["cohort"] = md(R.csv("cohort_reconciliation").assign(cells=lambda d: d["cells"].map(intc)))

    # primary + secondary + sensitivity
    T["G_primary"], vals = primary_table(R, "E6_E7_views_pos_primary", "POS")
    T["G_secondary_est"], _ = primary_table(
        R, "E10_views_est_secondary_dev_end_vintage", "est. demand (dev-end vintage)"
    )
    T["G_pos_excl_stockout"], _ = primary_table(
        R, "E11_views_pos_excluding_stockout_weeks", "POS excl. stockout weeks"
    )
    for m in (
        "champion",
        "lgbm",
        "lgbm_median",
        "lgbm_avail",
        "lgbm_est",
        "ets",
        "snaive",
        "planner_proxy_i0",
        "snaive_fiscal",
        "snaive_event",
    ):
        if m in vals:
            V[f"wape_{m}"] = pct(vals[m]["wape"])
            V[f"bias_{m}"] = pct(vals[m]["bias"])
            V[f"acc_{m}"] = pct(vals[m]["accuracy_pct"], 1)
    V["fva_champion_vs_snaive"] = num(
        100 * (float(vals["snaive"]["wape"]) - float(vals["champion"]["wape"])), 2
    )
    V["fva_champion_vs_pp"] = num(
        100 * (float(vals["planner_proxy_i0"]["wape"]) - float(vals["champion"]["wape"])), 2
    )
    V["fva_champion_vs_ets"] = num(100 * (float(vals["ets"]["wape"]) - float(vals["champion"]["wape"])), 2)
    V["fva_champion_vs_lgbm"] = num(100 * (float(vals["lgbm"]["wape"]) - float(vals["champion"]["wape"])), 2)
    rm = R.json("E11_removed_cells")
    V["e11_removed_rows"], V["e11_removed_units"] = intc(rm["rows"]), intc(rm["units"])
    sc = R.csv("scaled_errors_rmsse_mase")
    T["G_scaled"] = md(
        sc.assign(
            **{
                c: sc[c].map(lambda x: num(x, 3))
                for c in ("rmsse_revenue_weighted", "rmsse_median", "mase_revenue_weighted", "mase_median")
            }
        )
    )

    # H
    key = ["champion", "lgbm", "ets", "snaive", "planner_proxy_i0"]
    T["H_horizon_lag_block"] = slice_table(R, ["horizon", "lag", "block"], key)
    T["H_segments"] = slice_table(
        R, ["champion_segment", "pattern", "abc", "xyz", "high_revenue", "npi"], key
    )
    T["H_business"] = slice_table(
        R,
        [
            "category",
            "state",
            "price_cut_target",
            "promo_confirmation_proxy_hindsight",
            "stockout_target",
            "event_target",
            "moving_holiday",
        ],
        key,
    )
    T["H_abc_xyz"] = slice_table(R, ["abc_xyz"], ["champion", "lgbm", "snaive"])

    # I
    pc = R.json("E8_pass_criteria")
    ch = R.json("E8_champion_choices")
    rows = [{"Boundary (position)": b, **c} for b, c in ch["by_boundary"].items()]
    T["I_choices"] = md(pd.DataFrame(rows).fillna(""))
    V["final_choice"] = ", ".join(f"{k}: `{v}`" for k, v in sorted(ch["final_choice_dev_end"].items()))
    cr = R.json("E2_E3_E5_challenger_rule")
    rows = []
    for c, d in cr.items():
        k = d["criteria"]
        rows.append(
            {
                "Challenger": f"`{c}`",
                "WAPE champion": pct(d["wape_champion"]),
                "WAPE challenger": pct(d["wape_challenger"]),
                "abs bias champion": pct(abs(d["bias_champion"])),
                "abs bias challenger": pct(abs(d["bias_challenger"])),
                "1 lower WAPE": k["1_lower_wape"],
                "2 lower abs bias": k["2_lower_abs_bias"],
                "3 no segment worse > 2 pts": k["3_no_applicable_segment_worse_by_more_than_2pts"],
                "4 majority of blocks": f"{k['4_wins_majority_of_blocks']} ({d['blocks_won']}/4)",
                "5 bootstrap CI > 0": f"{k['5_bootstrap_ci_above_zero']} ({num(d['bootstrap_ci_pp_champion_minus_challenger'][0], 2)} to {num(d['bootstrap_ci_pp_champion_minus_challenger'][1], 2)} pp)",
                "Segments worse": ", ".join(d["segments_worse"]) or "none",
                "ELIGIBLE": d["ELIGIBLE_for_replacement"],
            }
        )
    T["I_challengers"] = md(pd.DataFrame(rows))
    seg_rows = []
    for c, d in cr.items():
        for s in d["segments"]:
            seg_rows.append(
                {
                    "Challenger": c,
                    "Segment": s["segment"],
                    "Rows": intc(s["rows"]),
                    "Units": intc(s["units"]),
                    "Applicable": s["applicable"],
                    "Challenger - champion (pp)": num(s["challenger_minus_champion_pp"], 2),
                }
            )
    T["I_challenger_segments"] = md(pd.DataFrame(seg_rows))
    sel = R.csv("E8_selection_log")
    T["I_selection_log_head"] = md(sel.head(40).fillna(""))
    fva = R.csv("E8_fva_track_a")
    T["I_fva"] = md(
        fva.assign(
            wape_from=fva["wape_from"].map(pct),
            wape_to=fva["wape_to"].map(pct),
            fva_pp=fva["fva_pp"].map(lambda x: num(x, 2)),
        )
    )

    # J
    iv = R.csv("E9_intervals")
    keep = [
        "model",
        "bounds",
        "dimension",
        "level",
        "rows",
        "coverage",
        "under",
        "over",
        "mean_width",
        "relative_width",
        "pinball_lo_scaled",
        "pinball_hi_scaled",
        "winkler_scaled",
        "zero_width_share",
        "point_outside_share",
        "crossed_collapsed_share",
    ]
    ivv = iv[keep].copy()
    for c in (
        "coverage",
        "under",
        "over",
        "zero_width_share",
        "point_outside_share",
        "crossed_collapsed_share",
    ):
        ivv[c] = ivv[c].map(lambda x: pct(x, 1))
    for c in ("mean_width", "relative_width", "pinball_lo_scaled", "pinball_hi_scaled", "winkler_scaled"):
        ivv[c] = ivv[c].map(lambda x: num(x, 3))
    ivv["rows"] = ivv["rows"].map(intc)
    T["J_intervals_overall"] = md(ivv[ivv["dimension"] == "overall"])
    T["J_intervals_horizon"] = md(ivv[(ivv["dimension"] == "horizon") & (ivv["bounds"] == "calibrated")])
    T["J_intervals_segment"] = md(
        ivv[(ivv["dimension"] == "champion_segment") & (ivv["bounds"] == "calibrated")]
    )
    cal = R.csv("E9_calibration_by_block")
    T["J_calibration"] = md(cal.head(60).fillna(""))
    iov = iv[(iv["dimension"] == "overall") & (iv["bounds"] == "calibrated")].set_index("model")
    V["cov_champion"] = pct(iov.loc["champion", "coverage"], 1)
    V["cov_lgbm"] = pct(iov.loc["lgbm", "coverage"], 1)
    V["zero_width_champion"] = pct(iov.loc["champion", "zero_width_share"], 2)

    # K
    bf = R.csv("E14_bootstrap_family")
    cols = [c for c in bf.columns if c not in ("base_wape_pct",)]
    bff = bf[cols].copy()
    for c in cols:
        if c not in ("base", "other", "robust_superiority"):
            bff[c] = bff[c].map(lambda x: num(x, 3))
    T["K_bootstrap"] = md(bff)

    # L
    e12 = R.csv("E12_stockout_run_sensitivity")
    e12m = e12[e12["model"] != "_cohort"].copy()
    piv = e12m.pivot_table(index=["model", "target"], columns="max_run_days", values="wape", aggfunc="first")
    piv = piv.reset_index()
    piv.columns = [f"WAPE max_run={c}" if isinstance(c, (int, float)) else str(c) for c in piv.columns]
    for c in piv.columns:
        if c.startswith("WAPE"):
            piv[c] = piv[c].map(pct)
    T["L_stockout"] = md(piv)
    coh = e12[e12["model"] == "_cohort"][["max_run_days", "rows", "units"]]
    T["L_stockout_cohort"] = md(coh.assign(rows=coh["rows"].map(intc), units=coh["units"].map(intc)))
    npi = R.json("E13_npi_analogue")
    T["L_npi"] = md(
        pd.DataFrame(
            [{"Field": k, "Value": (pct(v) if k.startswith(("wape", "bias")) else v)} for k, v in npi.items()]
        )
    )
    V["npi_status"] = npi["status"]

    # M
    mt = R.csv("E15_inventory_matched_SIMULATED")
    mcols = [
        "model",
        "target",
        "available",
        "z",
        "direct_fill_rate",
        "direct_within_tolerance",
        "direct_avg_inventory_usd",
        "direct_carrying_cost_usd",
        "direct_weeks_of_cover",
        "direct_cycle_service",
        "reason",
    ]
    mt = mt[[c for c in mcols if c in mt.columns]].copy()
    mt["z"] = mt["z"].map(lambda x: num(x, 3))
    mt["direct_fill_rate"] = mt["direct_fill_rate"].map(lambda x: pct(x, 2))
    mt["direct_cycle_service"] = mt["direct_cycle_service"].map(lambda x: pct(x, 1))
    for c in ("direct_avg_inventory_usd", "direct_carrying_cost_usd"):
        mt[c] = mt[c].map(lambda x: "n/a" if x != x else f"${float(x):,.0f}")
    mt["direct_weeks_of_cover"] = mt["direct_weeks_of_cover"].map(lambda x: num(x, 2))
    T["M_matched"] = md(mt.fillna(""))
    sens = R.csv("E15_inventory_sensitivity_SIMULATED")
    s95 = sens[sens["target"] == 0.95][
        ["variant", "model", "available", "direct_fill_rate", "direct_avg_inventory_usd"]
    ].copy()
    s95["direct_fill_rate"] = s95["direct_fill_rate"].map(lambda x: pct(x, 2))
    s95["direct_avg_inventory_usd"] = s95["direct_avg_inventory_usd"].map(
        lambda x: "n/a" if x != x else f"${float(x):,.0f}"
    )
    T["M_sensitivity"] = md(s95)
    inv = summ["inventory"]
    V["inv_cohort"] = intc(inv["cohort_series"])
    V["inv_opening_usd"] = f"${inv['opening_value_usd_SIMULATED']:,.0f}"
    m95 = R.csv("E15_inventory_matched_SIMULATED")
    m95 = m95[m95["target"] == 0.95].set_index("model")
    for m in m95.index:
        V[f"inv95_{m}"] = (
            "n/a"
            if not bool(m95.loc[m, "available"])
            else f"${float(m95.loc[m, 'direct_avg_inventory_usd']):,.0f}"
        )

    # Track B
    tb = R.csv("TB_track_b_SYNTHETIC_ADVANCE_INFORMATION")
    T["TB"] = md(
        tb.assign(
            rows=tb["rows"].map(intc),
            units=tb["units"].map(intc),
            wape=tb["wape"].map(pct),
            bias=tb["bias"].map(pct),
        )[["model", "level", "rows", "units", "wape", "bias", "track"]]
    )
    V["tb_label"] = str(tb["information_label"].iat[0])

    # failures + importance + concentration
    ws = R.csv("where_it_fails_series")
    T["fail_series"] = md(
        ws[["item_id", "state_id", "abs_error", "units", "wape"]].assign(
            abs_error=ws["abs_error"].map(intc), units=ws["units"].map(intc), wape=ws["wape"].map(pct)
        )
    )
    wsl = R.csv("where_it_fails_slices")
    T["fail_slices"] = md(
        wsl[["dimension", "level", "rows", "units", "wape", "bias"]].assign(
            rows=wsl["rows"].map(intc),
            units=wsl["units"].map(intc),
            wape=wsl["wape"].map(pct),
            bias=wsl["bias"].map(pct),
        )
    )
    fi = R.csv("feature_importance_lgbm_gain").head(12)
    tot = R.csv("feature_importance_lgbm_gain")["gain"].sum()
    T["feature_importance"] = md(
        fi.assign(share=(fi["gain"] / tot).map(lambda x: pct(x, 1)))[["feature", "share"]]
    )
    T["concentration"] = md(
        pd.DataFrame(
            [
                {"Measure": k, "Value": (pct(v, 1) if "share" in k else v)}
                for k, v in R.json("weighting_concentration_exploratory").items()
            ]
        )
    )

    # S pass criteria
    rows = [
        {
            "#": 1,
            "Criterion (registered, unchanged)": "Champion pooled dev WAPE < seasonal naive (POS)",
            "Observed": f"{pct(pc['champion_wape'])} vs {pct(pc['snaive_wape'])}",
            "Result": "PASS" if pc["criterion_1_beats_snaive"] else "FAIL",
        },
        {
            "#": 2,
            "Criterion (registered, unchanged)": "Champion pooled dev WAPE < planner proxy I0",
            "Observed": f"{pct(pc['champion_wape'])} vs {pct(pc['planner_proxy_i0_wape'])}",
            "Result": "PASS" if pc["criterion_2_beats_planner_proxy_i0"] else "FAIL",
        },
        {
            "#": 3,
            "Criterion (registered, unchanged)": "Beats seasonal naive in >= 3 of 4 dev blocks",
            "Observed": f"{pc['blocks_won_vs_snaive']} of {pc['blocks']}",
            "Result": "PASS" if pc["criterion_3_majority_of_blocks"] else "FAIL",
        },
        {
            "#": 4,
            "Criterion (registered, unchanged)": "Interval coverage 80% +/- 5 (reported target, not a pass condition)",
            "Observed": pct(pc["coverage_champion_interval"], 1),
            "Result": "IN BAND" if pc["criterion_4_coverage_reported_in_band"] else "OUT OF BAND",
        },
        {
            "#": 5,
            "Criterion (registered, unchanged)": "abs(bias) within target (reported target, not a pass condition)",
            "Observed": pct(pc["bias_champion"]),
            "Result": "WITHIN" if pc["criterion_5_abs_bias_reported_within_target"] else "OUTSIDE",
        },
    ]
    T["S_pass"] = md(pd.DataFrame(rows))
    V["pass_1_3"] = "PASS" if pc["PASS_registered_criteria_1_to_3"] else "FAIL"

    # N independent validation and diagnostics
    iv_path = HERE / "independent_validation.json"
    if iv_path.exists():
        ivj = json.loads(iv_path.read_text())
        T["N_independent"] = md(
            pd.DataFrame(
                [
                    {
                        "ID": c["id"],
                        "Check": c["check"],
                        "Result": c["result"],
                        "Observed": json.dumps(c["observed"], default=str)[:160],
                    }
                    for c in ivj["checks"]
                ]
            )
        )
        V["independent_summary"] = (
            f"{ivj['summary']['PASS']} PASS / {ivj['summary']['FAIL']} FAIL (run {ivj['run']})"
        )
    dj = json.loads((HERE / "diagnostics_rerun.json").read_text())
    T["N_diagnostics"] = md(
        pd.DataFrame([{"ID": x["id"], "Check": x["check"], "Result": x["result"]} for x in dj["results"]])
    )
    V["diagnostics_summary"] = (
        f"{dj['summary']['PASS']} PASS, {dj['summary']['FAIL']} FAIL, {dj['summary']['SUPERSEDED']} SUPERSEDED"
    )

    # E real-data origin safety (P2-13)
    os_path = HERE / "origin_safety" / "origin_safety_real_dev.json"
    if os_path.exists():
        osj = json.loads(os_path.read_text())
        V["os_run"] = osj["run_id"]
        V["os_total"] = intc(osj["unexpected_differences_total"])
        V["os_origins"] = ", ".join(str(o["origin_pos"]) for o in osj["origins"])
        T["E_origin_safety"] = md(
            pd.DataFrame(
                [
                    {
                        "Origin position": o["origin_pos"],
                        "week_idx": o["week_idx"],
                        "Future-perturbation checks (unexpected diffs)": sum(o["perturbation"].values()),
                        "Truncation checks (unexpected diffs)": sum(o["truncation"].values()),
                        "Cells changed after the origin (perturbation applied)": intc(
                            o["changed_after_origin"]
                        ),
                    }
                    for o in osj["origins"]
                ]
            )
        )

    # P manifest
    if man:
        g = man["git"]
        V["git_revision"], V["git_dirty"] = g["revision"], str(g["dirty"])
        V["plan_v2_sha"] = man["evaluation_plans"]["v2"]["sha256"]
        V["plan_v2_version"] = man["evaluation_plans"]["v2"]["version"]
        V["plan_v1_sha"] = man["evaluation_plans"]["v1"]["sha256"]
        V["config_sha"] = man["config"]["parsed_sha256"]
        V["uv_lock_sha"] = man["environment"]["uv_lock_sha256"]
        V["evidence_class"] = man.get("evidence_class", "")
        T["P_tables_read"] = md(
            pd.DataFrame(
                [{"Table": k, "sha256": v} for k, v in man["inputs"]["processed_tables_read"].items()]
            )
        )
    T["P_fit_counts"] = md(pd.DataFrame([{"Model": k, "Fits": v} for k, v in summ["fit_counts"].items()]))
    T["P_fallbacks"] = md(
        pd.DataFrame([{"Counter": k, "Value": intc(v)} for k, v in summ["fallbacks"].items()])
    )
    T["P_schema"] = md(
        pd.DataFrame(
            [{"Model": k, "Feature-schema sha256": v} for k, v in summ.get("feature_schema", {}).items()]
        )
    )
    T["P_timings"] = md(
        pd.DataFrame([{"Step": k, "Seconds (cumulative)": v} for k, v in summ["timings_s"].items()])
    )
    return T, V


def main() -> None:
    d = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "results"
    R = Results(d)
    T, V = tables(R)
    (HERE / "results_tables.md").write_text(
        "# Phase 2 remediation: generated result tables\n\nGenerated by `build_package.py` from "
        f"`{d.relative_to(ROOT) if d.is_relative_to(ROOT) else d}` (run {V['run_id']}). Do not edit by hand.\n\n"
        + "\n\n".join(f"## {k}\n\n{v}" for k, v in T.items())
        + "\n"
    )
    tpl_path = HERE / "package_template.md"
    if tpl_path.exists():
        tpl = tpl_path.read_text()
        missing: list[str] = []

        def sub(m: re.Match[str]) -> str:
            kind, name = m.group(1), m.group(2)
            src = T if kind == "TABLE" else V
            if name not in src:
                missing.append(f"{kind}:{name}")
                return f"**[missing {kind}:{name}]**"
            return src[name]

        out = re.sub(r"\{\{(TABLE|V):([A-Za-z0-9_]+)\}\}", sub, tpl)
        if missing:
            raise SystemExit(f"template references missing generated items: {missing}")
        PACKAGE.write_text(out)


if __name__ == "__main__":
    main()
