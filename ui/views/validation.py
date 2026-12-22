"""Investigation checks: how recorded investigation outputs were checked (shown inside About & Methodology)."""

from __future__ import annotations

import streamlit as st
from components import shell
from components.html import badge, esc, notice, section, show_html, table, title
from services import formatting as fmt
from services import provider

LEVELS = (
    ("A", "Simple rules", "Fixed thresholds on a few measures. No evidence package, no AI."),
    ("B", "Rule-based investigation", "Fixed rules over the full evidence package. The operational default."),
    ("C", "AI investigation with predefined evidence", "The model reads a prepared evidence package and must cite evidence identifiers."),
    ("D", "AI investigation with evidence retrieval", "The model chooses which read-only evidence requests to make. Experimental."),
)
FAILURES = {
    "metric_incompatible_with_finding": "Evidence of the wrong kind for the finding",
    "fabricated_evidence_id": "Cited an evidence identifier that does not exist",
    "abstention_inconsistent": "Inconsistent “cause not established” answer",
    "causal_assertion_in_free_text": "Causal claim in free text (repaired)",
}


REGISTERED_NAMES = {"D": "Tool-using agent · AI investigation with evidence retrieval",
                    "C": "Fixed-evidence agent · AI investigation with predefined evidence"}


def registered_section() -> None:
    """The registered AI evaluation (ADR-046: fresh 60-case sample, prompt frozen before the run), read from its scores
    file. Automated technical verification only; the file's own qualification is shown verbatim."""
    res = provider.current()
    reg = res.supplement.registered if res else None
    section("Registered AI evaluation", "Fresh case sample · prompt frozen before the run")
    if reg is None:
        notice("The registered AI evaluation is not available in this source. " + esc(res.supplement.registered_source if res else ""),
               "warn")
        return
    cases = max(a.cases for a in reg.arms.values())
    notice(f"<b>Automated verification, not accuracy.</b> {esc(reg.label)} {cases} cases per investigator; passed = accepted "
           "or repaired by the automated verifier. An output that fails is withheld and the planner sees the rule-based "
           "investigation instead.", "warn")
    shown = [a for a in ("D", "C") if a in reg.arms]
    cols = st.columns(len(shown) or 1, gap="small")
    for col, a in zip(cols, shown, strict=False):
        x = reg.arms[a]
        with col:
            show_html(f"<div class='kpi'><div class='l'>{esc(REGISTERED_NAMES[a])}</div><div class='v'>{x.passed}/{x.cases}</div>"
                      f"<div class='s'>{esc(fmt.pct(100 * x.rate, 1))} passed automated verification</div></div>")
    rows = [{"Investigator": REGISTERED_NAMES.get(a, a), "Passed": f"{x.passed}/{x.cases}",
             "Accepted · repaired": f"{x.accepted} · {x.repaired}",
             "95% interval": (f"{fmt.pct(100 * x.wilson_95[0], 1)}–{fmt.pct(100 * x.wilson_95[1], 1)}" if x.wilson_95 else "—"),
             "Model served": ", ".join(x.served_models) or "—"} for a, x in ((a, reg.arms[a]) for a in shown)]
    with st.expander("Registered evaluation in detail"):
        show_html(table([(k, k) for k in ("Investigator", "Passed", "Accepted · repaired", "95% interval", "Model served")], rows))
        st.caption(f"Wilson 95% interval on the pass share. Ruleset {reg.ruleset or '—'}. Source: {reg.source}. Recorded results; "
                   "nothing is called from this application. No human-rated result exists.")


