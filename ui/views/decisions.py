"""Decision Center: forecast adjustments that wait for approval, and a separate practice scenario.

Who: demand planner and planning manager. The current planning cycle (M5) and the SYNTHETIC practice scenario (Track B)
are kept on separate tabs; FreshRetailNet cases are never linked to approvals. Nothing on this page changes a forecast:
real decisions are made in the planner workbook, and practice decisions stay in the browser session."""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st
from adapters.supplement import TRACKB_LABEL
from components import copilot_panel, panels, shell
from components.html import badge, empty, esc, kpi, kpi_row, notice, section, show_html, table
from services import formatting as fmt
from services import labels as lb
from services import provider, state

from views.overview import plan_status, planning_period

STATUS_WORDS = {
    "auto_applied": "Applied to the draft automatically", "held": "Held", "awaiting_planner": "Waiting for the planner",
    "awaiting_manager": "Waiting for the planning manager", "approved": "Approved", "edited": "Edited", "rejected": "Rejected",
    "rolled_back": "Undone", "lapsed": "Lapsed",
}
PRACTICE = ("Approve", "Edit", "Reject")
PUBLICATION = (  # (publication_summary key, label)
    ("not_reviewed", "Exceptions not reviewed"), ("reviewed_no_change", "Reviewed, no change"),
    ("information_requested", "Further information requested"), ("escalated", "Escalated"),
    ("adjustment_proposed", "Adjustments proposed"), ("pending_planner_approvals", "Waiting for the planner"),
    ("pending_manager_approvals", "Waiting for the planning manager"), ("accepted_manual_adjustments", "Manual adjustments accepted"),
    ("accepted_system_proposals", "System proposals accepted"), ("rejected_adjustments", "Adjustments rejected"),
    ("automatic_adjustments", "Applied to the draft automatically"),
)


def render() -> None:
    res = provider.current()
    prov = res.provider
    cycle = "M5" in prov.datasets() and hasattr(prov, "decisions") and prov.decisions() is not None
    ov = prov.overview("M5") if cycle else None
    shell.page_header("decisions", "Decision Center",
                      [("", planning_period(ov)), ("Plan", plan_status(ov.published_status if ov else None)),
                       ("Data", provider.planning_label())] if ov else None,
                      "Forecast adjustments awaiting approval. Decisions are made in the planner workbook; this page never writes back.",
                      copilot_key="decisions")
    with copilot_panel.workspace(dataset="M5" if "M5" in prov.datasets() and prov.overview("M5") else None, key="workspace"):
        t1, t2 = st.tabs(["Current cycle", lb.PRACTICE], key="dc_tabs")
        with t1:
            _track_a(res, prov)
        with t2:
            _track_b(res)


def _summary_row(items: list[tuple[str, str, str]]) -> None:
    """Compact status summary: label, value and a tooltip per item, on one line."""
    show_html("<div class='sumrow'>" + "".join(
        f"<span><span class='lt has-tip' tabindex='0' title=\"{esc(t)}\">{esc(k)}</span><b>{esc(v)}</b></span>" for k, v, t in items) + "</div>")


