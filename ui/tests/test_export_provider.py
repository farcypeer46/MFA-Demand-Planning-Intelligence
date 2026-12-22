"""Backend export contract: valid exports load; invalid ones are rejected loudly, never patched."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from adapters.export_provider import (
    BackendExportProvider,
    ExportInvalid,
    ExportMissing,
    load_export,
    valid_period,
)
from conftest import write_export


def test_valid_export_loads(export_dir: Path) -> None:
    x = load_export(export_dir)
    assert {e.exception_id for e in x.exceptions} == {"M5-FIX-1", "FRN-FIX-1"}
    assert x.overviews["M5"].wape_pct == 30.0
    assert len(x.decisions) == 1
    prov = BackendExportProvider(x)
    assert prov.forecast_history("M5", "ITEM_1", "CA")
    assert prov.investigations_for("M5-FIX-1")["B"].source_type == "deterministic"


def test_missing_export(tmp_path: Path) -> None:
    with pytest.raises(ExportMissing):
        load_export(tmp_path / "does-not-exist")


def test_incompatible_major_version_rejected(tmp_path: Path) -> None:
    d = write_export(tmp_path / "e")
    m = json.loads((d / "manifest.json").read_text())
    m["schema_version"] = "2.0"
    (d / "manifest.json").write_text(json.dumps(m))
    with pytest.raises(ExportInvalid) as exc:
        load_export(d)
    assert exc.value.incompatible_version


def test_newer_minor_version_warns(tmp_path: Path) -> None:
    d = write_export(tmp_path / "e")
    m = json.loads((d / "manifest.json").read_text())
    m["schema_version"] = "1.3"
    (d / "manifest.json").write_text(json.dumps(m))
    assert any("newer than 1.2" in w for w in load_export(d).warnings)


def test_missing_column_rejected(tmp_path: Path) -> None:
    d = write_export(tmp_path / "e")
    text = (d / "exceptions.csv").read_text().splitlines()
    header = text[0].replace("deviation_pct,", "")
    (d / "exceptions.csv").write_text("\n".join([header, *text[1:]]))
    with pytest.raises(ExportInvalid):
        load_export(d)


def test_frn_financial_values_rejected(tmp_path: Path) -> None:
    d = write_export(tmp_path / "e")
    text = (d / "exceptions.csv").read_text()
    # Give the FRN row an exposure value: the benchmark has no financial data.
    lines = text.splitlines()
    lines[2] = lines[2].rstrip(",") + ",100" if lines[2].endswith(",") else lines[2]
    (d / "exceptions.csv").write_text("\n".join(lines) + "\n")
    with pytest.raises(ExportInvalid) as exc:
        load_export(d)
    assert any("FreshRetailNet" in p for p in exc.value.problems)


def test_frn_in_decisions_rejected(tmp_path: Path) -> None:
    d = write_export(
        tmp_path / "e",
        **{
            "decisions.csv": [
                {"decision_id": "D-9", "dataset": "FRN", "product_id": "P1", "location_id": "S1", "status": "approved"}
            ]
        },
    )
    with pytest.raises(ExportInvalid) as exc:
        load_export(d)
    assert any("must not appear in planning decisions" in p for p in exc.value.problems)


@pytest.mark.parametrize(
    ("source_type", "status", "model", "expected"),
    [
        ("recorded_ai", "rejected", "claude-haiku-5-5", "requires verification_status accepted or repaired"),
        ("recorded_ai", "accepted", None, "exact model identity"),
        ("deterministic", "rejected", None, "recorded_fallback"),
        ("deterministic", "deterministic", "claude-haiku-5-5", "must not name an AI model"),
    ],
)
def test_ai_integrity_rules(tmp_path: Path, source_type: str, status: str, model: str | None, expected: str) -> None:
    inv = {
        "investigation_id": "INV-X",
        "exception_id": "M5-FIX-1",
        "dataset": "M5",
        "product_id": "ITEM_1",
        "location_id": "CA",
        "period": "2016-01-04..2016-01-10",
        "arm": "C",
        "model": model,
        "verification_status": status,
        "source_type": source_type,
        "facts": [],
        "supporting_evidence": [],
        "contradictory_evidence": [],
        "missing_information": [],
        "recommendation": "retain",
        "alternatives": [],
        "tool_trace": [],
    }
    d = write_export(tmp_path / "e", **{"investigations.json": [inv]})
    with pytest.raises(ExportInvalid) as exc:
        load_export(d)
    assert any(expected in p for p in exc.value.problems)


def _hashed_export(root: Path, **manifest_extra: object) -> Path:
    """A fixture export at <root>/runs/ui_export/current with a sha256 for every file, as the backend writes it."""
    d = write_export(root / "runs" / "ui_export" / "current")
    m = json.loads((d / "manifest.json").read_text())
    m["files"] = {p.name: {"sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "rows": None}
                  for p in sorted(d.iterdir()) if p.name != "manifest.json"}
    m.update(manifest_extra)
    (d / "manifest.json").write_text(json.dumps(m))
    return d


def test_hashes_are_verified(tmp_path: Path) -> None:
    x = load_export(_hashed_export(tmp_path))
    assert x.hashes_verified


def test_edited_file_fails_the_hash_check(tmp_path: Path) -> None:
    d = _hashed_export(tmp_path)
    (d / "exceptions.csv").write_text((d / "exceptions.csv").read_text() + "\n")
    with pytest.raises(ExportInvalid) as exc:
        load_export(d)
    assert any("does not match the manifest hash" in p for p in exc.value.problems)


def test_missing_listed_file_is_reported(tmp_path: Path) -> None:
    d = _hashed_export(tmp_path)
    (d / "decisions.csv").unlink()
    with pytest.raises(ExportInvalid) as exc:
        load_export(d)
    assert any("decisions.csv: listed in the manifest but missing" in p for p in exc.value.problems)


def test_path_like_file_names_are_rejected(tmp_path: Path) -> None:
    d = _hashed_export(tmp_path)
    m = json.loads((d / "manifest.json").read_text())
    m["files"]["../outside.csv"] = {"sha256": "0" * 64}
    (d / "manifest.json").write_text(json.dumps(m))
    with pytest.raises(ExportInvalid) as exc:
        load_export(d)
    assert any("is not allowed" in p for p in exc.value.problems)


def test_live_ai_export_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ExportInvalid):
        load_export(_hashed_export(tmp_path, live_ai=True))


def test_header_only_decisions_is_valid_and_empty(tmp_path: Path) -> None:
    d = write_export(tmp_path / "e", **{"decisions.csv": []})
    assert BackendExportProvider(load_export(d)).decisions() == []


@pytest.mark.parametrize("rel", ["/etc/passwd.xlsx", "runs/../secret.xlsx", "data/raw/wb.xlsx", "runs_x/wb.xlsx"])
def test_workbook_outside_runs_is_never_opened(tmp_path: Path, rel: str) -> None:
    d = _hashed_export(tmp_path, planning_workbook={"file": rel, "sha256": "0" * 64})
    prov = BackendExportProvider(load_export(d))
    wb = prov.workbook()
    assert wb is not None and wb["verified"] is False and "_path" not in wb
    assert prov.workbook_bytes() is None


def test_workbook_offered_only_when_its_hash_matches(tmp_path: Path) -> None:
    f = tmp_path / "runs" / "R1" / "wb.xlsx"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"TEST FIXTURE")
    good = hashlib.sha256(b"TEST FIXTURE").hexdigest()
    prov = BackendExportProvider(load_export(_hashed_export(tmp_path, planning_workbook={"file": "runs/R1/wb.xlsx", "sha256": good})))
    assert prov.workbook() == {**prov.workbook(), "name": "wb.xlsx", "verified": True}
    assert "/" not in prov.workbook()["name"] and prov.workbook_bytes() == b"TEST FIXTURE"
    bad = BackendExportProvider(load_export(_hashed_export(tmp_path / "b", planning_workbook={"file": "runs/R1/wb.xlsx", "sha256": good})))
    assert bad.workbook_bytes() is None  # a different project root: the file is not there


@pytest.mark.parametrize(
    ("period", "ok"),
    [("2024-05-08", True), ("2024-05-08..2024-05-14", True), ("2024-05-08/2024-05-14", True), ("May 2024", False), ("", False)],
)
def test_period_format(period: str, ok: bool) -> None:
    assert valid_period(period) is ok
