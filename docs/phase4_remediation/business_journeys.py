"""Five complete planner journeys on COPIES of the current cycles (never the real plan). Names and decisions are SCRIPTED
TEST INPUT: they show that the steps work, not that a planner used, agreed with or adopted anything.
Run: uv run python docs/phase4_remediation/business_journeys.py <empty folder> <A|B|C|D|E>; writes journey_<X>.json there.
Each journey has its own copy, so they can run at the same time."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from docs.phase4_remediation.workflow_on_copy import col, make_copy
from mfa.config import Config, load_config
from mfa.planner_menu import current_workbook
from mfa.planning_outputs import workbook as w
from mfa.planning_outputs.approvals import import_workbook
from mfa.planning_outputs.commands import do_release, do_reopen, do_rollback
from mfa.planning_outputs.plan_state import ActionRefused, OpenWork
from mfa.planning_outputs.planning_store import frame, open_store, require_current
from mfa.planning_outputs.state_check import inspect_state

PLANNER, MANAGER = ("Test Planner-One", "Demand planner"), ("Test Manager-Two", "Planning manager")
WHY = "Scripted test of the workflow"


class Book:
    def __init__(self, cfg: Config, who: tuple[str, str], track: str = "A") -> None:
        self.cfg, self.track = cfg, track
        self.wb = openpyxl.load_workbook(current_workbook(cfg, track))
        self.wb[w.START][w.NAME_CELL], self.wb[w.START][w.ROLE_CELL] = who

    def head(self, sheet: str) -> dict[str, int]:
        return {str(c.value): c.column for c in self.wb[sheet][w.HEADER_ROW]}

    def review(self, eid: str, choice: str, reason: str = WHY) -> None:
        ws, h = self.wb[w.INBOX], self.head(w.INBOX)
        r = next(x for x in range(w.FIRST, ws.max_row + 1) if ws.cell(x, h["Exception ID"]).value == eid)
        ws.cell(r, h["YOUR REVIEW"]).value, ws.cell(r, h["Review reason"]).value = choice, reason

    def decide(self, cid: str, decision: str, reason: str | None = None) -> None:
        ws, k = self.wb[w.APPROVE], w.APPROVAL_COLS
        r = next(x for x in range(w.FIRST, ws.max_row + 1) if ws.cell(x, col(k, "change_id")).value == cid)
        ws.cell(r, col(k, "decision")).value, ws.cell(r, col(k, "explanation")).value = decision, WHY
        if reason:
            ws.cell(r, col(k, "reason_code")).value = reason

    def adjust(self, c: dict[str, Any], value: float) -> None:
        new = {"item_id": c["item_id"], "state_id": c["state_id"], "week_start": w.as_date(c["week_start"]),
               "new_value": value, "reason_code": "customer_info", "explanation": WHY}  # fmt: skip
        for k, v in new.items():
            self.wb[w.NEW].cell(w.FIRST, col(w.NEW_COLS, k)).value = v

    def submit(self, name: str) -> Any:
        f = self.cfg.root / name
        self.wb.save(f)
        return import_workbook(self.cfg, f, self.track).result


def sql(cfg: Config, q: str, args: list[Any] | None = None, track: str = "A") -> pd.DataFrame:
    with open_store(cfg, track, read_only=True) as con:
        return frame(con, q, args or [])


def run_id(cfg: Config, track: str = "A") -> str:
    with open_store(cfg, track, read_only=True) as con:
        return str(require_current(con)["run_id"])


def surfaced(cfg: Config, extra: str = "") -> pd.DataFrame:
    return sql(cfg, f"SELECT * FROM exceptions WHERE surfaced AND run_id = ? {extra} ORDER BY priority_rank", [run_id(cfg)])  # fmt: skip


def reconcile(cfg: Config, track: str = "A") -> dict[str, Any]:
    """Draft units in the database, the planning export, the state file, the workbook and Power BI are the same number."""
    book = current_workbook(cfg, track)
    d = float(
        sql(cfg, "SELECT sum(draft) d FROM consensus WHERE run_id = ?", [run_id(cfg, track)], track)["d"][0]
    )
    x = pd.read_csv(next(book.parent.glob("*IBP*.csv")), low_memory=False)["draft_consensus"].sum()
    st = json.loads((book.parent / "cycle_state.json").read_text())["financial"]["plan_units"]
    bi = pd.read_excel(next(book.parent.glob("*PowerBI*.xlsx")), sheet_name="fact_forecast")
    vals = {
        "database": d,
        "planning_export": float(x),
        "state_file": float(st),
        "power_bi": float(bi["draft"].sum()),
    }
    return {**{k: round(v, 2) for k, v in vals.items()}, "equal": max(vals.values()) - min(vals.values()) < 0.01,
            "state_check": inspect_state(cfg, track).ok}  # fmt: skip


def cell(cfg: Config, h: int = 6) -> dict[str, Any]:
    q = ("SELECT f.*, e.exception_id FROM forecast_versions f JOIN exceptions e USING (run_id, item_id, state_id) WHERE "
         "f.run_id = ? AND e.surfaced AND f.h = ? AND f.reference_price > 0 AND f.fcst > 20 AND NOT EXISTS (SELECT 1 FROM "
         "proposals p WHERE p.run_id = f.run_id AND p.exception_id = e.exception_id) ORDER BY e.priority_rank LIMIT 1")  # fmt: skip
    return {str(k): v for k, v in sql(cfg, q, [run_id(cfg), h]).iloc[0].items()}


def journey_a(cfg: Config) -> dict[str, Any]:
    ids = surfaced(cfg)["exception_id"].tolist()
    b = Book(cfg, PLANNER)
    for e in ids[:3]:
        b.review(e, "Reviewed - no change")
    n = b.submit("a.xlsx").reviews
    out: dict[str, Any] = {"exceptions": len(ids), "reviewed": n}
    try:
        do_release(cfg, *PLANNER)
        out["warning"] = None
    except OpenWork as e:
        out["warning"] = str(e)
    out["published"] = do_release(cfg, *PLANNER, acknowledge_open=True)[:3]
    rec = json.loads(sql(cfg, "SELECT record FROM audit_log WHERE event = 'release'")["record"].iloc[-1])[
        "payload"
    ]
    out["audit"] = {k: rec[k] for k in ("approver", "open_work_acknowledged", "summary")}
    out["ok"] = bool(out["warning"]) and n == 3 and rec["summary"]["not_reviewed"] == len(ids) - 3
    return out


def journey_b(cfg: Config) -> dict[str, Any]:
    c = cell(cfg)
    old, new = float(c["fcst"]), round(float(c["fcst"]) * 1.4, 2)
    b = Book(cfg, PLANNER)
    b.adjust(c, new)
    b.submit("b1.xlsx")
    p = sql(cfg, "SELECT change_id, status FROM proposals WHERE source = 'planner'").iloc[-1]
    m = Book(cfg, MANAGER)
    m.decide(p["change_id"], "Approve")
    m.submit("b2.xlsx")
    out: dict[str, Any] = {"cell": [c["item_id"], c["state_id"], int(c["week_idx"])], "statistical": old, "new": new,
                           "after_planner": p["status"], "reconciled": reconcile(cfg)}  # fmt: skip
    do_release(cfg, *MANAGER, acknowledge_open=True)
    try:
        do_rollback(cfg, p["change_id"], *MANAGER, WHY)
    except ActionRefused as e:
        out["undo_on_published_plan"] = str(e)
    do_reopen(cfg, *MANAGER, WHY)
    do_rollback(cfg, p["change_id"], *MANAGER, WHY)
    key = [c["item_id"], c["state_id"], int(c["week_idx"])]
    where = "WHERE item_id = ? AND state_id = ? AND week_idx = ?"
    out["published_value_kept"] = float(
        sql(cfg, f"SELECT published v FROM published_plan {where}", key)["v"][0]
    )
    out["draft_after_undo"] = float(sql(cfg, f"SELECT draft v FROM consensus {where} AND run_id = ?", [*key, run_id(cfg)])["v"][0])  # fmt: skip
    out["reconciled_after_undo"] = reconcile(cfg)
    out["ok"] = (p["status"] == "awaiting_manager" and out["published_value_kept"] == new and out["draft_after_undo"] == old
                 and out["reconciled"]["equal"] and out["reconciled_after_undo"]["equal"])  # fmt: skip
    return out


def journey_c(cfg: Config) -> dict[str, Any]:
    e = surfaced(
        cfg, "AND (investigation_status LIKE '%INSUFFICIENT%' OR investigation_status LIKE '%NO CONCLUSION%')"
    )
    r = e.iloc[0]
    b = Book(cfg, PLANNER)
    b.review(
        r["exception_id"], "Further information required", "Asked the account team about the drop (scripted)"
    )
    b.submit("c.xlsx")
    book = current_workbook(cfg)
    row = sql(cfg, "SELECT disposition, reviewer FROM exception_reviews").iloc[-1]
    text = next(book.parent.glob("*ExecutiveSummary*.md")).read_text()
    return {"exception": r["exception_id"], "investigation": r["investigation_status"], "stored": row["disposition"],
            "open_work": inspect_state(cfg).open_work, "in_summary": "information" in text,
            "ok": row["disposition"] == "information_requested" and "information" in text}  # fmt: skip


def journey_d(cfg: Config) -> dict[str, Any]:
    q = "SELECT change_id FROM proposals WHERE run_id = ? AND status = 'awaiting_manager' ORDER BY change_usd DESC LIMIT 2"
    yes, no = sql(cfg, q, [run_id(cfg, "B")], "B")["change_id"]
    m = Book(cfg, MANAGER, "B")
    m.decide(yes, "Approve")
    m.decide(no, "Reject", "promo_info")
    m.submit("d.xlsx")
    st = sql(cfg, "SELECT p.change_id, p.status, p.proposed, c.draft, c.statistical FROM proposals p JOIN consensus c USING "
             "(run_id, item_id, state_id, week_idx) WHERE p.change_id IN (?, ?)", [yes, no], "B").set_index("change_id")  # fmt: skip
    out = {"label": "SYNTHETIC ADVANCE INFORMATION", "cells": json.loads(st.to_json(orient="index")), "reconciled": reconcile(cfg, "B")}  # fmt: skip
    try:
        do_release(cfg, *MANAGER, track="B", acknowledge_open=True)
    except ActionRefused as e:
        out["publication"] = str(e)
    out["ok"] = (st.loc[yes, "draft"] == st.loc[yes, "proposed"] and st.loc[no, "draft"] == st.loc[no, "statistical"]
                 and "never be published" in str(out.get("publication")) and out["reconciled"]["equal"])  # fmt: skip
    return out


def journey_e(cfg: Config) -> dict[str, Any]:
    from mfa.planning_outputs import investigations as iv

    recs = {r.investigation_id: r for r in iv.frn_demonstrations(load_config())}  # the benchmark is read-only
    ai, rule = recs["INV-D-FRN-S771-P860-W09"], recs["INV-B-FRN-S771-P860-W09"]
    b = Book(cfg, PLANNER)  # the planner's own review stays on the M5 list: FRN is never part of the plan
    eid = surfaced(cfg)["exception_id"].iloc[0]
    b.review(eid, "Escalate to manager")
    b.submit("e.xlsx")
    n = int(sql(cfg, "SELECT count(*) n FROM investigations WHERE dataset <> 'M5'")["n"][0])
    return {"recorded_answer": ai.investigation_id, "shown_as": ai.display_status, "reasons": ai.verification_failures,
            "shown_recommendation_is_the_rule_result": ai.recommendation == rule.recommendation,
            "frn_rows_in_plan": n, "planner_review": sql(cfg, "SELECT disposition d FROM exception_reviews")["d"].tolist(),
            "ok": ai.source_type == "recorded_fallback" and ai.recommendation == rule.recommendation and n == 0}  # fmt: skip


if __name__ == "__main__":
    dst, which = Path(sys.argv[1]).resolve(), sys.argv[2]
    make_copy(dst)
    result = globals()[f"journey_{which.lower()}"](load_config(root=dst))
    result = {"journey": which, "label": "SCRIPTED TEST INPUT on a copy; not planner use", **result}
    text = json.dumps(result, indent=1, default=str) + "\n"
    (Path(__file__).parent / f"journey_{which}.json").write_text(text)
    sys.stdout.write(text)
    sys.exit(0 if result["ok"] else 1)
