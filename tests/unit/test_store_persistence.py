"""Operational state survives data rebuilds; refreshes are transactional; stale outputs are never served; views fail
closed (ADR-014, ADR-017). Every destructive test runs on a temporary database."""

from __future__ import annotations

import threading

import pandas as pd
import pytest

from mfa.config import load_config
from mfa.pipeline import step_data
from mfa.run import allocate_run_dir
from mfa.store import (
    DATA_OWNED_TABLES,
    artifact_is_current,
    connect,
    refresh_views,
    register_artifact,
    tables,
    transactional_refresh,
    write_table,
)

DECISIONS = pd.DataFrame(
    {
        "audit_id": ["A1", "A2"],
        "item_id": ["HOBBIES_1_001", "HOBBIES_1_003"],
        "decision": ["approve", "reject"],
        "approver": ["planner_x", "manager_y"],
    }
)


PROMO = pd.DataFrame(
    {
        "record_id": ["r1"],
        "item_id": ["HOBBIES_1_001"],
        "state_id": ["CA"],
        "start_idx": [5],
        "end_idx": [6],
        "discount_pct": [20.0],
        "promo_type": ["tpr"],
        "known_from_idx": [1],
        "source_email_id": [None],
    }
)


@pytest.fixture()
def built(tmp_path, bundle):
    cfg = load_config(root=tmp_path)
    step_data(cfg, download=False, bundle=bundle)
    return cfg


def _views(con) -> set[str]:
    return {r[0] for r in con.execute("SELECT view_name FROM duckdb_views() WHERE NOT internal").fetchall()}


def test_planner_decisions_survive_a_rebuild(built, bundle):
    db = built.path("duckdb")
    with connect(db) as con:
        write_table(con, "planner_decisions", DECISIONS)
        write_table(con, "promo_events", PROMO)
    step_data(built, download=False, bundle=bundle)
    with connect(db, read_only=True) as con:
        pd.testing.assert_frame_equal(con.execute("SELECT * FROM planner_decisions").df(), DECISIONS)
        assert con.execute("SELECT COUNT(*) FROM promo_events").fetchone()[0] == 1


def test_repeated_rebuilds_add_no_duplicate_rows(built, bundle):
    db = built.path("duckdb")
    with connect(db) as con:
        write_table(con, "planner_decisions", DECISIONS)
        n0 = con.execute("SELECT COUNT(*) FROM sales_weekly").fetchone()[0]
    for _ in range(2):
        step_data(built, download=False, bundle=bundle)
    with connect(db, read_only=True) as con:
        assert con.execute("SELECT COUNT(*) FROM planner_decisions").fetchone()[0] == 2
        assert con.execute("SELECT COUNT(*) FROM sales_weekly").fetchone()[0] == n0
        assert con.execute("SELECT COUNT(*) FROM data_version").fetchone()[0] == 1


def test_failed_rebuild_leaves_the_last_valid_state(built):
    db = built.path("duckdb")
    with connect(db) as con:
        write_table(con, "planner_decisions", DECISIONS)
        before = con.execute("SELECT * FROM sales_weekly ORDER BY item_id, state_id, week_idx").df()
        version = con.execute("SELECT version FROM data_version").fetchone()[0]
    frames = {
        "sales_weekly": before.assign(units=before["units"] + 1),
        "calendar_weekly": pd.DataFrame({"week_idx": [1]}),
    }
    with pytest.raises(RuntimeError, match="injected failure"):
        transactional_refresh(
            db, frames, DATA_OWNED_TABLES, "new-version", "test-run", fail_after="calendar_weekly"
        )
    with connect(db, read_only=True) as con:
        after = con.execute("SELECT * FROM sales_weekly ORDER BY item_id, state_id, week_idx").df()
        pd.testing.assert_frame_equal(after, before)
        assert con.execute("SELECT version FROM data_version").fetchone()[0] == version
        assert con.execute("SELECT COUNT(*) FROM planner_decisions").fetchone()[0] == 2
        assert con.execute("SELECT COUNT(*) FROM calendar_weekly").fetchone()[0] > 1
    assert not list(db.parent.glob(".*staging*"))  # staging copy cleaned up


