"""Workbook import (P4-03/04/07/27, ADR-037): all of a workbook's decisions are recorded, or none.

1. The file must be an .xlsx with the expected sheets, columns, cycle, revision and track.
2. Every protected cell is compared with a freshly built workbook, so a changed value, product, formula or deleted
   row is found whatever Excel's protection allowed.
3. Every filled row is checked: complete, valid, decided once, by a role that may decide it.
4. Only if there is no problem at all are the decisions written, in one transaction with their audit records. The
   values recorded come from the stored proposals, never from the workbook's own display cells.

Problems are reported together, each with its sheet and row number, in an order that does not depend on row order.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from mfa.config import Config
from mfa.governance_controls.policy import PolicyGate, ProposedChange
from mfa.log import get_logger
from mfa.planning_outputs import workbook as wbk
from mfa.planning_outputs.plan_state import (
    ActionRefused,
    ProposalMeta,
    named_person,
    record_decision,
    register_proposals,
    with_group_size,
)
from mfa.planning_outputs.planning_store import (
    AWAITING,
    append_audit,
    frame,
    insert_frame,
    now_utc,
    require_current,
)
from mfa.planning_outputs.reviews import (
    ADJUSTED,
    CHOICES,
    NO_CHANGE,
    REVIEW_TEXT,
    record_review,
    refusal,
    review_view,
)

log = get_logger(__name__)
MAX_BYTES = 60_000_000
SHOWN = 25
SAME = 0.005  # quantities have 0.01-unit precision


class WorkbookRejected(ValueError):
    """The workbook has problems. Nothing was recorded."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = sorted(set(problems))
        more = len(self.problems) - SHOWN
        super().__init__(
            "Nothing was recorded. Fix these and submit again:\n  - "
            + "\n  - ".join(self.problems[:SHOWN])
            + (f"\n  ... and {more} more" if more > 0 else "")
        )


class AlreadyImported(ActionRefused):
    """Exactly this file was imported before; nothing changes."""


@dataclass
class RowDecision:
    change_id: str
    decision: str
    after: float
    reason_code: str | None
    explanation: str | None
    name: str
    role: str
    tier: int
    where: str


@dataclass
class NewAdjustment:
    change: ProposedChange
    meta: ProposalMeta
    reason_code: str
    explanation: str
    name: str
    role: str
    where: str


@dataclass
class ReviewEntry:
    exception_id: str
    disposition: str
    reason: str
    name: str
    role: str
    where: str


@dataclass
class ImportSummary:
    submission_id: str
    decisions: int = 0
    approved: int = 0
    edited: int = 0
    rejected: int = 0
    new_adjustments: int = 0
    sent_to_manager: int = 0
    reviews: int = 0
    lines: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------------------------------------- reading
def open_bytes(path: Path) -> tuple[bytes, Workbook]:
    if path.suffix.lower() != ".xlsx":
        raise WorkbookRejected(["The file must be the planner workbook in .xlsx format"])
    if not path.is_file():
        raise WorkbookRejected([f"File not found: {path.name}"])
    if path.stat().st_size > MAX_BYTES:
        raise WorkbookRejected(["The file is too large to be a planner workbook"])
    data = path.read_bytes()
    try:
        return data, load_workbook(io.BytesIO(data), data_only=False)
    except Exception as e:  # openpyxl raises many types for a damaged file
        raise WorkbookRejected([f"The file cannot be read as an Excel workbook ({type(e).__name__})"]) from e


def _norm(v: Any) -> Any:
    if isinstance(v, str):
        return v.replace("\r\n", "\n").replace("_x000D_", "").strip() or None
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, dt.datetime):
        return v.date()
    return float(v) if isinstance(v, (int, float)) else v


def same_value(a: Any, b: Any) -> bool:
    a, b = _norm(a), _norm(b)
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
    return bool(a == b)


def is_formula(cell: Any) -> bool:
    return cell.data_type == "f" or type(cell.value).__name__ in ("ArrayFormula", "DataTableFormula")


