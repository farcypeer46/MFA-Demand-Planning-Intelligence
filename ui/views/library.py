"""Investigation Library: recorded investigations on FreshRetailNet, kept apart from the M5 planning workspace.

Who: planner, stakeholder or reviewer exploring how an investigation reads. Sees first: one searchable registry of the
recorded investigations (one row per investigator run). Next action: select a record to read it, then open the investigation. No planning status, approvals or pilot ratios here; evaluation results live in About & Methodology.

Two sources, never mixed: the recorded investigation cases of the planning data source, and the recorded AI
demonstrations of the frozen Phase 3 package (chosen as examples; the pilot as a whole did not pass)."""

from __future__ import annotations

from typing import Any

import streamlit as st
from adapters import demo_package
from adapters.contract import FRN_NOTICE
from components import copilot_panel, panels, shell
from components.html import class_tag, esc, notice, show_html
from services import case as cs
from services import formatting as fmt
from services import labels as lb
from services import provider, state

from views import replay_panel

KEY_LIB_ORDER = "library_order"


def theme(inv: Any) -> str:
    """The signal group of a case, for grouping only, from what the shown investigation recorded (never from the outcome).

    Groups name the recorded signal, never a cause: a finding label such as "availability deterioration" is a measured
    change in out-of-stock share, not an established reason for the deviation. "Conflicting evidence" needs a recorded
    conflict: the backend ``conflicts`` field, or the demonstration package's own description of the case. The UI does not
    decide that two findings conflict; co-occurring promotion and availability signals are grouped descriptively instead."""
    if inv is None:
        return "Recorded case"
    if inv.source_type == "recorded_fallback":
        return "AI recommendation withheld"
    title = str(inv.ext.get("demo_title") or "").lower()
    if inv.ext.get("conflicts") or "different ways" in title or "conflict" in title:
        return "Conflicting evidence recorded"
    names = [f.label.lower() for f in inv.findings]
    promo = any("promot" in n for n in names)
    supply = any(("availability deterioration" in n) or ("censor" in n) or ("stockout" in n) for n in names)
    if promo and supply:
        return "Promotion and availability signals"
    lead = names[0] if names else ""
    if "local" in lead:
        return "Movement at one store only"
    if "widespread" in lead:
        return "Movement shared by comparable stores"
    if "availab" in lead or "stockout" in lead or "censor" in lead:
        return "Availability signal recorded"
    if "promot" in lead:
        return "Promotion signal recorded"
    return "Sales deviation"


def outcome(inv: Any) -> str:
    """The investigation's own outcome in one line: its recommended next step, and whether it established a cause."""
    if inv is None:
        return "Not investigated"
    label = inv.recommendation.label or "No next step recorded"
    label = label[:1].upper() + label[1:]
    if inv.recommendation.evidence_sufficient is False:
        return f"{lb.CAUSE_NOT_ESTABLISHED} · next step: {label[:1].lower() + label[1:]}"
    return f"Next step: {label[:1].lower() + label[1:]}"


def _status(inv: Any) -> str:
    """The automated evidence-check status of the shown investigation (the outcome line carries the conclusion)."""
    if inv is None:
        return "Not investigated"
    if inv.source_type == "recorded_fallback":
        return f"Checks: AI {lb.CHECK_WITHHELD.lower()} · rule-based result shown"
    if inv.source_type == "recorded_ai":
        return f"Checks: {lb.CHECK_PASSED.lower()}" if cs.currently_accepted(inv) else "Checks: no current result · treat as unverified"
    return "Checks: rule-based result · evidence references re-checked"


OUTCOME_COLORS = {"Next step supported": "#DCEBE5", "Inconclusive": "#ECEFF1", "Conflicting evidence": "#F7E7C6",
                  "Recommendation withheld": "#F7E7C6", "Unresolved": "#F7E7C6"}
CHECK_COLORS = {"Evidence checks passed": "#DCEBE5", "Rule-based": "#ECEFF1", "Rule-based fallback": "#F7E7C6",
                "No current check": "#F6DADA"}
VERIFICATION_HELP = ("Automated checks confirm that every cited figure exists in the data and matches it. They do not confirm "
                     "that an explanation is correct. Rule-based fallback (2.5): verifier 2.5 withholds the recorded AI answer now, so the "
                     "rule-based result is shown.")


def _direction(dev: float | None) -> str:
    return "increase" if (dev or 0) > 0 else "decline"


