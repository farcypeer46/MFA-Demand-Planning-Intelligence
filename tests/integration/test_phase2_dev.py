"""Phase 2 experiment runner end to end on SYNTHETIC development databases (ADR-020, P2-13).

The production experiment path itself (not a scoring mask) must be blind to everything after the development cutoff:
two databases built from raw files that differ only after the cutoff (planted sentinels) give identical results."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from mfa.ingestion.synthetic import make_bundle
from mfa.model_validation.phase2_dev import run_phase2_dev
from tests.unit.test_phase2_leakage import N_WEEKS, _dev_build, plant_after

TABLES = [
    "cohort_reconciliation.csv",
    "E6_E7_views_pos_primary.csv",
    "E10_views_est_secondary_dev_end_vintage.csv",
    "E11_views_pos_excluding_stockout_weeks.csv",
    "E9_intervals.csv",
    "E12_stockout_run_sensitivity.csv",
    "E14_bootstrap_family.csv",
    "E15_inventory_matched_SIMULATED.csv",
    "TB_track_b_SYNTHETIC_ADVANCE_INFORMATION.csv",
]


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    b = make_bundle(n_items=6, n_weeks=N_WEEKS, seed=11, partial_days=3)
    cut_pos = N_WEEKS - 13 - 1
    out = []
    for name, bundle in (("a", b), ("b", plant_after(b, cut_pos))):
        cfg, _ = _dev_build(tmp_path_factory.mktemp(f"p2dev_{name}"), bundle)
        run_id = run_phase2_dev(cfg, release=False)
        out.append(cfg.path("runs") / run_id)
    return out


def test_runner_writes_every_registered_table(runs):
    for d in runs:
        for t in [
            *TABLES,
            "phase2_dev_summary.json",
            "E8_pass_criteria.json",
            "E2_E3_E5_challenger_rule.json",
        ]:
            assert (d / t).exists(), t


def test_runner_results_are_blind_to_data_after_the_cutoff(runs):
    a, b = runs
    for t in TABLES:
        pd.testing.assert_frame_equal(pd.read_csv(a / t), pd.read_csv(b / t), check_exact=True, obj=t)


def test_development_run_never_writes_committed_results(runs):
    for d in runs:
        root = Path(d).parents[1]
        assert not (root / "docs" / "phase2_remediation" / "results").exists()
