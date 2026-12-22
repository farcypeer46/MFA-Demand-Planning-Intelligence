"""Read-only inspection of the planning state (`mfa check-state`, P4-29): what is current, whether it is consistent and
what to do next. It changes nothing."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from mfa.config import Config
from mfa.planning_outputs import plan_views as pv
from mfa.planning_outputs.cycle import pointer_path, revision_folder
from mfa.planning_outputs.plan_state import integrity_problems, open_work, publication_summary
from mfa.planning_outputs.planning_store import (
    PlanningStateError,
    audit_mirror_path,
    current_cycle,
    open_store,
    store_path,
    verify_audit,
)


@dataclass
class StateReport:
    track: str
    ok: bool
    lines: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    next_step: str = ""
    cycle: dict[str, Any] | None = None
    open_work: list[str] = field(default_factory=list)


def inspect_state(cfg: Config, track: str = "A") -> StateReport:
    if not store_path(cfg, track).exists():
        return StateReport(track, False, problems=["no planning database yet"], next_step="Run `mfa cycle`.")
    try:
        with open_store(cfg, track, read_only=True) as con:
            cyc = current_cycle(con)
            if cyc is None:
                return StateReport(track, False, problems=["no current cycle"], next_step="Run `mfa cycle`.")
            problems = integrity_problems(con, cyc, cfg.policy)
            audit_ok, audit_msg = verify_audit(con)
            pop = pv.population(con, cyc["run_id"])
            status = pv.published_status(con, cyc)
            unfinished = open_work(publication_summary(con, cyc)) if cyc["plan_state"] == "DRAFT" else []
            n_audit = con.execute("SELECT count(*) FROM audit_log").fetchone()
    except PlanningStateError as e:
        return StateReport(
            track,
            False,
            problems=[str(e)],
            next_step="Close other MFA windows and try again. If it persists, restore the database from a backup.",
        )
    folder = revision_folder(cfg, cyc["run_id"], int(cyc["revision"]))
    stale: list[str] = []
    p = pointer_path(cfg, track)
    if not folder.is_dir():
        stale.append(f"the files of revision {int(cyc['revision'])} are missing")
    try:
        ptr = json.loads(p.read_text())
        if (ptr["run_id"], ptr["revision"]) != (cyc["run_id"], int(cyc["revision"])):
            stale.append("the pointer to the current files is behind the database")
        elif gone := [f for f in ptr["files"] if not (folder / f).is_file()]:
            stale.append(f"missing file(s): {', '.join(gone)}")
    except (OSError, ValueError, KeyError):
        stale.append("the pointer to the current files is missing or unreadable")
    mirror = audit_mirror_path(cfg, track)
    if not mirror.exists() or (n_audit and len(mirror.read_text().splitlines()) != n_audit[0]):
        stale.append("the readable audit copy is missing or behind the database")
    interrupted = sorted(x.name for x in folder.parent.glob("*.partial")) if folder.parent.is_dir() else []
    lines = [
        f"Cycle {cyc['cycle']}, run {cyc['run_id']}, revision {int(cyc['revision'])}",
        f"Plan status: {status}",
        f"Waiting: {pop['awaiting_planner']} planner, {pop['awaiting_manager']} manager",
        f"Exceptions on the review list: {pop['surfaced_exceptions']}, not reviewed: "
        f"{pop['exceptions_pending_review']}, waiting for information: {pop['exceptions_information_requested']}, "
        f"escalated: {pop['exceptions_escalated']}",
        f"Audit chain: {'OK' if audit_ok else 'BROKEN'} ({audit_msg})",
        f"Files: {folder.relative_to(cfg.root).as_posix()}",
    ]
    if interrupted:
        lines.append(f"Left over from an interrupted run (harmless, not used): {', '.join(interrupted)}")
    if problems:
        step = "Do not publish. Restore the planning database from a backup, or start a new cycle."
    elif stale:
        step = "Run `mfa recover` to rebuild the files from the database."
    else:
        step = "Nothing to repair."
    return StateReport(track, not problems and not stale, lines, problems + stale, step, cyc, unfinished)
