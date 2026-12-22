"""Deterministic analytical tools. Every number the Copilot shows is computed or read here, never by the model.

Each tool takes a typed ``ToolInput`` (already validated against the loaded data by ``copilot.resolve``), reads only
the loaded export through ``DataContext``, and returns a ``ToolResult`` with findings (value, unit, period, scope,
source, evidence id), a deterministic summary and the information it could not find.

Scope rules carried into every answer:
- Rankings and counts of exceptions apply to the exceptions listed in the export (e.g. 50 of 3,819 eligible), never to
  every product-region.
- Accuracy figures for one series are computed from that series' exported weekly history (one-week-ahead forecasts);
  portfolio accuracy is the system's development backtest figure, labelled as such.
- Nothing after the data's as-of week is treated as observed.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any, Callable

from adapters.contract import ExceptionRecord, Investigation, listed_ranks
from pydantic import BaseModel, Field

from copilot.data import M5_REGIONS, DataContext
from copilot.schemas import Finding, ToolResult
from copilot.wording import finding_label, status as wstatus

UNIT = {"M5": "units", "FRN": "normalized units"}


class ToolInput(BaseModel):
    """Validated input shared by all tools. ``dataset`` is always explicit."""

    dataset: str
    product_id: str | None = None
    location_id: str | None = None
    start_period: str | None = None
    end_period: str | None = None
    limit: int = Field(10, ge=1, le=50)
    comparison_target: str | None = None
    metric: str | None = None


@dataclass
class Ctx:
    data: DataContext
    inp: ToolInput

    @property
    def ds(self) -> str:
        return self.inp.dataset

    @property
    def unit(self) -> str:
        return UNIT.get(self.ds, "units")

    def scope(self, product: str | None = None, loc: str | None = None) -> str:
        return " · ".join(x for x in (self.ds, product or self.inp.product_id, loc or self.inp.location_id) if x)

    def exc(self) -> ExceptionRecord | None:
        if not self.inp.product_id:
            return None
        return self.data.exception_for(self.ds, self.inp.product_id, self.inp.location_id)

    def invs(self) -> dict[str, Investigation]:
        e = self.exc()
        return self.data.investigations(e.exception_id) if e else {}


# ---- formatting (display only; values keep full precision) ------------------------------------------------------


def q(x: float | None, unit: str = "units", d: int = 1) -> str:
    if x is None:
        return "not available"
    return f"{x:,.{d}f} {unit}".strip()


def pct(x: float | None, d: int = 1, signed: bool = True) -> str:
    if x is None:
        return "not available"
    return f"{x:+.{d}f}%" if signed else f"{x:.{d}f}%"


def usd(x: float | None) -> str:
    return "not available" if x is None else f"${x:,.0f}"


def _f(label: str, value: float | None, display: str, ctx: Ctx, *, unit: str | None = None, period: str | None = None,
       source: str = "", evidence_id: str | None = None, kind: str = "measurement", scope: str | None = None) -> Finding:
    return Finding(fid="", label=label, value=value, display=display, unit=unit, period=period,
                   scope=scope if scope is not None else ctx.scope(), source=source, evidence_id=evidence_id, kind=kind)  # type: ignore[arg-type]


def _num(v: Any) -> float | None:
    try:
        return None if v is None or v == "" else float(v)
    except (TypeError, ValueError):
        return None


def _need_series(ctx: Ctx, tool: str) -> ToolResult | None:
    if not ctx.inp.product_id or not ctx.inp.location_id:
        return ToolResult(tool=tool, ok=False, dataset=ctx.ds, error="needs_series",
                          missing=["A product and a location are needed for this question."])
    return None


# ---- 1. planning summary ----------------------------------------------------------------------------------------


def get_planning_summary(ctx: Ctx) -> ToolResult:
    r = ToolResult(tool="get_planning_summary", dataset=ctx.ds)
    if ctx.ds == "SYNTHETIC_APPROVALS":
        return get_approval_summary(ctx)
    excs = ctx.data.exceptions(ctx.ds)
    if ctx.ds == "FRN":
        r.findings.append(_f("FreshRetailNet benchmark cases loaded", len(excs), f"{len(excs)} cases", ctx, unit="cases",
                             source="Investigation benchmark export", kind="status"))
        r.summary = (f"The FreshRetailNet benchmark has {len(excs)} investigation cases loaded. It is a separate benchmark with "
                     "normalized quantities and no money values; it never enters the M5 plan.")
        r.scope_note = "FreshRetailNet benchmark only; not part of the M5 planning cycle."
        return r
    ov = ctx.data.overview("M5")
    if ov is None:
        r.ok, r.error = False, "no_overview"
        r.missing.append("The planning overview is not in the loaded data.")
        return r
    ext = ov.ext or {}
    origin = str(ext.get("forecast_origin_week") or ov.data_as_of or "")
    pairs = [
        ("Product-regions forecast", ov.series_count, "series", f"{ov.series_count:,} product-regions" if ov.series_count else None),
        ("Exceptions eligible for review", ov.eligible_exceptions, "exceptions", None),
        ("Exceptions listed for review this cycle", ov.surfaced_exceptions, "exceptions", None),
        ("Decisions pending", ov.pending_decisions, "decisions", None),
    ]
    for label, v, unit, disp in pairs:
        if v is not None:
            r.findings.append(_f(label, float(v), disp or f"{v:,} {unit}", ctx, unit=unit, period=origin, source="Planning overview", kind="status",
                                 scope="M5 · all listed series"))
    ps = ext.get("publication_summary") or {}
    nr = ps.get("not_reviewed")
    if nr is not None:
        r.findings.append(_f("Listed exceptions not yet reviewed", float(nr), f"{nr} exceptions", ctx, unit="exceptions", period=origin,
                             source="Publication summary", kind="status", scope="M5 · listed exceptions"))
    by_reg = Counter(e.location_id for e in excs)
    for reg, n in sorted(by_reg.items(), key=lambda kv: -kv[1]):
        r.findings.append(_f(f"Listed exceptions in {M5_REGIONS.get(reg, reg)}", float(n), f"{n} exceptions", ctx, unit="exceptions",
                             period=origin, source="Exception list", kind="calculation", scope=f"M5 · {reg}"))
    r.findings.append(_f("Plan status", None, str(ov.published_status or "not available"), ctx, source="Planning overview", kind="status",
                         scope="M5 plan"))
    r.table_title = "Listed exceptions by region"
    r.table = [{"Region": f"{M5_REGIONS.get(k, k)} ({k})", "Listed exceptions": str(v)} for k, v in sorted(by_reg.items(), key=lambda kv: -kv[1])]
    top = max(by_reg.items(), key=lambda kv: kv[1]) if by_reg else None
    r.summary = (
        f"For the week of {origin}, {ov.surfaced_exceptions} exceptions are listed for review out of {ov.eligible_exceptions:,} eligible "
        f"across {ov.series_count:,} product-regions. {nr if nr is not None else 'An unknown number'} of the listed exceptions are not yet reviewed, "
        f"and {ov.pending_decisions or 0} decisions are pending. The plan is {str(ov.published_status or 'of unknown status').lower()}."
        + (f" {M5_REGIONS.get(top[0], top[0])} has the most listed exceptions ({top[1]})." if top else "")
    )
    r.scope_note = f"Counts by region apply to the {len(excs)} listed exceptions, not to all {ov.series_count:,} product-regions."
    for w in ext.get("open_work") or []:
        r.missing.append(str(w))
    for w in ext.get("rule_limitations") or []:
        r.missing.append(str(w))
    return r


# ---- 2. prioritized exceptions --------------------------------------------------------------------------------


def _exc_row(e: ExceptionRecord, unit: str, defs: dict[str, Any] | None = None) -> dict[str, str]:
    return {
        "Priority": f"{e.priority:.0f}" if e.priority is not None else "–",
        "Product": e.product_id,
        "Location": e.location_id,
        "Week": e.period,
        "Actual": q(e.actual, "", 0),
        "Forecast": q(e.forecast, "", 0),
        "Deviation": pct(e.deviation_pct, 1),
        "Reason": e.ext.get("exception_reason") or "–",
        "Review": wstatus("review_status", e.ext.get("review_status"), defs) if e.ext.get("review_status") else wstatus("status", e.status),
    }


def get_prioritized_exceptions(ctx: Ctx) -> ToolResult:
    r = ToolResult(tool="get_prioritized_exceptions", dataset=ctx.ds)
    excs = ctx.data.exceptions(ctx.ds)
    if ctx.inp.location_id:
        excs = [e for e in excs if e.location_id == ctx.inp.location_id]
    metric = (ctx.inp.metric or "").lower()
    if "deviation" in metric or "error" in metric:
        excs = sorted(excs, key=lambda e: -abs(_num(e.ext.get("deviation_units")) or abs((e.actual or 0) - (e.forecast or 0))))
        basis = "largest absolute deviation in units"
    else:
        basis = "the system's priority (dollar size of the forecast range over the exposure weeks)" if ctx.ds == "M5" else "listing order"
    top = excs[: ctx.inp.limit]
    if not top:
        r.ok, r.error = False, "empty"
        r.missing.append("No listed exceptions match this request.")
        return r
    for i, e in enumerate(top, 1):
        r.findings.append(_f(f"#{i} {e.product_id} {e.location_id}: actual vs forecast", e.deviation_pct,
                             f"actual {q(e.actual, ctx.unit, 0)} vs forecast {q(e.forecast, ctx.unit, 0)} ({pct(e.deviation_pct, 1)})",
                             ctx, unit="%", period=e.period, source="Exception list", scope=f"{ctx.ds} · {e.product_id} · {e.location_id}"))
    r.table_title = f"Top {len(top)} listed exceptions" + (f" in {ctx.inp.location_id}" if ctx.inp.location_id else "")
    r.table = [_exc_row(e, ctx.unit, ctx.data.definitions()) for e in top]
    total = len(ctx.data.exceptions(ctx.ds))
    r.scope_note = f"Ranked by {basis}; ranking covers the {total} exceptions listed in this export only."
    lead = top[0]
    r.summary = (f"The top listed exception is {lead.product_id} in {lead.location_id}: actual {q(lead.actual, ctx.unit, 0)} against a forecast of "
                 f"{q(lead.forecast, ctx.unit, 0)} ({pct(lead.deviation_pct, 1)}). The table shows {len(top)} exceptions.")
    return r


# ---- 3. exception details ----------------------------------------------------------------------------------------


def get_exception_details(ctx: Ctx) -> ToolResult:
    r = ToolResult(tool="get_exception_details", dataset=ctx.ds, product_id=ctx.inp.product_id, location_id=ctx.inp.location_id)
    e = ctx.exc()
    if e is None:
        r.ok, r.error = False, "not_listed"
        r.missing.append(f"{ctx.inp.product_id} in {ctx.inp.location_id} is not on the exception list in the loaded data.")
        return r
    r.period, r.investigation_id = e.period, e.investigation_id
    x = e.ext
    r.findings += [
        _f("Actual sales", e.actual, q(e.actual, ctx.unit, 1), ctx, unit=ctx.unit, period=e.period, source="Exception list"),
        _f("Forecast", e.forecast, q(e.forecast, ctx.unit, 1), ctx, unit=ctx.unit, period=e.period, source="Exception list"),
        _f("Deviation (actual vs forecast)", e.deviation_pct, pct(e.deviation_pct), ctx, unit="%", period=e.period, source="Exception list", kind="calculation"),
    ]
    du = _num(x.get("deviation_units"))
    if du is not None:
        r.findings.append(_f("Deviation in units", du, f"{du:+,.1f} {ctx.unit}", ctx, unit=ctx.unit, period=e.period, source="Exception list", kind="calculation"))
    rank = listed_ranks(ctx.data.exceptions(ctx.ds)).get(e.exception_id)  # position by priority, never the raw score
    if rank is not None:
        r.findings.append(_f("Priority rank among listed exceptions", rank, f"#{rank}", ctx, source="Exception list", kind="status"))
    for k, label in (("exception_reason", "Why it was flagged"), ("observed_finding", "What the rules observed"),
                     ("likely_cause", "Rule screening signal (not an established cause)"), ("recommended_next_step", "Recommended next step (exception card)"),
                     ("responsible_owner", "Owner"), ("priority_reason", "How it was ranked"), ("adjustment_status", "Forecast change status"),
                     ("review_status", "Review status"), ("evidence_sufficiency", "Evidence sufficiency")):
        v = x.get(k)
        if v:
            r.findings.append(_f(label, None, wstatus(k, v, ctx.data.definitions()), ctx, period=e.period, source="Exception list", kind="rule"))
    if e.exposure_usd is not None and ctx.ds == "M5":
        r.findings.append(_f("Forecast-range exposure (retail value proxy)", e.exposure_usd, usd(e.exposure_usd), ctx, unit="USD",
                             period=e.period, source="Exception list (ranking measure, not a loss or revenue)", kind="calculation"))
    if x.get("exposure_limitation"):
        r.missing.append(str(x["exposure_limitation"]))
    r.recommendation = x.get("recommended_next_step") or e.recommended_next_step
    r.summary = (f"{e.product_id} in {e.location_id} was flagged for the week of {e.period}: {str(x.get('exception_reason') or 'reason not exported').lower()}. "
                 f"Sales were {q(e.actual, ctx.unit, 0)} against a forecast of {q(e.forecast, ctx.unit, 0)} ({pct(e.deviation_pct, 1)}). "
                 f"The rules' screening signal (not an established cause): {str(x.get('likely_cause') or 'not stated').lower()}.")
    return r


# ---- 4. investigation evidence -------------------------------------------------------------------------------


def _accepted_now(inv: Investigation) -> bool:
    from services.case import currently_accepted

    return currently_accepted(inv)


def _pick_inv(invs: dict[str, Investigation]) -> Investigation | None:
    for arm in ("C", "D"):
        if arm in invs and _accepted_now(invs[arm]):
            return invs[arm]
    return invs.get("B") or next(iter(invs.values()), None)


_INSUFFICIENT = " The investigation judged the evidence insufficient for a forecast change."


def _next_step_open(inv: Investigation, e: ExceptionRecord | None) -> str | None:
    """The card's wording when the recorded next step is not a conclusion, else None. Mirrors the investigation card:
    contract 1.2 card_consistency.unresolved ("not authoritative"), or an exception-card next step that differs from the
    investigation's ("not resolved"). Both come from the backend; the Copilot does not decide which applies."""
    label = (inv.recommendation.label if inv.recommendation else "") or ""
    cons = inv.ext.get("card_consistency")
    if isinstance(cons, dict) and cons.get("unresolved"):
        return ("Next step: not authoritative; UNRESOLVED: card and investigation disagree. Recorded next step, not a "
                f"conclusion: “{label or 'none recorded'}”. No forecast change was proposed; the exception stays in open work "
                "for planner review.")
    if e is None or e.ext.get("demo"):
        return None
    card = str(e.ext.get("recommended_next_step") or e.recommended_next_step or "").strip()
    if card and label and card.rstrip(".").lower() != label.strip().rstrip(".").lower():
        return (f"Next step: not resolved; the two recorded next steps differ. Review rule for this exception: “{card}”. "
                f"Investigation: “{label.strip()}”. The records do not say which applies, so neither is the recommendation: "
                "decide which applies, or request more information, before changing the forecast.")
    return None


