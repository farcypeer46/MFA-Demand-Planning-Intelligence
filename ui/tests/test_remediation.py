"""Regressions for the final frontend remediation (independent acceptance review, 2026-12-22).

F01 unknown case id shows a case-not-found state; F02 assistant numbers are traceable to displayed evidence; F04/F15 library
cards are headed by signals or outcomes and name the investigator; raw backend codes read as planner language; practice
inputs are cleared and replacing a decision needs confirmation; exception week vs investigated week; follow-ups do not
repeat; consistent unit precision; narrow-table priority columns."""

from __future__ import annotations

import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from adapters import demo_package
from adapters.evidence_provider import CommittedEvidenceProvider
from components.html import class_tag
from services import assistant as asst
from services import claims
from services import formatting as fmt
from services import labels as lb
from services.case import build
from streamlit.testing.v1 import AppTest
from views import investigation as inv_view
from views import library

HARNESS = str(Path(__file__).resolve().parent / "page_harness.py")
# The practice extract of the package under test: MFA_COPILOT_TEST_PACKAGE (the variable the package suite reads), else
# ui/demo_bundle. Both tests skip when the package has no practice extract.
TRACKB = Path(os.environ.get("MFA_COPILOT_TEST_PACKAGE") or Path(__file__).resolve().parent.parent / "demo_bundle") / "trackb_scenario.json"


def _run(page: str, **state: object) -> AppTest:
    at = AppTest.from_file(HARNESS, default_timeout=60)
    at.session_state["_harness_page"] = page
    for k, v in state.items():
        at.session_state[k] = v
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def _text(at: AppTest) -> str:
    raw = " ".join([m.value for m in at.markdown] + [c.value for c in at.caption])
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw))


def _provider():
    prov = CommittedEvidenceProvider()
    pkg, _ = demo_package.load()
    return demo_package.WithDemos(prov, pkg) if pkg else prov


# ---------------------------------------------------------------- F01


def test_unknown_case_id_shows_case_not_found_and_opens_nothing_else() -> None:
    at = _run("investigation", sel_case="NO-SUCH-CASE-123", sel_arm="B")
    text = _text(at)
    assert "Case not found" in text and "NO-SUCH-CASE-123" in text
    assert "No other case was opened in its place" in text
    assert "Sales were" not in text  # no other case's headline
    assert "sel_case" not in at.session_state


# ---------------------------------------------------------------- F02


def test_claims_guard_drops_only_unsupported_numeric_sentences() -> None:
    kept, dropped = claims.guard("Sales were 325 units. Demand will rise 17% next month.", ["Sales that week 325 units"])
    assert kept == "Sales were 325 units." and len(dropped) == 1
    kept, dropped = claims.guard("The week of 6 Feb 2016 had 3 stockout days.", [])
    assert not dropped  # dates and small counts are not quantitative claims


def test_every_assistant_number_is_backed_by_displayed_evidence() -> None:
    prov = _provider()
    for e in prov.all_exceptions():
        for arm in prov.investigations_for(e.exception_id):
            ctx = build(prov, e.exception_id, arm)
            if ctx is None:
                continue
            for q in asst.product_questions(ctx):
                a = asst.answer(q, ctx)
                if a.kind not in ("answer", "limitation"):
                    continue
                ev = [f"{r.label} {r.value}" for r in a.evidence] + list(ctx.investigation.missing_information or ())
                ev += [str(x) for x in (getattr(ctx.investigation, "limitations", None) or ())]
                _, dropped = claims.guard(a.direct, ev)
                assert not dropped, (e.exception_id, arm, q, dropped)


# ---------------------------------------------------------------- F04 / F15


@pytest.mark.parametrize(("labels", "expected"), [
    (["availability deterioration"], "Availability signal recorded"),
    (["promotion associated movement"], "Promotion signal recorded"),
    (["localized movement"], "Movement at one store only"),
    (["widespread movement"], "Movement shared by comparable stores"),
])
def test_library_theme_names_a_signal_not_a_cause(labels: list[str], expected: str) -> None:
    inv = SimpleNamespace(source_type="deterministic", ext={}, findings=[SimpleNamespace(label=x) for x in labels])
    assert library.theme(inv) == expected


def test_library_registry_names_each_investigator_and_avoids_causal_headings() -> None:
    at = _run("library")
    df = at.dataframe[0].value
    assert len(df) > 0
    assert raw_has_investigator(at)  # the selected record names who investigated it
    causal = ("availability deterioration", "promotion associated movement", "localized movement", "widespread movement")
    assert not any(str(h).strip().lower() in causal for h in df["Observed signal"]), list(df["Observed signal"])
    raw = " ".join(m.value for m in at.markdown)
    assert "Availability-related deviation" not in raw
    rows = list(zip(df["Product"], df["Store"], df["Period"], df["Investigator"], df["Observed signal"], strict=True))
    assert len(rows) == len(set(rows))  # distinct investigators of one case stay separate, identifiable records
    assert len(df) > len(set(zip(df["Product"], df["Store"], strict=True)))  # ...and are not collapsed into one row