def _headers(ws: Worksheet, cols: list[wbk.Col]) -> tuple[dict[str, int], list[str]]:
    found: dict[str, list[int]] = {}
    for c in ws[wbk.HEADER_ROW]:
        if isinstance(c.value, str):
            found.setdefault(c.value.strip(), []).append(c.column)
    miss = [c.header for c in cols if len(found.get(c.header, [])) != 1]
    return {c.key: found[c.header][0] for c in cols if c.header in found}, miss


def check_identity(wb: Workbook, cyc: dict[str, Any]) -> list[str]:
    """Wrong file, cycle, track, revision or version. Checked first: nothing else is meaningful if this fails."""
    if wbk.META not in wb.sheetnames:
        return ["This is not a planner workbook of this tool (identity sheet missing)"]
    ws = wb[wbk.META]
    have = {str(r[0].value): r[1].value for r in ws.iter_rows(min_row=1, max_row=20, max_col=2) if r[0].value}
    want = wbk.meta(cyc)
    if have.get("schema") != want["schema"]:
        return [f"Workbook layout '{have.get('schema')}' is not supported (expected '{want['schema']}')"]
    if have.get("track") != want["track"]:
        return [f"The workbook belongs to Track {have.get('track')}, not Track {want['track']}"]
    if have.get("run_id") != want["run_id"]:
        return [
            f"The workbook belongs to another planning cycle ({have.get('cycle')}); open the current workbook"
        ]
    if have.get("revision") != want["revision"]:
        return [
            f"The workbook is out of date (revision {have.get('revision')}, current {want['revision']}): the plan "
            "changed since it was created. Enter your decisions in the current workbook"
        ]
    return [f"Workbook {k} does not match the current cycle" for k in want if have.get(k) != want[k]]


def _compare_static(ws: Worksheet, ref: Worksheet, inputs: set[tuple[int, int]]) -> list[str]:
    """Position-by-position comparison of everything that is not an input cell."""
    out = []
    name = ws.title
    for r in range(1, max(ws.max_row, ref.max_row) + 1):
        for c in range(1, max(ws.max_column, ref.max_column) + 1):
            if (r, c) in inputs:
                continue
            a, b = ws.cell(r, c), ref.cell(r, c)
            if is_formula(b):
                continue  # display-only check column; never read
            if is_formula(a):
                out.append(f"{name} row {r}: unexpected formula in {a.coordinate}")
            elif not same_value(a.value, b.value):
                out.append(f"{name} row {r}: protected cell {a.coordinate} was changed")
    return out


def _keyed_rows(
    ws: Worksheet, spec: wbk.TableSpec, key: str, cols: dict[str, int]
) -> tuple[list[tuple[int, dict[str, Any], dict[str, Any], bool]], list[str]]:
    """Match rows by their id, not their position: (row number, stored row, cells, open). Finds repeated, unknown,
    altered and deleted rows."""
    ref = {str(r[key]): (i, r) for i, r in enumerate(spec.rows)}
    seen: dict[str, list[int]] = {}
    out, problems = [], []
    label = {c.key: c.header for c in spec.cols}
    for r in range(wbk.FIRST, ws.max_row + 1):
        cells = {k: ws.cell(r, j) for k, j in cols.items()}
        if all(_norm(c.value) is None for c in cells.values()):
            continue
        if not spec.rows and r == wbk.FIRST:
            continue  # the "nothing to show" line
        rid = str(_norm(cells[key].value))
        seen.setdefault(rid, []).append(r)
        if rid not in ref:
            problems.append(f"{ws.title} row {r}: {label[key]} '{rid}' is not part of this cycle")
            continue
        i, stored = ref[rid]
        for c in spec.cols:
            cell = cells[c.key]
            if c.input or c.key == "check":
                continue
            if is_formula(cell):
                problems.append(f"{ws.title} row {r}: unexpected formula in '{c.header}'")
            elif not same_value(cell.value, wbk.clean(stored.get(c.key))):
                problems.append(f"{ws.title} row {r}: protected value '{c.header}' was changed")
        out.append((r, stored, cells, i in spec.open_rows))
    for rid, where in seen.items():
        if len(where) > 1:
            problems.append(f"{ws.title}: {rid} appears more than once (rows {', '.join(map(str, where))})")
    for rid in ref:
        if rid not in seen:
            problems.append(f"{ws.title}: the row for {rid} was deleted")
    return out, problems


