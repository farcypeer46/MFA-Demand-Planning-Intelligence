"""Forecast approval states S1-S4 (handbook section 6, ADR-003 amendment 3, ADR-037).

S1 statistical forecast -> S2 proposed adjustment -> S3 draft demand plan -> S4 approved and published plan.
Tier 0 changes the draft only. People decide Tier 1 (planner) and Tier 2 (named planning manager). Only an explicit
release by a named person publishes; a published version is never edited, only reopened into a new draft. All functions
work inside the caller's transaction and write their audit record in it.

Identity: the approver is SELF-DECLARED (typed name and role). The operating-system user is recorded next to it as
context. Neither is an authenticated authorization (documented prototype limitation).
"""

from __future__ import annotations

import getpass
import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Any

import duckdb
import pandas as pd

from mfa.config import Policy
from mfa.governance_controls.policy import Decision, PolicyGate, ProposedChange, processing_order
from mfa.planning_outputs.planning_store import (
    APPLIED,
    AWAITING,
    TRANSITIONS,
    PlanningStateError,
    append_audit,
    append_audit_many,
    frame,
    insert_frame,
    now_utc,
    verify_audit,
)
from mfa.planning_outputs.reviews import (
    ADJUSTED,
    ESCALATED,
    INFORMATION,
    NO_CHANGE,
    OPEN,
    PENDING,
    review_view,
)

APPROVER_BASIS = "self-declared attestation (not authenticated)"
CENT = 0.005  # quantities are stored at 0.01-unit precision


class ActionRefused(PlanningStateError):
    """The requested release, reopen or rollback is not permitted in the current state."""


def os_user() -> str:
    try:
        return getpass.getuser()
    except (KeyError, OSError):
        return "unknown"


def named_person(name: object, policy: Policy) -> str | None:
    """The trimmed name if it identifies a person; None for blanks and role words such as 'planner'."""
    if not isinstance(name, str):
        return None
    n = " ".join(name.split())
    if sum(ch.isalpha() for ch in n) < 2 or n.lower() in policy.approvals.generic_names:
        return None
    return n


def cell_filter() -> str:
    return "run_id = ? AND item_id = ? AND state_id = ? AND week_idx = ?"


def forecast_version(fv: pd.DataFrame) -> str:
    """Content hash of the statistical forecast (S1): any change to a forecast, range or price changes the version."""
    cols = ["item_id", "state_id", "week_idx", "fcst", "p10", "p90", "reference_price"]
    d = fv[cols].sort_values(["item_id", "state_id", "week_idx"])
    return "FV-" + hashlib.sha256(d.to_csv(index=False, float_format="%.6f").encode()).hexdigest()[:16]


def plan_hash(df: pd.DataFrame, value: str) -> str:
    d = df[["item_id", "state_id", "week_idx", value]].sort_values(["item_id", "state_id", "week_idx"])
    return hashlib.sha256(d.to_csv(index=False, float_format="%.6f").encode()).hexdigest()


@dataclass
class ProposalMeta:
    """Business context of one proposed change (the policy gate sees only the numbers)."""

    group_key: str
    group_basis: str
    group_title: str
    business_reason: str
    why_change: str
    evidence: str = ""
    cause: str | None = None
    exception_id: str | None = None


@dataclass
class Registered:
    """What happened to a batch of proposals."""

    decisions: dict[str, Decision] = field(default_factory=dict)
    auto_applied_usd: float = 0.0


def group_id(key: str) -> str:
    return "GRP-" + hashlib.sha256(key.encode()).hexdigest()[:8].upper()


def with_group_size(changes: list[ProposedChange], meta: dict[str, ProposalMeta]) -> list[ProposedChange]:
    """Set the number of distinct items sharing each proposal's business event, so the '> N items' rule can fire
    (P4-08). Grouping can only raise a tier."""
    from dataclasses import replace

    items: dict[str, set[str]] = {}
    for c in changes:
        items.setdefault(meta[c.change_id].group_key, set()).add(c.item_id)
    return [replace(c, skus_in_proposal=len(items[meta[c.change_id].group_key])) for c in changes]


