"""Matched masking experiment (eval plan v2.2 section 3b): dev-only cut, mask draw, day classes, estimators, rules.
SYNTHETIC bundles and hand-built series only; no model training, no AI."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from mfa.config import load_config
from mfa.demand_forecasting.backtest import make_windows
from mfa.ingestion.availability import DetectionParams, series_runs
from mfa.ingestion.panel import complete_weeks, day_columns
from mfa.model_validation import stockout_masking as sm


@pytest.fixture()
def cfg(tmp_path):
    c = load_config(root=tmp_path)
    se = c.settings.stockout_eval.model_copy(update={"masks_per_stratum": 3, "max_draws": 20000})
    return c.model_copy(update={"settings": c.settings.model_copy(update={"stockout_eval": se})})


def _params(**kw) -> DetectionParams:
    base = {
        "min_run_days": 7,
        "trailing_days": 28,
        "min_history_days": 14,
        "min_positive_days": 1,
        "p_threshold": 0.01,
        "max_run_days": 28,
    }
    return DetectionParams(**{**base, **kw})


def test_truncation_removes_every_frozen_day_and_price_week(bundle, cfg):
    cut, dev_end_week_idx, last_date = sm.truncate_to_dev(bundle, cfg)
    dcols = day_columns(bundle.sales)
    days = bundle.calendar.set_index("d").loc[dcols].reset_index()
    weeks, dw = complete_weeks(days)
    dev_end = make_windows(len(weeks), cfg).dev_end
    assert dev_end_week_idx == dev_end + 1
    kept = day_columns(cut.sales)
    assert len(kept) == int(np.nonzero(dw == dev_end)[0].max()) + 1
    assert cut.prices["wm_yr_wk"].max() <= weeks[dev_end]
    assert str(pd.Timestamp(days.loc[len(kept) - 1, "date"]).date()) == last_date
    panel = sm.dev_panel(bundle, cfg)
    assert panel.units.shape[1] == len(kept)
    assert panel.day_week.max() == dev_end


def test_frozen_values_cannot_change_the_experiment(bundle, cfg):
    """Perturb every frozen-week sale and price: masks and metrics are identical."""
    cut_cols = day_columns(sm.truncate_to_dev(bundle, cfg)[0].sales)
    frozen = [c for c in day_columns(bundle.sales) if c not in set(cut_cols)]
    sales = bundle.sales.copy()
    sales[frozen] = sales[frozen] * 3 + 5
    prices = bundle.prices.copy()
    last_wk = sm.truncate_to_dev(bundle, cfg)[0].prices["wm_yr_wk"].max()
    prices.loc[prices["wm_yr_wk"] > last_wk, "sell_price"] *= 0.5
    alt = type(bundle)(sales=sales, calendar=bundle.calendar, prices=prices, ledger=bundle.ledger)
    a = sm.run_masking(sm.dev_panel(bundle, cfg), cfg)
    b = sm.run_masking(sm.dev_panel(alt, cfg), cfg)
    assert len(a.masks) > 0
    pd.testing.assert_frame_equal(a.masks, b.masks)
    assert json.dumps(a.rule2, default=str) == json.dumps(b.rule2, default=str)


def test_mask_draw_follows_protocol(bundle, cfg):
    panel = sm.dev_panel(bundle, cfg)
    params = DetectionParams.from_config(cfg)
    pos = [np.nonzero(panel.eligible[i])[0] for i in range(panel.units.shape[0])]
    vals = [panel.units[i, p] for i, p in enumerate(pos)]
    d1 = sm.draw_masks(pos, vals, cfg, params)
    d2 = sm.draw_masks(pos, vals, cfg, params)
    assert d1.masks == d2.masks  # seeded, reproducible
    seen = set()
    for m in d1.masks:
        v = vals[m.series]
        assert m.start >= cfg.settings.stockout_eval.history_days
        assert 7 <= m.length <= 28 and m.start + m.length <= v.size
        assert (v[m.start : m.start + m.length] > 0).any()  # at least one artificial day
        assert m.rate == pytest.approx(v[m.start - 28 : m.start].mean())  # stratum fixed before masking
        assert (m.series, m.stratum) not in seen  # one mask per item-store per stratum
        seen.add((m.series, m.stratum))
    assert all(n <= cfg.settings.stockout_eval.masks_per_stratum for n in d1.filled.values())


def test_day_status_times_are_causal():
    params = _params()
    units = np.array([1.0] * 40 + [0.0] * 30 + [1.0] * 5)
    elig = np.ones(units.size, dtype=bool)
    runs = series_runs(units, elig, params)
    (r,) = runs
    lstar = int(r.lstar["poisson"])  # lambda = 1 -> exp(-l) < 0.01 at l = 5 -> l* = 7 (min run)
    assert lstar == 7
    week = np.arange(units.size) // 7
    pos = np.arange(units.size)
    # as of a day inside the run: later days are unknown, earlier run days flagged only once l >= l*
    t = 40 + 7 - 1
    s = sm.day_status(runs, week, units.size, "poisson", 28, "mask_end", t_day=t)
    assert s.flag[40 : 40 + 7].all() and not s.flag[40 + 7 :].any()
    s6 = sm.day_status(runs, week, units.size, "poisson", 28, "mask_end", t_day=t - 1)
    assert not s6.flag.any()  # day 6 -> 7 boundary
    # dev end: 30 zero days > 28 -> extended zero period, flagged but not imputable
    d = sm.day_status(runs, week, units.size, "poisson", 28, "dev_end")
    assert d.flag[40:70].all() and not d.stockout.any()
    # own week: a day is judged by the run length at the end of its week; the 28 -> 29 transition is per week
    o = sm.day_status(runs, week, units.size, "poisson", 28, "own_week")
    ell_end_week = np.array([((pos[40:70] // 7) <= w).sum() for w in pos[40:70] // 7])
    assert (o.flag[40:70] == (ell_end_week >= 7)).all()
    assert (o.stockout[40:70] == ((ell_end_week >= 7) & (ell_end_week <= 28))).all()


def _single_series_panel(units: np.ndarray) -> sm.DevPanel:
    n = units.size
    dates = pd.date_range("2015-01-03", periods=n, freq="D")  # Saturday start
    return sm.DevPanel(
        units=units[None, :].astype(float),
        eligible=np.ones((1, n), dtype=bool),
        day_week=np.arange(n) // 7,
        weekday=dates.weekday.to_numpy(),
        index=pd.DataFrame(
            {"item_id": ["I"], "dept_id": ["D"], "cat_id": ["C"], "store_id": ["S_1"], "state_id": ["S"]}
        ),
        dates=dates.to_numpy(),
        dev_end_week_idx=n // 7,
        last_dev_date=str(dates[-1].date()),
    )


def test_evaluate_mask_counts_and_estimators(cfg):
    units = np.full(84, 2.0)
    panel = _single_series_panel(units)
    params = DetectionParams.from_config(cfg)
    vals = units.copy()
    pos = np.arange(units.size)
    m = sm.Mask(series=0, start=35, length=14, stratum="ge_2.00", rate=2.0)
    un = series_runs(panel.units[0], panel.eligible[0], params)
    assert un == []  # no zeros in the real series: nothing pre-existing
    r = sm.evaluate_mask(m, panel, pos, vals, un, params, cfg)
    assert r["artificial_days"] == 14 and r["zero_masked_days"] == 0
    for mode in sm.MODES:
        for method in ("poisson", "occurrence"):
            k = f"{method}_{mode}"
            assert r[f"fp_{k}"] == 0 and r[f"pre_{k}"] == 0
            assert r[f"tp_{k}"] + r[f"fn_{k}"] == 14
        assert r[f"abs_none_{mode}"] == pytest.approx(28.0)  # no correction: |0 - 2| x 14
        assert r[f"abs_oracle_mean_{mode}"] == pytest.approx(0.0)  # constant series: oracle is exact
        assert r[f"abs_oracle_weekday_{mode}"] == pytest.approx(0.0)
    # dev end: whole 14-day run is a suspected stockout (<= 28) and is imputed at lambda = 2
    assert r["tp_poisson_dev_end"] == 14
    assert r["abs_poisson_mean_dev_end"] == pytest.approx(0.0)
    assert r["delay_poisson_dev_end"] == 6  # l* = 7 -> detected on the 7th masked day
    # as of the mask's last day every artificial day is known and flagged
    assert r["any_poisson_mask_end"] and r["share_poisson_mask_end"] == 1.0


def test_incremental_fp_and_pre_existing_are_separated(cfg):
    """A real zero run next to the mask: its days are pre-existing (flagged without the mask), not false positives."""
    params = DetectionParams.from_config(cfg)
    units = np.array([2.0] * 35 + [0.0] * 10 + [2.0] * 39)
    panel = _single_series_panel(units)
    pos = np.arange(units.size)
    un = series_runs(units, np.ones(units.size, dtype=bool), params)
    assert len(un) == 1
    m = sm.Mask(series=0, start=45, length=7, stratum="ge_2.00", rate=float(units[17:45].mean()))
    r = sm.evaluate_mask(m, panel, pos, units.copy(), un, params, cfg)
    k = "poisson_dev_end"
    assert r[f"pre_{k}"] == 10  # the real run was flagged before masking
    assert r[f"fp_{k}"] == 0
    assert r[f"tp_{k}"] == 7


def test_metrics_and_portfolio_weighting():
    g = pd.DataFrame(
        {
            "series": [0, 1],
            "artificial_days": [10, 10],
            "outside_days": [500, 500],
            "true_units": [20.0, 20.0],
            "tp_poisson_own_week": [8, 6],
            "fn_poisson_own_week": [2, 4],
            "fp_poisson_own_week": [1, 1],
            "tn_poisson_own_week": [499, 499],
            "pre_poisson_own_week": [0, 0],
            "lost_poisson_own_week": [0, 0],
            "zero_new_poisson_own_week": [2, 0],
            "any_poisson_own_week": [True, True],
            "any_poisson_mask_end": [True, False],
            "share_poisson_mask_end": [0.8, 0.0],
            "delay_poisson_own_week": [6.0, 8.0],
        }
    )
    d = sm.detector_metrics(g, "poisson", "own_week")
    assert d["precision"] == pytest.approx(14 / 16)
    assert d["precision_literal"] == pytest.approx(14 / 18)
    assert d["recall"] == pytest.approx(14 / 20)
    assert d["fp_per_1000_outside_days"] == pytest.approx(2.0)
    assert d["run_recall"] == 0.5 and d["share_ge_50pct"] == 0.5
    assert sm.weighted({"a": 0.5, "b": 1.0}, {"a": 0.25, "b": 0.75}) == pytest.approx(0.875)
    assert np.isnan(sm.weighted({"a": np.nan, "b": 1.0}, {"a": 0.25, "b": 0.75}))


def test_weekday_factor():
    vals = np.array([1.0, 2.0, 3.0, 1.0, 2.0, 3.0, 6.0] * 8)
    wd = np.arange(56) % 7
    f = sm.weekday_factor(vals, wd, 56, 56)
    assert f[6] == pytest.approx(6.0 / vals.mean())
    assert sm.weekday_factor(np.zeros(56), wd, 56, 56).tolist() == [1.0] * 7


def test_run_experiment_writes_complete_manifest_and_report(bundle, cfg):
    from mfa.run import manifest_completeness

    run_id = sm.run_experiment(cfg, bundle=bundle)
    m = json.loads((cfg.path("runs") / run_id / "manifest.json").read_text())
    assert m["status"] == "completed"
    assert all(manifest_completeness(m).values())
    assert m["seeds"]["stockout_masking"] == 42
    rep = (cfg.path("reports") / "MFA_Stockout_Masking_Report_DEV.md").read_text()
    assert "SYNTHETIC masks" in rep and "Decision rule 1" in rep and "Decision rule 2" in rep
    js = json.loads((cfg.path("reports") / "stockout_masking_dev.json").read_text())
    assert js["rule1"]["production_method"] in ("poisson", "occurrence")
    assert (cfg.path("runs") / run_id / "stockout_masks_SYNTHETIC.csv").exists()
