"""Every page renders without an exception, on committed evidence and on a contract-1.0 export fixture, for every
demonstration case and investigator. Required wording (data labels and limits) is asserted on the page."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from adapters.evidence_provider import SCENARIOS
from conftest import committed_m5_case_ids, write_export
from streamlit.testing.v1 import AppTest

HARNESS = str(Path(__file__).resolve().parent / "page_harness.py")
PAGES = ["landing", "overview", "inbox", "investigation", "decisions", "help", "about"]
FRN_NOTICE = ("Independent real retail investigation benchmark. Sales quantities are normalized. Financial values and actual "
              "lost demand are unavailable.")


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


@pytest.mark.parametrize("page", PAGES)
def test_page_renders_on_committed_evidence(page: str) -> None:
    text = _text(_run(page))
    assert "/Users/" not in text


@pytest.mark.parametrize("page", PAGES)
def test_page_renders_on_export_fixture(page: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("MFA_UI_EXPORT_DIR", str(write_export(tmp_path / "e")))
    _run(page)


@pytest.mark.parametrize(("case", "arm"), [(c, a) for c, _t, _d in SCENARIOS for a in ("B", "C", "D")])
def test_investigation_every_case_and_arm(case: str, arm: str) -> None:
    if case.startswith("M5-") and case not in committed_m5_case_ids():
        pytest.skip("M5 case not in the committed evidence (public release); test_investigation_m5_export_case covers M5")
    at = _run("investigation", sel_case=case, sel_arm=arm)
    assert at.session_state["sel_case"] == case


@pytest.mark.parametrize("arm", ["B", "C", "D"])
def test_investigation_m5_export_case(arm: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The M5 investigation page for every investigator on an M5 export fixture (TEST FIXTURE), whether or not an M5
    case is committed."""
    monkeypatch.setenv("MFA_UI_EXPORT_DIR", str(write_export(tmp_path / "e")))
    at = _run("investigation", sel_case="M5-FIX-1", sel_arm=arm)
    assert at.session_state["sel_case"] == "M5-FIX-1"
    assert "Sales were" in _text(at)


def test_frn_notice_on_library_and_investigation() -> None:
    assert FRN_NOTICE in _text(_run("library"))
    assert FRN_NOTICE in _text(_run("investigation", sel_case="FRN-S781-P151-W05", sel_arm="D"))


def test_library_shows_no_money_and_no_planning_cycle() -> None:
    text = _text(_run("library"))
    assert "Investigation Library" in text
    for banned in ("$", "Exposure", "Not a planning cycle", "Approvals", "Plan status"):
        assert banned not in text, banned


def test_inbox_search_without_match_shows_empty_state_and_reset_clears_it(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("MFA_UI_EXPORT_DIR", str(write_export(tmp_path / "e")))
    at = _run("inbox")
    at.text_input(key="ib_q").set_value("no such product zzz").run()
    assert "No exception matches these filters" in _text(at)
    at.button(key="ib_reset_empty").click().run()
    assert at.text_input(key="ib_q").value == ""
    assert "No exception matches these filters" not in _text(at)


def test_decisions_without_a_cycle_states_it_and_offers_no_approval() -> None:
    at = _run("decisions")
    assert "No planning cycle in this source" in _text(at)
    assert all(not re.search(r"\b(Approve|Publish)\b", b.label) for b in at.button)


def test_decisions_empty_track_a_is_a_recorded_result(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("MFA_UI_EXPORT_DIR", str(write_export(tmp_path / "e", **{"decisions.csv": []})))
    text = _text(_run("decisions"))
    assert "No forecast adjustments require approval." in text and "Approvals pending" in text
    assert "Practice scenario not available" in text  # Track B is never taken from the export


def test_validation_states_limits() -> None:
    text = _text(_run("about"))  # About > Model & data reliability
    for phrase in ("not decision accuracy", "no human validation", "59/60", "46/60", "not an accuracy measure"):
        assert phrase in text, phrase


def test_performance_figures_and_labels() -> None:
    text = _text(_run("about"))  # About > Model & data reliability
    for phrase in ("28.36%", "47.46%", "79.7%", "development backtest", "not the performance of real planners",
                   "0.30 points lower", "no registered significance result"):
        assert phrase in text, phrase


def test_landing_states_the_product_and_hides_engineering_detail() -> None:
    at = _run("landing")
    text = _text(at)
    assert "MFA" in text and "Demo mode" in text
    assert "Anticipate demand." in text and "Make informed decisions." in text
    assert "An AI-powered demand planning and investigation platform." in text
    assert [b.label for b in at.button] == ["Explore workspace"]
    for banned in ("WAPE", "backtest", "fix1", "Arm ", "commit", "series forecast", "Store 781", "Store 704"):
        assert banned not in text, banned


def test_landing_shows_no_case_data(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("MFA_UI_EXPORT_DIR", str(write_export(tmp_path / "e")))
    at = _run("landing")
    text = _text(at)
    assert not at.get("vega_lite_chart") and "Store" not in text and "HOBBIES" not in text


def test_switching_investigator_survives_the_url_sync() -> None:
    at = _run("investigation", sel_case="FRN-S781-P151-W05", sel_arm="D")
    at.button(key="cmp_B").click().run()
    assert not at.exception
    assert at.session_state["sel_arm"] == "B"
    assert at.query_params.get("arm") in ("B", ["B"])


def test_previous_and_next_case_follow_the_inbox_order() -> None:
    at = _run("investigation", sel_case="FRN-S781-P151-W05", sel_arm="D")
    start = at.session_state["sel_case"]
    at.button(key="inv_next").click().run()
    assert at.session_state["sel_case"] != start
    at.button(key="inv_prev").click().run()
    assert at.session_state["sel_case"] == start


def test_reset_demonstration_clears_the_session_work() -> None:
    at = _run("investigation", sel_case="FRN-S781-P151-W05", sel_arm="D")
    at.chat_input[0].set_value("Could stockouts explain the decline?").run()
    # One chat surface per page: the Planning Copilot when installed, otherwise the fixed-rule assistant.
    chat_key = "_copilot" if "_copilot" in at.session_state else "conversations"
    conv = at.session_state[chat_key]
    assert conv
    help_page = _run("help", **{chat_key: conv}, sel_case="FRN-S781-P151-W05")  # Reset demonstration lives on the Help page
    next(b for b in help_page.button if "Reset demonstration" in b.label).click().run()
    assert not help_page.exception
    assert chat_key not in help_page.session_state or not help_page.session_state[chat_key]
    assert "sel_case" not in help_page.session_state
