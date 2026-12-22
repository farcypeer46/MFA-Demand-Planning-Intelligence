"""Phase 3 fix5 offline checks (no API call, no next-week outcome, no blinding key). Writes evidence/*.json.

1. Every recorded AI answer replays under its own ruleset and is re-checked by verifiers 2.2 and 2.3 (diagnostic only).
2. FRN arms A and B on the 60 registered cases, and M5 arm B on 200 development cases: unchanged and accepted by 2.3.
3. Cost of a pilot and of the 60-case run with the cost cap of $0.025 per investigation.

Run from the repository root: PYTHONPATH=. python docs/phase3_fix5/scripts/offline_checks.py
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from mfa.investigation import history as h
from mfa.investigation import runner as rn
from mfa.investigation.settings import default_settings, settings_for
from mfa.investigation.tools import frn_open
from mfa.investigation.tools_m5 import detect_m5, m5_case, m5_open
from mfa.investigation.verification import verify
from mfa.model_validation.eval_investigation import _case, dry_run_costs

OLD = Path("docs/phase3_remediation")
OUT = Path("docs/phase3_fix5/evidence")
RECORDED = {
    "fix1-pilot1": OLD / "fix1/pilot1/live_ai_progress.jsonl",
    "fix1": OLD / "fix1/registered/live_ai_progress.jsonl",
    "fix2-pilot1": Path("docs/phase3_fix2/live/pilot1/live_ai_progress.jsonl"),
    "fix3-pilot1": Path("docs/phase3_fix3/live/pilot1/live_ai_progress.jsonl"),
    "fix4-pilot1": Path("docs/phase3_fix4/live/pilot1/live_ai_progress.jsonl"),
}
PARTS = 6  # the long jobs are split so that the script ends in about a minute
NEW_KINDS = {"finding_without_signal", "ruled_out_but_shown", "found_and_ruled_out"}


def recheck(exp: str, part: int, parts: int) -> list[dict[str, Any]]:
    s = default_settings()
    con, cases = frn_open(s), rn.load_frn_cases(s)
    out = []
    for line in RECORDED[exp].read_text().splitlines()[part::parts]:
        row = json.loads(line)
        if row["verification"] is None:
            continue
        case = _case(cases, row["case_id"])
        hist = h.replay_recorded(con, s, case, row)  # raises if anything differs from the recording
        assert hist.submission is not None and hist.report is not None
        reg = h.current_evidence(con, s, hist)
        old, new = (verify(hist.submission, reg, case, settings=settings_for(s, x)) for x in ("fix4", "fix5"))
        out.append(
            {
                "experiment": exp,
                "case_id": row["case_id"],
                "arm": row["arm"],
                "recorded": hist.report.state,
                "verifier_2_2": old.state,
                "verifier_2_3": new.state,
                "no_longer_failing": sorted(
                    {f"{f.kind}: {f.detail}" for f in old.failures}
                    - {f"{f.kind}: {f.detail}" for f in new.failures}
                ),
                "new_failures": [f"{f.kind}: {f.detail}" for f in new.failures if f.kind in NEW_KINDS],
            }
        )
    return out


def arms(dataset: str) -> dict[str, Any]:
    s = default_settings()
    old = settings_for(s, "fix4")
    if dataset == "FRN":
        con, cases = frn_open(s), rn.load_frn_cases(s)
        manifest = json.loads((OLD / "sampling_manifest.json").read_text())
        todo = [(_case(cases, x["case_id"]), arm) for x in manifest["live_ai_sample"] for arm in ("A", "B")]
    else:
        con = m5_open(s)
        todo = [(m5_case(r), "B") for _, r in detect_m5(con, s, (232, 260)).head(200).iterrows()]
    same, states, rejected = 0, Counter[str](), []
    for case, arm in todo:
        a, b = (rn.run_deterministic(con, x, case, arm) for x in (old, s))
        assert a.submission is not None and b.submission is not None and b.report is not None
        same += a.submission.model_dump() == b.submission.model_dump()
        states[b.report.state] += 1
        if b.report.state != "accepted":
            rejected.append([case.case_id, arm, [f"{f.kind}: {f.detail}" for f in b.report.failures]])
    return {
        "outputs": len(todo),
        "identical_to_fix4": same,
        "states_2_3": dict(states),
        "not_accepted": rejected,
    }


def cost(_: str) -> dict[str, Any]:
    s = default_settings()
    con, cases = frn_open(s), rn.load_frn_cases(s)
    manifest = json.loads((OLD / "sampling_manifest.json").read_text())
    model = json.loads((OLD / "dry_run_costs.json").read_text())["model_for_live_comparison"]
    x = settings_for(s, "fix5")
    dry = dry_run_costs(con, x, cases, manifest)[model]
    pilot = [json.loads(line) for line in RECORDED["fix4-pilot1"].read_text().splitlines()]
    mean = sum(r["cost_usd"] for r in pilot) / 5  # one case through both arms, measured in the fix4 pilot
    cons = dry["arm_C_conservative_mean"] + dry["arm_D_conservative_mean_capped"]
    cap = 2 * x.agent.per_case_cost_cap_usd
    return {
        "label": "ESTIMATED; expected = fix4 pilot mean per case, hard maximum = enforced cost cap for every investigation",
        **{
            name: {"expected": n * mean, "conservative": n * cons, "hard_maximum": n * cap}
            for name, n in (("pilot_5_cases", 5), ("registered_60_cases", 60))
        },
    }


def main() -> None:
    with ProcessPoolExecutor(6) as pool:
        jobs = [
            pool.submit(recheck, e, k, n)
            for e in RECORDED
            for n in [PARTS if e == "fix1" else 1]
            for k in range(n)
        ]
        frn, m5, c = pool.submit(arms, "FRN"), pool.submit(arms, "M5"), pool.submit(cost, "")
        rows = sorted(
            (r for j in jobs for r in j.result()), key=lambda r: (r["experiment"], r["case_id"], r["arm"])
        )
        parts = {"frn_deterministic": frn.result(), "m5_deterministic": m5.result(), "cost_usd": c.result()}
    summary = {
        "label": "MEASURED offline. Re-checks of recorded answers are diagnostics, not new AI evaluations.",
        "replayed": len(rows),
        "verifiers": {
            e: {
                v: dict(Counter(r[v] for r in rows if r["experiment"] == e))
                for v in ("recorded", "verifier_2_2", "verifier_2_3")
            }
            for e in RECORDED
        },
        "accepted_by_2_2_but_rejected_by_2_3": [
            r for r in rows if r["verifier_2_2"] != "rejected" and r["verifier_2_3"] == "rejected"
        ],
        "rejected_by_2_2_but_not_by_2_3": [
            r for r in rows if r["verifier_2_2"] == "rejected" and r["verifier_2_3"] != "rejected"
        ],
        **parts,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "recorded_answers.json").write_text(json.dumps(rows, indent=1) + "\n")
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    sys.stdout.write(json.dumps(summary, indent=1) + "\n")


if __name__ == "__main__":
    main()
