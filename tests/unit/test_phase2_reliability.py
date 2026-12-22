"""Phase 2 remediation, Checkpoint I: reliability (P2-14) and Track B cycle labels (P2-22). SYNTHETIC data only."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from mfa.demand_forecasting import backtest as bt
from mfa.demand_forecasting.champion import fixed_champion, forward_champion
from mfa.demand_forecasting.tracks import CYCLE_FORECAST_BASIS, SYNTHETIC_ADVANCE_LABEL
from mfa.feature_engineering.build import FEATURES_A, FEATURES_C, feature_schema_hash
from mfa.ingestion.synthetic import make_bundle
from mfa.pipeline import atomic_write_csv, load_arrays, step_data
from tests.unit.test_phase2_leakage import N_WEEKS, scaled_config


@pytest.fixture(scope="module")
def synth(tmp_path_factory):
    cfg = scaled_config(Path(tmp_path_factory.mktemp("rel")))
    step_data(cfg, download=False, bundle=make_bundle(n_items=6, n_weeks=N_WEEKS, seed=31, partial_days=2))
    return load_arrays(cfg), cfg


def test_interrupted_csv_write_leaves_the_previous_file_intact(tmp_path, monkeypatch):
    path = tmp_path / "forecast.csv"
    atomic_write_csv(path, pd.DataFrame({"a": [1, 2]}))
    before = path.read_bytes()

    def dies_midway(self, target, *args, **kwargs):
        Path(target).write_text("a\n1\n")  # half a file, then the process is killed
        raise KeyboardInterrupt

    monkeypatch.setattr(pd.DataFrame, "to_csv", dies_midway)
    with pytest.raises(KeyboardInterrupt):
        atomic_write_csv(path, pd.DataFrame({"a": [9, 9, 9]}))
    assert path.read_bytes() == before  # readers never see the half-written file


def test_feature_schema_hash_identifies_the_feature_list():
    assert feature_schema_hash(FEATURES_A) == feature_schema_hash(list(FEATURES_A))
    assert feature_schema_hash(FEATURES_A) != feature_schema_hash(FEATURES_C)
    assert feature_schema_hash(FEATURES_A) != feature_schema_hash(
        FEATURES_A[::-1]
    )  # order matters for a booster


def test_optional_model_failure_is_isolated_recorded_and_never_silent(synth, monkeypatch):
    arr, cfg = synth

    def boom(*a, **k):
        raise RuntimeError("statsforecast crashed")

    monkeypatch.setattr(bt.bl, "statsforecast_baselines", boom)
    res = bt.run_backtest(arr, cfg, "dev", None, with_statsforecast=True, track_b=False)
    assert "statsforecast" in res.model_failures and "crashed" in res.model_failures["statsforecast"]
    assert "lgbm" in res.forecasts and "ets" not in res.forecasts  # the reference model still ran
    assert res.feature_schema["lgbm"] == feature_schema_hash(FEATURES_A)
    assert "lgbm" in res.boosters and res.boosters["lgbm"].startswith("tree")
    # a registered (non-degraded) selection refuses to proceed without every candidate
    with pytest.raises(bt.IncompleteForecastError):
        forward_champion(res, cfg, bt.make_windows(arr.W, cfg).dev_end)


def test_cycle_substitutes_seasonal_naive_for_a_failed_chosen_model(synth, monkeypatch):
    arr, cfg = synth
    dev = bt.run_backtest(arr, cfg, "dev", None, with_statsforecast=False, track_b=False)
    forward_champion(dev, cfg, bt.make_windows(arr.W, cfg).dev_end, allow_missing=True)
    T = bt.make_windows(arr.W, cfg).dev_end
    cyc = bt.run_backtest(
        arr,
        cfg,
        "cycle",
        None,
        with_statsforecast=False,
        initial_offsets=dev.final_offsets,
        cycle_origin=T,
        track_b=False,
    )
    choice = {seg: "ets" for seg in ("smooth", "erratic", "intermittent", "lumpy", "npi", "_portfolio")}
    fixed_champion(cyc, cfg, choice, history=dev)
    assert "champion_substituted" in cyc.model_failures
    assert "needs planner review" in cyc.model_failures["champion_substituted"]
    assert np.allclose(np.nan_to_num(cyc.forecasts["champion"]), np.nan_to_num(cyc.forecasts["snaive"]))


def test_cycle_basis_label_names_the_synthetic_information():
    assert "Track B" in CYCLE_FORECAST_BASIS and SYNTHETIC_ADVANCE_LABEL in CYCLE_FORECAST_BASIS
