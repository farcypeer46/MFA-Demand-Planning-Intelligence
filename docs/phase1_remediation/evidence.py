"""Phase 1 remediation evidence: before/after comparisons for the promotion definitions and records (read-only).

Reads the preserved pre-remediation database (data/processed/baseline_pre_phase1_remediation/mfa.duckdb, v1) and the
rebuilt database (data/processed/mfa.duckdb), plus the SYNTHETIC calendar and the dev/cycle email answer keys. The
frozen test inbox is not read. Writes docs/phase1_remediation/evidence.json. Run: uv run python docs/phase1_remediation/evidence.py
"""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OLD = ROOT / "data/processed/baseline_pre_phase1_remediation/mfa.duckdb"
NEW = ROOT / "data/processed/mfa.duckdb"
OUT = Path(__file__).with_name("evidence.json")
W = 277
STATUS_ORDER = ["confirmed_temporary", "ongoing", "markdown_proxy", "unknown_missing_price"]


def week_index(new: duckdb.DuckDBPyConnection) -> dict[str, int]:
    cal = pd.read_csv(ROOT / "data/raw/calendar.csv", usecols=["date", "wm_yr_wk"])
    wk = new.execute("SELECT DISTINCT wm_yr_wk, week_idx FROM sales_weekly").df()
    m = dict(zip(wk["wm_yr_wk"], wk["week_idx"], strict=True))
    return {d: int(m[w]) for d, w in zip(cal["date"], cal["wm_yr_wk"], strict=True) if w in m}


def promo_counts(old: duckdb.DuckDBPyConnection, new: duckdb.DuckDBPyConnection) -> dict:
    o = old.execute(
        "SELECT SUM(price_cut_flag::INT) c, SUM(promo_flag::INT) p FROM sales_weekly"
    ).fetchone()
    n = new.execute(
        """SELECT SUM(price_cut_observed::INT), SUM(price_cut_state_v1::INT), SUM(promo_confirmed_hindsight::INT)
           FROM sales_weekly"""
    ).fetchone()
    eps = new.execute("SELECT final_status, COUNT(*) FROM price_episodes GROUP BY 1").fetchall()
    return {
        "v1_item_state_weeks": {"price_cut_flag": int(o[0]), "promo_flag_hindsight": int(o[1])},
        "v1_episodes_state_level": {
            "source": "data/signals/feeds/feed_key.json (feed_gen.price_cut_episodes, v1)",
            "total": 2677,
            "temporary": 1980,
            "markdowns": 560,
            "not_resolvable": 137,
            "not_resolvable_split": {"followed_by_missing_price": 120, "at_data_end": 17},
            "split_source": "docs/MFA_Phase1_Evidence_Package.md section 10.5 (independent audit)",
        },
        "revised_item_state_weeks": {
            "price_cut_observed_any_store": int(n[0]),
            "price_cut_state_v1_rule_on_observed_prices": int(n[1]),
            "promo_confirmed_hindsight_any_store": int(n[2]),
        },
        "revised_store_level_episodes": {s: int(c) for s, c in sorted(eps)},
    }


def state_v1_attribution(old: duckdb.DuckDBPyConnection, new: duckdb.DuckDBPyConnection) -> dict:
    """Why the v1 rule on the rebuilt state prices differs from v1: every differing week must have a different state
    price in its 9-week window (v1 removed observed prices of store-weeks inside long zero runs, A24)."""
    q = "SELECT price, {c} AS cut FROM sales_weekly ORDER BY item_id, state_id, week_idx"
    o = old.execute(q.format(c="price_cut_flag")).df()
    n = new.execute(q.format(c="price_cut_state_v1")).df()
    S = len(o) // W
    po, pn = o["price"].to_numpy().reshape(S, W), n["price"].to_numpy().reshape(S, W)
    co, cn = o["cut"].to_numpy(bool).reshape(S, W), n["cut"].to_numpy(bool).reshape(S, W)
    pdiff = ~np.isclose(po, pn, equal_nan=True)
    cd = co != cn
    explained = sum(bool(pdiff[s, max(0, t - 8) : t + 1].any()) for s, t in zip(*np.nonzero(cd), strict=True))
    return {
        "state_price_cells_differing": int(pdiff.sum()),
        "v1_missing_now_observed": int((np.isnan(po) & ~np.isnan(pn)).sum()),
        "cut_weeks_differing": int(cd.sum()),
        "v1_only": int((co & ~cn).sum()),
        "revised_only": int((cn & ~co).sum()),
        "explained_by_price_difference_in_window": int(explained),
    }