def signal_heading(inv: Any, dev: float | None) -> str:
    """A short heading for what the record observed, in terms the record itself supports (never a cause)."""
    if inv is None:
        return f"Sales {_direction(dev)}"
    if inv.source_type == "recorded_fallback":
        return "Recommendation withheld"
    group = theme(inv)
    names = [f.label.lower() for f in inv.findings]
    if group == "Conflicting evidence recorded":
        return "Conflicting availability signals" if any("availab" in n for n in names) else "Conflicting signals"
    title = str(inv.ext.get("demo_title") or "").lower()
    if "discount" in title and (dev or 0) < 0:
        return "Sales decline following discount reduction"
    return {
        "Movement at one store only": f"Store-level sales {_direction(dev)}",
        "Movement shared by comparable stores": f"Sales {_direction(dev)} shared by comparable stores",
        "Availability signal recorded": f"Sales {_direction(dev)} with an availability signal",
        "Promotion signal recorded": f"Sales {_direction(dev)} with a promotion signal",
        "Promotion and availability signals": "Promotion and availability signals",
    }.get(group, f"Sales {_direction(dev)}")


def outcome_word(inv: Any) -> str:
    """The investigation's outcome as one word group: withheld, conflicting, inconclusive or a supported next step."""
    if inv is None:
        return "Inconclusive"
    if inv.source_type == "recorded_fallback":
        return "Recommendation withheld"
    if isinstance(inv.ext.get("card_consistency"), dict) and inv.ext["card_consistency"].get("unresolved"):  # contract 1.2
        return "Unresolved"
    if theme(inv) == "Conflicting evidence recorded":
        return "Conflicting evidence"
    return "Inconclusive" if inv.recommendation.evidence_sufficient is False else "Next step supported"


# The two recorded AI investigators, named so that two runs on one case read as two different records.
INVESTIGATOR_NAMES = {"D": "Tool-using AI investigator", "C": "Fixed-evidence AI investigator"}


def investigator(arm: str | None) -> str:
    return INVESTIGATOR_NAMES.get(arm or "") or (lb.arm(arm) if arm else "Not investigated")


def _sentence(text: str) -> str:
    """First letter upper case, the rest as written (str.capitalize would turn "AI" into "Ai")."""
    return text[:1].upper() + text[1:]


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:] if text[1:2].islower() else text


def _checks(result: object, version: object) -> str:
    """A recorded check result with its verifier version, as the package states them."""
    words = lb.check_word(str(result)) if result else "Not re-checked"
    return words + (f" · checks {version}" if version else "")


def check_word(inv: Any) -> str:
    """The automated evidence-check status of the record (verification, not correctness). A withheld recorded answer
    names the verifier version that withholds it now, so a result from recording time is never read as the current one."""
    if inv is None:
        return "No current check"
    if inv.source_type == "recorded_fallback":
        now, ver = inv.ext.get("current_verification"), inv.ext.get("current_verifier_version")
        return f"Rule-based fallback ({ver})" if str(now) == "rejected" and ver else "Rule-based fallback"
    if inv.source_type == "recorded_ai":
        return "Evidence checks passed" if cs.currently_accepted(inv) else "No current check"
    return "Rule-based"


LIB_ROW_HEIGHT = 66  # Streamlit wraps cell text only above 4rem (64 px): two lines per row


def _records(prov: Any) -> list[dict[str, Any]]:
    """One record per recorded investigator run: the demonstration runs (AI and its withheld counterpart are kept apart),
    then the planning source's recorded cases with the investigator shown by default."""
    out: list[dict[str, Any]] = []
    for c in (prov.demo_cases() if hasattr(prov, "demo_cases") else []):
        for arm in ("D", "C"):
            inv = c.investigations.get(arm)
            if inv is None:
                continue
            title = str(inv.ext.get("demo_title") or c.title)
            if title.upper().startswith("REJECTED"):  # "REJECTED: ..." or "REJECTED by verifier 2.5 (...)"
                rest = title[len("REJECTED"):]
                title = "AI recommendation withheld" + (": " + rest[1:].strip() if rest.startswith(":") else " " + rest.strip())
            out.append({"key": f"{c.exception.exception_id}_{arm}", "e": c.exception, "inv": inv, "arm": arm,
                        "title": title[:1].upper() + title[1:], "source": "Recorded AI demonstration"})
    exc = sorted(prov.exceptions("FRN"), key=lambda e: (e.priority is None, e.priority or 0)) if "FRN" in prov.datasets() else []
    for e in exc:
        invs = prov.investigations_for(e.exception_id)
        arm = cs.default_arm(invs) if invs else None
        inv = invs.get(arm) if arm else None
        out.append({"key": e.exception_id, "e": e, "inv": inv, "arm": arm, "title": e.scenario or "",
                    "source": "Recorded investigation case"})
    for r in out:
        e, inv = r["e"], r["inv"]
        r["signal"] = signal_heading(inv, e.deviation_pct)
        r["title"] = r["title"] or r["signal"]
        r["outcome"], r["check"] = outcome_word(inv), check_word(inv)
        r["who"] = investigator(r["arm"])
        r["next"] = (inv.recommendation.label[:1].upper() + inv.recommendation.label[1:]) if inv and inv.recommendation.label else "Not recorded"
        r["search"] = " ".join([e.exception_id, e.product_id, e.location_id, r["signal"], r["title"], r["who"], r["check"]]).lower()
    return out


