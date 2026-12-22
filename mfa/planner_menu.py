"""The planner's menu (`mfa planner`, P4-12): submit a workbook, publish, reopen or undo without typing commands.

Double-click `launchers/Planner Menu.command` (Mac) or `launchers/Planner Menu.bat` (Windows). Every choice calls the
same functions as the command line, so the rules are identical.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from mfa.config import Config
from mfa.planning_outputs.approvals import WorkbookRejected
from mfa.planning_outputs.planning_store import PlanningStateError

Ask = Callable[[str], str]
Say = Callable[[str], None]
CHOICES = [
    ("Open the current workbook", "open"),
    ("Submit a workbook with decisions", "submit"),
    ("Publish the plan", "release"),
    ("Reopen a published plan", "reopen"),
    ("Undo one applied change", "rollback"),
    ("Check the state of the plan", "check"),
    ("Exit", "exit"),
]


def clean_path(text: str) -> Path:
    """A path typed or dragged into the window (quotes, escaped spaces and trailing blanks removed)."""
    t = text.strip().strip("'\"")
    if os.name != "nt":
        t = t.replace("\\ ", " ").replace("\\(", "(").replace("\\)", ")")
    return Path(t).expanduser()


def open_file(path: Path) -> None:
    if sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=False)
    elif os.name == "nt":
        subprocess.run(["cmd", "/c", "start", "", str(path)], check=False)


def current_workbook(cfg: Config, track: str = "A") -> Path:
    from mfa import artifacts
    from mfa.planning_outputs.cycle import revision_folder
    from mfa.planning_outputs.planning_store import open_store, require_current
    from mfa.planning_outputs.render import file_name

    with open_store(cfg, track, read_only=True) as con:
        cyc = require_current(con)
    return revision_folder(cfg, cyc["run_id"], int(cyc["revision"])) / file_name(
        cyc, artifacts.PLANNER_WORKBOOK, ".xlsx"
    )


def _who(cfg: Config, ask: Ask) -> tuple[str, str]:
    a = cfg.policy.approvals
    name = ask("Your name: ").strip()
    r = ask(f"Your role: 1 = {a.planner_role}, 2 = {a.manager_role}: ").strip()
    return name, {"1": a.planner_role, "2": a.manager_role}.get(r, r)


def act(cfg: Config, action: str, ask: Ask, say: Say, opener: Callable[[Path], None] = open_file) -> None:
    from mfa.planning_outputs.commands import do_release, do_reopen, do_rollback, do_submit
    from mfa.planning_outputs.state_check import inspect_state

    if action == "open":
        p = current_workbook(cfg)
        say(f"Opening {p}")
        opener(p)
    elif action == "submit":
        say("Save and close the workbook in Excel first.")
        for x in do_submit(cfg, clean_path(ask("Drag the workbook here and press Enter: "))):
            say(x)
    elif action == "release":
        rep = inspect_state(cfg)
        for x in rep.lines:
            say("  " + x)
        for w in rep.open_work:
            say(f"  UNFINISHED: {w}")
        name, role = _who(cfg, ask)
        word = "PUBLISH WITH OPEN WORK" if rep.open_work else "PUBLISH"
        if ask(f"Type {word} to release this plan: ").strip() != word:
            say("Not published.")
            return
        for x in do_release(cfg, name, role, acknowledge_open=bool(rep.open_work)):
            say(x)
    elif action == "reopen":
        name, role = _who(cfg, ask)
        for x in do_reopen(cfg, name, role, ask("Why must it be reopened? ")):
            say(x)
    elif action == "rollback":
        cid = ask("Change ID (see Approvals or Decision History): ").strip()
        name, role = _who(cfg, ask)
        for x in do_rollback(cfg, cid, name, role, ask("Why undo it? ")):
            say(x)
    elif action == "check":
        rep = inspect_state(cfg)
        for x in [*rep.lines, *(f"PROBLEM: {p}" for p in rep.problems), rep.next_step]:
            say("  " + x)


def run_menu(
    cfg: Config, ask: Ask = input, say: Say | None = None, opener: Callable[[Path], None] = open_file
) -> int:
    from mfa import console

    if say is None:
        console.enable()
        say = console.say
    while True:
        say("")
        say("Demand planning: what would you like to do?")
        for i, (text, _) in enumerate(CHOICES, 1):
            say(f"  {i}. {text}")
        try:
            pick = ask("Number: ").strip()
            action = CHOICES[int(pick) - 1][1] if pick.isdigit() and 0 < int(pick) <= len(CHOICES) else ""
            if action == "exit":
                return 0
            if not action:
                say("Please type one of the numbers.")
                continue
            act(cfg, action, ask, say, opener)
        except (WorkbookRejected, PlanningStateError) as e:
            say(f"\n{e}")
        except EOFError:
            return 0
