"""Track A / Track B separation (ADR-019, evaluation plan v2.3) on SYNTHETIC M5-shaped data.

Track A (I0) is the primary evaluation: no SYNTHETIC promotion record may change any Track A forecast, interval,
segment, scoring mask, champion choice, pass bar or FVA. Track B (I1/I2) keeps the synthetic calendar and email records
as a labeled scenario. Each backtest here is a small run on a synthetic panel in a temporary folder (no statsforecast,
no real data, no AI).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from mfa.config import Config, load_config
from mfa.demand_forecasting import baselines as bl
from mfa.demand_forecasting.backtest import (
    BacktestResult,
    build_known,
    make_windows,
    run_backtest,
)
from mfa.demand_forecasting.champion import choice_at, forward_champion
from mfa.demand_forecasting.tracks import (
    SYNTHETIC_ADVANCE_LABEL,
    TRACK_A_MODELS,
    TRACK_B_MODELS,
    IneligibleInformationSetError,
    require_primary,
    require_primary_information_set,
)
from mfa.feature_engineering.arrays import WeeklyArrays
from mfa.ingestion.synthetic import make_bundle
from mfa.model_validation import eval_robustness as rob
from mfa.model_validation.eval_forecast import (
    by_block,
    by_slice,
    fva_table,
    fva_table_track_b,
    overall_table,
    pass_bars,
    signal_lift_table,
)
from mfa.pipeline import load_arrays, step_data

H = 8


# ---------------------------------------------------------------------------------------------------------------
# fixtures: one synthetic panel, four record sets, four backtests
# ---------------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def panel(tmp_path_factory: pytest.TempPathFactory) -> tuple[WeeklyArrays, Config]:
    cfg = load_config(root=Path(tmp_path_factory.mktemp("tracks")))
    step_data(cfg, download=False, bundle=make_bundle(n_items=5, n_weeks=170, seed=7, partial_days=2))
    return load_arrays(cfg), cfg


def _record(
    key: tuple[str, str],
    start: int,
    end: int,
    disc: float | None,
    known: int,
    action: str,
    source: str,
    rid: str,
) -> dict[str, object]:
    return {
        "item_id": key[0],
        "state_id": key[1],
        "start_idx": start,
        "end_idx": end,
        "discount_pct": disc,
        "known_from_idx": known,
        "known_from_date": f"2014-01-{1 + known % 28:02d}",
        "action": action,
        "source": source,
        "record_id": rid,
        "information_set": "I1_synthetic_calendar" if source == "retailer_feed" else "I2_synthetic_email",
    }


def make_records(arr: WeeklyArrays, cfg: Config, variant: str = "base") -> pd.DataFrame:
    """SYNTHETIC calendar promotions inside the dev window, plus email revisions and cancellations.

    variant 'changed': every discount, date, revision and cancellation differs from 'base'.
    variant 'early': the 'base' records with known_from moved to week 1 (artificially early advance knowledge).
    """
    win = make_windows(arr.W, cfg)
    keys = [tuple(k) for k in arr.keys[["item_id", "state_id"]].to_numpy()]
    first = win.dev[0] + 2  # week_idx of the first dev target
    recs: list[dict[str, object]] = []
    for j, key in enumerate(keys):
        for k in range(3):
            s = first + 3 + 9 * k + j
            if variant == "changed":
                s += 2
            disc = 20.0 if variant != "changed" else 45.0
            recs.append(_record(key, s, s + 1, disc, s - 8, "new", "retailer_feed", f"cal:{j}:{k}"))
            if k == 1:  # a later email revision: new dates and discount
                d2, e2 = (35.0, s + 2) if variant != "changed" else (10.0, s + 3)
                recs.append(_record(key, s, e2, d2, s - 3, "revise", "email", f"em:rev:{j}:{k}"))
            if k == 2 and (j % 2 == 0) == (
                variant != "changed"
            ):  # cancellations on different keys per variant
                recs.append(_record(key, s, s + 1, None, s - 2, "cancel", "email", f"em:can:{j}:{k}"))
    df = pd.DataFrame(recs)
    if variant == "early":
        df["known_from_idx"] = 1
    return df


def _backtest(
    arr: WeeklyArrays, cfg: Config, records: pd.DataFrame | None
) -> tuple[BacktestResult, dict[str, str]]:
    res = run_backtest(arr, cfg, "dev", records, with_statsforecast=False)
    choice = forward_champion(res, cfg, make_windows(arr.W, cfg).dev_end, allow_missing=True)
    return res, choice


@pytest.fixture(scope="module")
def runs(panel: tuple[WeeklyArrays, Config]) -> dict[str, tuple[BacktestResult, dict[str, str]]]:
    arr, cfg = panel
    sets: dict[str, pd.DataFrame | None] = {
        "none": None,
        "base": make_records(arr, cfg, "base"),
        "changed": make_records(arr, cfg, "changed"),
        "early": make_records(arr, cfg, "early"),
    }
    return {name: _backtest(arr, cfg, rec) for name, rec in sets.items()}


def _assert_track_a_identical(
    a: tuple[BacktestResult, dict[str, str]], b: tuple[BacktestResult, dict[str, str]]
):
    ra, ca = a
    rb, cb = b
    assert ca == cb, "champion choice changed"
    for model in TRACK_A_MODELS:
        if model in ra.forecasts:
            assert np.array_equal(ra.forecasts[model], rb.forecasts[model], equal_nan=True), model
    for model in ("lgbm", "champion"):
        assert np.array_equal(ra.p10[model], rb.p10[model], equal_nan=True), f"p10 {model}"
        assert np.array_equal(ra.p90[model], rb.p90[model], equal_nan=True), f"p90 {model}"
        if model in ra.final_offsets:
            assert np.array_equal(ra.final_offsets[model], rb.final_offsets[model]), f"calibration {model}"
    assert ra.feature_importance == rb.feature_importance, "LightGBM training changed"
    for field in ("scored", "segment", "abc", "xyz", "promo_target"):
        assert np.array_equal(getattr(ra, field), getattr(rb, field)), field
    for field in ("actual", "price_target"):  # float arrays with NaN outside the data
        assert np.array_equal(getattr(ra, field), getattr(rb, field), equal_nan=True), field
    assert pass_bars(ra) == pass_bars(rb)
    pd.testing.assert_frame_equal(fva_table(ra), fva_table(rb))
    pd.testing.assert_frame_equal(overall_table(ra), overall_table(rb))
    present = [m for m in TRACK_A_MODELS if m in ra.forecasts]
    pd.testing.assert_frame_equal(by_slice(ra, present), by_slice(rb, present))
    pd.testing.assert_frame_equal(by_block(ra, ["snaive", "champion"]), by_block(rb, ["snaive", "champion"]))


# ---------------------------------------------------------------------------------------------------------------
# A-C: Track A is invariant to the synthetic records
# ---------------------------------------------------------------------------------------------------------------
def test_a_removing_all_synthetic_records_leaves_track_a_unchanged(runs):
    assert runs["base"][0].known_promo.any(), "fixture must give Track B something to use"
    _assert_track_a_identical(runs["none"], runs["base"])


def test_b_changing_discounts_dates_revisions_and_cancels_leaves_track_a_unchanged(runs):
    assert not np.array_equal(runs["base"][0].known_promo, runs["changed"][0].known_promo)
    _assert_track_a_identical(runs["base"], runs["changed"])


def test_c_artificially_early_known_from_cannot_influence_track_a(runs):
    # early advance knowledge exposes promo cells at origins where the base records were not yet known
    assert (runs["early"][0].known_promo & ~runs["base"][0].known_promo).any()
    _assert_track_a_identical(runs["none"], runs["early"])


# ---------------------------------------------------------------------------------------------------------------
# D: the I0 planner proxy never receives promotional uplift
# ---------------------------------------------------------------------------------------------------------------
def test_d_planner_proxy_i0_never_receives_synthetic_uplift(runs, panel):
    arr, cfg = panel
    pp = cfg.settings.forecast.planner_proxy
    res = runs["early"][0]
    known = res.known_promo
    assert known.any()
    i0 = res.forecasts["planner_proxy_i0"]
    hist = res.forecasts["planner_proxy"]  # Track B, historical definition
    origins = [int(t) for t in res.origins]
    no_promo = bl.planner_proxy(
        arr,
        origins,
        H,
        res.forecasts["snaive"],
        np.zeros_like(known),
        pp.growth_window_weeks,
        pp.growth_clip,
        9.9,
    )
    assert np.array_equal(
        i0, no_promo
    )  # identical to the rule with no promo week at all, whatever the uplift
    assert np.array_equal(i0[~known], hist[~known])
    lifted = known & (i0 > 0)
    assert lifted.any() and np.allclose(hist[lifted], i0[lifted] * (1 + pp.promo_uplift))
    for name in ("none", "base", "changed"):
        assert np.array_equal(runs[name][0].forecasts["planner_proxy_i0"], i0)


# ---------------------------------------------------------------------------------------------------------------
# E: Track B still runs the scenario and reacts to revisions and cancellations
# ---------------------------------------------------------------------------------------------------------------
def test_e_track_b_reacts_to_revisions_and_cancellations(panel):
    arr, cfg = panel
    win = make_windows(arr.W, cfg)
    key = tuple(arr.keys[["item_id", "state_id"]].iloc[0])
    s = win.dev[0] + 12
    new = _record(key, s, s + 1, 20.0, s - 8, "new", "retailer_feed", "cal:1")
    rev = _record(key, s, s + 3, 35.0, s - 4, "revise", "email", "em:rev")
    can = _record(key, s, s + 3, None, s - 2, "cancel", "email", "em:can")
    ev = pd.DataFrame([new, rev, can])
    # origins (positions) where only the calendar, then the revision, then the cancel is known; target s is h = s-T-1
    # a record known in week k is usable from origin position k - 1
    t_new, t_rev, t_can = s - 7, s - 5, s - 2
    ratio, promo = build_known(arr, ev, [t_new, t_rev, t_can], H)
    i = 0
    weeks = {
        o: [T + h + 1 for h in range(1, H + 1) if promo[i, o, h - 1]]
        for o, T in enumerate([t_new, t_rev, t_can])
    }
    assert weeks[0] == [s, s + 1]  # calendar record
    assert weeks[1] == [s, s + 1, s + 2, s + 3]  # revision extends the promotion
    assert np.isclose(ratio[i, 1, s - t_rev - 2], 0.65)  # revised discount 35%
    assert weeks[2] == []  # cancelled
    # the historical planner proxy and the signal forecast follow the known cells; I0 does not
    snaive = np.ones((arr.n, 3, H))
    pp = cfg.settings.forecast.planner_proxy
    hist = bl.planner_proxy(
        arr, [t_new, t_rev, t_can], H, snaive, promo, pp.growth_window_weeks, pp.growth_clip, 0.3
    )
    i0 = bl.planner_proxy_i0(arr, [t_new, t_rev, t_can], H, snaive, pp.growth_window_weeks, pp.growth_clip)
    assert np.allclose(hist[promo], i0[promo] * 1.3) and np.array_equal(hist[~promo], i0[~promo])


def test_e_track_b_scenario_outputs_change_with_the_records_and_are_labeled(runs):
    base, changed = runs["base"][0], runs["changed"][0]
    assert not np.array_equal(base.forecasts["planner_proxy"], changed.forecasts["planner_proxy"])
    assert not np.array_equal(base.known_promo, changed.known_promo)
    for t in (overall_table(base, track="B"), fva_table_track_b(base), signal_lift_table(base)):
        assert (t["information_label"] == SYNTHETIC_ADVANCE_LABEL).all() and (
            t["track"] == "B_synthetic_scenario"
        ).all()
    assert set(overall_table(base, track="B")["model"]) <= set(TRACK_B_MODELS)
    sl = by_slice(base, ["champion_signal"], signal_slice=True)
    assert (
        "signal_week" in set(sl["dimension"]) and (sl["information_label"] == SYNTHETIC_ADVANCE_LABEL).all()
    )


# ---------------------------------------------------------------------------------------------------------------
# F: Track B cannot enter Track A ranking, pass/fail or model selection
# ---------------------------------------------------------------------------------------------------------------
def _select(res: BacktestResult, candidates: list[str] | None = None) -> dict[str, str]:
    """Forward selection at the final development boundary (eval plan v2.4 14.6)."""
    sel = load_config().settings.forecast.selection
    final = int(res.target_positions()[res.window == "dev"].max())
    cands = candidates or [c for c in sel.candidates if c in res.forecasts]
    return choice_at(res, final, cands, sel)[0]


def test_f_track_b_values_cannot_move_track_a_outputs(runs):
    res, choice = runs["base"]
    before = (pass_bars(res), fva_table(res), overall_table(res), _select(res))
    present = [m for m in TRACK_B_MODELS if m in res.forecasts]
    assert len(present) >= 4
    for model in present:  # overwrite every Track B forecast with nonsense
        res.forecasts[model] = np.full_like(res.forecasts[model], 1e6)
    after = (pass_bars(res), fva_table(res), overall_table(res), _select(res))
    assert before[0] == after[0] and before[3] == after[3] == choice
    pd.testing.assert_frame_equal(before[1], after[1])
    pd.testing.assert_frame_equal(before[2], after[2])
    assert set(overall_table(res)["model"]) <= set(TRACK_A_MODELS)
    assert set(fva_table(res)["from"]) | set(fva_table(res)["to"]) <= set(TRACK_A_MODELS)
    assert "signal_week" not in set(by_slice(res, ["champion"])["dimension"])
    assert set(rob.KEY_MODELS) <= set(TRACK_A_MODELS)


@pytest.mark.parametrize("model", TRACK_B_MODELS)
def test_f_selection_and_significance_reject_track_b_models(runs, model):
    res, _ = runs["none"]
    with pytest.raises(IneligibleInformationSetError):
        _select(res, ["snaive", model])
    with pytest.raises(IneligibleInformationSetError):
        rob.paired_bootstrap(res, model, "snaive", n_boot=10)


# ---------------------------------------------------------------------------------------------------------------
# G: explicit failure when an ineligible information set is requested for a primary evaluation
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "info", ["I1_synthetic_calendar", "I2_synthetic_email", "I1_synthetic_calendar+I2_synthetic_email"]
)
def test_g_primary_evaluation_rejects_synthetic_information_sets(info):
    with pytest.raises(IneligibleInformationSetError, match="not eligible"):
        require_primary_information_set(info)


def test_g_primary_accepts_i0_and_rejects_unregistered_models():
    require_primary_information_set("I0")
    require_primary(TRACK_A_MODELS)
    with pytest.raises(IneligibleInformationSetError, match="no registered information set"):
        require_primary(["champion_with_new_signal"])


def test_g_pass_bars_refuse_a_result_without_the_i0_benchmark(runs):
    res, _ = runs["none"]
    stale = BacktestResult(
        **{**res.__dict__, "forecasts": {k: v for k, v in res.forecasts.items() if k != "planner_proxy_i0"}}
    )
    with pytest.raises(KeyError, match="re-run the backtest"):
        pass_bars(stale)
