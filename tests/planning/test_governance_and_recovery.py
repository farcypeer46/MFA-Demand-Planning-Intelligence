"""Approval states, automatic changes, release, reopening, undo, incident identity, failure injection and recovery."""

from __future__ import annotations

import json
import shutil

import duckdb
import pandas as pd
import pytest

from mfa.governance_controls.policy import PolicyGate, ProposedChange, processing_order
from mfa.planner_menu import CHOICES, clean_path, run_menu
from mfa.planning_outputs import cycle as cyc_mod
from mfa.planning_outputs import render
from mfa.planning_outputs.approvals import import_workbook
from mfa.planning_outputs.commands import do_release, do_reopen, do_rollback
from mfa.planning_outputs.cycle import change_state, recover, run_cycle, update_incidents
from mfa.planning_outputs.evidence_run import IncompatibleEvidence
from mfa.planning_outputs.plan_state import (
    ActionRefused,
    ProposalMeta,
    integrity_problems,
    record_decision,
    register_proposals,
)
from mfa.planning_outputs.planning_store import (
    PlanningStateError,
    audit_mirror_path,
    open_store,
    require_current,
    store_path,
)
from mfa.planning_outputs.state_check import inspect_state
from tests.planning.conftest import MANAGER, PLANNER, Book

WHY = "Confirmed with the account team"


def cell(plan, key: str) -> pd.Series:
    return plan.q(
        "SELECT p.status, p.tier, p.route, p.before, p.proposed, c.statistical, c.draft, c.human_approved "
        "FROM proposals p JOIN consensus c USING (run_id, item_id, state_id, week_idx) WHERE p.change_id = ?",
        [plan.ids[key]],
    ).iloc[0]


def settle(plan) -> None:
    b = Book(plan.book(), "Kim Example", MANAGER)
    b.decide(plan.ids["manager"], "Approve", explanation=WHY)
    import_workbook(plan.cfg, b.save("settle.xlsx"))


# --------------------------------------------------------------------------------------------------- states S1-S4
def test_routes_of_every_kind_of_change(plan):
    got = {k: (cell(plan, k)["route"], cell(plan, k)["status"]) for k in plan.ids}
    assert got == {
        "planner": ("planner", "awaiting_planner"),
        "manager": ("manager", "awaiting_manager"),
        "conflict": ("planner", "awaiting_planner"),  # about $1: under the $25 floor, never automatic
        "auto": ("auto_draft", "auto_applied"),
        "event_a": ("planner", "awaiting_planner"),
        "event_b": ("planner", "awaiting_planner"),
        "held": ("held", "held"),
    }
    assert pd.isna(cell(plan, "held")["tier"])  # held has no approval level (P4-30)


def test_automatic_change_touches_the_draft_only(plan):
    a = cell(plan, "auto")
    assert a["draft"] == a["proposed"] != a["statistical"]
    assert a["human_approved"] == a["statistical"]
    assert plan.cycle()["plan_state"] == "DRAFT"
    assert plan.q("SELECT count(*) FROM published_plan").iloc[0, 0] == 0
    for k in ("planner", "manager", "conflict", "held"):
        assert cell(plan, k)["draft"] == cell(plan, k)["statistical"], k


def test_release_needs_manager_items_decided_and_a_named_person(plan):
    with pytest.raises(ActionRefused, match="still need the Planning manager"):
        do_release(plan.cfg, "Sam Example", PLANNER, acknowledge_open=True)  # never overridden
    settle(plan)
    for name, role, why in (("planner", PLANNER, "named person"), ("", PLANNER, "named person"),
                            ("Sam Example", "Chef", "publishing needs the role")):  # fmt: skip
        with pytest.raises(ActionRefused, match=why):
            do_release(plan.cfg, name, role, acknowledge_open=True)
    assert plan.q("SELECT count(*) FROM publications").iloc[0, 0] == 0


