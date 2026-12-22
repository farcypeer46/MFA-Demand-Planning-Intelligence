"""Independent reconciliation of the Layer 1 build (Step 4 of the Phase 1 remediation).

A second implementation, written in DuckDB SQL over the long (unpivoted) raw sales, recomputes units and revenue
and compares them with the numpy build at six levels: store-week, item-state-week, category, state, item and overall.
Revenue = sum over store-weeks of store units x store price (never units x a state mean price).
Units must match exactly (integer counts); revenue is compared with a relative tolerance of 1e-9 (float sums in a
different order). Days in incomplete Walmart weeks are excluded on both sides and their units are reported.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from mfa.data_contracts.raw import ContractViolation, day_columns
from mfa.ingestion.adapters.base import RawBundle

REVENUE_RTOL = 1e-9
LEVELS = ("store_week", "item_state_week", "category", "state", "item", "overall")


@dataclass(frozen=True)
class Reconciliation:
    """Per-level comparison and the independent totals."""

    levels: (
        pd.DataFrame
    )  # level, rows_build, rows_sql, unit_mismatches, revenue_mismatches, max_unit_diff, max_rev_rel
    totals: dict[str, Any]

    @property
    def ok(self) -> bool:
        return bool(
            (self.levels["unit_mismatches"] == 0).all() and (self.levels["revenue_mismatches"] == 0).all()
        )


def sql_store_weeks(bundle: RawBundle) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Store-week units and revenue from the raw bundle, by an independent SQL path."""
    dcols = day_columns(bundle.sales)
    con = duckdb.connect()
    con.execute("SET threads = 1")  # deterministic float summation order: identical tables on every rebuild
    try:
        con.register(
            "sales_wide", bundle.sales[["item_id", "dept_id", "cat_id", "store_id", "state_id", *dcols]]
        )
        cal = bundle.calendar[["d", "wm_yr_wk"]].copy()
        con.register("cal", cal)
        con.register("prices", bundle.prices[["store_id", "item_id", "wm_yr_wk", "sell_price"]])
        con.execute(
            """
            CREATE TEMP TABLE long AS
            UNPIVOT sales_wide ON COLUMNS('^d_[0-9]+$') INTO NAME d VALUE units
            """
        )
        con.execute(
            """
            CREATE TEMP TABLE wk AS
            SELECT c.wm_yr_wk, COUNT(*) AS n_days
            FROM cal c WHERE c.d IN (SELECT DISTINCT d FROM long) GROUP BY c.wm_yr_wk
            """
        )
        sw = con.execute(
            """
            SELECT l.item_id, l.cat_id, l.store_id, l.state_id, c.wm_yr_wk,
                   SUM(l.units) AS units,
                   SUM(l.units) * ANY_VALUE(p.sell_price) AS revenue,
                   ANY_VALUE(p.sell_price) AS price
            FROM long l JOIN cal c USING (d) JOIN wk USING (wm_yr_wk)
            LEFT JOIN prices p ON p.item_id = l.item_id AND p.store_id = l.store_id AND p.wm_yr_wk = c.wm_yr_wk
            WHERE wk.n_days = 7
            GROUP BY ALL
            """
        ).df()
        excluded = con.execute(
            """
            SELECT COALESCE(SUM(l.units), 0), COUNT(DISTINCT c.wm_yr_wk), COUNT(DISTINCT l.d)
            FROM long l JOIN cal c USING (d) JOIN wk USING (wm_yr_wk) WHERE wk.n_days < 7
            """
        ).fetchone()
        n_long = con.execute("SELECT COUNT(*), SUM(units) FROM long").fetchone()
    finally:
        con.close()
    assert excluded is not None and n_long is not None
    totals = {
        "items": int(sw["item_id"].nunique()),
        "item_stores": int(sw[["item_id", "store_id"]].drop_duplicates().shape[0]),
        "series_item_state": int(sw[["item_id", "state_id"]].drop_duplicates().shape[0]),
        "weeks": int(sw["wm_yr_wk"].nunique()),
        "item_state_week_rows": int(
            sw[["item_id", "state_id"]].drop_duplicates().shape[0] * sw["wm_yr_wk"].nunique()
        ),
        "units_complete_weeks": float(sw["units"].sum()),
        "units_all_days": float(n_long[1]),
        "units_excluded_partial_weeks": float(excluded[0]),
        "partial_weeks": int(excluded[1]),
        "partial_week_days": int(excluded[2]),
        "revenue_usd": float(sw["revenue"].sum(skipna=True)),
        "units_without_price": float(sw.loc[sw["price"].isna(), "units"].sum()),
    }
    return sw, totals


