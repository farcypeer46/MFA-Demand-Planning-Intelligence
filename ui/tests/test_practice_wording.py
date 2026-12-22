"""B3: the practice scenario says what data its SYNTHETIC advance information was applied to, from the extract's dataset
marker ("M5", the default for older extracts, or "SYNTHETIC"). TEST FIXTURE values only."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from adapters.supplement import load_trackb
from conftest import write_export, write_synthetic_export
from streamlit.testing.v1 import AppTest

HARNESS = str(Path(__file__).resolve().parent / "page_harness.py")
REAL = "SYNTHETIC advance information on real M5 data"
SYN = "SYNTHETIC advance information on SYNTHETIC demonstration data (not M5 observations)"


def _extract(path: Path, dataset: str | None) -> Path:
    d: dict[str, object] = {"track": "B", "synthetic": True, "identity": {"Data": "fixture"},
                            "counts": {"outstanding_decisions": 0}, "approvals": [], "groups": [], "source": {"verified": True}}
    if dataset is not None:
        d["dataset"] = dataset
    path.write_text(json.dumps(d), encoding="utf-8")
    return path


def _text(page: str) -> str:
    at = AppTest.from_file(HARNESS, default_timeout=60)
    at.session_state["_harness_page"] = page
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    raw = " ".join([m.value for m in at.markdown] + [c.value for c in at.caption])
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"<style.*?</style>", " ", raw, flags=re.S)))


@pytest.mark.parametrize(("marker", "expected"), [(None, "M5"), ("M5", "M5"), ("SYNTHETIC", "SYNTHETIC")])
def test_loader_reads_the_marker(marker: str | None, expected: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MFA_UI_TRACKB_EXTRACT", str(_extract(tmp_path / "tb.json", marker)))
    tb, _ = load_trackb(None)
    assert tb is not None and tb.dataset == expected and tb.synthetic_data is (expected == "SYNTHETIC")


def test_loader_refuses_an_unknown_dataset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MFA_UI_TRACKB_EXTRACT", str(_extract(tmp_path / "tb.json", "OTHER")))
    tb, reason = load_trackb(None)
    assert tb is None and "unknown dataset" in reason


@pytest.mark.parametrize("page", ["decisions", "about", "help"])
def test_synthetic_extract_wording(page: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MFA_UI_EXPORT_DIR", str(write_synthetic_export(tmp_path / "s")))
    monkeypatch.setenv("MFA_UI_TRACKB_EXTRACT", str(_extract(tmp_path / "tb.json", "SYNTHETIC")))
    text = _text(page)
    assert "real M5 data" not in text
    assert "SYNTHETIC demonstration data (not M5 observations)" in text


@pytest.mark.parametrize("page", ["decisions", "about"])
def test_m5_extract_keeps_real_m5_wording(page: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MFA_UI_EXPORT_DIR", str(write_export(tmp_path / "e")))
    monkeypatch.setenv("MFA_UI_TRACKB_EXTRACT", str(_extract(tmp_path / "tb.json", None)))
    assert REAL in _text(page)


def test_constants_match_the_pages() -> None:
    from services import labels as lb

    assert REAL.endswith(lb.practice_base(False)) and SYN.endswith(lb.practice_base(True))
