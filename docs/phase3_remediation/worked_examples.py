"""Phase 3 remediation: worked investigation examples (reviewer section 19). Deterministic arms only, no AI call.

Five registered FRN development-demonstration series (excluded from every evaluation sample) plus the top-priority
M5 development exception. For each: the reviewer's question, the evidence records that answer it (rendered from the
evidence registry, never typed), the arm A and arm B decision cards, and the sealed week w+1 replay.

Run: PYTHONPATH=. uv run python docs/phase3_remediation/worked_examples.py
Writes docs/phase3_remediation/worked_examples.md and worked_examples.json.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mfa.investigation import runner as rn
from mfa.investigation.cards import format_record, render_markdown
from mfa.investigation.settings import default_settings
from mfa.investigation.tools import frn_open
from mfa.investigation.tools_m5 import detect_m5, m5_case, m5_open

OUT = Path(__file__).parent
EXAMPLES: list[tuple[int, int, int, str, set[str]]] = [
    (
        781,
        151,
        5,
        "Did the sales decline begin before the availability deterioration?",
        {"first_decline_week", "first_availability_drop_week", "oos_share_change", "sales_ratio_to_baseline"},
    ),
    (
        704,
        23,
        7,
        "Was the decline shared with comparable stores in the same city?",
        {
            "peer_count",
            "peer_median_ratio",
            "peer_share_same_direction",
            "peer_ratio_iqr",
            "sales_ratio_to_baseline",
        },
    ),
    (
        771,
        860,
        9,
        "Several signals move at once: which explanations remain open, and what argues against each?",
        {
            "oos_share_change",
            "discount_depth_change",
            "activity_share_change",
            "peer_median_ratio",
            "sales_ratio_to_baseline",
            "holiday_days",
        },
    ),
    (
        406,
        677,
        5,
        "The decline is localized: does the exception threshold hide evidence that matters?",
        {
            "sales_ratio_to_baseline",
            "forecast_pct_error",
            "noise_band_abs_pct_error",
            "peer_median_ratio",
            "peer_share_same_direction",
            "oos_share_change",
        },
    ),
    (
        140,
        345,
        9,
        "Is the movement associated with a promotion change (association only, not cause)?",
        {
            "discount_depth_change",
            "activity_share_change",
            "sales_ratio_to_baseline",
            "anomalous_discount_days",
        },
    ),
]


def _example(con: Any, s: Any, case: Any, question: str, metrics: set[str]) -> dict[str, Any]:
    out: dict[str, Any] = {"case_id": case.case_id, "dataset": case.dataset, "question": question, "arms": {}}
    answer: list[str] = []
    for arm in ("A", "B"):
        r = rn.run_deterministic(con, s, case, arm, reveal=True)
        assert r.report is not None
        sub = r.report.accepted
        out["arms"][arm] = {
            "verification": r.report.state,
            "failures": r.report.counts(),
            "recommended_action": sub.recommended_action if sub else None,
            "evidence_sufficient": sub.evidence_sufficient if sub else None,
            "findings": [(f.finding, f.assessment) for f in sub.findings] if sub else [],
            "citations_checked": r.report.checked_citations,
            "reexecuted_calls": r.report.reexecuted_calls,
            "card_markdown": render_markdown(r.card, sub.rationale) if r.card and sub else "",
            "replay": r.outcome,
        }
        if arm == "B":  # arm B runs every tool; its registry answers the question
            seen = set()
            for rec in r.registry.records.values():
                key = (rec.metric, rec.location, rec.period_end, rec.origin)
                if rec.metric in metrics and key not in seen:
                    seen.add(key)
                    answer.append(f"{rec.evidence_id} [{rec.statement_class}] {format_record(rec)}")
    out["answer_evidence"] = answer
    return out


def _md(ex: dict[str, Any], n: int) -> list[str]:
    a, b = ex["arms"]["A"], ex["arms"]["B"]
    rep = b["replay"] or {}
    lines = [
        f"## Example {n}: {ex['case_id']} ({ex['dataset']})",
        "",
        f"**Question.** {ex['question']}",
        "",
        "**Evidence that answers it** (MEASURED; rendered from the evidence registry, ids re-executable):",
        *[f"- {x}" for x in ex["answer_evidence"]],
        "",
        "| | Arm A (single rule) | Arm B (rules + full evidence) |",
        "|---|---|---|",
        f"| Verification | {a['verification']} | {b['verification']} |",
        f"| Recommended next step | {a['recommended_action']} | {b['recommended_action']} |",
        f"| Evidence sufficient | {a['evidence_sufficient']} | {b['evidence_sufficient']} |",
        f"| Findings | {', '.join(f'{x} ({y})' for x, y in a['findings'])} | "
        f"{', '.join(f'{x} ({y})' for x, y in b['findings'])} |",
        f"| Citations checked / calls re-executed | {a['citations_checked']} / {a['reexecuted_calls']} | "
        f"{b['citations_checked']} / {b['reexecuted_calls']} |",
        "",
        "**Sealed replay, week w+1** (OBSERVED OUTCOME / SIMULATED DECISION; read only after the recommendation was "
        "sealed): "
        + (
            json.dumps(
                {
                    k: rep.get(k)
                    for k in (
                        "available",
                        "outcome_week",
                        "observed_sales",
                        "outcome_oos_share",
                        "censored",
                        "abs_errors",
                        "adopted_alternative",
                        "intervention_regret",
                    )
                },
                default=str,
            )
            if rep
            else "not available"
        ),
        "",
        "<details><summary>Arm B decision card</summary>",
        "",
        b["card_markdown"],
        "",
        "</details>",
        "",
    ]
    return lines


def main() -> None:
    s = default_settings()
    con = frn_open(s)
    cases = rn.load_frn_cases(s)
    examples = [_example(con, s, rn.find_case(cases, st, pr, wk), q, m) for st, pr, wk, q, m in EXAMPLES]
    con.close()
    mcon = m5_open(s)
    d = detect_m5(mcon, s, (232, 260))
    m5 = _example(
        mcon,
        s,
        m5_case(d.iloc[0]),
        "The highest-exposure M5 exception: is the movement explained, and should the planner intervene?",
        {
            "sales_ratio_to_baseline",
            "forecast_pct_error",
            "forecast_revision_pct",
            "uncertainty_exposure_usd",
            "estimated_stockout_store_days",
            "peer_median_ratio",
            "price_cut_weeks",
            "event_days",
        },
    )
    mcon.close()
    examples.append(m5)
    (OUT / "worked_examples.json").write_text(json.dumps(examples, indent=1, default=str))
    md = [
        "# Phase 3 worked investigation examples",
        "",
        "Generated by `docs/phase3_remediation/worked_examples.py` (deterministic arms A and B, no AI call). FRN "
        "examples are the five registered development-demonstration series, which are excluded from the human and "
        "live samples. FRN quantities are normalized; no money, physical units or lost sales. M5 availability is an "
        "ESTIMATE. Findings are hypotheses, never established causes.",
        "",
    ]
    for i, ex in enumerate(examples, 1):
        md += _md(ex, i)
    (OUT / "worked_examples.md").write_text("\n".join(md))


if __name__ == "__main__":
    main()
