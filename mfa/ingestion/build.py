"""Layer 1 build: raw bundle -> raw contracts -> hygiene -> causal availability -> store-level price episodes ->
weekly item x state table of OBSERVED facts plus separate estimate tables (ADR-015..018).

`sales_weekly` holds observed POS (`units`), observed prices (`price` = mean of observed store prices, never
removed), store counts, store-level price-cut features and causal launch fields. Stockout estimates live in
`availability_runs` / `availability_run_weeks` (with the day each status became known) and, for reporting only, in
`availability_weekly_latest` (status as known at the data end). Store price episodes live in `price_episodes`.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from mfa.config import Config
from mfa.data_contracts.raw import validate_raw
from mfa.data_contracts.schemas import SALES_WEEKLY, validate
from mfa.ingestion import promo_episodes as pe
from mfa.ingestion.adapters.base import RawBundle
from mfa.ingestion.availability import AvailabilityIndex, DetectionParams, detect_panel, eligible_days
from mfa.ingestion.hygiene import enforce, run_raw_checks
from mfa.ingestion.panel import DailyPanel, build_panel, to_weekly
from mfa.ingestion.promo import PromoRule, promo_flags, weekly_events
from mfa.ingestion.trading import CLOSED, OPEN, UNKNOWN, trading_days_frame, trading_status
from mfa.ingestion.unconstrain import detect_false_zeros
from mfa.log import get_logger

log = get_logger(__name__)

DEPTH_WEIGHT_WEEKS = 52  # store weights for weighted discount depth: units in the 52 weeks before the week


@dataclass(frozen=True)
class Layer1Output:
    """Everything Layer 1 produces."""

    sales_weekly: pd.DataFrame
    calendar_weekly: pd.DataFrame
    item_master: pd.DataFrame
    hygiene_issues: pd.DataFrame
    availability_runs: pd.DataFrame
    availability_run_weeks: pd.DataFrame
    availability_weekly_latest: pd.DataFrame
    price_episodes: pd.DataFrame
    trading_days: pd.DataFrame
    false_zero_runs: pd.DataFrame  # legacy-compatible list of the production method's stockout runs
    store_weeks: pd.DataFrame  # item x store x week units and revenue (for the independent reconciliation)
    ledger: pd.DataFrame
    closure_report: dict[str, float]
    panel: DailyPanel


def state_groups(index: pd.DataFrame) -> tuple[pd.DataFrame, np.ndarray]:
    """(item x state keys, group position of each store row)."""
    keys = index[["item_id", "dept_id", "cat_id", "state_id"]].drop_duplicates().reset_index(drop=True)
    pos = {(a, b): i for i, (a, b) in enumerate(zip(keys["item_id"], keys["state_id"], strict=True))}
    grp = np.array(
        [pos[(a, b)] for a, b in zip(index["item_id"], index["state_id"], strict=True)], dtype=np.int64
    )
    return keys, grp


def group_sum(grp: np.ndarray, n_groups: int, values: np.ndarray) -> np.ndarray:
    out = np.zeros((n_groups, values.shape[1]))
    np.add.at(out, grp, values)
    return out


def store_price_features(
    price: np.ndarray, weekly_units: np.ndarray, grp: np.ndarray, n_groups: int, rule: PromoRule
) -> dict[str, np.ndarray]:
    """Store-level cut detection aggregated to item x state (ADR-017). Uses prices and units up to each week only."""
    cut, ref = pe.cut_weeks(price, rule)
    with np.errstate(invalid="ignore", divide="ignore"):
        depth = np.where(cut, 1.0 - price / ref, np.nan)
    priced = ~np.isnan(price)
    n_priced = group_sum(grp, n_groups, priced.astype(float))
    n_cut = group_sum(grp, n_groups, cut.astype(float))
    dsum = group_sum(grp, n_groups, np.nan_to_num(depth))
    dmax = np.full((n_groups, price.shape[1]), -np.inf)
    np.maximum.at(dmax, grp, np.where(cut, depth, -np.inf))
    csum = np.concatenate([np.zeros((price.shape[0], 1)), np.cumsum(weekly_units, axis=1)], axis=1)
    t = np.arange(price.shape[1])
    w = csum[:, t] - csum[:, np.maximum(0, t - DEPTH_WEIGHT_WEEKS)]  # units in weeks t-52 .. t-1 (before t)
    wcut = np.where(cut, w, 0.0)
    wsum = group_sum(grp, n_groups, wcut)
    wdsum = group_sum(grp, n_groups, wcut * np.nan_to_num(depth))
    with np.errstate(invalid="ignore", divide="ignore"):
        mean_depth = np.where(n_cut > 0, dsum / n_cut, np.nan)
        weighted = np.where(n_cut > 0, np.where(wsum > 0, wdsum / wsum, mean_depth), np.nan)
        share = np.where(n_priced > 0, n_cut / n_priced, 0.0)
    return {
        "stores_with_price": n_priced,
        "stores_with_price_cut": n_cut,
        "promotion_store_share": share,
        "mean_discount_depth": mean_depth,
        "max_discount_depth": np.where(n_cut > 0, dmax, np.nan),
        "weighted_discount_depth": weighted,
        "_cut": cut,
        "_ref": ref,
    }


def launch_fields(units: np.ndarray, any_price: np.ndarray, npi_weeks: int) -> dict[str, np.ndarray]:
    """Observed first sale, left-censoring at the data start, and causal weeks-since-launch (ADR-018)."""
    _, W = units.shape
    sold = units > 0
    first = np.where(sold.any(axis=1), sold.argmax(axis=1), W)  # position; W = never sold
    censored = sold[:, 0] | any_price[:, 0]
    t = np.arange(W)[None, :]
    wsl = np.where(t >= first[:, None], t - first[:, None], -1)
    npi = (~censored)[:, None] & (wsl >= 0) & (wsl < npi_weeks)
    return {"first": first, "censored": censored, "weeks_since_launch": wsl, "npi": npi}


def calendar_alignment(cal: pd.DataFrame) -> pd.DataFrame:
    """Fiscal year and week from wm_yr_wk, weeks per fiscal year, and the event-aligned last-year week (ADR-018).

    event_aligned_ly_week_idx: the week of the previous fiscal year holding the same named event (moving holidays such
    as Easter or Thanksgiving); otherwise the same fiscal week of the previous fiscal year; NULL if outside the data.
    All of it is calendar information known in advance. weeks_in_fiscal_year is the largest fiscal week observed, so it
    is incomplete for a fiscal year cut by the data window."""
    c = cal.copy()
    c["fiscal_year"] = 2000 + (c["wm_yr_wk"] // 100) % 100
    c["fiscal_week"] = c["wm_yr_wk"] % 100
    c["weeks_in_fiscal_year"] = c.groupby("fiscal_year")["fiscal_week"].transform("max")
    by_fw = {
        (int(y), int(w)): int(i)
        for y, w, i in zip(c["fiscal_year"], c["fiscal_week"], c["week_idx"], strict=True)
    }
    ev_week: dict[tuple[int, str], int] = {}
    for y, names, i in zip(c["fiscal_year"], c["event_names"], c["week_idx"], strict=True):
        for nm in [x for x in str(names or "").split(";") if x]:
            ev_week.setdefault((int(y), nm), int(i))
    aligned: list[int | None] = []
    for y, w, names in zip(c["fiscal_year"], c["fiscal_week"], c["event_names"], strict=True):
        prev = int(y) - 1
        hit = [ev_week[(prev, nm)] for nm in str(names or "").split(";") if nm and (prev, nm) in ev_week]
        aligned.append(min(hit) if hit else by_fw.get((prev, int(w))))
    c["event_aligned_ly_week_idx"] = pd.array(aligned, dtype="Int64")
    return c


def closure_report(
    panel: DailyPanel,
    trading: np.ndarray,
    store_row: np.ndarray,
    runs_hist: list[tuple[int, int, int, float, float]],
) -> dict[str, float]:
    """How the historical (v1) detector treated non-trading days (Step 7), reported separately for days ASSUMED
    closed (Dec 25), store-days of UNKNOWN status, and either: runs touching such a day, units it imputed on those
    days themselves, and units it imputed across the whole runs that contain one. The revised detector skips these
    days entirely (ADR-016)."""
    on_sale = panel.on_sale_day
    status = trading[store_row]
    masks = {"closed": status == CLOSED, "unknown": status == UNKNOWN, "closed_or_unknown": status != OPEN}
    out: dict[str, float] = {}
    for name, m in masks.items():
        n_runs = 0
        on_days = 0.0
        across = 0.0
        for i, start, length, lam, _p in runs_hist:
            sale_idx = np.nonzero(on_sale[i])[0]
            s = int(np.searchsorted(sale_idx, start))
            c = m[i, sale_idx[s : s + length]]
            if c.any():
                n_runs += 1
                on_days += float(lam * c.sum())
                across += float(lam * length)
        out[f"historical_runs_with_{name}_day"] = n_runs
        out[f"historical_units_imputed_on_{name}_days"] = on_days
        out[f"historical_units_imputed_across_runs_with_{name}_day"] = across
    return out


def build_layer1(bundle: RawBundle, cfg: Config, enforce_contracts: bool = True) -> Layer1Output:
    """Raw contracts, hygiene, causal availability, store price episodes and the weekly tables."""
    s = cfg.settings
    if enforce_contracts:
        validate_raw(bundle.sales, bundle.calendar, bundle.prices, "raw bundle")
    panel = build_panel(bundle)
    issues = run_raw_checks(bundle, panel, cfg.context.categories_in_scope, s.hygiene.price_outlier_multiple)
    log.info("hygiene", issues=len(issues), by_check=issues.groupby("check").size().to_dict())
    if enforce_contracts:
        enforce(issues)
    W = len(panel.weeks)
    weekly_store = to_weekly(panel.units, panel.day_week, W)
    stores = sorted(panel.index["store_id"].unique())
    store_pos = {st: i for i, st in enumerate(stores)}
    store_row = panel.index["store_id"].map(store_pos).to_numpy()
    tc = s.trading_calendar
    trading = trading_status(
        panel.days, stores, tc.closed_month_days, [(u.store_id, u.date) for u in tc.unknown_store_days]
    )

    # causal availability (ADR-016)
    params = DetectionParams.from_config(cfg)
    eligible = eligible_days(panel.on_sale_day, trading, store_row, panel.day_week)
    runs, run_weeks = detect_panel(panel.units, eligible, panel.day_week, panel.index, panel.days, params)
    keys, grp = state_groups(panel.index)
    fz = s.false_zero
    idx = AvailabilityIndex.build(runs, run_weeks, keys, W, fz.method, fz.max_run_days, fz.impute_strata)
    imputed, so_days, ext_days = idx.weekly_asof(W - 1)
    log.info("availability", runs=len(runs), method=fz.method)

    # observed weekly facts
    n = len(keys)
    units = group_sum(grp, n, weekly_store)
    priced = ~np.isnan(panel.price)
    psum = group_sum(grp, n, np.nan_to_num(panel.price))
    pcnt = group_sum(grp, n, priced.astype(float))
    with np.errstate(invalid="ignore", divide="ignore"):
        price = np.where(pcnt > 0, psum / pcnt, np.nan)
    stores_listed = np.bincount(grp, minlength=n)
    rule = PromoRule.from_config(cfg)
    feats = store_price_features(panel.price, weekly_store, grp, n, rule)
    cut_store, ref_store = feats.pop("_cut"), feats.pop("_ref")
    ep = pe.known_from(pe.episodes(panel.price, cut_store, ref_store, rule))
    confirmed = pe.aggregate_any(
        pe.weekly_flags(ep, panel.price.shape, W - 1, ("confirmed_temporary",)), grp, n
    )
    cut_state_v1 = promo_flags(price, s.promo.discount_threshold, s.promo.lookback_weeks)
    launch = launch_fields(units, pcnt > 0, s.segmentation.npi_weeks)

    cal = calendar_alignment(weekly_events(panel.days, panel.weeks))
    df = pd.DataFrame(
        {
            "item_id": np.repeat(keys["item_id"].to_numpy(), W),
            "dept_id": np.repeat(keys["dept_id"].to_numpy(), W),
            "cat_id": np.repeat(keys["cat_id"].to_numpy(), W),
            "state_id": np.repeat(keys["state_id"].to_numpy(), W),
            "week_idx": np.tile(np.arange(1, W + 1), n),
            "wm_yr_wk": np.tile(panel.weeks, n),
            "units": units.ravel(),
            "price": price.ravel(),
            "on_sale": (pcnt > 0).ravel(),
            "stores_listed": np.repeat(stores_listed, W).astype(int),
            "stores_with_price": feats["stores_with_price"].ravel().astype(int),
            "stores_with_price_cut": feats["stores_with_price_cut"].ravel().astype(int),
            "promotion_store_share": feats["promotion_store_share"].ravel(),
            "mean_discount_depth": feats["mean_discount_depth"].ravel(),
            "max_discount_depth": feats["max_discount_depth"].ravel(),
            "weighted_discount_depth": feats["weighted_discount_depth"].ravel(),
            "price_cut_observed": (feats["stores_with_price_cut"] > 0).ravel(),
            "price_cut_state_v1": cut_state_v1.ravel().astype(bool),
            "promo_confirmed_hindsight": confirmed.ravel(),
            "first_sale_week": np.repeat(launch["first"] + 1, W).astype(int),  # W + 1 = no sale in the data
            "launch_left_censored": np.repeat(launch["censored"], W),
            "weeks_since_launch": launch["weeks_since_launch"].ravel().astype(int),
            "npi": launch["npi"].ravel(),
        }
    )
    validate(SALES_WEEKLY, df, "sales_weekly")

    latest = pd.DataFrame(
        {
            "item_id": df["item_id"],
            "state_id": df["state_id"],
            "week_idx": df["week_idx"],
            "suspected_stockout_days": so_days.ravel(),
            "extended_zero_days": ext_days.ravel(),
            "imputed_units": imputed.ravel(),
            "estimated_unconstrained_units": units.ravel() + imputed.ravel(),
            "method": fz.method,
            "as_of_week_idx": W,
        }
    )
    has = (latest["suspected_stockout_days"] > 0) | (latest["extended_zero_days"] > 0)
    latest = latest[has].reset_index(drop=True)

    sid = panel.index["store_id"].to_numpy()
    episodes_df = pd.DataFrame(
        {
            "item_id": panel.index["item_id"].to_numpy()[ep["series"]],
            "store_id": sid[ep["series"]],
            "state_id": panel.index["state_id"].to_numpy()[ep["series"]],
            "start_week_idx": ep["k"].to_numpy() + 1,
            "end_week_idx": ep["j"].to_numpy() + 1,
            "reference_price": ep["ref_k"].to_numpy(),
            "start_depth": ep["depth_k"].to_numpy(),
            "recovery_week_idx": np.where(ep["recovery_pos"] >= 0, ep["recovery_pos"] + 1, -1),
            "window_missing_price": ep["window_missing"].to_numpy(dtype=bool),
            "window_end_week_idx": ep["window_end"].to_numpy() + 1,
            "final_status": ep["final_status"].to_numpy().astype(str),
            "status_known_from_week_idx": np.where(
                ep["status_known_from_pos"] >= 0, ep["status_known_from_pos"] + 1, -1
            ),
            "classifier_version": pe.EPISODE_VERSION,
        }
    )

    prod = runs[runs[f"detect_day_{fz.method}"] >= 0] if not runs.empty else runs
    legacy = pd.DataFrame(
        {
            "item_id": prod["item_id"].astype(str),
            "store_id": prod["store_id"].astype(str),
            "start_date": pd.to_datetime(prod["start_date"]),
            "length": prod["length"].astype(int),
            "lam": prod["lam"].astype(float),
            "final_status": np.where(
                prod["length"] > fz.max_run_days, "suspected_assortment_gap", "suspected_stockout"
            ),
        }
    ).reset_index(drop=True)

    rev = np.where(priced, weekly_store * np.nan_to_num(panel.price), 0.0)
    store_weeks = pd.DataFrame(
        {
            "item_id": np.repeat(panel.index["item_id"].to_numpy(), W),
            "cat_id": np.repeat(panel.index["cat_id"].to_numpy(), W),
            "store_id": np.repeat(sid, W),
            "state_id": np.repeat(panel.index["state_id"].to_numpy(), W),
            "wm_yr_wk": np.tile(panel.weeks, len(panel.index)),
            "units": weekly_store.ravel(),
            "revenue": rev.ravel(),
        }
    )
    hist = detect_false_zeros(
        panel.units, panel.on_sale_day, fz.min_run_days, fz.trailing_days, fz.p_threshold, fz.max_run_days
    )
    closures = closure_report(panel, trading, store_row, hist.runs)
    closed_mask = trading[store_row] != OPEN
    closures["closed_or_unknown_store_days"] = float(closed_mask.sum())
    closures["observed_units_on_closed_or_unknown_days"] = float(panel.units[closed_mask].sum())
    closures["historical_runs"] = float(len(hist.runs))
    closures["historical_imputed_units"] = float((hist.unconstrained - panel.units).sum())
    ledger = build_ledger(bundle, panel, weekly_store, df)
    return Layer1Output(
        sales_weekly=df,
        calendar_weekly=cal,
        item_master=keys.assign(
            first_sale_week=launch["first"] + 1,
            launch_left_censored=launch["censored"],
            stores_listed=stores_listed,
        ),
        hygiene_issues=issues,
        availability_runs=runs,
        availability_run_weeks=run_weeks,
        availability_weekly_latest=latest,
        price_episodes=episodes_df,
        trading_days=trading_days_frame(panel.days, stores, trading),
        false_zero_runs=legacy,
        store_weeks=store_weeks,
        ledger=ledger,
        closure_report=closures,
        panel=panel,
    )


def build_ledger(
    bundle: RawBundle, panel: DailyPanel, weekly_store: np.ndarray, sw: pd.DataFrame
) -> pd.DataFrame:
    """Adapter ledger plus the build's own stages: partial-week days dropped and the planning grain kept."""
    partial = panel.day_week < 0
    rows = [
        {
            "stage": "excluded_partial_week_days",
            "rows": int(partial.sum()),
            "items": None,
            "item_stores": None,
            "units": float(panel.units[:, partial].sum()),
            "detail": "days of incomplete Walmart weeks (not in any planning week)",
        },
        {
            "stage": "store_weeks_complete",
            "rows": int(weekly_store.size),
            "items": int(panel.index["item_id"].nunique()),
            "item_stores": len(panel.index),
            "units": float(weekly_store.sum()),
            "detail": f"{len(panel.weeks)} complete weeks",
        },
        {
            "stage": "sales_weekly_item_state_week",
            "rows": len(sw),
            "items": int(sw["item_id"].nunique()),
            "item_stores": None,
            "units": float(sw["units"].sum()),
            "detail": f"{sw[['item_id', 'state_id']].drop_duplicates().shape[0]} item x state series",
        },
    ]
    own = pd.DataFrame(rows)
    return own if bundle.ledger.empty else pd.concat([bundle.ledger, own], ignore_index=True)
