"""Altair charts. Each chart plots only recorded values; nothing is interpolated or generated.

Palette (validated, light surface #FFFFFF): series 1 green, series 2 orange, series 3 blue; context gray. Green and orange
sit in the CVD warning band, so the forecast is also dashed and every multi-series chart has a legend.
One y-scale per chart (no dual axes); legends for two or more series; hover tooltips on every mark.
"""

from __future__ import annotations

from typing import Any

import altair as alt
import pandas as pd
from adapters.contract import ModelResult

from components import theme as t

FONT = t.SANS.replace('"', "")


def _style(chart: Any, height: int) -> Any:
    return (
        chart.properties(height=height)
        .configure(font=FONT, background=t.SURFACE, padding={"left": 6, "right": 14, "top": 10, "bottom": 6})
        .configure_view(stroke=None)
        .configure_axis(
            labelColor=t.INK_2, titleColor=t.INK_2, labelFontSize=12, titleFontSize=12, titleFontWeight="normal",
            gridColor="#EDF0F2", domainColor=t.LINE, tickColor=t.LINE,
        )
        .configure_legend(orient="top", title=None, labelFontSize=12.5, labelColor=t.INK, symbolSize=110)
    )


def comparison_bars(rows: list[dict[str, Any]], unit: str, height: int = 150) -> Any:
    """Recorded values of the same measure side by side (e.g. forecast vs observed). rows: label, value, kind."""
    df = pd.DataFrame(rows)
    df["text"] = df["value"].map(lambda v: f"{v:,.2f}")
    kinds = list(dict.fromkeys(df["kind"]))
    palette = {"Forecast": t.SERIES_2, "Observed": t.SERIES_1, "Proposed": t.SERIES_1, "Current": t.SERIES_2}
    rng = [palette.get(k, t.CONTEXT) for k in kinds]
    base = alt.Chart(df).encode(
        y=alt.Y("label:N", sort=list(df["label"]), title=None, axis=alt.Axis(labelLimit=260, labelPadding=8)),
        x=alt.X("value:Q", title=unit, scale=alt.Scale(nice=True, zero=True)),
        tooltip=[alt.Tooltip("label:N", title="Measure"), alt.Tooltip("value:Q", format=",.3f", title=unit)],
    )
    bars = base.mark_bar(height=22, cornerRadiusEnd=4).encode(
        color=alt.Color("kind:N", scale=alt.Scale(domain=kinds, range=rng), legend=None)
    )
    text = base.mark_text(align="left", dx=6, fontSize=13, fontWeight=600, color=t.INK).encode(text="text:N")
    return _style(bars + text, height)


def weekly_sales(rows: list[dict[str, Any]], unit: str, focal_start: str | None, actual_label: str = "Sales") -> Any:
    """Recorded weekly sales (line) and recorded forecasts (points) on one axis."""
    recs = []
    for r in rows:
        for key, name in (("sales", actual_label), ("forecast", "Forecast")):
            v = r.get(key)
            if v is not None:
                recs.append({"week": r["period"], "value": v, "series": name})
    df = pd.DataFrame(recs)
    if df.empty:
        return None
    df["week"] = pd.to_datetime(df["week"])
    names = [n for n in (actual_label, "Forecast") if n in set(df["series"])]
    col = alt.Color("series:N", scale=alt.Scale(domain=names, range=[t.SERIES_1, t.SERIES_2][: len(names)]))
    base = alt.Chart(df).encode(
        x=alt.X("week:T", title=None, axis=alt.Axis(format="%-d %b", labelAngle=0, tickCount=8)),
        y=alt.Y("value:Q", title=unit, scale=alt.Scale(zero=True)),
        color=col,
        tooltip=[alt.Tooltip("week:T", title="Week starting", format="%-d %b %Y"), alt.Tooltip("series:N"),
                 alt.Tooltip("value:Q", format=",.2f", title=unit)],
    )
    line = base.transform_filter(alt.datum.series == actual_label).mark_line(strokeWidth=2.5, point=alt.OverlayMarkDef(size=60, filled=True))
    pts = base.transform_filter(alt.datum.series == "Forecast").mark_point(size=110, filled=True, shape="diamond")
    layers = [line, pts]
    if focal_start:
        rule = alt.Chart(pd.DataFrame({"week": [pd.to_datetime(focal_start)]})).mark_rule(
            color=t.INK_2, strokeDash=[4, 4]
        ).encode(x="week:T")
        layers.append(rule)
    return _style(alt.layer(*layers), 240)


