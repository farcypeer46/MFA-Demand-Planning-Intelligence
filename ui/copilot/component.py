"""Planning Copilot panel for the MFA Streamlit workspace.

Integration (Session 1): one call inside any page, for example the AI Investigation side column:

    from copilot.component import render_copilot
    render_copilot(dataset=ctx.dataset, product_id=ctx.product_id, location_id=ctx.location_id,
                   investigation_id=ctx.investigation.investigation_id, key="inv")

With no arguments it uses the workspace's active data source and lets the planner pick a dataset.
It reads the data the page already loaded (services.provider), keeps the conversation in st.session_state only,
and calls the AI model server-side only when MFA_COPILOT_LIVE=1 and a key is configured.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pandas as pd
import streamlit as st
from components import html
from components.html import badge, esc, show_html

from copilot.config import CopilotConfig
from copilot.data import DataContext
from copilot.engine import Copilot
from copilot.providers.anthropic_provider import AnthropicProvider
from copilot.schemas import CopilotResponse
from copilot.state import Session

SOURCE_LABEL = {
    "live_ai_verified": ("Live AI explanation · checked against the data", "ok"),
    "live_ai_withheld": ("AI explanation withheld · verified figures shown", "warn"),
    "deterministic": ("Calculated from the planning data", "neutral"),
    "offline_fallback": ("Offline answer · calculated from the planning data", "info"),
    "recorded_ai": ("From a recorded AI investigation", "info"),
}
KIND_LABEL = {
    "clarify": ("Needs clarification", "info"),
    "unsupported": ("Not supported", "warn"),
    "not_found": ("Not in the loaded data", "warn"),
    "scenario": ("Scenario calculation · session only", "syn"),
    "help": ("What I can do", "neutral"),
    "reset": ("Conversation cleared", "neutral"),
}
CHECK_LABEL = {
    "evidence_references_exist": "Every cited figure exists in the data",
    "observations_cite_evidence": "Every observation cites its evidence",
    "numbers_match_evidence": "Every number matches a verified figure",
    "entity_scope": "Only the selected product and location are discussed",
    "dataset_isolation": "No other dataset is mixed in",
    "direction_consistency": "Above/below statements match the data",
    "no_unsupported_business_claims": "No inventory, profit or lost-revenue claims",
    "no_confirmed_cause_claims": "No cause stated as confirmed",
    "recommendation_compatible": "No change recommended on insufficient evidence",
    "figures_in_context": "Figures are not placed where a date belongs",
    "figures_bound_to_metric": "Each figure matches its measure, product, location and period",
}
DATASET_NAMES = {"M5": "M5 planning", "FRN": "FreshRetailNet benchmark", "SYNTHETIC_APPROVALS": "Synthetic approval demo"}
CSS = """<style>
.cp-head{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}
.cp-ctx{font-size:12px;color:var(--ink2);margin:2px 0 6px 0}
.cp-ctx b{color:var(--ink)}
.cp-note{font-size:12.5px;color:var(--ink2);margin-top:6px}
.cp-scn{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;margin:6px 0}
.cp-scn div{border:1px solid var(--line);border-radius:8px;padding:6px 8px;background:var(--bg)}
.cp-scn .k{font-size:10.5px;color:var(--ink2);text-transform:uppercase;letter-spacing:.04em}
.cp-scn .v{font-size:14px;font-weight:600}
[class*="st-key-cp_sug_"] button, [class*="st-key-cp_nqs_"] button{height:auto;min-height:34px;padding-top:6px;padding-bottom:6px;justify-content:flex-start;text-align:left}
[class*="st-key-cp_sug_"] button p, [class*="st-key-cp_nqs_"] button p,
[class*="st-key-cp_sug_"] button div, [class*="st-key-cp_nqs_"] button div{white-space:normal !important;overflow:visible !important;text-overflow:clip !important;text-align:left;line-height:1.35}
[class*="st-key-cp_nqs_"] button{min-height:28px;padding-left:0;color:var(--accent,#286858)}
.cp-lbl{font-size:11px;font-weight:600;color:var(--ink2);text-transform:uppercase;letter-spacing:.05em;margin:6px 0 2px 0}
[class*="st-key-cp_foot_"]{margin-top:-4px}
[class*="st-key-cp_sug_"]{gap:6px !important}
[class*="st-key-cp_sug_"] button > div, [class*="st-key-cp_nqs_"] button > div{justify-content:flex-start;width:100%}
[class*="st-key-cp_sug_"] button p{font-weight:500}
</style>"""


def _label_fn(dc: DataContext) -> Callable[[str], str]:
    """Display wording for the loaded planning data: a SYNTHETIC planning export never reads as M5 observations."""
    if getattr(dc.provider, "synthetic", False) is True:
        from services.labels import synthetic_relabel

        return synthetic_relabel
    return lambda t: t


def _state(key: str) -> tuple[Session, dict[str, Any]]:
    store = st.session_state.setdefault("_copilot", {})
    if key not in store:
        store[key] = {"session": Session(), "pending_retry": None}
    return store[key]["session"], store[key]


def _provider(cfg: CopilotConfig) -> AnthropicProvider | None:
    if not cfg.live_enabled:
        return None
    prov = st.session_state.setdefault("_copilot_provider", {})
    if cfg.model not in prov:
        prov[cfg.model] = AnthropicProvider(cfg)
    return prov[cfg.model]


def _data(data: DataContext | None) -> DataContext | None:
    if data is not None:
        return data
    from services import provider as src

    res = src.current() or src.active()
    if res is None or res.provider is None:
        return None
    return DataContext(res.provider, res.supplement, res.source.label if res.source else "")


def suggested(session: Session, data: DataContext) -> list[str]:
    if session.dataset == "SYNTHETIC_APPROVALS":
        return ["Which approvals are pending?", "What requires manager review?"]
    if session.product_id:  # concise wording; each routes to the same question type as the longer form
        recorded = bool(session.investigation_id or (session.exception_id and data.investigations(session.exception_id)))
        return ["Why was this product flagged?", *(["What evidence supports this?"] if recorded else []),
                "Has the forecast changed?", "What information is missing?", "Simulate a 10% increase."]
    return ["How many products require attention?", "Show me the top 10 exceptions", "Which region has the most listed exceptions?",
            "How accurate is our forecast?"]


def render_copilot(data: DataContext | None = None, *, dataset: str | None = None, product_id: str | None = None,
                   location_id: str | None = None, investigation_id: str | None = None, key: str = "copilot",
                   allow_dataset_choice: bool | None = None) -> None:
    show_html(CSS)
    dc = _data(data)
    if dc is None:
        show_html("<div class='notice warn'>The Copilot needs a loaded data source. Choose one under Help.</div>")
        return
    cfg = CopilotConfig.from_env()
    session, slot = _state(key)
    cp = Copilot(dc, session, _provider(cfg), cfg)
    rl = _label_fn(dc)

    # Context from the host page (or the planner's choice when the host gives none)
    choose = allow_dataset_choice if allow_dataset_choice is not None else dataset is None
    if choose:
        opts = list(dc.datasets())
        cur = session.dataset if session.dataset in opts else (opts[0] if opts else None)
        pick = st.selectbox("Dataset", opts, index=opts.index(cur) if cur in opts else 0, format_func=lambda d: rl(DATASET_NAMES.get(d, d)),
                            key=f"cp_ds_{key}", help="Datasets are never combined. Switching clears the conversation's context.")
        if pick != session.dataset:
            session.switch_dataset(pick)
    host_sig = (dataset, product_id, location_id)
    if dataset and slot.get("host_sig") != host_sig:
        cp.set_context(dataset, product_id, location_id, investigation_id)
        slot["host_sig"] = host_sig

    stt = cp.status()
    mode = (badge("Live AI on" + (f" · {cfg.model}" if cfg.model else ""), "ok") if stt["live"]
            else badge("Live AI off · answers calculated by code", "neutral"))
    tip = esc(stt["reason"] or "") if not stt["live"] else ("The AI reads the question and words the answer; every number comes "
                                                             "from the planning data and is checked before it is shown.")
    show_html(f"<div class='cp-head'><div class='as-head'>Planning Copilot</div><div title=\"{tip}\">{mode}</div></div>"
              f"<div class='cp-ctx'>Context: <b>{esc(rl(session.context_label()))}</b></div>")

    # Layout: conversation, then suggestions and the composer, then the footer. The question is answered before the
    # conversation is drawn, so the placeholders keep that order on screen.
    history = st.container(key=f"cp_hist_{key}")
    question: str | None = None
    sug = suggested(session, dc)
    with st.container(key=f"cp_sug_{key}", gap="small"):
        for i, s in enumerate(sug):
            if st.button(s, key=f"cp_s_{key}_{i}", width="stretch", type="secondary"):
                question = s
    typed = st.chat_input("Ask about the plan, an exception or a scenario", key=f"cp_in_{key}", max_chars=500)
    if typed:
        question = typed
    if slot.get("pending_retry"):
        question, slot["pending_retry"] = slot["pending_retry"], None
    if question:
        with history, st.spinner("Reading the question and checking the planning data…"):
            try:
                cp.ask(question)
            except Exception:  # never show a stack trace to a planner
                session.remember(CopilotResponse(question=question, kind="error", source="deterministic",
                                                 direct_answer="Something went wrong while answering. Please try again."))

    with history:  # newest last
        for n, r in enumerate(session.turns):
            _render_turn(r, key, n, slot, last=n == len(session.turns) - 1, rl=rl)

    with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center", key=f"cp_foot_{key}"):
        spend = stt["session_spend_usd"]
        show_html(f"<div class='subtle'>AI cost this conversation: ${spend:.4f}</div>" if session.calls else
                  "<div class='subtle'>Conversation is kept for this session only.</div>")
        if session.turns and st.button("Reset conversation", key=f"cp_clr_{key}", icon=":material/delete_sweep:", type="tertiary",
                                       help="Clear this conversation and its scenarios"):
            session.reset()
            slot["host_sig"] = None
            st.rerun()


def _render_turn(r: CopilotResponse, key: str, n: int, slot: dict[str, Any], last: bool,
                 rl: Callable[[str], str] = lambda t: t) -> None:
    def esc(text: Any) -> str:  # every text of the turn is shown in the loaded data's wording
        return html.esc(rl(text) if isinstance(text, str) else text)

    show_html(f"<div class='msg-q'>{esc(r.question)}</div>")
    label, tone = KIND_LABEL.get(r.kind) or SOURCE_LABEL.get(r.source, ("Answer", "neutral"))
    if r.kind == "error":
        label, tone = "Could not answer", "bad"
    chips = badge(label, tone)
    if r.kind in ("answer",) and r.interpreted_by == "live_ai" and r.source != "live_ai_verified":
        chips += badge("Question read by live AI", "info")
    if r.includes_recorded_ai:
        chips += badge("Includes a recorded AI investigation", "info")
    parts = [f"<div class='msg-a'><div class='src'>{chips}</div><div class='direct'>{esc(r.direct_answer)}</div>"]
    if r.observations:
        parts.append("<div class='lbl'>Key observations</div><ul>" + "".join(f"<li>{esc(o)}</li>" for o in r.observations[:6]) + "</ul>")
    if r.interpretation:
        parts.append(f"<div class='lbl'>What it means</div><div>{esc(r.interpretation)}</div>")
    if r.uncertainty:
        parts.append("<div class='lbl'>Uncertainty</div><ul>" + "".join(f"<li>{esc(u)}</li>" for u in r.uncertainty) + "</ul>")
    if r.missing_information:
        parts.append("<div class='lbl'>Missing information</div><ul>" + "".join(f"<li>{esc(m)}</li>" for m in r.missing_information[:6]) + "</ul>")
    if r.suggested_follow_up:
        parts.append(f"<div class='lbl'>Suggested next step</div><div>{esc(r.suggested_follow_up)}</div>")
    if r.scope_note:
        parts.append(f"<div class='cp-note'>{esc(r.scope_note)}</div>")
    if r.notice:
        parts.append(f"<div class='cp-note'>{esc(r.notice)}</div>")
    parts.append("</div>")
    show_html("".join(parts))
    if r.scenario is not None:
        s = r.scenario
        pct = f"{s.pct_diff:+.1f}%" if s.pct_diff is not None else "n/a"
        show_html(f"<div class='cp-scn'><div><div class='k'>Original</div><div class='v'>{s.baseline:,.2f}</div></div>"
                  f"<div><div class='k'>Scenario</div><div class='v'>{s.updated:,.2f}</div></div>"
                  f"<div><div class='k'>Difference</div><div class='v'>{s.abs_diff:+,.2f}</div></div>"
                  f"<div><div class='k'>Difference %</div><div class='v'>{pct}</div></div></div>"
                  f"<div class='subtle'>{esc(s.product_id)} · {esc(s.location_id)} · week of {esc(s.period)} · steps: {esc(s.adjustment)}</div>"
                  + "<ul class='subtle'>" + "".join(f"<li>{esc(a)}</li>" for a in s.assumptions) + "</ul>")
    if r.table:
        with st.expander(r.table_title or "Table", expanded=last):
            st.dataframe(pd.DataFrame([{k: rl(v) if isinstance(v, str) else v for k, v in row.items()} for row in r.table]),
                         hide_index=True, width="stretch")
    if r.evidence:
        with st.expander(f"Evidence ({len(r.evidence)})", expanded=False):
            rows = "".join(
                f"<li title='{esc('Evidence reference ' + f.evidence_id) if f.evidence_id else ''}'><b>{esc(f.label)}</b>: {esc(f.display)}"
                f" <span class='subtle'>{esc(' · '.join(x for x in (f.period or '', f.scope, f.source) if x))}</span></li>" for f in r.evidence)
            show_html(f"<ul>{rows}</ul>")
    if r.verification is not None:
        v = r.verification
        okn = sum(1 for c in v.checks if c.passed)
        with st.expander(f"How this answer was checked ({okn} of {len(v.checks)} checks passed)", expanded=False):
            show_html("<ul>" + "".join(f"<li>{'✓' if c.passed else '✗'} {esc(CHECK_LABEL.get(c.name, c.name))}</li>" for c in v.checks) + "</ul>")
    if last:
        if r.next_questions:
            with st.container(key=f"cp_nqs_{key}", gap=None):
                show_html("<div class='lbl cp-lbl'>Follow-up questions</div>")
                for i, nq in enumerate(r.next_questions[:3]):
                    if st.button(rl(nq), key=f"cp_nq_{key}_{n}_{i}", type="tertiary", width="stretch"):
                        slot["pending_retry"] = nq
                        st.rerun()
        if (r.source in ("offline_fallback", "live_ai_withheld") or r.kind == "error") and \
                st.button("Retry", key=f"cp_retry_{key}_{n}", icon=":material/refresh:", type="tertiary"):
            slot["pending_retry"] = r.question
            st.rerun()
