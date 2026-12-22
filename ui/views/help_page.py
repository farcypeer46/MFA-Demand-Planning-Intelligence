"""Help: task guides with links to the page for each task, what recorded AI runs and the practice scenario are, the data
source, and a demonstration reset. Nothing here changes a forecast."""

from __future__ import annotations

import streamlit as st
from adapters.contract import FRN_NOTICE
from components import shell
from components.html import esc, notice, show_html, table
from services import formatting as fmt
from services import labels as lb
from services import provider, state

TASKS = (  # (page, title, steps)
    ("inbox", "Review forecast exceptions", "Start on Overview and choose Start demand review, or open Demand Review. Filter by region, "
     "review status, direction or review focus; the list keeps its priority order unless you sort it."),
    ("investigation", "Investigate an exception", "Choose Investigate on any row. The page shows what happened, the possible "
     "explanations, the evidence for and against them, and the recommended next step. Open any evidence chip to see its record."),
    ("investigation", "Ask a question", "On the investigation page, open Ask. Choose one of the six questions or type your own; "
     "answers are assembled by fixed rules from that case's recorded evidence."),
    ("investigation", "Preview a forecast scenario", "Open Scenario on the investigation page. Adjust by percent, by quantity or "
     "to a set value and compare it with the current forecast. Nothing is saved."),
    ("decisions", "Review a decision", "Decision Center lists forecast adjustments awaiting approval in the current planning cycle. "
     "The practice scenario tab lets you try the approval rules on SYNTHETIC changes."),
    ("library", "Explore recorded investigations", "The Investigation Library holds recorded investigations on FreshRetailNet "
     "data, grouped by theme, including recorded AI runs you can replay."),
)


def render() -> None:
    res = provider.current()
    shell.page_header("help", "Help", None, "How to use the workspace. Nothing here changes a forecast.")
    left, right = st.columns([1.35, 1], gap="large")
    with left:
        show_html("<div class='sec'>Task guides</div>")
        for i, (page, name, text) in enumerate(TASKS):
            with st.container(key=f"task_{i}"):
                show_html(f"<div class='task'><div class='t'>{esc(name)}</div><div class='d'>{esc(text)}</div></div>")
                st.page_link(state.page(page), label=f"Go to {_PAGE_NAMES[page]}", icon=":material/arrow_forward:")
        show_html("<div class='sec' style='margin-top:14px'>Recorded AI runs and the practice scenario</div>")
        show_html(
            "<div class='card'><ul class='obs'>"
            f"<li><b>{esc(lb.RECORDED_RUN)}</b>: an AI investigation recorded during development. Replaying it shows its evidence "
            "requests, findings, recommendation and check results; no AI model is called now, and its internal reasoning was not "
            "recorded.</li>"
            f"<li><b>{esc(lb.CHECK_PASSED)}</b>: the recorded answer is well-formed and cites real, fitting evidence. It does not "
            "mean the answer is right.</li>"
            f"<li><b>{esc(lb.CHECK_WITHHELD)}</b>: the answer failed a check, so the rule-based result is shown instead.</li>"
            f"<li><b>{esc(lb.CAUSE_NOT_ESTABLISHED)}</b>: the evidence cannot separate the possible explanations; the next step says "
            "what to check. Missing evidence never proves that a factor played no role.</li>"
            f"<li><b>{esc(lb.PRACTICE)}</b>: SYNTHETIC proposed changes on {esc(lb.practice_base(provider.practice_synthetic()))}, for practising approvals. Practice "
            "decisions stay in this browser session and are never real approvals.</li></ul></div>")
        defs = res.provider.definitions() if res and res.provider and hasattr(res.provider, "definitions") else {}
        if defs.get("review_status"):
            with st.expander("Review status values"):
                show_html(table([("k", "Status")], [{"k": v} for v in defs["review_status"].values()]))
    with right:
        show_html("<div class='sec'>Data source</div>")
        if res is not None:
            valid = [s for s in res.sources if s.status == "ok"]
            if len(valid) > 1:
                opts = [s.kind for s in valid]
                cur = res.kind if res.kind in opts else opts[0]
                pick = st.radio("Show data from", opts, index=opts.index(cur), format_func=lambda k: provider.LABELS[k],
                                key="source_pick")
                if pick != cur:
                    st.session_state[provider.CHOICE_KEY] = pick
                    for k in (state.KEY_CASE, state.KEY_ARM):
                        st.session_state.pop(k, None)
                    st.rerun()
            for s in res.sources:
                mark = {"ok": "available", "missing": "not present", "invalid": "rejected (contract check failed)"}[s.status]
                st.caption(f"{s.label}: {mark}")
            demo = provider.demo_status() if hasattr(provider, "demo_status") else None
            if demo:
                st.caption(f"Recorded AI demonstrations: {demo}")
        notice(esc(FRN_NOTICE), "info")
        show_html("<div class='sec' style='margin-top:14px'>Reset the demonstration</div>"
                  "<div class='subtle'>Clears selections, conversations, scenarios, replays and practice decisions in this browser "
                  "session, then returns to the start page.</div>")
        if st.button("Reset demonstration", icon=":material/restart_alt:", key="reset_demo"):
            state.reset_demo()
            st.switch_page(state.page("overview"))
        st.page_link(state.page("about"), label="About & Methodology", icon=":material/info:")
        if res is not None and res.provider is not None:
            info = res.provider.info()
            if info.generated_at:
                st.caption(f"Data generated {fmt.short_date(info.generated_at)}.")


_PAGE_NAMES = {"inbox": "Demand Review", "investigation": "AI Investigation", "decisions": "Decision Center",
               "library": "Investigation Library"}