def _set_cell(
    con: duckdb.DuckDBPyConnection,
    run_id: str,
    key: tuple[str, str, int],
    value: float,
    change_id: str | None,
    source: str,
    audit_id: str,
    human: bool,
) -> None:
    human_sql = ", human_approved = ?" if human else ""
    params: list[Any] = [value, change_id, source, audit_id, *([value] if human else []), run_id, *key]
    con.execute(
        f"UPDATE consensus SET draft = ?, last_change_id = ?, last_change_source = ?, last_audit_id = ?{human_sql} "
        f"WHERE {cell_filter()}",
        params,
    )


def register_proposals(
    con: duckdb.DuckDBPyConnection,
    cyc: dict[str, Any],
    policy: Policy,
    changes: list[ProposedChange],
    meta: dict[str, ProposalMeta],
) -> Registered:
    """S1 -> S2 for every change, then S2 -> S3 for Tier 0. One proposal per cell; every one is audited."""
    if not changes:
        return Registered()
    run_id = cyc["run_id"]
    cells = [(c.item_id, c.state_id, c.target_idx) for c in changes]
    if len(set(cells)) != len(cells) or len({c.change_id for c in changes}) != len(changes):
        raise PlanningStateError("two proposals for the same product, region and week in one batch")
    used = con.execute(
        "SELECT coalesce(sum(change_usd), 0) FROM proposals WHERE run_id = ? AND route = 'auto_draft'",
        [run_id],
    ).fetchone()
    gate = PolicyGate(policy, auto_applied_usd=float(used[0]) if used else 0.0)
    ordered = processing_order(with_group_size(changes, meta))
    decided = [(c, gate.classify(c)) for c in ordered]
    payloads = [
        {
            "change_id": c.change_id,
            "group_id": group_id(meta[c.change_id].group_key),
            "exception_id": meta[c.change_id].exception_id,
            "source": c.source,
            "item_id": c.item_id,
            "state_id": c.state_id,
            "week_idx": c.target_idx,
            "before": c.old,
            "after": c.new,
            "change_usd": round(c.change_usd, 2) if c.price_known else None,
            "tier": None if d.held else d.tier,
            "route": d.route,
            "reasons": list(d.reasons),
            "policy_version": policy.policy_version,
            "forecast_version": cyc["forecast_version"],
            "input_version": cyc["input_version"],
        }
        for c, d in decided
    ]
    ids = append_audit_many(con, run_id, "proposal", payloads)
    status = {
        "held": "held",
        "auto_draft": "auto_applied",
        "planner": "awaiting_planner",
        "manager": "awaiting_manager",
    }
    now = now_utc()
    insert_frame(
        con,
        "proposals",
        pd.DataFrame(
            [
                {
                    "run_id": run_id,
                    "change_id": c.change_id,
                    "group_id": p["group_id"],
                    "exception_id": p["exception_id"],
                    "item_id": c.item_id,
                    "state_id": c.state_id,
                    "week_idx": c.target_idx,
                    "source": c.source,
                    "cause": meta[c.change_id].cause,
                    "why_change": meta[c.change_id].why_change,
                    "evidence": meta[c.change_id].evidence,
                    "before": c.old,
                    "proposed": c.new,
                    "approved_value": c.new if d.auto_applied else None,
                    "reference_price": c.price if c.price_known else None,
                    "change_usd": c.change_usd if c.price_known else None,
                    "change_pct": None if c.old == 0 else (c.new - c.old) / c.old,
                    "tier": None if d.held else d.tier,
                    "route": d.route,
                    "policy_reasons": "; ".join(d.reasons),
                    "conflict": c.conflicting_signal,
                    "status": status[d.route],
                    "policy_version": policy.policy_version,
                    "forecast_version": cyc["forecast_version"],
                    "created_utc": now,
                    "audit_id": aid,
                }
                for (c, d), p, aid in zip(decided, payloads, ids, strict=True)
            ]
        ).astype({"tier": "Int64"}),
    )
    known = {
        r[0]
        for r in con.execute("SELECT group_id FROM approval_groups WHERE run_id = ?", [run_id]).fetchall()
    }
    groups = {group_id(m.group_key): m for m in meta.values()}
    insert_frame(
        con,
        "approval_groups",
        pd.DataFrame(
            [
                {
                    "run_id": run_id,
                    "group_id": g,
                    "basis": m.group_basis,
                    "title": m.group_title,
                    "business_reason": m.business_reason,
                    "evidence": m.evidence,
                }
                for g, m in sorted(groups.items())
                if g not in known
            ]
        ),
    )
    autos = [(c, aid) for (c, d), aid in zip(decided, ids, strict=True) if d.auto_applied]
    auto_ids = append_audit_many(
        con,
        run_id,
        "auto_applied",
        [
            {
                "change_id": c.change_id,
                "item_id": c.item_id,
                "state_id": c.state_id,
                "week_idx": c.target_idx,
                "before": c.old,
                "after": c.new,
                "applies_to": "draft plan only",
                "policy_version": policy.policy_version,
            }
            for c, _ in autos
        ],
    )
    for (c, _), aid in zip(autos, auto_ids, strict=True):
        _set_cell(
            con,
            run_id,
            (c.item_id, c.state_id, c.target_idx),
            c.new,
            c.change_id,
            "automatic (Tier 0)",
            aid,
            human=False,
        )
    return Registered({c.change_id: d for c, d in decided}, gate.auto_applied_usd)


