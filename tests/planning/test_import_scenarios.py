"""The 18 re-import scenarios, executed against an isolated planning database. In every refused case the database, the
audit chain, the pointer and the current workbook must stay exactly as they were."""

from __future__ import annotations

import threading

import openpyxl
import pytest

from mfa.planning_outputs import workbook as wbk
from mfa.planning_outputs.approvals import AlreadyImported, WorkbookRejected, import_workbook
from mfa.planning_outputs.commands import do_release, do_rollback
from mfa.planning_outputs.planning_store import PlanningStateError, verify_audit
from tests.planning.conftest import MANAGER, PLANNER, Book

WHY = "Confirmed with the account team"


def refused(plan, path, *expected: str) -> str:
    before = plan.state()
    with pytest.raises(WorkbookRejected) as e:
        import_workbook(plan.cfg, path)
    text = str(e.value)
    for x in expected:
        assert x in text, text
    assert plan.state() == before, "a refused workbook changed something"
    return text


def draft(plan, key: str) -> tuple[float, float, float]:
    r = plan.q(
        "SELECT c.statistical, c.draft, c.human_approved FROM consensus c JOIN proposals p USING (run_id, item_id, "
        "state_id, week_idx) WHERE p.change_id = ?",
        [plan.ids[key]],
    ).iloc[0]
    return float(r["statistical"]), float(r["draft"]), float(r["human_approved"])


def test_01_valid_import(plan):
    b = Book(plan.book())
    b.decide(plan.ids["planner"], "Approve")
    b.decide(plan.ids["event_a"], "Reject", reason_code="customer_info")
    b.decide(plan.ids["manager"], "Approve", explanation=WHY, name="Kim Example", role=MANAGER)
    p = plan.q("SELECT before, proposed FROM proposals WHERE change_id = ?", [plan.ids["event_b"]]).iloc[0]
    value = round((p["before"] + p["proposed"]) / 2, 2)
    b.decide(plan.ids["event_b"], "Edit", new_value=value, reason_code="promo_info", explanation=WHY)
    rev = int(plan.cycle()["revision"])
    out = import_workbook(plan.cfg, b.save())
    r = out.result
    assert (r.decisions, r.approved, r.edited, r.rejected) == (4, 2, 1, 1)
    assert int(plan.cycle()["revision"]) == rev + 1 and plan.book().parent == out.folder
    assert [plan.status(k) for k in ("planner", "manager", "event_a", "event_b")] == [
        "approved", "approved", "rejected", "edited"]  # fmt: skip
    s, d, h = draft(plan, "event_a")
    assert s == d == h  # a rejected change never touches the plan
    assert draft(plan, "event_b")[1:] == (value, value)
    dec = plan.q("SELECT * FROM decisions WHERE change_id = ?", [plan.ids["manager"]]).iloc[0]
    assert dec["approver"] == "Kim Example" and dec["approver_role"] == MANAGER and dec["tier"] == 2
    for col in ("run_id", "cycle", "item_id", "state_id", "week_idx", "before", "proposed", "after", "previous_status",
                "new_status", "policy_version", "forecast_version", "input_version", "decided_utc", "submission_id"):  # fmt: skip
        assert dec[col] is not None and str(dec[col]) != "", col
    assert "not authenticated" in dec["approver_basis"]


def test_02_duplicate_import_changes_nothing(plan):
    b = Book(plan.book())
    b.decide(plan.ids["planner"], "Approve")
    f = b.save()
    import_workbook(plan.cfg, f)
    before = plan.state()
    with pytest.raises(AlreadyImported, match="already recorded"):
        import_workbook(plan.cfg, f)
    assert plan.state() == before


def test_03_stale_workbook(plan):
    old = Book(plan.book())
    b = Book(plan.book())
    b.decide(plan.ids["planner"], "Approve")
    import_workbook(plan.cfg, b.save())
    old.decide(plan.ids["event_a"], "Approve")
    refused(plan, old.save("old.xlsx"), "out of date", "Enter your decisions in the current workbook")


