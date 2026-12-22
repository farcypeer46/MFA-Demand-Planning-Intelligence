"""One investigation case as the planner sees it: key measures, evidence and the recommendation.

Built from whichever provider is active (backend export or committed evidence). Every value is a recorded measurement
or a field of the recorded investigation; nothing is estimated here. A missing measurement stays ``None`` and the
screens say it is unavailable, never zero.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from adapters.contract import ARM_LABELS, EvidenceItem, ExceptionRecord, Finding, Investigation

from services import formatting as fmt
from services.scenario import Reference

# Plain business definitions, shown next to measures and in assistant evidence references.
DEFINITIONS: dict[str, str] = {
    "weekly sales": "Units sold in the week. FreshRetailNet quantities are normalized, not physical units.",
    "forecast lag1": "The forecast made one week before the target week (the forecast the planner had at the time).",
    "forecast lag2": "The forecast for the same week made one version earlier.",
    "forecast pct error": "Forecast deviation: (observed sales − forecast) ÷ forecast. Negative means sales were below forecast.",
    "forecast error": "Observed sales minus forecast, in units.",
    "forecast revision pct": "Change between the latest and the previous forecast for the same target week.",
    "forecast bias 4wk": "Average signed forecast error over the last 4 weeks, relative to sales. Positive means the forecast ran above sales.",
    "noise band abs pct error": "The usual size of this series' forecast misses, used to judge whether a deviation is unusual.",
    "sales ratio to baseline": "Sales divided by the average of the 4 weeks before. 1.00× means unchanged.",
    "baseline weekly sales": "Average weekly sales over the 4 weeks before the investigated week.",
    "oos share": "Out-of-stock share: share of measured trading hours recorded as out of stock.",
    "oos share baseline": "Usual out-of-stock share before the investigated period.",
    "oos share change": "Change in out-of-stock share, in percentage points. Positive means more hours out of stock (worse availability).",
    "store oos share": "Out-of-stock share across the store's other products.",
    "material stockout days": "Days in the week that were mostly out of stock.",
    "early stockout days": "Days out of stock from the morning.",
    "late stockout days": "Days that sold out from midday.",
    "max consecutive oos hours": "Longest unbroken out-of-stock stretch, in trading hours.",
    "peer count": "Number of comparable stores (same product, same city) used in the comparison.",
    "peer median ratio": "Median of comparable stores' sales against their own 4-week average. 1.00× means unchanged; below 1.00× means they also sold less.",
    "peer ratio iqr": "Spread (interquartile range) of the comparable-store ratios.",
    "peer share same direction": "Share of comparable locations whose sales moved 30% or more in the same direction.",
    "peer share oos rise": "Share of comparable stores whose out-of-stock share also rose.",
    "store median ratio": "Median of the store's other products against their own 4-week average. 1.00× means unchanged.",
    "store share same direction": "Share of the store's other products whose sales moved 30% or more in the same direction.",
    "discount depth mean": "Average discount depth in the week.",
    "discount depth change": "Change in average discount depth, in percentage points.",
    "activity share change": "Change in the share of days on promotion, in percentage points.",
    "promo field disagreement days": "Days where the promotion flag and the observed discount disagree (a data-quality signal).",
    "anomalous discount days": "Days with a discount pattern unlike the series' history.",
    "price cut weeks": "Weeks with a temporary price reduction.",
    "holiday days": "Public holidays in the week.",
    "event days": "Calendar event days in the week.",
    "scenario forecast": "A next-week forecast option, compared as a simulated decision.",
    "first decline week": "First week of the window in which sales fell below their usual level (week number in the window).",
    "first availability drop week": "First week of the window in which availability deteriorated (week number in the window).",
    "uncertainty exposure usd": "M5 uncertainty exposure: width of the forecast interval × planned price over weeks 1–4. Not lost revenue or loss.",
}


@dataclass(frozen=True)
class Measure:
    """A measurement prepared for display and citation."""

    key: str
    label: str
    value: float | None
    text: str  # rendered value with unit, e.g. "42%" or "1.90 normalized units"
    period: str | None
    scope: str  # "this product at this store", "comparable stores", ...
    definition: str
    evidence_id: str | None = None
    note: str | None = None

    @property
    def available(self) -> bool:
        return self.value is not None or bool(self.text and self.text != "not available")


@dataclass
class CaseContext:
    exception_id: str
    dataset: str
    product: str
    location: str
    period: str | None
    unit: str
    arm: str
    investigation: Investigation
    exception: ExceptionRecord | None
    measures: dict[str, Measure] = field(default_factory=dict)
    references: dict[str, Reference] = field(default_factory=dict)
    history: list[dict[str, Any]] = field(default_factory=list)  # recorded weekly rows, never filled in
    other_investigations: dict[str, Investigation] = field(default_factory=dict)

    # convenience --------------------------------------------------------------------------------------------------
    def m(self, key: str) -> Measure | None:
        x = self.measures.get(key)
        return x if x and x.available else None

    def v(self, key: str) -> float | None:
        x = self.m(key)
        return x.value if x else None

    @property
    def title(self) -> str:
        return f"{fmt.product(self.product)} at {fmt.location(self.location)}"

    @property
    def short(self) -> str:
        return f"{fmt.location(self.location)} · {fmt.product(self.product)}"

    @property
    def period_label(self) -> str:
        return fmt.period(self.period)

    @property
    def deviation_pct(self) -> float | None:
        d = self.v("forecast pct error")
        if d is not None:
            return d
        return self.exception.deviation_pct if self.exception else None

    @property
    def direction(self) -> str:
        d = self.deviation_pct
        return "below" if d is not None and d < 0 else "above" if d is not None and d > 0 else "in line with"

    @property
    def findings(self) -> tuple[Finding, ...]:
        return self.investigation.findings

    # authoritative backend classifications ---------------------------------------------------------------------------
    def backend_status(self, name: str) -> str | None:
        """A classification computed by the backend (e.g. ``peer_status``), from the investigation or the exception record.

        Returns None when the loaded export does not carry the field. The UI never derives such a classification itself."""
        for src in (self.investigation.ext, self.exception.ext if self.exception else {}):
            v = src.get(name)
            if isinstance(v, str) and v.strip():
                return v.strip()
        return None

    def findings_about(self, *words: str) -> tuple[Finding, ...]:
        """The investigation's own findings whose label mentions any of ``words`` (backend output, not a UI judgment)."""
        return tuple(f for f in self.findings if any(w in f.label.lower() for w in words))

    @property
    def peer_unavailable_reason(self) -> str | None:
        """Why no comparison with comparable locations was made, from the recorded rule inputs, or None if it was made."""
        x = self.investigation.ext
        if str(x.get("peer_comparison") or "").lower() != "unavailable":
            return None
        have, need = x.get("peer_count"), x.get("peers_needed")
        who = "other regions" if self.dataset == "M5" else "comparable stores"
        if have is not None and need is not None:
            return (f"Comparison with {who} unavailable: the investigation rule needs at least {need} comparable locations and "
                    f"{have} {'was' if have == 1 else 'were'} available.")
        return f"Comparison with {who} unavailable for this case."

    @property
    def next_step_conflict(self) -> tuple[str, str] | None:
        """(exception card's next step, investigation's next step) when both are recorded and they differ, else None.

        Both come from the backend; the UI does not decide which applies."""
        e = self.exception
        if e is None or e.ext.get("demo"):
            return None
        card = str(e.ext.get("recommended_next_step") or e.recommended_next_step or "").strip()
        inv = (self.investigation.recommendation.label or "").strip()
        if card and inv and card.rstrip(".").lower() != inv.rstrip(".").lower():
            return card, inv
        return None

    @property
    def is_rejected(self) -> bool:
        return self.investigation.source_type == "recorded_fallback"

    @property
    def is_recorded_ai(self) -> bool:
        return self.investigation.source_type == "recorded_ai"

    @property
    def investigator(self) -> str:
        return ARM_LABELS.get(self.arm, self.arm)

    @property
    def investigated_on(self) -> str | None:
        p = self.period or ""
        end = p.replace("/", "..").split("..")[-1]
        try:
            return f"{date.fromisoformat(end):%-d %b %Y}"
        except ValueError:
            return self.investigation.investigated_on