def raw_has_investigator(at: object) -> bool:
    raw = " ".join(m.value for m in at.markdown)  # type: ignore[attr-defined]
    return "<span>Investigator</span><b>" in raw and "<span>Investigator</span><b></b>" not in raw


# ---------------------------------------------------------------- planner language


def test_raw_classification_codes_read_as_planner_language() -> None:
    assert class_tag("PLAUSIBLE_EXPLANATION") == class_tag("PLAUSIBLE EXPLANATION")  # replay and rule lists read alike
    assert "_" not in re.sub(r"<[^>]+>", "", class_tag("OBSERVED_PATTERN"))
    assert lb.source_type("recorded_fallback").startswith("Recorded AI run, withheld")
    assert lb.source_type("deterministic").startswith("Rule-based")
    assert lb.check_word("rejected") == "Withheld"


# ---------------------------------------------------------------- weeks, repetition, precision


def test_exception_week_and_investigated_week_are_related_by_name() -> None:
    assert inv_view._relation("2016-02-06..2016-02-12", "2016-01-30..2016-02-05") == "the week before the exception week"
    assert inv_view._relation("2016-02-06..2016-02-12", "2016-01-16..2016-01-22") == "an earlier week"


def test_unit_precision_is_consistent() -> None:
    assert fmt.evidence_value(325.0, "325.00 units", "M5") == "325 units"
    assert fmt.evidence_value(227.6, "227.60 units") == "227.6 units"  # fractional forecasts keep one decimal
    assert fmt.units_num(1.77, "M5") == "1.8" and fmt.units_num(2.0, "M5") == "2"
    assert fmt.evidence_value(1.9, "1.90 normalized units", "FRN") == "1.90 normalized units"
    assert fmt.evidence_value(43.0, "+43%", "M5") == "+43%"
    assert fmt.unit_decimals("M5", 325.0) == 0 and fmt.unit_decimals("M5", 227.6) == 1 and fmt.unit_decimals("FRN") == 2


def test_peer_limitation_is_not_repeated_in_the_uncertainty() -> None:
    assert inv_view._PEER_WORDS.search("The investigation rule needs at least 3 comparable locations")
    assert not inv_view._PEER_WORDS.search("Promotion facts were not recorded")


# ---------------------------------------------------------------- practice decisions


@pytest.mark.skipif(not TRACKB.exists(), reason="practice scenario extract not present in this checkout")
def test_practice_inputs_clear_after_recording_and_replacing_needs_confirmation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MFA_UI_TRACKB_EXTRACT", str(TRACKB))
    at = _run("decisions")
    reason = next((t for t in at.text_input if t.key and t.key.startswith("pr_reason_")), None)
    if reason is None:
        pytest.skip("no practice item waits for a decision in this extract")
    cid = reason.key.removeprefix("pr_reason_")
    reason.set_value("Promotion confirmed with account team").run()
    name = at.text_input(key=f"pr_name_{cid}")
    name.set_value("A. Planner").run()
    at.button(key=f"pr_record_{cid}").click().run()
    assert not at.exception
    assert at.session_state["trackb_sandbox"][cid]["decision"] == "Approve"
    assert at.text_input(key=f"pr_reason_{cid}").value == ""  # inputs cleared after recording
    # A second decision on the same change needs an explicit confirmation before it replaces the first.
    assert at.checkbox(key=f"pr_confirm_{cid}").value is False
    assert at.button(key=f"pr_record_{cid}").disabled


@pytest.mark.skipif(not TRACKB.exists(), reason="practice scenario extract not present in this checkout")
def test_practice_inputs_of_another_change_are_cleared_when_the_selection_changes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MFA_UI_TRACKB_EXTRACT", str(TRACKB))
    at = _run("decisions", pr_active="OTHER-CHANGE", **{"pr_reason_OTHER-CHANGE": "typed for another change",
                                                          "pr_name_OTHER-CHANGE": "A. Planner"})
    if not any(t.key and t.key.startswith("pr_reason_") for t in at.text_input):
        pytest.skip("no practice item waits for a decision in this extract")
    assert "pr_reason_OTHER-CHANGE" not in at.session_state and "pr_name_OTHER-CHANGE" not in at.session_state
    assert at.session_state["pr_active"] != "OTHER-CHANGE"
