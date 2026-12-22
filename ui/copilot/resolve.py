"""Validate a QuerySpec against the loaded data and merge it with the conversation context.

Produces either a ``Plan`` (dataset, entities, tools to run) or a planner-facing stop: clarification, not found, or
unsupported. Never substitutes an entity: an unknown product is reported as unknown.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from copilot.data import M5_REGIONS, DataContext, normalize_product, normalize_region, normalize_store
from copilot.schemas import Intent, QuerySpec
from copilot.state import Session

NEEDS_SERIES = {
    Intent.exception_details, Intent.investigation_evidence, Intent.forecast_vs_actual, Intent.forecast_revision,
    Intent.compare_periods, Intent.similar_exceptions, Intent.recommendation_evidence, Intent.evidence_conflicts,
    Intent.seasonal_comparison, Intent.scenario,
}
TOOLS_FOR: dict[Intent, list[str]] = {
    Intent.planning_summary: ["get_planning_summary"],
    Intent.top_exceptions: ["get_prioritized_exceptions"],
    Intent.exception_details: ["get_exception_details", "get_investigation_evidence"],
    Intent.investigation_evidence: ["get_investigation_evidence"],
    Intent.forecast_vs_actual: ["get_forecast_vs_actual"],
    Intent.forecast_revision: ["get_forecast_revision"],
    Intent.missing_information: ["get_missing_information"],
    Intent.forecast_accuracy: ["get_forecast_accuracy"],
    Intent.bias_analysis: ["get_bias_analysis"],
    Intent.compare_regions: ["compare_regions"],
    Intent.compare_periods: ["compare_periods"],
    Intent.error_contribution: ["get_error_contribution"],
    Intent.similar_exceptions: ["get_similar_exceptions"],
    Intent.approval_summary: ["get_approval_summary"],
    Intent.recommendation_evidence: ["get_recommendation_evidence", "get_missing_information"],
    Intent.evidence_conflicts: ["get_evidence_conflicts"],
    Intent.seasonal_comparison: ["get_seasonal_comparison"],
}
# Intents that need a listed exception (series-level history alone is not enough)
NEEDS_LISTED = {Intent.exception_details, Intent.investigation_evidence, Intent.forecast_revision, Intent.similar_exceptions,
                Intent.recommendation_evidence, Intent.evidence_conflicts}


@dataclass
class Plan:
    intent: Intent
    dataset: str
    product_id: str | None = None
    location_id: str | None = None
    start_period: str | None = None
    end_period: str | None = None
    tools: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    dataset_switched: bool = False


@dataclass
class Stop:
    kind: str  # clarify | not_found | unsupported
    message: str
    suggestions: list[str] = field(default_factory=list)


def _iso(s: str | None) -> str | None:
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10]).isoformat()
    except ValueError:
        return None


def _top_example(data: DataContext, ds: str) -> str:
    ex = data.exceptions(ds)
    if not ex:
        return ""
    e = ex[0]
    return f"{e.product_id} in {e.location_id}"


def resolve(spec: QuerySpec, session: Session, data: DataContext) -> Plan | Stop:
    intent = spec.intent
    if intent in (Intent.unsupported, Intent.help, Intent.explain_previous):
        return Plan(intent=intent, dataset=session.dataset or "M5")

    available = data.datasets()
    product = normalize_product(spec.product_id)
    # Dataset: explicit > implied by the product > session > M5
    ds = spec.dataset.value if spec.dataset else None
    if product and not ds:
        homes = data.product_dataset(product)
        ds = homes[0] if len(homes) == 1 else None
    if spec.store_id and not ds:
        ds = "FRN"
    ds = ds or session.dataset or "M5"
    if ds not in available:
        return Stop("not_found", f"The {ds.replace('_', ' ').title()} data is not loaded in this workspace.",
                    [f"Ask about the {d} data" for d in available[:2]])
    switched = session.dataset is not None and ds != session.dataset

    # Product: must exist in this dataset; never substituted
    if product:
        if product not in data.products(ds):
            other = [d for d in data.product_dataset(product) if d != ds]
            if other:
                return Stop("not_found", f"{product} belongs to the {other[0]} data, not the {ds} data. Datasets are never combined; "
                                         f"ask again naming {other[0]} if you want that case.")
            ex = _top_example(data, ds)
            listed = len(data.exceptions(ds))
            return Stop("not_found",
                        f"{product} is not in the loaded {ds} data. This workspace holds the {listed} listed exceptions and their forecast "
                        "history only, so I cannot answer about other products." + (f" The top listed exception is {ex}." if ex else ""),
                        ["Show me the top 10 exceptions", "How many products require attention?"])
    elif not switched and (intent in NEEDS_SERIES or (intent == Intent.compare_regions and spec.refers_to_previous)):
        product = session.product_id

    # Location (M5 region or FRN store)
    loc_raw = spec.region if ds == "M5" else (spec.store_id or spec.region)
    loc = normalize_region(loc_raw) if ds == "M5" else normalize_store(loc_raw)
    if loc and ds == "M5" and loc not in M5_REGIONS:
        return Stop("clarify", f"I do not recognise the region \u201c{loc_raw}\u201d. The M5 data has California (CA), Texas (TX) and Wisconsin (WI). Which one?")
    if loc and ds == "FRN" and loc not in data.locations("FRN"):
        return Stop("not_found", f"{loc} is not among the loaded FreshRetailNet benchmark stores.")
    comparison = spec.comparison_target
    if intent == Intent.compare_regions and loc and session.region and loc != session.region and product == session.product_id:
        comparison, loc = loc, session.region  # "compare that with California": keep the current series, compare against CA
    if not loc and product and not switched and product == session.product_id:
        loc = session.region
    if product and not loc:
        locs = data.locations_for(ds, product)
        listed = sorted({e.location_id for e in data.exceptions(ds) if e.product_id == product})
        if len(listed) == 1:
            loc = listed[0]
        elif len(locs) == 1:
            loc = locs[0]
        elif locs and intent != Intent.compare_regions:
            return Stop("clarify", f"{product} has data for {', '.join(locs)}. Which location do you mean?",
                        [f"{product} in {x}" for x in locs])
    if product and loc and loc not in data.locations_for(ds, product):
        return Stop("not_found", f"There is no loaded data for {product} in {loc}. Loaded locations for it: "
                                 f"{', '.join(data.locations_for(ds, product)) or 'none'}.")

    if intent in NEEDS_SERIES and not product:
        ex = _top_example(data, ds)
        return Stop("clarify", "Which product and location do you mean?" + (f" For example the top listed exception, {ex}." if ex else ""),
                    ([f"Why was {ex} flagged?"] if ex else []) + ["Show me the top 10 exceptions"])
    if intent in NEEDS_LISTED and product and loc and data.exception_for(ds, product, loc) is None:
        return Stop("not_found", f"{product} in {loc} has forecast history loaded but is not on this cycle's exception list, so there is no "
                                 "flag, investigation or recommendation for it. I can show its sales against forecast instead.",
                    [f"What happened to sales of {product} in {loc}?"])

    # Periods: ISO and not after the data's as-of week for observed measures
    start, end = _iso(spec.start_period), _iso(spec.end_period)
    if (spec.start_period and not start) or (spec.end_period and not end):
        return Stop("clarify", "I could not read that date. Please give it as YYYY-MM-DD, for example 2016-01-30.")
    notes: list[str] = []
    as_of = data.data_as_of(ds) if ds == "M5" else None
    if as_of and start and start > as_of and intent not in (Intent.scenario,):
        return Stop("clarify", f"The data is observed up to the week of {as_of}; there are no actual sales after that. Pick an earlier period.")
    if start and end and start > end:
        start, end = end, start

    tools = list(TOOLS_FOR.get(intent, []))
    if ds == "SYNTHETIC_APPROVALS":
        tools = ["get_approval_summary"]
    return Plan(intent=intent, dataset=ds, product_id=product, location_id=loc if product or intent == Intent.top_exceptions or intent == Intent.compare_regions else loc,
                start_period=start, end_period=end, tools=tools, notes=notes, dataset_switched=switched)
