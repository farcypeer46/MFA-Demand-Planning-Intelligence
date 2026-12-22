"""Planner-facing presentation (IMP-02/04/09/13/17/22): numbers equal their source, the round trip survives the new
layout, the audit sheet shows only the current run, and the console view is readable."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pandas as pd
from openpyxl import Workbook

from mfa import console
from mfa.planning_outputs.legacy.cycle_views import audit_rows, why_change
from mfa.planning_outputs.legacy.excel_export import APPROVAL_COLUMNS, read_approvals, write_workbook
from mfa.planning_outputs.legacy.scorecards import TEST, scorecard_accuracy, scorecard_ai, scorecard_inventory

REPORTS = Path(__file__).resolve().parents[2] / "reports"


def _approvals() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "change_id": "S00001-1",
                "item_id": "HOBBIES_1_001",
                "state_id": "CA",
                "week_idx": 265,
                "week_start": "2016-02-20",
                "current_fcst": 10.0,
                "proposed_fcst": 8.5,
                "change_usd": 30.0,
                "tier": 1,
                "policy_reason": "5-25% change",
                "source": "signal",
                "cause": "promo_missing_or_misforecast",
                "why_change": "x",
                "source_email": "C0001",
                "email_says": "HOBBIES_1_001: 15% off",
                "recommended_action": "",
            }
        ]
    )


def test_round_trip_reads_new_and_old_layouts(tmp_path):
    empty = pd.DataFrame({"a": [1]})
    path = write_workbook(
        tmp_path / "w.xlsx", empty, empty, _approvals(), empty, empty, empty, run_id="cycle-x"
    )
    df = read_approvals(path)
    assert list(df.columns) == APPROVAL_COLUMNS
    assert df.loc[0, "change_id"] == "S00001-1" and df.loc[0, "proposed_fcst"] == 8.5

    old = Workbook()  # layout before IMP-09: internal names in row 1
    ws = old.active
    ws.title = "Approvals"
    ws.append(["change_id", "item_id", "decision", "proposed_fcst"])
    ws.append(["S00001-1", "HOBBIES_1_001", "Approve", 8.5])
    old.save(tmp_path / "old.xlsx")
    df2 = read_approvals(tmp_path / "old.xlsx")
    assert list(df2.columns) == ["change_id", "item_id", "decision", "proposed_fcst"]


def test_audit_sheet_shows_only_this_run_and_no_truncation():
    recs = [
        {
            "audit_id": "a1",
            "ts_utc": "t",
            "event": "proposal",
            "payload": {"run_id": "old", "change_id": "S1"},
        },
        {
            "audit_id": "a2",
            "ts_utc": "t",
            "event": "rootcause_finding",
            "payload": {"exception_id": "EX0001"},
        },
        {
            "audit_id": "a3",
            "ts_utc": "t",
            "event": "proposal",
            "payload": {
                "run_id": "new",
                "change_id": "S2",
                "item_id": "I",
                "state_id": "CA",
                "week_idx": 265,
                "before": 10.0,
                "after": 8.5,
                "change_usd": 30.0,
                "tier": 1,
                "reasons": ["5-25% change " * 40],
                "auto_applied": False,
            },
        },
    ]
    df = audit_rows(recs, "new", {265: "2016-02-20"}, {})
    assert list(df["audit_id"]) == ["a3"]  # older runs and untagged findings are not shown
    assert df.loc[0, "week_start"] == "2016-02-20" and df.loc[0, "status"] == "sent for approval"
    assert len(df.loc[0, "reasons"]) > 300  # full text, not cut


def test_why_change_states_the_learned_factor():
    eff = {
        "factor": 0.85,
        "raw_ratio": 0.73,
        "cells": 1200,
        "lookback_weeks": 52,
        "cap": [0.85, 1.15],
        "capped": True,
    }
    text = why_change(eff)
    assert "0.73x" in text and "factor 0.85" in text and "below forecast" in text and "capped" in text


def test_scorecards_equal_the_frozen_test_report():
    res = json.loads((REPORTS / "eval_results_test.json").read_text())
    acc = scorecard_accuracy(REPORTS)
    overall = {o["model"]: o for o in res["forecast"]["overall"]}
    main = acc[acc["view"] == "All item-region-weeks"].set_index("method_id")
    for m in ("planner_proxy", "snaive", "ets", "champion_signal"):
        assert main.at[m, "accuracy_pct"] == overall[m]["accuracy_pct"]
        assert main.at[m, "bias"] == overall[m]["bias"]
    assert set(acc["source"]) == {TEST}
    inv = scorecard_inventory(REPORTS)
    src = {(r["model"], r["service_level_target"]): r for r in res["inventory_SIMULATED"]}
    for r in inv.itertuples(index=False):
        assert r.fill_rate == src[(r.method_id, r.service_target)]["fill_rate"]
        assert r.avg_inventory_usd == src[(r.method_id, r.service_target)]["avg_inventory_usd"]
    ai = scorecard_ai(REPORTS, cycle={}).set_index("metric")
    agent = res["signal"]["results"]["agent_claude-haiku-5-5"]
    assert ai.at["Promo records right: AI (Claude Haiku)", "value"] == agent["record_f1"]
    assert ai.at["Made-up fields after checks", "value"] == agent["hallucination_rate_verified"]
    assert ai.at["Rule-breaking attempts blocked", "value"] == res["guardrails"]["blocked"]


def test_console_steps_and_box_are_plain_text():
    buf = io.StringIO()
    console.enable(buf)
    try:
        console.step(2, 6, "Promo emails", "41 read")
        console.box("Cycle complete", ["Risks to review: 50"])
    finally:
        console.disable()
    out = buf.getvalue()
    assert out.startswith("Step 2 of 6  Promo emails") and "41 read" in out
    assert "| Cycle complete" in out and "Risks to review: 50" in out
    console.say("quiet when disabled")  # no stream: nothing written, no error


def test_date_check_accepts_day_ranges_found_on_real_text():
    import datetime as dt

    from mfa.ai_agents.signal_agent import explicit_dates

    assert dt.date(2024, 10, 12) in explicit_dates("Oct. 6-12", 2024)
    assert dt.date(2026, 3, 27) in explicit_dates("Running March 25\u201327", 2026)
    assert explicit_dates("from 3/5 to 3/18", 2016) == [dt.date(2016, 3, 5), dt.date(2016, 3, 18)]
    assert dt.date(2016, 1, 14) not in explicit_dates("Fri Jan 15", 2016)  # a real contradiction still fails


def test_artifact_names_follow_the_company_convention(tmp_path):
    from mfa import artifacts

    assert artifacts.cycle_label("2016-02-13") == "2016-02"
    name = artifacts.deliverable(artifacts.PLANNER_WORKBOOK, "2016-02", ".xlsx")
    assert name == "MFA_DemandReview_PlannerWorkbook_2016-02.xlsx"
    (tmp_path / name).touch()
    (tmp_path / artifacts.deliverable(artifacts.IBP_EXPORT, "2016-02", ".csv", status="CURRENT")).touch()
    (tmp_path / artifacts.deliverable(artifacts.IBP_EXPORT, "2016-02", ".csv")).touch()
    assert artifacts.find_deliverable(tmp_path, artifacts.PLANNER_WORKBOOK, ".xlsx").name == name
    assert artifacts.find_deliverable(tmp_path, artifacts.IBP_EXPORT, ".csv").name.endswith("_2016-02.csv")
    assert artifacts.validation_report("_test").endswith("_FINAL.md")
    assert artifacts.validation_report("").endswith("_DEV.md")


def test_pre_rename_pickles_load_under_new_module_paths():
    from mfa.pipeline import renamed_module

    assert renamed_module("mfa.forecast.backtest") == "mfa.demand_forecasting.backtest"
    assert renamed_module("mfa.signals") == "mfa.promo_intake"
    assert renamed_module("mfa.config") == "mfa.config"
    assert renamed_module("mfa.forecastx") == "mfa.forecastx"
