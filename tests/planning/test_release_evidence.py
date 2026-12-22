"""P4-01: only a compatible, clean, completed development run may feed a cycle. These tests use the local release run and
development database (read-only, linked into a temporary root) and are skipped where they do not exist (CI)."""

from __future__ import annotations

import json
import os
import pickle
from collections.abc import Callable
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd
import pytest

from mfa.config import Config, load_config
from mfa.planning_outputs import evidence_run as er
from mfa.planning_outputs import ui_export as ui
from mfa.planning_outputs.benchmark_workbook import write_benchmark
from mfa.planning_outputs.cycle import run_cycle
from mfa.planning_outputs.investigations import DEMO_CASES, excluded_case_ids, frn_unavailable_reason
from mfa.run import CODE_ROOT

REAL = load_config()
FOUND = er._latest_manifest(REAL.path("runs"), "phase2-dev")
LINKED = (
    REAL.path("dev_duckdb").name,
    "frn_benchmark.duckdb",
    "frn_exception_cases.parquet",
    "m5_investigation_dev.duckdb",
)
pytestmark = pytest.mark.skipif(
    FOUND is None or not REAL.path("dev_duckdb").exists() or frn_unavailable_reason(REAL) is not None,
    reason="release run or development data not on this machine",
)


def linked_root(tmp: Path, edit: Callable[[dict[str, Any]], None] = lambda m: None) -> Config:
    """A temporary root that sees the development data and the release run through links, with an editable manifest."""
    assert FOUND is not None
    src, manifest = FOUND
    root = tmp / "root"
    (root / "data").mkdir(parents=True)
    proc = root / "data" / "processed"
    proc.mkdir()
    for name in LINKED:
        os.symlink(REAL.path("dev_duckdb").parent / name, proc / name)
    os.symlink(CODE_ROOT / "docs", root / "docs")
    run = root / "runs" / src.name
    run.mkdir(parents=True)
    for p in src.iterdir():
        if p.name != "manifest.json":
            os.symlink(p, run / p.name)
    m = json.loads(json.dumps(manifest))
    edit(m)
    (run / "manifest.json").write_text(json.dumps(m))
    return load_config(root=root)


def refused(cfg: Config, why: str) -> None:
    with pytest.raises(er.IncompatibleEvidence, match=why):
        er.load_verified_forecast(cfg, "A")


@pytest.mark.parametrize(
    ("edit", "why"),
    [
        (lambda m: m.update(status="failed"), "no completed, clean, released"),
        (lambda m: m["git"].update(dirty=True), "no completed, clean, released"),
        (lambda m: m.update(release_mode=False), "no completed, clean, released"),
        (lambda m: m["evaluation_plans"]["v2"].update(sha256="0" * 64), "not the active or a preserved plan"),
        (lambda m: m["evaluation_plans"].pop("v2"), "no evaluation plan hash"),
        (
            lambda m: m["inputs"]["processed_tables_read"].update(sales_weekly="x"),
            "'sales_weekly' is not the data",
        ),
        (lambda m: m["git"].update(revision="0" * 40), "cannot read config/settings.yaml"),
    ],
    ids=[
        "failed run",
        "dirty tree",
        "not a release",
        "other plan",
        "no plan",
        "other data",
        "unknown revision",
    ],
)
def test_incompatible_runs_are_refused(tmp_path, edit, why):
    refused(linked_root(tmp_path, edit), why)


def test_changed_forecast_settings_or_model_code_are_refused(tmp_path, monkeypatch):
    cfg = linked_root(tmp_path)
    seg = cfg.settings.segmentation
    field = next(k for k, v in seg.model_dump().items() if isinstance(v, float))
    s = cfg.settings.model_copy(
        update={"segmentation": seg.model_copy(update={field: getattr(seg, field) + 0.1})}
    )
    refused(cfg.model_copy(update={"settings": s}), "section 'segmentation' changed")
    real = er._git

    def changed(*a: str):
        r = real(*a)
        if a[0] == "diff":
            r.stdout = "mfa/demand_forecasting/lgbm.py\n"
        return r

    monkeypatch.setattr(er, "_git", changed)
    refused(cfg, "model code changed")


def test_missing_model_origin_or_values_are_refused():
    assert FOUND is not None
    res = er._load_result(FOUND[0] / er.RESULT_FILE)
    from mfa.ingestion.dev_window import load_dev_arrays

    arr, T = load_dev_arrays(REAL, None), int(res.origins.max())
    assert er._shape_checks(res, arr, REAL, "champion", T) == []
    assert "no verified forecast" in er._shape_checks(res, arr, REAL, "champion", 5)[0]
    champion = res.forecasts.pop("champion")
    assert any("'champion' is missing" in p for p in er._shape_checks(res, arr, REAL, "champion", T))
    bad = pickle.loads(pickle.dumps(champion))
    bad[0, -1, 0] = float("nan")
    res.forecasts["champion"] = bad
    assert any("missing or negative" in p for p in er._shape_checks(res, arr, REAL, "champion", T))


def test_real_development_cycle_export_and_benchmark(tmp_path):
    """The whole path on real development data in a temporary root: cycle, UI export with FRN, benchmark workbook."""
    cfg = linked_root(tmp_path)
    run_cycle(cfg, "A")
    f = ui.export_ui(cfg)["path"]
    excluded = excluded_case_ids(CODE_ROOT)
    assert len(excluded) >= 60 and ui.validate_export(f, excluded) == []
    ov = json.loads((f / "overview.json").read_text())
    table = pd.read_csv(cfg.path("runs") / FOUND[0].name / "E6_E7_views_pos_primary.csv")  # type: ignore[index]
    champ = table[(table["dimension"] == "overall") & (table["model"] == "champion")].iloc[0]
    assert ov["wape_pct"] == round(100 * champ["wape"], 4) and ov["bias_pct"] == round(100 * champ["bias"], 4)
    e = pd.read_csv(f / "exceptions.csv")
    frn = e[e["dataset"] == "FRN"]
    assert len(frn) == len(DEMO_CASES) == 5 and frn["exposure_usd"].isna().all()
    h = pd.read_csv(f / "forecast_history.csv")
    m5 = h[h["dataset"] == "M5"]
    assert set(m5["track"]) == {"A"} and m5.loc[m5["actual"].notna(), "period"].max() <= "2016-02-13"
    inv = json.loads((f / "investigations.json").read_text())
    kinds = {(r["dataset"], r["source_type"]) for r in inv}
    assert kinds == {
        ("M5", "deterministic"),
        ("FRN", "deterministic"),
        ("FRN", "recorded_ai"),
        ("FRN", "recorded_fallback"),
    }
    wb = openpyxl.load_workbook(write_benchmark(cfg))
    assert (
        wb.sheetnames == ["Read Me", "Investigations", "History"] and wb["Investigations"].max_row == 4 + 15
    )
    text = "\n".join(str(c.value) for ws in wb for r in ws.iter_rows() for c in r if c.value is not None)
    assert not [x for x in excluded if x in text] and "HOBBIES" not in text and "HOUSEHOLD" not in text