# ------------------------------------------------------------------------------------------------------- validation
class _Reader:
    """Checks the inputs of one row and collects problems with their sheet and row."""

    def __init__(self, cfg: Config, wb: Workbook) -> None:
        self.p = cfg.policy.approvals
        self.policy = cfg.policy
        self.problems: list[str] = []
        s = wb[wbk.START]
        self.default = {"name": s[wbk.NAME_CELL], "role": s[wbk.ROLE_CELL]}
        for k, cell in self.default.items():
            if is_formula(cell):
                self.problems.append(f"{wbk.START}: your {k} must be typed, not a formula")

    def fail(self, where: str, msg: str) -> None:
        self.problems.append(f"{where}: {msg}")

    def text(self, cell: Any, where: str, what: str) -> str | None:
        if is_formula(cell):
            self.fail(where, f"{what} must be typed, not a formula")
            return None
        v = _norm(cell.value)
        return None if v is None else str(v)

    def number(self, cell: Any, where: str, what: str) -> float | None:
        """A finite number of 0 or more, at planning precision; None with a recorded problem otherwise."""
        v = cell.value
        if is_formula(cell):
            self.fail(where, f"{what} must be a typed number, not a formula")
        elif isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            self.fail(where, f"{what} must be a number")
        elif v < 0:
            self.fail(where, f"{what} cannot be negative")
        else:
            return round(float(v), 2)
        return None

    def person(self, cells: dict[str, Any], where: str) -> tuple[str | None, str | None]:
        name = self.text(cells["name"], where, "Name") or self.text(
            self.default["name"], wbk.START, "Your name"
        )
        role = self.text(cells["role"], where, "Role") or self.text(
            self.default["role"], wbk.START, "Your role"
        )
        person = named_person(name, self.policy)
        if person is None:
            self.fail(where, "a person's name is needed (here or on Start Here); a role word is not a name")
        if role not in (self.p.planner_role, self.p.manager_role):
            self.fail(where, f"the role must be '{self.p.planner_role}' or '{self.p.manager_role}'")
            role = None
        return person, role

    def reason(self, cells: dict[str, Any], where: str, needed: bool) -> str | None:
        code = self.text(cells["reason_code"], where, "Reason code")
        if code is None and needed:
            self.fail(where, "a reason code is needed")
        elif code is not None and code not in self.p.reason_codes:
            self.fail(where, f"reason code '{code}' is not in the list")
            return None
        return code

    def justified(self, text: str | None, where: str, why: str) -> None:
        if text is None or len(text) < self.p.justification_min_chars:
            self.fail(
                where,
                f"an explanation of at least {self.p.justification_min_chars} characters is needed ({why})",
            )


INPUT_KEYS = (
    "decision",
    "new_value",
    "reason_code",
    "explanation",
    "name",
    "role",
    "review",
    "review_reason",
)


def _filled(cells: dict[str, Any]) -> bool:
    return any(_norm(cells[k].value) is not None for k in INPUT_KEYS if k in cells)


def _edit_tier(policy: Any, p: dict[str, Any], after: float, as_of: int, group_items: int) -> int:
    """The approval level of an edited value: the edited number goes through the same gate as a new proposal."""
    price = p["reference_price"]
    c = ProposedChange(
        p["change_id"],
        p["item_id"],
        p["state_id"],
        int(p["week_idx"]),
        as_of,
        float(p["before"]),
        after,
        float("nan") if price is None or pd.isna(price) else float(price),
        "planner",
        bool(p["conflict"]),
        group_items,
    )
    d = PolicyGate(policy).classify(c)
    return 2 if d.route == "manager" else 1


