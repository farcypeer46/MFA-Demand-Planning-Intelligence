"""SYNTHETIC planning data (B1): a package whose planning rows carry dataset SYNTHETIC is labelled as SYNTHETIC
demonstration data everywhere a planner reads it (sidebar, page banner, header chip, Copilot), never as M5 observations.
The M5 development backtest stays visible as the historical benchmark, and the FreshRetailNet cases stay unchanged.
All values are TEST FIXTURE values."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from adapters.export_provider import BackendExportProvider, ExportInvalid, load_export
from conftest import write_export, write_synthetic_export
from copilot.data import DataContext
from copilot.engine import Copilot
from copilot.state import Session
from services import labels as lb
from streamlit.testing.v1 import AppTest

HARNESS = str(Path(__file__).resolve().parent / "page_harness.py")
PLANNING_PAGES = ["overview", "inbox", "decisions"]
# "M5" may appear only where it names the real M5 benchmark or says the data is not M5.
# The practice scenario is SYNTHETIC advance information on real M5 data unless the package brings its own extract.
ALLOWED_M5 = re.compile(r"not M5 observations|M5 (?:historical benchmark|development backtest|aggregate backtest)|"
                        r"Historical benchmark: M5 development backtest|on real M5 data")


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
    raw = re.sub(r"<style.*?</style>", " ", raw, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw))


def _stray_m5(text: str) -> list[str]:
    rest = ALLOWED_M5.sub(" ", text)
    return [rest[max(0, m.start() - 40):m.end() + 40] for m in re.finditer(r"\bM5\b", rest)]


@pytest.fixture()
def synthetic(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    d = write_synthetic_export(tmp_path / "syn")
    monkeypatch.setenv("MFA_UI_EXPORT_DIR", str(d))
    return d


# ---- loader ------------------------------------------------------------------------------------------------------
def test_loader_flags_a_synthetic_export(tmp_path: Path) -> None:
    exp = load_export(write_synthetic_export(tmp_path / "s"))
    prov = BackendExportProvider(exp)
    assert exp.synthetic and prov.synthetic
    assert "M5" in prov.datasets()  # the planning slot; the label says SYNTHETIC
    assert {e.product_id for e in prov.exceptions("M5")} >= {"SYN-HB-1042"}
    assert not BackendExportProvider(load_export(write_export(tmp_path / "m"))).synthetic


def test_loader_rejects_mixed_m5_and_synthetic_rows(tmp_path: Path) -> None:
    d = write_synthetic_export(tmp_path / "s")
    p = d / "exceptions.csv"
    lines = p.read_text(encoding="utf-8").splitlines()
    lines[1] = lines[1].replace("SYNTHETIC", "M5", 1)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(ExportInvalid):
        load_export(d)


def test_loader_rejects_synthetic_rows_without_the_manifest_declaration(tmp_path: Path) -> None:
    d = write_synthetic_export(tmp_path / "s")
    m = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    m["datasets"] = ["M5" if x == "SYNTHETIC" else x for x in m["datasets"]]
    (d / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    with pytest.raises(ExportInvalid):
        load_export(d)


def test_loader_rejects_a_non_boolean_synthetic_flag(tmp_path: Path) -> None:
    d = write_synthetic_export(tmp_path / "s")
    m = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    m.setdefault("package", {})["synthetic"] = "yes"
    (d / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    with pytest.raises(ExportInvalid):
        load_export(d)


def test_relabel_keeps_the_benchmark_name() -> None:
    assert lb.synthetic_relabel("M5 planning · SYN-HB-1042") == "SYNTHETIC planning · SYN-HB-1042"
    assert lb.synthetic_relabel("M5 historical benchmark · all series") == "M5 historical benchmark · all series"
    assert lb.synthetic_relabel(lb.SYNTHETIC_BANNER) == lb.SYNTHETIC_BANNER


# ---- pages -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("page", PLANNING_PAGES)
def test_planning_pages_say_synthetic_and_never_m5(page: str, synthetic: Path) -> None:
    text = _text(_run(page))
    assert lb.SYNTHETIC_BANNER in text
    assert "SYNTHETIC data" in text  # sidebar data status
    assert "M5 retail sales" not in text
    assert not _stray_m5(text), _stray_m5(text)


def test_investigation_page_of_a_synthetic_case(synthetic: Path) -> None:
    at = _run("investigation", sel_case="SYN-FIX-1", sel_arm="B")
    text = _text(at)
    assert at.session_state["sel_case"] == "SYN-FIX-1"
    assert lb.SYNTHETIC_BANNER in text and "Sales were" in text
    assert not _stray_m5(text), _stray_m5(text)


def test_about_keeps_the_m5_benchmark_separate(synthetic: Path) -> None:
    text = _text(_run("about"))
    assert lb.HISTORICAL_BENCHMARK in text
    assert lb.SYNTHETIC_DATA in text
    assert "M5 retail sales" not in text
    assert "Differs from the planning export" not in text and "Matches the planning export" not in text
    assert not _stray_m5(text), _stray_m5(text)


def test_library_keeps_the_freshretailnet_cases(synthetic: Path) -> None:
    text = _text(_run("library"))
    assert "FreshRetailNet" in text and lb.SYNTHETIC_BANNER not in text


def test_m5_export_keeps_its_labels(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("MFA_UI_EXPORT_DIR", str(write_export(tmp_path / "e")))
    text = _text(_run("overview"))
    assert "M5 retail sales" in text and lb.SYNTHETIC_BANNER not in text


def test_filters_work_on_synthetic_data(synthetic: Path) -> None:
    at = _run("inbox")
    at.text_input(key="ib_q").set_value("no such product zzz").run()
    assert "No exception matches these filters" in _text(at)
    at.text_input(key="ib_q").set_value("SYN-HB").run()
    assert "No exception matches these filters" not in _text(at)


def test_search_example_comes_from_the_loaded_data(synthetic: Path) -> None:
    """The search box example is a product ID of the loaded rows, not a fixed M5 ID."""
    ph = _run("inbox").text_input(key="ib_q").placeholder
    assert ph.startswith("e.g. SYN-") and "HOBBIES" not in ph


# ---- Copilot -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("question", ["How many products require attention?", "Show me the top 10 exceptions",
                                      "Which region has the most listed exceptions?", "How accurate is our forecast?"])
def test_copilot_panel_answers_in_synthetic_wording(question: str, synthetic: Path) -> None:
    at = _run("overview", cp_panel_open=True)
    at.chat_input(key="cp_in_workspace").set_value(question).run()
    assert not at.exception
    text = _text(at)
    assert question in text
    assert "SYNTHETIC planning" in text  # Copilot context line
    assert not _stray_m5(text), _stray_m5(text)


def test_copilot_scenario_on_synthetic_data(synthetic: Path) -> None:
    exp = load_export(synthetic)
    cp = Copilot(DataContext(BackendExportProvider(exp)), Session(), provider=None)
    cp.set_context("M5", "SYN-HB-1042", None, None)
    r = cp.ask("Simulate a 10% increase.")
    assert r.kind != "error"
    texts = [r.direct_answer, r.interpretation or "", r.scope_note or "", *r.observations, *(f.scope for f in r.evidence)]
    assert not _stray_m5(lb.synthetic_relabel(" ".join(texts)))


def test_exported_category_is_used_for_non_m5_ids(tmp_path: Path) -> None:
    from views.inbox import category

    prov = BackendExportProvider(load_export(write_synthetic_export(tmp_path / "s")))
    e = next(x for x in prov.exceptions("M5") if x.product_id == "SYN-HB-1042")
    assert e.ext.get("category") == "HOBBIES"
    assert category(e.product_id, e.ext.get("category")) == "Hobbies"
    assert category("HOBBIES_1_354") == "Hobbies" and category("PRODUCT-77") == "Other"


def test_synthetic_id_code_gives_the_category() -> None:
    """Backend contract for the SYNTHETIC package: SYN-HB-NNNN is HOBBIES, SYN-HH-NNNN is HOUSEHOLD; other codes are 'Other'."""
    from views.inbox import category

    assert category("SYN-HB-1042") == "Hobbies" and category("SYN-HH-0007") == "Household"
    assert category("SYN-ZZ-0001") == "Other" and category("SYN-HB-1042", "Garden") == "Garden"