def _transition(con: duckdb.DuckDBPyConnection, run_id: str, change_id: str, new: str) -> str:
    row = con.execute(
        "SELECT status FROM proposals WHERE run_id = ? AND change_id = ?", [run_id, change_id]
    ).fetchone()
    if row is None:
        raise PlanningStateError(f"{change_id}: not a proposal of this cycle")
    old = str(row[0])
    if new not in TRANSITIONS[old]:
        raise PlanningStateError(f"{change_id}: '{old}' cannot become '{new}'")
    con.execute(
        "UPDATE proposals SET status = ? WHERE run_id = ? AND change_id = ?", [new, run_id, change_id]
    )
    return old


def record_decision(
    con: duckdb.DuckDBPyConnection,
    cyc: dict[str, Any],
    policy: Policy,
    *,
    change_id: str,
    decision: str,
    after: float,
    approver: str,
    role: str,
    reason_code: str | None,
    explanation: str | None,
    submission_id: str | None,
    tier: int | None = None,
) -> str:
    """S2 -> S3 (Approve, Edit) or S2 -> rejected, for one validated human decision. Returns the audit id.
    `tier`: the level of the edited value when it is higher than the proposal's own (never lower)."""
    run_id = cyc["run_id"]
    p = frame(con, "SELECT * FROM proposals WHERE run_id = ? AND change_id = ?", [run_id, change_id])
    if p.empty:
        raise PlanningStateError(f"{change_id}: not a proposal of this cycle")
    r = p.iloc[0]
    if pd.isna(r["tier"]) or r["status"] not in AWAITING:
        raise PlanningStateError(f"{change_id}: is '{r['status']}', so it is not open for a decision")
    if r["forecast_version"] != cyc["forecast_version"]:
        raise PlanningStateError(f"{change_id}: belongs to another forecast version")
    level = max(int(r["tier"]), tier or 0)
    if level == 2 and role != policy.approvals.manager_role:
        raise PlanningStateError(f"{change_id}: needs a decision by the {policy.approvals.manager_role}")
    if not math.isfinite(after) or after < 0:
        raise PlanningStateError(f"{change_id}: the approved forecast must be a number of 0 or more")
    new = {"Approve": "approved", "Edit": "edited", "Reject": "rejected"}[decision]
    old = _transition(con, run_id, change_id, new)
    key = (str(r["item_id"]), str(r["state_id"]), int(r["week_idx"]))
    body = {
        "change_id": change_id,
        "group_id": r["group_id"],
        "exception_id": r["exception_id"],
        "item_id": key[0],
        "state_id": key[1],
        "week_idx": key[2],
        "decision": decision,
        "before": float(r["before"]),
        "proposed": float(r["proposed"]),
        "after": float(after),
        "previous_status": old,
        "new_status": new,
        "tier": level,
        "approver": approver,
        "approver_role": role,
        "approver_basis": APPROVER_BASIS,
        "os_user": os_user(),
        "reason_code": reason_code,
        "explanation": explanation,
        "cause": r["cause"],
        "policy_version": policy.policy_version,
        "forecast_version": cyc["forecast_version"],
        "input_version": cyc["input_version"],
        "submission_id": submission_id,
    }
    aid = append_audit(con, run_id, "decision", body)
    insert_frame(
        con,
        "decisions",
        pd.DataFrame(
            [
                {
                    "decision_id": f"DEC-{aid}",
                    "run_id": run_id,
                    "cycle": cyc["cycle"],
                    **body,
                    "decided_utc": now_utc(),
                    "audit_id": aid,
                }
            ]
        ),
    )
    if decision != "Reject":
        con.execute(
            "UPDATE proposals SET approved_value = ?, tier = ? WHERE run_id = ? AND change_id = ?",
            [after, level, run_id, change_id],
        )
        _set_cell(con, run_id, key, after, change_id, f"{role.lower()} ({decision.lower()})", aid, human=True)
    return aid


