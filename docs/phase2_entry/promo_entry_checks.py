"""Phase 2 entry check 3: promotion-record reconciliation and per-origin availability (read-only).

Reads only data/processed/mfa.duckdb (promo_events, view_settings, v_promo, calendar_weekly) and the weekly arrays.
No model is trained, no inbox or answer key is read, nothing is written except docs/phase2_entry/promo_entry_checks.json.
Run: uv run python docs/phase2_entry/promo_entry_checks.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from mfa.config import load_config
from mfa.demand_forecasting.backtest import build_known, make_windows, revision_order
from mfa.pipeline import load_arrays
from mfa.promo_intake import week_lookup
from mfa.store import connect

OUT = Path(__file__).with_name("promo_entry_checks.json")
GROUP = ["item_id", "state_id", "start_idx"]


def source_label(df: pd.DataFrame) -> pd.Series:
    """retailer_feed / email:<split> / reconcile:<split>, one label per record."""
    lab = df["source"].astype(str)
    not_cal = lab != "retailer_feed"
    return lab.where(~not_cal, lab + ":" + df["split"].astype(str))


def reconciliation(ev: pd.DataFrame, as_of: int, view_rows: int) -> dict[str, Any]:
    """Mutually exclusive categories, assigned in this order: not yet known; known but its source outcome is later;
    visible. Every record falls in exactly one."""
    cat = np.select(
        [ev["known_from_idx"] > as_of, ev["source_outcome_week_idx"] > as_of],
        ["A_known_from_after_as_of", "B_known_but_source_outcome_after_as_of"],
        "C_visible",
    )
    t = ev.assign(category=cat, source_label=source_label(ev))
    by = t.groupby(["category", "source_label"]).size().unstack(fill_value=0)
    counts = t["category"].value_counts().sort_index().to_dict()
    a = t[t["category"] == "A_known_from_after_as_of"]
    return {
        "as_of_week_idx": as_of,
        "total_records": len(ev),
        "categories": {k: int(v) for k, v in counts.items()},
        "categories_sum_equals_total": int(sum(counts.values())) == len(ev),
        "by_category_and_source": {c: {k: int(v) for k, v in r.items() if v} for c, r in by.iterrows()},
        "A_detail": {
            "also_source_outcome_after_as_of": int((a["source_outcome_week_idx"] > as_of).sum()),
            "known_from_idx_range": [int(a["known_from_idx"].min()), int(a["known_from_idx"].max())]
            if len(a)
            else None,
            "by_action": a["action"].value_counts().to_dict(),
        },
        "v_promo_rows_in_db": view_rows,
        "C_visible_equals_v_promo": int(counts.get("C_visible", 0)) == view_rows,
    }


def behaviour(ev: pd.DataFrame, cal: pd.DataFrame, return_weeks: int, dev_end: int) -> dict[str, Any]:
    """Field-level invariants on every record."""
    week_of = week_lookup(cal)
    kf_week = ev["known_from_date"].map(week_of)
    ordered = revision_order(ev).sort_values(GROUP, kind="stable")
    rank = ordered.groupby(GROUP).cumcount() + 1
    cancels = ev[ev["action"] == "cancel"]
    prior = ev.merge(cancels[[*GROUP, "record_id", "known_from_idx"]], on=GROUP, suffixes=("", "_c"))
    prior = prior[(prior["record_id"] != prior["record_id_c"]) & (prior["action"] != "cancel")]
    has_prior = prior.groupby("record_id_c").size()
    late_rev = ev[ev["action"].isin(["revise", "cancel"])]
    return {
        "record_id_unique": bool(ev["record_id"].is_unique),
        "known_from_date_present": int(ev["known_from_date"].notna().sum()),
        "known_from_date_week_equals_known_from_idx": int((kf_week == ev["known_from_idx"]).sum()),
        "known_from_date_week_mismatch": int((kf_week != ev["known_from_idx"]).sum()),
        "source_outcome_equals_end_plus_return_weeks": int(
            (ev["source_outcome_week_idx"] == ev["end_idx"] + return_weeks).sum()
        ),
        "dev_cutoff_ok_consistent": int(
            (ev["dev_cutoff_ok"] == (ev["source_outcome_week_idx"] <= dev_end + 1)).sum()
        ),
        "end_before_start": int((ev["end_idx"] < ev["start_idx"]).sum()),
        "known_after_start_of_promo": int((ev["known_from_idx"] > ev["start_idx"]).sum()),
        "known_after_start_by_source": ev[ev["known_from_idx"] > ev["start_idx"]]
        .pipe(source_label)
        .value_counts()
        .to_dict(),
        "revision_rank_matches_revision_order": bool(
            (ordered["revision_rank"].to_numpy() == rank.to_numpy()).all()
        ),
        "groups_with_more_than_one_record": int((ev.groupby(GROUP).size() > 1).sum()),
        "cancels": len(cancels),
        "cancels_with_an_earlier_or_same_key_record": int(cancels["record_id"].isin(has_prior.index).sum()),
        "revise_or_cancel_known_before_original_new": int(
            pd.concat(
                [
                    late_rev.groupby(GROUP)["known_from_idx"].min().rename("late"),
                    ev[ev["action"] == "new"].groupby(GROUP)["known_from_idx"].min().rename("new"),
                ],
                axis=1,
                join="inner",
            )
            .pipe(lambda d: d["late"] < d["new"])
            .sum()
        ),
        "revise_or_cancel_without_any_new_for_key": int(
            (~late_rev.set_index(GROUP).index.isin(ev[ev["action"] == "new"].set_index(GROUP).index)).sum()
        ),
    }


def brute_force_known(ev: pd.DataFrame, keys: pd.DataFrame, origins: list[int], H: int) -> np.ndarray:
    """Independent re-implementation of 'latest record known at T wins; a cancel removes it' (loops, no groupby)."""
    pos = {(r.item_id, r.state_id): i for i, r in enumerate(keys.itertuples(index=False))}
    out = np.zeros((len(keys), len(origins), H), dtype=bool)
    recs = sorted(
        ev.itertuples(index=False),
        key=lambda r: (
            r.known_from_idx,
            0 if r.source == "retailer_feed" else 1,
            str(r.known_from_date),
            r.record_id,
        ),
    )
    for o, T in enumerate(origins):
        latest: dict[tuple[str, str, int], Any] = {}
        for r in recs:
            if r.known_from_idx <= T + 1:
                latest[(r.item_id, r.state_id, int(r.start_idx))] = r
        for r in latest.values():
            i = pos.get((r.item_id, r.state_id))
            if r.action == "cancel" or i is None:
                continue
            for h in range(1, H + 1):
                if r.start_idx <= T + h + 1 <= r.end_idx:
                    out[i, o, h - 1] = True
    return out


def per_origin_availability(
    ev: pd.DataFrame, origins: list[int], labels: list[str], H: int
) -> dict[str, Any]:
    """For each origin T, the governing records the backtest uses for targets T+1..T+H (week_idx T+2..T+H+1), and
    how many of them were generated from prices realized after the origin (source_outcome_week_idx > T + 1)."""
    ordered = revision_order(ev)
    rows = []
    for T, lab in zip(origins, labels, strict=True):
        known = ordered[ordered["known_from_idx"] <= T + 1]
        gov = known.groupby(GROUP, sort=False).tail(1)
        gov = gov[(gov["action"] != "cancel") & (gov["end_idx"] >= T + 2) & (gov["start_idx"] <= T + H + 1)]
        late = gov["source_outcome_week_idx"] > T + 1
        rows.append(
            {
                "origin_pos": T,
                "window": lab,
                "records_used_in_horizon": len(gov),
                "source_outcome_after_origin": int(late.sum()),
                "calendar_used": int((gov["source"] == "retailer_feed").sum()),
                "email_used": int((gov["source"] != "retailer_feed").sum()),
            }
        )
    df = pd.DataFrame(rows)
    dev = df[df["window"] == "dev"]
    return {
        "origins": len(df),
        "dev_origins": len(dev),
        "dev_records_used_total": int(dev["records_used_in_horizon"].sum()),
        "dev_records_with_source_outcome_after_origin": int(dev["source_outcome_after_origin"].sum()),
        "dev_share_after_origin": float(
            dev["source_outcome_after_origin"].sum() / max(dev["records_used_in_horizon"].sum(), 1)
        ),
        "dev_origins_with_any_after_origin": int((dev["source_outcome_after_origin"] > 0).sum()),
        "per_origin": df.to_dict("records"),
    }


def main() -> None:
    cfg = load_config()
    with connect(cfg.path("duckdb"), read_only=True) as con:
        ev = con.execute("SELECT * FROM promo_events").df()
        vs = con.execute("SELECT * FROM view_settings").df()
        view_rows = int(con.execute("SELECT COUNT(*) FROM v_promo").fetchall()[0][0])
        cal = con.execute("SELECT * FROM calendar_weekly").df()
    as_of = int(vs["as_of_week_idx"].iloc[0])
    arr = load_arrays(cfg)
    win = make_windows(arr.W, cfg)
    H = cfg.context.planning.horizon_weeks
    pf = cfg.settings.promo_feed
    used = ev[ev["dev_cutoff_ok"].astype(bool)].reset_index(
        drop=True
    )  # exactly what the dev backtest receives
    origins = win.warmup + win.dev
    labels = ["warmup"] * len(win.warmup) + ["dev"] * len(win.dev)
    _, prod = build_known(arr, used, origins, H)
    brute = brute_force_known(used, arr.keys, origins, H)
    result = {
        "view_settings": {
            "as_of_week_idx": as_of,
            "synthetic_advance_info": bool(vs["synthetic_advance_info"].iloc[0]),
        },
        "reconciliation": reconciliation(ev, as_of, view_rows),
        "behaviour": behaviour(ev, cal, pf.temporary_return_weeks, win.dev_end),
        "dev_backtest_input": {
            "records_after_dev_cutoff_filter": len(used),
            "records_removed_by_dev_cutoff": len(ev) - len(used),
            "build_known_equals_independent_brute_force": bool((prod == brute).all()),
            "promo_cells_known": int(prod.sum()),
        },
        "per_origin_availability": per_origin_availability(used, origins, labels, H),
        "consumers_of_signal_records": [
            "planner_proxy baseline (k_promo: flat promo uplift in known promo weeks)",
            "lgbm_signal (known promo flag and price ratio as features)",
            "champion_signal / champion_signal_ml / champion_calendar (signal lift variants)",
        ],
        "not_consumers": ["naive", "snaive", "ma8", "ets", "croston", "tsb", "lgbm (statistical_known only)"],
    }
    OUT.write_text(json.dumps(result, indent=2, default=int) + "\n")
    r, p = result["reconciliation"], result["per_origin_availability"]
    print(
        json.dumps(
            {k: r[k] for k in ("total_records", "categories", "C_visible_equals_v_promo")}, default=int
        )
    )
    print(json.dumps(result["behaviour"], default=int))
    print(json.dumps(result["dev_backtest_input"], default=int))
    print(json.dumps({k: v for k, v in p.items() if k != "per_origin"}, default=int))


if __name__ == "__main__":
    main()