def _track_a(res: provider.Resolution, prov: Any) -> None:
    decs = prov.decisions() if hasattr(prov, "decisions") else None
    ov = prov.overview("M5")
    if decs is None:
        empty("No planning cycle in this source", "This data source holds investigations and forecast evidence, not a planning "
              "cycle, so there are no approvals to show. Help explains how to choose the planning data source.")
        return
    pub = (ov.ext.get("publication_summary") if ov else None) or {}
    pending = [d for d in decs if d.status in ("awaiting_planner", "awaiting_manager")]
    _summary_row([
        ("Approvals pending", fmt.integer(len(pending)), "Forecast adjustments waiting for the planner or the planning manager"),
        ("Exceptions not reviewed", fmt.integer(pub.get("not_reviewed")) if pub.get("not_reviewed") is not None else fmt.DASH,
         "Flagged exceptions still without a review outcome"),
        ("Consensus revision", fmt.integer(pub.get("consensus_revision")) if pub.get("consensus_revision") is not None else fmt.DASH,
         "Revision number of the current draft consensus"),
    ])
    if not pending:
        listed = [e for e in prov.exceptions("M5") if (e.ext.get("review_status") or "") == "pending_review"]
        with st.container(key="dc_empty"):
            panels.empty_state("No forecast adjustments require approval.",
                               f"{len(listed)} prioritized exceptions remain available for review." if listed else "")
            with st.container(horizontal=True, gap="small", vertical_alignment="center"):
                if st.button("Review exceptions", key="dc_to_review", icon=":material/table_rows:", type="primary"):
                    st.switch_page(state.page("inbox"))
            reason = (ov.ext.get("no_proposal_reason") if ov else None) or ""
            if reason:
                with st.expander("Why no change was proposed this cycle"):
                    show_html(f"<div class='subtle'>{esc(reason)}</div><div class='subtle' style='margin-top:4px'>Recorded by the "
                              "planning system for this cycle.</div>")
    show_html("<div class='sec'>Decision history</div>")
    if decs:
        left, right = st.columns([1.6, 1], gap="medium")
        rows = [{"Product": fmt.product(d.product_id), "Region": fmt.location(d.location_id), "Current": d.baseline,
                 "Proposed": d.proposed, "Status": STATUS_WORDS.get(d.status or "", d.status or "—")} for d in decs]
        with left:
            ev = st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", on_select="rerun",
                              selection_mode="single-row-required", key=f"dc_a_{len(rows)}", column_config={
                                  "Current": st.column_config.NumberColumn("Current (units)", format="%.1f"),
                                  "Proposed": st.column_config.NumberColumn("Proposed (units)", format="%.1f")})
        pick = ev.selection.rows[0] if ev and ev.selection and ev.selection.rows else 0
        d = decs[pick]
        with right:
            _detail([("Current forecast", f"{fmt.units_num(d.baseline, 'M5')} units"), ("Proposed", f"{fmt.units_num(d.proposed, 'M5')} units"),
                     ("Status", STATUS_WORDS.get(d.status or "", d.status or "Not available")),
                     ("Decision", d.decision or "Not available"), ("Reason", d.reason or "Not available"),
                     ("Approver", d.owner or "Not available"), ("Recorded", d.approved_at or "Not available")],
                    f"{fmt.product(d.product_id)} · {fmt.location(d.location_id)}")
    else:
        show_html("<div class='subtle'>No forecast adjustment was proposed or decided in this cycle.</div>")
    if pub:
        with st.expander("Publication summary"):
            show_html(table([("k", "Item"), ("v", "Count")],
                            [{"k": lab, "v": fmt.integer(pub.get(k))} for k, lab in PUBLICATION if k in pub], right=("v",)))
    wb = prov.workbook() if hasattr(prov, "workbook") else None
    if wb is not None:
        data = prov.workbook_bytes() if res.kind == "backend" else None
        show_html("<div class='sec'>Planner workbook</div>")
        with st.container(horizontal=True, gap="small", vertical_alignment="center"):
            if data:
                st.download_button("Download workbook", data, file_name=wb["name"], key="dl_wb", icon=":material/download:",
                                   mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            else:
                show_html("<div class='subtle'>The workbook file is not part of this recorded package.</div>")
        with st.expander("Workbook details"):
            show_html("<div class='dl'>"
                      f"<span>File</span><b>{esc(wb['name'])}</b>"
                      f"<span>Consensus revision</span><b>{esc(wb.get('revision'))}</b>"
                      f"<span>Approval policy</span><b>{esc(wb.get('policy_version'))}</b></div>")


def _detail(rows: list[tuple[str, str]], heading: str, tag: str = "") -> None:
    show_html(f"<div class='card'><div class='card-t'>{esc(heading)}</div>{tag}"
              + "".join(f"<div class='sig'><div class='subtle'>{esc(k)}</div><div class='x'>{esc(v)}</div></div>" if len(v) <= 48 else
                        f"<div class='sig'><div class='subtle'>{esc(k)}</div><div></div><div class='p' style='color:#22282B;"
                        f"font-size:13px'>{esc(v)}</div></div>" for k, v in rows)
              + "</div>")


def _signed_units(diff: float) -> str:
    """A signed change at the M5 display precision (fractional values keep one decimal, so a change never reads as zero)."""
    return ("+" if diff > 0 else "") + fmt.units_num(diff, "M5") + " units"


def _track_b(res: provider.Resolution) -> None:
    tb = res.supplement.trackb
    notice(f"<b>{esc(lb.PRACTICE)}.</b> {esc(TRACKB_LABEL)}. Proposed changes built from SYNTHETIC advance information on "
           f"{esc(lb.practice_base(provider.practice_synthetic()))}, to practise the approval rules. No approval here is real and none can be published. Practice decisions stay in this "
           "browser session: they are not saved, not sent and lost on reload.", "syn")
    if tb is None:
        empty("Practice scenario not available", res.supplement.trackb_reason)
        return
    c = tb.counts
    kpi_row([
        kpi("Practice items waiting", fmt.integer(c.get("outstanding_decisions")),
            f"{fmt.integer(c.get('awaiting_planner'))} planner · {fmt.integer(c.get('awaiting_manager'))} planning manager"),
        kpi("Proposed changes", fmt.integer(c.get("proposals")), f"In {fmt.integer(c.get('approval_groups'))} approval groups"),
        kpi("Applied to the draft", fmt.integer(c.get("automatic_draft_changes")), "Small changes; draft only"),
        kpi("Held", fmt.integer(c.get("held")), "Small changes inside the locked weeks"),
    ])
    statuses = sorted({a.get("status", "") for a in tb.approvals})
    pick = st.multiselect("Status", statuses, default=[s for s in statuses if s.startswith("Waiting")], key="tb_status",
                          persist_state="session", placeholder="All statuses")
    rows = [a for a in tb.approvals if not pick or a.get("status") in pick]
    if not rows:
        show_html("<div class='empty'>No proposed change has the selected status.</div>")
        return
    left, right = st.columns([1.6, 1], gap="medium")
    with left:
        df = pd.DataFrame([{
            "Product": a.get("product_id"), "Region": a.get("location_id"), "Week": fmt.short_date(a.get("week")),
            "Current": a.get("current"), "Proposed": a.get("proposed"),
            "Change %": None if a.get("change_share") is None else 100 * float(a["change_share"]),
            "Route": a.get("who_decides"), "Status": a.get("status"),
        } for a in rows])
        ev = st.dataframe(df, hide_index=True, width="stretch", height=min(40 + 35 * len(df), 420), on_select="rerun",
                          selection_mode="single-row", key=f"tb_table_{len(rows)}", column_config={
                              "Current": st.column_config.NumberColumn("Current (units)", format="%.1f"),
                              "Proposed": st.column_config.NumberColumn("Proposed (units)", format="%.1f"),
                              "Change %": st.column_config.NumberColumn(format="%+.1f%%"),
                              "Route": st.column_config.TextColumn("Approval route")})
        show_html(f"<div class='subtle'>{len(rows)} of {len(tb.approvals)} practice changes · select a row to open it</div>")
    sel = ev.selection.rows[0] if ev and ev.selection and ev.selection.rows else 0
    a = rows[min(sel, len(rows) - 1)]
    with right:
        cur, prop = a.get("current"), a.get("proposed")
        diff = (float(prop) - float(cur)) if cur is not None and prop is not None else None
        share = a.get("change_share")
        _detail([("Current forecast", f"{fmt.units_num(cur, 'M5')} units"), ("Proposed forecast", f"{fmt.units_num(prop, 'M5')} units"),
                 ("Adjustment", (_signed_units(diff) if diff is not None else "Not available")
                  + (f" ({100 * float(share):+.1f}%)" if share is not None else "")),
                 ("Change value", fmt.usd(a.get("change_usd")) + " (sell-out value proxy)" if a.get("change_usd") is not None else "Not available"),
                 ("Approval route", a.get("who_decides") or "Not available"), ("Status", a.get("status") or "Not available"),
                 ("Rationale", a.get("why") or "Not available"), ("Policy reason", a.get("policy_reason") or "—")],
                f"{a.get('product_id')} · {a.get('location_id')} · week of {fmt.short_date(a.get('week'))}",
                badge(f"{lb.PRACTICE} · SYNTHETIC", "syn"))
        if str(a.get("status", "")).startswith("Waiting"):
            _practice(a)
        else:
            show_html("<div class='subtle'>This change does not wait for a decision.</div>")
    box = st.session_state.get(state.KEY_SANDBOX) or {}
    if box:
        by = {x["change_id"]: x for x in tb.approvals}
        section("Your practice decisions", "This session only · not saved · not sent")
        show_html(table([("Change", "Change"), ("Practice decision", "Practice decision"), ("New value", "New value"),
                         ("Reason", "Reason"), ("Name", "Name")],
                        [{"Change": f"{by[k]['product_id']} · {by[k]['location_id']} · {fmt.short_date(by[k]['week'])}",
                          "Practice decision": v["decision"], "New value": f"{fmt.units_num(v['value'], 'M5')} units" if v["value"] is not None else "—",
                          "Reason": v["reason"] or "—", "Name": v["name"] or "—"} for k, v in box.items() if k in by]))
        if st.button("Reset practice decisions", key="pr_reset"):
            st.session_state[state.KEY_SANDBOX] = {}
            st.rerun()


_PR_FIELDS = ("pr_choice_", "pr_reason_", "pr_name_", "pr_value_", "pr_confirm_")
KEY_PR_ACTIVE = "pr_active"


def _clear_inputs(cid: str, *, in_callback: bool = False) -> None:
    """Forget the typed practice inputs of one change (never the recorded practice decisions).

    In a widget callback the values are reset in place, so the browser shows empty fields; elsewhere (before the widgets of
    that change are drawn) the keys are removed."""
    ss = st.session_state
    if in_callback:
        for f, empty_value in (("pr_reason_", ""), ("pr_name_", ""), ("pr_confirm_", False), ("pr_choice_", "Approve")):
            if f"{f}{cid}" in ss:
                ss[f"{f}{cid}"] = empty_value
        ss.pop(f"pr_value_{cid}", None)
        return
    for f in _PR_FIELDS:
        ss.pop(f"{f}{cid}", None)


def _choice_changed(cid: str) -> None:
    """A reason written for one decision is not carried over to another."""
    ss = st.session_state
    if f"pr_reason_{cid}" in ss:
        ss[f"pr_reason_{cid}"] = ""
    if f"pr_confirm_{cid}" in ss:
        ss[f"pr_confirm_{cid}"] = False
    ss.pop(f"pr_value_{cid}", None)


def _record(cid: str) -> None:
    """Record the practice decision from the inputs as they stand when the button is pressed, then clear the inputs."""
    ss = st.session_state
    choice = str(ss.get(f"pr_choice_{cid}") or "Approve")
    value = ss.get(f"pr_value_{cid}") if choice == "Edit" else None
    reason, name = str(ss.get(f"pr_reason_{cid}") or ""), str(ss.get(f"pr_name_{cid}") or "")
    box: dict[str, dict[str, Any]] = ss.setdefault(state.KEY_SANDBOX, {})
    box[cid] = {"decision": choice, "value": value, "reason": reason.strip(), "name": name.strip()}
    _clear_inputs(cid, in_callback=True)
    st.toast(f"Practice decision recorded for this session: {choice}. Nothing was saved or sent.", icon=":material/check:")


def _practice(a: dict[str, Any]) -> None:
    """Practice the workbook decision rules on one change. Session only: nothing is recorded or sent.

    Typed inputs belong to the selected change: they are cleared when another change is selected and after recording, and a
    decision that would replace an earlier practice decision needs an explicit confirmation."""
    cid = a["change_id"]
    prev = st.session_state.get(KEY_PR_ACTIVE)
    if prev != cid:
        if prev:
            _clear_inputs(str(prev))
        _clear_inputs(cid)
        st.session_state[KEY_PR_ACTIVE] = cid
    box: dict[str, dict[str, Any]] = st.session_state.setdefault(state.KEY_SANDBOX, {})
    earlier = box.get(cid)
    with st.container(border=True):
        show_html(f"<div class='card-t' style='margin:0'>{esc(lb.PRACTICE)} · your decision</div>"
                  "<div class='subtle'>Applies the planner workbook rules · this session only · nothing is saved or sent</div>")
        if earlier:
            show_html(badge(f"Recorded practice decision: {earlier['decision']} · not saved", "syn"))
        choice = st.segmented_control("Decision", PRACTICE, default="Approve", key=f"pr_choice_{cid}", required=True,
                                      on_change=_choice_changed, args=(cid,))
        if choice == "Edit":
            st.number_input("New value (units)", min_value=0.0, value=float(a["proposed"]), key=f"pr_value_{cid}", step=0.5,
                            format="%.1f")
        reason = st.text_input("Reason", key=f"pr_reason_{cid}", max_chars=200,
                               help="Reject and Edit need a reason; planning-manager items also need an explanation.")
        manager = a.get("who_decides") == "Planning manager"
        name = st.text_input("Name (self-declared, as in the workbook; not a login)", key=f"pr_name_{cid}", max_chars=60)
        problems = []
        if choice in ("Reject", "Edit") and not reason.strip():
            problems.append("A reason is required for Reject and Edit.")
        if manager and not reason.strip():
            problems.append("A planning-manager item needs an explanation.")
        if manager and not name.strip():
            problems.append("A planning-manager item needs a named approver.")
        confirmed = True
        if earlier:
            confirmed = st.checkbox(f"Replace the earlier practice decision ({earlier['decision']})", key=f"pr_confirm_{cid}",
                                    help="Recording again replaces the decision already recorded for this change in this session.")
            if not confirmed:
                problems.append("Confirm that this replaces the earlier practice decision.")
        for p in problems:
            show_html(f"<div class='subtle' style='color:#B42318'>• {esc(p)}</div>")
        st.button("Replace practice decision" if earlier else "Record practice decision", type="primary", key=f"pr_record_{cid}",
                  disabled=bool(problems) or not confirmed, width="stretch", on_click=_record,
                  args=(cid,))
