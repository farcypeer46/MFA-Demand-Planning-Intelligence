"""Typed, read-only investigation tools (ADR-030, ADR-032). Shared layer + the FRN backend.

Every tool:
- is bound to one case: product, location and investigation date must equal the case's (authorization);
- reads only its own dataset's database (opened read-only; the other dataset has no connection);
- reads only weeks <= the case's cutoff week (no future information);
- validates its parameters (pydantic, extra keys rejected) and bounds its output size;
- returns evidence records with full identity and lineage; unavailable values are None with a note.

Tools never write. There is no SQL tool: every query is fixed, parameterized text.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import duckdb
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from mfa.investigation.evidence import METRICS, EvidenceRecord, EvidenceRegistry, make_evidence
from mfa.investigation.rulesets import checks_duration, derives_conflict, is_corrected, units_bias
from mfa.investigation.settings import InvestigationSettings


class ToolError(RuntimeError):
    """A tool refused the request (authorization, cutoff, validation or missing data). Returned to the model as a
    typed error result, never raised past the agent loop."""


class InvestigationCase(BaseModel):
    """The exception under investigation. `cutoff_week` is the last week whose data may be read."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str
    dataset: Literal["FRN", "M5"]
    product: str
    location: str
    region: str
    category: str | None = None
    week_idx: int
    cutoff_week: int
    period_start: str
    period_end: str
    investigation_date: str
    direction: Literal["down", "up", "flat"]
    exception_codes: list[str]
    primary_stratum: str
    priority_score: float
    group_id: str | None = None
    member_case_ids: list[str] = Field(default_factory=list)


class CaseBound(BaseModel):
    """Every tool call names the case's product, location and investigation date (checked, never trusted)."""

    model_config = ConfigDict(extra="forbid")

    product: str
    location: str
    investigation_date: str


class WindowParams(CaseBound):
    weeks_back: int = Field(ge=1, le=8)


class VersionParams(CaseBound):
    target: Literal["exception_week", "next_week"]


class NoParams(CaseBound):
    pass


class AlternativesParams(CaseBound):
    pass


class PlannerAlternativesParams(CaseBound):
    """Planner mode only (never offered to the agent): a planner-specified hypothetical adjustment."""

    planner_adjustment_pct: float | None = Field(default=None, ge=-0.9, le=2.0)


@dataclass
class ToolContext:
    """One investigation's tool session: the case, its own read-only connection, the evidence registry."""

    case: InvestigationCase
    con: duckdb.DuckDBPyConnection
    settings: InvestigationSettings
    registry: EvidenceRegistry
    dataset_of_connection: str
    lineage_db: str
    cache: dict[str, Any] = field(default_factory=dict)


def params_hash(name: str, params: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps([name, params], sort_keys=True, default=str).encode()).hexdigest()[:12]


def unit_for(metric: str, dataset: str) -> str:
    """Dataset-specific unit: FRN quantities are normalized, never units or money."""
    u = METRICS[metric].unit
    if "|" in u:
        a, b = u.split("|")
        return a if dataset == "FRN" else b
    if dataset == "FRN" and u in ("usd", "units"):
        raise ToolError(f"metric {metric} ({u}) is not available for FRN (no prices, normalized quantities)")
    return u


def noise_band(
    signed_errors: list[float], q: float, min_n: int, direction: str | None = None
) -> tuple[float | None, int]:
    """Usual size of forecast misses: the q-quantile of |(A - F) / F| over prior weeks, and the number of errors used.

    `direction` None = all prior errors (the band of fix1-fix6, B1). "down" / "up" = only prior misses in that direction
    (A < F / A > F; exact zeros belong to neither), the directional band B2 of ADR-045. None if fewer than `min_n` errors."""
    if direction == "down":
        use = [abs(e) for e in signed_errors if e < 0]
    elif direction == "up":
        use = [abs(e) for e in signed_errors if e > 0]
    else:
        use = [abs(e) for e in signed_errors]
    return (float(np.quantile(use, q)) if len(use) >= min_n else None), len(use)


def corrected(ctx: ToolContext) -> bool:
    """True under a corrected ruleset; the historical one reproduces recorded evidence exactly."""
    return is_corrected(ctx.settings.ruleset)


def _duration_records(
    ctx: ToolContext, ph: str, store: int, prod: int, w0: int, w: int
) -> list[EvidenceRecord]:
    """Days out of stock for the whole trading day, for part of it, and days with a complete record (fix3)."""
    f = ctx.settings.frn
    hours = f.trading_hour_end - f.trading_hour_start
    rows = ctx.con.execute(
        "SELECT week_idx, oos_hours FROM frn_daily WHERE store_id = ? AND product_id = ? "
        "AND week_idx BETWEEN ? AND ? AND week_idx <= ?",
        [store, prod, w0, w, ctx.case.cutoff_week],
    ).fetchall()
    week = [int(h) for k, h in rows if k == w and h is not None]
    seen = [int(h) for _, h in rows if h is not None]
    missing = f"{7 - len(week)} day(s) without a complete record, not counted" if len(week) < 7 else None
    t = "check_availability"
    return [
        _ev(ctx, t, ph, metric, value, a, w, aggregation=agg, note=note, table="frn_daily")
        for metric, value, a, agg, note in (
            ("availability_days_observed", float(len(week)), w, "days in week", missing),
            (
                "full_day_stockout_days",
                float(sum(h >= hours for h in week)) if week else None,
                w,
                "days in week",
                missing,
            ),
            (
                "partial_day_stockout_days",
                float(sum(0 < h < hours for h in week)) if week else None,
                w,
                "days in week",
                missing,
            ),
            (
                "full_day_stockout_days_window",
                float(sum(h >= hours for h in seen)) if seen else None,
                w0,
                "days in window",
                None,
            ),
        )
    ]


