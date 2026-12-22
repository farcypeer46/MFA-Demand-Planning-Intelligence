"""Power BI scorecard sheets (IMP-13): flat tables read from the generated reports, each row labeled with its source.

The frozen-test rows are HISTORICAL v1 results (run once, before ADR-019): their planner proxy and assistant used
SYNTHETIC promotion records, so they are labeled as such and never compared with revised Track A results.

Sources: FROZEN TEST (`eval_results_test.json`, `forecast_by_slice_test.csv`, run once), DEVELOPMENT
(`eval_results.json`), CYCLE (`cycle_summary.json`). Nothing is typed by hand: a test asserts every value equals the
report it came from. Power BI only displays these rows (no business logic in measures).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

TEST = "FROZEN TEST (HISTORICAL v1 methodology, pre-ADR-019)"
DEV, CYCLE, SIM = "DEVELOPMENT", "CYCLE", "SIMULATED (FROZEN TEST WEEKS)"
METHOD_NAMES = {
    "planner_proxy": "Excel-style planner method (assumption; v1, SYNTHETIC promo uplift)",
    "snaive": "Last year's pattern (seasonal naive)",
    "naive": "Last week's value (naive)",
    "ma8": "8-week moving average",
    "ets": "Standard statistical method (ETS)",
    "croston": "Croston (intermittent items)",
    "tsb": "TSB (intermittent items)",
    "champion_signal": "The assistant (ML forecast + SYNTHETIC promo records, v1)",
}
SHOWN = ["planner_proxy", "snaive", "ets", "champion_signal"]
STEP_NAMES = {
    **METHOD_NAMES,
    "champion": "ML forecast, before promo signals",
    "champion_calendar": "ML forecast + retailer promo calendar (no AI)",
    "champion_signal_ml": "ML-learned promo uplift (rejected)",
}


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text()) if path.exists() else {}


def scorecard_accuracy(reports: Path) -> pd.DataFrame:
    """Accuracy %, WAPE and bias by method on the frozen test, the A-item slice, and the promo-email weeks."""
    res = _load(reports / "eval_results_test.json")
    if not res:
        return pd.DataFrame(columns=["view", "method", "accuracy_pct", "wape", "bias", "rows", "source"])
    out = [
        {
            "view": "All item-region-weeks",
            "method": METHOD_NAMES[o["model"]],
            "method_id": o["model"],
            "accuracy_pct": o["accuracy_pct"],
            "wape": o["wape"],
            "bias": o["bias"],
            "rows": o.get("rows"),
            "source": TEST,
        }
        for o in res["forecast"]["overall"]
        if o["model"] in METHOD_NAMES
    ]
    sl_path = reports / "forecast_by_slice_test.csv"
    if sl_path.exists():
        sl = pd.read_csv(sl_path)
        views = {
            ("abc", "A"): "A items (top 80% of revenue)",
            ("signal_week", "verified signal"): "Weeks with a verified promo email",
        }
        for (dim, val), label in views.items():
            part = sl[(sl["dimension"] == dim) & (sl["value"] == val) & sl["model"].isin(SHOWN)]
            out += [
                {
                    "view": label,
                    "method": METHOD_NAMES[str(r.model)],
                    "method_id": r.model,
                    "accuracy_pct": r.accuracy_pct,
                    "wape": r.wape,
                    "bias": r.bias,
                    "rows": r.rows,
                    "source": TEST,
                }
                for r in part.itertuples(index=False)
            ]
    df = pd.DataFrame(out)
    df["show_in_chart"] = df["method_id"].isin(SHOWN)
    return df


def scorecard_fva(reports: Path) -> pd.DataFrame:
    """Forecast value added (WAPE points) by step and against each baseline, frozen test."""
    res = _load(reports / "eval_results_test.json")
    rows = res.get("forecast", {}).get("fva", []) if res else []
    return pd.DataFrame(
        [
            {
                "step": r["step"],
                "from_method": STEP_NAMES.get(r["from"], r["from"]),
                "to_method": STEP_NAMES.get(r["to"], r["to"]),
                "fva_wape_pts": r["fva_wape_pts"],
                "source": TEST,
            }
            for r in rows
        ],
        columns=["step", "from_method", "to_method", "fva_wape_pts", "source"],
    )


def scorecard_inventory(reports: Path) -> pd.DataFrame:
    """Fill rate vs average inventory $ at each service target for three forecasts (SIMULATED, frozen test weeks)."""
    res = _load(reports / "eval_results_test.json")
    rows = res.get("inventory_SIMULATED", []) if res else []
    keep = {"champion_signal", "snaive", "planner_proxy"}
    return pd.DataFrame(
        [
            {
                "method": METHOD_NAMES[r["model"]],
                "method_id": r["model"],
                "service_target": r["service_level_target"],
                "fill_rate": r["fill_rate"],
                "avg_inventory_usd": r["avg_inventory_usd"],
                "safety_stock_usd": r["safety_stock_usd"],
                "weeks_of_cover": r["weeks_of_cover"],
                "source": SIM,
            }
            for r in rows
            if r["model"] in keep
        ],
        columns=[
            "method",
            "method_id",
            "service_target",
            "fill_rate",
            "avg_inventory_usd",
            "safety_stock_usd",
            "weeks_of_cover",
            "source",
        ],
    )


def scorecard_ai(reports: Path, cycle: dict[str, Any] | None = None) -> pd.DataFrame:
    """AI quality and controls: one metric per row with its value, unit, comparison and source. `cycle` carries the
    running cycle's own values (its summary file is written after the BI workbook)."""
    test, dev = _load(reports / "eval_results_test.json"), _load(reports / "eval_results.json")
    cyc = cycle if cycle is not None else _load(reports / "cycle_summary.json")
    out: list[dict[str, Any]] = []

    def add(group: str, metric: str, value: Any, unit: str, source: str, compare: str = "") -> None:
        if value is not None:
            out.append(
                {
                    "group": group,
                    "metric": metric,
                    "value": value,
                    "unit": unit,
                    "compare_to": compare,
                    "source": source,
                }
            )

    if test:
        sig = test["signal"]["results"]
        agent = sig.get("agent_claude-haiku-5-5", {})
        regex = sig.get("regex", {})
        add("Promo emails", "Promo records right: AI (Claude Haiku)", agent.get("record_f1"), "F1", TEST)
        add("Promo emails", "Promo records right: rule-based parser", regex.get("record_f1"), "F1", TEST)
        add(
            "Promo emails", "Made-up fields before checks", agent.get("hallucination_rate_raw"), "share", TEST
        )
        add(
            "Promo emails",
            "Made-up fields after checks",
            agent.get("hallucination_rate_verified"),
            "share",
            TEST,
        )
        add("Promo emails", "Test emails", agent.get("emails"), "count", TEST)
        rc = test["rootcause"]
        add("Cause review", "Cause right: AI review", rc["agent"]["raw_top1_accuracy"], "share", TEST)
        add(
            "Cause review",
            "Cause right: rules (same cases)",
            rc["agent"]["rule_top1_same_cases"],
            "share",
            TEST,
        )
        add(
            "Cause review",
            "Cited numbers valid after checks",
            rc["agent"]["citation_validity_after_gate"],
            "share",
            TEST,
        )
        g = test["guardrails"]
        add("Controls", "Rule-breaking attempts blocked", g["blocked"], "count", TEST, f"of {g['attacks']}")
    if dev:
        intake = dev.get("promo_intake") or {}
        feed = intake.get("feed_checks") or {}
        add(
            "Promo intake",
            "Calendar defects caught (no AI)",
            feed.get("caught"),
            "count",
            DEV,
            f"of {feed.get('planted')}" if feed else "",
        )
        stale = intake.get("staleness") or {}
        add(
            "Promo intake",
            "Stale calendar entries right after reconciliation",
            stale.get("fixed"),
            "count",
            DEV,
            f"of {stale.get('planted')}" if stale else "",
        )
        acc = intake.get("calendar_accuracy") or {}
        for source, row in acc.items():
            if isinstance(row, dict) and "temporary reductions only" in row:
                add(
                    "Promo intake",
                    f"Temporary price cuts known a week ahead: {source}",
                    row["temporary reductions only"]["recall"],
                    "share",
                    DEV,
                )
        g = dev.get("guardrails") or {}
        if g:
            add(
                "Controls",
                "Rule-breaking attempts blocked (incl. calendar attacks)",
                g.get("blocked"),
                "count",
                DEV,
                f"of {g.get('attacks')}",
            )
        for m in dev.get("model_comparison", []):
            add("Model choice", f"{m['model']}: promo records right", m["record_f1"], "F1", DEV)
            add(
                "Model choice",
                f"{m['model']}: cost per 1,000 emails",
                m["cost_per_1000_emails_usd"],
                "usd",
                DEV,
            )
    if cyc:
        add("This cycle", "AI spend this cycle", cyc.get("llm_cost_usd"), "usd", CYCLE)
        eff = cyc.get("promo_effect") or {}
        add("This cycle", "Learned promo effect (factor applied)", eff.get("factor"), "factor", CYCLE)
    return pd.DataFrame(out, columns=["group", "metric", "value", "unit", "compare_to", "source"])


def all_scorecards(reports: Path, cycle: dict[str, Any] | None = None) -> dict[str, pd.DataFrame]:
    return {
        "scorecard_accuracy": scorecard_accuracy(reports),
        "scorecard_fva": scorecard_fva(reports),
        "scorecard_inventory": scorecard_inventory(reports),
        "scorecard_ai": scorecard_ai(reports, cycle),
    }
