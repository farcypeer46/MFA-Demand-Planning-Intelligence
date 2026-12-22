"""Rolling-origin backtest: forecast at every weekly origin, retrain every block (retrain monthly, forecast weekly).

Eval plan v2.4 (section 14). Week positions are 0-based (position = week_idx - 1); an origin T is the last observed
week. Windows come from the registered number of week positions (ADR-020), never from the length of truncated input.

Rules enforced here:
- Primary target = observed POS (ADR-021). The secondary target is estimated demand as known at the scoring vintage
  (the development end for the dev window, P2-03), never at the data end.
- Shared maturity rule (`conformal.matured`): an outcome (T, h) is usable at cutoff c only if T + h <= c. Used for
  block calibration and for the final offsets (c = dev end, P2-01) handed to the test window and the cycle.
- Feature vintage (P2-17): training rows at origin t use the snapshot at t (`FeatureCache`).
- Track A / Track B separation (P2-04/P2-23): Track A models never receive a SYNTHETIC promotion record or a target-week
  promotion covariate. The Track B scenario model is trained and predicted separately.
- Complete forecasts: a model with a missing or non-finite forecast on an eligible cell fails (`require_complete`).
The frozen test window is only produced when `window="test"` (make eval-final; never in Phase 2 remediation).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from mfa.config import Config, SignalLiftCfg
from mfa.demand_forecasting import baselines as bl
from mfa.demand_forecasting.conformal import Offsets, apply_interval_offsets, cqr_offsets, matured
from mfa.demand_forecasting.lgbm import LgbmModels, train
from mfa.demand_forecasting.npi import npi_analogue
from mfa.demand_forecasting.segment import (
    ABC_BASIS_LEGACY,
    ABC_BASIS_OBSERVED,
    abc_class,
    champion_segment,
    high_revenue,
    post_launch_window,
    xyz_class,
)
from mfa.feature_engineering.arrays import WeeklyArrays
from mfa.feature_engineering.build import (
    FEATURE_SETS,
    FEATURES_A,
    Codes,
    FeatureCache,
    feature_schema_hash,
    make_codes,
    realized_known,
)
from mfa.frames import rows
from mfa.log import get_logger

log = get_logger(__name__)

METHOD_VERSION = "v2.4"
CANDIDATES = ["naive", "snaive", "ma8", "ets", "croston", "tsb", "lgbm"]


class IncompleteForecastError(ValueError):
    """A model has a missing or non-finite forecast on an eligible cell (eval plan v2.4 14.3)."""


@dataclass(frozen=True)
class LgbmSpec:
    """One LightGBM model variant (eval plan v2.4 14.3, 14.4, 14.8). One registered change from the reference each."""

    name: str
    feature_set: str = "A"  # A | C | scenario
    label: str = "pos"  # pos (observed POS) | est (estimated demand as known at the training cutoff)
    objective: str = "tweedie"  # tweedie | l1
    quantiles: bool = False
    dev_blocks_only: bool = False  # challengers: trained at the 4 dev block starts only
    track: str = "A"


REFERENCE = LgbmSpec("lgbm", quantiles=True)
SCENARIO = LgbmSpec("lgbm_promo_scenario", feature_set="scenario", track="B")
CHALLENGERS = {
    "lgbm_est": LgbmSpec("lgbm_est", label="est", dev_blocks_only=True),
    "lgbm_avail": LgbmSpec("lgbm_avail", feature_set="C", dev_blocks_only=True),
    "lgbm_median": LgbmSpec("lgbm_median", objective="l1", dev_blocks_only=True),
}


@dataclass(frozen=True)
class Windows:
    """Origin positions and block starts for each evaluation window."""

    warmup: list[int]
    dev: list[int]
    test: list[int]
    dev_end: int  # last dev-scored target position (also the development data cutoff)
    block_starts: list[int]
    test_block_starts: list[int]


def make_windows(W: int, cfg: Config) -> Windows:
    """Derive windows from the registered number of week positions W per the plan."""
    b = cfg.settings.backtest
    test_start = W - b.test_weeks  # first test target position
    dev_end = test_start - 1  # last dev target position
    dev_first = dev_end - b.dev_blocks * b.block_weeks
    warm_first = dev_first - b.warmup_blocks * b.block_weeks
    warmup = list(range(warm_first, dev_first))
    dev = list(range(dev_first, dev_end))
    test = list(range(dev_end, W - 1))
    blocks = list(range(warm_first, dev_end, b.block_weeks))
    test_blocks = list(range(dev_end, W - 1, b.block_weeks))
    return Windows(
        warmup=warmup, dev=dev, test=test, dev_end=dev_end, block_starts=blocks, test_block_starts=test_blocks
    )


@dataclass
class BacktestResult:
    """Arrays indexed [series, origin, h-1]. `scored` marks rows that count in metrics (the fixed cohort)."""

    origins: np.ndarray
    window: np.ndarray  # per origin: 'warmup' | 'dev' | 'test' | 'cycle'
    block: np.ndarray  # per origin: retrain block start position
    H: int
    keys: pd.DataFrame
    forecasts: dict[str, np.ndarray]
    p10: dict[str, np.ndarray]
    p90: dict[str, np.ndarray]
    actual: np.ndarray  # PRIMARY: observed POS of the target week (NaN outside observed data)
    actual_raw: np.ndarray  # same array as `actual` (kept for older readers)
    scored: np.ndarray
    segment: np.ndarray  # (n, O) champion segment at the origin (demand pattern or 'npi')
    abc: np.ndarray
    xyz: np.ndarray
    promo_target: (
        np.ndarray
    )  # promotion-confirmation proxy at the target (hindsight as of the scoring vintage)
    known_promo: np.ndarray  # Track B: SYNTHETIC record covers the target week
    price_target: np.ndarray
    feature_importance: dict[str, float] = field(default_factory=dict)
    final_offsets: dict[str, np.ndarray] = field(default_factory=dict)
    signal_lift: np.ndarray | None = None  # (n, O, H) lift applied where a signal is known (A25)
    # v2.4 additions
    actual_est: np.ndarray | None = None  # SECONDARY: estimated demand as known at the scoring vintage
    eligible: np.ndarray | None = None  # target on sale, >= launch, observed (before the window restriction)
    pattern: np.ndarray | None = None  # (n, O) demand pattern at the origin
    high_revenue: np.ndarray | None = None  # (n, O)
    price_cut_target: np.ndarray | None = None
    stockout_target: np.ndarray | None = None  # stockout day flagged at the target week (as of the vintage)
    event_target: np.ndarray | None = None  # (O, H)
    moving_holiday: np.ndarray | None = None  # (O, H)
    raw_p10: dict[str, np.ndarray] = field(default_factory=dict)
    raw_p90: dict[str, np.ndarray] = field(default_factory=dict)
    crossed: dict[str, np.ndarray] = field(default_factory=dict)
    calibration: list[dict[str, Any]] = field(default_factory=list)
    fallbacks: dict[str, int] = field(default_factory=dict)
    fit_counts: dict[str, int] = field(default_factory=dict)
    champion_choices: dict[int, dict[str, str]] = field(default_factory=dict)
    selection_log: list[dict[str, Any]] = field(default_factory=list)
    final_offset_detail: dict[str, dict[str, list[float]]] = field(default_factory=dict)
    model_info: dict[str, dict[str, str]] = field(default_factory=dict)
    scoring_vintage: int = -1
    method_version: str = METHOD_VERSION
    abc_basis: str = ABC_BASIS_OBSERVED
    category_codes: dict[str, dict[str, int]] = field(default_factory=dict)
    timings: dict[str, float] = field(default_factory=dict)
    model_failures: dict[str, str] = field(
        default_factory=dict
    )  # optional model -> error (P2-14; never silent)
    feature_schema: dict[str, str] = field(default_factory=dict)  # LightGBM model -> feature_schema_hash
    boosters: dict[str, str] = field(
        default_factory=dict
    )  # LightGBM model -> last block point booster (text)

    def target_positions(self) -> np.ndarray:
        """(O, H) target week positions."""
        return np.asarray(self.origins[:, None] + np.arange(1, self.H + 1)[None, :])


SOURCE_PRIORITY = {
    "retailer_feed": 0,
    "email": 1,
}  # same known week: the calendar first, then the email (later)


def revision_order(events: pd.DataFrame) -> pd.DataFrame:
    """Promotion records in revision order (ADR-017, D20 tie-break): known_from_idx, then source priority
    (calendar < email), then the exact known-from date inside the week, then record_id. The last record known at an
    origin wins; a later revision never changes an earlier origin because only records with known_from <= origin are
    considered."""
    ev = events.copy()
    src = ev["source"] if "source" in ev else pd.Series("email", index=ev.index)
    ev["_prio"] = src.map(SOURCE_PRIORITY).fillna(1).astype(int)
    day = ev["known_from_date"] if "known_from_date" in ev else pd.Series("", index=ev.index)
    ev["_day"] = day.fillna("").astype(str)
    rid = ev["record_id"] if "record_id" in ev else pd.Series(np.arange(len(ev)).astype(str), index=ev.index)
    ev["_rid"] = rid.astype(str)
    keys = ["known_from_idx", "_prio", "_day", "_rid"]
    return ev.sort_values(keys, kind="stable").drop(columns=["_prio", "_day", "_rid"])


def build_known(
    arr: WeeklyArrays, events: pd.DataFrame | None, origins: list[int], H: int
) -> tuple[np.ndarray, np.ndarray]:
    """Track B: promo knowledge per origin from SYNTHETIC records (latest record known at T wins; cancels remove).

    events columns: item_id, state_id, start_idx, end_idx, discount_pct, known_from_idx, action (week_idx based).
    Returns ratio (n, O, H) with NaN where a promo is known without a discount, and promo flag (n, O, H).
    """
    n, O = arr.n, len(origins)
    ratio = np.ones((n, O, H))
    promo = np.zeros((n, O, H), dtype=bool)
    if events is None or events.empty:
        return ratio, promo
    pos = {(r.item_id, r.state_id): i for i, r in enumerate(rows(arr.keys))}
    ev = revision_order(events)
    for o, T in enumerate(origins):
        known = ev[ev["known_from_idx"] - 1 <= T]
        latest = known.groupby(["item_id", "state_id", "start_idx"], sort=False).tail(1)
        for r in rows(latest):
            if r.action == "cancel" or (r.item_id, r.state_id) not in pos:
                continue
            i = pos[(r.item_id, r.state_id)]
            for h in range(1, H + 1):
                t_idx = T + h + 1  # week_idx of target
                if r.start_idx <= t_idx <= r.end_idx:
                    promo[i, o, h - 1] = True
                    ratio[i, o, h - 1] = (1 - r.discount_pct / 100.0) if pd.notna(r.discount_pct) else np.nan
    return ratio, promo


def model_registry(names: list[str], cfg: Config) -> dict[str, dict[str, str]]:
    """Track, information set, history input, training target and objective for every produced model (14.4)."""
    from mfa.demand_forecasting.tracks import MODEL_INFORMATION_SET, model_track

    hist = cfg.settings.forecast.history_input
    out: dict[str, dict[str, str]] = {}
    specs = {REFERENCE.name: REFERENCE, SCENARIO.name: SCENARIO, **CHALLENGERS}
    for m in names:
        spec = specs.get(m)
        info = {
            "track": model_track(m),
            "information_set": MODEL_INFORMATION_SET.get(m, "unregistered"),
            "history_input": hist,
            "training_target": "n/a (no training)",
            "objective": "n/a",
        }
        if m in ("lgbm_signal", "lgbm_promo_baseline"):
            spec = SCENARIO
        if spec is not None:
            info["training_target"] = (
                "observed POS" if spec.label == "pos" else "estimated demand as known at the training cutoff"
            )
            info["objective"] = spec.objective
            info["feature_set"] = spec.feature_set
        out[m] = info
    return out


def require_complete(forecasts: dict[str, np.ndarray], mask: np.ndarray, models: list[str]) -> None:
    """Fail if any listed model lacks a finite forecast on a cell of `mask` (cells are never intersected away)."""
    for m in models:
        if m not in forecasts:
            raise IncompleteForecastError(f"model {m!r} produced no forecasts")
        bad = mask & ~np.isfinite(forecasts[m])
        if bad.any():
            raise IncompleteForecastError(
                f"model {m!r}: {int(bad.sum())} eligible cells without a finite forecast"
            )


def training_origins(T0: int, cfg: Config) -> list[int]:
    b = cfg.settings.backtest
    lo = max(53 + 13, T0 - b.train_origin_lookback_weeks)
    return list(range(lo, T0, b.train_origin_step))


def training_set(
    cache: FeatureCache, arr: WeeklyArrays, T0: int, cfg: Config, spec: LgbmSpec
) -> tuple[np.ndarray, np.ndarray]:
    """Training rows for a model trained at cutoff T0 (fit cutoff): origins t < T0 with labels t + h <= T0.

    Features come from the snapshot at t (cache). Labels: observed POS, or (approach B) estimated demand as known at
    T0 from `arr`'s availability index. Row filter: target on sale and t - launch(as known at T0) >= min history."""
    H = cache.H
    s = cfg.settings
    names = FEATURES_A if spec.feature_set == "scenario" else FEATURE_SETS[spec.feature_set]
    launch0 = np.where(arr.launch <= T0, arr.launch, arr.W)
    if spec.label == "est":
        imputed0, _, _ = (
            arr.source.availability.weekly_asof(T0) if arr.source is not None else (None, None, None)
        )
        if imputed0 is None:
            raise ValueError("approach B needs arrays with an availability index")
        labels = np.nan_to_num(arr.y_raw) + imputed0
    else:
        labels = arr.y_raw
    a0 = arr.at(T0) if spec.feature_set == "scenario" else None
    Xs, ys = [], []
    for t in training_origins(T0, cfg):
        k = min(H, T0 - t)
        if k <= 0:
            continue
        F = cache.select(t, names, k)
        tgt = t + np.arange(1, k + 1)
        lab = labels[:, tgt]
        ok = arr.on_sale[:, tgt] & ((t - launch0) >= s.forecast.min_history_weeks)[:, None]
        if a0 is not None:
            ratio, promo = realized_known(a0, t, list(range(1, k + 1)), a0.promo)
            F = np.concatenate(
                [F, ratio[:, :, None].astype(np.float32), promo[:, :, None].astype(np.float32)], axis=2
            )
        Xs.append(F[ok])
        ys.append(lab[ok])
    X, y = np.concatenate(Xs), np.concatenate(ys)
    if not np.isfinite(y).all():
        raise ValueError(f"{spec.name}: non-finite training labels at T0={T0}")
    return X, y


