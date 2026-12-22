"""Phase 3 audit: reconstruct historical AI claims from permitted evidence only.

Inputs (read-only): development inbox, development answer key and cached development extractions
(data/signals/dev), the item master (data/processed/mfa.duckdb, read-only), the cost ledger, the development
root-cause result file, and AGGREGATE values in reports/eval_results*.json. The frozen test inbox, its answer key and
the frozen root-cause case files are NOT opened: frozen-test numbers are reconstructed from aggregate ratios only.

No network, no API call. Run: PYTHONPATH=. uv run python docs/phase3_audit/reconstruct.py
"""

from __future__ import annotations

import json
import math
from fractions import Fraction
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from mfa.ai_agents.signal_agent import Email, verify_event
from mfa.model_validation.eval_signal import FIELDS, _field_ok, _raw_discount, score
from mfa.promo_intake import load_extractions

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).parent / "reconstruction.json"
DEV = ROOT / "data" / "signals" / "dev"
SEED = 20261221


def frac(x: float, max_den: int = 1200) -> str:
    f = Fraction(x).limit_denominator(max_den)
    return f"{f.numerator}/{f.denominator}"


def wilson(k: int, n: int, z: float = 1.96) -> list[float]:
    if n == 0:
        return [math.nan, math.nan]
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(c - h, 4), round(c + h, 4)]


def load_dev() -> tuple[list[Email], list[dict[str, Any]], set[str]]:
    emails = [
        Email(r["email_id"], r["sent_date"], r["subject"], r["body"])
        for r in map(json.loads, (DEV / "emails.jsonl").read_text().splitlines())
    ]
    key = [json.loads(x) for x in (DEV / "answer_key.jsonl").read_text().splitlines()]
    con = duckdb.connect(str(ROOT / "data" / "processed" / "mfa.duckdb"), read_only=True)
    items = set(con.execute("SELECT DISTINCT item_id FROM item_master").df()["item_id"])
    con.close()
    return emails, key, items


def record_audit(
    emails: list[Email], key: list[dict[str, Any]], outputs: dict[str, Any], items: set[str]
) -> dict:
    """Record-level view of the verification gate: verified-but-wrong, false rejection, silent discard."""
    by_id = {e.email_id: e for e in emails}
    n = dict(
        raw=0,
        raw_correct_key=0,
        usable=0,
        usable_wrong_key=0,
        usable_any_field_wrong=0,
        correct_key_made_unusable=0,
        unusable=0,
        fields_rejected=0,
        fully_correct_made_unusable=0,
    )
    excl_action = dict(filled_raw=0, wrong_raw=0, filled_ver=0, wrong_ver=0)
    for k in key:
        out = outputs.get(k["email_id"])
        if out is None:
            continue
        exp_by = {(x["item_id"], x["start_date"]): x for x in k["expected"]}
        for evt in out.events:
            v = verify_event(evt, by_id[k["email_id"]], items)
            n["raw"] += 1
            raw_key = ((evt.item_id or "").upper(), evt.start_date or "")
            exp = exp_by.get(raw_key)
            n["raw_correct_key"] += exp is not None
            n["fields_rejected"] += len(v.rejected)
            raw_vals = {
                "states": evt.states,
                "start_date": evt.start_date,
                "end_date": evt.end_date,
                "discount_pct": _raw_discount(evt),
                "action": evt.action,
            }
            raw_all_ok = exp is not None and all(_field_ok(f, raw_vals[f], exp.get(f)) for f in FIELDS)
            for f in FIELDS[:-1]:  # without the always-filled `action`
                if raw_vals[f] is not None:
                    excl_action["filled_raw"] += 1
                    excl_action["wrong_raw"] += int(exp is None or not _field_ok(f, raw_vals[f], exp.get(f)))
            if v.usable:
                n["usable"] += 1
                vexp = exp_by.get((v.item_id or "", v.start_date or ""))
                ver_vals = {
                    "states": v.states,
                    "start_date": v.start_date,
                    "end_date": v.end_date,
                    "discount_pct": v.discount_pct,
                    "action": v.action,
                }
                if vexp is None:
                    n["usable_wrong_key"] += 1
                elif any(
                    ver_vals[f] is not None and not _field_ok(f, ver_vals[f], vexp.get(f)) for f in FIELDS
                ):
                    n["usable_any_field_wrong"] += 1
                for f in FIELDS[:-1]:
                    if ver_vals[f] is not None:
                        excl_action["filled_ver"] += 1
                        excl_action["wrong_ver"] += int(
                            vexp is None or not _field_ok(f, ver_vals[f], vexp.get(f))
                        )
            else:
                n["unusable"] += 1
                n["correct_key_made_unusable"] += exp is not None
                n["fully_correct_made_unusable"] += raw_all_ok
    n["verified_but_wrong_records"] = n["usable_wrong_key"] + n["usable_any_field_wrong"]
    rates = {
        f"rate_{k}": round(v / max(1, excl_action[k.replace("wrong", "filled")]), 6)
        for k, v in excl_action.items()
        if k.startswith("wrong")
    }
    return {"counts": n, "hallucination_excluding_action_field": {**excl_action, **rates}}