GAP_AGGREGATION = "abs(latest - reference) - abs(previous - reference); reference = exception-week sales"


def revision_measures(
    previous: float | None, latest: float | None, reference: float | None
) -> tuple[float | None, float | None]:
    """(absolute revision, change in distance to the reference). Zero is a valid forecast; a missing input gives None."""
    if previous is None or latest is None:
        return None, None
    gap = None if reference is None else abs(latest - reference) - abs(previous - reference)
    return latest - previous, gap


def authorize(ctx: ToolContext, p: CaseBound) -> None:
    """Dataset identity, product, location and investigation date must match the case."""
    c = ctx.case
    if ctx.dataset_of_connection != c.dataset:
        raise ToolError(f"dataset mismatch: case {c.dataset} vs connection {ctx.dataset_of_connection}")
    if p.product != c.product or p.location != c.location:
        raise ToolError(
            f"not authorized for product {p.product} at {p.location}; case is {c.product} at {c.location}"
        )
    if p.investigation_date != c.investigation_date:
        raise ToolError(f"investigation date must be {c.investigation_date}")


def frn_open(s: InvestigationSettings, db: Path | None = None) -> duckdb.DuckDBPyConnection:
    """Read-only connection to the FRN benchmark; refuses a database whose meta is not FRN."""
    path = db or s.path(s.frn.database)
    con = duckdb.connect(str(path), read_only=True)
    try:
        ds = con.execute("SELECT value FROM frn_meta WHERE key = 'dataset'").fetchone()
    except duckdb.Error:  # no meta table: not this context's database
        ds = None
    if not ds or ds[0] != "FRN":
        con.close()
        raise ToolError(f"{path} is not an FRN benchmark database")
    return con


# --------------------------------------------------------------------------------------------------- FRN backend
_W_COLS = (
    "week_idx, week_start, week_end, sales, oos_share, material_stockout_days, late_stockout_days, "
    "early_stockout_days, sellout_shape_days, max_consecutive_oos, mean_discount_depth, activity_share, "
    "anomalous_discount_days, disagreement_days, holiday_days, valid_discount_days"
)


def _ids(c: InvestigationCase) -> tuple[int, int]:
    return int(c.location.removeprefix("store_")), int(c.product.removeprefix("product_"))


def _frn_weeks(ctx: ToolContext, store: int, product: int, w_from: int, w_to: int) -> list[dict[str, Any]]:
    w_to = min(w_to, ctx.case.cutoff_week)  # never past the cutoff
    rows = ctx.con.execute(
        f"SELECT {_W_COLS} FROM frn_weekly WHERE store_id = ? AND product_id = ? AND week_idx BETWEEN ? AND ? "
        "AND week_idx <= ? ORDER BY week_idx",
        [store, product, max(0, w_from), w_to, ctx.case.cutoff_week],
    ).fetchall()
    cols = [c.strip() for c in _W_COLS.split(",")]
    return [dict(zip(cols, r, strict=True)) for r in rows]


def _week_dates(ctx: ToolContext, w: int) -> tuple[str, str] | None:
    key = f"dates_{w}"
    if key not in ctx.cache:
        r = ctx.con.execute(
            "SELECT min(week_start), min(week_end) FROM frn_weekly WHERE week_idx = ?", [w]
        ).fetchone()
        ctx.cache[key] = None if r is None or r[0] is None else (str(r[0])[:10], str(r[1])[:10])
    out: tuple[str, str] | None = ctx.cache[key]
    return out


def _frn_fcst(
    ctx: ToolContext, store: int, product: int, target: int, lag: int, method: str = "mean_last_4_weeks"
) -> float | None:
    origin = target - lag
    if origin > ctx.case.cutoff_week:  # a forecast made after the cutoff does not exist yet
        return None
    r = ctx.con.execute(
        "SELECT fcst FROM frn_forecast_versions WHERE store_id = ? AND product_id = ? AND target_week = ? "
        "AND lag = ? AND method = ? AND origin_week <= ?",
        [store, product, target, lag, method, ctx.case.cutoff_week],
    ).fetchone()
    return None if r is None or r[0] is None else float(r[0])


