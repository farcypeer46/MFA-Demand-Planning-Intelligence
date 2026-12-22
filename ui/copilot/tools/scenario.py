"""simulate_forecast_change: session-only what-if arithmetic on one exported forecast value.

Uses the UI's existing scenario engine (services.scenario) for the arithmetic and its limits, so the Copilot and the
scenario panel always agree. Nothing is written: the forecast, the plan and approvals are unchanged.
"""

from __future__ import annotations

from services import scenario as engine

from copilot.data import M5_REGIONS, DataContext
from copilot.schemas import Finding, ScenarioType, ToolResult
from copilot.state import ScenarioState, ScenarioStep, Session, scenario_card
from copilot.tools.analytics import UNIT, pct, q


def _baseline(data: DataContext, ds: str, product: str, loc: str, period: str | None) -> tuple[float | None, str | None]:
    """The exported forecast to adjust: the requested week from forecast history, else the exception week's forecast."""
    rows = data.forecast_history(ds, product, loc)
    if period:
        hit = next((r for r in rows if str(r.get("period", ""))[:10] == period and r.get("forecast") is not None), None)
        if hit:
            return float(hit["forecast"]), period
        return None, period
    e = data.exception_for(ds, product, loc)
    if e is not None and e.forecast is not None:
        return float(e.forecast), e.period
    fut = [r for r in rows if r.get("actual") is None and r.get("forecast") is not None]
    if fut:
        return float(fut[0]["forecast"]), str(fut[0]["period"])
    return None, None


def _choose_series_hint(data: DataContext, ds: str) -> str:
    """Ask for a series, with an example taken from the loaded exceptions (never a fixed id from another dataset)."""
    try:
        e = next(iter(data.exceptions(ds)), None)
    except Exception:
        e = None
    if e is None:
        return "Choose a product and a location first."
    where = M5_REGIONS.get(e.location_id, e.location_id)
    return f"Choose a product and a location first, e.g. \u201c{e.product_id} in {where}\u201d."


def simulate_forecast_change(data: DataContext, session: Session, ds: str, product: str | None, loc: str | None,
                             stype: ScenarioType, value: float | None, period: str | None = None) -> ToolResult:
    r = ToolResult(tool="simulate_forecast_change", dataset=ds, product_id=product, location_id=loc)
    unit = UNIT.get(ds, "units")
    if ds not in ("M5", "FRN"):
        r.ok, r.error = False, "not_applicable"
        r.missing.append("Scenarios run on a forecast series (M5 planning or the FreshRetailNet benchmark).")
        return r
    if not product or not loc:
        r.ok, r.error = False, "needs_series"
        r.missing.append(_choose_series_hint(data, ds))
        return r
    s = session.scenario
    if s is not None and (s.product_id, s.location_id) != (product, loc):
        s = None  # a scenario belongs to one series; a new series starts a new scenario
    if stype in (ScenarioType.reset, ScenarioType.undo, ScenarioType.compare) and s is None:
        r.ok, r.error = False, "no_scenario"
        r.missing.append("There is no active scenario for this product and location.")
        return r
    try:
        if s is None or (period and period != s.period):
            base, per = _baseline(data, ds, product, loc, period)
            if base is None:
                r.ok, r.error = False, "no_baseline"
                r.missing.append(f"No exported forecast is available for {product} in {loc}" + (f" for the week of {period}." if period else "."))
                return r
            s = ScenarioState(product, loc, per or "", base, unit)
        if stype == ScenarioType.percent:
            res = engine.by_percent(s.current, value)
            s.steps.append(ScenarioStep(f"{value:+g}%", res.value))
        elif stype == ScenarioType.add_units:
            res = engine.by_value(s.current, s.current + float(value if value is not None else float("nan")))
            s.steps.append(ScenarioStep(f"{value:+g} {unit}", res.value))
        elif stype == ScenarioType.set_value:
            res = engine.by_value(s.current, value)
            s.steps.append(ScenarioStep(f"set to {value:g} {unit}", res.value))
        elif stype == ScenarioType.undo:
            if s.steps:
                s.steps.pop()
        elif stype == ScenarioType.reset:
            s.steps.clear()
    except engine.ScenarioError as exc:
        r.ok, r.error = False, "invalid_scenario"
        r.missing.append(str(exc))
        return r
    except (TypeError, ValueError):
        r.ok, r.error = False, "invalid_scenario"
        r.missing.append("The adjustment amount was not understood.")
        return r
    session.scenario = s
    label = {ScenarioType.reset: "Baseline restored", ScenarioType.undo: "Previous step undone", ScenarioType.compare: "Scenario vs baseline"}.get(
        stype, "Scenario calculation")
    card = scenario_card(s, label)
    sc = f"{ds} · {product} · {loc}"
    r.period = s.period
    r.findings = [
        Finding(fid="", label="Original forecast", value=s.baseline, display=q(s.baseline, unit, 2), unit=unit, period=s.period, scope=sc,
                source="Exported forecast", kind="measurement"),
        Finding(fid="", label="Scenario forecast", value=card.updated, display=q(card.updated, unit, 2), unit=unit, period=s.period, scope=sc,
                source="Scenario calculation (session only)", kind="calculation"),
        Finding(fid="", label="Difference", value=card.abs_diff, display=f"{card.abs_diff:+,.2f} {unit}", unit=unit, period=s.period, scope=sc,
                source="Scenario calculation (session only)", kind="calculation"),
        Finding(fid="", label="Difference (%)", value=card.pct_diff, display=pct(card.pct_diff), unit="%", period=s.period, scope=sc,
                source="Scenario calculation (session only)", kind="calculation"),
    ]
    r.summary = (f"Scenario for {product} in {loc}, week of {s.period}: original forecast {q(s.baseline, unit, 2)}, "
                 f"adjustment {card.adjustment}, scenario forecast {q(card.updated, unit, 2)} ({card.abs_diff:+,.2f} {unit}, {pct(card.pct_diff)}). "
                 "The forecast itself is unchanged.")
    r.scope_note = "Scenario only: nothing is saved, approved or sent; no cost, revenue or inventory effect is calculated."
    r.scenario = card
    return r