def get_investigation_evidence(ctx: Ctx) -> ToolResult:
    r = ToolResult(tool="get_investigation_evidence", dataset=ctx.ds, product_id=ctx.inp.product_id, location_id=ctx.inp.location_id)
    invs = ctx.invs()
    inv = _pick_inv(invs)
    if inv is None:
        r.ok, r.error = False, "no_investigation"
        r.missing.append("No investigation is recorded for this exception in the loaded data.")
        return r
    r.investigation_id, r.period = inv.investigation_id, inv.period
    src = "Recorded AI investigation (accepted by current verification)" if inv.source_type == "recorded_ai" else "Rule-based investigation"
    kind = "recorded_ai" if inv.source_type == "recorded_ai" else "measurement"
    for fact in inv.facts:
        it = fact.item
        if it is None:
            r.missing.append(f"{fact.label}: not available")
            continue
        r.findings.append(_f(fact.label, it.value, it.value_text or it.text, ctx, unit=it.unit, period=it.period or inv.period,
                             source=src, evidence_id=it.evidence_id, kind=kind))
    for fnd in inv.findings:
        for it in fnd.supporting:
            r.findings.append(_f(f"Supports: {finding_label(fnd.label)}", it.value, it.value_text or it.text, ctx, unit=it.unit, period=it.period,
                                 source=src, evidence_id=it.evidence_id, kind=kind))
        for it in fnd.contradicting:
            r.findings.append(_f(f"Contradicts: {finding_label(fnd.label)}", it.value, it.value_text or it.text, ctx, unit=it.unit, period=it.period,
                                 source=src, evidence_id=it.evidence_id, kind=kind))
    r.recommendation = inv.recommendation.label if inv.recommendation else None
    r.evidence_sufficient = inv.recommendation.evidence_sufficient if inv.recommendation else None
    r.missing += list(inv.missing_information)
    for lim in inv.ext.get("evidence_limitations") or []:
        r.missing.append(str(lim))
    rejected = [a for a, i in invs.items() if i.source_type == "recorded_ai" and not _accepted_now(i)]
    labels = [finding_label(f.label) for f in inv.findings]
    open_step = _next_step_open(inv, ctx.exc())
    r.summary = (f"The {src.lower()} for {inv.product_id} in {inv.location_id} ({inv.period}) found: {', '.join(labels) or 'no finding'}. "
                 + (open_step + (_INSUFFICIENT if r.evidence_sufficient is False else "") if open_step else
                    f"Recommendation: {r.recommendation or 'none recorded'}. Evidence sufficient for a change: "
                    f"{'yes' if r.evidence_sufficient else 'no' if r.evidence_sufficient is False else 'not stated'}."))
    if rejected:
        r.scope_note = ("A recorded AI answer for this case was rejected by the current verification; the rule-based investigation is shown instead.")
    return r


