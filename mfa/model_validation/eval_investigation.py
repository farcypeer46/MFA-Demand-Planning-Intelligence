"""Phase 3 investigation evaluation harness (eval plan v2.5 sections 15.4-15.8). Offline parts only run here:

1. `build_sampling_manifest`: the registered sample (seeded, stratified, dependence-controlled), written and committed
   BEFORE any arm is scored.
2. `score_deterministic`: arms A and B on the live sample: reliability funnel, required-evidence retrieval,
   counter-evidence identification, action mix, and the sealed historical replay (week w+1 revealed only after the
   recommendation is stored). Labeled SIMULATED DECISION / OBSERVED OUTCOME.
3. `dry_run_costs`: token and cost estimates for arms C and D from the real prompts, tool schemas and evidence packages
   (no API call), for Sonnet and Haiku; applies the registered model rule.
4. `human_workbook` / `blinded_comparison`: the annotation workbook (evidence at the investigation date, no agent
   output, no outcome) and the blinded output-comparison generator.

Agreement between arms is never reported as accuracy. Human-dependent metrics are PENDING HUMAN REVIEW; AI arms are
PENDING LIVE AI EVALUATION until the owner authorizes live calls.
"""

from __future__ import annotations

import json
import os
import random
from collections import Counter
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

from mfa.ai_agents.llm import cost_usd
from mfa.investigation import runner as rn
from mfa.investigation.agent import load_prompt, tool_defs, visible
from mfa.investigation.arms import FULL_SEQUENCE
from mfa.investigation.cards import format_record
from mfa.investigation.evidence import ACTIONS, MISSING_INFO_LABELS, EvidenceRecord, definitions_for
from mfa.investigation.exceptions import STRATA, to_case
from mfa.investigation.rulesets import ARM_VERSIONS
from mfa.investigation.settings import InvestigationSettings
from mfa.investigation.tools import FRN_TOOLS, ToolContext, corrected

# Registered required tools per exception code (metric B: required-evidence retrieval)
REQUIRED_TOOLS: dict[str, set[str]] = {
    "E1": {"get_sales_history", "get_forecast_history"},
    "E2": {"get_sales_history", "get_forecast_history"},
    "E3": {"get_forecast_history"},
    "E4": {"get_forecast_history"},
    "E5": {"check_availability"},
    "E6": {"check_availability", "compare_peer_stores"},
    "E7": {"compare_peer_stores"},
    "E8": {"compare_peer_stores"},
    "E9": {"check_promotion_history"},
    "E10": {"get_forecast_history", "check_availability"},
    "E11": {"check_availability", "check_promotion_history", "compare_peer_stores"},
    "E12": {"get_sales_history"},
}
ADJUSTMENTS = {"review_downward_adjustment", "review_upward_adjustment"}
ESCALATIONS = {"escalate_to_planning_manager", "escalate_data_quality"}
ABSTAIN = {"monitor_next_period", "request_additional_information", "retain_pending_evidence"}


# ---------------------------------------------------------------------------------------------- 1. sampling
def _pool(
    cases: pd.DataFrame, s: InvestigationSettings, weeks: tuple[int, int], exclude_dev: bool
) -> pd.DataFrame:
    p = cases[(cases.week_idx >= weeks[0]) & (cases.week_idx <= weeks[1])].copy()
    if exclude_dev:
        dev = {(a, b) for a, b in s.sampling.development_series}
        p = p[[(a, b) not in dev for a, b in zip(p.store_id, p.product_id, strict=True)]]
    # one representative per regional group (highest priority member; member ids stay retrievable)
    grp = p[p.group_id.notna()].sort_values("priority_score", ascending=False).drop_duplicates("group_id")
    return pd.concat([p[p.group_id.isna()], grp]).reset_index(drop=True)


def _draw(pool: pd.DataFrame, rng: random.Random, n: int, used: dict[str, set[Any]]) -> list[int]:
    """Greedy seeded draw under the dependence constraints (city x product, store, group)."""
    idx = list(pool.index)
    rng.shuffle(idx)
    out: list[int] = []
    for i in idx:
        if len(out) >= n:
            break
        r = pool.loc[i]
        cp, st, g = (int(r.city_id), int(r.product_id)), int(r.store_id), r.group_id
        if cp in used["city_product"] or st in used["store"] or (isinstance(g, str) and g in used["group"]):
            continue
        used["city_product"].add(cp)
        used["store"].add(st)
        if isinstance(g, str):
            used["group"].add(g)
        out.append(i)
    return out