def classify(eps: pd.DataFrame, item: str, state: str, start: int, end: int) -> str:
    e = eps[(eps["item_id"] == item) & (eps["state_id"] == state)]
    inside = e[(e["start_week_idx"] >= start) & (e["start_week_idx"] <= end)]
    if len(inside):
        for s in STATUS_ORDER:
            if (inside["final_status"] == s).any():
                return f"store episode starts in window: {s}"
    cover = e[(e["start_week_idx"] < start) & (e["end_week_idx"] >= start)]
    if len(cover):
        return "inside an earlier store episode"
    return "no store-level price cut"


def synthetic_mapping(new: duckdb.DuckDBPyConnection, week_of: dict[str, int]) -> dict:
    """How the preserved SYNTHETIC records (generated from the v1 state-level episodes) map to the revised store-level
    labels. Nothing is regenerated."""
    eps = new.execute(
        "SELECT item_id, state_id, start_week_idx, end_week_idx, final_status FROM price_episodes"
    ).df()
    cal = new.execute(
        "SELECT item_id, state_id, start_idx, end_idx FROM promo_events WHERE source = 'retailer_feed' AND action = 'new'"
    ).df()
    out: dict[str, dict[str, int]] = {}
    out["calendar_rows"] = (
        pd.Series([classify(eps, r.item_id, r.state_id, r.start_idx, r.end_idx) for r in cal.itertuples()])
        .value_counts()
        .to_dict()
    )
    for split in ("dev", "cycle"):
        labels = []
        for line in (ROOT / "data/signals" / split / "answer_key.jsonl").read_text().splitlines():
            r = json.loads(line)
            for ev in r.get("expected") or []:
                if ev.get("action") == "cancel" or not ev.get("start_date"):
                    continue
                s = week_of.get(ev["start_date"])
                e = week_of.get(ev.get("end_date") or ev["start_date"], s)
                if s is None:
                    labels.append("start outside the weekly table")
                    continue
                for st in ev.get("states") or []:
                    labels.append(classify(eps, ev["item_id"], st, s, e if e is not None else s))
        out[f"{split}_email_answer_key_rows"] = pd.Series(labels).value_counts().to_dict()
    return {k: {kk: int(vv) for kk, vv in v.items()} for k, v in out.items()}


