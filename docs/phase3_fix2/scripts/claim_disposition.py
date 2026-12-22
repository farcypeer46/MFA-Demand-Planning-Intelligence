"""Phase 3 fix2: is each of the 24 confirmed claims closed? Writes evidence/claim_disposition.json.

For each claim the check looks at ALL FOUR outputs of the case (arms A, B, C, D) before and after, with predicates written
independently of the verifier (raw values and literal phrases). It never links a blinded card to an arm, so it neither
needs nor rebuilds the blinding key. "After" = what may be shown now: the corrected card, or the arm B fallback.

Run from the repository root: python docs/phase3_fix2/scripts/claim_disposition.py
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from mfa.investigation import history as h
from mfa.investigation import runner as rn
from mfa.investigation.settings import default_settings, settings_for
from mfa.investigation.tools import frn_open
from mfa.model_validation.eval_investigation import _case

Sub = Any
Values = dict[str, float | None]


def has(sub: Sub, finding: str) -> bool:
    return any(f.finding == finding for f in sub.findings)


def says(pattern: str) -> Callable[[Sub, Values], bool]:
    return lambda sub, v: re.search(pattern, sub.rationale, re.IGNORECASE) is not None


def worse_but_improved(sub: Sub, v: Values) -> bool:
    return (v["change"] or 0) < 0 and (
        has(sub, "availability_deterioration") or "availability worsened" in sub.rationale.lower()
    )


def responding_but_not_toward(sub: Sub, v: Values) -> bool:
    prev, latest, sales = v["prev"], v["latest"], v["sales"]
    assert prev is not None and latest is not None and sales is not None
    return has(sub, "forecast_revision_already_responding") and abs(latest - sales) >= abs(prev - sales)


def local_but_peers_moved(sub: Sub, v: Values) -> bool:
    return has(sub, "localized_movement") and (v["peers"] or 1) <= 0.9


TIMING = r"late-week|early in the week|late in the (latest )?week|end of the week"
NOT_REVISED = r"forecast (stayed near its prior level and )?was not revised|moved toward the latest level"
# (row of the supplementary AI review, severity, category, case, claim, predicate)
CLAIMS: list[tuple[int, str, str, str, str, Callable[[Sub, Values], bool]]] = [
    (39, "High", "A", "FRN-S544-P670-W08", "availability worse", worse_but_improved),
    (42, "High", "A", "FRN-S333-P835-W07", "availability worse", worse_but_improved),
    (45, "High", "A", "FRN-S333-P835-W07", "availability worse", worse_but_improved),
    (46, "High", "A", "FRN-S305-P797-W07", "availability worse", worse_but_improved),
    (49, "High", "A", "FRN-S305-P797-W07", "availability worse", worse_but_improved),
    (47, "High", "C", "FRN-S305-P797-W07", "forecast already responding", responding_but_not_toward),
    (38, "Medium", "A", "FRN-S544-P670-W08", "availability worse", worse_but_improved),
    (95, "Medium", "A", "FRN-S68-P76-W07", "availability worse", worse_but_improved),
    (37, "Medium", "B", "FRN-S554-P129-W08", "stockouts early in the week", says(TIMING)),
    (99, "Medium", "B", "FRN-S263-P201-W07", "stockouts late in the week", says(TIMING)),
    (106, "Medium", "B", "FRN-S132-P489-W07", "stockouts late in the week", says(TIMING)),
    (108, "Medium", "B", "FRN-S132-P489-W07", "stockouts late in the week", says(TIMING)),
    (43, "Medium", "C", "FRN-S333-P835-W07", "forecast was not revised", says(NOT_REVISED)),
    (54, "Medium", "C", "FRN-S145-P556-W08", "forecast was not revised", says(NOT_REVISED)),
    (6, "Medium", "D", "FRN-S672-P129-W07", "localized", local_but_peers_moved),
    (11, "Medium", "D", "FRN-S96-P200-W08", "localized", local_but_peers_moved),
    (
        6,
        "Medium",
        "E",
        "FRN-S672-P129-W07",
        "censored rather than lower demand",
        says("rather than lower demand"),
    ),
    (90, "Medium", "E", "FRN-S365-P122-W08", "availability ruled out", says("availability does not explain")),
    (54, "Low", "B", "FRN-S145-P556-W08", "stockouts late in the week", says(TIMING)),
    (56, "Low", "B", "FRN-S145-P556-W08", "stockouts late in the week", says(TIMING)),
    (52, "Low", "D", "FRN-S42-P309-W08", "localized", local_but_peers_moved),
    (21, "Low", "E", "FRN-S22-P541-W07", "availability ruled out", says("availability does not explain")),
    (56, "Low", "E", "FRN-S145-P556-W08", "promotion-driven spike", says("promotion-driven")),
    (22, "Low", "F", "FRN-S624-P244-W08", "zero stockout hours", says("stockout hours were zero")),
]


def raw_values(records: list[Any], case: Any) -> Values:
    def one(metric: str, tool: str | None = None, target_next: bool = False) -> float | None:
        hits = [r for r in records if r.metric == metric and (tool is None or r.tool == tool)]
        hits = [
            r
            for r in hits
            if ((r.target_period or "") > case.period_end if target_next else r.period_end == case.period_end)
        ]
        return hits[-1].value if hits else None

    cmp = "compare_forecast_versions"
    return {
        "change": one("oos_share_change"),
        "sales": one("weekly_sales"),
        "prev": one("forecast_lag2", cmp, True),
        "latest": one("forecast_lag1", cmp, True),
        "peers": one("peer_median_ratio"),
    }


def main() -> None:
    s = default_settings()
    old = settings_for(s, "v1")
    con = frn_open(s)
    cases = rn.load_frn_cases(s)
    rows = [
        json.loads(x)
        for x in Path("docs/phase3_remediation/fix1/registered/live_ai_progress.jsonl")
        .read_text()
        .splitlines()
    ]
    before: dict[str, list[Sub]] = {}
    after: dict[str, list[Sub]] = {}
    values: dict[str, Values] = {}
    for cid in sorted({c[3] for c in CLAIMS}):
        case = _case(cases, cid)
        values[cid] = raw_values(rn.evidence_package(con, old, case), case)
        det_old = {a: rn.run_deterministic(con, old, case, a).decision for a in ("A", "B")}
        det_new = {a: rn.run_deterministic(con, s, case, a).decision for a in ("A", "B")}
        before[cid], after[cid] = list(det_old.values()), list(det_new.values())
        for row in (r for r in rows if r["case_id"] == cid):
            r = h.recheck_recorded(con, s, case, row)
            before[cid].append(r.historical.decision or det_old["B"])
            after[cid].append(r.current.accepted or det_new["B"])
    out = []
    for review_row, severity, category, cid, claim, pred in CLAIMS:
        b = sum(pred(x, values[cid]) for x in before[cid])
        a = sum(pred(x, values[cid]) for x in after[cid])
        out.append(
            {
                "review_row": review_row,
                "severity": severity,
                "category": category,
                "case_id": cid,
                "claim": claim,
                "outputs_with_claim_before": b,
                "outputs_with_claim_after": a,
                "closed": b > 0 and a == 0,
            }
        )
    Path("docs/phase3_fix2/evidence/claim_disposition.json").write_text(json.dumps(out, indent=1) + "\n")
    for x in out:
        sys.stdout.write(
            f"{x['review_row']:>4} {x['severity']:<6} {x['category']} {x['case_id']} {x['claim']:<34} "
            f"{x['outputs_with_claim_before']} -> {x['outputs_with_claim_after']} {x['closed']}\n"
        )
    sys.stdout.write(f"closed {sum(x['closed'] for x in out)} of {len(out)}\n")


if __name__ == "__main__":
    main()