# ---- 5. forecast vs actual -------------------------------------------------------------------------------------


def _observed(ctx: Ctx) -> list[dict[str, Any]]:
    rows = ctx.data.forecast_history(ctx.ds, ctx.inp.product_id or "", ctx.inp.location_id or "")
    as_of = ctx.data.data_as_of(ctx.ds) if ctx.ds == "M5" else None
    out = [x for x in rows if x.get("actual") is not None and x.get("forecast") is not None]
    if as_of:
        out = [x for x in out if str(x["period"]) <= as_of]  # nothing after the as-of week counts as observed
    return out


def _window(rows: list[dict[str, Any]], inp: ToolInput, default_weeks: int = 8) -> list[dict[str, Any]]:
    if inp.start_period or inp.end_period:
        a, b = inp.start_period or "0000", inp.end_period or "9999"
        return [x for x in rows if a <= str(x["period"]) <= b]
    return rows[-default_weeks:]


def _acc(rows: list[dict[str, Any]]) -> tuple[float, float, float | None, float | None]:
    a = sum(float(x["actual"]) for x in rows)
    f = sum(float(x["forecast"]) for x in rows)
    ae = sum(abs(float(x["actual"]) - float(x["forecast"])) for x in rows)
    wape = ae / a * 100 if a else None
    bias = (f - a) / a * 100 if a else None
    return a, f, wape, bias


