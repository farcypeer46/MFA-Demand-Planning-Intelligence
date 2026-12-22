"""Deterministic exception detection and prioritization for the FRN benchmark (eval plan v2.5 section 15.2).

Input: frn_weekly and frn_forecast_versions from the isolated benchmark database. Output: one row per case
(series-week with at least one exception code), with all codes, the primary stratum, the regional group and the
priority score. A flagged case is a reason to look, never a proven loss.
"""

from __future__ import annotations

import itertools
import warnings
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import duckdb
import numpy as np
import pandas as pd

from mfa.investigation.settings import ExceptionCfg

if TYPE_CHECKING:
    from mfa.investigation.tools import InvestigationCase

CODES = ("E1", "E2", "E3", "E4", "E5", "E6", "E7", "E8", "E9", "E10", "E11", "E12")
CODE_NAMES = {
    "E1": "material_decline",
    "E2": "material_increase",
    "E3": "large_forecast_deviation",
    "E4": "persistent_forecast_bias",
    "E5": "availability_deterioration",
    "E6": "repeated_availability_disruption",
    "E7": "localized_movement",
    "E8": "widespread_movement",
    "E9": "promotion_associated_movement",
    "E10": "emerging_change",
    "E11": "conflicting_signals",
    "E12": "insufficient_history",
}
STRATA = (
    "conflicting",
    "insufficient",
    "availability_decline",
    "repeated_availability",
    "widespread",
    "localized",
    "promotion",
    "persistent_or_emerging",
    "other_deviation",
)


@dataclass(frozen=True)
class Panel:
    """Series x week arrays (S, W) with the series keys."""

    keys: pd.DataFrame
    sales: np.ndarray
    oos: np.ndarray
    mat: np.ndarray
    depth: np.ndarray
    act: np.ndarray
    f1: np.ndarray
    f2: np.ndarray
    week_start: list[str]
    week_end: list[str]


def load_panel(con: duckdb.DuckDBPyConnection, n_weeks: int) -> Panel:
    """Read the weekly panel and the two forecast versions into aligned arrays."""
    w = con.execute(
        "SELECT w.store_id, w.product_id, w.city_id, s.third_category_id, w.week_idx, w.week_start, w.week_end, "
        "w.sales, w.oos_share, w.material_stockout_days, w.mean_discount_depth, w.activity_share "
        "FROM frn_weekly w JOIN frn_series s USING (store_id, product_id) ORDER BY store_id, product_id, week_idx"
    ).df()
    keys = w.drop_duplicates(["store_id", "product_id"])[
        ["store_id", "product_id", "city_id", "third_category_id"]
    ].reset_index(drop=True)
    S = len(keys)

    def arr(col: str) -> np.ndarray:
        return w[col].to_numpy(dtype=float).reshape(S, n_weeks)

    fv = con.execute(
        "SELECT store_id, product_id, target_week, lag, fcst FROM frn_forecast_versions "
        "WHERE method = 'mean_last_4_weeks' ORDER BY store_id, product_id, target_week"
    ).df()
    idx = {(a, b): i for i, (a, b) in enumerate(zip(keys.store_id, keys.product_id, strict=True))}
    f1 = np.full((S, n_weeks), np.nan)
    f2 = np.full((S, n_weeks), np.nan)
    rows = fv[fv.target_week < n_weeks]
    si = np.array([idx[(a, b)] for a, b in zip(rows.store_id, rows.product_id, strict=True)])
    ti = rows.target_week.to_numpy(dtype=int)
    lag = rows["lag"].to_numpy()
    f1[si[lag == 1], ti[lag == 1]] = rows.fcst.to_numpy()[lag == 1]
    f2[si[lag == 2], ti[lag == 2]] = rows.fcst.to_numpy()[lag == 2]
    first = w[(w.store_id == keys.store_id[0]) & (w.product_id == keys.product_id[0])]
    return Panel(
        keys=keys,
        sales=arr("sales"),
        oos=arr("oos_share"),
        mat=arr("material_stockout_days"),
        depth=arr("mean_discount_depth"),
        act=arr("activity_share"),
        f1=f1,
        f2=f2,
        week_start=[str(pd.Timestamp(x).date()) for x in first.week_start],
        week_end=[str(pd.Timestamp(x).date()) for x in first.week_end],
    )