def test_04_incorrect_cycle(plan):
    b = Book(plan.book())
    b.decide(plan.ids["planner"], "Approve")
    b.wb[wbk.META]["B2"] = "cycle-of-another-month"
    refused(plan, b.save(), "belongs to another planning cycle")


def test_04b_scenario_workbook_is_refused_by_the_plan(plan):
    from mfa.planner_menu import current_workbook

    b = Book(current_workbook(plan.cfg, "B"))
    refused(plan, b.save(), "belongs to Track B, not Track A")


def test_05_missing_required_column(plan):
    b = Book(plan.book())
    b.decide(plan.ids["planner"], "Approve")
    ws = b.wb[wbk.APPROVE]
    next(c for c in ws[wbk.HEADER_ROW] if c.value == "Reason code").value = "Notes"
    refused(plan, b.save(), "Approvals: column 'Reason code' is missing or repeated")


def test_06_modified_product_identifier(plan):
    b = Book(plan.book())
    r = b.decide(plan.ids["planner"], "Approve")
    b.cell(wbk.APPROVE, r, "item_id").value = "OTHER_1_001"
    refused(plan, b.save(), f"Approvals row {r}: protected value 'Product' was changed")


@pytest.mark.parametrize("second", ["Approve", "Reject"])
@pytest.mark.parametrize("on_top", [True, False])
def test_07_duplicate_decision_is_refused_in_any_row_order(plan, second, on_top):
    """Identical and contradictory repeats, with the copy above or below the original (P4-03)."""
    b = Book(plan.book())
    ws, cid = b.wb[wbk.APPROVE], plan.ids["planner"]
    src = b.decide(cid, "Approve")
    n = len(wbk.APPROVAL_COLS)
    copy = [ws.cell(src, c).value for c in range(1, n + 1)]
    copy[[c.key for c in wbk.APPROVAL_COLS].index("decision")] = second
    copy[[c.key for c in wbk.APPROVAL_COLS].index("reason_code")] = "data_issue"
    dst = ws.max_row + 1
    for c, v in enumerate(copy, 1):
        ws.cell(dst, c).value = v
    if on_top:  # swap the two rows
        for c in range(1, n + 1):
            ws.cell(src, c).value, ws.cell(dst, c).value = ws.cell(dst, c).value, ws.cell(src, c).value
    refused(
        plan,
        b.save(),
        f"{cid} appears more than once (rows {src}, {dst})",
        f"{cid} is decided more than once",
    )


@pytest.mark.parametrize("bad", ["Maybe", "approve!", "1"])
def test_08_invalid_decision(plan, bad):
    b = Book(plan.book())
    r = b.decide(plan.ids["planner"], bad)
    refused(plan, b.save(), f"Approvals row {r}: decision '{bad}' is not one of")


def test_09_missing_mandatory_reason_and_justification(plan):
    b = Book(plan.book())
    r1 = b.decide(plan.ids["planner"], "Reject")
    r2 = b.decide(
        plan.ids["event_a"], "Edit", new_value=1.0, reason_code="promo_info"
    )  # far outside the range
    r3 = b.decide(plan.ids["manager"], "Approve", name="Kim Example", role=MANAGER)
    r4 = b.decide(plan.ids["event_b"], "Reject", reason_code="because")
    text = refused(plan, b.save(), f"row {r1}: a reason code is needed", f"row {r4}: reason code 'because'")
    assert f"row {r2}: an explanation of at least 10 characters is needed" in text
    assert f"row {r3}: an explanation of at least 10 characters is needed (manager-level change)" in text


def test_10_invalid_override(plan):
    b = Book(plan.book())
    r1 = b.decide(plan.ids["planner"], "Edit", reason_code="promo_info", new_value="about 20")
    r2 = b.decide(plan.ids["event_a"], "Edit", reason_code="promo_info")
    r3 = b.decide(plan.ids["event_b"], "Approve", new_value=12.0)
    r4 = b.decide(plan.ids["conflict"], "Edit", reason_code="promo_info", new_value=True)
    refused(plan, b.save(), f"row {r1}: New value must be a number", f"row {r2}: Edit needs a new value",
            f"row {r3}: a new value is only allowed with Edit", f"row {r4}: New value must be a number")  # fmt: skip


