"""Replay of a recorded investigation in five stages: evidence retrieval, evaluation of demand signals, recommendation,
automated evidence checks, and the final outcome (or the rule-based fallback).

Nothing is re-run and no AI call is made: every stage shows what was recorded. Model reasoning was not recorded, so it is
never shown or reconstructed. Only tool actions, evidence, the recorded rationale (when one exists) and check results are."""

from __future__ import annotations

from typing import Any

import streamlit as st
from components.html import class_tag, esc, notice, show_html
from services import case as cs
from services import formatting as fmt
from services import labels as lb
from services import provider, state
from services.assistant import _TOOL_WORDS
from services.case import CaseContext

STAGES = ("Evidence retrieval", "Evaluation of demand signals", "Recommendation", "Automated evidence checks", "Final outcome")
FAILURE_WORDS = {
    "metric_incompatible_with_finding": "cited evidence of the wrong kind for a finding",
    "fabricated_evidence_id": "cited an evidence identifier that does not exist",
    "abstention_inconsistent": "said the cause was not established while still drawing a conclusion",
    "causal_assertion_in_free_text": "stated a cause in free text",
    "action_incompatible_with_findings": "recommended an action its own findings do not support",
}


def _key(ctx: CaseContext) -> str:
    return f"{ctx.exception_id}|{ctx.arm}"


def _set(k: str, v: int) -> None:
    st.session_state.setdefault(state.KEY_REPLAY, {})[k] = v


def failure_words(f: str) -> str:
    """A recorded check failure in plain words, with its recorded detail."""
    code, _, detail = f.partition(":")
    words = FAILURE_WORDS.get(code.strip(), fmt.humanize(code.strip()))
    return f"{words} ({detail.strip().replace('_', ' ')})" if detail.strip() else words


def render(ctx: CaseContext) -> None:
    k = _key(ctx)
    det = ctx.investigation.source_type == "deterministic"
    cur = int(st.session_state.get(state.KEY_REPLAY, {}).get(k, 0))
    _indicator(ctx)
    if cur == 0:
        st.button("Replay rule-based investigation" if det else "Replay AI investigation", key=f"rp_go_{k}", on_click=_set, args=(k, 1),
                  icon=":material/play_arrow:", type="primary", width="stretch")
        show_html("<div class='subtle'>Steps through the recorded investigation in five stages: "
                  + esc(", ".join(s.lower() for s in STAGES)) + ". Nothing is re-run.</div>")
        return
    b = st.columns([1, 1, 1.3], gap="small")
    b[0].button("Restart", key=f"rp_r_{k}", on_click=_set, args=(k, 1), icon=":material/replay:", width="stretch")
    b[1].button("Back", key=f"rp_p_{k}", on_click=_set, args=(k, max(1, cur - 1)), disabled=cur <= 1,
                icon=":material/chevron_left:", width="stretch")
    b[2].button("Next stage", key=f"rp_n_{k}", on_click=_set, args=(k, min(len(STAGES), cur + 1)), disabled=cur >= len(STAGES),
                icon=":material/chevron_right:", icon_position="right", type="primary", width="stretch")
    dots = "".join(f"<div class='step {'cur' if i == cur else 'future' if i > cur else ''}'><div class='n'>{i}</div>"
                   f"<div><b>{esc(s)}</b></div></div>" for i, s in enumerate(STAGES, start=1))
    show_html(f"<div class='card' style='padding:4px 12px;margin:6px 0'>{dots}</div>")
    show_html(f"<div class='q-th' style='margin:6px 0 4px 2px'>Stage {cur} of {len(STAGES)} · {esc(STAGES[cur - 1])}</div>")
    (_retrieval, _signals, _recommendation, _checks, _final)[cur - 1](ctx)


def _indicator(ctx: CaseContext) -> None:
    inv = ctx.investigation
    if inv.source_type == "deterministic":
        show_html(f"<div class='as-head'>{esc(lb.arm(inv.arm))}</div><div class='as-sub'>Fixed checks run in a set order on the "
                  "recorded evidence. No AI model is involved.</div>")
        return
    meta = [x for x in (inv.model, f"prompt {inv.prompt_version}" if inv.prompt_version else None,
                        f"recorded cost {fmt.usd_small(inv.cost_usd)}" if inv.cost_usd else None,
                        f"recorded duration {fmt.seconds(inv.latency_s)}" if inv.latency_s else None) if x]
    show_html(f"<div class='ph-row' style='margin:0 0 4px 0'><span class='ov-chip syn'>{esc(lb.RECORDED_RUN)}</span>"
              f"<span class='ov-chip'>{esc(lb.arm(inv.arm))}</span></div>"
              f"<div class='as-sub'>A replay of a run recorded during development{(' · ' + esc(' · '.join(meta))) if meta else ''}. "
              "No AI call is made now. The model's internal reasoning was not recorded, so only its tool actions, the evidence, its "
              "recorded rationale and the check results are shown.</div>")


