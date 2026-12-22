"""Exploratory diagnostics of alerts and ranking (evaluation plan v2.8 section 16). Read-only: development weeks only,
no model fit, no planning state. Run: `uv run python docs/phase4_remediation/exception_diagnostics.py`.
Writes exception_diagnostics.json next to this file."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from mfa.config import load_config
from mfa.demand_forecasting.metrics import tracking_signal
from mfa.feature_engineering.build import ref_price
from mfa.planning_outputs import analytics as an
from mfa.planning_outputs.evidence_run import VerifiedForecast, load_verified_forecast

ORIGINS = [231, 235, 239, 243, 247, 251, 255, 259]
CURRENT = 263
WEEKS, DRAWS, SEED, MATERIAL_USD, LOW_VOLUME = 4, 200, 20261222, 500.0, 1.0
ALERTS = ("tracking_signal", "high_recent_error", "pace", "stockout")
TOP = (10, 20, 50)


def errors(vf: VerifiedForecast, T: int, weeks: int) -> tuple[np.ndarray, np.ndarray]:
    o = np.nonzero((vf.res.origins + 1 <= T) & (vf.res.origins + 1 > T - weeks))[0]
    return vf.res.actual[:, o, 0], vf.res.forecasts["champion"][:, o, 0]


def snapshot(vf: VerifiedForecast, cfg: Any, week: int) -> pd.DataFrame:
    """One row per series, using data up to the as-of week only."""
    s, res, arr, T = cfg.settings, vf.res, vf.arr, week - 1
    o = int(np.nonzero(res.origins == T)[0][0])
    perf = an.recent_performance(res, arr, T, "champion", s.monitoring.current_weeks)
    _, pace = an.pace(res, arr, T, "champion", cfg.context.calendar.fiscal_quarter_weeks, s.pace.low, s.pace.high,
                      s.pace.min_season_weeks)  # fmt: skip
    p = ref_price(arr, T)
    price = np.where(np.isfinite(p) & (p > 0), p, np.nan)
    f = res.forecasts["champion"][:, o, :]
    fc = {"plan": f, "p10": res.p10["champion"][:, o, :], "p90": res.p90["champion"][:, o, :]}
    perf = perf.reset_index(drop=True)
    perf["i"] = np.arange(arr.n)
    perf["revenue_13w"] = perf["recent_volume"] * price
    a, fh = errors(vf, T, s.monitoring.current_weeks)
    perf["abs_miss_13w"] = np.nansum(np.abs(a - fh), axis=1) * price
    perf["plan_value_4w"] = f[:, :WEEKS].sum(axis=1) * price
    exc = an.exceptions(perf, fc, price, an.ExceptionRules.from_config(cfg), pace)
    keep = exc[["i", "rule", "total_exposure_usd", "priority_rank"]]
    out = perf.merge(keep, on="i", how="left")
    out["rule"] = out["rule"].fillna("")
    out["price"] = price
    for k in ALERTS:
        out[k] = out["rule"].str.split(";").map(lambda x, k=k: k in x)
    return out


def outcome(vf: VerifiedForecast, week: int) -> pd.DataFrame:
    o = int(np.nonzero(vf.res.origins == week - 1)[0][0])
    a, f = vf.res.actual[:, o, :WEEKS], vf.res.forecasts["champion"][:, o, :WEEKS]
    return pd.DataFrame(
        {"abs": np.nansum(np.abs(a - f), 1), "signed": np.nansum(f - a, 1), "units": np.nansum(a, 1)}
    )


def describe(d: pd.DataFrame) -> dict[str, Any]:
    flagged = d["rule"] != ""
    out: dict[str, Any] = {"series": len(d), "flagged": int(flagged.sum()), "flagged_share": float(flagged.mean()),
                           "alerts": {}}  # fmt: skip
    total = d.loc[flagged, "total_exposure_usd"].sum()
    for k in ALERTS:
        m = d[k]
        out["alerts"][k] = {
            "eligible": int((d["recent_volume"] >= 20).sum()) if k == "high_recent_error" else len(d),
            "flagged": int(m.sum()),
            "share_of_series": float(m.mean()),
            "only_this_alert": int((m & (d[list(ALERTS)].sum(axis=1) == 1)).sum()),
            "share_of_exposure": float(d.loc[m, "total_exposure_usd"].sum() / total),
            "forecast_below_sales": int((m & (d["recent_bias"] < 0)).sum()),
            "forecast_above_sales": int((m & (d["recent_bias"] > 0)).sum()),
            "under_one_unit_a_week": int((m & (d["recent_volume"] / 13 < LOW_VOLUME)).sum()),
            "four_week_value_under_500_usd": int((m & (d["plan_value_4w"] < MATERIAL_USD)).sum()),
        }
    n = d[list(ALERTS)].sum(axis=1)
    out["alerts_per_flagged_series"] = {str(k): int((n == k).sum()) for k in range(1, 5)}
    out["flagged_value_under_500_usd"] = int((flagged & (d["plan_value_4w"] < MATERIAL_USD)).sum())
    return out


def random_sign_reference(vf: VerifiedForecast, week: int, threshold: float, weeks: int) -> dict[str, float]:
    a, f = errors(vf, week - 1, weeks)
    ok = np.isfinite(a) & np.isfinite(f)
    a, f = np.where(ok, a, 0.0), np.where(ok, f, 0.0)
    rng, err = np.random.default_rng(SEED), a - f
    share = [float((np.abs(tracking_signal(err * rng.choice([-1, 1], err.shape), np.zeros_like(err))) > threshold).mean())
             for _ in range(DRAWS)]  # fmt: skip
    return {"actual": float((np.abs(tracking_signal(a, f)) > threshold).mean()), "random_sign_mean": float(np.mean(share)),
            "random_sign_min": min(share), "random_sign_max": max(share)}  # fmt: skip


def ranked(d: pd.DataFrame) -> dict[str, pd.Series]:
    e = d[d["rule"] != ""]
    rel = e["recent_wape"].where(e["plan_value_4w"] >= MATERIAL_USD)
    keys = {"current_exposure": e["total_exposure_usd"], "sales_value_13w": e["revenue_13w"],
            "absolute_miss_13w": e["abs_miss_13w"], "relative_miss_material": rel}  # fmt: skip
    return {
        k: v.dropna().sort_values(ascending=False, kind="stable").index.to_series() for k, v in keys.items()
    }


def main() -> None:
    cfg = load_config()
    s = cfg.settings
    vf = load_verified_forecast(cfg, "A", CURRENT)
    snaps = {w: snapshot(vf, cfg, w) for w in ORIGINS}
    lists = {w: ranked(d) for w, d in snaps.items()}  # rankings are fixed before any outcome is read
    now = snapshot(vf, cfg, CURRENT)
    res: dict[str, Any] = {
        "label": "EXPLORATORY, development weeks only (plan v2.8 section 16); changes no threshold and no ranking",
        "evidence_run": vf.run_id, "origins": ORIGINS, "outcome_weeks": WEEKS, "current_week": describe(now),
        "one_way_miss_reference": random_sign_reference(
            vf, CURRENT, s.monitoring.tracking_signal_alert, s.monitoring.current_weeks),
    }  # fmt: skip
    pers: dict[str, list[dict[str, float]]] = {k: [] for k in ("any", *ALERTS)}
    caps: dict[str, list[dict[str, Any]]] = {k: [] for k in lists[ORIGINS[0]]}
    flagged_share = []
    for j, w in enumerate(ORIGINS):
        d, y = snaps[w], outcome(vf, w)
        later = snaps[ORIGINS[j + 1]] if j + 1 < len(ORIGINS) else now
        flagged_share.append(float((d["rule"] != "").mean()))
        for k in pers:
            m, m2 = (d["rule"] != "", later["rule"] != "") if k == "any" else (d[k], later[k])
            both = m & (d["recent_bias"] != 0) & (y["signed"] != 0) & d["recent_bias"].notna()
            if not m.any():  # the pace alert is not evaluated in the first weeks of a season
                continue
            pers[k].append({
                "still_flagged_4w_later": float(m2[m].mean()),
                "next_miss_same_direction": float((np.sign(d["recent_bias"])[both] == np.sign(y["signed"])[both]).mean()),
                "same_direction_not_flagged": float((np.sign(d["recent_bias"]) == np.sign(y["signed"]))[~m & (y["signed"] != 0)].mean()),
                "next_wape_flagged": float(y["abs"][m].sum() / y["units"][m].sum()),
                "next_wape_not_flagged": float(y["abs"][~m].sum() / y["units"][~m].sum()),
            })  # fmt: skip
        value = (y["abs"] * d["price"]).fillna(0.0)
        flagged = d["rule"] != ""
        total = value[flagged].sum()
        for k, order in lists[w].items():
            row: dict[str, Any] = {}
            for n in TOP:
                top = order.index[:n]
                g = d.loc[top]
                dept = g["item_id"].str.rsplit("_", n=1).str[0]
                row[str(n)] = {"share_of_flagged_miss": float(value[top].sum() / total),
                               "random_expected": float(n / flagged.sum()),
                               "products": int(g["item_id"].nunique()),
                               "largest_region_share": float(g["state_id"].value_counts(normalize=True).iloc[0]),
                               "largest_department_share": float(dept.value_counts(normalize=True).iloc[0])}  # fmt: skip
                if j:
                    prev = set(lists[ORIGINS[j - 1]][k].index[:n])
                    row[str(n)]["overlap_with_previous"] = len(prev & set(top)) / n
            caps[k].append(row)
    res["flagged_share_by_origin"] = flagged_share
    res["pace_flagged_by_origin"] = {str(w): int(d["pace"].sum()) for w, d in {**snaps, CURRENT: now}.items()}
    res["persistence"] = {k: {m: {"mean": float(np.mean([r[m] for r in v])), "min": min(r[m] for r in v),
                                  "max": max(r[m] for r in v), "origins": len(v)} for m in v[0]} for k, v in pers.items()}  # fmt: skip
    res["rankings"] = {
        k: {str(n): {m: {"mean": float(np.mean(x)), "min": min(x), "max": max(x)}
                     for m in v[-1][str(n)] if (x := [r[str(n)][m] for r in v if m in r[str(n)]])} for n in TOP}
        for k, v in caps.items()
    }  # fmt: skip
    base = [r["50"]["share_of_flagged_miss"] for r in caps["current_exposure"]]
    res["origins_where_current_is_at_least_as_good_top50"] = {
        k: int(sum(b >= r["50"]["share_of_flagged_miss"] for b, r in zip(base, v, strict=True))) for k, v in caps.items()
    }  # fmt: skip
    top = now[now["priority_rank"] <= 50]
    res["current_top_50"] = {"products": int(top["item_id"].nunique()),
                             "regions": top["state_id"].value_counts().to_dict(),
                             "alerts_per_row": float(top[list(ALERTS)].sum(axis=1).mean()),
                             "median_price": float(top["price"].median()), "median_price_all": float(now["price"].median()),
                             "median_weekly_units": float(top["recent_volume"].median() / 13),
                             "median_weekly_units_all": float(now["recent_volume"].median() / 13)}  # fmt: skip
    path = Path(__file__).with_suffix(".json")
    path.write_text(json.dumps(res, indent=1) + "\n")


if __name__ == "__main__":
    main()