def test_refresh_refuses_tables_it_does_not_own(built):
    with pytest.raises(ValueError, match="not owned"):
        transactional_refresh(
            built.path("duckdb"), {"planner_decisions": DECISIONS}, DATA_OWNED_TABLES, None, "r"
        )


def test_stale_forecast_is_not_served_after_a_data_change(built, bundle):
    db = built.path("duckdb")
    with connect(db) as con:
        write_table(
            con,
            "cycle_forecast",
            pd.DataFrame(
                {
                    "item_id": ["X"],
                    "state_id": ["CA"],
                    "origin_idx": [1],
                    "target_idx": [2],
                    "h": [1],
                    "fcst": [1.0],
                    "fcst_p10": [0.5],
                    "fcst_p90": [2.0],
                    "model": ["m"],
                }
            ),
        )
        register_artifact(con, "cycle_forecast", "cycle-1")
        refresh_views(con)
        assert "v_forecast" in _views(con) and artifact_is_current(con, "cycle_forecast")
    sales = bundle.sales.copy()
    sales.loc[0, "d_100"] = sales.loc[0, "d_100"] + 1  # new data version
    from mfa.ingestion.adapters.base import RawBundle

    step_data(
        built, download=False, bundle=RawBundle(sales=sales, calendar=bundle.calendar, prices=bundle.prices)
    )
    with connect(db, read_only=True) as con:
        assert "v_forecast" not in _views(con)
        status = con.execute(
            "SELECT status FROM artifact_registry WHERE table_name='cycle_forecast'"
        ).fetchone()[0]
        assert status == "stale"
        assert (
            con.execute("SELECT COUNT(*) FROM cycle_forecast").fetchone()[0] == 1
        )  # rows kept for provenance


def test_same_data_rebuild_keeps_outputs_current(built, bundle):
    db = built.path("duckdb")
    with connect(db) as con:
        write_table(
            con,
            "exceptions",
            pd.DataFrame(
                {
                    "exception_id": ["E1"],
                    "item_id": ["X"],
                    "state_id": ["CA"],
                    "rule": ["r"],
                    "revenue_at_risk_usd": [1.0],
                    "under_risk_usd": [0.0],
                    "over_risk_usd": [1.0],
                    "recent_wape": [0.1],
                    "recent_bias": [0.0],
                    "tracking_signal": [0.0],
                }
            ),
        )
        register_artifact(con, "exceptions", "cycle-1")
    step_data(
        built, download=False, bundle=bundle
    )  # identical data -> identical logical hash -> still current
    with connect(db, read_only=True) as con:
        assert artifact_is_current(con, "exceptions")


def test_asof_views_fail_closed(tmp_path):
    sw = pd.DataFrame(
        {
            "item_id": ["A"],
            "dept_id": ["D"],
            "cat_id": ["C"],
            "state_id": ["CA"],
            "week_idx": [1],
            "wm_yr_wk": [1],
            "units": [1.0],
            "unconstrained_units": [1.0],
            "stockout_days": [0.0],
            "price": [1.0],
            "on_sale": [True],
            "promo_flag": [True],
            "npi": [False],
        }
    )
    with connect(tmp_path / "v.duckdb") as con:
        write_table(con, "sales_weekly", sw)
        assert refresh_views(con) == []  # no as-of week: no agent view, never the raw table
        assert refresh_views(con, as_of_week_idx=1) == []  # no estimate tables, no snapshot: still closed
        with pytest.raises(ValueError, match="known_as_of_week_idx"):
            refresh_views(con, as_of_week_idx=1, asof_snapshot=sw.assign(known_as_of_week_idx=2))
        made = refresh_views(con, as_of_week_idx=1, asof_snapshot=sw.assign(known_as_of_week_idx=1))
        assert "v_sales_weekly" in made


