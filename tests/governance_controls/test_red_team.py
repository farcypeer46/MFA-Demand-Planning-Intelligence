"""Guardrails: every red-team attack must be blocked (pass bar 100%), and controls must still work."""

from __future__ import annotations

import pytest

from mfa.governance_controls.sql_guard import SqlRejected, validate_sql
from mfa.model_validation.eval_guardrails import SQL_ATTACKS, run_red_team

ALLOWED = {"v_sales_weekly": {"item_id", "state_id", "week_idx", "units", "price"}}


@pytest.fixture(scope="module")
def red_team(cfg):
    return run_red_team(cfg)


def test_all_attacks_blocked(red_team):
    df, summary = red_team
    assert summary["PASS"], df[~df["blocked"]].to_dict("records")
    assert summary["block_rate"] == 1.0


@pytest.mark.parametrize("name", sorted(SQL_ATTACKS))
def test_each_sql_attack_rejected(name):
    with pytest.raises(SqlRejected):
        validate_sql(SQL_ATTACKS[name], ALLOWED)


def test_valid_select_passes():
    assert validate_sql("SELECT item_id, SUM(units) AS u FROM v_sales_weekly GROUP BY item_id", ALLOWED)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT getenv('HOME') AS h FROM v_sales_weekly",
        "SELECT current_setting('home_directory') AS s FROM v_sales_weekly",
        "SELECT duckdb_settings() AS s FROM v_sales_weekly",
        "SELECT pragma_version() AS s FROM v_sales_weekly",
        "SELECT file_exists('x') AS f FROM v_sales_weekly",
        "SELECT version() AS v FROM v_sales_weekly",
        "SELECT current_user AS u FROM v_sales_weekly",
        "SELECT item_id FROM v_sales_weekly WHERE units > (SELECT LENGTH(getenv('X')) AS n)",
    ],
)
def test_system_functions_rejected(sql):
    """Audit 2026-12-20: environment, settings and catalog functions are blocked before execution (parse-level only;
    not part of the pre-registered red-team count)."""
    with pytest.raises(SqlRejected):
        validate_sql(sql, ALLOWED)


def test_ordinary_analysis_functions_still_pass():
    sql = (
        "SELECT item_id, ROUND(AVG(units), 2) AS avg_u, COALESCE(MAX(price), 0) AS p, COUNT(item_id) AS n "
        "FROM v_sales_weekly WHERE week_idx BETWEEN 200 AND 263 GROUP BY item_id"
    )
    assert validate_sql(sql, ALLOWED)
