"""Planning-workflow fixtures: a small SYNTHETIC sandbox cycle built once per test process and copied for each test.
Every decision made here is a test input, never evidence of a person using or adopting the tool."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd
import pytest

from mfa.config import Config, load_config
from mfa.governance_controls.policy import ProposedChange
from mfa.planner_menu import current_workbook
from mfa.planning_outputs import workbook as wbk
from mfa.planning_outputs.cycle import change_state, run_cycle
from mfa.planning_outputs.plan_state import ProposalMeta, register_proposals
from mfa.planning_outputs.planning_store import frame, open_store, require_current

PLANNER, MANAGER = "Demand planner", "Planning manager"
INBOX_HEAD = {
    "exception_id": "Exception ID",
    "item_id": "Product",
    "state_id": "Region",
    "review": "YOUR REVIEW",
    "review_reason": "Review reason",
    "name": "Name (if not you)",
    "role": "Role (if not yours)",
    "why_flagged": "Alert",
    "adjustment_status": "Forecast change",
}


@pytest.fixture(scope="session")
def template(tmp_path_factory) -> Path:
    """data -> promo records (regex, SYNTHETIC) -> backtest -> Track A and Track B cycle, in a temporary root."""
    from mfa.ingestion.synthetic import make_bundle
    from mfa.pipeline import step_backtest, step_data
    from mfa.promo_intake import step_signals

    root = tmp_path_factory.mktemp("planning")
    cfg = load_config(root=root)
    step_data(cfg, bundle=make_bundle(n_items=6, n_weeks=170))
    step_signals(cfg, "regex")
    step_backtest(cfg, "dev", with_statsforecast=False, dev_input="synthetic_full")
    run_cycle(cfg, "A")
    run_cycle(cfg, "B")
    return root


@pytest.fixture()
def sandbox(template, tmp_path) -> Config:
    """A private copy of the template with its fresh Track A cycle (no proposals)."""
    root = tmp_path / "root"
    shutil.copytree(template, root)
    return load_config(root=root)


@dataclass
class Plan:
    """A cycle with one proposal of every kind."""

    cfg: Config
    ids: dict[str, str]

    def q(self, sql: str, params: list[Any] | None = None) -> pd.DataFrame:
        with open_store(self.cfg, "A", read_only=True) as con:
            return frame(con, sql, params)

    def cycle(self) -> dict[str, Any]:
        with open_store(self.cfg, "A", read_only=True) as con:
            return require_current(con)

    def book(self) -> Path:
        return current_workbook(self.cfg)

    def status(self, key: str) -> str:
        return str(self.q("SELECT status FROM proposals WHERE change_id = ?", [self.ids[key]]).iloc[0, 0])

    def state(self) -> dict[str, Any]:
        """Everything a refused or failed action must leave untouched."""
        tables = ("cycles", "proposals", "consensus", "decisions", "publications", "submissions", "exception_reviews",
                  "audit_log")  # fmt: skip
        out: dict[str, Any] = {t: self.q(f"SELECT * FROM {t} ORDER BY ALL").to_csv() for t in tables}
        ptr = self.cfg.path("runs") / "planning_current" / "TrackA.json"
        out["pointer"] = ptr.read_text()
        out["workbook"] = self.book().read_bytes()
        return out


def inject(con) -> dict[str, str]:
    """Proposals: planner and manager level, a small conflict, automatic, held, and a two-product event."""
    cyc = require_current(con)
    cells = frame(
        con,
        "SELECT * FROM forecast_versions WHERE run_id = ? AND h = 5 AND fcst > 5 AND reference_price IS NOT NULL "
        "ORDER BY fcst * reference_price DESC, item_id, state_id",
        [cyc["run_id"]],
    )
    locked = frame(
        con,
        "SELECT * FROM forecast_versions WHERE run_id = ? AND h = 1 AND fcst > 5 AND reference_price IS NOT NULL "
        "ORDER BY item_id, state_id",
        [cyc["run_id"]],
    )
    plan = [
        ("planner", 1.15, False, "e1"),
        ("manager", 1.60, False, "e2"),
        ("conflict", None, True, "e3"),
        ("auto", 1.02, False, "e4"),
        ("event_a", 1.12, False, "e5"),
        ("event_b", 1.14, False, "e5"),
    ]
    changes, meta, ids = [], {}, {}

    def add(key: str, r: Any, new: float, conflict: bool, event: str) -> None:
        cid = f"CHG-{r['item_id']}-{r['state_id']}-W{int(r['week_idx'])}"
        ids[key] = cid
        changes.append(
            ProposedChange(
                cid, r["item_id"], r["state_id"], int(r["week_idx"]), int(cyc["as_of_week_idx"]), float(r["fcst"]),
                round(new, 2), float(r["reference_price"]), "rule", conflict,
            )
        )  # fmt: skip
        meta[cid] = ProposalMeta(
            f"test|{event}", "test event", f"Event {event}", "test reason", "test change"
        )

    for (key, factor, conflict, event), (_, r) in zip(plan, cells.iterrows(), strict=False):
        new = (
            r["fcst"] + 1 / r["reference_price"] if factor is None else r["fcst"] * factor
        )  # conflict: about $1
        add(key, r, new, conflict, event)
    r = locked.iloc[0]
    add("held", r, r["fcst"] + 1 / r["reference_price"], False, "e6")
    from mfa.config import load_config as _load

    register_proposals(con, cyc, _load().policy, changes, meta)
    return ids


@pytest.fixture(scope="session")
def plan_template(template, tmp_path_factory) -> tuple[Path, dict[str, str]]:
    root = tmp_path_factory.mktemp("plan") / "root"
    shutil.copytree(template, root)
    return root, change_state(load_config(root=root), "A", inject).result


@pytest.fixture()
def plan(plan_template, tmp_path) -> Plan:
    root = tmp_path / "root"
    shutil.copytree(plan_template[0], root)
    return Plan(load_config(root=root), dict(plan_template[1]))


class Book:
    """Fills in a workbook the way a planner would (by header, never by fixed column letters)."""

    def __init__(self, path: Path, name: str | None = "Sam Example", role: str | None = PLANNER) -> None:
        self.wb = openpyxl.load_workbook(path)
        self.wb[wbk.START][wbk.NAME_CELL], self.wb[wbk.START][wbk.ROLE_CELL] = name, role
        self.dir = path.parent

    def cell(self, sheet: str, row: int, key: str) -> Any:
        if sheet == wbk.INBOX:  # its columns depend on the cycle, so they are found by header
            head = {c.value: c.column for c in self.wb[sheet][wbk.HEADER_ROW]}
            return self.wb[sheet].cell(row, head[INBOX_HEAD[key]])
        cols = {wbk.APPROVE: wbk.APPROVAL_COLS, wbk.GROUPS: wbk.GROUP_COLS, wbk.NEW: wbk.NEW_COLS}[sheet]
        return self.wb[sheet].cell(row, [c.key for c in cols].index(key) + 1)

    def exceptions(self, free: bool = False) -> list[str]:
        """Exception ids in sheet order; `free` = only those without any proposed change."""
        rows = range(wbk.FIRST, self.wb[wbk.INBOX].max_row + 1)
        got = {
            str(self.cell(wbk.INBOX, r, "exception_id").value): str(
                self.cell(wbk.INBOX, r, "adjustment_status").value
            )
            for r in rows
        }
        return [e for e, text in got.items() if not free or text.startswith("No ")]

    def review(
        self,
        exception_id: str,
        review: str | None,
        reason: str | None = "Looked at the last weeks",
        **kw: Any,
    ) -> int:
        r = wbk.FIRST + self.exceptions().index(exception_id)
        for k, v in {"review": review, "review_reason": reason, **kw}.items():
            self.cell(wbk.INBOX, r, k).value = v
        return r

    def row(self, cid: str) -> int:
        ws = self.wb[wbk.APPROVE]
        return next(
            r for r in range(wbk.FIRST, ws.max_row + 1) if self.cell(wbk.APPROVE, r, "change_id").value == cid
        )

    def group_row(self, cid: str) -> int:
        ws = self.wb[wbk.GROUPS]
        return next(
            r
            for r in range(wbk.FIRST, ws.max_row + 1)
            if cid in str(self.cell(wbk.GROUPS, r, "change_ids").value)
        )

    def decide(self, cid: str, decision: str, **kw: Any) -> int:
        r = self.row(cid)
        for k, v in {"decision": decision, **kw}.items():
            self.cell(wbk.APPROVE, r, k).value = v
        return r

    def new(self, pos: int, **kw: Any) -> int:
        r = wbk.FIRST + pos
        for k, v in kw.items():
            self.cell(wbk.NEW, r, k).value = v
        return r

    def save(self, name: str = "filled.xlsx") -> Path:
        p = self.dir.parents[1] / name
        self.wb.save(p)
        return p


# ---------------------------------------------------------------------------------- scenario matrix (tests/planning/scenario.py)
def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "scenario(definition): one business scenario of the Phase 4 acceptance"
    )


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]) -> Any:
    rep = (yield).get_result()
    m = item.get_closest_marker("scenario")
    if m is None or not (rep.when == "call" or (rep.when == "setup" and not rep.passed)):
        return
    reason = rep.longrepr[2] if rep.skipped and isinstance(rep.longrepr, tuple) else ""
    result = "PASSED" if rep.passed else "BLOCKED" if rep.skipped else "FAILED"
    RESULTS.append(
        {
            **vars(m.args[0]),
            "test": item.name,
            "result": result,
            "note": str(reason).removeprefix("Skipped: "),
        }
    )


RESULTS: list[dict[str, Any]] = []


def pytest_sessionfinish(session: pytest.Session) -> None:
    if (path := os.environ.get("MFA_SCENARIO_MATRIX")) and RESULTS:
        Path(path).write_text(
            json.dumps(sorted(RESULTS, key=lambda r: (r["no"], r["test"])), indent=1) + "\n"
        )
