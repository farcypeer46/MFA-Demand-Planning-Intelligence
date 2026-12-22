"""About & Methodology: how MFA forecasts, which data it uses, how AI investigations work and are checked, which human
controls apply, what was measured, and the known limitations.

Who: business stakeholders and technical reviewers. Headline figures are read from the recorded results and reconciled
with the planning data source; detail sits in tabs and expanders."""

from __future__ import annotations

from typing import Any

import streamlit as st
from adapters import demo_package
from adapters.contract import FRN_NOTICE
from components import shell
from components.html import esc, notice, section, show_html, table
from services import case as cs
from services import formatting as fmt
from services import labels as lb
from services import provider

from views import performance, validation

LIMITS = (
    "Accuracy figures are development backtest results. The final test weeks were used earlier, so no figure is an unseen-data result.",
    "No inventory, shipment or order records exist in the data: availability in M5 is estimated from runs of zero sales.",
    "Uncertainty exposure is a retail sell-out value proxy of the forecast range. It is not lost revenue or a loss.",
    "FreshRetailNet quantities are normalized: no prices, financial values or actual lost demand can be shown for it.",
    "No human rating of the investigations exists yet. Passing the automated evidence checks is not decision accuracy.",
    "AI investigations are recorded development runs and live AI calls are off. The recorded demonstrations were chosen for "
    "illustration; they are not evidence of overall performance.",
    "The practice scenario uses SYNTHETIC advance information. Names entered there are self-declared, not authentication.",
)


def current_checks(prov: Any) -> tuple[int, int, int]:
    """(pass now, re-checked now, all) recorded AI answers in the source. Only a source with a current verification result
    (contract 1.1 current_verification) re-checks an answer; committed evidence does not, so nothing there counts as 0 passed."""
    n = ok = checked = 0
    for e in prov.exceptions("FRN") if "FRN" in prov.datasets() else []:
        for a, inv in prov.investigations_for(e.exception_id).items():
            if a in ("C", "D"):
                n += 1
                checked += int(bool(inv.ext.get("current_verification")))
                ok += int(cs.currently_accepted(inv))
    return ok, checked, n


TABS = ["Forecast performance", "Forecasting methodology", "Data coverage", "AI reliability", "Limitations and governance"]


def render() -> None:
    res = provider.current()
    prov = res.provider
    shell.page_header("about", "About & Methodology", None,
                      "The tool ranks exceptions, gathers evidence and recommends a next step; the planner decides.")
    fe = res.supplement.forecast
    ok, checked, n = current_checks(prov)
    pilot = demo_package.pilot_scores()
    t1, t2, t3, t4, t5 = st.tabs(TABS, key="about_tabs")
    with t1:
        performance.render(embedded=True)
    with t2:
        _section("Forecasting approach", lb.planning_data(provider.synthetic()) + ": weekly forecasts per product and state, 1–8 weeks ahead.",
                 ["A global gradient-boosted model forecasts the mean; P10 and P90 quantiles give the forecast range (about 8 of 10 "
                  "weeks should fall inside it).",
                  "Baselines are kept for comparison: seasonal naive (same week last year), moving average, exponential smoothing, "
                  "and a rule that mimics a planner's spreadsheet method.",
                  "A model replaces the current one only if it beats it on both error and bias, across segments and backtest "
                  "origins."])
        _section("Exceptions and investigations", "Screen first, then investigate.",
                 ["Review rules flag product–regions whose forecast deviation crosses the thresholds; the highest-priority ones "
                  "are listed for review.",
                  f"<b>{esc(lb.arm('B'))}</b>: fixed rules over the full evidence package. The operational default.",
                  f"<b>{esc(lb.arm('C'))}</b>: the model reads a prepared evidence package and must cite evidence identifiers.",
                  f"<b>{esc(lb.arm('D'))}</b>: the model chooses which read-only evidence requests to make. Experimental.",
                  "Every number shown comes from recorded data and deterministic calculations, never from model text."], raw=True)
    with t3:
        _section("Data sources", ("Three" if provider.synthetic() else "Two") + " separate data sources, never joined.", [])
        syn = provider.synthetic()
        m5_use = ("Real Walmart point-of-sale data, HOBBIES and HOUSEHOLD categories in CA, TX and WI. "
                  + ("Shown only as the historical forecast benchmark (development backtest); not the planning data here."
                     if syn else "The planning data: forecasts, exceptions, plan status.")
                  + (f" {fe.series:,} product–state series." if fe else ""))
        rows = ([{"k": lb.SYNTHETIC_DATA, "v": lb.SYNTHETIC_BANNER + ". The planning data in this source: forecasts, exceptions, "
                  "plan status."}] if syn else [])
        rows += [{"k": lb.HISTORICAL_BENCHMARK if syn else lb.M5_DATA, "v": m5_use},
                {"k": lb.LIBRARY_DATASET, "v": FRN_NOTICE + " Used only for recorded investigations in the Investigation Library."},
                {"k": lb.PRACTICE, "v": f"SYNTHETIC advance information on {lb.practice_base(provider.practice_synthetic())}, used only "
                 "to practise the approval workflow."}]
        show_html(table([("k", "Source"), ("v", "Use")], rows))
    with t4:
        _reliability(prov, ok, checked, n, pilot)
    with t5:
        _section("Human decision controls", "The tool recommends; the planner decides.",
                 ["Small changes may apply to the draft plan only; publishing the consensus plan needs a named planner.",
                  "Larger changes need planner approval; the largest, conflicting or locked-week changes go to the planning "
                  "manager. Thresholds are configurable policy assumptions, not industry standards.",
                  "Decisions are made in the planner workbook and logged with reason codes in a tamper-evident audit trail. "
                  "This workspace never writes back."])
        _section("Known limitations", "", [lb.synthetic_relabel(t) for t in LIMITS] if provider.synthetic() else list(LIMITS))
        with st.expander("Versions"):
            info = prov.info()
            schema = prov.schema_version() if hasattr(prov, "schema_version") else ""
            pkg = demo_package.load()[0]
            vrows = [("Planning data source", res.source.label if res.source else "—"), ("Interface contract", schema or "—"),
                     ("Run", info.run_id or "—"), ("Source revision", (info.source_commit or "—")[:12]),
                     ("Data as of", fmt.short_date(info.data_as_of) if info.data_as_of else "—"),
                     ("Investigation checks (loaded export)", _verifier_versions(prov)),
                     ("Recorded AI demonstration package", f"{pkg.version} · {pkg.label}" if pkg else "not in this workspace"),
                     ("Checks in the demonstration package", _package_versions(pkg)),
                     ("Live AI calls", "Off" if not info.live_ai else "On")]
            show_html(table([("k", "Item"), ("v", "Value")], [{"k": k, "v": v} for k, v in vrows]))