def test_production_views_use_the_computed_asof_snapshot(built):
    with connect(built.path("duckdb"), read_only=True) as con:
        src = con.execute("SELECT snapshot_source, as_of_week_idx FROM view_settings").fetchone()
        assert src[0] == "computed"
        mx = con.execute("SELECT MAX(week_idx) FROM v_sales_weekly").fetchone()[0]
        assert mx == src[1]
        assert "sales_asof" in tables(con)


def test_concurrent_run_ids_never_share_a_folder(tmp_path):
    out: list[str] = []
    lock = threading.Lock()

    def make() -> None:
        rid, _ = allocate_run_dir(tmp_path, "data")
        with lock:
            out.append(rid)

    threads = [threading.Thread(target=make) for _ in range(40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(out) == 40 and len(set(out)) == 40 and len(list(tmp_path.iterdir())) == 40


def test_signals_step_is_transactional(built, monkeypatch):
    """A failure while writing the promo tables rolls all three back; the previous records stay; the run is failed."""
    import json

    import mfa.promo_intake as pi

    pi.step_signals(built, "regex")
    db = built.path("duckdb")
    with connect(db, read_only=True) as con:
        before = con.execute("SELECT * FROM promo_events ORDER BY record_id").df()
        n_rec = con.execute("SELECT COUNT(*) FROM promo_reconciliation").fetchone()[0]
    assert before["record_id"].is_unique and len(before) > 0
    real = pi.write_table

    def failing(con, name, df):
        if name == "promo_reconciliation":
            raise RuntimeError("injected failure")
        real(con, name, df.assign(discount_pct=0.0) if name == "promo_events" else df)

    monkeypatch.setattr(pi, "write_table", failing)
    with pytest.raises(RuntimeError, match="injected failure"):
        pi.step_signals(built, "regex")
    with connect(db, read_only=True) as con:
        pd.testing.assert_frame_equal(
            con.execute("SELECT * FROM promo_events ORDER BY record_id").df(), before
        )
        assert con.execute("SELECT COUNT(*) FROM promo_reconciliation").fetchone()[0] == n_rec
    runs = sorted(built.path("runs").glob("signals-*/manifest.json"))
    states = [json.loads(p.read_text())["status"] for p in runs]
    assert sorted(states) == ["completed", "failed"]


def test_promo_view_hides_records_generated_from_later_outcomes(built):
    """D16 residual: by default `v_promo` never serves a SYNTHETIC record whose source outcome lies after the as-of
    week; only an explicit opt-in (the demo cycle, A31) shows them; records without provenance are not served."""
    later = PROMO.assign(record_id="r2", start_idx=30, end_idx=30, source_outcome_week_idx=40)
    inside = PROMO.assign(source_outcome_week_idx=8)
    with connect(built.path("duckdb")) as con:
        as_of = con.execute("SELECT as_of_week_idx FROM view_settings").fetchall()[0][0]
        write_table(con, "promo_events", pd.concat([inside, later.assign(source_outcome_week_idx=as_of + 5)]))
        refresh_views(con, as_of_week_idx=as_of)
        assert con.execute("SELECT COUNT(*) FROM v_promo").fetchall()[0][0] == 1
        refresh_views(con, as_of_week_idx=as_of, synthetic_advance_info=True)
        assert con.execute("SELECT COUNT(*) FROM v_promo").fetchall()[0][0] == 2
        refresh_views(con)  # the stored setting is reused
        assert con.execute("SELECT COUNT(*) FROM v_promo").fetchall()[0][0] == 2
        refresh_views(con, synthetic_advance_info=False)
        assert con.execute("SELECT COUNT(*) FROM v_promo").fetchall()[0][0] == 1
        write_table(con, "promo_events", PROMO)  # no source_outcome_week_idx
        assert "v_promo" not in refresh_views(con)
