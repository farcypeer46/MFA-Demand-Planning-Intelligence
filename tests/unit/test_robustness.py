"""Gate 6 robustness checks: hand-checkable cases."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from mfa.demand_forecasting.tracks import IneligibleInformationSetError
from mfa.model_validation import eval_robustness as rob
from tests.unit.test_signal_lift import _result


def _res() -> object:
    actual = np.array([[[10.0, 10.0, 10.0, 10.0]], [[20.0, 20.0, 20.0, 20.0]]])  # 2 series, 1 origin, 4 weeks
    good = actual + 1.0
    res = _result(actual, good, np.zeros_like(actual, dtype=bool), [10])
    res.forecasts.update({"champion_signal": good, "ets": actual + 2.0})
    res.actual_raw = actual - np.array([[[0.0, 0.0, 0.0, 0.0]], [[0.0, 0.0, 0.0, 4.0]]])  # one stockout week
    return res


def test_bootstrap_gap_and_sign() -> None:
    res = _res()
    res.forecasts["champion"] = res.forecasts["champion_signal"].copy()  # Track A model, same numbers
    b = rob.paired_bootstrap(res, "champion", "ets", n_boot=200)
    # WAPE ets = 16/120, champion = 8/120 -> gap 6.67 points; identical per-series ratio, so the CI collapses on it
    assert abs(b["gap_pts"] - 800 / 120) < 1e-9
    assert b["ci95_low"] > 0 and b["share_boot_better"] == 1.0


def test_bootstrap_rejects_track_b_models() -> None:
    # a significance comparison is primary evidence: a SYNTHETIC-information model fails explicitly (ADR-019)
    with pytest.raises(IneligibleInformationSetError):
        rob.paired_bootstrap(_res(), "champion_signal", "ets", n_boot=10)


def test_raw_units_scored_separately() -> None:
    t = rob.raw_units_table(_res(), ("champion_signal",)).iloc[0]
    assert abs(t["wape_vs_demand"] - 8 / 120) < 1e-9
    assert (
        abs(t["wape_vs_raw_units"] - 12 / 116) < 1e-9
    )  # the stockout week adds 4 to error, removes 4 from units


def test_aggregate_view_buckets() -> None:
    t = rob.aggregate_view(_res(), ("champion_signal",)).set_index("model")
    # item x state 4-week totals: |40-44| + |80-84| = 8 over 120; same category x state: |120-128| = 8 over 120
    assert abs(t.loc["champion_signal", "wape_item_state_4wk"] - 8 / 120) < 1e-9
    assert abs(t.loc["champion_signal", "wape_category_state_4wk"] - 8 / 120) < 1e-9


def test_rootcause_bootstrap_counts() -> None:
    a = pd.DataFrame({"case_id": ["a", "b", "c", "d"], "truth": ["x"] * 4, "agent_raw": ["x", "x", "y", "y"]})
    c = pd.DataFrame({"case_id": ["a", "b", "c", "d"], "rule_pred": ["x", "y", "x", "y"]})
    r = rob.rootcause_paired_bootstrap(a, c, n_boot=500)
    assert (r["both_right"], r["agent_only"], r["rule_only"], r["both_wrong"]) == (1, 1, 1, 1)
    assert r["gap_pts"] == 0.0 and r["ci95_low"] < 0 < r["ci95_high"]