# ---- construction ------------------------------------------------------------------------------------------------

_SCOPE_FOCAL = "this product at this location"


def _scope(loc: str | None, dataset: str) -> str:
    if not loc:
        return _SCOPE_FOCAL
    if loc.startswith("peers"):
        return "comparable stores" if dataset == "FRN" else "comparable regions"
    if loc.startswith("peer_regions"):
        return "comparable regions"
    if "other_products" in loc:
        return "other products in this store"
    return loc


def _days(p: str | None) -> int | None:
    if not p or ".." not in p.replace("/", ".."):
        return None
    a, b = p.replace("/", "..").split("..")[:2]
    try:
        return (date.fromisoformat(b) - date.fromisoformat(a)).days
    except ValueError:
        return None


def _end(p: str | None) -> str:
    return (p or "").replace("/", "..").split("..")[-1]


def _measure(key: str, it: EvidenceItem, dataset: str, label: str | None = None) -> Measure:
    text = (it.value_text or "").replace("-", "\u2212") if it.available else "not available"
    return Measure(
        key=key,
        label=label or fmt.metric_label(it.metric),
        value=it.value if it.available else None,
        text=text,
        period=it.target_period or it.period,
        scope=_scope(it.location, dataset),
        definition=DEFINITIONS.get(it.metric or "", ""),
        evidence_id=it.evidence_id,
        note=it.note,
    )


