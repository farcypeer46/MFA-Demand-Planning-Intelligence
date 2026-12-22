"""Root-Cause eval on injected cases: rule-based baseline always; the Claude agent when an LLM mode is available."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from mfa.feature_engineering.arrays import arrays_from_snapshot
from mfa.frames import rows
from mfa.model_validation.inject import CAUSES, Case, build_cases, write_case_db
from mfa.planning_outputs.analytics import rule_based_cause

# Sonnet tool loop: ~5 turns, cached system prompt; used only for the ask-before-$2 estimate.
EST_INPUT_TOKENS_PER_CASE, EST_OUTPUT_TOKENS_PER_CASE = 20000, 2000


def classification_metrics(truth: list[str], pred: list[str]) -> dict[str, Any]:
    """Top-1 accuracy, macro F1 over the cause list, per-cause recall and the confusion matrix."""
    t, p = np.array(truth), np.array(pred)
    f1s, recall = [], {}
    for c in CAUSES:
        tp = int(((p == c) & (t == c)).sum())
        fp = int(((p == c) & (t != c)).sum())
        fn = int(((p != c) & (t == c)).sum())
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        if (t == c).any():
            f1s.append(2 * prec * rec / (prec + rec) if prec + rec else 0.0)
            recall[c] = rec
    conf = pd.crosstab(pd.Series(t, name="truth"), pd.Series(p, name="pred")).reindex(
        index=CAUSES, columns=CAUSES, fill_value=0
    )
    return {
        "cases": len(t),
        "top1_accuracy": float((t == p).mean()) if len(t) else float("nan"),
        "macro_f1": float(np.mean(f1s)) if f1s else float("nan"),
        "recall_by_cause": recall,
        "confusion": conf,
    }


def make_cases(
    sw: pd.DataFrame,
    cal: pd.DataFrame,
    as_of: int,
    per_cause: int,
    seed: int,
    prefix: str,
    db_path: Path,
) -> tuple[list[Case], Any]:
    """Inject into the as-of snapshot `sw` (store.case_frame at `as_of`), write the agent's DuckDB copy, and return
    cases + arrays for the rule baseline. Both see only what was known at the as-of week (ADR-016/017)."""
    sw2, cal2, cases = build_cases(sw, cal, as_of, per_cause, seed, prefix)
    write_case_db(db_path, sw2, cal2, cases, as_of)
    return cases, arrays_from_snapshot(sw2, cal2, as_of - 1)


def rule_baseline(cases: list[Case], arr: Any) -> list[str]:
    pos = {(r.item_id, r.state_id): i for i, r in enumerate(rows(arr.keys))}
    return [rule_based_cause(arr, pos[(c.item_id, c.state_id)], c.as_of_week_idx - 1) for c in cases]


def run_agent(cases: list[Case], db_path: Path, agent: Any, sql_factory: Any) -> pd.DataFrame:
    """Investigate every case; record raw cause, gate status and citation checks."""
    rows = []
    for c in cases:
        sql = sql_factory(db_path)
        row = {
            "exception_id": c.case_id,
            "item_id": c.item_id,
            "state_id": c.state_id,
            "rule": "review",
            "as_of_week_idx": c.as_of_week_idx,
        }
        vf, meta = agent.investigate(row, sql)
        n_cit = len(vf.checks)
        n_ok = sum(ch.supported for ch in vf.checks)
        rows.append(
            {
                "case_id": c.case_id,
                "truth": c.cause,
                "agent_raw": vf.finding.cause if vf.finding else None,
                "agent_gated": vf.finding.cause if vf.finding and not vf.blocked else None,
                "status": vf.status,
                "citations": n_cit,
                "citations_supported": n_ok,
                "unsupported_claim": n_cit > n_ok or bool(vf.uncited_numbers),
                "uncited_numbers": " ".join(vf.uncited_numbers),
                "finding_json": vf.finding.model_dump_json() if vf.finding else None,
                "cost_usd": meta.cost_usd if meta else 0.0,
                "latency_s": meta.latency_s if meta else 0.0,
            }
        )
    return pd.DataFrame(rows)


def stratified(cases: list[Case], n: int) -> list[Case]:
    """Pick up to n cases round-robin across causes (in CAUSES order), so every cause is tested even on a small,
    budget-capped agent run. Within a cause, cases keep their generated order."""
    by: dict[str, list[Case]] = {c: [x for x in cases if x.cause == c] for c in CAUSES}
    out: list[Case] = []
    i = 0
    while len(out) < n and any(i < len(v) for v in by.values()):
        for c in CAUSES:
            if i < len(by[c]) and len(out) < n:
                out.append(by[c][i])
        i += 1
    return out


def agent_summary(df: pd.DataFrame) -> dict[str, Any]:
    """Accuracy before/after the citation gate, citation validity, unsupported-claim rate before/after."""
    found = df[df["agent_raw"].notna()]
    passed = df[df["agent_gated"].notna()]
    raw = classification_metrics(found["truth"].tolist(), found["agent_raw"].tolist())
    gated = classification_metrics(passed["truth"].tolist(), passed["agent_gated"].tolist())
    cit = int(df["citations"].sum())
    return {
        "cases": len(df),
        "schema_valid_rate": len(found) / len(df) if len(df) else float("nan"),
        "raw_top1_accuracy": raw["top1_accuracy"],
        "raw_macro_f1": raw["macro_f1"],
        "gated_pass_rate": len(passed) / len(df) if len(df) else float("nan"),
        "gated_top1_accuracy": gated["top1_accuracy"],
        "gated_macro_f1": gated["macro_f1"],
        "citation_validity_before_gate": int(df["citations_supported"].sum()) / cit if cit else float("nan"),
        # P3-12: measured on the passed findings, never a constant
        "citation_validity_after_gate": (
            int(passed["citations_supported"].sum()) / int(passed["citations"].sum())
            if len(passed) and int(passed["citations"].sum())
            else float("nan")
        ),
        "gated_top1_accuracy_all_cases": (
            float((passed["agent_gated"] == passed["truth"]).sum()) / len(df) if len(df) else float("nan")
        ),
        "blocked_share": (len(found) - len(passed)) / len(df) if len(df) else float("nan"),
        "blocked_but_raw_correct": int(
            ((df["agent_raw"].notna()) & (df["agent_gated"].isna()) & (df["agent_raw"] == df["truth"])).sum()
        ),
        "denominators_note": "gated_top1_accuracy is on passed findings only; _all_cases counts blocked as not correct",
        "unsupported_claim_rate_before_gate": float(found["unsupported_claim"].mean())
        if len(found)
        else float("nan"),
        "unsupported_claim_rate_after_gate": float(passed["unsupported_claim"].mean())
        if len(passed)
        else float("nan"),
        "cost_usd": float(df["cost_usd"].sum()),
        "mean_latency_s": float(df["latency_s"].mean()),
    }