def _decide_row(
    rd: _Reader,
    where: str,
    cells: dict[str, Any],
    members: list[dict[str, Any]],
    as_of: int,
    items_in_group: dict[str, int],
    allowed: tuple[str, ...],
) -> list[RowDecision]:
    decision = rd.text(cells["decision"], where, "Decision")
    if decision is None:
        rd.fail(where, "other cells are filled in, but the decision is missing")
        return []
    if decision not in allowed:
        rd.fail(where, f"decision '{decision}' is not one of {', '.join(allowed)}")
        return []
    name, role = rd.person(cells, where)
    code = rd.reason(cells, where, decision in rd.p.reason_required_for)
    text = rd.text(cells["explanation"], where, "Explanation")
    edited: float | None = None
    if "new_value" in cells:
        has = _norm(cells["new_value"].value) is not None
        if decision == "Edit" and not has:
            rd.fail(where, "Edit needs a new value")
        elif decision == "Edit":
            edited = rd.number(cells["new_value"], where, "New value")
        elif has:
            rd.fail(where, f"a new value is only allowed with Edit, not {decision}")
    out = []
    for m in members:
        tier = int(m["tier"])
        after = float(m["before"]) if decision == "Reject" else float(m["proposed"])
        if decision == "Edit":
            if edited is None:
                continue
            after = edited
            if abs(after - float(m["proposed"])) < SAME:
                rd.fail(where, "the new value equals the proposal: choose Approve")
            elif abs(after - float(m["before"])) < SAME:
                rd.fail(where, "the new value equals the current plan: choose Reject")
            tier = max(tier, _edit_tier(rd.policy, m, after, as_of, items_in_group[m["group_id"]]))
            if not (float(m["p10"]) <= after <= float(m["p90"])):
                rd.justified(text, where, "the new value is outside the likely range")
        if tier == 2 and role is not None and role != rd.p.manager_role:
            rd.fail(where, f"this change needs the {rd.p.manager_role}")
        if tier == 2 and decision != "Reject":
            rd.justified(text, where, "manager-level change")
        if name and role:
            out.append(RowDecision(m["change_id"], decision, after, code, text, name, role, tier, where))
    return out


def _read_reviews(
    con: duckdb.DuckDBPyConnection,
    cyc: dict[str, Any],
    rows: list[tuple[int, dict[str, Any], dict[str, Any], bool]],
    rd: _Reader,
) -> list[ReviewEntry]:
    """The exception reviews entered on the Exception Inbox."""
    now = review_view(con, cyc["run_id"]).set_index("exception_id")["review_status"]
    out = []
    for r, row, cells, is_open in rows:
        if not _filled(cells):
            continue
        where = f"{wbk.INBOX} row {r}"
        if not is_open:
            rd.fail(where, "this exception is not open for a review")
            continue
        choice = rd.text(cells["review"], where, "Your review")
        if choice not in CHOICES:
            rd.fail(where, "other cells are filled in, but the review is missing" if choice is None
                    else f"review '{choice}' is not one of {', '.join(CHOICES)}")  # fmt: skip
            continue
        name, role = rd.person(cells, where)
        reason = rd.text(cells["review_reason"], where, "Review reason")
        rd.justified(reason, where, "exception review")
        eid = str(row["exception_id"])
        if role and (why := refusal(str(now[eid]), CHOICES[choice], role, rd.policy)):
            rd.fail(where, why)
        if name and role and reason:
            out.append(ReviewEntry(eid, CHOICES[choice], reason, name, role, where))
    return out


def _review_conflicts(
    reviews: list[ReviewEntry],
    decided: list[RowDecision],
    new: list[NewAdjustment],
    recs: dict[str, dict[str, Any]],
) -> list[str]:
    """One workbook cannot say 'no change' (or hand over) and change the same product-region."""
    by = {r.exception_id: r for r in reviews}
    out = [
        f"{by[n.meta.exception_id].where}: a new adjustment is entered for the same product and region "
        f"({n.where}): keep one of them"
        for n in new
        if n.meta.exception_id in by
    ]
    for d in decided:
        e = recs[d.change_id].get("exception_id")
        if isinstance(e, str) and e in by and by[e].disposition == NO_CHANGE and d.decision != "Reject":
            out.append(
                f"{by[e].where}: 'no change' contradicts the {d.decision} of {d.change_id} ({d.where})"
            )
    done = {d.change_id for d in decided}
    for cid, r in recs.items():
        e = r.get("exception_id")
        if (
            isinstance(e, str)
            and e in by
            and by[e].disposition == NO_CHANGE
            and cid not in done
            and r["status"] in AWAITING
        ):
            out.append(
                f"{by[e].where}: a proposed change for this product and region is still waiting; approve or reject "
                f"{cid} first"
            )
    return out