def get_forecast_vs_actual(ctx: Ctx) -> ToolResult:
    need = _need_series(ctx, "get_forecast_vs_actual")
    if need:
        return need
    r = ToolResult(tool="get_forecast_vs_actual", dataset=ctx.ds, product_id=ctx.inp.product_id, location_id=ctx.inp.location_id)
    rows = _window(_observed(ctx), ctx.inp)
    if not rows:
        r.ok, r.error = False, "no_history"
        r.missing.append("No weeks with both sales and a forecast are in the loaded data for this product, location and period.")
        return r
    a, f, wape, bias = _acc(rows)
    per = f"{rows[0]['period']} to {rows[-1]['period']}"
    r.period = per
    last = rows[-1]
    la, lf = float(last["actual"]), float(last["forecast"])
    r.findings += [
        _f("Latest week sales", la, q(la, ctx.unit), ctx, unit=ctx.unit, period=str(last["period"]), source="Forecast history"),
        _f("Latest week forecast", lf, q(lf, ctx.unit), ctx, unit=ctx.unit, period=str(last["period"]), source="Forecast history"),
        _f("Latest week sales vs forecast", (la - lf) / lf * 100 if lf else None, pct((la - lf) / lf * 100 if lf else None), ctx,
           unit="%", period=str(last["period"]), source="Calculated from forecast history", kind="calculation"),
        _f(f"Total sales, {len(rows)} weeks", a, q(a, ctx.unit), ctx, unit=ctx.unit, period=per, source="Forecast history", kind="calculation"),
        _f(f"Total forecast, {len(rows)} weeks", f, q(f, ctx.unit), ctx, unit=ctx.unit, period=per, source="Forecast history", kind="calculation"),
        _f(f"Forecast error (WAPE), {len(rows)} weeks", wape, pct(wape, signed=False), ctx, unit="%", period=per,
           source="Calculated from forecast history", kind="calculation"),
        _f(f"Forecast bias, {len(rows)} weeks", bias, pct(bias), ctx, unit="%", period=per, source="Calculated from forecast history", kind="calculation"),
    ]
    r.table_title = "Weekly sales vs forecast"
    r.table = [{"Week": str(x["period"]), "Sales": q(_num(x["actual"]), "", 0), "Forecast": q(_num(x["forecast"]), "", 0),
                "Range (P10–P90)": f"{q(_num(x.get('p10')), '', 0)}–{q(_num(x.get('p90')), '', 0)}" if x.get("p10") is not None else "–",
                "Sales vs forecast": pct((float(x["actual"]) - float(x["forecast"])) / float(x["forecast"]) * 100 if float(x["forecast"]) else None, 0)}
               for x in rows]
    direction = "above" if la > lf else "below" if la < lf else "equal to"
    r.summary = (f"In the week of {last['period']}, sales were {q(la, ctx.unit, 0)}, {direction} the forecast of {q(lf, ctx.unit, 0)}. "
                 f"Over {len(rows)} weeks ({per}) the forecast error was {pct(wape, signed=False)} with a bias of {pct(bias)} "
                 f"({'over' if (bias or 0) > 0 else 'under'}-forecast).")
    r.scope_note = "One-week-ahead forecasts from the exported history; weeks after the data's as-of week are not treated as observed."
    return r


# ---- 6. forecast revision ----------------------------------------------------------------------------------------


def get_forecast_revision(ctx: Ctx) -> ToolResult:
    r = ToolResult(tool="get_forecast_revision", dataset=ctx.ds, product_id=ctx.inp.product_id, location_id=ctx.inp.location_id)
    e = ctx.exc()
    if e is None:
        r.ok, r.error = False, "not_listed"
        r.missing.append("This product and location are not on the exception list, so no revision record is loaded.")
        return r
    st = e.ext.get("adjustment_status")
    rv = e.ext.get("review_status")
    if st:
        r.findings.append(_f("Forecast change status", None, st, ctx, period=e.period, source="Exception list", kind="status"))
    if rv:
        r.findings.append(_f("Review status", None, wstatus("review_status", rv, ctx.data.definitions()), ctx, period=e.period, source="Exception list", kind="status"))
    decs = [d for d in ctx.data.decisions() if d.product_id == e.product_id and d.location_id == e.location_id and d.dataset == ctx.ds]
    r.findings.append(_f("Recorded decisions for this series", float(len(decs)), f"{len(decs)} decisions", ctx, unit="decisions",
                         source="Decision list", kind="status"))
    inv = _pick_inv(ctx.invs())
    if inv is not None:
        for it in inv.alternatives:
            note = (it.note or "").lower()
            if "previous version" in note or "latest" in note or "retain" in note:
                lab = "Previous forecast version (same week)" if "previous" in note else "Latest forecast (same week)"
                r.findings.append(_f(lab, it.value, it.value_text or it.text, ctx, unit=it.unit, period=it.target_period or it.period,
                                     source="Investigation forecast versions", evidence_id=it.evidence_id))
        vals = {f.label: f.value for f in r.findings if f.value is not None}
        prev, latest = vals.get("Previous forecast version (same week)"), vals.get("Latest forecast (same week)")
        if prev and latest:
            ch = (latest - prev) / prev * 100
            r.findings.append(_f("Change from previous to latest version", ch, pct(ch), ctx, unit="%", source="Calculated from forecast versions",
                                 kind="calculation"))
    ov = ctx.data.overview("M5") if ctx.ds == "M5" else None
    nrr = (ov.ext or {}).get("no_proposal_reason") if ov else None
    if nrr:
        r.findings.append(_f("Why the system proposed no change", None, str(nrr), ctx, source="Planning overview", kind="rule", scope="M5 plan"))
    revised = bool(decs)
    r.summary = ("A planner decision is recorded for this series." if revised else
                 "No planner revision is recorded for this series in this cycle: no decision exists and the change status reads "
                 f"\u201c{st or 'not exported'}\u201d.")
    r.scope_note = "Model version changes are statistical re-forecasts, not planner revisions."
    return r


# ---- 8. missing information ------------------------------------------------------------------------------------

STANDING_GAPS = {
    "M5": ["On-hand inventory and replenishment records (not in M5)", "Product costs and margins (not in M5)",
           "Shipments, orders and OTIF (not in M5)"],
    "FRN": ["Selling prices and money values (not in FreshRetailNet)", "On-hand inventory and replenishment records"],
}


def get_missing_information(ctx: Ctx) -> ToolResult:
    r = ToolResult(tool="get_missing_information", dataset=ctx.ds, product_id=ctx.inp.product_id, location_id=ctx.inp.location_id)
    inv = _pick_inv(ctx.invs()) if ctx.inp.product_id else None
    if inv is not None:
        r.missing += list(inv.missing_information)
        r.missing += [str(x) for x in inv.ext.get("evidence_limitations") or []]
        r.evidence_sufficient = inv.recommendation.evidence_sufficient if inv.recommendation else None
        r.investigation_id = inv.investigation_id
    e = ctx.exc()
    if e is not None and e.ext.get("exposure_limitation"):
        r.missing.append(str(e.ext["exposure_limitation"]))
    r.missing += STANDING_GAPS.get(ctx.ds, [])
    r.missing = list(dict.fromkeys(r.missing))
    for i, m in enumerate(r.missing):
        r.findings.append(_f("Missing information", None, m, ctx, source="Investigation record" if inv else "Data limits", kind="missing"))
    r.summary = ("The investigation could not establish a cause without: " + "; ".join(r.missing[:4]) + "." if inv else
                 "Information this data does not contain: " + "; ".join(r.missing[:4]) + ".")
    return r


