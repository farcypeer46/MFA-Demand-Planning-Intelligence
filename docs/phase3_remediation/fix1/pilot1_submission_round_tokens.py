"""Technical fix 1 diagnostic: how much of each pilot submission round's output is the visible submission.

Development cases only (pilot 1). Uses the token-counting endpoint (count_tokens; generates nothing, records no cost).
For every submission round: output tokens billed, tokens of the visible submission JSON, visible text characters and
the block types returned. Run:
PYTHONPATH=. uv run python docs/phase3_remediation/fix1/pilot1_submission_round_tokens.py
"""

from __future__ import annotations

import json
from pathlib import Path

from mfa.config import load_env_file

HERE = Path(__file__).resolve().parent
MODEL = "claude-haiku-5-5"


def main() -> None:
    load_env_file(HERE.parents[2])
    import anthropic

    cl = anthropic.Anthropic()

    def n(text: str) -> int:
        return int(
            cl.messages.count_tokens(model=MODEL, messages=[{"role": "user", "content": text}]).input_tokens
        )

    base = n("x") - 1
    rows = []
    for line in (HERE / "pilot1" / "live_ai_progress.jsonl").read_text().splitlines():
        r = json.loads(line)
        last = r["round_log"][-1]
        sub = r["raw_submissions"][-1]
        js = json.dumps(sub, separators=(",", ":"))
        vis = n(js) - base
        rows.append(
            {
                "case_id": r["case_id"],
                "arm": r["arm"],
                "block_types": last["block_types"],
                "output_tokens": last["output_tokens"],
                "visible_submission_tokens": vis,
                "visible_text_chars": last["text_chars"],
                "non_submission_output_tokens": last["output_tokens"] - vis,
            }
        )
    (HERE / "pilot1_submission_round_tokens.json").write_text(
        json.dumps({"model": MODEL, "rows": rows}, indent=1)
    )
    for x in rows:
        print(
            x["case_id"],
            x["arm"],
            x["block_types"],
            x["output_tokens"],
            x["visible_submission_tokens"],
            x["non_submission_output_tokens"],
        )


if __name__ == "__main__":
    main()