def rollback(
    con: duckdb.DuckDBPyConnection,
    cyc: dict[str, Any],
    policy: Policy,
    change_or_audit_id: str,
    reason: str,
    by: str,
    role: str,
) -> dict[str, Any]:
    """Undo one applied change in the draft: the cell returns to its value before the change."""
    if cyc["plan_state"] == "PUBLISHED":
        raise ActionRefused("the plan is published: reopen it before undoing a change")
    name = named_person(by, policy)
    if name is None or not reason.strip():
        raise ActionRefused("undoing a change needs a named person and a reason")
    ok, msg = verify_audit(con)
    if not ok:
        raise ActionRefused(f"the audit log does not verify ({msg}); fix that first")
    run_id = cyc["run_id"]
    p = frame(
        con,
        "SELECT p.* FROM proposals p LEFT JOIN consensus c ON c.run_id = p.run_id AND c.last_change_id = p.change_id "
        "WHERE p.run_id = ? AND (p.change_id = ? OR p.audit_id = ? OR c.last_audit_id = ?)",
        [run_id, change_or_audit_id, change_or_audit_id, change_or_audit_id],
    )
    if p.empty:
        raise ActionRefused(f"{change_or_audit_id} does not name a change of the current cycle")
    r = p.iloc[0]
    if r["status"] not in APPLIED:
        raise ActionRefused(f"{r['change_id']} is '{r['status']}', so there is nothing in force to undo")
    if r["tier"] == 2 and role != policy.approvals.manager_role:
        raise ActionRefused(f"{r['change_id']} was approved by the manager; only that role can undo it")
    old = _transition(con, run_id, str(r["change_id"]), "rolled_back")
    key = (str(r["item_id"]), str(r["state_id"]), int(r["week_idx"]))
    removed, restored = float(r["approved_value"]), float(r["before"])
    aid = append_audit(
        con,
        run_id,
        "rollback",
        {
            "change_id": r["change_id"],
            "item_id": key[0],
            "state_id": key[1],
            "week_idx": key[2],
            "removed": removed,
            "restored": restored,
            "reason": reason,
            "approver": name,
            "approver_role": role,
            "approver_basis": APPROVER_BASIS,
            "os_user": os_user(),
            "policy_version": policy.policy_version,
        },
    )
    _set_cell(con, run_id, key, restored, None, "undone", aid, human=True)
    insert_frame(
        con,
        "decisions",
        pd.DataFrame(
            [
                {
                    "decision_id": f"DEC-{aid}",
                    "run_id": run_id,
                    "cycle": cyc["cycle"],
                    "change_id": r["change_id"],
                    "group_id": r["group_id"],
                    "exception_id": r["exception_id"],
                    "item_id": key[0],
                    "state_id": key[1],
                    "week_idx": key[2],
                    "decision": "Rollback",
                    "before": removed,
                    "proposed": float(r["proposed"]),
                    "after": restored,
                    "previous_status": old,
                    "new_status": "rolled_back",
                    "tier": None if pd.isna(r["tier"]) else int(r["tier"]),
                    "approver": name,
                    "approver_role": role,
                    "approver_basis": APPROVER_BASIS,
                    "os_user": os_user(),
                    "reason_code": None,
                    "explanation": reason,
                    "cause": r["cause"],
                    "policy_version": policy.policy_version,
                    "forecast_version": cyc["forecast_version"],
                    "input_version": cyc["input_version"],
                    "submission_id": None,
                    "decided_utc": now_utc(),
                    "audit_id": aid,
                }
            ]
        ),
    )
    return {"change_id": str(r["change_id"]), "audit_id": aid, "removed": removed, "restored": restored}