def _reliability(prov: Any, ok: int, checked: int, n: int, pilot: Any) -> None:
    """Four kinds of evidence about the AI layer, kept apart: what runs, what was recorded, live Copilot checks, humans."""
    live, _why = shell.copilot_runtime()
    validation.registered_section()
    section("All AI evidence", "Kept apart: what runs, what was recorded, live checks, humans")
    rows = [
        {"k": "Operational investigations", "s": "Rule-based (no AI)",
         "v": f"{lb.arm('B')} runs on every investigated exception. Evidence references are re-checked against the data."},
        {"k": "Recorded Phase 3 AI evaluations", "s": "Historical · development data",
         "v": (f"{ok} of {checked} recorded AI answers in this source pass the current checks" if checked else
               "No recorded AI answers are in this source" if not n else f"The {n} recorded AI answers in this source are not re-checked here; the planning export carries their current "
               "check result") + ". A check of past development runs, not an accuracy measure. Details below."},
        {"k": "Live Copilot product checks", "s": "Live AI on" if live else "Live AI off",
         "v": "Copilot answers are calculated by code and every figure is checked before it is shown. No live-mode results are "
              "included in this workspace."},
        {"k": "Human evaluation", "s": "Pending", "v": "No human-rated result exists yet."},
    ]
    show_html(table([("k", "Evidence"), ("s", "Status"), ("v", "What it shows")], rows))
    show_html("<div class='subtle' style='margin-top:6px'>Passing automated checks means every cited figure exists and matches; it "
              "is not decision accuracy.</div>")
    with st.expander("Investigation checks in detail · development re-evaluation"):
        validation.render(embedded=True)
    with st.expander("Recorded AI pilot · technical pilot on development cases" + (f" ({pilot.experiment_id})" if pilot else "")):
        if pilot is None:
            show_html("<div class='subtle'>The pilot score file is not in this workspace.</div>")
        else:
            notice(f"<b>Pilot result: {'passed' if pilot.passed else 'failed'}.</b> {esc(pilot.label)}. {pilot.valid} of "
                   f"{pilot.attempts} submissions were valid. A technical pilot of recorded development runs: it is not the "
                   "accuracy of the current Copilot, and passing the checks is not validated accuracy.",
                   "ok" if pilot.passed else "warn")
            prow = [{"Investigator": lb.arm(a), "Passed checks": f"{x.accepted} of {x.attempts}", "Withheld": str(x.rejected),
                     "Median duration": fmt.seconds(x.latency_median_s), "Recorded cost (total)": fmt.usd_small(x.cost_total_usd)}
                    for a, x in sorted(pilot.arms.items())]
            show_html(table([(k, k) for k in ("Investigator", "Passed checks", "Withheld", "Median duration", "Recorded cost (total)")],
                            prow))
            failed = [k.replace("_", " ") for k, v in pilot.checks.items() if not v]
            st.caption("Criteria not met: " + (", ".join(failed) if failed else "none") + f". Source: {pilot.source}.")


def _package_versions(pkg: Any) -> str:
    """Verifier and ruleset versions recorded in the loaded demonstration package."""
    if pkg is None:
        return "—"
    vs = {f"checks {i.ext.get('current_verifier_version')} · ruleset {i.ext.get('ruleset')}"
          for c in pkg.cases.values() for i in c.investigations.values() if i.ext.get("current_verifier_version")}
    return ", ".join(sorted(vs)) or "not recorded"


def _verifier_versions(prov: Any) -> str:
    """The verifier and ruleset versions recorded in the loaded export's investigations (never assumed)."""
    vs: set[str] = set()
    for e in prov.exceptions("FRN") if "FRN" in prov.datasets() else []:
        for inv in prov.investigations_for(e.exception_id).values():
            v = inv.ext.get("current_verifier_version")
            if v:
                vs.add(f"checks {v}")
    return ", ".join(sorted(vs)) or "check version not recorded"


def _section(title: str, lead: str, bullets: list[str], raw: bool = False) -> None:
    body = "".join(f"<li>{b if raw else esc(b)}</li>" for b in bullets)
    show_html(f"<div class='sec' style='margin-top:12px'>{esc(title)}</div>"
              + (f"<div class='subtle' style='margin:-2px 0 6px 0'>{esc(lead)}</div>" if lead else "")
              + (f"<div class='card'><ul class='obs'>{body}</ul></div>" if body else ""))