def duplicate_records(old: duckdb.DuckDBPyConnection, new: duckdb.DuckDBPyConnection) -> dict:
    """D20: the audit's 38 'duplicates' on (item, state, start week, known-from week, source)."""
    k = ["item_id", "state_id", "start_idx", "known_from_idx", "source"]
    res = {}
    for name, con in (("v1", old), ("revised", new)):
        pe = con.execute("SELECT * FROM promo_events").df()
        d = pe[pe.duplicated(k, keep=False)]
        res[name] = {
            "rows": len(pe),
            "rows_by_source": pe["source"].value_counts().to_dict(),
            "extra_rows_on_audit_key": int(pe.duplicated(k).sum()),
            "groups": int(d.groupby(k).ngroups),
            "full_row_duplicates": int(pe.drop(columns=[c for c in ("record_id",) if c in pe]).duplicated().sum()),
            "groups_with_two_source_ids": int((d.groupby(k)["source_id"].nunique() > 1).sum()),
            "record_ids_unique": bool(pe["record_id"].is_unique) if "record_id" in pe else None,
        }
    # governing record per same-week email group: earliest-id rule (v1 order) vs date order (revised)
    pe = new.execute("SELECT * FROM promo_events WHERE source = 'email'").df()
    kk = ["item_id", "state_id", "start_idx", "known_from_idx"]
    changed = []
    for key, g in pe[pe.duplicated(kk, keep=False)].groupby(kk):
        by_id = g.sort_values("source_email_id").iloc[-1]
        by_date = g.sort_values(["known_from_date", "source_email_id"]).iloc[-1]
        if by_id["source_email_id"] != by_date["source_email_id"]:
            changed.append(
                {
                    "item_id": key[0],
                    "state_id": key[1],
                    "start_idx": int(key[2]),
                    "emails": g[["source_email_id", "known_from_date", "action", "discount_pct"]]
                    .astype(str)
                    .to_dict(orient="records"),
                    "winner_by_id": by_id["source_email_id"],
                    "winner_by_date": by_date["source_email_id"],
                }
            )
    res["groups_where_date_order_changes_the_winner"] = changed
    return res


def totals(old: duckdb.DuckDBPyConnection, new: duckdb.DuckDBPyConnection) -> dict:
    """Definition and total changes, v1 (HISTORICAL) vs revised."""
    o = old.execute(
        """SELECT SUM(units), SUM(unconstrained_units), SUM(stockout_days), SUM(on_sale::INT), SUM(npi::INT)
           FROM sales_weekly"""
    ).fetchall()[0]
    n = new.execute("SELECT SUM(units), SUM(on_sale::INT), SUM(npi::INT) FROM sales_weekly").fetchall()[0]
    cens = new.execute("SELECT SUM(launch_left_censored::INT) FROM item_master").fetchall()[0][0]
    a = new.execute(
        """SELECT MAX(as_of_week_idx), SUM(imputed_units), SUM(suspected_stockout_days), SUM(extended_zero_days)
           FROM availability_weekly_latest"""
    ).fetchall()[0]
    runs = new.execute(
        "SELECT COUNT(*), SUM((stratum IN ('lt_0.25', '0.25_0.50'))::INT) FROM availability_runs"
    ).fetchall()[0]
    return {
        "observed_units": {"v1": float(o[0]), "revised": float(n[0])},
        "estimated_unconstrained_units_at_data_end": {"v1": float(o[1]), "revised": float(n[0] + a[1])},
        "imputed_units_at_data_end": {"v1": float(o[1] - o[0]), "revised": float(a[1])},
        "stockout_store_days": {"v1": float(o[2]), "revised_suspected_stockout": float(a[2])},
        "extended_zero_store_days_revised": float(a[3]),
        "availability_as_of_week_idx": int(a[0]),
        "on_sale_item_state_weeks": {"v1": int(o[3]), "revised": int(n[1])},
        "npi_item_state_weeks": {"v1": int(o[4]), "revised": int(n[2])},
        "left_censored_series": int(cens),
        "zero_runs": {
            "v1_flagged": int(old.execute("SELECT COUNT(*) FROM false_zero_runs").fetchall()[0][0]),
            "revised_unusual_under_a_detector": int(runs[0]),
            "revised_in_withheld_strata": int(runs[1]),
        },
    }


def main() -> None:
    old = duckdb.connect(str(OLD), read_only=True)
    new = duckdb.connect(str(NEW), read_only=True)
    week_of = week_index(new)
    ev = {
        "promotion_counts": promo_counts(old, new),
        "state_v1_rule_attribution": state_v1_attribution(old, new),
        "synthetic_records_to_revised_labels": synthetic_mapping(new, week_of),
        "duplicate_promo_records_D20": duplicate_records(old, new),
        "definition_and_total_changes": totals(old, new),
    }
    OUT.write_text(json.dumps(ev, indent=2, default=str) + "\n")


if __name__ == "__main__":
    main()
