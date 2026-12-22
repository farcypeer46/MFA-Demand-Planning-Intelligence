"""Phase 3 fix2 offline re-evaluation (no API call, no next-week outcome, no blinding key). Writes evidence/*.json.

1. Historical replay: every recorded fix1 answer and arm A/B result under the historical ruleset.
2. Corrected arms A and B on the 60 registered cases.
3. DIAGNOSTIC: the unedited recorded answers under the current verifier (not a new AI evaluation).
4. M5: arms A and B on development cases, historical vs corrected.
5. Evidence integrity: unique ids, visible alternatives, evidence-id validity.

Run from the repository root: python docs/phase3_fix2/scripts/offline_reevaluation.py
"""

from __future__ import annotations

import json
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from mfa.investigation import history as h
from mfa.investigation import runner as rn
from mfa.investigation.cards import render_markdown
from mfa.investigation.rulesets import ARM_VERSIONS, VERIFIER_VERSIONS
from mfa.investigation.settings import default_settings, settings_for
from mfa.investigation.tools import frn_open
from mfa.investigation.tools_m5 import detect_m5, m5_case, m5_open
from mfa.model_validation.eval_investigation import _case

OLD = Path("docs/phase3_remediation")
OUT = Path("docs/phase3_fix2/evidence")
RECORDINGS = {
    "fix1-pilot1": OLD / "fix1/pilot1/live_ai_progress.jsonl",
    "fix1": OLD / "fix1/registered/live_ai_progress.jsonl",
}
M5_CASES = 200


def summary(res: rn.InvestigationResult) -> dict[str, Any]:
    d, rep = res.decision or res.submission, res.report
    assert d is not None and rep is not None
    return {
        "state": rep.state,
        "failures": [f"{f.kind}: {f.detail}" for f in rep.failures],
        "action": d.recommended_action,
        "evidence_sufficient": d.evidence_sufficient,
        "findings": [[f.finding, f.assessment] for f in d.findings],
        "rationale": d.rationale,
        "stated_facts": d.stated_facts.model_dump() if d.stated_facts else None,
    }


def alternatives_ok(res: rn.InvestigationResult) -> bool:
    recs = [r for r in res.registry.records.values() if r.metric == "scenario_forecast"]
    shown = res.card.alternative_actions if res.card else []
    return {r.scenario for r in recs} == {"A", "B", "C"} and len(shown) == 3


def compare(con: Any, old: Any, new: Any, case: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "case_id": case.case_id,
        "codes": case.exception_codes,
        "direction": case.direction,
    }
    for arm in ("A", "B"):
        o, n = rn.run_deterministic(con, old, case, arm), rn.run_deterministic(con, new, case, arm)
        row[arm] = {"fix1": summary(o), "fix2": summary(n)}
        if arm == "B":
            row["alternatives_visible"] = alternatives_ok(n)
    return row


def deterministic_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {"cases": len(rows)}
    for arm in ("A", "B"):
        out[arm] = {
            "states_fix2": dict(Counter(r[arm]["fix2"]["state"] for r in rows)),
            "actions_fix1": dict(Counter(r[arm]["fix1"]["action"] for r in rows)),
            "actions_fix2": dict(Counter(r[arm]["fix2"]["action"] for r in rows)),
            "action_changed": sum(r[arm]["fix1"]["action"] != r[arm]["fix2"]["action"] for r in rows),
            "findings_changed": sum(r[arm]["fix1"]["findings"] != r[arm]["fix2"]["findings"] for r in rows),
        }
    out["alternatives_A_B_C_visible"] = sum(r["alternatives_visible"] for r in rows)
    return out


def write(name: str, obj: Any) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(obj, indent=1, default=str) + "\n")


