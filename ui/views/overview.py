"""Planning Overview: the planner's work queue for the current M5 planning cycle.

Who: demand planner (and planning manager). Why here: start the cycle's review. Sees first: what awaits review and
approval. Next action: Start demand review, or investigate one of the top priorities. FreshRetailNet cases are not part
of the plan and live in the Investigation Library.

Presentation only: counts, order and classes come from the backend export unchanged; labels come from services.labels."""

from __future__ import annotations

from collections import Counter
from typing import Any

import streamlit as st
from adapters.contract import listed_ranks
from components import charts, copilot_panel, panels, queue, shell
from components.html import empty, esc, show_html
from services import case as cs
from services import formatting as fmt
from services import labels as lb
from services import provider, state

PRIORITY_ROWS = 10
NOT_A_REVIEW_ITEM = 1  # "Statistical signal only": below the materiality bar, so not listed as a priority
KEY_PREVIEW = "ov_preview"
KEY_QUEUE = "ov_queue"


def plan_status(status: str | None) -> str:
    """'DRAFT: not published' -> 'Draft · not published'."""
    if not status:
        return "Not available"
    head, _, rest = status.partition(":")
    return head.strip().capitalize() + (f" · {rest.strip()}" if rest.strip() else "")


def planning_period(ov: Any) -> str:
    week = ov.ext.get("forecast_origin_week") if ov is not None else None
    return f"Week of {fmt.short_date(str(week))}" if week else "Not available"


def open_review(category: str | None = None, review: str | None = None) -> None:
    """Open Demand Review with filters applied: product category and review status (read on its next render)."""
    from views import inbox

    inbox.reset_filters()
    if category:
        st.session_state[inbox.fkey("cat")] = [category]
    if review:
        st.session_state[inbox.fkey("rev")] = [review]
    st.switch_page(state.page("inbox"))


def no_planning_cycle() -> None:
    """The planning pages' empty state when the source holds no planning cycle (e.g. the public evidence-only release)."""
    empty("No planning cycle in this data source",
          "There are no exceptions, forecasts or plan status to review. Recorded investigations are in the Investigation "
          "Library; the historical forecast benchmark is under About.")
    c = st.columns([1, 1, 3])
    c[0].page_link(state.page("library"), label="Open the Investigation Library", icon=":material/library_books:")
    c[1].page_link(state.page("about"), label="Open About & Methodology", icon=":material/info:")


def render() -> None:
    res = provider.current()
    prov = res.provider
    exc = sorted(prov.exceptions("M5"), key=lambda e: (e.priority is None, e.priority or 0)) if "M5" in prov.datasets() else []
    ov = prov.overview("M5") if exc else None  # a planning cycle needs listed exceptions, not only a backtest summary
    shell.page_header("overview", "Planning Overview",
                      [("", planning_period(ov)), ("Plan", plan_status(ov.published_status if ov else None)),
                       ("Data", provider.planning_label())] if ov else None, copilot_key="overview")
    st.session_state[state.KEY_DATASET] = "M5"
    if ov is None:
        no_planning_cycle()
        return
    top = [e for e in exc if fmt.class_rank(e.ext.get("exception_class")) != NOT_A_REVIEW_ITEM]
    _sync_selection(top[:PRIORITY_ROWS])
    sel = next((e for e in top if e.exception_id == st.session_state.get(KEY_PREVIEW)), None)
    with copilot_panel.workspace(dataset="M5", product_id=sel.product_id if sel else None,
                                 location_id=sel.location_id if sel else None, key="workspace"):
        _body(prov, ov, exc, top)


def _sync_selection(shown: list[Any]) -> None:
    """The highlighted queue row drives the chart, the Investigate action and the Copilot context. The table keeps
    exactly one row selected (the first when the page opens), and its selection is read before anything is drawn."""
    rows = ((st.session_state.get(KEY_QUEUE) or {}).get("selection") or {}).get("rows") or []
    idx = rows[0] if rows and rows[0] < len(shown) else 0
    if shown:
        st.session_state[KEY_PREVIEW] = shown[idx].exception_id


