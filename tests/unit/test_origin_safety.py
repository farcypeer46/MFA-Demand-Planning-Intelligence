"""Origin safety OS-1..OS-7 (ADR-011 amendment 1, ADR-016/017) on SYNTHETIC M5-shaped data.

Each test builds the full Layer 1 store twice: once from the original raw bundle and once with everything after the
origin changed (perturbation) or removed (truncation). What a forecast, a training set, a segmentation, a baseline or
an agent view sees at origin T must be identical. Calendar facts and SYNTHETIC advance information are kept.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from mfa.config import load_config
from mfa.demand_forecasting import baselines as bl
from mfa.demand_forecasting.backtest import build_known, training_matrix
from mfa.feature_engineering.arrays import WeeklyArrays, with_history
from mfa.feature_engineering.build import make_codes, origin_rows, segment_at, statistical_known
from mfa.ingestion import promo_episodes as pe
from mfa.ingestion.adapters.base import RawBundle
from mfa.ingestion.synthetic import make_bundle
from mfa.model_validation.eval_forecast import SLICE_CONCEPT
from mfa.pipeline import load_arrays, step_data
from mfa.store import connect, refresh_views

ORIGINS = [60, 80, 100, 115]
H = 8


def _week_of_day(bundle: RawBundle) -> np.ndarray:
    dcols = [c for c in bundle.sales.columns if c.startswith("d_")]
    return np.arange(len(dcols)) // 7  # synthetic weeks start on day 0 (Saturday, like M5)


def perturb_after(bundle: RawBundle, T: int, seed: int = 1) -> RawBundle:
    """Change every sale and price after week position T (new zero runs, cuts, removed prices, recoveries)."""
    rng = np.random.default_rng(seed)
    sales = bundle.sales.copy()
    dcols = [c for c in sales.columns if c.startswith("d_")]
    after = [c for c, w in zip(dcols, _week_of_day(bundle), strict=True) if w > T]
    vals = rng.poisson(rng.uniform(0, 6, size=(len(sales), 1)), size=(len(sales), len(after))).astype(float)
    vals[: len(sales) // 2, :35] = 0  # long zero runs right after the origin
    sales[after] = vals
    prices = bundle.prices.copy()
    first_wk = int(bundle.calendar["wm_yr_wk"].min())
    later = prices["wm_yr_wk"] - first_wk > T
    prices.loc[later, "sell_price"] = (
        prices.loc[later, "sell_price"] * rng.choice([0.5, 1.0, 1.4], later.sum())
    ).round(2)
    drop = later & (rng.random(len(prices)) < 0.2)
    return RawBundle(sales=sales, calendar=bundle.calendar, prices=prices[~drop].reset_index(drop=True))


def truncate_after(bundle: RawBundle, T: int) -> RawBundle:
    """Remove every sale day and price after week position T (the data a planner had at the end of week T)."""
    dcols = [c for c in bundle.sales.columns if c.startswith("d_")]
    keep = [c for c, w in zip(dcols, _week_of_day(bundle), strict=True) if w <= T]
    sales = bundle.sales[[c for c in bundle.sales.columns if not c.startswith("d_")] + keep]
    first_wk = int(bundle.calendar["wm_yr_wk"].min())
    prices = bundle.prices[bundle.prices["wm_yr_wk"] - first_wk <= T].reset_index(drop=True)
    return RawBundle(sales=sales, calendar=bundle.calendar, prices=prices)


def _build(root: Path, bundle: RawBundle) -> tuple[WeeklyArrays, object]:
    cfg = load_config(root=root)
    step_data(cfg, download=False, bundle=bundle)
    return load_arrays(cfg), cfg


@pytest.fixture(scope="module")
def base_bundle() -> RawBundle:
    return make_bundle(n_items=6, n_weeks=130, seed=4, partial_days=3)


@pytest.fixture(scope="module")
def base(tmp_path_factory, base_bundle):
    return _build(tmp_path_factory.mktemp("os_base"), base_bundle)


@pytest.fixture(scope="module")
def perturbed(tmp_path_factory, base_bundle):
    return {
        T: _build(tmp_path_factory.mktemp(f"os_p{T}"), perturb_after(base_bundle, T, seed=T)) for T in ORIGINS
    }


SNAPSHOT_FIELDS = ("y", "y_raw", "price", "promo", "price_cut", "on_sale", "stockout_days")


def _same_snapshot(a: WeeklyArrays, b: WeeklyArrays, T: int) -> None:
    for f in SNAPSHOT_FIELDS:
        x, y = getattr(a, f)[:, : T + 1], getattr(b, f)[:, : T + 1]
        assert np.array_equal(x, y, equal_nan=True), f"{f} differs at origin {T}"
    # launch = W (the array width) means "no sale known yet"; compare as "first sale at or before T, else unknown"
    assert np.array_equal(np.minimum(a.launch, T + 1), np.minimum(b.launch, T + 1))
    assert np.array_equal(a.censored, b.censored)


@pytest.mark.parametrize("T", ORIGINS)
def test_os1_snapshot_identical_under_future_perturbation(base, perturbed, T):
    _same_snapshot(base[0].at(T), perturbed[T][0].at(T), T)


@pytest.mark.parametrize("T", ORIGINS)
def test_os1_features_segments_and_baselines_identical(base, perturbed, T):
    arr_a, arr_b = base[0], perturbed[T][0]
    a, b = arr_a.at(T), arr_b.at(T)
    codes = make_codes(arr_a)
    hs = list(range(1, H + 1))
    seg_a, seg_b = segment_at(a, T, 52, 1.32, 0.49), segment_at(b, T, 52, 1.32, 0.49)
    assert np.array_equal(seg_a, seg_b)
    ratio, promo = statistical_known(a, hs)
    Xa = origin_rows(a, a.cumsum(), codes, T, hs, seg_a, ratio, promo)
    Xb = origin_rows(b, b.cumsum(), codes, T, hs, seg_b, ratio, promo)
    assert np.array_equal(Xa, Xb, equal_nan=True)  # calendar facts for target weeks are kept, so equal
    for k, v in bl.simple_baselines(arr_a, [T], H).items():
        assert np.array_equal(v, bl.simple_baselines(arr_b, [T], H)[k]), k
    pa = bl.planner_proxy(
        arr_a,
        [T],
        H,
        bl.simple_baselines(arr_a, [T], H)["snaive"],
        np.zeros((a.n, 1, H)),
        13,
        [0.5, 2.0],
        0.3,
    )
    pb = bl.planner_proxy(
        arr_b,
        [T],
        H,
        bl.simple_baselines(arr_b, [T], H)["snaive"],
        np.zeros((a.n, 1, H)),
        13,
        [0.5, 2.0],
        0.3,
    )
    assert np.array_equal(pa, pb)


@pytest.mark.parametrize("T0", [80, 100, 115])
def test_os1_training_inputs_identical(base, perturbed, T0):
    arr_a, cfg = base
    arr_b = perturbed[T0][0]
    codes = make_codes(arr_a)
    Xa, ya = training_matrix(arr_a, None, codes, T0, cfg)
    Xb, yb = training_matrix(arr_b, None, codes, T0, cfg)
    assert np.array_equal(Xa, Xb, equal_nan=True) and np.array_equal(ya, yb)
    assert np.isfinite(ya).all()  # no target after T0 slips in (it would be NaN in the snapshot)


@pytest.mark.parametrize("T", [80, 115])
def test_os1_truncation_equals_snapshot(tmp_path, base, base_bundle, T):
    """A store built only from data up to week T equals the full store's snapshot at T."""
    trunc, _ = _build(tmp_path, truncate_after(base_bundle, T))
    assert trunc.W == T + 1
    _same_snapshot(base[0].at(T), trunc.at(T), T)


