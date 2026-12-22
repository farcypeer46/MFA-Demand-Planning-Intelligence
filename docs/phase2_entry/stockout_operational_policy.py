"""Phase 2 entry check 4: operational stockout policy metrics on the EXISTING dev masks (read-only, SYNTHETIC masks).

Inputs: the masks of run stockout-masking-20261221T025756211776Z-461748 (runs/<id>/stockout_masks_SYNTHETIC.csv) and
reports/stockout_masking_dev.json (portfolio weights, eligible store-days, the registered rule-2 outcome). No mask is
drawn again, no threshold is changed, no detector is re-run. Metric definitions are the experiment's own
(`detector_metrics`, `estimator_metrics`, `weighted`).

Operational policy (eval plan v2.2 section 3b rule 2, assumption A35): the Poisson detector flags runs in every
stratum, but units are imputed only in the strata listed in rule2.impute_strata. Here a positive is an IMPUTED day.
In a withheld stratum nothing is imputed: TP = FP = 0, every artificial day is a false negative, the estimate is 0.
Writes docs/phase2_entry/stockout_operational_policy.json. Run: PYTHONPATH=. uv run python <this file>
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from mfa.model_validation.stockout_masking import (
    STRATUM_LABELS,
    detector_metrics,
    estimator_metrics,
    weighted,
)

ROOT = Path(__file__).resolve().parents[2]
RUN = "stockout-masking-20261221T025756211776Z-461748"
MASKS = ROOT / "runs" / RUN / "stockout_masks_SYNTHETIC.csv"
RESULT = ROOT / "reports" / "stockout_masking_dev.json"
OUT = Path(__file__).with_name("stockout_operational_policy.json")
MODES = ("own_week", "mask_end", "dev_end")
DET_KEYS = ("precision", "precision_literal", "recall", "run_recall", "fp_per_1000_outside_days")


def operational(df: pd.DataFrame, method: str, estimator: str, withheld: list[str]) -> pd.DataFrame:
    """Mask rows as the operational policy acts on them: no imputation (no positives) in withheld strata."""
    out = df.copy()
    w = out["stratum"].isin(withheld)
    for mode in MODES:
        k = f"{method}_{mode}"
        out.loc[w, [f"tp_{k}", f"fp_{k}", f"zero_new_{k}", f"share_{k}"]] = 0
        out.loc[w, f"fn_{k}"] = out.loc[w, "artificial_days"]
        out.loc[w, f"any_{k}"] = False
        out.loc[w, f"abs_{estimator}_{mode}"] = out.loc[w, f"abs_none_{mode}"]
        out.loc[w, f"err_{estimator}_{mode}"] = out.loc[w, f"err_none_{mode}"]
    return out


def summarize(
    df: pd.DataFrame, method: str, estimator: str, mode: str, weights: dict[str, float], impute: list[str]
) -> dict[str, Any]:
    per = {s: detector_metrics(df[df["stratum"] == s], method, mode) for s in STRATUM_LABELS}
    est = {s: estimator_metrics(df[df["stratum"] == s], estimator, mode) for s in STRATUM_LABELS}
    pooled = detector_metrics(df, method, mode)
    pooled_est = estimator_metrics(df, estimator, mode)
    w_imp = {s: weights[s] / sum(weights[t] for t in impute) for s in impute}
    return {
        "pooled_counts_all_masks": {
            "note": "equal 400 masks per stratum, so pooled ratios over-represent fast movers vs the portfolio",
            **{k: pooled[k] for k in ("masks", "artificial_days", "tp", "fp", "fn", "zero_masked_new_flags")},
            **{k: pooled[k] for k in DET_KEYS},
            "imputation_wape": pooled_est["wape"],
            "imputation_bias": pooled_est["bias"],
        },
        "portfolio_weighted": {
            "note": "strata weighted by their share of classified eligible dev store-days",
            "recall": weighted({s: per[s]["recall"] for s in STRATUM_LABELS}, weights),
            "run_recall": weighted({s: per[s]["run_recall"] for s in STRATUM_LABELS}, weights),
            "fp_per_1000_outside_days": weighted(
                {s: per[s]["fp_per_1000_outside_days"] for s in STRATUM_LABELS}, weights
            ),
            "imputation_wape": weighted({s: est[s]["wape"] for s in STRATUM_LABELS}, weights),
            "imputation_bias": weighted({s: est[s]["bias"] for s in STRATUM_LABELS}, weights),
            "precision_imputed_strata_reweighted": weighted({s: per[s]["precision"] for s in impute}, w_imp),
            "precision_literal_imputed_strata_reweighted": weighted(
                {s: per[s]["precision_literal"] for s in impute}, w_imp
            ),
            "precision_note": "precision is undefined (no imputed days) in withheld strata; it is weighted over the "
            "imputed strata only, with their weights rescaled to sum to 1",
        },
        "per_stratum": {
            s: {
                **{
                    k: per[s][k]
                    for k in ("masks", "artificial_days", "tp", "fp", "fn", "zero_masked_new_flags")
                },
                **{k: per[s][k] for k in DET_KEYS},
                "imputation_wape": est[s]["wape"],
                "imputed": s in impute,
            }
            for s in STRATUM_LABELS
        },
    }


def main() -> None:
    res = json.loads(RESULT.read_text())
    assert res["run_id"] == RUN, "masks and result JSON must come from the same run"
    df = pd.read_csv(MASKS)
    method = res["rule1"]["production_method"]
    estimator = f"{method}_mean"
    impute, withheld = res["rule2"]["impute_strata"], res["rule2"]["withheld_strata"]
    weights, wdays = res["weights"], res["weight_days"]
    op = operational(df, method, estimator, withheld)
    classified = res["meta"]["classified_store_days"]
    eligible = res["meta"]["eligible_dev_store_days"]
    imputed_days = sum(wdays[s] for s in impute)
    out = {
        "label": "DEVELOPMENT data; SYNTHETIC masks; not evidence of real historical stockout identification",
        "source_run": RUN,
        "masks": len(df),
        "detector": method,
        "estimator": estimator,
        "impute_strata": impute,
        "withheld_strata": withheld,
        "primary_time": "own_week",
        "run_recall_note": "run recall (any artificial day flagged) is measured at mask end in every mode, as in the "
        "experiment",
        "coverage": {
            "eligible_dev_store_days": eligible,
            "classified_store_days": classified,
            "unclassified_store_days_never_imputed": res["unclassified_days"],
            "store_days_in_imputed_strata": imputed_days,
            "share_of_classified": imputed_days / classified,
            "share_of_eligible": imputed_days / eligible,
        },
        "operational": {m: summarize(op, method, estimator, m, weights, impute) for m in MODES},
        "flag_only_reference_own_week": {
            "note": "the detector's flags in every stratum (no withholding), as already reported",
            **{k: res["portfolio"]["own_week"][method][k] for k in DET_KEYS},
            "imputation_wape": res["portfolio"]["own_week"][estimator]["wape"],
        },
        "stratum_assignment_note": "each mask's false positives are attributed to that mask's stratum (velocity "
        "before the mask), the same assignment the registered rule 2 used; production assigns by the velocity "
        "before each run",
    }
    OUT.write_text(json.dumps(out, indent=2, default=lambda x: None if x is None else float(x)) + "\n")
    o = out["operational"]["own_week"]
    print(json.dumps(out["coverage"]))
    print(json.dumps(o["pooled_counts_all_masks"], default=float))
    print(json.dumps(o["portfolio_weighted"], default=float))
    for s, v in o["per_stratum"].items():
        print(s, {k: (round(x, 4) if isinstance(x, float) and np.isfinite(x) else x) for k, x in v.items()})


if __name__ == "__main__":
    main()