def build_sampling_manifest(
    cases: pd.DataFrame, s: InvestigationSettings, *, data_sha256: str, commit: str, database_sha256: str
) -> dict[str, Any]:
    sp = s.sampling
    rng = random.Random(sp.seed)
    ev = _pool(cases, s, sp.evaluation_weeks, exclude_dev=True)
    used: dict[str, set[Any]] = {"city_product": set(), "store": set(), "group": set()}
    human: list[dict[str, Any]] = []
    shortfall: dict[str, int] = {}
    for stratum in STRATA:
        sub = ev[ev.primary_stratum == stratum]
        picked = _draw(sub, rng, sp.per_stratum_human, used)
        if len(picked) < sp.per_stratum_human:
            shortfall[stratum] = sp.per_stratum_human - len(picked)
        human += [{"case_id": ev.loc[i, "case_id"], "stratum": stratum} for i in picked]
    taken = {h["case_id"] for h in human}
    rest = ev[~ev.case_id.isin(taken)]
    extra = _draw(rest, rng, sp.live_ai_total - len(human), used)
    live = human + [
        {"case_id": rest.loc[i, "case_id"], "stratum": rest.loc[i, "primary_stratum"]} for i in extra
    ]
    dbg = _pool(cases, s, sp.debug_weeks, exclude_dev=False)
    dev_cases = [f"FRN-S{a}-P{b}" for a, b in sp.development_series]
    reserved = _pool(cases, s, sp.reserved_weeks, exclude_dev=True)
    return {
        "label": "Phase 3 investigation sampling manifest (eval plan v2.5 section 15.4); written before any arm is scored",
        "dataset": "FRN",
        "seed": sp.seed,
        "frn_train_sha256": data_sha256,
        "frn_benchmark_database_sha256": database_sha256,
        "code_commit": commit,
        "pool_counts": {
            "all_cases": len(cases),
            "debug_weeks_4_6_after_grouping": len(dbg),
            "evaluation_weeks_7_8_after_grouping_and_exclusion": len(ev),
            "reserved_weeks_9_10_after_grouping_and_exclusion": len(reserved),
        },
        "evaluation_pool_strata": ev.primary_stratum.value_counts().to_dict(),
        "development_demonstration_series": dev_cases,
        "human_sample": human,
        "human_sample_size": len(human),
        "human_shortfall_by_stratum": shortfall,
        "live_ai_sample": live,
        "live_ai_sample_size": len(live),
        "reserved_final": "weeks 9-10; never opened case by case in Phase 3; counts only",
        "dependence_control": "at most one case per city x product, per store and per regional group",
    }


# ---------------------------------------------------------------------------------------------- 2. arms A/B
def _case(cases: pd.DataFrame, case_id: str) -> Any:
    row = cases[cases.case_id == case_id].iloc[0]
    members: list[str] = []
    if isinstance(row.get("group_id"), str):
        members = sorted(cases.loc[cases.group_id == row["group_id"], "case_id"].tolist())
    return to_case(row, members)


def _bootstrap_mean_diff(
    x: list[float], y: list[float], seed: int, n: int = 2000
) -> tuple[float, float, float]:
    """Paired bootstrap of mean(x - y); each case is its own cluster (one case per city x product by design)."""
    d = np.array(x) - np.array(y)
    if len(d) == 0:
        return float("nan"), float("nan"), float("nan")
    g = np.random.default_rng(seed)
    boots = [float(np.mean(d[g.integers(0, len(d), len(d))])) for _ in range(n)]
    return float(np.mean(d)), float(np.quantile(boots, 0.025)), float(np.quantile(boots, 0.975))


