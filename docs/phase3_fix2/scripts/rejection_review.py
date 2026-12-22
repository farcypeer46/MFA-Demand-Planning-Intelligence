"""Phase 3 fix2: classify every newly rejected or repaired recorded answer, and re-check the extra scan findings.

Writes evidence/rejection_review.json and evidence/additional_findings.json. Results are per case, never per blinded
card, so no card is linked to an arm. Run from the repository root after offline_reevaluation.py.

Classes (one per answer, the most serious that applies):
  wrong_statement      the answer says or labels something the evidence contradicts, or that was never gathered
  threshold_short      peers are mixed, or availability rose by 7.5 to 15 points, but the answer gives a firmer label
                       than the registered threshold allows
  hypothesis_doubted   the only failures are hypotheses for which the answer itself cites more evidence against than
                       for. The registered rule rejects them; the answer does not assert them.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from mfa.investigation import history as h
from mfa.investigation import runner as rn
from mfa.investigation.settings import default_settings, settings_for
from mfa.investigation.tools import frn_open
from mfa.model_validation.eval_investigation import _case

OUT = Path("docs/phase3_fix2/evidence")
RECORDED = Path("docs/phase3_remediation/fix1/registered/live_ai_progress.jsonl")
CONTRADICTION = ("peer_evidence_contradiction: ", "availability_direction_contradiction: ")
PEER_ROWS = {
    "FRN-S96-P200-W08": [13],
    "FRN-S431-P17-W08": [31, 32],
    "FRN-S554-P129-W08": [36, 37],
    "FRN-S333-P835-W07": [43, 44],
    "FRN-S508-P473-W08": [74],
    "FRN-S391-P132-W08": [79, 81],
    "FRN-S90-P845-W07": [83, 84],
    "FRN-S436-P127-W08": [86],
    "FRN-S365-P122-W08": [90, 93],
}


def doubted(finding: dict[str, Any]) -> bool:
    against = len(finding.get("contradicting_evidence") or [])
    return finding["assessment"] == "unconfirmed_hypothesis" and against > len(finding["supporting_evidence"])


def failure_class(failure: str, findings: list[dict[str, Any]], delta: float) -> str:
    if failure.startswith("causal_assertion"):
        return "historical_repair"  # already repaired by verifier 1.0
    for prefix in CONTRADICTION:
        name = failure.removeprefix(prefix).split(" ")[0]
        if failure.startswith(prefix) and name in {f["finding"] for f in findings}:
            if all(doubted(f) for f in findings if f["finding"] == name):
                return "hypothesis_doubted"
            if failure.endswith("the peer pattern is mixed"):
                return "threshold_short"
            if name == "availability_deterioration" and delta / 2 <= float(failure.rsplit(" ", 1)[1]) < delta:
                return "threshold_short"
    return "wrong_statement"


def classify() -> dict[str, Any]:
    s = default_settings()
    raw = {(r["case_id"], r["arm"]): r for r in map(json.loads, RECORDED.read_text().splitlines())}
    rows = [
        r for r in json.loads((OUT / "recorded_ai_recheck.json").read_text()) if r["experiment"] == "fix1"
    ]
    out = []
    for r in rows:
        if r["historical_state"] == "rejected" or r["current_state"] == "accepted":
            continue
        findings = raw[r["case_id"], r["arm"]]["raw_submissions"][-1]["findings"]
        kinds = [failure_class(f, findings, s.exceptions.availability_delta) for f in r["current_failures"]]
        order = ("wrong_statement", "threshold_short", "hypothesis_doubted")
        out.append(
            {
                "case_id": r["case_id"],
                "arm": r["arm"],
                "current_state": r["current_state"],
                "class": next(c for c in order if c in kinds),
                "failures": dict(zip(r["current_failures"], kinds, strict=True)),
            }
        )
    base = sum(r["historical_state"] != "rejected" for r in rows)
    counts = Counter(x["class"] for x in out)
    return {
        "previously_accepted_or_repaired": base,
        "newly_rejected_or_repaired": len(out),
        "by_class": dict(counts),
        "by_class_and_arm": {a: dict(Counter(x["class"] for x in out if x["arm"] == a)) for a in ("C", "D")},
        "hypothesis_doubted_share_of_previously_accepted": counts["hypothesis_doubted"] / base,
        "answers": out,
    }


def firm_localized(sub: Any) -> bool:
    return any(
        f.finding == "localized_movement" and f.assessment != "unconfirmed_hypothesis" for f in sub.findings
    )


def additional() -> dict[str, Any]:
    s = default_settings()
    old = settings_for(s, "v1")
    con, cases = frn_open(s), rn.load_frn_cases(s)
    raw = [json.loads(x) for x in RECORDED.read_text().splitlines()]
    out: dict[str, Any] = {"firm_localized_label_while_peers_moved_10pct_or_more": []}
    for cid in [*PEER_ROWS, "FRN-S132-P489-W07", "FRN-S624-P244-W08"]:
        case = _case(cases, cid)
        before = [rn.run_deterministic(con, old, case, a) for a in ("A", "B")]
        after = [rn.run_deterministic(con, s, case, a) for a in ("A", "B")]
        b_sub, a_sub = [r.decision for r in before], [r.decision for r in after]
        b_card, a_card = [r.card for r in before], [r.card for r in after]
        for row in (r for r in raw if r["case_id"] == cid):
            r = h.recheck_recorded(con, s, case, row)
            b_sub.append(r.historical.decision or before[1].decision)
            a_sub.append(r.current.accepted or after[1].decision)
            b_card.append(r.historical.card or before[1].card)
            a_card.append(r.display_card)
        if cid in PEER_ROWS:
            recs = rn.evidence_package(con, s, case)
            out["firm_localized_label_while_peers_moved_10pct_or_more"].append(
                {
                    "case_id": cid,
                    "review_rows": PEER_ROWS[cid],
                    "peer_median_ratio": next(r.value for r in recs if r.metric == "peer_median_ratio"),
                    "outputs_before": sum(map(firm_localized, b_sub)),
                    "outputs_after": sum(map(firm_localized, a_sub)),
                }
            )
        elif cid.startswith("FRN-S132"):
            count = lambda cards: [len(c.alternative_actions) for c in cards if c is not None]  # noqa: E731
            out["alternatives_per_card_S132"] = {"before": count(b_card), "after": count(a_card)}
        else:
            acts = lambda subs: sum("adjustment" in x.recommended_action for x in subs)  # noqa: E731
            out["adjustment_reviews_S624"] = {"before": acts(b_sub), "after": acts(a_sub)}
    return out


def main() -> None:
    result, extra = classify(), additional()
    (OUT / "rejection_review.json").write_text(json.dumps(result, indent=1) + "\n")
    (OUT / "additional_findings.json").write_text(json.dumps(extra, indent=1) + "\n")
    shown = {k: v for k, v in result.items() if k != "answers"}
    sys.stdout.write(json.dumps({**shown, **extra}, indent=1) + "\n")


if __name__ == "__main__":
    main()
