"""Phase 1 closure item 4: Track A / Track B eligibility audit over every development origin (read-only, no training).

Reads data/processed/mfa.duckdb (promo_events, weekly arrays). Uses the production code paths that build each track's
promotion inputs: Track A = `statistical_known` (model features) and `planner_proxy_i0` (benchmark); Track B =
`build_known` on the records the dev backtest receives and the historical `planner_proxy`. No forecasting model is
trained. Writes docs/phase1_closure/track_eligibility_audit.json. Run: PYTHONPATH=. uv run python <this file>
"""

from __future__ import annotations

import inspect
import json
from pathlib import Path
from typing import Any

import numpy as np

from mfa.config import load_config
from mfa.demand_forecasting import baselines as bl
from mfa.demand_forecasting.backtest import build_known, make_windows, revision_order
from mfa.demand_forecasting.tracks import SYNTHETIC_ADVANCE_LABEL, TRACK_A_MODELS
from mfa.feature_engineering.build import statistical_known
from mfa.pipeline import load_arrays, load_signals

OUT = Path(__file__).with_name("track_eligibility_audit.json")
GROUP = ["item_id", "state_id", "start_idx"]


def governing_uses(ev: Any, origins: list[int], H: int) -> tuple[int, int]:
    """(governing record-origin uses in the horizon, of which generated from prices after the origin)."""
    ordered = revision_order(ev)
    uses = late = 0
    for T in origins:
        gov = ordered[ordered["known_from_idx"] <= T + 1].groupby(GROUP, sort=False).tail(1)
        gov = gov[(gov["action"] != "cancel") & (gov["end_idx"] >= T + 2) & (gov["start_idx"] <= T + H + 1)]
        uses += len(gov)
        late += int((gov["source_outcome_week_idx"] > T + 1).sum())
    return uses, late


def main() -> None:
    cfg = load_config()
    arr = load_arrays(cfg)
    win = make_windows(arr.W, cfg)
    H = cfg.context.planning.horizon_weeks
    hs = list(range(1, H + 1))
    pp = cfg.settings.forecast.planner_proxy
    signals = load_signals(cfg)
    assert signals is not None
    used = signals[signals["dev_cutoff_ok"].astype(bool)].reset_index(
        drop=True
    )  # what the dev backtest receives
    origins = list(win.dev)
    O = len(origins)

    # Track B: the scenario inputs (unchanged)
    _, k_promo = build_known(arr, used, origins, H)
    b_uses, b_late = governing_uses(used, origins, H)
    snaive = bl.simple_baselines(arr, origins, H)["snaive"]
    hist = bl.planner_proxy(
        arr, origins, H, snaive, k_promo, pp.growth_window_weeks, pp.growth_clip, pp.promo_uplift
    )

    # Track A: the primary inputs, built by the production functions
    stat_ratio, stat_promo = statistical_known(arr, hs)
    i0 = bl.planner_proxy_i0(arr, origins, H, snaive, pp.growth_window_weeks, pp.growth_clip)
    no_promo = bl.planner_proxy(
        arr,
        origins,
        H,
        snaive,
        np.zeros_like(k_promo),
        pp.growth_window_weeks,
        pp.growth_clip,
        pp.promo_uplift,
    )
    a_feature_promo_cells = int(stat_promo.sum()) * O  # same (n, H) input at every origin
    a_feature_ratio_cells_not_1 = int((stat_ratio != 1.0).sum()) * O
    a_uplift_cells = int((~np.isclose(i0, no_promo)).sum())
    b_uplift_cells = int((~np.isclose(hist, no_promo)).sum())
    track_a_takes_records = {
        "statistical_known": "events" in inspect.signature(statistical_known).parameters,
        "planner_proxy_i0": any(
            p in inspect.signature(bl.planner_proxy_i0).parameters for p in ("known_promo", "events")
        ),
    }
    result = {
        "label_track_b": SYNTHETIC_ADVANCE_LABEL,
        "dev_origins": O,
        "origin_positions": [origins[0], origins[-1]],
        "series": int(arr.n),
        "horizon_weeks": H,
        "denominator_cells": arr.n * O * H,
        "synthetic_records_in_db": len(signals),
        "records_received_by_dev_backtest": len(used),
        "track_a": {
            "models": list(TRACK_A_MODELS),
            "input_functions_accept_records": track_a_takes_records,
            "synthetic_governing_record_origin_uses": 0 if not any(track_a_takes_records.values()) else None,
            "feature_promo_cells_from_records": a_feature_promo_cells,
            "feature_price_ratio_cells_not_1": a_feature_ratio_cells_not_1,
            "planner_proxy_i0_hindsight_uplift_cells": a_uplift_cells,
        },
        "track_b": {
            "governing_record_origin_uses": b_uses,
            "of_which_source_outcome_after_origin": b_late,
            "known_promo_cells": int(k_promo.sum()),
            "historical_planner_proxy_uplift_cells": b_uplift_cells,
            "known_promo_cells_with_zero_base_forecast": int((k_promo & np.isclose(no_promo, 0.0)).sum()),
        },
        "comparison_with_entry_check_1163": {
            "previous": 1163,
            "now_track_b": b_uses,
            "now_track_a": 0,
            "note": "same records, same origins and same governing rule as the entry check; Track B keeps all of "
            "them, Track A receives none",
        },
    }
    OUT.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "label_track_b"}, indent=1))


if __name__ == "__main__":
    main()