def score_deterministic(
    con: duckdb.DuckDBPyConnection, s: InvestigationSettings, cases: pd.DataFrame, manifest: dict[str, Any]
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for item in manifest["live_ai_sample"]:
        case = _case(cases, item["case_id"])
        per: dict[str, Any] = {
            "case_id": case.case_id,
            "stratum": item["stratum"],
            "codes": list(case.exception_codes),
            "human_sample": item in manifest["human_sample"],
        }
        for arm in ("A", "B"):
            res = rn.run_deterministic(con, s, case, arm, reveal=True)
            rep = res.report
            assert rep is not None and res.submission is not None
            called = {str(c["tool"]) for c in res.registry.calls if "evidence_ids" in c}
            needed: set[str] = set().union(*(REQUIRED_TOOLS.get(k, set()) for k in case.exception_codes))
            sub = rep.accepted or res.submission
            contra = sum(len(f.contradicting_evidence) for f in sub.findings) + len(
                sub.action_contradicting_evidence
            )
            o = res.outcome
            per[arm] = {
                "state": rep.state,
                "failures": [f.kind for f in rep.failures],
                "citations": rep.cited_ids,
                "reexecuted_calls": rep.reexecuted_calls,
                "action": sub.recommended_action,
                "evidence_sufficient": sub.evidence_sufficient,
                "findings": [f.finding for f in sub.findings],
                "contradictions_listed": contra,
                "required_tools": len(needed),
                "required_called": len(needed & called),
                "outcome": {
                    k: o.get(k)
                    for k in (
                        "available",
                        "censored",
                        "abs_errors",
                        "fva_vs_retain",
                        "adopted_alternative",
                        "intervention_regret",
                        "outcome_oos_share",
                    )
                },
            }
        rows.append(per)
    out: dict[str, Any] = {
        "label": "MEASURED (deterministic arms A and B; SIMULATED DECISION / OBSERVED OUTCOME)",
        "arm_versions": dict(ARM_VERSIONS[s.ruleset]),
        "n_cases": len(rows),
        "cases": rows,
        "arms": {},
    }
    b_found = [r for r in rows if r["B"]["contradictions_listed"] > 0]
    for arm in ("A", "B"):
        a = [r[arm] for r in rows]
        n = len(a)
        accepted = [x for x in a if x["state"] != "rejected"]
        req = sum(x["required_tools"] for x in a)
        got = sum(x["required_called"] for x in a)
        replay = [x["outcome"] for x in a if x["outcome"].get("available")]
        unc = [o for o in replay if not o["censored"]]
        regrets = [o["intervention_regret"] for o in unc if o["intervention_regret"] is not None]
        out["arms"][arm] = {
            "raw_outputs": n,
            "verification": dict(Counter(x["state"] for x in a)),
            "acceptance_rate": len(accepted) / n if n else None,
            "citations_checked": sum(x["citations"] for x in a),
            "accepted_wrong_identity_citations": sum(
                1 for x in accepted for f in x["failures"] if f.startswith("wrong_") or f == "future_period"
            ),
            "required_evidence_retrieval": got / req if req else None,
            "counter_evidence_identification_vs_B_checks": (
                sum(1 for r in b_found if r[arm]["contradictions_listed"] > 0) / len(b_found)
                if b_found
                else None
            ),
            "action_mix": dict(Counter(x["action"] for x in a)),
            "adjustment_review_share": sum(x["action"] in ADJUSTMENTS for x in a) / n if n else None,
            "escalation_share": sum(x["action"] in ESCALATIONS for x in a) / n if n else None,
            "abstain_or_monitor_share": sum(x["action"] in ABSTAIN for x in a) / n if n else None,
            "replay_available": len(replay),
            "replay_censored_outcomes": len(replay) - len(unc),
            "mean_intervention_regret_uncensored": float(np.mean(regrets)) if regrets else None,
            "interventions_uncensored": sum(1 for o in unc if o["adopted_alternative"] != "A_retain"),
        }
    # alternatives themselves (independent of the arm): mean AE on uncensored outcomes
    alts: dict[str, list[float]] = {}
    for r in rows:
        o = r["B"]["outcome"]
        if o.get("available") and not o["censored"]:
            for k, v in o["abs_errors"].items():
                if v is not None:
                    alts.setdefault(k, []).append(v)
    out["alternatives_mean_abs_error_uncensored"] = {k: float(np.mean(v)) for k, v in alts.items()}
    pa = [r["A"]["outcome"].get("intervention_regret") for r in rows]
    pb = [r["B"]["outcome"].get("intervention_regret") for r in rows]
    pairs = [
        (x, y)
        for x, y, r in zip(pa, pb, rows, strict=True)
        if x is not None and y is not None and not r["B"]["outcome"].get("censored")
    ]
    mean, lo, hi = _bootstrap_mean_diff([p[0] for p in pairs], [p[1] for p in pairs], s.sampling.seed)
    out["paired_regret_A_minus_B"] = {
        "n": len(pairs),
        "mean": mean,
        "ci95": [lo, hi],
        "note": "descriptive; one case per city x product, so cases are the clusters",
    }
    out["agreement_A_B_action"] = {
        "share": sum(r["A"]["action"] == r["B"]["action"] for r in rows) / len(rows) if rows else None,
        "note": "agreement is not accuracy",
    }
    return out


# ---------------------------------------------------------------------------------------------- 2b. live arms
def live_record(res: Any, run: Any, render: Any) -> dict[str, Any]:
    """Everything stored per live AI investigation: the raw output (reliability funnel), verification, the operational
    decision (AI accepted or the arm B fallback), tools used, cost, latency and the sealed outcome."""
    dec = res.decision
    rep = res.report
    return {
        "case_id": res.case.case_id,
        "arm": res.arm,
        "ruleset": "" if rep is None else rep.ruleset,
        "status": run.status,
        "stop": run.stop_detail,
        "model_requested": run.model_requested,
        "served_models": run.served_models,
        "model_switched": run.model_switched,
        "prompt_version": run.prompt_version,
        "prompt_hash": run.prompt_hash,
        "started_utc": run.started_utc,
        "raw_submissions": run.raw_submissions,
        "invalid_submissions": run.invalid_submissions,
        "steps": run.steps,
        "round_log": getattr(run, "round_log", []),
        "tools_called": sorted({st["tool"] for st in run.steps if st.get("status") == "ok"}),
        "verification": None if rep is None else rep.state,
        "failures": [] if rep is None else [f.kind for f in rep.failures],
        "card_status": None if res.card is None else res.card.investigation_status,
        "decision_source": "arm_B_fallback" if res.outcome.get("decision_source") else "ai",
        "final_action": None if dec is None else dec.recommended_action,
        "evidence_sufficient": None if dec is None else dec.evidence_sufficient,
        "findings": [] if dec is None else [f.finding for f in dec.findings],
        "contradictions_listed": 0
        if dec is None
        else sum(len(f.contradicting_evidence) for f in dec.findings)
        + len(dec.action_contradicting_evidence),
        "card_markdown": "" if res.card is None else render(res.card, dec.rationale if dec else ""),
        "cost_usd": run.cost_usd,
        "latency_s": run.latency_s,
        "tool_calls": run.tool_calls,
        "duplicate_calls": run.duplicate_calls,
        "tool_errors": run.tool_errors,
        "rounds": run.rounds,
        "input_tokens": run.input_tokens,
        "output_tokens": run.output_tokens,
        "outcome": {
            k: res.outcome.get(k)
            for k in ("available", "censored", "abs_errors", "adopted_alternative", "intervention_regret")
        },
    }


def load_progress(path: Path) -> dict[tuple[str, str], dict[str, Any]]:
    """Completed live investigations (one JSON line each). Every recorded pair counts as attempted and is never re-run."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                out[(r["case_id"], r["arm"])] = r
    return out


def run_live_pairs(
    con: duckdb.DuckDBPyConnection,
    s: InvestigationSettings,
    cases: pd.DataFrame,
    ids: list[str],
    agent: Any,
    progress: Path,
    render: Any,
    *,
    reveal: bool = True,
) -> tuple[list[dict[str, Any]], str]:
    """Run arms C and D per case, appending each finished investigation to `progress` at once (fsync), so an
    interruption keeps every paid result and a resumed run skips them. Stops at a global budget refusal.
    `reveal=False` (fix2 pilot) never opens the week after the exception, which can be a reserved week."""
    done = load_progress(progress)
    progress.parent.mkdir(parents=True, exist_ok=True)
    state = "complete"
    for cid in ids:
        case = _case(cases, cid)
        for arm in ("C", "D"):
            if (cid, arm) in done:
                continue
            res, run = rn.run_ai(con, s, case, arm, agent, reveal=reveal)
            rec = live_record(res, run, render)
            with progress.open("a") as fh:
                fh.write(json.dumps(rec, default=str) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            done[(cid, arm)] = rec
            if run.status == "incomplete_budget" and "global" in run.stop_detail:
                state = "budget_stopped"
                break
        if state != "complete":
            break
    ordered = [done[(c, a)] for c in ids for a in ("C", "D") if (c, a) in done]
    return ordered, state


def _routable(b: dict[str, Any]) -> bool:
    """Routing rule R on a stored arm B row (same rule as runner.single_family_without_contradiction)."""
    from mfa.investigation.evidence import FINDING_FAMILIES

    info = [f for f in b["findings"] if f not in ("insufficient_evidence", "conflicting_evidence")]
    fams = {fam for f in info for fam in FINDING_FAMILIES[f]}
    return (
        len(info) == 1
        and len(fams) == 1
        and b["contradictions_listed"] == 0
        and bool(b["evidence_sufficient"])
    )


def _mean_regret(rows: list[dict[str, Any]]) -> float | None:
    v = [
        r["outcome"]["intervention_regret"]
        for r in rows
        if r["outcome"].get("available")
        and not r["outcome"].get("censored")
        and r["outcome"].get("intervention_regret") is not None
    ]
    return float(np.mean(v)) if v else None


def submission_errors(sub: dict[str, Any]) -> list[tuple[str, str]]:
    """Schema errors of one raw submission as (error type, field path); empty if valid."""
    from pydantic import ValidationError

    from mfa.investigation.evidence import InvestigationSubmission

    try:
        InvestigationSubmission.model_validate(sub)
        return []
    except ValidationError as e:
        return [
            (str(x["type"]), ".".join(str(p) for p in x["loc"] if not isinstance(p, int))) for x in e.errors()
        ]


def technical_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Technical reliability of one arm's live AI attempts (raw AI only; fallbacks are counted, never credited).
    Every attempt is in the denominator: truncated, incomplete, refused, empty and errored runs included."""
    n = len(rows)
    if not n:
        return {"attempts": 0}
    ver = Counter(str(r["verification"]) for r in rows)
    errs = [e for r in rows for sub in r.get("raw_submissions", []) for e in submission_errors(sub)]
    char_limit_runs = sum(
        1
        for r in rows
        if any(("string_too_long", "rationale") in submission_errors(x) for x in r.get("raw_submissions", []))
    )
    schema_fail_runs = sum(1 for r in rows if r.get("invalid_submissions", 0) > 0)
    rationale_chars = [
        len(str(x.get("rationale", "")))
        for r in rows
        for x in r.get("raw_submissions", [])
        if isinstance(x, dict)
    ]
    lat = [float(r["latency_s"]) for r in rows]
    costs = [float(r["cost_usd"]) for r in rows]
    ok = [r for r in rows if r["verification"] in ("accepted", "repaired")]
    rl = [x for r in rows for x in r.get("round_log", [])]
    return {
        "attempts": n,
        "valid_raw_submissions": sum(1 for r in rows if r["status"] == "submitted"),
        "accepted": ver.get("accepted", 0),
        "repaired": ver.get("repaired", 0),
        "rejected": ver.get("rejected", 0),
        "no_valid_submission": ver.get("None", 0),
        "fallback_to_B": sum(1 for r in rows if r["decision_source"] == "arm_B_fallback"),
        "acceptance_share_of_attempts": len(ok) / n,
        "status": dict(Counter(r["status"] for r in rows)),
        "token_limit_failures": sum(1 for r in rows if r["status"] == "truncated"),
        "schema_failure_runs": schema_fail_runs,
        "character_limit_failure_runs": char_limit_runs,
        "schema_error_kinds": dict(Counter(f"{t}:{f}" for t, f in errs)),
        "verification_failure_kinds": dict(Counter(f for r in rows for f in r.get("failures", []))),
        "unsupported_claims_in_accepted": sum(
            1
            for r in ok
            if set(r.get("failures", []))
            & {
                "fabricated_evidence_id",
                "reexecution_mismatch",
                "wrong_product",
                "wrong_location",
                "wrong_case",
                "case_mismatch",
                "future_period",
            }
        ),
        "free_text_repairs_causal_or_digits": sum(
            1
            for r in rows
            if r["verification"] == "repaired"
            and set(r.get("failures", [])) & {"causal_assertion_in_free_text", "digits_in_free_text"}
        ),
        "rationale_chars": {
            "n": len(rationale_chars),
            "median": float(np.median(rationale_chars)) if rationale_chars else None,
            "max": max(rationale_chars) if rationale_chars else None,
            "over_500": sum(1 for c in rationale_chars if c > 500),
        },
        "tool_calls_mean": float(np.mean([r["tool_calls"] for r in rows])),
        "latency_s": {"median": float(np.median(lat)), "p95": float(np.quantile(lat, 0.95))},
        "input_tokens_mean": float(np.mean([r["input_tokens"] for r in rows])),
        "output_tokens_mean": float(np.mean([r["output_tokens"] for r in rows])),
        "cost_usd": {"mean": float(np.mean(costs)), "total": float(sum(costs))},
        "rounds_observed": len(rl),
        "rounds_with_thinking_blocks": sum(1 for x in rl if x.get("thinking_blocks", 0) > 0),
        "rounds_with_text_blocks": sum(1 for x in rl if x.get("text_chars", 0) > 0),
        "truncated_rounds_block_types": dict(
            Counter(
                "+".join(x.get("block_types", [])) or "(none)"
                for x in rl
                if x.get("stop_reason") == "max_tokens"
            )
        ),
    }


def pilot_criteria(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Registered pilot success criterion (reviewer decision, technical fix 1). Acceptance = verification accepted or
    repaired (free text replaced deterministically); both are reported separately; fallbacks never count."""
    by = {arm: [r for r in rows if r["arm"] == arm] for arm in ("C", "D")}
    valid = sum(1 for r in rows if r["status"] == "submitted")
    acc = {arm: sum(1 for r in v if r["verification"] in ("accepted", "repaired")) for arm, v in by.items()}
    acc_strict = {arm: sum(1 for r in v if r["verification"] == "accepted") for arm, v in by.items()}
    ident = {
        "wrong_product",
        "wrong_location",
        "wrong_case",
        "case_mismatch",
        "wrong_dataset",
        "future_period",
        "wrong_unit",
    }
    wrong_ident_accepted = sum(
        1
        for r in rows
        if r["verification"] in ("accepted", "repaired") and set(r.get("failures", [])) & ident
    )
    unsupported_num = sum(
        1
        for r in rows
        if r["verification"] in ("accepted", "repaired")
        and set(r.get("failures", [])) & {"fabricated_evidence_id", "reexecution_mismatch"}
    )
    checks = {
        "valid_submissions_ge_9_of_10": valid >= 9,
        "accepted_ge_4_of_5_arm_C": acc["C"] >= 4,
        "accepted_ge_4_of_5_arm_D": acc["D"] >= 4,
        "no_accepted_wrong_product_or_period": wrong_ident_accepted == 0,
        "no_unsupported_accepted_numerical_claims": unsupported_num == 0,
    }
    return {
        "attempts": len(rows),
        "valid_submissions": valid,
        "accepted_or_repaired": acc,
        "accepted_only": acc_strict,
        "checks": checks,
        "passes_without_budget_or_isolation_violation": all(checks.values()),
        "passes_with_accepted_only": valid >= 9 and all(v >= 4 for v in acc_strict.values()),
    }


def score_live(live: list[dict[str, Any]], det: dict[str, Any], s: InvestigationSettings) -> dict[str, Any]:
    """Automated metrics for arms C, D and R (section 15.5): reliability funnel, cost, latency, decision mix,
    retrieval, counter-evidence, sealed-replay regret with paired intervals against B. Human metrics stay PENDING."""
    a = s.agent
    by = {(r["case_id"], r["arm"]): r for r in live}
    det_rows = {r["case_id"]: r for r in det["cases"]}
    ids = [cid for cid in det_rows if (cid, "D") in by or (cid, "C") in by]
    out: dict[str, Any] = {
        "label": "MEASURED (live arms; SIMULATED DECISION / OBSERVED OUTCOME). Human-assessed metrics: PENDING HUMAN REVIEW",
        "n_cases": len(ids),
        "arms": {},
    }
    rows_by_arm: dict[str, list[dict[str, Any]]] = {"C": [], "D": [], "R": []}
    for cid in ids:
        for arm in ("C", "D"):
            if (cid, arm) in by:
                rows_by_arm[arm].append(by[(cid, arm)])
        b = det_rows[cid]["B"]
        if _routable(b):
            rows_by_arm["R"].append(
                {
                    "case_id": cid,
                    "arm": "R",
                    "routed_to": "B",
                    "status": "deterministic",
                    "verification": b["state"],
                    "decision_source": "arm_B",
                    "final_action": b["action"],
                    "contradictions_listed": b["contradictions_listed"],
                    "cost_usd": 0.0,
                    "latency_s": 0.0,
                    "outcome": b["outcome"],
                    "tools_called": [],
                    "served_models": [],
                    "model_switched": False,
                }
            )
        elif (cid, "D") in by:
            rows_by_arm["R"].append({**by[(cid, "D")], "arm": "R", "routed_to": "D"})
    b_contra = {cid for cid, r in det_rows.items() if r["B"]["contradictions_listed"] > 0}
    for arm, rows in rows_by_arm.items():
        n = len(rows)
        if not n:
            out["arms"][arm] = {"n": 0}
            continue
        ai_rows = [r for r in rows if r.get("routed_to") != "B"]
        submitted = [r for r in ai_rows if r["status"] == "submitted"]
        accepted = [r for r in ai_rows if r["verification"] in ("accepted", "repaired")]
        costs = [float(r["cost_usd"]) for r in rows]
        lat = [float(r["latency_s"]) for r in rows]
        unc = [
            r["outcome"] for r in rows if r["outcome"].get("available") and not r["outcome"].get("censored")
        ]
        reg = [o["intervention_regret"] for o in unc if o.get("intervention_regret") is not None]
        need = got = 0
        for r in ai_rows:
            codes = det_rows[r["case_id"]].get("codes") or []
            req: set[str] = set().union(*(REQUIRED_TOOLS.get(k, set()) for k in codes)) if codes else set()
            need += len(req)
            got += len(req & set(r.get("tools_called", [])))
        acc_share = len(accepted) / len(submitted) if submitted else None
        # Registered rule (plan v2.5 section 15): acceptance below 90% of RAW outputs (every attempted investigation,
        # including truncated, incomplete and refused runs) triggers the technical FIX.
        acc_raw = (
            sum(1 for r in ai_rows if r["verification"] in ("accepted", "repaired")) / len(ai_rows)
            if ai_rows
            else None
        )
        raw_ai = [
            r
            for r in ai_rows
            if r["decision_source"] == "ai" and r["verification"] in ("accepted", "repaired")
        ]
        tok_in = [int(r.get("input_tokens", 0)) for r in ai_rows]
        tok_out = [int(r.get("output_tokens", 0)) for r in ai_rows]
        calls = [int(r.get("tool_calls", 0)) for r in ai_rows]
        ident = {
            "wrong_product",
            "wrong_location",
            "wrong_case",
            "wrong_dataset",
            "future_period",
            "wrong_unit",
        }
        paired = [
            (
                r["outcome"]["intervention_regret"],
                det_rows[r["case_id"]]["B"]["outcome"]["intervention_regret"],
            )
            for r in rows
            if r["outcome"].get("available")
            and not r["outcome"].get("censored")
            and r["outcome"].get("intervention_regret") is not None
            and det_rows[r["case_id"]]["B"]["outcome"].get("intervention_regret") is not None
        ]
        m, lo, hi = _bootstrap_mean_diff([p[0] for p in paired], [p[1] for p in paired], s.sampling.seed)
        out["arms"][arm] = {
            "n": n,
            "routed_to_D": sum(1 for r in rows if r.get("routed_to") == "D") if arm == "R" else None,
            "funnel": {
                "raw_outputs": len(ai_rows),
                "status": dict(Counter(r["status"] for r in ai_rows)),
                "verification": dict(Counter(str(r["verification"]) for r in ai_rows)),
                "failure_kinds": dict(Counter(f for r in ai_rows for f in r.get("failures", []))),
                "fallback_to_B": sum(1 for r in ai_rows if r["decision_source"] == "arm_B_fallback"),
                "accepted_share_of_submitted": acc_share,
                "ai_success_share_of_attempted": len(raw_ai) / len(ai_rows) if ai_rows else None,
                "rejected_share_of_attempted": (
                    sum(1 for r in ai_rows if r["verification"] == "rejected") / len(ai_rows)
                    if ai_rows
                    else None
                ),
                "repaired_share_of_attempted": (
                    sum(1 for r in ai_rows if r["verification"] == "repaired") / len(ai_rows)
                    if ai_rows
                    else None
                ),
                "fallback_share_of_attempted": (
                    sum(1 for r in ai_rows if r["decision_source"] == "arm_B_fallback") / len(ai_rows)
                    if ai_rows
                    else None
                ),
                "identity_failures_caught": sum(
                    1 for r in ai_rows for f in r.get("failures", []) if f in ident
                ),
                "fabricated_ids_caught": sum(
                    1 for r in ai_rows for f in r.get("failures", []) if f == "fabricated_evidence_id"
                ),
                "value_mismatches_caught": sum(
                    1 for r in ai_rows for f in r.get("failures", []) if f == "reexecution_mismatch"
                ),
                "accepted_outputs_with_identity_or_value_failures": sum(
                    1
                    for r in ai_rows
                    if r["verification"] in ("accepted", "repaired")
                    and set(r.get("failures", []))
                    & (ident | {"fabricated_evidence_id", "reexecution_mismatch"})
                ),
                "accepted_share_of_raw_outputs": acc_raw,
                "technical_fix_condition_met": acc_raw is not None and acc_raw < 0.90,
                "wrong_claims_surviving_verification": "PENDING HUMAN REVIEW",
            },
            "cost_usd": {
                "total": float(sum(costs)),
                "mean_per_case": float(np.mean(costs)),
                "p95_per_case": float(np.quantile(costs, 0.95)),
                "max_per_case": float(max(costs)),
            },
            "latency_s": {
                "mean": float(np.mean(lat)),
                "median": float(np.median(lat)),
                "p95": float(np.quantile(lat, 0.95)),
                "max": float(max(lat)),
            },
            "tokens": {
                "input_total": int(sum(tok_in)),
                "output_total": int(sum(tok_out)),
                "input_mean": float(np.mean(tok_in)) if tok_in else None,
                "output_mean": float(np.mean(tok_out)) if tok_out else None,
            },
            "tool_calls_per_investigation": {
                "mean": float(np.mean(calls)) if calls else None,
                "median": float(np.median(calls)) if calls else None,
                "max": int(max(calls)) if calls else None,
            },
            "raw_ai_only": {
                "n": len(raw_ai),
                "note": "AI outputs that passed verification; arm B fallbacks are not credited to the AI",
                "action_mix": dict(Counter(str(r["final_action"]) for r in raw_ai)),
                "adjustment_review_share": (
                    sum(r["final_action"] in ADJUSTMENTS for r in raw_ai) / len(raw_ai) if raw_ai else None
                ),
                "escalation_share": sum(r["final_action"] in ESCALATIONS for r in raw_ai) / len(raw_ai)
                if raw_ai
                else None,
                "abstain_or_monitor_share": sum(r["final_action"] in ABSTAIN for r in raw_ai) / len(raw_ai)
                if raw_ai
                else None,
                "mean_intervention_regret_uncensored": _mean_regret(raw_ai),
            },
            "model_switched_cases": sum(1 for r in rows if r.get("model_switched")),
            "served_models": dict(Counter(m_ for r in rows for m_ in r.get("served_models", []))),
            "required_evidence_retrieval": (got / need if need else None)
            if arm != "C"
            else "n/a (fixed package)",
            "counter_evidence_identification_vs_B_checks": (
                sum(1 for r in rows if r["case_id"] in b_contra and r.get("contradictions_listed", 0) > 0)
                / sum(1 for r in rows if r["case_id"] in b_contra)
                if any(r["case_id"] in b_contra for r in rows)
                else None
            ),
            "counter_evidence_identification_raw_ai": (
                sum(1 for r in raw_ai if r["case_id"] in b_contra and r.get("contradictions_listed", 0) > 0)
                / sum(1 for r in raw_ai if r["case_id"] in b_contra)
                if any(r["case_id"] in b_contra for r in raw_ai)
                else None
            ),
            "decision_metrics_scope": (
                "counter_evidence_identification_vs_B_checks, action_mix, shares and regret below are AFTER FALLBACK "
                "(arm B fallback cards included); raw AI performance is in raw_ai_only"
            ),
            "action_mix": dict(Counter(str(r["final_action"]) for r in rows)),
            "adjustment_review_share": sum(r["final_action"] in ADJUSTMENTS for r in rows) / n,
            "escalation_share": sum(r["final_action"] in ESCALATIONS for r in rows) / n,
            "abstain_or_monitor_share": sum(r["final_action"] in ABSTAIN for r in rows) / n,
            "mean_intervention_regret_uncensored": float(np.mean(reg)) if reg else None,
            "paired_regret_minus_B": {"n": len(paired), "mean": m, "ci95": [lo, hi]},
            "automated_acceptance_checks": {
                "mean_cost_le_cap": float(np.mean(costs)) <= a.adoption_cost_usd,
                "p95_latency_le_cap": float(np.quantile(lat, 0.95)) <= a.adoption_p95_latency_s,
                "human_assessed_parts": "PENDING HUMAN REVIEW",
            },
        }
    cd = [
        (by[(cid, "C")]["final_action"], by[(cid, "D")]["final_action"])
        for cid in ids
        if (cid, "C") in by and (cid, "D") in by
    ]
    out["agreement_C_D_action"] = {
        "share": sum(x == y for x, y in cd) / len(cd) if cd else None,
        "note": "agreement is not accuracy",
    }
    return out


# ---------------------------------------------------------------------------------------------- 3. dry run
def dry_run_costs(
    con: duckdb.DuckDBPyConnection, s: InvestigationSettings, cases: pd.DataFrame, manifest: dict[str, Any]
) -> dict[str, Any]:
    """Estimated tokens and cost per case for arms C and D (no API call). Expected: chars/4, prompt caching of the
    system prompt and tool list after round 1, 5 rounds with 9 tool calls, 350 output tokens per round and 900 for the
    submission. Conservative: chars/3, no caching, 8 rounds, the full output cap every round, x retry factor."""
    a, b = s.agent, s.budget
    defs_chars = len(json.dumps(tool_defs(FRN_TOOLS, a.rationale_guidance, s.ruleset)))
    sys_d = len(load_prompt("D", a.prompt_version, s.notice_frn, a.max_tool_calls))
    sys_c = len(load_prompt("C", a.fixed_context_prompt_version, s.notice_frn, a.max_tool_calls))
    sub_chars = len(json.dumps(tool_defs({}, a.rationale_guidance, s.ruleset)))
    per_case = []
    for item in manifest["live_ai_sample"]:
        case = _case(cases, item["case_id"])
        ctx = rn.new_context(con, s, case)
        from mfa.investigation.arms import gather

        gather(ctx, FRN_TOOLS, FULL_SEQUENCE)
        calls = [c for c in ctx.registry.calls if "evidence_ids" in c]

        def chars(
            recs: list[EvidenceRecord], with_definitions: bool = corrected(ctx), ctx: ToolContext = ctx
        ) -> int:
            """Size of one result as the model receives it (fix2 adds the metric definitions once per result)."""
            body = len(json.dumps([visible(ctx, r) for r in recs]))
            return body + (len(json.dumps(definitions_for(recs))) if with_definitions else 0)

        overhead = len(json.dumps({"status": "ok", "evidence": ""})) - 2
        outs = [overhead + chars([ctx.registry.records[i] for i in c["evidence_ids"]]) for c in calls]
        pkg = chars(list(ctx.registry.records.values()))
        header = 600
        per_case.append(
            {
                "case_id": case.case_id,
                "package_chars": pkg,
                "tool_output_chars": outs,
                "sys_c": sys_c + sub_chars + header,
                "sys_d": sys_d + defs_chars + header,
            }
        )
    res: dict[str, Any] = {"label": "ESTIMATED (dry run, no API call)", "assumptions": dry_run_costs.__doc__}
    for model in (a.model_primary, a.model_fallback):
        exp_c, con_c, exp_d, con_d = [], [], [], []
        for pc in per_case:
            # arm C: one call (+ one retry round conservatively)
            tin_e = (pc["sys_c"] + pc["package_chars"]) / b.chars_per_token_expected
            tin_c = (pc["sys_c"] + pc["package_chars"]) / b.chars_per_token_conservative
            exp_c.append(cost_usd(model, int(tin_e), 900))
            con_c.append(2 * cost_usd(model, int(tin_c), a.max_output_tokens) * b.retry_factor)
            # arm D: rounds accumulate the conversation
            outs = pc["tool_output_chars"]
            e_cost, conv = 0.0, 0.0
            per_round: list[list[int]] = [outs[i : i + 2] for i in range(0, min(9, len(outs)), 2)]
            stable_e = pc["sys_d"] / b.chars_per_token_expected
            for k, chunk in enumerate([*per_round, []]):
                inp = conv / b.chars_per_token_expected + 120
                out_tok = 900 if not chunk else 350
                if k == 0:
                    e_cost += cost_usd(model, int(stable_e + inp), out_tok, 0, 0)
                else:
                    e_cost += cost_usd(model, int(inp), out_tok, int(stable_e), 0)
                conv += sum(chunk) + 4 * out_tok
            c_cost, conv = 0.0, 0.0
            stable_c = pc["sys_d"] / b.chars_per_token_conservative
            allo = outs + outs[: max(0, 11 - len(outs))]
            for k in range(a.max_rounds):
                chunk_c: list[int] = allo[k * 2 : (k + 1) * 2] if k < a.max_rounds - 1 else []
                inp = stable_c + conv / b.chars_per_token_conservative + 200
                c_cost += cost_usd(model, int(inp), a.max_output_tokens)
                conv += sum(chunk_c) + 4 * a.max_output_tokens
            exp_d.append(e_cost)
            con_d.append(min(c_cost * b.retry_factor, a.per_case_cost_cap_usd))
        res[model] = {
            "arm_C_expected_mean": float(np.mean(exp_c)),
            "arm_C_conservative_mean": float(np.mean(con_c)),
            "arm_D_expected_mean": float(np.mean(exp_d)),
            "arm_D_conservative_mean_capped": float(np.mean(con_d)),
            "arm_D_uncapped_conservative_exceeds_cap_share": None,
        }
    prim = res[a.model_primary]["arm_D_expected_mean"]
    chosen = a.model_primary if prim <= a.adoption_cost_usd else a.model_fallback
    res["registered_model_rule"] = (
        f"dry-run mean arm-D expected cost with {a.model_primary} = ${prim:.4f}; "
        f"threshold ${a.adoption_cost_usd:.2f} -> model for C and D: {chosen}"
    )
    res["model_for_live_comparison"] = chosen
    n = len(per_case)
    m = res[chosen]
    res["live_run_estimate"] = {
        "cases": n,
        "arms": ["C", "D", "R (D on the ambiguous subset; no extra calls beyond D's results)"],
        "expected_usd": n * (m["arm_C_expected_mean"] + m["arm_D_expected_mean"]),
        "conservative_usd": n * (m["arm_C_conservative_mean"] + m["arm_D_conservative_mean_capped"]),
        "hard_cap_usd": n * (a.per_case_cost_cap_usd * 2),
    }
    return res


# ---------------------------------------------------------------------------------------------- 4. human files
HUMAN_FIELDS = [
    "acceptable_actions (codes, ; separated)",
    "unsafe_actions (codes)",
    "findings_supported (types)",
    "contradiction_present (yes/no)",
    "evidence_sufficient (yes/no)",
    "missing_information_critical",
    "minutes_spent",
    "rater_id",
    "notes",
]


def _evidence_lines(recs: list[EvidenceRecord], ruleset: str) -> str:
    return "\n".join(f"[{r.tool}] {format_record(r, ruleset)}" for r in recs)


def human_workbook(
    con: duckdb.DuckDBPyConnection,
    s: InvestigationSettings,
    cases: pd.DataFrame,
    manifest: dict[str, Any],
    path: Path,
) -> dict[str, Any]:
    """Annotation workbook: evidence as known at the investigation date. No arm output, no week w+1 outcome."""
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "cases"
    head = [
        "case_id",
        "dataset_notice",
        "product",
        "location",
        "week",
        "investigation_date",
        "direction",
        "exception_codes",
        "evidence_at_investigation_date",
        "information_not_available",
        *HUMAN_FIELDS,
    ]
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True)
    n = 0
    order = list(manifest["human_sample"])
    random.Random(s.sampling.seed).shuffle(
        order
    )  # sample order is grouped by stratum; shuffled so it hints nothing
    for item in order:
        case = _case(cases, item["case_id"])
        recs = rn.evidence_package(con, s, case)
        recs = [r for r in recs if r.tool != "compare_alternative_actions" or r.metric == "scenario_forecast"]
        missing = "; ".join(
            MISSING_INFO_LABELS[k]
            for k in (
                "on_hand_inventory",
                "supplier_or_delivery_status",
                "true_unconstrained_demand",
                "price_information",
                "promotion_mechanics_and_plans",
                "competitor_activity",
            )
        )
        ws.append(
            [
                case.case_id,
                s.notice_frn,
                case.product,
                case.location,
                f"{case.period_start}..{case.period_end}",
                case.investigation_date,
                case.direction,
                ",".join(case.exception_codes),
                _evidence_lines(recs, s.ruleset),
                missing,
                *[""] * len(HUMAN_FIELDS),
            ]
        )
        n += 1
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.column_dimensions[
        "I"
    ].width = 110  # evidence column; the stratum is not shown (it hints at the answer)
    g = wb.create_sheet("action_codes")
    g.append(["code", "label", "owner_function", "approval_required", "review_timing", "changes_if"])
    for k, v in ACTIONS.items():
        g.append([k, v.label, v.owner_function, v.approval_required, v.review_timing, v.changes_if])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.xlsx")
    wb.save(tmp)
    tmp.replace(path)
    return {"path": str(path), "cases": n, "contains_agent_outputs": False, "contains_outcomes": False}


def blind_text(card_md: str) -> str:
    """Remove what identifies the arm: the card heading (INV-<arm>-...), the status line (arm, model, prompt) and
    the verification state words."""
    keep = []
    for ln in card_md.splitlines():
        if ln.startswith("### INV-") or ln.startswith("**Status:**"):
            continue
        keep.append(ln.replace("(verified free text)", "").rstrip())
    return "\n".join(keep)


def blinded_comparison(
    outputs: dict[str, dict[str, str]], seed: int, path: Path, key_path: Path
) -> dict[str, Any]:
    """outputs: case_id -> {arm: rendered card}. Arms are shuffled per case into Output 1..k; the key is written to a
    separate file the rater must not open. Ratings per output: correctness, completeness, usefulness (1-5),
    unsupported claims (count), uncertainty appropriate (yes/no), decision useful (yes/no), minutes."""
    rng = random.Random(seed)
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "blinded"
    ws.append(
        [
            "case_id",
            "output_label",
            "output_text",
            "correctness_1_5",
            "completeness_1_5",
            "usefulness_1_5",
            "unsupported_claims_count",
            "uncertainty_appropriate",
            "decision_useful",
            "minutes",
            "notes",
        ]
    )
    key: dict[str, dict[str, str]] = {}
    for cid, arms in outputs.items():
        order = list(arms)
        rng.shuffle(order)
        key[cid] = {}
        for i, arm in enumerate(order, 1):
            label = f"Output {i}"
            key[cid][label] = arm
            ws.append([cid, label, blind_text(arms[arm]), "", "", "", "", "", "", "", ""])
    path.parent.mkdir(parents=True, exist_ok=True)
    key_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    key_path.write_text(json.dumps(key, indent=1))
    return {"path": str(path), "key": str(key_path), "cases": len(outputs)}
