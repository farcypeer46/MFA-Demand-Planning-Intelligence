"""Scenario preview inside an investigation: the latest forecast against a hypothetical adjustment. Session only; nothing is
saved, no model is re-run and no plan changes. The arithmetic is the shared what-if engine (services.scenario)."""

from __future__ import annotations

import math
from typing import Any

import streamlit as st
from components import charts
from components.html import esc, kpi, notice, show_html, table
from services import formatting as fmt
from services import labels as lb
from services import provider
from services import scenario as sc
from services.case import CaseContext

DEFAULTS = {"ref": "latest", "mode": "Percent change", "pct": 0.0, "value": None}


def _k(cid: str, name: str) -> str:
    return f"sc_{name}_{cid}"


def preset(cid: str, pct: float | None = None, ref: str | None = None, value: float | None = None) -> None:
    """Set the panel from an assistant answer (same engine, same inputs)."""
    st.session_state[_k(cid, "ref")] = "latest"
    if ref:
        st.session_state[_k(cid, "mode")] = "Use a recorded value"
        st.session_state[_k(cid, "target")] = ref
    elif value is not None:
        st.session_state[_k(cid, "mode")] = "Set a value"
        st.session_state[_k(cid, "value")] = float(value)
    elif pct is not None:
        st.session_state[_k(cid, "mode")] = "Percent change"
        st.session_state[_k(cid, "pct")] = float(pct)
        st.session_state[_k(cid, "pct_slider")] = int(max(int(sc.PCT_MIN), min(100, round(pct))))


def _reset(cid: str) -> None:
    for n in ("ref", "mode", "pct", "pct_slider", "value", "target", "qty"):
        st.session_state.pop(_k(cid, n), None)


def _slider_moved(cid: str) -> None:
    st.session_state[_k(cid, "pct")] = float(st.session_state[_k(cid, "pct_slider")])


def _number_typed(cid: str) -> None:
    v = st.session_state.get(_k(cid, "pct"))
    if v is not None and math.isfinite(v):
        st.session_state[_k(cid, "pct_slider")] = int(max(int(sc.PCT_MIN), min(100, round(v))))


def _band(ctx: CaseContext, period: str | None) -> tuple[float, float] | None:
    """The recorded P10–P90 range of the forecast for the scenario week, when the source has one (M5 forecast history)."""
    prov = provider.current_provider()
    if prov is None or not period or not hasattr(prov, "forecast_history"):
        return None
    start = period.replace("/", "..").split("..")[0][:10]
    for r in prov.forecast_history(ctx.dataset, ctx.product, ctx.location) or []:
        if str(r.get("period_start") or "")[:10] == start and r.get("p10") is not None and r.get("p90") is not None:
            return float(r["p10"]), float(r["p90"])
    return None


