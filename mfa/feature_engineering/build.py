"""Origin-safe features for the direct multi-horizon model (eval plan v2.4 14.4, ADR-022).

Every feature for origin t is computed from the snapshot `arr.at(t)` (data at week positions <= t), except calendar
facts for the target week (events, week of year, SNAP), which are known in advance (A39).

Feature sets:
- `FEATURES_A` (30 columns): Track A reference (training approaches A and B). No target-week promotion covariate,
  no availability indicator.
- `FEATURES_C` = `FEATURES_A` + three origin-safe availability indicators (approach C).
- `SCENARIO_FEATURES` = `FEATURES_A` + `known_ratio`, `known_promo`: the isolated Track B promotion-aware scenario
  model only (never a Track A candidate).

Feature vintage (P2-17): training rows at historical origin t use the snapshot at t, never the snapshot at the training
cutoff. Because a row depends only on t, rows are cached per origin (`FeatureCache`).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

import numpy as np

from mfa.demand_forecasting.segment import SEGMENT_CODE_VERSION, encode_segments, pattern_at
from mfa.feature_engineering.arrays import WeeklyArrays

_CORE_HEAD = [
    "h",
    "lag0",
    "lag1",
    "lag2",
    "lag3",
    "m4",
    "m8",
    "m13",
    "m26",
    "m52",
    "sd13",
    "zero13",
    "ly_t",
    "ly_win",
    "growth",
    "woy_t",
    "ev_sporting",
    "ev_cultural",
    "ev_national",
    "ev_religious",
    "snap_t",
    "log_ref_price",
    "cur_ratio",
]
FEATURES_A = [
    *_CORE_HEAD,
    "price_cut_last",
    "promo_share_13",
    "weeks_since_launch",
    "cat",
    "dept",
    "state",
    "segment",
]
AVAILABILITY_FEATURES = ["stockout_days_last", "stockout_days_4", "extended_zero_days_4"]
FEATURES_C = [*FEATURES_A, *AVAILABILITY_FEATURES]
KNOWN_FEATURES = ["known_ratio", "known_promo"]
SCENARIO_FEATURES = [*FEATURES_A, *KNOWN_FEATURES]
FEATURE_SETS: dict[str, list[str]] = {"A": FEATURES_A, "C": FEATURES_C, "scenario": SCENARIO_FEATURES}
FEATURES = FEATURES_A  # registered Track A reference set
# As built before v2.4 (31 columns); kept only to document and regression-test the removed columns.
LEGACY_FEATURES = [
    *_CORE_HEAD,
    "known_ratio",
    "known_promo",
    "weeks_since_launch",
    "stockout_last",
    "cat",
    "dept",
    "state",
    "segment",
]
CATEGORICAL = ["cat", "dept", "state", "segment"]
# Columns computed for every origin (the cache holds them all; a feature set is a column selection)
_CACHED = FEATURES_C


@dataclass(frozen=True)
class Codes:
    """Integer codes for categorical ids (stable across origins; sorted unique ids, persisted with the run)."""

    cat: np.ndarray
    dept: np.ndarray
    state: np.ndarray
    mapping: dict[str, dict[str, int]] = field(default_factory=dict)


def feature_schema_hash(names: list[str]) -> str:
    """Identity of a model's input schema (P2-14): ordered feature names, categorical columns and the segment-code
    version. Stored with every forecast result and run manifest, so a booster is never applied to another schema."""
    payload = {
        "features": list(names),
        "categorical": [c for c in CATEGORICAL if c in names],
        "segment_codes": SEGMENT_CODE_VERSION,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def make_codes(arr: WeeklyArrays) -> Codes:
    """Encode categorical id columns; the mapping is returned so a run can persist it."""
    mapping: dict[str, dict[str, int]] = {}

    def enc(col: str) -> np.ndarray:
        vals = arr.keys[col].to_numpy()
        uniq = {str(v): i for i, v in enumerate(sorted({str(x) for x in vals}))}
        mapping[col] = uniq
        return np.array([uniq[str(v)] for v in vals], dtype=float)

    return Codes(cat=enc("cat_id"), dept=enc("dept_id"), state=enc("state_id"), mapping=mapping)


def _wmean(C: np.ndarray, end: int, k: int) -> np.ndarray:
    """Mean of y over positions [end-k+1, end] (truncated at 0)."""
    lo = max(0, end - k + 1)
    return np.asarray((C[:, end + 1] - C[:, lo]) / (end + 1 - lo))


def segment_at(arr: WeeklyArrays, T: int, window: int, adi: float, cv2: float) -> np.ndarray:
    """Demand-pattern label per series at T, from the snapshot `arr` (post-launch trailing window; segment.py)."""
    return pattern_at(np.nan_to_num(arr.y), arr.launch, T, window, adi, cv2)


def ref_price(arr: WeeklyArrays, T: int, lookback: int = 8) -> np.ndarray:
    """Regular (reference) price at origin: max price of the last `lookback` weeks up to T."""
    win = arr.price[:, max(0, T - lookback + 1) : T + 1]
    out = np.full(arr.n, np.nan)
    has = ~np.all(np.isnan(win), axis=1)
    out[has] = np.nanmax(win[has], axis=1)
    return out


def _window_sum(x: np.ndarray, T: int, k: int) -> np.ndarray:
    return np.asarray(np.nan_to_num(x[:, max(0, T - k + 1) : T + 1]).sum(axis=1), dtype=float)


def origin_rows(
    arr: WeeklyArrays,
    C: np.ndarray,
    codes: Codes,
    T: int,
    hs: list[int],
    seg: np.ndarray,
    known_ratio: np.ndarray | None = None,
    known_promo: np.ndarray | None = None,
    names: list[str] | None = None,
) -> np.ndarray:
    """Feature matrix for all series at origin T and horizons `hs`, columns `names` (default FEATURES_A).

    `arr` must be the snapshot at T (or later for perturbation tests). known_ratio / known_promo: (n, len(hs))
    target-week price ratio and promo flag, used only when `names` holds the scenario columns.
    Returns float32 (n * len(hs), len(names)), ordered series-major then h.
    """
    cols_wanted = FEATURES_A if names is None else names
    n = arr.n
    y = np.nan_to_num(arr.y) if arr.as_of is not None else arr.y
    lag = [y[:, T - i] if T - i >= 0 else np.zeros(n) for i in range(4)]
    m = {k: _wmean(C, T, k) for k in (4, 8, 13, 26, 52)}
    w13 = y[:, max(0, T - 12) : T + 1]
    ly13 = _wmean(C, T - 52, 13) if T - 52 >= 12 else np.full(n, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        growth = np.where(ly13 > 0, m[13] / ly13, np.nan)
    rp = ref_price(arr, T)
    with np.errstate(invalid="ignore", divide="ignore"):
        cur_ratio = arr.price[:, T] / rp
        log_rp = np.log(rp)
    base: dict[str, np.ndarray] = {
        "lag0": lag[0],
        "lag1": lag[1],
        "lag2": lag[2],
        "lag3": lag[3],
        **{f"m{k}": v for k, v in m.items()},
        "sd13": w13.std(axis=1),
        "zero13": (w13 == 0).mean(axis=1),
        "growth": growth,
        "log_ref_price": log_rp,
        "cur_ratio": cur_ratio,
        "price_cut_last": arr.price_cut[:, T].astype(float),
        "promo_share_13": arr.promo[:, max(0, T - 12) : T + 1].mean(axis=1),
        "weeks_since_launch": np.clip(T - arr.launch, -1, 260).astype(float),
        "stockout_days_last": np.nan_to_num(arr.stockout_days[:, T]).astype(float),
        "stockout_days_4": _window_sum(arr.stockout_days, T, 4),
        "extended_zero_days_4": (
            _window_sum(arr.extended_zero_days, T, 4) if arr.extended_zero_days.size else np.zeros(n)
        ),
        "stockout_last": np.nan_to_num(arr.stockout_days[:, T]).astype(float),
        "cat": codes.cat,
        "dept": codes.dept,
        "state": codes.state,
        "segment": encode_segments(seg)
        if np.asarray(seg).dtype.kind in "UO"
        else np.asarray(seg, dtype=float),
    }
    blocks = []
    for j, h in enumerate(hs):
        t = T + h
        tc = min(t, arr.W - 1)
        ev = arr.events[tc] if t < arr.W else np.zeros(arr.events.shape[1])
        per_h: dict[str, np.ndarray] = {
            "h": np.full(n, h, dtype=float),
            "ly_t": y[:, t - 52] if 0 <= t - 52 <= T else np.full(n, np.nan),
            "ly_win": _wmean(C, t - 51, 3) if t - 53 >= 0 and t - 51 <= T else np.full(n, np.nan),
            "woy_t": np.full(
                n,
                arr.week_of_year[tc] if t < arr.W else (arr.week_of_year[-1] + (t - arr.W + 1) - 1) % 52 + 1,
                dtype=float,
            ),
            "ev_sporting": np.full(n, ev[0]),
            "ev_cultural": np.full(n, ev[1]),
            "ev_national": np.full(n, ev[2]),
            "ev_religious": np.full(n, ev[3]),
            "snap_t": arr.snap[:, tc] if t < arr.W else np.zeros(n),
        }
        if "known_ratio" in cols_wanted:
            if known_ratio is None or known_promo is None:
                raise ValueError("the scenario feature set needs known_ratio and known_promo")
            per_h["known_ratio"] = known_ratio[:, j]
            per_h["known_promo"] = known_promo[:, j].astype(float)
        blocks.append(np.column_stack([per_h[c] if c in per_h else base[c] for c in cols_wanted]))
    X = np.stack(blocks, axis=1).reshape(n * len(hs), len(cols_wanted))
    return X.astype(np.float32)


class FeatureCache:
    """Feature rows per origin t from the snapshot at t (P2-17), all horizons 1..H, columns FEATURES_C.

    Valid because a row depends only on t: the same rows serve every training cutoff T0 > t + h and inference at t.
    """

    def __init__(self, arr: WeeklyArrays, codes: Codes, window: int, adi: float, cv2: float, H: int) -> None:
        self.arr, self.codes, self.H = arr, codes, H
        self.window, self.adi, self.cv2 = window, adi, cv2
        self._rows: dict[int, np.ndarray] = {}
        self._seg: dict[int, np.ndarray] = {}

    def segment(self, t: int) -> np.ndarray:
        if t not in self._seg:
            a = self.arr.at(t)
            self._seg[t] = segment_at(a, t, self.window, self.adi, self.cv2)
        return self._seg[t]

    def rows(self, t: int) -> np.ndarray:
        """(n, H, len(FEATURES_C)) float32."""
        if t not in self._rows:
            a = self.arr.at(t)
            X = origin_rows(
                a, a.cumsum(), self.codes, t, list(range(1, self.H + 1)), self.segment(t), names=_CACHED
            )
            self._rows[t] = X.reshape(self.arr.n, self.H, len(_CACHED))
        return self._rows[t]

    def select(self, t: int, names: list[str], k: int | None = None) -> np.ndarray:
        """Rows at origin t for horizons 1..k (default H) and the columns `names` (subset of FEATURES_C)."""
        idx = [_CACHED.index(c) for c in names]
        R = self.rows(t)
        kk = self.H if k is None else k
        return R[:, :kk, :][:, :, idx]

    def memory_mb(self) -> float:
        return float(sum(v.nbytes for v in self._rows.values()) / 1e6)


def realized_known(
    arr: WeeklyArrays, T: int, hs: list[int], promo_flags: np.ndarray | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """Track B scenario model training: realized target-week price / reference price at origin, and promotion flags
    as known when the model is trained (`promo_flags`, default `arr.promo`). Realized historical conditions, not
    advance information (A45)."""
    flags = arr.promo if promo_flags is None else promo_flags
    rp = ref_price(arr, T)
    ratio = np.ones((arr.n, len(hs)))
    promo = np.zeros((arr.n, len(hs)), dtype=bool)
    for j, h in enumerate(hs):
        t = T + h
        if t < arr.W:
            with np.errstate(invalid="ignore", divide="ignore"):
                r = arr.price[:, t] / rp
            ratio[:, j] = np.where(np.isfinite(r), r, 1.0)
            promo[:, j] = flags[:, t]
    return ratio, promo


def statistical_known(arr: WeeklyArrays, hs: list[int]) -> tuple[np.ndarray, np.ndarray]:
    """Scenario model baseline inference: no future promo knowledge (ratio 1, promo 0)."""
    return np.ones((arr.n, len(hs))), np.zeros((arr.n, len(hs)), dtype=bool)
