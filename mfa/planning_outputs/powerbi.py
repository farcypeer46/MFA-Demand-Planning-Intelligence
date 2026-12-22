"""Power BI-ready dataset (P4-10, ADR-037): a star schema with a stated grain per table, plus its own data
dictionary, relationships and DAX. It is a dataset, not a dashboard.

The earlier workbook stacked seven views of the same sales in one sheet, so any sum counted sales up to seven times.
Here each fact has one grain, accuracy is stored as additive parts (never as percentages), and observed sales have
their own table, so sales are counted once.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from mfa.data_contracts.ids import dept_of
from mfa.demand_forecasting.tracks import model_track
from mfa.planning_outputs import plan_views as pv
from mfa.planning_outputs.finance import EXPOSURE_NOTE, PRICE_BASIS, VALUE_LABEL
from mfa.planning_outputs.planning_store import frame
from mfa.planning_outputs.sop_onepager import MODEL_NAME

TABLES: dict[str, tuple[str, str]] = {
    "dim_department": ("one row per department", "dept_id"),
    "dim_product": ("one row per product", "item_id"),
    "dim_region": ("one row per customer region", "state_id"),
    "dim_week": ("one row per week", "week_idx"),
    "dim_model": ("one row per forecasting model", "model"),
    "dim_cycle": ("one row: the cycle, its forecast version, track and plan status", "run_id"),
    "fact_forecast": ("product x region x forecast week", "run_id, item_id, state_id, week_idx"),
    "fact_observed_sales": (
        "department x region x week (each sale counted once)",
        "dept_id, state_id, week_idx",
    ),
    "fact_accuracy": (
        "department x region x target week x forecast origin x horizon x model (scored backtest cells)",
        "dept_id, state_id, target_week_idx, origin_week_idx, horizon, model",
    ),
    "fact_exceptions": ("one row per flagged product x region", "exception_id"),
    "fact_approvals": ("one row per proposed change", "change_id"),
}
RELATIONSHIPS = [
    ("dim_product[dept_id]", "dim_department[dept_id]", "many to one", "yes"),
    ("fact_forecast[item_id]", "dim_product[item_id]", "many to one", "yes"),
    ("fact_forecast[state_id]", "dim_region[state_id]", "many to one", "yes"),
    ("fact_forecast[week_idx]", "dim_week[week_idx]", "many to one", "yes"),
    ("fact_forecast[run_id]", "dim_cycle[run_id]", "many to one", "yes"),
    ("fact_observed_sales[dept_id]", "dim_department[dept_id]", "many to one", "yes"),
    ("fact_observed_sales[state_id]", "dim_region[state_id]", "many to one", "yes"),
    ("fact_observed_sales[week_idx]", "dim_week[week_idx]", "many to one", "yes"),
    ("fact_accuracy[dept_id]", "dim_department[dept_id]", "many to one", "yes"),
    ("fact_accuracy[state_id]", "dim_region[state_id]", "many to one", "yes"),
    ("fact_accuracy[target_week_idx]", "dim_week[week_idx]", "many to one", "yes"),
    ("fact_accuracy[origin_week_idx]", "dim_week[week_idx]", "many to one", "no (second date role)"),
    ("fact_accuracy[model]", "dim_model[model]", "many to one", "yes"),
    ("fact_exceptions[item_id]", "dim_product[item_id]", "many to one", "yes"),
    ("fact_exceptions[state_id]", "dim_region[state_id]", "many to one", "yes"),
    ("fact_approvals[item_id]", "dim_product[item_id]", "many to one", "yes"),
    ("fact_approvals[state_id]", "dim_region[state_id]", "many to one", "yes"),
    ("fact_approvals[week_idx]", "dim_week[week_idx]", "many to one", "yes"),
]
_ONE = "IF(HASONEVALUE(dim_model[model]), {}, BLANK())"
MEASURES = [
    (
        "WAPE",
        "WAPE = " + _ONE.format("DIVIDE(SUM(fact_accuracy[absolute_error]), SUM(fact_accuracy[actual]))"),
        "Sum of absolute error / sum of actual. Blank unless exactly one model is selected, because every model "
        "repeats the same actuals.",
    ),
    (
        "Forecast accuracy",
        "Forecast accuracy = IF(ISBLANK([WAPE]), BLANK(), MAX(0, 1 - [WAPE]))",
        "1 - WAPE, floor 0",
    ),
    (
        "Bias",
        "Bias = " + _ONE.format("DIVIDE(SUM(fact_accuracy[signed_error]), SUM(fact_accuracy[actual]))"),
        "Sum of (forecast - actual) / sum of actual. Positive = forecast too high.",
    ),
    (
        "FVA vs seasonal naive",
        'FVA vs seasonal naive = CALCULATE([WAPE], dim_model[model] = "snaive") - [WAPE]',
        "Percentage points of WAPE removed against the same-week-last-year baseline.",
    ),
    (
        "Observed units",
        "Observed units = SUM(fact_observed_sales[units])",
        "Never sum fact_accuracy[actual] as sales.",
    ),
    ("Statistical units", "Statistical units = SUM(fact_forecast[statistical])", ""),
    ("Draft plan units", "Draft plan units = SUM(fact_forecast[draft])", ""),
    (
        "Published units",
        "Published units = SUM(fact_forecast[published])",
        "Blank until the plan is released.",
    ),
    (
        "Upside exposure $",
        "Upside exposure $ = CALCULATE(SUM(fact_forecast[upside_exposure_usd]), fact_forecast[h] <= 4)",
        EXPOSURE_NOTE,
    ),
    (
        "Downside exposure $",
        "Downside exposure $ = CALCULATE(SUM(fact_forecast[downside_exposure_usd]), fact_forecast[h] <= 4)",
        EXPOSURE_NOTE,
    ),
    (
        "Cells without price",
        "Cells without price = COUNTBLANK(fact_forecast[reference_price])",
        "Show next to every dollar figure.",
    ),
    (
        "Open decisions",
        "Open decisions = CALCULATE(COUNTROWS(fact_approvals), fact_approvals[status] IN "
        '{"awaiting_planner", "awaiting_manager"})',
        "",
    ),
]
TEXT = {
    "run_id": "Planning cycle run",
    "forecast_version": "Content hash of the statistical forecast",
    "track": "A = origin-safe plan; B = scenario on SYNTHETIC advance information",
    "week_idx": "Week number (1 = first week of the data)",
    "week_start": "First day of the week",
    "h": "Forecast week 1-8 after the as-of week",
    "horizon": "Weeks between forecast origin and target week",
    "origin_week_idx": "Last week known when the forecast was made",
    "target_week_idx": "Week being forecast",
    "statistical": "Statistical forecast, units",
    "p10": "Low end of the forecast range, units",
    "p90": "High end of the forecast range, units",
    "draft": "Draft plan, units",
    "human_approved": "Statistical forecast plus changes approved by a person, units",
    "published": "Published plan, units; empty until released",
    "reference_price": PRICE_BASIS,
    "upside_exposure_usd": "max(P90 - draft, 0) x reference price. " + VALUE_LABEL,
    "downside_exposure_usd": "max(draft - P10, 0) x reference price. " + VALUE_LABEL,
    "total_exposure_usd": "Upside + downside; weeks 1-4",
    "actual": "Observed units of the scored cells. Repeats for every model, origin and horizon: use only inside WAPE/Bias",
    "absolute_error": "Sum of |forecast - actual|, units",
    "signed_error": "Sum of (forecast - actual), units",
    "cells": "Number of product x region forecasts in the row",
    "units": "Observed POS units",
    "tier": "1 = planner, 2 = planning manager, 0 = automatic (draft only), empty = held",
    "change_usd": "|proposed - before| x reference price; empty if no price",
    "review_status": "What a person concluded (listed exceptions only); not an approval",
    "investigation_status": "How the exception was investigated",
}


def build_tables(con: duckdb.DuckDBPyConnection, cyc: dict[str, Any]) -> dict[str, pd.DataFrame]:
    run_id = cyc["run_id"]
    cells = pv.plan_cells(con, run_id)
    price = cells["reference_price"]
    fc = cells[
        ["item_id", "state_id", "week_idx", "h", "statistical", "p10", "p90", "draft", "human_approved", "published",
         "reference_price"]
    ].copy()  # fmt: skip
    fc.insert(0, "run_id", run_id)
    fc["upside_exposure_usd"] = (cells["p90"] - cells["draft"]).clip(lower=0) * price
    fc["downside_exposure_usd"] = (cells["draft"] - cells["p10"]).clip(lower=0) * price
    acc = frame(con, "SELECT * EXCLUDE (run_id) FROM accuracy_components WHERE run_id = ?", [run_id])
    sales = frame(con, "SELECT * EXCLUDE (run_id) FROM observed_sales WHERE run_id = ?", [run_id])
    products = pd.DataFrame({"item_id": sorted(cells["item_id"].unique())})
    products["dept_id"] = products["item_id"].map(dept_of)
    depts = pd.DataFrame({"dept_id": sorted(set(products["dept_id"]) | set(acc["dept_id"]))})
    depts["category"] = depts["dept_id"].str.rsplit("_", n=1).str[0]
    lo = int(min(sales["week_idx"].min(), acc["origin_week_idx"].min()))
    hi = int(cells["week_idx"].max())
    anchor_idx = int(cells["week_idx"].min())
    anchor = pd.Timestamp(str(cells["week_start"].min()))
    weeks = pd.DataFrame({"week_idx": range(lo, hi + 1)})
    weeks["week_start"] = [anchor + pd.Timedelta(weeks=int(w) - anchor_idx) for w in weeks["week_idx"]]
    weeks["month"] = weeks["week_start"].dt.strftime("%Y-%m")
    weeks["year"] = weeks["week_start"].dt.year
    models = pd.DataFrame({"model": sorted(acc["model"].unique())})
    models["model_name"] = models["model"].map(MODEL_NAME)
    models["track"] = models["model"].map(model_track)
    exc = pv.exceptions_view(con, run_id, surfaced_only=False)[
        ["exception_id", "item_id", "state_id", "surfaced", "priority_rank", "why_flagged", "likely_reason", "next_step", "owner",
         "incident_status", "weeks_open", "abc", "xyz", "upside_exposure_usd", "downside_exposure_usd",
         "total_exposure_usd", "investigation_id", "investigation_status", "review_status"]
    ]  # fmt: skip
    app = pv.proposals_view(con, run_id)[
        ["change_id", "group_id", "item_id", "state_id", "week_idx", "source_text", "before", "proposed",
         "approved_value", "change_usd", "tier", "route", "status", "conflict"]
    ]  # fmt: skip
    cycle = pd.DataFrame(
        [
            {
                "run_id": run_id,
                "revision": int(cyc["revision"]),
                "cycle": cyc["cycle"],
                "track": cyc["track"],
                "track_label": cyc["context"]["track_label"],
                "data": cyc["context"]["data_label"],
                "forecast_version": cyc["forecast_version"],
                "forecast_run": cyc["context"]["evidence_run_id"],
                "as_of_week_idx": int(cyc["as_of_week_idx"]),
                "plan_status": pv.published_status(con, cyc),
            }
        ]
    )
    return {
        "dim_department": depts,
        "dim_product": products,
        "dim_region": pd.DataFrame({"state_id": sorted(cells["state_id"].unique())}),
        "dim_week": weeks,
        "dim_model": models,
        "dim_cycle": cycle,
        "fact_forecast": fc,
        "fact_observed_sales": sales,
        "fact_accuracy": acc,
        "fact_exceptions": exc,
        "fact_approvals": app,
    }


def check_tables(t: dict[str, pd.DataFrame], metrics: dict[str, dict[str, float]], tol: float = 1e-9) -> None:
    """Independent totals before the file is written: unique keys, no orphan keys, one set of actuals per model, and
    WAPE and bias equal to the released metrics."""
    problems = []
    for name, (_, key) in TABLES.items():
        if t[name].duplicated(key.split(", ")).any():
            problems.append(f"{name}: duplicate rows at its grain")
    for a, b, _, _ in RELATIONSHIPS:
        (ft, fk), (dt_, dk) = (x[:-1].split("[") for x in (a, b))
        if not set(t[ft][fk].dropna()) <= set(t[dt_][dk]):
            problems.append(f"{a}: value missing in {b}")
    acc = t["fact_accuracy"]
    s = acc.groupby("model")[["actual", "absolute_error", "signed_error"]].sum()
    if s["actual"].max() - s["actual"].min() > 1e-6 * max(1.0, float(s["actual"].max())):
        problems.append("fact_accuracy: models are not scored on the same actuals")
    wape, bias = (s["absolute_error"] / s["actual"]).to_dict(), (s["signed_error"] / s["actual"]).to_dict()
    for m, r in metrics.items():
        w, b_ = float(wape[m]), float(bias[m])
        if abs(w - r["wape"]) > tol or abs(b_ - r["bias"]) > tol:
            problems.append(f"fact_accuracy: {m} does not reproduce the released WAPE and bias")
    if problems:
        raise ValueError("Power BI dataset check failed: " + "; ".join(problems))


def write_powerbi(con: duckdb.DuckDBPyConnection, cyc: dict[str, Any], path: Path) -> Path:
    from openpyxl import Workbook

    tables = build_tables(con, cyc)
    check_tables(tables, cyc["context"]["metrics"])
    wb = Workbook(write_only=True)

    def sheet(name: str, header: list[str], body: list[tuple[Any, ...]]) -> None:
        ws = wb.create_sheet(name)
        ws.append(header)
        for r in body:
            ws.append(list(r))

    sheet(
        "README",
        ["Power BI-ready dataset (not a dashboard)"],
        [
            (f"Cycle {cyc['cycle']}, run {cyc['run_id']}, revision {int(cyc['revision'])}",),
            (cyc["context"]["track_label"],),
            (cyc["context"]["data_label"],),
            ("Load the dim_ and fact_ sheets, create the relationships listed, then add the measures.",),
            ("Never average a percentage: use the WAPE and Bias measures, which divide sums.",),
            (
                "fact_accuracy[actual] repeats per model, origin and horizon; use fact_observed_sales for sales.",
            ),
            (VALUE_LABEL + ": " + PRICE_BASIS,),
            (EXPOSURE_NOTE,),
        ],
    )
    for name, df in tables.items():
        d = df.astype(object).where(df.notna(), None)
        sheet(name, list(df.columns), list(d.itertuples(index=False, name=None)))
    sheet(
        "dictionary",
        ["table", "grain", "key", "column", "meaning"],
        [
            (n, g, k, c, TEXT.get(c, c.replace("_", " ")))
            for n, (g, k) in TABLES.items()
            for c in tables[n].columns
        ],
    )
    sheet("relationships", ["from", "to", "cardinality", "active"], list(RELATIONSHIPS))
    # a leading "=" would make the text a formula; DAX here starts with the measure name
    sheet("measures", ["measure", "DAX", "note"], list(MEASURES))
    wb.save(path)
    return path
