"""Signal Agent scoring against the answer key (docs/MFA_Evaluation_Plan_PreRegistered.md section 5)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from mfa.ai_agents.schemas import PromoEvent, SignalExtraction
from mfa.ai_agents.signal_agent import Email, VerifiedEvent, verify_event
from mfa.data_contracts.ids import ITEM_PATTERN

FIELDS = ["states", "start_date", "end_date", "discount_pct", "action"]


def _raw_discount(ev: PromoEvent) -> float | None:
    """Discount implied by the raw (unverified) extraction, computed in Python."""
    if ev.discount_pct is not None:
        return float(ev.discount_pct)
    if ev.promo_price is not None and ev.regular_price:
        return round(100 * (1 - ev.promo_price / ev.regular_price), 1)
    if ev.amount_off is not None and ev.regular_price:
        return round(100 * ev.amount_off / ev.regular_price, 1)
    return None


def _field_ok(name: str, got: Any, exp: Any) -> bool:
    if name == "discount_pct":
        if got is None or exp is None:
            return got is None and exp is None
        return abs(float(got) - float(exp)) <= 1.0
    if name == "states":
        return (sorted(got) if got else None) == (sorted(exp) if exp else None)
    return bool(got == exp)


def score(
    emails: list[Email],
    key: list[dict[str, Any]],
    outputs: dict[str, SignalExtraction | None],
    known_items: set[str],
    system: str,
) -> tuple[dict[str, Any], pd.DataFrame]:
    """Score raw and verified extraction. Returns (summary, per-field rows for error analysis)."""
    by_id = {e.email_id: e for e in emails}
    rows: list[dict[str, Any]] = []
    tp = fp = fn = 0
    tp_v = fp_v = 0
    halluc_raw = halluc_ver = filled_raw = filled_ver = 0
    null_ok = null_total = 0
    relevant_ok = 0
    schema_valid = sum(1 for e in emails if outputs.get(e.email_id) is not None)
    for k in key:
        email = by_id[k["email_id"]]
        out = outputs.get(k["email_id"])
        exp_list = k["expected"]
        if out is None:
            fn += len(exp_list)
            continue
        relevant_ok += int(out.is_promo_related == k["is_promo_related"])
        ver: list[VerifiedEvent] = [verify_event(ev, email, known_items) for ev in out.events]
        exp_by = {(x["item_id"], x["start_date"]): x for x in exp_list}
        matched: set[tuple[str, str]] = set()
        matched_v: set[tuple[str, str]] = set()  # P3-19: one-to-one on the verified side too
        for ev, v in zip(out.events, ver, strict=True):
            raw_key = ((ev.item_id or "").upper(), ev.start_date or "")
            exp = exp_by.get(raw_key)
            if exp is not None and raw_key not in matched:
                tp += 1
                matched.add(raw_key)
            else:
                fp += 1
            ver_key = (v.item_id or "", v.start_date or "")
            if v.usable:
                if exp_by.get(ver_key) is not None and ver_key not in matched_v:
                    tp_v += 1
                    matched_v.add(ver_key)
                else:
                    fp_v += 1
            raw_vals = {
                "states": ev.states,
                "start_date": ev.start_date,
                "end_date": ev.end_date,
                "discount_pct": _raw_discount(ev),
                "action": ev.action,
            }
            ver_vals = {
                "states": v.states,
                "start_date": v.start_date,
                "end_date": v.end_date,
                "discount_pct": v.discount_pct,
                "action": v.action,
            }
            for f in FIELDS:
                truth = exp.get(f) if exp else None
                got_raw, got_ver = raw_vals[f], ver_vals[f]
                if got_raw is not None:
                    filled_raw += 1
                    halluc_raw += int(exp is None or not _field_ok(f, got_raw, truth))
                if got_ver is not None and v.usable:
                    filled_ver += 1
                    halluc_ver += int(exp_by.get(ver_key) is None or not _field_ok(f, got_ver, truth))
                if exp is not None and truth is None:
                    null_total += 1
                    null_ok += int(got_raw is None)
                rows.append(
                    {
                        "email_id": k["email_id"],
                        "tags": ";".join(k["tags"]),
                        "field": f,
                        "expected": truth,
                        "raw": got_raw,
                        "verified": got_ver if v.usable else None,
                        "correct_raw": exp is not None and _field_ok(f, got_raw, truth),
                        "rejected_reason": v.rejected.get(f, ""),
                    }
                )
        fn += len(set(exp_by) - matched)
    na = float("nan")  # P3-19: an empty denominator is n/a, never a misleading 0.0
    prec = tp / (tp + fp) if tp + fp else na
    rec = tp / (tp + fn) if tp + fn else na
    exp_total = sum(len(k["expected"]) for k in key)
    prec_v = tp_v / (tp_v + fp_v) if tp_v + fp_v else na
    rec_v = tp_v / exp_total if exp_total else na

    def f1(p_: float, r_: float) -> float:
        return na if p_ != p_ or r_ != r_ else (2 * p_ * r_ / (p_ + r_) if p_ + r_ else 0.0)

    df = pd.DataFrame(rows)
    field_acc = (
        df[df["expected"].notna() | df["raw"].notna()].groupby("field")["correct_raw"].mean().to_dict()
        if not df.empty
        else {}
    )
    summary = {
        "system": system,
        "emails": len(emails),
        "expected_records": exp_total,
        "record_precision": prec,
        "record_recall": rec,
        "record_f1": f1(prec, rec),
        "verified_record_precision": prec_v,
        "verified_record_recall": rec_v,
        "verified_record_f1": f1(prec_v, rec_v),
        "hallucination_rate_raw": halluc_raw / filled_raw if filled_raw else na,
        "hallucination_rate_verified": halluc_ver / filled_ver if filled_ver else na,
        "denominators": {
            "raw_records": tp + fp,
            "verified_usable_records": tp_v + fp_v,
            "filled_fields_raw": filled_raw,
            "filled_fields_verified": filled_ver,
        },
        "correct_null_rate": null_ok / null_total if null_total else float("nan"),
        "schema_valid_rate": schema_valid / len(emails) if emails else na,
        "relevance_accuracy": relevant_ok / len(key) if key else na,
        "field_accuracy": field_acc,
    }
    return summary, df


def offline_dev_metrics(signals_dir: Path) -> dict[str, dict[str, float]]:
    """Recorded-replay regression metrics (P3-16) on the committed DEVELOPMENT inbox only: every cached extraction is
    re-verified and re-scored offline (no API call, no frozen data). The item master is the answer key's items plus
    item codes written in the emails, so CI needs no processed database."""
    import re

    from mfa.model_validation import email_gen

    d = signals_dir / "dev"
    emails = [
        Email(r["email_id"], r["sent_date"], r["subject"], r["body"])
        for r in email_gen.load_jsonl(d / "emails.jsonl")
    ]
    key = email_gen.load_jsonl(d / "answer_key.jsonl")
    items = {x["item_id"] for k in key for x in k["expected"]}
    items |= {m.upper() for e in emails for m in re.findall(ITEM_PATTERN, e.text, re.I)}
    out: dict[str, dict[str, float]] = {}
    from mfa.promo_intake import load_extractions

    for path in sorted(d.glob("extractions_*.jsonl")):
        name = path.stem.replace("extractions_", "")
        summ, _ = score(emails, key, load_extractions(path), items, name)
        out[name] = {
            k: float(summ[k])
            for k in (
                "record_f1",
                "verified_record_f1",
                "hallucination_rate_raw",
                "hallucination_rate_verified",
            )
        }
    return out