# ---- 9/10. accuracy and bias -------------------------------------------------------------------------------------


def get_forecast_accuracy(ctx: Ctx) -> ToolResult:
    r = ToolResult(tool="get_forecast_accuracy", dataset=ctx.ds, product_id=ctx.inp.product_id, location_id=ctx.inp.location_id)
    if ctx.ds != "M5":
        r.ok, r.error = False, "not_applicable"
        r.missing.append("Forecast accuracy is reported for the M5 plan only; the FreshRetailNet benchmark has no planning forecast accuracy figure here.")
        return r
    ov = ctx.data.overview("M5")
    if ov is not None and ov.wape_pct is not None:
        acc = max(0.0, 100 - ov.wape_pct)
        r.findings += [
            _f("Portfolio forecast error (WAPE)", ov.wape_pct, pct(ov.wape_pct, signed=False), ctx, unit="%", source="Development backtest (planning overview)",
               kind="measurement", scope="M5 · all series"),
            _f("Portfolio forecast accuracy", acc, pct(acc, signed=False), ctx, unit="%", source="Calculated as 100% − WAPE", kind="calculation", scope="M5 · all series"),
            _f("Portfolio forecast bias", ov.bias_pct, pct(ov.bias_pct, 2), ctx, unit="%", source="Development backtest (planning overview)", scope="M5 · all series"),
            _f("Interval coverage (P10–P90)", ov.coverage_pct, pct(ov.coverage_pct, signed=False), ctx, unit="%",
               source="Development backtest (planning overview)", scope="M5 · all series"),
        ]
    fe = ctx.data.forecast_evidence()
    if fe is not None:
        for m in fe.models:
            r.findings.append(_f(f"WAPE: {m.label}", m.wape_pct, pct(m.wape_pct, signed=False), ctx, unit="%",
                                 source="Committed development backtest summary", scope="M5 historical benchmark · all series"))
        r.table_title = "Model comparison (development backtest)"
        r.table = [{"Model": m.label, "Role": m.role, "WAPE": pct(m.wape_pct, signed=False), "Bias": pct(m.bias_pct, 2)} for m in fe.models]
        sn = next((m for m in fe.models if "seasonal" in m.label.lower()), None)
        ch = next((m for m in fe.models if m.role == "champion"), None)
        if sn and ch:
            fva = sn.wape_pct - ch.wape_pct
            r.findings.append(_f("Forecast value added vs seasonal naive (WAPE points)", fva, f"{fva:+.1f} pts", ctx, unit="pts",
                                 source="Calculated: seasonal naive WAPE − champion WAPE", kind="calculation", scope="M5 · all series"))
    else:
        r.missing.append("The model comparison (seasonal naive and other baselines) is not in the loaded data.")
    if ctx.inp.product_id and ctx.inp.location_id:
        rows = _window(_observed(ctx), ctx.inp, default_weeks=13)
        if rows:
            a, f, wape, bias = _acc(rows)
            per = f"{rows[0]['period']} to {rows[-1]['period']}"
            r.findings.append(_f(f"This series: WAPE over {len(rows)} weeks", wape, pct(wape, signed=False), ctx, unit="%", period=per,
                                 source="Calculated from forecast history", kind="calculation"))
            r.findings.append(_f(f"This series: bias over {len(rows)} weeks", bias, pct(bias), ctx, unit="%", period=per,
                                 source="Calculated from forecast history", kind="calculation"))
    vals = {x.label: x for x in r.findings}
    w = vals.get("Portfolio forecast error (WAPE)")
    r.summary = (f"Across the M5 portfolio the forecast error (WAPE) is {w.display}, i.e. accuracy of "
                 f"{vals['Portfolio forecast accuracy'].display}, with bias {vals['Portfolio forecast bias'].display}." if w else
                 "The portfolio accuracy figure is not in the loaded data.")
    fva = vals.get("Forecast value added vs seasonal naive (WAPE points)")
    if fva:
        r.summary += f" Compared with seasonal naive, the model improves WAPE by {fva.display}."
    r.scope_note = "Portfolio figures are a development backtest on weeks used to build the method; no unseen-week result exists."
    return r


def get_bias_analysis(ctx: Ctx) -> ToolResult:
    r = ToolResult(tool="get_bias_analysis", dataset=ctx.ds, product_id=ctx.inp.product_id, location_id=ctx.inp.location_id)
    if ctx.inp.product_id and ctx.inp.location_id:
        rows = _window(_observed(ctx), ctx.inp, default_weeks=13)
        if not rows:
            r.ok, r.error = False, "no_history"
            r.missing.append("No observed weeks for this series in the loaded data.")
            return r
        a, f, wape, bias = _acc(rows)
        under = sum(1 for x in rows if float(x["forecast"]) < float(x["actual"]))
        over = sum(1 for x in rows if float(x["forecast"]) > float(x["actual"]))
        per = f"{rows[0]['period']} to {rows[-1]['period']}"
        r.findings += [
            _f(f"Bias over {len(rows)} weeks", bias, pct(bias), ctx, unit="%", period=per, source="Calculated from forecast history", kind="calculation"),
            _f("Weeks forecast below sales", float(under), f"{under} of {len(rows)} weeks", ctx, unit="weeks", period=per, source="Calculated", kind="calculation"),
            _f("Weeks forecast above sales", float(over), f"{over} of {len(rows)} weeks", ctx, unit="weeks", period=per, source="Calculated", kind="calculation"),
        ]
        r.summary = (f"Over {len(rows)} weeks ({per}) the forecast for {ctx.inp.product_id} in {ctx.inp.location_id} had a bias of {pct(bias)}: "
                     f"it was below sales in {under} weeks and above in {over}.")
        return r
    excs = ctx.data.exceptions(ctx.ds)
    below = sum(1 for e in excs if (e.deviation_pct or 0) > 0)
    above = sum(1 for e in excs if (e.deviation_pct or 0) < 0)
    r.findings += [
        _f("Listed exceptions where sales exceeded the forecast", float(below), f"{below} exceptions", ctx, unit="exceptions", source="Exception list", kind="calculation"),
        _f("Listed exceptions where sales fell short of the forecast", float(above), f"{above} exceptions", ctx, unit="exceptions", source="Exception list", kind="calculation"),
    ]
    ov = ctx.data.overview("M5") if ctx.ds == "M5" else None
    if ov is not None and ov.bias_pct is not None:
        r.findings.append(_f("Portfolio forecast bias", ov.bias_pct, pct(ov.bias_pct, 2), ctx, unit="%", source="Development backtest (planning overview)", scope="M5 · all series"))
    r.summary = (f"Among the {len(excs)} listed exceptions, sales exceeded the forecast in {below} and fell short in {above}."
                 + (f" Portfolio bias in the development backtest is {pct(ov.bias_pct, 2)}." if ov is not None and ov.bias_pct is not None else ""))
    r.scope_note = f"Exception counts cover the {len(excs)} listed exceptions only."
    return r