def training_matrix(
    arr: WeeklyArrays, C: np.ndarray | None, codes: Codes, T0: int, cfg: Config, spec: LgbmSpec = REFERENCE
) -> tuple[np.ndarray, np.ndarray]:
    """Training rows at cutoff T0 with a fresh feature cache (C is unused; kept for call compatibility)."""
    sg = cfg.settings.segmentation
    cache = FeatureCache(
        arr, codes, sg.window_weeks, sg.adi_cutoff, sg.cv2_cutoff, cfg.context.planning.horizon_weeks
    )
    return training_set(cache, arr, T0, cfg, spec)


def predict_origin(
    mdl: LgbmModels,
    cache: FeatureCache,
    T: int,
    spec: LgbmSpec,
    ratio: np.ndarray | None = None,
    promo: np.ndarray | None = None,
) -> tuple[np.ndarray, dict[float, np.ndarray]]:
    """Point and raw quantile forecasts (n, H) at origin T from the snapshot at T."""
    n, H = cache.arr.n, cache.H
    names = FEATURES_A if spec.feature_set == "scenario" else FEATURE_SETS[spec.feature_set]
    F = cache.select(T, names)
    if spec.feature_set == "scenario":
        r = np.ones((n, H)) if ratio is None else np.where(np.isfinite(ratio), ratio, 1.0)
        p = np.zeros((n, H), dtype=bool) if promo is None else promo
        F = np.concatenate([F, r[:, :, None].astype(np.float32), p[:, :, None].astype(np.float32)], axis=2)
    point, qs = mdl.predict(F.reshape(n * H, -1))
    return point.reshape(n, H), {q: v.reshape(n, H) for q, v in qs.items()}


