"""fix7 regression harness: arm B under two rulesets, case by case, plus the technical invariants of the amendment.

Populations (amendment section 4): (a) the 32 cycle cases (as of week 263), (b) the 200 M5 development cases
(weeks 232-260), (c) the independent validation cases (top 200 M5 detections in weeks 221-231), (d) the 60 FRN
registered cases. Offline; development weeks only; no next-week outcome is read.

Invariants measured on every output (the amendment's T1, T2, T4, T6; T3 and T5 need the planning layer):
  T1 fluctuation and persistent bias asserted together
  T2 fluctuation asserted from a test that cannot fail (downward miss, band >= 100%)
  T4 a finding cites a record from a week other than the investigated week, outside the allowed windows
  T6 evidence insufficient with no missing-information item

Run from the repository root:
  PYTHONPATH=. python docs/phase3_fix7/scripts/compare_rulesets.py <ruleset before> <ruleset after> <output json>
"""

from __future__ import annotations

import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from mfa.investigation import runner as rn
from mfa.investigation.periods import wrong_period_citations  # R4 windows, shared with verifier 2.5
from mfa.investigation.settings import default_settings
from mfa.investigation.tools import frn_open
from mfa.investigation.tools_m5 import detect_m5, m5_case, m5_open
from mfa.model_validation.eval_investigation import _case

_spec = importlib.util.spec_from_file_location("diagnose", Path(__file__).with_name("diagnose.py"))
assert _spec and _spec.loader
diagnose = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(diagnose)


def violations(res: Any) -> dict[str, Any]:
    sub, reg, case = res.submission, res.registry.records, res.case
    names = [f.finding for f in sub.findings]
    band = next((r.value for r in reg.values() if r.metric == "noise_band_abs_pct_error"), None)
    wrong = wrong_period_citations(sub, res.registry, case)
    return {
        "T1": "possible_temporary_fluctuation" in names and "persistent_forecast_bias" in names,
        "T2": "possible_temporary_fluctuation" in names and case.direction == "down" and (band or 0) >= 1.0,
        "T4": wrong,
        "T6": (not sub.evidence_sufficient) and not sub.missing_information,
    }


def run(con: Any, s: Any, case: Any, arm: str = "B") -> dict[str, Any]:
    res = rn.run_deterministic(con, s, case, arm)
    assert res.submission is not None and res.report is not None
    return {
        "findings": [f"{f.finding}:{f.assessment}" for f in res.submission.findings],
        "action": res.submission.recommended_action,
        "sufficient": res.submission.evidence_sufficient,
        "missing": res.submission.missing_information,
        "state": res.report.state,
        "violations": violations(res),
    }


def populations(s: Any) -> dict[str, list[tuple[Any, Any, str]]]:
    con = m5_open(s)
    assert con.execute("SELECT max(week_idx) FROM m5_weekly").fetchone()[0] <= 264
    cyc_ids = {
        c["investigation_id"].replace("INV-B-", "")
        for c in json.loads(diagnose.CYCLE_EVIDENCE.read_text())["cases"]
    }
    det = detect_m5(con, s, (diagnose.AS_OF - 3, diagnose.AS_OF))
    out: dict[str, list[tuple[Any, Any, str]]] = {
        "a_cycle_32": [(con, m5_case(r), "B") for _, r in det.iterrows() if r["case_id"] in cyc_ids],
        "b_dev_200": [(con, m5_case(r), "B") for _, r in detect_m5(con, s, (232, 260)).head(200).iterrows()],
        "c_validation_200": [
            (con, m5_case(r), "B") for _, r in detect_m5(con, s, (221, 231)).head(200).iterrows()
        ],
    }
    fcon, cases = frn_open(s), rn.load_frn_cases(s)
    manifest = json.loads(diagnose.SAMPLING.read_text())
    out["d_frn_60"] = [
        (fcon, _case(cases, x["case_id"]), arm) for x in manifest["live_ai_sample"] for arm in ("A", "B")
    ]
    return out


def main() -> None:
    before, after, path = sys.argv[1:4]
    base = default_settings()
    sb, sa = (base.model_copy(update={"ruleset": r}) for r in (before, after))
    report: dict[str, Any] = {"before": before, "after": after, "populations": {}}
    for name, items in populations(base).items():
        rows = []
        for con, case, arm in items:
            b, a = run(con, sb, case, arm), run(con, sa, case, arm)
            rows.append({"case_id": case.case_id, "arm": arm, "before": b, "after": a,
                         "changed": {k for k in ("findings", "action", "sufficient", "missing") if b[k] != a[k]}})  # fmt: skip

        def inv(side: str) -> dict[str, int]:
            return {k: sum(bool(r[side]["violations"][k]) for r in rows) for k in ("T1", "T2", "T4", "T6")}

        report["populations"][name] = {
            "n": len(rows),
            "identical": sum(not r["changed"] for r in rows),
            "invariant_violations": {"before": inv("before"), "after": inv("after")},
            "actions": {s: dict(Counter(r[s]["action"] for r in rows)) for s in ("before", "after")},
            "sufficient": {s: sum(bool(r[s]["sufficient"]) for r in rows) for s in ("before", "after")},
            "transitions": dict(
                Counter(f"{r['before']['action']} -> {r['after']['action']}" for r in rows if r["changed"])
            ),
            "cases": [{**r, "changed": sorted(r["changed"])} for r in rows],
        }
    Path(path).write_text(json.dumps(report, indent=1, default=str) + "\n")
    sys.stdout.write(
        json.dumps(
            {
                k: {x: v[x] for x in ("n", "identical", "invariant_violations", "sufficient")}
                for k, v in report["populations"].items()
            },
            indent=1,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