def _body(prov: Any, ov: Any, exc: list[Any], top: list[Any]) -> None:
    defs = prov.definitions() if hasattr(prov, "definitions") else {}
    invs = {e.exception_id: prov.investigations_for(e.exception_id) for e in exc}
    _kpis(ov, exc, invs)
    narrow = copilot_panel.available() and st.session_state.get(copilot_panel.KEY_OPEN, False)
    if narrow:  # with the Copilot open the two charts stack, so neither is squeezed
        _preview(prov, top)
        _distribution(exc)
    else:
        with st.container(key="ov_charts"):  # one row; CSS stretches both cards to the same top and bottom edge
            c1, c2 = st.columns([1.35, 1], gap="small")
            with c1:
                _preview(prov, top)
            with c2:
                _distribution(exc)
    _priorities(exc, top[:PRIORITY_ROWS], invs, defs)
    _details(ov)


def _kpi(label: str, value: str, sub: str = "", scope: str = "", help_text: str = "") -> str:
    """One KPI card: a one-line label (with an optional scope badge; its definition is the label's tooltip), the value,
    one short line."""
    tip = (f" tabindex='0' role='note' aria-label=\"{esc(label)}: {esc(help_text)}\" title=\"{esc(help_text)}\"" if help_text
           else f" title=\"{esc(label)}\"")
    tag = f"<span class='tag-scope'>{esc(scope)}</span>" if scope else ""
    term = " term" if scope else ""  # only the technical metric (WAPE) is marked as a defined term
    return (f"<div class='kpi'><div class='l'><span class='lt{' has-tip' + term if help_text else ''}'{tip}>{esc(label)}</span>{tag}</div>"
            f"<div class='v'>{esc(value)}</div><div class='s' title=\"{esc(sub)}\">{esc(sub)}</div></div>")


def _kpis(ov: Any, exc: list[Any], invs: dict[str, dict[str, Any]]) -> None:
    pub = ov.ext.get("publication_summary") or {}
    planner, manager = pub.get("pending_planner_approvals"), pub.get("pending_manager_approvals")
    listed = ov.surfaced_exceptions or len(exc)
    investigated = sum(1 for e in exc if invs.get(e.exception_id))
    dev = "Development backtest" if str(ov.evaluation_class or "").upper().endswith("DEV") else (ov.evaluation_class or "")
    horizon = f"{fmt.integer(ov.forecast_horizon_weeks)}-week horizon" if ov.forecast_horizon_weeks else ""
    cards = [
        _kpi("Product–regions", fmt.integer(ov.series_count), horizon,
             help_text="Product × region series forecast in this planning cycle."),
        _kpi("Flagged", fmt.integer(ov.eligible_exceptions), "Over review thresholds",
             help_text="Product–regions whose forecast deviation crossed the review thresholds this cycle."),
        _kpi("Prioritized", fmt.integer(listed), "Listed for review",
             help_text="The highest-priority flagged exceptions, listed for review. The rest are counted, not listed."),
        _kpi("Investigated", f"{fmt.integer(investigated)} of {fmt.integer(len(exc))}", "With an investigation",
             help_text="Prioritized exceptions that have a recorded investigation. The others show exception details only."),
        _kpi("Pending approvals", fmt.integer(ov.pending_decisions),
             f"Planner {fmt.integer(planner)} · Manager {fmt.integer(manager)}" if planner is not None and manager is not None else "",
             help_text="Forecast adjustments waiting for the planner or the planning manager."),
        _kpi("WAPE", fmt.pct(ov.wape_pct, 1), f"Bias {fmt.pct(ov.bias_pct, 1, signed=True)} · past weeks",
             scope="Backtest" if dev else "",
             help_text=f"{dev}: weighted absolute percentage error of the forecasting model over past weeks used to build the "
                       "method. It is not the accuracy of the current cycle."),
    ]
    narrow = copilot_panel.available() and st.session_state.get(copilot_panel.KEY_OPEN, False)
    show_html(f"<div class='kpis {'three' if narrow else 'six'}'>" + "".join(cards) + "</div>")  # 3 × 2 beside the Copilot


