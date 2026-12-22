"""Builds scenario_matrix.json from the files that pytest wrote (MFA_SCENARIO_MATRIX) and fills the scenario table of the
acceptance document. Results come from the test run, never typed.
Run: uv run python docs/phase4_remediation/scenario_table.py <results.json> [...]"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
DOC = HERE.parent / "MFA_Phase4_Final_Business_Acceptance.md"
MARK = "@@SCENARIOS@@"


def main(files: list[str]) -> None:
    rows = [r for f in files for r in json.loads(Path(f).read_text())]
    rows.sort(key=lambda r: (r["no"], r["test"]))
    assert {r["no"] for r in rows} == set(range(1, 51)), "a scenario is missing"
    n = {k: sum(r["result"] == k for r in rows) for k in ("PASSED", "BLOCKED", "FAILED")}
    out = {"label": "Controlled fixtures; not measured business performance", "counts": n, "scenarios": rows}
    (HERE / "scenario_matrix.json").write_text(json.dumps(out, indent=1) + "\n")
    lines = [
        f"{len(rows)} tests for 50 scenarios: {n['PASSED']} passed, {n['BLOCKED']} blocked, {n['FAILED']} failed. Blocked is not passed.",
        "",
        "| # | Scenario | Expected | Forbidden | Result |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        res = (
            r["result"]
            if r["result"] != "BLOCKED"
            else f"**BLOCKED** ({r['note'].removeprefix('BLOCKED, ').removeprefix('BLOCKED: ')})"
        )
        lines.append(f"| {r['no']} | {r['title']} | {r['expected']} | {r['forbidden']} | {res} |")
    s = DOC.read_text()
    if MARK in s:
        DOC.write_text(s.replace(MARK, "\n".join(lines)))
    sys.stdout.write(lines[0] + "\n")


if __name__ == "__main__":
    main(sys.argv[1:])
