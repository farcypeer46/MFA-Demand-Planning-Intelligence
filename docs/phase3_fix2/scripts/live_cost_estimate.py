"""Phase 3 fix2: cost and runtime estimate for a live re-evaluation (no API call). Writes evidence/live_cost_estimate.json.

Dry-run size of fix2 vs fix1 inputs on the same 60 cases, applied to the cost and time fix1 actually recorded.
Run from the repository root: python docs/phase3_fix2/scripts/live_cost_estimate.py
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

from mfa.investigation import runner as rn
from mfa.investigation.settings import default_settings, settings_for
from mfa.investigation.tools import frn_open
from mfa.model_validation.eval_investigation import dry_run_costs

OLD = Path("docs/phase3_remediation")


def main() -> None:
    s = default_settings()
    con, cases = frn_open(s), rn.load_frn_cases(s)
    manifest = json.loads((OLD / "sampling_manifest.json").read_text())
    model = json.loads((OLD / "dry_run_costs.json").read_text())["model_for_live_comparison"]
    dry = {e: dry_run_costs(con, settings_for(s, e), cases, manifest)[model] for e in ("fix1", "fix2")}
    rows = [json.loads(x) for x in (OLD / "fix1/registered/live_ai_progress.jsonl").read_text().splitlines()]
    out: dict[str, object] = {
        "label": "ESTIMATED from recorded fix1 cost and dry-run input size",
        "model": model,
    }
    total = {"registered": 0.0, "pilot": 0.0, "conservative": 0.0}
    for arm in ("C", "D"):
        got = [r for r in rows if r["arm"] == arm]
        mean = sum(r["cost_usd"] for r in got) / len(got)
        ratio = dry["fix2"][f"arm_{arm}_expected_mean"] / dry["fix1"][f"arm_{arm}_expected_mean"]
        key = "arm_C_conservative_mean" if arm == "C" else "arm_D_conservative_mean_capped"
        out[arm] = {
            "fix1_recorded_mean_usd": mean,
            "fix2_to_fix1_dry_run_ratio": ratio,
            "fix2_expected_mean_usd": mean * ratio,
            "fix2_conservative_mean_usd": dry["fix2"][key],
            "fix1_recorded_mean_latency_s": sum(r["latency_s"] for r in got) / len(got),
        }
        total["registered"] += 60 * mean * ratio
        total["pilot"] += 5 * mean * ratio
        total["conservative"] += 65 * dry["fix2"][key]
    out["total_usd"] = total
    session = json.loads((OLD / "fix1/registered/live_ai_run_meta.json").read_text())["sessions"][0]
    t0, t1 = (dt.datetime.fromisoformat(session[k]) for k in ("started_utc", "ended_utc"))
    out["fix1_registered_wall_minutes"] = (t1 - t0).total_seconds() / 60
    Path("docs/phase3_fix2/evidence/live_cost_estimate.json").write_text(json.dumps(out, indent=1) + "\n")
    sys.stdout.write(json.dumps(out, indent=1) + "\n")


if __name__ == "__main__":
    main()