def test_release_freezes_the_plan_and_reopen_starts_a_new_draft(plan):
    settle(plan)
    out = do_release(plan.cfg, "Sam Example", PLANNER, "October review", acknowledge_open=True)
    assert "4 planner item(s) were not decided" in " ".join(out)
    c = plan.cycle()
    assert c["plan_state"] == "PUBLISHED"
    pub = plan.q("SELECT * FROM published_plan")
    d = plan.q("SELECT item_id, state_id, week_idx, draft FROM consensus WHERE run_id = ?", [c["run_id"]])
    m = pub.merge(d, on=["item_id", "state_id", "week_idx"])
    assert len(m) == len(d) and (m["published"] == m["draft"]).all()
    assert plan.status("planner") == "lapsed"  # undecided changes are not in the plan
    ev = plan.q("SELECT event, record FROM audit_log WHERE event = 'release'")
    payload = json.loads(ev["record"].iloc[0])["payload"]
    assert payload["approver"] == "Sam Example" and payload["planner_items_not_decided"] == 4
    assert "PUBLISHED" in next(plan.book().parent.glob("*ExecutiveSummary*.md")).read_text()
    for act in (lambda: do_release(plan.cfg, "Sam Example", PLANNER),
                lambda: do_rollback(plan.cfg, plan.ids["auto"], "Sam Example", PLANNER, "changed my mind")):  # fmt: skip
        with pytest.raises(ActionRefused):
            act()
    with pytest.raises(ActionRefused, match="reason"):
        do_reopen(plan.cfg, "Sam Example", PLANNER, "  ")
    do_reopen(plan.cfg, "Sam Example", PLANNER, "late promotion news")
    assert plan.cycle()["plan_state"] == "DRAFT" and plan.status("planner") == "awaiting_planner"
    do_rollback(plan.cfg, plan.ids["auto"], "Sam Example", PLANNER, "not needed")
    again = plan.q("SELECT * FROM published_plan ORDER BY ALL")
    pd.testing.assert_frame_equal(
        again, pub.sort_values(list(pub.columns)).reset_index(drop=True)
    )  # v1 untouched
    do_release(plan.cfg, "Sam Example", PLANNER, acknowledge_open=True)
    v = plan.q("SELECT plan_version, status FROM publications ORDER BY released_utc")
    assert v["status"].tolist() == ["REOPENED", "PUBLISHED"] and v["plan_version"].str[-2:].tolist() == [
        "v1",
        "v2",
    ]


def test_scenario_can_never_be_published(plan):
    with pytest.raises(ActionRefused, match="can never be published"):
        do_release(plan.cfg, "Sam Example", MANAGER, track="B")


def test_rollback_restores_the_cell_and_respects_the_level(plan):
    settle(plan)
    with pytest.raises(ActionRefused, match="approved by the manager"):
        do_rollback(plan.cfg, plan.ids["manager"], "Sam Example", PLANNER, "typo")
    do_rollback(plan.cfg, plan.ids["manager"], "Kim Example", MANAGER, "typo in the email")
    r = cell(plan, "manager")
    assert r["status"] == "rolled_back" and r["draft"] == r["human_approved"] == r["statistical"]
    with pytest.raises(ActionRefused, match="nothing in force to undo"):
        do_rollback(plan.cfg, plan.ids["manager"], "Kim Example", MANAGER, "again")
    with pytest.raises(ActionRefused, match="does not name a change"):
        do_rollback(plan.cfg, "CHG-unknown", "Kim Example", MANAGER, "x")
    with pytest.raises(ActionRefused, match="named person and a reason"):
        do_rollback(plan.cfg, plan.ids["auto"], "manager", MANAGER, "x")


def test_repeated_application_and_wrong_role_are_refused_at_the_database_layer(plan):
    kw = {"after": 5.0, "reason_code": None, "explanation": None, "submission_id": None}

    def twice(con):
        for _ in range(2):
            record_decision(con, require_current(con), plan.cfg.policy, change_id=plan.ids["planner"], decision="Approve",
                            approver="Sam Example", role=PLANNER, **kw)  # fmt: skip

    def wrong_role(con):
        record_decision(con, require_current(con), plan.cfg.policy, change_id=plan.ids["manager"], decision="Approve",
                        approver="Sam Example", role=PLANNER, **kw)  # fmt: skip

    def held(con):
        record_decision(con, require_current(con), plan.cfg.policy, change_id=plan.ids["held"], decision="Approve",
                        approver="Kim Example", role=MANAGER, **kw)  # fmt: skip

    before = plan.state()
    for fn, why in ((twice, "not open"), (wrong_role, "needs a decision by"), (held, "not open")):
        with pytest.raises(PlanningStateError, match=why):
            change_state(plan.cfg, "A", fn)
    assert plan.state() == before