def per_email_f1(
    emails: list[Email], key: list[dict[str, Any]], outputs: dict[str, Any], items: set[str]
) -> pd.DataFrame:
    rows = []
    for k in key:
        s, _ = score(
            [e for e in emails if e.email_id == k["email_id"]],
            [k],
            {k["email_id"]: outputs.get(k["email_id"])},
            items,
            "x",
        )
        exp = len(k["expected"])
        p, r = s["record_precision"], s["record_recall"]
        tp = round(r * exp)  # per-email true positives
        npred = (
            round(tp / p)
            if p > 0
            else (0 if outputs.get(k["email_id"]) is None else len(outputs[k["email_id"]].events))
        )
        rows.append({"email_id": k["email_id"], "tp": tp, "pred": npred, "gold": exp})
    return pd.DataFrame(rows)


def paired_f1_bootstrap(a: pd.DataFrame, b: pd.DataFrame, reps: int = 4000) -> dict[str, Any]:
    """Email-level paired bootstrap of record F1(a) - F1(b) (micro F1 over resampled emails)."""
    rng = np.random.default_rng(SEED)
    m = a.merge(b, on="email_id", suffixes=("_a", "_b"))

    def f1(tp: np.ndarray, pred: np.ndarray, gold: np.ndarray) -> float:
        p = tp.sum() / pred.sum() if pred.sum() else 0.0
        r = tp.sum() / gold.sum() if gold.sum() else 0.0
        return 2 * p * r / (p + r) if p + r else 0.0

    pt = f1(m.tp_a.values, m.pred_a.values, m.gold_a.values) - f1(
        m.tp_b.values, m.pred_b.values, m.gold_b.values
    )
    d = []
    for _ in range(reps):
        i = rng.integers(0, len(m), len(m))
        s = m.iloc[i]
        d.append(
            f1(s.tp_a.values, s.pred_a.values, s.gold_a.values)
            - f1(s.tp_b.values, s.pred_b.values, s.gold_b.values)
        )
    return {
        "point_pp": round(100 * pt, 2),
        "ci95_pp": [round(100 * float(np.percentile(d, q)), 2) for q in (2.5, 97.5)],
        "emails": len(m),
        "reps": reps,
        "seed": SEED,
    }


def signal_dev() -> dict[str, Any]:
    emails, key, items = load_dev()
    stored = json.loads((ROOT / "reports" / "eval_results.json").read_text())["signal"]["results"]
    out: dict[str, Any] = {
        "emails": len(emails),
        "gold_records": sum(len(k["expected"]) for k in key),
        "no_promo_emails": sum(not k["is_promo_related"] for k in key),
        "multi_record_emails": sum(len(k["expected"]) > 1 for k in key),
        "tags": pd.Series([t for k in key for t in k["tags"]]).value_counts().to_dict(),
        "systems": {},
    }
    per: dict[str, pd.DataFrame] = {}
    for path in sorted(DEV.glob("extractions_*.jsonl")):
        name = path.stem.replace("extractions_", "")
        outputs = load_extractions(path)
        s, _ = score(emails, key, outputs, items, name)
        reproduced = all(
            abs(s[k] - stored[name][k]) < 1e-12
            for k in (
                "record_f1",
                "verified_record_f1",
                "hallucination_rate_raw",
                "hallucination_rate_verified",
            )
        )
        out["systems"][name] = {
            **{
                k: s[k]
                for k in (
                    "record_precision",
                    "record_recall",
                    "record_f1",
                    "verified_record_f1",
                    "hallucination_rate_raw",
                    "hallucination_rate_verified",
                )
            },
            "reproduces_stored_dev_report": reproduced,
            **record_audit(emails, key, outputs, items),
        }
        per[name] = per_email_f1(emails, key, outputs, items)
    if "agent_claude-haiku-5-5" in per and "regex" in per:
        out["paired_bootstrap_haiku_minus_regex_raw_f1"] = paired_f1_bootstrap(
            per["agent_claude-haiku-5-5"], per["regex"]
        )
    for m in ("sonnet", "opus"):
        n = f"agent_claude-{m}-5-5"
        if n in per:
            out[f"paired_bootstrap_{m}_minus_haiku_raw_f1"] = paired_f1_bootstrap(
                per[n], per["agent_claude-haiku-5-5"]
            )
    return out