def render(embedded: bool = False) -> None:
    """Shown under About > Model & data reliability (embedded); kept out of the planner's main navigation."""
    res = provider.current()
    if not embedded:
        shell.header("about")
        title("Model & data reliability", "How the investigation outputs were checked", "")
    section("AI investigation checks", "Technical verification of recorded outputs")
    show_html("<div class='subtle'>Technical verification only: it shows whether an output was well-formed and cited real evidence, "
              "not whether it was right.</div>")
    arms = res.supplement.arms
    if not arms:
        notice("Validation results are not available in this source. " + esc(res.supplement.validation_source), "warn")
        return
    cases = max((x.attempts for x in arms.values()), default=0)
    notice(f"<b>Read this first.</b> Results of a {cases}-case development re-evaluation, checked with the rules of that time "
           f"(source: {esc(res.supplement.validation_source)}). Passing the checks is <b>not decision accuracy</b>, and <b>no human "
           "validation</b> has been completed. No claim is made that AI is better than the rules, or that anything saves time.", "warn")

    section("Four ways to investigate an exception", f"Development re-evaluation · {cases} cases")
    cols = st.columns(4, gap="small")
    for col, (a, name, desc) in zip(cols, LEVELS, strict=True):
        x = arms.get(a)
        passed = (x.accepted + x.repaired) if x else None
        val = f"{passed}/{x.attempts}" if x else "—"
        share = fmt.pct(100 * x.acceptance_share, 1) if x else "—"
        with col:
            show_html(f"<div class='kpi'><div class='l'>{esc(name)}</div><div class='v'>{esc(val)}</div>"
                      f"<div class='s'>{esc(share)} passed the checks</div><div class='s' style='margin-top:6px'>{esc(desc)}</div></div>")
    st.caption("“Passed” = accepted plus repaired outputs. Rule-based investigators always pass: they cannot cite evidence that does not exist.")

    with st.expander("What verification checks", expanded=False):
        st.markdown("- **Structure**: the output matches the required schema.\n"
                    "- **Evidence identity**: every cited evidence identifier exists in the stored evidence registry.\n"
                    "- **Numbers**: values shown come from evidence records, never from the model's text.\n"
                    "- **Wording**: no causal claim in free text; an output that says evidence is insufficient must not draw a conclusion.\n\n"
                    "An output that fails is withheld, never shown as a recommendation: the planner receives the rule-based "
                    "investigation instead. The checks govern what is shown; they do not prove that every error is caught.")

    with st.expander("Results per investigator: verification, cost and latency"):
        rows = []
        for a in ("A", "B", "C", "D"):
            x = arms.get(a)
            if not x:
                continue
            rows.append({"Investigator": dict((k, n) for k, n, _ in LEVELS)[a],
                         "Model": "rules (no model)" if str(x.model).startswith("none") else x.model,
                         "Passed": f"{x.accepted + x.repaired}/{x.attempts}" + (f" ({x.repaired} repaired)" if x.repaired else ""),
                         "Rejected → fallback": str(x.rejected),
                         "Mean cost": "$0" if not x.cost_mean_usd else fmt.usd_small(x.cost_mean_usd),
                         "Latency p50": fmt.seconds(x.latency_median_s) if x.latency_median_s else "—"})
        show_html(table([(k, k) for k in ("Investigator", "Model", "Passed", "Rejected → fallback", "Mean cost", "Latency p50")], rows))
        st.caption("Recorded costs and latencies of the development runs. Nothing is called from this application.")

    with st.expander("Why outputs were rejected"):
        for a in ("C", "D"):
            x = arms.get(a)
            if not x or not x.failure_kinds:
                continue
            show_html(f"<b>{esc(dict((k, n) for k, n, _ in LEVELS)[a])}</b>")
            show_html(table([("k", "Failure"), ("n", "Occurrences")],
                            [{"k": FAILURES.get(k, k), "n": v} for k, v in sorted(x.failure_kinds.items(), key=lambda kv: -kv[1])], right=("n",)))
        st.caption("One run can fail more than one check, so occurrences can exceed rejected runs.")

    with st.expander("Human evaluation"):
        show_html(badge("Pending", "warn") + " Blinded human rating of investigation usefulness has not been completed. No human-rated "
                  "result exists, and none is inferred from technical acceptance.")

    with st.expander("Data sources"):
        st.markdown(f"- Investigation verification: {res.supplement.validation_source}\n"
                    f"- Forecast evidence: {res.supplement.forecast_source}\n"
                    f"- Cases, investigations and planning cycle: {res.source.label if res.source else '—'}\n\n"
                    "Human-evaluation files, blinding keys and frozen test material are never opened by this application.")