def test_partial_week_days_have_no_effect(tmp_path, base_bundle, base):
    sales = base_bundle.sales.copy()
    dcols = [c for c in sales.columns if c.startswith("d_")]
    tail = dcols[130 * 7 :]  # the 3 days of the incomplete final week
    sales[tail] = 0.0
    other, _ = _build(
        tmp_path, RawBundle(sales=sales, calendar=base_bundle.calendar, prices=base_bundle.prices)
    )
    for f in SNAPSHOT_FIELDS:
        assert np.array_equal(getattr(base[0], f), getattr(other, f), equal_nan=True), f


def test_os2_confirmation_and_markdown_never_before_they_are_observable():
    rng = np.random.default_rng(0)
    price = np.round(10 * rng.choice([1.0, 1.0, 1.0, 0.8, 0.7], size=(50, 60)), 2)
    price[rng.random(price.shape) < 0.05] = np.nan
    from mfa.ingestion.promo import PromoRule

    rule = PromoRule(0.9, 8, 2, 0.95)
    cut, ref = pe.cut_weeks(price, rule)
    ep = pe.episodes(price, cut, ref, rule)
    for T in range(60):
        st = pe.status_at(ep, T)
        conf = st == "confirmed_temporary"
        assert (ep["recovery_pos"].to_numpy()[conf] <= T).all()
        md = np.isin(st, ["markdown_proxy", "unknown_missing_price"])
        assert (ep["j"].to_numpy()[md] + 2 <= T).all()
        assert not (st[ep["k"].to_numpy() > T] != "").any()