def _ev(
    ctx: ToolContext,
    tool: str,
    ph: str,
    metric: str,
    value: float | None,
    w0: int,
    w1: int,
    *,
    role: str = "focal",
    location: str | None = None,
    aggregation: str = "week",
    origin_w: int | None = None,
    target_w: int | None = None,
    note: str | None = None,
    table: str = "frn_weekly",
    scenario: str | None = None,
) -> EvidenceRecord:
    c = ctx.case
    d0, d1 = _week_dates(ctx, w0), _week_dates(ctx, w1)
    if d0 is None or d1 is None:
        raise ToolError(f"week {w0}-{w1} not in the data")
    od = _week_dates(ctx, origin_w) if origin_w is not None else None
    td = _week_dates(ctx, target_w) if target_w is not None else None
    if value is not None and not np.isfinite(value):
        value, note = None, (note or "not computable (zero or missing denominator)")
    return make_evidence(
        dataset=c.dataset,
        case_id=c.case_id,
        tool=tool,
        role=role,
        product=c.product,
        location=location or c.location,
        period_start=d0[0],
        period_end=d1[1],
        metric=metric,
        value=value,
        unit=unit_for(metric, c.dataset),
        aggregation=aggregation,
        lineage=f"{ctx.lineage_db}:{table}",
        params_hash=ph,
        origin=None if od is None else od[1],
        target_period=None if td is None else f"{td[0]}..{td[1]}",
        note=note,
        scenario=scenario if corrected(ctx) else None,
    )


def _mean(xs: list[float]) -> float | None:
    v = [x for x in xs if x is not None and np.isfinite(x)]
    return float(np.mean(v)) if v else None


def frn_get_sales_history(ctx: ToolContext, p: WindowParams) -> list[EvidenceRecord]:
    """Weekly sales for the window, the 4-week baseline, ratios, and the first decline week of the window."""
    store, prod = _ids(ctx.case)
    w = ctx.case.week_idx
    ph = params_hash("get_sales_history", p.model_dump())
    rows = _frn_weeks(ctx, store, prod, w - p.weeks_back - 4, w)
    by = {r["week_idx"]: r for r in rows}
    out = [
        _ev(ctx, "get_sales_history", ph, "weekly_sales", float(by[k]["sales"]), k, k)
        for k in range(max(0, w - p.weeks_back + 1), w + 1)
        if k in by
    ]
    base = [by[k]["sales"] for k in range(w - 4, w) if k in by]
    n_base = len(base)
    out.append(
        _ev(
            ctx,
            "get_sales_history",
            ph,
            "baseline_weeks_available",
            float(n_base),
            max(0, w - 4),
            max(0, w - 1),
            aggregation="count of weeks",
        )
    )
    if n_base == 4:
        b = float(np.mean(base))
        out.append(
            _ev(
                ctx,
                "get_sales_history",
                ph,
                "baseline_weekly_sales",
                b,
                w - 4,
                w - 1,
                aggregation="mean of 4 weeks",
            )
        )
        out.append(
            _ev(
                ctx,
                "get_sales_history",
                ph,
                "sales_ratio_to_baseline",
                by[w]["sales"] / b if b > 0 else None,
                w,
                w,
                aggregation="ratio",
            )
        )
    if w - 1 in by:
        prev = by[w - 1]["sales"]
        out.append(
            _ev(
                ctx,
                "get_sales_history",
                ph,
                "sales_change_vs_prior_week",
                by[w]["sales"] / prev if prev > 0 else None,
                w - 1,
                w,
                aggregation="ratio",
            )
        )
    first = None
    for k in range(max(4, w - 3), w + 1):
        bb = [by[j]["sales"] for j in range(k - 4, k) if j in by]
        if (
            len(bb) == 4
            and np.mean(bb) > 0
            and by[k]["sales"] / np.mean(bb) <= ctx.settings.exceptions.decline_ratio
        ):
            first = k
            break
    out.append(
        _ev(
            ctx,
            "get_sales_history",
            ph,
            "first_decline_week",
            None if first is None else float(first),
            max(0, w - 3),
            w,
            aggregation="first week in window",
            note=None if first is not None else "no week in the window fell to <= 0.70 of its baseline",
        )
    )
    return out


def frn_get_forecast_history(ctx: ToolContext, p: WindowParams) -> list[EvidenceRecord]:
    """Lag-1 statistical baseline forecasts vs observed sales; 4-week bias; the series' own noise band."""
    store, prod = _ids(ctx.case)
    w = ctx.case.week_idx
    ph = params_hash("get_forecast_history", p.model_dump())
    rows = {r["week_idx"]: r for r in _frn_weeks(ctx, store, prod, 0, w)}
    out: list[EvidenceRecord] = []
    errs: dict[int, tuple[float, float, float]] = {}
    for k in range(4, w + 1):
        f = _frn_fcst(ctx, store, prod, k, 1)
        if f is None or k not in rows:
            continue
        a = float(rows[k]["sales"])
        errs[k] = (a, f, (a - f) / f if f > 0 else float("nan"))
    for k in range(max(4, w - p.weeks_back + 1), w + 1):
        if k not in errs:
            continue
        a, f, pe = errs[k]
        out.append(
            _ev(
                ctx,
                "get_forecast_history",
                ph,
                "forecast_lag1",
                f,
                k,
                k,
                origin_w=k - 1,
                target_w=k,
                aggregation="weekly total",
                table="frn_forecast_versions",
            )
        )
        out.append(
            _ev(
                ctx,
                "get_forecast_history",
                ph,
                "forecast_error",
                a - f,
                k,
                k,
                origin_w=k - 1,
                target_w=k,
                aggregation="actual - forecast",
                table="frn_forecast_versions",
            )
        )
        out.append(
            _ev(
                ctx,
                "get_forecast_history",
                ph,
                "forecast_pct_error",
                pe,
                k,
                k,
                origin_w=k - 1,
                target_w=k,
                aggregation="ratio",
                table="frn_forecast_versions",
            )
        )
    win = [k for k in range(w - 3, w + 1) if k in errs]
    if len(win) == 4:
        sa = sum(errs[k][0] for k in win)
        sf = sum(errs[k][1] for k in win)
        out.append(
            _ev(
                ctx,
                "get_forecast_history",
                ph,
                "forecast_bias_4wk",
                (sf - sa) / sa if sa > 0 else None,
                w - 3,
                w,
                aggregation="sum(F - A) / sum(A)",
                table="frn_forecast_versions",
            )
        )
        if units_bias(ctx.settings.ruleset):  # fix7 (R9): the same bias in (normalized) quantity
            out.append(
                _ev(
                    ctx,
                    "get_forecast_history",
                    ph,
                    "forecast_bias_4wk_units",
                    sf - sa,
                    w - 3,
                    w,
                    aggregation="sum(F - A), 4 weeks",
                    table="frn_forecast_versions",
                )
            )
    prior = [abs(errs[k][2]) for k in errs if k < w and np.isfinite(errs[k][2])]
    q = ctx.settings.exceptions.noise_band_quantile
    out.append(
        _ev(
            ctx,
            "get_forecast_history",
            ph,
            "noise_band_abs_pct_error",
            float(np.quantile(prior, q)) if len(prior) >= ctx.settings.exceptions.min_prior_errors else None,
            4,
            max(4, w - 1),
            aggregation=f"q{int(q * 100)} of prior lag-1 absolute % errors",
            table="frn_forecast_versions",
            note=None
            if len(prior) >= ctx.settings.exceptions.min_prior_errors
            else f"only {len(prior)} prior errors (needs {ctx.settings.exceptions.min_prior_errors})",
        )
    )
    return out