# ---- 11/12. comparisons ------------------------------------------------------------------------------------------


def compare_regions(ctx: Ctx) -> ToolResult:
    r = ToolResult(tool="compare_regions", dataset=ctx.ds, product_id=ctx.inp.product_id)
    if ctx.ds != "M5":
        r.ok, r.error = False, "not_applicable"
        r.missing.append("Region comparison applies to M5 only; FreshRetailNet cases are individual stores in a benchmark.")
        return r
    if ctx.inp.product_id:
        locs = ctx.data.locations_for("M5", ctx.inp.product_id)
        for loc in locs:
            sub = Ctx(ctx.data, ctx.inp.model_copy(update={"location_id": loc}))
            rows = _window(_observed(sub), ctx.inp)
            if rows:
                a, f, wape, bias = _acc(rows)
                per = f"{rows[0]['period']} to {rows[-1]['period']}"
                r.findings.append(_f(f"{loc}: WAPE", wape, pct(wape, signed=False), sub, unit="%", period=per, source="Calculated from forecast history", kind="calculation"))
                r.findings.append(_f(f"{loc}: bias", bias, pct(bias), sub, unit="%", period=per, source="Calculated from forecast history", kind="calculation"))
                r.findings.append(_f(f"{loc}: total sales", a, q(a, "units"), sub, unit="units", period=per, source="Forecast history", kind="calculation"))
                r.table.append({"Region": loc, "Weeks": str(len(rows)), "Sales": q(a, "", 0), "Forecast": q(f, "", 0), "WAPE": pct(wape, signed=False), "Bias": pct(bias)})
        missing = sorted(set(M5_REGIONS) - set(locs))
        if missing:
            r.missing.append(f"No forecast history is loaded for {ctx.inp.product_id} in {', '.join(missing)} (only listed exceptions' series are exported).")
        r.table_title = f"{ctx.inp.product_id} by region"
        r.summary = (f"{ctx.inp.product_id} has loaded history in {', '.join(locs)}." if locs else "No region has loaded history for this product.")
        if not r.table:
            r.ok, r.error = False, "no_history"
        return r
    excs = ctx.data.exceptions("M5")
    agg: dict[str, list[ExceptionRecord]] = defaultdict(list)
    for e in excs:
        agg[e.location_id].append(e)
    for loc in sorted(agg, key=lambda k: -len(agg[k])):
        es = agg[loc]
        exp = sum(e.exposure_usd or 0 for e in es)
        r.findings.append(_f(f"{M5_REGIONS.get(loc, loc)}: listed exceptions", float(len(es)), f"{len(es)} exceptions", ctx, unit="exceptions",
                             source="Exception list", kind="calculation", scope=f"M5 · {loc}"))
        r.table.append({"Region": f"{M5_REGIONS.get(loc, loc)} ({loc})", "Listed exceptions": str(len(es)), "Forecast-range exposure (proxy)": usd(exp),
                        "Sales above forecast": str(sum(1 for e in es if (e.deviation_pct or 0) > 0)),
                        "Sales below forecast": str(sum(1 for e in es if (e.deviation_pct or 0) < 0))})
    r.table_title = "Listed exceptions by region"
    top = max(agg, key=lambda k: len(agg[k])) if agg else None
    r.summary = f"{M5_REGIONS.get(top, top)} has the most listed exceptions ({len(agg[top])} of {len(excs)})." if top else "No exceptions are listed."
    r.scope_note = f"Covers the {len(excs)} listed exceptions only, not all product-regions."
    return r


def compare_periods(ctx: Ctx) -> ToolResult:
    need = _need_series(ctx, "compare_periods")
    if need:
        return need
    r = ToolResult(tool="compare_periods", dataset=ctx.ds, product_id=ctx.inp.product_id, location_id=ctx.inp.location_id)
    obs = _observed(ctx)
    cur = _window(obs, ctx.inp, default_weeks=4)
    if not cur:
        r.ok, r.error = False, "no_history"
        r.missing.append("No observed weeks in the requested period.")
        return r
    n = len(cur)
    idx = obs.index(cur[0])
    prev = obs[max(0, idx - n): idx]
    if not prev:
        r.ok, r.error = False, "no_previous"
        r.missing.append("The loaded history does not reach back to the previous period.")
        return r
    for name, rows in (("Current period", cur), ("Previous period", prev)):
        a, f, wape, bias = _acc(rows)
        per = f"{rows[0]['period']} to {rows[-1]['period']}"
        r.findings += [
            _f(f"{name}: total sales", a, q(a, ctx.unit), ctx, unit=ctx.unit, period=per, source="Forecast history", kind="calculation"),
            _f(f"{name}: WAPE", wape, pct(wape, signed=False), ctx, unit="%", period=per, source="Calculated from forecast history", kind="calculation"),
            _f(f"{name}: bias", bias, pct(bias), ctx, unit="%", period=per, source="Calculated from forecast history", kind="calculation"),
        ]
        r.table.append({"Period": f"{name} ({per})", "Weeks": str(len(rows)), "Sales": q(a, "", 0), "Forecast": q(f, "", 0), "WAPE": pct(wape, signed=False), "Bias": pct(bias)})
    ca, pa = _acc(cur)[0], _acc(prev)[0]
    ch = (ca - pa) / pa * 100 if pa else None
    r.findings.append(_f("Sales change vs previous period", ch, pct(ch), ctx, unit="%", source="Calculated", kind="calculation"))
    r.table_title = "Period comparison"
    r.summary = f"Sales over the current {n} weeks changed {pct(ch)} against the previous {len(prev)} weeks."
    return r


# ---- 13/14. contribution and similar ---------------------------------------------------------------------------


