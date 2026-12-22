"""fix7 band selection (ADR-045 amendment revision 2, section 4): B1 (all prior misses) vs B2 (prior misses in the case direction).

Population (c): top 200 M5 detections by exposure in weeks 221-231. MODEL-SELECTION VALIDATION, not an untouched evaluation
(baseline diagnostics on these weeks were inspected in revision 1). The next-week outcome (weeks <= 232) is read only here.
Reuses the investigator's own functions: `tools_m5.m5_forecast_errors` (prior errors), `tools.noise_band` (both bands), the
E4 code of `detect_m5`. Offline, deterministic.

Run from the repository root:  PYTHONPATH=. python docs/phase3_fix7/scripts/band_selection.py <output json>
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from typing import Any

import numpy as np

from mfa.investigation import runner as rn
from mfa.investigation.settings import default_settings
from mfa.investigation.tools import noise_band
from mfa.investigation.tools_m5 import detect_m5, m5_case, m5_forecast_errors, m5_open

WEEKS = (221, 231)
N_CASES = 200
SEED = 20261222
RESAMPLES = 1000
MAX_UNDEFINED_SHARE = 0.05
CALIBRATION_SLACK = 0.05


def _sign(x: float) -> int:
    return int(np.sign(x))


def next_week(con: Any, item: str, state: str, w: int) -> tuple[float | None, float | None]:
    """A and lag-1 F of week w+1 (evaluation only)."""
    a = con.execute(
        "SELECT units FROM m5_weekly WHERE item_id = ? AND state_id = ? AND week_idx = ?",
        [item, state, w + 1],
    ).fetchone()
    f = con.execute(
        "SELECT fcst FROM m5_forecast_versions WHERE item_id = ? AND state_id = ? AND target_week = ? AND lag = 1",
        [item, state, w + 1],
    ).fetchone()
    return (None if a is None or a[0] is None else float(a[0])), (
        None if f is None or f[0] is None else float(f[0])
    )


def case_rows(s: Any) -> tuple[list[dict[str, Any]], Counter[str]]:
    con = m5_open(s)
    assert (
        con.execute("SELECT max(week_idx) FROM m5_weekly").fetchone()[0] <= 264
    )  # no frozen week in the database
    q, need = s.exceptions.noise_band_quantile, s.exceptions.min_prior_errors
    det = detect_m5(con, s, WEEKS).head(N_CASES)
    rows, excluded = [], Counter()
    for _, r in det.iterrows():
        case = m5_case(r)
        w, d = case.week_idx, case.direction
        errs = m5_forecast_errors(rn.new_context(con, s, case))
        e_w = errs[w][2]
        signed = [e[2] for k, e in errs.items() if k < w and np.isfinite(e[2])]
        b1, n1 = noise_band(signed, q, need)
        b2, n2 = noise_band(signed, q, need, d)
        if b1 is None:
            excluded["insufficient_history"] += 1
            continue
        a1, f1 = next_week(con, case.product, r["state_id"], w)
        if a1 is None or f1 is None or f1 <= 0:
            excluded["zero_or_missing_next_week_denominator"] += 1
            continue
        e1 = (a1 - f1) / f1
        e4 = "E4" in case.exception_codes

        def label(band: float | None) -> int:
            informative = band is not None and not (d == "down" and band >= 1.0)
            return int(informative and abs(e_w) <= band and not e4)  # type: ignore[operator]

        band_part = abs(e1) <= b1 and not (b1 >= 1.0 and e1 < 0)
        reverse = e1 == 0 or _sign(e1) != _sign(e_w)
        rows.append(
            {
                "case_id": case.case_id,
                "series": f"{case.product}-{r['state_id']}",
                "direction": d,
                "e_w": e_w,
                "e_next": e1,
                "E4": e4,
                "band_B1": b1,
                "n_B1": n1,
                "band_B2": b2,
                "n_B2": n2,
                "L_B1": label(b1),
                "L_B2": label(b2),
                "R": int(reverse or band_part),
                "R_sign": int(reverse),
                "next_in_direction": (e1 < 0) if d == "down" else (e1 > 0),
            }
        )
    con.close()
    return rows, excluded


def informativeness(rows: list[dict[str, Any]], lab: str, out: str) -> float | None:
    yes = [r[out] for r in rows if r[lab] == 1]
    no = [r[out] for r in rows if r[lab] == 0]
    return None if not yes or not no else float(np.mean(yes) - np.mean(no))


def diff(rows: list[dict[str, Any]], out: str = "R") -> float | None:
    a, b = informativeness(rows, "L_B2", out), informativeness(rows, "L_B1", out)
    return None if a is None or b is None else a - b


def calibration(rows: list[dict[str, Any]], k: str, nominal: float) -> dict[str, Any]:
    use = [r for r in rows if r[f"band_{k}"] is not None and r["next_in_direction"]]
    if not use:
        return {"n": 0, "coverage": None, "ace": None}
    cov = float(np.mean([abs(r["e_next"]) <= r[f"band_{k}"] for r in use]))
    return {"n": len(use), "coverage": cov, "ace": abs(cov - nominal)}


def bootstrap(rows: list[dict[str, Any]], out: str) -> dict[str, Any]:
    by: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by.setdefault(r["series"], []).append(r)
    keys = sorted(by)
    rng = np.random.default_rng(SEED)
    vals, undefined = [], 0
    for _ in range(RESAMPLES):
        pick = rng.integers(0, len(keys), len(keys))
        sample = [r for i in pick for r in by[keys[i]]]
        d = diff(sample, out)
        if d is None:
            undefined += 1
        else:
            vals.append(d)
    lo, hi = (float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))) if vals else (None, None)
    return {"clusters": len(keys), "resamples": RESAMPLES, "undefined": undefined, "ci95": [lo, hi]}


def main() -> None:
    s = default_settings()
    rows, excluded = case_rows(s)
    nominal = s.exceptions.noise_band_quantile
    cal = {k: calibration(rows, k, nominal) for k in ("B1", "B2")}
    res: dict[str, Any] = {
        "population": "c: top 200 M5 detections by exposure, weeks 221-231 (model-selection validation, not untouched)",
        "eligible": len(rows),
        "excluded": dict(excluded),
        "labelled": {k: sum(r[f"L_{k}"] for r in rows) for k in ("B1", "B2")},
        "B2_band_undefined": sum(r["band_B2"] is None for r in rows),
        "outcomes": {},
        "calibration": cal,
    }
    for out in ("R", "R_sign"):
        bs = bootstrap(rows, out)
        res["outcomes"][out] = {
            "I_B1": informativeness(rows, "L_B1", out),
            "I_B2": informativeness(rows, "L_B2", out),
            "D": diff(rows, out),
            "bootstrap": bs,
        }
    p = res["outcomes"]["R"]
    bs = p["bootstrap"]
    insufficient = p["D"] is None or bs["undefined"] > MAX_UNDEFINED_SHARE * RESAMPLES
    lower_ok = not insufficient and bs["ci95"][0] is not None and bs["ci95"][0] > 0
    ace1, ace2 = cal["B1"]["ace"], cal["B2"]["ace"]
    cal_ok = ace1 is not None and ace2 is not None and ace2 <= ace1 + CALIBRATION_SLACK
    res["decision"] = {
        "insufficient": insufficient,
        "lower_bound_above_zero": lower_ok,
        "calibration_within_5_points": cal_ok,
        "chosen": "B2" if lower_ok and cal_ok else "B1",
        "rule": "B2 only if the lower bound of the 95% interval of D (primary outcome R) > 0 and ACE_B2 <= ACE_B1 + 0.05",
    }
    res["cases"] = rows
    json.dump(res, open(sys.argv[1], "w"), indent=1)
    print(json.dumps({k: v for k, v in res.items() if k != "cases"}, indent=1))


if __name__ == "__main__":
    main()