def test_10b_an_edit_is_classified_again(plan):
    """A planner-level proposal edited to a manager-size change needs the manager."""
    p = plan.q("SELECT before FROM proposals WHERE change_id = ?", [plan.ids["planner"]]).iloc[0]
    big = round(float(p["before"]) * 1.9, 2)
    b = Book(plan.book())
    r = b.decide(plan.ids["planner"], "Edit", new_value=big, reason_code="promo_info", explanation=WHY)
    refused(plan, b.save(), f"row {r}: this change needs the {MANAGER}")
    b.decide(plan.ids["planner"], "Edit", name="Kim Example", role=MANAGER)
    import_workbook(plan.cfg, b.save("again.xlsx"))
    assert plan.q("SELECT tier FROM decisions").iloc[0, 0] == 2 and draft(plan, "planner")[1] == big


def test_11_negative_forecast(plan):
    b = Book(plan.book())
    r = b.decide(plan.ids["planner"], "Edit", new_value=-5, reason_code="promo_info", explanation=WHY)
    refused(plan, b.save(), f"row {r}: New value cannot be negative")


@pytest.mark.parametrize(
    ("sheet", "key"),
    [
        (wbk.APPROVE, "proposed"),
        (wbk.APPROVE, "level"),
        (wbk.APPROVE, "before"),
        (wbk.GROUPS, "absolute_usd"),
    ],
)
def test_12_modified_protected_value(plan, sheet, key):
    b = Book(plan.book())
    r = b.decide(plan.ids["planner"], "Approve")
    if sheet == wbk.GROUPS:
        r = b.group_row(plan.ids["planner"])
    cell = b.cell(sheet, r, key)
    cell.value = "Planner!" if isinstance(cell.value, str) else (cell.value or 0) + 1
    refused(plan, b.save(), f"{sheet} row {r}: protected value")


@pytest.mark.parametrize("sheet", [wbk.INBOX, wbk.DETAIL, wbk.MONEY, wbk.SUMMARY, wbk.HISTORY])
def test_12b_every_other_sheet_is_compared_too(plan, sheet):
    b = Book(plan.book())
    b.decide(plan.ids["planner"], "Approve")
    b.wb[sheet]["A7"] = "changed"
    what = (
        "protected value '#'" if sheet == wbk.INBOX else "protected cell A7"
    )  # a sheet with input cells names the column
    refused(plan, b.save(), f"{sheet} row 7: {what} was changed")


def test_13_unexpected_formula(plan):
    b = Book(plan.book())
    r1 = b.decide(plan.ids["planner"], "Edit", new_value="=1+1", reason_code="promo_info")
    r2 = b.decide(plan.ids["event_a"], "Approve", explanation='=HYPERLINK("http://example.invalid","x")')
    b.wb[wbk.DETAIL]["C9"] = "=A1"
    b.cell(wbk.APPROVE, r2, "change_usd").value = "=5*5"
    refused(plan, b.save(), f"row {r1}: New value must be a typed number, not a formula",
            f"row {r2}: Explanation must be typed, not a formula", "Forecast Detail row 9: unexpected formula in C9",
            f"row {r2}: unexpected formula in 'Change ($)'")  # fmt: skip


def test_14_deleted_proposal(plan):
    b = Book(plan.book())
    b.decide(plan.ids["planner"], "Approve")
    b.wb[wbk.APPROVE].delete_rows(b.row(plan.ids["event_a"]))
    refused(plan, b.save(), f"Approvals: the row for {plan.ids['event_a']} was deleted")


def test_15_partially_invalid_workbook_records_nothing(plan):
    b = Book(plan.book())
    b.decide(plan.ids["planner"], "Approve")
    b.decide(plan.ids["event_a"], "Approve")
    r = b.decide(plan.ids["event_b"], "Reject")  # one missing reason among valid rows
    refused(plan, b.save(), f"row {r}: a reason code is needed")
    assert plan.q("SELECT count(*) FROM decisions").iloc[0, 0] == 0
    assert not (plan.q("SELECT event FROM audit_log")["event"].isin(["decision", "workbook_imported"])).any()