def _trailing_mean(x: np.ndarray, k: int) -> np.ndarray:
    """Mean of weeks w-k..w-1 (NaN-aware); NaN where fewer than k weeks precede w."""
    out = np.full_like(x, np.nan, dtype=float)
    for w in range(k, x.shape[1]):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN windows stay NaN
            out[:, w] = np.nanmean(x[:, w - k : w], axis=1)
    return out


def _loo_median(
    values: np.ndarray, groups: np.ndarray, want: np.ndarray, min_peers: int
) -> tuple[np.ndarray, np.ndarray]:
    """Leave-one-out median of `values` within `groups` (peers exclude the focal row) and the peer count.
    Computed only where `want` is True; NaN where fewer than `min_peers` peers."""
    med = np.full(len(values), np.nan)
    cnt = np.zeros(len(values), dtype=int)
    order = np.argsort(groups, kind="stable")
    g_sorted = groups[order]
    bounds = np.flatnonzero(np.r_[True, g_sorted[1:] != g_sorted[:-1], True])
    for a, b in itertools.pairwise(bounds):
        members = order[a:b]
        n_peers = len(members) - 1
        cnt[members] = n_peers
        if n_peers < min_peers:
            continue
        sel = members[want[members]]
        if len(sel) == 0:
            continue
        v = values[members]
        for i in sel:
            med[i] = float(np.median(v[members != i]))
    return med, cnt