def _all_items(prov: Any, exception_id: str, invs: dict[str, Investigation]) -> list[EvidenceItem]:
    items: list[EvidenceItem] = []
    cat = prov.catalogue(exception_id) if hasattr(prov, "catalogue") else None
    if cat is not None:
        for it, eid, _arms in cat.entries():
            items.append(it if it.evidence_id or not eid else _replace_id(it, eid))
    for inv in invs.values():
        for f in inv.facts:
            if f.item:
                items.append(f.item)
        for fd in inv.findings:
            items.extend(fd.supporting)
            items.extend(fd.contradicting)
        items.extend(inv.action_contradicting)
    if hasattr(prov, "answer_evidence"):
        items.extend(prov.answer_evidence(exception_id))
    return items


def _replace_id(it: EvidenceItem, eid: str) -> EvidenceItem:
    from dataclasses import replace

    return replace(it, evidence_id=eid)


def build(prov: Any, exception_id: str, arm: str) -> CaseContext | None:
    invs = prov.investigations_for(exception_id)
    if not invs:
        return None
    inv = invs.get(arm) or invs.get("B") or next(iter(invs.values()))
    exc = next((e for e in prov.all_exceptions() if e.exception_id == exception_id), None)
    ds = inv.dataset
    period = inv.period
    focal_end = _end(period)
    ctx = CaseContext(
        exception_id=exception_id,
        dataset=ds,
        product=inv.product_id,
        location=inv.location_id,
        period=period,
        unit=fmt.units(ds),
        arm=inv.arm,
        investigation=inv,
        exception=exc,
        other_investigations={k: v for k, v in invs.items() if k != inv.arm},
    )
    items = _all_items(prov, exception_id, {inv.arm: inv, **invs})

    # Pick, per metric, the record for the investigated week (focal) and the separate scopes.
    def put(key: str, it: EvidenceItem, label: str | None = None) -> None:
        if key not in ctx.measures or (it.evidence_id and not ctx.measures[key].evidence_id):
            ctx.measures[key] = _measure(it.metric or key, it, ds, label)

    for it in items:
        if not it.metric:
            continue
        m = it.metric
        loc = it.location
        end = _end(it.period)
        if it.target_period or (focal_end and end > focal_end):
            # The next week: latest forecast, revision and simulated options for the target week.
            if m == "forecast lag1":
                put("next forecast latest", it, "Latest forecast, next week")
            elif m == "forecast lag2":
                put("next forecast previous", it, "Previous forecast, next week")
            elif m == "forecast revision pct":
                put("forecast revision pct", it, "Forecast revision, next week")
            continue
        if (loc is None and end == focal_end) or (loc is None and m in ("oos share change", "discount depth change", "activity share change", "oos share baseline")):
            put(m, it)
        elif loc is None and m == "oos share" and end < focal_end and _days(it.period) == 6:
            put("oos share previous week", it, "Out-of-stock share, week before")
        elif loc is not None and loc.startswith(("peers", "peer_regions")):
            put(m if m.startswith("peer") else f"peer {m}", it)
        elif loc is not None and "other_products" in loc:
            put(m if m.startswith("store") else f"store {m}", it)
    # Forecast revision can be recorded on the investigated period's metric list (card facts).
    for f in inv.facts:
        if f.item and f.item.available and f.label == "Availability change":
            put("oos share change", f.item)

    # References for the scenario panel: the recorded next-week options, labelled from their own record.
    alts = inv.alternatives or next((i.alternatives for i in invs.values() if i.alternatives), ())
    for a in alts:
        note = (a.note or "").strip()
        if len(note) < 3 or note[1] != " ":
            continue
        letter, name = note[0].upper(), note[2:].split(";")[0].strip().lower()
        if letter == "A":
            key, label, source = "latest", "Latest forecast", "the latest forecast for next week"
        elif letter == "B":
            key, label, source = "previous", "Previous forecast", "the previous forecast version for the same week"
        elif "last-week" in name or "last week" in name:
            key, label, source = "last_sales", "Last observed sales", "sales in the investigated week, carried forward"
        elif "seasonal naive" in name:
            key, label, source = "seasonal_naive", "Seasonal naive", "sales in the same week last year"
        else:
            key, label, source = f"option_{letter.lower()}", name.capitalize(), name
        ctx.references[key] = Reference(key, label, a.value, ctx.unit, a.target_period or a.period, source, a.evidence_id)
    if "latest" not in ctx.references and ctx.m("next forecast latest"):
        x = ctx.measures["next forecast latest"]
        ctx.references["latest"] = Reference("latest", "Latest forecast", x.value, ctx.unit, x.period, "the latest forecast for next week", x.evidence_id)
    if "last_sales" not in ctx.references and ctx.m("weekly sales"):
        x = ctx.measures["weekly sales"]
        ctx.references["last_sales"] = Reference("last_sales", "Last observed sales", x.value, ctx.unit, x.period, "sales in the investigated week", x.evidence_id)

    # Recorded weekly history: from the backend file when present, otherwise from recorded weekly records only.
    hist = prov.case_history(exception_id) if hasattr(prov, "case_history") else None
    ctx.history = hist if hist else _history_from_items(items, focal_end)
    return ctx


