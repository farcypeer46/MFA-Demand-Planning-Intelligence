"""Approval round-trip: read the planner's Approvals sheet, validate and log decisions (consensus.py applies them)."""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd

from mfa.frames import rows
from mfa.governance_controls.audit import AuditLog
from mfa.planning_outputs.legacy.excel_export import REASON_CODES, read_approvals, workbook_run_id

VALID = {"Approve", "Reject", "Edit"}
FALLBACK_APPROVER = "planner"
# The workbook shows forecasts rounded to 2 decimals; a larger gap from the stored proposal means the cell was edited.
VALUE_TOLERANCE = 0.01
ESCALATION_TIER = 2


def _check_against_proposals(df: pd.DataFrame, reference: pd.DataFrame) -> pd.DataFrame:
    """Every decided row must match the proposal stored at cycle time. The workbook is only a carrier for the decision:
    item, region, week, before and proposed values come from DuckDB, never from editable cells. Auto-applied and held
    changes were never routed to the planner, so a decision on them is refused."""
    ref: dict[str, dict[Any, Any]] = {str(p["change_id"]): p for p in reference.to_dict("records")}
    problems: list[str] = []
    for r in rows(df):
        cid = str(r.change_id)
        p = ref.get(cid)
        if p is None:
            problems.append(f"{cid}: not a proposal of this cycle")
            continue
        if bool(p["auto_applied"]) or bool(p["held"]):
            problems.append(
                f"{cid}: was {'held' if bool(p['held']) else 'auto-applied'}, not routed for approval"
            )
            continue
        same_key = (
            str(r.item_id) == str(p["item_id"])
            and str(r.state_id) == str(p["state_id"])
            and int(r.week_idx) == int(p["target_idx"])
        )
        same_vals = (
            abs(float(r.current_fcst) - float(p["old"])) <= VALUE_TOLERANCE
            and abs(float(r.proposed_fcst) - float(p["new"])) <= VALUE_TOLERANCE
        )
        if not (same_key and same_vals):
            problems.append(f"{cid}: item, region, week or forecast cells differ from the stored proposal")
    if problems:
        raise ValueError("Approvals sheet does not match this cycle's proposals: " + "; ".join(problems[:5]))
    out = df.copy()
    ids = [str(c) for c in out["change_id"]]
    out["current_fcst"] = [float(ref[c]["old"]) for c in ids]
    out["proposed_fcst"] = [float(ref[c]["new"]) for c in ids]
    out["tier"] = [int(ref[c]["tier"]) for c in ids]
    return out


def import_decisions(
    workbook: Path,
    audit: AuditLog,
    approver_default: str | None = None,
    check_cycle: Callable[[list[str], str | None], None] | None = None,
    reference: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Return planner_decisions rows. Invalid rows are rejected loudly, before anything is written to the audit log:
    a bad decision, an Edit without a finite, non-negative value, a workbook from another cycle, a row that differs
    from the stored proposal (`reference`, the cycle's proposals table), a decision on an auto-applied or held change,
    and a Tier 2 Approve or Edit with no named approver (Tier 2 is the planning manager's call)."""
    df = read_approvals(workbook)
    df = df[df["decision"].notna()].copy()
    if check_cycle is not None:
        check_cycle(df["change_id"].astype(str).tolist(), workbook_run_id(workbook))
    bad = df[~df["decision"].isin(VALID)]
    if not bad.empty:
        raise ValueError(
            f"Invalid decisions for change_ids {bad['change_id'].tolist()}: use Approve/Reject/Edit"
        )
    edits = df[(df["decision"] == "Edit") & df["edited_value"].isna()]
    if not edits.empty:
        raise ValueError(f"Edit without edited_value for change_ids {edits['change_id'].tolist()}")

    def _bad_edit(v: object) -> bool:
        try:
            x = float(v)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return True
        return not math.isfinite(x) or x < 0

    bad_edit = df[(df["decision"] == "Edit") & df["edited_value"].map(_bad_edit)]
    if not bad_edit.empty:
        raise ValueError(
            f"Edited value must be a number >= 0 for change_ids {bad_edit['change_id'].tolist()}"
        )
    if reference is not None:
        df = _check_against_proposals(df, reference)
    badrc = df[df["reason_code"].notna() & ~df["reason_code"].isin(REASON_CODES)]
    if not badrc.empty:
        raise ValueError(f"Unknown reason_code for change_ids {badrc['change_id'].tolist()}")
    df["after"] = df.apply(
        lambda r: (
            r["proposed_fcst"]
            if r["decision"] == "Approve"
            else (r["edited_value"] if r["decision"] == "Edit" else r["current_fcst"])
        ),
        axis=1,
    )
    named = df["approver"].where(df["approver"].notna(), approver_default)
    named = named.map(lambda v: v.strip() if isinstance(v, str) and v.strip() else None)
    tier = pd.to_numeric(df["tier"], errors="coerce") if "tier" in df else pd.Series(0, index=df.index)
    unnamed_t2 = df[(tier >= ESCALATION_TIER) & df["decision"].isin(["Approve", "Edit"]) & named.isna()]
    if not unnamed_t2.empty:
        raise ValueError(
            f"Tier 2 changes {unnamed_t2['change_id'].tolist()} need a named approver (the planning manager): "
            "fill the Approver column or pass --approver"
        )
    df["approver"] = named.fillna(FALLBACK_APPROVER)
    out = df[
        [
            "change_id",
            "item_id",
            "state_id",
            "week_idx",
            "decision",
            "current_fcst",
            "after",
            "reason_code",
            "approver",
            "source",
            "cause",
        ]
    ].rename(columns={"current_fcst": "before"})
    for r in rows(out):
        rec = audit.append(
            "planner_decision",
            {
                "change_id": r.change_id,
                "item_id": r.item_id,
                "state_id": r.state_id,
                "week_idx": int(r.week_idx),
                "decision": r.decision,
                "before": float(r.before),
                "after": float(r.after),
                "reason_code": r.reason_code,
                "approver": r.approver,
            },
        )
        out.loc[out["change_id"] == r.change_id, "audit_id"] = rec["audit_id"]
    return out.reset_index(drop=True)