def get_error_contribution(ctx: Ctx) -> ToolResult:
    r = ToolResult(tool="get_error_contribution", dataset=ctx.ds)
    excs = ctx.data.exceptions(ctx.ds)
    devs = [(e, abs(_num(e.ext.get("deviation_units")) if _num(e.ext.get("deviation_units")) is not None else abs((e.actual or 0) - (e.forecast or 0)))) for e in excs]
    tot = sum(d for _, d in devs)
    if not tot:
        r.ok, r.error = False, "empty"
        r.missing.append("No deviations to compare.")
        return r
    devs.sort(key=lambda t: -t[1])
    for e, d in devs[: ctx.inp.limit]:
        share = d / tot * 100
        r.findings.append(_f(f"{e.product_id} {e.location_id}: share of listed absolute deviation", share, pct(share, signed=False), ctx, unit="%",
                             period=e.period, source="Calculated from exception list", kind="calculation", scope=f"{ctx.ds} · {e.product_id} · {e.location_id}"))
        r.table.append({"Product": e.product_id, "Location": e.location_id, "Absolute deviation": q(d, ctx.unit, 0), "Share": pct(share, signed=False)})
    r.table_title = "Largest forecast deviations among listed exceptions"
    lead = devs[0]
    r.summary = f"{lead[0].product_id} in {lead[0].location_id} has the largest absolute deviation ({q(lead[1], ctx.unit, 0)})."
    r.scope_note = f"Shares are of the total absolute deviation across the {len(excs)} listed exceptions for their exception week only."
    return r


def get_similar_exceptions(ctx: Ctx) -> ToolResult:
    r = ToolResult(tool="get_similar_exceptions", dataset=ctx.ds, product_id=ctx.inp.product_id, location_id=ctx.inp.location_id)
    e = ctx.exc()
    if e is None:
        r.ok, r.error = False, "not_listed"
        r.missing.append("Pick a listed exception first; similar cases are matched on its exception reason and likely cause.")
        return r
    key = (e.ext.get("exception_reason"), e.ext.get("likely_cause"))
    sims = [x for x in ctx.data.exceptions(ctx.ds) if x.exception_id != e.exception_id and (x.ext.get("exception_reason"), x.ext.get("likely_cause")) == key]
    sims = sims[: ctx.inp.limit]
    r.findings.append(_f("Listed exceptions with the same reason and likely cause", float(len(sims)), f"{len(sims)} exceptions", ctx, unit="exceptions",
                         source="Exception list", kind="calculation"))
    r.table = [_exc_row(x, ctx.unit, ctx.data.definitions()) for x in sims]
    r.table_title = "Similar listed exceptions"
    r.summary = (f"{len(sims)} other listed exceptions share the reason \u201c{key[0]}\u201d and likely cause \u201c{key[1]}\u201d.")
    r.scope_note = "Matched on exception reason and rule-based likely cause among listed exceptions; similarity is not a causal link."
    return r


# ---- 15. approvals ---------------------------------------------------------------------------------------------


def get_approval_summary(ctx: Ctx) -> ToolResult:
    r = ToolResult(tool="get_approval_summary", dataset=ctx.ds)
    if ctx.ds == "SYNTHETIC_APPROVALS":
        tb = ctx.data.trackb()
        if tb is None:
            r.ok, r.error = False, "no_trackb"
            r.missing.append("The synthetic approval demonstration is not loaded.")
            return r
        for k, v in sorted(tb.counts.items()):
            if isinstance(v, (int, float)):
                r.findings.append(_f(k.replace("_", " ").capitalize(), float(v), f"{v}", ctx, source="SYNTHETIC Track B demonstration", kind="status",
                                     scope="SYNTHETIC approvals"))
        r.table_title = "Synthetic approval queue (demonstration only)"
        for a in list(tb.approvals)[: ctx.inp.limit]:
            r.table.append({k: str(v) for k, v in list(a.items())[:7]})
        r.summary = ("This is the SYNTHETIC approval demonstration built on synthetic advance information. These are practice items, not real "
                     f"decisions; {tb.outstanding if tb.outstanding is not None else 'an unknown number of'} items are outstanding in the demonstration.")
        r.scope_note = "SYNTHETIC demonstration: never a real decision and never published."
        return r
    ov = ctx.data.overview("M5")
    ps = (ov.ext or {}).get("publication_summary") or {} if ov else {}
    for k in ("pending_planner_approvals", "pending_manager_approvals", "rejected_adjustments", "accepted_manual_adjustments",
              "accepted_system_proposals", "automatic_adjustments", "escalated"):
        if k in ps:
            r.findings.append(_f(k.replace("_", " ").capitalize(), float(ps[k]), f"{ps[k]}", ctx, unit="items", source="Publication summary",
                                 kind="status", scope="M5 plan"))
    decs = [d for d in ctx.data.decisions() if d.dataset == "M5"]
    r.findings.append(_f("Decisions in the export", float(len(decs)), f"{len(decs)} decisions", ctx, unit="decisions", source="Decision list", kind="status", scope="M5 plan"))
    nrr = (ov.ext or {}).get("no_proposal_reason") if ov else None
    if nrr:
        r.findings.append(_f("Why no change is waiting for approval", None, str(nrr), ctx, source="Planning overview", kind="rule", scope="M5 plan"))
    pend = int(ps.get("pending_planner_approvals", 0)) + int(ps.get("pending_manager_approvals", 0))
    r.summary = (f"{pend} approvals are pending in the M5 plan ({ps.get('pending_planner_approvals', 0)} planner, "
                 f"{ps.get('pending_manager_approvals', 0)} manager review). " + (str(nrr) if nrr and not pend else ""))
    return r


# ---- 16/17/18. recommendation, seasonal, conflicts ----------------------------------------------------------------


def get_recommendation_evidence(ctx: Ctx) -> ToolResult:
    r = get_investigation_evidence(ctx)
    r.tool = "get_recommendation_evidence"
    inv = _pick_inv(ctx.invs())
    e = ctx.exc()
    if inv is None and e is not None:
        card = e.ext.get("recommended_next_step") or e.recommended_next_step
        suff = (e.ext.get("evidence_sufficiency") or "").lower()
        r.ok, r.error, r.missing = True, None, []
        r.recommendation = card
        r.evidence_sufficient = False if suff == "insufficient" else True if suff == "sufficient" else None
        r.findings.append(_f("Recommended next step (exception card)", None, card or "not stated", ctx, period=e.period, source="Exception list", kind="rule"))
        r.findings.append(_f("Evidence sufficiency", None, wstatus("evidence_sufficiency", suff), ctx, period=e.period, source="Exception list", kind="status"))
        r.summary = ("No investigation is recorded for this exception. The exception card suggests: " + (card or "no step stated") + "."
                     + (" The evidence was judged insufficient for a forecast change." if r.evidence_sufficient is False else ""))
        return r
    if inv is not None and inv.recommendation:
        rec = inv.recommendation
        if rec.changes_if:
            r.findings.append(_f("What would change the recommendation", None, rec.changes_if, ctx, source="Investigation record", kind="rule"))
        if rec.approval_required is not None:
            r.findings.append(_f("Approval required", None, "yes" if rec.approval_required else "no", ctx, source="Investigation record", kind="rule"))
        if rec.owner:
            r.findings.append(_f("Responsible function", None, rec.owner, ctx, source="Investigation record", kind="rule"))
        hist = inv.ext.get("historical_recommendation")
        if hist and inv.ext.get("current_verification") == "rejected":
            r.findings.append(_f("Recorded AI recommendation (rejected by current verification)", None, str(hist), ctx,
                                 source="Recorded AI investigation, for the record only", kind="recorded_ai"))
    if e is not None:
        card = e.ext.get("recommended_next_step")
        if card and inv is not None and inv.recommendation and card.strip().lower() != inv.recommendation.label.strip().lower():
            r.findings.append(_f("Next step on the exception card (differs)", None, card, ctx, source="Exception list", kind="rule"))
            r.scope_note = "The exception card and the investigation suggest different next steps; both are shown and neither is authoritative."
    open_step = _next_step_open(inv, e) if inv is not None else None
    if open_step:
        r.summary = open_step + (_INSUFFICIENT if r.evidence_sufficient is False else "")
        return r
    suff = r.evidence_sufficient
    r.summary = (f"Recommendation: {r.recommendation or 'none recorded'}. "
                 + ("The investigation judged the evidence sufficient." if suff else
                    "The investigation judged the evidence insufficient for a forecast change, so no change is recommended on this evidence alone."
                    if suff is False else ""))
    return r


