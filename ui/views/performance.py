"""Forecast Performance (M5): development backtest results, read from the recorded summary."""

from __future__ import annotations

from typing import Any

import streamlit as st
from components import charts, shell
from components.html import badge, esc, kpi, kpi_row, notice, section, show_html, table, title
from services import formatting as fmt
from services import labels as lb
from services import provider

KEEP = ("champion", "lgbm_median", "lgbm", "ets", "ma8", "naive", "snaive", "planner_proxy_i0")


def render(embedded: bool = False) -> None:
    """Shown under About > Model & data reliability (embedded); kept out of the planner's main navigation."""
    res = provider.current()
    if not embedded:
        shell.header("about", "M5")
        title("Model & data reliability", "Forecast accuracy in the development backtest", "")
    syn = provider.synthetic()
    section("Forecast accuracy", lb.HISTORICAL_BENCHMARK if syn else "M5 development backtest")
    show_html("<div class='subtle'>Lower WAPE is better. These are development results on weeks used to build the method, not an "
              "unseen-data test.</div>")
    fe = res.supplement.forecast
    if fe is None:
        notice("Forecast evidence is not available in this source. " + esc(res.supplement.forecast_source), "warn")
        return
    by = {m.model: m for m in fe.models}
    champ, snaive = by.get("champion"), by.get("snaive")
    gain = (100 * (snaive.wape_pct - champ.wape_pct) / snaive.wape_pct) if champ and snaive and snaive.wape_pct else None
    kpi_row([
        kpi("Model WAPE", fmt.pct(champ.wape_pct if champ else None, 1), "Champion model"),
        kpi("Seasonal naive WAPE", fmt.pct(snaive.wape_pct if snaive else None, 1), "Same week last year"),
        kpi("Relative error reduction", fmt.pct(gain, 1), "Model vs seasonal naive WAPE"),
        kpi("Bias", fmt.pct(champ.bias_pct if champ else None, 1, signed=True), "Positive = over-forecast"),
    ])
    show_html("<div class='subtle'>WAPE = total absolute forecast error ÷ total actual sales, over all product–regions and weeks. "
              "Relative error reduction = (seasonal naive WAPE − model WAPE) ÷ seasonal naive WAPE.</div>")
    show_html(f"<div class='subtle'>{fe.series:,} item–state series · horizons 1–{fe.horizon_weeks} weeks · {fe.scored_cells:,} scored "
              f"forecast cells · data through {esc(fmt.short_date(fe.data_as_of))} · {badge(('Release run · ' if str(fe.evidence_class).lower().startswith('release') else '') + 'development backtest', 'neutral')}</div>")
    ov = res.provider.overview("M5")
    if not syn and ov is not None and ov.wape_pct is not None and champ is not None:
        same = abs(ov.wape_pct - champ.wape_pct) < 0.01
        show_html("<div class='subtle' style='margin-top:6px'>"
                  + (badge("Matches the planning export", "ok") if same else badge("Differs from the planning export", "warn"))
                  + f" Planning export WAPE {fmt.pct(ov.wape_pct, 2)}; backtest summary {fmt.pct(champ.wape_pct, 2)}.</div>")

    section("Error by model", "WAPE across all scored cells")
    st.altair_chart(charts.model_comparison(fe.models, KEEP), width="stretch")

    _selection(fe, by)

    rows = [{"Model": m.label, "WAPE": fmt.pct(m.wape_pct, 2), "Bias": fmt.pct(m.bias_pct, 2, signed=True), "Role": m.role.capitalize()}
            for m in sorted(fe.models, key=lambda m: m.wape_pct)]
    with st.expander("All models, with bias"):
        show_html(table([("Model", "Model"), ("WAPE", "WAPE"), ("Bias", "Bias"), ("Role", "Role")], rows, right=("WAPE", "Bias")))

    section("Error by weeks ahead", "Further ahead is usually harder")
    ch = charts.horizon_lines(fe.by_horizon, [("champion", "Champion"), ("ets", "ETS"), ("snaive", "Seasonal naive")])
    if ch is not None:
        st.altair_chart(ch, width="stretch")
    else:
        show_html("<div class='empty'>Horizon results are not in this source.</div>")

    section("Stability across backtest blocks", f"Champion better than seasonal naive in {fe.blocks_won} of {fe.blocks_total} blocks")
    ch = charts.block_bars(fe.blocks, {"champion": "Champion", "snaive": "Seasonal naive"})
    if ch is not None:
        st.altair_chart(ch, width="stretch")

    section("Forecast range")
    below = fmt.pct(fe.coverage_below_pct, 1) if fe.coverage_below_pct is not None else "not recorded"
    above = fmt.pct(fe.coverage_above_pct, 1) if fe.coverage_above_pct is not None else "not recorded"
    show_html(f"<div class='card'>{fmt.pct(fe.coverage_pct, 1)} of weekly sales fell inside the P10–P90 range (target 80%). "
              f"Below P10: {esc(below)}; above P90: {esc(above)} (10% each intended).</div>")
    st.caption(f"Source: {res.supplement.forecast_source}. Run {fe.run_id}, revision {fe.revision[:7]}. The frozen test weeks were "
               "used earlier, so no figure here is an out-of-sample result.")


