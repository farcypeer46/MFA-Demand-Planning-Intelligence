"""Company-style names for every file the solution delivers or keeps, defined once so names never drift.

Convention: <Product>_<Process>_<Artifact>[_<Cycle>][_<Status>].<ext>
- Product: MFA. Process: the planning step that uses the file (DemandReview, SOP, IBP, PowerBI, Model_Validation).
- Cycle: the planning month of the cycle's as-of week (YYYY-MM), so a file mailed around is never ambiguous.
- Status: CURRENT (re-exported after approvals), LATEST (rolling copy), DEV / FINAL (development vs frozen test).
Python modules keep snake_case names; only files people open or receive follow this convention.
"""

from __future__ import annotations

from pathlib import Path

PRODUCT = "MFA"

# per-cycle deliverables (written to runs/<run_id>/)
PLANNER_WORKBOOK = "DemandReview_PlannerWorkbook"
SOP_SUMMARY = "SOP_ExecutiveSummary"
IBP_EXPORT = "IBP_ConsensusDemandExport"
POWERBI_DATASET = "PowerBI_ReportDataset"
# evaluation class of a cycle built on an isolated SYNTHETIC sandbox (tests, `demo-synthetic`, `demo-package`)
SANDBOX_CLASS = "SYNTHETIC-SANDBOX"

# records kept in reports/
AUDIT_TRAIL = f"{PRODUCT}_Audit_Trail.jsonl"
COST_LEDGER = f"{PRODUCT}_LLM_Cost_Ledger.csv"
SOP_SUMMARY_LATEST = f"{PRODUCT}_{SOP_SUMMARY}_LATEST.md"
DATA_INSPECTION_REPORT = f"{PRODUCT}_Data_Inspection_Report.md"
STOCKOUT_MASKING_REPORT = f"{PRODUCT}_Stockout_Masking_Report_DEV.md"  # SYNTHETIC masks, dev data
STOCKOUT_MASKING_JSON = "stockout_masking_dev.json"

# controlled documents in docs/
SOLUTION_HANDBOOK = f"{PRODUCT}_Solution_Handbook.md"
EVALUATION_PLAN = f"{PRODUCT}_Evaluation_Plan_PreRegistered.md"  # v1 (frozen; no version line in the file)
EVALUATION_PLAN_V1_LABEL = "v1.7"
EVALUATION_PLAN_V2 = f"{PRODUCT}_Evaluation_Plan_v2_Revised.md"
DEMO_FIXTURES = f"{PRODUCT}_Demo_Fixtures.md"


def cycle_label(week_start_iso: str) -> str:
    """Planning month of the as-of week, e.g. '2016-02-13' -> '2016-02'."""
    return week_start_iso[:7]


def deliverable(artifact: str, cycle: str, ext: str, status: str = "") -> str:
    """File name of a per-cycle deliverable, e.g. MFA_DemandReview_PlannerWorkbook_2016-02.xlsx."""
    suffix = f"_{status}" if status else ""
    return f"{PRODUCT}_{artifact}_{cycle}{suffix}{ext}"


def find_deliverable(run_dir: Path, artifact: str, ext: str) -> Path:
    """The run's deliverable of this kind (status copies such as _CURRENT excluded). Raises if absent."""
    hits = sorted(
        p
        for p in run_dir.glob(f"{PRODUCT}_{artifact}_*{ext}")
        if not p.stem.endswith(("_CURRENT", "_LATEST"))
    )
    if not hits:
        raise FileNotFoundError(f"no {artifact}{ext} in {run_dir}")
    return hits[-1]


def validation_report(tag: str) -> str:
    """Evaluation report: development ('' tag) or the one-time frozen test ('_test' tag)."""
    return f"{PRODUCT}_Model_Validation_Report_{'FINAL' if tag == '_test' else 'DEV'}.md"