def read_decisions(
    con: duckdb.DuckDBPyConnection, cfg: Config, cyc: dict[str, Any], wb: Workbook
) -> tuple[list[RowDecision], list[NewAdjustment], list[ReviewEntry]]:
    """Validate the whole workbook. Raises `WorkbookRejected` with every problem found; changes nothing."""
    if p := check_identity(wb, cyc):
        raise WorkbookRejected(p)
    if missing := [s for s in wbk.SHEETS if s not in wb.sheetnames]:
        raise WorkbookRejected([f"Sheet '{s}' is missing" for s in missing])
    if extra := [s for s in wb.sheetnames if s not in wbk.SHEETS]:
        raise WorkbookRejected([f"Unexpected sheet '{s}'" for s in extra])
    specs = {
        wbk.APPROVE: wbk.approvals_spec(con, cyc),
        wbk.GROUPS: wbk.groups_spec(con, cyc),
        wbk.INBOX: wbk.inbox_spec(con, cyc),
    }
    columns: dict[str, dict[str, int]] = {}
    lost = []
    for s, spec_cols in (
        (wbk.APPROVE, wbk.APPROVAL_COLS),
        (wbk.GROUPS, wbk.GROUP_COLS),
        (wbk.NEW, wbk.NEW_COLS),
        (wbk.INBOX, specs[wbk.INBOX].cols),
    ):
        columns[s], m = _headers(wb[s], spec_cols)
        lost += [f"{s}: column '{h}' is missing or repeated" for h in m]
    if lost:
        raise WorkbookRejected(lost)

    rd = _Reader(cfg, wb)
    ref = wbk.build_workbook(con, cfg, cyc)
    start_inputs = {(wb[wbk.START][a].row, wb[wbk.START][a].column) for a in (wbk.NAME_CELL, wbk.ROLE_CELL)}
    for s in wbk.SHEETS:
        if s in specs:
            continue
        inputs = set(start_inputs) if s == wbk.START else set()
        if s == wbk.NEW:
            n = cfg.policy.approvals.max_new_adjustments
            inputs = {(r, c) for r in range(wbk.FIRST, wbk.FIRST + n) for c in columns[s].values()}
        rd.problems += _compare_static(wb[s], ref[s], inputs)

    stored = frame(
        con,
        "SELECT p.*, f.p10, f.p90 FROM proposals p JOIN forecast_versions f USING (run_id, item_id, state_id, week_idx) "
        "WHERE p.run_id = ?",
        [cyc["run_id"]],
    )
    recs: dict[str, dict[str, Any]] = {
        r["change_id"]: {str(k): v for k, v in r.items()} for r in stored.to_dict("records")
    }
    n_items = {str(g): int(n) for g, n in stored.groupby("group_id")["item_id"].nunique().items()}
    as_of = int(cyc["as_of_week_idx"])
    decided: list[RowDecision] = []
    for s, key, allowed in (
        (wbk.APPROVE, "change_id", ("Approve", "Reject", "Edit")),
        (wbk.GROUPS, "group_id", ("Approve", "Reject")),
    ):
        matched, probs = _keyed_rows(wb[s], specs[s], key, columns[s])
        rd.problems += probs
        for r, row, cells, is_open in matched:
            if not _filled(cells):
                continue
            where = f"{s} row {r}"
            if not is_open:
                rd.fail(where, "this change is not open for a decision")
                continue
            members = (
                [recs[row["change_id"]]]
                if s == wbk.APPROVE
                else [
                    m for m in recs.values() if m["group_id"] == row["group_id"] and m["status"] in AWAITING
                ]
            )
            decided += _decide_row(rd, where, cells, members, as_of, n_items, allowed)
    by_change: dict[str, list[str]] = {}
    for d in decided:
        by_change.setdefault(d.change_id, []).append(d.where)
    for cid, wheres in by_change.items():
        if len(wheres) > 1:
            rd.problems.append(
                f"{cid} is decided more than once ({'; '.join(sorted(wheres))}): keep one decision"
            )
    listed, probs = _keyed_rows(wb[wbk.INBOX], specs[wbk.INBOX], "exception_id", columns[wbk.INBOX])
    rd.problems += probs
    reviews = _read_reviews(con, cyc, listed, rd)
    new = _read_new(con, cfg, cyc, wb[wbk.NEW], columns[wbk.NEW], rd)
    rd.problems += _review_conflicts(reviews, decided, new, recs)
    if rd.problems:
        raise WorkbookRejected(rd.problems)
    if not decided and not new and not reviews:
        raise WorkbookRejected(
            [
                "No decision, no new adjustment and no exception review is filled in, so there is nothing to record"
            ]
        )
    return (
        sorted(decided, key=lambda d: d.change_id),
        sorted(new, key=lambda n: n.change.change_id),
        sorted(reviews, key=lambda r: r.exception_id),
    )


