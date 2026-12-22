"""Phase 3 fix3 offline checks (no API call, no next-week outcome, no blinding key). Writes evidence/*.json.

1. Every recorded AI answer replays under the ruleset it was recorded with, and is re-checked by verifiers 2.0 and 2.1.
2. FRN arms A and B: findings and actions equal those of fix2 on the 60 registered cases.
3. M5 arm B on the 200 highest-priority development cases: before (fix2) and after (fix3 peer rule).
4. Proposed semantic correction (NOT implemented): which recorded answers it would change.
5. Cost of the pilot and the 60-case run with 8,192 output tokens per request.

Run from the repository root: PYTHONPATH=. python docs/phase3_fix3/scripts/offline_checks.py
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from mfa.ai_agents.llm import cost_usd
from mfa.investigation import history as h
from mfa.investigation import runner as rn
from mfa.investigation.settings import default_settings, settings_for
from mfa.investigation.tools import frn_open
from mfa.investigation.tools_m5 import detect_m5, m5_case, m5_open
from mfa.investigation.verification import verify
from mfa.model_validation.eval_investigation import _case, dry_run_costs

OLD = Path("docs/phase3_remediation")
OUT = Path("docs/phase3_fix3/evidence")
RECORDED = {
    "v1": OLD / "live_ai_progress.jsonl",
    "fix1-pilot1": OLD / "fix1/pilot1/live_ai_progress.jsonl",
    "fix1": OLD / "fix1/registered/live_ai_progress.jsonl",
    "fix2-pilot1": Path("docs/phase3_fix2/live/pilot1/live_ai_progress.jsonl"),
}
DOUBTED = (
    "availability_deterioration",
    "availability_improvement",
    "localized_movement",
    "widespread_movement",
)
TEXT_KINDS = {
    "digits_in_free_text",
    "causal_assertion_in_free_text",
    "instruction_in_free_text",
    "zero_claim_contradicted",
    "unsupported_conclusion_in_free_text",
    "unsupported_factual_statement",
}


def write(name: str, obj: Any) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(obj, indent=1, default=str) + "\n")


def doubted(f: Any) -> bool:
    """The answer lists the finding only as an unconfirmed hypothesis and cites more evidence against than for it."""
    return f.assessment == "unconfirmed_hypothesis" and len(f.contradicting_evidence) > len(
        f.supporting_evidence
    )


def recheck(exp: str) -> list[dict[str, Any]]:
    s = default_settings()
    con, cases = frn_open(s), rn.load_frn_cases(s)
    out = []
    for line in RECORDED[exp].read_text().splitlines():
        row = json.loads(line)
        rec: dict[str, Any] = {"experiment": exp, "case_id": row["case_id"], "arm": row["arm"]}
        if row["verification"] is None:
            out.append(rec | {"recorded": None, "status": row["status"]})
            continue
        case = _case(cases, row["case_id"])
        hist = h.replay_recorded(con, s, case, row)  # raises if anything differs
        sub = hist.submission
        assert sub is not None and hist.report is not None
        reg = h.current_evidence(con, s, hist)
        v20 = verify(sub, reg, case, settings=settings_for(s, "fix2"))
        v21 = verify(sub, reg, case, settings=s)
        # proposal: a doubted hypothesis is not an assertion. It is taken out of the findings before the check
        kept = [f for f in sub.findings if not (f.finding in DOUBTED and doubted(f))]
        alone = {f.finding for f in sub.findings} - {f.finding for f in kept}
        trial = verify(sub.model_copy(update={"findings": kept}), reg, case, settings=s)
        out.append(
            rec
            | {
                "recorded": hist.report.state,
                "verifier_2_0": v20.state,
                "verifier_2_1": v21.state,
                "failures_2_1": [f"{f.kind}: {f.detail}" for f in v21.failures],
                "doubted_hypotheses": sorted(alone),
                "proposal": trial.state,
                "proposal_failures": [f.kind for f in trial.failures if f.kind not in TEXT_KINDS],
            }
        )
    return out


def frn_arms(_: str) -> dict[str, Any]:
    s = default_settings()
    old = settings_for(s, "fix2")
    con, cases = frn_open(s), rn.load_frn_cases(s)
    ids = [x["case_id"] for x in json.loads((OLD / "sampling_manifest.json").read_text())["live_ai_sample"]]
    same = states = 0
    durations: Counter[str] = Counter()
    for cid in ids:
        case = _case(cases, cid)
        for arm in ("A", "B"):
            a, b = (rn.run_deterministic(con, x, case, arm) for x in (old, s))
            assert a.submission is not None and b.submission is not None and b.report is not None
            skip = {"stated_facts"}
            same += a.submission.model_dump(exclude=skip) == b.submission.model_dump(exclude=skip)
            states += b.report.state == "accepted"
            if arm == "B" and b.submission.stated_facts is not None:
                durations[str(b.submission.stated_facts.stockout_duration)] += 1
    return {
        "outputs": 2 * len(ids),
        "identical_to_fix2_apart_from_the_duration_statement": same,
        "accepted_by_verifier_2_1": states,
        "stockout_duration_in_the_60_cases": dict(durations),
    }


def m5(_: str) -> dict[str, Any]:
    s = default_settings()
    old = settings_for(s, "fix2")
    con = m5_open(s)
    detected = detect_m5(con, s, (232, 260))
    rows = []
    for _i, r in detected.head(200).iterrows():
        case = m5_case(r)
        row: dict[str, Any] = {
            "case_id": case.case_id,
            "codes": case.exception_codes,
            "direction": case.direction,
        }
        for name, x in (("before", old), ("after", s)):
            res = rn.run_deterministic(con, x, case, "B")
            assert res.submission is not None and res.report is not None
            assert res.submission.stated_facts is not None
            row[name] = {
                "state": res.report.state,
                "findings": [[f.finding, f.assessment] for f in res.submission.findings],
                "action": res.submission.recommended_action,
                "evidence_sufficient": res.submission.evidence_sufficient,
                "peers": res.submission.stated_facts.peer_pattern,
            }
        n = next(v for v in res.registry.records.values() if v.metric == "peer_count")
        rows.append(row | {"eligible_regions": n.value})
    write("m5_before_after.json", rows)

    def count(name: str, f: Any) -> dict[str, int]:
        return dict(Counter(str(f(r[name])) for r in rows).most_common())

    def has(name: str) -> int:
        return sum("insufficient_evidence" in {f[0] for f in r[name]["findings"]} for r in rows)

    return {
        "detected": len(detected),
        "compared": len(rows),
        "eligible_regions": dict(Counter(r["eligible_regions"] for r in rows)),
        "states": {k: count(k, lambda x: x["state"]) for k in ("before", "after")},
        "insufficient_evidence_finding": {k: has(k) for k in ("before", "after")},
        "evidence_sufficient": {k: count(k, lambda x: x["evidence_sufficient"]) for k in ("before", "after")},
        "actions": {k: count(k, lambda x: x["action"]) for k in ("before", "after")},
        "peer_status_after": count("after", lambda x: x["peers"]),
        "action_changes": dict(
            Counter(
                f"{r['before']['action']} -> {r['after']['action']}"
                for r in rows
                if r["before"]["action"] != r["after"]["action"]
            ).most_common()
        ),
        "findings_after": dict(
            Counter(f"{f[0]} ({f[1]})" for r in rows for f in r["after"]["findings"]).most_common()
        ),
        "sufficient_without_any_non_peer_finding": sum(
            r["after"]["evidence_sufficient"]
            and not {f[0] for f in r["after"]["findings"]}
            - {"regional_movement_shared", "regional_movement_not_shared"}
            for r in rows
        ),
    }


def cost(_: str) -> dict[str, Any]:
    s = default_settings()
    con, cases = frn_open(s), rn.load_frn_cases(s)
    manifest = json.loads((OLD / "sampling_manifest.json").read_text())
    model = json.loads((OLD / "dry_run_costs.json").read_text())["model_for_live_comparison"]
    dry = {e: dry_run_costs(con, settings_for(s, e), cases, manifest)[model] for e in ("fix2", "fix3")}
    pilot = [json.loads(x) for x in RECORDED["fix2-pilot1"].read_text().splitlines()]
    out: dict[str, Any] = {
        "label": "ESTIMATED; expected = fix2 pilot cost, plus output up to the new limit where cut off"
    }
    totals = {"expected": 0.0, "conservative": 0.0}
    for arm in ("C", "D"):
        got = [r for r in pilot if r["arm"] == arm]
        extra = cost_usd(model, 0, 4096)  # a cut-off answer may now use the whole larger limit
        mean = sum(r["cost_usd"] + (extra if r["status"] == "truncated" else 0) for r in got) / len(got)
        key = "arm_C_conservative_mean" if arm == "C" else "arm_D_conservative_mean_capped"
        out[arm] = {
            "expected_mean": mean,
            "conservative_mean_fix2": dry["fix2"][key],
            "conservative_mean": dry["fix3"][key],
        }
        totals["expected"] += mean
        totals["conservative"] += dry["fix3"][key]
    for name, n in (("pilot_5_cases", 5), ("registered_60_cases", 60)):
        out[name] = {k: n * v for k, v in totals.items()}
    return out


def main() -> None:
    with ProcessPoolExecutor(5) as pool:
        jobs = [pool.submit(recheck, e) for e in RECORDED]
        a, b, c = pool.submit(frn_arms, ""), pool.submit(m5, ""), pool.submit(cost, "")
        rows = [r for j in jobs for r in j.result()]
        parts = {"frn_deterministic": a.result(), "m5": b.result(), "cost_usd": c.result()}
    write("recorded_answers.json", rows)
    seen = [r for r in rows if r["recorded"] is not None]
    reg = [r for r in seen if r["experiment"] == "fix1" and r["recorded"] != "rejected"]
    changed = [r for r in seen if r["verifier_2_1"] == "rejected" and r["proposal"] != "rejected"]
    summary = {
        "label": "MEASURED offline. Verifier re-checks of recorded answers are diagnostics, not new AI evaluations.",
        "replay": {"answers_with_a_valid_submission": len(seen), "reproduced": len(seen)},
        "verifiers": {
            e: {
                v: dict(Counter(r[v] for r in seen if r["experiment"] == e))
                for v in ("recorded", "verifier_2_0", "verifier_2_1")
            }
            for e in RECORDED
        },
        "changed_by_2_1": [r for r in seen if r["verifier_2_0"] != r["verifier_2_1"]],
        "doubted_hypothesis_proposal": {
            "previously_accepted_fix1_answers": len(reg),
            "rejected_by_2_1": sum(r["verifier_2_1"] == "rejected" for r in reg),
            "rejected_by_2_1_but_not_by_the_proposal": len([r for r in changed if r in reg]),
            "answers": [
                [r["experiment"], r["case_id"], r["arm"], r["doubted_hypotheses"], r["proposal"]]
                for r in changed
            ],
        },
        **parts,
    }
    write("summary.json", summary)
    sys.stdout.write(json.dumps(summary, indent=1) + "\n")


if __name__ == "__main__":
    main()