def _events(rows: list[tuple]) -> pd.DataFrame:
    return pd.DataFrame(
        rows,
        columns=[
            "item_id",
            "state_id",
            "start_idx",
            "end_idx",
            "discount_pct",
            "known_from_idx",
            "action",
            "source",
            "record_id",
        ],
    )


def test_os3_planned_promotions_only_from_known_from_including_revisions_and_cancels(base):
    arr = base[0]
    item, state = arr.keys.at[0, "item_id"], arr.keys.at[0, "state_id"]
    T = 100
    target = T + 3 + 1  # week_idx of h = 3
    early = _events([(item, state, target, target, 20.0, T - 5, "new", "retailer_feed", "c1")])
    revision_at_cutoff = _events([(item, state, target, target, 30.0, T + 1, "new", "email", "e1")])
    later_revision = _events([(item, state, target, target, 40.0, T + 2, "new", "email", "e2")])
    later_cancel = _events([(item, state, target, target, None, T + 2, "cancel", "email", "e3")])
    r0, p0 = build_known(arr, early, [T], H)
    assert p0[0, 0, 2] and np.isclose(r0[0, 0, 2], 0.8)
    r1, _ = build_known(arr, pd.concat([early, revision_at_cutoff]), [T], H)
    assert np.isclose(r1[0, 0, 2], 0.7)  # known_from_idx - 1 == T: known exactly at the cutoff
    for later in (later_revision, later_cancel):
        r2, p2 = build_known(arr, pd.concat([early, revision_at_cutoff, later]), [T], H)
        assert np.array_equal(r2, r1, equal_nan=True) and p2[0, 0, 2]  # a later record changes nothing at T


def test_os3_information_sets_are_separate(base):
    """I0 never sees a record; I1 (calendar) and I2 (calendar + email) each ignore records known after T."""
    arr = base[0]
    item, state = arr.keys.at[1, "item_id"], arr.keys.at[1, "state_id"]
    T = 90
    cal = _events([(item, state, T + 3, T + 4, 15.0, T - 2, "new", "retailer_feed", "c1")])
    email = _events([(item, state, T + 6, T + 6, 25.0, T - 1, "new", "email", "e1")])
    future = _events([(item, state, T + 2, T + 2, 50.0, T + 3, "new", "email", "e9")])
    _, i0 = statistical_known(arr, list(range(1, H + 1)))
    assert not i0.any()
    for info in (cal, pd.concat([cal, email])):
        a = build_known(arr, info, [T], H)
        b = build_known(arr, pd.concat([info, future]), [T], H)
        assert np.array_equal(a[0], b[0], equal_nan=True) and np.array_equal(a[1], b[1])


def test_os4_hindsight_label_used_only_for_scoring_and_history():
    root = Path(__file__).resolve().parents[2] / "mfa"
    allowed = {
        "ingestion/build.py",  # defines it
        "data_contracts/schemas.py",  # validates it
        "ingestion/data_inspection.py",  # history profile
    }
    users = {
        p.relative_to(root).as_posix()
        for p in root.rglob("*.py")
        if "promo_confirmed_hindsight" in p.read_text() or "promo_state_v1_hindsight" in p.read_text()
    }
    assert users <= allowed, users - allowed


@pytest.mark.parametrize("T", [80, 115])
def test_os5_views_expose_nothing_after_the_as_of_week(base, perturbed, T):
    (_, cfg_a), (_, cfg_b) = base, perturbed[T]
    frames = []
    for cfg in (cfg_a, cfg_b):
        with connect(cfg.path("duckdb")) as con:
            refresh_views(con, as_of_week_idx=T + 1)
            frames.append(
                con.execute("SELECT * FROM v_sales_weekly ORDER BY item_id, state_id, week_idx").df()
            )
            assert con.execute("SELECT MAX(week_idx) FROM v_prices").fetchone()[0] == T + 1
    pd.testing.assert_frame_equal(frames[0], frames[1])
    snap = base[0].at(T)
    promo = frames[0]["promo_flag"].to_numpy().reshape(snap.n, T + 1)
    assert np.array_equal(promo, snap.promo[:, : T + 1])
    unc = frames[0]["unconstrained_units"].to_numpy().reshape(snap.n, T + 1)
    assert np.allclose(unc, snap.y_est[:, : T + 1])  # the view's estimate is the secondary target y_est