def frozen_aggregates() -> dict[str, Any]:
    """Frozen-test claims rebuilt from aggregate ratios in reports/eval_results_test.json (no case-level file)."""
    t = json.loads((ROOT / "reports" / "eval_results_test.json").read_text())
    s, rc = t["signal"]["results"], t["rootcause"]
    h, r = s["agent_claude-haiku-5-5"], s["regex"]
    a, rb = rc["agent"], rc["rule_baseline"]
    n = a["cases"]
    agent_k, rule_k = round(a["raw_top1_accuracy"] * n), round(a["rule_top1_same_cases"] * n)
    passed = round(a["gated_pass_rate"] * n)
    return {
        "run_id": t["run_id"],
        "signal": {
            "emails": h["emails"],
            "gold_records": h["expected_records"],
            "haiku_raw_f1": h["record_f1"],
            "regex_raw_f1": r["record_f1"],
            "haiku_verified_f1": h["verified_record_f1"],
            "regex_verified_f1": r["verified_record_f1"],
            "haiku_raw_P_R": [frac(h["record_precision"], 200), frac(h["record_recall"], 200)],
            "regex_raw_P_R": [frac(r["record_precision"], 200), frac(r["record_recall"], 200)],
            "haiku_hallucination_raw": [h["hallucination_rate_raw"], frac(h["hallucination_rate_raw"])],
            "haiku_hallucination_verified": [
                h["hallucination_rate_verified"],
                frac(h["hallucination_rate_verified"]),
                "or any multiple, e.g. 22/436",
            ],
            "regex_hallucination_raw": [r["hallucination_rate_raw"], frac(r["hallucination_rate_raw"])],
            "regex_hallucination_verified": [
                r["hallucination_rate_verified"],
                frac(r["hallucination_rate_verified"]),
            ],
            "note": "fractions are the smallest denominators matching the stored float; unit = filled fields "
            "(states, start, end, discount, action) of raw records / of usable verified records",
        },
        "rootcause": {
            "cases_agent": n,
            "cases_rule_full_set": rb["cases"],
            "agent_correct": agent_k,
            "rule_correct_same_35": rule_k,
            "agent_acc": a["raw_top1_accuracy"],
            "agent_acc_wilson95": wilson(agent_k, n),
            "rule_acc_same_cases": a["rule_top1_same_cases"],
            "rule_acc_wilson95": wilson(rule_k, n),
            "rule_acc_full_105": rb["top1_accuracy"],
            "gated_passed": passed,
            "gated_correct": round(a["gated_top1_accuracy"] * passed),
            "unsupported_before": f"{round(a['unsupported_claim_rate_before_gate'] * n)}/{n}",
            "unsupported_after": f"0/{passed} (blocked findings removed from the denominator)",
            "citation_validity_before": [
                a["citation_validity_before_gate"],
                frac(a["citation_validity_before_gate"], 300),
            ],
            "citation_validity_after": "constant 1.0 in agent_summary (by construction)",
            "cases_by_cause": a["cases_by_cause"],
            "paired_bootstrap_stored": t.get("robustness", {}).get("rootcause_agent_vs_rule"),
        },
        "guardrails": t["guardrails"],
        "llm_spend_usd_at_eval_final": t["llm_spend_usd"],
    }