def test_16_conflicting_planner_and_manager_decisions(plan):
    """Planner approves one change of an event on its row, the manager rejects the whole event."""
    b = Book(plan.book())
    b.decide(plan.ids["event_a"], "Approve")
    g = b.group_row(plan.ids["event_a"])
    for k, v in {
        "decision": "Reject",
        "reason_code": "disagree_other",
        "name": "Kim Example",
        "role": MANAGER,
    }.items():
        b.cell(wbk.GROUPS, g, k).value = v
    refused(
        plan, b.save(), f"{plan.ids['event_a']} is decided more than once", "Approval Groups row", "keep one"
    )


def test_16b_a_decided_change_is_closed_for_everyone(plan):
    b = Book(plan.book())
    b.decide(plan.ids["planner"], "Approve")
    import_workbook(plan.cfg, b.save())
    later = Book(plan.book(), "Kim Example", MANAGER)
    r = later.decide(plan.ids["planner"], "Reject", reason_code="data_issue")
    refused(plan, later.save("later.xlsx"), f"row {r}: this change is not open for a decision")


def _settle(plan) -> None:
    b = Book(plan.book(), "Kim Example", MANAGER)
    b.decide(plan.ids["manager"], "Approve", explanation=WHY)
    b.decide(plan.ids["planner"], "Approve")
    import_workbook(plan.cfg, b.save("settle.xlsx"))


def test_17_import_after_publication(plan):
    _settle(plan)
    before_release = Book(plan.book())
    before_release.decide(plan.ids["event_a"], "Approve")
    f = before_release.save("late.xlsx")
    do_release(plan.cfg, "Sam Example", PLANNER, acknowledge_open=True)
    refused(plan, f, "The plan is published")
    current = Book(plan.book())
    current.decide(plan.ids["event_a"], "Approve")
    refused(plan, current.save("late2.xlsx"), "The plan is published")


def test_18_forecast_changed_after_approval(plan):
    """If the statistical forecast under an approval changes, the state is refused and cannot be published."""
    import duckdb

    from mfa.planning_outputs.planning_store import store_path

    _settle(plan)
    with duckdb.connect(str(store_path(plan.cfg, "A"))) as con:
        con.execute("UPDATE forecast_versions SET fcst = fcst + 3 WHERE h = 5")
    before = plan.state()
    b = Book(plan.book())
    b.decide(plan.ids["event_a"], "Approve")
    with pytest.raises((WorkbookRejected, PlanningStateError)):
        import_workbook(plan.cfg, b.save())
    with pytest.raises(PlanningStateError, match="statistical forecast changed"):
        do_release(plan.cfg, "Sam Example", PLANNER, acknowledge_open=True)
    assert plan.state() == before


# ------------------------------------------------------------------------------------------- identity and completeness
@pytest.mark.parametrize(("name", "role", "why"), [
    (None, PLANNER, "a person's name is needed"),
    ("planner", PLANNER, "a person's name is needed"),
    ("Sam Example", None, "the role must be"),
    ("Sam Example", "Chef", "the role must be"),
])  # fmt: skip
def test_a_named_person_with_a_role_is_required(plan, name, role, why):
    b = Book(plan.book(), name, role)
    b.decide(plan.ids["planner"], "Approve")
    refused(plan, b.save(), why)


def test_planner_cannot_decide_a_manager_item(plan):
    b = Book(plan.book())
    r = b.decide(plan.ids["manager"], "Approve", explanation=WHY)
    refused(plan, b.save(), f"row {r}: this change needs the {MANAGER}")


def test_half_filled_row_and_empty_workbook(plan):
    b = Book(plan.book())
    r = b.row(plan.ids["planner"])
    b.cell(wbk.APPROVE, r, "explanation").value = "started typing"
    refused(plan, b.save(), f"row {r}: other cells are filled in, but the decision is missing")
    refused(plan, Book(plan.book()).save("empty.xlsx"), "nothing to record")


