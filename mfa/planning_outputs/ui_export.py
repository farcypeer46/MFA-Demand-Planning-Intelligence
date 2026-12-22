"""UI data contract 1.1 (`mfa export-ui`, docs/MFA_UI_Data_Contract.md): read-only files for the separate UI.

1.1 only adds fields and files to 1.0. `--contract 1.0` writes the old layout from the same data. `--contract 1.2` (opt-in,
ADR-045) adds seven investigation fields and their definitions to 1.1; nothing else changes.

The export reads the current Track A planning cycle, the verified development forecasts and the FRN demonstration
investigations. It is written to a temporary folder, validated, and only then swapped in, so a reader sees either the
previous export or the complete new one.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
import secrets
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from mfa import artifacts
from mfa.config import Config, load_config
from mfa.log import get_logger
from mfa.planning_outputs import plan_views as pv
from mfa.planning_outputs.cycle import revision_folder
from mfa.planning_outputs.evidence_run import VerifiedForecast, load_verified_forecast
from mfa.planning_outputs.feasibility import limitations
from mfa.planning_outputs.finance import EXPOSURE_NOTE, PRICE_BASIS, VALUE_LABEL
from mfa.planning_outputs.investigation_checks import UNRESOLVED_PREFIX, inner_status
from mfa.planning_outputs.investigations import (
    InvestigationRecord,
    excluded_case_ids,
    frn_demonstrations,
    frn_history,
    frn_unavailable_reason,
    severity,
)
from mfa.planning_outputs.plan_state import (
    integrity_problems,
    open_work,
    os_user,
    publication_summary,
)
from mfa.planning_outputs.planning_store import (
    APPLIED,
    REVIEW_STATUSES,
    frame,
    now_utc,
    open_store,
    require_current,
)
from mfa.planning_outputs.render import file_name
from mfa.planning_outputs.reviews import REVIEW_TEXT
from mfa.run import git_state, sha256_file

log = get_logger(__name__)
SCHEMA_VERSION = "1.1"
CONTRACTS = ("1.0", "1.1", "1.2")
CSV_COLUMNS: dict[str, list[str]] = {
    "exceptions.csv": ["exception_id", "dataset", "product_id", "location_id", "period", "actual", "forecast",
                       "deviation_pct", "priority", "severity", "status", "investigation_id", "exposure_usd"],
    "forecast_history.csv": ["dataset", "product_id", "location_id", "period", "actual", "forecast", "p10", "p90",
                             "forecast_origin", "model", "track"],
    "decisions.csv": ["decision_id", "exception_id", "dataset", "product_id", "location_id", "baseline", "proposed",
                      "decision", "status", "reason", "owner", "approved_at"],
    "investigation_history.csv": ["investigation_id", "dataset", "product_id", "location_id", "period", "sales",
                                  "baseline", "forecast", "oos_pct", "discount_pct", "peer_median_ratio"],
}  # fmt: skip
# 1.1 additions: always after the 1.0 columns, so a reader of 1.0 keeps working. An empty cell means "not available".
CSV_ADDED: dict[str, list[str]] = {
    "exceptions.csv": ["deviation_units", "exception_reason", "observed_finding", "likely_cause",
                       "recommended_next_step", "responsible_owner", "exception_class", "priority_reason",
                       "ranking_exposure_usd", "forecast_units_ranked", "reference_price", "upside_exposure_usd",
                       "downside_exposure_usd", "exposure_limitation", "adjustment_status", "review_status",
                       "review_reason", "reviewer", "reviewer_role", "reviewed_at", "next_review_date",
                       "evidence_sufficiency"],
    "decisions.csv": ["change_id", "period", "consensus", "change_units", "change_pct", "change_usd",
                      "approval_route", "approval_reason", "approval_status", "proposed_because", "approver_role"],
    "forecast_history.csv": [],
    "investigation_history.csv": [],
}  # fmt: skip
NEW_CSV: dict[str, list[str]] = {
    "decision_history.csv": ["decision_id", "change_id", "exception_id", "dataset", "product_id", "location_id",
                             "period", "decision", "before", "proposed", "after", "reason_code", "explanation",
                             "approver", "approver_role", "decided_at", "audit_id"],
    "review_history.csv": ["review_id", "exception_id", "dataset", "revision", "previous_status", "review_status",
                           "reason", "reviewer", "reviewer_role", "linked_change_ids", "reviewed_at", "audit_id"],
}  # fmt: skip
OVERVIEW_ADDED = ["forecast_origin_week", "exposure_weeks", "publication_summary", "open_work", "rule_limitations",
                  "no_proposal_reason", "suspected_data_errors_not_listed"]  # fmt: skip
INVESTIGATION_ADDED = ["evidence_sufficient", "display_status", "ruleset_version", "arm_version", "prompt_version",
                       "original_verification", "original_verifier_version", "current_verification",
                       "current_verifier_version", "current_verification_source", "verification_failures",
                       "historical_recommendation", "fallback_shown", "peer_comparison", "peer_count", "peers_needed",
                       "conflicts", "evidence_limitations", "evidence_references", "responsible_function",
                       "approval_required", "review_timing", "changes_if"]  # fmt: skip
# 1.2 additions (ADR-045, opt-in): after the 1.1 investigation fields. null = not computed under the rules in force.
INVESTIGATION_ADDED_12 = ["peer_status", "availability_status", "bias_status", "investigated_period_reason",
                          "card_consistency", "evidence_as_of", "claim_verification"]  # fmt: skip
PEER_VALUES = ("regions_shared", "regions_not_shared", "regions_disagree", "localized", "widespread", "mixed",
               "insufficient", "not_checked")  # fmt: skip
AVAILABILITY_VALUES = ("worsened", "improved", "stable", "insufficient", "not_checked")
BIAS_VALUES = ("persistent_over", "persistent_under", "none", "not_assessed")
PERIOD_REASONS = ("as_of_week_deviation", "latest_deviation_in_lookback")
CONSISTENCY_VALUES = ("consistent", "conflicting", "not_assessed")
CARD_PERIODS = ("same_week", "earlier_week")
REVIEW_VALUES = (*REVIEW_STATUSES, "not_applicable")
MONEY = (
    "exposure_usd",
    "ranking_exposure_usd",
    "reference_price",
    "upside_exposure_usd",
    "downside_exposure_usd",
)
TEXT_COLUMNS_NUMERIC = {
    "exceptions.csv": (
        "actual",
        "forecast",
        "deviation_pct",
        "deviation_units",
        "forecast_units_ranked",
        *MONEY,
    ),
    "decisions.csv": ("baseline", "proposed", "consensus", "change_units", "change_pct", "change_usd"),
    "decision_history.csv": ("before", "proposed", "after"),
}


def csv_columns(contract: str) -> dict[str, list[str]]:
    if contract == "1.0":
        return CSV_COLUMNS
    return {f: c + CSV_ADDED[f] for f, c in CSV_COLUMNS.items()} | NEW_CSV


def file_names(contract: str) -> list[str]:
    extra = [] if contract == "1.0" else ["definitions.json"]
    return ["overview.json", *csv_columns(contract), "investigations.json", *extra]


OVERVIEW_KEYS = ["dataset", "evaluation_class", "model", "wape_pct", "bias_pct", "coverage_pct", "series_count",
                 "forecast_horizon_weeks", "eligible_exceptions", "surfaced_exceptions", "pending_decisions",
                 "published_status", "warnings"]  # fmt: skip
INVESTIGATION_KEYS = ["investigation_id", "exception_id", "dataset", "product_id", "location_id", "period", "arm",
                      "model", "verification_status", "source_type", "facts", "supporting_evidence",
                      "contradictory_evidence", "missing_information", "recommendation", "alternatives",
                      "tool_trace"]  # fmt: skip
FORBIDDEN = re.compile(r"/Users/|/home/|[A-Z]:\\\\|sk-ant-|ANTHROPIC_API_KEY|human_eval|blinding_key")


class ExportError(RuntimeError):
    """The export would break the contract; the previous export stays in place."""


def _num(x: Any, digits: int = 4) -> float | None:
    if x is None or pd.isna(x) or not math.isfinite(float(x)):
        return None
    return round(float(x), digits)


def _deviation(actual: Any, forecast: Any) -> float | None:
    a, f = _num(actual, 9), _num(forecast, 9)
    return None if a is None or not f else round(100 * (a - f) / f, 4)


def _difference(actual: Any, forecast: Any) -> float | None:
    a, f = _num(actual, 9), _num(forecast, 9)
    return None if a is None or f is None else round(a - f, 4)


def _severity(deviation_pct: float | None) -> str | None:
    return None if deviation_pct is None else severity(deviation_pct / 100)


# ---------------------------------------------------------------------------------------------------------------- M5
def _m5_history(
    vf: VerifiedForecast, cells: pd.DataFrame, series: set[tuple[str, str]]
) -> list[dict[str, Any]]:
    """Observed weeks with the forecast made one week earlier, then the coming weeks without an actual."""
    res, out = vf.res, []
    pos = {
        (a, b): i
        for i, (a, b) in enumerate(zip(vf.arr.keys["item_id"], vf.arr.keys["state_id"], strict=True))
    }
    base = {"dataset": "M5", "model": "champion", "track": "A"}
    origins = [(o, int(t)) for o, t in enumerate(res.origins) if t + 1 <= vf.T]
    for item, state in sorted(series):
        i = pos[(item, state)]
        for o, t in origins:
            out.append(
                {
                    **base,
                    "product_id": item,
                    "location_id": state,
                    "period": vf.week_start[t + 2],
                    "actual": _num(vf.arr.y_raw[i, t + 1]),
                    "forecast": _num(res.forecasts["champion"][i, o, 0]),
                    "p10": _num(res.p10["champion"][i, o, 0]),
                    "p90": _num(res.p90["champion"][i, o, 0]),
                    "forecast_origin": vf.week_start[t + 1],
                }
            )
    future = cells[[k in series for k in zip(cells["item_id"], cells["state_id"], strict=True)]]
    for r in future.to_dict("records"):
        out.append(
            {
                **base,
                "product_id": r["item_id"],
                "location_id": r["state_id"],
                "period": r["week_start"],
                "actual": None,
                "forecast": _num(r["statistical"]),
                "p10": _num(r["p10"]),
                "p90": _num(r["p90"]),
                "forecast_origin": vf.week_start[vf.T + 1],
            }
        )
    return sorted(out, key=lambda r: (r["product_id"], r["location_id"], r["period"]))


def _sufficiency(text: Any) -> str:
    """How far the investigation of an exception got, from its display status."""
    t = inner_status(text)  # an unresolved card disagreement is shown by card_consistency (1.2), not here
    if not t.startswith("Rule-based"):
        return "not_investigated"
    if "NOT A CONCLUSION" in t:
        return "conflicting"
    return "insufficient" if "NO CONCLUSION" in t or "INSUFFICIENT" in t else "sufficient"


def _m5_exceptions(e: pd.DataFrame, period: str, weeks: int, range_limit: float) -> list[dict[str, Any]]:
    out = []
    for r in e.to_dict("records"):
        dev = _deviation(r["last_actual"], r["last_forecast"])
        out.append(
            {
                "exception_id": r["exception_id"],
                "dataset": "M5",
                "product_id": r["item_id"],
                "location_id": r["state_id"],
                "period": period,
                "actual": _num(r["last_actual"]),
                "forecast": _num(r["last_forecast"]),
                "deviation_pct": dev,
                "priority": int(r["priority_rank"]),
                "severity": _severity(dev),
                "status": r["incident_status"],
                "investigation_id": r["investigation_id"],
                "exposure_usd": _num(r["total_exposure_usd"], 2),
                "deviation_units": _difference(r["last_actual"], r["last_forecast"]),
                "exception_reason": r["why_flagged"],
                "observed_finding": r["observed_pattern"],
                "likely_cause": r["likely_reason"],
                "recommended_next_step": r["next_step"],
                "responsible_owner": r["owner"],
                "exception_class": r["exception_class"],
                "priority_reason": pv.priority_reason(r, weeks),
                "ranking_exposure_usd": _num(r["ranking_exposure_usd"], 2),
                "forecast_units_ranked": _num(r["forecast_units_ranked"], 2),
                "reference_price": _num(r["reference_price"]),
                "upside_exposure_usd": _num(r["upside_exposure_usd"], 2),
                "downside_exposure_usd": _num(r["downside_exposure_usd"], 2),
                "exposure_limitation": pv.range_note(r, range_limit),
                "adjustment_status": r["adjustment_status"],
                "review_status": r["review_status"],
                "review_reason": r["review_reason"],
                "reviewer": r["reviewer"],
                "reviewer_role": r["reviewer_role"],
                "reviewed_at": r["reviewed_utc"],
                "next_review_date": None,  # no date is ever agreed in the data; never invented
                "evidence_sufficiency": _sufficiency(r["investigation_status"]),
            }
        )
    return out


def _m5_decisions(p: pd.DataFrame, d: pd.DataFrame, draft: dict[Any, float]) -> list[dict[str, Any]]:
    """Every proposal once: its human decision if there is one, otherwise its current state."""
    human = {r["change_id"]: r for r in d[d["decision"] != "Rollback"].to_dict("records")}
    out = []
    for r in p.to_dict("records"):
        h = human.get(r["change_id"])
        applied = h is not None and h["decision"] in ("Approve", "Edit") and r["status"] in APPLIED
        out.append(
            {
                "decision_id": h["decision_id"] if h else r["change_id"],
                "exception_id": r["exception_id"],
                "dataset": "M5",
                "product_id": r["item_id"],
                "location_id": r["state_id"],
                "baseline": _num(r["before"]),
                "proposed": _num(r["proposed"]),
                "decision": h["decision"].lower() if h else None,
                "status": r["status"],
                "reason": (h["reason_code"] or h["explanation"]) if h else r["why_change"],
                "owner": h["approver"]
                if h
                else pv.LEVEL_TEXT.get(0 if pd.isna(r["tier"]) else int(r["tier"])),
                "approved_at": h["decided_utc"] if h and applied else None,
                "change_id": r["change_id"],
                "period": str(r["week_start"])[:10],
                "consensus": _num(draft[(r["item_id"], r["state_id"], int(r["week_idx"]))]),
                "change_units": _num(r["change_units"]),
                "change_pct": None if pd.isna(r["change_pct"]) else _num(100 * r["change_pct"]),
                "change_usd": _num(r["change_usd"], 2),
                "approval_route": r["route"],
                "approval_reason": r["policy_reasons"],
                "approval_status": r["status_text"],
                "proposed_because": r["why_change"],
                "approver_role": h["approver_role"] if h else None,
            }
        )
    return out


def _decision_history(d: pd.DataFrame) -> list[dict[str, Any]]:
    """Every human decision ever taken in this cycle, undone ones included."""
    return [
        {
            **{k: r[k] for k in ("decision_id", "change_id", "exception_id", "reason_code", "explanation", "approver",
                                 "approver_role", "audit_id")},
            "dataset": "M5",
            "product_id": r["item_id"],
            "location_id": r["state_id"],
            "period": str(r["week_start"])[:10],
            "decision": r["decision"].lower(),
            "before": _num(r["before"]),
            "proposed": _num(r["proposed"]),
            "after": _num(r["after"]),
            "decided_at": r["decided_utc"],
        }
        for r in d.to_dict("records")
    ]  # fmt: skip


def _review_history(d: pd.DataFrame) -> list[dict[str, Any]]:
    return [
        {
            **{k: r[k] for k in ("exception_id", "revision", "previous_status", "reason", "reviewer", "reviewer_role",
                                 "audit_id")},
            "review_id": f"REV-{r['audit_id']}",
            "dataset": "M5",
            "review_status": r["disposition"],
            "linked_change_ids": "; ".join(json.loads(r["linked_change_ids"])) if r["linked_change_ids"] else None,
            "reviewed_at": r["recorded_utc"],
        }
        for r in d.to_dict("records")
    ]  # fmt: skip


def definitions() -> dict[str, Any]:
    """What each number means, its unit and its limits, so a reader never has to guess."""
    from mfa.investigation.evidence import METRICS

    def m(
        name: str, unit: str, text: str, basis: str | None = None, limits: str | None = None
    ) -> dict[str, Any]:
        return {
            "metric": name,
            "unit": unit,
            "definition": text,
            "valuation_basis": basis,
            "limitations": limits,
        }

    price = f"{VALUE_LABEL}. {PRICE_BASIS}."
    return {
        "metrics": [
            m("upside_exposure_usd", "USD", "Sum over the exposure weeks of max(P90 - draft plan, 0) x price", price,
              EXPOSURE_NOTE),
            m("downside_exposure_usd", "USD", "Sum over the exposure weeks of max(draft plan - P10, 0) x price", price,
              EXPOSURE_NOTE),
            m("exposure_usd", "USD", "Upside + downside against the current draft", price, EXPOSURE_NOTE),
            m("ranking_exposure_usd", "USD", "Exposure when the cycle was made; it fixes the rank", price,
              "Not updated by later decisions, so the list order never moves within a cycle."),
            m("deviation_units", "units", "Actual - forecast, last known week, forecast made one week earlier"),
            m("deviation_pct", "percent", "100 x (actual - forecast) / forecast", None, "Empty for a zero forecast."),
            m("wape_pct", "percent", "100 x sum of absolute misses / sum of sales", None,
              "Development backtest, not unseen weeks."),
            m("bias_pct", "percent", "100 x sum of (forecast - sales) / sum of sales. Positive = forecast too high"),
            m("coverage_pct", "percent", "Share of sales inside the P10-P90 range. Target 80", None,
              "An average. Large sellers can be worse: see exposure_limitation."),
            m("change_usd", "USD", "Absolute change in units x price", price, "Empty without a price."),
            m("frn_sales", "normalized index", "FreshRetailNet sales are normalized", None,
              "Not units and never valued in dollars."),
        ],
        "evidence": [
            {"metric": k.replace("_", " "), "unit": v.unit, "definition": v.description} for k, v in METRICS.items()
        ],
        "review_status": dict.fromkeys(REVIEW_VALUES, "") | {**REVIEW_TEXT, "not_applicable": "Not part of the plan"},
        "exception_class": list(pv.CLASS_TEXT.values()),
    }  # fmt: skip


INVESTIGATION_FIELDS_12: dict[str, dict[str, Any]] = {
    "peer_status": {
        "values": list(PEER_VALUES),
        "definition": "Comparison with other regions (M5) or comparable stores (FreshRetailNet), as computed from the "
        "investigation's own evidence. M5 has two other regions at most: regions_* values are limited evidence.",
        "null": "Not computed under the rules of a recorded AI answer.",
    },
    "availability_status": {
        "values": list(AVAILABILITY_VALUES),
        "definition": "Out-of-stock share in the investigated week against the 4 weeks before (M5: suspected-stockout "
        "ESTIMATE, not a recorded stockout).",
        "null": "Not computed under the rules of a recorded AI answer.",
    },
    "bias_status": {
        "values": list(BIAS_VALUES),
        "definition": "status: persistent_over (forecast above sales in 4 straight weeks, |bias| >= 20%), "
        "persistent_under, none (measured, condition not met), not_assessed (fewer than 4 weeks). bias_ratio = "
        "sum(F - A) / sum(A) over the 4 weeks, never capped; bias_units = sum(F - A); units_sold_4wk = sum(A); "
        "low_base = units_sold_4wk < 8 (4 x min_forecast_volume), display only, M5 only (null for FreshRetailNet, whose "
        "quantities are normalized, not units); evidence_ids cite the records.",
        "null": "Not computed under the rules of a recorded AI answer.",
    },
    "investigated_period_reason": {
        "values": list(PERIOD_REASONS),
        "definition": "reason: as_of_week_deviation (the card week itself deviated) or latest_deviation_in_lookback "
        "(the latest deviating week of the last 4 was investigated). investigated_week and card_week are ISO week-end "
        "dates; card_week_sales_to_forecast = card-week sales / lag-1 forecast; trigger = the exception code behind a "
        "change-type step (E4, E5, E9) when the weeks differ; trigger_holds_at_card_week false = the step was changed "
        "to monitoring.",
        "null": "FreshRetailNet benchmark investigations (no exception card).",
    },
    "card_consistency": {
        "values": list(CONSISTENCY_VALUES),
        "definition": "card_cause = the exception card's rule-table cause, a screening signal (card_cause_role), never "
        "an established cause. cause: consistent / conflicting / not_assessed (event, price and other causes the "
        "investigator does not test). period: same_week or earlier_week. unresolved = conflicting: the "
        "recommendation is not authoritative, no proposal is generated and a planner must review it. "
        "recommendation_authoritative = evidence sufficient, no internal conflict and not unresolved.",
        "null": "FreshRetailNet benchmark investigations (no exception card).",
    },
    "evidence_as_of": {
        "definition": "case_cutoff = last date the investigation may read; last_observation = latest week-end of "
        "observed data cited; latest_forecast_origin = latest forecast origin read.",
        "null": "Not computed under the rules of a recorded AI answer.",
    },
    "claim_verification": {
        "values": ["verified", "rejected"],
        "definition": "verifier_version and state (accepted / repaired) of the displayed result; per finding: "
        "verified, or rejected with its failure kinds. text_repaired = free text replaced by the deterministic "
        "rendering. Technical verification of evidence, not business accuracy.",
        "null": "Not computed under the rules of a recorded AI answer.",
    },
}


# --------------------------------------------------------------------------------------------------------------- FRN
def _frn_exceptions(recs: list[InvestigationRecord], hist: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for r in recs:
        if r.arm != "B":
            continue
        start = r.period.split("/")[0]
        w = next(h for h in hist if h["investigation_id"] == r.investigation_id and h["period"] == start)
        dev = _deviation(w["sales"], w["forecast"])
        out.append(
            {
                "exception_id": r.exception_id,
                "dataset": "FRN",
                "product_id": r.product_id,
                "location_id": r.location_id,
                "period": start,
                "actual": _num(w["sales"]),
                "forecast": _num(w["forecast"]),
                "deviation_pct": dev,
                "priority": None,
                "severity": _severity(dev),
                "status": "development demonstration",
                "investigation_id": r.investigation_id,
                "exposure_usd": None,
                **dict.fromkeys(CSV_ADDED["exceptions.csv"]),
                "deviation_units": _difference(w["sales"], w["forecast"]),
                "exception_reason": "Development demonstration case",
                "observed_finding": r.explanations[0].statement if r.explanations else None,
                "recommended_next_step": r.recommendation,
                "responsible_owner": r.responsible_function,
                "priority_reason": "Not ranked: normalized sales have no dollar value",
                "exposure_limitation": "Not available: normalized sales have no dollar value",
                "adjustment_status": "Not applicable: benchmark data never enters the plan",
                "review_status": "not_applicable",
                "evidence_sufficiency": _sufficiency(r.display_status),
            }
        )
    return out


def _frn_series_history(hist: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "dataset": "FRN",
            "product_id": h["product_id"],
            "location_id": h["location_id"],
            "period": h["period"],
            "actual": _num(h["sales"]),
            "forecast": _num(h["forecast"]),
            "p10": None,
            "p90": None,
            "forecast_origin": h["forecast_origin"],
            "model": "frn_benchmark_forecast" if _num(h["forecast"]) is not None else None,
            "track": None,
        }
        for h in hist
    ]


def _investigation(r: InvestigationRecord) -> dict[str, Any]:
    d = r.model_dump()
    d["supporting_evidence"] = d["explanations"] or d["supporting_evidence"]
    d["fallback_shown"] = r.source_type == "recorded_fallback"
    return {k: d[k] for k in investigation_keys("1.2")}


def investigation_keys(contract: str) -> list[str]:
    if contract == "1.0":
        return INVESTIGATION_KEYS
    return [*INVESTIGATION_KEYS, *INVESTIGATION_ADDED, *(INVESTIGATION_ADDED_12 if contract == "1.2" else [])]


def collect(
    cfg: Config, frn_cfg: Config | None = None
) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]], list[dict[str, Any]], dict[str, Any]]:
    """(overview, csv rows by file, investigations, manifest fields) from validated sources only.

    `frn_cfg`: where the FRN benchmark files are read (default: the planning root). A SYNTHETIC sandbox has no FRN
    benchmark of its own; the demonstration package reads it from the repository instead of copying it."""
    frn_cfg = frn_cfg or cfg
    warnings: list[str] = []
    with open_store(cfg, "A", read_only=True) as con:
        cyc = require_current(con)
        if problems := integrity_problems(con, cyc, cfg.policy):
            raise ExportError("the planning state is not consistent: " + "; ".join(problems))
        run_id, c = cyc["run_id"], cyc["context"]
        pop = pv.population(con, run_id)
        exc = pv.exceptions_view(con, run_id, materiality=cfg.policy.tiers.tier0_max_usd)
        cells = pv.plan_cells(con, run_id)
        draft = {
            (a, b, int(w)): float(x)
            for a, b, w, x in zip(
                cells["item_id"], cells["state_id"], cells["week_idx"], cells["draft"], strict=True
            )
        }
        taken = pv.decisions_view(con, run_id)
        decisions = _m5_decisions(pv.proposals_view(con, run_id), taken, draft)
        reviews = frame(con, "SELECT * FROM exception_reviews WHERE run_id = ? ORDER BY seq", [run_id])
        summary = publication_summary(con, cyc)
        m5_recs = [
            InvestigationRecord.model_validate(
                {k: v for k, v in r.items() if k != "review_text"} | {"human_decision": None}
            )
            for r in pv.investigations_view(con, run_id)
        ]
        status = pv.published_status(con, cyc)
    vf = load_verified_forecast(cfg, "A", int(cyc["as_of_week_idx"]))
    if (vf.run_id, vf.result_sha256) != (c["evidence_run_id"], c["evidence_result_sha256"]):
        raise ExportError("the forecasting evidence changed after this cycle was made: run `mfa cycle` again")
    as_of = vf.week_start[int(cyc["as_of_week_idx"])]
    series = set(zip(exc["item_id"], exc["state_id"], strict=True))
    m = c["metrics"]["champion"]
    if unpriced := int(exc["reference_price"].isna().sum()):
        warnings.append(f"{unpriced} surfaced exception(s) have no price; their exposure is empty, not zero.")
    warnings += [
        "Performance is a development backtest on weeks used to build the method; no unseen-week result exists.",
        "Dollar values are a retail sell-out value proxy, not losses, revenue or savings.",
        "Approver names are self-declared and not authenticated.",
    ]
    rows: dict[str, list[dict[str, Any]]] = {
        "exceptions.csv": _m5_exceptions(
            exc, as_of, int(c["exposure_weeks"]), cfg.settings.cycle.range_miss_alert
        ),
        "forecast_history.csv": _m5_history(vf, cells, series),
        "decisions.csv": decisions,
        "investigation_history.csv": [],
        "decision_history.csv": _decision_history(taken),
        "review_history.csv": _review_history(reviews),
    }
    recs, datasets = list(m5_recs), ["M5"]
    if reason := frn_unavailable_reason(frn_cfg):
        warnings.append(f"FRN benchmark not included: {reason}.")
    else:
        frn = frn_demonstrations(frn_cfg)
        hist_df = frn_history(frn_cfg)
        for col in ("discount_pct", "peer_median_ratio", "forecast", "oos_pct", "sales"):
            if col not in hist_df:
                hist_df[col] = np.nan
        hist = [{str(k): v for k, v in r.items()} for r in hist_df.to_dict("records")]
        rows["exceptions.csv"] += _frn_exceptions(frn, hist)
        rows["forecast_history.csv"] += _frn_series_history(hist)
        rows["investigation_history.csv"] = [_history_row(h, hist) for h in hist]
        recs += frn
        datasets.append("FRN")
    overview = {
        "dataset": "M5",
        "evaluation_class": c["evaluation_class"],
        "model": "champion",
        "wape_pct": _num(100 * m["wape"]),
        "bias_pct": _num(100 * m["bias"]),
        "coverage_pct": _num(100 * m["coverage"]),
        "series_count": pop["series"],
        "forecast_horizon_weeks": int(c["horizon"]),
        "eligible_exceptions": pop["eligible_exceptions"],
        "surfaced_exceptions": pop["surfaced_exceptions"],
        "pending_decisions": pop["outstanding_decisions"],
        "published_status": status,
        "warnings": warnings,
        "forecast_origin_week": as_of,
        "exposure_weeks": int(c["exposure_weeks"]),
        "publication_summary": summary,
        "open_work": open_work(summary) if cyc["plan_state"] == "DRAFT" else [],
        "rule_limitations": limitations(c.get("rule_checks", [])),
        "no_proposal_reason": pv.no_proposal_reason(cyc, pop),
        "suspected_data_errors_not_listed": pop["suspected_data_errors_not_listed"],
    }
    book = revision_folder(cfg, run_id, int(cyc["revision"])) / file_name(
        cyc, artifacts.PLANNER_WORKBOOK, ".xlsx"
    )
    if not book.is_file():
        raise ExportError("the current planner workbook is missing: run `mfa recover`")
    head = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "source_commit": git_state(cfg.root)["revision"] or git_state(Path(__file__).parent)["revision"],
        "generated_at": now_utc(),
        "data_as_of": as_of,
        "datasets": datasets,
        "live_ai": False,
        "planning_workbook": {
            "file": book.relative_to(cfg.root).as_posix(),
            "sha256": sha256_file(book),
            "revision": int(cyc["revision"]),
            "track": "A",
            "forecast_run_id": vf.run_id,
            "policy_version": cyc["policy_version"],
        },
    }
    return overview, rows, [_investigation(r) for r in recs], head


def _history_row(h: dict[str, Any], hist: list[dict[str, Any]]) -> dict[str, Any]:
    """`baseline` = mean sales of the four weeks before, empty when fewer than four are in the investigation window."""
    before = [
        x["sales"]
        for x in hist
        if x["investigation_id"] == h["investigation_id"] and x["period"] < h["period"]
    ]
    last4 = [v for v in before[-4:] if _num(v) is not None]
    return {
        **{k: h[k] for k in ("investigation_id", "dataset", "product_id", "location_id", "period")},
        "sales": _num(h["sales"]),
        "baseline": _num(float(np.mean(last4))) if len(last4) == 4 else None,
        "forecast": _num(h["forecast"]),
        "oos_pct": _num(h["oos_pct"]),
        "discount_pct": _num(h["discount_pct"]),
        "peer_median_ratio": _num(h["peer_median_ratio"]),
    }


# ------------------------------------------------------------------------------------------------ validate and publish
def _to_csv(cols: list[str], rows: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    wr = csv.DictWriter(buf, cols, lineterminator="\n", extrasaction="raise")
    wr.writeheader()
    known = {k for c in (*csv_columns(SCHEMA_VERSION).values(),) for k in c}
    for r in rows:
        if extra := set(r) - known:
            raise ExportError(f"unknown export column(s): {', '.join(sorted(extra))}")
        wr.writerow(
            {
                k: "" if v is None or (isinstance(v, float) and math.isnan(v)) else v
                for k in cols
                for v in (r[k],)
            }
        )
    return buf.getvalue()


def validate_export(folder: Path, excluded: set[str]) -> list[str]:
    """Problems of an export folder, judged from the files alone (also used by the tests)."""
    out: list[str] = []
    try:
        contract = str(json.loads((folder / "manifest.json").read_text())["schema_version"])
    except (OSError, ValueError, KeyError, TypeError):
        return ["manifest.json is missing or has no schema version"]
    if contract not in CONTRACTS:
        return [f"unknown contract version '{contract}'"]
    FILES, columns, new = file_names(contract), csv_columns(contract), contract != "1.0"
    ov_keys = OVERVIEW_KEYS + (OVERVIEW_ADDED if new else [])
    inv_keys = investigation_keys(contract)
    missing = [f for f in ("manifest.json", *FILES) if not (folder / f).is_file()]
    if missing:
        return [f"missing file(s): {', '.join(missing)}"]
    text = {f: (folder / f).read_text() for f in ("manifest.json", *FILES)}
    man, ov, inv = (json.loads(text[f]) for f in ("manifest.json", "overview.json", "investigations.json"))
    need = {
        "schema_version",
        "run_id",
        "source_commit",
        "generated_at",
        "data_as_of",
        "datasets",
        "live_ai",
        "files",
    }
    if not need <= set(man) or man["live_ai"] is not False:
        out.append("manifest fields or versions are wrong")
    out += [f"{f}: hash differs from the manifest" for f in FILES
            if man.get("files", {}).get(f, {}).get("sha256") != sha256_file(folder / f)]  # fmt: skip
    if list(ov) != ov_keys or ov["dataset"] not in PRIMARY_DATASETS:
        out.append("overview fields are wrong")
    primary = ov.get("dataset")  # M5, or SYNTHETIC for a synthetic demonstration export (B3)
    if primary == "SYNTHETIC" and ov.get("evaluation_class") != SANDBOX_CLASS:
        out.append("a SYNTHETIC export must come from a SYNTHETIC-SANDBOX run")
    data = {f: pd.read_csv(folder / f, dtype=str, keep_default_na=False) for f in columns}
    for f, cols in columns.items():
        if list(data[f].columns) != cols:
            out.append(f"{f}: columns differ from the contract")
        elif not set(data[f]["dataset"]) <= set(man["datasets"]):
            out.append(f"{f}: unknown dataset")
    if out:
        return out
    exc, hist, dec = data["exceptions.csv"], data["forecast_history.csv"], data["decisions.csv"]
    if exc["exception_id"].duplicated().any() or dec["decision_id"].duplicated().any():
        out.append("repeated exception or decision id")
    if (exc.loc[exc["dataset"] == "FRN", "exposure_usd"] != "").any():
        out.append("FRN rows must not carry a dollar value")
    if not set(dec["exception_id"]) - {""} <= set(exc["exception_id"]):
        out.append("a decision points to an unknown exception")
    if new:
        out += _validate_added(data, inv)
    if contract == "1.2" and all(list(r) == inv_keys for r in inv):
        out += _validate_12(inv)
    if (dec["dataset"] != primary).any():
        out.append(f"only {primary} has decisions")
    if (hist.loc[hist["dataset"] == primary, "track"] != "A").any():
        out.append(f"{primary} history must be Track A")
    if hist.duplicated(["dataset", "product_id", "location_id", "period"]).any():
        out.append("repeated history row")
    late = hist[(hist["dataset"] == primary) & (hist["actual"] != "") & (hist["period"] > man["data_as_of"])]
    if len(late):
        out.append("an actual after the as-of week")
    for f in columns:
        for col in ("period", "forecast_origin"):
            if col in data[f] and not data[f][col].str.fullmatch(r"(\d{4}-\d\d-\d\d)?").all():
                out.append(f"{f}: {col} is not an ISO date")
    ids = [r.get("investigation_id") for r in inv]
    if any(list(r) != inv_keys for r in inv) or len(ids) != len(set(ids)):
        out.append("investigation fields are wrong or ids repeat")
    else:
        for r in inv:
            if r["source_type"] not in ("deterministic", "recorded_ai", "recorded_fallback"):
                out.append(f"{r['investigation_id']}: unknown source type")
            if (r["source_type"] == "deterministic") != (r["model"] is None):
                out.append(f"{r['investigation_id']}: source type and model disagree")
            if r["dataset"] in PRIMARY_DATASETS and r["source_type"] != "deterministic":
                out.append(f"{r['investigation_id']}: no AI investigation of {r['dataset']} exists")
        known = set(exc["exception_id"])
        if not {r["exception_id"] for r in inv} <= known:
            out.append("an investigation points to an unknown exception")
        if not set(exc["investigation_id"]) - {""} <= set(ids):
            out.append("an exception points to an unknown investigation")
    whole = "\n".join(text.values())
    if hit := sorted(x for x in excluded if x in whole):
        out.append(f"evaluation case(s) in the export: {', '.join(hit[:3])}")
    series = {tuple(re.findall(r"\d+", x)[:2]) for x in excluded}  # (store, product) of evaluation cases
    for f in columns:
        for r in data[f][data[f]["dataset"] == "FRN"].itertuples():
            key = (str(r.location_id).removeprefix("store_"), str(r.product_id).removeprefix("product_"))
            if key in series:
                out.append(f"{f}: an evaluation series is in the export")
                break
    if FORBIDDEN.search(whole) or re.search(rf"\b{re.escape(os_user())}\b", whole):
        out.append("a local path, user name or credential marker is in the export")
    return out


def _validate_added(data: dict[str, pd.DataFrame], inv: list[dict[str, Any]]) -> list[str]:
    """Rules of the 1.1 fields: values, types, keys between files, and no dollar value on normalized data."""
    exc, dec = data["exceptions.csv"], data["decisions.csv"]
    hist, rev = data["decision_history.csv"], data["review_history.csv"]
    out = []
    for f, cols in TEXT_COLUMNS_NUMERIC.items():
        for c in cols:
            v = data[f][c]
            if pd.to_numeric(v[v != ""], errors="coerce").isna().any():
                out.append(f"{f}: {c} holds text that is not a number")
    if not set(exc["review_status"]) <= set(REVIEW_VALUES):
        out.append("exceptions.csv: unknown review status")
    frn = exc[exc["dataset"] == "FRN"]
    if any((frn[c] != "").any() for c in MONEY):
        out.append("FRN rows must not carry a dollar value")
    if (frn["review_status"] != "not_applicable").any():
        out.append("FRN rows have no planner review")
    reviewed = exc["review_status"].isin(["pending_review", "not_applicable"])
    if ((exc["reviewer"] == "") != reviewed).any():
        out.append("exceptions.csv: a review without its reviewer, or a reviewer without a review")
    if (
        rev["review_id"].duplicated().any()
        or hist["decision_id"].duplicated().any()
        or dec["change_id"].duplicated().any()
    ):
        out.append("repeated review, decision or change id")
    if not set(rev["exception_id"]) <= set(exc["exception_id"]):
        out.append("a review points to an unknown exception")
    if not set(hist["change_id"]) <= set(dec["change_id"]):
        out.append("a decision in the history points to an unknown change")
    for r in inv:
        shown_ai = r["source_type"] == "recorded_ai"
        if shown_ai and r["current_verification"] == "rejected":
            out.append(f"{r['investigation_id']}: a currently rejected AI answer is shown as accepted")
        if r["fallback_shown"] != (r["source_type"] == "recorded_fallback"):
            out.append(f"{r['investigation_id']}: fallback flag and source type disagree")
    return out


def _validate_12(inv: list[dict[str, Any]]) -> list[str]:
    """Rules of the 1.2 fields (ADR-045): allowed values, presence by dataset and source, and an unresolved disagreement
    never shown as authoritative."""
    out = []
    for r in inv:
        i, m5 = r["investigation_id"], r["dataset"] in PRIMARY_DATASETS
        computed = (
            r["source_type"] != "recorded_ai"
        )  # a recorded AI answer keeps the rules it was verified with
        if computed and any(r[k] is None for k in ("peer_status", "availability_status", "bias_status",
                                                   "evidence_as_of", "claim_verification")):  # fmt: skip
            out.append(f"{i}: a 1.2 status field is missing")
            continue
        if r["peer_status"] is not None and r["peer_status"] not in PEER_VALUES:
            out.append(f"{i}: unknown peer_status")
        if r["availability_status"] is not None and r["availability_status"] not in AVAILABILITY_VALUES:
            out.append(f"{i}: unknown availability_status")
        if r["bias_status"] is not None and r["bias_status"]["status"] not in BIAS_VALUES:
            out.append(f"{i}: unknown bias_status")
        p, c = r["investigated_period_reason"], r["card_consistency"]
        if m5 and (p is None or c is None):
            out.append(f"{i}: an M5 investigation needs its period reason and card consistency")
            continue
        if not m5 and (p is not None or c is not None):
            out.append(f"{i}: a benchmark investigation has no exception card")
            continue
        if p is not None and p["reason"] not in PERIOD_REASONS:
            out.append(f"{i}: unknown investigated_period_reason")
        if c is not None:
            if c["cause"] not in CONSISTENCY_VALUES or c["period"] not in CARD_PERIODS:
                out.append(f"{i}: unknown card_consistency value")
            if c["unresolved"] != (c["cause"] == "conflicting"):
                out.append(f"{i}: card_consistency.unresolved disagrees with its cause")
            if c["unresolved"] and (
                c["recommendation_authoritative"] or not r["display_status"].startswith(UNRESOLVED_PREFIX)
            ):
                out.append(f"{i}: an unresolved disagreement is shown as authoritative")
        cv = r["claim_verification"]
        if cv is not None and any(f["status"] not in ("verified", "rejected") for f in cv["findings"]):
            out.append(f"{i}: unknown claim verification status")
    return out


def _check_target(cfg: Config, target: Path) -> None:
    ui = (cfg.root / "ui").resolve()
    if target == ui or ui in target.parents:
        raise ExportError("the export never writes into ui/")
    if target.exists() and any(target.iterdir()):
        try:
            ours = "schema_version" in json.loads((target / "manifest.json").read_text())
        except (OSError, ValueError):
            ours = False
        if not ours:
            raise ExportError("the output folder holds other files; choose an empty folder")


# Owner decision 2026-12-22 (B3): a synthetic demonstration export can say so. The planning dataset code is M5 unless the
# caller asks for SYNTHETIC, which is allowed only for a SYNTHETIC-SANDBOX run (real data is never relabelled).
PRIMARY_DATASETS = ("M5", "SYNTHETIC")
SANDBOX_CLASS = artifacts.SANDBOX_CLASS


def relabel_dataset(
    code: str,
    overview: dict[str, Any],
    rows: dict[str, list[dict[str, Any]]],
    inv: list[dict[str, Any]],
    head: dict[str, Any],
) -> None:
    """Give the planning rows the requested dataset code (in place). M5 changes nothing; FRN rows are never touched."""
    if code not in PRIMARY_DATASETS:
        raise ExportError(f"dataset code must be one of {', '.join(PRIMARY_DATASETS)}")
    if code == "M5":
        return
    if overview["evaluation_class"] != SANDBOX_CLASS:
        raise ExportError(
            f"dataset code {code} is only for a {SANDBOX_CLASS} run; this run is {overview['evaluation_class']}"
        )
    for r in [overview, *inv, *(x for f in rows.values() for x in f)]:
        if r.get("dataset") == "M5":
            r["dataset"] = code
            for k, v in r.items():  # ids built from the dataset code (INV-B-M5-...) carry the new code
                if k.endswith("_id") and isinstance(v, str):
                    r[k] = DATASET_TOKEN.sub(code, v)
            if left := _strings_with(r, "M5"):
                raise ExportError(f"a {code} row still names M5: {left[:3]}")
    head["datasets"] = [code if d == "M5" else d for d in head["datasets"]]


DATASET_TOKEN = re.compile(r"(?<=-)M5(?=-)")


def _strings_with(x: Any, token: str) -> list[str]:
    """Every string inside a row (nested lists and objects included) that contains the token."""
    if isinstance(x, str):
        return [x] if token in x else []
    if isinstance(x, dict):
        return [s for v in x.values() for s in _strings_with(v, token)]
    if isinstance(x, list):
        return [s for v in x for s in _strings_with(v, token)]
    return []


def export_ui(
    cfg: Config,
    out: Path | None = None,
    contract: str = SCHEMA_VERSION,
    dataset_code: str = "M5",
    frn_root: Path | None = None,
) -> dict[str, Any]:
    if contract not in CONTRACTS:
        raise ExportError(f"contract must be one of {', '.join(CONTRACTS)}")
    target = (out or cfg.path("runs") / "ui_export" / "current").resolve()
    _check_target(cfg, target)
    frn_cfg = None if frn_root is None else load_config(root=frn_root.resolve())
    overview, rows, inv, head = collect(cfg, frn_cfg)
    relabel_dataset(dataset_code, overview, rows, inv, head)
    columns, defs = csv_columns(contract), definitions()
    if contract == "1.0":
        overview = {k: overview[k] for k in OVERVIEW_KEYS}
    if contract == "1.2":
        defs["investigation_fields"] = INVESTIGATION_FIELDS_12
    inv = [{k: r[k] for k in investigation_keys(contract)} for r in inv]
    head["schema_version"] = contract
    content = {"overview.json": json.dumps(overview, indent=2, allow_nan=False)}
    content |= {f: _to_csv(c, rows[f]) for f, c in columns.items()}
    content["investigations.json"] = json.dumps(inv, indent=1, allow_nan=False)
    content["definitions.json"] = json.dumps(defs, indent=1, allow_nan=False)
    content = {f: content[f] for f in file_names(contract)}
    counts = {"overview.json": 1, **{f: len(rows[f]) for f in columns}, "investigations.json": len(inv)}
    counts |= {"definitions.json": len(defs["metrics"]) + len(defs["evidence"])}
    stamp = secrets.token_hex(4)
    tmp = target.with_name(f".{target.name}.{stamp}.partial")
    tmp.mkdir(parents=True)
    for f, body in content.items():
        (tmp / f).write_text(body)
    head["files"] = {f: {"sha256": sha256_file(tmp / f), "rows": counts[f]} for f in content}
    (tmp / "manifest.json").write_text(json.dumps(head, indent=2, allow_nan=False))
    fc = frn_cfg or cfg
    excluded = excluded_case_ids(fc.root) if frn_unavailable_reason(fc) is None else set()
    if problems := validate_export(tmp, excluded):
        raise ExportError("Export refused, the previous one is unchanged: " + "; ".join(problems))
    _swap(tmp, target, stamp)
    counts = {f: counts[f] for f in content}
    log.info("ui_export_written", rows=counts)
    shown = target.relative_to(cfg.root) if target.is_relative_to(cfg.root) else target
    return {"folder": str(shown), "path": target, "rows": counts}


def _swap(tmp: Path, target: Path, stamp: str) -> None:
    """Publish by rename. The replaced export stays next to it as `<name>.previous-<id>`."""
    if not target.exists():
        tmp.rename(target)
        return
    old = target.with_name(f"{target.name}.previous-{stamp}")
    target.rename(old)
    try:
        tmp.rename(target)
    except OSError:
        old.rename(target)
        raise
