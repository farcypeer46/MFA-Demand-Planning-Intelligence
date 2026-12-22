"""M5 backend of the investigation tools (demonstration and tool tests; eval plan v2.5 section 15.1).

Same contract as the FRN backend (tools.py): bound to the case, read-only, cutoff-limited, typed evidence. Location =
state (customer region); peers = the other two states (sparse: always flagged). Availability is the ADR-016 suspected
stockout ESTIMATE, never a recorded stockout. Forecast versions are the registered Phase 2 champion development
forecasts, compared only for the same target week. Priority uses the existing $ forecast uncertainty exposure.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from mfa.investigation.evidence import EvidenceRecord, make_evidence
from mfa.investigation.rulesets import band_variant, checks_duration, units_bias
from mfa.investigation.settings import InvestigationSettings
from mfa.investigation.tools import (
    GAP_AGGREGATION,
    AlternativesParams,
    InvestigationCase,
    NoParams,
    ToolContext,
    ToolError,
    ToolSpec,
    VersionParams,
    WindowParams,
    corrected,
    noise_band,
    params_hash,
    revision_measures,
    unit_for,
)

EST = "ESTIMATE: suspected-stockout store-days inferred from zero runs (ADR-016); not a recorded stockout"


def m5_open(s: InvestigationSettings, db: Path | None = None) -> duckdb.DuckDBPyConnection:
    path = db or s.path(s.m5.database)
    con = duckdb.connect(str(path), read_only=True)
    try:
        ds = con.execute("SELECT value FROM m5_meta WHERE key = 'dataset'").fetchone()
    except duckdb.Error:  # no meta table: not this context's database
        ds = None
    if not ds or ds[0] != "M5":
        con.close()
        raise ToolError(f"{path} is not the M5 investigation database")
    return con


def _ids(c: InvestigationCase) -> tuple[str, str]:
    return c.product, c.location.removeprefix("state_")


def _dates(ctx: ToolContext, w: int) -> tuple[str, str] | None:
    key = f"m5dates_{w}"
    if key not in ctx.cache:
        r = ctx.con.execute(
            "SELECT min(week_start), min(week_end) FROM m5_weekly WHERE week_idx = ?", [w]
        ).fetchone()
        ctx.cache[key] = None if r is None or r[0] is None else (str(r[0]), str(r[1]))
    out: tuple[str, str] | None = ctx.cache[key]
    return out


def _weeks(
    ctx: ToolContext, state: str, w0: int, w1: int, item: str | None = None
) -> dict[int, dict[str, Any]]:
    w1 = min(w1, ctx.case.cutoff_week)
    cols = (
        "week_idx, units, price, stores_listed, price_cut_observed, mean_discount_depth, npi, event_days, "
        "est_stockout_store_days, est_oos_share"
    )
    rows = ctx.con.execute(
        f"SELECT {cols} FROM m5_weekly WHERE item_id = ? AND state_id = ? AND week_idx BETWEEN ? AND ? "
        "AND week_idx <= ? ORDER BY week_idx",
        [item or ctx.case.product, state, max(1, w0), w1, ctx.case.cutoff_week],
    ).fetchall()
    names = [c.strip() for c in cols.split(",")]
    return {int(r[0]): dict(zip(names, r, strict=True)) for r in rows}


def _fc(ctx: ToolContext, state: str, target: int, lag: int, col: str = "fcst") -> float | None:
    if target - lag > ctx.case.cutoff_week:
        return None
    if col not in ("fcst", "fcst_p10", "fcst_p90", "snaive", "planned_price"):
        raise ToolError("unknown forecast column")
    r = ctx.con.execute(
        f"SELECT {col} FROM m5_forecast_versions WHERE item_id = ? AND state_id = ? AND target_week = ? AND lag = ? "
        "AND origin_week <= ?",
        [ctx.case.product, state, target, lag, ctx.case.cutoff_week],
    ).fetchone()
    return None if r is None or r[0] is None or not np.isfinite(r[0]) else float(r[0])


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
    table: str = "m5_weekly",
    scenario: str | None = None,
) -> EvidenceRecord:
    c = ctx.case
    d0, d1 = _dates(ctx, w0), _dates(ctx, w1)
    if d0 is None or d1 is None:
        raise ToolError(f"week {w0}-{w1} not in the data")
    od = _dates(ctx, origin_w) if origin_w is not None else None
    td = _dates(ctx, target_w) if target_w is not None else None
    if target_w is not None and td is None:  # target after the development cutoff: dates by arithmetic
        base = pd.Timestamp(d1[0]) + pd.Timedelta(weeks=target_w - w1)
        td = (str(base.date()), str((base + pd.Timedelta(days=6)).date()))
    if value is not None and not np.isfinite(value):
        value, note = None, (note or "not computable (zero or missing denominator)")
    return make_evidence(
        dataset="M5",
        case_id=c.case_id,
        tool=tool,
        role=role,
        product=c.product,
        location=location or c.location,
        period_start=d0[0],
        period_end=d1[1],
        metric=metric,
        value=value,
        unit=unit_for(metric, "M5"),
        aggregation=aggregation,
        lineage=f"{ctx.lineage_db}:{table}",
        params_hash=ph,
        origin=None if od is None else od[1],
        target_period=None if td is None else f"{td[0]}..{td[1]}",
        note=note,
        scenario=scenario if corrected(ctx) else None,
    )


def m5_get_sales_history(ctx: ToolContext, p: WindowParams) -> list[EvidenceRecord]:
    _, st = _ids(ctx.case)
    w = ctx.case.week_idx
    ph = params_hash("get_sales_history", p.model_dump())
    by = _weeks(ctx, st, w - p.weeks_back - 4, w)
    t = "get_sales_history"
    out = [
        _ev(ctx, t, ph, "weekly_sales", float(by[k]["units"]), k, k)
        for k in range(w - p.weeks_back + 1, w + 1)
        if k in by
    ]
    base = [by[k]["units"] for k in range(w - 4, w) if k in by]
    out.append(
        _ev(
            ctx,
            t,
            ph,
            "baseline_weeks_available",
            float(len(base)),
            w - 4,
            w - 1,
            aggregation="count of weeks",
        )
    )
    if len(base) == 4:
        b = float(np.mean(base))
        out.append(_ev(ctx, t, ph, "baseline_weekly_sales", b, w - 4, w - 1, aggregation="mean of 4 weeks"))
        out.append(
            _ev(
                ctx,
                t,
                ph,
                "sales_ratio_to_baseline",
                by[w]["units"] / b if b > 0 else None,
                w,
                w,
                aggregation="ratio",
            )
        )
    first = None
    for k in range(w - 3, w + 1):
        bb = [by[j]["units"] for j in range(k - 4, k) if j in by]
        if (
            len(bb) == 4
            and np.mean(bb) > 0
            and k in by
            and by[k]["units"] / np.mean(bb) <= ctx.settings.exceptions.decline_ratio
        ):
            first = k
            break
    out.append(
        _ev(
            ctx,
            t,
            ph,
            "first_decline_week",
            None if first is None else float(first),
            w - 3,
            w,
            aggregation="first week in window",
            note=None if first else "no week fell to <= 0.70 of its baseline",
        )
    )
    return out


def m5_forecast_errors(ctx: ToolContext) -> dict[int, tuple[float, float, float]]:
    """Week -> (actual, lag-1 forecast, (A - F) / F) for weeks w-30..w, read up to the case cutoff only. NaN when F = 0."""
    _, st = _ids(ctx.case)
    w = ctx.case.week_idx
    by = _weeks(ctx, st, w - 52, w)
    errs: dict[int, tuple[float, float, float]] = {}
    for k in range(w - 30, w + 1):
        f = _fc(ctx, st, k, 1)
        if f is None or k not in by:
            continue
        a = float(by[k]["units"])
        errs[k] = (a, f, (a - f) / f if f > 0 else float("nan"))
    return errs


def m5_get_forecast_history(ctx: ToolContext, p: WindowParams) -> list[EvidenceRecord]:
    _, st = _ids(ctx.case)
    w = ctx.case.week_idx
    ph = params_hash("get_forecast_history", p.model_dump())
    t = "get_forecast_history"
    errs = m5_forecast_errors(ctx)
    out: list[EvidenceRecord] = []
    for k in range(w - p.weeks_back + 1, w + 1):
        if k in errs:
            a, f, pe = errs[k]
            kw: dict[str, Any] = {"origin_w": k - 1, "target_w": k, "table": "m5_forecast_versions"}
            out += [
                _ev(ctx, t, ph, "forecast_lag1", f, k, k, aggregation="weekly total", **kw),
                _ev(ctx, t, ph, "forecast_error", a - f, k, k, aggregation="actual - forecast", **kw),
                _ev(ctx, t, ph, "forecast_pct_error", pe, k, k, aggregation="ratio", **kw),
            ]
    win = [k for k in range(w - 3, w + 1) if k in errs]
    if len(win) == 4:
        sa, sf = sum(errs[k][0] for k in win), sum(errs[k][1] for k in win)
        out.append(
            _ev(
                ctx,
                t,
                ph,
                "forecast_bias_4wk",
                (sf - sa) / sa if sa > 0 else None,
                w - 3,
                w,
                aggregation="sum(F - A) / sum(A)",
                table="m5_forecast_versions",
            )
        )
        if units_bias(ctx.settings.ruleset):  # fix7 (R9): the same bias in units, next to the ratio
            out.append(
                _ev(
                    ctx,
                    t,
                    ph,
                    "forecast_bias_4wk_units",
                    sf - sa,
                    w - 3,
                    w,
                    aggregation="sum(F - A), 4 weeks",
                    table="m5_forecast_versions",
                )
            )
    signed = [e[2] for k, e in errs.items() if k < w and np.isfinite(e[2])]
    q = ctx.settings.exceptions.noise_band_quantile
    need = ctx.settings.exceptions.min_prior_errors
    variant = band_variant(ctx.settings.ruleset, "M5")
    band, n = noise_band(signed, q, need, ctx.case.direction if variant == "B2" else None)
    agg = f"q{int(q * 100)} of prior lag-1 absolute % errors"
    if variant == "B2":
        agg += f" in the case direction ({ctx.case.direction})"
    out.append(
        _ev(
            ctx,
            t,
            ph,
            "noise_band_abs_pct_error",
            band,
            min(errs) if errs else w,
            w - 1,
            aggregation=agg,
            table="m5_forecast_versions",
            note=None if band is not None else f"only {n} prior errors",
        )
    )
    # existing $ exposure at the investigation origin (handbook: (P90 - P10) x planned price, h1-4)
    lo = [_fc(ctx, st, w + h, h, "fcst_p10") for h in range(1, 5)]
    hi = [_fc(ctx, st, w + h, h, "fcst_p90") for h in range(1, 5)]
    pr = [_fc(ctx, st, w + h, h, "planned_price") for h in range(1, 5)]
    width: float | None = None
    expo: float | None = None
    lo_v = [v for v in lo if v is not None]
    hi_v = [v for v in hi if v is not None]
    pr_v = [v for v in pr if v is not None]
    if len(lo_v) == len(hi_v) == len(pr_v) == 4:
        width = float(sum(b - a for a, b in zip(lo_v, hi_v, strict=True)))
        expo = float(sum((b - a) * c for a, b, c in zip(lo_v, hi_v, pr_v, strict=True)))
        note = "exposure, not lost revenue; sum of marginal intervals is not an interval for the total"
    else:
        note = "P10/P90 or planned price unavailable for h1-4 (targets after the development cutoff are not copied)"
    out.append(
        _ev(
            ctx,
            t,
            ph,
            "forecast_interval_width",
            width,
            w,
            w,
            origin_w=w,
            aggregation="sum h1-4 of P90 - P10",
            table="m5_forecast_versions",
            note=note,
        )
    )
    out.append(
        _ev(
            ctx,
            t,
            ph,
            "uncertainty_exposure_usd",
            expo,
            w,
            w,
            origin_w=w,
            aggregation="sum h1-4 of (P90 - P10) x planned price",
            table="m5_forecast_versions",
            note=note,
        )
    )
    return out


def m5_compare_forecast_versions(ctx: ToolContext, p: VersionParams) -> list[EvidenceRecord]:
    _, st = _ids(ctx.case)
    w = ctx.case.week_idx
    ph = params_hash("compare_forecast_versions", p.model_dump())
    target = w if p.target == "exception_week" else w + 1
    t = "compare_forecast_versions"
    f2, f1 = _fc(ctx, st, target, 2), _fc(ctx, st, target, 1)
    kw: dict[str, Any] = {"target_w": target, "table": "m5_forecast_versions"}
    anchor = min(target, ctx.case.cutoff_week)
    out = [
        _ev(
            ctx,
            t,
            ph,
            "forecast_lag2",
            f2,
            anchor,
            anchor,
            origin_w=target - 2,
            aggregation="weekly total",
            **kw,
        ),
        _ev(
            ctx,
            t,
            ph,
            "forecast_lag1",
            f1,
            anchor,
            anchor,
            origin_w=target - 1,
            aggregation="weekly total",
            **kw,
        ),
        _ev(
            ctx,
            t,
            ph,
            "forecast_revision_pct",
            (f1 - f2) / f2 if f1 is not None and f2 else None,
            anchor,
            anchor,
            origin_w=target - 1,
            aggregation="(lag1 - lag2) / lag2",
            **kw,
        ),
    ]
    if corrected(ctx):
        focal = _weeks(ctx, st, w, w).get(w)
        d_abs, d_gap = revision_measures(f2, f1, float(focal["units"]) if focal else None)
        for metric, value, agg in (
            ("forecast_revision_abs", d_abs, "lag1 - lag2"),
            ("forecast_revision_gap_change", d_gap, GAP_AGGREGATION),
        ):
            note = None if value is not None else "a forecast version or the reference is missing"
            out.append(
                _ev(
                    ctx,
                    t,
                    ph,
                    metric,
                    value,
                    anchor,
                    anchor,
                    origin_w=target - 1,
                    aggregation=agg,
                    note=note,
                    **kw,
                )
            )
    return out


def m5_check_availability(ctx: ToolContext, p: WindowParams) -> list[EvidenceRecord]:
    _, st = _ids(ctx.case)
    w = ctx.case.week_idx
    ph = params_hash("check_availability", p.model_dump())
    t = "check_availability"
    by = _weeks(ctx, st, w - p.weeks_back - 4, w)
    out = []
    for k in range(w - p.weeks_back + 1, w + 1):
        if k in by:
            out.append(_ev(ctx, t, ph, "oos_share", float(by[k]["est_oos_share"]), k, k, note=EST))
            out.append(
                _ev(
                    ctx,
                    t,
                    ph,
                    "estimated_stockout_store_days",
                    float(by[k]["est_stockout_store_days"]),
                    k,
                    k,
                    aggregation="store-days in week",
                    note=EST,
                )
            )
    base = [by[k]["est_oos_share"] for k in range(w - 4, w) if k in by]
    if len(base) == 4 and w in by:
        b = float(np.mean(base))
        out.append(
            _ev(ctx, t, ph, "oos_share_baseline", b, w - 4, w - 1, aggregation="mean of 4 weeks", note=EST)
        )
        out.append(
            _ev(
                ctx,
                t,
                ph,
                "oos_share_change",
                float(by[w]["est_oos_share"]) - b,
                w - 4,
                w,
                aggregation="week - baseline",
                note=EST,
            )
        )
    first = None
    for k in range(w - 3, w + 1):
        bb = [by[j]["est_oos_share"] for j in range(k - 4, k) if j in by]
        if (
            len(bb) == 4
            and k in by
            and by[k]["est_oos_share"] - np.mean(bb) >= ctx.settings.exceptions.availability_delta
        ):
            first = k
            break
    out.append(
        _ev(
            ctx,
            t,
            ph,
            "first_availability_drop_week",
            None if first is None else float(first),
            w - 3,
            w,
            aggregation="first week in window",
            note=EST if first else "estimated availability did not drop by >= 15 points",
        )
    )
    return out


def _observed(row: dict[str, Any]) -> bool:
    """The item was on sale in that state-week: listed in a store, with a price and a recorded quantity."""
    values = (row["units"], row["price"])
    return bool(row["stores_listed"]) and all(v is not None and np.isfinite(v) for v in values)


def m5_compare_peer_stores(ctx: ToolContext, p: NoParams) -> list[EvidenceRecord]:
    """The same item in the other two states (the only peers M5 has): always a sparse comparison.

    fix3 (M5 peer amendment): a region counts only if the item is listed and priced there in the same week, and two
    regions are enough for limited evidence. Earlier rulesets keep the registered minimum of three, never met here."""
    regional = checks_duration(ctx.settings.ruleset)
    need = ctx.settings.m5.peer_min_regions if regional else ctx.settings.exceptions.peer_min
    _, st = _ids(ctx.case)
    w = ctx.case.week_idx
    ph = params_hash("compare_peer_stores", p.model_dump())
    t = "compare_peer_stores"
    loc = f"peer_regions:{ctx.case.product}"
    states = [
        r[0]
        for r in ctx.con.execute(
            "SELECT DISTINCT state_id FROM m5_weekly WHERE item_id = ? AND state_id <> ? ORDER BY 1",
            [ctx.case.product, st],
        ).fetchall()
    ]
    ratios = []
    for s2 in states:
        a = _weeks(ctx, s2, w, w).get(w)
        f = _fc(ctx, s2, w, 1)
        if regional and a is not None and not _observed(a):
            continue  # a missing observation is not a region without movement
        if a is not None and f is not None and f >= ctx.settings.exceptions.min_forecast_volume:
            ratios.append(float(a["units"]) / f)
    n = len(ratios)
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
            note="other states, same item and week, listed and priced, lag-1 forecast >= 2 units; at most 2 exist"
            if regional
            else "other states, same item, lag-1 forecast >= 2 units; M5 has at most 2 peer regions",
        )
    ]
    if n < need:
        note = (
            f"peer comparison not available ({n} of 2 regions eligible)"
            if regional
            else f"insufficient peers ({n} < {need}); M5 has 3 states only"
        )
        for m in ("peer_median_ratio", "peer_share_same_direction"):
            out.append(
                _ev(ctx, t, ph, m, None, w, w, role="comparison", location=loc, aggregation="n/a", note=note)
            )
        return out
    thr = ctx.settings.exceptions.move_threshold
    arr = np.array(ratios)
    same = (arr <= 1 - thr) if ctx.case.direction == "down" else (arr >= 1 + thr)
    out += [
        _ev(
            ctx,
            t,
            ph,
            "peer_median_ratio",
            float(np.median(arr)),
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
            "peer_share_same_direction",
            float(same.mean()),
            w,
            w,
            role="comparison",
            location=loc,
            aggregation="share of peers",
        ),
    ]
    if regional:
        band = ctx.settings.exceptions.localized_peer_band
        held = (arr > 1 - band) if ctx.case.direction == "down" else (arr < 1 + band)
        out.append(
            _ev(
                ctx,
                t,
                ph,
                "peer_share_held",
                float(held.mean()),
                w,
                w,
                role="comparison",
                location=loc,
                aggregation="share of peers",
            )
        )
    return out


def m5_check_promotion_history(ctx: ToolContext, p: WindowParams) -> list[EvidenceRecord]:
    """Origin-safe observed price cuts (`price_cut_observed`), never the hindsight promotion proxy."""
    _, st = _ids(ctx.case)
    w = ctx.case.week_idx
    ph = params_hash("check_promotion_history", p.model_dump())
    t = "check_promotion_history"
    by = _weeks(ctx, st, w - p.weeks_back - 4, w)
    out = []
    for k in range(w - p.weeks_back + 1, w + 1):
        if k in by:
            d = by[k]["mean_discount_depth"]
            out.append(
                _ev(
                    ctx,
                    t,
                    ph,
                    "discount_depth_mean",
                    None if d is None or not np.isfinite(d) else float(d),
                    k,
                    k,
                    aggregation="mean depth over cutting stores",
                    note="observed price cut vs prior 8-week max price; known at week end",
                )
            )
    win = [k for k in range(w - p.weeks_back + 1, w + 1) if k in by]
    out.append(
        _ev(
            ctx,
            t,
            ph,
            "price_cut_weeks",
            float(sum(bool(by[k]["price_cut_observed"]) for k in win)),
            win[0],
            w,
            aggregation=f"weeks with an observed price cut, of {len(win)}",
        )
    )
    bd = [float(by[k]["mean_discount_depth"] or 0.0) for k in range(w - 4, w) if k in by]
    dw = float(by[w]["mean_discount_depth"] or 0.0) if w in by else None
    out.append(
        _ev(
            ctx,
            t,
            ph,
            "discount_depth_change",
            None if dw is None or len(bd) < 4 else dw - float(np.mean(bd)),
            w - 4,
            w,
            aggregation="week - 4-week baseline (no cut = 0)",
        )
    )
    return out


def m5_check_calendar_effects(ctx: ToolContext, p: NoParams) -> list[EvidenceRecord]:
    _, st = _ids(ctx.case)
    w = ctx.case.week_idx
    ph = params_hash("check_calendar_effects", p.model_dump())
    by = _weeks(ctx, st, w, w)
    return [
        _ev(
            ctx,
            "check_calendar_effects",
            ph,
            "event_days",
            float(by[w]["event_days"]),
            w,
            w,
            aggregation="days in week",
            note="M5 calendar events (sporting, cultural, national, religious)",
        )
    ]


def m5_compare_alternative_actions(ctx: ToolContext, p: AlternativesParams) -> list[EvidenceRecord]:
    """A retain the latest champion forecast, B the previous version, C seasonal naive; next week, no outcomes."""
    _, st = _ids(ctx.case)
    w = ctx.case.week_idx
    target = w + 1
    ph = params_hash("compare_alternative_actions", p.model_dump())
    t = "compare_alternative_actions"
    a, b, c = _fc(ctx, st, target, 1), _fc(ctx, st, target, 2), _fc(ctx, st, target, 1, "snaive")
    out = []
    kw: dict[str, Any] = {"origin_w": w, "target_w": target, "table": "m5_forecast_versions"}
    for label, v in (
        ("A retain latest champion forecast", a),
        ("B previous version, same target", b),
        ("C seasonal naive baseline", c),
    ):
        out.append(
            _ev(
                ctx,
                t,
                ph,
                "scenario_forecast",
                v,
                w,
                w,
                aggregation="weekly total",
                note=f"{label}; SIMULATED DECISION, no outcome information",
                scenario=label[0],
                **kw,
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
                    w,
                    w,
                    aggregation="alternative - retained",
                    note=label,
                    scenario=label[0],
                    **kw,
                )
            )
    return out


M5_TOOLS: dict[str, ToolSpec] = {
    t.name: t
    for t in (
        ToolSpec(
            "get_sales_history",
            "Weekly units, the 4-week baseline, ratio and first decline week (M5).",
            WindowParams,
            m5_get_sales_history,
        ),
        ToolSpec(
            "get_forecast_history",
            "Champion lag-1 forecasts vs units, bias, noise band and $ exposure (M5).",
            WindowParams,
            m5_get_forecast_history,
        ),
        ToolSpec(
            "compare_forecast_versions",
            "Previous vs latest champion forecast for the same target week (M5).",
            VersionParams,
            m5_compare_forecast_versions,
        ),
        ToolSpec(
            "check_availability",
            "Suspected-stockout ESTIMATE (ADR-016), never a recorded stockout (M5).",
            WindowParams,
            m5_check_availability,
        ),
        ToolSpec(
            "compare_peer_stores",
            "The same item in the other two states (sparse) (M5).",
            NoParams,
            m5_compare_peer_stores,
        ),
        ToolSpec(
            "check_promotion_history",
            "Origin-safe observed price cuts and depth (M5).",
            WindowParams,
            m5_check_promotion_history,
        ),
        ToolSpec(
            "check_calendar_effects",
            "M5 calendar event days in the week.",
            NoParams,
            m5_check_calendar_effects,
        ),
        ToolSpec(
            "compare_alternative_actions",
            "Retain / previous version / seasonal naive for next week (M5).",
            AlternativesParams,
            m5_compare_alternative_actions,
        ),
    )
}


def m5_screen(
    con: duckdb.DuckDBPyConnection, s: InvestigationSettings, weeks: tuple[int, int]
) -> pd.DataFrame:
    """Every series-week in `weeks` with the registered exception flags (E1, E2, E4, E5, E9, E12), before the E1/E2 filter.
    Reads nothing after `weeks[1]`. Used by `detect_m5` and by the fix7 card-week re-check (ADR-045, R3)."""
    c = s.exceptions
    w = con.execute(
        "SELECT item_id, dept_id, state_id, week_idx, week_start, week_end, units, price, npi, "
        "price_cut_observed, est_oos_share FROM m5_weekly WHERE week_idx BETWEEN ? AND ?",
        [weeks[0] - 8, weeks[1]],
    ).df()
    f = con.execute(
        "SELECT item_id, state_id, target_week AS week_idx, lag, fcst, fcst_p10, fcst_p90, planned_price "
        "FROM m5_forecast_versions"
    ).df()
    f1 = f[f.lag == 1][["item_id", "state_id", "week_idx", "fcst"]].rename(columns={"fcst": "f1"})
    d = w.merge(f1, on=["item_id", "state_id", "week_idx"], how="left").sort_values(
        ["item_id", "state_id", "week_idx"]
    )
    g = d.groupby(["item_id", "state_id"], sort=False)
    d["oos_base"] = g["est_oos_share"].transform(lambda x: x.shift(1).rolling(4).mean())
    d["cut_prior"] = g["price_cut_observed"].transform(lambda x: x.shift(1).rolling(4).max())
    d["sign"] = np.sign(d["units"] - d["f1"])
    d["same4"] = g["sign"].transform(
        lambda x: x.rolling(4).apply(lambda v: float(abs(v.sum()) == 4), raw=True)
    )
    d["sa4"] = g["units"].transform(lambda x: x.rolling(4).sum())
    d["sf4"] = g["f1"].transform(lambda x: x.rolling(4).sum())
    d = d[(d.week_idx >= weeks[0]) & (d.week_idx <= weeks[1])].copy()
    ok = d["f1"] >= c.min_forecast_volume
    d["E1"] = ok & (d.units <= c.decline_ratio * d.f1)
    d["E2"] = ok & (d.units >= c.increase_ratio * d.f1)
    d["E4"] = ok & (d.same4 == 1) & ((d.sf4 - d.sa4).abs() / d.sa4.where(d.sa4 > 0) >= c.bias_threshold)
    d["E5"] = (d.est_oos_share - d.oos_base) >= c.availability_delta
    d["E9"] = (d.E1 | d.E2) & d.price_cut_observed.astype(bool) & (d.cut_prior == 0)
    d["E12"] = (~ok) | d.npi.astype(bool)
    return d


def detect_m5(
    con: duckdb.DuckDBPyConnection, s: InvestigationSettings, weeks: tuple[int, int] = (232, 263)
) -> pd.DataFrame:
    """M5 demonstration screen: E1/E2 on the champion lag-1 forecast (>= 2 units), with E4, E5 (ESTIMATE), E9 and
    E12 context; ranked by the existing $ exposure at the case's origin. Never combined with FRN rankings."""
    d = m5_screen(con, s, weeks)
    d = d[d.E1 | d.E2].copy()
    f = con.execute(
        "SELECT item_id, state_id, target_week AS week_idx, lag, fcst, fcst_p10, fcst_p90, planned_price "
        "FROM m5_forecast_versions"
    ).df()
    # existing $ exposure at origin = week w, h1-4
    e = f[f.lag.between(1, 4)].copy()
    e["origin"] = e.week_idx - e.lag
    e["exp"] = (e.fcst_p90 - e.fcst_p10) * e.planned_price
    ex = e.groupby(["item_id", "state_id", "origin"], as_index=False).agg(
        exposure_usd=("exp", "sum"), n=("exp", "size")
    )
    ex = ex[ex.n == 4].rename(columns={"origin": "week_idx"}).drop(columns="n")
    d = d.merge(ex, on=["item_id", "state_id", "week_idx"], how="left")
    d["tiebreak"] = (d.units - d.f1).abs() * d.price
    d["direction"] = np.where(d.units < d.f1, "down", "up")
    codes = ["E1", "E2", "E4", "E5", "E9", "E12"]
    d["codes"] = d[codes].apply(lambda r: ",".join(k for k in codes if r[k]), axis=1)
    d["primary_stratum"] = np.select(
        [d.E12, d.E5, d.E9, d.E4],
        ["insufficient", "availability_decline", "promotion", "persistent_or_emerging"],
        "other_deviation",
    )
    d = d.sort_values(["exposure_usd", "tiebreak"], ascending=False, na_position="last").reset_index(
        drop=True
    )
    d["priority_rank"] = np.arange(1, len(d) + 1)
    d["case_id"] = [f"M5-{i}-{st}-W{wk}" for i, st, wk in zip(d.item_id, d.state_id, d.week_idx, strict=True)]
    d["dataset"] = "M5"
    return d


def m5_case(row: pd.Series) -> InvestigationCase:
    return InvestigationCase(
        case_id=str(row["case_id"]),
        dataset="M5",
        product=str(row["item_id"]),
        location=f"state_{row['state_id']}",
        region="US_states",
        category=str(row["dept_id"]),
        week_idx=int(row["week_idx"]),
        cutoff_week=int(row["week_idx"]),
        period_start=str(row["week_start"]),
        period_end=str(row["week_end"]),
        investigation_date=str(row["week_end"]),
        direction=str(row["direction"]),
        exception_codes=[k for k in str(row["codes"]).split(",") if k],
        primary_stratum=str(row["primary_stratum"]),
        priority_score=float(row["exposure_usd"]) if pd.notna(row["exposure_usd"]) else 0.0,
    )
