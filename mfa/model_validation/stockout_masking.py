"""Matched stockout masking experiment (eval plan v2.2 section 3b; ADR-016). Development data only.

The masks are SYNTHETIC: real sales on randomly chosen store-days are set to 0, and each method is asked to find and
refill them. This measures how well a method finds *artificial* zero runs. It does not establish how accurately real
historical stockouts are identified (M5 has no availability records), and P(zero run) is a screening statistic, not
the probability that a stockout happened.

Protocol (fixed before measuring, eval plan v2.2 section 3b):
- data: the raw files are cut at the last day of the development window *before* any array is built, so frozen weeks
  are never read into the experiment;
- masks: seed 42; candidate (item-store, start eligible day s) pairs drawn uniformly, s with >= 28 eligible days
  before it; length L uniform 7..28 eligible days inside the window; stratum fixed before masking by the mean units
  per eligible day over the 28 eligible days before s; 400 masks per stratum with >= 1 artificial day; one mask per
  item-store per stratum (masks never overlap); at most 1,000,000 draws;
- methods on identical masks: no correction; Poisson detector + trailing mean; occurrence detector + trailing mean;
  occurrence detector + weekday-adjusted mean; oracle trailing mean; oracle weekday-adjusted mean;
- evaluation times: each day's status at the end of its own week (primary), as of the mask's last day, and as of the
  development end;
- day classes: TP / FN on artificial days (masked, original units > 0); incremental FP / TN / pre-existing on eligible
  days outside the mask. Masked days whose original units were 0 are part of the run but neither positive nor
  negative; their new flags are counted separately and used in a stated sensitivity ("literal" precision).
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from mfa.artifacts import STOCKOUT_MASKING_JSON, STOCKOUT_MASKING_REPORT
from mfa.demand_forecasting.backtest import make_windows
from mfa.demand_forecasting.segment import demand_pattern
from mfa.ingestion.adapters.base import RawBundle
from mfa.ingestion.adapters.m5 import M5Adapter
from mfa.ingestion.availability import (
    METHODS,
    STRATUM_LABELS,
    DetectionParams,
    SeriesRun,
    eligible_days,
    series_runs,
    velocity_stratum,
)
from mfa.ingestion.panel import build_panel, complete_weeks, day_columns, to_weekly
from mfa.ingestion.trading import trading_status
from mfa.log import get_logger
from mfa.run import RunContext, atomic_write_json, atomic_write_text

if TYPE_CHECKING:
    from mfa.config import Config

log = get_logger(__name__)

MODES = ("own_week", "mask_end", "dev_end")  # primary first
ESTIMATORS = (
    "none",
    "poisson_mean",
    "occurrence_mean",
    "occurrence_weekday",
    "oracle_mean",
    "oracle_weekday",
)
DETECTOR_ESTIMATOR = {"poisson": "poisson_mean", "occurrence": "occurrence_mean"}
SLICES = ("cat_id", "state_id", "pattern", "intermittent", "length_bin")


# ----------------------------------------------------------------------------------------------------------------
# development panel
# ----------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class DevPanel:
    """Item-store x day arrays of the development window only."""

    units: np.ndarray  # (n, D) observed POS units
    eligible: np.ndarray  # (n, D) observed price & open trading day & complete week
    day_week: np.ndarray  # (D,) week position, -1 in partial weeks
    weekday: np.ndarray  # (D,) 0 = Monday
    index: pd.DataFrame  # item_id, dept_id, cat_id, store_id, state_id
    dates: np.ndarray  # (D,) datetime64
    dev_end_week_idx: int  # 1-based week index of the last development week
    last_dev_date: str


def truncate_to_dev(bundle: RawBundle, cfg: Config) -> tuple[RawBundle, int, str]:
    """Cut sales days and price weeks after the development end, before anything is computed from them."""
    dcols = day_columns(bundle.sales)
    days = bundle.calendar.set_index("d").loc[dcols].reset_index()
    weeks, day_week = complete_weeks(days)
    dev_end = make_windows(len(weeks), cfg).dev_end
    last = int(np.nonzero(day_week == dev_end)[0].max())
    keep_days = dcols[: last + 1]
    drop = [c for c in dcols if c not in set(keep_days)]
    sales = bundle.sales.drop(columns=drop)
    prices = bundle.prices[bundle.prices["wm_yr_wk"] <= int(weeks[dev_end])]
    last_date = str(pd.to_datetime(days["date"]).iloc[last].date())
    return (
        RawBundle(sales=sales, calendar=bundle.calendar, prices=prices, ledger=bundle.ledger),
        dev_end + 1,
        last_date,
    )


def dev_panel(bundle: RawBundle, cfg: Config) -> DevPanel:
    """Development-window panel with the production eligibility rule (ADR-016)."""
    cut, dev_end_week_idx, last_date = truncate_to_dev(bundle, cfg)
    panel = build_panel(cut)
    stores = sorted(panel.index["store_id"].unique())
    store_row = panel.index["store_id"].map({s: i for i, s in enumerate(stores)}).to_numpy()
    tc = cfg.settings.trading_calendar
    trading = trading_status(
        panel.days, stores, tc.closed_month_days, [(u.store_id, u.date) for u in tc.unknown_store_days]
    )
    elig = eligible_days(panel.on_sale_day, trading, store_row, panel.day_week)
    dates = pd.to_datetime(panel.days["date"])
    return DevPanel(
        units=panel.units,
        eligible=elig,
        day_week=panel.day_week,
        weekday=dates.dt.weekday.to_numpy(),
        index=panel.index,
        dates=dates.to_numpy(),
        dev_end_week_idx=dev_end_week_idx,
        last_dev_date=last_date,
    )


# ----------------------------------------------------------------------------------------------------------------
# day-level status from the production detector
# ----------------------------------------------------------------------------------------------------------------
@dataclass
class DayStatus:
    """Per eligible position of one series: flagged (any unusual status), suspected_stockout, the run's lambda and
    start position, and per run the detection position."""

    flag: np.ndarray
    stockout: np.ndarray
    lam: np.ndarray
    run_start: np.ndarray
    detect_pos: np.ndarray  # per position: eligible position where its run reached l* (-1 never)


def day_status(
    runs: list[SeriesRun], week: np.ndarray, n: int, method: str, max_run: int, mode: str, t_day: int = -1
) -> DayStatus:
    """Status of every eligible position as known at the evaluation time `mode`.

    own_week: at the end of the position's own week; mask_end: as of calendar day `t_day` (later days unknown);
    dev_end: as of the development end (the run's full observed length)."""
    flag = np.zeros(n, dtype=bool)
    so = np.zeros(n, dtype=bool)
    lam = np.full(n, np.nan)
    start = np.full(n, -1, dtype=np.int64)
    det = np.full(n, -1, dtype=np.int64)
    for r in runs:
        lstar = r.lstar[method]
        if not math.isfinite(lstar) or lstar > r.length:
            continue
        pos = np.arange(r.start_pos, r.start_pos + r.length)
        if mode == "own_week":
            rw = week[pos]
            ell = np.searchsorted(rw, rw, side="right")
        elif mode == "mask_end":
            known = r.days <= t_day
            ell = np.where(known, np.searchsorted(r.days, t_day, side="right"), 0)
        else:
            ell = np.full(r.length, r.length)
        f = (ell >= lstar) & (ell > 0)
        flag[pos] |= f
        so[pos] |= f & (ell <= max_run)
        lam[pos] = r.lam
        start[pos] = r.start_pos
        det[pos] = r.start_pos + int(lstar) - 1
    return DayStatus(flag, so, lam, start, det)


def weekday_factor(vals: np.ndarray, wd: np.ndarray, start: int, window: int) -> np.ndarray:
    """(7,) mean units on each weekday / mean units over the `window` eligible days before `start`; 1 where a weekday
    has no observation or the mean is 0."""
    lo = max(0, start - window)
    v, w = vals[lo:start], wd[lo:start]
    out = np.ones(7)
    mean = float(v.mean()) if v.size else 0.0
    if mean <= 0:
        return out
    for d in range(7):
        m = w == d
        if m.any():
            out[d] = float(v[m].mean()) / mean
    return out


def trailing_rate(vals: np.ndarray, k: int) -> np.ndarray:
    """Mean of the k values before each position (NaN where fewer than k exist)."""
    c = np.concatenate([[0.0], np.cumsum(vals)])
    out = np.full(vals.size, np.nan)
    if vals.size > k:
        out[k:] = (c[k:-1] - c[: -k - 1]) / k
    return out


# ----------------------------------------------------------------------------------------------------------------
# masks
# ----------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Mask:
    series: int
    start: int  # eligible position of the first masked day
    length: int
    stratum: str
    rate: float  # trailing mean units per eligible day before the mask (stratum basis)


@dataclass
class MaskDraw:
    masks: list[Mask]
    draws: int
    filled: dict[str, int]
    rejected: dict[str, int] = field(default_factory=dict)


def draw_masks(
    elig_pos: list[np.ndarray], vals: list[np.ndarray], cfg: Config, params: DetectionParams
) -> MaskDraw:
    """Pre-registered mask draw (eval plan v2.2 section 3b)."""
    e = cfg.settings.stockout_eval
    rng = np.random.default_rng(e.seed)
    h, lmin, lmax = e.history_days, e.min_length, e.max_length
    counts = np.array([max(0, p.size - lmin - h + 1) for p in elig_pos], dtype=np.int64)
    cum = np.cumsum(counts)
    total = int(cum[-1]) if cum.size else 0
    target = e.masks_per_stratum
    filled = dict.fromkeys(STRATUM_LABELS, 0)
    used: set[tuple[int, str]] = set()
    rejected = {"length_past_window": 0, "stratum_full": 0, "series_used": 0, "no_artificial_day": 0}
    masks: list[Mask] = []
    draws = 0
    while total > 0 and draws < e.max_draws and min(filled.values()) < target:
        draws += 1
        u = int(rng.integers(total))
        i = int(np.searchsorted(cum, u, side="right"))
        s = h + (u - (int(cum[i - 1]) if i else 0))
        L = int(rng.integers(lmin, lmax + 1))
        v = vals[i]
        if s + L > v.size:
            rejected["length_past_window"] += 1
            continue
        rate = float(v[s - h : s].mean())
        st = str(velocity_stratum(rate, params.strata_edges)[0])
        if filled[st] >= target:
            rejected["stratum_full"] += 1
            continue
        if (i, st) in used:
            rejected["series_used"] += 1
            continue
        if not (v[s : s + L] > 0).any():
            rejected["no_artificial_day"] += 1
            continue
        used.add((i, st))
        filled[st] += 1
        masks.append(Mask(i, s, L, st, rate))
    return MaskDraw(masks, draws, filled, rejected)


# ----------------------------------------------------------------------------------------------------------------
# evaluation
# ----------------------------------------------------------------------------------------------------------------
def _runs_for(units_row: np.ndarray, elig_row: np.ndarray, params: DetectionParams) -> list[SeriesRun]:
    return series_runs(units_row, elig_row, params)


def evaluate_mask(
    m: Mask,
    panel: DevPanel,
    elig_pos: np.ndarray,
    vals: np.ndarray,
    unmasked_runs: list[SeriesRun],
    params: DetectionParams,
    cfg: Config,
) -> dict[str, Any]:
    """Day-class counts and estimation errors of every method on one mask, at every evaluation time."""
    e = cfg.settings.stockout_eval
    n = vals.size
    week = panel.day_week[elig_pos]
    wd = panel.weekday[elig_pos]
    mpos = np.arange(m.start, m.start + m.length)
    orig = vals[mpos]
    art = np.zeros(n, dtype=bool)
    art[mpos[orig > 0]] = True
    masked = np.zeros(n, dtype=bool)
    masked[mpos] = True
    outside = ~masked
    zero_masked = masked & ~art

    row = panel.units[m.series].copy()
    row[elig_pos[mpos]] = 0.0
    mruns = _runs_for(row, panel.eligible[m.series], params)
    mvals = vals.copy()
    mvals[mpos] = 0.0
    t_day = int(elig_pos[mpos[-1]])
    true = vals[art]
    true_sum = float(true.sum())
    rec: dict[str, Any] = {
        "series": m.series,
        "start_pos": m.start,
        "length": m.length,
        "stratum": m.stratum,
        "rate": m.rate,
        "start_date": str(pd.Timestamp(panel.dates[elig_pos[m.start]]).date()),
        "end_date": str(pd.Timestamp(panel.dates[t_day]).date()),
        "artificial_days": int(art.sum()),
        "zero_masked_days": int(zero_masked.sum()),
        "outside_days": int(outside.sum()),
        "true_units": true_sum,
    }
    oracle_wd = weekday_factor(vals, wd, m.start, e.weekday_window_days)
    oracle_est = {
        "oracle_mean": np.full(true.size, m.rate),
        "oracle_weekday": m.rate * oracle_wd[wd[art]],
    }
    for mode in MODES:
        est_mode: dict[str, np.ndarray] = {"none": np.zeros(true.size), **oracle_est}
        for method in METHODS:
            ms = day_status(mruns, week, n, method, params.max_run_days, mode, t_day)
            us = day_status(unmasked_runs, week, n, method, params.max_run_days, mode, t_day)
            k = f"{method}_{mode}"
            tp = int((ms.flag & art).sum())
            rec[f"tp_{k}"] = tp
            rec[f"fn_{k}"] = int(art.sum()) - tp
            rec[f"fp_{k}"] = int((outside & ms.flag & ~us.flag).sum())
            rec[f"tn_{k}"] = int((outside & ~ms.flag & ~us.flag).sum())
            rec[f"pre_{k}"] = int((outside & us.flag).sum())
            rec[f"lost_{k}"] = int((outside & us.flag & ~ms.flag).sum())
            rec[f"zero_new_{k}"] = int((zero_masked & ms.flag & ~us.flag).sum())
            rec[f"any_{k}"] = bool(tp > 0)
            rec[f"share_{k}"] = tp / max(int(art.sum()), 1)
            hit = ms.flag & masked
            if hit.any():
                first = int(ms.detect_pos[np.nonzero(hit)[0][0]])
                rec[f"delay_{k}"] = max(0, first - m.start)
            else:
                rec[f"delay_{k}"] = np.nan
            so_art = ms.stockout[art]
            lam_art = np.nan_to_num(ms.lam[art])
            est_mode[DETECTOR_ESTIMATOR[method]] = np.where(so_art, lam_art, 0.0)
            if method == "occurrence":
                fac = np.ones(true.size)
                starts = ms.run_start[art]
                for st in np.unique(starts[so_art]):
                    f = weekday_factor(mvals, wd, int(st), e.weekday_window_days)
                    sel = so_art & (starts == st)
                    fac[sel] = f[wd[art][sel]]
                est_mode["occurrence_weekday"] = np.where(so_art, lam_art * fac, 0.0)
        for name in ESTIMATORS:
            err = est_mode[name] - true
            rec[f"abs_{name}_{mode}"] = float(np.abs(err).sum())
            rec[f"err_{name}_{mode}"] = float(err.sum())
    return rec


def detector_metrics(g: pd.DataFrame, method: str, mode: str) -> dict[str, float]:
    k = f"{method}_{mode}"
    tp, fn, fp = (float(g[f"{c}_{k}"].sum()) for c in ("tp", "fn", "fp"))
    zero_new = float(g[f"zero_new_{k}"].sum())
    prec = tp / (tp + fp) if tp + fp > 0 else np.nan
    rec_ = tp / (tp + fn) if tp + fn > 0 else np.nan
    f1 = 2 * prec * rec_ / (prec + rec_) if prec + rec_ > 0 else np.nan
    detected = g[g[f"any_{k}"]]
    return {
        "masks": len(g),
        "series": int(g["series"].nunique()),
        "artificial_days": int(g["artificial_days"].sum()),
        "tp": tp,
        "fn": fn,
        "fp": fp,
        "tn": float(g[f"tn_{k}"].sum()),
        "pre_existing": float(g[f"pre_{k}"].sum()),
        "pre_existing_lost": float(g[f"lost_{k}"].sum()),
        "zero_masked_new_flags": zero_new,
        "precision": prec,
        "precision_literal": tp / (tp + fp + zero_new) if tp + fp + zero_new > 0 else np.nan,
        "recall": rec_,
        "f1": f1,
        "fp_per_1000_outside_days": 1000 * fp / max(float(g["outside_days"].sum()), 1.0),
        "run_recall": float(g[f"any_{method}_mask_end"].mean()) if len(g) else np.nan,
        "share_ge_50pct": float((g[f"share_{method}_mask_end"] >= 0.5).mean()) if len(g) else np.nan,
        "delay_median_days": float(detected[f"delay_{k}"].median()) if len(detected) else np.nan,
        "delay_mean_days": float(detected[f"delay_{k}"].mean()) if len(detected) else np.nan,
    }


def estimator_metrics(g: pd.DataFrame, name: str, mode: str) -> dict[str, float]:
    true = float(g["true_units"].sum())
    ab = float(g[f"abs_{name}_{mode}"].sum())
    er = float(g[f"err_{name}_{mode}"].sum())
    days = float(g["artificial_days"].sum())
    return {
        "wape": ab / true if true > 0 else np.nan,
        "mae": ab / days if days > 0 else np.nan,
        "bias": er / true if true > 0 else np.nan,
        "true_units": true,
        "artificial_days": days,
    }


def weighted(values: dict[str, float], weights: dict[str, float]) -> float:
    """Portfolio-weighted value over strata (NaN if any weighted stratum has no value)."""
    tot = 0.0
    for st, w in weights.items():
        v = values.get(st, np.nan)
        if w > 0 and not np.isfinite(v):
            return float("nan")
        tot += w * (v if np.isfinite(v) else 0.0)
    return tot


@dataclass
class MaskingResult:
    masks: pd.DataFrame
    draw: MaskDraw
    weights: dict[str, float]
    weight_days: dict[str, int]
    unclassified_days: int
    natural_flag_rate: dict[str, dict[str, float]]
    detection: dict[str, dict[str, dict[str, dict[str, float]]]]  # mode -> method -> stratum -> metrics
    estimation: dict[str, dict[str, dict[str, dict[str, float]]]]  # mode -> estimator -> stratum -> metrics
    portfolio: dict[str, dict[str, dict[str, float]]]  # mode -> method/estimator -> metric -> value
    slices: list[dict[str, Any]]
    rule1: dict[str, Any]
    rule2: dict[str, Any]
    meta: dict[str, Any]


def run_masking(panel: DevPanel, cfg: Config) -> MaskingResult:
    """Draw the masks, evaluate every method on them and apply decision rules 1 and 2."""
    params = DetectionParams.from_config(cfg)
    e = cfg.settings.stockout_eval
    seg = cfg.settings.segmentation
    n_series = panel.units.shape[0]
    elig_pos = [np.nonzero(panel.eligible[i])[0] for i in range(n_series)]
    vals = [panel.units[i, p] for i, p in enumerate(elig_pos)]

    # natural flag rate and portfolio weights: every eligible day classed by its own trailing-28 mean
    weight_days = dict.fromkeys(STRATUM_LABELS, 0)
    flagged = {m: dict.fromkeys(STRATUM_LABELS, 0) for m in METHODS}
    unclassified = 0
    unmasked: dict[int, list[SeriesRun]] = {}
    for i in range(n_series):
        if vals[i].size == 0:
            continue
        rate = trailing_rate(vals[i], e.history_days)
        ok = np.isfinite(rate)
        unclassified += int((~ok).sum())
        if not ok.any():
            continue
        st = velocity_stratum(rate[ok], params.strata_edges)
        labels, cnt = np.unique(st, return_counts=True)
        for lab, c in zip(labels, cnt, strict=True):
            weight_days[str(lab)] += int(c)
        runs = _runs_for(panel.units[i], panel.eligible[i], params)
        unmasked[i] = runs
        week = panel.day_week[elig_pos[i]]
        for method in METHODS:
            ds = day_status(runs, week, vals[i].size, method, params.max_run_days, "own_week")
            f = ds.flag[ok]
            if f.any():
                labels, cnt = np.unique(st[f], return_counts=True)
                for lab, c in zip(labels, cnt, strict=True):
                    flagged[method][str(lab)] += int(c)
    total_days = sum(weight_days.values())
    weights = {s: weight_days[s] / total_days for s in STRATUM_LABELS}
    natural = {
        m: {s: flagged[m][s] / weight_days[s] if weight_days[s] else np.nan for s in STRATUM_LABELS}
        for m in METHODS
    }
    log.info("masking_weights", weights=weights, unclassified=unclassified)

    draw = draw_masks(elig_pos, vals, cfg, params)
    log.info("masking_draw", draws=draw.draws, filled=draw.filled)
    weekly = to_weekly(panel.units, panel.day_week, int(panel.day_week.max()) + 1)
    recs = []
    for j, m in enumerate(draw.masks):
        r = evaluate_mask(
            m, panel, elig_pos[m.series], vals[m.series], unmasked.get(m.series, []), params, cfg
        )
        w = int(panel.day_week[elig_pos[m.series][m.start]])
        window = weekly[m.series, max(0, w - 52) : w]
        pat = (
            str(demand_pattern(window[None, :], seg.adi_cutoff, seg.cv2_cutoff)[0])
            if window.size
            else "lumpy"
        )
        r.update(
            mask_id=j,
            item_id=panel.index.at[m.series, "item_id"],
            store_id=panel.index.at[m.series, "store_id"],
            cat_id=panel.index.at[m.series, "cat_id"],
            state_id=panel.index.at[m.series, "state_id"],
            pattern=pat,
            intermittent=pat in ("intermittent", "lumpy"),
        )
        recs.append(r)
    df = pd.DataFrame(recs)
    edges = e.length_bins
    labels_ = [f"{a}-{b - 1}" for a, b in itertools.pairwise(edges)]
    df["length_bin"] = pd.cut(df["length"], bins=edges, right=False, labels=labels_).astype(str)

    detection: dict[str, dict[str, dict[str, dict[str, float]]]] = {}
    estimation: dict[str, dict[str, dict[str, dict[str, float]]]] = {}
    portfolio: dict[str, dict[str, dict[str, float]]] = {}
    for mode in MODES:
        detection[mode] = {}
        estimation[mode] = {}
        portfolio[mode] = {}
        for method in METHODS:
            per = {s: detector_metrics(df[df["stratum"] == s], method, mode) for s in STRATUM_LABELS}
            per["all_masks_pooled"] = detector_metrics(df, method, mode)
            detection[mode][method] = per
            portfolio[mode][method] = {
                k: weighted({s: per[s][k] for s in STRATUM_LABELS}, weights)
                for k in (
                    "precision",
                    "precision_literal",
                    "recall",
                    "f1",
                    "run_recall",
                    "fp_per_1000_outside_days",
                )
            }
        for name in ESTIMATORS:
            per = {s: estimator_metrics(df[df["stratum"] == s], name, mode) for s in STRATUM_LABELS}
            per["all_masks_pooled"] = estimator_metrics(df, name, mode)
            estimation[mode][name] = per
            portfolio[mode][name] = {
                k: weighted({s: per[s][k] for s in STRATUM_LABELS}, weights) for k in ("wape", "bias")
            }

    slices: list[dict[str, Any]] = []
    for dim in SLICES:
        for val, g in df.groupby(dim):
            if len(g) < e.min_slice_masks:
                continue
            for method in METHODS:
                d = detector_metrics(g, method, "own_week")
                q = estimator_metrics(g, DETECTOR_ESTIMATOR[method], "own_week")
                slices.append(
                    {
                        "dimension": dim,
                        "value": str(val),
                        "method": method,
                        "masks": d["masks"],
                        "precision": d["precision"],
                        "recall": d["recall"],
                        "run_recall": d["run_recall"],
                        "wape": q["wape"],
                        "bias": q["bias"],
                    }
                )

    # decision rule 1 (production detector)
    pp = portfolio["own_week"]
    drop = e.rule1_max_drop_pp / 100
    rec_drop = pp["poisson"]["recall"] - pp["occurrence"]["recall"]
    prec_drop = pp["poisson"]["precision"] - pp["occurrence"]["precision"]
    replace = bool(rec_drop <= drop and prec_drop <= drop)
    chosen = "occurrence" if replace else "poisson"
    rule1 = {
        "poisson": {"recall": pp["poisson"]["recall"], "precision": pp["poisson"]["precision"]},
        "occurrence": {"recall": pp["occurrence"]["recall"], "precision": pp["occurrence"]["precision"]},
        "recall_drop_pp": 100 * rec_drop,
        "precision_drop_pp": 100 * prec_drop,
        "max_drop_pp": e.rule1_max_drop_pp,
        "occurrence_replaces_poisson": replace,
        "production_method": chosen,
    }
    # decision rule 2 (where imputation is applied), on the production detector
    det = detection["own_week"][chosen]
    est = estimation["own_week"][DETECTOR_ESTIMATOR[chosen]]
    per_stratum = {}
    impute = []
    for s in STRATUM_LABELS:
        ok_p = bool(det[s]["precision"] >= e.rule2_min_precision)
        ok_r = bool(det[s]["run_recall"] >= e.rule2_min_run_recall)
        ok_w = bool(est[s]["wape"] <= e.rule2_max_wape)
        per_stratum[s] = {
            "precision": det[s]["precision"],
            "run_recall": det[s]["run_recall"],
            "wape": est[s]["wape"],
            "precision_ok": ok_p,
            "run_recall_ok": ok_r,
            "wape_ok": ok_w,
            "impute": ok_p and ok_r and ok_w,
        }
        if ok_p and ok_r and ok_w:
            impute.append(s)
    rule2 = {
        "method": chosen,
        "thresholds": {
            "min_precision": e.rule2_min_precision,
            "min_run_recall": e.rule2_min_run_recall,
            "max_wape": e.rule2_max_wape,
        },
        "per_stratum": per_stratum,
        "impute_strata": impute,
        "withheld_strata": [s for s in STRATUM_LABELS if s not in impute],
    }
    meta = {
        "dev_end_week_idx": panel.dev_end_week_idx,
        "last_dev_date": panel.last_dev_date,
        "item_stores": n_series,
        "eligible_dev_store_days": int(panel.eligible.sum()),
        "classified_store_days": total_days,
        "seed": e.seed,
        "params": params.__dict__,
    }
    return MaskingResult(
        df,
        draw,
        weights,
        weight_days,
        unclassified,
        natural,
        detection,
        estimation,
        portfolio,
        slices,
        rule1,
        rule2,
        meta,
    )


# ----------------------------------------------------------------------------------------------------------------
# report
# ----------------------------------------------------------------------------------------------------------------
def _pct(x: float) -> str:
    return "n/a" if not np.isfinite(x) else f"{100 * x:.1f}%"


def _num(x: float, d: int = 2) -> str:
    return "n/a" if not np.isfinite(x) else f"{x:.{d}f}"


def render_report(r: MaskingResult, run_id: str) -> str:
    """Markdown report: every number is computed above (nothing typed by hand)."""
    L: list[str] = []
    a = L.append
    a("# Stockout masking experiment (DEVELOPMENT data, SYNTHETIC masks)")
    a("")
    a(
        f"Run `{run_id}`. Protocol: evaluation plan v2.2 section 3b (pre-registered 2026-12-20, before measuring)."
    )
    a(
        f"Data: development window only, last day {r.meta['last_dev_date']} (week {r.meta['dev_end_week_idx']}); "
        "frozen weeks were cut from the raw files before any array was built."
    )
    a("")
    a(
        "**What this shows and does not show.** The masks are artificial: real sales were set to 0 and each method was "
        "asked to find and refill them. This measures detection of *artificial* zero runs. It does not establish how "
        "accurately real historical stockouts are identified (M5 has no availability records). P(zero run) is a "
        "screening statistic, not the probability that a stockout happened."
    )
    a("")
    a("## Masks")
    a("")
    a(
        f"Seed {r.meta['seed']}; {r.draw.draws:,} draws; masks per stratum: "
        + ", ".join(f"{s} {n}" for s, n in r.draw.filled.items())
        + "; rejected draws: "
        + ", ".join(f"{k} {v:,}" for k, v in r.draw.rejected.items())
        + "."
    )
    a("")
    a(
        "| Stratum (units/eligible day) | Portfolio weight | Eligible store-days | Natural flag rate Poisson | Natural flag rate occurrence |"
    )
    a("|---|---|---|---|---|")
    for s in STRATUM_LABELS:
        a(
            f"| {s} | {_pct(r.weights[s])} | {r.weight_days[s]:,} | {_pct(r.natural_flag_rate['poisson'][s])} | "
            f"{_pct(r.natural_flag_rate['occurrence'][s])} |"
        )
    a("")
    a(
        f"Weights: share of the {r.meta['classified_store_days']:,} eligible development store-days with 28 eligible "
        f"days of history, each classed by its own trailing-28 mean ({r.unclassified_days:,} days with less history "
        "are not classed). Natural flag rate: share of those days flagged in the real (unmasked) data at the end of "
        "their own week; its truth is unknown."
    )
    for mode in MODES:
        title = {
            "own_week": "Primary: status at the end of each day's own week",
            "mask_end": "Status as of the mask's last day",
            "dev_end": "Status as of the development end (retrospective)",
        }[mode]
        a("")
        a(f"## Detection. {title}")
        a("")
        a(
            "| Method | Stratum | Masks | Artificial days | TP | FN | FP | Precision | Recall | F1 | FP per 1,000 days | Run recall | >=50% found | Delay median (days) |"
        )
        a("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for method in METHODS:
            for s in (*STRATUM_LABELS, "all_masks_pooled"):
                d = r.detection[mode][method][s]
                a(
                    f"| {method} | {s} | {d['masks']} | {d['artificial_days']:,} | {d['tp']:,.0f} | {d['fn']:,.0f} | "
                    f"{d['fp']:,.0f} | {_pct(d['precision'])} | {_pct(d['recall'])} | {_pct(d['f1'])} | "
                    f"{_num(d['fp_per_1000_outside_days'])} | {_pct(d['run_recall'])} | {_pct(d['share_ge_50pct'])} | "
                    f"{_num(d['delay_median_days'], 1)} |"
                )
            p = r.portfolio[mode][method]
            a(
                f"| {method} | **portfolio-weighted** | | | | | | **{_pct(p['precision'])}** | **{_pct(p['recall'])}** | "
                f"{_pct(p['f1'])} | {_num(p['fp_per_1000_outside_days'])} | {_pct(p['run_recall'])} | | |"
            )
        a("")
        a("| Estimator | " + " | ".join(STRATUM_LABELS) + " | Pooled | Portfolio-weighted |")
        a("|---|" + "---|" * (len(STRATUM_LABELS) + 2))
        for name in ESTIMATORS:
            cells = [
                f"{_pct(r.estimation[mode][name][s]['wape'])} / {_pct(r.estimation[mode][name][s]['bias'])}"
                for s in (*STRATUM_LABELS, "all_masks_pooled")
            ]
            pw = r.portfolio[mode][name]
            a(f"| {name} | " + " | ".join(cells) + f" | {_pct(pw['wape'])} / {_pct(pw['bias'])} |")
        a("")
        a(
            "Cells: WAPE / bias on artificial days. Oracle rows know every masked day (imputation ceiling, not deployable)."
        )
    a("")
    a("## Sensitivity: masked days whose original units were 0")
    a("")
    a(
        "These days are part of the artificial run but are neither positives nor negatives (section 3b). Counting their "
        "new flags as false positives gives the *literal* precision below (primary evaluation time)."
    )
    a("")
    a("| Method | Zero masked days newly flagged | Precision | Literal precision |")
    a("|---|---|---|---|")
    for method in METHODS:
        d = r.detection["own_week"][method]["all_masks_pooled"]
        p = r.portfolio["own_week"][method]
        a(
            f"| {method} | {d['zero_masked_new_flags']:,.0f} | {_pct(p['precision'])} (weighted) | "
            f"{_pct(p['precision_literal'])} (weighted) |"
        )
    a("")
    a("## Breakdowns (primary time; cells with >= 30 masks)")
    a("")
    a("| Dimension | Value | Method | Masks | Precision | Recall | Run recall | Imputation WAPE | Bias |")
    a("|---|---|---|---|---|---|---|---|---|")
    for c in r.slices:
        a(
            f"| {c['dimension']} | {c['value']} | {c['method']} | {c['masks']} | {_pct(c['precision'])} | "
            f"{_pct(c['recall'])} | {_pct(c['run_recall'])} | {_pct(c['wape'])} | {_pct(c['bias'])} |"
        )
    a("")
    a("## Decision rule 1: production detector")
    a("")
    r1 = r.rule1
    a(
        f"Portfolio-weighted at the primary time: Poisson recall {_pct(r1['poisson']['recall'])}, precision "
        f"{_pct(r1['poisson']['precision'])}; occurrence recall {_pct(r1['occurrence']['recall'])}, precision "
        f"{_pct(r1['occurrence']['precision'])}. Drop (Poisson minus occurrence): recall {r1['recall_drop_pp']:.2f} pp, "
        f"precision {r1['precision_drop_pp']:.2f} pp (limit {r1['max_drop_pp']:.1f} pp each)."
    )
    a("")
    a(
        f"**Result: {'occurrence replaces Poisson' if r1['occurrence_replaces_poisson'] else 'Poisson stays'}** "
        f"(production detector: `{r1['production_method']}`)."
    )
    a("")
    a("## Decision rule 2: where imputation is applied")
    a("")
    r2 = r.rule2
    t = r2["thresholds"]
    a(
        f"Detector `{r2['method']}` + trailing mean, primary time. Impute only if precision >= {_pct(t['min_precision'])}, "
        f"run recall >= {_pct(t['min_run_recall'])} and WAPE <= {_pct(t['max_wape'])}."
    )
    a("")
    a("| Stratum | Precision | Run recall | WAPE | Decision |")
    a("|---|---|---|---|---|")
    for s, v in r2["per_stratum"].items():
        a(
            f"| {s} | {_pct(v['precision'])} | {_pct(v['run_recall'])} | {_pct(v['wape'])} | "
            f"{'impute' if v['impute'] else 'withhold (keep observed POS; uncertainty flag)'} |"
        )
    a("")
    a(
        f"**Result:** impute in {r2['impute_strata'] or 'no stratum'}; withhold in {r2['withheld_strata'] or 'none'}."
    )
    a("")
    a("## Historical figure (v1, HISTORICAL, not re-measured)")
    a("")
    a(
        "The v1 experiment reported 97.2% precision; with matching counts it is 2,449 / (2,449 + 117) = 95.44% "
        "(withdrawn and corrected in evaluation plan v2.2 section 3b). The two experiments differ in design "
        "(v1: Poisson, end-of-data status, high-velocity series only) and are not comparable."
    )
    return "\n".join(L) + "\n"


def result_json(r: MaskingResult, run_id: str) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "label": "SYNTHETIC masks on DEVELOPMENT data (eval plan v2.2 section 3b)",
        "meta": r.meta,
        "draw": {"draws": r.draw.draws, "filled": r.draw.filled, "rejected": r.draw.rejected},
        "weights": r.weights,
        "weight_days": r.weight_days,
        "unclassified_days": r.unclassified_days,
        "natural_flag_rate": r.natural_flag_rate,
        "detection": r.detection,
        "estimation": r.estimation,
        "portfolio": r.portfolio,
        "slices": r.slices,
        "rule1": r.rule1,
        "rule2": r.rule2,
    }


def load_bundle(cfg: Config) -> tuple[RawBundle, list[Path]]:
    adapter = M5Adapter(cfg.path("raw"), tuple(cfg.context.categories_in_scope))
    return adapter.load(), adapter.paths()


def run_experiment(cfg: Config, release: bool | None = None, bundle: RawBundle | None = None) -> str:
    """One manifest-tracked run: dev panel -> masks -> metrics -> rules -> report. No model training, no AI."""
    with RunContext(cfg, "stockout-masking", release=release) as run:
        if bundle is None:
            bundle, paths = load_bundle(cfg)
            for p in paths:
                run.record_raw_file(p)
        else:
            run.add("input_note", "in-memory bundle (SYNTHETIC or test data); no raw files read")
        panel = dev_panel(bundle, cfg)
        run.record_seed("stockout_masking", cfg.settings.stockout_eval.seed)
        res = run_masking(panel, cfg)
        masks_path = run.dir / "stockout_masks_SYNTHETIC.csv"
        tmp = masks_path.with_suffix(".tmp")
        res.masks.to_csv(tmp, index=False)
        tmp.replace(masks_path)
        run.record_output_file(masks_path)
        rep = cfg.path("reports") / STOCKOUT_MASKING_REPORT
        js = cfg.path("reports") / STOCKOUT_MASKING_JSON
        atomic_write_text(rep, render_report(res, run.run_id))
        atomic_write_json(js, result_json(res, run.run_id))
        run.record_output_file(rep)
        run.record_output_file(js)
        run.add("rule1", res.rule1)
        run.add("rule2", {k: v for k, v in res.rule2.items() if k != "per_stratum"})
        run.add(
            "evaluation_window",
            {"last_dev_date": panel.last_dev_date, "dev_end_week_idx": panel.dev_end_week_idx},
        )
        log.info(
            "stockout_masking_done",
            run_id=run.run_id,
            production_method=res.rule1["production_method"],
            impute_strata=res.rule2["impute_strata"],
        )
        return run.run_id