def test_os6_statistical_price_input_is_the_last_observed_price(base, perturbed):
    T = 100
    a = base[0].at(T)
    codes = make_codes(base[0])
    hs = list(range(1, H + 1))
    ratio, promo = statistical_known(a, hs)
    assert (ratio == 1).all() and not promo.any()
    X = origin_rows(a, a.cumsum(), codes, T, hs, segment_at(a, T, 52, 1.32, 0.49), ratio, promo)
    from mfa.feature_engineering.build import FEATURES, ref_price

    cur = X[:, FEATURES.index("cur_ratio")].reshape(a.n, H)[:, 0]
    with np.errstate(invalid="ignore", divide="ignore"):
        want = (a.price[:, T] / ref_price(a, T)).astype(np.float32)
    assert np.array_equal(cur, want, equal_nan=True)


def test_os7_promotion_slices_name_their_concept():
    assert "hindsight" in SLICE_CONCEPT["promo_week"] and "promo_planned" in SLICE_CONCEPT["signal_week"]


def test_launch_is_unknown_before_the_first_sale(base):
    arr = base[0]
    new = int(np.argmax(arr.launch))  # the synthetic NPI item
    L = int(arr.launch[new])
    assert arr.at(L - 1).launch[new] == arr.W  # one week before the first sale: no launch known
    assert arr.at(L).launch[new] == L
    assert not arr.censored[new] and arr.censored[0]


class FakeStatsForecast:
    """Stand-in for statsforecast (no fitting): forecast = mean of the history it is given."""

    def __init__(self) -> None:
        self.calls: list[pd.DataFrame] = []

    def forecast(self, df: pd.DataFrame, h: int) -> pd.DataFrame:
        self.calls.append(df)
        rows = []
        for uid, g in df.groupby("unique_id"):
            last = int(g["ds"].max())
            for k in range(1, h + 1):
                v = float(g["y"].mean())
                rows.append({"unique_id": uid, "ds": last + k, "AutoETS": v, "CrostonOptimized": v, "TSB": v})
        return pd.DataFrame(rows)


def test_statsforecast_series_with_revised_history_are_refit_on_the_asof_history(perturbed):
    arr = with_history(
        perturbed[80][0], "est"
    )  # revised histories exist only for the imputed-history variant
    T = 84  # a zero run that started after week 80 is a suspected stockout at T and an extended period later
    eligible = np.arange(arr.n)
    a = arr.at(T)
    differs = ~np.all(a.y[:, : T + 1] == arr.y[:, : T + 1], axis=1)
    assert differs.any()
    out = {k: np.full((arr.n, 1, H), np.nan) for k in ("ets", "croston", "tsb")}
    sf = FakeStatsForecast()
    refits = bl.refit_asof_histories(
        arr, [T], H, eligible, sf, {"AutoETS": "ets", "CrostonOptimized": "croston", "TSB": "tsb"}, out
    )
    assert refits[T] == int(differs.sum())
    i = int(np.flatnonzero(differs)[0])
    hist = a.y[i, int(arr.launch[i]) : T + 1]
    assert np.allclose(out["ets"][i, 0, :], hist.mean())
    assert int(sf.calls[0]["ds"].max()) == T  # no week after the origin is passed to the refit


def test_real_data_check_runs_end_to_end_on_synthetic_bundle(tmp_path, base_bundle):
    """The real-data OS-1 module itself (perturbation + truncation at dev origins) reports zero differences."""
    from mfa.model_validation.origin_safety_real import run_check
    from mfa.run import manifest_completeness

    cfg = load_config(root=tmp_path)
    run_id = run_check(cfg, bundle=base_bundle)
    import json

    js = json.loads((cfg.path("reports") / "origin_safety_real_dev.json").read_text())
    assert js["unexpected_differences_total"] == 0
    assert all(o["changed_after_origin"] > 0 for o in js["origins"])  # the perturbation really changed data
    m = json.loads((cfg.path("runs") / run_id / "manifest.json").read_text())
    assert m["status"] == "completed" and all(manifest_completeness(m).values())
