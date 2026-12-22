"""Consensus system of record: Tier 0 rollback by audit id and the refusal cases (guardrail 7)."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from mfa.governance_controls.audit import AuditLog
from mfa.planning_outputs.legacy import consensus
from mfa.store import connect, write_table


def _setup(tmp_path: Path) -> tuple[Path, AuditLog, str, str]:
    audit = AuditLog(tmp_path / "audit.jsonl")
    base = {
        "item_id": "I1",
        "state_id": "CA",
        "week_idx": 10,
        "before": 100.0,
        "after": 104.0,
        "run_id": "cycle-x",
    }
    auto = audit.append("proposal", {**base, "change_id": "S1", "auto_applied": True, "tier": 0})
    held = audit.append(
        "proposal", {**base, "week_idx": 11, "change_id": "S2", "auto_applied": False, "tier": 1}
    )
    sheet = pd.DataFrame(
        {
            "product": ["I1", "I1"],
            "customer_region": ["CA", "CA"],
            "week_idx": [10, 11],
            "statistical_forecast": [100.0, 100.0],
            "consensus_demand": [104.0, 100.0],
        }
    )
    db = tmp_path / "t.duckdb"
    with connect(db) as con:
        write_table(
            con,
            consensus.TABLE,
            consensus.build_table(sheet, {("I1", "CA", 10): auto["audit_id"]}, "cycle-x"),
        )
    return db, audit, auto["audit_id"], held["audit_id"]


def test_tier0_auto_change_rolls_back_to_before(tmp_path: Path) -> None:
    db, audit, auto_id, _ = _setup(tmp_path)
    with connect(db) as con:
        out = consensus.rollback(con, audit, auto_id, "promo cancelled", "planner")
        row = con.execute(
            f"SELECT consensus_demand, last_change_source FROM {consensus.TABLE} WHERE week_idx = 10"
        ).fetchone()
    assert out["removed"] == 104.0 and out["restored"] == 100.0
    assert row == (100.0, "rollback")
    assert audit.records()[-1]["event"] == "rollback"


def test_change_that_was_never_applied_is_refused(tmp_path: Path) -> None:
    db, audit, _, held_id = _setup(tmp_path)
    with connect(db) as con, pytest.raises(consensus.RollbackRefused, match="did not change"):
        consensus.rollback(con, audit, held_id, "x", "planner")


def test_tampered_audit_log_blocks_rollback(tmp_path: Path) -> None:
    db, audit, auto_id, _ = _setup(tmp_path)
    lines = audit.path.read_text().splitlines()
    rec = json.loads(lines[0])
    rec["payload"]["before"] = 1.0  # someone edits the "before" value to roll back to
    lines[0] = json.dumps(rec)
    audit.path.write_text("\n".join(lines) + "\n")
    with connect(db) as con, pytest.raises(consensus.RollbackRefused, match="does not verify"):
        consensus.rollback(con, audit, auto_id, "x", "planner")
