"""Phase 3 fix7 diagnostics, BEFORE any rule change (read only; no API call; development weeks only).

Runs the current registered rules (ruleset fix6, arm B 1.4) unchanged and measures, per population:
- investigations that list both `possible_temporary_fluctuation` and `persistent_forecast_bias`;
- noise bands >= 100% and the share of zero-sales weeks behind them;
- for the cycle cases: whether the investigated week is the card week, and whether the 4-week bias condition (E4) and
  a deviation (E1/E2) also hold at the card week;
- 4-week bias in units next to the ratio, with the 4-week sales total that the ratio divides by.

Populations: the 32 M5 cycle cases (as-of week 263, ids from the integration 4.1 evidence), the 200 M5 development
cases (weeks 232 to 260, as in fix3 and fix6) and the 60 registered FreshRetailNet cases (arms A and B).
The M5 development database ends at week 264; frozen weeks 265 to 277 are not in it.

Run from the repository root: PYTHONPATH=. python docs/phase3_fix7/scripts/diagnose.py <output json>
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

from mfa.investigation import runner as rn
from mfa.investigation.settings import default_settings
from mfa.investigation.tools import frn_open
from mfa.investigation.tools_m5 import detect_m5, m5_case, m5_open
from mfa.model_validation.eval_investigation import _case

CYCLE_EVIDENCE = Path("docs/phase4_1_integration/evidence/m5_case_comparison.json")
SAMPLING = Path("docs/phase3_remediation/sampling_manifest.json")
AS_OF = 263


def summarize(res: Any) -> dict[str, Any]:
    sub = res.submission
    names = [f.finding for f in sub.findings]
    w = res.case.period_end
    recs = {
        r.metric: r
        for r in res.registry.records.values()
        if r.tool == "get_forecast_history" and (r.metric != "forecast_pct_error" or r.period_end == w)
    }
    return {
        "findings": names,
        "action": sub.recommended_action,
        "sufficient": sub.evidence_sufficient,
        "fluctuation_and_bias": "possible_temporary_fluctuation" in names and "persistent_forecast_bias" in names,
        "noise_band": recs["noise_band_abs_pct_error"].value if "noise_band_abs_pct_error" in recs else None,
        "pct_error": recs["forecast_pct_error"].value if "forecast_pct_error" in recs else None,
        "bias_4wk": recs["forecast_bias_4wk"].value if "forecast_bias_4wk" in recs else None,
        "state": res.report.state if res.report else None,
    }


def series_detail(con: Any, item: str, state: str, w: int) -> dict[str, Any]:
    """Weekly units and lag-1 forecasts behind the band (weeks w-30..w-1) and the 4-week bias (w-3..w)."""
    rows = con.execute(
        "SELECT x.week_idx, x.units, f.fcst FROM m5_weekly x LEFT JOIN m5_forecast_versions f ON f.item_id = x.item_id "
        "AND f.state_id = x.state_id AND f.target_week = x.week_idx AND f.lag = 1 "
        "WHERE x.item_id = ? AND x.state_id = ? AND x.week_idx BETWEEN ? AND ? ORDER BY 1",
        [item, state, w - 30, w],
    ).fetchall()
    prior = [(a, f) for k, a, f in rows if k < w and f is not None and f > 0]
    last4 = [(a, f) for k, a, f in rows if k > w - 4 and f is not None]
    ape = [abs(a - f) / f for a, f in prior]
    sa, sf = sum(a for a, _ in last4), sum(f for _, f in last4)
    return {
        "prior_weeks": len(prior),
        "prior_zero_sales_share": round(sum(a == 0 for a, _ in prior) / len(prior), 4) if prior else None,
        "band_q90": round(float(np.quantile(ape, 0.9)), 4) if len(ape) >= 4 else None,
        "band_q90_positive_sales_only": round(float(np.quantile([abs(a - f) / f for a, f in prior if a > 0], 0.9)), 4)
        if sum(a > 0 for a, _ in prior) >= 4
        else None,
        "sales_4wk": sa,
        "forecast_4wk": round(sf, 4),
        "bias_4wk_units": round(sf - sa, 4),
        "bias_4wk_ratio": round((sf - sa) / sa, 4) if sa > 0 else None,
        "same_sign_4wk": len(last4) == 4 and abs(sum(np.sign(f - a) for a, f in last4)) == 4,
    }


def case_row(con: Any, s: Any, case: Any) -> dict[str, Any]:
    res = rn.run_deterministic(con, s, case, "B")
    out = summarize(res)
    return {"case_id": case.case_id, "direction": case.direction, "codes": case.exception_codes, **out}


def m5_cycle(con: Any, s: Any) -> list[dict[str, Any]]:
    ev = json.loads(CYCLE_EVIDENCE.read_text())["cases"]
    det = detect_m5(con, s, (AS_OF - 3, AS_OF))
    by_id = {r["case_id"]: r for _, r in det.iterrows()}
    card_week = {f"{r['item_id']}-{r['state_id']}": r for _, r in det[det.week_idx == AS_OF].iterrows()}
    rows = []
    for c in ev:
        cid = c["investigation_id"].replace("INV-B-", "")
        case = m5_case(by_id[cid])
        r = case_row(con, s, case)
        key = f"{case.product}-{case.location.removeprefix('state_')}"
        at_card = card_week.get(key)
        r.update(
            {
                "investigated_week": case.week_idx,
                "card_week": AS_OF,
                "card_cause": c["candidate"]["card_cause"],
                "card_contradiction_fix6": c["candidate"]["card_vs_investigation_contradiction"],
                "card_week_detected": at_card is not None,
                "card_week_codes": str(at_card["codes"]).split(",") if at_card is not None else None,
                "detail_investigated_week": series_detail(con, case.product, key.split("-")[-1], case.week_idx),
                "detail_card_week": series_detail(con, case.product, key.split("-")[-1], AS_OF),
            }
        )
        rows.append(r)
    return rows


def m5_dev(con: Any, s: Any) -> list[dict[str, Any]]:
    det = detect_m5(con, s, (232, 260)).head(200)
    rows = []
    for _, r in det.iterrows():
        case = m5_case(r)
        row = case_row(con, s, case)
        row["detail"] = series_detail(con, case.product, case.location.removeprefix("state_"), case.week_idx)
        rows.append(row)
    return rows


def frn(s: Any) -> list[dict[str, Any]]:
    con, cases = frn_open(s), rn.load_frn_cases(s)
    manifest = json.loads(SAMPLING.read_text())
    out = []
    for x in manifest["live_ai_sample"]:
        case = _case(cases, x["case_id"])
        for arm in ("A", "B"):
            res = rn.run_deterministic(con, s, case, arm)
            out.append({"case_id": case.case_id, "arm": arm, "direction": case.direction, **summarize(res)})
    return out


def tally(rows: list[dict[str, Any]]) -> dict[str, Any]:
    band = [r["noise_band"] for r in rows if r["noise_band"] is not None]
    return {
        "n": len(rows),
        "fluctuation_and_bias": sum(r["fluctuation_and_bias"] for r in rows),
        "fluctuation": sum("possible_temporary_fluctuation" in r["findings"] for r in rows),
        "bias": sum("persistent_forecast_bias" in r["findings"] for r in rows),
        "band_ge_1": sum(b >= 1.0 for b in band),
        "band_eq_1": sum(b == 1.0 for b in band),
        "band_missing": len(rows) - len(band),
        "actions": dict(Counter(r["action"] for r in rows)),
        "sufficient": sum(bool(r["sufficient"]) for r in rows),
        "states": dict(Counter(r["state"] for r in rows)),
    }


def main() -> None:
    s = default_settings()
    assert s.ruleset == "fix6", s.ruleset
    con = m5_open(s)
    assert con.execute("SELECT max(week_idx) FROM m5_weekly").fetchone()[0] <= 264
    cyc, dev = m5_cycle(con, s), m5_dev(con, s)
    fr = frn(s)
    cyc_mis = [r for r in cyc if r["investigated_week"] != r["card_week"]]
    res = {
        "label": "MEASURED offline diagnostics under the current rules (fix6). Development weeks only. Not an evaluation.",
        "ruleset": s.ruleset,
        "summary": {
            "m5_cycle_32": tally(cyc),
            "m5_dev_200": tally(dev),
            "frn_60_arm_A": tally([r for r in fr if r["arm"] == "A"]),
            "frn_60_arm_B": tally([r for r in fr if r["arm"] == "B"]),
            "m5_cycle_period_mismatch": {
                "n": len(cyc_mis),
                "card_week_also_detected": sum(r["card_week_detected"] for r in cyc_mis),
                "e4_same_sign_at_card_week": sum(r["detail_card_week"]["same_sign_4wk"] for r in cyc_mis),
            },
            "m5_dev_band_ge_1_zero_share": [
                r["detail"]["prior_zero_sales_share"] for r in dev if (r["noise_band"] or 0) >= 1.0
            ],
        },
        "m5_cycle_32": cyc,
        "m5_dev_200": dev,
        "frn_60": fr,
    }
    Path(sys.argv[1]).write_text(json.dumps(res, indent=1, default=str) + "\n")
    sys.stdout.write(json.dumps(res["summary"], indent=1, default=str) + "\n")


if __name__ == "__main__":
    main()
