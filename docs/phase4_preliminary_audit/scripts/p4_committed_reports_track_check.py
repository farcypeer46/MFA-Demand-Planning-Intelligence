"""P4 audit diagnostic: do the COMMITTED reports/ artifacts satisfy the current ADR-019 track-separation test?

Read-only. Applies the same assertions as
tests/integration/test_pipeline.py::test_track_a_and_track_b_outputs_are_separated
to the committed reports/ files (the test itself runs against a freshly generated demo-synthetic run, not against
these committed files). Writes only to docs/phase4_preliminary_audit/results/.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
REPORTS = ROOT / "reports"
OUT = Path(__file__).resolve().parents[1] / "results" / "p4_committed_reports_track_check.json"

# transcribed from mfa/demand_forecasting/tracks.py at revision 67cd9e9
TRACK_A_MODELS = {
    "naive",
    "snaive",
    "ma8",
    "ets",
    "croston",
    "tsb",
    "planner_proxy_i0",
    "lgbm",
    "champion",
    "lgbm_est",
    "lgbm_avail",
    "lgbm_median",
    "snaive_fiscal",
    "snaive_event",
    "npi_analogue",
}
TRACK_B_MODELS = {
    "planner_proxy",
    "lgbm_signal",
    "lgbm_promo_baseline",
    "champion_calendar",
    "champion_signal_ml",
    "champion_signal",
}


def models_in(path: Path) -> set[str]:
    if not path.exists():
        return set()
    with path.open() as fh:
        return {r["model"] for r in csv.DictReader(fh) if r.get("model")}


def main() -> None:
    checks: list[dict[str, object]] = []

    for name in ("overall", "by_lag", "by_slice", "by_block"):
        p = REPORTS / f"forecast_{name}.csv"
        found = models_in(p)
        offenders = sorted(found - TRACK_A_MODELS)
        checks.append(
            {
                "assertion": f"forecast_{name}.csv contains Track A models only",
                "file": f"reports/forecast_{name}.csv",
                "exists": p.exists(),
                "pass": p.exists() and not offenders,
                "track_b_models_present": offenders,
            }
        )

    sl = REPORTS / "forecast_by_slice.csv"
    dims: set[str] = set()
    if sl.exists():
        with sl.open() as fh:
            dims = {r["dimension"] for r in csv.DictReader(fh)}
    checks.append(
        {
            "assertion": "'signal_week' is NOT a dimension of forecast_by_slice.csv (Track A file)",
            "file": "reports/forecast_by_slice.csv",
            "exists": sl.exists(),
            "pass": sl.exists() and "signal_week" not in dims,
            "dimensions_present": sorted(dims),
        }
    )

    fsum = REPORTS / "forecast_summary.json"
    bars: dict[str, object] = {}
    if fsum.exists():
        bars = json.loads(fsum.read_text()).get("pass_bars", {})
    checks.append(
        {
            "assertion": "forecast_summary.json pass_bars carry track='A_I0_primary' and planner_proxy_i0_wape",
            "file": "reports/forecast_summary.json",
            "exists": fsum.exists(),
            "pass": bars.get("track") == "A_I0_primary"
            and "planner_proxy_i0_wape" in bars
            and "planner_proxy_wape" not in bars,
            "pass_bars_keys": sorted(bars),
        }
    )

    for name in (
        "overall_trackB_SYNTHETIC",
        "by_slice_trackB_SYNTHETIC",
        "fva_trackB_SYNTHETIC",
        "signal_lift",
    ):
        p = REPORTS / f"forecast_{name}.csv"
        has_label = False
        if p.exists():
            with p.open() as fh:
                rows = list(csv.DictReader(fh))
            has_label = bool(rows) and all(r.get("information_label") for r in rows)
        checks.append(
            {
                "assertion": f"forecast_{name}.csv exists and every row carries information_label",
                "file": f"reports/forecast_{name}.csv",
                "exists": p.exists(),
                "pass": p.exists() and has_label,
            }
        )

    result = {
        "method": "committed reports/ checked against the assertions of "
        "tests/integration/test_pipeline.py::test_track_a_and_track_b_outputs_are_separated",
        "note": "that test runs on a fresh demo-synthetic run, never on these committed files",
        "revision": "67cd9e9",
        "n_checks": len(checks),
        "n_failed": sum(1 for c in checks if not c["pass"]),
        "checks": checks,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