def frn_compare_forecast_versions(ctx: ToolContext, p: VersionParams) -> list[EvidenceRecord]:
    """Lag-2 vs lag-1 forecast for the SAME target week (never unrelated rolling windows)."""
    store, prod = _ids(ctx.case)
    w = ctx.case.week_idx
    ph = params_hash("compare_forecast_versions", p.model_dump())
    target = w if p.target == "exception_week" else w + 1
    if _week_dates(ctx, target) is None:
        raise ToolError("the target week is outside the data")
    f2 = _frn_fcst(ctx, store, prod, target, 2)
    f1 = _frn_fcst(ctx, store, prod, target, 1)
    out = [
        _ev(
            ctx,
            "compare_forecast_versions",
            ph,
            "forecast_lag2",
            f2,
            target,
            target,
            origin_w=target - 2,
            target_w=target,
            aggregation="weekly total",
            table="frn_forecast_versions",
            note=None if f2 is not None else "no lag-2 version (insufficient history at that origin)",
        ),
        _ev(
            ctx,
            "compare_forecast_versions",
            ph,
            "forecast_lag1",
            f1,
            target,
            target,
            origin_w=target - 1,
            target_w=target,
            aggregation="weekly total",
            table="frn_forecast_versions",
        ),
    ]
    rev = (f1 - f2) / f2 if f1 is not None and f2 is not None and f2 > 0 else None
    out.append(
        _ev(
            ctx,
            "compare_forecast_versions",
            ph,
            "forecast_revision_pct",
            rev,
            target,
            target,
            origin_w=target - 1,
            target_w=target,
            aggregation="(lag1 - lag2) / lag2",
            table="frn_forecast_versions",
        )
    )
    if corrected(ctx):
        focal = _frn_weeks(ctx, store, prod, w, w)
        d_abs, d_gap = revision_measures(f2, f1, float(focal[0]["sales"]) if focal else None)
        for metric, value, agg in (
            ("forecast_revision_abs", d_abs, "lag1 - lag2"),
            ("forecast_revision_gap_change", d_gap, GAP_AGGREGATION),
        ):
            out.append(
                _ev(
                    ctx,
                    "compare_forecast_versions",
                    ph,
                    metric,
                    value,
                    target,
                    target,
                    origin_w=target - 1,
                    target_w=target,
                    aggregation=agg,
                    table="frn_forecast_versions",
                    note=None if value is not None else "a forecast version or the reference is missing",
                )
            )
    return out


