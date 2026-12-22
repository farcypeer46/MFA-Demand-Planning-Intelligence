"""The planner workbook (P4-11/12/18, ADR-037).

`build_workbook` draws the whole workbook from the planning database. The import (`approvals.py`) calls the same
function again and compares the returned file with it cell by cell, so a changed protected value is always found,
whatever happened to Excel's own protection.

Layout of every table sheet: row 1 title, row 2 what it is for, row 3 status, row 4 headers, data from row 5.
Yellow cells are the only cells a planner fills in.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field
from typing import Any

import duckdb
import pandas as pd
from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Protection, Side
from openpyxl.utils import get_column_letter
from openpyxl.workbook.protection import WorkbookProtection
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.worksheet import Worksheet

from mfa.config import Config, load_config
from mfa.planning_outputs import plan_views as pv
from mfa.planning_outputs import sop_onepager as sop
from mfa.planning_outputs.feasibility import limitations
from mfa.planning_outputs.finance import EXPOSURE_NOTE, PRICE_BASIS, VALUE_LABEL
from mfa.planning_outputs.reviews import ADJUSTED, CHOICES

WORKBOOK_SCHEMA = "planner-workbook-3"
HEADER_ROW = 4
FIRST = HEADER_ROW + 1
START, OVERVIEW, INBOX, INVEST, APPROVE, GROUPS, NEW, DETAIL, MONEY, HISTORY, SUMMARY, DEFS = (
    "Start Here",
    "Planning Overview",
    "Exception Inbox",
    "Investigations",
    "Approvals",
    "Approval Groups",
    "New Adjustments",
    "Forecast Detail",
    "Financial Exposure",
    "Decision History",
    "Management Summary",
    "Definitions",
)
META, LISTS = "_meta", "_lists"
SHEETS = [
    START,
    OVERVIEW,
    INBOX,
    INVEST,
    APPROVE,
    GROUPS,
    NEW,
    DETAIL,
    MONEY,
    HISTORY,
    SUMMARY,
    DEFS,
    META,
    LISTS,
]
NAME_CELL, ROLE_CELL = "B12", "B13"

FONT = "Calibri"
INK, MUTED, LINE = "1F2A37", "5B6776", "D5DBE3"
HEAD_FILL = PatternFill("solid", start_color="E8EDF3")
INPUT_FILL = PatternFill("solid", start_color="FFF8DC")
OPEN_FILL = PatternFill("solid", start_color="FFE8CC")
GOOD_FILL = PatternFill("solid", start_color="DDF0E0")
BAD_FILL = PatternFill("solid", start_color="F8D7D3")
THIN = Side(style="thin", color=LINE)
BOTTOM = Border(bottom=THIN)
UNITS, USD, PCT, DATE = "#,##0.0", "$#,##0", "0.0%", "dd mmm yyyy"
WRAP = 34  # columns at least this wide wrap their text


FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def set_text_safe(cell: Any, value: Any) -> None:
    """Write a value; a string Excel could read as a formula (leading = + - @) is stored as plain text with the quote
    prefix, so email, planner or model text never runs as a formula."""
    cell.value = value
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        cell.data_type = "s"
        cell.quotePrefix = True


def records(df: pd.DataFrame) -> list[dict[str, Any]]:
    return [{str(k): v for k, v in r.items()} for r in df.to_dict("records")]


@dataclass(frozen=True)
class Col:
    key: str
    header: str
    width: float
    fmt: str | None = None
    input: bool = False


@dataclass
class TableSpec:
    title: str
    purpose: str
    cols: list[Col]
    rows: list[dict[str, Any]]
    freeze: str
    open_rows: set[int] = field(default_factory=set)  # row positions whose input cells are editable
    row_height: float | None = None


APPROVAL_COLS = [
    Col("item_id", "Product", 18),
    Col("state_id", "Region", 8),
    Col("week_start", "Week starting", 13, DATE),
    Col("before", "Current plan (units)", 12, UNITS),
    Col("proposed", "Proposed (units)", 12, UNITS),
    Col("change_pct", "Change %", 10, PCT),
    Col("change_usd", "Change ($)", 11, USD),
    Col("level", "Who decides", 18),
    Col("status_text", "Status", 22),
    Col("decision", "DECISION", 12, input=True),
    Col("new_value", "New value (Edit only)", 12, UNITS, input=True),
    Col("reason_code", "Reason code", 17, input=True),
    Col("explanation", "Explanation", 34, input=True),
    Col("name", "Name (if not you)", 16, input=True),
    Col("role", "Role (if not yours)", 17, input=True),
    Col("check", "Check", 19),
    Col("why_change", "Why this change", 46),
    Col("range", "Likely range (units)", 14),
    Col("evidence", "Evidence", 34),
    Col("policy_reasons", "Policy reason", 34),
    Col("group_id", "Approval group", 15),
    Col("exception_id", "Exception", 27),
    Col("change_id", "Change ID", 32),
]
GROUP_COLS = [
    Col("group_title", "Business event", 30),
    Col("proposals", "Changes", 9, "0"),
    Col("open", "Still open", 9, "0"),
    Col("absolute_usd", "Total size ($)", 12, USD),
    Col("net_usd", "Net effect ($)", 12, USD),
    Col("level", "Highest approval needed", 17),
    Col("decision", "DECISION for all open changes", 16, input=True),
    Col("reason_code", "Reason code", 17, input=True),
    Col("explanation", "Explanation", 34, input=True),
    Col("name", "Name (if not you)", 16, input=True),
    Col("role", "Role (if not yours)", 17, input=True),
    Col("business_reason", "Business reason", 36),
    Col("products", "Products", 36),
    Col("first_week", "First week", 13, DATE),
    Col("last_week", "Last week", 13, DATE),
    Col("net_units", "Net units", 11, UNITS),
    Col("unpriced", "Changes without a price", 12, "0"),
    Col("evidence", "Evidence", 34),
    Col("change_ids", "Change IDs", 46),
    Col("group_id", "Approval group", 15),
]
NEW_COLS = [
    Col("item_id", "Product", 20, input=True),
    Col("state_id", "Region", 9, input=True),
    Col("week_start", "Week starting", 14, DATE, input=True),
    Col("new_value", "New forecast (units)", 14, UNITS, input=True),
    Col("reason_code", "Reason code", 18, input=True),
    Col("explanation", "Explanation (required)", 46, input=True),
    Col("name", "Name (if not you)", 18, input=True),
    Col("role", "Role (if not yours)", 18, input=True),
]
KEYED = {APPROVE: ("change_id", APPROVAL_COLS), GROUPS: ("group_id", GROUP_COLS)}


def clean(v: Any) -> Any:
    """Database value -> what Excel stores (missing -> empty, ISO week -> date)."""
    if v is None or v is pd.NA or v is pd.NaT:
        return None
    if isinstance(v, float):
        return None if math.isnan(v) else v
    if hasattr(v, "item"):
        return clean(v.item())
    return v


def as_date(v: Any) -> Any:
    v = clean(v)
    return dt.datetime.fromisoformat(v[:10]) if isinstance(v, str) else v


def _bullets(lines: list[dict[str, Any]]) -> str:
    return "\n".join(f"- {x['statement']}" for x in lines) or "None recorded"


# ---------------------------------------------------------------------------------------------------------- tables
def _level(tier: Any) -> str:
    """Who decides: empty tier = held by the locked-week rule, 0 = applied to the draft automatically."""
    return "Held" if pd.isna(tier) else pv.LEVEL_TEXT.get(int(tier), "Automatic")


def approvals_spec(con: duckdb.DuckDBPyConnection, cyc: dict[str, Any]) -> TableSpec:
    p = pv.proposals_view(con, cyc["run_id"])
    rows, open_rows = [], set()
    for r in records(p):
        r["level"] = _level(r["tier"])
        r["week_start"] = as_date(r["week_start"])
        r["range"] = f"{r['p10']:,.1f} to {r['p90']:,.1f}"
        r["evidence"] = r["evidence"] or r["source_text"]
        rows.append(r)
    waiting = pv.STATUS_TEXT["awaiting_planner"], pv.STATUS_TEXT["awaiting_manager"]
    rows.sort(key=lambda r: r["status_text"] not in waiting)  # stable: open rows first, largest first
    if cyc["plan_state"] == "DRAFT":
        open_rows = {i for i, r in enumerate(rows) if r["status_text"] in waiting}
    return TableSpec(
        "Approvals: decide each proposed change",
        "Fill the yellow cells. Reject and Edit need a reason code; manager items also need an explanation. "
        "Leave a row empty to decide it later.",
        APPROVAL_COLS,
        rows,
        "D5",
        open_rows,
        45,
    )


def groups_spec(con: duckdb.DuckDBPyConnection, cyc: dict[str, Any]) -> TableSpec:
    g = pv.groups_view(con, cyc["run_id"])
    rows = []
    for r in records(g):
        r["level"] = _level(r["highest_tier"])
        r["first_week"], r["last_week"] = as_date(r["first_week"]), as_date(r["last_week"])
        rows.append(r)
    live = cyc["plan_state"] == "DRAFT"
    return TableSpec(
        "Approval groups: decide one business event at once",
        "One decision here applies to every open change of the event; each change keeps its own record. "
        "Do not also decide the same change on the Approvals sheet.",
        GROUP_COLS,
        rows,
        "B5",
        {i for i, r in enumerate(rows) if live and r["open"] > 0},
        45,
    )


def new_spec(cfg: Config, cyc: dict[str, Any]) -> TableSpec:
    n = cfg.policy.approvals.max_new_adjustments
    return TableSpec(
        "New adjustments: change a forecast yourself",
        "One row per product, region and week. The new value replaces the draft plan for that week. Large changes go to "
        "the planning manager.",
        NEW_COLS,
        [{} for _ in range(n)],
        "D5",
        set(range(n)) if cyc["plan_state"] == "DRAFT" else set(),
    )


def inbox_spec(con: duckdb.DuckDBPyConnection, cyc: dict[str, Any]) -> TableSpec:
    wk, limit = cyc["context"]["exposure_weeks"], load_config().settings.cycle.range_miss_alert
    e = pv.exceptions_view(con, cyc["run_id"])
    rows = []
    for r in records(e):
        r["incident"] = (
            "New"
            if r["incident_status"] == "new"
            else f"{r['incident_status'].capitalize()}, {r['weeks_open']} wk"
        )
        if r["reference_price"] is None or pd.isna(r["reference_price"]):
            r["incident"] += "; no price"
        r["class_"] = f"{r['abc']}{r['xyz']}"
        r["tracking_signal"] = clean(r["tracking_signal"])
        if clean(r["reviewer"]):
            r["reviewed"] = (
                f"{r['reviewer']} ({r['reviewer_role']}), {str(r['reviewed_utc'])[:16].replace('T', ' ')} UTC: "
                f"{r['review_reason']}"
            )
        r["priority_reason"] = pv.priority_reason(r, wk)
        r["range_note"] = pv.range_note(r, limit)
        rows.append(r)
    pop = pv.population(con, cyc["run_id"])
    cols = [
        Col("priority_rank", "#", 5, "0"),
        Col("item_id", "Product", 18),
        Col("state_id", "Region", 8),
        Col("why_flagged", "Alert", 34),
        Col("observed_pattern", "What was observed", 36),
        Col("likely_reason", "Cause check (rule)", 22),
        Col("next_step", "Suggested next step", 46),
        Col("adjustment_status", "Forecast change", 30),
        Col("review_text", "Review status", 20),
        Col("review", "YOUR REVIEW", 20, input=True),
        Col("review_reason", "Review reason", 34, input=True),
        Col("name", "Name (if not you)", 16, input=True),
        Col("role", "Role (if not yours)", 17, input=True),
        Col("reviewed", "Last review", 40),
        Col("owner", "Next action by", 20),
        Col("last_actual", "Sales last week", 11, UNITS),
        Col("last_forecast", "Forecast last week", 11, UNITS),
        Col("upside_exposure_usd", f"Upside ($), {wk} wks", 12, USD),
        Col("downside_exposure_usd", f"Downside ($), {wk} wks", 12, USD),
        Col("range_note", "How reliable the range has been", 36),
        Col("priority_reason", "Why this rank", 42),
        Col("exception_class", "Kind of exception", 22),
        Col("recent_bias", "Bias, 13 weeks", 10, PCT),
        Col("stockout_days_8w", "Est. empty-shelf days", 12, "0"),
        Col("incident", "New or ongoing", 18),
        Col("investigation_status", "Investigation", 34),
        Col("related_group", "Related exceptions", 40),
        Col("earlier_human_changes", "Earlier planner changes", 11, "0"),
        Col("class_", "ABC-XYZ", 9),
        Col("exception_id", "Exception ID", 28),
    ]
    return TableSpec(
        "Exception inbox: where to look first",
        f"Showing {pop['surfaced_exceptions']} of {pop['eligible_exceptions']:,} flagged product-regions, largest "
        f"dollar uncertainty first; {pop['exceptions_pending_review']} still need a review. "
        f"{pop['deferred_exceptions']:,} more are stored but not shown. An alert is a screening flag, not a finding. "
        "A review never changes the forecast; a change goes under New Adjustments.",
        cols,
        rows,
        "D5",
        {i for i, r in enumerate(rows) if cyc["plan_state"] == "DRAFT" and r["review_status"] != ADJUSTED},
        45,
    )


def investigations_spec(con: duckdb.DuckDBPyConnection, cyc: dict[str, Any]) -> TableSpec:
    rows = []
    for r in pv.investigations_view(con, cyc["run_id"]):
        rows.append(
            {
                "product_id": r["product_id"],
                "location_id": r["location_id"],
                "week": as_date(r["period"].split("/")[0]),
                "display_status": r["display_status"],
                "recommendation": r["recommendation"],
                "supporting": _bullets(r["explanations"] or r["supporting_evidence"]),
                "contradictory": _bullets(r["contradictory_evidence"]),
                "facts": _bullets(r["facts"]),
                "missing": "\n".join(f"- {x}" for x in r["missing_information"]) or "None listed",
                "alternatives": _bullets(r["alternatives"]),
                "owner": r["responsible_function"],
                "approval": "Yes" if r["approval_required"] else "No",
                "human_decision": "; ".join(x for x in (r["review_text"], r["human_decision"]) if x),
                "limits": "\n".join(f"- {x}" for x in r.get("evidence_limitations", []))
                or "None beyond the missing list",
                "refs": f"{r['evidence_references']} checked",
                "exception_id": r["exception_id"],
                "investigation_id": r["investigation_id"],
            }
        )
    cols = [
        Col("product_id", "Product", 18),
        Col("location_id", "Region", 8),
        Col("week", "Week investigated", 13, DATE),
        Col("recommendation", "Suggested next step", 28),
        Col("supporting", "Evidence for", 52),
        Col("contradictory", "Evidence against", 52),
        Col("facts", "Observed facts", 48),
        Col("limits", "Limits of this evidence", 44),
        Col("missing", "What we do not know", 34),
        Col("alternatives", "Other options", 40),
        Col("display_status", "How it was produced", 34),
        Col("owner", "Owner", 20),
        Col("approval", "Needs approval", 10),
        Col("human_decision", "Planner review and decisions", 26),
        Col("refs", "Evidence records", 12),
        Col("exception_id", "Exception ID", 28),
        Col("investigation_id", "Investigation ID", 34),
    ]
    n = pv.population(con, cyc["run_id"])["surfaced_exceptions"]
    found = f"{len(rows)} of {n} surfaced exceptions had a recent week unusual enough to investigate."
    if note := pv.investigation_limit_note(con, cyc["run_id"]):
        found += " " + note
    if not rows:  # say why there is none: not run, not available, or nothing unusual
        why = pv.exceptions_view(con, cyc["run_id"])["investigation_status"].dropna().unique().tolist()
        found = f"No investigations for the {n} surfaced exceptions. {'; '.join(map(str, why[:2]))}."
    return TableSpec(
        "Investigations: evidence for and against",
        f"{found} Advice only: an investigation never proposes or changes a forecast. No AI output exists for this data; "
        "all rows come from fixed rules.",
        cols,
        rows,
        "D5",
        row_height=180,
    )


def detail_spec(con: duckdb.DuckDBPyConnection, cyc: dict[str, Any]) -> TableSpec:
    c = pv.plan_cells(con, cyc["run_id"])
    key = ["item_id", "state_id"]
    wide = c.pivot(index=key, columns="week_start", values="draft")
    weeks = list(wide.columns)
    g = c.groupby(key)
    tot = g.agg(statistical=("statistical", "sum"), draft=("draft", "sum"), human=("human_approved", "sum"))
    tot["published"] = g["published"].sum(min_count=1)
    tot["price"] = g["reference_price"].first()
    tot["changed"] = g["last_change_id"].count()
    tot["value"] = tot["draft"] * tot["price"]
    first = c[c["h"] == 1].set_index(key)[["p10", "p90"]]
    rows = []
    for k, r in tot.join(wide).join(first).iterrows():
        assert isinstance(k, tuple)
        rows.append({"item_id": k[0], "state_id": k[1], **{str(a): b for a, b in r.items()}})
    cols = [
        Col("item_id", "Product", 18),
        Col("state_id", "Region", 8),
        *[Col(w, f"Draft {dt.date.fromisoformat(w):%d %b %y}", 10, UNITS) for w in weeks],
        Col("draft", "Draft plan, total", 11, UNITS),
        Col("statistical", "Statistical forecast, total", 12, UNITS),
        Col("human", "Human-approved, total", 12, UNITS),
        Col("published", "Published, total", 11, UNITS),
        Col("changed", "Weeks changed", 9, "0"),
        Col("price", "Reference price", 10, "$#,##0.00"),
        Col("value", "Draft value ($)", 12, USD),
        Col("p10", "Range low, first week", 11, UNITS),
        Col("p90", "Range high, first week", 11, UNITS),
    ]
    return TableSpec(
        "Forecast detail: the plan by product, region and week",
        "Units. Weekly columns show the draft plan. Statistical = the untouched model forecast. Every week's range and "
        "all four versions are in the planning export (CSV) next to this file.",
        cols,
        rows,
        "C5",
    )


def history_spec(con: duckdb.DuckDBPyConnection) -> TableSpec:
    d = pv.decisions_view(con)
    rows = []
    for r in records(d.sort_values("decided_utc", ascending=False, kind="stable")):
        r["when"] = str(r["decided_utc"])[:16].replace("T", " ")
        r["week_start"] = as_date(r["week_start"])
        rows.append(r)
    cols = [
        Col("when", "Decided (UTC)", 17),
        Col("item_id", "Product", 18),
        Col("state_id", "Region", 8),
        Col("week_start", "Week starting", 13, DATE),
        Col("decision", "Decision", 11),
        Col("before", "Before", 10, UNITS),
        Col("proposed", "Proposed", 10, UNITS),
        Col("after", "After", 10, UNITS),
        Col("approver", "Name (self-declared)", 20),
        Col("approver_role", "Role", 18),
        Col("reason_code", "Reason code", 17),
        Col("explanation", "Explanation", 44),
        Col("cycle", "Cycle", 10),
        Col("policy_version", "Policy version", 16),
        Col("change_id", "Change ID", 32),
        Col("audit_id", "Audit ID", 18),
    ]
    return TableSpec(
        "Decision history: every human decision, newest first",
        "Names are typed in by the person and are not verified by a login.",
        cols,
        rows,
        "C5",
    )


# --------------------------------------------------------------------------------------------------------- drawing
def _font(**k: Any) -> Font:
    return Font(name=FONT, size=k.pop("size", 10), color=k.pop("color", INK), **k)


def _title(ws: Worksheet, title: str, purpose: str, status: str) -> None:
    ws["A1"].value, ws["A1"].font = title, _font(size=15, bold=True)
    ws["A2"].value, ws["A2"].font = purpose, _font(color=MUTED)
    ws["A3"].value, ws["A3"].font = status, _font(color=MUTED, bold=True)
    ws.row_dimensions[1].height = 24


def _protect(ws: Worksheet) -> None:
    ws.protection.sheet = True
    ws.protection.autoFilter = False  # False = allowed while protected
    ws.protection.formatColumns = False
    ws.protection.formatRows = False
    ws.sheet_view.showGridLines = False


def _list(ws: Worksheet, formula: str, cells: str, title: str, msg: str) -> None:
    dv = DataValidation(type="list", formula1=formula, allow_blank=True, showErrorMessage=True)
    dv.errorTitle, dv.error = title, msg
    ws.add_data_validation(dv)
    dv.add(cells)


def _draw(ws: Worksheet, t: TableSpec, status: str) -> None:
    _title(ws, t.title, t.purpose, status)
    for j, c in enumerate(t.cols, 1):
        h = ws.cell(HEADER_ROW, j, c.header)
        h.font, h.fill, h.border = _font(bold=True), INPUT_FILL if c.input else HEAD_FILL, BOTTOM
        h.alignment = Alignment(
            wrap_text=True, vertical="center", horizontal="right" if c.fmt else None, indent=0 if c.fmt else 1
        )
        ws.column_dimensions[get_column_letter(j)].width = c.width
    ws.row_dimensions[HEADER_ROW].height = 32
    body, wrap = _font(), Alignment(wrap_text=True, vertical="top", indent=1)
    top, plain = Alignment(vertical="top"), Alignment(vertical="top", indent=1)
    unlocked = Protection(locked=False)
    for i, r in enumerate(t.rows):
        row = FIRST + i
        for j, c in enumerate(t.cols, 1):
            cell = ws.cell(row, j)
            cell.font, cell.border = body, BOTTOM
            cell.alignment = wrap if c.width >= WRAP or c.header == "Status" else top if c.fmt else plain
            if c.fmt:
                cell.number_format = c.fmt
            if c.input:
                if i in t.open_rows:
                    cell.protection, cell.fill = unlocked, INPUT_FILL
            else:
                set_text_safe(cell, clean(r.get(c.key)))
        if t.row_height:
            ws.row_dimensions[row].height = t.row_height
    if not t.rows:
        ws.cell(FIRST, 1, "Nothing to show in this cycle.").font = _font(italic=True, color=MUTED)
    last = max(HEADER_ROW + len(t.rows), HEADER_ROW)
    ws.auto_filter.ref = f"A{HEADER_ROW}:{get_column_letter(len(t.cols))}{last}"
    ws.freeze_panes = t.freeze
    ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "landscape", 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"{HEADER_ROW}:{HEADER_ROW}"
    _protect(ws)


def _letter(cols: list[Col], key: str) -> str:
    return str(get_column_letter([c.key for c in cols].index(key) + 1))


def _inputs(ws: Worksheet, t: TableSpec, cfg: Config, decisions: list[str]) -> None:
    """Dropdowns, number rules and the live completeness check of a decision sheet."""
    a = cfg.policy.approvals
    keys = [c.key for c in t.cols]
    last = HEADER_ROW + max(len(t.rows), 1)

    def rng(k: str) -> str:
        return f"{_letter(t.cols, k)}{FIRST}:{_letter(t.cols, k)}{last}"

    if "decision" in keys:
        _list(ws, f'"{",".join(decisions)}"', rng("decision"), "Decision", "Choose a decision from the list.")
    if "review" in keys:
        _list(ws, f'"{",".join(CHOICES)}"', rng("review"), "Review", "Choose a review from the list.")
    if "reason_code" in keys:
        _list(
            ws,
            f'"{",".join(a.reason_codes)}"',
            rng("reason_code"),
            "Reason code",
            "Choose a reason from the list.",
        )
    _list(ws, f'"{a.planner_role},{a.manager_role}"', rng("role"), "Role", "Choose a role from the list.")
    if "new_value" in keys:
        dv = DataValidation(type="decimal", operator="greaterThanOrEqual", formula1="0", allow_blank=True)
        dv.showErrorMessage, dv.errorTitle, dv.error = True, "Units", "Enter a number of 0 or more."
        ws.add_data_validation(dv)
        dv.add(rng("new_value"))


def _approval_checks(ws: Worksheet, t: TableSpec, cfg: Config) -> None:
    L = {
        k: _letter(t.cols, k)
        for k in ("decision", "new_value", "reason_code", "explanation", "check", "level")
    }
    n, mgr = cfg.policy.approvals.justification_min_chars, pv.LEVEL_TEXT[2]
    for i in range(len(t.rows)):
        r = FIRST + i
        c = ws[f"{L['check']}{r}"]
        if i not in t.open_rows:
            c.value = "Closed"
            continue
        d, v, rc, ex, lv = (
            f"{L[k]}{r}" for k in ("decision", "new_value", "reason_code", "explanation", "level")
        )
        c.value = (
            f'=IF({d}="",IF(COUNTA({v}:{ex})>0,"Decision missing","To decide"),'
            f'IF(AND(OR({d}="Reject",{d}="Edit"),{rc}=""),"Reason code missing",'
            f'IF(AND({d}="Edit",{v}=""),"New value missing",IF(AND({d}<>"Edit",{v}<>""),"Value only with Edit",'
            f'IF(AND({lv}="{mgr}",{d}<>"Reject",LEN({ex})<{n}),"Explanation missing","Ready")))))'
        )
    if t.rows:
        area = f"{L['check']}{FIRST}:{L['check']}{HEADER_ROW + len(t.rows)}"
        top = f"{L['check']}{FIRST}"
        ws.conditional_formatting.add(area, FormulaRule(formula=[f'{top}="Ready"'], fill=GOOD_FILL))
        ws.conditional_formatting.add(
            area, FormulaRule(formula=[f'ISNUMBER(SEARCH("missing",{top}))'], fill=BAD_FILL)
        )
        ws.conditional_formatting.add(area, FormulaRule(formula=[f'{top}="To decide"'], fill=OPEN_FILL))


def _block(ws: Worksheet, row: int, heading: str, pairs: list[tuple[str, Any, str | None]]) -> int:
    ws.cell(row, 1, heading).font = _font(bold=True, size=12)
    for k, v, fmt in pairs:
        row += 1
        a, b = ws.cell(row, 1, k), ws.cell(row, 2)
        set_text_safe(b, "not available" if clean(v) is None else clean(v))
        a.font, b.font, a.border, b.border = _font(), _font(bold=True), BOTTOM, BOTTOM
        a.alignment, b.alignment = Alignment(wrap_text=True, vertical="top"), Alignment(horizontal="right")
        if fmt:
            b.number_format = fmt
    return row + 2


def _start(ws: Worksheet, con: duckdb.DuckDBPyConnection, cfg: Config, cyc: dict[str, Any]) -> None:
    pop = pv.population(con, cyc["run_id"])
    who, what = sop.next_action(cyc, pop)
    ident = dict(sop.identity(con, cyc))
    ws["A1"].value, ws["A1"].font = f"Demand plan {cyc['cycle']}: planner workbook", _font(size=18, bold=True)
    ws["A2"].value, ws["A2"].font = ident["Plan status"], _font(size=12, bold=True)
    ws["A3"].value, ws["A3"].font = ident["Information track"], _font(color=MUTED)
    ws["A5"].value, ws["A5"].font = "What to do now", _font(size=12, bold=True)
    ws["A6"].value, ws["A6"].font = f"{who}: {what}", _font(size=11)
    ws["A7"].value = (
        f"{pop['outstanding_decisions']} change(s) wait for a decision; {pop['surfaced_exceptions']} exceptions are on "
        f"the review list, {pop['exceptions_pending_review']} not reviewed yet."
    )
    ws["A7"].font = _font()
    ws["A9"].value, ws["A9"].font = "Who is filling in this workbook?", _font(size=12, bold=True)
    ws[
        "A10"
    ].value = (
        "Used for every row where the name and role are left empty. Typed names are not verified by a login."
    )
    ws["A10"].font = _font(color=MUTED)
    ws["A12"].value, ws["A13"].value = "Your name", "Your role"
    for a in (NAME_CELL, ROLE_CELL):
        ws[a].fill, ws[a].border, ws[a].font = INPUT_FILL, Border(THIN, THIN, THIN, THIN), _font(bold=True)
        if cyc["plan_state"] == "DRAFT":
            ws[a].protection = Protection(locked=False)
    ap = cfg.policy.approvals
    _list(ws, f'"{ap.planner_role},{ap.manager_role}"', ROLE_CELL, "Role", "Choose a role from the list.")
    ws["A15"].value, ws["A15"].font = "Steps", _font(size=12, bold=True)
    steps = [
        (OVERVIEW, "See the state of the plan in one minute"),
        (INBOX, "Review the products that need attention first, and record what you concluded"),
        (INVEST, "Read the evidence for and against"),
        (APPROVE, "Decide the proposed changes, one by one"),
        (GROUPS, "Or decide all changes of one business event together"),
        (NEW, "Enter a change of your own"),
        (DETAIL, "Look up any product, region and week"),
        (MONEY, "Uncertainty and budget gap in dollars"),
        (HISTORY, "See who decided what"),
        (SUMMARY, "The one-page summary for the S&OP meeting"),
        (DEFS, "What each term means"),
    ]
    for i, (sheet, text) in enumerate(steps):
        c = ws.cell(16 + i, 1, sheet)
        c.hyperlink = f"#'{sheet}'!A1"
        c.font = _font(color="1F5FA8", underline="single")
        ws.cell(16 + i, 2, text).font = _font()
    r = 16 + len(steps) + 1
    ws.cell(r, 1, "Submit your decisions").font = _font(size=12, bold=True)
    for i, text in enumerate(
        [
            "1. Save and close this workbook.",
            "2. Double-click 'Planner Menu' in the project's launchers folder and choose 'Submit a workbook'.",
            "3. If something is incomplete, nothing is recorded and you get a list of the rows to fix.",
            "4. After a successful submission, continue in the new workbook the menu shows. This copy becomes out of date.",
        ],
        1,
    ):
        ws.cell(r + i, 1, text).font = _font()
    r += 6
    ws.cell(r, 1, "About this workbook").font = _font(size=12, bold=True)
    for i, (k, v) in enumerate(sop.identity(con, cyc), 1):
        ws.cell(r + i, 1, k).font = _font(color=MUTED)
        ws.cell(r + i, 2, v).font = _font()
    for col, width in (("A", 26), ("B", 40), ("C", 30), ("D", 30)):
        ws.column_dimensions[col].width = width
    _protect(ws)


def _overview(ws: Worksheet, con: duckdb.DuckDBPyConnection, cyc: dict[str, Any], status: str) -> None:
    pop, fin, m = pv.population(con, cyc["run_id"]), pv.financial_summary(con, cyc), cyc["context"]["metrics"]
    _title(ws, "Planning overview", "The state of this cycle. Counts say exactly what they count.", status)
    n, ch = fin["exposure_weeks"], m["champion"]
    r = _block(
        ws,
        5,
        "Plan",
        [
            ("Draft plan, all forecast weeks (units)", fin["plan_units"], "#,##0"),
            ("Statistical forecast (units)", fin["statistical_units"], "#,##0"),
            (f"Draft plan ({VALUE_LABEL.lower()})", fin["plan_value_usd"], USD),
            ("Net effect of changes in the draft", fin["applied_net_usd"], USD),
        ],
    )
    r = _block(
        ws,
        r,
        "Exceptions",
        [
            ("Forecast cells (product x region x week)", pop["forecast_cells"], "#,##0"),
            ("Flagged product-regions", pop["eligible_exceptions"], "#,##0"),
            ("On the review list", pop["surfaced_exceptions"], "#,##0"),
            ("Stored but not shown", pop["deferred_exceptions"], "#,##0"),
            ("Groups of related exceptions on the list", pop["investigation_groups"], "#,##0"),
            ("Exceptions with an investigation", pop["investigated_exceptions"], "#,##0"),
            ("Suspected data errors below the review list", pop["suspected_data_errors_not_listed"], "#,##0"),
        ],
    )
    r = _block(
        ws,
        r,
        "Reviews of the review list (separate from approvals)",
        [
            ("Pending review", pop["exceptions_pending_review"], "0"),
            ("Reviewed, no change", pop["exceptions_reviewed_no_change"], "0"),
            ("Adjustment proposed", pop["exceptions_adjustment_proposed"], "0"),
            ("Waiting for information", pop["exceptions_information_requested"], "0"),
            ("Escalated to the manager", pop["exceptions_escalated"], "0"),
        ],
    )
    r = _block(
        ws,
        r,
        "Decisions",
        [
            ("Changes proposed", pop["proposals"], "0"),
            ("Applied to the draft automatically", pop["automatic_draft_changes"], "0"),
            ("Held (small change in a locked week)", pop["held"], "0"),
            ("Sent to the planning manager", pop["manager_escalations"], "0"),
            ("Waiting for the planner", pop["awaiting_planner"], "0"),
            ("Waiting for the planning manager", pop["awaiting_manager"], "0"),
            ("Decided by people", pop["human_decisions"], "0"),
        ],
    )
    r = _block(
        ws,
        r,
        "Forecast performance (development backtest, not unseen weeks)",
        [
            ("WAPE, selected forecast", ch["wape"], PCT),
            ("Bias (+ = forecast too high)", ch["bias"], "+0.00%;-0.00%;0.00%"),
            ("Sales inside the P10-P90 range (target 80%)", ch.get("coverage"), PCT),
            *[
                (f"WAPE, {sop.MODEL_NAME[k][0].lower()}{sop.MODEL_NAME[k][1:]}", m[k]["wape"], PCT)
                for k in ("snaive", "planner_proxy_i0")
                if k in m
            ],
        ],
    )
    old = pv.earlier_decisions_value(con, cyc)
    r = _block(
        ws,
        r,
        "Dollars of uncertainty",
        [
            (f"Upside, review list, {n} weeks", fin["surfaced_upside_usd"], USD),
            (f"Downside, review list, {n} weeks", fin["surfaced_downside_usd"], USD),
            ("Review-list items without a price", fin["surfaced_without_price"], "0"),
        ],
    )
    _block(
        ws,
        r,
        "Earlier human changes, now that sales are known",
        [
            ("Changes made in earlier cycles", old["earlier_changes"], "0"),
            ("Of those, weeks with known sales", old["observed"], "0"),
            ("Total miss before the change (units)", old["error_before_units"], UNITS),
            ("Total miss after the change (units)", old["error_after_units"], UNITS),
        ],
    )
    if limits := limitations(cyc["context"].get("rule_checks", [])):
        r = ws.max_row + 2
        ws.cell(r, 1, "Rules this data cannot satisfy").font = _font(bold=True, size=12)
        for i, text in enumerate(limits, 1):
            ws.merge_cells(start_row=r + i, start_column=1, end_row=r + i, end_column=2)
            c = ws.cell(r + i, 1, text)
            c.font, c.alignment = _font(), Alignment(wrap_text=True, vertical="top")
            ws.row_dimensions[r + i].height = 44
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 58, 20
    ws.freeze_panes = "A5"
    _protect(ws)


def _money(ws: Worksheet, con: duckdb.DuckDBPyConnection, cyc: dict[str, Any], status: str) -> None:
    fin = pv.financial_summary(con, cyc)
    n, b = fin["exposure_weeks"], fin["budget"]
    _title(ws, "Financial exposure", f"{VALUE_LABEL}. Uncertainty, not losses.", status)
    seg = pv.exposure_by_segment(con, cyc["run_id"], n)
    heads = [
        "Category",
        "Region",
        "Products",
        f"Plan value, {n} wks",
        "Upside",
        "Downside",
        "Cells without price",
    ]
    ws.cell(5, 1, f"Whole plan, next {n} weeks").font = _font(bold=True, size=12)
    for j, h in enumerate(heads, 1):
        c = ws.cell(6, j, h)
        c.font, c.fill, c.border, c.alignment = _font(bold=True), HEAD_FILL, BOTTOM, Alignment(wrap_text=True)
    r = 7
    for rec in seg.itertuples(index=False):
        for j, v in enumerate(rec, 1):
            c = ws.cell(r, j, clean(v))
            c.font, c.border = _font(), BOTTOM
            c.number_format = "#,##0" if j in (3, 7) else USD if j > 3 else "General"
        r += 1
    totals = [fin["all_upside_usd"], fin["all_downside_usd"]]
    ws.cell(r, 1, "Total").font = _font(bold=True)
    for j, v in ((4, float(seg["plan_value_usd"].sum())), (5, totals[0]), (6, totals[1])):
        c = ws.cell(r, j, v)
        c.font, c.number_format = _font(bold=True), USD
    r = _block(
        ws,
        r + 2,
        "Review list only",
        [
            ("Upside", fin["surfaced_upside_usd"], USD),
            ("Downside", fin["surfaced_downside_usd"], USD),
            ("Exceptions without a price (not in the dollars)", fin["surfaced_without_price"], "0"),
        ],
    )
    r = _block(
        ws,
        r,
        "Quarter plan versus the budget proxy",
        [
            ("Plan: sales to date + draft", b["plan_usd"], USD),
            ("Budget proxy (computed, not approved by Finance)", b["budget_usd"], USD),
            ("Net gap", b["signed_gap_usd"], USD),
            ("Products above budget, total", b["gross_over_usd"], USD),
            ("Products below budget, total", b["gross_under_usd"], USD),
            ("Absolute gap", b["absolute_gap_usd"], USD),
            (
                "Cells without a budget / without a price",
                f"{b['cells_without_budget']} / {b['cells_without_price']}",
                None,
            ),
        ],
    )
    ws.cell(r, 1, "How to read this").font = _font(bold=True, size=12)
    for i, text in enumerate((EXPOSURE_NOTE, PRICE_BASIS, "Upside = max(P90 - draft plan, 0) x price. Downside = "
                              "max(draft plan - P10, 0) x price."), 1):  # fmt: skip
        ws.merge_cells(start_row=r + i, start_column=1, end_row=r + i, end_column=7)
        c = ws.cell(r + i, 1, text)
        c.font, c.alignment = _font(), Alignment(wrap_text=True, vertical="top")
        ws.row_dimensions[r + i].height = 44
    for col, w in zip("ABCDEFG", (46, 16, 10, 16, 14, 14, 14), strict=True):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A5"
    _protect(ws)


def _summary(
    ws: Worksheet, con: duckdb.DuckDBPyConnection, cfg: Config, cyc: dict[str, Any], status: str
) -> None:
    _title(
        ws,
        f"Management summary, {cyc['cycle']}",
        "Same content as the one-page PDF next to this file.",
        status,
    )
    r = 5
    secs = sop.sections(con, cfg, cyc)

    def block(title: str, body: list[str]) -> None:
        nonlocal r
        ws.cell(r, 1, title).font = _font(bold=True, size=12)
        for x in body:
            r += 1
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
            c = ws.cell(r, 1)
            set_text_safe(c, x)
            c.font, c.alignment = _font(), Alignment(wrap_text=True, vertical="top")
            ws.row_dimensions[r].height = 14 * math.ceil(len(x) / 125) + 2
        r += 2

    block(*secs[0])
    ws.cell(r, 1, "Exceptions needing attention").font = _font(bold=True, size=12)
    head, rows = sop.top_exceptions(con, cyc)
    for k, line in enumerate([head, *rows]):
        r += 1
        for j, v in enumerate(line, 1):
            c = ws.cell(r, j, v)
            c.font, c.border = _font(bold=k == 0), BOTTOM
            c.alignment = Alignment(wrap_text=True, vertical="top")
            if k == 0:
                c.fill = HEAD_FILL
        ws.row_dimensions[r].height = 16 if k == 0 else 30
    r += 2
    for s in secs[1:]:
        block(*s)
    for col, w in zip("ABCDEF", (20, 9, 44, 14, 14, 24), strict=True):
        ws.column_dimensions[col].width = w
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    _protect(ws)


def definitions(cfg: Config) -> list[tuple[str, str]]:
    t, a = cfg.policy.tiers, cfg.policy.approvals
    return [
        (
            "Statistical forecast",
            "The model's forecast. It is never edited, so every change can be compared with it.",
        ),
        ("Draft plan", "The statistical forecast plus every change applied so far. Not final."),
        ("Human-approved plan", "The statistical forecast plus only the changes a person approved."),
        (
            "Published plan",
            "A frozen copy of the draft, released by a named person. Only this goes to supply planning.",
        ),
        ("P10-P90 range", "Sales should land inside this range about 8 weeks out of 10."),
        ("WAPE", "Total size of the misses divided by total sales. Lower is better. Accuracy = 1 - WAPE."),
        ("Bias", "Total (forecast - sales) divided by total sales. Positive = forecast too high."),
        ("Upside", "How much more could sell than planned: max(P90 - draft plan, 0) x price."),
        ("Downside", "How much less could sell than planned: max(draft plan - P10, 0) x price."),
        ("Price", PRICE_BASIS + "."),
        (
            "Budget proxy",
            "Last year's sales x growth, computed at the start of the year. Not a finance-approved budget.",
        ),
        (
            "Automatic change",
            f"Up to {t.tier0_max_pct:.0%} and ${t.tier0_max_usd:,.0f}, or under ${t.tier0_materiality_floor_usd:,.0f}. "
            "It changes the draft only, never the published plan.",
        ),
        ("Planner decision", f"Changes up to {t.tier1_max_pct:.0%} and ${t.tier1_max_usd:,.0f}."),
        (
            "Manager decision",
            f"Above {t.tier1_max_pct:.0%} or ${t.tier1_max_usd:,.0f}, inside the locked {t.frozen_horizon_weeks} weeks, "
            f"more than {t.tier2_max_skus} products in one event, or conflicting information worth "
            f"${t.conflict_escalate_above_usd:,.0f} or more.",
        ),
        (
            "Held change",
            f"A change under ${t.frozen_hold_below_usd:,.0f} in a locked week. Recorded, not applied.",
        ),
        ("Reason codes", ", ".join(a.reason_codes)),
        (
            "Alert",
            "A statistical screening flag. Most products trip one. A one-way miss appears about as often by chance, and in "
            "the development weeks the next miss went the same way only about half the time. It says where to look, not "
            "what to change.",
        ),
        (
            "Cause check",
            "Fixed rules look for one known reason in the last 8 weeks. 'No cause found' does not mean nothing is wrong.",
        ),
        (
            "Review status",
            "What a person concluded about an exception. It never approves or changes a forecast. An exception with an "
            "adjustment counts as reviewed; if the adjustment is undone it is pending again.",
        ),
        (
            "Kind of exception",
            "1 signal only (small dollars), 2 material without a known cause, 3 material with a specific check, 4 a change "
            f"waits for approval. Material = the ranked weeks are worth ${t.tier0_max_usd:,.0f} or more (assumption).",
        ),
        (
            "Investigation",
            "Evidence for and against, collected by fixed rules. It never proposes a change.",
        ),
        (
            "New / continuing / reopened",
            "Whether the same product-region problem was already open in earlier cycles.",
        ),
        (
            "Track A / Track B",
            "A: only what was known at the time. B: a scenario with SYNTHETIC advance promotion data.",
        ),
        ("SIMULATED", "Computed with assumed costs and lead times. For comparing forecasts, not real stock."),
    ]


def build_workbook(con: duckdb.DuckDBPyConnection, cfg: Config, cyc: dict[str, Any]) -> Workbook:
    status = (
        f"{pv.published_status(con, cyc)}  |  Cycle {cyc['cycle']}, revision {int(cyc['revision'])}  |  "
        + ("Track A" if cyc["track"] == "A" else cyc["context"]["track_label"])
    )
    wb = Workbook()
    first = wb.active
    assert isinstance(first, Worksheet)
    first.title = START
    ws = {START: first} | {n: wb.create_sheet(n) for n in SHEETS[1:]}
    _start(first, con, cfg, cyc)
    _overview(ws[OVERVIEW], con, cyc, status)
    ib = inbox_spec(con, cyc)
    _draw(ws[INBOX], ib, status)
    _inputs(ws[INBOX], ib, cfg, [])
    _draw(ws[INVEST], investigations_spec(con, cyc), status)
    ap = approvals_spec(con, cyc)
    _draw(ws[APPROVE], ap, status)
    _inputs(ws[APPROVE], ap, cfg, ["Approve", "Reject", "Edit"])
    _approval_checks(ws[APPROVE], ap, cfg)
    gr = groups_spec(con, cyc)
    _draw(ws[GROUPS], gr, status)
    _inputs(ws[GROUPS], gr, cfg, ["Approve", "Reject"])
    nw = new_spec(cfg, cyc)
    _draw(ws[NEW], nw, status)
    _inputs(ws[NEW], nw, cfg, [])
    products, regions, weeks = planning_keys(con, cyc["run_id"])
    lists, end = ws[LISTS], HEADER_ROW + len(nw.rows)
    choices: list[tuple[str, list[Any]]] = [
        ("product", list(products)),
        ("region", list(regions)),
        ("week", [as_date(w) for w in weeks]),
    ]
    for j, (what, options) in enumerate(choices, 1):
        col = get_column_letter(j)
        for i, v in enumerate(options, 1):
            lists.cell(i, j, v)
            if what == "week":
                lists.cell(i, j).number_format = DATE
        _list(
            ws[NEW],
            f"={LISTS}!${col}$1:${col}${len(options)}",
            f"{col}{FIRST}:{col}{end}",
            what.capitalize(),
            f"Choose a {what} from the list.",
        )
    _draw(ws[DETAIL], detail_spec(con, cyc), status)
    _money(ws[MONEY], con, cyc, status)
    _draw(ws[HISTORY], history_spec(con), status)
    _summary(ws[SUMMARY], con, cfg, cyc, status)
    d = TableSpec(
        "Definitions",
        "Plain meanings of the terms used in this workbook.",
        [Col("term", "Term", 30), Col("text", "Meaning", 110)],
        [{"term": a, "text": b} for a, b in definitions(cfg)],
        "B5",
    )
    _draw(ws[DEFS], d, status)
    for i, (k, val) in enumerate(meta(cyc).items(), 1):
        ws[META].cell(i, 1, k)
        ws[META].cell(i, 2, val)
    for sheet in (META, LISTS):
        ws[sheet].sheet_state = "hidden"
        ws[sheet].protection.sheet = True
    for sheet, color in (
        (START, "1F5FA8"),
        (INBOX, "E0A800"),
        (APPROVE, "E0A800"),
        (GROUPS, "E0A800"),
        (NEW, "E0A800"),
    ):
        ws[sheet].sheet_properties.tabColor = color
    wb.security = WorkbookProtection(lockStructure=True)
    wb.calculation.fullCalcOnLoad = True
    wb.properties.creator, wb.properties.title = "MFA", f"Demand plan {cyc['cycle']}"
    return wb


def meta(cyc: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema": WORKBOOK_SCHEMA,
        "run_id": cyc["run_id"],
        "revision": int(cyc["revision"]),
        "track": cyc["track"],
        "cycle": cyc["cycle"],
        "forecast_version": cyc["forecast_version"],
        "policy_version": cyc["policy_version"],
    }


def planning_keys(con: duckdb.DuckDBPyConnection, run_id: str) -> tuple[list[str], list[str], list[str]]:
    def col(c: str) -> list[str]:
        return [
            r[0]
            for r in con.execute(
                f"SELECT DISTINCT {c} FROM forecast_versions WHERE run_id = ? ORDER BY 1", [run_id]
            ).fetchall()
        ]

    return col("item_id"), col("state_id"), col("week_start")