def rootcause_dev() -> dict[str, Any]:
    d = pd.read_csv(ROOT / "reports" / "rootcause_agent_dev.csv")
    cases = pd.read_csv(ROOT / "reports" / "rootcause_cases_dev.csv")
    m = d.merge(cases[["case_id", "rule_pred"]], on="case_id")
    a_ok, r_ok = m["agent_raw"] == m["truth"], m["rule_pred"] == m["truth"]
    unsafe = {"data_error", "promo_missing_or_misforecast"}
    return {
        "cases": len(m),
        "agent_correct": int(a_ok.sum()),
        "rule_correct": int(r_ok.sum()),
        "both": int((a_ok & r_ok).sum()),
        "agent_only": int((a_ok & ~r_ok).sum()),
        "rule_only": int((~a_ok & r_ok).sum()),
        "neither": int((~a_ok & ~r_ok).sum()),
        "agent_unsafe_errors": int((~a_ok & m["agent_raw"].isin(unsafe)).sum()),
        "rule_unsafe_errors": int((~r_ok & m["rule_pred"].isin(unsafe)).sum()),
        "status_counts": d["status"].value_counts().to_dict(),
        "latency_per_case_s": {
            "p50": float(d["latency_s"].quantile(0.5)),
            "p95": float(d["latency_s"].quantile(0.95)),
            "max": float(d["latency_s"].max()),
        },
        "cost_per_case_usd": {
            "mean": float(d["cost_usd"].mean()),
            "p95": float(d["cost_usd"].quantile(0.95)),
            "max": float(d["cost_usd"].max()),
        },
        "per_cause": m.assign(a=a_ok, r=r_ok).groupby("truth")[["a", "r"]].sum().astype(int).to_dict("index"),
    }


def ledger() -> dict[str, Any]:
    d = pd.read_csv(ROOT / "reports" / "MFA_LLM_Cost_Ledger.csv")
    g = d.groupby(["task", "model"]).agg(
        calls=("cost_usd", "size"),
        cost_usd=("cost_usd", "sum"),
        input_tokens=("input_tokens", "sum"),
        output_tokens=("output_tokens", "sum"),
        cache_read=("cache_read", "sum"),
        cache_write=("cache_write", "sum"),
        unique_prompts=("prompt_hash", "nunique"),
        latency_p50=("latency_s", "median"),
        latency_p95=("latency_s", lambda s: s.quantile(0.95)),
    )
    sig = d[d["task"] == "signal"]
    repeat = sig.groupby(["model", "prompt_hash"]).size()
    rc = (
        d[d["task"] == "rootcause"]
        .groupby("prompt_hash")
        .agg(turns=("cost_usd", "size"), cost=("cost_usd", "sum"))
    )
    return {
        "rows": len(d),
        "total_usd": round(float(d["cost_usd"].sum()), 6),
        "first_ts": d["ts_utc"].min(),
        "last_ts": d["ts_utc"].max(),
        "modes": d["mode"].value_counts().to_dict(),
        "batch_rows": int(d["batch"].astype(str).eq("True").sum()),
        "by_task_model": json.loads(g.round(4).reset_index().to_json(orient="records")),
        "signal_repeat_calls_same_prompt": int((repeat - 1).clip(lower=0).sum()),
        "signal_repeat_cost_usd": round(
            float(sig[sig.duplicated(["model", "prompt_hash"])]["cost_usd"].sum()), 4
        ),
        "rootcause_prompts": len(rc),
        "rootcause_turns_per_prompt": {"mean": float(rc["turns"].mean()), "max": int(rc["turns"].max())},
        "rootcause_cost_per_prompt_usd": {
            "mean": float(rc["cost"].mean()),
            "p95": float(rc["cost"].quantile(0.95)),
            "max": float(rc["cost"].max()),
        },
        "cost_basis": "estimated: tokens x cached price table in mfa/ai_agents/llm.py (not provider-reported)",
    }


def main() -> None:
    res = {
        "label": "Reconstruction from permitted evidence; frozen case-level files not opened",
        "signal_dev": signal_dev(),
        "frozen_aggregates": frozen_aggregates(),
        "rootcause_dev": rootcause_dev(),
        "ledger": ledger(),
    }
    OUT.write_text(json.dumps(res, indent=2, default=str))
    print(json.dumps(res, indent=1, default=str)[:12000])


if __name__ == "__main__":
    main()