def lgbm_forecasts(
    arr: WeeklyArrays,
    cache: FeatureCache,
    cfg: Config,
    spec: LgbmSpec,
    origins: list[int],
    blocks: list[int],
    dev_blocks: list[int] | None = None,
    scenario_inputs: dict[str, tuple[np.ndarray, np.ndarray]] | None = None,
    importance: dict[str, float] | None = None,
    keep: dict[str, str] | None = None,
) -> tuple[dict[str, np.ndarray], dict[str, np.ndarray], dict[str, np.ndarray], int]:
    """Train `spec` at each block start (or the dev block starts only) and forecast every origin of its blocks.

    Returns (point forecasts by output name, raw P10, raw P90, number of fits). Origins outside trained blocks hold NaN.
    scenario_inputs (Track B only): output name -> (ratio (n, O, H), promo (n, O, H)).
    keep: receives the last trained block's point booster as text under the spec name (run folder only, P2-14)."""
    s = cfg.settings
    H = cache.H
    n, O = arr.n, len(origins)
    train_blocks = list(dev_blocks) if (spec.dev_blocks_only and dev_blocks is not None) else list(blocks)
    block_of = np.array([max(b for b in blocks if b <= T) for T in origins])
    outs = list(scenario_inputs) if scenario_inputs else [spec.name]
    point = {k: np.full((n, O, H), np.nan) for k in outs}
    lo = {spec.name: np.full((n, O, H), np.nan)} if spec.quantiles else {}
    hi = {spec.name: np.full((n, O, H), np.nan)} if spec.quantiles else {}
    q_lo, q_hi = s.forecast.quantiles
    fits = 0
    for b in train_blocks:
        t0 = time.perf_counter()
        X, y = training_set(cache, arr, b, cfg, spec)
        names = list(FEATURE_SETS[spec.feature_set])
        mdl = train(
            X,
            y,
            s.forecast.lgbm,
            list(s.forecast.quantiles) if spec.quantiles else [],
            s.seed,
            b,
            names,
            spec.objective,
        )
        fits += 1 + len(mdl.quantiles)
        log.info(
            "lgbm_train", model=spec.name, block=b, rows=len(y), seconds=round(time.perf_counter() - t0, 1)
        )
        if importance is not None:
            for nm, v in zip(mdl.point.feature_name(), mdl.point.feature_importance("gain"), strict=True):
                importance[nm] = importance.get(nm, 0.0) + float(v)
        del X, y
        for o in np.nonzero(block_of == b)[0]:
            T = int(origins[o])
            for out in outs:
                ratio = promo = None
                if scenario_inputs:
                    ratio, promo = scenario_inputs[out][0][:, o, :], scenario_inputs[out][1][:, o, :]
                p, qs = predict_origin(mdl, cache, T, spec, ratio, promo)
                point[out][:, o, :] = p
                if spec.quantiles:
                    lo[spec.name][:, o, :] = qs[q_lo]
                    hi[spec.name][:, o, :] = qs[q_hi]
        if keep is not None:
            keep[spec.name] = mdl.point.model_to_string()
    return point, lo, hi, fits