@pytest.mark.parametrize(
    ("sql", "problem"),
    [
        ("UPDATE consensus SET draft = draft + 1 WHERE h_is(5)", "draft cells changed without an applied proposal"),
        ("UPDATE proposals SET status = 'approved', approved_value = proposed WHERE status = 'awaiting_manager'",
         "applied proposals that are not in the draft"),
        ("UPDATE audit_log SET record = replace(record, 'after', 'aftr') WHERE seq = 2", "audit chain broken"),
        ("DELETE FROM audit_log WHERE event = 'proposal'", "audit"),
    ],
)  # fmt: skip
def test_direct_database_edits_are_detected(plan, sql, problem):
    wk = int(plan.cycle()["as_of_week_idx"]) + 5
    with duckdb.connect(str(store_path(plan.cfg, "A"))) as con:
        con.execute(sql.replace("h_is(5)", f"week_idx = {wk} AND last_change_id IS NULL"))
    with open_store(plan.cfg, "A", read_only=True) as con:
        found = integrity_problems(con, require_current(con), plan.cfg.policy)
    assert any(problem in p for p in found), found
    r = inspect_state(plan.cfg)
    assert not r.ok and "Do not publish" in r.next_step


# ------------------------------------------------------------------------------------------- thresholds and grouping
def _c(old, new, price=1.0, **k):
    base = {
        "change_id": "c",
        "item_id": "I",
        "state_id": "S",
        "target_idx": 105,
        "origin_idx": 100,
        "source": "rule",
    }
    return ProposedChange(old=old, new=new, price=price, **{**base, **k})


@pytest.mark.parametrize(
    ("change", "tier", "route"),
    [
        (_c(100, 105, 100.0), 0, "auto_draft"),  # exactly 5% and exactly $500
        (_c(100, 105, 100.2), 1, "planner"),  # just over $500
        (_c(100, 105.01, 90.0), 1, "planner"),  # just over 5%
        (_c(100, 125, 200.0), 1, "planner"),  # exactly 25% and exactly $5,000
        (_c(100, 125.01, 100.0), 2, "manager"),  # just over 25%
        (_c(100, 125, 200.1), 2, "manager"),  # just over $5,000
        (_c(100, 120, 1.2499), 0, "auto_draft"),  # under the $25 floor
        (_c(100, 120, 1.25), 1, "planner"),  # exactly $25: the floor no longer applies
        (_c(100, 101, 1.0, target_idx=102), 0, "held"),  # locked week, under $25
        (_c(100, 101, 25.0, target_idx=102), 2, "manager"),  # locked week, exactly $25
        (_c(100, 101, 1.0, target_idx=103), 0, "auto_draft"),  # first unlocked week
        (_c(0, 1, 1.0), 2, "manager"),  # zero baseline: percentage undefined
        (_c(0, 0, 1.0), 0, "auto_draft"),
        (_c(100, 101, 1.0, skus_in_proposal=20), 0, "auto_draft"),
        (_c(100, 101, 1.0, skus_in_proposal=21), 2, "manager"),  # group rule
        (_c(100, 101, float("nan")), 1, "planner"),  # no price: never automatic
        (_c(100, 100.5, 1.0, source="planner"), 1, "planner"),  # typed by a person: never automatic
    ],
)
def test_threshold_boundaries(cfg, change, tier, route):
    d = PolicyGate(cfg.policy).classify(change)
    assert (d.tier, d.route) == (tier, route), d.reasons


