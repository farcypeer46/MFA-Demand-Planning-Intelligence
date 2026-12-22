"""P4 audit diagnostic: can Power BI re-aggregate WAPE / accuracy / bias from the BI `accuracy` sheet?

Read-only. Reads reports/forecast_by_slice.csv (the frame written to the BI workbook's `accuracy` sheet)
and reports/forecast_overall.csv (the true pooled figures) and compares what a Power BI visual would get.
Writes nothing outside docs/phase4_preliminary_audit/results/.
"""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
REPORTS = ROOT / "reports"
OUT = Path(__file__).resolve().parents[1] / "results" / "p4_slice_aggregation.json"

MODEL = "champion"


def main() -> None:
    sl = list(csv.DictReader((REPORTS / "forecast_by_slice.csv").open()))
    ov = {r["model"]: r for r in csv.DictReader((REPORTS / "forecast_overall.csv").open())}

    rows = [r for r in sl if r["model"] == MODEL]
    true_wape = float(ov[MODEL]["wape"])
    true_vol = float(ov[MODEL]["volume"])
    true_rows = int(ov[MODEL]["rows"])

    tot_vol = sum(float(r["volume"]) for r in rows)
    tot_rows = sum(int(r["rows"]) for r in rows)

    per_dim: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for r in rows:
        per_dim[r["dimension"]][0] += float(r["rows"])
        per_dim[r["dimension"]][1] += float(r["volume"])

    unweighted = sum(float(r["wape"]) for r in rows) / len(rows)
    weighted = sum(float(r["wape"]) * float(r["volume"]) for r in rows) / tot_vol

    result = {
        "source_files": ["reports/forecast_by_slice.csv", "reports/forecast_overall.csv"],
        "model": MODEL,
        "slice_columns": list(rows[0].keys()),
        "has_abs_error_numerator": "abs_error" in rows[0],
        "dimensions": sorted({r["dimension"] for r in sl}),
        "n_models_in_sheet": len(sorted({r["model"] for r in sl})),
        "models_in_sheet": sorted({r["model"] for r in sl}),
        "slice_rows_for_model": len(rows),
        "true_overall": {"wape": true_wape, "volume": true_vol, "rows": true_rows},
        "sum_over_all_slices": {"volume": tot_vol, "rows": tot_rows},
        "multiple_count_factor": {
            "volume": round(tot_vol / true_vol, 4),
            "rows": round(tot_rows / true_rows, 4),
        },
        "per_dimension_totals": {k: {"rows": v[0], "volume": v[1]} for k, v in sorted(per_dim.items())},
        "wape_recomputed": {
            "unweighted_average_of_slice_wape": round(unweighted, 6),
            "volume_weighted_over_all_slices": round(weighted, 6),
            "true_pooled": round(true_wape, 6),
            "unweighted_error_pts": round((unweighted - true_wape) * 100, 2),
            "weighted_error_pts": round((weighted - true_wape) * 100, 2),
        },
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
