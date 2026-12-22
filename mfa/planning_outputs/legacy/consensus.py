"""Consensus demand as the system of record: written by the cycle, changed only by planner decisions and rollbacks.

`consensus_forecast` (DuckDB) holds the current cycle's plan at the planning level (item x state x week). Every cell
remembers the audit id of the change that set it, so any applied change (a Tier 0 auto-apply or a planner Approve /
Edit) can be reversed by its audit id (guardrail 7). Nothing here computes a forecast; it only moves audited values.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from mfa import artifacts
from mfa.frames import rows
from mfa.governance_controls.audit import AuditLog, verify
from mfa.store import tables, write_table

TABLE = "consensus_forecast"


class RollbackRefused(Exception):
    """The audit id does not name a change that is currently applied."""


def build_table(
    forecast_sheet: pd.DataFrame, applied: dict[tuple[str, str, int], str], run_id: str
) -> pd.DataFrame:
    """Planning-level consensus with the audit id of the change behind each cell (empty = statistical)."""
    df = forecast_sheet.rename(columns={"product": "item_id", "customer_region": "state_id"}).copy()
    keys = list(zip(df["item_id"], df["state_id"], df["week_idx"].astype(int), strict=True))
    df["last_change_audit_id"] = [applied.get(k) for k in keys]
    df["last_change_source"] = ["tier0_auto" if applied.get(k) else "statistical" for k in keys]
    df["run_id"] = run_id
    return df


def current_run(con: duckdb.DuckDBPyConnection) -> str | None:
    if TABLE not in tables(con):
        return None
    r = con.execute(f"SELECT MAX(run_id) FROM {TABLE}").fetchone()
    return str(r[0]) if r and r[0] is not None else None


def check_workbook_cycle(
    con: duckdb.DuckDBPyConnection, change_ids: list[str], workbook_run: str | None
) -> None:
    """Refuse an Approvals sheet from another cycle. Change ids repeat across cycles (they name a series and week), so
    the workbook's run-id stamp is the primary check; unknown change ids are a second one."""
    run = current_run(con)
    if run is None or "proposals" not in tables(con):
        raise ValueError("No current cycle in DuckDB: run `make cycle` first")
    if workbook_run != run:
        raise ValueError(
            f"this workbook is from another cycle ({workbook_run or 'no run id stamp'}); the current cycle is {run}"
        )
    known = set(con.execute("SELECT change_id FROM proposals WHERE run_id = ?", [run]).df()["change_id"])
    unknown = sorted(set(change_ids) - known)
    if unknown:
        raise ValueError(
            f"{len(unknown)} change_ids are not proposals of the current cycle {run} (e.g. {unknown[:3]}); "
            "this workbook is from another cycle"
        )


def apply_decisions(con: duckdb.DuckDBPyConnection, decisions: pd.DataFrame) -> dict[str, int]:
    """Write Approve / Edit `after` values into consensus; Reject leaves the cell as it was."""
    cf = con.execute(f"SELECT * FROM {TABLE}").df()
    idx = {
        k: i
        for i, k in enumerate(zip(cf["item_id"], cf["state_id"], cf["week_idx"].astype(int), strict=True))
    }
    applied = 0
    for r in rows(decisions):
        if r.decision not in ("Approve", "Edit"):
            continue
        i = idx.get((r.item_id, r.state_id, int(r.week_idx)))
        if i is None:
            raise ValueError(
                f"{r.change_id}: no consensus cell for {r.item_id} {r.state_id} week {r.week_idx}"
            )
        cf.at[i, "consensus_demand"] = round(float(r.after), 2)
        cf.at[i, "last_change_audit_id"] = r.audit_id
        cf.at[i, "last_change_source"] = f"planner_{str(r.decision).lower()}"
        applied += 1
    write_table(con, TABLE, cf)
    return {"applied": applied, "rejected": int((decisions["decision"] == "Reject").sum())}


def rollback(
    con: duckdb.DuckDBPyConnection, audit: AuditLog, audit_id: str, reason: str, by: str
) -> dict[str, Any]:
    """Reverse one applied change by its audit id: restore its `before` value and log a `rollback` record.

    Refused if the audit log fails verification, the id is unknown, the record is not an applied change, or the
    change is no longer the one in force (already rolled back, superseded, or from an older cycle).
    """
    ok, msg = verify(audit.path)
    if not ok:
        raise RollbackRefused(f"audit log does not verify ({msg}); fix that first")
    rec = next((r for r in audit.records() if r["audit_id"] == audit_id), None)
    if rec is None:
        raise RollbackRefused(f"unknown audit id {audit_id}")
    p = rec["payload"]
    applied = (rec["event"] == "proposal" and p.get("auto_applied")) or (
        rec["event"] == "planner_decision" and p.get("decision") in ("Approve", "Edit")
    )
    if not applied:
        raise RollbackRefused(f"{audit_id} is a {rec['event']} record that did not change the forecast")
    cf = con.execute(f"SELECT * FROM {TABLE}").df()
    hit = cf.index[cf["last_change_audit_id"] == audit_id]
    if len(hit) != 1:
        raise RollbackRefused(
            f"{audit_id} is not the change in force (already rolled back, superseded, or from an older cycle)"
        )
    i = int(hit[0])
    removed = float(cf["consensus_demand"].to_numpy()[i])
    restored = round(float(p["before"]), 2)
    out = audit.append(
        "rollback",
        {
            "target_audit_id": audit_id,
            "item_id": p["item_id"],
            "state_id": p["state_id"],
            "week_idx": int(p["week_idx"]),
            "removed": removed,
            "restored": restored,
            "reason": reason,
            "by": by,
            "run_id": str(cf.at[i, "run_id"]),
        },
    )
    cf.at[i, "consensus_demand"] = restored
    cf.at[i, "last_change_audit_id"] = out["audit_id"]
    cf.at[i, "last_change_source"] = "rollback"
    write_table(con, TABLE, cf)
    return {"rollback_audit_id": out["audit_id"], "removed": removed, "restored": restored}


def export_current(con: duckdb.DuckDBPyConnection, runs_dir: Path) -> Path:
    """Re-export the IBP-style plan after approvals or rollbacks: runs/<run_id>/MFA_IBP_ConsensusDemandExport_<cycle>_CURRENT.csv."""
    cf = con.execute(f"SELECT * FROM {TABLE}").df()
    run = str(cf["run_id"].iloc[0])
    base = artifacts.find_deliverable(runs_dir / run, artifacts.IBP_EXPORT, ".csv")
    path = base.with_name(f"{base.stem}_CURRENT.csv")
    tmp = path.with_suffix(".tmp")
    cf.rename(columns={"item_id": "product", "state_id": "customer_region"}).to_csv(tmp, index=False)
    tmp.replace(path)
    return path