def frn_check_availability(ctx: ToolContext, p: WindowParams) -> list[EvidenceRecord]:
    """Recorded trading-hour availability, its history, stockout shape and recurrence, and drop timing."""
    store, prod = _ids(ctx.case)
    w = ctx.case.week_idx
    ph = params_hash("check_availability", p.model_dump())
    rows = {r["week_idx"]: r for r in _frn_weeks(ctx, store, prod, w - p.weeks_back - 4, w)}
    t = "check_availability"
    out = []
    for k in range(max(0, w - p.weeks_back + 1), w + 1):
        if k in rows:
            out.append(_ev(ctx, t, ph, "oos_share", float(rows[k]["oos_share"]), k, k))
            out.append(
                _ev(
                    ctx,
                    t,
                    ph,
                    "material_stockout_days",
                    float(rows[k]["material_stockout_days"]),
                    k,
                    k,
                    aggregation="days in week",
                )
            )
    base = [rows[k]["oos_share"] for k in range(w - 4, w) if k in rows]
    if len(base) == 4:
        b = float(np.mean(base))
        out.append(_ev(ctx, t, ph, "oos_share_baseline", b, w - 4, w - 1, aggregation="mean of 4 weeks"))
        out.append(
            _ev(
                ctx,
                t,
                ph,
                "oos_share_change",
                float(rows[w]["oos_share"]) - b,
                w - 4,
                w,
                aggregation="week - baseline",
            )
        )
    r = rows[w]
    for metric, col in (
        ("late_stockout_days", "late_stockout_days"),
        ("early_stockout_days", "early_stockout_days"),
        ("sellout_shape_days", "sellout_shape_days"),
        ("max_consecutive_oos_hours", "max_consecutive_oos"),
    ):
        out.append(
            _ev(
                ctx,
                t,
                ph,
                metric,
                float(r[col]),
                w,
                w,
                aggregation="days in week" if "days" in metric else "max",
            )
        )
    win = [k for k in range(max(0, w - p.weeks_back + 1), w + 1) if k in rows]
    if checks_duration(ctx.settings.ruleset):
        out += _duration_records(ctx, ph, store, prod, win[0], w)
    out.append(
        _ev(
            ctx,
            t,
            ph,
            "weeks_with_material_stockout",
            float(sum(1 for k in win if rows[k]["material_stockout_days"] > 0)),
            win[0],
            w,
            aggregation=f"count over {len(win)} weeks",
        )
    )
    first = None
    for k in range(max(4, w - 3), w + 1):
        bb = [rows[j]["oos_share"] for j in range(k - 4, k) if j in rows]
        if len(bb) == 4 and rows[k]["oos_share"] - np.mean(bb) >= ctx.settings.exceptions.availability_delta:
            first = k
            break
    out.append(
        _ev(
            ctx,
            t,
            ph,
            "first_availability_drop_week",
            None if first is None else float(first),
            max(0, w - 3),
            w,
            aggregation="first week in window",
            note=None if first is not None else "availability did not drop by >= 15 points in the window",
        )
    )
    return out


def _peer_rows(ctx: ToolContext, w: int) -> list[tuple[int, float, float, float]]:
    """Eligible same-city stores of the same product in week w, excluding the focal store:
    (store_id, sales, lag-1 forecast, oos change vs own 4-week baseline)."""
    store, prod = _ids(ctx.case)
    if w > ctx.case.cutoff_week:
        raise ToolError("peer week after the cutoff")
    q = (
        "WITH f AS (SELECT store_id, fcst FROM frn_forecast_versions WHERE product_id = ? AND target_week = ? "
        "AND lag = 1 AND method = 'mean_last_4_weeks'), "
        "b AS (SELECT store_id, avg(oos_share) AS boos FROM frn_weekly WHERE product_id = ? AND week_idx BETWEEN ? AND ? "
        "GROUP BY store_id) "
        "SELECT w.store_id, w.sales, f.fcst, w.oos_share - b.boos FROM frn_weekly w JOIN f USING (store_id) "
        "JOIN b USING (store_id) JOIN frn_series s ON s.store_id = w.store_id AND s.product_id = w.product_id "
        "WHERE w.product_id = ? AND w.week_idx = ? AND w.week_idx <= ? AND w.store_id <> ? AND f.fcst >= ? "
        "AND s.city_id = (SELECT city_id FROM frn_series WHERE store_id = ? AND product_id = ?)"
    )
    return [
        (int(a), float(b), float(c), float(d))
        for a, b, c, d in ctx.con.execute(
            q,
            [
                prod,
                w,
                prod,
                w - 4,
                w - 1,
                prod,
                w,
                ctx.case.cutoff_week,
                store,
                ctx.settings.exceptions.min_forecast_volume,
                store,
                prod,
            ],
        ).fetchall()
    ]


def frn_compare_peer_stores(ctx: ToolContext, p: NoParams) -> list[EvidenceRecord]:
    """Same product at eligible same-city stores in the exception week (focal store excluded)."""
    w = ctx.case.week_idx
    ph = params_hash("compare_peer_stores", p.model_dump())
    peers = _peer_rows(ctx, w)
    loc = f"peers:{ctx.case.region}"
    t = "compare_peer_stores"
    n = len(peers)
    crit = "same city, same product, lag-1 forecast >= 2.0, focal store excluded"
    out = [
        _ev(
            ctx,
            t,
            ph,
            "peer_count",
            float(n),
            w,
            w,
            role="comparison",
            location=loc,
            aggregation="count",
            note=crit,
        )
    ]
    if n < ctx.settings.exceptions.peer_min:
        note = f"insufficient peers ({n} < {ctx.settings.exceptions.peer_min}); no stable comparison"
        for m in ("peer_median_ratio", "peer_ratio_iqr", "peer_share_same_direction", "peer_share_oos_rise"):
            out.append(
                _ev(ctx, t, ph, m, None, w, w, role="comparison", location=loc, aggregation="n/a", note=note)
            )
        return out
    ratios = np.array([s / f for _, s, f, _ in peers])
    thr = ctx.settings.exceptions.move_threshold
    same = (ratios <= 1 - thr) if ctx.case.direction == "down" else (ratios >= 1 + thr)
    q1, q3 = np.quantile(ratios, [0.25, 0.75])
    out += [
        _ev(
            ctx,
            t,
            ph,
            "peer_median_ratio",
            float(np.median(ratios)),
            w,
            w,
            role="comparison",
            location=loc,
            aggregation="median over peers",
        ),
        _ev(
            ctx,
            t,
            ph,
            "peer_ratio_iqr",
            float(q3 - q1),
            w,
            w,
            role="comparison",
            location=loc,
            aggregation="IQR",
        ),
        _ev(
            ctx,
            t,
            ph,
            "peer_share_same_direction",
            float(same.mean()),
            w,
            w,
            role="comparison",
            location=loc,
            aggregation="share of peers",
        ),
        _ev(
            ctx,
            t,
            ph,
            "peer_share_oos_rise",
            float(np.mean([d >= ctx.settings.exceptions.availability_delta for *_, d in peers])),
            w,
            w,
            role="comparison",
            location=loc,
            aggregation="share of peers",
        ),
    ]
    return out


