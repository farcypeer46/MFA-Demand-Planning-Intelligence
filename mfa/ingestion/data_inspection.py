"""Inspect the clean modeling table before any model is trained: is it ready, and what does it look like?

Reads `sales_weekly` and `calendar_weekly` from the processed DuckDB (read-only) and writes
`reports/MFA_Data_Inspection_Report.md`, `reports/data_inspection.json` and two charts in `reports/figures/`.

Two parts:
- Readiness checks (pass / fail): the table the forecast learns from is complete, unique, consistent and has no
  impossible values. Any failure makes `make inspect` exit non-zero.
- Profile: zeros, demand patterns, trend, seasonality, states, promotions, events, SNAP days, stockout repair and
  new items, each with what it means for the model. The profile uses history only: the final `test_weeks` weeks
  (the frozen holdout) are left out. Nothing here changes data, features or results.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from mfa import artifacts
from mfa.config import Config
from mfa.demand_forecasting.segment import PATTERNS, demand_pattern
from mfa.log import get_logger
from mfa.run import RunContext, atomic_write_text
from mfa.store import connect

log = get_logger(__name__)

PATTERN_WINDOW_WEEKS = 52  # same trailing window the segmentation uses at a forecast origin
EVENT_NEIGHBOR_WEEKS = 4  # event week is compared with the average of 4 weeks before and 4 after
TEXT, TEXT_2, SERIES_1, SERIES_2 = "#191919", "#666666", "#257de0", "#f47230"


@dataclass(frozen=True)
class Check:
    """One readiness check: plain-language rule, what was found, and whether the table passes."""

    name: str
    rule: str
    found: str
    passed: bool


def _load(cfg: Config) -> tuple[pd.DataFrame, pd.DataFrame]:
    with connect(cfg.path("duckdb"), read_only=True) as con:
        # Profile aliases over the revised schema (ADR-016/017): unconstrained_units = observed units + the
        # latest-estimate imputation (status at the data end, reporting only); price_cut_flag = store-level cut;
        # promo_flag = confirmed temporary reduction at the data end (hindsight, history only).
        sales = con.sql(
            "SELECT s.*, s.units + COALESCE(a.imputed_units, 0) AS unconstrained_units, "
            "s.price_cut_observed AS price_cut_flag, s.promo_confirmed_hindsight AS promo_flag "
            "FROM sales_weekly s LEFT JOIN availability_weekly_latest a USING (item_id, state_id, week_idx) "
            "ORDER BY s.item_id, s.state_id, s.week_idx"
        ).df()
        cal = con.sql("SELECT * FROM calendar_weekly ORDER BY week_idx").df()
    return sales, cal


def readiness_checks(sales: pd.DataFrame, cal: pd.DataFrame, npi_weeks: int) -> list[Check]:
    """Checks that the modeling table is complete, unique and free of impossible values."""
    keys = ["item_id", "state_id", "week_idx"]
    n_series = sales[["item_id", "state_id"]].drop_duplicates().shape[0]
    n_weeks = sales["week_idx"].nunique()
    weeks = np.sort(sales["week_idx"].unique())
    u, uc = sales["units"], sales["unconstrained_units"]
    has_price = sales["price"].notna()
    dupes = int(sales.duplicated(keys).sum())
    missing = int(u.isna().sum() + uc.isna().sum())
    bad_units = int(((u < 0) | (u != np.floor(u))).sum())
    gaps = len(set(range(1, int(weeks.max()) + 1)) - set(weeks.tolist()))
    no_cal = len(set(weeks.tolist()) - set(cal["week_idx"].tolist()))
    price_mismatch = int((has_price != sales["on_sale"]).sum())
    bad_price = int((sales["price"] <= 0).sum())
    sold_no_price = int(((u > 0) & ~has_price).sum())
    sold_pre_launch = int(((u > 0) & (sales["weeks_since_launch"] < 0)).sum())
    repair_down = int((uc < u - 1e-9).sum())
    expected_npi = (
        (sales["weeks_since_launch"] >= 0)
        & (sales["weeks_since_launch"] < npi_weeks)
        & ~sales["launch_left_censored"].astype(bool)
    )
    npi_mismatch = int((sales["npi"] != expected_npi).sum())
    promo_not_cut = int((sales["promo_flag"] & ~sales["price_cut_flag"]).sum())
    return [
        Check(
            "complete_grid",
            "Every item x state has a row for every week",
            f"{len(sales):,} rows = {n_series:,} series x {n_weeks} weeks",
            len(sales) == n_series * n_weeks,
        ),
        Check("unique_keys", "No duplicate item x state x week rows", f"{dupes} duplicates", dupes == 0),
        Check(
            "no_missing_units",
            "Sold and repaired units are never missing",
            f"{missing} missing",
            missing == 0,
        ),
        Check(
            "valid_units",
            "Units sold are whole numbers and never negative",
            f"{bad_units} bad values",
            bad_units == 0,
        ),
        Check(
            "weeks_continuous",
            "Weeks run without gaps and every week has calendar data",
            f"{gaps} missing weeks, {no_cal} weeks without calendar",
            gaps == 0 and no_cal == 0,
        ),
        Check(
            "price_consistent",
            "A price exists exactly when the item is on sale, and is always positive",
            f"{price_mismatch} mismatches, {bad_price} non-positive prices",
            price_mismatch == 0 and bad_price == 0,
        ),
        Check(
            "no_sales_without_price",
            "No units sold in a week without a price",
            f"{sold_no_price} rows",
            sold_no_price == 0,
        ),
        Check(
            "no_sales_before_launch",
            "No units sold before an item's first sale week",
            f"{sold_pre_launch} rows",
            sold_pre_launch == 0,
        ),
        Check(
            "repair_only_adds",
            "Stockout repair only adds demand, never removes sales",
            f"{repair_down} rows below units sold",
            repair_down == 0,
        ),
        Check(
            "npi_flag_consistent",
            f"New-item flag = fewer than {npi_weeks} weeks since first sale",
            f"{npi_mismatch} mismatches",
            npi_mismatch == 0,
        ),
        Check(
            "promo_is_price_cut",
            "Every promotion week is also a price-cut week",
            f"{promo_not_cut} rows",
            promo_not_cut == 0,
        ),
    ]


def _event_ratio(totals: pd.Series, flagged: pd.Series) -> float | None:
    """Mean of (event-week units / average of the neighbouring weeks), over weeks where `flagged` is true."""
    vals = totals.to_numpy(dtype=float)
    ratios = []
    for i in np.flatnonzero(flagged.to_numpy()):
        lo, hi = max(0, i - EVENT_NEIGHBOR_WEEKS), min(len(vals), i + EVENT_NEIGHBOR_WEEKS + 1)
        neighbors = np.r_[vals[lo:i], vals[i + 1 : hi]]
        if neighbors.size and neighbors.mean() > 0:
            ratios.append(vals[i] / neighbors.mean())
    return round(float(np.mean(ratios)), 3) if ratios else None


def _flag_stats(h: pd.DataFrame, on: pd.DataFrame, prev_price: pd.Series, col: str) -> dict[str, Any]:
    """Share of on-sale weeks flagged, median per-series lift (flagged vs other weeks), and how often the price
    in a flagged week is no lower than the week before (high = the flag also marks weeks after a lasting cut)."""
    flagged = h[col] & prev_price.notna()
    unchanged = (
        round(float(np.mean(h.loc[flagged, "price"].to_numpy() >= prev_price[flagged].to_numpy() - 1e-9)), 4)
        if flagged.any()
        else None
    )
    pr = on.groupby(["item_id", "state_id", col])["units"].mean().unstack()
    both = pr.dropna() if {True, False} <= set(pr.columns) else pr.iloc[0:0]
    if len(both):
        both = both[both[False] > 0]
    return {
        "share_of_on_sale_weeks": round(float(on[col].mean()), 4),
        "median_series_lift": round(float((both[True] / both[False]).median()), 3) if len(both) else None,
        "series_with_flagged_and_other_weeks": len(both),
        "share_flagged_weeks_price_not_lower_than_prior_week": unchanged,
    }


def profile(sales: pd.DataFrame, cal: pd.DataFrame, cfg: Config) -> dict[str, Any]:
    """What the history looks like, computed on weeks before the frozen holdout only."""
    s = cfg.settings
    last_hist = int(sales["week_idx"].max()) - s.backtest.test_weeks
    h = sales[sales["week_idx"] <= last_hist].merge(cal, on="week_idx", how="left")
    h["year"] = h["week_start"].dt.year
    h["month"] = h["week_start"].dt.month
    on = h[h["on_sale"]]

    weekly = h.groupby("week_idx").agg(
        week_start=("week_start", "first"), units=("units", "sum"), repaired=("unconstrained_units", "sum")
    )
    wk_per_year = h.groupby("year")["week_idx"].nunique()
    full_years = wk_per_year[wk_per_year >= 52].index
    yearly = (
        h[h["year"].isin(full_years)].groupby("year")[["units", "unconstrained_units"]].sum().div(52).round(0)
    )

    hf = h[h["year"].isin(full_years)]
    by_month = (
        hf.groupby(["cat_id", "month"])["unconstrained_units"].sum()
        / hf.groupby(["cat_id", "month"])["week_idx"].nunique()
    )
    season = (by_month / by_month.groupby(level=0).transform("mean")).round(3).unstack(0)

    window = (
        h[h["week_idx"] > last_hist - PATTERN_WINDOW_WEEKS]
        .pivot_table(index=["item_id", "state_id"], columns="week_idx", values="unconstrained_units")
        .to_numpy(dtype=float)
    )
    pat = demand_pattern(window, s.segmentation.adi_cutoff, s.segmentation.cv2_cutoff)
    patterns = {str(p): int((pat == p).sum()) for p in PATTERNS}

    state_cat = h.groupby(["cat_id", "state_id"])["units"].sum()
    share = (state_cat / state_cat.sum()).round(3)

    prev_price = h.sort_values("week_idx").groupby(["item_id", "state_id"])["price"].shift(1).reindex(h.index)
    flags = {col: _flag_stats(h, on, prev_price, col) for col in ("price_cut_flag", "promo_flag")}

    totals = weekly["units"].reset_index(drop=True)
    calh = cal[cal["week_idx"] <= last_hist].reset_index(drop=True)
    events = {
        t: _event_ratio(totals, calh[f"ev_{t}"] > 0)
        for t in ("sporting", "cultural", "national", "religious")
    }
    events["christmas"] = _event_ratio(
        totals,
        calh["event_names"].str.contains("Christmas", regex=False)
        & ~calh["event_names"].str.contains("Orthodox", regex=False),
    )

    snap = {}
    for st in ("CA", "TX", "WI"):
        g = on[on["state_id"] == st]
        hi, lo = g[g[f"snap_{st}"] >= 4]["units"].mean(), g[g[f"snap_{st}"] < 4]["units"].mean()
        snap[st] = round(float(hi / lo), 3) if lo > 0 else None

    rep = h.groupby(["cat_id", "state_id"])[["units", "unconstrained_units"]].sum()
    repaired_share = ((rep["unconstrained_units"] - rep["units"]) / rep["unconstrained_units"]).round(4)

    first_week = sales[sales["week_idx"] == 1]
    return {
        "history": {
            "first_week": str(weekly["week_start"].iloc[0].date()),
            "last_week": str(weekly["week_start"].iloc[-1].date()),
            "weeks": int(last_hist),
            "frozen_weeks_excluded": int(s.backtest.test_weeks),
            "items": int(h["item_id"].nunique()),
            "states": int(h["state_id"].nunique()),
        },
        "zeros": {
            "share_all_rows": round(float((h["units"] == 0).mean()), 4),
            "share_not_on_sale": round(float((~h["on_sale"]).mean()), 4),
            "share_on_sale": round(float((on["units"] == 0).mean()), 4),
        },
        "demand_patterns_last_52_weeks": patterns,
        "units_per_week_by_year": {
            int(y): {"sold": float(r["units"]), "repaired": float(r["unconstrained_units"])}
            for y, r in zip(yearly.index.tolist(), yearly.to_dict("records"), strict=True)
        },
        "seasonality_index_by_month": {
            str(c): {int(m): float(v) for m, v in zip(season.index.tolist(), season[c].tolist(), strict=True)}
            for c in season.columns
        },
        "unit_share_by_category_state": _labelled(share),
        "price_cuts": flags["price_cut_flag"],
        "promo": flags["promo_flag"],
        "event_week_vs_neighbors": events,
        "snap_4plus_days_vs_fewer": snap,
        "stockout_repaired_share": _labelled(repaired_share),
        "new_items": {
            "series_launching_after_week_1": int((first_week["weeks_since_launch"] < 0).sum()),
            "series_total": len(first_week),
        },
        "_weekly": weekly,
        "_season": season,
    }


def _labelled(series: pd.Series) -> dict[str, float]:
    """Category x state indexed values as {'HOBBIES CA': value}."""
    return {
        " ".join(map(str, k)): float(v) for k, v in zip(series.index.tolist(), series.tolist(), strict=True)
    }


def _charts(prof: dict[str, Any], fig_dir: Path) -> dict[str, str]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig_dir.mkdir(parents=True, exist_ok=True)
    out = {}

    w = prof["_weekly"]
    fig, ax = plt.subplots(figsize=(8.8, 3.8), dpi=110)
    ax.plot(w["week_start"], w["repaired"], color=SERIES_2, lw=2, label="Demand (stockout zeros repaired)")
    ax.plot(w["week_start"], w["units"], color=SERIES_1, lw=2, label="Units sold (raw)")
    ax.set_title("Weekly units, Hobbies + Household, all states", loc="left", fontsize=11, color=TEXT)
    ax.set_ylabel("Units per week", color=TEXT_2)
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    _style(ax)
    fig.text(0.01, 0.01, "REAL Walmart M5 data. Frozen holdout weeks excluded.", fontsize=7, color=TEXT_2)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    p = fig_dir / "data_weekly_units.png"
    fig.savefig(p)
    plt.close(fig)
    out["weekly_units"] = p.name

    season = prof["_season"]
    fig, ax = plt.subplots(figsize=(8.8, 3.8), dpi=110)
    for col, color in zip(season.columns, (SERIES_1, SERIES_2), strict=False):
        ax.plot(season.index, season[col], color=color, lw=2, marker="o", ms=4)
        ax.annotate(
            str(col).title(),
            (season.index[-1], season[col].iloc[-1]),
            xytext=(6, 0),
            textcoords="offset points",
            va="center",
            fontsize=8,
            color=TEXT,
        )
    ax.axhline(1.0, color=TEXT_2, lw=0.8, ls="--")
    ax.set_xticks(range(1, 13), ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"])
    ax.set_xlim(0.6, 13.2)
    ax.set_title(
        "Seasonality: average week in each month vs the year's average (1.0)",
        loc="left",
        fontsize=11,
        color=TEXT,
    )
    ax.set_ylabel("Index", color=TEXT_2)
    _style(ax)
    fig.text(
        0.01, 0.01, "REAL Walmart M5 data, full calendar years of history only.", fontsize=7, color=TEXT_2
    )
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    p = fig_dir / "data_seasonality.png"
    fig.savefig(p)
    plt.close(fig)
    out["seasonality"] = p.name
    return out


def _style(ax: Any) -> None:
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["left", "bottom"]].set_color("#cccccc")
    ax.tick_params(colors=TEXT_2, labelsize=8)
    ax.grid(axis="y", color="#eeeeee", lw=0.8)


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def _lift(x: float | None) -> str:
    return "n/a" if x is None else f"{(x - 1) * 100:+.1f}%"


def render(checks: list[Check], prof: dict[str, Any], charts: dict[str, str]) -> str:
    """Markdown report: readiness verdict first, then the profile with what each finding means for the model."""
    ok = all(c.passed for c in checks)
    hist, z, pat = prof["history"], prof["zeros"], prof["demand_patterns_last_52_weeks"]
    years = prof["units_per_week_by_year"]
    y0, y1 = min(years), max(years)
    season = prof["seasonality_index_by_month"]
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    peak = {c: months[max(v, key=lambda m: v[m]) - 1] for c, v in season.items()}
    low = {c: months[min(v, key=lambda m: v[m]) - 1] for c, v in season.items()}
    cuts = prof["price_cuts"]
    ev, snap, promo, new = (
        prof["event_week_vs_neighbors"],
        prof["snap_4plus_days_vs_fewer"],
        prof["promo"],
        prof["new_items"],
    )
    n_pat = sum(pat.values())

    lines = [
        "# MFA Data Inspection Report",
        "",
        "Generated by `make inspect` from `data/processed/mfa.duckdb` (REAL Walmart M5, Hobbies + Household). "
        "It inspects the clean table the forecast learns from. It changes no data, features or results.",
        "",
        f"## 1. Is the data ready for modeling? **{'YES: all checks pass' if ok else 'NO: see failed checks'}**",
        "",
        "| Check | Rule | Found | Result |",
        "|---|---|---|---|",
        *[f"| {c.name} | {c.rule} | {c.found} | {'PASS' if c.passed else 'FAIL'} |" for c in checks],
        "",
        "## 2. What the history looks like",
        "",
        f"History: {hist['first_week']} to {hist['last_week']} ({hist['weeks']} weeks), {hist['items']:,} items x "
        f"{hist['states']} states. The last {hist['frozen_weeks_excluded']} weeks (frozen holdout) are left out.",
        "",
        "| Finding | Number | What it means for the model |",
        "|---|---|---|",
        f"| Zero weeks | {_pct(z['share_all_rows'])} of all rows; {_pct(z['share_not_on_sale'])} are weeks the item was "
        f"not on sale; only {_pct(z['share_on_sale'])} of on-sale weeks are zero | Weekly item x state is dense enough "
        "for a global model. Not-on-sale weeks are known from the price, so they are not mistaken for no demand |",
        f"| Demand patterns (last 52 weeks) | smooth {pat['smooth']:,}, erratic {pat['erratic']:,}, intermittent "
        f"{pat['intermittent']:,}, lumpy {pat['lumpy']:,} of {n_pat:,} | Segment-level model choice and reporting; "
        "intermittent series get Croston/TSB as a baseline |",
        f"| Trend | {years[y0]['sold']:,.0f} units/week in {y0} to {years[y1]['sold']:,.0f} in {y1} | Recent "
        "levels and growth matter: rolling means (4-52 weeks) and a year-over-year growth feature |",
        f"| Seasonality | Hobbies peak {peak.get('HOBBIES', 'n/a')}, low {low.get('HOBBIES', 'n/a')}; Household peak "
        f"{peak.get('HOUSEHOLD', 'n/a')}, low {low.get('HOUSEHOLD', 'n/a')} | Week of year and same week last year "
        "are features; seasonal naive is the baseline to beat |",
        f"| Price cuts (`price_cut_flag`: price < 90% of the prior 8-week max) | {_pct(cuts['share_of_on_sale_weeks'])} "
        f"of on-sale weeks; median lift {_lift(cuts['median_series_lift'])}; in "
        f"{_pct(cuts['share_flagged_weeks_price_not_lower_than_prior_week'])} of flagged weeks the price is no lower "
        "than the week before | Includes permanent markdowns, so it is not used as the promotion flag; it defines "
        "the price-cut episodes behind the promo calendar and emails |",
        f"| Promotions (`promo_flag`: a cut whose price comes back within 2 weeks) | "
        f"{_pct(promo['share_of_on_sale_weeks'])} of on-sale weeks; median lift {_lift(promo['median_series_lift'])} "
        f"({promo['series_with_flagged_and_other_weeks']:,} series); in "
        f"{_pct(promo['share_flagged_weeks_price_not_lower_than_prior_week'])} of flagged weeks the price is no lower "
        "than the week before | The model learns promotion effects from this flag, judged only with prices known at "
        "each training cutoff; future promotions come from verified signals (ADR-004, ADR-010, ADR-011) |",
        f"| Event weeks vs the 4 weeks around them | sporting {_lift(ev['sporting'])}, cultural "
        f"{_lift(ev['cultural'])}, national {_lift(ev['national'])}, religious {_lift(ev['religious'])}; Christmas "
        f"{_lift(ev['christmas'])} | Event-day counts by type are features |",
        f"| SNAP weeks (4+ SNAP days vs fewer) | CA {_lift(snap['CA'])}, TX {_lift(snap['TX'])}, WI "
        f"{_lift(snap['WI'])} | SNAP days are a feature; the effect is small for non-food items |",
        f"| Stockout repair | {', '.join(f'{k} {_pct(v)}' for k, v in prof['stockout_repaired_share'].items())} of "
        "demand | The model learns from repaired demand; every model is also scored on raw units |",
        f"| New items | {new['series_launching_after_week_1']:,} of {new['series_total']:,} series launch after week 1 "
        "| Weeks since launch is a feature; new items are a separate reporting segment |",
        "",
        "Share of units by category and state: "
        + ", ".join(f"{k} {_pct(v)}" for k, v in prof["unit_share_by_category_state"].items())
        + ".",
        "",
        f"![Weekly units](figures/{charts['weekly_units']})",
        "",
        f"![Seasonality](figures/{charts['seasonality']})",
        "",
        "## 3. Preprocessing already applied (where to find it)",
        "",
        "| Step | Where |",
        "|---|---|",
        "| Wide daily file to one row per item x store x day, then summed to complete Walmart weeks | "
        "`mfa/ingestion/panel.py` |",
        "| Prices and calendar (events, SNAP) joined to the weekly table | `mfa/ingestion/build.py`, `promo.py` |",
        "| Hygiene checks (run stops on hard failures) | `mfa/ingestion/hygiene.py` |",
        "| Stockout zeros repaired into `unconstrained_units` (raw `units` untouched) | `mfa/ingestion/unconstrain.py` |",
        "| Price-cut, promotion (temporary cut), event and new-item flags | `mfa/ingestion/promo.py`, `build.py` |",
        "| Lags, rolling means, last-year values, growth, price ratio, calendar features (origin-safe) | "
        "`mfa/feature_engineering/build.py` |",
        "",
    ]
    return "\n".join(lines)


def inspect_dataset(cfg: Config, release: bool | None = None) -> tuple[bool, Path]:
    """Run the readiness checks and profile, write the report, and return (all checks passed, report path)."""
    with RunContext(cfg, "inspect", release=release) as run:
        with connect(cfg.path("duckdb"), read_only=True) as con:
            for t in ("sales_weekly", "calendar_weekly", "availability_weekly_latest"):
                run.record_table_read(con, t)
        ok, report, payload = _inspect(cfg)
        run.record_output_file(report)
        run.record_output_file(cfg.path("reports") / "data_inspection.json")
        run.add("all_passed", ok)
        run.add("failed_checks", [c["name"] for c in payload["checks"] if not c["passed"]])
        return ok, report


def _inspect(cfg: Config) -> tuple[bool, Path, dict[str, Any]]:
    sales, cal = _load(cfg)
    checks = readiness_checks(sales, cal, cfg.settings.segmentation.npi_weeks)
    prof = profile(sales, cal, cfg)
    reports = cfg.path("reports")
    charts = _charts(prof, reports / "figures")
    report = reports / artifacts.DATA_INSPECTION_REPORT
    tmp = report.with_suffix(".tmp")
    tmp.write_text(render(checks, prof, charts))
    tmp.replace(report)
    payload = {
        "checks": [asdict(c) for c in checks],
        "all_passed": all(c.passed for c in checks),
        **{k: v for k, v in prof.items() if not k.startswith("_")},
    }
    atomic_write_text(reports / "data_inspection.json", json.dumps(payload, indent=2, default=str))
    failed = [c.name for c in checks if not c.passed]
    if failed:
        log.error("data_not_ready", failed=failed, report=str(report))
    else:
        log.info("data_ready", checks=len(checks), report=str(report))
    return not failed, report, payload