def _history_from_items(items: list[EvidenceItem], focal_end: str) -> list[dict[str, Any]]:
    """Weekly rows assembled only from recorded single-week measurements of this product at this location."""
    cols = {"weekly sales": "sales", "forecast lag1": "forecast", "oos share": "oos_pct"}
    rows: dict[str, dict[str, Any]] = {}
    for it in items:
        if it.metric not in cols or it.location is not None or not it.available or it.value is None:
            continue
        if it.target_period or _days(it.period) != 6 or _end(it.period) > focal_end:
            continue
        start = (it.period or "").split("..")[0]
        r = rows.setdefault(start, {"period": start, "period_label": fmt.period(it.period)})
        r.setdefault(cols[it.metric], it.value)
    return [rows[k] for k in sorted(rows)]


def summary(ctx: CaseContext) -> list[str]:
    """At most three short sentences, each built only from recorded measurements."""
    out: list[str] = []
    obs, fc, dev = ctx.m("weekly sales"), ctx.m("forecast lag1"), ctx.deviation_pct
    if obs and fc and dev is not None:
        out.append(
            f"Sales were {fmt.num(obs.value)} {ctx.unit} against a forecast of {fmt.num(fc.value)} "
            f"({fmt.pct(dev, 1, signed=True)})."
        )
    elif ctx.exception and ctx.exception.deviation_pct is not None:
        out.append(f"Sales were {fmt.pct(abs(ctx.exception.deviation_pct), 1)} {ctx.direction} forecast.")
    oos, prev = ctx.m("oos share"), ctx.m("oos share previous week")
    if oos:
        tail = f", up from {prev.text} the week before" if prev and prev.value is not None and oos.value is not None and oos.value > prev.value else ""
        out.append(f"The product was out of stock for {oos.text} of trading hours{tail}.")
    lat, prv = ctx.references.get("latest"), ctx.references.get("previous")
    if lat and prv and lat.value is not None and prv.value is not None and abs(lat.value - prv.value) > 1e-9:
        verb = "reduced" if lat.value < prv.value else "raised"
        out.append(f"Next week's forecast has already been {verb} from {fmt.num(prv.value)} to {fmt.num(lat.value)}.")
    elif ctx.m("peer median ratio"):
        pm = ctx.measures["peer median ratio"]
        out.append(f"Comparable stores sold {pm.text} of their own recent average.")
    return out[:3]


def currently_accepted(inv: Investigation) -> bool:
    """A recorded AI investigation that the current verification accepts (contract 1.1 current_verification).

    Sources without a current verification result (older exports, committed evidence) never count as accepted now."""
    if inv.source_type != "recorded_ai" or inv.verification_status not in ("accepted", "repaired"):
        return False
    return str(inv.ext.get("current_verification") or "") in ("accepted", "repaired")


def default_arm(invs: dict[str, Investigation]) -> str:
    """Investigator shown first: a recorded AI investigation only if it is accepted now (C, then D); otherwise the
    rule-based investigation (B). Rejected AI outputs stay one click away and are labelled as rejected; an output that
    a later verifier rejected is never shown first as if it were accepted."""
    for arm in ("C", "D"):
        inv = invs.get(arm)
        if inv is not None and currently_accepted(inv):
            return arm
    for arm in ("B", "A", "C", "D"):
        if arm in invs:
            return arm
    return next(iter(invs), "B")


def find_case(prov: Any, dataset: str, product_digits: str, location_digits: str) -> str | None:
    """The exception id for a product/location pair, whatever id convention the source uses."""
    import re

    for e in prov.all_exceptions():
        if e.dataset != dataset:
            continue
        if re.sub(r"\D", "", e.product_id) == product_digits and re.sub(r"\D", "", e.location_id) == location_digits:
            return e.exception_id
    return None
