"""SYNTHETIC demonstration package (B3, ADR-047): `make demo-package` / `mfa demo-package <root>`.

Builds an isolated sandbox from the standard SYNTHETIC generator (`mfa/ingestion/synthetic.py`, unchanged, so the
registered forecasting evidence stays valid), then:
- gives every product an independent id, `SYN-HB-1042` / `SYN-HH-2087` (`mfa/data_contracts/ids.py`): four digits drawn
  without replacement under the seed, never the shape of an M5 id; department `<CATEGORY>_SYN`;
- plants a few labelled late events before the Track A as-of week, so exceptions and investigations have something to
  find: a level drop, a level rise, a stockout in one region, a price cut (own random stream);
- runs the registered pipeline on it (signals by the regex baseline, the development backtest), builds the sandbox
  investigation database, the Track A cycle with rule-based investigations, the Track B approval scenario, and the
  SYNTHETIC UI exports.
No download, no model call, no M5 observation. Every number in it is SYNTHETIC, never a result.
"""

from __future__ import annotations

import pickle
from dataclasses import dataclass
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from mfa.config import ROOT, load_config
from mfa.data_contracts.ids import SYNTHETIC_PREFIX
from mfa.ingestion.adapters.base import RawBundle
from mfa.log import get_logger

log = get_logger(__name__)

# Planted scenario events, by item position k % 6 (k = 0 and the last item keep the generator's own planted stockout
# and new launch).
SCENARIO_ROLES = {1: "level_drop", 2: "level_rise", 3: "stockout", 4: "price_cut"}
LEVEL_DROP, LEVEL_RISE = 0.35, 2.5  # demand multipliers from 3 weeks before the as-of week onwards
PRICE_CUT, PRICE_CUT_UPLIFT = 0.6, 2.2  # price ratio and demand multiplier in the week before the as-of week
STOCKOUT_DAYS = 12  # zero sales in one region's stores, ending on the as-of week's last day
BASE_WEEKS = 8  # weeks before the events whose mean daily units is the event's demand base
ID_SEED_OFFSET, EVENT_SEED_OFFSET = 2_000_003, 1_000_003
FIRST_WM_YR_WK = 11101  # the generator's first retail week (week_idx 1)


def scenario_role(k: int, n_items: int) -> str | None:
    """Which planted event item k carries (None: none)."""
    if k == 0 or k == n_items - 1:
        return None
    return SCENARIO_ROLES.get(k % 6)


def synthetic_ids(items: list[str], cats: list[str], seed: int) -> dict[str, str]:
    """Generator id -> independent SYNTHETIC id, deterministic under the seed."""
    nums = np.random.default_rng(seed + ID_SEED_OFFSET).choice(
        np.arange(1000, 10000), size=len(items), replace=False
    )
    return {i: f"SYN-{SYNTHETIC_PREFIX[c]}-{int(n)}" for i, c, n in zip(items, cats, nums, strict=True)}


def make_package_bundle(n_items: int, n_weeks: int, seed: int, as_of: int) -> RawBundle:
    """The standard SYNTHETIC bundle with independent ids and the planted events before week_idx `as_of`."""
    from mfa.ingestion.synthetic import make_bundle

    if not BASE_WEEKS + 4 <= as_of <= n_weeks:
        raise ValueError(
            "the as-of week must leave room for the event base and lie inside the generated weeks"
        )
    b = make_bundle(n_items=n_items, n_weeks=n_weeks, seed=seed)
    sales, prices = b.sales.copy(), b.prices.copy()
    first = sales.drop_duplicates("item_id")
    items, cats = first["item_id"].tolist(), first["cat_id"].tolist()
    _plant(sales, prices, items, as_of, np.random.default_rng(seed + EVENT_SEED_OFFSET))
    ids = synthetic_ids(items, cats, seed)
    sales["item_id"] = sales["item_id"].map(ids)
    sales["dept_id"] = sales["cat_id"] + "_SYN"
    sales["id"] = sales["item_id"] + "_" + sales["store_id"] + "_evaluation"
    prices["item_id"] = prices["item_id"].map(ids)
    return RawBundle(sales=sales, calendar=b.calendar, prices=prices)