def _detail(r: dict[str, Any]) -> None:
    e, inv = r["e"], r["inv"]
    with st.container(key="detail_lib"):
        left, right = st.columns([1.6, 1], gap="medium")
        with left:
            show_html(f"<div class='cc-k'>{esc(r['source'])} · {esc(fmt.product(e.product_id))} · {esc(fmt.location(e.location_id))} · "
                      f"{esc(fmt.period(e.period))}</div><div class='panel-t lib-title'>{esc(r['title'])}</div>")
            if inv is not None and inv.findings:
                show_html("<div class='lbl-s'>Findings</div><div class='lib-f'>" + "".join(
                    f"<div>{class_tag(f.assessment)} {esc(lb.finding(f.label))}</div>" for f in inv.findings[:6]) + "</div>")
            if inv is not None and inv.alternatives:
                show_html("<div class='lbl-s'>Alternative explanations recorded</div><ul class='lib-l'>"
                          + "".join(f"<li>{esc(a.text)}</li>" for a in inv.alternatives[:4]) + "</ul>")
            if inv is not None and inv.missing_information:
                show_html("<div class='lbl-s'>Information still missing</div><ul class='lib-l'>"
                          + "".join(f"<li>{esc(m)}</li>" for m in inv.missing_information[:4]) + "</ul>")
        with right:
            replay = f"{len(inv.tool_trace)} recorded steps" if inv is not None and inv.tool_trace else "Not recorded"
            x = inv.ext if inv is not None else {}
            history = ""
            if inv is not None and inv.source_type in ("recorded_ai", "recorded_fallback") and x.get("current_verifier_version"):
                fails = [_lower_first(replay_panel.failure_words(str(f).split(":", 1)[0])) for f in (x.get("verification_failures") or [])]
                history = (f"<span>Checks now</span><b>{esc(_checks(x.get('current_verification'), x.get('current_verifier_version')))}"
                           + (f" · failed: {esc(', '.join(fails))}" if fails and inv.source_type == "recorded_fallback" else "") + "</b>"
                           f"<span>Checks when recorded</span><b>{esc(_checks(x.get('original_verification') or inv.verification_status, x.get('original_verifier_version')))}</b>")
            show_html("<div class='dl'>"
                      f"<span>Investigator</span><b>{esc(r['who'])}</b>"
                      f"<span>Produced by</span><b>{esc(lb.source_type(inv.source_type) if inv else 'Not recorded')}</b>"
                      f"<span>Outcome</span><b>{esc(r['outcome'])}</b>"
                      f"<span class='lt has-tip term' tabindex='0' title=\"{esc(VERIFICATION_HELP)}\">Verification</span>"
                      f"<b>{esc(_sentence(_status(inv).removeprefix('Checks: ')))}</b>" + history +
                      f"<span>Planner next step</span><b>{esc(r['next'])}</b>"
                      f"<span>Replay</span><b>{esc(replay)}</b></div>")
            if st.button("Open investigation", key=f"libopen_{r['key']}", type="primary", icon=":material/arrow_forward:",
                         icon_position="right", help=f"Opens this case showing: {r['who']}", disabled=r["arm"] is None):
                st.session_state["inv_back"] = "library"
                state.open_investigation(e.exception_id, "FRN", r["arm"])