def _retrieval(ctx: CaseContext) -> None:
    inv = ctx.investigation
    steps = [s for s in inv.tool_trace if s.tool != "submit_investigation"]
    if inv.source_type == "deterministic":
        show_html("<div class='subtle'>The rules read the recorded measurements for this product and location (sales, forecasts, "
                  f"availability, promotions and comparable locations, where recorded): {len(ctx.measures)} measures.</div>")
        return
    if not steps:
        show_html("<div class='subtle'>This investigator received a predefined evidence package and made no retrieval requests "
                  f"({len(ctx.measures)} measures).</div>")
        return
    rows = []
    for i, s in enumerate(steps, start=1):
        meta = [f"{s.records} evidence records" if s.records is not None else
                f"{len(s.evidence_ids)} evidence records" if s.evidence_ids else ""]
        if s.status and s.status not in ("ok", "success"):
            meta.append(fmt.humanize(s.status))
        rows.append(f"<div class='step'><div class='n'>{i}</div><div><b>{esc(_TOOL_WORDS.get(s.tool, fmt.humanize(s.tool)))}</b>"
                    f"<div class='subtle'>{esc(' · '.join(m for m in meta if m))}</div></div></div>")
    show_html(f"<div class='subtle'>The AI investigator chose {len(steps)} read-only evidence requests:</div>"
              f"<div class='card' style='padding:4px 12px'>{''.join(rows)}</div>")
    _evidence_of_steps(ctx, steps)


def _evidence_of_steps(ctx: CaseContext, steps: list[Any]) -> None:
    prov = provider.current_provider()
    ids = [e for s in steps for e in s.evidence_ids]
    if not ids or prov is None or not hasattr(prov, "catalogue"):
        return
    cat = prov.catalogue(ctx.exception_id)
    with st.expander("Evidence returned by these requests"):
        for eid in ids[:20]:
            it = cat.item_for_id(eid)
            if it is not None:
                show_html(f"<div class='subtle'><b>{esc(fmt.metric_label(it.metric))}</b>: "
                          f"{esc((it.value_text or 'not available').replace('-', '−'))} · {esc(fmt.period(it.period))}</div>")


def _finding_rows(items: list[tuple[str, str, int, int]]) -> str:
    return "".join(f"<div class='sig'><div>{class_tag(a)} {esc(label)}</div>"
                   f"<div class='x' style='font-size:12.5px'>{n_for} for · {n_against} against</div></div>"
                   for label, a, n_for, n_against in items)


def _signals(ctx: CaseContext) -> None:
    inv = ctx.investigation
    rej = inv.rejected_submission if inv.source_type == "recorded_fallback" else None
    if rej is not None:
        show_html("<div class='subtle'>What the AI investigator concluded (withheld; shown for the record):</div>")
        body = _finding_rows([(fmt.humanize(f.finding).capitalize(), f.assessment, len(f.supporting_ids), len(f.contradicting_ids))
                              for f in rej.findings])
        show_html(f"<div class='card' style='padding:6px 12px'>{body or '<div class=subtle>No finding recorded.</div>'}</div>")
        show_html("<div class='subtle' style='margin-top:6px'>The rule-based investigation, shown instead, found:</div>")
    if not inv.findings:
        show_html("<div class='subtle'>No finding was recorded.</div>")
        return
    body = _finding_rows([(lb.finding(f.label).capitalize(), f.assessment, len(f.supporting), len(f.contradicting)) for f in inv.findings])
    show_html(f"<div class='card' style='padding:6px 12px'>{body}</div>")
    show_html("<div class='subtle'>Each signal is labelled as an observed pattern, a plausible explanation or an unconfirmed "
              "hypothesis. None is a proven cause.</div>")