class OpenWork(ActionRefused):
    """Unfinished work that the publishing person has not confirmed."""

    def __init__(self, items: list[str]) -> None:
        self.items = items
        super().__init__(
            "Not published. Unfinished work: "
            + "; ".join(items)
            + ". To publish anyway, confirm it: Planner Menu, or "
            "`mfa release ... --acknowledge-open`"
        )


SUMMARY_TEXT = {
    "eligible_exceptions": "Exceptions flagged",
    "selected_exceptions": "On the review list",
    "reviewed_no_change": "Reviewed, no change",
    "adjustment_proposed": "Reviewed, adjustment proposed",
    "not_reviewed": "Not reviewed",
    "information_requested": "Waiting for information",
    "escalated": "Escalated, still open",
    "pending_planner_approvals": "Changes waiting for the planner (left out of the plan)",
    "pending_manager_approvals": "Changes waiting for the manager",
    "rejected_adjustments": "Changes rejected",
    "accepted_manual_adjustments": "Manual changes accepted",
    "accepted_system_proposals": "System proposals accepted",
    "automatic_adjustments": "Automatic changes",
    "consensus_revision": "Plan revision",
}


def publication_summary(con: duckdb.DuckDBPyConnection, cyc: dict[str, Any]) -> dict[str, int]:
    """What stands behind the plan, counted from the decision tables. For a published plan: as stored at its release,
    because undecided planner items lapse then and a later count would hide them."""
    run_id = cyc["run_id"]
    if cyc["plan_state"] == "PUBLISHED":
        kept = con.execute(
            "SELECT summary FROM publications WHERE run_id = ? AND status = 'PUBLISHED'", [run_id]
        ).fetchone()
        if kept is not None and kept[0] is not None:
            return {k: int(v) for k, v in json.loads(kept[0]).items()}
    review = review_view(con, run_id)["review_status"].value_counts()
    e = con.execute(
        "SELECT count(*), count(*) FILTER (surfaced) FROM exceptions WHERE run_id = ?", [run_id]
    ).fetchone()
    p = con.execute(
        "SELECT count(*) FILTER (status = 'awaiting_planner'), count(*) FILTER (status = 'awaiting_manager'), "
        "count(*) FILTER (status = 'rejected'), "
        "count(*) FILTER (status IN ('approved', 'edited') AND source = 'planner'), "
        "count(*) FILTER (status IN ('approved', 'edited') AND source <> 'planner'), "
        "count(*) FILTER (status = 'auto_applied') FROM proposals WHERE run_id = ?",
        [run_id],
    ).fetchone()
    assert e is not None and p is not None
    n = {k: int(review.get(k, 0)) for k in (NO_CHANGE, ADJUSTED, PENDING, INFORMATION, ESCALATED)}
    values = [*e, *n.values(), *p, int(cyc["revision"]) + int(cyc["plan_state"] == "DRAFT")]
    return dict(zip(SUMMARY_TEXT, map(int, values), strict=True))


def open_work(s: dict[str, int]) -> list[str]:
    """Unfinished work in plain words; the manager's open changes are a separate, absolute block."""
    parts = (
        ("not_reviewed", f"{s['not_reviewed']} of {s['selected_exceptions']} exceptions not reviewed"),
        ("information_requested", f"{s['information_requested']} exception(s) waiting for information"),
        ("escalated", f"{s['escalated']} escalated exception(s) still open"),
        (
            "pending_planner_approvals",
            f"{s['pending_planner_approvals']} change(s) not decided by the planner",
        ),
    )
    return [text for k, text in parts if s[k]]


