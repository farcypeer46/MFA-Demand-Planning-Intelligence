"""Phase 2 remediation evaluation functions (eval plan v2.4 14.6, 14.7, 14.10, 14.11). SYNTHETIC hand-built results.

Expected values are computed independently in the tests (plain numpy loops), not with the production helpers."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from mfa.config import load_config
from mfa.demand_forecasting.backtest import BacktestResult
from mfa.model_validation import phase2_eval as ev

N, H = 6, 2
ORIGINS = np.arange(100, 116)  # 16 dev origins = 2 blocks of 8


@pytest.fixture(scope="module")
def cfg():
    return load_config()


def tiny(seed: int = 0) -> BacktestResult:
    rng = np.random.default_rng(seed)
    O = len(ORIGINS)
    actual = rng.integers(5, 30, size=(N, O, H)).astype(float)
    champion = actual + rng.normal(0, 4, size=actual.shape)
    snaive = actual + rng.normal(0, 8, size=actual.shape)
    proxy = actual + rng.normal(2, 8, size=actual.shape)
    pattern = np.array([["smooth"] * O] * 3 + [["intermittent"] * O] * 3)
    return BacktestResult(
        origins=ORIGINS,
        window=np.array(["dev"] * O),
        block=np.where(ORIGINS < 108, 100, 108),
        H=H,
        keys=pd.DataFrame(
            {"item_id": [f"i{k}" for k in range(N)], "state_id": ["CA", "TX"] * 3, "cat_id": ["HOBBIES"] * N}
        ),
        forecasts={
            "champion": champion,
            "snaive": snaive,
            "planner_proxy_i0": proxy,
            "lgbm_est": champion.copy(),
            "planner_proxy": proxy.copy(),
        },
        p10={"champion": champion - 5},
        p90={"champion": champion + 5},
        actual=actual,
        actual_raw=actual,
        scored=np.ones(actual.shape, dtype=bool),
        segment=pattern.copy(),
        abc=np.full((N, O), "A"),
        xyz=np.full((N, O), "X"),
        promo_target=np.zeros(actual.shape, dtype=bool),
        known_promo=np.zeros(actual.shape, dtype=bool),
        price_target=np.ones(actual.shape),
        pattern=pattern,
    )


def wape(a, f):
    return float(np.abs(a - f).sum() / a.sum())


def test_challenger_identical_to_champion_is_not_eligible(cfg):
    r = tiny()
    out = ev.challenger_rule(r, "lgbm_est", cfg)
    assert out["criteria"]["1_lower_wape"] is False
    assert out["ELIGIBLE_for_replacement"] is False
    assert out["bootstrap_ci_pp_champion_minus_challenger"] == [0.0, 0.0]


def test_perfect_challenger_meets_all_five_criteria(cfg):
    r = tiny()
    r.forecasts["lgbm_est"] = r.actual.copy()
    cfg2 = cfg.model_copy(
        update={
            "settings": cfg.settings.model_copy(
                update={
                    "evaluation": cfg.settings.evaluation.model_copy(
                        update={
                            "applicable_segment_rows": 1,
                            "applicable_segment_units": 1.0,
                            "min_blocks_won": 2,
                        }
                    )
                }
            )
        }
    )
    out = ev.challenger_rule(r, "lgbm_est", cfg2)
    assert all(out["criteria"].values()), out["criteria"]
    assert out["ELIGIBLE_for_replacement"] is True
    assert out["wape_challenger"] == 0.0


def test_one_segment_worse_by_more_than_tolerance_blocks_replacement(cfg):
    r = tiny()
    ch = r.actual.copy()  # perfect on smooth series
    ch[3:] = r.actual[3:] * 1.6  # 60% over-forecast on intermittent series
    r.forecasts["lgbm_est"] = ch
    cfg2 = cfg.model_copy(
        update={
            "settings": cfg.settings.model_copy(
                update={
                    "evaluation": cfg.settings.evaluation.model_copy(
                        update={"applicable_segment_rows": 1, "applicable_segment_units": 1.0}
                    )
                }
            )
        }
    )
    out = ev.challenger_rule(r, "lgbm_est", cfg2)
    assert out["segments_worse"] == ["intermittent"]
    assert out["criteria"]["3_no_applicable_segment_worse_by_more_than_2pts"] is False
    assert out["ELIGIBLE_for_replacement"] is False


def test_track_b_model_cannot_enter_challenger_or_bootstrap(cfg):
    r = tiny()
    with pytest.raises(Exception, match=r"(?i)track"):
        ev.challenger_rule(r, "planner_proxy", cfg)
    with pytest.raises(Exception, match=r"(?i)track"):
        ev.bootstrap_family(r, [("snaive", "planner_proxy")], cfg)


def test_series_bootstrap_matches_an_independent_resample(cfg):
    r = tiny(3)
    m = r.scored
    got = ev.series_bootstrap_diff(r, "snaive", "champion", m, draws=5, seed=11)
    rng = np.random.default_rng(11)
    for k in range(5):
        pick = rng.integers(0, N, N)
        num_b = sum(np.abs(r.actual[i] - r.forecasts["snaive"][i]).sum() for i in pick)
        num_c = sum(np.abs(r.actual[i] - r.forecasts["champion"][i]).sum() for i in pick)
        den = sum(r.actual[i].sum() for i in pick)
        assert got[k] == pytest.approx(100 * (num_b - num_c) / den)


def test_bootstrap_family_point_and_interval_properties(cfg):
    r = tiny(5)
    df = ev.bootstrap_family(r, [("snaive", "champion"), ("champion", "lgbm_est")], cfg)
    row = df.iloc[0]
    assert row["point_pp"] == pytest.approx(
        100 * (wape(r.actual, r.forecasts["snaive"]) - wape(r.actual, r.forecasts["champion"]))
    )
    for kind in ("series", "time_block", "two_way"):
        assert (
            row[f"{kind}_bonferroni_lo"]
            <= row[f"{kind}_ci95_lo"]
            <= row[f"{kind}_ci95_hi"]
            <= row[f"{kind}_bonferroni_hi"]
        )
    same = df.iloc[1]  # identical models: every draw is zero, no superiority
    assert same["point_pp"] == 0.0
    assert same["series_ci95_lo"] == 0.0 and same["two_way_ci95_hi"] == 0.0
    assert not bool(same["robust_superiority"])


def test_bootstrap_family_is_reproducible(cfg):
    r = tiny(7)
    a = ev.bootstrap_family(r, [("snaive", "champion")], cfg)
    b = ev.bootstrap_family(r, [("snaive", "champion")], cfg)
    pd.testing.assert_frame_equal(a, b)


def test_pass_criteria_hand_case(cfg):
    r = tiny(9)
    out = ev.pass_criteria(r, cfg)
    a = r.actual
    assert out["champion_wape"] == pytest.approx(wape(a, r.forecasts["champion"]))
    won = 0
    for b in (100, 108):
        sel = r.block == b
        won += wape(a[:, sel], r.forecasts["champion"][:, sel]) < wape(
            a[:, sel], r.forecasts["snaive"][:, sel]
        )
    assert out["blocks_won_vs_snaive"] == won
    inside = (a >= r.forecasts["champion"] - 5) & (a <= r.forecasts["champion"] + 5)
    assert out["coverage_champion_interval"] == pytest.approx(inside.mean())
    assert out["PASS_registered_criteria_1_to_3"] == (
        out["criterion_1_beats_snaive"]
        and out["criterion_2_beats_planner_proxy_i0"]
        and out["criterion_3_majority_of_blocks"]
    )


def test_cohort_reconciliation_adds_up():
    r = tiny()
    r.eligible = np.ones(r.actual.shape, dtype=bool)
    r.eligible[0, :, :] = False
    dev_end = int(ORIGINS[-1])  # last origin's targets lie after the cutoff
    after = (ORIGINS[:, None] + np.arange(1, H + 1)[None, :]) > dev_end
    r.scored = r.eligible & ~after[None]
    df = ev.cohort_reconciliation(r, dev_end).set_index("step")["cells"]
    vals = df.to_list()
    assert vals[0] == N * len(ORIGINS) * H
    assert vals[1] == int(after.sum()) * N
    assert vals[2] == vals[0] - vals[1]
    assert vals[4] == vals[2] - vals[3] == int(r.scored.sum())


def test_interval_table_coverage_and_crossed_share():
    r = tiny(2)
    r.crossed = {"champion": np.zeros(r.actual.shape, dtype=bool)}
    r.crossed["champion"][0, 0, 0] = True
    df = ev.interval_table(r, ["champion"])
    row = df[(df["dimension"] == "overall") & (df["bounds"] == "calibrated")].iloc[0]
    a, lo, hi = r.actual, r.p10["champion"], r.p90["champion"]
    assert row["coverage"] == pytest.approx(((a >= lo) & (a <= hi)).mean())
    assert row["mean_width"] == pytest.approx(10.0)
    assert row["crossed_collapsed_share"] == pytest.approx(1 / a.size)
    assert set(df["dimension"]) == {"overall", "horizon", "champion_segment"}


def test_track_b_table_labels_every_row(cfg):
    df = ev.track_b_table(tiny(), cfg)
    assert len(df) > 0
    assert (df["track"] == "B_synthetic_scenario").all()
    assert df["information_label"].str.contains("SYNTHETIC").all()


def test_views_table_refuses_incomplete_forecasts(cfg):
    r = tiny()
    r.forecasts["champion"] = r.forecasts["champion"].copy()
    r.forecasts["champion"][0, 0, 0] = np.nan
    with pytest.raises(Exception, match=r"(?i)champion"):
        ev.views_table(r, ["champion"], cfg)
