"""Planner workbook (openpyxl), in the order a planner works:
Summary, Promotions, Promo Inbox, Exceptions, Approvals (round-trip), Forecast (IBP-style), Accuracy, Inventory, Audit.

Presentation rules (IMP-09): row 1 of every data sheet says what the sheet is for and which data it uses (REAL M5,
SYNTHETIC emails, PROXY budget, SIMULATED inventory); row 2 holds plain-language headers; data starts in row 3.
Internal column names stay unchanged in code and are mapped back on re-import, so the Approvals round trip reads both
this layout and the older one (header in row 1, internal names).

Written to a temp file and renamed (atomic): a failed run never leaves a half-written workbook.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.worksheet import Worksheet

SHEETS = [
    "Summary",
    "Promotions",
    "Promo Inbox",
    "Exceptions",
    "Approvals",
    "Forecast",
    "Accuracy",
    "Inventory",
    "Audit",
]
HEADER_ROW = 2  # row 1 is the sheet note
APPROVAL_COLUMNS = [
    "change_id",
    "item_id",
    "state_id",
    "week_start",
    "current_fcst",
    "proposed_fcst",
    "change_usd",
    "tier",
    "policy_reason",
    "cause",
    "why_change",
    "source_email",
    "email_says",
    "recommended_action",
    "decision",
    "edited_value",
    "reason_code",
    "approver",
    "source",
    "week_idx",
]
EXCEPTION_FRONT = [
    "exception_id",
    "item_id",
    "state_id",
    "revenue_at_risk_usd",
    "under_risk_usd",
    "over_risk_usd",
    "rule_cause",
    "agent_cause",
    "cause_source",
    "action",
    "needs_planner_review",
]
REASON_CODES = ["agree", "promo_info", "customer_info", "supply_constraint", "data_issue", "disagree_other"]

# Displayed header for each internal column (only the display changes; code keeps the internal names).
DISPLAY: dict[str, str] = {
    "change_id": "Change ID",
    "exception_id": "Exception ID",
    "item_id": "Item",
    "product": "Item",
    "state_id": "Region",
    "customer_region": "Region",
    "week_start": "Week starting",
    "week_idx": "Week index (system)",
    "wm_yr_wk": "Retail week code (Walmart)",
    "cat_id": "Category",
    "stockout_days_8w": "Empty-shelf days, last 8 wks",
    "mape_excluded": "MAPE rows left out (zero sales)",
    "weeks_of_cover": "Weeks of cover (SIMULATED)",
    "excess_units": "Excess units (SIMULATED)",
    "current_fcst": "Current forecast (units)",
    "proposed_fcst": "Proposed forecast (units)",
    "change_usd": "Change ($)",
    "tier": "Approval level (1 planner, 2 manager)",
    "policy_reason": "Why this approval level",
    "cause": "Cause used for the action",
    "why_change": "Why this change and its size",
    "source_email": "Source email",
    "email_says": "Email says",
    "recommended_action": "Recommended action",
    "decision": "Decision (Approve / Edit / Reject)",
    "edited_value": "Your value if Edit (units)",
    "reason_code": "Reason",
    "approver": "Approver",
    "source": "Proposed by",
    "revenue_at_risk_usd": "Revenue at risk ($, next 4 wks)",
    "under_risk_usd": "Under-forecast risk ($): lost sales",
    "over_risk_usd": "Over-forecast risk ($): excess stock",
    "rule_cause": "Cause (rules)",
    "agent_cause": "Cause (AI review)",
    "cause_source": "Status",
    "action": "Recommended action",
    "needs_planner_review": "Needs your review",
    "rule": "Flag raised",
    "recent_wape": "Recent error (WAPE)",
    "recent_bias": "Recent bias",
    "tracking_signal": "Tracking signal",
    "recent_mean_8w": "Avg units, last 8 wks",
    "robust_level_13w": "Typical level, last 13 wks (median)",
    "statistical_forecast": "Statistical forecast (units)",
    "promo_uplift": "Promo adjustment (units)",
    "consensus_demand": "Consensus demand (units)",
    "fcst_p10": "Low case P10 (units)",
    "fcst_p90": "High case P90 (units)",
    "planned_price": "Planned price ($)",
    "email_id": "Email",
    "received": "Received",
    "subject": "Subject",
    "field": "Field",
    "value": "Value read",
    "quote": "Email's own words",
    "check": "Check result",
    "reason": "Why",
    "plan_cells_changed": "Forecast weeks changed",
    "note": "Note",
    "model": "Method",
    "wape": "Error (WAPE)",
    "accuracy_pct": "Forecast accuracy",
    "bias": "Bias",
    "mape": "MAPE",
    "fill_rate": "Fill rate (SIMULATED)",
    "avg_inventory_usd": "Average inventory $ (SIMULATED)",
    "safety_stock_usd": "Safety stock $ (SIMULATED)",
    "service_level_target": "Service target",
    "ts_utc": "Time (UTC)",
    "event": "Event",
    "before": "Before (units)",
    "after": "After (units)",
    "reasons": "Why (approval rules applied)",
    "prompt_version": "Prompt version",
    "status": "Status",
    "audit_id": "Audit ID",
    "promo_status": "Status (calendar vs email)",
    "calendar_says": "Retailer calendar says",
    "email_says_promo": "Account-team email says",
    "plan_uses": "Used in the plan",
    "calendar_row": "Calendar row",
}
NOTES: dict[str, str] = {
    "Promotions": "Every promotion in the next 8 weeks. Retailer promo calendar (structured portal feed, loaded and "
    "checked by code, no AI) reconciled with account-team emails (read by the AI) by fixed rules. Where an email "
    "contradicts the calendar, the change goes to the manager. Calendar layout SYNTHETIC; promotions are REAL M5 price "
    "cuts.",
    "Promo Inbox": "What each account-team promo email said, field by field. A field reaches the plan only if the AI quoted "
    "the email's exact words for it and the code checks passed. This month's inbox; changes on Approvals can also come "
    "from emails received in earlier months. SYNTHETIC wording built from REAL Walmart price cuts.",
    "Exceptions": "Item-regions whose forecast needs attention, biggest dollar risk first, split into lost-sales risk "
    "(under-forecast) and excess-stock risk (over-forecast). Causes from rules and from the AI review (Claude) side by "
    "side; when they disagree, you decide. Data: REAL Walmart M5 sales.",
    "Approvals": "Proposed forecast changes that need a person. Fill Decision (Approve / Edit / Reject) and Reason, "
    "save, then import (make approvals). Every decision is recorded and can be undone. Small changes were already "
    "applied automatically (see Audit).",
    "Forecast": "Next 8 weeks by item, region and week, laid out like an SAP IBP planning export: statistical "
    "forecast, promo adjustment, consensus demand and the likely range (low P10, high P90). REAL M5 history. "
    "Promo adjustments come from SYNTHETIC calendar and email records (Track B demo, scenario only).",
    "Accuracy": "How the forecast methods scored on held-out weeks of the development backtest (REAL M5). The frozen "
    "13-week test is reported separately in reports/MFA_Model_Validation_Report_FINAL.md.",
    "Inventory": "SIMULATED: what each forecast would mean for inventory and service under a standard replenishment "
    "policy. M5 has no inventory records, so read it as a comparison between forecasts, not as actual dollars.",
    "Audit": "This cycle's recorded events: every proposal, AI finding and routing decision. The full tamper-evident "
    "log is reports/MFA_Audit_Trail.jsonl (check it with make audit-verify).",
}
HEADER_FILL = PatternFill("solid", fgColor="1F3864")
NOTE_FONT = Font(italic=True, color="404040", size=10)
TIER_FILL = {0: "E2EFDA", 1: "FFF2CC", 2: "F8CBAD"}
UNDER_FILL, OVER_FILL = PatternFill("solid", fgColor="C55A11"), PatternFill("solid", fgColor="2E75B6")
INPUT_FILL = PatternFill("solid", fgColor="548235")
CHECK_FILL = {"Verified": "E2EFDA", "HELD BACK": "F8CBAD"}
PROMO_FILL = {
    "Confirmed": "E2EFDA",
    "Calendar only": "F2F2F2",
    "Email only": "FFF2CC",
    "Email changes": "F8CBAD",
}
PROMO_FILL |= {"Email cancels": "F8CBAD", "Cancelled": "D9D9D9", "Calendar row rejected": "F8CBAD"}
MONEY_FMT, PCT_FMT, UNITS_FMT, INT_FMT = "$#,##0", "0.0%", "#,##0.0", "#,##0"


def display(col: str) -> str:
    """Plain-language header for an internal column name."""
    return DISPLAY.get(col, col.replace("_", " ").capitalize())


FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def set_text_safe(cell: Any, value: Any) -> None:
    """Write a value; a string that Excel could read as a formula (leading = + - @) is stored as plain text with the
    quote prefix (P3-25: email or model text never executes as a formula)."""
    cell.value = value
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        cell.data_type = "s"
        cell.quotePrefix = True


def _write(
    ws: Worksheet,
    df: pd.DataFrame,
    note: str | None = None,
    money: tuple[str, ...] = (),
    pct: tuple[str, ...] = (),
    units: tuple[str, ...] = (),
    widths: dict[str, int] | None = None,
) -> None:
    """Note row, plain headers, data; frozen panes below the header; number formats; sensible widths."""
    ncol = max(len(df.columns), 1)
    ws.cell(1, 1, note or "")
    ws.cell(1, 1).font = NOTE_FONT
    ws.cell(1, 1).alignment = Alignment(wrap_text=True, vertical="top")
    if ncol > 1:
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=min(ncol, 10))
    ws.row_dimensions[1].height = 45
    for j, col in enumerate(df.columns, start=1):
        c = ws.cell(HEADER_ROW, j, display(str(col)))
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = HEADER_FILL
        c.alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[HEADER_ROW].height = 45
    for r, row in enumerate(df.itertuples(index=False), start=HEADER_ROW + 1):
        for j, v in enumerate(row, start=1):
            if (isinstance(v, float) and pd.isna(v)) or v is pd.NA or v is pd.NaT:
                v = None
            elif hasattr(v, "item"):  # numpy scalar -> python
                v = v.item()
            set_text_safe(ws.cell(r, j), v)
    ws.freeze_panes = ws.cell(HEADER_ROW + 1, 1)
    for j, col in enumerate(df.columns, start=1):
        letter = get_column_letter(j)
        sample = [len(str(v)) for v in df[col].head(200)]
        width = (widths or {}).get(str(col)) or max(11, min(40, int(max([12, *sample]) * 1.1)))
        ws.column_dimensions[letter].width = width
        fmt = MONEY_FMT if col in money else PCT_FMT if col in pct else UNITS_FMT if col in units else None
        if fmt:
            for r in range(HEADER_ROW + 1, HEADER_ROW + 1 + len(df)):
                ws.cell(r, j).number_format = fmt


def _col(df: pd.DataFrame, name: str) -> int:
    return list(df.columns).index(name) + 1


def _summary_sheet(ws: Worksheet, summary: dict[str, Any], chart: Path | None) -> None:
    """First sheet: what this cycle did (the funnel), the learned promo effect, how to use the workbook."""
    for letter, width in zip("ABCD", (54, 12, 14, 62), strict=True):
        ws.column_dimensions[letter].width = width
    ws["A1"] = summary["title"]
    ws["A1"].font = Font(bold=True, size=15, color="1F3864")
    ws["A2"] = summary["labels"]
    ws["A2"].font = NOTE_FONT
    ws["A2"].alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells("A2:D2")
    ws.row_dimensions[2].height = 46
    r = 4
    for j, h in enumerate(["This month's cycle", "Count", "Dollars", "What it means"], start=1):
        c = ws.cell(r, j, h)
        c.font, c.fill = Font(bold=True, color="FFFFFF"), HEADER_FILL
    for step in summary["funnel"]:
        r += 1
        ws.cell(r, 1, step["step"])
        if step.get("count") is not None:
            ws.cell(r, 2, step["count"]).number_format = INT_FMT
        if step.get("usd") is not None:
            ws.cell(r, 3, step["usd"]).number_format = MONEY_FMT
        ws.cell(r, 4, step.get("meaning", ""))
        ws.cell(r, 4).alignment = Alignment(wrap_text=True, vertical="top")
        if step.get("tier") is not None:
            ws.cell(r, 1).fill = PatternFill("solid", fgColor=TIER_FILL[int(step["tier"])])
        if step.get("bold"):
            for j in (1, 2, 3):
                ws.cell(r, j).font = Font(bold=True)
    r += 2
    for title, lines in summary["sections"]:
        ws.cell(r, 1, title).font = Font(bold=True, color="1F3864", size=12)
        for line in lines:
            r += 1
            ws.cell(r, 1, line)
            ws.cell(r, 1).alignment = Alignment(wrap_text=True, vertical="top")
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
            ws.row_dimensions[r].height = 30 if len(line) > 120 else 16
        r += 2
    ws.sheet_view.showGridLines = False
    if chart is not None and chart.exists():
        from openpyxl.drawing.image import Image

        img = Image(str(chart))
        img.width, img.height = 660, 310
        ws.add_image(img, "F4")


def write_workbook(
    path: Path,
    forecast: pd.DataFrame,
    exceptions: pd.DataFrame,
    approvals: pd.DataFrame,
    accuracy: pd.DataFrame,
    inventory: pd.DataFrame,
    audit: pd.DataFrame,
    run_id: str | None = None,
    summary: dict[str, Any] | None = None,
    promo_inbox: pd.DataFrame | None = None,
    chart: Path | None = None,
    promotions: pd.DataFrame | None = None,
) -> Path:
    """Write the planner workbook atomically, stamped with its cycle's run id (document property `identifier`), so an
    Approvals sheet from an older cycle can be recognized and refused on re-import."""
    wb = Workbook()
    wb.remove(wb.active)
    wb.properties.identifier = run_id
    _summary_sheet(
        wb.create_sheet("Summary"),
        summary or {"title": "Monthly Forecast Assistant", "labels": "", "funnel": [], "sections": []},
        chart,
    )

    promos = promotions if promotions is not None else pd.DataFrame(columns=["item_id", "promo_status"])
    ws = wb.create_sheet("Promotions")
    _write(
        ws,
        promos,
        NOTES["Promotions"],
        widths={"promo_status": 40, "calendar_says": 40, "email_says_promo": 44, "plan_uses": 34},
    )
    if "promo_status" in promos.columns:
        k = _col(promos, "promo_status")
        for r in range(HEADER_ROW + 1, HEADER_ROW + 1 + len(promos)):
            v = str(ws.cell(r, k).value or "")
            fill = next((c for p_, c in PROMO_FILL.items() if v.startswith(p_)), None)
            if fill:
                ws.cell(r, k).fill = PatternFill("solid", fgColor=fill)

    inbox = promo_inbox if promo_inbox is not None else pd.DataFrame(columns=["email_id"])
    ws = wb.create_sheet("Promo Inbox")
    _write(ws, inbox, NOTES["Promo Inbox"], widths={"subject": 30, "quote": 42, "reason": 36, "note": 36})
    if "check" in inbox.columns:
        k = _col(inbox, "check")
        for r in range(HEADER_ROW + 1, HEADER_ROW + 1 + len(inbox)):
            v = ws.cell(r, k).value
            if v in CHECK_FILL:
                ws.cell(r, k).fill = PatternFill("solid", fgColor=CHECK_FILL[v])

    exc = exceptions[
        [c for c in EXCEPTION_FRONT if c in exceptions.columns]
        + [c for c in exceptions.columns if c not in EXCEPTION_FRONT]
    ]
    ws = wb.create_sheet("Exceptions")
    _write(
        ws,
        exc,
        NOTES["Exceptions"],
        money=("revenue_at_risk_usd", "under_risk_usd", "over_risk_usd"),
        pct=("recent_wape", "recent_bias"),
        units=("recent_mean_8w", "robust_level_13w"),
        widths={"action": 46, "cause_source": 34},
    )
    for name, fill in (("under_risk_usd", UNDER_FILL), ("over_risk_usd", OVER_FILL)):
        if name in exc.columns:
            ws.cell(HEADER_ROW, _col(exc, name)).fill = fill

    appr = approvals.reindex(columns=APPROVAL_COLUMNS)
    ws = wb.create_sheet("Approvals")
    _write(
        ws,
        appr,
        NOTES["Approvals"],
        money=("change_usd",),
        units=("current_fcst", "proposed_fcst"),
        widths={"policy_reason": 34, "why_change": 46, "email_says": 38, "recommended_action": 36},
    )
    n = len(appr)
    if n:
        last = HEADER_ROW + n
        dv = DataValidation(type="list", formula1='"Approve,Reject,Edit"', allow_blank=True)
        rc = DataValidation(type="list", formula1='"' + ",".join(REASON_CODES) + '"', allow_blank=True)
        ws.add_data_validation(dv)
        ws.add_data_validation(rc)
        dcol = get_column_letter(_col(appr, "decision"))
        rcol = get_column_letter(_col(appr, "reason_code"))
        dv.add(f"{dcol}{HEADER_ROW + 1}:{dcol}{last}")
        rc.add(f"{rcol}{HEADER_ROW + 1}:{rcol}{last}")
        tcol = _col(appr, "tier")
        for r in range(HEADER_ROW + 1, last + 1):
            tier = ws.cell(r, tcol).value
            if tier in TIER_FILL:
                ws.cell(r, tcol).fill = PatternFill("solid", fgColor=TIER_FILL[int(tier)])
    for name in ("decision", "edited_value", "reason_code", "approver"):
        ws.cell(HEADER_ROW, _col(appr, name)).fill = INPUT_FILL

    _write(
        wb.create_sheet("Forecast"),
        forecast,
        NOTES["Forecast"],
        money=("planned_price",),
        units=("statistical_forecast", "promo_uplift", "consensus_demand", "fcst_p10", "fcst_p90"),
    )
    _write(
        wb.create_sheet("Accuracy"), accuracy, NOTES["Accuracy"], pct=("wape", "accuracy_pct", "bias", "mape")
    )
    _write(
        wb.create_sheet("Inventory"),
        inventory,
        NOTES["Inventory"],
        money=("avg_inventory_usd", "safety_stock_usd"),
        pct=("fill_rate", "service_level_target"),
    )
    _write(
        wb.create_sheet("Audit"),
        audit,
        NOTES["Audit"],
        money=("change_usd",),
        units=("before", "after"),
        widths={"reasons": 40},
    )
    tmp = path.with_suffix(".tmp.xlsx")
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(tmp)
    tmp.replace(path)
    return path


def workbook_run_id(path: Path) -> str | None:
    """The cycle run id the workbook was written for (None for workbooks written before the stamp existed)."""
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True)
    rid = wb.properties.identifier
    wb.close()
    return str(rid) if rid else None


def read_sheet(path: Path, sheet: str) -> pd.DataFrame:
    """Read a workbook sheet back with internal column names, for this layout (note row, plain headers) and for
    older workbooks (internal headers in row 1)."""
    first = pd.read_excel(path, sheet_name=sheet, header=None, nrows=1)
    row1 = [str(v) for v in first.iloc[0].tolist()] if len(first) else []
    header = 0 if ("change_id" in row1 or "Change ID" in row1 or "product" in row1) else HEADER_ROW - 1
    df = pd.read_excel(path, sheet_name=sheet, header=header)
    labels: dict[str, str] = {}
    for k, v in DISPLAY.items():
        labels.setdefault(v, k)
    labels.update({"Item": "item_id", "Region": "state_id", "Recommended action": "recommended_action"})
    if sheet == "Exceptions":
        labels["Recommended action"] = "action"
    df.columns = [labels.get(str(c), str(c)) for c in df.columns]
    return df


def read_approvals(path: Path) -> pd.DataFrame:
    """Read the planner-filled Approvals sheet back (round-trip), with internal column names."""
    df = read_sheet(path, "Approvals")
    if "change_id" in df.columns:
        df = df[df["change_id"].notna()].copy()
        df["change_id"] = df["change_id"].astype(str)
    return df
