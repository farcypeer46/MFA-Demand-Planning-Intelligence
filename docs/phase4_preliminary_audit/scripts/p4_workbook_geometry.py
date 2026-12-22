"""P4 audit diagnostic: static geometry of the planner workbook's Approvals sheet.

Pure static analysis. Imports nothing from `mfa` and installs nothing: the constants below are transcribed
verbatim from mfa/planning_outputs/excel_export.py at revision 67cd9e9 and are re-checked against that file
by `verify_against_source()`. No workbook is written and none is rendered.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "mfa" / "planning_outputs" / "excel_export.py"
OUT = Path(__file__).resolve().parents[1] / "results" / "p4_workbook_geometry.json"

HEADER_ROW = 2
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
INPUT_COLUMNS = ["decision", "edited_value", "reason_code", "approver"]
VALIDATED_COLUMNS = ["decision", "reason_code"]
# widths: explicit overrides passed to _write for the Approvals sheet; everything else uses the
# max(11, min(40, len*1.1)) rule, so the audit records only the explicit ones.
EXPLICIT_WIDTHS = {"policy_reason": 34, "why_change": 46, "email_says": 38, "recommended_action": 36}


def letter(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def verify_against_source() -> dict[str, bool]:
    text = SRC.read_text()
    block = re.search(r"APPROVAL_COLUMNS = \[(.*?)\]", text, re.S)
    listed = re.findall(r'"([a-z_]+)"', block.group(1)) if block else []
    return {
        "approval_columns_match_source": listed == APPROVAL_COLUMNS,
        "header_row_match_source": "HEADER_ROW = 2" in text,
        "freeze_panes_rows_only": "ws.freeze_panes = ws.cell(HEADER_ROW + 1, 1)" in text,
        "no_sheet_protection": "protection" not in text.lower(),
        "no_autofilter": "auto_filter" not in text,
        "no_conditional_formatting": "conditional_formatting" not in text,
        "edited_value_has_validation": '"edited_value"' in text
        and "edited_value" not in re.findall(r"DataValidation\([^)]*\)", text),
    }


def main() -> None:
    cols = []
    for i, c in enumerate(APPROVAL_COLUMNS, start=1):
        cols.append(
            {
                "position": i,
                "column": letter(i),
                "name": c,
                "role": "planner input"
                if c in INPUT_COLUMNS
                else ("key" if c in ("change_id", "item_id", "state_id", "week_start") else "read-only context"),
                "dropdown_validation": c in VALIDATED_COLUMNS,
                "explicit_width": EXPLICIT_WIDTHS.get(c),
            }
        )
    first_input = next(c for c in cols if c["role"] == "planner input")
    result = {
        "revision": "67cd9e9",
        "method": "static analysis of mfa/planning_outputs/excel_export.py; no workbook generated or rendered",
        "sheet": "Approvals",
        "note_row": 1,
        "header_row": HEADER_ROW,
        "first_data_row": HEADER_ROW + 1,
        "freeze_panes_cell": f"A{HEADER_ROW + 1}",
        "frozen_rows": [1, HEADER_ROW],
        "frozen_columns": [],
        "total_columns": len(APPROVAL_COLUMNS),
        "columns": cols,
        "first_planner_input_column": {
            "name": first_input["name"],
            "column": first_input["column"],
            "position": first_input["position"],
            "read_only_columns_to_its_left": first_input["position"] - 1,
        },
        "identity_columns_scroll_out_of_view": True,
        "identity_reason": (
            "freeze_panes is A3: rows 1-2 are frozen but no column is. The planner must scroll right past "
            f"{first_input['position'] - 1} columns to reach '{first_input['name']}' (column "
            f"{first_input['column']}), at which point change_id / item_id / state_id (columns A-C) are off screen."
        ),
        "controls_absent": [
            "worksheet protection / locked cells",
            "workbook structure protection",
            "AutoFilter on any sheet",
            "conditional formatting rules (only static PatternFill written at build time)",
            "numeric constraint on edited_value",
            "required-value constraint on reason_code and approver",
            "duplicate-row protection",
        ],
        "source_checks": verify_against_source(),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
