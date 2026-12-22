"""Demand Review: find, filter and sort the cycle's forecast exceptions, inspect one, then investigate it.

Who: demand planner. Sees first: one filter toolbar, then the exception table (highest priority first) beside a detail panel
for the selected row. Next action: Investigate, or ask the Copilot about the selected product and region.
Filters persist in the session (also after returning from an investigation); the filtered order drives previous/next on
the investigation page. Every value shown is the exception week's recorded value; nothing here infers a cause."""

from __future__ import annotations

import re
from typing import Any

import streamlit as st
from adapters.contract import listed_ranks
from components import charts, copilot_panel, panels, shell
from components.html import empty, esc, show_html
from services import case as cs
from services import formatting as fmt
from services import provider, state

from views.overview import (
    investigation_label,
    legend_html,
    no_planning_cycle,
    plan_status,
    planning_period,
    reason,
)

KEY_ORDER = "inbox_order"  # the filtered case order, used by previous/next on the investigation page
KEY_SEL = "ib_sel"  # the exception shown in the detail panel
SORTS = {"priority": "Priority", "deviation": "Largest deviation", "exposure": "Largest exposure", "product": "Product"}
FILTERS = ("q", "reg", "rev", "dir", "cat", "inv", "sort")
VISIBLE_ROWS = 14
EXPOSURE_HELP = ("Uncertainty exposure: the width of the forecast range (P10–P90) valued at a retail sell-out price proxy over "
                 "the exposure weeks. It ranks exceptions; it is not lost revenue or a loss.")


def fkey(name: str) -> str:
    return f"ib_{name}"


def reset_filters() -> None:
    for k in FILTERS:
        st.session_state.pop(fkey(k), None)


# SYNTHETIC package product ids carry their category as a code (backend contract: SYN-HB-NNNN = HOBBIES, SYN-HH-NNNN =
# HOUSEHOLD). An unknown code is 'Other', never a guessed category.
SYNTHETIC_ID_RE = re.compile(r"SYN-([A-Z]{2})-\d+")
SYNTHETIC_CATEGORY_CODES = {"HB": "Hobbies", "HH": "Household"}


def category(product_id: str, recorded: Any = None) -> str:
    """Product category: the export's own category when it gives one, else the code in a SYNTHETIC id (SYN-HB-1042 ->
    Hobbies), else the M5 item ID prefix (HOBBIES_1_354 -> Hobbies). Any other ID is 'Other' rather than a made-up category."""
    if isinstance(recorded, str) and recorded.strip():
        return recorded.strip().capitalize()
    pid = product_id or ""
    syn = SYNTHETIC_ID_RE.fullmatch(pid)
    if syn:
        return SYNTHETIC_CATEGORY_CODES.get(syn.group(1), "Other")
    head = pid.split("_", 1)[0]
    return head.capitalize() if head and "_" in pid and head.isalpha() else "Other"


def _rows(prov: Any) -> list[dict[str, Any]]:
    defs = prov.definitions() if hasattr(prov, "definitions") else {}
    out = []
    exc = prov.exceptions("M5")
    ranks = listed_ranks(exc)
    for e in exc:
        invs = prov.investigations_for(e.exception_id)
        arm = cs.default_arm(invs) if invs else None
        dev = e.deviation_pct
        out.append({
            "e": e, "id": e.exception_id, "arm": arm, "invs": invs, "product": fmt.product(e.product_id),
            "region": fmt.location(e.location_id), "cat": category(e.product_id, e.ext.get("category")), "dev": dev,
            "dir": "Below forecast" if (dev or 0) < 0 else "Above forecast" if (dev or 0) > 0 else "In line",
            "priority": e.priority, "rank": ranks.get(e.exception_id), "review": panels.review_word(fmt.review_label(e.ext.get("review_status"), defs)),
            "inv": panels.investigation_word(investigation_label(invs)), "exposure": e.exposure_usd,
            "search": " ".join([e.exception_id, e.product_id, e.location_id, fmt.product(e.product_id), fmt.location(e.location_id)]).lower(),
        })
    return out


def _multi(label: str, options: list[str], name: str) -> list[str]:
    st.session_state[fkey(name)] = [c for c in st.session_state.get(fkey(name), []) if c in options]
    return st.multiselect(label, options, key=fkey(name), persist_state="session", placeholder="All")


