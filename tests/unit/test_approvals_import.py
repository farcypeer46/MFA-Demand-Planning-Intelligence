"""HISTORICAL v1 approvals import (audit 2026-12-20), kept with the v1 evidence. The active import is tested in tests/planning."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from mfa.governance_controls.audit import AuditLog, verify
from mfa.planning_outputs.legacy import approvals_v1 as approvals

REFERENCE = pd.DataFrame(
    [
        # change_id, item, region, week, old, new, tier, auto_applied, held
        ("S00001-3", "HOBBIES_1_001", "CA", 267, 38.9123, 33.1456, 2, False, False),
        ("S00002-4", "HOBBIES_1_002", "TX", 268, 10.0, 11.5, 1, False, False),
        ("S00003-5", "HOBBIES_1_003", "WI", 269, 20.0, 20.4, 0, True, False),
        ("S00004-1", "HOBBIES_1_004", "CA", 265, 50.0, 50.3, 0, False, True),
    ],
    columns=["change_id", "item_id", "state_id", "target_idx", "old", "new", "tier", "auto_applied", "held"],
)


def _sheet(*decided: tuple[str, str], **overrides: object) -> pd.DataFrame:
    """Approvals rows as the planner would save them: values rounded to 2 decimals, as in the workbook."""
    out = []
    for cid, decision in decided:
        p = REFERENCE.set_index("change_id").loc[cid]
        row = {
            "change_id": cid,
            "item_id": p["item_id"],
            "state_id": p["state_id"],
            "week_idx": int(p["target_idx"]),
            "current_fcst": round(float(p["old"]), 2),
            "proposed_fcst": round(float(p["new"]), 2),
            "tier": int(p["tier"]),
            "decision": decision,
            "edited_value": None,
            "reason_code": None,
            "approver": None,
            "source": "Retailer calendar",
            "cause": "promo_missing_or_misforecast",
        }
        row.update(overrides.get(cid, {}))  # type: ignore[call-overload]
        out.append(row)
    return pd.DataFrame(out)


def _run(
    monkeypatch, tmp_path: Path, sheet: pd.DataFrame, approver: str | None = "Manager A"
) -> pd.DataFrame:
    monkeypatch.setattr(approvals, "read_approvals", lambda _p: sheet)
    return approvals.import_decisions(
        tmp_path / "wb.xlsx", AuditLog(tmp_path / "a.jsonl"), approver, None, REFERENCE
    )


def test_approve_uses_the_stored_proposal_not_the_rounded_cell(monkeypatch, tmp_path):
    out = _run(monkeypatch, tmp_path, _sheet(("S00001-3", "Approve")))
    assert out.loc[0, "after"] == pytest.approx(33.1456) and out.loc[0, "before"] == pytest.approx(38.9123)
    assert out.loc[0, "approver"] == "Manager A"
    assert verify(tmp_path / "a.jsonl")[0]


@pytest.mark.parametrize(
    "field,value",
    [("proposed_fcst", 90.0), ("current_fcst", 1.0), ("item_id", "HOBBIES_1_999"), ("week_idx", 270)],
)
def test_edited_proposal_cells_are_refused(monkeypatch, tmp_path, field, value):
    sheet = _sheet(("S00001-3", "Approve"), **{"S00001-3": {field: value}})
    with pytest.raises(ValueError, match="differ from the stored proposal"):
        _run(monkeypatch, tmp_path, sheet)
    assert not (tmp_path / "a.jsonl").exists()  # nothing logged before validation passes


@pytest.mark.parametrize("cid", ["S00003-5", "S00004-1"])
def test_decision_on_auto_applied_or_held_change_is_refused(monkeypatch, tmp_path, cid):
    with pytest.raises(ValueError, match="not routed for approval"):
        _run(monkeypatch, tmp_path, _sheet((cid, "Approve")))


@pytest.mark.parametrize("value", [-5.0, float("inf"), float("nan"), "twelve"])
def test_edit_value_must_be_a_non_negative_number(monkeypatch, tmp_path, value):
    sheet = _sheet(("S00002-4", "Edit"), **{"S00002-4": {"edited_value": value}})
    with pytest.raises(ValueError):
        _run(monkeypatch, tmp_path, sheet)


def test_tier2_approval_needs_a_named_approver(monkeypatch, tmp_path):
    with pytest.raises(ValueError, match="named approver"):
        _run(monkeypatch, tmp_path, _sheet(("S00001-3", "Approve")), approver=None)
    named = _sheet(("S00001-3", "Approve"), **{"S00001-3": {"approver": "Manager B"}})
    assert _run(monkeypatch, tmp_path, named, approver=None).loc[0, "approver"] == "Manager B"


def test_tier1_and_rejects_keep_the_fallback_label(monkeypatch, tmp_path):
    sheet = _sheet(("S00002-4", "Approve"), ("S00001-3", "Reject"))
    out = _run(monkeypatch, tmp_path, sheet, approver=None)
    assert out["approver"].tolist() == ["planner", "planner"]
    assert out.loc[1, "after"] == pytest.approx(38.9123)  # reject keeps the stored before value
