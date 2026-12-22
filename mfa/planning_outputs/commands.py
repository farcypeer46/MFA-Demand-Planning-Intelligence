"""Planner actions as plain functions that return the lines to show. Used by the command line and the planner menu."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from pathlib import Path
from typing import Any

from mfa.config import Config, load_config
from mfa.log import get_logger
from mfa.planning_outputs.approvals import WorkbookRejected, import_workbook
from mfa.planning_outputs.cycle import StateChange, change_state, recover, run_cycle
from mfa.planning_outputs.evidence_run import IncompatibleEvidence
from mfa.planning_outputs.plan_state import SUMMARY_TEXT, release, reopen, rollback
from mfa.planning_outputs.planning_store import PlanningStateError, require_current
from mfa.planning_outputs.ui_export import ExportError, export_ui

log = get_logger(__name__)


def _files(cfg: Config, c: StateChange) -> list[str]:
    out = [
        f"New revision {c.revision}. Continue with the files in {c.folder.relative_to(cfg.root).as_posix()}"
    ]
    if not c.outputs_current:
        out.append("Recorded, but the pointer to the files was not updated: run `mfa recover`.")
    return out


def do_submit(cfg: Config, path: Path, track: str = "A") -> list[str]:
    c = import_workbook(cfg, path, track)
    r = c.result
    head = (
        f"Recorded: {r.approved} approved, {r.edited} edited, {r.rejected} rejected, {r.new_adjustments} new, "
        f"{r.reviews} exception review(s)."
    )
    return [head, *(f"  {x}" for x in r.lines), *_files(cfg, c)]


def do_release(
    cfg: Config, name: str, role: str, note: str = "", track: str = "A", acknowledge_open: bool = False
) -> list[str]:
    c = change_state(
        cfg,
        track,
        lambda con: release(con, require_current(con), cfg.policy, name, role, note, acknowledge_open),
    )
    r = c.result
    out = [f"Published as {r['plan_version']}."]
    if r["not_decided"]:
        out.append(f"{r['not_decided']} planner item(s) were not decided and are not in the plan.")
    if r["open_work"]:
        out.append(
            "WARNING: published with unfinished work, confirmed by you: " + "; ".join(r["open_work"]) + "."
        )
    out += [f"  {SUMMARY_TEXT[k]}: {v:,}" for k, v in r["summary"].items()]
    return out + _files(cfg, c)


def do_reopen(cfg: Config, name: str, role: str, reason: str, track: str = "A") -> list[str]:
    c = change_state(
        cfg, track, lambda con: reopen(con, require_current(con), cfg.policy, name, role, reason)
    )
    return [f"Reopened. {c.result['plan_version']} stays stored as it was released.", *_files(cfg, c)]


def do_rollback(cfg: Config, target: str, name: str, role: str, reason: str, track: str = "A") -> list[str]:
    c = change_state(
        cfg, track, lambda con: rollback(con, require_current(con), cfg.policy, target, reason, name, role)
    )
    r = c.result
    return [f"Undone: {r['change_id']} is back to {r['restored']:,.2f} units.", *_files(cfg, c)]


# ------------------------------------------------------------------------------------------------------ command line
def _guard(fn: Callable[[Config, argparse.Namespace], list[str]]) -> Callable[[argparse.Namespace], int]:
    """Show the result or the reason for refusal in plain words; refusals exit with 1."""

    def run(a: argparse.Namespace) -> int:
        from mfa import console
        from mfa.log import configure_file

        cfg = load_config()
        configure_file(cfg.path("runs") / "logs" / "mfa.log")
        console.enable()
        try:
            for line in fn(cfg, a):
                console.say(line)
        except (WorkbookRejected, PlanningStateError, IncompatibleEvidence, ExportError) as e:
            console.say(str(e))
            log.warning("refused", command=a.cmd, error=str(e)[:500])
            return 1
        return 0

    return run


def _cycle(cfg: Config, a: argparse.Namespace) -> list[str]:
    run_cycle(cfg, a.track, a.as_of, replace_draft=a.replace_draft)
    return []


def _check(cfg: Config, a: argparse.Namespace) -> list[str]:
    from mfa.planning_outputs.state_check import inspect_state

    r = inspect_state(cfg, a.track)
    if r.problems:
        raise PlanningStateError("\n".join([*r.lines, *(f"PROBLEM: {p}" for p in r.problems), r.next_step]))
    return [*r.lines, r.next_step]


def _recover(cfg: Config, a: argparse.Namespace) -> list[str]:
    return [f"Rebuilt from the database: {recover(cfg, a.track).relative_to(cfg.root).as_posix()}"]


def _export(cfg: Config, a: argparse.Namespace) -> list[str]:
    frn = Path(a.frn_root) if a.frn_root else None
    r = export_ui(cfg, Path(a.out) if a.out else None, a.contract, a.dataset_code, frn)
    return [f"UI export written: {r['folder']}", *(f"  {k}: {v} rows" for k, v in r["rows"].items())]


def _benchmark(cfg: Config, a: argparse.Namespace) -> list[str]:
    from mfa.planning_outputs.benchmark_workbook import write_benchmark

    return [f"FRN benchmark workbook written: {write_benchmark(cfg).relative_to(cfg.root).as_posix()}"]


def register(sub: Any) -> None:
    def add(
        name: str, text: str, fn: Callable[[Config, argparse.Namespace], list[str]], track: bool = True
    ) -> Any:
        s = sub.add_parser(name, help=text)
        if track:
            s.add_argument("--track", default="A", choices=["A", "B"], help="B = SYNTHETIC scenario")
        s.set_defaults(fn=_guard(fn))
        return s

    def person(s: Any) -> None:
        s.add_argument("--by", required=True, help="your name (self-declared)")
        s.add_argument("--role", required=True, help="'Demand planner' or 'Planning manager'")

    s = add("cycle", "create one planning cycle from verified forecasts and write the planner files", _cycle)
    s.add_argument("--as-of", type=int, default=None, help="week number of the last known week")
    s.add_argument(
        "--replace-draft", action="store_true", help="start over although decisions exist for this week"
    )
    s = add("approvals", "record the decisions of a filled-in planner workbook (all or nothing)",
            lambda c, a: do_submit(c, Path(a.workbook), a.track))  # fmt: skip
    s.add_argument("workbook")
    s = add(
        "release",
        "publish the draft plan",
        lambda c, a: do_release(c, a.by, a.role, a.note, a.track, a.acknowledge_open),
    )
    person(s)
    s.add_argument("--note", default="")
    s.add_argument(
        "--acknowledge-open", action="store_true", help="publish although review work is unfinished"
    )
    s = add("reopen", "reopen a published plan", lambda c, a: do_reopen(c, a.by, a.role, a.reason, a.track))
    person(s)
    s.add_argument("--reason", required=True)
    s = add("rollback", "undo one applied change by its change id or audit id",
            lambda c, a: do_rollback(c, a.change_id, a.by, a.role, a.reason, a.track))  # fmt: skip
    s.add_argument("change_id")
    person(s)
    s.add_argument("--reason", required=True)
    add("check-state", "inspect the planning state (read-only)", _check)
    add("recover", "rebuild the current files from the planning database", _recover)
    s = add(
        "export-ui", "write the UI data contract files (docs/MFA_UI_Data_Contract.md)", _export, track=False
    )
    s.add_argument("--out", default=None)
    s.add_argument(
        "--contract",
        default="1.1",
        choices=["1.0", "1.1", "1.2"],
        help="1.0 = the old layout; 1.2 = opt-in (ADR-045)",
    )
    s.add_argument(
        "--dataset-code",
        default="M5",
        choices=["M5", "SYNTHETIC"],
        help="SYNTHETIC labels a synthetic demonstration export (SYNTHETIC-SANDBOX runs only)",
    )
    s.add_argument(
        "--frn-root",
        default=None,
        help="read the FRN benchmark rows from this repository root (default: the planning root)",
    )
    add(
        "benchmark-workbook",
        "write the separate FRN investigation benchmark workbook",
        _benchmark,
        track=False,
    )
    s = sub.add_parser("planner", help="menu for planners: open, submit, publish, reopen, undo, check")
    s.set_defaults(fn=_menu)


def _menu(a: argparse.Namespace) -> int:
    from mfa.log import configure_file
    from mfa.planner_menu import run_menu

    cfg = load_config()
    configure_file(cfg.path("runs") / "logs" / "mfa.log")
    return run_menu(cfg)
