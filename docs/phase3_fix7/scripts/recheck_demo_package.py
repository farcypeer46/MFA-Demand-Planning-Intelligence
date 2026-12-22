"""Re-check the recorded AI demonstrations with the current verifier (ruleset fix7, verifier 2.5). No API call.

The workspace reads its recorded demonstrations from docs/phase3_fix6/integration/demo_investigations.json. That file
was built under verifier 2.4 (docs/phase3_fix6/scripts/build_integration_package.py). This script keeps the original,
byte for byte, as demo_investigations_verifier_2_4.json and rewrites demo_investigations.json with the same four
recorded answers replayed and verified under the current rules, so the workspace shows the current result.

Same logic as the fix6 builder; differences:
- the expected result of each answer is read from the committed fix7 replay record
  (docs/phase3_fix7/evidence/replay_check_answers.json, column ``verifier_2_4``, whose totals are the 33 of 177 the fix7
  report gives for verifier 2.5) instead of being fixed in the code, and the script stops on any difference;
- a rejected answer's title says so; the rule-based (arm B) card is shown, as the workspace already does for rejections;
- pilot_current_verification.json is not rewritten (the workspace does not read it).

Run from the repository root (needs the FRN benchmark database, `make frn-build`):
    PYTHONPATH=. python docs/phase3_fix7/scripts/recheck_demo_package.py
"""

from __future__ import annotations

import shutil
import json
from pathlib import Path
from typing import Any

from mfa.investigation import history as h
from mfa.investigation import runner as rn
from mfa.investigation.assessments import assess
from mfa.investigation.cards import _duration_line, _line, _status_lines, format_record, render_markdown
from mfa.investigation.evidence import MISSING_INFO_LABELS
from mfa.investigation.rulesets import CURRENT_RULESET, VERIFIER_VERSIONS
from mfa.investigation.settings import default_settings
from mfa.investigation.tools import frn_open
from mfa.model_validation.eval_investigation import _case

OUT = Path("docs/phase3_fix6/integration")
ORIGINAL = OUT / "demo_investigations_verifier_2_4.json"
REPLAY = Path("docs/phase3_fix7/evidence/replay_check_answers.json")
PILOT = Path("docs/phase3_fix6/live/pilot/live_ai_progress.jsonl")
# S890 is left out: it cites the previous week's error for a finding about the exception week (accepted, but a poor example)
DEMOS = [
    (
        "FRN-S557-P374-W06",
        "D",
        "accepted",
        "Sales rose in one store while comparable stores did not; the agent asks for a local store check",
    ),
    (
        "FRN-S550-P291-W06",
        "D",
        "accepted",
        "A promotion and worse availability point different ways; the agent does not conclude and checks supply first",
    ),
    (
        "FRN-S709-P456-W04",
        "D",
        "accepted",
        "Sales fell as a deep discount shrank; the agent asks for promotion facts before any forecast change",
    ),
    (
        "FRN-S709-P456-W04",
        "C",
        "rejected",
        "REJECTED: the answer recommended a downward adjustment that none of its findings supports; the rule-based result is shown",
    ),
]
LABELS = {
    "recorded_investigation": "ai_answer, tool_trace: a genuine Claude answer recorded in the live pilot, not running now",
    "deterministic_answer": "follow_up, card, card_markdown: assembled by code from checked evidence; no model writes them",
    "live_execution": "none: live calls are off and nothing in this file calls a model",
}


def rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text().splitlines()]


def lines(reg: Any, ids: list[str]) -> list[dict[str, str]]:
    return [{"evidence_id": i, "text": format_record(reg.records[i])} for i in ids if i in reg.records]


def questions(reg: Any, case: Any, sub: Any, card: Any, s: Any) -> list[dict[str, Any]]:
    """Answers to the planner's follow-up questions. Built by code from the checked answer and evidence, not by a model."""
    a = assess(reg.records.values(), case, s.exceptions)
    avail, _, revisions = _status_lines(reg, a)
    duration = _duration_line(reg, a)
    censored = a.availability.status == "worsened" and case.direction == "down"
    could = {
        True: "Possibly. Availability got worse as sales fell, so recorded sales may understate demand.",
        False: "Not by a clear worsening: availability did not get clearly worse as sales fell.",
    }[censored]
    if case.direction == "up":
        could = "Sales rose. " + (
            "Availability improved, so part of the rise may be recovered supply."
            if a.availability.status == "improved"
            else "There is no clear improvement in availability that could go with the rise."
        )
    if a.availability.status in ("not_checked", "insufficient"):
        could = "Not known: availability was not checked or has too little data."
    found = [
        {
            "finding": f.finding,
            "assessment": f.assessment,
            "for": lines(reg, f.supporting_evidence),
            "against": lines(reg, f.contradicting_evidence),
        }
        for f in sub.findings
    ]
    out = [
        {"hypothesis": r.hypothesis, "evidence_against": lines(reg, r.evidence_against)}
        for r in sub.ruled_out
    ]
    text = lambda x: [] if x is None else [x.text]  # noqa: E731
    return [
        {"question": "Why did actual sales deviate from the forecast?", "answer": "No cause is proven. Findings and open hypotheses:",
         "items": [f"{f['finding']} ({f['assessment']})".replace("_", " ") for f in found]},
        {"question": "What supports this explanation?", "items": [{k: f[k] for k in ("finding", "for")} for f in found]},
        {"question": "What evidence contradicts it?",
         "items": [{k: f[k] for k in ("finding", "against")} for f in found if f["against"]], "ruled_out": out},
        {"question": "Could availability explain the deviation?", "answer": could, "items": [*text(avail), *text(duration)]},
        {"question": "Has the forecast already been adjusted?", "items": [x.text for x in revisions] or ["not checked"]},
        {"question": "What information is missing?", "items": [MISSING_INFO_LABELS[m] for m in sub.missing_information]
         or ["The agent named no missing information."]},
        {"question": "What should the planner investigate next?", "answer": card.recommended_next_step,
         "owner": card.suggested_business_owner, "approval_required": card.approval_required,
         "changes_if": card.conditions_that_change_it},
    ]  # fmt: skip