def _read_new(
    con: duckdb.DuckDBPyConnection,
    cfg: Config,
    cyc: dict[str, Any],
    ws: Worksheet,
    cols: dict[str, int],
    rd: _Reader,
) -> list[NewAdjustment]:
    from mfa.planning_outputs.cycle import change_id

    cells_db = frame(
        con,
        "SELECT f.item_id, f.state_id, f.week_start, f.week_idx, c.draft, c.last_change_id, f.p10, f.p90, "
        "f.reference_price, (SELECT count(*) FROM proposals p WHERE p.run_id = f.run_id AND p.item_id = f.item_id AND "
        "p.state_id = f.state_id AND p.week_idx = f.week_idx) AS n_prior, (SELECT count(*) FROM proposals p WHERE "
        "p.run_id = f.run_id AND p.item_id = f.item_id AND p.state_id = f.state_id AND p.week_idx = f.week_idx "
        "AND p.status IN ('awaiting_planner', 'awaiting_manager')) AS n_open FROM forecast_versions f "
        "JOIN consensus c USING (run_id, item_id, state_id, week_idx) WHERE f.run_id = ?",
        [cyc["run_id"]],
    )
    by = {(r["item_id"], r["state_id"], r["week_start"][:10]): r for r in cells_db.to_dict("records")}
    products, regions, weeks = ({k[i] for k in by} for i in range(3))
    listed: dict[tuple[str, str], str] = {
        (a, b): e
        for a, b, e in con.execute(
            "SELECT item_id, state_id, exception_id FROM exceptions WHERE run_id = ? AND surfaced",
            [cyc["run_id"]],
        ).fetchall()
    }
    seen: dict[tuple[str, str, str], list[int]] = {}
    out: list[NewAdjustment] = []
    for r in range(wbk.FIRST, wbk.FIRST + cfg.policy.approvals.max_new_adjustments):
        cells = {k: ws.cell(r, j) for k, j in cols.items()}
        if all(_norm(c.value) is None for c in cells.values()):
            continue
        where = f"{wbk.NEW} row {r}"
        if cyc["plan_state"] != "DRAFT":
            rd.fail(where, "the plan is published; it must be reopened before a new adjustment")
            continue
        item, state = rd.text(cells["item_id"], where, "Product"), rd.text(cells["state_id"], where, "Region")
        wv = cells["week_start"].value
        if is_formula(cells["week_start"]):
            rd.fail(where, "the week must be typed, not a formula")
            continue
        wk = wv.date().isoformat() if isinstance(wv, dt.datetime) else str(_norm(wv) or "")[:10]
        bad = [
            f"{what} '{v or 'empty'}' is not in this plan"
            for what, v, ok in (("product", item, products), ("region", state, regions), ("week", wk, weeks))
            if v not in ok
        ]
        value = rd.number(cells["new_value"], where, "New forecast")
        name, role = rd.person(cells, where)
        code = rd.reason(cells, where, True)
        text = rd.text(cells["explanation"], where, "Explanation")
        rd.justified(text, where, "new adjustment")
        for b in bad:
            rd.fail(where, b)
        if bad or value is None:
            continue
        key = (str(item), str(state), wk)
        c = by.get(key)
        if c is None:
            rd.fail(where, "this product is not planned in this region")
            continue
        seen.setdefault(key, []).append(r)
        if int(c["n_open"]):
            rd.fail(where, "a proposed change for this week is still open: decide it on the Approvals sheet")
        elif isinstance(c["last_change_id"], str):
            rd.fail(where, f"this week already has an applied change ({c['last_change_id']}): undo it first")
        elif abs(value - float(c["draft"])) < SAME:
            rd.fail(where, "the new forecast equals the current plan")
        if not (name and role and code and text):
            continue
        price = c["reference_price"]
        cid = change_id(key[0], key[1], int(c["week_idx"]), int(c["n_prior"]) + 1)
        change = ProposedChange(
            cid,
            key[0],
            key[1],
            int(c["week_idx"]),
            int(cyc["as_of_week_idx"]),
            float(c["draft"]),
            value,
            float("nan") if pd.isna(price) else float(price),
            "planner",
        )
        meta = ProposalMeta(
            group_key=f"planner|{cyc['run_id']}|{int(cyc['revision'])}|{code}|{text}",
            group_basis="planner entry",
            group_title=f"Planner entry: {code.replace('_', ' ')}",
            business_reason=text,
            why_change=text,
            evidence=f"Entered by {name} ({role}), self-declared",
            cause="planner_judgement",
            exception_id=listed.get((key[0], key[1])),
        )
        out.append(NewAdjustment(change, meta, code, text, name, role, where))
    for (i, s, w), rows_ in seen.items():
        if len(rows_) > 1:
            rd.problems.append(
                f"{wbk.NEW}: {i} {s} {w} is entered more than once (rows {', '.join(map(str, rows_))})"
            )
    return out