def calibrate_blocks(
    origins: np.ndarray,
    block_of: np.ndarray,
    blocks: list[int],
    actual: np.ndarray,
    eligible: np.ndarray,
    raw_lo: np.ndarray,
    raw_hi: np.ndarray,
    H: int,
    coverage: float,
    min_rows: int,
    initial: np.ndarray | None = None,
    final_cutoff: int | None = None,
    model: str = "",
) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[dict[str, Any]], Offsets | None]:
    """CQR per block from the previous block's matured cells of the same model (14.7), applied without point forcing.

    Calibration rows for block b: origins in the previous block, T + h <= b, eligible, finite. The first block uses
    `initial` (handed-over offsets) or zeros. Final offsets (if final_cutoff): the last block's matured cells."""
    lo_arr, hi_arr = raw_lo.copy(), raw_hi.copy()
    crossed = np.zeros(raw_lo.shape, dtype=bool)
    info: list[dict[str, Any]] = []
    h_full = np.broadcast_to(np.arange(1, H + 1)[None, None, :], raw_lo.shape)

    def rows_for(prev_block: int, cutoff: int) -> np.ndarray:
        m = (block_of == prev_block)[None, :, None] & matured(origins, H, cutoff)[None] & eligible
        return np.asarray(m & np.isfinite(actual) & np.isfinite(raw_lo) & np.isfinite(raw_hi))

    for bi, b in enumerate(blocks):
        in_b = block_of == b
        if not in_b.any():
            continue
        if bi > 0:
            m = rows_for(blocks[bi - 1], b)
            offs = cqr_offsets(actual[m], raw_lo[m], raw_hi[m], h_full[m], H, coverage, min_rows)
            q, source = offs.q, f"block {blocks[bi - 1]} matured <= {b}"
            info.append(
                {
                    "model": model,
                    "block": b,
                    "source": source,
                    "n": offs.n.tolist(),
                    "pooled": offs.pooled.tolist(),
                    "q": q.tolist(),
                }
            )
        else:
            q = np.zeros(H) if initial is None else np.asarray(initial)
            info.append(
                {
                    "model": model,
                    "block": b,
                    "source": "handed over" if initial is not None else "none (zeros)",
                    "n": [0] * H,
                    "pooled": [False] * H,
                    "q": list(map(float, q)),
                }
            )
        sl = (slice(None), in_b, slice(None))
        hidx = np.broadcast_to(np.arange(H)[None, None, :], lo_arr[sl].shape)
        lo_arr[sl], hi_arr[sl], crossed[sl] = apply_interval_offsets(raw_lo[sl], raw_hi[sl], hidx, q)
    final = None
    if final_cutoff is not None:
        m = rows_for(blocks[-1], final_cutoff)
        final = cqr_offsets(actual[m], raw_lo[m], raw_hi[m], h_full[m], H, coverage, min_rows)
    return lo_arr, hi_arr, crossed, info, final