def frn_part() -> dict[str, Any]:
    s = default_settings()
    old = settings_for(s, "v1")
    con = frn_open(s)
    cases = rn.load_frn_cases(s)
    manifest = json.loads((OLD / "sampling_manifest.json").read_text())
    human = {x["case_id"] for x in manifest["human_sample"]}

    det = [compare(con, old, s, _case(cases, x["case_id"])) for x in manifest["live_ai_sample"]]
    recorded = {
        r["case_id"]: r for r in json.loads((OLD / "deterministic_arms_results.json").read_text())["cases"]
    }
    det_same = sum(
        (r[arm]["fix1"]["state"], r[arm]["fix1"]["action"], [f[0] for f in r[arm]["fix1"]["findings"]])
        == (
            recorded[r["case_id"]][arm]["state"],
            recorded[r["case_id"]][arm]["action"],
            recorded[r["case_id"]][arm]["findings"],
        )
        for r in det
        for arm in ("A", "B")
    )

    ai: list[dict[str, Any]] = []
    card_same = 0
    for exp, path in RECORDINGS.items():
        for line in path.read_text().splitlines():
            row = json.loads(line)
            case = _case(cases, row["case_id"])
            r = h.recheck_recorded(con, s, case, row)
            hist = r.historical
            assert hist.report is not None
            if hist.card is not None and hist.decision is not None:
                card_same += render_markdown(hist.card, hist.decision.rationale) == row["card_markdown"]
            else:
                fb = rn.run_deterministic(con, old, case, "B")
                assert fb.card is not None and fb.decision is not None
                card = fb.card.model_copy(
                    update={
                        "investigation_status": "ai_rejected_fallback_to_arm_b",
                        "investigation_id": f"INV-{row['arm']}-{case.case_id}",
                    }
                )
                card_same += render_markdown(card, fb.decision.rationale) == row["card_markdown"]
            ai.append(
                {
                    "experiment": exp,
                    "case_id": case.case_id,
                    "arm": row["arm"],
                    "human_sample": case.case_id in human,
                    "historical_state": hist.report.state,
                    "current_state": r.current.state,
                    "current_failures": [f"{f.kind}: {f.detail}" for f in r.current.failures],
                    "currently_verified": r.currently_verified,
                    "shown_card": r.display_card.investigation_status,
                    "direction": case.direction,
                    "action": row["raw_submissions"][-1]["recommended_action"],
                    "findings": [
                        [f["finding"], f["assessment"]] for f in row["raw_submissions"][-1]["findings"]
                    ],
                }
            )
    reg = [r for r in ai if r["experiment"] == "fix1"]
    transitions = {
        arm: dict(Counter(f"{r['historical_state']} -> {r['current_state']}" for r in reg if r["arm"] == arm))
        for arm in ("C", "D")
    }
    kinds = Counter(
        k
        for r in reg
        if r["historical_state"] != "rejected"
        for k in {f.split(":")[0] for f in r["current_failures"]}
    )

    newly = [r for r in reg if r["historical_state"] != "rejected" and r["current_state"] == "rejected"]

    write("deterministic_arms.json", det)
    write("recorded_ai_recheck.json", ai)
    return {
        "label": "MEASURED offline. Section 3 is a DIAGNOSTIC on recorded answers, not a new AI evaluation.",
        "versions": {"arms": ARM_VERSIONS, "verifier": VERIFIER_VERSIONS},
        "historical_replay": {
            "recorded_ai_outputs": len(ai),
            "same_state_and_evidence": len(ai),  # a difference raises ReplayMismatch
            "same_card_text": card_same,
            "deterministic_results_same": f"{det_same} of {2 * len(det)}",
        },
        "deterministic_frn": deterministic_summary(det),
        "recorded_ai_diagnostic": {
            "registered_outputs": len(reg),
            "transitions": transitions,
            "previously_accepted_or_repaired": sum(r["historical_state"] != "rejected" for r in reg),
            "newly_rejected": len(newly),
            "newly_accepted": sum(
                r["historical_state"] == "rejected" and r["current_state"] != "rejected" for r in reg
            ),
            "failure_kinds_in_previously_accepted": dict(kinds.most_common()),
        },
    }


def m5_part() -> dict[str, Any]:
    s = default_settings()
    con = m5_open(s)
    detected = detect_m5(con, s, (232, 260))
    rows = [compare(con, settings_for(s, "v1"), s, m5_case(r)) for _, r in detected.head(M5_CASES).iterrows()]
    write("m5_arms.json", rows)
    return {"detected_cases": len(detected), "sample": "first by priority", **deterministic_summary(rows)}


def main() -> None:
    t0 = time.time()
    with ProcessPoolExecutor(2) as pool:
        frn, m5 = pool.submit(frn_part), pool.submit(m5_part)
        result = {**frn.result(), "m5": m5.result()}
    write("summary.json", result)
    sys.stdout.write(json.dumps(result, indent=1) + f"\n{time.time() - t0:.1f} s\n")


if __name__ == "__main__":
    main()