def _note(prov: Any) -> str:
    pilot = demo_package.pilot_scores()
    if not (hasattr(prov, "demo_cases") and prov.demo_cases()):
        return ""
    if pilot is not None:
        per_arm = max((x.attempts for x in pilot.arms.values()), default=0)
        verdict = "met" if pilot.passed else "did not meet"
        return (f"Recorded AI demonstrations were chosen for illustration from a {per_arm}-case development pilot that, as a whole, "
                f"{verdict} its criteria. Full results with denominators are under About &amp; Methodology.")
    return "Recorded AI demonstrations were chosen for illustration from a development pilot; they are not evidence of overall performance."


def render() -> None:
    res = provider.current()
    prov = res.provider
    shell.page_header("library", "Investigation Library", [("Data", "FreshRetailNet benchmark")],
                      "Recorded investigations using sales, availability and promotion evidence.", copilot_key="library")
    with copilot_panel.workspace(dataset="FRN" if "FRN" in prov.datasets() else None, key="workspace"):
        _body(prov)


def _body(prov: Any) -> None:
    import pandas as pd

    notice(esc(FRN_NOTICE), "info")
    recs = _records(prov)
    st.session_state[KEY_LIB_ORDER] = list(dict.fromkeys(r["e"].exception_id for r in recs))
    if not recs:
        panels.empty_state("No recorded investigations in this data source.",
                           provider.demo_status() or "The recorded demonstration package is not present.")
        return
    f = st.columns([2.2, 1.2, 1.2, 1.2], gap="small", vertical_alignment="bottom")
    with f[0]:
        q = st.text_input("Search", key="lib_q", placeholder="Product, store or signal", persist_state="session", max_chars=80)
    with f[1]:
        oc = st.multiselect("Outcome", sorted({r["outcome"] for r in recs}), key="lib_out", placeholder="All", persist_state="session")
    with f[2]:
        ck = st.multiselect("Verification", sorted({r["check"] for r in recs}), key="lib_chk", placeholder="All",
                            persist_state="session", help=VERIFICATION_HELP)
    with f[3]:
        who = st.multiselect("Investigator", sorted({r["who"] for r in recs}), key="lib_who", placeholder="All", persist_state="session")
    term = (q or "").strip().lower()
    view = [r for r in recs if (not term or term in r["search"]) and (not oc or r["outcome"] in oc)
            and (not ck or r["check"] in ck) and (not who or r["who"] in who)]
    show_html(f"<div class='subtle'>Showing {len(view)} of {len(recs)} recorded investigations · one row per investigator run · "
              "select a row to read it</div>")
    if not view:
        panels.empty_state("No recorded investigation matches these filters.")
        return
    df = pd.DataFrame([{
        "Product": fmt.product(r["e"].product_id), "Store": fmt.location(r["e"].location_id), "Period": fmt.period(r["e"].period),
        "Investigator": r["who"], "Observed signal": r["signal"], "Outcome": [r["outcome"]], "Verification": [r["check"]], "Next action": r["next"],
    } for r in view])
    check_colors = {**CHECK_COLORS, **{r["check"]: CHECK_COLORS["Rule-based fallback"] for r in view
                                       if r["check"].startswith("Rule-based fallback")}}
    key = f"lib_table_{abs(hash((term, tuple(oc), tuple(ck), tuple(who))))}"
    picked = ((st.session_state.get(key) or {}).get("selection") or {}).get("rows") or []
    # Fits 1280 px without horizontal scrolling: long text wraps onto a second line (taller rows) instead of being cut.
    st.dataframe(df, hide_index=True, width="stretch", on_select="rerun", row_height=LIB_ROW_HEIGHT,
                 selection_mode="single-row-required", key=key, column_config={
                     "Product": st.column_config.TextColumn(width=76),
                     "Store": st.column_config.TextColumn(width=62),
                     "Period": st.column_config.TextColumn("Period", width=88, help="Investigation period"),
                     "Investigator": st.column_config.TextColumn(width=108, help="Who produced the recorded investigation"),
                     "Observed signal": st.column_config.TextColumn(width=148),
                     "Outcome": panels.badge_column("Outcome", [r["outcome"] for r in view], OUTCOME_COLORS,
                                                    "Investigation outcome", width=170),
                     "Verification": panels.badge_column("Verification", [r["check"] for r in view], check_colors, VERIFICATION_HELP,
                                                         width=176),
                     "Next action": st.column_config.TextColumn(width=140),
                 })
    _detail(view[picked[0]] if picked and picked[0] < len(view) else view[0])
    if note := _note(prov):
        show_html(f"<div class='subtle'>{note}</div>")
