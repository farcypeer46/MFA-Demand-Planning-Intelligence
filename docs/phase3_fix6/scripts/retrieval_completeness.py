"""Did arm D fetch the evidence its answer needs? (offline; written before the pilot; reported, not a pass criterion)

Complete = all seven tools below answered, with both forecast weeks. They cover the case facts, the forecast response and
every signal the conflict rule reads. "missed_conflict" = the full package shows competing explanations that the evidence
arm D fetched does not. Run from the repository root after the pilot: PYTHONPATH=. python <this file>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from mfa.investigation import history as h
from mfa.investigation import runner as rn
from mfa.investigation.assessments import competing_explanations, revision_target
from mfa.investigation.settings import default_settings
from mfa.investigation.tools import frn_open
from mfa.model_validation.eval_investigation import _case

PILOT = Path("docs/phase3_fix6/live/pilot")
NEEDED = (
    "get_sales_history",
    "get_forecast_history",
    "compare_forecast_versions",
    "check_availability",
    "compare_peer_stores",
    "check_store_performance",
    "check_promotion_history",
)


def main() -> None:
    s = default_settings()
    con, cases = frn_open(s), rn.load_frn_cases(s)
    out = []
    for line in (PILOT / "live_ai_progress.jsonl").read_text().splitlines():
        row = json.loads(line)
        if row["arm"] != "D":
            continue
        case = _case(cases, row["case_id"])
        used = [x["tool"] for x in row["steps"] if x.get("status") == "ok"]
        full = rn.evidence_package(con, s, case)
        want = competing_explanations(full, case, s.exceptions, s.ruleset)
        item = {
            "case_id": row["case_id"],
            "tools_used": used,
            "needed_but_not_fetched": [t for t in NEEDED if t not in used],
            "conflict_in_full_package": sorted(want),
        }
        if row["verification"] is not None:
            got = list(h.current_evidence(con, s, h.replay_recorded(con, s, case, row)).records.values())
            weeks = {
                revision_target(r, case) for r in got if r.metric == "forecast_lag1" and r.value is not None
            }
            seen = competing_explanations(got, case, s.exceptions, s.ruleset)
            item |= {
                "forecast_weeks_fetched": sorted(w for w in weeks if w),
                "missed_conflict": sorted(set(want) - set(seen)),
                "records_fetched": len(got),
                "records_in_full_package": len(full),
            }
            item["complete"] = not item["needed_but_not_fetched"] and len(weeks - {None}) == 2
        else:
            item["complete"] = False
        out.append(item)
    text = json.dumps(
        {"complete": sum(bool(x["complete"]) for x in out), "of": len(out), "cases": out}, indent=1
    )
    (PILOT / "retrieval_completeness.json").write_text(text + "\n")
    sys.stdout.write(text + "\n")


if __name__ == "__main__":
    main()
