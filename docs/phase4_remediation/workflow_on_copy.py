"""Documented planner workflow on a COPY of the development cycles (never the real plan). All names and decisions are
SCRIPTED TEST INPUT: they show that the steps work, not that a planner used, agreed with or adopted anything.
Run: uv run python docs/phase4_remediation/workflow_on_copy.py <empty folder>"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any

import openpyxl

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from mfa.config import load_config  # noqa: E402
from mfa.planner_menu import CHOICES, current_workbook, run_menu  # noqa: E402
from mfa.planning_outputs import workbook as w  # noqa: E402
from mfa.planning_outputs.approvals import WorkbookRejected  # noqa: E402
from mfa.planning_outputs.commands import do_release, do_submit  # noqa: E402
from mfa.planning_outputs.planning_store import PlanningStateError, frame, open_store, require_current  # noqa: E402
from mfa.planning_outputs.state_check import inspect_state  # noqa: E402


def make_copy(dst: Path) -> None:
    (dst / "data" / "processed").mkdir(parents=True)
    (dst / "runs").mkdir()
    for p in (ROOT / "data" / "processed").glob("mfa_planning*.duckdb"):
        shutil.copy2(p, dst / "data" / "processed" / p.name)
    for name in ("mfa_dev.duckdb",):
        os.symlink(ROOT / "data" / "processed" / name, dst / "data" / "processed" / name)
    for name in ("planning_current", "planning_audit"):
        shutil.copytree(ROOT / "runs" / name, dst / "runs" / name)
    for t in ("A", "B"):
        run = current_workbook(load_config(), t).parents[1]
        shutil.copytree(run, dst / "runs" / run.name)
    ev = next(p for p in (ROOT / "runs").glob("phase2-dev-20261221T094157629101Z-*"))
    os.symlink(ev, dst / "runs" / ev.name)


def col(cols: list[Any], key: str) -> int:
    return [c.key for c in cols].index(key) + 1


def main(dst: Path) -> None:
    make_copy(dst)
    cfg = load_config(root=dst)
    pick = {a: str(i) for i, (_, a) in enumerate(CHOICES, 1)}
    out: dict[str, Any] = {"label": "SCRIPTED TEST INPUT on a copy; not planner use", "steps": []}

    def menu(track: str, *answers: str) -> list[str]:
        said: list[str] = []
        it = iter([*answers, pick["exit"]])
        t0 = time.time()
        if track == "B":  # the planner menu serves the real plan only; the scenario uses the same functions
            try:
                said += (
                    do_submit(cfg, Path(answers[0]), "B")
                    if len(answers) == 1
                    else do_release(cfg, answers[0], answers[1], "", "B")
                )
            except (PlanningStateError, WorkbookRejected) as e:
                said.append(str(e))
        else:
            run_menu(cfg, lambda q: next(it), said.append, lambda p: None)
        keep = [x for x in said if x.strip() and not x.lstrip()[:2].strip(".").isdigit()]
        out["steps"].append(
            {
                "track": track,
                "seconds": round(time.time() - t0, 1),
                "answers": [Path(a).name for a in answers],
                "messages": keep,
            }
        )
        return said

    # Track A: one adjustment of the planner's own, submit, publish, reopen
    with open_store(cfg, "A", read_only=True) as con:
        run = require_current(con)["run_id"]
        c = frame(con, "SELECT f.* FROM forecast_versions f JOIN exceptions e USING (run_id, item_id, state_id) WHERE "
                  "f.run_id = ? AND e.priority_rank = 1 AND f.h = 4", [run]).iloc[0]  # fmt: skip
    wb = openpyxl.load_workbook(current_workbook(cfg))
    wb[w.START][w.NAME_CELL], wb[w.START][w.ROLE_CELL] = "Test Planner-One", "Demand planner"
    new = {"item_id": c["item_id"], "state_id": c["state_id"], "week_start": w.as_date(c["week_start"]),
           "new_value": round(c["fcst"] * 1.1, 2), "reason_code": "customer_info", "explanation": "Scripted test of a planner change"}  # fmt: skip
    for k, v in new.items():
        wb[w.NEW].cell(w.FIRST, col(w.NEW_COLS, k)).value = v
    f = dst / "filled A.xlsx"
    wb.save(f)
    menu("A", pick["submit"], str(f))
    menu("A", pick["submit"], str(f))  # same file twice
    menu("A", pick["release"], "Test Planner-One", "1", "PUBLISH WITH OPEN WORK")
    menu("A", pick["reopen"], "Test Planner-One", "1", "scripted test of reopening")
    # Track B: approve, edit, reject and one whole event
    wb = openpyxl.load_workbook(current_workbook(cfg, "B"))
    wb[w.START][w.NAME_CELL], wb[w.START][w.ROLE_CELL] = "Test Manager-Two", "Planning manager"
    ws, lv = wb[w.APPROVE], [w.APPROVAL_COLS, w.GROUP_COLS]
    rows = [
        r
        for r in range(w.FIRST, ws.max_row + 1)
        if "Waiting" in str(ws.cell(r, col(lv[0], "status_text")).value)
    ]
    for r, d in zip(rows, ("Approve", "Edit", "Reject"), strict=False):
        ws.cell(r, col(lv[0], "decision")).value = d
        ws.cell(r, col(lv[0], "explanation")).value = "Scripted test decision"
        if d != "Approve":
            ws.cell(r, col(lv[0], "reason_code")).value = "promo_info"
        if d == "Edit":
            before, prop = (float(ws.cell(r, col(lv[0], k)).value) for k in ("before", "proposed"))
            ws.cell(r, col(lv[0], "new_value")).value = round((before + prop) / 2, 2)
    f = dst / "filled B.xlsx"
    wb.save(f)
    menu("B", str(f))
    menu("B", "Test Manager-Two", "Planning manager")
    for t in ("A", "B"):
        r = inspect_state(cfg, t)
        out[f"state_{t}"] = {"ok": r.ok, "problems": r.problems, "next_step": r.next_step}
        with open_store(cfg, t, read_only=True) as con:
            out[f"decisions_{t}"] = frame(
                con,
                "SELECT decision, tier, previous_status, new_status, count(*) n FROM decisions GROUP BY ALL",
            ).to_dict("records")
            out[f"publications_{t}"] = frame(
                con, "SELECT plan_version, status, planner_items_not_decided FROM publications"
            ).to_dict("records")
    (Path(__file__).parent / "workflow_on_copy.json").write_text(
        json.dumps(out, indent=1, default=str) + "\n"
    )
    sys.stdout.write(json.dumps(out, indent=1, default=str) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