def weekly_oos(rows: list[dict[str, Any]], focal_start: str | None) -> Any:
    df = pd.DataFrame([{"week": r["period"], "oos": r["oos_pct"]} for r in rows if r.get("oos_pct") is not None])
    if df.empty:
        return None
    df["week"] = pd.to_datetime(df["week"])
    focal = pd.to_datetime(focal_start) if focal_start else None
    df["focal"] = df["week"].map(lambda w: focal is not None and w == focal)
    ch = alt.Chart(df).mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4, size=26).encode(
        x=alt.X("week:T", title=None, axis=alt.Axis(format="%-d %b", labelAngle=0, tickCount=8)),
        y=alt.Y("oos:Q", title="Out-of-stock share of trading hours, %", scale=alt.Scale(domain=[0, 100])),
        color=alt.condition(alt.datum.focal, alt.value(t.SERIES_1), alt.value(t.BAR_MUTED)),
        tooltip=[alt.Tooltip("week:T", title="Week starting", format="%-d %b %Y"), alt.Tooltip("oos:Q", format=".1f", title="Out of stock, %")],
    )
    return _style(ch, 190)


def ratio_comparison(rows: list[dict[str, Any]]) -> Any:
    """Each scope's sales against its own recent average (1.00 = unchanged). rows: scope, ratio, focal."""
    df = pd.DataFrame(rows)
    df["text"] = df["ratio"].map(lambda v: f"{v:.2f}\u00d7")
    top = max(1.4, float(df["ratio"].max()) + 0.2)
    base = alt.Chart(df).encode(
        y=alt.Y("scope:N", sort=list(df["scope"]), title=None, axis=alt.Axis(labelLimit=260, labelPadding=8)),
        x=alt.X("ratio:Q", title="Sales against own 4-week average (1.00 = unchanged)", scale=alt.Scale(domain=[0, top]),
              axis=alt.Axis(tickCount=6, format=".2f")),
        tooltip=[alt.Tooltip("scope:N", title="Scope"), alt.Tooltip("ratio:Q", format=".2f", title="Ratio")],
    )
    bars = base.mark_bar(height=20, cornerRadiusEnd=4).encode(
        color=alt.condition(alt.datum.focal, alt.value(t.SERIES_1), alt.value(t.SERIES_2))
    )
    text = base.mark_text(align="left", dx=6, fontSize=13, fontWeight=600, color=t.INK).encode(text="text:N")
    one = alt.Chart(pd.DataFrame({"x": [1.0]})).mark_rule(color=t.INK, strokeDash=[3, 3]).encode(x="x:Q")
    return _style(bars + text + one, 50 + 38 * len(df))


def model_comparison(models: tuple[ModelResult, ...], keep: tuple[str, ...]) -> Any:
    rows = [{"Model": m.label, "WAPE": round(m.wape_pct, 2), "Role": "Champion" if m.role == "champion" else "Other",
             "Label": f"{m.wape_pct:.2f}%"} for m in models if m.model in keep]
    df = pd.DataFrame(rows).sort_values("WAPE")
    base = alt.Chart(df).encode(
        y=alt.Y("Model:N", sort=list(df["Model"]), title=None, axis=alt.Axis(labelLimit=320, labelPadding=8)),
        x=alt.X("WAPE:Q", title="WAPE, % (lower is better)", scale=alt.Scale(domain=[0, 55], nice=False)),
        tooltip=[alt.Tooltip("Model:N"), alt.Tooltip("WAPE:Q", format=".2f", title="WAPE %")],
    )
    bars = base.mark_bar(height=16, cornerRadiusEnd=4).encode(
        color=alt.Color("Role:N", scale=alt.Scale(domain=["Champion", "Other"], range=[t.SERIES_1, t.BAR_MUTED]), legend=None)
    )
    text = base.mark_text(align="left", dx=6, fontSize=12.5, fontWeight=600, color=t.INK).encode(text="Label:N")
    return _style(bars + text, 34 * len(df) + 30)