def release(
    con: duckdb.DuckDBPyConnection,
    cyc: dict[str, Any],
    policy: Policy,
    approver: str,
    role: str,
    note: str = "",
    acknowledge_open: bool = False,
) -> dict[str, Any]:
    """S3 -> S4: a named person publishes the draft. Refused while a manager item is open, on any integrity problem,
    and always for the Track B scenario. Unfinished review work does not forbid publishing (no policy says so), but the
    person must confirm it knowingly, and the counts are kept with the plan (ADR-039)."""
    if cyc["track"] != "A":
        raise ActionRefused(
            "this is the Track B scenario built on SYNTHETIC advance information; it can never be published"
        )
    if cyc["plan_state"] == "PUBLISHED":
        raise ActionRefused("the plan is already published; reopen it to make changes")
    name = named_person(approver, policy)
    if name is None:
        raise ActionRefused("publishing needs a named person, not a role or a blank")
    if role not in (policy.approvals.planner_role, policy.approvals.manager_role):
        raise ActionRefused(
            f"publishing needs the role '{policy.approvals.planner_role}' or '{policy.approvals.manager_role}'"
        )
    run_id = cyc["run_id"]
    counts = dict(
        con.execute("SELECT status, count(*) FROM proposals WHERE run_id = ? GROUP BY 1", [run_id]).fetchall()
    )
    if n := counts.get("awaiting_manager", 0):
        raise ActionRefused(f"{n} item(s) still need the {policy.approvals.manager_role}'s decision")
    if problems := integrity_problems(con, cyc, policy):
        raise ActionRefused("the plan does not pass its integrity checks: " + "; ".join(problems[:3]))
    open_planner = int(counts.get("awaiting_planner", 0))
    summary = publication_summary(con, cyc)
    unfinished = open_work(summary)
    if unfinished and not acknowledge_open:
        raise OpenWork(unfinished)
    reviews = review_view(con, run_id)
    not_reviewed = sorted(reviews.loc[reviews["review_status"].isin(OPEN), "exception_id"])
    con.execute(
        "UPDATE proposals SET status = 'lapsed' WHERE run_id = ? AND status = 'awaiting_planner'", [run_id]
    )
    n_versions = con.execute("SELECT count(*) FROM publications WHERE run_id = ?", [run_id]).fetchone()
    version = f"PLAN-{cyc['cycle']}-{run_id.rsplit('-', 1)[-1]}-v{(n_versions[0] if n_versions else 0) + 1}"
    con.execute(
        "INSERT INTO published_plan SELECT ?, c.item_id, c.state_id, c.week_idx, f.week_start, c.statistical, c.draft "
        "FROM consensus c JOIN forecast_versions f USING (run_id, item_id, state_id, week_idx) WHERE c.run_id = ?",
        [version, run_id],
    )
    pub = frame(con, "SELECT * FROM published_plan WHERE plan_version = ?", [version])
    digest = plan_hash(pub, "published")
    aid = append_audit(
        con,
        run_id,
        "release",
        {
            "plan_version": version,
            "plan_sha256": digest,
            "cells": len(pub),
            "approver": name,
            "approver_role": role,
            "approver_basis": APPROVER_BASIS,
            "os_user": os_user(),
            "planner_items_not_decided": open_planner,
            "summary": summary,
            "exceptions_with_open_review": not_reviewed,
            "open_work_acknowledged": bool(unfinished),
            "note": note,
            "policy_version": policy.policy_version,
            "forecast_version": cyc["forecast_version"],
            "input_version": cyc["input_version"],
        },
    )
    insert_frame(
        con,
        "publications",
        pd.DataFrame(
            [
                {
                    "plan_version": version,
                    "run_id": run_id,
                    "revision": int(cyc["revision"]) + 1,
                    "approver": name,
                    "approver_role": role,
                    "approver_basis": APPROVER_BASIS,
                    "os_user": os_user(),
                    "released_utc": now_utc(),
                    "plan_sha256": digest,
                    "planner_items_not_decided": open_planner,
                    "status": "PUBLISHED",
                    "note": note,
                    "audit_id": aid,
                    "open_work_acknowledged": bool(unfinished),
                    "summary": json.dumps(summary),
                }
            ]
        ),
    )
    con.execute("UPDATE cycles SET plan_state = 'PUBLISHED' WHERE run_id = ?", [run_id])
    return {
        "plan_version": version,
        "plan_sha256": digest,
        "not_decided": open_planner,
        "summary": summary,
        "open_work": unfinished,
        "audit_id": aid,
    }


