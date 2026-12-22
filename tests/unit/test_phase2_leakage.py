"""Phase 2 remediation, Checkpoint B: temporal leakage (eval plan v2.4 14.2, 14.15; ADR-020/021/022/024).

SYNTHETIC M5-shaped data only. Registered positions are scaled to the synthetic panel (130 weeks; cutoff = 130 - 13).

Acceptance tests covered here (14.15): 1 final offsets and cycle P10/P90 under post-cutoff perturbation; 2 dev targets
under post-cutoff perturbation; 4 feature vintage; 5 selection maturity; 6 dev loader guard and sentinel values; 9
missing predictions fail; 10 persisted categorical mapping; 11 ABC revenue reconciles to raw revenue. Plus the
calibration mutation test of 14.7 and regression tests that reproduce the old defects (P2-01, P2-03, P2-17).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

from mfa.config import Config, load_config
from mfa.demand_forecasting.backtest import (
    IncompleteForecastError,
    calibrate_blocks,
    make_windows,
    require_complete,
    run_backtest,
)
from mfa.demand_forecasting.champion import choice_at, fixed_champion, forward_champion
from mfa.demand_forecasting.conformal import apply_interval_offsets, cqr_offsets, matured
from mfa.demand_forecasting.segment import SEGMENT_CODES, UnknownSegmentError, encode_segments
from mfa.feature_engineering.build import FEATURES_C, FeatureCache, make_codes, origin_rows, segment_at
from mfa.ingestion.adapters.base import RawBundle
from mfa.ingestion.dev_window import (
    DevWindowViolation,
    assert_dev_only,
    build_dev_database,
    load_dev_arrays,
    load_dev_frames,
)
from mfa.ingestion.synthetic import make_bundle
from mfa.pipeline import load_arrays, step_data

N_WEEKS = 130
H = 8


def scaled_config(root: Path) -> Config:
    """Default config with the registered positions scaled to the synthetic panel (cutoff 117 = 130 - 13)."""
    cfg = load_config(root=root)
    bt = cfg.settings.backtest.model_copy(update={"registered_weeks": N_WEEKS})
    return cfg.model_copy(update={"settings": cfg.settings.model_copy(update={"backtest": bt})})


def write_raw(cfg: Config, bundle: RawBundle) -> None:
    raw = cfg.path("raw")
    raw.mkdir(parents=True, exist_ok=True)
    bundle.sales.to_csv(raw / "sales_train_evaluation.csv", index=False)
    cal = bundle.calendar.copy()
    cal["date"] = pd.to_datetime(cal["date"]).dt.strftime("%Y-%m-%d")
    cal.to_csv(raw / "calendar.csv", index=False)
    bundle.prices.to_csv(raw / "sell_prices.csv", index=False)


def day_weeks(bundle: RawBundle) -> tuple[list[str], np.ndarray]:
    dcols = [c for c in bundle.sales.columns if c.startswith("d_")]
    return dcols, np.arange(len(dcols)) // 7


def plant_after(bundle: RawBundle, pos: int, seed: int = 3) -> RawBundle:
    """Sentinel / perturbation: change every sale and price after week position `pos` (huge values, removed and new
    prices, zero runs), keeping the calendar (calendar information is known in advance)."""
    rng = np.random.default_rng(seed)
    sales = bundle.sales.copy()
    dcols, wk = day_weeks(bundle)
    after = [c for c, w in zip(dcols, wk, strict=True) if w > pos]
    vals = rng.poisson(rng.uniform(0, 50, size=(len(sales), 1)), size=(len(sales), len(after))).astype(float)
    vals[: len(sales) // 2, :21] = 0
    vals[-1, -3:] = 99_999.0  # sentinel
    sales[after] = vals
    prices = bundle.prices.copy()
    first_wk = int(bundle.calendar["wm_yr_wk"].min())
    later = prices["wm_yr_wk"] - first_wk > pos
    prices.loc[later, "sell_price"] = (
        prices.loc[later, "sell_price"] * rng.choice([0.3, 1.0, 3.0], later.sum())
    ).round(2)
    drop = later & (rng.random(len(prices)) < 0.3)
    return RawBundle(sales=sales, calendar=bundle.calendar, prices=prices[~drop].reset_index(drop=True))


@pytest.fixture(scope="module")
def bundle() -> RawBundle:
    return make_bundle(n_items=6, n_weeks=N_WEEKS, seed=11, partial_days=3)


def _dev_build(root: Path, b: RawBundle) -> tuple[Config, dict[str, object]]:
    cfg = scaled_config(root)
    write_raw(cfg, b)
    return cfg, build_dev_database(cfg)


@pytest.fixture(scope="module")
def dev_pair(tmp_path_factory, bundle):
    """Development databases from the original raw files and from raw files with sentinels after the cutoff."""
    cut_pos = N_WEEKS - 13 - 1  # position 116
    a = _dev_build(tmp_path_factory.mktemp("dev_a"), bundle)
    b = _dev_build(tmp_path_factory.mktemp("dev_b"), plant_after(bundle, cut_pos))
    return a, b, cut_pos


# --- acceptance test 6: loader guard and sentinel ------------------------------------------------------------------
def test_dev_database_reads_nothing_after_the_cutoff(dev_pair):
    (cfg_a, sum_a), (cfg_b, sum_b), cut_pos = dev_pair
    assert sum_a["cutoff_week_idx"] == cut_pos + 1 == 117
    assert sum_a["raw_dev_content_sha256"] == sum_b["raw_dev_content_sha256"]  # sentinels were never read
    fa, fb = load_dev_frames(cfg_a), load_dev_frames(cfg_b)
    for t in (
        "sales_weekly",
        "availability_runs",
        "availability_run_weeks",
        "price_episodes",
        "calendar_weekly",
    ):
        pd.testing.assert_frame_equal(fa[t], fb[t], check_like=False)
    assert int(fa["sales_weekly"]["week_idx"].max()) == 117
    assert len(fa["calendar_weekly"]) == N_WEEKS  # calendar for every registered position


def test_sentinels_reach_no_backtest_output(dev_pair):
    (cfg_a, _), (cfg_b, _), cut_pos = dev_pair
    arr_a, arr_b = load_dev_arrays(cfg_a), load_dev_arrays(cfg_b)
    assert arr_a.W == N_WEEKS and arr_a.observed_until == cut_pos
    ra = run_backtest(arr_a, cfg_a, "dev", None, with_statsforecast=False, track_b=False)
    rb = run_backtest(arr_b, cfg_b, "dev", None, with_statsforecast=False, track_b=False)
    for k in ra.forecasts:
        assert np.array_equal(ra.forecasts[k], rb.forecasts[k], equal_nan=True), k
    assert np.array_equal(ra.actual, rb.actual, equal_nan=True)
    assert np.array_equal(ra.scored, rb.scored)
    for k in ra.final_offsets:
        assert np.array_equal(ra.final_offsets[k], rb.final_offsets[k])


def test_loader_guard_rejects_observed_values_after_the_cutoff(dev_pair):
    (cfg_a, _), _, cut_pos = dev_pair
    arr = load_dev_arrays(cfg_a)
    assert_dev_only(arr, cut_pos)
    leaked = arr.y_raw.copy()
    leaked[0, cut_pos + 2] = 5.0
    with pytest.raises(DevWindowViolation, match="units"):
        assert_dev_only(replace(arr, y_raw=leaked), cut_pos)
    price = arr.price.copy()
    price[1, cut_pos + 1] = 3.0
    with pytest.raises(DevWindowViolation, match="price"):
        assert_dev_only(replace(arr, price=price), cut_pos)
    with pytest.raises(ValueError, match="development cutoff"):
        arr.at(cut_pos + 1)
    con = duckdb.connect(str(cfg_a.path("dev_duckdb")))
    con.execute(
        "UPDATE sales_weekly SET week_idx = 118 WHERE week_idx = 117 AND item_id = (SELECT MIN(item_id) FROM sales_weekly)"
    )
    con.close()
    with pytest.raises(DevWindowViolation, match="week_idx 118"):
        load_dev_frames(cfg_a)
    con = duckdb.connect(str(cfg_a.path("dev_duckdb")))
    con.execute("UPDATE sales_weekly SET week_idx = 117 WHERE week_idx = 118")
    con.close()


# --- acceptance test 11: ABC revenue reconciles to raw revenue ----------------------------------------------------
def test_observed_revenue_reconciles_to_independent_raw_revenue(dev_pair, bundle):
    (cfg_a, _), _, cut_pos = dev_pair
    sw = load_dev_frames(cfg_a)["sales_weekly"]
    dcols, wk = day_weeks(bundle)
    long = bundle.sales.melt(
        id_vars=["item_id", "store_id", "state_id"], value_vars=dcols, var_name="d", value_name="u"
    )
    long["pos"] = long["d"].map(dict(zip(dcols, wk, strict=True)))
    long = long[long["pos"] <= cut_pos]
    first_wk = int(bundle.calendar["wm_yr_wk"].min())
    st = long.groupby(["item_id", "store_id", "state_id", "pos"], as_index=False)["u"].sum()
    st["wm_yr_wk"] = first_wk + st["pos"]
    st = st.merge(bundle.prices, on=["item_id", "store_id", "wm_yr_wk"], how="inner")
    st["rev"] = st["u"] * st["sell_price"]
    want = st.groupby(["item_id", "state_id", "wm_yr_wk"])["rev"].sum()
    got = sw.set_index(["item_id", "state_id", "wm_yr_wk"])["observed_revenue"]
    joined = got.to_frame().join(want, how="left").fillna(0.0)
    np.testing.assert_allclose(joined["observed_revenue"], joined["rev"], rtol=1e-9, atol=1e-6)
    assert float(got.sum()) == pytest.approx(float(want.sum()), rel=1e-9)


# --- production path (full arrays): acceptance tests 1 and 2, regressions for P2-01 and P2-03 ----------------------
@pytest.fixture(scope="module")
def full_pair(tmp_path_factory, bundle):
    cut_pos = N_WEEKS - 13 - 1
    out = []
    for name, b in (("a", bundle), ("b", plant_after(bundle, cut_pos, seed=5))):
        cfg = scaled_config(Path(tmp_path_factory.mktemp(f"full_{name}")))
        step_data(cfg, download=False, bundle=b)
        out.append((load_arrays(cfg), cfg))
    return out, cut_pos


@pytest.fixture(scope="module")
def full_runs(full_pair):
    (pairs, cut_pos) = full_pair
    res = []
    for arr, cfg in pairs:
        r = run_backtest(arr, cfg, "dev", None, with_statsforecast=False, track_b=False)
        forward_champion(r, cfg, make_windows(arr.W, cfg).dev_end, allow_missing=True)
        res.append(r)
    return res, pairs, cut_pos


def test_final_offsets_and_cycle_intervals_identical_under_post_cutoff_perturbation(full_runs):
    (ra, rb), pairs, cut_pos = full_runs
    for k in ("lgbm", "champion"):
        assert np.array_equal(ra.final_offsets[k], rb.final_offsets[k]), k
    cyc = []
    for (arr, cfg), dev in zip(pairs, (ra, rb), strict=True):
        c = run_backtest(
            arr,
            cfg,
            "cycle",
            None,
            with_statsforecast=False,
            initial_offsets=dev.final_offsets,
            cycle_origin=cut_pos,
            track_b=False,
        )
        fixed_champion(c, cfg, dev.champion_choices[cut_pos], history=dev)
        cyc.append(c)
    for k in ("lgbm", "champion"):
        assert np.array_equal(cyc[0].p10[k], cyc[1].p10[k]) and np.array_equal(
            cyc[0].p90[k], cyc[1].p90[k]
        ), k
    assert np.isnan(cyc[0].actual).all()  # the cycle reads no outcome after its origin


def test_dev_targets_identical_under_post_cutoff_perturbation(full_runs):
    (ra, rb), _, _ = full_runs
    for f in ("actual", "actual_est", "scored", "eligible", "stockout_target", "promo_target"):
        x, y = getattr(ra, f), getattr(rb, f)
        m = ra.scored
        assert np.array_equal(np.where(m, x, 0), np.where(m, y, 0), equal_nan=True), f
    assert ra.scoring_vintage == rb.scoring_vintage == 116


def test_regression_old_final_offset_mask_used_unmatured_cells(full_runs):
    """P2-01: the as-built mask took every realized cell of the last block (targets up to the data end); with the
    maturity rule the offsets cannot change when post-cutoff outcomes change. Reproduce the old mask and show it moves."""
    (ra, rb), _, _cut_pos = full_runs
    old = []
    for r in (ra, rb):
        last_b = int(r.block.max())
        m = (r.block == last_b)[None, :, None] & np.isfinite(r.actual)
        hidx = np.broadcast_to(np.arange(1, r.H + 1)[None, None, :], m.shape)[m]
        old.append(cqr_offsets(r.actual[m], r.raw_p10["lgbm"][m], r.raw_p90["lgbm"][m], hidx, r.H, 0.8).q)
    assert not np.array_equal(old[0], old[1])  # the defect: post-cutoff actuals moved the final offsets


def straddling_run(bundle: RawBundle, pos: int, extend: bool) -> RawBundle:
    """A zero run that starts 10 days before the end of week `pos` on the fastest store-series; it either ends right
    after the cutoff (sales resume) or continues 30 days (it becomes an extended zero-sales period, so the
    imputation of its pre-cutoff days is withdrawn in the latest vintage)."""
    sales = bundle.sales.copy()
    dcols, wk = day_weeks(bundle)
    last_day = int(np.nonzero(wk == pos)[0].max())
    row = int(sales[dcols].to_numpy().mean(axis=1).argmax())
    before = dcols[last_day - 9 : last_day + 1]
    sales.loc[row, before] = 0.0
    after = dcols[last_day + 1 : last_day + 31]
    sales.loc[row, after] = 0.0 if extend else 6.0
    return RawBundle(sales=sales, calendar=bundle.calendar, prices=bundle.prices)


def test_regression_latest_vintage_estimates_differ_from_dev_end_vintage(tmp_path_factory, bundle):
    """P2-03: the as-built secondary target used the latest estimates (as of the data end). At the dev-end vintage the
    estimate cannot depend on later data; at the latest vintage it can."""
    cut_pos = N_WEEKS - 13 - 1
    arrs = []
    for name, ext in (("a", False), ("b", True)):
        cfg = scaled_config(Path(tmp_path_factory.mktemp(f"vint_{name}")))
        step_data(cfg, download=False, bundle=straddling_run(bundle, cut_pos, ext))
        arrs.append(load_arrays(cfg))
    va, vb = (a.at(cut_pos).y_est[:, : cut_pos + 1] for a in arrs)
    assert np.array_equal(va, vb, equal_nan=True)
    la, lb = (a.y_est[:, : cut_pos + 1] for a in arrs)
    assert not np.array_equal(
        la, lb, equal_nan=True
    )  # latest vintage: revised by what happened after the cutoff


# --- acceptance test 4: feature vintage (P2-17) -------------------------------------------------------------------
def test_training_features_at_t_unchanged_when_data_after_t_changes(tmp_path_factory, bundle):
    t = 90
    out = []
    for name, b in (("a", bundle), ("b", plant_after(bundle, t, seed=8))):
        cfg = scaled_config(Path(tmp_path_factory.mktemp(f"fv_{name}")))
        step_data(cfg, download=False, bundle=b)
        arr = load_arrays(cfg)
        out.append(FeatureCache(arr, make_codes(arr), 52, 1.32, 0.49, H))
    for origin in (70, 80, 90):
        assert np.array_equal(out[0].rows(origin), out[1].rows(origin), equal_nan=True), origin
    # regression: the as-built training matrix computed origin-t rows from the snapshot at T0 = 100; with data in
    # (90, 100] changed, those rows differ for availability-derived columns
    a0, b0 = out[0].arr.at(100), out[1].arr.at(100)
    codes = make_codes(out[0].arr)
    hs = list(range(1, H + 1))
    Xa = origin_rows(a0, a0.cumsum(), codes, 90, hs, segment_at(a0, 90, 52, 1.32, 0.49), names=FEATURES_C)
    Xb = origin_rows(b0, b0.cumsum(), codes, 90, hs, segment_at(b0, 90, 52, 1.32, 0.49), names=FEATURES_C)
    cache_rows = out[0].rows(90).reshape(-1, len(FEATURES_C))
    assert not (np.array_equal(Xa, Xb, equal_nan=True) and np.array_equal(Xa, cache_rows, equal_nan=True))


# --- acceptance test 5: selection maturity; 14.7 calibration mutation test ----------------------------------------
def test_selection_at_b_unchanged_when_unmatured_outcomes_change(full_runs):
    (ra, _), _, _ = full_runs
    sel = load_config().settings.forecast.selection
    cands = [c for c in sel.candidates if c in ra.forecasts]
    for b in (100, 108, 116):
        before, _ = choice_at(ra, b, cands, sel)
        late = ~matured(ra.origins, ra.H, b)[None] | (ra.origins >= b)[None, :, None]
        late = np.broadcast_to(late, ra.actual.shape)
        mutated = replace(ra, actual=np.where(late, ra.actual * 50 + 7, ra.actual))
        mutated.forecasts = {k: np.where(late, v * 0.01, v) for k, v in ra.forecasts.items()}
        after, _ = choice_at(mutated, b, cands, sel)
        assert before == after, b


def test_calibration_detects_unmatured_residuals(full_runs):
    (ra, _), _, _ = full_runs
    blocks = sorted({int(b) for b in ra.block})
    elig = ra.eligible
    args = (ra.origins, ra.block, blocks)
    base = calibrate_blocks(*args, ra.actual, elig, ra.raw_p10["lgbm"], ra.raw_p90["lgbm"], ra.H, 0.8, 200)
    b = blocks[2]
    prev = (ra.block == blocks[1])[None, :, None] & ~matured(ra.origins, ra.H, b)[None]
    prev = np.broadcast_to(prev, ra.actual.shape)
    mutated_actual = np.where(prev, ra.actual + 1000.0, ra.actual)
    mut = calibrate_blocks(
        *args, mutated_actual, elig, ra.raw_p10["lgbm"], ra.raw_p90["lgbm"], ra.H, 0.8, 200
    )
    q_base = [r["q"] for r in base[3] if r["block"] == b]
    q_mut = [r["q"] for r in mut[3] if r["block"] == b]
    assert q_base == q_mut  # unmatured residuals of the previous block never reach block b's offsets
    # a calibration that DID use them (no maturity rule) gives different offsets: the mutation is detectable
    m_all = (ra.block == blocks[1])[None, :, None] & elig & np.isfinite(ra.actual)
    hidx = np.broadcast_to(np.arange(1, ra.H + 1)[None, None, :], m_all.shape)[m_all]
    leaky = cqr_offsets(
        mutated_actual[m_all], ra.raw_p10["lgbm"][m_all], ra.raw_p90["lgbm"][m_all], hidx, ra.H, 0.8, 200
    )
    assert not np.allclose(leaky.q, q_base[0])


def test_offsets_never_force_the_point_and_collapse_crossings():
    lo, hi = np.array([5.0, 10.0, 2.0]), np.array([8.0, 12.0, 3.0])
    new_lo, new_hi, crossed = apply_interval_offsets(lo, hi, np.array([0, 1, 2]), np.array([1.0, -3.0, 0.0]))
    np.testing.assert_allclose(new_lo, [4.0, 11.0, 2.0])
    np.testing.assert_allclose(new_hi, [9.0, 11.0, 3.0])
    assert crossed.tolist() == [False, True, False]


def test_sparse_horizons_use_the_pooled_quantile():
    rng = np.random.default_rng(0)
    h = np.r_[np.ones(300, dtype=int), np.full(20, 2)]
    a = rng.normal(0, 1, h.size)
    offs = cqr_offsets(a, np.full(h.size, -1.0), np.full(h.size, 1.0), h, 2, 0.8, min_rows=200)
    assert offs.pooled.tolist() == [False, True] and offs.n.tolist() == [300, 20]


# --- acceptance tests 9 and 10 --------------------------------------------------------------------------------------
def test_missing_or_non_finite_eligible_predictions_fail(full_runs):
    (ra, _), _, _ = full_runs
    m = ra.scored
    require_complete(ra.forecasts, m, ["snaive", "lgbm", "champion"])
    bad = dict(ra.forecasts)
    bad["lgbm"] = ra.forecasts["lgbm"].copy()
    idx = np.argwhere(m)[0]
    bad["lgbm"][tuple(idx)] = np.nan
    with pytest.raises(IncompleteForecastError, match="lgbm"):
        require_complete(bad, m, ["lgbm"])
    with pytest.raises(IncompleteForecastError, match="no forecasts"):
        require_complete(ra.forecasts, m, ["ets_missing"])
    sel = load_config().settings.forecast.selection
    mutated = replace(ra, forecasts=bad)
    with pytest.raises(IncompleteForecastError):
        choice_at(mutated, int(ra.origins.max()) + 1, ["snaive", "lgbm"], sel)


def test_segment_mapping_is_persisted_and_unknown_labels_raise(full_runs):
    assert SEGMENT_CODES == {
        "smooth": 0,
        "erratic": 1,
        "intermittent": 2,
        "lumpy": 3,
        "insufficient_evidence": 4,
        "inactive_52w": 5,
        "not_launched": 6,
    }
    np.testing.assert_array_equal(
        encode_segments(np.array(["lumpy", "not_launched"], dtype=object)), [3.0, 6.0]
    )
    with pytest.raises(UnknownSegmentError):
        encode_segments(np.array(["npi"], dtype=object))
    (ra, _), _, _ = full_runs
    assert set(ra.category_codes) == {"cat_id", "dept_id", "state_id"}
    assert set(np.unique(ra.pattern)) <= set(SEGMENT_CODES)


def test_registered_positions_do_not_move_with_truncated_input(dev_pair):
    (cfg_a, _), _, cut_pos = dev_pair
    arr = load_dev_arrays(cfg_a)
    win = make_windows(arr.W, cfg_a)
    assert win.dev_end == cut_pos and arr.W == N_WEEKS
    assert win.block_starts == [cut_pos - 48 + 8 * i for i in range(6)]
    bad_cfg = scaled_config(cfg_a.root)
    bt = bad_cfg.settings.backtest.model_copy(update={"registered_weeks": N_WEEKS + 1})
    bad_cfg = bad_cfg.model_copy(update={"settings": bad_cfg.settings.model_copy(update={"backtest": bt})})
    with pytest.raises(ValueError, match="registered"):
        run_backtest(arr, bad_cfg, "dev", None, with_statsforecast=False, track_b=False)
