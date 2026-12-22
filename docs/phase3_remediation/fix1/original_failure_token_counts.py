"""Original-failure diagnostic (technical fix 1, ADR-036): exact token counts of the 14 stored v1 submissions.

Uses the token-counting endpoint (count_tokens; generates nothing, records no cost). Reads the v1 progress file and
the cost ledger; prints and writes counts only. Run:
PYTHONPATH=. uv run python docs/phase3_remediation/fix1/original_failure_token_counts.py docs/phase3_remediation/fix1/original_failure_token_counts.json
"""
import json, csv, sys
from pathlib import Path
from mfa.config import load_env_file
load_env_file(Path.cwd())
import anthropic
cl = anthropic.Anthropic()
M = "claude-haiku-5-5"
def n(text):
    return cl.messages.count_tokens(model=M, messages=[{"role": "user", "content": text}]).input_tokens
base = n("x")
rs = [json.loads(l) for l in open("docs/phase3_remediation/live_ai_progress.jsonl")]
led = [r for r in csv.DictReader(open("reports/MFA_LLM_Cost_Ledger.csv")) if r["ts_utc"] >= "2026-12-21T21" and r["task"] == "investigation_D"]
i = 0; out = []
for r in [x for x in rs if x["arm"] == "D"]:
    calls = led[i:i + r["rounds"]]; i += r["rounds"]
    if r["status"] != "incomplete": continue
    subr = sorted({s["round"] for s in r["steps"] if s["status"] == "invalid_submission"})
    for k, sr in enumerate(subr):
        sub = r["raw_submissions"][k]
        js = json.dumps(sub, separators=(",", ":"))
        ids = js.count('"ev_')
        out.append({"case": r["case_id"], "round_output_tokens": int(calls[sr - 1]["output_tokens"]),
                    "submission_json_tokens": n(js) - base + 1, "evidence_id_mentions": ids,
                    "rationale_tokens": n(sub["rationale"]) - base + 1, "json_chars": len(js)})
one_id = n("ev_75f9380b31e3e4") - base + 1
Path(sys.argv[1]).write_text(json.dumps({"model": M, "baseline_tokens_for_x": base, "tokens_per_evidence_id_example": one_id, "rows": out}, indent=1))
print("rows", len(out), "tokens per evidence id", one_id)
for o in out: print(o["round_output_tokens"], o["submission_json_tokens"], o["evidence_id_mentions"], o["rationale_tokens"], o["json_chars"])
