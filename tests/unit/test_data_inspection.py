"""Data inspection on SYNTHETIC M5-shaped data: readiness checks pass on a clean build and catch broken tables."""

from __future__ import annotations

import json

import pandas as pd
import pytest

from mfa import artifacts
from mfa.config import load_config
from mfa.ingestion.data_inspection import _load, inspect_dataset, readiness_checks
from mfa.pipeline import step_data


@pytest.fixture(scope="module")
def built(tmp_path_factory, bundle):
    root = tmp_path_factory.mktemp("inspect")
    cfg = load_config(root=root)
    step_data(cfg, download=False, bundle=bundle)
    sales, cal = _load(cfg)  # the inspection's own reader (profile aliases over the revised schema)
    return cfg, sales, cal


def test_clean_build_is_ready_and_report_written(built):
    cfg, _, _ = built
    ok, report = inspect_dataset(cfg)
    assert ok
    assert report.name == artifacts.DATA_INSPECTION_REPORT
    text = report.read_text()
    assert "YES: all checks pass" in text and "FAIL" not in text
    payload = json.loads((cfg.path("reports") / "data_inspection.json").read_text())
    assert (
        payload["all_passed"]
        and payload["history"]["frozen_weeks_excluded"] == cfg.settings.backtest.test_weeks
    )
    assert (cfg.path("reports") / "figures" / "data_seasonality.png").exists()


@pytest.mark.parametrize(
    ("name", "breaker"),
    [
        ("unique_keys", lambda s: pd.concat([s, s.iloc[:1]], ignore_index=True)),
        ("valid_units", lambda s: s.assign(units=s["units"].where(s.index != 0, -1.0))),
        ("repair_only_adds", lambda s: s.assign(unconstrained_units=s["units"] - 1.0)),
        ("price_consistent", lambda s: s.assign(price=s["price"].where(s.index != 0, 0.0))),
        ("complete_grid", lambda s: s.iloc[1:]),
    ],
)
def test_readiness_checks_catch_broken_tables(built, name, breaker):
    cfg, sales, cal = built
    checks = {
        c.name: c for c in readiness_checks(breaker(sales.copy()), cal, cfg.settings.segmentation.npi_weeks)
    }
    assert not checks[name].passed
