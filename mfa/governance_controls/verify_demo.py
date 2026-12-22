"""Live verification demo (`mfa verify-demo`): show the deterministic checks catching a wrong AI number.

No model is called. It runs one real read-only query on the governed views (the latest cycle's top exception), then
passes four claims through the same citation gate the Root-Cause Agent's findings go through (guardrail 4):
an honest claim, a simulated AI arithmetic error, a fabricated citation, and a claim with a number nobody computed.
Only the honest claim survives. Results go to `reports/verify_demo.json` and the screen.
"""

from __future__ import annotations

import json
from typing import Any

from mfa.config import Config
from mfa.governance_controls.citations import cited_result_numbers, verify_citation, verify_claim_text
from mfa.governance_controls.sql_guard import ReadOnlySql, view_columns
from mfa.planning_outputs.planning_store import open_store, require_current

DISTORTION = 1.2  # the simulated AI error: a number 20% off the true query result


def run(cfg: Config) -> list[dict[str, Any]]:
    with open_store(cfg, "A", read_only=True) as con:
        cyc = require_current(con)
        as_of = int(cyc["as_of_week_idx"])
        top = con.execute(
            "SELECT item_id, state_id FROM exceptions WHERE run_id = ? AND surfaced ORDER BY priority_rank LIMIT 1",
            [cyc["run_id"]],
        ).fetchone()
    if top is None:
        raise ValueError("no exceptions in the current cycle; run `make cycle` first")
    item, state = str(top[0]), str(top[1])
    pol = cfg.policy
    views = pol.sql.allowed_views
    sql = ReadOnlySql(
        cfg.path("duckdb"), view_columns(cfg.path("duckdb"), views), pol.sql.max_rows, pol.sql.timeout_s
    )
    q = sql.run(
        "SELECT SUM(units) AS units_recent FROM v_sales_weekly "
        f"WHERE item_id = '{item}' AND state_id = '{state}' "
        f"AND week_idx > {as_of - 8} AND week_idx <= {as_of}"
    )
    true_value = round(float(q.rows[0][0]), 2)
    shown = f"{true_value:,.0f}" if true_value.is_integer() else f"{true_value:,.2f}"
    tol = pol.citation.float_tolerance
    known = cited_result_numbers(sql, [q.query_id])
    claims = [
        ("Honest claim", true_value, q.query_id, f"{item} {state} sold {shown} units recently"),
        (
            "Simulated AI math error (+20%)",
            round(true_value * DISTORTION, 2),
            q.query_id,
            f"{item} {state} sold {true_value * DISTORTION:,.2f} units recently",
        ),
        (
            "Fabricated citation",
            true_value,
            "q_made_up_by_model",
            f"{item} {state} sold {shown} units",
        ),
        (
            "Number nobody computed in the text",
            true_value,
            q.query_id,
            f"{item} {state} sold {shown} units recently, up 37% on last year",
        ),
    ]
    out = []
    for name, value, qid, text in claims:
        cit = verify_citation(sql, value, qid, tol)
        uncited = verify_claim_text(text, [value, *known], [q.sql], tol) if cit.supported else []
        ok = cit.supported and not uncited
        reason = (
            cit.reason
            if not cit.supported
            else ("uncited number(s) " + ", ".join(uncited) if uncited else cit.reason)
        )
        out.append(
            {
                "claim": name,
                "text": text,
                "cited_value": value,
                "query_id": qid,
                "rerun_value": true_value,
                "verdict": "VERIFIED" if ok else "BLOCKED",
                "reason": reason,
            }
        )
    (cfg.path("reports") / "verify_demo.json").write_text(
        json.dumps({"run_id": cyc["run_id"], "query": q.sql, "checks": out}, indent=2)
    )
    return out
