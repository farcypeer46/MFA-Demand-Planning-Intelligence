"""What a person concluded about an exception (ADR-039). A review is not an approval: it never changes a forecast and
never opens or closes a proposed change, which keep their own status and authority.

Statuses: pending review -> reviewed, no change | further information required | adjustment proposed | escalated. "Adjustment proposed" is recorded by
the import when a planner enters an adjustment for the product-region; it returns to pending if every such adjustment
is undone. Only the planning manager can close an escalated exception. Every step is an audited, append-only record.
"""

from __future__ import annotations

import json
from typing import Any

import duckdb
import pandas as pd

from mfa.config import Policy
from mfa.planning_outputs.planning_store import (
    REVIEW_STATUSES,
    PlanningStateError,
    append_audit,
    frame,
    insert_frame,
    now_utc,
)

PENDING, NO_CHANGE, INFORMATION, ADJUSTED, ESCALATED = REVIEW_STATUSES
OPEN = (PENDING, INFORMATION, ESCALATED)  # work not finished
REVIEW_TEXT = {
    PENDING: "Pending review",
    NO_CHANGE: "Reviewed - no change",
    INFORMATION: "Further information required",
    ADJUSTED: "Adjustment proposed",
    ESCALATED: "Escalated",
}
CHOICES = {  # what a person can enter in the workbook
    REVIEW_TEXT[NO_CHANGE]: NO_CHANGE,
    REVIEW_TEXT[INFORMATION]: INFORMATION,
    "Escalate to manager": ESCALATED,
    "Back to pending": PENDING,
}
ALLOWED: dict[str, tuple[str, ...]] = {
    PENDING: (NO_CHANGE, INFORMATION, ADJUSTED, ESCALATED),
    NO_CHANGE: (INFORMATION, ADJUSTED, ESCALATED, PENDING),
    INFORMATION: (NO_CHANGE, ADJUSTED, ESCALATED, PENDING),
    ADJUSTED: (ADJUSTED,),
    ESCALATED: (NO_CHANGE, INFORMATION, ADJUSTED, PENDING),
}


def review_view(con: duckdb.DuckDBPyConnection, run_id: str) -> pd.DataFrame:
    """The current review of every exception on the cycle's review list (one row each)."""
    d = frame(
        con,
        "SELECT e.exception_id, r.disposition, r.reviewer, r.reviewer_role, r.reason AS review_reason, "
        "r.recorded_utc AS reviewed_utc, r.linked_change_ids, EXISTS (SELECT 1 FROM proposals p WHERE p.run_id = e.run_id AND "
        "p.exception_id = e.exception_id AND p.source = 'planner' AND p.status <> 'rolled_back') AS adjusted "
        "FROM exceptions e LEFT JOIN (SELECT * FROM exception_reviews WHERE run_id = ? "
        "QUALIFY row_number() OVER (PARTITION BY exception_id ORDER BY seq DESC) = 1) r USING (exception_id) "
        "WHERE e.run_id = ? AND e.surfaced",
        [run_id, run_id],
    )
    st = d["disposition"].where(d["disposition"].notna(), PENDING)
    undone = (st == ADJUSTED) & ~d["adjusted"].astype(bool)
    d["review_status"] = st.mask(undone, PENDING)
    shown = d["review_status"] != PENDING
    for c in ("reviewer", "reviewer_role", "review_reason", "reviewed_utc", "linked_change_ids"):
        d[c] = d[c].astype(object).where(shown, None)
    return d.drop(columns=["disposition", "adjusted"])


def review_counts(con: duckdb.DuckDBPyConnection, run_id: str) -> dict[str, int]:
    n = review_view(con, run_id)["review_status"].value_counts()
    return {s: int(n.get(s, 0)) for s in REVIEW_STATUSES}


def refusal(old: str, new: str, role: str, policy: Policy) -> str | None:
    """Why this step is not possible, in planner words; None if it is."""
    if old == new and new != ADJUSTED:
        return f"this exception is already '{REVIEW_TEXT[old]}'"
    if new not in ALLOWED[old]:
        return "an adjustment is in force for this product and region; undo it before changing the review"
    if old == ESCALATED and role != policy.approvals.manager_role:
        return f"this exception is escalated; only the {policy.approvals.manager_role} can close it"
    return None


def record_review(
    con: duckdb.DuckDBPyConnection,
    cyc: dict[str, Any],
    policy: Policy,
    *,
    exception_id: str,
    disposition: str,
    reviewer: str,
    role: str,
    reason: str,
    submission_id: str | None,
    change_ids: list[str] | None = None,
) -> str:
    """Append one review (inside the caller's transaction). Returns the audit id."""
    from mfa.planning_outputs.plan_state import APPROVER_BASIS, os_user

    run_id = cyc["run_id"]
    if cyc["plan_state"] != "DRAFT":
        raise PlanningStateError("the plan is published; reopen it before reviewing exceptions")
    now = review_view(con, run_id).set_index("exception_id")["review_status"]
    if exception_id not in now.index:
        raise PlanningStateError(f"{exception_id}: not on this cycle's review list")
    old = str(now[exception_id])
    if why := refusal(old, disposition, role, policy):
        raise PlanningStateError(f"{exception_id}: {why}")
    if not reason.strip():
        raise PlanningStateError(f"{exception_id}: a review needs a reason")
    body = {
        "exception_id": exception_id,
        "disposition": disposition,
        "previous_status": old,
        "reason": reason,
        "reviewer": reviewer,
        "reviewer_role": role,
        "reviewer_basis": APPROVER_BASIS,
        "os_user": os_user(),
        "submission_id": submission_id,
        "revision": int(cyc["revision"]),
    }
    aid = append_audit(con, run_id, "exception_review", {**body, "change_ids": change_ids or []})
    row = con.execute("SELECT coalesce(max(seq), 0) + 1 FROM exception_reviews").fetchone()
    assert row is not None
    insert_frame(
        con,
        "exception_reviews",
        pd.DataFrame([{"seq": int(row[0]), "run_id": run_id, "cycle": cyc["cycle"], **body,
                       "linked_change_ids": json.dumps(change_ids) if change_ids else None,
                       "recorded_utc": now_utc(), "audit_id": aid}]),
    )  # fmt: skip
    return aid
