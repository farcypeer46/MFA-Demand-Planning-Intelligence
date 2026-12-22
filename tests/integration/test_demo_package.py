"""B3 SYNTHETIC demonstration package end to end (small): independent product ids, rule-based investigations, a Track B
approval scenario, and SYNTHETIC identification in every export. All data is SYNTHETIC; nothing here is a result."""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import duckdb
import openpyxl
import pytest

from mfa.cli import main
from mfa.config import load_config
from mfa.data_contracts.ids import SYNTHETIC_ITEM_PATTERN
from mfa.investigation.settings import load_investigation_settings
from mfa.planning_outputs.planning_store import open_store, require_current
from mfa.run import sha256_file

M5_ID = re.compile(r"\b(?:HOBBIES|HOUSEHOLD|FOODS)_\d_\d{3}\b")


@pytest.fixture(scope="module")
def pkg(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("package")
    args = ["demo-package", str(root), "--items", "14", "--no-statsforecast", "--no-frn"]
    assert main(args) == 0
    return root


def _cycle(root: Path, track: str) -> dict:
    with open_store(load_config(root=root), track, read_only=True) as con:
        return require_current(con)


def _rev(root: Path, track: str) -> Path:
    return root / "runs" / _cycle(root, track)["run_id"] / "rev_000"


def test_every_product_id_is_synthetic_in_every_output(pkg):
    for track in ("A", "B"):
        for f in _rev(pkg, track).glob("*.csv"):
            text = f.read_text()
            assert not M5_ID.search(text), f
            ids = {r["product"] for r in csv.DictReader(text.splitlines())}
            assert ids and all(re.fullmatch(SYNTHETIC_ITEM_PATTERN, i) for i in ids)
    for contract in ("1.1", "1.2"):
        folder = pkg / "runs" / "ui_export" / f"synthetic-contract{contract}"
        for f in folder.iterdir():
            assert not M5_ID.search(f.read_text()), f


def test_cycle_state_names_the_synthetic_dataset(pkg):
    for track in ("A", "B"):
        st = json.loads((_rev(pkg, track) / "cycle_state.json").read_text())
        assert st["dataset"] == "SYNTHETIC" and st["track"] == track
        assert "SYNTHETIC" in st["identity"]["Data"]


def test_exports_are_synthetic_only_and_carry_investigations(pkg):
    for contract in ("1.1", "1.2"):
        folder = pkg / "runs" / "ui_export" / f"synthetic-contract{contract}"
        head = json.loads((folder / "manifest.json").read_text())
        assert head["datasets"] == ["SYNTHETIC"]
        assert json.loads((folder / "overview.json").read_text())["dataset"] == "SYNTHETIC"
        for name in ("exceptions.csv", "forecast_history.csv", "decisions.csv"):
            rows = list(csv.DictReader((folder / name).read_text().splitlines()))
            assert {r["dataset"] for r in rows} <= {"SYNTHETIC"}, name
        inv = json.loads((folder / "investigations.json").read_text())
        assert inv and {r["dataset"] for r in inv} == {"SYNTHETIC"}
        assert "M5" not in json.dumps(inv) and all(
            r["investigation_id"].startswith("INV-B-SYNTHETIC-") for r in inv
        )
        for name in ("exceptions.csv", "forecast_history.csv", "decisions.csv", "investigation_history.csv"):
            assert "M5" not in (folder / name).read_text(), name
        cited = [i for r in inv for e in r["supporting_evidence"] for i in e["evidence_ids"]]
        assert cited and all(i.startswith("ev_") for i in cited)


def test_the_investigation_database_is_recorded_as_synthetic(pkg):
    s = load_investigation_settings(root=pkg)
    with duckdb.connect(str(s.path(s.m5.database)), read_only=True) as con:
        meta = dict(con.execute("SELECT key, value FROM m5_meta").fetchall())
    assert meta["data_origin"] == "SYNTHETIC"
    assert (
        int(meta["source_cutoff_week_idx"]) == int(_cycle(pkg, "A")["as_of_week_idx"]) + 1
    )  # last scored week


def test_investigations_at_the_as_of_week_carry_the_next_week_forecast(pkg):
    folder = pkg / "runs" / "ui_export" / "synthetic-contract1.2"
    inv = json.loads((folder / "investigations.json").read_text())
    alts = [a for r in inv for a in r["alternatives"]]
    text = json.dumps(alts)
    assert "next-week forecast = " in text
    assert "next-week forecast: not available" not in text


def test_track_b_is_an_approval_scenario_in_the_layout_the_frontend_reads(pkg):
    cyc = _cycle(pkg, "B")
    assert int(cyc["as_of_week_idx"]) < int(_cycle(pkg, "A")["as_of_week_idx"])
    run = pkg / "runs" / cyc["run_id"]
    man = json.loads((run / "manifest.json").read_text())
    assert "trackB" in man["kind"] and man["status"] == "completed"
    books = sorted((run / "rev_000").glob("MFA_DemandReview_PlannerWorkbook_*_TrackB_SYNTHETIC.xlsx"))
    assert len(books) == 1
    written = man["outputs"]["files_written"]
    for f in (books[0], run / "rev_000" / "cycle_state.json"):
        key = next(k for k in written if k.endswith(f"/rev_000/{f.name}"))
        assert written[key] == sha256_file(f)
    wb = openpyxl.load_workbook(books[0], read_only=True)
    assert {"Approvals", "Approval Groups"} <= set(wb.sheetnames)
    rows = [r for r in wb["Approvals"].iter_rows(values_only=True) if any(v is not None for v in r)]
    head = next(i for i, r in enumerate(rows) if r[0] == "Product")
    assert len(rows) > head + 1, "the Track B scenario must contain proposals to approve"
    assert int(json.loads((run / "rev_000" / "cycle_state.json").read_text())["counts"]["proposals"]) > 0