CRITERIA = {  # challenger rule (eval plan v2.4 14.7, ADR-024): wording of the recorded criterion keys
    "1_lower_wape": "lower WAPE", "2_lower_abs_bias": "lower absolute bias",
    "3_no_applicable_segment_worse_by_more_than_2pts": "no segment worse by more than 2 points",
    "4_wins_majority_of_blocks": "wins most backtest blocks", "5_bootstrap_ci_above_zero": "bootstrap interval above zero",
}

def _selection(fe: Any, by: dict[str, Any]) -> None:
    """Why the champion is not the lowest-WAPE model, from the recorded selection rule, choices and challenger results only."""
    from adapters.evidence_provider import selection_records

    champ, ets, lgbm = by.get("champion"), by.get("ets"), by.get("lgbm")
    section("Why the champion is not the lowest-WAPE model", "Recorded selection rule and results")
    lines = ["<b>How the champion is chosen.</b> Forward selection: at the start of each 8-week block, for each demand segment, "
             "the candidate with the lowest pooled WAPE on weeks already observed is chosen, and kept only if it is strictly better "
             "than seasonal naive. Small segments take the portfolio choice. The choice is then frozen for the block. Candidates: "
             "naive, seasonal naive, moving average, ETS, Croston, TSB and LightGBM (Tweedie)."]
    rec = selection_records()
    if champ and lgbm and lgbm.wape_pct < champ.wape_pct:
        shown = ""
        if rec:
            blocks = sorted((rec["challenger_rule"].get("lgbm_median") or {}).get("block_wape_challenger") or {}, key=int)
            ets_blocks = [b for b in blocks if (rec["champion_choices"].get("by_boundary", {}).get(b) or {}).get("smooth") == "ets"]
            if ets_blocks:
                shown = (f" In the blocks starting at weeks {', '.join(ets_blocks)}, the weeks already observed favoured ETS for "
                         "the largest segment (smooth demand), so ETS forecasts were used there.")
        lines.append(f"<b>Why LightGBM (Tweedie) shows a lower figure.</b> Its {fmt.pct(lgbm.wape_pct, 2)} is measured over all "
                     f"scored weeks after the fact; the champion's {fmt.pct(champ.wape_pct, 2)} is what the forward choices "
                     f"achieved.{shown} Selection cannot use weeks that had not yet been observed.")
    if champ and ets:
        lines.append(f"Champion WAPE {fmt.pct(champ.wape_pct, 2)} vs ETS {fmt.pct(ets.wape_pct, 2)}: "
                     f"{ets.wape_pct - champ.wape_pct:.2f} points lower, with no registered significance result against ETS.")
    pp = by.get("planner_proxy_i0")
    if pp:
        lines.append(f"The planner benchmark ({fmt.pct(pp.wape_pct, 2)}) is an assumed historical rule, not the performance of "
                     "real planners.")
    show_html("<div class='card'>" + "<br><br>".join(lines) + "</div>")
    if rec is None:
        return
    rows = []
    for key, r in rec["challenger_rule"].items():
        if not isinstance(r, dict) or "criteria" not in r:
            continue
        m = by.get(key)
        failed = [CRITERIA.get(k, k.replace("_", " ")) for k, ok in r["criteria"].items() if not ok]
        rows.append({"Challenger": m.label if m else key, "WAPE": fmt.pct(100 * r["wape_challenger"], 2),
                     "Bias": fmt.pct(100 * r["bias_challenger"], 2, signed=True),
                     "Criteria not met": ", ".join(failed) or "none",
                     "Eligible": "Yes" if r.get("ELIGIBLE_for_replacement") else "No"})
    if rows:
        show_html("<div class='subtle' style='margin:10px 0 4px 0'>Challenger rule: a challenger replaces the champion only if it "
                  f"meets all five criteria ({', '.join(CRITERIA.values())}). Champion bias "
                  f"{fmt.pct(champ.bias_pct if champ else None, 2, signed=True)}. Eligibility only; promotion is a reviewer "
                  "decision.</div>")
        show_html(table([(k, k) for k in ("Challenger", "WAPE", "Bias", "Criteria not met", "Eligible")], rows,
                        right=("WAPE", "Bias")))
        st.caption(f"Source: {rec['source']}.")