def _toolbar(rows: list[dict[str, Any]]) -> dict[str, Any]:
    f = st.columns([1.9, 0.95, 1.05, 1.25, 1.45, 1.15, 1.2], gap="small", vertical_alignment="bottom")
    with f[0]:
        example = rows[0]["e"].product_id if rows else ""  # an ID from the loaded data, never a fixed M5 example
        q = st.text_input("Search product ID", key=fkey("q"), placeholder=f"e.g. {example}" if example else "Product ID",
                          persist_state="session", max_chars=80)
    with f[1]:
        reg = _multi("Region", sorted({r["region"] for r in rows}), "reg")
    with f[2]:
        cat = _multi("Category", sorted({r["cat"] for r in rows}), "cat")
    with f[3]:
        rev = _multi("Review status", sorted({r["review"] for r in rows}), "rev")
    with f[4]:
        inv = _multi("Investigation", sorted({r["inv"] for r in rows}), "inv")
    with f[5]:
        direction = st.selectbox("Direction", ["All", "Above forecast", "Below forecast"], key=fkey("dir"), persist_state="session")
    with f[6]:
        sort = st.selectbox("Sort by", list(SORTS), format_func=lambda k: SORTS[k], key=fkey("sort"), persist_state="session")
    term = (q or "").strip().lower()
    filtered = bool(term or reg or cat or rev or inv or direction != "All")
    return {"term": term, "reg": reg, "cat": cat, "rev": rev, "inv": inv, "dir": direction, "sort": sort, "filtered": filtered}


def _apply(rows: list[dict[str, Any]], f: dict[str, Any]) -> list[dict[str, Any]]:
    view = [r for r in rows
            if (not f["term"] or f["term"] in r["search"]) and (not f["reg"] or r["region"] in f["reg"])
            and (not f["cat"] or r["cat"] in f["cat"]) and (not f["rev"] or r["review"] in f["rev"])
            and (not f["inv"] or r["inv"] in f["inv"]) and (f["dir"] == "All" or r["dir"] == f["dir"])]
    if f["sort"] == "deviation":
        view.sort(key=lambda r: -abs(r["dev"] or 0))
    elif f["sort"] == "exposure":
        view.sort(key=lambda r: -(r["exposure"] or 0))
    elif f["sort"] == "product":
        view.sort(key=lambda r: (r["product"], r["region"]))
    else:
        view.sort(key=lambda r: (r["priority"] is None, r["priority"] or 0))
    return view


def render() -> None:
    res = provider.current()
    prov = res.provider
    rows = _rows(prov) if "M5" in prov.datasets() else []
    ov = prov.overview("M5") if rows else None
    shell.page_header("inbox", "Demand Review",
                      [("", planning_period(ov)), ("Plan", plan_status(ov.published_status)), ("Data", provider.planning_label())] if ov else None,
                      copilot_key="inbox")
    st.session_state[state.KEY_DATASET] = "M5"
    if not rows:
        no_planning_cycle()
        return
    sel = next((r for r in rows if r["id"] == st.session_state.get(KEY_SEL)), None)
    with copilot_panel.workspace(dataset="M5", product_id=sel["e"].product_id if sel else None,
                                 location_id=sel["e"].location_id if sel else None, key="workspace"):
        _body(prov, ov, rows)


def _sig(f: dict[str, Any]) -> int:
    return abs(hash((f["term"], tuple(f["reg"]), tuple(f["cat"]), tuple(f["rev"]), tuple(f["inv"]), f["dir"], f["sort"])))