# ---------------------------------------------------------------------------------------------------------- applying
def apply_workbook(
    con: duckdb.DuckDBPyConnection, cfg: Config, data: bytes, wb: Workbook, file_name: str
) -> ImportSummary:
    """Validate, then record everything (inside the caller's transaction)."""
    cyc = require_current(con)
    sha = hashlib.sha256(data).hexdigest()
    prior = con.execute(
        "SELECT imported_utc, decisions, new_adjustments, coalesce(reviews, 0) FROM submissions WHERE file_sha256 = ?",
        [sha],
    ).fetchone()
    if prior:
        raise AlreadyImported(
            f"This exact workbook was already recorded on {str(prior[0])[:16].replace('T', ' ')} UTC "
            f"({prior[1]} decision(s), {prior[2]} new adjustment(s), {prior[3]} exception review(s)). Nothing was changed."
        )
    if cyc["plan_state"] == "PUBLISHED":
        raise WorkbookRejected(
            ["The plan is published. Reopen it (Planner Menu) before recording more decisions"]
        )
    decisions, new, reviews = read_decisions(con, cfg, cyc, wb)
    out = ImportSummary(f"SUB-{sha[:12]}")
    append_audit(
        con,
        cyc["run_id"],
        "workbook_imported",
        {
            "submission_id": out.submission_id,
            "file_name": file_name,
            "file_sha256": sha,
            "revision": int(cyc["revision"]),
            "decisions": len(decisions),
            "new_adjustments": len(new),
            "exception_reviews": len(reviews),
        },
    )
    for d in decisions:
        record_decision(
            con,
            cyc,
            cfg.policy,
            change_id=d.change_id,
            decision=d.decision,
            after=d.after,
            approver=d.name,
            role=d.role,
            reason_code=d.reason_code,
            explanation=d.explanation,
            submission_id=out.submission_id,
            tier=d.tier,
        )
        out.lines.append(f"{d.decision}: {d.change_id} -> {d.after:,.2f} units ({d.name}, {d.role})")
    out.approved = sum(d.decision == "Approve" for d in decisions)
    out.edited = sum(d.decision == "Edit" for d in decisions)
    out.rejected = sum(d.decision == "Reject" for d in decisions)
    _apply_new(con, cfg, cyc, new, out)
    for r in reviews:
        record_review(
            con,
            cyc,
            cfg.policy,
            exception_id=r.exception_id,
            disposition=r.disposition,
            reviewer=r.name,
            role=r.role,
            reason=r.reason,
            submission_id=out.submission_id,
        )
        out.lines.append(f"{REVIEW_TEXT[r.disposition]}: {r.exception_id} ({r.name}, {r.role})")
    out.reviews = len(reviews)
    out.decisions = len(decisions)
    insert_frame(
        con,
        "submissions",
        pd.DataFrame(
            [
                {
                    "submission_id": out.submission_id,
                    "run_id": cyc["run_id"],
                    "revision": int(cyc["revision"]),
                    "file_name": file_name,
                    "file_sha256": sha,
                    "decisions": len(decisions),
                    "new_adjustments": len(new),
                    "imported_utc": now_utc(),
                    "reviews": len(reviews),
                }
            ]
        ),
    )
    return out