def frn_check_store_performance(ctx: ToolContext, p: NoParams) -> list[EvidenceRecord]:
    """Is the movement shared across a substantial part of the store (other products, same week)?"""
    store, prod = _ids(ctx.case)
    w = ctx.case.week_idx
    ph = params_hash("check_store_performance", p.model_dump())
    rows = ctx.con.execute(
        "SELECT w.sales / f.fcst, w.oos_share FROM frn_weekly w JOIN frn_forecast_versions f "
        "ON f.store_id = w.store_id AND f.product_id = w.product_id AND f.target_week = w.week_idx AND f.lag = 1 "
        "AND f.method = 'mean_last_4_weeks' WHERE w.store_id = ? AND w.week_idx = ? AND w.week_idx <= ? "
        "AND w.product_id <> ? AND f.fcst >= ?",
        [store, w, ctx.case.cutoff_week, prod, ctx.settings.exceptions.min_forecast_volume],
    ).fetchall()
    t = "check_store_performance"
    loc = f"store_{store}:other_products"
    n = len(rows)
    out = [
        _ev(
            ctx,
            t,
            ph,
            "store_series_count",
            float(n),
            w,
            w,
            role="context",
            location=loc,
            aggregation="count",
        )
    ]
    if n == 0:
        return out
    r = np.array([x[0] for x in rows])
    thr = ctx.settings.exceptions.move_threshold
    same = (r <= 1 - thr) if ctx.case.direction == "down" else (r >= 1 + thr)
    out += [
        _ev(
            ctx,
            t,
            ph,
            "store_share_same_direction",
            float(same.mean()),
            w,
            w,
            role="context",
            location=loc,
            aggregation="share of products",
        ),
        _ev(
            ctx,
            t,
            ph,
            "store_median_ratio",
            float(np.median(r)),
            w,
            w,
            role="context",
            location=loc,
            aggregation="median",
        ),
        _ev(
            ctx,
            t,
            ph,
            "store_oos_share",
            float(np.mean([x[1] for x in rows])),
            w,
            w,
            role="context",
            location=loc,
            aggregation="mean over products",
        ),
    ]
    return out


def frn_check_category_performance(ctx: ToolContext, p: NoParams) -> list[EvidenceRecord]:
    """Related products (same store, same third-level category). Related movement only: never confirmed
    substitution or cannibalization."""
    store, prod = _ids(ctx.case)
    w = ctx.case.week_idx
    ph = params_hash("check_category_performance", p.model_dump())
    rows = ctx.con.execute(
        "SELECT w.sales / f.fcst FROM frn_weekly w JOIN frn_forecast_versions f ON f.store_id = w.store_id "
        "AND f.product_id = w.product_id AND f.target_week = w.week_idx AND f.lag = 1 AND f.method = 'mean_last_4_weeks' "
        "JOIN frn_series s ON s.store_id = w.store_id AND s.product_id = w.product_id "
        "WHERE w.store_id = ? AND w.week_idx = ? AND w.week_idx <= ? AND w.product_id <> ? AND f.fcst >= ? "
        "AND s.third_category_id = (SELECT third_category_id FROM frn_series WHERE store_id = ? AND product_id = ?)",
        [store, w, ctx.case.cutoff_week, prod, ctx.settings.exceptions.min_forecast_volume, store, prod],
    ).fetchall()
    t = "check_category_performance"
    loc = f"store_{store}:category_{ctx.case.category}"
    note = "related movement only; not confirmed substitution or cannibalization"
    out = [
        _ev(
            ctx,
            t,
            ph,
            "category_series_count",
            float(len(rows)),
            w,
            w,
            role="context",
            location=loc,
            aggregation="count",
            note=note,
        )
    ]
    if not rows:
        return out
    r = np.array([x[0] for x in rows])
    thr = ctx.settings.exceptions.move_threshold
    opp = (r >= 1 + thr) if ctx.case.direction == "down" else (r <= 1 - thr)
    out += [
        _ev(
            ctx,
            t,
            ph,
            "category_median_ratio",
            float(np.median(r)),
            w,
            w,
            role="context",
            location=loc,
            aggregation="median",
            note=note,
        ),
        _ev(
            ctx,
            t,
            ph,
            "category_share_opposite_direction",
            float(opp.mean()),
            w,
            w,
            role="context",
            location=loc,
            aggregation="share of products",
            note=note,
        ),
    ]
    return out


