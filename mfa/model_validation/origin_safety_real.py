"""Origin safety OS-1 on REAL development data (ADR-011 amendment 1, ADR-016/017). No model training, no AI.

The fixture tests (tests/unit/test_origin_safety.py, test_phase2_leakage.py) prove the rules on SYNTHETIC data. This
check repeats the core comparisons on the real M5 development window. The raw files are read with the truncated
development read of ADR-020 (day columns and prices up to week_idx 264 only; frozen weeks are never parsed). Then, for
each pseudo-cutoff T, the full Layer 1 is rebuilt with everything after week T
- perturbed (new sales, new zero runs, changed and removed prices), and
- truncated (removed),
and what a forecast at T sees must be identical to the unchanged build's view at T:
snapshot arrays (demand history incl. as-of imputation, observed units, prices, promo-so-far, price cuts, on-sale,
stockout days), launch and left-censoring, segmentation, per-origin feature rows (FEATURES_C superset), the training
sets of approaches A, B and C and of the Track B scenario model at fit cutoff T, simple and aligned seasonal-naive
baselines and the planner proxy. Truncated builds have no calendar after T, so only the snapshot is compared there.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np

from mfa.artifacts import PRODUCT
from mfa.demand_forecasting import baselines as bl
from mfa.demand_forecasting.backtest import CHALLENGERS, REFERENCE, SCENARIO, make_windows, training_matrix
from mfa.feature_engineering.arrays import WeeklyArrays, build_arrays, calendar_sources
from mfa.feature_engineering.build import FEATURES_C, FeatureCache, make_codes, segment_at
from mfa.ingestion.adapters.base import RawBundle
from mfa.ingestion.build import build_layer1
from mfa.ingestion.dev_window import dev_cutoff_week_idx, full_calendar_weekly, read_dev_raw
from mfa.ingestion.panel import complete_weeks, day_columns
from mfa.log import get_logger
from mfa.model_validation.stockout_masking import truncate_to_dev
from mfa.run import RunContext, atomic_write_json, atomic_write_text

if TYPE_CHECKING:
    from mfa.config import Config

log = get_logger(__name__)

SNAPSHOT_FIELDS = ("y", "y_raw", "price", "promo", "price_cut", "on_sale", "stockout_days")
REPORT = f"{PRODUCT}_Origin_Safety_Real_DEV.md"
RESULT_JSON = "origin_safety_real_dev.json"


def _day_weeks(bundle: RawBundle) -> tuple[list[str], np.ndarray, np.ndarray]:
    dcols = day_columns(bundle.sales)
    days = bundle.calendar.set_index("d").loc[dcols].reset_index()
    weeks, dw = complete_weeks(days)
    return dcols, weeks, dw


def perturb_after(bundle: RawBundle, T: int, seed: int) -> RawBundle:
    """Every sale and price after week position T changed: new values, long zero runs, cuts, removed prices."""
    rng = np.random.default_rng(seed)
    dcols, weeks, dw = _day_weeks(bundle)
    after = [c for c, w in zip(dcols, dw, strict=True) if w > T]
    sales = bundle.sales.copy()
    n = len(sales)
    vals = rng.poisson(rng.uniform(0, 6, size=(n, 1)), size=(n, len(after))).astype(float)
    vals[: n // 2, :35] = 0.0
    sales[after] = vals
    prices = bundle.prices.copy()
    later = (prices["wm_yr_wk"] > int(weeks[T])).to_numpy()
    prices.loc[later, "sell_price"] = (
        prices.loc[later, "sell_price"] * rng.choice([0.5, 1.0, 1.4], int(later.sum()))
    ).round(2)
    drop = later & (rng.random(len(prices)) < 0.2)
    return RawBundle(sales=sales, calendar=bundle.calendar, prices=prices[~drop].reset_index(drop=True))


def truncate_after(bundle: RawBundle, T: int) -> RawBundle:
    """Only the data a planner had at the end of week position T."""
    dcols, weeks, dw = _day_weeks(bundle)
    keep = {c for c, w in zip(dcols, dw, strict=True) if w <= T}
    sales = bundle.sales.drop(columns=[c for c in dcols if c not in keep])
    prices = bundle.prices[bundle.prices["wm_yr_wk"] <= int(weeks[T])].reset_index(drop=True)
    return RawBundle(sales=sales, calendar=bundle.calendar, prices=prices)


def arrays_for(bundle: RawBundle, cfg: Config, calendar_full: Any = None) -> WeeklyArrays:
    out = build_layer1(bundle, cfg)
    fz = cfg.settings.false_zero
    arr = build_arrays(
        out.sales_weekly,
        out.calendar_weekly,
        out.availability_runs,
        out.availability_run_weeks,
        out.price_episodes,
        fz.method,
        fz.max_run_days,
        list(fz.impute_strata),
    )
    if (
        calendar_full is not None
    ):  # aligned seasonal sources from the registered calendar (known in advance, A39)
        fiscal, event = calendar_sources(calendar_full)
        from dataclasses import replace

        arr = replace(arr, fiscal_ly=fiscal[: arr.W], event_ly=event[: arr.W])
    return arr


def _diff(a: np.ndarray, b: np.ndarray) -> int:
    """Number of differing cells (NaN equals NaN); shape mismatch counts every cell."""
    if a.shape != b.shape:
        return int(max(a.size, b.size))
    if a.dtype.kind in "fc" or b.dtype.kind in "fc":
        return int((~((a == b) | (np.isnan(a.astype(float)) & np.isnan(b.astype(float))))).sum())
    return int((a != b).sum())


def snapshot_diffs(a: WeeklyArrays, b: WeeklyArrays, T: int) -> dict[str, int]:
    out = {f: _diff(getattr(a, f)[:, : T + 1], getattr(b, f)[:, : T + 1]) for f in SNAPSHOT_FIELDS}
    out["launch"] = _diff(np.minimum(a.launch, T + 1), np.minimum(b.launch, T + 1))
    out["censored"] = _diff(a.censored, b.censored)
    return out


def model_input_diffs(arr_a: WeeklyArrays, arr_b: WeeklyArrays, T: int, cfg: Config) -> dict[str, int]:
    seg = cfg.settings.segmentation
    H = cfg.context.planning.horizon_weeks
    a, b = arr_a.at(T), arr_b.at(T)
    codes = make_codes(arr_a)
    sa = segment_at(a, T, seg.window_weeks, seg.adi_cutoff, seg.cv2_cutoff)
    sb = segment_at(b, T, seg.window_weeks, seg.adi_cutoff, seg.cv2_cutoff)
    ca = FeatureCache(arr_a, codes, seg.window_weeks, seg.adi_cutoff, seg.cv2_cutoff, H)
    cb = FeatureCache(arr_b, codes, seg.window_weeks, seg.adi_cutoff, seg.cv2_cutoff, H)
    out = {"segmentation": _diff(sa, sb), f"features_{len(FEATURES_C)}cols": _diff(ca.rows(T), cb.rows(T))}
    for spec in (REFERENCE, CHALLENGERS["lgbm_est"], CHALLENGERS["lgbm_avail"], SCENARIO):
        ta, ya = training_matrix(arr_a, None, codes, T, cfg, spec)
        tb, yb = training_matrix(arr_b, None, codes, T, cfg, spec)
        out[f"training_X_{spec.name}"] = _diff(ta, tb)
        out[f"training_y_{spec.name}"] = _diff(ya, yb)
    ba, bb = bl.simple_baselines(arr_a, [T], H), bl.simple_baselines(arr_b, [T], H)
    for k in ba:
        out[f"baseline_{k}"] = _diff(ba[k], bb[k])
    if arr_a.fiscal_ly.size:
        for name, src_a, src_b in (
            ("snaive_fiscal", arr_a.fiscal_ly, arr_b.fiscal_ly),
            ("snaive_event", arr_a.event_ly, arr_b.event_ly),
        ):
            out[f"baseline_{name}"] = _diff(
                bl.snaive_aligned(arr_a, [T], H, src_a), bl.snaive_aligned(arr_b, [T], H, src_b)
            )
    p = cfg.settings.forecast.planner_proxy
    pa = bl.planner_proxy_i0(arr_a, [T], H, ba["snaive"], p.growth_window_weeks, list(p.growth_clip))
    pb = bl.planner_proxy_i0(arr_b, [T], H, bb["snaive"], p.growth_window_weeks, list(p.growth_clip))
    out["planner_proxy_i0"] = _diff(pa, pb)
    return out


@dataclass
class OriginResult:
    origin_pos: int
    week_idx: int
    perturbation: dict[str, int]
    truncation: dict[str, int]
    changed_after_origin: (
        int  # cells after T that differ in the perturbed build (shows the perturbation bites)
    )

    @property
    def unexpected(self) -> int:
        return sum(self.perturbation.values()) + sum(self.truncation.values())


def origins_for(cfg: Config, W: int) -> list[int]:
    """Real development origins: the last three retraining block starts and the last scored dev origin."""
    w = make_windows(W, cfg)
    starts = [s for s in w.block_starts if s in set(w.dev)]
    return sorted({*starts[-3:], w.dev[-1]})


def run_check(cfg: Config, release: bool | None = None, bundle: RawBundle | None = None) -> str:
    with RunContext(cfg, "origin-safety-real", release=release) as run:
        cal_full = None
        if bundle is None:
            dev, cut = read_dev_raw(
                cfg.path("raw"), tuple(cfg.context.categories_in_scope), dev_cutoff_week_idx(cfg)
            )
            dev_end_week_idx, last_date = cut.week_idx, cut.last_date
            run.add(
                "input_note",
                f"truncated development raw read (ADR-020): day columns to {cut.last_day}, prices to wm_yr_wk {cut.wm_yr_wk}",
            )
            cal_full = full_calendar_weekly(cfg.path("raw"), cfg.settings.backtest.registered_weeks)
        else:
            run.add("input_note", "in-memory bundle (SYNTHETIC or test data); no raw files read")
            dev, dev_end_week_idx, last_date = truncate_to_dev(bundle, cfg)
        del bundle
        _, weeks_all, _ = _day_weeks(dev)
        W_reg = (
            cfg.settings.backtest.registered_weeks
            if cal_full is not None
            else len(weeks_all) + cfg.settings.backtest.test_weeks
        )
        origins = origins_for(cfg, W_reg)
        log.info("os_real_base", origins=origins, last_dev_date=last_date)
        base = arrays_for(dev, cfg, cal_full)
        results: list[OriginResult] = []
        for T in origins:
            pert = arrays_for(perturb_after(dev, T, seed=T), cfg, cal_full)
            pd_ = snapshot_diffs(base.at(T), pert.at(T), T) | model_input_diffs(base, pert, T, cfg)
            bites = _diff(base.y_raw[:, T + 1 :], pert.y_raw[:, T + 1 :])
            del pert
            trunc = arrays_for(truncate_after(dev, T), cfg, cal_full)
            td = snapshot_diffs(base.at(T), trunc.at(T), T)
            td["width"] = int(trunc.W != T + 1)
            del trunc
            r = OriginResult(T, T + 1, pd_, td, bites)
            log.info("os_real_origin", origin=T, unexpected=r.unexpected, changed_after=bites)
            results.append(r)
        total = sum(r.unexpected for r in results)
        js: dict[str, Any] = {
            "run_id": run.run_id,
            "last_dev_date": last_date,
            "dev_end_week_idx": dev_end_week_idx,
            "series": int(base.n),
            "origins": [r.__dict__ for r in results],
            "unexpected_differences_total": total,
        }
        rep = cfg.path("reports") / REPORT
        jp = cfg.path("reports") / RESULT_JSON
        atomic_write_text(rep, render(js))
        atomic_write_json(jp, js)
        run.record_output_file(rep)
        run.record_output_file(jp)
        run.add("unexpected_differences_total", total)
        run.add("origins", [r.week_idx for r in results])
        return run.run_id


def render(js: dict[str, Any]) -> str:
    L = [
        "# Origin safety on real development data (OS-1)",
        "",
        f"Run `{js['run_id']}`. Real M5 development window only (last day {js['last_dev_date']}, week "
        f"{js['dev_end_week_idx']}); frozen weeks were cut from the raw files first. {js['series']:,} item x state "
        "series. For each origin the full Layer 1 was rebuilt with everything after the origin perturbed, and again "
        "with it removed. Every number below is a count of differing cells; the expected value is 0.",
        "",
        f"**Total unexpected differences: {js['unexpected_differences_total']}.**",
        "",
    ]
    for o in js["origins"]:
        L.append(
            f"## Origin week {o['week_idx']} (position {o['origin_pos']}); cells changed after the origin by the "
            f"perturbation: {o['changed_after_origin']:,}"
        )
        L.append("")
        L.append("| Check | Perturbation | Truncation |")
        L.append("|---|---|---|")
        keys = list(dict.fromkeys([*o["perturbation"], *o["truncation"]]))
        for k in keys:
            p = o["perturbation"].get(k, "not compared")
            t = o["truncation"].get(k, "not compared")
            L.append(f"| {k} | {p} | {t} |")
        L.append("")
    L.append(
        "Not compared on real data (covered by the fixture tests): agent views (OS-5), promotion records and "
        "information sets (OS-3), and features after truncation (the truncated build has no calendar after the origin)."
    )
    return "\n".join(L) + "\n"