def test_not_a_planner_workbook(plan, tmp_path):
    wb = openpyxl.Workbook()
    wb.save(tmp_path / "x.xlsx")
    refused(plan, tmp_path / "x.xlsx", "not a planner workbook")
    (tmp_path / "broken.xlsx").write_bytes(b"not a zip file")
    refused(plan, tmp_path / "broken.xlsx", "cannot be read as an Excel workbook")
    refused(plan, tmp_path / "missing.xlsx", "File not found")
    refused(plan, tmp_path / "book.xlsm", ".xlsx format")


# ------------------------------------------------------------------------------------------ groups and new adjustments
def test_group_decision_applies_to_every_open_member(plan):
    b = Book(plan.book())
    g = b.group_row(plan.ids["event_a"])
    assert g == b.group_row(plan.ids["event_b"])
    b.cell(wbk.GROUPS, g, "decision").value = "Approve"
    out = import_workbook(plan.cfg, b.save()).result
    assert out.approved == 2 and plan.status("event_a") == plan.status("event_b") == "approved"
    assert plan.q("SELECT count(DISTINCT audit_id) FROM decisions").iloc[0, 0] == 2  # one record per cell


def _free_cell(plan, h: int) -> dict:
    return dict(
        plan.q(
            "SELECT f.* FROM forecast_versions f JOIN consensus c USING (run_id, item_id, state_id, week_idx) WHERE f.h = ? "
            "AND c.last_change_id IS NULL AND f.fcst > 5 AND f.run_id = (SELECT run_id FROM cycles WHERE is_current) "
            "AND NOT EXISTS (SELECT 1 FROM proposals p WHERE p.run_id = f.run_id AND p.item_id = f.item_id AND "
            "p.state_id = f.state_id AND p.week_idx = f.week_idx) ORDER BY f.fcst DESC LIMIT 1",
            [h],
        ).iloc[0]
    )


def test_new_adjustment_small_and_large(plan):
    a, big = _free_cell(plan, 6), _free_cell(plan, 7)
    b = Book(plan.book())
    b.new(0, item_id=a["item_id"], state_id=a["state_id"], week_start=wbk.as_date(a["week_start"]),
          new_value=round(a["fcst"] * 1.1, 2), reason_code="customer_info", explanation=WHY)  # fmt: skip
    b.new(3, item_id=big["item_id"], state_id=big["state_id"], week_start=wbk.as_date(big["week_start"]),
          new_value=round(big["fcst"] * 2, 2), reason_code="customer_info", explanation=WHY)  # fmt: skip
    r = import_workbook(plan.cfg, b.save()).result
    assert (r.new_adjustments, r.sent_to_manager) == (2, 1)
    p = plan.q("SELECT * FROM proposals WHERE source = 'planner' ORDER BY change_usd")
    assert sorted(p["status"]) == ["approved", "awaiting_manager"]
    c = plan.q("SELECT draft, statistical FROM consensus WHERE item_id = ? AND state_id = ? AND week_idx = ? AND run_id = ?",
               [big["item_id"], big["state_id"], int(big["week_idx"]), big["run_id"]]).iloc[0]  # fmt: skip
    assert c["draft"] == c["statistical"]  # the large one waits for the manager


def test_new_adjustment_problems(plan):
    a = _free_cell(plan, 6)
    good = {"item_id": a["item_id"], "state_id": a["state_id"], "week_start": wbk.as_date(a["week_start"]),
            "new_value": 7.0, "reason_code": "customer_info", "explanation": WHY}  # fmt: skip
    b = Book(plan.book())
    b.new(0, **good)
    b.new(1, **{**good, "new_value": 8.0})
    r3 = b.new(2, **{**good, "item_id": "NOPE"})
    r4 = b.new(3, **{**good, "new_value": -1})
    r5 = b.new(4, **{**good, "week_start": "2001-01-06"})
    r6 = b.new(5, **{**good, "new_value": round(a["fcst"], 2)})
    refused(plan, b.save(), "is entered more than once", f"row {r3}: product 'NOPE'", f"row {r4}: New forecast cannot be",
            f"row {r5}: week '2001-01-06'", f"row {r6}: the new forecast equals the current plan")  # fmt: skip


