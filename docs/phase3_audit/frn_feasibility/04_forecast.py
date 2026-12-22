"""Step 4: lightweight origin-safe forecasting feasibility check with simple baselines (training split only).

Rolling origins (last observed day, 0-based): 54, 61, 68, 75, 82; horizon 1-7 days.
Every forecast uses only days <= origin. Discount of future days is NOT used (it is a realized value in this
data, not a known plan). Scored on observed sales (censored by stockouts) at store x product x day and at
store x product x week; also on 'healthy' target days (no out-of-stock hour 06:00-21:59), where observed sales
are the closest available proxy for demand.
Then: forecast misses at origin 82 are routed through the case cues of 02_case_rules.md (forecast-to-investigation).
Run: uv run python -I docs/phase3_audit/frn_feasibility/04_forecast.py   -> outputs/04_forecast.json
No model training, no AI calls.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frn_common import dump, load

ORIGINS = [54, 61, 68, 75, 82]
H = 7
HEALTHY_MAX_OOS = 2  # reference days for the availability-aware baseline
MISS, MIN_F = 0.30, 2.0


def forecasts(sales: np.ndarray, cnt: np.ndarray, t0: int) -> dict[str, np.ndarray]:
    """Each returns (S, H) forecasts for days t0+1..t0+H using data up to t0 only."""
    S = sales.shape[0]
    f: dict[str, np.ndarray] = {}
    f["naive"] = np.repeat(sales[:, t0 : t0 + 1], H, 1)
    f["seasonal_naive_7"] = sales[:, t0 - 6 : t0 + 1]  # day t0+h-7 for h=1..7
    f["ma_7"] = np.repeat(sales[:, t0 - 6 : t0 + 1].mean(1, keepdims=True), H, 1)
    f["ma_28"] = np.repeat(sales[:, t0 - 27 : t0 + 1].mean(1, keepdims=True), H, 1)
    dow4 = np.zeros((S, H))
    dow4_av = np.zeros((S, H))
    for h in range(1, H + 1):
        idx = [t0 + h - 7 * k for k in range(1, 5)]
        x, c = sales[:, idx], cnt[:, idx]
        dow4[:, h - 1] = x.mean(1)
        ok = c <= HEALTHY_MAX_OOS
        with np.errstate(invalid="ignore"):
            m = np.where(
                ok.sum(1) > 0, np.nansum(np.where(ok, x, 0), 1) / np.maximum(ok.sum(1), 1), x.mean(1)
            )
        dow4_av[:, h - 1] = m
    f["weekday_ma_4wk"] = dow4
    f["weekday_ma_4wk_availability_aware"] = dow4_av
    return f


def wape(a: np.ndarray, p: np.ndarray) -> float:
    return float(np.abs(a - p).sum() / np.abs(a).sum())


def bias(a: np.ndarray, p: np.ndarray) -> float:
    return float((p - a).sum() / a.sum())


def main() -> None:
    df, _, _ = load(with_hours=False)
    S = df.groupby(["store_id", "product_id"]).ngroups
    sales = df.sale_amount.to_numpy().reshape(S, 90)
    cnt = df.stock_hour6_22_cnt.to_numpy().reshape(S, 90)
    disc = (1 - df.discount.to_numpy()).reshape(S, 90)
    keys = df.iloc[::90][["city_id", "store_id", "product_id"]].reset_index(drop=True)

    res: dict[str, dict] = {}
    for t0 in ORIGINS:
        A = sales[:, t0 + 1 : t0 + 1 + H]
        healthy = cnt[:, t0 + 1 : t0 + 1 + H] == 0
        so = cnt[:, t0 + 1 : t0 + 1 + H] >= 8
        for name, F in forecasts(sales, cnt, t0).items():
            d = res.setdefault(
                name,
                {
                    "daily_wape": [],
                    "daily_bias": [],
                    "weekly_wape": [],
                    "healthy_day_wape": [],
                    "healthy_day_bias": [],
                    "stockout_day_bias": [],
                },
            )
            d["daily_wape"].append(wape(A, F))
            d["daily_bias"].append(bias(A, F))
            d["weekly_wape"].append(wape(A.sum(1), F.sum(1)))
            d["healthy_day_wape"].append(wape(A[healthy], F[healthy]))
            d["healthy_day_bias"].append(bias(A[healthy], F[healthy]))
            d["stockout_day_bias"].append(bias(A[so], F[so]))
    summary = {}
    for name, d in res.items():
        summary[name] = {
            k: {"mean": float(np.mean(v)), "per_origin": [round(x, 4) for x in v]} for k, v in d.items()
        }
    ref = np.array(res["seasonal_naive_7"]["daily_wape"])
    for name in res:
        w = np.array(res[name]["daily_wape"])
        summary[name]["origins_beating_seasonal_naive_daily"] = int((w < ref).sum())
    out: dict[str, object] = {
        "origins_last_observed_day_index": ORIGINS,
        "origin_dates": [str(df.dt.iloc[t].date()) for t in ORIGINS],
        "horizon_days": H,
        "baselines": summary,
        "target_day_shares": {
            "healthy_days": float((cnt[:, 55:] == 0).mean()),
            "material_stockout_days": float((cnt[:, 55:] >= 8).mean()),
        },
    }

    # Forecast-to-investigation at origin 76 (target week = days 77..83)
    t0 = 82
    F = forecasts(sales, cnt, t0)["weekday_ma_4wk"].sum(1)
    A = sales[:, t0 + 1 : t0 + 1 + H].sum(1)
    oos_t = cnt[:, t0 + 1 : t0 + 1 + H].sum(1) / (16 * H)
    oos_b = cnt[:, t0 - 27 : t0 + 1].sum(1) / (16 * 28)
    d_t = disc[:, t0 + 1 : t0 + 1 + H].mean(1)
    d_b = disc[:, t0 - 27 : t0 + 1].mean(1)
    elig = F >= MIN_F
    with np.errstate(invalid="ignore", divide="ignore"):
        err = (A - F) / F
    X = keys.copy()
    X["elig"], X["err"] = elig, err
    X["under"] = elig & (err <= -MISS)  # actual far below forecast
    X["over"] = elig & (err >= MISS)
    g = X[X.elig].groupby(["city_id", "product_id"])
    X["n_peer"] = g.elig.transform("size")
    X["peer_under_share"] = g.under.transform("mean")
    X["peer_over_share"] = g.over.transform("mean")
    under = X.under.to_numpy()
    cue_so = oos_t - oos_b >= 0.15
    cue_pe = d_t - d_b <= -0.10
    cue_ps = d_t - d_b >= 0.10
    cue_wide = (X.n_peer >= 5) & (X.peer_under_share >= 0.5)
    n_cues = cue_so.astype(int) + cue_pe + cue_wide.to_numpy()
    over = X.over.to_numpy()
    out["forecast_to_investigation_origin_82"] = {
        "target_week": f"{df.dt.iloc[83].date()} .. {df.dt.iloc[89].date()}",
        "eligible_series_forecast_ge_2": int(elig.sum()),
        "under_forecast_misses_actual_le_0_70x": int(under.sum()),
        "over_misses_actual_ge_1_30x": int(over.sum()),
        "under_misses_with_stockout_cue": int((under & cue_so).sum()),
        "under_misses_with_promo_end_cue": int((under & cue_pe).sum()),
        "under_misses_with_widespread_cue": int((under & cue_wide.to_numpy()).sum()),
        "under_misses_with_ge2_cues": int((under & (n_cues >= 2)).sum()),
        "under_misses_with_no_cue": int((under & (n_cues == 0)).sum()),
        "over_misses_with_promo_start_cue": int((over & cue_ps).sum()),
        "note": "'under' = actual sales fell short of forecast (stockout / demand-drop side).",
    }
    # Calendar check: decline-week share by week, to see common shocks
    wk = sales[:, 6:].reshape(S, 12, 7).sum(2)
    base = np.stack([wk[:, w - 4 : w].mean(1) for w in range(4, 12)], 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        rat = wk[:, 4:] / base
    ok = base >= 2.0
    out["decline_share_by_week"] = {
        str(df.dt.iloc[6 + 7 * w].date()): round(float((rat[:, w - 4][ok[:, w - 4]] <= 0.7).mean()), 4)
        for w in range(4, 12)
    }
    out["holiday_dates"] = sorted({str(d.date()) for d in df.loc[df.holiday_flag == 1, "dt"].unique()})
    dump("04_forecast.json", out)


if __name__ == "__main__":
    main()