def origin_segments(
    arr: WeeklyArrays, cache: FeatureCache, origins: list[int], cfg: Config
) -> dict[str, np.ndarray]:
    """Segments known at each origin: demand pattern, champion segment, ABC (observed revenue), XYZ, high revenue."""
    sg = cfg.settings.segmentation
    n, O = arr.n, len(origins)
    out = {k: np.empty((n, O), dtype=object) for k in ("pattern", "segment", "abc", "xyz")}
    out["high_revenue"] = np.zeros((n, O), dtype=bool)
    item, state = arr.keys["item_id"].to_numpy(), arr.keys["state_id"].to_numpy()
    for o, T in enumerate(origins):
        a = arr.at(T)
        pat = cache.segment(T)
        out["pattern"][:, o] = pat
        out["segment"][:, o] = champion_segment(pat, a.launch, a.censored, T, sg.npi_weeks)
        lo = max(0, T - sg.window_weeks + 1)
        if a.revenue.size:
            rev = np.nansum(a.revenue[:, lo : T + 1], axis=1)
        else:  # legacy basis (pre-v2.4 table), labeled in outputs
            rev = np.nansum(
                np.nan_to_num(a.y_est[:, lo : T + 1]) * np.nan_to_num(a.price[:, lo : T + 1]), axis=1
            )
        out["abc"][:, o] = abc_class(rev, sg.abc_cutoffs, item, state)
        out["high_revenue"][:, o] = high_revenue(rev, cfg.settings.evaluation.high_revenue_share, item, state)
        w, inside = post_launch_window(np.nan_to_num(a.y), a.launch, T, sg.window_weeks)
        out["xyz"][:, o] = xyz_class(w, sg.xyz_cutoffs, inside)
    return out