def reopen(
    con: duckdb.DuckDBPyConnection, cyc: dict[str, Any], policy: Policy, approver: str, role: str, reason: str
) -> dict[str, Any]:
    """S4 -> S3: start a new draft from the published plan. The published version stays stored exactly as released."""
    if cyc["plan_state"] != "PUBLISHED":
        raise ActionRefused("the plan is not published, so there is nothing to reopen")
    name = named_person(approver, policy)
    if name is None or not reason.strip():
        raise ActionRefused("reopening needs a named person and a reason")
    if role not in (policy.approvals.planner_role, policy.approvals.manager_role):
        raise ActionRefused("reopening needs a planner or manager role")
    run_id = cyc["run_id"]
    row = con.execute(
        "SELECT plan_version FROM publications WHERE run_id = ? AND status = 'PUBLISHED'", [run_id]
    ).fetchone()
    if row is None:
        raise ActionRefused("no published version is recorded: run `mfa check-state`")
    aid = append_audit(
        con,
        run_id,
        "reopen",
        {
            "plan_version": row[0],
            "reason": reason,
            "approver": name,
            "approver_role": role,
            "approver_basis": APPROVER_BASIS,
            "os_user": os_user(),
        },
    )
    con.execute("UPDATE publications SET status = 'REOPENED' WHERE plan_version = ?", [row[0]])
    con.execute("UPDATE cycles SET plan_state = 'DRAFT' WHERE run_id = ?", [run_id])
    con.execute(
        "UPDATE proposals SET status = 'awaiting_planner' WHERE run_id = ? AND status = 'lapsed'", [run_id]
    )
    return {"plan_version": row[0], "audit_id": aid}


def bump_revision(con: duckdb.DuckDBPyConnection, run_id: str) -> int:
    con.execute("UPDATE cycles SET revision = revision + 1 WHERE run_id = ?", [run_id])
    row = con.execute("SELECT revision FROM cycles WHERE run_id = ?", [run_id]).fetchone()
    assert row is not None
    return int(row[0])


def integrity_problems(con: duckdb.DuckDBPyConnection, cyc: dict[str, Any], policy: Policy) -> list[str]:
    """Read-only invariants of the current plan. An empty list means the stored state is consistent."""
    run_id = cyc["run_id"]
    out: list[str] = []
    ok, msg = verify_audit(con)
    if not ok:
        out.append(f"audit chain broken: {msg}")
    fv = frame(con, "SELECT * FROM forecast_versions WHERE run_id = ?", [run_id])
    if fv.empty or forecast_version(fv) != cyc["forecast_version"]:
        out.append("the statistical forecast changed after the cycle was created")
    applied = "', '".join(APPLIED)

    def count(sql: str, params: list[Any]) -> int:
        row = con.execute(sql, params).fetchone()
        return int(row[0]) if row else 0

    checks = [
        (
            "consensus cells differ from the forecast cells",
            "SELECT count(*) FROM consensus c FULL JOIN (SELECT * FROM forecast_versions WHERE run_id = ?) f "
            "USING (run_id, item_id, state_id, week_idx) WHERE coalesce(c.run_id, f.run_id) = ? AND "
            "(c.statistical IS NULL OR f.fcst IS NULL OR c.statistical <> f.fcst)",
            [run_id, run_id],
        ),
        (
            "draft cells changed without an applied proposal",
            f"SELECT count(*) FROM consensus c LEFT JOIN proposals p ON p.run_id = c.run_id "
            f"AND p.change_id = c.last_change_id WHERE c.run_id = ? AND ("
            f"(c.last_change_id IS NULL AND abs(c.draft - c.statistical) > {CENT}) OR "
            f"(c.last_change_id IS NOT NULL AND (p.change_id IS NULL OR p.status NOT IN ('{applied}') "
            f"OR abs(c.draft - p.approved_value) > {CENT} OR p.item_id <> c.item_id OR p.state_id <> c.state_id "
            f"OR p.week_idx <> c.week_idx)))",
            [run_id],
        ),
        (
            "applied proposals that are not in the draft",
            f"SELECT count(*) FROM proposals p LEFT JOIN consensus c ON c.run_id = p.run_id AND "
            f"c.last_change_id = p.change_id WHERE p.run_id = ? AND p.status IN ('{applied}') "
            f"AND c.last_change_id IS NULL",
            [run_id],
        ),
        (
            "automatic changes outside Tier 0",
            "SELECT count(*) FROM proposals WHERE run_id = ? AND status = 'auto_applied' "
            "AND (tier <> 0 OR conflict OR route <> 'auto_draft')",
            [run_id],
        ),
        (
            "approved changes without exactly one matching human decision",
            "SELECT count(*) FROM (SELECT p.change_id, count(d.decision_id) n FROM proposals p LEFT JOIN decisions d "
            "ON d.run_id = p.run_id AND d.change_id = p.change_id AND d.decision IN ('Approve', 'Edit') "
            "AND d.after = p.approved_value AND d.forecast_version = p.forecast_version "
            "WHERE p.run_id = ? AND p.status IN ('approved', 'edited') GROUP BY 1 HAVING n <> 1)",
            [run_id],
        ),
        (
            "manager items decided by another role",
            "SELECT count(*) FROM decisions WHERE run_id = ? AND tier = 2 AND approver_role <> ?",
            [run_id, policy.approvals.manager_role],
        ),
        (
            "proposals or decisions without their audit record",
            "SELECT count(*) FROM (SELECT audit_id FROM proposals WHERE run_id = ? UNION ALL "
            "SELECT audit_id FROM decisions WHERE run_id = ?) x WHERE audit_id NOT IN (SELECT audit_id FROM audit_log)",
            [run_id, run_id],
        ),
        (
            "exception reviews that do not match their audit record",
            "SELECT count(*) FROM exception_reviews r LEFT JOIN audit_log a USING (audit_id) WHERE r.run_id = ? AND ("
            "a.record IS NULL OR concat_ws('|', r.exception_id, r.disposition, r.previous_status, r.reviewer, "
            "r.reviewer_role, r.reason) IS DISTINCT FROM concat_ws('|', a.record->>'$.payload.exception_id', "
            "a.record->>'$.payload.disposition', a.record->>'$.payload.previous_status', "
            "a.record->>'$.payload.reviewer', a.record->>'$.payload.reviewer_role', a.record->>'$.payload.reason'))",
            [run_id],
        ),
        (
            "recorded exception reviews that are missing",
            "SELECT count(*) FROM audit_log a WHERE a.run_id = ? AND a.event = 'exception_review' "
            "AND a.audit_id NOT IN (SELECT audit_id FROM exception_reviews)",
            [run_id],
        ),
    ]
    out += [f"{n} {what}" for what, sql, params in checks if (n := count(sql, params))]
    out += _publication_problems(con, cyc)
    return out