def reason(e: Any) -> str:
    """Why the row is on the list, in the backend's own words (first reason, with a count of the others)."""
    reasons = [r.strip() for r in (e.ext.get("exception_reason") or "").split(";") if r.strip()]
    return (reasons[0] + (f" (+{len(reasons) - 1})" if len(reasons) > 1 else "")) if reasons else ""


def focus_html(e: Any) -> str:
    klass = e.ext.get("exception_class")
    if not klass:
        return queue.cell(reason(e) or "Not classified")
    why = reason(e)
    return (f"<div class='q-td'>{queue.tag(lb.review_focus(klass), fmt.class_rank(klass), fmt.class_label(klass))}"
            + (f"<span class='sub' title=\"{esc(why)}\">{esc(why)}</span>" if why else "") + "</div>")


def investigation_label(invs: dict[str, Any] | None) -> str:
    """Whether the exception has a recorded investigation (table-level availability, not its outcome)."""
    if not invs:
        return "Exception details only"
    return "AI investigation" if any(a in invs for a in ("C", "D")) else "Investigation available"


def _priorities(exc: list[Any], shown: list[Any], invs: dict[str, dict[str, Any]], defs: dict[str, Any]) -> None:
    import pandas as pd

    narrow = copilot_panel.available() and st.session_state.get(copilot_panel.KEY_OPEN, False)
    head, act = st.columns([0.8, 1.2] if narrow else [1.1, 1], vertical_alignment="bottom", gap="small")
    with head:
        show_html(f'<div class="sec">Priority work queue<span class="hint">Highest priority first · top {len(shown)} of '
                  f'{fmt.integer(len(exc))}</span></div>')
    if not shown:
        show_html("<div class='empty'>No exception awaits review in this cycle.</div>")
        return
    ranks = listed_ranks(exc)
    df = pd.DataFrame([{
        "Rank": ranks.get(e.exception_id), "Product": e.product_id, "Region": fmt.location(e.location_id),
        "Actual": e.actual, "Forecast": e.forecast,
        "Variance": (e.actual - e.forecast) if e.actual is not None and e.forecast is not None else None,
        "Deviation": e.deviation_pct,
        "Investigation": [panels.investigation_word(investigation_label(invs.get(e.exception_id)))],
        "Review status": [panels.review_word(fmt.review_label(e.ext.get("review_status"), defs))],
    } for e in shown])
    st.dataframe(df, hide_index=True, width="stretch", height=38 + 35 * len(df), on_select="rerun",
                      selection_mode="single-row-required", key=KEY_QUEUE, column_config={
                          "Rank": st.column_config.NumberColumn(width="small", format="%d"),
                          "Product": st.column_config.TextColumn(width="medium"),
                          "Region": st.column_config.TextColumn(width="small"),
                          "Actual": st.column_config.NumberColumn("Actual (units)", format="%d"),
                          "Forecast": st.column_config.NumberColumn("Forecast (units)", format="%.1f"),
                          "Variance": st.column_config.NumberColumn("Variance (units)", format="%+.1f",
                                                                    help="Actual − forecast for the exception week"),
                          "Deviation": st.column_config.NumberColumn("Deviation", format="%+.1f%%",
                                                                     help="(Actual − forecast) ÷ forecast, exception week"),
                          "Investigation": panels.badge_column("Investigation", [r[0] for r in df["Investigation"]],
                                                               panels.INVESTIGATION_COLORS,
                                                               "Whether a recorded investigation exists for the exception"),
                          "Review status": panels.badge_column("Review status", [r[0] for r in df["Review status"]],
                                                               panels.REVIEW_COLORS),
                      })
    sel = next((e for e in shown if e.exception_id == st.session_state.get(KEY_PREVIEW)), shown[0])
    with act, st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        if st.button("View all exceptions", key="ov_all", icon=":material/table_rows:"):
            open_review()
        if st.button(f"Investigate {sel.product_id} · {fmt.location(sel.location_id)}", key="ov_investigate", type="primary",
                     icon=":material/arrow_forward:", icon_position="right"):
            arm = cs.default_arm(invs.get(sel.exception_id) or {}) if invs.get(sel.exception_id) else None
            _open({"id": sel.exception_id, "arm": arm})