def horizon_lines(by_h: dict[str, dict[str, float]], series: list[tuple[str, str]]) -> Any:
    colors = [t.SERIES_1, t.SERIES_2, t.SERIES_3]
    recs = []
    for key, label in series:
        for h, v in (by_h.get(key) or {}).items():
            recs.append({"h": int(str(h).lstrip("h")), "wape": v, "model": label})
    df = pd.DataFrame(recs)
    if df.empty:
        return None
    labels = [lab for _, lab in series if lab in set(df["model"])]
    ch = alt.Chart(df).mark_line(strokeWidth=2.5, point=alt.OverlayMarkDef(size=70, filled=True)).encode(
        x=alt.X("h:O", title="Weeks ahead (forecast horizon)", axis=alt.Axis(labelAngle=0)),
        y=alt.Y("wape:Q", title="WAPE, %", scale=alt.Scale(zero=False)),
        color=alt.Color("model:N", scale=alt.Scale(domain=labels, range=colors[: len(labels)])),
        tooltip=[alt.Tooltip("model:N"), alt.Tooltip("h:O", title="Weeks ahead"), alt.Tooltip("wape:Q", format=".2f", title="WAPE %")],
    )
    return _style(ch, 260)


def block_bars(blocks: dict[str, dict[str, float]], labels: dict[str, str]) -> Any:
    recs = [{"block": b, "wape": v, "model": labels.get(m, m)} for m, d in blocks.items() for b, v in d.items()]
    df = pd.DataFrame(recs)
    if df.empty:
        return None
    names = list(dict.fromkeys(df["model"]))
    ch = alt.Chart(df).mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3).encode(
        x=alt.X("block:N", title="Backtest block (start week)", axis=alt.Axis(labelAngle=0)),
        xOffset="model:N",
        y=alt.Y("wape:Q", title="WAPE, %"),
        color=alt.Color("model:N", scale=alt.Scale(domain=names, range=[t.SERIES_1, t.SERIES_2][: len(names)])),
        tooltip=[alt.Tooltip("model:N"), alt.Tooltip("block:N"), alt.Tooltip("wape:Q", format=".2f", title="WAPE %")],
    )
    return _style(ch, 240)


