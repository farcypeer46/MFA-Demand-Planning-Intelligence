"""App shell: invalid-source page, source switching, and cache invalidation when export files change."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import pytest
from adapters.export_provider import export_signature
from conftest import write_export
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def _text(at: AppTest) -> str:
    raw = " ".join([m.value for m in at.markdown] + [e.value for e in at.error] + [w.value for w in at.warning])
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw)).replace(" .", ".")


def test_invalid_export_shows_error_and_no_data(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    d = write_export(tmp_path / "e")
    m = json.loads((d / "manifest.json").read_text())
    m["schema_version"] = "2.0"
    (d / "manifest.json").write_text(json.dumps(m))
    monkeypatch.setenv("MFA_UI_EXPORT_DIR", str(d))
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    text = _text(at)
    assert "Data source rejected" in text
    assert "incompatible schema version" in text
    assert "schema_version 2.0" in text
    assert "34%" not in text and "28.36" not in text  # no other data until the user chooses it
    opt = next(b for b in at.button if "recorded evidence only instead" in b.label)
    opt.click().run()
    assert not at.exception, [e.value for e in at.exception]
    text = _text(at)
    assert "Data source rejected" not in text
    assert "Recorded evidence" in text  # the app opens on the workspace; the sidebar names the source


def test_no_export_runs_on_committed_evidence() -> None:
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    text = _text(at)
    assert "/Users/" not in text
    assert "Recorded evidence" in text  # opens on the workspace; the sidebar names the source
    assert "Overview" in text
    assert "/Users/" not in text


def test_signature_changes_when_an_export_file_changes(tmp_path: Path) -> None:
    d = write_export(tmp_path / "e")
    before = export_signature(d)
    p = d / "exceptions.csv"
    p.write_text(p.read_text() + "\n")
    later = time.time() + 5
    os.utime(p, (later, later))
    assert export_signature(d) != before