def get_seasonal_comparison(ctx: Ctx) -> ToolResult:
    need = _need_series(ctx, "get_seasonal_comparison")
    if need:
        return need
    r = ToolResult(tool="get_seasonal_comparison", dataset=ctx.ds, product_id=ctx.inp.product_id, location_id=ctx.inp.location_id)
    from datetime import date, timedelta

    obs = _observed(ctx)
    if not obs:
        r.ok, r.error = False, "no_history"
        r.missing.append("No observed weeks loaded for this series.")
        return r
    last = obs[-1]
    ly = (date.fromisoformat(str(last["period"])[:10]) - timedelta(weeks=52)).isoformat()
    hit = next((x for x in obs if str(x["period"]) == ly), None)
    if hit:
        a, b = float(last["actual"]), float(hit["actual"])
        ch = (a - b) / b * 100 if b else None
        r.findings += [_f("Sales this week", a, q(a, ctx.unit), ctx, unit=ctx.unit, period=str(last["period"]), source="Forecast history"),
                       _f("Sales same week last year", b, q(b, ctx.unit), ctx, unit=ctx.unit, period=ly, source="Forecast history"),
                       _f("Change vs last year", ch, pct(ch), ctx, unit="%", source="Calculated", kind="calculation")]
        r.summary = f"Sales in the week of {last['period']} were {pct(ch)} against the same week last year."
    else:
        r.missing.append(f"The loaded history starts at {obs[0]['period']}, so the same week last year ({ly}) is not available.")
    inv = _pick_inv(ctx.invs())
    if inv is not None:
        for it in inv.alternatives:
            if "seasonal naive" in (it.note or "").lower():
                r.findings.append(_f("Seasonal naive forecast (same week last year)", it.value, it.value_text or it.text, ctx, unit=it.unit,
                                     period=it.target_period or it.period, source="Investigation forecast versions", evidence_id=it.evidence_id))
    if not r.findings:
        r.ok, r.error = False, "no_history"
    if not r.summary:
        r.summary = "A same-week-last-year comparison is not available in the loaded history."
    return r


def get_evidence_conflicts(ctx: Ctx) -> ToolResult:
    r = ToolResult(tool="get_evidence_conflicts", dataset=ctx.ds, product_id=ctx.inp.product_id, location_id=ctx.inp.location_id)
    invs = ctx.invs()
    inv = _pick_inv(invs)
    if inv is None:
        r.ok, r.error = False, "no_investigation"
        r.missing.append("No investigation is recorded for this exception.")
        return r
    src = "Recorded AI investigation" if inv.source_type == "recorded_ai" else "Rule-based investigation"
    for fnd in inv.findings:
        for it in fnd.contradicting:
            r.findings.append(_f(f"Contradicts: {fnd.label}", it.value, it.value_text or it.text, ctx, unit=it.unit, period=it.period, source=src,
                                 evidence_id=it.evidence_id))
    for it in inv.action_contradicting:
        r.findings.append(_f("Contradicts the recommended action", it.value, it.value_text or it.text, ctx, unit=it.unit, period=it.period, source=src,
                             evidence_id=it.evidence_id))
    for c in inv.ext.get("conflicts") or []:
        r.findings.append(_f("Recorded conflict", None, str(c), ctx, source=src, kind="rule"))
    for it in inv.alternatives:
        r.findings.append(_f("Alternative considered", it.value, it.value_text or it.text, ctx, unit=it.unit, period=it.target_period or it.period,
                             source=src, evidence_id=it.evidence_id))
    n = sum(1 for f in r.findings if f.label.startswith("Contradicts") or f.label == "Recorded conflict")
    r.summary = (f"The investigation records {n} contradicting item(s)" + (" and lists the alternatives it considered." if inv.alternatives else "."))
    r.recommendation = inv.recommendation.label if inv.recommendation else None
    return r


# ---- registry --------------------------------------------------------------------------------------------------

TOOLS: dict[str, Callable[[Ctx], ToolResult]] = {
    "get_planning_summary": get_planning_summary,
    "get_prioritized_exceptions": get_prioritized_exceptions,
    "get_exception_details": get_exception_details,
    "get_investigation_evidence": get_investigation_evidence,
    "get_forecast_vs_actual": get_forecast_vs_actual,
    "get_forecast_revision": get_forecast_revision,
    "get_missing_information": get_missing_information,
    "get_forecast_accuracy": get_forecast_accuracy,
    "get_bias_analysis": get_bias_analysis,
    "compare_regions": compare_regions,
    "compare_periods": compare_periods,
    "get_error_contribution": get_error_contribution,
    "get_similar_exceptions": get_similar_exceptions,
    "get_approval_summary": get_approval_summary,
    "get_recommendation_evidence": get_recommendation_evidence,
    "get_seasonal_comparison": get_seasonal_comparison,
    "get_evidence_conflicts": get_evidence_conflicts,
}  # simulate_forecast_change lives in copilot.tools.scenario (it needs session state)


def run_tool(name: str, data: DataContext, inp: ToolInput) -> ToolResult:
    """Run one registered tool. A tool failure becomes a failed result with a planner-safe message, never a crash."""
    fn = TOOLS.get(name)
    if fn is None:
        return ToolResult(tool=name, ok=False, dataset=inp.dataset, error="unknown_tool", missing=["That analysis is not available."])
    try:
        return fn(Ctx(data, inp))
    except Exception as exc:  # deterministic code should not fail; if it does, say so plainly
        return ToolResult(tool=name, ok=False, dataset=inp.dataset, error=f"tool_failed:{type(exc).__name__}",
                          missing=["This analysis could not be completed on the loaded data."])