def m5_history(rows: list[dict[str, Any]], unit: str, focal_start: str | None = None, height: int = 260,
               actual_label: str = "Sales") -> Any:
    """Backend forecast history: recorded weekly sales and forecast with the P10–P90 range."""
    df = pd.DataFrame(rows)
    if df.empty:
        return None
    df["week"] = pd.to_datetime(df["period_start"])
    band = alt.Chart(df.dropna(subset=["p10", "p90"])).mark_area(color=t.SERIES_2, opacity=0.14).encode(
        x=alt.X("week:T", title=None), y=alt.Y("p10:Q", title=unit), y2="p90:Q",
        tooltip=[alt.Tooltip("week:T", format="%-d %b %Y", title="Week starting"), alt.Tooltip("p10:Q", format=",.1f", title="P10"), alt.Tooltip("p90:Q", format=",.1f", title="P90")],
    )
    long = []
    for _, r in df.iterrows():
        if pd.notna(r.get("actual")):
            long.append({"week": r["week"], "value": r["actual"], "series": actual_label})
        if pd.notna(r.get("forecast")):
            long.append({"week": r["week"], "value": r["forecast"], "series": "Forecast"})
    ld = pd.DataFrame(long)
    names = [actual_label, "Forecast"]
    lines = alt.Chart(ld).mark_line(strokeWidth=2.2).encode(
        x=alt.X("week:T", title=None, axis=alt.Axis(format="%b %Y", labelAngle=0, labelOverlap=True,
                                                     tickCount={"interval": "month", "step": 1})),
        y=alt.Y("value:Q", title=unit),
        color=alt.Color("series:N", scale=alt.Scale(domain=names, range=[t.SERIES_1, t.SERIES_2]), legend=None),  # HTML legend above
        strokeDash=alt.StrokeDash("series:N", scale=alt.Scale(domain=names, range=[[1, 0], [6, 3]]), legend=None),
        tooltip=[alt.Tooltip("week:T", format="%-d %b %Y", title="Week starting"), alt.Tooltip("series:N"), alt.Tooltip("value:Q", format=",.1f")],
    )
    layers = [band, lines]
    if focal_start:
        layers.append(alt.Chart(pd.DataFrame({"week": [pd.to_datetime(focal_start)]})).mark_rule(color=t.INK_2, strokeDash=[4, 4]).encode(x="week:T"))
    return _style(alt.layer(*layers), height)


def category_bars(rows: list[dict[str, Any]], height: int = 150) -> Any:
    """Exception counts by category (one series, so no legend; values are labelled directly). rows: label, count."""
    df = pd.DataFrame(rows)
    if df.empty:
        return None
    base = alt.Chart(df).encode(
        y=alt.Y("label:N", sort=list(df["label"]), title=None, axis=alt.Axis(labelLimit=260, labelPadding=8)),
        x=alt.X("count:Q", title=None, axis=None, scale=alt.Scale(zero=True)),
        tooltip=[alt.Tooltip("label:N", title="Category"), alt.Tooltip("count:Q", title="Exceptions")],
    )
    bars = base.mark_bar(height=18, cornerRadiusEnd=4, color=t.SERIES_1)
    text = base.mark_text(align="left", dx=6, fontSize=12.5, fontWeight=600, color=t.INK).encode(text="count:Q")
    return _style(bars + text, height)


def region_direction_bars(rows: list[dict[str, Any]], height: int = 170, legend: bool = True) -> Any:
    """Exception counts by region, split by direction of the deviation. rows: region, direction, count.

    Direction is not a good/bad status: both directions are forecast misses, so two neutral categorical hues are used and
    the legend names them."""
    df = pd.DataFrame(rows)
    if df.empty:
        return None
    order = ["Sales above forecast", "Sales below forecast"]
    totals = df.groupby("region", as_index=False)["count"].sum()
    regions = list(totals.sort_values("count", ascending=False)["region"])
    bars = alt.Chart(df).mark_bar(stroke=t.SURFACE, strokeWidth=2).encode(
        y=alt.Y("region:N", sort=regions, title=None, scale=alt.Scale(paddingInner=0.4, paddingOuter=0.2),
                axis=alt.Axis(labelPadding=8, labelFontWeight="bold", ticks=False, domain=False)),
        x=alt.X("count:Q", title="Exceptions", stack="zero", axis=alt.Axis(tickMinStep=1, format="d")),
        color=alt.Color("direction:N", scale=alt.Scale(domain=order, range=[t.SERIES_3, t.CONTEXT]),
                        **({} if legend else {"legend": None})),
        order=alt.Order("direction:N", sort="ascending"),
        tooltip=[alt.Tooltip("region:N", title="Region"), alt.Tooltip("direction:N", title="Direction"),
                 alt.Tooltip("count:Q", title="Exceptions")],
    )
    text = alt.Chart(totals).mark_text(align="left", dx=6, fontSize=12.5, fontWeight=600, color=t.INK).encode(
        y=alt.Y("region:N", sort=regions), x="count:Q", text="count:Q")
    return _style(bars + text, height)
