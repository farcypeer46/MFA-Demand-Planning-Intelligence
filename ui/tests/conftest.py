"""Shared test setup. Export fixtures are written to pytest's tmp_path only and are labelled TEST FIXTURE."""

from __future__ import annotations

import csv
import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

UI_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(UI_ROOT))

from adapters.contract import DECISIONS_COLUMNS, EXCEPTIONS_COLUMNS, FORECAST_HISTORY_COLUMNS  # noqa: E402


def _csv(path: Path, columns: tuple[str, ...], rows: list[dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(columns))
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in columns})


def write_export(directory: Path, **overrides: Any) -> Path:
    """A minimal, valid contract-1.0 export (TEST FIXTURE values, not results). Overrides replace whole files."""
    directory.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema_version": "1.0",
        "run_id": "TEST-FIXTURE-RUN",
        "source_commit": "0000000",
        "generated_at": "2026-12-21T12:00:00Z",
        "data_as_of": "2016-02-19",
        "datasets": ["M5", "FRN"],
        "live_ai": False,
        "files": ["overview.json", "exceptions.csv"],
    }
    overview = [
        {
            "dataset": "M5",
            "evaluation_class": "TEST FIXTURE",
            "model": "fixture model",
            "wape_pct": 30.0,
            "bias_pct": 1.0,
            "coverage_pct": 80.0,
            "series_count": 2,
            "forecast_horizon_weeks": 8,
            "eligible_exceptions": 1,
            "surfaced_exceptions": 1,
            "pending_decisions": 1,
            "published_status": "draft",
            "warnings": [],
        }
    ]
    exceptions = [
        {
            "exception_id": "M5-FIX-1",
            "dataset": "M5",
            "product_id": "ITEM_1",
            "location_id": "CA",
            "period": "2016-01-04..2016-01-10",
            "actual": 10,
            "forecast": 14,
            "deviation_pct": -28.6,
            "priority": 500,
            "severity": "high",
            "status": "investigated",
            "investigation_id": "INV-1",
            "exposure_usd": 500,
        },
        {
            "exception_id": "FRN-FIX-1",
            "dataset": "FRN",
            "product_id": "P1",
            "location_id": "S1",
            "period": "2024-05-08..2024-05-14",
            "actual": 1.0,
            "forecast": 2.0,
            "deviation_pct": -50,
            "priority": 1.2,
            "severity": "medium",
            "status": "investigated",
            "investigation_id": "INV-2",
            "exposure_usd": "",
        },
    ]
    investigations = [
        {
            "investigation_id": "INV-1",
            "exception_id": "M5-FIX-1",
            "dataset": "M5",
            "product_id": "ITEM_1",
            "location_id": "CA",
            "period": "2016-01-04..2016-01-10",
            "arm": "B",
            "model": None,
            "verification_status": "deterministic",
            "source_type": "deterministic",
            "facts": [{"label": "Observed sales", "metric": "weekly sales", "value": 10, "unit": "units", "period": "2016-01-04..2016-01-10"}],
            "supporting_evidence": [{"finding": "level_shift", "metric": "weekly sales", "value": 10, "unit": "units", "evidence_id": "ev_1"}],
            "contradictory_evidence": [],
            "missing_information": ["Inventory records"],
            "recommendation": {"label": "Review level", "action": "review_level", "owner": "Demand planning"},
            "alternatives": [],
            "tool_trace": [],
        }
    ]
    files: dict[str, Any] = {
        "manifest.json": manifest,
        "overview.json": overview,
        "exceptions.csv": exceptions,
        "investigations.json": investigations,
        "forecast_history.csv": [
            {
                "dataset": "M5",
                "product_id": "ITEM_1",
                "location_id": "CA",
                "period": "2016-01-04",
                "actual": 10,
                "forecast": 14,
                "p10": 8,
                "p90": 18,
                "forecast_origin": "2015-12-28",
                "model": "fixture model",
                "track": "A",
            }
        ],
        "decisions.csv": [
            {
                "decision_id": "D-1",
                "exception_id": "M5-FIX-1",
                "dataset": "M5",
                "product_id": "ITEM_1",
                "location_id": "CA",
                "baseline": 14,
                "proposed": 11,
                "decision": "edit",
                "status": "approved",
                "reason": "level_shift",
                "owner": "Planner A",
                "approved_at": "2026-12-21T13:00:00Z",
            }
        ],
    }
    files.update(overrides)
    columns = {
        "exceptions.csv": EXCEPTIONS_COLUMNS,
        "forecast_history.csv": FORECAST_HISTORY_COLUMNS,
        "decisions.csv": DECISIONS_COLUMNS,
    }
    for name, content in files.items():
        if content is None:
            continue
        p = directory / name
        if name.endswith(".csv"):
            _csv(p, columns[name], content)
        else:
            p.write_text(json.dumps(content), encoding="utf-8")
    return directory