def detect(panel: Panel, c: ExceptionCfg) -> pd.DataFrame:
    """Apply E1-E12 to every series-week in the exception window; return one row per case."""
    S, W = panel.sales.shape
    A, F1 = panel.sales, panel.f1
    eligible = np.isfinite(F1) & (c.min_forecast_volume <= F1)
    with np.errstate(invalid="ignore", divide="ignore"):
        ratio = np.where(F1 > 0, A / F1, np.nan)
        pct = np.where(F1 > 0, (A - F1) / F1, np.nan)
    e1 = eligible & (ratio <= c.decline_ratio)
    e2 = eligible & (ratio >= c.increase_ratio)
    move = e1 | e2
    direction = np.where(A < F1, -1, np.where(A > F1, 1, 0))

    # E3: beyond the series' own noise band
    e3 = np.zeros((S, W), bool)
    band = np.full((S, W), np.nan)
    for w in range(W):
        prior = np.abs(np.where(eligible[:, :w], pct[:, :w], np.nan))
        n_prior = np.isfinite(prior).sum(1)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)  # series without prior errors stay NaN
            q = np.nanquantile(prior, c.deviation_quantile, axis=1) if w > 0 else np.full(S, np.nan)
        ok = n_prior >= c.min_prior_errors
        band[:, w] = np.where(ok, q, np.nan)
        e3[:, w] = (
            eligible[:, w] & ok & (np.abs(pct[:, w]) > band[:, w]) & (np.abs(pct[:, w]) >= c.deviation_min)
        )

    # E4: persistent bias over bias_weeks
    e4 = np.zeros((S, W), bool)
    k = c.bias_weeks
    for w in range(k - 1, W):
        win = slice(w - k + 1, w + 1)
        err = A[:, win] - F1[:, win]
        full = np.isfinite(err).all(1)
        same = (np.sign(err) == np.sign(err[:, [-1]])).all(1) & (err[:, -1] != 0)
        sa = A[:, win].sum(1)
        with np.errstate(invalid="ignore", divide="ignore"):
            b = np.abs((F1[:, win] - A[:, win]).sum(1)) / sa
        e4[:, w] = full & same & (sa > 0) & (b >= c.bias_threshold) & eligible[:, w]

    # E5: availability deterioration
    base_oos = _trailing_mean(panel.oos, c.baseline_weeks)
    e5 = (panel.oos - base_oos) >= c.availability_delta

    # E6a: recurring and worsening vs own history
    e6a = np.zeros((S, W), bool)
    for w in range(7, W):
        recent = panel.mat[:, w - 3 : w + 1].sum(1)
        prior = panel.mat[:, w - 7 : w - 3].sum(1)
        e6a[:, w] = (recent >= c.repeat_min_days) & (recent >= c.repeat_growth * prior)
    share4 = np.full((S, W), np.nan)
    for w in range(3, W):
        share4[:, w] = panel.mat[:, w - 3 : w + 1].sum(1) / 28.0

    # long frame for peer, store and group computations
    lo, hi = c.exception_weeks
    weeks = np.arange(lo, hi + 1)
    si2, wi2 = np.meshgrid(np.arange(S), weeks, indexing="ij")
    si, wi = si2.ravel(), wi2.ravel()
    keys = panel.keys
    city = keys.city_id.to_numpy()[si]
    prod = keys.product_id.to_numpy()[si]
    store = keys.store_id.to_numpy()[si]
    el = eligible[si, wi]
    r = ratio[si, wi]
    cp_group = (city.astype(np.int64) * 10_000 + prod) * 100 + wi
    # peers for ratio: eligible rows only
    peer_med = np.full(len(si), np.nan)
    peer_n = np.zeros(len(si), int)
    idx_el = np.flatnonzero(el)
    m, n = _loo_median(r[idx_el], cp_group[idx_el], move[si, wi][idx_el], c.peer_min)
    peer_med[idx_el], peer_n[idx_el] = m, n
    # widespread: share of eligible stores in city x product x week moving >= move_threshold in the focal direction
    d_long = direction[si, wi]
    df = pd.DataFrame(
        {
            "g": cp_group,
            "el": el,
            "down": el & (r <= 1 - c.move_threshold),
            "up": el & (r >= 1 + c.move_threshold),
        }
    )
    grp = df.groupby("g")
    n_el = grp["el"].transform("sum").to_numpy()
    n_down = grp["down"].transform("sum").to_numpy()
    n_up = grp["up"].transform("sum").to_numpy()
    with np.errstate(invalid="ignore", divide="ignore"):
        share_same = np.where(d_long < 0, n_down, n_up) / np.maximum(n_el, 1)
    e8 = move[si, wi] & (n_el >= c.widespread_min_stores) & (share_same >= c.widespread_share)
    e7 = (
        move[si, wi]
        & (peer_n >= c.peer_min)
        & np.where(d_long < 0, peer_med > 1 - c.localized_peer_band, peer_med < 1 + c.localized_peer_band)
    )
    # store-wide
    sg = store.astype(np.int64) * 100 + wi
    sdf = pd.DataFrame({"g": sg, "el": el, "down": df["down"], "up": df["up"]}).groupby("g")
    s_el = sdf["el"].transform("sum").to_numpy()
    s_share = np.where(d_long < 0, sdf["down"].transform("sum"), sdf["up"].transform("sum")) / np.maximum(
        s_el, 1
    )
    store_wide = move[si, wi] & (s_el >= c.store_min_series) & (s_share >= c.store_share)
    # E6b: peer-relative chronic availability (material-stockout share over the last 4 weeks)
    sh = share4[si, wi]
    want6 = el & (sh >= c.repeat_peer_share)
    m6 = np.full(len(si), np.nan)
    n6 = np.zeros(len(si), int)
    m6[idx_el], n6[idx_el] = _loo_median(
        np.nan_to_num(sh[idx_el]), cp_group[idx_el], want6[idx_el], c.peer_min
    )
    e6b = want6 & (n6 >= c.peer_min) & (sh >= c.repeat_peer_multiple * m6)
    e6 = e6a[si, wi] | e6b
    # E9: promotion change
    bd = _trailing_mean(panel.depth, c.baseline_weeks)
    ba = _trailing_mean(panel.act, c.baseline_weeks)
    with np.errstate(invalid="ignore"):
        depth_chg = panel.depth - bd
        act_chg = panel.act - ba
    e9 = move & (
        (np.abs(np.nan_to_num(depth_chg)) >= c.promo_depth_delta)
        | (np.abs(act_chg) >= c.promo_activity_delta)
    )
    # E10: emerging change, two weeks same direction at healthy availability
    e10 = np.zeros((S, W), bool)
    for w in range(1, W):
        p0, p1 = pct[:, w - 1], pct[:, w]
        same = (
            (np.sign(p0) == np.sign(p1))
            & (np.abs(p0) >= c.emerging_threshold)
            & (np.abs(p1) >= c.emerging_threshold)
        )
        healthy = (panel.oos[:, w - 1] <= c.emerging_max_oos) & (panel.oos[:, w] <= c.emerging_max_oos)
        e10[:, w] = same & healthy & eligible[:, w] & eligible[:, w - 1]
    # E11 conflicting; E12 insufficient
    e5l, e9l = e5[si, wi], e9[si, wi]
    fam = e5l.astype(int) + e9l.astype(int) + e8.astype(int)
    e11 = move[si, wi] & ((fam >= 2) | (e7 & store_wide))
    low_vol = np.isfinite(F1[si, wi]) & (F1[si, wi] < c.min_forecast_volume) & (F1[si, wi] > 0)
    low_move = low_vol & ((r <= c.decline_ratio) | (r >= c.increase_ratio))
    e12 = low_move | (move[si, wi] & (peer_n < c.peer_min)) | (low_vol & e5l)

    flags = {
        "E1": e1[si, wi],
        "E2": e2[si, wi],
        "E3": e3[si, wi],
        "E4": e4[si, wi],
        "E5": e5l,
        "E6": e6,
        "E7": e7,
        "E8": e8,
        "E9": e9l,
        "E10": e10[si, wi],
        "E11": e11,
        "E12": e12,
    }
    any_code = np.zeros(len(si), bool)
    for v in flags.values():
        any_code |= v
    keep = np.flatnonzero(any_code)

    # persistence: consecutive weeks up to w with same-direction deviation >= persistence_threshold
    pers = np.zeros(len(si), int)
    alive = np.ones(len(si), bool)
    for j in range(c.persistence_max_weeks):
        ww = wi - j
        okw = ww >= 0
        pj = np.where(okw, pct[si, np.clip(ww, 0, W - 1)], np.nan)
        cont = okw & (np.sign(pj) == d_long) & (np.abs(pj) >= c.persistence_threshold)
        alive = alive & cont
        pers += alive.astype(int)

    f1l = F1[si, wi]
    exposure = np.abs(A[si, wi] - f1l)
    score = exposure * (1 + c.persistence_weight * pers)
    out = (
        pd.DataFrame(
            {
                "dataset": "FRN",
                "store_id": store,
                "product_id": prod,
                "city_id": city,
                "third_category_id": keys.third_category_id.to_numpy()[si],
                "week_idx": wi,
                "actual": A[si, wi],
                "forecast_lag1": f1l,
                "forecast_lag2": panel.f2[si, wi],
                "ratio": r,
                "direction": np.where(d_long < 0, "down", np.where(d_long > 0, "up", "flat")),
                "oos_share": panel.oos[si, wi],
                "oos_change": (panel.oos - base_oos)[si, wi],
                "peer_count": peer_n,
                "peer_median_ratio": peer_med,
                "widespread_share": share_same,
                "store_wide": store_wide,
                "noise_band": band[si, wi],
                "persistence_weeks": pers,
                "volume_exposure": exposure,
                "priority_score": score,
                **{k: v for k, v in flags.items()},
            }
        )
        .iloc[keep]
        .reset_index(drop=True)
    )
    out["week_start"] = [panel.week_start[w] for w in out.week_idx]
    out["week_end"] = [panel.week_end[w] for w in out.week_idx]
    out["investigation_date"] = out["week_end"]
    out["case_id"] = [
        f"FRN-S{s}-P{p}-W{w:02d}" for s, p, w in zip(out.store_id, out.product_id, out.week_idx, strict=True)
    ]
    flag_rows = out[list(CODES)].to_dict("records")
    out["codes"] = [",".join(k for k in CODES if row[k]) for row in flag_rows]
    out["primary_stratum"] = [primary_stratum({str(k): bool(v) for k, v in row.items()}) for row in flag_rows]
    out["group_id"] = [
        f"FRN-G-C{c_}-P{p}-W{w:02d}-{d}" if e8 else None
        for c_, p, w, d, e8 in zip(
            out.city_id, out.product_id, out.week_idx, out.direction, out.E8, strict=True
        )
    ]
    out["priority_rank"] = out["priority_score"].rank(ascending=False, method="first").astype(int)
    return out


