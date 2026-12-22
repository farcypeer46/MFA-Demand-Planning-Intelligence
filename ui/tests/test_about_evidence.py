"""About & Methodology evidence: forecast performance and the registered AI evaluation are read from their artifacts,
also when the planning data is a backend export (which carries neither) and the app runs outside the repository. Expected
values are read from the artifact files themselves, never typed here."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest
from adapters.evidence_provider import REPO_ROOT
from adapters.supplement import (
    PERFORMANCE_FILE,
    REGISTERED_FILE,
    REGISTERED_REPO_FILE,
    VALIDATION_FILE,
    load_supplement,
    registered_from_json,
)
from conftest import write_export
from streamlit.testing.v1 import AppTest

HARNESS = str(Path(__file__).resolve().parent / "page_harness.py")
SCORES = REPO_ROOT / REGISTERED_REPO_FILE
PACKAGE = Path(__file__).resolve().parent.parent / "demo_bundle"

needs_scores = pytest.mark.skipif(not SCORES.is_file(), reason=f"{REGISTERED_REPO_FILE} not in this checkout")


def _scores() -> dict:
    return json.loads(SCORES.read_text(encoding="utf-8"))


@needs_scores
def test_registered_evaluation_is_read_verbatim_from_its_scores_file() -> None:
    d = _scores()
    reg = registered_from_json(d, "x")
    assert reg.label == d["label"] and "Not human validation" in reg.label
    for a in ("C", "D"):
        acc = d["arms"][a]["D1_acceptance"]
        assert (reg.arms[a].passed, reg.arms[a].cases, reg.arms[a].rate) == (acc["accepted_or_repaired"], d["arms"][a]["cases"], acc["rate"])


@pytest.mark.skipif(not (PACKAGE / PERFORMANCE_FILE).is_file(), reason="no data package in this checkout")
def test_export_without_evidence_reads_the_package_beside_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A backend export has no performance or validation file; outside the repository there is no committed evidence either.
    The package's copies are used, so Forecast performance does not go blank."""
    export = write_export(tmp_path / "export")
    monkeypatch.setattr("adapters.evidence_provider.REPO_ROOT", tmp_path / "no-repo")  # as in a copy of ui/ outside the repo
    alone = load_supplement(export)
    assert alone.forecast is None
    s = load_supplement(export, PACKAGE)
    perf = json.loads((PACKAGE / PERFORMANCE_FILE).read_text(encoding="utf-8"))
    by = {m.model: m for m in s.forecast.models}
    want = {m["model"]: m for m in perf["models"]}
    assert by["champion"].wape_pct == want["champion"]["wape_pct"] and by["snaive"].wape_pct == want["snaive"]["wape_pct"]
    assert s.forecast.coverage_pct == perf["coverage_pct"]
    assert s.arms if (PACKAGE / VALIDATION_FILE).is_file() else True


@needs_scores
def test_package_copy_of_the_scores_is_preferred(tmp_path: Path) -> None:
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    shutil.copyfile(SCORES, pkg / REGISTERED_FILE)
    s = load_supplement(write_export(tmp_path / "export"), pkg)
    assert s.registered is not None and s.registered.source.startswith("Data package")


def _about_text(monkeypatch: pytest.MonkeyPatch, **env: str) -> str:
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    at = AppTest.from_file(HARNESS, default_timeout=90)
    at.session_state["_harness_page"] = "about"
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    raw = " ".join([m.value for m in at.markdown] + [c.value for c in at.caption] + [getattr(h, "body", "") or "" for h in at.get("html")])
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"<style.*?</style>", " ", raw, flags=re.S)))


@needs_scores
def test_ai_reliability_tab_shows_the_registered_results_with_their_qualification(monkeypatch: pytest.MonkeyPatch) -> None:
    d = _scores()
    t = _about_text(monkeypatch)
    for a in ("D", "C"):
        x = d["arms"][a]
        assert f"{x['D1_acceptance']['accepted_or_repaired']}/{x['cases']}" in t
    assert "Registered AI evaluation" in t and "Automated verification, not accuracy" in t and d["label"] in t
    assert "Tool-using agent" in t and "Fixed-evidence agent" in t


@pytest.mark.skipif(not (PACKAGE / PERFORMANCE_FILE).is_file(), reason="no data package in this checkout")
def test_forecast_performance_tab_loads_on_a_backend_export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    t = _about_text(monkeypatch, MFA_UI_EXPORT_DIR=str(write_export(tmp_path / "export")))
    assert "Forecast evidence is not available" not in t
    assert "Model WAPE" in t and "Relative error reduction" in t and "development" in t
