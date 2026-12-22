"""Read-only views of one planning cycle. The workbook, the one-page summary, the Power BI data and the UI export all
read these functions, so the same number is computed once and shown everywhere."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import duckdb
import pandas as pd

from mfa.planning_outputs.actions import advice
from mfa.planning_outputs.finance import budget_summary
from mfa.planning_outputs.investigation_checks import UNRESOLVED_PREFIX
from mfa.planning_outputs.planning_store import APPLIED, frame
from mfa.planning_outputs.reviews import REVIEW_TEXT, review_counts, review_view

FLAG_TEXT = {
    "tracking_signal": "Forecast keeps missing in one direction",
    "high_recent_error": "Large recent forecast error",
    "pace": "Season running ahead of or behind plan",
    "stockout": "Suspected empty shelves",
}
CAUSE_TEXT = {
    "data_error": "Possible data error",
    "stockout_censoring": "Possible stockout hiding demand",
    "promo_missing_or_misforecast": "Promotion effect",
    "price_change": "Price change",
    "event_holiday": "Holiday or event",
    "level_shift": "Sales level may have shifted",
    "noise_no_action": "No cause found by the rules",
    "planner_judgement": "Planner judgement",
}
SOURCE_TEXT = {
    "calendar": "Retailer promotion calendar (SYNTHETIC)",
    "signal": "Account-team email (SYNTHETIC)",
    "rule": "Data-error rule",
    "planner": "Entered by a planner",
}
STATUS_TEXT = {
    "auto_applied": "Applied to the draft automatically",
    "held": "Held: small change in a locked week",
    "awaiting_planner": "Waiting for the planner",
    "awaiting_manager": "Waiting for the planning manager",
    "approved": "Approved",
    "edited": "Approved with an edited value",
    "rejected": "Rejected",
    "rolled_back": "Undone",
    "lapsed": "Not decided when the plan was published",
}
LEVEL_TEXT = {1: "Planner", 2: "Planning manager"}
PLANNED = "', '".join(APPLIED)


def _one(con: duckdb.DuckDBPyConnection, sql: str, params: list[Any]) -> tuple[Any, ...]:
    r = con.execute(sql, params).fetchone()
    return tuple(r) if r else ()


def population(con: duckdb.DuckDBPyConnection, run_id: str) -> dict[str, int]:
    """Every count of the cycle, each named for exactly what it counts (P4-22/31)."""
    cells, series = _one(
        con,
        "SELECT count(*), count(DISTINCT item_id || '|' || state_id) FROM consensus WHERE run_id = ?",
        [run_id],
    )
    elig, surf, unpriced, inv_n, groups = _one(
        con,
        "SELECT count(*), count(*) FILTER (surfaced), count(*) FILTER (reference_price IS NULL), "
        "count(*) FILTER (investigation_id IS NOT NULL), "
        "count(DISTINCT CASE WHEN surfaced THEN cat_id || '|' || state_id || '|' || cause END) "
        "FROM exceptions WHERE run_id = ?",
        [run_id],
    )
    st = dict(
        con.execute("SELECT status, count(*) FROM proposals WHERE run_id = ? GROUP BY 1", [run_id]).fetchall()
    )
    (n_groups,) = _one(con, "SELECT count(DISTINCT group_id) FROM proposals WHERE run_id = ?", [run_id])
    (humans,) = _one(
        con, "SELECT count(*) FROM decisions WHERE run_id = ? AND decision <> 'Rollback'", [run_id]
    )
    (escalated,) = _one(
        con, "SELECT count(*) FROM proposals WHERE run_id = ? AND route = 'manager'", [run_id]
    )
    suspected, suspected_listed = _one(
        con,
        "SELECT count(*), count(*) FILTER (surfaced) FROM exceptions WHERE run_id = ? AND cause = 'data_error'",
        [run_id],
    )
    rev = review_counts(con, run_id)
    return {
        "exceptions_pending_review": rev["pending_review"],
        "exceptions_reviewed_no_change": rev["reviewed_no_change"],
        "exceptions_adjustment_proposed": rev["adjustment_proposed"],
        "exceptions_information_requested": rev["information_requested"],
        "exceptions_escalated": rev["escalated"],
        "suspected_data_errors": int(suspected),
        "suspected_data_errors_not_listed": int(suspected - suspected_listed),
        "forecast_cells": int(cells),
        "series": int(series),
        "eligible_exceptions": int(elig),
        "surfaced_exceptions": int(surf),
        "deferred_exceptions": int(elig - surf),
        "unpriced_exceptions": int(unpriced),
        "investigated_exceptions": int(inv_n),
        "investigation_groups": int(groups),
        "proposals": int(sum(st.values())),
        "approval_groups": int(n_groups),
        "automatic_draft_changes": int(st.get("auto_applied", 0)),
        "held": int(st.get("held", 0)),
        "manager_escalations": int(escalated),
        "human_decisions": int(humans),
        "awaiting_planner": int(st.get("awaiting_planner", 0)),
        "awaiting_manager": int(st.get("awaiting_manager", 0)),
        "outstanding_decisions": int(st.get("awaiting_planner", 0) + st.get("awaiting_manager", 0)),
        "approved": int(st.get("approved", 0) + st.get("edited", 0)),
        "rejected": int(st.get("rejected", 0)),
        "undone": int(st.get("rolled_back", 0)),
        "not_decided_at_publication": int(st.get("lapsed", 0)),
    }


def no_proposal_reason(cyc: dict[str, Any], pop: dict[str, int]) -> str | None:
    """Why a cycle has no proposed change. Investigations play no part: they never create a proposal."""
    if pop["proposals"] or cyc["track"] != "A":
        return None
    return (
        "No change was proposed by the system: in Track A only a suspected data error on the review list produces a "
        f"number, and none of the {pop['surfaced_exceptions']} listed exceptions has that cause. Planners can enter "
        "their own changes."
    )


def data_error_note(pop: dict[str, int]) -> str | None:
    n = pop["suspected_data_errors_not_listed"]
    if not n:
        return None
    return (
        f"{n} suspected data error(s) rank below the review list. They need a data check; that does not mean the "
        "forecast must change."
    )


def published_status(con: duckdb.DuckDBPyConnection, cyc: dict[str, Any]) -> str:
    if cyc["track"] == "B":
        return "SCENARIO: can never be published"
    if cyc["plan_state"] == "DRAFT":
        return "DRAFT: not published"
    r = _one(
        con,
        "SELECT plan_version, approver, released_utc FROM publications WHERE run_id = ? AND status = 'PUBLISHED'",
        [cyc["run_id"]],
    )
    return f"PUBLISHED: {r[0]}, released by {r[1]} (self-declared) on {str(r[2])[:10]}"


def _known(v: Any) -> bool:
    return v is not None and not pd.isna(v)


def with_advice(e: pd.DataFrame) -> pd.DataFrame:
    """Alert, observation, cause check and next step, kept apart, for any set of flagged exceptions."""
    d = e.copy()
    d["why_flagged"] = ["; ".join(FLAG_TEXT[x] for x in str(r).split(";")) for r in d["rule"]]
    d["likely_reason"] = d["cause"].map(CAUSE_TEXT)
    numbers = ["recent_bias", "tracking_signal", "recent_wape", "stockout_days_8w"]
    told = [
        advice(
            str(r["rule"]),
            str(r["cause"]),
            str(r["action"]),
            *(float(r[k]) if _known(r[k]) else None for k in numbers),
        )
        for r in d.to_dict("records")
    ]
    d["observed_pattern"], d["next_step"] = [x[0] for x in told], [x[1] for x in told]
    return d


CLASS_TEXT = {
    1: "1 Statistical signal only",
    2: "2 Material, no cause found",
    3: "3 Material, with a specific check",
    4: "4 Change waiting for approval",
}


def exception_class(adjusted_as: Any, cause: str, units: Any, price: Any, materiality: float) -> str:
    """Four different things that must not be read as one. Material = the ranked weeks' forecast is worth at least the
    dollar level up to which a change needs no person (an assumption). Without a price it counts as material."""
    if adjusted_as in ("awaiting_planner", "awaiting_manager"):
        return CLASS_TEXT[4]
    if _known(units) and _known(price) and float(units) * float(price) < materiality:
        return CLASS_TEXT[1]
    return CLASS_TEXT[2 if cause == "noise_no_action" else 3]


def _adjustment_status(con: duckdb.DuckDBPyConnection, run_id: str) -> pd.DataFrame:
    """The status that matters most among all proposed changes of a product-region."""
    return frame(
        con,
        "SELECT item_id, state_id, arg_min(status, CASE status WHEN 'awaiting_manager' THEN 1 WHEN 'awaiting_planner' "
        "THEN 2 WHEN 'edited' THEN 3 WHEN 'approved' THEN 3 WHEN 'auto_applied' THEN 4 WHEN 'rejected' THEN 5 "
        "ELSE 6 END) AS adjusted_as FROM proposals WHERE run_id = ? GROUP BY 1, 2",
        [run_id],
    )


def adjustment_text(status: Any, review: Any, investigation: Any) -> str:
    """Where a forecast change stands, and if there is none, why."""
    if _known(status) and status != "rolled_back":
        return {
            "awaiting_planner": "Change waiting for the planner",
            "awaiting_manager": "Change waiting for the planning manager",
            "approved": "Change approved",
            "edited": "Change approved with an edited value",
            "auto_applied": "Applied to the draft automatically",
            "held": "Held: small change in a locked week",
            "rejected": "Change rejected",
            "lapsed": "Not decided when the plan was published",
        }[str(status)]
    if review == "reviewed_no_change":
        return "No change required (decided by a person)"
    text = str(investigation or "")
    if text.startswith(UNRESOLVED_PREFIX):  # ADR-045 D6: no proposal is generated until a planner reviews it
        return "No proposal: the exception card and the investigation disagree; planner review needed. A manual change is possible"
    if "NO CONCLUSION" in text or "INSUFFICIENT" in text:
        return "No proposal: not enough evidence. A manual change is possible"
    return "No proposal: policy allows none for this cause. A manual change is possible"


def priority_reason(r: Mapping[Any, Any], weeks: int) -> str:
    """Why this exception has its place on the list."""
    if not _known(r["ranking_exposure_usd"]):
        return "No price, so no dollar rank. Always listed."
    units = (
        ""
        if not _known(r["forecast_units_ranked"])
        else f" Forecast {r['forecast_units_ranked']:,.0f} units at ${r['reference_price']:,.2f}."
    )
    return (
        f"Ranked by the dollar size of the forecast range over {weeks} weeks: ${r['ranking_exposure_usd']:,.0f}.{units} "
        "Past misses, the number of alerts and the cause do not affect the rank."
    )


def range_note(r: Mapping[Any, Any], limit: float) -> str | None:
    """States when the dollar range of this product has been unreliable at one end."""
    out = []
    for share, end, side in (
        (r["above_range_share"], "above", "upside"),
        (r["below_range_share"], "below", "downside"),
    ):
        if _known(share) and share > limit:
            out.append(
                f"Sales were {end} the range in {share:.0%} of the last {int(r['range_weeks'])} weeks (10% expected): "
                f"the {side} is probably understated."
            )
    return " ".join(out) or None


def exceptions_view(
    con: duckdb.DuckDBPyConnection,
    run_id: str,
    surfaced_only: bool = True,
    *,
    materiality: float | None = None,
) -> pd.DataFrame:
    if materiality is None:
        from mfa.config import load_config

        materiality = float(load_config().policy.tiers.tier0_max_usd)
    d = frame(
        con,
        "SELECT * FROM exceptions WHERE run_id = ? "
        + ("AND surfaced " if surfaced_only else "")
        + "ORDER BY priority_rank NULLS LAST, exception_id",
        [run_id],
    )
    d = with_advice(d)
    d["related_group"] = d["cat_id"] + " / " + d["state_id"] + " / " + d["likely_reason"]
    d = d.merge(review_view(con, run_id), on="exception_id", how="left", sort=False)
    d["review_text"] = d["review_status"].map(REVIEW_TEXT)
    d = d.merge(_adjustment_status(con, run_id), on=["item_id", "state_id"], how="left", sort=False)
    d["adjustment_status"] = [
        adjustment_text(a, r, i)
        for a, r, i in zip(d["adjusted_as"], d["review_status"], d["investigation_status"], strict=True)
    ]
    d["exception_class"] = [
        exception_class(a, c, units, price, materiality)
        for a, c, units, price in zip(
            d["adjusted_as"], d["cause"], d["forecast_units_ranked"], d["reference_price"], strict=True
        )
    ]
    d["sales_vs_forecast_pct"] = (d["last_actual"] - d["last_forecast"]) / d["last_forecast"].where(
        d["last_forecast"] > 0
    )
    return d


def proposals_view(con: duckdb.DuckDBPyConnection, run_id: str) -> pd.DataFrame:
    d = frame(
        con,
        "SELECT p.*, f.week_start, f.p10, f.p90, g.title AS group_title, g.basis AS group_basis, g.business_reason, "
        "i.investigation_id FROM proposals p JOIN forecast_versions f USING (run_id, item_id, state_id, week_idx) "
        "JOIN approval_groups g ON g.run_id = p.run_id AND g.group_id = p.group_id "
        "LEFT JOIN investigations i ON i.run_id = p.run_id AND i.exception_id = p.exception_id WHERE p.run_id = ? "
        "ORDER BY coalesce(p.tier, 0) DESC, p.change_usd DESC NULLS FIRST, p.change_id",
        [run_id],
    )
    d["direction"] = [
        "Increase" if b > a else "Decrease" for a, b in zip(d["before"], d["proposed"], strict=True)
    ]
    d["change_units"] = d["proposed"] - d["before"]
    d["status_text"] = d["status"].map(STATUS_TEXT)
    d["source_text"] = d["source"].map(SOURCE_TEXT)
    return d


def groups_view(con: duckdb.DuckDBPyConnection, run_id: str) -> pd.DataFrame:
    """One row per business event; members stay individually governed (highest tier wins, cells stay listed)."""
    p = proposals_view(con, run_id)
    if p.empty:
        return pd.DataFrame(
            columns=[
                "group_id",
                "group_title",
                "business_reason",
                "evidence",
                "proposals",
                "products",
                "first_week",
                "last_week",
                "net_units",
                "net_usd",
                "absolute_usd",
                "unpriced",
                "highest_tier",
                "open",
                "change_ids",
            ]
        )
    p["signed_usd"] = p["change_units"] * p["reference_price"]
    g = p.groupby("group_id", sort=False)
    out = g.agg(
        group_title=("group_title", "first"),
        business_reason=("business_reason", "first"),
        evidence=("evidence", "first"),
        proposals=("change_id", "size"),
        products=("item_id", lambda s: ", ".join(sorted(set(s)))),
        first_week=("week_start", "min"),
        last_week=("week_start", "max"),
        net_units=("change_units", "sum"),
        net_usd=("signed_usd", lambda s: s.sum(min_count=1)),
        absolute_usd=("change_usd", lambda s: s.sum(min_count=1)),
        unpriced=("reference_price", lambda s: int(s.isna().sum())),
        highest_tier=("tier", "max"),
        open=("status", lambda s: int(s.isin(["awaiting_planner", "awaiting_manager"]).sum())),
        change_ids=("change_id", lambda s: ", ".join(s)),
    ).reset_index()
    return out.sort_values(["open", "absolute_usd"], ascending=False, kind="stable").reset_index(drop=True)


def plan_cells(con: duckdb.DuckDBPyConnection, run_id: str) -> pd.DataFrame:
    """Every cell with the four quantities kept apart: statistical, draft, human-approved and published."""
    return frame(
        con,
        "SELECT f.item_id, f.state_id, f.week_idx, f.week_start, f.h, c.statistical, f.p10, f.p90, c.draft, "
        "c.human_approved, pp.published, f.reference_price, c.last_change_id, c.last_change_source, "
        "pub.plan_version, f.model, f.information_set FROM forecast_versions f "
        "JOIN consensus c USING (run_id, item_id, state_id, week_idx) "
        "LEFT JOIN publications pub ON pub.run_id = f.run_id AND pub.status = 'PUBLISHED' "
        "LEFT JOIN published_plan pp ON pp.plan_version = pub.plan_version AND pp.item_id = f.item_id "
        "AND pp.state_id = f.state_id AND pp.week_idx = f.week_idx WHERE f.run_id = ? "
        "ORDER BY f.item_id, f.state_id, f.week_idx",
        [run_id],
    )


def budget_frame(con: duckdb.DuckDBPyConnection, run_id: str) -> pd.DataFrame:
    d = frame(
        con,
        "SELECT b.item_id, b.state_id, b.cat_id, b.week_idx, b.basis, b.budget_units, b.price, b.cause, "
        "CASE WHEN b.basis = 'actual' THEN b.actual_units ELSE c.draft END AS plan_units FROM budget_cells b "
        "LEFT JOIN consensus c ON c.run_id = b.run_id AND c.item_id = b.item_id AND c.state_id = b.state_id "
        "AND c.week_idx = b.plan_week_idx WHERE b.run_id = ?",
        [run_id],
    )
    d["gap_usd"] = (d["plan_units"] - d["budget_units"]) * d["price"]
    return d


def exposure_by_segment(con: duckdb.DuckDBPyConnection, run_id: str, weeks: int) -> pd.DataFrame:
    """Exposure of the whole plan (all series, weeks 1..n) against the draft, by category and region."""
    return frame(
        con,
        "SELECT split_part(f.item_id, '_', 1) AS cat_id, f.state_id, count(DISTINCT f.item_id) AS products, "
        "sum(c.draft * f.reference_price) AS plan_value_usd, "
        "sum(greatest(f.p90 - c.draft, 0) * f.reference_price) AS upside_exposure_usd, "
        "sum(greatest(c.draft - f.p10, 0) * f.reference_price) AS downside_exposure_usd, "
        "count(*) FILTER (f.reference_price IS NULL) AS cells_without_price "
        "FROM forecast_versions f JOIN consensus c USING (run_id, item_id, state_id, week_idx) "
        "WHERE f.run_id = ? AND f.h <= ? GROUP BY 1, 2 ORDER BY 1, 2",
        [run_id, weeks],
    )


def financial_summary(con: duckdb.DuckDBPyConnection, cyc: dict[str, Any]) -> dict[str, Any]:
    run_id, weeks = cyc["run_id"], int(cyc["context"]["exposure_weeks"])
    units, value, stat_units, stat_value, unpriced = _one(
        con,
        "SELECT sum(c.draft), sum(c.draft * f.reference_price), sum(c.statistical), "
        "sum(c.statistical * f.reference_price), count(*) FILTER (f.reference_price IS NULL) "
        "FROM consensus c JOIN forecast_versions f USING (run_id, item_id, state_id, week_idx) WHERE run_id = ?",
        [run_id],
    )
    seg = exposure_by_segment(con, run_id, weeks)
    up, down, n = _one(
        con,
        "SELECT sum(upside_exposure_usd), sum(downside_exposure_usd), count(*) FILTER (reference_price IS NULL) "
        "FROM exceptions WHERE run_id = ? AND surfaced",
        [run_id],
    )
    net, gross = _one(
        con,
        f"SELECT sum((approved_value - before) * reference_price), sum(abs(approved_value - before) * reference_price) "
        f"FROM proposals WHERE run_id = ? AND status IN ('{PLANNED}')",
        [run_id],
    )
    open_abs, open_unpriced = _one(
        con,
        "SELECT sum(change_usd), count(*) FILTER (change_usd IS NULL) FROM proposals WHERE run_id = ? "
        "AND status IN ('awaiting_planner', 'awaiting_manager')",
        [run_id],
    )
    return {
        "exposure_weeks": weeks,
        "plan_units": float(units),
        "plan_value_usd": None if value is None else float(value),
        "statistical_units": float(stat_units),
        "statistical_value_usd": None if stat_value is None else float(stat_value),
        "cells_without_price": int(unpriced),
        "all_upside_usd": float(seg["upside_exposure_usd"].sum()),
        "all_downside_usd": float(seg["downside_exposure_usd"].sum()),
        "surfaced_upside_usd": None if up is None else float(up),
        "surfaced_downside_usd": None if down is None else float(down),
        "surfaced_without_price": int(n),
        "applied_net_usd": float(net or 0.0),
        "applied_absolute_usd": float(gross or 0.0),
        "open_absolute_usd": float(open_abs or 0.0),
        "open_without_price": int(open_unpriced),
        "budget": budget_summary(budget_frame(con, run_id)),
    }


def decisions_view(con: duckdb.DuckDBPyConnection, run_id: str | None = None) -> pd.DataFrame:
    where, params = ("WHERE d.run_id = ?", [run_id]) if run_id else ("", [])
    return frame(
        con,
        "SELECT d.*, f.week_start FROM decisions d LEFT JOIN forecast_versions f "
        f"USING (run_id, item_id, state_id, week_idx) {where} ORDER BY d.decided_utc, d.change_id",
        list(params),
    )


def events_view(con: duckdb.DuckDBPyConnection, run_id: str) -> pd.DataFrame:
    """Cycle, publication, reopening and import events (cell-level proposals and decisions have their own tables)."""
    keep = (
        "cycle_created",
        "workbook_imported",
        "release",
        "reopen",
        "rollback",
        "cycle_superseded",
        "exception_review",
    )
    out = []
    for (rec,) in con.execute(
        "SELECT record FROM audit_log WHERE run_id = ? ORDER BY seq", [run_id]
    ).fetchall():
        r = json.loads(rec)
        if r["event"] in keep:
            p = r["payload"]
            out.append(
                {
                    "when": r["ts_utc"][:19].replace("T", " "),
                    "event": r["event"].replace("_", " "),
                    "by": p.get("approver") or p.get("reviewer") or "system",
                    "role": p.get("approver_role") or p.get("reviewer_role") or "",
                    "detail": p.get("plan_version")
                    or p.get("change_id")
                    or (
                        f"{p['exception_id']}: {REVIEW_TEXT[p['disposition']]}"
                        if "disposition" in p
                        else None
                    )
                    or p.get("file_name")
                    or p.get("cycle")
                    or "",
                    "note": p.get("reason") or p.get("note") or "",
                    "audit_id": r["audit_id"],
                }
            )
    return pd.DataFrame(out, columns=["when", "event", "by", "role", "detail", "note", "audit_id"])


def investigations_view(con: duckdb.DuckDBPyConnection, run_id: str) -> list[dict[str, Any]]:
    """Stored investigation records in queue order, each with the human decisions taken on its exception."""
    d = con.execute(
        "SELECT i.record, i.exception_id, e.rule, e.recent_bias, (SELECT string_agg(d.decision || ' (' || d.approver || ')', '; ' ORDER BY d.decided_utc) "
        "FROM decisions d WHERE d.run_id = i.run_id AND d.exception_id = i.exception_id) FROM investigations i "
        "JOIN exceptions e USING (run_id, exception_id) WHERE i.run_id = ? ORDER BY e.priority_rank",
        [run_id],
    ).fetchall()
    seen = review_view(con, run_id).set_index("exception_id")["review_status"].map(REVIEW_TEXT)
    out = []
    for rec, eid, rule, bias, human in d:
        r = {**json.loads(rec), "human_decision": human, "review_text": seen.get(eid)}
        up = r.get("movement")  # the investigated week against its forecast
        if (
            "tracking_signal" in rule
            and _known(bias)
            and bias
            and up in ("up", "down")
            and (up == "up") != (bias < 0)
        ):
            r["evidence_limitations"] = [
                *r["evidence_limitations"],
                f"This week sold {'above' if up == 'up' else 'below'} forecast, but over 13 weeks the forecast ran "
                f"{'below' if bias < 0 else 'above'} sales. Read the two together before changing anything.",
            ]
        out.append(r)
    return out


def investigation_limit_note(con: duckdb.DuckDBPyConnection, run_id: str) -> str | None:
    """States how many investigations could not conclude because the regional comparison is impossible for this data."""
    recs = investigations_view(con, run_id)
    n = sum(r.get("peer_comparison") == "unavailable" and not r["evidence_sufficient"] for r in recs)
    if not n:
        return None
    return (
        f"{n} of {len(recs)} end without a conclusion because the comparison with other regions needs at least 3 and "
        "this data has only 3 regions in total, so at most 2 others. That is a limit of the rule, not a finding "
        "about these products."
    )


def earlier_decisions_value(con: duckdb.DuckDBPyConnection, cyc: dict[str, Any]) -> dict[str, Any]:
    """P4-36: earlier cycles' applied human changes on weeks that are now observed. The observed sales come from the
    current cycle's own budget table (actual weeks of the quarter); weeks outside it are counted, not scored."""
    d = frame(
        con,
        "SELECT d.before, d.after, b.actual_units FROM decisions d JOIN proposals p ON p.run_id = d.run_id AND "
        f"p.change_id = d.change_id AND p.status IN ('{PLANNED}') LEFT JOIN budget_cells b ON b.run_id = ? "
        "AND b.item_id = d.item_id AND b.state_id = d.state_id AND b.week_idx = d.week_idx AND b.basis = 'actual' "
        "WHERE d.run_id <> ? AND d.decision IN ('Approve', 'Edit')",
        [cyc["run_id"], cyc["run_id"]],
    )
    k = d[d["actual_units"].notna()]
    vol = float(k["actual_units"].sum())
    return {
        "earlier_changes": len(d),
        "observed": len(k),
        "error_before_units": float((k["before"] - k["actual_units"]).abs().sum()) if len(k) else None,
        "error_after_units": float((k["after"] - k["actual_units"]).abs().sum()) if len(k) else None,
        "actual_units": vol if len(k) else None,
    }