def test_cap_does_not_depend_on_the_listing_order(cfg):
    n = int(cfg.policy.cycle_auto_apply_cap_usd // 400) + 3
    changes = [_c(1000, 1010 + i / 10, 40.0, change_id=f"c{i:03d}") for i in range(n)]
    out = []
    for order in (changes, changes[::-1]):
        g = PolicyGate(cfg.policy)
        out.append({c.change_id: g.classify(c).route for c in processing_order(order)})
        assert g.auto_applied_usd <= cfg.policy.cycle_auto_apply_cap_usd
    assert out[0] == out[1] and out[0]["c000"] == "auto_draft" and out[0][f"c{n - 1:03d}"] == "planner"


def test_one_event_touching_many_products_goes_to_the_manager(sandbox):
    """The '> 20 items' rule fires through the group, which it could not do before (P4-08)."""
    import dataclasses

    pol = sandbox.policy.model_copy(
        update={"tiers": sandbox.policy.tiers.model_copy(update={"tier2_max_skus": 3})}
    )
    small = dataclasses.replace(sandbox, policy=pol) if dataclasses.is_dataclass(sandbox) else sandbox.model_copy(update={"policy": pol})  # fmt: skip

    def many(con):
        c = require_current(con)
        f = con.execute("SELECT item_id, min(state_id) s, min(week_idx) w, max(fcst) FROM forecast_versions WHERE h = 5 "
                        "AND run_id = ? GROUP BY 1 ORDER BY 1", [c["run_id"]]).fetchall()  # fmt: skip
        ch, meta = [], {}
        for i, (item, st, wk, _) in enumerate(f[:5]):
            v = con.execute("SELECT fcst FROM forecast_versions WHERE run_id = ? AND item_id = ? AND state_id = ? AND "
                            "week_idx = ?", [c["run_id"], item, st, wk]).fetchone()[0]  # fmt: skip
            ev = "big" if i < 4 else "single"
            ch.append(
                ProposedChange(f"g{i}", item, st, wk, c["as_of_week_idx"], v, round(v + 0.02, 2), 1.0, "rule")
            )
            meta[f"g{i}"] = ProposalMeta(ev, "test event", ev, "r", "w")
        return register_proposals(con, c, small.policy, ch, meta).decisions

    d = change_state(small, "A", many).result
    assert [d[f"g{i}"].route for i in range(4)] == ["manager"] * 4
    assert d["g4"].route in ("auto_draft", "manager")  # its own event; manager only if its forecast is zero


# ------------------------------------------------------------------------------------------------------- incidents
def test_exception_identity_over_cycles(sandbox):
    def seen(con, items, week):
        f = pd.DataFrame({"item_id": items, "state_id": ["ZZ"] * len(items)})
        return update_incidents(con, f, week, 8)

    with open_store(sandbox, "A") as con:
        con.execute("DELETE FROM incidents")
        a = seen(con, ["A", "B"], 100)
        assert a["incident_status"].tolist() == ["new", "new"] and a["exception_id"][0] == "EXC-A-ZZ-01"
        b = seen(con, ["B", "A"], 101)  # another order in the list: same identities
        assert dict(zip(["B", "A"], b["exception_id"], strict=True)) == {
            "A": "EXC-A-ZZ-01",
            "B": "EXC-B-ZZ-01",
        }
        assert set(b["incident_status"]) == {"continuing"} and b["weeks_open"].tolist() == [1, 1]
        seen(con, ["A"], 102)
        st = con.execute("SELECT status, resolved_week FROM incidents WHERE item_id = 'B'").fetchone()
        assert st == ("resolved", 102)
        c = seen(con, ["A", "B"], 109)  # B was last seen in 101: 8 weeks, still the same incident
        assert (
            c["incident_status"].tolist() == ["continuing", "reopened"]
            and c["exception_id"][1] == "EXC-B-ZZ-01"
        )
        d = seen(con, ["A"], 118)  # A was last seen in 109: 9 weeks, a new incident
        assert d["incident_status"].tolist() == ["new"] and d["exception_id"][0] == "EXC-A-ZZ-02"
        with pytest.raises(ActionRefused, match="later cycle"):
            seen(con, ["A"], 90)


# ----------------------------------------------------------------------------------- failure injection and recovery
class Boom(RuntimeError):
    pass


def boom(*a, **k):
    raise Boom("injected failure")


STAGES = [
    ("database write", "mfa.planning_outputs.plan_state.insert_frame"),
    ("audit recording", "mfa.planning_outputs.approvals.append_audit"),
    ("workbook generation", "mfa.planning_outputs.render.build_workbook"),
    ("management summary", "mfa.planning_outputs.render.write_pdf"),
    ("financial reporting", "mfa.planning_outputs.plan_views.financial_summary"),
    ("Power BI data", "mfa.planning_outputs.render.write_powerbi"),
    ("integrity check", "mfa.planning_outputs.cycle.integrity_problems"),
]


@pytest.mark.parametrize(("stage", "target"), STAGES, ids=[s for s, _ in STAGES])
def test_a_failed_import_changes_nothing_and_can_be_repeated(plan, monkeypatch, stage, target):
    b = Book(plan.book())
    b.decide(plan.ids["planner"], "Approve")
    f = b.save()
    before = plan.state()
    with monkeypatch.context() as m:
        m.setattr(target, boom)
        with pytest.raises(Boom):
            import_workbook(plan.cfg, f)
    assert plan.state() == before, stage
    assert import_workbook(plan.cfg, f).result.approved == 1  # the same file works afterwards


def test_failure_of_the_final_commit(plan, monkeypatch):
    """Files are complete but the database does not commit: they are set aside, the old revision stays current."""
    from contextlib import contextmanager

    @contextmanager
    def no_commit(con):
        con.execute("BEGIN TRANSACTION")
        try:
            yield
            raise Boom("disk full at commit")
        finally:
            con.execute("ROLLBACK")

    b = Book(plan.book())
    b.decide(plan.ids["planner"], "Approve")
    f, before = b.save(), plan.state()
    with monkeypatch.context() as m:
        m.setattr(cyc_mod, "transaction", no_commit)
        with pytest.raises(Boom):
            import_workbook(plan.cfg, f)
    assert plan.state() == before
    names = [p.name for p in plan.book().parents[1].iterdir()]
    assert any(".not-committed-" in n for n in names)
    assert import_workbook(plan.cfg, f).result.approved == 1


def test_interrupted_after_commit_is_recovered(plan, monkeypatch):
    """The decision is recorded but the pointer was not written: check-state says so and recover repairs it."""
    b = Book(plan.book())
    b.decide(plan.ids["planner"], "Approve")
    with monkeypatch.context() as m:
        m.setattr(cyc_mod, "_point_to", lambda *a, **k: (_ for _ in ()).throw(OSError("network drive gone")))
        out = import_workbook(plan.cfg, b.save())
    assert out.outputs_current is False and plan.status("planner") == "approved"
    r = inspect_state(plan.cfg)
    assert not r.ok and "recover" in r.next_step
    recover(plan.cfg)
    assert inspect_state(plan.cfg).ok


def test_deleted_files_are_rebuilt_with_the_same_content(plan):
    book = plan.book()
    summary = next(book.parent.glob("*.md")).read_text()
    shutil.rmtree(book.parent)
    audit_mirror_path(plan.cfg, "A").unlink()
    r = inspect_state(plan.cfg)
    assert any("missing" in p for p in r.problems)
    recover(plan.cfg)
    assert inspect_state(plan.cfg).ok and next(plan.book().parent.glob("*.md")).read_text() == summary


def test_new_cycle_failures_keep_the_previous_cycle(plan, monkeypatch):
    before = plan.state()
    for target in ("mfa.planning_outputs.cycle._exceptions", "mfa.planning_outputs.render.build_workbook"):
        with monkeypatch.context() as m:
            m.setattr(target, boom)
            with pytest.raises(Boom):
                run_cycle(plan.cfg, "A", replace_draft=True)
        assert plan.state() == before
    last = sorted((plan.cfg.path("runs")).glob("cycle-2*/manifest.json"), key=lambda p: p.stat().st_mtime)[-1]
    assert json.loads(last.read_text())["status"] == "failed"


def test_human_work_is_not_replaced_silently(plan):
    settle(plan)
    old = plan.cycle()["run_id"]
    before = plan.state()
    with pytest.raises(ActionRefused, match="already holds 1 human decision"):
        run_cycle(plan.cfg, "A")
    assert plan.state() == before
    new = run_cycle(plan.cfg, "A", replace_draft=True)
    assert plan.cycle()["run_id"] == new
    assert plan.q("SELECT count(*) FROM decisions WHERE run_id = ?", [old]).iloc[0, 0] == 1  # history kept
    with pytest.raises(ActionRefused, match="later cycle"):
        run_cycle(plan.cfg, "A", int(plan.cycle()["as_of_week_idx"]) - 1)


def test_missing_or_changed_evidence_stops_the_cycle_before_any_write(sandbox):
    from mfa.pipeline import backtest_path

    p = backtest_path(sandbox, "dev")
    keep = p.read_bytes()
    db = store_path(sandbox, "A").read_bytes()
    with pytest.raises(IncompatibleEvidence, match="week"):
        run_cycle(sandbox, "A", 40)  # no forecasts were made at this origin
    p.unlink()
    with pytest.raises(IncompatibleEvidence, match="no stored forecasts"):
        run_cycle(sandbox, "A")
    p.write_bytes(keep)
    with duckdb.connect(str(sandbox.path("duckdb"))) as con:
        con.execute("UPDATE sales_weekly SET units = units + 1 WHERE week_idx = 100")
    with pytest.raises(IncompatibleEvidence, match="changed since its backtest"):
        run_cycle(sandbox, "A")
    assert store_path(sandbox, "A").read_bytes() == db


def test_state_check_without_a_cycle_and_with_a_damaged_file(sandbox):
    p = store_path(sandbox, "A")
    p.write_bytes(b"damaged")
    r = inspect_state(sandbox)
    assert not r.ok and "backup" in r.next_step
    p.unlink()
    assert "Run `mfa cycle`" in inspect_state(sandbox).next_step


def test_wrong_track_database_is_refused(sandbox):
    shutil.copy(store_path(sandbox, "B"), store_path(sandbox, "A"))
    with (
        pytest.raises(PlanningStateError, match="belongs to Track B"),
        open_store(sandbox, "A", read_only=True),
    ):
        pass


# ------------------------------------------------------------------------------------------------------- planner menu
def test_planner_menu_end_to_end(plan):
    """A planner submits, is refused, publishes, reopens and undoes without typing a command."""
    pick = {a: str(i) for i, (_, a) in enumerate(CHOICES, 1)}
    good = Book(plan.book(), "Kim Example", MANAGER)
    good.decide(plan.ids["manager"], "Approve", explanation=WHY)
    f = good.save("my file (1).xlsx")
    typed = str(f).replace(" ", "\\ ").replace("(", "\\(").replace(")", "\\)") + " "
    opened: list = []
    answers = iter(
        [
            "9", "x", pick["open"],
            pick["release"], "Sam Example", "1", "PUBLISH WITH OPEN WORK",  # refused: a manager item is open
            pick["submit"], typed,
            pick["submit"], typed,  # the same file again
            pick["release"], "Sam Example", "1", "no",
            pick["release"], "Sam Example", "1", "PUBLISH",  # exceptions are not reviewed: the short word is not enough
            pick["release"], "Sam Example", "1", "PUBLISH WITH OPEN WORK",
            pick["reopen"], "Sam Example", "1", "late news",
            pick["rollback"], plan.ids["manager"], "Kim Example", "2", "wrong week",
            pick["check"], pick["exit"],
        ]
    )  # fmt: skip
    said: list[str] = []
    assert run_menu(plan.cfg, lambda q: next(answers), said.append, opened.append) == 0
    text = "\n".join(said)
    for x in ("Please type one of the numbers", "still need the Planning manager", "Recorded: 1 approved",
              "already recorded", "UNFINISHED:", "Not published.", "WARNING: published with unfinished work", "Published as PLAN-", "Reopened.", "Undone:", "Nothing to repair."):  # fmt: skip
        assert x in text, x
    assert opened[0].name.startswith("MFA_DemandReview_PlannerWorkbook")
    assert clean_path("'/a b/c.xlsx' ").name == "c.xlsx"


def test_render_writes_every_file_or_none(plan):
    names = {p.name.split("_2")[0] for p in plan.book().parent.iterdir()}
    assert names == {"MFA_DemandReview_PlannerWorkbook", "MFA_SOP_ExecutiveSummary", "MFA_IBP_ConsensusDemandExport",
                     "MFA_PowerBI_ReportDataset", "cycle_state.json"}  # fmt: skip
    assert (
        render.file_name({"cycle": "2016-02", "track": "B"}, "X", ".csv")
        == "MFA_X_2016-02_TrackB_SYNTHETIC.csv"
    )