def _apply_new(
    con: duckdb.DuckDBPyConnection,
    cfg: Config,
    cyc: dict[str, Any],
    new: list[NewAdjustment],
    out: ImportSummary,
) -> None:
    if not new:
        return
    changes, meta = [n.change for n in new], {n.change.change_id: n.meta for n in new}
    changes = with_group_size(changes, meta)
    reg = register_proposals(con, cyc, cfg.policy, changes, meta)
    for n in new:
        d = reg.decisions[n.change.change_id]
        out.new_adjustments += 1
        if d.held:
            out.lines.append(
                f"Held: {n.change.change_id} (under the dollar floor in a locked week, not applied)"
            )
        elif d.tier == 2 and n.role != cfg.policy.approvals.manager_role:
            out.sent_to_manager += 1
            out.lines.append(f"Sent to the planning manager: {n.change.change_id} ({'; '.join(d.reasons)})")
        else:
            record_decision(
                con,
                cyc,
                cfg.policy,
                change_id=n.change.change_id,
                decision="Approve",
                after=n.change.new,
                approver=n.name,
                role=n.role,
                reason_code=n.reason_code,
                explanation=n.explanation,
                submission_id=out.submission_id,
            )
            out.lines.append(f"New: {n.change.change_id} -> {n.change.new:,.2f} units ({n.name}, {n.role})")
    _mark_adjusted(con, cfg, cyc, new, out)


def _mark_adjusted(
    con: duckdb.DuckDBPyConnection,
    cfg: Config,
    cyc: dict[str, Any],
    new: list[NewAdjustment],
    out: ImportSummary,
) -> None:
    """An adjustment for a listed product-region is the review of its exception. An escalated one stays with the
    manager unless the manager entered the adjustment."""
    by: dict[str, list[NewAdjustment]] = {}
    for n in new:
        if n.meta.exception_id:
            by.setdefault(n.meta.exception_id, []).append(n)
    now = review_view(con, cyc["run_id"]).set_index("exception_id")["review_status"]
    for eid, ns in sorted(by.items()):
        n = max(ns, key=lambda x: x.role == cfg.policy.approvals.manager_role)
        if refusal(str(now[eid]), ADJUSTED, n.role, cfg.policy):
            out.lines.append(f"{eid} stays escalated: the {cfg.policy.approvals.manager_role} closes it")
            continue
        record_review(
            con,
            cyc,
            cfg.policy,
            exception_id=eid,
            disposition=ADJUSTED,
            reviewer=n.name,
            role=n.role,
            reason=n.explanation,
            submission_id=out.submission_id,
            change_ids=[x.change.change_id for x in ns],
        )


def import_workbook(cfg: Config, path: Path, track: str = "A") -> Any:
    """Record one submitted workbook and write the next revision. Returns the `StateChange`."""
    from mfa.planning_outputs.cycle import change_state

    data, wb = open_bytes(path)
    out = change_state(cfg, track, lambda con: apply_workbook(con, cfg, data, wb, path.name))
    log.info("workbook_imported", submission=out.result.submission_id, decisions=out.result.decisions,
             new=out.result.new_adjustments, reviews=out.result.reviews)  # fmt: skip
    return out