def main() -> None:
    s = default_settings()
    con, cases = frn_open(s), rn.load_frn_cases(s)
    manifest = json.loads(Path("docs/phase3_remediation/sampling_manifest.json").read_text())
    protected = {x["case_id"] for k in ("human_sample", "live_ai_sample") for x in manifest[k]}
    demos = []
    replay = json.loads(REPLAY.read_text())
    replay_rows = replay if isinstance(replay, list) else replay["answers"]
    current_by_key = {(r["case_id"], r["arm"]): r["verifier_2_4"] for r in replay_rows if r["experiment"] == "fix6-pilot"}
    assert s.ruleset == CURRENT_RULESET == "fix7", s.ruleset
    for cid, arm, _expected_under_2_4, title in DEMOS:
        assert cid not in protected, cid
        expected = current_by_key[(cid, arm)]
        row = next(r for r in rows(PILOT) if (r["case_id"], r["arm"]) == (cid, arm))
        case = _case(cases, cid)
        rep = h.recheck_recorded(con, s, case, row)  # raises if the recording does not reproduce
        sub, reg = rep.historical.submission, h.current_evidence(con, s, rep.historical)
        assert sub is not None
        ok = rep.currently_verified
        assert rep.current.state == expected, (cid, arm, rep.current.state, expected)
        if not ok and not title.startswith("REJECTED"):
            kinds = ", ".join(dict.fromkeys(f.kind.replace("_", " ") for f in rep.current.failures))
            title = f"REJECTED by verifier {VERIFIER_VERSIONS[s.ruleset]} ({kinds}); the rule-based result is shown"
        assert arm == "C" or sum(x.get("status") == "ok" for x in row["steps"]) >= 7, "no tool trace"
        shown = rep.display_card
        final = sub if ok else rn.run_deterministic(con, s, case, "B").submission
        assert final is not None
        demos.append(
            {
                "case_id": cid,
                "title": title,
                "dataset": "FRN (development case; normalized units, no $)",
                "product": case.product,
                "location": case.location,
                "period": f"{case.period_start}..{case.period_end}",
                "exception_codes": case.exception_codes,
                "source": "genuine recorded AI investigation",
                "recording": str(PILOT),
                "arm": arm,
                "arm_description": "Claude, chooses its own tools"
                if arm == "D"
                else "Claude, fixed evidence (no tool choice)",
                "model": row["model_requested"],
                "prompt_version": row["prompt_version"],
                "ruleset": row["ruleset"],
                "verifier_when_recorded": VERIFIER_VERSIONS[row["ruleset"]],
                "verification_when_recorded": row["verification"],
                "verifier_now": VERIFIER_VERSIONS[s.ruleset],
                "verification_now": rep.current.state,
                "failures_now": [f"{f.kind}: {f.detail}" for f in rep.current.failures],
                "decision_source": "ai" if ok else "arm_B_fallback",
                "tool_trace": [
                    {
                        "tool": x.get("tool"),
                        "status": x.get("status"),
                        "records": len(x.get("evidence_ids") or []),
                    }
                    for x in row["steps"]
                ],
                "ai_answer": sub.model_dump(),
                "cost_usd": row["cost_usd"],
                "latency_s": row["latency_s"],
                "recommended_action": final.recommended_action,
                "evidence_sufficient": final.evidence_sufficient,
                "card": shown.model_dump(),
                "card_markdown": render_markdown(shown, final.rationale),
                "follow_up_source": "deterministic, built by code; not a live chat",
                "follow_up": questions(reg, case, final, shown, s) if ok else [],
                "evidence": [
                    {"evidence_id": i, "text": _line(reg, "", [i]).text}
                    for i in dict.fromkeys(
                        i for f in sub.findings for i in (*f.supporting_evidence, *f.contradicting_evidence)
                    )
                    if i in reg.records
                ],
            }
        )
    target = OUT / "demo_investigations.json"
    if not ORIGINAL.exists():
        shutil.copyfile(target, ORIGINAL)  # keep the verifier 2.4 package byte for byte
    label = (
        "Development demonstrations chosen for illustration. Not evidence of overall performance. Re-checked offline "
        f"with verifier {VERIFIER_VERSIONS[s.ruleset]} (ruleset {s.ruleset}); no model was called. The verifier 2.4 "
        "package is kept as demo_investigations_verifier_2_4.json."
    )
    target.write_text(
        json.dumps(
            {"package_version": f"fix6-recordings-rechecked-{s.ruleset}", "label": label, "labels": LABELS,
             "source": "docs/phase3_fix7/scripts/recheck_demo_package.py", "investigations": demos},
            indent=1,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
