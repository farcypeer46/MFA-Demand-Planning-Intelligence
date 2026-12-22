"""Phase 3 audit: worked examples from CACHED development outputs (recorded Haiku extractions, no new calls).

Writes docs/phase3_audit/worked_examples.md: email text, answer key, recorded raw extraction, verifier result, and
the reconciliation status stored in the development promo_reconciliation table. Development inbox only.
Run: PYTHONPATH=. uv run python docs/phase3_audit/worked_examples.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb

from mfa.ai_agents.signal_agent import Email, verify_event
from mfa.model_validation.eval_signal import FIELDS, _field_ok, _raw_discount
from mfa.promo_intake import load_extractions

ROOT = Path(__file__).resolve().parents[2]
DEV = ROOT / "data" / "signals" / "dev"
OUT = Path(__file__).parent / "worked_examples.md"
MODEL = "agent_claude-haiku-5-5"


def main() -> None:
    emails = {r["email_id"]: r for r in map(json.loads, (DEV / "emails.jsonl").read_text().splitlines())}
    key = {r["email_id"]: r for r in map(json.loads, (DEV / "answer_key.jsonl").read_text().splitlines())}
    ext = load_extractions(DEV / f"extractions_{MODEL}.jsonl")
    con = duckdb.connect(str(ROOT / "data" / "processed" / "mfa.duckdb"), read_only=True)
    items = set(con.execute("SELECT DISTINCT item_id FROM item_master").df()["item_id"])
    recon = con.execute("SELECT * FROM promo_reconciliation WHERE split = 'dev'").df()
    con.close()

    def rows_for(eid: str) -> list[dict[str, Any]]:
        e = emails[eid]
        em = Email(eid, e["sent_date"], e["subject"], e["body"])
        out = ext.get(eid)
        res = []
        for ev in out.events if out else []:
            v = verify_event(ev, em, items)
            exp = next(
                (
                    x
                    for x in key[eid]["expected"]
                    if (x["item_id"], x["start_date"]) == ((ev.item_id or "").upper(), ev.start_date or "")
                ),
                None,
            )
            raw = {
                "states": ev.states,
                "start_date": ev.start_date,
                "end_date": ev.end_date,
                "discount_pct": _raw_discount(ev),
                "action": ev.action,
            }
            wrong = [f for f in FIELDS if exp is None or not _field_ok(f, raw[f], exp.get(f))]
            res.append(
                {
                    "item": ev.item_id,
                    "raw": raw,
                    "quotes": {
                        "discount": ev.discount_quote,
                        "start": ev.start_date_quote,
                        "end": ev.end_date_quote,
                        "states": ev.states_quote,
                    },
                    "usable": v.usable,
                    "rejected": v.rejected,
                    "fields_wrong_vs_key": wrong,
                    "verified": {
                        "states": v.states,
                        "start": v.start_date,
                        "end": v.end_date,
                        "discount": v.discount_pct,
                        "action": v.action,
                    },
                }
            )
        return res

    def pick(tag: str, pred: Any = None) -> str | None:
        for eid, k in key.items():
            if tag in k["tags"] and (pred is None or pred(eid)):
                return eid
        return None

    def first_where(cond: Any) -> str | None:
        return next((eid for eid in key if cond(rows_for(eid))), None)

    chosen = {
        "1. Straightforward promotion": next(
            eid for eid, k in key.items() if k["is_promo_related"] and not k["tags"]
        ),
        "2. Multiple SKUs": pick("multi_item"),
        "3. Revision": pick("revision"),
        "4. Cancellation": pick("cancellation"),
        "5. Ambiguous or incomplete (missing discount + relative date)": pick(
            "missing_discount", lambda e: "relative_date" in key[e]["tags"]
        )
        or pick("missing_discount"),
        "6. AI mistake caught by verification": first_where(
            lambda rs: any(r["rejected"] and r["fields_wrong_vs_key"] for r in rs)
        ),
        "7. Verified but wrong (passes every check, disagrees with the answer key)": first_where(
            lambda rs: any(r["usable"] and not r["rejected"] and r["fields_wrong_vs_key"] for r in rs)
        ),
    }
    lines = [
        "# Worked examples (development inbox, recorded Haiku extractions)",
        "",
        "SYNTHETIC-TEMPLATE emails built from REAL M5 price cuts. Model outputs are RECORDED development outputs "
        f"(`data/signals/dev/extractions_{MODEL}.jsonl`), re-verified offline by `verify_event`. No new AI call.",
        "",
    ]
    for title, eid in chosen.items():
        lines += [f"## {title}", ""]
        if eid is None:
            lines += ["No case of this kind in the development inbox.", ""]
            continue
        e, k = emails[eid], key[eid]
        rc = recon[recon["email_id"] == eid][["item_id", "state_id", "status", "conflict"]]
        lines += [
            f"Email `{eid}` (sent {e['sent_date']}, tags: {', '.join(k['tags']) or 'none'})",
            "",
            "```",
            f"Subject: {e['subject']}",
            e["body"],
            "```",
            "",
            "Answer key:",
            "```json",
            json.dumps(k["expected"], indent=1),
            "```",
            "",
            "Recorded extraction and verification:",
            "```json",
            json.dumps(rows_for(eid), indent=1, default=str),
            "```",
            "",
            "Reconciliation (stored dev table):",
            "",
            "\n".join(
                f"- {r.item_id} {r.state_id}: {r.status} (conflict={r.conflict})" for r in rc.itertuples()
            )
            if len(rc)
            else "(no reconciliation row: record not usable)",
            "",
        ]
    OUT.write_text("\n".join(lines))
    print({t: v for t, v in chosen.items()})


if __name__ == "__main__":
    main()
