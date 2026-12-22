"""End-to-end on SYNTHETIC data in an isolated folder: data -> signals -> backtest -> cycles (Track A, Track B) -> eval."""

from __future__ import annotations

import json
import re
from pathlib import Path

import openpyxl
import pandas as pd
import pytest

from mfa import artifacts
from mfa.cli import main
from mfa.config import load_config
from mfa.demand_forecasting.tracks import SYNTHETIC_ADVANCE_LABEL, TRACK_A_MODELS
from mfa.planner_menu import current_workbook
from mfa.planning_outputs import workbook as wbk
from mfa.planning_outputs.planning_store import frame, open_store, require_current
from mfa.run import manifest_completeness

GOLDEN_SHEETS = ["Start Here", "Planning Overview", "Exception Inbox", "Investigations", "Approvals", "Approval Groups",
                 "New Adjustments", "Forecast Detail", "Financial Exposure", "Decision History", "Management Summary",
                 "Definitions", "_meta", "_lists"]  # fmt: skip


@pytest.fixture(scope="module")
def demo(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("demo")
    assert main(["demo-synthetic", str(root), "--items", "6", "--weeks", "170"]) == 0
    return root


def _query(root: Path, sql: str, track: str = "A") -> pd.DataFrame:
    with open_store(load_config(root=root), track, read_only=True) as con:
        return frame(con, sql)


def test_outputs_exist_and_reports_written(demo):
    cfg = load_config(root=demo)
    for track, suffix in (("A", ""), ("B", "_TrackB_SYNTHETIC")):
        with open_store(cfg, track, read_only=True) as con:
            cyc = require_current(con)
        folder = current_workbook(cfg, track).parent
        for artifact, ext in (
            (artifacts.PLANNER_WORKBOOK, ".xlsx"),
            (artifacts.POWERBI_DATASET, ".xlsx"),
            (artifacts.SOP_SUMMARY, ".md"),
            (artifacts.SOP_SUMMARY, ".pdf"),
            (artifacts.IBP_EXPORT, ".csv"),
        ):
            names = [p.name for p in folder.glob(f"MFA_{artifact}_*{ext}")]
            assert len(names) == 1 and re.fullmatch(
                rf"MFA_{artifact}_\d{{4}}-\d{{2}}{suffix}\{ext}", names[0]
            ), names
        manifest = json.loads((cfg.path("runs") / cyc["run_id"] / "manifest.json").read_text())
        assert all(manifest_completeness(manifest).values()), manifest_completeness(manifest)
    res = json.loads((demo / "reports" / "eval_results.json").read_text())
    assert res["guardrails"]["PASS"] and res["hygiene"]["pass_100pct_recall"]
    assert all(r["actual_match"] for r in res["spot_checks"])
    dup = _query(
        demo,
        "SELECT item_id FROM proposals GROUP BY run_id, item_id, state_id, week_idx HAVING count(*) > 1",
        "B",
    )
    assert dup.empty  # one proposal per product, region and week


def test_track_a_and_track_b_outputs_are_separated(demo):
    """ADR-019 end to end: headline files hold Track A (I0) only; Track B files and text carry the SYNTHETIC label."""
    reports = demo / "reports"
    summ = json.loads((reports / "forecast_summary.json").read_text())
    bars = summ["pass_bars"]
    assert (
        bars["track"] == "A_I0_primary"
        and "planner_proxy_i0_wape" in bars
        and "planner_proxy_wape" not in bars
    )
    for name in ("overall", "by_lag", "by_slice", "by_block"):
        models = set(pd.read_csv(reports / f"forecast_{name}.csv")["model"])
        assert models <= set(TRACK_A_MODELS), (name, models - set(TRACK_A_MODELS))
    fva = pd.read_csv(reports / "forecast_fva.csv")
    assert (set(fva["from"]) | set(fva["to"])) <= set(TRACK_A_MODELS)
    assert "signal_week" not in set(pd.read_csv(reports / "forecast_by_slice.csv")["dimension"])
    inv = pd.read_csv(reports / "forecast_inventory_tradeoff.csv")
    assert set(inv["model"]) <= set(TRACK_A_MODELS)
    for name in (
        "overall_trackB_SYNTHETIC",
        "by_slice_trackB_SYNTHETIC",
        "fva_trackB_SYNTHETIC",
        "signal_lift",
    ):
        t = pd.read_csv(reports / f"forecast_{name}.csv")
        assert len(t) and (t["information_label"] == SYNTHETIC_ADVANCE_LABEL).all(), name
    report = (reports / artifacts.validation_report("")).read_text()
    assert (
        "## Track B: synthetic promotion planning scenarios" in report and SYNTHETIC_ADVANCE_LABEL in report
    )
    res = json.loads((reports / "eval_results.json").read_text())
    assert {b["better"] for b in res["robustness"]["bootstrap_vs_baselines"]} == {"champion"}


def test_excel_golden_structure(demo):
    wb = openpyxl.load_workbook(current_workbook(load_config(root=demo)))
    assert wb.sheetnames == GOLDEN_SHEETS == wbk.SHEETS
    for name, cols in (
        (wbk.APPROVE, wbk.APPROVAL_COLS),
        (wbk.GROUPS, wbk.GROUP_COLS),
        (wbk.NEW, wbk.NEW_COLS),
    ):
        assert [c.value for c in wb[name][wbk.HEADER_ROW]][: len(cols)] == [c.header for c in cols]
    for name in GOLDEN_SHEETS[1:-2]:
        assert not any("_" in str(c.value) for c in wb[name][wbk.HEADER_ROW] if c.value), name


def test_kill_switch_cycle_still_runs_statistically(demo):
    from mfa.planning_outputs.cycle import run_cycle

    cfg = load_config(root=demo)
    off = cfg.model_copy(update={"policy": cfg.policy.model_copy(update={"agents_enabled": False})})
    run = run_cycle(off, "B", replace_draft=True)
    src = _query(demo, f"SELECT DISTINCT source FROM proposals WHERE run_id = '{run}'", "B")["source"]
    assert set(src) <= {"calendar"}  # only the retailer calendar (no AI) may still propose changes


def test_verify_demo_blocks_every_wrong_number(demo):
    from mfa.governance_controls.verify_demo import run as verify_demo

    checks = verify_demo(load_config(root=demo))
    assert [c["verdict"] for c in checks] == ["VERIFIED", "BLOCKED", "BLOCKED", "BLOCKED"]


def test_command_line_reports_problems_in_plain_words(demo, capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("MFA_ROOT", str(demo))
    assert main(["check-state"]) == 0
    assert main(["audit-verify"]) == 0
    assert main(["approvals", str(tmp_path / "none.xlsx")]) == 1
    assert "File not found" in capsys.readouterr().out
    assert main(["release", "--by", "planner", "--role", "Demand planner"]) == 1
    assert main(["export-ui"]) == 0
