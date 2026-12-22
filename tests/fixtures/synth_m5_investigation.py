"""SYNTHETIC test fixture: a tiny M5-shaped development source database and Phase 2 result for the M5 investigation
builder (ADR-030). Not real data.

3 items x 3 states, weeks 200..264. Planted: HOBBIES_1_001 in TX drops to 30% of its level in week 245 with a
suspected-stockout run in that week; HOBBIES_1_002 in CA has a price cut and a lift in week 250.
"""

from __future__ import annotations

import pickle
from pathlib import Path
from types import SimpleNamespace

import duckdb
import numpy as np
import pandas as pd

ITEMS = ["HOBBIES_1_001", "HOBBIES_1_002", "HOUSEHOLD_1_001"]
STATES = ["CA", "TX", "WI"]
WEEKS = range(200, 265)
START = pd.Timestamp("2015-03-07")  # arbitrary Saturday for week 200


def make_m5_source(d: Path, seed: int = 3) -> tuple[Path, Path]:
    rng = np.random.default_rng(seed)
    rows = []
    for it in ITEMS:
        for st in STATES:
            for w in WEEKS:
                units = 20.0 + rng.integers(-2, 3)
                price, cut, depth = 5.0, 0, 0.0
                if (it, st) == ("HOBBIES_1_001", "TX") and w == 245:
                    units = 6.0
                if (it, st) == ("HOBBIES_1_002", "CA") and w == 250:
                    units, price, cut, depth = 45.0, 3.5, 1, 0.3
                rows.append(
                    {
                        "item_id": it,
                        "dept_id": it.rsplit("_", 1)[0],
                        "cat_id": it.split("_")[0],
                        "state_id": st,
                        "week_idx": w,
                        "units": float(units),
                        "price": price,
                        "stores_listed": 4,
                        "price_cut_observed": cut,
                        "mean_discount_depth": depth,
                        "npi": False,
                    }
                )
    sales = pd.DataFrame(rows)
    cal = pd.DataFrame(
        {
            "week_idx": list(WEEKS),
            "week_start": [(START + pd.Timedelta(weeks=w - 200)).date().isoformat() for w in WEEKS],
            "event_days": [1 if w % 13 == 0 else 0 for w in WEEKS],
            "event_names": ["Event" if w % 13 == 0 else "" for w in WEEKS],
        }
    )
    runs = pd.DataFrame({"run_id": [1], "lstar_poisson": [3.0]})
    run_weeks = pd.DataFrame(
        {
            "run_id": [1],
            "item_id": ["HOBBIES_1_001"],
            "state_id": ["TX"],
            "week_idx": [245],
            "days": [7],
            "cum_len": [7],
        }
    )
    src = d / "synthetic_mfa_dev.duckdb"
    con = duckdb.connect(str(src))
    con.execute("CREATE TABLE dev_window_meta(key VARCHAR, value VARCHAR)")
    con.execute(
        "INSERT INTO dev_window_meta VALUES ('cutoff_week_idx', '264'), ('raw_dev_content_sha256', 'synthetic')"
    )
    for name, frame in (
        ("sales_weekly", sales),
        ("calendar_weekly", cal),
        ("availability_runs", runs),
        ("availability_run_weeks", run_weeks),
    ):
        con.register("t", frame)
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM t")
        con.unregister("t")
    con.close()

    keys = pd.DataFrame([(i, s) for i in ITEMS for s in STATES], columns=["item_id", "state_id"])
    origins = np.arange(215, 263)  # week positions T (week_idx T + 1)
    f = np.full((len(keys), len(origins), 8), 20.0)
    res = SimpleNamespace(
        keys=keys,
        origins=origins,
        forecasts={"champion": f, "snaive": f + 1.0},
        p10={"champion": f - 5.0},
        p90={"champion": f + 5.0},
        price_target=np.full(f.shape, 5.0),
    )
    rd = d / "runs" / "phase2-dev-synthetic"
    rd.mkdir(parents=True, exist_ok=True)
    result = rd / "phase2_dev_result.pkl"
    with result.open("wb") as fh:
        pickle.dump(res, fh)
    return src, result