def _compare(build: pd.DataFrame, sql: pd.DataFrame, keys: list[str], level: str) -> dict[str, Any]:
    m = build.merge(sql, on=keys, how="outer", suffixes=("_b", "_s"), indicator=True)
    only = int((m["_merge"] != "both").sum())
    ud = (m["units_b"].fillna(np.nan) - m["units_s"]).abs()
    rb, rs = m["revenue_b"].fillna(0.0), m["revenue_s"].fillna(0.0)
    rel = (rb - rs).abs() / np.maximum(rs.abs(), 1.0)
    return {
        "level": level,
        "rows_build": len(build),
        "rows_sql": len(sql),
        "rows_unmatched": only,
        "unit_mismatches": int((ud.fillna(np.inf) != 0).sum()),
        "revenue_mismatches": int((rel > REVENUE_RTOL).sum()),
        "max_unit_diff": float(ud.max()) if len(ud) else 0.0,
        # rounded: differences below 1e-12 are float summation order, not data (the pass bar is rtol 1e-9)
        "max_revenue_rel_diff": round(float(rel.max()), 12) if len(rel) else 0.0,
    }


def reconcile(
    bundle: RawBundle, build_store_weeks: pd.DataFrame, build_state_weeks: pd.DataFrame
) -> Reconciliation:
    """Compare the numpy build with the SQL path.

    build_store_weeks: item_id, cat_id, store_id, state_id, wm_yr_wk, units, revenue (store units x store price; 0
    where no price). build_state_weeks: item_id, state_id, wm_yr_wk, units (the sales_weekly observed units)."""
    sql, totals = sql_store_weeks(bundle)
    sql = sql.assign(revenue=sql["revenue"].fillna(0.0))
    b = build_store_weeks
    rows = [_compare(b, sql, ["item_id", "store_id", "wm_yr_wk"], "store_week")]
    sql_isw = sql.groupby(["item_id", "state_id", "wm_yr_wk"], as_index=False)[["units", "revenue"]].sum()
    bs = build_state_weeks.merge(
        b.groupby(["item_id", "state_id", "wm_yr_wk"], as_index=False)["revenue"].sum(),
        on=["item_id", "state_id", "wm_yr_wk"],
        how="left",
    )
    rows.append(_compare(bs, sql_isw, ["item_id", "state_id", "wm_yr_wk"], "item_state_week"))
    for level, keys in (("category", ["cat_id"]), ("state", ["state_id"]), ("item", ["item_id"])):
        rows.append(
            _compare(
                b.groupby(keys, as_index=False)[["units", "revenue"]].sum(),
                sql.groupby(keys, as_index=False)[["units", "revenue"]].sum(),
                keys,
                level,
            )
        )
    ov_b = pd.DataFrame({"k": [0], "units": [b["units"].sum()], "revenue": [b["revenue"].sum()]})
    ov_s = pd.DataFrame({"k": [0], "units": [sql["units"].sum()], "revenue": [sql["revenue"].sum()]})
    rows.append(_compare(ov_b, ov_s, ["k"], "overall"))
    return Reconciliation(levels=pd.DataFrame(rows), totals=totals)


def check_expected(totals: dict[str, Any], expected: dict[str, float] | None) -> list[str]:
    """Differences between independent totals and configured expected totals (empty list = all match)."""
    if not expected:
        return []
    return [f"{k}: expected {v}, got {totals.get(k)}" for k, v in expected.items() if totals.get(k) != v]


def enforce_reconciliation(rec: Reconciliation, expected: dict[str, float] | None) -> None:
    """Fail loudly when the two implementations disagree or the totals differ from the expected ones."""
    problems = [
        f"{r.level}: {r.unit_mismatches} unit and {r.revenue_mismatches} revenue mismatches, "
        f"{r.rows_unmatched} unmatched rows"
        for r in rec.levels.itertuples()
        if r.unit_mismatches or r.revenue_mismatches or r.rows_unmatched
    ]
    problems += check_expected(rec.totals, expected)
    if problems:
        raise ContractViolation("Independent reconciliation failed:\n  - " + "\n  - ".join(problems))