def _body(prov: Any, ov: Any, rows: list[dict[str, Any]]) -> None:
    f = _toolbar(rows)
    view = _apply(rows, f)
    st.session_state[KEY_ORDER] = [r["id"] for r in view]
    flagged = ov.eligible_exceptions if ov else None
    if f["filtered"]:
        text = f"Showing {len(view)} of {len(rows)} prioritized exceptions"
    else:
        text = f"Showing {len(rows)} prioritized exceptions" + (f" from {fmt.integer(flagged)} flagged" if flagged else "")
    scope = (f"{fmt.integer(flagged)} product–regions crossed the review thresholds this cycle. " if flagged else "") + \
        f"The {len(rows)} highest-priority exceptions are listed here; the rest are counted, not listed."
    line, reset = st.columns([5, 1], vertical_alignment="center", gap="small")
    with line:
        show_html(f"<div class='subtle'><span class='lt has-tip' tabindex='0' title=\"{esc(scope)}\" "
                  f"aria-label=\"{esc(text)}. {esc(scope)}\">{esc(text)}</span></div>")
    with reset, st.container(horizontal=True, horizontal_alignment="right"):
        st.button("Reset filters", key="ib_reset", on_click=reset_filters, icon=":material/filter_alt_off:", type="tertiary",
                  disabled=not f["filtered"] and f["sort"] == "priority", help="Clear every filter and return to priority order")
    if not view:
        empty("No exception matches these filters", "Clear the filters or broaden the search to see the review list.")
        st.button("Clear filters", key="ib_reset_empty", on_click=reset_filters, icon=":material/filter_alt_off:", type="primary")
        return
    # The table keeps exactly one row selected (the first when the list opens or the filters change); read it before drawing.
    picked = ((st.session_state.get(f"ib_table_{_sig(f)}") or {}).get("selection") or {}).get("rows") or []
    current = view[picked[0]] if picked and picked[0] < len(view) else view[0]
    st.session_state[KEY_SEL] = current["id"]
    if copilot_panel.available() and st.session_state.get(copilot_panel.KEY_OPEN, False):
        _table(view, f, narrow=True)  # with the Copilot open the detail panel moves under the table, so the table keeps its columns
        _detail(prov, current)
        return
    with st.container(key="ib_split"):  # the detail panel keeps a fixed desktop width (CSS); the table takes the rest
        left, right = st.columns([3, 1], gap="small")
        with left:
            _table(view, f)
        with right:
            _detail(prov, current)


MATERIAL_DEVIATION_PCT = 25.0  # display emphasis only (a neutral tint), not a review rule
EMPHASIS_BG = "background-color: #EEF1F4; font-weight: 600"


def _shown(x: float | None) -> float | None:
    """A signed value at its 1-decimal display precision, so a tiny value never prints as a signed zero ("-0.0")."""
    return None if x is None else round(float(x), 1) + 0.0


def _num(x: Any, spec: str) -> str:
    """Formatted number; an exact zero is shown unsigned ("0.0", not "+0.0")."""
    return fmt.DASH if x is None or x != x else format(x, spec.replace("+", "") if x == 0 else spec)


def _whole_or_one(x: Any) -> str:
    """Whole units when integral (recorded sales), else one decimal."""
    return fmt.DASH if x is None or x != x else (f"{x:,.0f}" if float(x).is_integer() else f"{x:,.1f}")


def _table(view: list[dict[str, Any]], f: dict[str, Any], narrow: bool = False) -> None:
    import pandas as pd

    df = pd.DataFrame([{
        "Rank": r["rank"], "Product": r["product"], "Region": r["region"],
        "Actual": r["e"].actual, "Forecast": r["e"].forecast,
        "Variance": _shown((r["e"].actual - r["e"].forecast) if r["e"].actual is not None and r["e"].forecast is not None else None),
        "Deviation": _shown(r["dev"]), "Exposure": round(r["exposure"]) if r["exposure"] is not None else None,
        "Investigation": [r["inv"]], "Review status": [r["review"]],
    } for r in view])
    styled = (df.style
              .format({"Actual": _whole_or_one, "Forecast": lambda x: _num(x, ",.1f"), "Variance": lambda x: _num(x, "+,.1f"),
                       "Deviation": lambda x: _num(x, "+.1f") + ("%" if x is not None and x == x else ""),
                       "Exposure": lambda x: fmt.DASH if x is None or x != x else f"${x:,.0f}"}, na_rep=fmt.DASH)
              .map(lambda v: EMPHASIS_BG if v is not None and v == v and abs(v) >= MATERIAL_DEVIATION_PCT else "",
                   subset=["Deviation"]))
    st.dataframe(
        styled, hide_index=True, width="stretch", height=38 + 35 * min(len(df), VISIBLE_ROWS), on_select="rerun",
        selection_mode="single-row-required", key=f"ib_table_{_sig(f)}",
        column_config={
            "Rank": st.column_config.NumberColumn(width=36, help="Backend priority: 1 is reviewed first"),
            "Product": st.column_config.TextColumn(width=128),
            "Region": st.column_config.TextColumn(width=46),
            "Actual": st.column_config.NumberColumn("Actual", width=52, help="Recorded sales units, exception week"),
            "Forecast": st.column_config.NumberColumn("Forecast", width=60, help="Forecast units, exception week"),
            "Variance": st.column_config.NumberColumn("Variance", width=60, help="Actual − forecast, units"),
            "Deviation": st.column_config.NumberColumn(
                "Deviation", width=66, help=f"(Actual − forecast) ÷ forecast, exception week. Shaded at ±{MATERIAL_DEVIATION_PCT:.0f}% "
                "or more; shading marks size, not whether the miss is good or bad."),
            "Exposure": st.column_config.NumberColumn("Exposure", width=68, help=EXPOSURE_HELP),
            "Investigation": panels.badge_column("Investigation", [r["inv"] for r in view], panels.INVESTIGATION_COLORS,
                                                 "Whether an investigation is recorded for this exception", width=104),
            "Review status": panels.badge_column("Review", [r["review"] for r in view], panels.REVIEW_COLORS, width=70),
        })