def frn_check_promotion_history(ctx: ToolContext, p: WindowParams) -> list[EvidenceRecord]:
    """Recorded activity flag and valid discount depth, kept apart; anomalous discounts and field disagreements are
    reported, never used. No future promotion plan is inferred."""
    store, prod = _ids(ctx.case)
    w = ctx.case.week_idx
    ph = params_hash("check_promotion_history", p.model_dump())
    rows = {r["week_idx"]: r for r in _frn_weeks(ctx, store, prod, w - p.weeks_back - 4, w)}
    t = "check_promotion_history"
    out = []
    for k in range(max(0, w - p.weeks_back + 1), w + 1):
        if k not in rows:
            continue
        d = rows[k]["mean_discount_depth"]
        out.append(
            _ev(
                ctx,
                t,
                ph,
                "discount_depth_mean",
                None if d is None else float(d),
                k,
                k,
                aggregation="mean over valid-discount days",
                note=None if d is not None else "no valid discount values this week",
            )
        )
        out.append(
            _ev(
                ctx,
                t,
                ph,
                "activity_share",
                float(rows[k]["activity_share"]),
                k,
                k,
                aggregation="share of days",
            )
        )
    bd = _mean([rows[k]["mean_discount_depth"] for k in range(w - 4, w) if k in rows])
    ba = _mean([rows[k]["activity_share"] for k in range(w - 4, w) if k in rows])
    dw = rows[w]["mean_discount_depth"]
    out.append(
        _ev(
            ctx,
            t,
            ph,
            "discount_depth_change",
            None if bd is None or dw is None else float(dw) - bd,
            w - 4,
            w,
            aggregation="week - 4-week baseline",
        )
    )
    out.append(
        _ev(
            ctx,
            t,
            ph,
            "activity_share_change",
            None if ba is None else float(rows[w]["activity_share"]) - ba,
            w - 4,
            w,
            aggregation="week - 4-week baseline",
        )
    )
    out.append(
        _ev(
            ctx,
            t,
            ph,
            "anomalous_discount_days",
            float(rows[w]["anomalous_discount_days"]),
            w,
            w,
            aggregation="days in week",
            note="discount = 0.0 or > 1.0 (excluded from depth)",
        )
    )
    out.append(
        _ev(
            ctx,
            t,
            ph,
            "promo_field_disagreement_days",
            float(rows[w]["disagreement_days"]),
            w,
            w,
            aggregation="days in week",
            note="discounted without activity flag, or activity flag without discount",
        )
    )
    return out


def frn_check_calendar_effects(ctx: ToolContext, p: NoParams) -> list[EvidenceRecord]:
    """Holiday-flag days in the week vs the 4 prior weeks. No annual seasonality can be judged from 90 days."""
    store, prod = _ids(ctx.case)
    w = ctx.case.week_idx
    ph = params_hash("check_calendar_effects", p.model_dump())
    rows = {r["week_idx"]: r for r in _frn_weeks(ctx, store, prod, w - 4, w)}
    t = "check_calendar_effects"
    note = (
        "holiday_flag covers weekends and public holidays; 90 days of history cannot show annual seasonality"
    )
    out = [
        _ev(
            ctx,
            t,
            ph,
            "holiday_days",
            float(rows[w]["holiday_days"]),
            w,
            w,
            aggregation="days in week",
            note=note,
        )
    ]
    base = [rows[k]["holiday_days"] for k in range(w - 4, w) if k in rows]
    out.append(
        _ev(
            ctx,
            t,
            ph,
            "holiday_days_baseline",
            float(np.mean(base)) if len(base) == 4 else None,
            w - 4,
            w - 1,
            aggregation="mean of 4 weeks",
            note=note,
        )
    )
    return out


def frn_compare_alternative_actions(
    ctx: ToolContext, p: AlternativesParams | PlannerAlternativesParams
) -> list[EvidenceRecord]:
    """Deterministic alternatives for the next week (no outcomes): A retain the latest forecast, B the previous
    version for the same target, C the last-week baseline, D a planner-specified hypothetical (planner mode only)."""
    store, prod = _ids(ctx.case)
    w = ctx.case.week_idx
    target = w + 1
    ph = params_hash("compare_alternative_actions", p.model_dump())
    t = "compare_alternative_actions"
    if _week_dates(ctx, target) is None:
        raise ToolError("no next week in the data for scenario comparison")
    a = _frn_fcst(ctx, store, prod, target, 1)
    b = _frn_fcst(ctx, store, prod, target, 2)
    c = _frn_fcst(ctx, store, prod, target, 1, method="last_week")
    out = []
    for label, v in (
        ("A retain latest forecast", a),
        ("B previous version, same target", b),
        ("C last-week baseline", c),
    ):
        out.append(
            _ev(
                ctx,
                t,
                ph,
                "scenario_forecast",
                v,
                target,
                target,
                origin_w=w,
                target_w=target,
                aggregation="weekly total",
                table="frn_forecast_versions",
                note=f"{label}; SIMULATED DECISION, no outcome information",
                scenario=label[0],
            )
        )
        if label[0] != "A":
            out.append(
                _ev(
                    ctx,
                    t,
                    ph,
                    "scenario_difference_vs_retain",
                    None if v is None or a is None else v - a,
                    target,
                    target,
                    origin_w=w,
                    target_w=target,
                    aggregation="alternative - retained",
                    table="frn_forecast_versions",
                    note=label,
                    scenario=label[0],
                )
            )
    adj = getattr(p, "planner_adjustment_pct", None)
    if adj is not None and a is not None:
        out.append(
            _ev(
                ctx,
                t,
                ph,
                "scenario_forecast",
                a * (1 + adj),
                target,
                target,
                origin_w=w,
                target_w=target,
                aggregation="weekly total",
                table="frn_forecast_versions",
                note="D planner-specified hypothetical adjustment; not a recommendation; SIMULATED",
                scenario="D",
            )
        )
    return out


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    params: type[CaseBound]
    fn: Callable[[ToolContext, Any], list[EvidenceRecord]]