def render(ctx: CaseContext) -> None:
    cid = ctx.exception_id
    refs = {k: r for k, r in ctx.references.items() if r.value is not None}
    notice(f"<b>{esc(lb.SCENARIO_PREVIEW)}.</b> A calculation in this browser session only: no forecast, plan or approval changes, "
           "and no model is re-run.", "syn")
    if "latest" not in refs:
        notice("The latest forecast for the next week is not in this source, so no scenario can be calculated.", "warn")
        return
    base_ref = refs["latest"]
    unit = ctx.unit
    show_html(f"<div class='subtle'>Current forecast: <b>{esc(base_ref.label.lower())}</b> for {esc(fmt.period(base_ref.period))}, "
              f"<b>{esc(sc.fmt_qty(base_ref.value))} {esc(unit)}</b> ({esc(base_ref.source)}).</div>")
    modes = ["Percent change", "Quantity change", "Set a value"] + (["Use a recorded value"] if len(refs) > 1 else [])
    if st.session_state.get(_k(cid, "mode")) not in modes:
        st.session_state.pop(_k(cid, "mode"), None)
    st.session_state.setdefault(_k(cid, "mode"), modes[0])
    mode = st.radio("Adjust the forecast by", modes, key=_k(cid, "mode"), horizontal=True)
    result: sc.Scenario | None = None
    error = None
    c1, c2 = st.columns([1.6, 1], gap="small", vertical_alignment="bottom")
    try:
        if mode == "Percent change":
            with c1:
                st.session_state.setdefault(_k(cid, "pct_slider"), 0)
                st.slider("Change, %", min_value=int(sc.PCT_MIN), max_value=100, step=1, key=_k(cid, "pct_slider"),
                          on_change=_slider_moved, args=(cid,))
            with c2:
                st.session_state.setdefault(_k(cid, "pct"), 0.0)
                pct = st.number_input("Exact %", min_value=float(sc.PCT_MIN), max_value=float(sc.PCT_MAX), step=0.5,
                                      key=_k(cid, "pct"), on_change=_number_typed, args=(cid,), format="%.1f")
            result = sc.by_percent(base_ref.value, pct)
        elif mode == "Quantity change":
            with c1:
                st.session_state.setdefault(_k(cid, "qty"), 0.0)
                qty = st.number_input(f"Change ({unit}, + or −)", key=_k(cid, "qty"), step=1.0 if ctx.dataset == "M5" else 0.1,
                                      format="%.2f", min_value=-float(base_ref.value or 0),
                                      max_value=float(base_ref.value or 1) * sc.ABS_MAX_FACTOR)
            result = sc.by_value(base_ref.value, (base_ref.value or 0) + (qty or 0))
        elif mode == "Set a value":
            with c1:
                st.session_state.setdefault(_k(cid, "value"), None)
                val = st.number_input(f"Hypothetical forecast ({unit})", min_value=0.0,
                                      max_value=float(base_ref.value or 1) * sc.ABS_MAX_FACTOR, key=_k(cid, "value"), step=0.01,
                                      format="%.3f", placeholder="Type a value")
            if val is None:
                error = "Type a value to compare."
            else:
                result = sc.by_value(base_ref.value, val)
        else:
            others = [k for k in refs if k != "latest"]
            with c1:
                tgt = st.selectbox("Recorded value", others, key=_k(cid, "target"),
                                   format_func=lambda k: f"{refs[k].label}: {sc.fmt_qty(refs[k].value)} {unit} ({refs[k].source})")
            result = sc.by_value(base_ref.value, refs[tgt].value, method="reference")
    except sc.ScenarioError as exc:
        error = str(exc)
    st.button("Reset", key=_k(cid, "reset"), on_click=_reset, args=(cid,), icon=":material/restart_alt:",
              type="tertiary", help="Clears the adjustment: the hypothetical forecast returns to the current forecast")
    if error:
        notice(esc(error), "warn")
    if result is not None:
        band = _band(ctx, base_ref.period)
        show_html("<div class='kpis two'>" + "".join([
            kpi("Current forecast", f"{sc.fmt_qty(result.base)}", f"{unit} · {fmt.period(base_ref.period)}"),
            kpi("Adjustment", fmt.pct(result.pct_change, 1, signed=True) if result.pct_change is not None else "% not defined",
                "against the current forecast"),
            kpi("Hypothetical forecast", f"{sc.fmt_qty(result.value)}", unit),
            kpi("Absolute difference", sc.fmt_signed(result.abs_change), unit),
        ]) + "</div>")
        show_html(f"<div class='subtle'>Recorded forecast range for that week: "
                  f"{esc(f'{sc.fmt_qty(band[0])}–{sc.fmt_qty(band[1])} {unit} (P10–P90)') if band else 'not recorded in this source'}.</div>")
        if band and not (band[0] <= result.value <= band[1]):
            notice("The hypothetical value lies outside the recorded P10–P90 range of the current forecast.", "warn")
        show_html(f"<div class='subtle' style='margin:2px 0 4px 0'>{esc(sc.describe(result, unit))}</div>")
        chart = charts.comparison_bars(
            [{"label": "Current forecast", "value": result.base, "kind": "Current"},
             {"label": "Hypothetical forecast", "value": result.value, "kind": "Proposed"}], unit, height=110)
        st.altair_chart(chart, width="stretch")

    show_html("<div class='subtle'>This preview implies no model, optimization or expected outcome. A real forecast change is "
              "proposed in the planner workbook and follows the approval route in the Decision Center. No revenue, savings or "
              "inventory effect is calculated.</div>")
    if len(refs) > 1:
        with st.expander("Compare the recorded next-week options"):
            _alternatives(refs, base_ref, unit)


def _alternatives(refs: dict[str, Any], base_ref: Any, unit: str) -> None:
    rows = []
    for k, r in refs.items():
        s = sc.by_value(base_ref.value, r.value, method="reference")
        rows.append({"Option": r.label, "Value": f"{sc.fmt_qty(r.value)} {unit}", "Source": r.source,
                     "Difference": sc.fmt_signed(s.abs_change) if k != "latest" else "—",
                     "Difference %": fmt.pct(s.pct_change, 1, signed=True) if (k != "latest" and s.pct_change is not None) else "—"})
    show_html(table([("Option", "Option"), ("Value", "Value"), ("Difference", "Difference"), ("Difference %", "Difference %"),
                     ("Source", "Source")], rows, right=("Value", "Difference", "Difference %")))
    st.caption("Values are recorded next-week options from the investigation. Which option turned out more accurate is not used here: "
               "that information did not exist when the decision was made.")