def _avail(r: dict[str, Any]) -> str:
    """Investigation availability as one badge; the outcome lives on the investigation page."""
    invs = r["invs"]
    if not invs:
        return "<span class='avail no'>Sales data only</span>"
    return f"<span class='avail {'ai' if any(a in invs for a in ('C', 'D')) else 'yes'}'>{esc(r['inv'])}</span>"


def _signed_units(x: float | None) -> str:
    if x is None:
        return fmt.DASH
    return ("+" if x > 0 else "") + fmt.units_num(x, "M5")


def _detail(prov: Any, r: dict[str, Any]) -> None:
    e = r["e"]
    unit = fmt.units("M5")
    week = (e.period or "").split("/")[0].split("..")[0] or None
    variance = (e.actual - e.forecast) if e.actual is not None and e.forecast is not None else None
    with st.container(key="detail_ib"):
        show_html(f"<div class='cc-k'>Selected exception · rank {esc(fmt.integer(r['rank']))}</div>"
                  f"<div class='panel-t'>{esc(r['product'])} · {esc(r['region'])}</div>"
                  f"<div class='panel-s'>Exception week of {esc(fmt.short_date(week))}</div>")
        with st.container(horizontal=True, gap="small"):
            if st.button("Investigate", key="ib_investigate", type="primary", icon=":material/troubleshoot:"):
                _open({"id": r["id"], "arm": r["arm"]})
            if copilot_panel.available() and not st.session_state.get(copilot_panel.KEY_OPEN, False):
                st.button("Ask Copilot", key="ib_ask", icon=":material/forum:", on_click=_open_copilot,
                          help="Ask about this product and region in the Copilot panel")
        hist = prov.forecast_history("M5", e.product_id, e.location_id) or []
        ch = charts.m5_history(hist[-20:], unit, week, height=128, actual_label="Actual sales") if hist else None
        if ch is not None:
            show_html(legend_html())
            st.altair_chart(ch.properties(padding={"left": 2, "right": 24, "top": 4, "bottom": 2}), width="stretch")
        why = reason(e)
        show_html(
            "<div class='dl'>"
            f"<span>Actual</span><b>{esc(fmt.units_num(e.actual, 'M5'))} {esc(unit)}</b>"
            f"<span>Forecast</span><b>{esc(fmt.units_num(e.forecast, 'M5'))} {esc(unit)}</b>"
            f"<span>Variance</span><b>{esc(_signed_units(variance))} {esc(unit)} ({esc(fmt.pct(r['dev'], 1, signed=True))})</b>"
            f"<span class='lt has-tip term' tabindex='0' title=\"{esc(EXPOSURE_HELP)}\">Exposure</span><b>{esc(fmt.usd(r['exposure']))}</b>"
            + (f"<span>Review signal</span><b>{esc(why)}</b>" if why else "")
            + f"<span>Review</span><b>{esc(r['review'])}</b>"
            + f"<span>Investigation</span><b>{_avail(r)}</b>"
            + "</div>")


def _open_copilot() -> None:
    st.session_state[copilot_panel.KEY_OPEN] = True


def _open(r: dict[str, Any]) -> None:
    st.session_state["inv_back"] = "inbox"
    state.open_investigation(r["id"], "M5", r["arm"])
