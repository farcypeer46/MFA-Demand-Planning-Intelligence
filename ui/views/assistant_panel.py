"""Assistant panel: questions about one investigation, answered from this case's recorded evidence only.

Answers are assembled by fixed rules (services.assistant); no model is called, nothing is streamed and nothing is generated.
Each answer carries a label saying what it is: evidence-based, from the recorded AI investigation, a scenario calculation,
missing information, or not supported."""

from __future__ import annotations

import streamlit as st
from components.html import esc, show_html
from services import assistant as asst
from services import case as cs
from services import state
from services.case import CaseContext

SCENARIO_TAB = "Scenario"
KIND_LABELS = {  # how each answer is labelled, so a template never reads as newly generated reasoning
    "limitation": "Missing information · not in this case's evidence",
    "refusal": "Not supported",
    "clarify": "Not supported",
    "duplicate": "Already answered",
    "followup": "Follow-up · nothing further recorded",
    "scope": "Out of scope · this case only",
    "empty": "Not supported",
}


def _conv(ctx: CaseContext) -> asst.Conversation:
    return state.per_case(state.KEY_CONV, ctx.exception_id, lambda: asst.Conversation(ctx.exception_id))


def _ask(ctx_key: str, text: str) -> None:
    ctx: CaseContext | None = st.session_state.get("_ctx")
    if ctx is None or ctx.exception_id != ctx_key:
        return  # stale context: the case changed between render and click
    conv = _conv(ctx)
    conv.turns.append(asst.answer(text, ctx, conv))


def _submitted(ctx_key: str, input_key: str) -> None:
    _ask(ctx_key, st.session_state.get(input_key) or "")


def _clear(ctx_key: str) -> None:
    st.session_state.setdefault(state.KEY_CONV, {}).pop(ctx_key, None)


def _to_scenario(ctx_key: str, pct: float | None, ref: str | None, value: float | None) -> None:
    from views import scenario_panel

    scenario_panel.preset(ctx_key, pct=pct, ref=ref, value=value)
    st.session_state[f"side_tabs_{ctx_key}"] = SCENARIO_TAB


def render(ctx: CaseContext) -> None:
    st.session_state["_ctx"] = ctx
    key = ctx.exception_id
    conv = _conv(ctx)
    ai = ctx.investigation.arm in ("C", "D") and cs.currently_accepted(ctx.investigation)
    mode = ("Answers are assembled by fixed rules from this case's recorded evidence. Where they quote the <b>recorded AI "
            "investigation</b>, they say so." if ai else
            "Answers are assembled by fixed rules from this case's recorded evidence.")
    show_html(f"<div class='as-head'>Ask about this investigation</div><div class='as-sub'>{mode} Evidence-based, the same answer every time: "
              "no AI model is called now, and nothing changes a forecast.</div>")
    for i, q in enumerate(asst.product_questions(ctx)):
        st.button(q, key=f"sq_{key}_{i}", on_click=_ask, args=(key, q), width="stretch", type="secondary")

    shown_next: set[str] = set()
    for n, a in enumerate(conv.turns):
        show_html(f"<div class='msg-q'>{esc(a.question)}</div>")
        _answer(a, repeat=bool(a.next_action) and a.next_action in shown_next)
        if a.next_action:
            shown_next.add(a.next_action)
        if a.kind == "scenario" and a.scenario is not None:
            req = a.scenario_request
            st.button("Open in Scenario", key=f"to_sc_{key}_{n}", icon=":material/tune:", on_click=_to_scenario,
                      args=(key, req.pct if req and req.kind == "percent" else None,
                            req.reference if req and req.kind == "reference" else None,
                            req.value if req and req.kind == "absolute" else None))
    ik = f"ask_{key}"
    with st.container(key=f"ask_box_{key}"):
        st.chat_input("Ask a question about this case", key=ik, max_chars=asst.MAX_CHARS, on_submit=_submitted, args=(key, ik))
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key=f"as_foot_{key}"):
        show_html("<div class='subtle' style='white-space:nowrap'>Live AI answers are off in this workspace.</div>")
        if conv.turns:
            st.button("Clear conversation", key=f"clr_{key}", on_click=_clear, args=(key,), icon=":material/delete_sweep:",
                      type="tertiary")


def _answer(a: asst.Answer, *, repeat: bool = False) -> None:
    """One answer card. A next step already shown earlier in the conversation is referenced, not repeated."""
    parts = [f"<div class='msg-a'><div class='src'>{esc(KIND_LABELS.get(a.kind, a.source))}</div><div class='direct'>{esc(a.direct)}</div>"]
    if a.evidence:
        parts.append("<div class='lbl'>Evidence</div><ul>")
        for r in a.evidence:
            meta = " · ".join(x for x in (r.period, r.scope) if x)
            tip = f" title='Evidence {esc(r.evidence_id)}'" if r.evidence_id else ""
            parts.append(f"<li{tip}><b>{esc(r.label)}</b>: {esc(r.value)} <span class='subtle'>{esc(meta)}</span></li>")
        parts.append("</ul>")
    if a.uncertainty:
        parts.append("<div class='lbl'>What is not known</div><ul>" + "".join(f"<li>{esc(u)}</li>" for u in a.uncertainty) + "</ul>")
    if a.next_action and repeat:
        parts.append("<div class='lbl'>Next step</div><div class='subtle'>Same as the next step above.</div>")
    elif a.next_action:
        parts.append(f"<div class='lbl'>Next step</div><div>{esc(a.next_action)}</div>")
    parts.append("</div>")
    show_html("".join(parts))