def primary_stratum(row: dict[str, bool] | pd.Series) -> str:
    """Registered priority order (eval plan v2.5 section 15.4); stratum 9 also holds availability-only changes."""
    if row["E11"]:
        return "conflicting"
    if row["E12"]:
        return "insufficient"
    if row["E5"] and row["E1"]:
        return "availability_decline"
    if row["E6"]:
        return "repeated_availability"
    if row["E8"]:
        return "widespread"
    if row["E7"]:
        return "localized"
    if row["E9"]:
        return "promotion"
    if row["E10"] or row["E4"]:
        return "persistent_or_emerging"
    return "other_deviation"


def group_summary(cases: pd.DataFrame) -> pd.DataFrame:
    """One row per regional group: member count and member case ids (kept retrievable)."""
    g = cases.dropna(subset=["group_id"]).groupby("group_id")
    return g.agg(
        members=("case_id", "size"),
        member_case_ids=("case_id", lambda x: ";".join(sorted(x))),
        total_volume_exposure=("volume_exposure", "sum"),
    ).reset_index()


def summary(
    cases: pd.DataFrame, eligible_series_weeks: int, n_series: int, c: ExceptionCfg
) -> dict[str, object]:
    """Counts with explicit denominators, including the registered E6 failure-condition check."""
    e6_share = float(cases["E6"].sum()) / eligible_series_weeks if eligible_series_weeks else float("nan")
    return {
        "cases": len(cases),
        "series_weeks_in_window": eligible_series_weeks,
        "series": n_series,
        "code_counts": {k: int(cases[k].sum()) for k in CODES},
        "strata_counts": cases["primary_stratum"].value_counts().to_dict(),
        "regional_groups": int(cases["group_id"].nunique()),
        "cases_in_groups": int(cases["group_id"].notna().sum()),
        "e6_flag_share_of_series_weeks": e6_share,
        "e6_non_discriminating": bool(e6_share > c.repeat_max_flag_share),
    }


def to_case(row: dict[str, Any] | pd.Series, members: list[str] | None = None) -> InvestigationCase:
    """An FRN case row -> the typed case the tools are bound to (cutoff = the exception week)."""
    from mfa.investigation.tools import InvestigationCase

    codes = [k for k in str(row["codes"]).split(",") if k]
    gid = row.get("group_id") if hasattr(row, "get") else None
    return InvestigationCase(
        case_id=str(row["case_id"]),
        dataset="FRN",
        product=f"product_{int(row['product_id'])}",
        location=f"store_{int(row['store_id'])}",
        region=f"city_{int(row['city_id'])}",
        category=str(int(row["third_category_id"])),
        week_idx=int(row["week_idx"]),
        cutoff_week=int(row["week_idx"]),
        period_start=str(row["week_start"]),
        period_end=str(row["week_end"]),
        investigation_date=str(row["investigation_date"]),
        direction=str(row["direction"]),
        exception_codes=codes,
        primary_stratum=str(row["primary_stratum"]),
        priority_score=float(row["priority_score"]),
        group_id=None if gid is None or (isinstance(gid, float) and np.isnan(gid)) else str(gid),
        member_case_ids=members or [],
    )