def run_backtest(
    arr: WeeklyArrays,
    cfg: Config,
    window: str = "dev",
    signals: pd.DataFrame | None = None,
    with_statsforecast: bool = True,
    initial_offsets: dict[str, np.ndarray] | None = None,
    cycle_origin: int | None = None,
    track_b: bool = True,
    challengers: dict[str, LgbmSpec] | None = None,
    cache: FeatureCache | None = None,
) -> BacktestResult:
    """Produce forecasts for warm-up + dev (window='dev'), the frozen test window (window='test'), or a single
    planning-cycle origin (window='cycle', targets may lie beyond the data).

    challengers: extra Track A LightGBM variants (dev blocks only), e.g. CHALLENGERS. Track B (scenario model,
    `planner_proxy`, `lgbm_signal`) is produced only when `track_b` is True."""
    timings: dict[str, float] = {}
    t_start = time.perf_counter()
    s = cfg.settings
    H = cfg.context.planning.horizon_weeks
    W = arr.W
    if arr.observed_until is not None and s.backtest.registered_weeks != W:
        raise ValueError(
            f"development arrays have {W} positions; registered {s.backtest.registered_weeks} (ADR-020)"
        )
    win = make_windows(W, cfg)
    last_obs = W - 1 if arr.observed_until is None else int(arr.observed_until)
    if window == "dev":
        origins = win.warmup + win.dev
        blocks = win.block_starts
        labels = ["warmup"] * len(win.warmup) + ["dev"] * len(win.dev)
        vintage = win.dev_end
    elif window == "test":
        origins = win.test
        blocks = win.test_block_starts
        labels = ["test"] * len(win.test)
        vintage = last_obs
    elif window == "cycle" and cycle_origin is not None:
        origins = [cycle_origin]
        blocks = [cycle_origin]
        labels = ["cycle"]
        vintage = cycle_origin
        last_obs = min(last_obs, cycle_origin)  # the cycle never reads outcomes after its origin
    else:
        raise ValueError(window)
    if vintage > last_obs:
        raise ValueError(f"scoring vintage {vintage} after the last observed position {last_obs}")
    dev_blocks = [b for b in blocks if b >= (win.dev[0] if window == "dev" else blocks[0])]
    O = len(origins)
    org = np.array(origins)
    codes = make_codes(arr)
    sg = s.segmentation
    cache = cache or FeatureCache(arr, codes, sg.window_weeks, sg.adi_cutoff, sg.cv2_cutoff, H)
    block_of = np.array([max(b for b in blocks if b <= T) for T in origins])

    # OUTCOME side: POS targets (primary), estimate as of the scoring vintage (secondary), cohort mask
    tgt = org[:, None] + np.arange(1, H + 1)[None, :]
    inside = tgt <= last_obs
    tc = np.minimum(tgt, W - 1)
    v = arr.at(vintage)
    actual = np.where(inside[None], arr.y_raw[:, tc], np.nan)
    actual_est = np.where(inside[None], v.y_est[:, tc], np.nan)
    eligible = arr.on_sale[:, tc] & (tc[None] >= v.launch[:, None, None]) & inside[None]
    if window == "dev":
        in_window = (tgt <= win.dev_end)[None] & (np.array(labels) != "warmup")[None, :, None]
    elif window == "cycle":
        in_window = np.zeros((1, O, H), dtype=bool)
    else:
        in_window = (tgt >= win.dev_end + 1)[None] & inside[None]
    scored = eligible & in_window
    price_target = np.where(inside[None], arr.price[:, tc], np.nan)
    promo_target = np.where(inside[None], v.promo[:, tc], False)
    price_cut_target = np.where(inside[None], arr.price_cut[:, tc], False)
    stockout_target = np.where(inside[None], v.stockout_days[:, tc] > 0, False)
    event_target = (arr.events[tc].sum(axis=2) > 0) & inside
    if arr.event_ly.size:
        ely = arr.event_ly[tc]
        moving = event_target & (ely >= 0) & (ely != tc - bl.SEASON)
    else:
        moving = np.zeros_like(event_target)
    timings["outcomes_s"] = time.perf_counter() - t_start

    seg = origin_segments(arr, cache, origins, cfg)
    timings["segments_s"] = time.perf_counter() - t_start

    # baselines (Track A, POS history)
    fallbacks: dict[str, int] = {}
    fc = bl.simple_baselines(arr, origins, H)
    if arr.fiscal_ly.size:
        fc["snaive_fiscal"] = bl.snaive_aligned(arr, origins, H, arr.fiscal_ly)
        fc["snaive_event"] = bl.snaive_aligned(arr, origins, H, arr.event_ly)
    failures: dict[str, str] = {}
    if with_statsforecast:
        try:
            fc.update(bl.statsforecast_baselines(arr, origins, H, counts=fallbacks))
            log.info("statsforecast_done", origins=O)
        except Exception as e:  # isolated (P2-14): recorded; registered runs then stop at require_complete
            failures["statsforecast"] = f"{type(e).__name__}: {e}"
            log.error("model_failed", model="statsforecast", error=failures["statsforecast"])
    timings["baselines_s"] = time.perf_counter() - t_start
    npi_fc, npi_info = npi_analogue(arr, origins, H, s.forecast.npi_analogue, sg.npi_weeks)
    fc["npi_analogue"] = npi_fc  # exploratory benchmark, NPI cells only (NaN elsewhere); never a candidate
    fallbacks["npi_analogue_series_origins"] = npi_info.npi_series_cells
    fallbacks["npi_analogue_fallback_ma8"] = npi_info.fallback_ma8
    for g, c in (npi_info.group_counts or {}).items():
        fallbacks[f"npi_analogue_group_{g}"] = c
    pp = s.forecast.planner_proxy
    fc["planner_proxy_i0"] = bl.planner_proxy_i0(
        arr, origins, H, fc["snaive"], pp.growth_window_weeks, pp.growth_clip
    )

    # LightGBM reference (Track A): approach A, Tweedie, FEATURES_A, quantile bounds
    # The reference model is not isolated: the champion and its intervals depend on it, so its failure stops the run.
    importance: dict[str, float] = {}
    fit_counts: dict[str, int] = {}
    boosters: dict[str, str] = {}
    schema: dict[str, str] = {REFERENCE.name: feature_schema_hash(FEATURE_SETS[REFERENCE.feature_set])}
    pts, lo_raw, hi_raw, fits = lgbm_forecasts(
        arr, cache, cfg, REFERENCE, origins, blocks, dev_blocks, importance=importance, keep=boosters
    )
    fc.update(pts)
    fit_counts[REFERENCE.name] = fits
    timings["lgbm_s"] = time.perf_counter() - t_start
    for name, spec in (challengers or {}).items():
        schema[name] = feature_schema_hash(FEATURE_SETS[spec.feature_set])
        try:
            p, _, _, fits = lgbm_forecasts(arr, cache, cfg, spec, origins, blocks, dev_blocks, keep=boosters)
        except Exception as e:  # isolated (P2-14): a challenger failure never blocks the reference results
            failures[name] = f"{type(e).__name__}: {e}"
            log.error("model_failed", model=name, error=failures[name])
            continue
        fc[name] = p[spec.name]
        fit_counts[name] = fits
        timings[f"{name}_s"] = time.perf_counter() - t_start

    # Track B only: SYNTHETIC promotion records known at each origin (never reach a Track A model; ADR-019, ADR-022)
    k_ratio, k_promo = build_known(arr, signals, origins, H)
    if track_b:
        fc["planner_proxy"] = bl.planner_proxy(
            arr, origins, H, fc["snaive"], k_promo, pp.growth_window_weeks, pp.growth_clip, pp.promo_uplift
        )
        if s.forecast.track_b_scenario_model:
            ones, zeros = np.ones_like(k_ratio), np.zeros_like(k_promo)
            schema[SCENARIO.name] = feature_schema_hash(FEATURE_SETS[SCENARIO.feature_set])
            try:
                p, _, _, fits = lgbm_forecasts(
                    arr,
                    cache,
                    cfg,
                    SCENARIO,
                    origins,
                    blocks,
                    dev_blocks,
                    scenario_inputs={"lgbm_signal": (k_ratio, k_promo), "lgbm_promo_baseline": (ones, zeros)},
                    keep=boosters,
                )
                fc.update(p)
                fit_counts[SCENARIO.name] = fits
            except Exception as e:  # isolated (P2-14): Track B scenario only
                failures[SCENARIO.name] = f"{type(e).__name__}: {e}"
                log.error("model_failed", model=SCENARIO.name, error=failures[SCENARIO.name])
        timings["track_b_s"] = time.perf_counter() - t_start

    # calibrated intervals for the reference model (P2-01: final offsets use matured cells only, c = dev end)
    q_lo, q_hi = s.forecast.quantiles
    coverage = q_hi - q_lo
    cal_rows: list[dict[str, Any]] = []
    p10: dict[str, np.ndarray] = {}
    p90: dict[str, np.ndarray] = {}
    crossed: dict[str, np.ndarray] = {}
    final_offsets: dict[str, np.ndarray] = {}
    final_detail: dict[str, dict[str, list[float]]] = {}
    init = (initial_offsets or {}).get("lgbm")
    lo_c, hi_c, cr, info, final = calibrate_blocks(
        org,
        block_of,
        blocks,
        actual,
        eligible,
        lo_raw["lgbm"],
        hi_raw["lgbm"],
        H,
        coverage,
        s.forecast.calibration.min_rows_per_horizon,
        init,
        win.dev_end if window == "dev" else None,
        "lgbm",
    )
    p10["lgbm"], p90["lgbm"], crossed["lgbm"] = lo_c, hi_c, cr
    cal_rows += info
    if final is not None:
        final_offsets["lgbm"] = final.q
        final_detail["lgbm"] = {"q": final.q.tolist(), "n": final.n.tolist(), "pooled": final.pooled.tolist()}

    res = BacktestResult(
        origins=org,
        window=np.array(labels),
        block=block_of,
        H=H,
        keys=arr.keys,
        forecasts=fc,
        p10=p10,
        p90=p90,
        actual=actual,
        actual_raw=actual,
        scored=scored,
        segment=seg["segment"],
        abc=seg["abc"],
        xyz=seg["xyz"],
        promo_target=promo_target,
        known_promo=k_promo,
        price_target=price_target,
        feature_importance=importance,
        final_offsets=final_offsets,
        actual_est=actual_est,
        eligible=eligible,
        pattern=seg["pattern"],
        high_revenue=seg["high_revenue"],
        price_cut_target=price_cut_target,
        stockout_target=stockout_target,
        event_target=event_target,
        moving_holiday=moving,
        raw_p10={"lgbm": lo_raw["lgbm"]},
        raw_p90={"lgbm": hi_raw["lgbm"]},
        crossed=crossed,
        calibration=cal_rows,
        fallbacks=fallbacks,
        fit_counts=fit_counts,
        model_failures=failures,
        feature_schema=schema,
        boosters=boosters,
        final_offset_detail=final_detail,
        scoring_vintage=int(vintage),
        abc_basis=ABC_BASIS_OBSERVED if arr.revenue.size else ABC_BASIS_LEGACY,
        category_codes=codes.mapping,
    )
    res.model_info = model_registry(sorted(fc), cfg)
    timings["total_s"] = time.perf_counter() - t_start
    res.timings = timings
    return res