def _plant(
    sales: pd.DataFrame, prices: pd.DataFrame, items: list[str], as_of: int, rng: np.random.Generator
) -> None:
    """Apply the SYNTHETIC scenario events in place (week_idx w covers days 7(w-1) .. 7w-1, columns d_1 ..)."""
    days = [c for c in sales.columns if str(c).startswith("d_")]
    end = 7 * as_of  # first day index after the as-of week
    start = 7 * (as_of - 4)  # first day of the 4 event weeks
    base = days[start - 7 * BASE_WEEKS : start]
    for k, item in enumerate(items):
        role = scenario_role(k, len(items))
        if role is None:
            continue
        rows = sales.index[sales["item_id"] == item]
        stores = sales.loc[rows, ["store_id", "state_id"]]
        region = stores["state_id"].iloc[k % len(stores)]
        for r in rows:
            lam = max(float(sales.loc[r, base].to_numpy(dtype=float).mean()), 0.2)
            if role in ("level_drop", "level_rise"):
                span = days[start:]
                mult = LEVEL_DROP if role == "level_drop" else LEVEL_RISE
                sales.loc[r, span] = rng.poisson(lam * mult, size=len(span)).astype(float)
            elif role == "price_cut":
                span = days[end - 14 : end - 7]  # the week before the as-of week
                sales.loc[r, span] = rng.poisson(lam * PRICE_CUT_UPLIFT, size=len(span)).astype(float)
            elif role == "stockout" and sales.loc[r, "state_id"] == region:
                sales.loc[r, days[end - STOCKOUT_DAYS : end]] = 0.0
        if (
            role == "price_cut"
        ):  # the week before the as-of week (week_idx w has wm_yr_wk FIRST_WM_YR_WK + w - 1)
            sel = (prices["item_id"] == item) & (prices["wm_yr_wk"] == FIRST_WM_YR_WK + as_of - 2)
            prices.loc[sel, "sell_price"] = (prices.loc[sel, "sell_price"] * PRICE_CUT).round(2)


@dataclass
class PackageResult:
    track_a: Path
    track_b: Path
    exports: dict[str, Path]
    frn_included: bool


def build_package(
    root: Path,
    *,
    items: int = 30,
    weeks: int = 180,
    seed: int = 0,
    contracts: tuple[str, ...] = ("1.1", "1.2"),
    with_frn: bool = True,
    with_statsforecast: bool = True,
) -> PackageResult:
    """Build the whole SYNTHETIC package in an isolated folder."""
    from mfa.demand_forecasting.backtest import make_windows
    from mfa.investigation.m5_build import build_m5_database
    from mfa.investigation.settings import load_investigation_settings
    from mfa.pipeline import step_backtest, step_data
    from mfa.planning_outputs.cycle import run_cycle
    from mfa.planning_outputs.evidence_run import _latest_manifest
    from mfa.planning_outputs.investigations import frn_unavailable_reason
    from mfa.planning_outputs.ui_export import export_ui
    from mfa.promo_intake import step_signals

    root = root.resolve()
    if root == ROOT or ROOT.is_relative_to(root):
        raise ValueError("demo-package needs an isolated folder, never the repository root")
    root.mkdir(parents=True, exist_ok=True)
    cfg = load_config(root=root)
    as_of = make_windows(weeks, cfg).dev_end
    step_data(cfg, bundle=make_package_bundle(items, weeks, seed, as_of))
    with duckdb.connect(str(cfg.path("duckdb")), read_only=True) as con:
        row = con.execute("SELECT max(week_idx) FROM sales_weekly").fetchone()
    if row is None or int(row[0]) != weeks:
        raise ValueError(f"sandbox has {row and row[0]} weeks, expected {weeks}")
    step_signals(cfg, "regex")
    step_backtest(cfg, "dev", with_statsforecast=with_statsforecast, dev_input="synthetic_full")
    found = _latest_manifest(cfg.path("runs"), "backtest-dev")
    if found is None:
        raise ValueError("the sandbox backtest did not complete")
    result = found[0] / "backtest_dev.pkl"
    with result.open("rb") as fh:
        res = pickle.load(fh)  # our own sandbox backtest artifact, written just above
    _, o, h = np.nonzero(res.scored)
    last_scored = int((res.origins[o] + h + 2).max())  # target position T + h -> week_idx T + h + 1
    # The investigation database ends at the last scored week, as the registered one (264 = the last development
    # week), so a case at the as-of week has its next-week forecast; the tools cut every case at its own week.
    s = load_investigation_settings(root=root)
    build_m5_database(
        s, source=cfg.path("duckdb"), result=result, out=s.path(s.m5.database), sandbox_max_week=last_scored
    )
    run_a = run_cycle(cfg, "A", as_of)
    run_b = run_cycle(
        cfg, "B", last_scored - res.H
    )  # latest as-of whose horizon is fully scored (real: 256 + 8 = 264)
    frn_root = ROOT if with_frn and frn_unavailable_reason(load_config(root=ROOT)) is None else None
    exports = {}
    for contract in contracts:
        out = cfg.path("runs") / "ui_export" / f"synthetic-contract{contract}"
        exports[contract] = export_ui(cfg, out, contract, "SYNTHETIC", frn_root)["path"]
    log.info("demo_package_built", root=str(root), track_a=run_a, track_b=run_b, frn=frn_root is not None)
    return PackageResult(cfg.path("runs") / run_a, cfg.path("runs") / run_b, exports, frn_root is not None)
