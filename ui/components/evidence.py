"""Evidence drill-down: every evidence reference opens its underlying record (product, location, period, metric, value,
source and definition). Internal evidence identifiers are not shown here; they are listed under Technical details."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import streamlit as st
from services import formatting as fmt
from services import provider
from services.case import DEFINITIONS, CaseContext, Measure

from components.html import esc, show_html

CLASS_WORDS = {"OBSERVED FACT": "Observed fact (recorded)", "DERIVED MEASURE": "Calculated from recorded data"}
OBSERVED_KEYS = {"weekly sales", "forecast lag1", "oos share", "oos share previous week", "material stockout days", "peer count",
                 "late stockout days", "early stockout days", "max consecutive oos hours", "promo field disagreement days",
                 "holiday days", "event days", "next forecast latest", "next forecast previous", "store oos share",
                 "baseline weekly sales"}


@dataclass(frozen=True)
class Ev:
    label: str
    value: str
    period: str
    scope: str
    definition: str
    kind: str
    eid: str | None
    recorded: str = ""  # the value text exactly as recorded, when the display rounds it


def from_measure(m: Measure, ctx: CaseContext) -> Ev:
    unit = ctx.unit if m.key in ("weekly sales", "forecast lag1", "baseline weekly sales", "next forecast latest",
                                 "next forecast previous") and ctx.unit not in m.text else ""
    raw = f"{m.text}{' ' + unit if unit else ''}".replace("-", "−")
    shown = fmt.evidence_value(m.value, raw, ctx.dataset)
    return Ev(m.label, shown, fmt.period(m.period) if m.period else "",
              m.scope, m.definition, CLASS_WORDS["OBSERVED FACT" if m.key in OBSERVED_KEYS else "DERIVED MEASURE"], m.evidence_id,
              raw if raw != shown else "")


def from_item(it: Any, ctx: CaseContext) -> Ev:
    loc = it.location or ""
    if loc.startswith(("peers", "peer_regions")):
        scope = "comparable stores" if ctx.dataset == "FRN" else "other regions"
    elif "other_products" in loc:
        scope = "other products in this store"
    else:
        scope = "this product at this location"
    metric = it.metric or ""
    kind = CLASS_WORDS.get((it.statement_class or "").upper(), "Calculated from recorded data" if metric not in OBSERVED_KEYS
                           else CLASS_WORDS["OBSERVED FACT"])
    raw = (it.value_text or it.text or "not available").replace("-", "−")
    shown = fmt.evidence_value(getattr(it, "value", None) if getattr(it, "available", True) else None, raw, ctx.dataset)
    return Ev(fmt.metric_label(metric) if metric else "Evidence", shown,
              fmt.period(it.period) if it.period else "", scope, DEFINITIONS.get(metric, ""), kind, it.evidence_id,
              raw if raw != shown else "")


def source_label(ctx: CaseContext) -> str:
    if ctx.exception_id.startswith("DEMO-"):
        return "FreshRetailNet · recorded AI demonstration package (Phase 3)"
    return f"{provider.planning_label()} · planning data source" if ctx.dataset == "M5" else "FreshRetailNet · planning data source"


def button(ev: Ev, ctx: CaseContext, key: str) -> None:
    """A compact evidence chip that opens the full record."""
    label = f"{ev.label}: {ev.value}"
    with st.popover(label if len(label) <= 64 else label[:61] + "…", type="tertiary", width="stretch", key=key):
        rows = [("Product", fmt.product(ctx.product)), ("Location", fmt.location(ctx.location)), ("Period", ev.period or "Not recorded"),
                ("Metric", ev.label), ("Value", ev.value)] + ([("Value as recorded", ev.recorded)] if ev.recorded else []) + [
                ("Scope", ev.scope), ("Type", ev.kind), ("Source", source_label(ctx))]
        show_html("<div class='card-t' style='margin-bottom:4px'>Evidence record</div>"
                  + "".join(f"<div class='sig'><div class='subtle'>{esc(k)}</div><div class='x'>{esc(v)}</div></div>" for k, v in rows)
                  + (f"<div class='subtle' style='margin-top:6px'>{esc(ev.definition)}</div>" if ev.definition else ""))


def rows(evs: list[Ev], ctx: CaseContext, prefix: str) -> None:
    for i, ev in enumerate(evs):
        button(ev, ctx, f"{prefix}_{i}")