def lift_stats(
    res: BacktestResult, T: int, lookback_weeks: int, known: np.ndarray | None = None
) -> tuple[float, float, int]:
    """Sums of actual and statistical champion forecast over *realized* signal weeks known by origin T.

    A cell counts if a SYNTHETIC record covered its target week, the target week is at or before T (maturity rule:
    its actual was observed by T) and within the lookback window, and the item was on sale. Returns (sum_actual,
    sum_fcst, n)."""
    tgt = res.target_positions()
    window = ((tgt <= T) & (tgt > T - lookback_weeks))[None]
    kp = res.known_promo if known is None else known
    m = kp & window & np.isfinite(res.actual) & np.isfinite(res.price_target)
    return float(res.actual[m].sum()), float(res.forecasts["champion"][m].sum()), int(m.sum())


def add_signal_variant(
    res: BacktestResult, arr: WeeklyArrays, events: pd.DataFrame, name: str, lift_cfg: SignalLiftCfg
) -> None:
    """Track B: champion x calibrated lift using only `events` (e.g. the retailer calendar alone). Dev window only."""
    _, known = build_known(arr, events, [int(t) for t in res.origins], res.H)
    lift = np.ones_like(res.forecasts["champion"])
    for o, T in enumerate(res.origins):
        sa, sf, n = lift_stats(res, int(T), lift_cfg.lookback_weeks, known)
        lift[:, o, :] = calibrated_lift(sa, sf, n, lift_cfg)
    res.forecasts[name] = res.forecasts["champion"] * np.where(known, lift, 1.0)


def calibrated_lift(sum_actual: float, sum_fcst: float, n: int, cfg: SignalLiftCfg) -> float:
    """Planner-facing promo lift: realized actual / statistical forecast on past signal weeks, shrunk toward 1 by
    n / (n + shrink_cells) and capped to the guard band. With no history the lift is 1 (no adjustment)."""
    raw = sum_actual / sum_fcst if sum_fcst > 0 else 1.0
    w = n / (n + cfg.shrink_cells)
    lo, hi = cfg.clip
    return float(np.clip(1.0 + w * (raw - 1.0), lo, hi))
