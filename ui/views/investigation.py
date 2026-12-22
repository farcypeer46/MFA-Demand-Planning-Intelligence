"""AI Investigation: one exception, answering four questions in order: what happened, what might explain it, what supports
or contradicts that explanation, and what the planner should do next.

Who: demand planner (and planning manager). Left: the deviation, its forecast history, the investigation outcome and the
decisive evidence; more evidence, alternatives and technical details are one click away. Right: a contextual panel to
ask questions, preview a scenario and replay the recorded investigation. Nothing on this page changes a forecast."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

import streamlit as st
from adapters.contract import FRN_NOTICE
from components import charts, copilot_panel, evidence, queue, shell
from components.html import class_tag, empty, esc, notice, show_html, table
from services import case as cs
from services import formatting as fmt
from services import labels as lb
from services import provider, state
from services.case import CaseContext

from views import assistant_panel, replay_panel, scenario_panel
from views.inbox import KEY_ORDER
from views.library import KEY_LIB_ORDER
from views.overview import legend_html

SIDE_TABS = ["Ask", "Scenario", "Replay"]  # fixed-rule assistant; "Copilot" replaces "Ask" when the Copilot is installed
MAIN_RATIO = [2.1, 1]  # about 68% evidence, 32% contextual panel
GROUPS = (  # (title, measure keys, message when nothing was recorded)
    ("Sales trend", ["weekly sales", "baseline weekly sales", "sales ratio to baseline", "sales change vs prior week"],
     "Sales measures beyond the exception week were not recorded for this case."),
    ("Forecast revisions", ["forecast lag1", "forecast pct error", "forecast bias 4wk", "noise band abs pct error", "next forecast previous",
                            "next forecast latest", "forecast revision pct"],
     "No forecast revision was recorded for this case."),
    ("Product availability", ["oos share", "oos share previous week", "oos share baseline", "oos share change", "material stockout days",
                              "max consecutive oos hours", "estimated stockout store days", "weeks with material stockout"],
     "Availability data unavailable for this product and location."),
    ("Promotions", ["discount depth mean", "discount depth change", "activity share", "activity share change",
                    "promo field disagreement days", "anomalous discount days", "holiday days", "event days", "price cut weeks"],
     "Promotion history does not cover the selected period."),
    ("Comparable locations", ["peer count", "peer median ratio", "peer share same direction", "peer share oos rise", "peer ratio iqr",
                              "store median ratio", "store share same direction", "store oos share"],
     "No comparison with comparable locations was recorded for this case."),
)
BACK = {"inbox": ("inbox", "Demand Review"), "overview": ("overview", "Overview"), "library": ("library", "Investigation Library")}


def _pick_case(prov: Any) -> tuple[str | None, str | None]:
    """(case to show, requested id that does not exist). A requested case that is not in the loaded data is reported as
    not found; another product is never opened in its place. With no case requested, the top-priority exception opens."""
    cid = state.get(state.KEY_CASE)
    ids = {e.exception_id for e in prov.all_exceptions()}
    if cid in ids:
        return cid, None
    if cid:
        return None, str(cid)
    order = sorted(prov.exceptions("M5"), key=lambda e: (e.priority is None, e.priority or 0)) if "M5" in prov.datasets() else []
    return (order[0].exception_id if order else None), None


def _case_not_found(requested: str) -> None:
    st.session_state.pop(state.KEY_CASE, None)  # the next visit starts clean instead of repeating the bad link
    show_html('<div class="ws-title">AI Investigation</div>')
    shown = requested if len(requested) <= 80 else requested[:77] + "…"
    empty("Case not found",
          f"No exception with the id “{shown}” exists in the loaded planning data or the recorded investigations. "
          "The link may be out of date or mistyped. No other case was opened in its place.")
    c = st.columns([1, 1, 3])
    c[0].page_link(state.page("inbox"), label="Open Demand Review", icon=":material/table_rows:")
    c[1].page_link(state.page("library"), label="Open the Investigation Library", icon=":material/library_books:")


def _order(prov: Any, exc: Any) -> list[str]:
    if exc.dataset == "M5":
        ids = [e.exception_id for e in prov.exceptions("M5")]
        order = state.get(KEY_ORDER) or []
    else:
        ids = [e.exception_id for e in prov.all_exceptions() if e.dataset == exc.dataset]
        order = state.get(KEY_LIB_ORDER) or []
    return [i for i in order if i in ids] or ids


def render() -> None:
    res = provider.current()
    prov = res.provider
    shell.sidebar("investigation")
    cid, missing = _pick_case(prov)
    if missing:
        _case_not_found(missing)
        return
    exc = next((e for e in prov.all_exceptions() if e.exception_id == cid), None) if cid else None
    if exc is None:
        show_html('<div class="ws-title">AI Investigation</div>')
        empty("No exception selected", "Choose an exception in Demand Review, or a recorded case in the Investigation Library.")
        c = st.columns([1, 1, 3])
        c[0].page_link(state.page("inbox"), label="Open Demand Review", icon=":material/table_rows:")
        c[1].page_link(state.page("library"), label="Open the Investigation Library", icon=":material/library_books:")
        return
    st.session_state[state.KEY_CASE] = cid
    st.session_state[state.KEY_DATASET] = exc.dataset
    invs = prov.investigations_for(cid)
    arm = state.get(state.KEY_ARM)
    if arm not in invs:
        arm = cs.default_arm(invs) if invs else None
    _toolbar(prov, exc, invs, arm)
    planning = exc.dataset == "M5"  # the SYNTHETIC notice goes in the case column, so the Copilot panel keeps its height
    if not invs:
        if planning:
            shell.synthetic_banner("investigation")
        _not_investigated(prov, exc)
        return
    ctx = cs.build(prov, cid, arm)
    if ctx is None:
        empty("Investigation unavailable", "The investigation for this exception could not be read from this data source.")
        return
    st.query_params.update({"case": cid, "arm": ctx.arm})
    _header(ctx, exc, invs)
    main, side = st.columns(MAIN_RATIO, gap="medium")
    with main:
        if planning:
            shell.synthetic_banner("investigation")
        _summary(exc, ctx)
        _chart(ctx, prov, exc)
        _outcome(ctx)
        _decisive(ctx)
        _more(ctx, prov, invs, res)
    with side, st.container(key="assistant"):
        tabs = ["Copilot", *SIDE_TABS[1:]] if copilot_panel.available() else SIDE_TABS
        t = st.tabs(tabs, key=f"side_tabs_{cid}", default=tabs[0])
        with t[0]:
            if not copilot_panel.render(dataset=exc.dataset, product_id=exc.product_id, location_id=exc.location_id,
                                        investigation_id=ctx.investigation.investigation_id, key="inv"):
                assistant_panel.render(ctx)
        with t[1]:
            scenario_panel.render(ctx)
        with t[2]:
            replay_panel.render(ctx)


# ---------------------------------------------------------------- header


def _set_arm(a: str) -> None:
    # The URL is the source of truth on every rerun (sync_from_url), so the callback must update it too.
    st.session_state[state.KEY_ARM] = a
    st.query_params["arm"] = a


def _arm_changed(key: str, fallback: str) -> None:
    _set_arm(str(st.session_state.get(key) or fallback))


def _go(target: str) -> None:
    st.session_state[state.KEY_CASE] = target
    st.session_state.pop(state.KEY_ARM, None)
    st.query_params.update({"case": target})
    st.query_params.pop("arm", None)


def _back(exc: Any) -> tuple[str, str]:
    default = "inbox" if exc.dataset == "M5" else "library"
    key = st.session_state.get("inv_back") or default
    if exc.dataset != "M5" and key != "library":
        key = "library"
    if exc.dataset == "M5" and key == "library":
        key = "inbox"
    return BACK[key]


def _toolbar(prov: Any, exc: Any, invs: dict[str, Any], arm: str | None) -> None:
    order = _order(prov, exc)
    i = order.index(exc.exception_id) if exc.exception_id in order else 0
    page, label = _back(exc)
    where = "Demand Review list" if exc.dataset == "M5" else "Investigation Library"
    cols = st.container(key="inv_toolbar").columns([1.45, 1.05, 0.75, 0.75, 3.0], gap="small", vertical_alignment="center")
    with cols[0]:
        st.page_link(state.page(page), label=f"Back to {label}", icon=":material/arrow_back:")
    with cols[1]:
        show_html(f"<div class='subtle' style='margin:0;line-height:34px' title='Position in the {esc(where)}'>Case <b>{i + 1}</b> of {len(order)}</div>")
    with cols[2]:
        st.button("Previous", key="inv_prev", disabled=i <= 0, on_click=_go, args=(order[i - 1] if i > 0 else "",),
                  icon=":material/chevron_left:", width="stretch", help="Previous case in the list you came from")
    with cols[3]:
        st.button("Next", key="inv_next", disabled=i >= len(order) - 1, on_click=_go,
                  args=(order[i + 1] if i < len(order) - 1 else "",), icon=":material/chevron_right:", icon_position="right",
                  width="stretch", help="Next case in the list you came from")
    with cols[4], st.container(horizontal=True, horizontal_alignment="right"):
        if len(invs) > 1:
            arms = [a for a in ("B", "C", "D", "A") if a in invs]
            st.segmented_control("Investigator", arms, default=arm, format_func=lb.arm_short, required=True,
                                 key=f"arm_pick_{exc.exception_id}",
                                 on_change=_arm_changed, args=(f"arm_pick_{exc.exception_id}", arm or "B"),
                                 label_visibility="collapsed",
                                 help="Who produced the investigation shown. An AI recommendation that failed the automated evidence "
                                      "checks is withheld and the rule-based result is shown instead.")


def _dataset_chip(ctx_or_exc: Any) -> str:
    eid = getattr(ctx_or_exc, "exception_id", "")
    if str(eid).startswith("DEMO-"):
        return "Recorded AI demonstration · FreshRetailNet"
    return provider.planning_label() if ctx_or_exc.dataset == "M5" else lb.LIBRARY_DATASET


def _headline(dev: float | None) -> str:
    if dev is None:
        return "Forecast deviation not recorded"
    word = "below" if dev < 0 else "above" if dev > 0 else "in line with"
    return f"Sales were {fmt.pct(abs(dev), 1)} {word} forecast"


def _title_row(exc: Any, dev: float | None, chips: list[tuple[str, str]]) -> None:
    """One compact title row: the deviation headline, then product, region, weeks, data and status as chips."""
    show_html(f"<div class='ph inv-ph'><div class='ws-title'>{esc(_headline(dev))}</div>"
              f"<div class='ph-chips'>{shell.chips_html(chips)}</div></div>")


def _review_status(exc: Any) -> str:
    if not exc.ext.get("review_status"):
        return ""
    prov = provider.current_provider()
    defs = prov.definitions() if prov is not None and hasattr(prov, "definitions") else {}
    return fmt.review_label(exc.ext.get("review_status"), defs)


def _header(ctx: CaseContext, exc: Any, invs: dict[str, Any]) -> None:
    dev = exc.deviation_pct if exc.deviation_pct is not None else ctx.deviation_pct
    chips = [("", f"{fmt.product(ctx.product)} · {fmt.location(ctx.location)}"),
             ("Exception week", fmt.period(exc.period or ctx.period))]
    if _weeks_differ(ctx, exc):
        chips.append(("Investigated week", fmt.period(ctx.period)))
    chips.append(("Data", _dataset_chip(ctx)))
    if len(invs) <= 1:  # with several investigators the toolbar's selector names the one shown
        chips.append(("Investigator", lb.arm(ctx.arm)))
    if rs := _review_status(exc):
        chips.append(("Review", rs))
    _title_row(exc, dev, chips)
    if ctx.dataset == "FRN":
        show_html(f"<div class='subtle' style='margin:0 0 8px 0'>{esc(FRN_NOTICE)}</div>")
    _week_note(ctx, exc)


def _start(period: str | None) -> str:
    return (period or "").replace("/", "..").split("..")[0]


def _weeks_differ(ctx: CaseContext | None, exc: Any) -> bool:
    """True when the recorded investigation analysed another week than the exception week (M5 rule-based cases)."""
    a, b = _start(getattr(exc, "period", None)), _start(ctx.period if ctx else None)
    return bool(a and b and a != b)


def _relation(exc_period: str | None, inv_period: str | None) -> str:
    try:
        days = (date.fromisoformat(_start(exc_period)) - date.fromisoformat(_start(inv_period))).days
    except ValueError:
        return "another week"
    return {7: "the week before the exception week", -7: "the week after the exception week"}.get(
        days, "an earlier week" if days > 0 else "a later week")


def _week_note(ctx: CaseContext, exc: Any) -> None:
    """Name both weeks when the recorded investigation analysed another week than the exception week."""
    if not _weeks_differ(ctx, exc):
        return
    obs, fc, dev = ctx.m("weekly sales"), ctx.m("forecast lag1"), ctx.v("forecast pct error")
    vals = ""
    if obs and fc:
        vals = f" (actual {fmt.units_num(obs.value, ctx.dataset)}, forecast {fmt.units_num(fc.value, ctx.dataset)}" + (f", {fmt.pct(dev, 1, signed=True)}" if dev is not None else "") + ")"
    notice(f"<b>Two weeks on this page.</b> Exception week <b>{esc(fmt.period(exc.period))}</b>: tiles and chart marker. "
           f"Investigated week <b>{esc(fmt.period(ctx.period))}</b>{esc(vals)}, {esc(_relation(exc.period, ctx.period))}: "
           "outcome, findings and evidence.", "info")


# ---------------------------------------------------------------- what happened


def _summary(exc: Any, ctx: CaseContext | None) -> None:
    unit = fmt.units(exc.dataset)
    actual, fc, dev = exc.actual, exc.forecast, exc.deviation_pct
    if (actual is None or fc is None) and ctx is not None:
        o, f = ctx.m("weekly sales"), ctx.m("forecast lag1")
        actual, fc = (o.value if o else actual), (f.value if f else fc)
        dev = dev if dev is not None else ctx.deviation_pct
    diff = (actual - fc) if actual is not None and fc is not None else None
    wk = fmt.period(exc.period) if exc.period else ""
    show_html(f"<div class='q-th' style='margin:2px 0 2px 2px'>Exception week{(' · ' + esc(wk)) if wk else ''}</div>"
              "<div class='kpis four'>"
              f"<div class='kpi'><div class='l'><span class='lt'>Actual sales</span></div><div class='v'>{esc(fmt.units_num(actual, exc.dataset))}</div><div class='s'>{esc(unit)}</div></div>"
              f"<div class='kpi'><div class='l'><span class='lt'>Forecast</span></div><div class='v'>{esc(fmt.units_num(fc, exc.dataset))}</div><div class='s'>{esc(unit)} · one week ahead</div></div>"
              f"<div class='kpi'><div class='l'><span class='lt'>Difference</span></div><div class='v'>{esc(('+' if (diff or 0) > 0 else '') + fmt.units_num(diff, exc.dataset) if diff is not None else '—')}</div><div class='s'>{esc(unit)} · actual − forecast</div></div>"
              f"<div class='kpi'><div class='l'><span class='lt has-tip term' tabindex='0' title='(actual − forecast) ÷ forecast'>Deviation</span></div><div class='v'>{esc(queue.deviation_text(dev))}</div><div class='s'>vs forecast</div></div>"
              "</div>")


def _chart(ctx: CaseContext | None, prov: Any, exc: Any) -> None:
    focal = (exc.period or (ctx.period if ctx else "") or "").replace("/", "..").split("..")[0]
    if exc.dataset == "M5":
        rows = prov.forecast_history("M5", exc.product_id, exc.location_id) or []
        if rows:
            show_html(legend_html())
            ch = charts.m5_history(rows[-40:], fmt.units("M5"), focal, height=200, actual_label="Actual sales")
            if ch is not None:
                st.altair_chart(ch.properties(padding={"left": 6, "right": 30, "top": 10, "bottom": 6}), width="stretch")
                show_html("<div class='ov-note' style='margin:-4px 0 10px 0'>Weekly sales are expected inside the shaded range in about "
                          "8 of 10 weeks. Hover for weekly values.</div>")
                return
    hist = [r for r in ((ctx.history if ctx else None) or []) if r.get("sales") is not None]
    if len(hist) >= 3:
        ch = charts.weekly_sales(hist, fmt.units(exc.dataset), focal, actual_label="Actual")
        if ch is not None:
            st.altair_chart(ch, width="stretch")
            show_html("<div class='ov-note' style='margin:-4px 0 10px 0'>Recorded weekly sales and the forecasts recorded for them; the "
                      "dashed line marks the investigated week. No forecast range is recorded for this dataset. Hover for values.</div>")
            return
    show_html("<div class='empty' style='margin-bottom:10px'>Weekly sales history is not recorded for this case; the exception week "
              "is summarized above.</div>")


# ---------------------------------------------------------------- outcome


def _verification_line(ctx: CaseContext) -> tuple[str, str]:
    """(tone, text) of the verification status in product language."""
    inv = ctx.investigation
    x = inv.ext
    if inv.source_type == "deterministic":
        return "ok", "Rule-based result. Its evidence references were re-checked against the recorded evidence."
    o, c = str(x.get("original_verification") or inv.verification_status or ""), str(x.get("current_verification") or "")
    # Check versions are listed under Technical details, not in the outcome card.
    when = f"{lb.check_word(o).lower()} when recorded"
    now = f"{lb.check_word(c).lower() if c else 'not re-checked'} now"
    if inv.source_type == "recorded_fallback":
        fails = [str(f).split(":", 1)[0].replace("_", " ") for f in (x.get("verification_failures") or inv.verification_failures)]
        why = f" Failed check: {', '.join(fails)}." if fails else ""
        return "bad", f"{lb.CHECK_WITHHELD}: the recorded AI answer did not pass the automated evidence checks ({when}, {now}).{why} " \
                      "The rule-based result is shown instead."
    if cs.currently_accepted(inv):
        return "ok", f"{lb.RECORDED_RUN} · {lb.CHECK_PASSED}: {when}, {now}. Passing checks means the answer is well-formed and cites " \
                     "real evidence, not that it is correct."
    return "warn", f"Recorded AI answer without a current check result ({when}, {now}). Treat it as unverified."


_PEER_WORDS = re.compile(r"comparable|peer|other regions", re.I)


# ---------------------------------------------------------------- contract 1.2 fields (present only in a 1.2 export)

UNRESOLVED_TEXT = "UNRESOLVED: card and investigation disagree"
PEER_WORDS = {"regions_shared": "shared by the other regions (limited evidence)", "regions_not_shared": "not shared by the other "
              "regions (limited evidence)", "regions_disagree": "the other regions disagree (limited evidence)",
              "localized": "this location only", "widespread": "shared by comparable stores", "mixed": "mixed",
              "insufficient": "not enough comparable locations", "not_checked": "not checked"}
AVAILABILITY_WORDS = {"worsened": "worsened", "improved": "improved", "stable": "stable", "insufficient": "not enough data",
                      "not_checked": "not checked"}
BIAS_WORDS = {"persistent_over": "persistent over-forecast", "persistent_under": "persistent under-forecast",
              "none": "no persistent bias", "not_assessed": "not assessed (fewer than 4 weeks)"}


def _dict(x: Any) -> dict[str, Any]:
    return x if isinstance(x, dict) else {}


def card_unresolved(inv: Any) -> bool:
    """Contract 1.2: the exception card and the investigation disagree; the recommendation is not a conclusion."""
    return bool(_dict(inv.ext.get("card_consistency")).get("unresolved"))


def _status_lines(ctx: CaseContext) -> list[str]:
    """Contract 1.2 status fields as recorded (null fields are absent and never shown)."""
    x, out = ctx.investigation.ext, []
    peer, avail = x.get("peer_status"), x.get("availability_status")
    if isinstance(peer, str):
        out.append(f"<b>Comparable locations:</b> {esc(PEER_WORDS.get(peer, fmt.humanize(peer)))}")
    if isinstance(avail, str):
        est = " (suspected-stockout estimate)" if ctx.dataset == "M5" else ""
        out.append(f"<b>Availability:</b> {esc(AVAILABILITY_WORDS.get(avail, fmt.humanize(avail)))}{est}")
    b = _dict(x.get("bias_status"))
    if b:
        ratio, units = b.get("bias_ratio"), b.get("bias_units")
        parts = [BIAS_WORDS.get(str(b.get("status")), fmt.humanize(str(b.get("status") or "")))]
        if units is not None:
            parts.append(f"forecast − sales {float(units):+,.1f} {fmt.units(ctx.dataset)} over 4 weeks".replace("-", "−"))
        if ratio is not None:
            parts.append(f"ratio {100 * float(ratio):+.1f}%")  # never capped (contract 1.2)
        if b.get("low_base"):
            parts.append("low base")
        out.append("<b>Forecast bias:</b> " + esc(" · ".join(p for p in parts if p)))
    p = _dict(x.get("investigated_period_reason"))
    if p.get("reason") == "latest_deviation_in_lookback" and p.get("investigated_week") and p.get("card_week"):
        out.append(f"<b>Investigated period:</b> the latest deviating week of the last 4 (week ending {esc(str(p['investigated_week']))}),"
                   f" not the card week (week ending {esc(str(p['card_week']))}).")
    if p.get("trigger_holds_at_card_week") is False:
        out.append("<b>Investigated period:</b> the change trigger does not hold at the card week, so the step was changed to "
                   "monitoring.")
    return out


def _outcome(ctx: CaseContext) -> None:
    inv = ctx.investigation
    r = inv.recommendation
    lead = next(iter(inv.findings), None)
    tone, ver = _verification_line(ctx)
    if r.evidence_sufficient is False:
        unc = f"{lb.CAUSE_NOT_ESTABLISHED}: the available evidence does not establish the cause of the deviation, so no forecast change is recommended."
    else:
        against = sum(len(f.contradicting) for f in inv.findings) + len(inv.action_contradicting)
        unc = ("Findings describe associations in the recorded data, not proven causes." +
               (f" {against} evidence item{'s' if against != 1 else ''} point{'s' if against == 1 else ''} the other way." if against else ""))
    lim = [str(x) for x in (inv.ext.get("evidence_limitations") or [])]
    if ctx.peer_unavailable_reason:
        # The peer limitation is stated once, from the recorded rule inputs; a backend limitation saying the same is not repeated.
        lim = [x for x in lim if not _PEER_WORDS.search(x)]
    if lim:
        unc += " " + lim[0].split(". ")[0].rstrip(".") + "."
    if ctx.peer_unavailable_reason:
        unc += " " + ctx.peer_unavailable_reason
    na = "Not recorded"
    grid = [("Owner", r.owner or na), ("Timing", r.review or na),
            ("Approval", na if r.approval_required is None else ("Required" if r.approval_required else "Not required")),
            ("Decision", "Stays with the planner")]
    finding = (f"{class_tag(lead.assessment)} <b>{esc(lb.finding(lead.label).capitalize())}</b>" if lead else "No finding was recorded.")
    exc = ctx.exception
    signal = ""
    if exc is not None and (exc.ext.get("exception_reason") or exc.ext.get("observed_finding")):
        bits = " · ".join(str(x) for x in (exc.ext.get("exception_reason"), exc.ext.get("observed_finding")) if x)
        signal = (f"<div class='e' style='margin:8px 0 0 0'>Exception signal · observed by the review rules, not a cause</div>"
                  f"<div style='font-size:13.5px'>{esc(bits)}</div>")
    card = _dict(inv.ext.get("card_consistency"))
    if card.get("card_cause"):
        signal += (f"<div style='font-size:13px;margin-top:2px'>Card screening signal: {esc(fmt.humanize(str(card['card_cause'])))} "
                   "· a screening signal, not an established cause</div>")
    conflict = ctx.next_step_conflict
    if card_unresolved(inv):
        action = ("<div class='e' style='margin:8px 0 0 0'>Next step · not authoritative</div>"
                  f"<div class='v' style='font-size:16px'>{esc(UNRESOLVED_TEXT)}</div>"
                  f"<div class='e' style='margin:4px 0 0 0'>Recorded next step, not a conclusion: {esc(r.label)}</div>"
                  "<div class='e'>No forecast change was proposed. The exception stays in open work for planner review.</div>")
    elif conflict:
        action = ("<div class='e' style='margin:8px 0 0 0'>Next step · not resolved</div>"
                  "<div class='v' style='font-size:16px'>Two recorded next steps differ</div>"
                  f"<div class='e' style='margin:4px 0 0 0'><b>Review rule for this exception:</b> {esc(conflict[0])}</div>"
                  f"<div class='e'><b>{esc(lb.arm(ctx.arm))}:</b> {esc(conflict[1])}</div>"
                  "<div class='e'>The records do not say which applies, so neither is shown as the recommendation. Decide which "
                  "applies, or request more information, before changing the forecast.</div>")
    else:
        action = (f"<div class='e' style='margin:8px 0 0 0'>Recommended action</div>"
                  f"<div class='v'>{esc(r.label[:1].upper() + r.label[1:])}</div>")
    hist = inv.ext.get("historical_recommendation")
    withheld = (f"<div class='e' style='margin-top:6px'>Withheld AI recommendation, for the record only: <b>{esc(str(hist))}</b></div>"
                if inv.source_type == "recorded_fallback" and hist else "")
    changes = f"<div class='e' style='margin:6px 0 0 0'><b>Would change if:</b> {esc(r.changes_if)}</div>" if r.changes_if else ""
    show_html(
        "<div class='reco'><div class='l'>Investigation outcome</div>"
        f"{signal}<div class='e' style='margin:8px 0 2px 0'>Main finding · investigated week {esc(fmt.period(ctx.period)) if ctx.period else ''}</div><div style='font-size:14.5px'>{finding}</div>"
        f"{action}"
        f"<div class='e'><b>Uncertainty:</b> {esc(unc)}</div>"
        + "".join(f"<div class='e' style='margin:2px 0'>{x}</div>" for x in _status_lines(ctx)) +
        f"<div class='notice {tone}' style='margin:4px 0 8px 0'>{esc(ver)}</div>{withheld}"
        "<div class='grid'>" + "".join(f"<div><span>{esc(k)}</span>{esc(v)}</div>" for k, v in grid) + "</div>" + changes + "</div>"
    )
    sup = [it for f in inv.findings[:2] for it in f.supporting[:2]]
    if sup:
        show_html("<div class='q-th' style='margin:2px 0 2px 2px'>Supporting evidence · open a record for its source</div>")
        evidence.rows([evidence.from_item(it, ctx) for it in sup[:4]], ctx, f"sup_{ctx.exception_id}_{ctx.arm}")


def _decisive(ctx: CaseContext) -> None:
    inv = ctx.investigation
    a, b = st.columns(2, gap="small")
    with a:
        show_html("<div class='sec' style='margin-top:10px'>Observed facts<span class='hint'>Investigated week unless a period is shown</span></div>")
        keys = ["weekly sales", "forecast lag1", "sales ratio to baseline", "oos share", "oos share change", "estimated stockout store days",
                "peer median ratio", "discount depth change", "forecast revision pct"]
        evs = [evidence.from_measure(m, ctx) for k in keys if (m := ctx.m(k)) is not None]
        if evs:
            evidence.rows(evs[:6], ctx, f"fact_{ctx.exception_id}_{ctx.arm}")
        else:
            show_html("<div class='empty'>No measured signal was recorded for this case.</div>")
    with b:
        show_html("<div class='sec' style='margin-top:10px'>Possible explanations<span class='hint'>Interpretations, not causes</span></div>")
        if inv.findings:
            body = "".join(
                f"<div class='sig'><div>{class_tag(f.assessment)} {esc(lb.finding(f.label).capitalize())}</div>"
                f"<div class='x' style='font-weight:600;font-size:12.5px'>{len(f.supporting)} for · {len(f.contradicting)} against</div></div>"
                for f in inv.findings)
            show_html(f"<div class='card' style='padding:6px 12px'>{body}</div>")
        else:
            show_html("<div class='empty'>No explanation was recorded.</div>")
        against = [(f.label, it) for f in inv.findings for it in f.contradicting] + [("the recommended action", it) for it in inv.action_contradicting]
        conflicts = [str(c) for c in (inv.ext.get("conflicts") or [])]
        if against or conflicts:
            show_html("<div class='q-th' style='margin:8px 0 2px 2px'>Evidence against</div>")
            evidence.rows([evidence.from_item(it, ctx) for _, it in against[:3]], ctx, f"against_{ctx.exception_id}_{ctx.arm}")
            for c in conflicts:
                show_html(f"<div class='subtle'>• {esc(c)}</div>")


# ---------------------------------------------------------------- more


def _more(ctx: CaseContext, prov: Any, invs: dict[str, Any], res: provider.Resolution) -> None:
    inv = ctx.investigation
    with st.expander("All evidence by signal"):
        for title, keys, missing in GROUPS:
            evs = [evidence.from_measure(m, ctx) for k in keys if (m := ctx.m(k)) is not None]
            show_html(f"<div class='q-th' style='margin:10px 0 2px 2px'>{esc(title)}</div>")
            if evs:
                evidence.rows(evs, ctx, f"grp_{title[:4]}_{ctx.exception_id}_{ctx.arm}")
                if title == "Product availability" and ctx.dataset == "FRN":
                    show_html("<div class='subtle'>Sales during out-of-stock hours are not observed, so actual lost demand is unknown.</div>")
            else:
                why = ctx.peer_unavailable_reason if title == "Comparable locations" and ctx.peer_unavailable_reason else missing
                show_html(f"<div class='subtle' style='margin-left:2px'>{esc(why)}</div>")
        lim = [str(x) for x in (inv.ext.get("evidence_limitations") or [])]
        if inv.missing_information or lim:
            show_html("<div class='q-th' style='margin:12px 0 2px 2px'>Not checked by this investigation</div>")
            for m in list(inv.missing_information) + lim:
                show_html(f"<div class='subtle'>• {esc(m)}</div>")
        _outcome_reveal(ctx, prov)
    with st.expander("All findings with their evidence"):
        if not inv.findings:
            show_html("<div class='subtle'>No finding was recorded.</div>")
        for n, f in enumerate(inv.findings):
            show_html(f"<div style='margin:10px 0 2px 0'>{class_tag(f.assessment)} <b>{esc(lb.finding(f.label).capitalize())}</b></div>")
            evidence.rows([evidence.from_item(it, ctx) for it in f.supporting], ctx, f"fs_{n}_{ctx.exception_id}_{ctx.arm}")
            if f.contradicting:
                show_html("<div class='subtle' style='margin-left:2px'>Against:</div>")
                evidence.rows([evidence.from_item(it, ctx) for it in f.contradicting], ctx, f"fc_{n}_{ctx.exception_id}_{ctx.arm}")
    with st.expander("Compare investigators"):
        _alternatives(ctx, invs)
    with st.expander("Technical details"):
        _technical(ctx, res)


def _outcome_reveal(ctx: CaseContext, prov: Any) -> None:
    oc = prov.outcome_for(ctx.exception_id) if hasattr(prov, "outcome_for") else None
    if oc is None:
        return
    show_html("<div class='q-th' style='margin:12px 0 2px 2px'>What happened next · after the fact</div>")
    show = st.toggle("Show the recorded next-week outcome (not known when the decision was made)",
                     value=state.outcome_revealed(ctx.exception_id), key=f"oc_{ctx.exception_id}")
    state.reveal_outcome(ctx.exception_id, show)
    if show:
        txt = f"Observed sales next week: {fmt.units_num(oc.observed_sales, ctx.dataset)} {ctx.unit}"
        if oc.censored:
            txt += " (out-of-stock hours that week mean demand may have been higher)"
        notice(esc(txt) + ". One week; it does not show that any option was right.", "syn")


def _alternatives(ctx: CaseContext, invs: dict[str, Any]) -> None:
    rows = []
    for a in ("B", "C", "D", "A"):
        x = invs.get(a)
        if x is None:
            continue
        ver = ("Rule-based" if x.source_type == "deterministic" else f"{lb.CHECK_WITHHELD} → rule-based shown"
               if x.source_type == "recorded_fallback" else lb.CHECK_PASSED if cs.currently_accepted(x) else "No current check result")
        rows.append({"Investigator": lb.arm(a), "Checks": ver, "Recommended action": (f"Not authoritative (unresolved): {x.recommendation.label}" if card_unresolved(x)
                                                                     else x.recommendation.label),
                     "Main finding": (lb.finding(x.findings[0].label).capitalize() if x.findings else "—")})
    show_html(table([("Investigator", "Investigator"), ("Checks", "Checks"), ("Recommended action", "Recommended action"),
                     ("Main finding", "Main finding")], rows))
    st.caption("Investigators can reach different next steps from the same evidence. Agreement is not accuracy: no human rating of "
               "these investigations exists yet. The rule-based investigation is the operational default.")
    for a in [x for x in ("B", "C", "D") if x in invs and x != ctx.arm]:
        st.button(f"Show {lb.arm(a).lower()}", key=f"cmp_{a}", on_click=_set_arm, args=(a,))
    alts = ctx.investigation.alternatives
    if alts:
        show_html("<div class='q-th' style='margin:10px 0 2px 2px'>Recorded next-week options · simulated, not outcomes</div>")
        evidence.rows([evidence.from_item(it, ctx) for it in alts], ctx, f"alt_{ctx.exception_id}_{ctx.arm}")


def _technical(ctx: CaseContext, res: provider.Resolution) -> None:
    inv = ctx.investigation
    info = res.provider.info()
    x = inv.ext
    cited = sorted({m.evidence_id for m in ctx.measures.values() if m.evidence_id}
                   | {it.evidence_id for f in inv.findings for it in (*f.supporting, *f.contradicting) if it.evidence_id})
    demo = str(ctx.exception_id).startswith("DEMO-")
    prov_text = re.sub(r"\s*\([^)]*/[^)]*\)", "", str(inv.provenance or "")).strip() or "—"
    ver_then = str(x.get("original_verification") or inv.verification_status or "")
    ver_now = str(x.get("current_verification") or "")
    rows = [("Exception id", ctx.exception_id), ("Investigation id", inv.investigation_id),
            ("Investigator", f"{lb.arm(inv.arm)} (code {inv.arm})"),
            ("Model", inv.model or "None (rules only)"), ("Prompt version", inv.prompt_version or "—"),
            ("Ruleset / version", str(x.get("ruleset") or x.get("ruleset_version") or "—")),
            ("How it was produced", lb.source_type(inv.source_type)),
            ("Evidence checks when recorded", lb.check_word(ver_then) + (f" · checks {x.get('original_verifier_version')}" if x.get("original_verifier_version") else "")),
            ("Evidence checks now", (lb.check_word(ver_now) if ver_now else "Not re-checked") + (f" · checks {x.get('current_verifier_version')}" if x.get("current_verifier_version") else "")),
            ("Investigated week", fmt.period(inv.period) if inv.period else "—")]
    if demo:
        rows += [("Data source", "Recorded AI demonstration package (read-only replay)")]
    else:
        rows += [("Data source", res.source.label if res.source else "—"), ("Run", info.run_id or "—"),
                 ("Source revision", (info.source_commit or "—")[:12])]
    asof, cv = _dict(x.get("evidence_as_of")), _dict(x.get("claim_verification"))
    if asof:
        rows.append(("Evidence as of", " · ".join(f"{k.replace('_', ' ')} {v}" for k, v in asof.items() if v)))
    if cv:
        found = cv.get("findings") or []
        ok = sum(1 for f in found if isinstance(f, dict) and f.get("status") == "verified")
        rows.append(("Claim verification", f"{cv.get('state') or '—'} · checks {cv.get('verifier_version') or '—'} · "
                                           f"{ok} of {len(found)} findings verified" + (" · text repaired" if cv.get("text_repaired") else "") +
                                           " · technical check of evidence, not business accuracy"))
    rows += [("Recorded cost / latency", f"{fmt.usd_small(inv.cost_usd)} · {fmt.seconds(inv.latency_s)}" if inv.cost_usd else "—"),
             ("Provenance", prov_text), ("Evidence identifiers cited", ", ".join(cited) or "—")]
    show_html(table([("k", "Field"), ("v", "Value")], [{"k": k, "v": v} for k, v in rows]))


# ---------------------------------------------------------------- no investigation


def _not_investigated(prov: Any, exc: Any) -> None:
    """An exception prioritized without a recorded investigation: every analytical function the data supports, and a
    compact statement of what is not available. No cause is proposed and no AI answer is generated in its place."""
    chips = [("", f"{fmt.product(exc.product_id)} · {fmt.location(exc.location_id)}"), ("Exception week", fmt.period(exc.period)),
             ("Data", _dataset_chip(exc)), ("Evidence", "Exception details only")]
    if rs := _review_status(exc):
        chips.append(("Review", rs))
    _title_row(exc, exc.deviation_pct, chips)
    has_history = exc.dataset == "M5" and bool(prov.forecast_history("M5", exc.product_id, exc.location_id))
    main, side = st.columns(MAIN_RATIO, gap="medium")
    with main:
        _summary(exc, None)
        _chart(None, prov, exc)
        _decision_support(exc, has_history)
    with side, st.container(key="assistant"):
        yes = ["Sales history and forecast range" if has_history else "Exception week values", "Deviation and review rule"]
        if copilot_panel.available():
            yes.append("Copilot questions and scenario preview")
        show_html("<div class='as-head'>What this case holds</div><div class='av'>"
                  f"<div class='av-row'><span class='avail yes'>Available</span><span>{'<br>'.join(esc(y) for y in yes)}</span></div>"
                  "<div class='av-row'><span class='avail no'>Unavailable</span><span>Investigation evidence and replay</span></div>"
                  "</div>")
        if not copilot_panel.render(dataset=exc.dataset, product_id=exc.product_id, location_id=exc.location_id,
                                    investigation_id=None, key="inv"):
            st.page_link(state.page("inbox"), label="Choose an investigated exception", icon=":material/table_rows:")


def _decision_support(exc: Any, has_history: bool) -> None:
    """Structured decision support for an exception without an investigation, from backend fields only: the review rule's
    next step, the review signal, the exception-week values, and what an investigation would add. No cause is proposed."""
    step = exc.ext.get("recommended_next_step") or exc.recommended_next_step
    why = exc.ext.get("exception_reason") or ""
    unit = fmt.units(exc.dataset)
    evidence = [f"Exception week: actual {fmt.units_num(exc.actual, exc.dataset)} vs forecast "
                f"{fmt.units_num(exc.forecast, exc.dataset)} {unit} ({queue.deviation_text(exc.deviation_pct)})"]
    if has_history:
        evidence.append("Weekly sales and the forecast range over the past weeks (chart above)")
    if exc.exposure_usd is not None:
        evidence.append(f"Uncertainty exposure {fmt.usd(exc.exposure_usd)}: ranks exceptions; not a loss")
    rows = [("Review recommendation", esc(step) if step else "Not recorded"),
            ("Reason", (esc(why) + "<br>" if why else "") + "<span class='subtle'>No cause is proposed: no investigation "
                       "evidence is recorded.</span>"),
            ("Supporting evidence", "<ul>" + "".join(f"<li>{esc(x)}</li>" for x in evidence) + "</ul>"),
            ("Information required", "Investigation evidence for the exception week: product availability, promotions and "
                                     "comparable locations"),
            ("Next action", "Apply the recommendation and record the review outcome")]
    show_html("<div class='ds'><div class='cc-k'>Decision support · review rule</div>" + "".join(
        f"<div class='ds-r'><span>{k}</span><div>{v}</div></div>" for k, v in rows) + "</div>")