def _recommendation(ctx: CaseContext) -> None:
    inv = ctx.investigation
    if inv.source_type == "recorded_fallback":
        hist = inv.ext.get("historical_recommendation")
        show_html(f"<div class='reco'><div class='l'>AI recommendation as recorded</div><div class='v'>{esc(str(hist or 'not recorded'))}"
                  "</div><div class='e'>Shown for the record only. The next stage checks it.</div></div>")
        rat = inv.rejected_submission.rationale if inv.rejected_submission else None
    else:
        r = inv.recommendation
        show_html(f"<div class='reco'><div class='l'>Recommended action</div><div class='v'>{esc(r.label)}</div>"
                  + (f"<div class='e'><b>Would change if:</b> {esc(r.changes_if)}</div>" if r.changes_if else "") + "</div>")
        rat = (inv.submission.rationale if inv.submission else None) or inv.rationale
    if rat:
        show_html(f"<div class='q-th' style='margin:6px 0 2px 2px'>Recorded business rationale</div><div class='subtle'>{esc(rat)}</div>")
    elif inv.source_type == "deterministic":
        show_html("<div class='subtle'>The action comes from the rule table for the findings above; rules write no rationale.</div>")
    else:
        show_html("<div class='subtle'>No written rationale was recorded for this run.</div>")


def _checks(ctx: CaseContext) -> None:
    inv = ctx.investigation
    x = inv.ext
    if inv.source_type == "deterministic":
        show_html("<div class='subtle'>Rule-based result: every evidence reference on the card was re-checked against the recorded "
                  "evidence.</div>")
        return
    cur = x.get("current_verification")
    rows = [("When recorded", lb.check_word(str(x.get("original_verification") or inv.verification_status or "")),
             x.get("original_verifier_version")),
            ("Now", lb.check_word(str(cur)) if cur else "Not re-checked", x.get("current_verifier_version"))]
    body = "".join(f"<div class='sig'><div>{esc(a)}</div><div class='x'>{esc(b)}</div>"
                   f"<div class='p'>{esc('checks ' + str(v) if v else '')}</div></div>" for a, b, v in rows)
    show_html(f"<div class='card' style='padding:6px 12px'>{body}</div>")
    raw = x.get("verification_failures")
    fails = [str(f) for f in raw] if isinstance(raw, list) and raw else [str(f) for f in inv.verification_failures]
    if fails:
        show_html("<div class='q-th' style='margin:6px 0 2px 2px'>Failed check</div>"
                  + "".join(f"<div class='subtle'>• {esc(failure_words(f))}</div>" for f in fails))
    show_html("<div class='subtle' style='margin-top:6px'>The checks confirm that the answer is well-formed, cites evidence that "
              "exists, uses the right kind of evidence for each finding and recommends an action its findings support. They do not "
              "show that the recommendation is right.</div>")


def _final(ctx: CaseContext) -> None:
    inv = ctx.investigation
    if inv.source_type == "recorded_fallback":
        notice(f"<b>{esc(lb.CHECK_WITHHELD)}.</b> The AI answer did not pass the automated evidence checks, so it is not shown as a "
               f"recommendation. The planner sees the rule-based result instead: <b>{esc(inv.recommendation.label)}</b>. This is how "
               "recommendations are governed; it does not mean that every error is caught.", "bad")
    elif inv.source_type == "recorded_ai" and cs.currently_accepted(inv):
        notice(f"<b>{esc(lb.CHECK_PASSED)}.</b> Recommendation shown to the planner: <b>{esc(inv.recommendation.label)}</b>. "
               "The planner decides; nothing changes a forecast.", "ok")
    elif inv.source_type == "recorded_ai":
        notice(f"<b>No current check result.</b> Recorded recommendation: {esc(inv.recommendation.label)}. Treat it as unverified.", "warn")
    else:
        notice(f"<b>Rule-based result:</b> {esc(inv.recommendation.label)}. The planner decides; nothing changes a forecast.", "ok")
    with st.expander("Technical details of the recorded steps"):
        tech = [{"Step": s.round if s.round is not None else i, "Tool": s.tool, "Status": s.status or "—",
                 "Recorded at (UTC)": s.ts_utc or "not recorded", "Records": s.records if s.records is not None else len(s.evidence_ids)}
                for i, s in enumerate(inv.tool_trace, start=1)]
        if tech:
            st.dataframe(tech, hide_index=True, width="stretch")
        else:
            st.caption("No tool steps were recorded for this investigation.")