@pytest.fixture(autouse=True)
def _isolated_sources(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Every test starts with no export, no data package and no Track B extract, and with empty source caches,
    so a local ui/demo_bundle or a backend run in the checkout never changes a test result."""
    monkeypatch.setenv("MFA_UI_EXPORT_DIR", str(tmp_path / "no_export"))
    monkeypatch.setenv("MFA_UI_DATA_PACKAGE", str(tmp_path / "no_package"))
    monkeypatch.delenv("MFA_UI_TRACKB_EXTRACT", raising=False)
    from services import provider

    provider._export.clear()
    provider._committed.clear()
    provider._supplement.clear()


# ---- release mode: committed evidence without individual M5 observations ------------------------------------------
# The public release removes the M5 case from worked_examples.json (M5 redistribution not verified). With
# MFA_TEST_FRN_ONLY=1 every test reads a filtered copy instead, so the whole suite can be run in that state.

FRN_ONLY_ENV = "MFA_TEST_FRN_ONLY"


@pytest.fixture(scope="session", autouse=True)
def _release_mode_evidence(tmp_path_factory: pytest.TempPathFactory) -> Any:
    """Session-wide, so module-scoped providers see it too. The filter is the release build's own rule."""
    if os.environ.get(FRN_ONLY_ENV) != "1":
        yield
        return
    from adapters import evidence_provider as ep

    original = ep.EVIDENCE_FILES["worked_examples"]
    rows = [x for x in json.loads((ep.REPO_ROOT / original).read_text(encoding="utf-8")) if not str(x["case_id"]).startswith("M5-")]
    dst = tmp_path_factory.mktemp("release_evidence") / "worked_examples.json"
    dst.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    ep.EVIDENCE_FILES["worked_examples"] = str(dst)  # REPO_ROOT / absolute path = absolute path
    try:
        yield
    finally:
        ep.EVIDENCE_FILES["worked_examples"] = original


def committed_m5_case_ids() -> set[str]:
    """M5 cases present in the committed evidence as the tests see it (none in release mode)."""
    from adapters import evidence_provider as ep

    if os.environ.get(FRN_ONLY_ENV) == "1":
        return set()
    rows = json.loads((ep.REPO_ROOT / ep.EVIDENCE_FILES["worked_examples"]).read_text(encoding="utf-8"))
    return {str(x["case_id"]) for x in rows if str(x["case_id"]).startswith("M5-")}


@pytest.fixture
def export_dir(tmp_path: Path) -> Path:
    return write_export(tmp_path / "export")


def write_synthetic_export(directory: Path) -> Path:
    """The export fixture as a SYNTHETIC demonstration package: planning rows carry dataset SYNTHETIC and non-M5 ids
    (TEST FIXTURE values). FRN rows stay FRN."""
    d = write_export(directory)
    ren = {"ITEM_1": "SYN-HB-1042"}
    for name in ("exceptions.csv", "forecast_history.csv", "decisions.csv"):
        p = d / name
        with p.open(newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            cols, rows = list(reader.fieldnames or []), list(reader)
        if name == "exceptions.csv":
            cols.append("category")  # the SYNTHETIC export names the category (its ids carry no M5 prefix)
        for r in rows:
            if name == "exceptions.csv":
                r["category"] = "HOBBIES" if r.get("dataset") == "M5" else ""
            if r.get("dataset") == "M5":
                r["dataset"] = "SYNTHETIC"
                r["product_id"] = ren.get(r.get("product_id", ""), r.get("product_id", ""))
                if "exception_id" in r:
                    r["exception_id"] = r["exception_id"].replace("M5-", "SYN-")
        _csv(p, tuple(cols), rows)
    for name in ("investigations.json", "overview.json"):
        p = d / name
        text = p.read_text(encoding="utf-8").replace('"M5-FIX-1"', '"SYN-FIX-1"').replace('"ITEM_1"', '"SYN-HB-1042"')
        p.write_text(text.replace('"dataset": "M5"', '"dataset": "SYNTHETIC"'), encoding="utf-8")
    m = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    m["datasets"] = ["SYNTHETIC" if x == "M5" else x for x in m["datasets"]]
    (d / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    return d