def _publication_problems(con: duckdb.DuckDBPyConnection, cyc: dict[str, Any]) -> list[str]:
    out = []
    pubs = frame(con, "SELECT * FROM publications WHERE run_id = ?", [cyc["run_id"]])
    for r in pubs.to_dict("records"):
        plan = frame(con, "SELECT * FROM published_plan WHERE plan_version = ?", [r["plan_version"]])
        if plan_hash(plan, "published") != r["plan_sha256"]:
            out.append(f"published plan {r['plan_version']} was altered after its release")
        rec = con.execute("SELECT record FROM audit_log WHERE audit_id = ?", [r["audit_id"]]).fetchone()
        if rec is None or json.loads(rec[0])["payload"].get("plan_sha256") != r["plan_sha256"]:
            out.append(f"published plan {r['plan_version']} does not match its release record")
        elif isinstance(r["summary"], str) and json.loads(r["summary"]) != json.loads(rec[0])["payload"].get(
            "summary"
        ):
            out.append(f"the summary of published plan {r['plan_version']} differs from its release record")
    live = pubs[pubs["status"] == "PUBLISHED"]
    if (cyc["plan_state"] == "PUBLISHED") != (len(live) == 1):
        out.append("plan state and published versions disagree")
    if cyc["plan_state"] == "PUBLISHED" and len(live) == 1:
        row = con.execute(
            "SELECT count(*) FROM consensus c JOIN published_plan p ON p.plan_version = ? AND p.item_id = c.item_id "
            "AND p.state_id = c.state_id AND p.week_idx = c.week_idx WHERE c.run_id = ? AND p.published = c.draft",
            [live.iloc[0]["plan_version"], cyc["run_id"]],
        ).fetchone()
        n = con.execute("SELECT count(*) FROM consensus WHERE run_id = ?", [cyc["run_id"]]).fetchone()
        if row != n:
            out.append("the published plan differs from the plan it was released from")
    return out


__all__ = [
    "APPLIED",
    "AWAITING",
    "ActionRefused",
    "integrity_problems",
    "record_decision",
    "register_proposals",
]