def _open(r: dict[str, Any]) -> None:
    st.session_state["inv_back"] = "overview"
    state.open_investigation(r["id"], "M5", r["arm"])


def legend_html(actual: str = "Actual sales", rule: str | None = "Exception week") -> str:
    """Compact chart legend: actual sales, forecast, P10–P90 interval and the exception-week marker."""
    items = [("ln a", actual), ("ln f", "Forecast"), ("bd", "P10–P90 interval")] + ([("rl", rule)] if rule else [])
    return panels.legend(items, title="Weekly sales are expected inside this range in about 8 of 10 weeks")


CHART_H = 176  # both Overview chart cards: same header, one legend row, same plot height


def _preview(prov: Any, shown: list[Any]) -> None:
    e = next((x for x in shown if x.exception_id == st.session_state.get(KEY_PREVIEW)), shown[0] if shown else None)
    if e is None:
        with panels.chart_card("ov_preview", "Selected exception", "Forecast versus actual"):
            panels.empty_state("No exception is listed.")
        return
    week = (e.period or "").split("/")[0].split("..")[0] or None
    unit = fmt.units("M5")
    rows = prov.forecast_history("M5", e.product_id, e.location_id) or []
    sub = (f"Week of {fmt.short_date(week)}: actual {fmt.units_num(e.actual, 'M5')}, forecast "
           f"{fmt.units_num(e.forecast, 'M5')} {unit} ({queue.deviation_text(e.deviation_pct)})")
    with panels.chart_card("ov_preview", "Selected exception", f"{e.product_id} · {fmt.location(e.location_id)}", sub,
                           legend_html() if len(rows) >= 2 else ""):
        ch = charts.m5_history(rows[-30:], unit, week, height=CHART_H, actual_label="Actual sales") if len(rows) >= 2 else None
        if ch is not None:
            st.altair_chart(ch.properties(padding={"left": 4, "right": 24, "top": 4, "bottom": 2}), width="stretch")
        else:
            panels.empty_state("Forecast history is not available for this product and region.")


def _distribution(exc: list[Any]) -> None:
    rows: dict[tuple[str, str], int] = Counter()
    for e in exc:
        if e.deviation_pct is None or e.deviation_pct == 0:
            continue
        rows[(fmt.location(e.location_id), "Sales above forecast" if e.deviation_pct > 0 else "Sales below forecast")] += 1
    leg = panels.legend([("sq s3", "Sales above forecast"), ("sq ctx", "Sales below forecast")])
    with panels.chart_card("ov_regions", "Portfolio", "Prioritized exceptions by region",
                           f"The {len(exc)} prioritized exceptions by direction of deviation", leg):
        ch = charts.region_direction_bars([{"region": r, "direction": d, "count": n} for (r, d), n in rows.items()],
                                          height=CHART_H, legend=False)
        if ch is not None:
            st.altair_chart(ch, width="stretch")
        else:
            panels.empty_state("No deviation is recorded for the prioritized exceptions.")


def _details(ov: Any) -> None:
    items = [str(x) for x in (ov.ext.get("open_work") or [])]
    lim = [str(x) for x in (ov.ext.get("rule_limitations") or [])]
    why, hidden = ov.ext.get("no_proposal_reason"), ov.ext.get("suspected_data_errors_not_listed")
    if not (items or lim or why or hidden):
        return
    with st.expander("Cycle details and checks"):
        lines = [esc(x) for x in items]
        if why:
            lines.append(esc(str(why)))
        if hidden:
            lines.append(f"{esc(fmt.integer(hidden))} suspected data errors are counted but not listed in the review queue.")
        lines += [f"Check not run this cycle: {esc(x)}" for x in lim]
        show_html("".join(f"<div class='subtle' style='margin:3px 0'>• {x}</div>" for x in lines))