def test_new_adjustment_on_an_open_or_changed_week_is_refused(plan):
    b = Book(plan.book())
    rows = []
    for i, k in enumerate(("planner", "auto")):
        p = plan.q("SELECT p.*, f.week_start FROM proposals p JOIN forecast_versions f USING (run_id, item_id, state_id, "
                   "week_idx) WHERE change_id = ?", [plan.ids[k]]).iloc[0]  # fmt: skip
        rows.append(b.new(i, item_id=p["item_id"], state_id=p["state_id"], week_start=wbk.as_date(p["week_start"]),
                          new_value=3.0, reason_code="customer_info", explanation=WHY))  # fmt: skip
    refused(plan, b.save(), f"row {rows[0]}: a proposed change for this week is still open",
            f"row {rows[1]}: this week already has an applied change")  # fmt: skip


def test_a_week_can_be_adjusted_again_after_undo(plan):
    p = plan.q("SELECT p.*, f.week_start FROM proposals p JOIN forecast_versions f USING (run_id, item_id, state_id, "
               "week_idx) WHERE change_id = ?", [plan.ids["auto"]]).iloc[0]  # fmt: skip
    do_rollback(plan.cfg, plan.ids["auto"], "Sam Example", PLANNER, "entered twice")
    b = Book(plan.book())
    b.new(0, item_id=p["item_id"], state_id=p["state_id"], week_start=wbk.as_date(p["week_start"]),
          new_value=round(p["before"] * 1.1, 2), reason_code="customer_info", explanation=WHY)  # fmt: skip
    import_workbook(plan.cfg, b.save())
    assert plan.ids["auto"] + "-2" in set(
        plan.q("SELECT change_id FROM proposals WHERE status = 'approved'")["change_id"]
    )


# ----------------------------------------------------------------------------------------------------------- concurrency
def test_two_imports_at_the_same_time(plan):
    """Two different workbooks of one revision: exactly one is recorded, the other is told it is out of date."""
    files = []
    for i, k in enumerate(("planner", "event_a")):
        b = Book(plan.book())
        b.decide(plan.ids[k], "Approve")
        files.append(b.save(f"c{i}.xlsx"))
    results: list[str] = []

    def go(f) -> None:
        try:
            import_workbook(plan.cfg, f)
            results.append("recorded")
        except WorkbookRejected as e:
            results.append("stale" if "out of date" in str(e) else str(e))

    ts = [threading.Thread(target=go, args=(f,)) for f in files]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(results) == ["recorded", "stale"]
    assert plan.q("SELECT count(*) FROM decisions").iloc[0, 0] == 1


def test_another_program_holding_the_database(plan):
    import subprocess
    import sys

    from mfa.planning_outputs.planning_store import store_path

    code = "import duckdb,sys; c=duckdb.connect(sys.argv[1]); print('ready', flush=True); sys.stdin.readline(); c.close()"
    b = Book(plan.book())
    b.decide(plan.ids["planner"], "Approve")
    f = b.save()
    with subprocess.Popen([sys.executable, "-c", code, str(store_path(plan.cfg, "A"))], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as p:  # fmt: skip
        assert p.stdout is not None and p.stdin is not None and p.stdout.readline().strip() == "ready"
        with pytest.raises(PlanningStateError, match="cannot be opened"):
            import_workbook(plan.cfg, f)
        p.stdin.write("\n")
    import_workbook(plan.cfg, f)  # works once the other program is done


def test_audit_chain_is_intact_after_decisions(plan):
    from mfa.planning_outputs.planning_store import open_store

    _settle(plan)
    with open_store(plan.cfg, "A", read_only=True) as con:
        assert verify_audit(con)[0]