FRN_TOOLS: dict[str, ToolSpec] = {
    t.name: t
    for t in (
        ToolSpec(
            "get_sales_history",
            "Weekly sales, the 4-week baseline, ratios and the first decline week.",
            WindowParams,
            frn_get_sales_history,
        ),
        ToolSpec(
            "get_forecast_history",
            "Latest-eligible forecasts vs observed sales, 4-week bias, the series' noise band.",
            WindowParams,
            frn_get_forecast_history,
        ),
        ToolSpec(
            "compare_forecast_versions",
            "Previous vs latest forecast for the same target week.",
            VersionParams,
            frn_compare_forecast_versions,
        ),
        ToolSpec(
            "check_availability",
            "Recorded trading-hour availability, stockout shape, recurrence, drop timing.",
            WindowParams,
            frn_check_availability,
        ),
        ToolSpec(
            "compare_peer_stores",
            "Same product at eligible same-city stores (focal excluded).",
            NoParams,
            frn_compare_peer_stores,
        ),
        ToolSpec(
            "check_store_performance",
            "Whether other products in the store moved the same way.",
            NoParams,
            frn_check_store_performance,
        ),
        ToolSpec(
            "check_category_performance",
            "Related products in the same store and category (not substitution).",
            NoParams,
            frn_check_category_performance,
        ),
        ToolSpec(
            "check_promotion_history",
            "Recorded activity flag and valid discount depth; anomalies and disagreements.",
            WindowParams,
            frn_check_promotion_history,
        ),
        ToolSpec(
            "check_calendar_effects",
            "Holiday-flag days vs the prior 4 weeks (no annual seasonality).",
            NoParams,
            frn_check_calendar_effects,
        ),
        ToolSpec(
            "compare_alternative_actions",
            "Deterministic next-week alternatives (retain, previous version, "
            "last-week baseline). No outcomes.",
            AlternativesParams,
            frn_compare_alternative_actions,
        ),
    )
}


def tool_schema(spec: ToolSpec) -> dict[str, Any]:
    """Anthropic tool definition (strict) generated from the parameter model."""
    schema = spec.params.model_json_schema()
    schema["additionalProperties"] = False
    return {"name": spec.name, "description": spec.description, "input_schema": schema, "strict": True}


VERSIONS_TOOL = "compare_forecast_versions"
VERSION_TARGETS = ("exception_week", "next_week")


def call_tool(
    ctx: ToolContext, spec: ToolSpec, raw: dict[str, Any]
) -> tuple[list[EvidenceRecord], dict[str, Any]]:
    """Validate, authorize and execute one call; returns the records and the parameters to log.

    fix6: `compare_forecast_versions` without a target returns the exception week and the next week. The records (and
    their ids) are those of two separate calls. A week that does not exist in the data is left out, never invented."""
    if spec.name != VERSIONS_TOOL or "target" in raw or not derives_conflict(ctx.settings.ruleset):
        p = spec.params.model_validate(raw)
        authorize(ctx, p)
        return spec.fn(ctx, p), p.model_dump()
    recs: list[EvidenceRecord] = []
    missing: list[ToolError] = []
    for target in VERSION_TARGETS:
        p = spec.params.model_validate({**raw, "target": target})
        authorize(ctx, p)
        try:
            recs += spec.fn(ctx, p)
        except ToolError as e:
            missing.append(e)
    if not recs:
        raise missing[0]
    return recs, dict(raw)


def run_tool(ctx: ToolContext, tools: dict[str, ToolSpec], name: str, raw: dict[str, Any]) -> dict[str, Any]:
    """Validate, authorize, execute and register. Returns a typed result; errors become {'error': ...}."""
    spec = tools.get(name)
    if spec is None:
        return {"status": "error", "error": f"unknown tool {name}"}
    try:
        recs, params = call_tool(ctx, spec, raw)
    except ValidationError as e:
        return {"status": "error", "error": f"invalid arguments: {e.error_count()} errors"}
    except ToolError as e:
        return {"status": "error", "error": str(e)}
    cap = ctx.settings.tools.max_records_per_tool
    truncated = len(recs) > cap
    recs = recs[:cap]
    for r in recs:  # defence in depth: nothing past the cutoff, nothing from another dataset or case
        if r.dataset != ctx.case.dataset or r.case_id != ctx.case.case_id:
            return {"status": "error", "error": "internal: evidence identity mismatch"}
    ctx.registry.add(recs)
    ctx.registry.calls.append({"tool": name, "params": params, "evidence_ids": [r.evidence_id for r in recs]})
    return {"status": "ok", "truncated": truncated, "evidence": [r.model_dump() for r in recs]}
