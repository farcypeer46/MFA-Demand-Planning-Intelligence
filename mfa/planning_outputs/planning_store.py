"""Operational planning database (ADR-037): one DuckDB file per information track, separate from the sales data.

It holds the planning cycle's state: statistical forecast versions (S1), proposals (S2), the draft consensus (S3),
published plans (S4), exceptions and their incident history, approval groups, human decisions, investigations and the
hash-chained audit records. Table constraints are the contract at the database; `mfa/data_contracts/planning.py` checks
the same frames before they are written. Every state change runs in one transaction with its audit records, so either
everything is recorded or nothing is.
"""

from __future__ import annotations

import datetime as dt
import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from mfa.config import Config
from mfa.governance_controls.audit import GENESIS, chain_record, verify_records
from mfa.run import atomic_write_text

SCHEMA_VERSION = "planning-2"
UPGRADABLE = "planning-1"  # before exception reviews (ADR-039); upgraded in place, nothing is lost
TRACKS = ("A", "B")
PROPOSAL_STATUSES = (
    "auto_applied",
    "held",
    "awaiting_planner",
    "awaiting_manager",
    "approved",
    "edited",
    "rejected",
    "rolled_back",
    "lapsed",
)
EXCEPTION_COLUMNS_V2 = {
    "forecast_units_ranked": "DOUBLE",
    "ranking_exposure_usd": "DOUBLE",
    "range_weeks": "INTEGER",
    "above_range_share": "DOUBLE",
    "below_range_share": "DOUBLE",
}
REVIEW_STATUSES = (
    "pending_review",
    "reviewed_no_change",
    "information_requested",
    "adjustment_proposed",
    "escalated",
)
APPLIED = ("auto_applied", "approved", "edited")
AWAITING = ("awaiting_planner", "awaiting_manager")
# Permitted proposal transitions (registered states, handbook section 6). Anything else is refused.
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "awaiting_planner": ("approved", "edited", "rejected", "lapsed"),
    "awaiting_manager": ("approved", "edited", "rejected"),
    "auto_applied": ("rolled_back",),
    "approved": ("rolled_back",),
    "edited": ("rolled_back",),
    "lapsed": ("awaiting_planner",),
    "held": (),
    "rejected": (),
    "rolled_back": (),
}
_LOCK = threading.RLock()


class PlanningStateError(RuntimeError):
    """The planning database is missing, busy, from another track or in a state that does not allow the action."""


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"CHECK ({col} IN ({', '.join(repr(v) for v in values)}))"


DDL: dict[str, str] = {
    "store_meta": "key VARCHAR PRIMARY KEY, value VARCHAR NOT NULL",
    "cycles": f"""run_id VARCHAR PRIMARY KEY, cycle VARCHAR NOT NULL, track VARCHAR NOT NULL {_in("track", TRACKS)},
        as_of_week_idx INTEGER NOT NULL, revision INTEGER NOT NULL CHECK (revision >= 0),
        plan_state VARCHAR NOT NULL {_in("plan_state", ("DRAFT", "PUBLISHED"))}, is_current BOOLEAN NOT NULL,
        forecast_version VARCHAR NOT NULL, policy_version VARCHAR NOT NULL, input_version VARCHAR NOT NULL,
        context VARCHAR NOT NULL, created_utc VARCHAR NOT NULL""",
    "forecast_versions": """run_id VARCHAR NOT NULL, forecast_version VARCHAR NOT NULL, item_id VARCHAR NOT NULL,
        state_id VARCHAR NOT NULL, week_idx INTEGER NOT NULL, week_start VARCHAR NOT NULL, h INTEGER NOT NULL,
        fcst DOUBLE NOT NULL CHECK (fcst >= 0), p10 DOUBLE NOT NULL CHECK (p10 >= 0), p90 DOUBLE NOT NULL,
        reference_price DOUBLE CHECK (reference_price > 0), model VARCHAR NOT NULL, information_set VARCHAR NOT NULL,
        PRIMARY KEY (run_id, item_id, state_id, week_idx), CHECK (p90 >= p10)""",
    "incidents": f"""exception_id VARCHAR PRIMARY KEY, item_id VARCHAR NOT NULL, state_id VARCHAR NOT NULL,
        incident_no INTEGER NOT NULL, first_seen_week INTEGER NOT NULL, last_seen_week INTEGER NOT NULL,
        status VARCHAR NOT NULL {_in("status", ("open", "resolved"))}, times_reopened INTEGER NOT NULL,
        resolved_week INTEGER""",
    "exceptions": """run_id VARCHAR NOT NULL, exception_id VARCHAR NOT NULL, item_id VARCHAR NOT NULL,
        state_id VARCHAR NOT NULL, cat_id VARCHAR, abc VARCHAR, xyz VARCHAR, pattern VARCHAR, npi BOOLEAN,
        rule VARCHAR NOT NULL, cause VARCHAR, action VARCHAR, owner VARCHAR, incident_status VARCHAR NOT NULL,
        first_seen_week INTEGER NOT NULL, weeks_open INTEGER NOT NULL, priority_rank DOUBLE, surfaced BOOLEAN NOT NULL,
        reference_price DOUBLE, upside_exposure_usd DOUBLE, downside_exposure_usd DOUBLE, total_exposure_usd DOUBLE,
        recent_wape DOUBLE, recent_bias DOUBLE, tracking_signal DOUBLE, recent_volume DOUBLE, recent_mean_8w DOUBLE,
        robust_level_13w DOUBLE, stockout_days_8w DOUBLE, last_actual DOUBLE, last_forecast DOUBLE,
        earlier_human_changes INTEGER NOT NULL, investigation_id VARCHAR, investigation_status VARCHAR,
        forecast_units_ranked DOUBLE, ranking_exposure_usd DOUBLE, range_weeks INTEGER, above_range_share DOUBLE,
        below_range_share DOUBLE, PRIMARY KEY (run_id, exception_id)""",
    "approval_groups": """run_id VARCHAR NOT NULL, group_id VARCHAR NOT NULL, basis VARCHAR NOT NULL,
        title VARCHAR NOT NULL, business_reason VARCHAR NOT NULL, evidence VARCHAR, PRIMARY KEY (run_id, group_id)""",
    "proposals": f"""run_id VARCHAR NOT NULL, change_id VARCHAR NOT NULL, group_id VARCHAR NOT NULL,
        exception_id VARCHAR, item_id VARCHAR NOT NULL, state_id VARCHAR NOT NULL, week_idx INTEGER NOT NULL,
        source VARCHAR NOT NULL {_in("source", ("calendar", "signal", "rule", "planner"))}, cause VARCHAR,
        why_change VARCHAR NOT NULL, evidence VARCHAR, before DOUBLE NOT NULL CHECK (before >= 0),
        proposed DOUBLE NOT NULL CHECK (proposed >= 0), approved_value DOUBLE CHECK (approved_value >= 0),
        reference_price DOUBLE, change_usd DOUBLE, change_pct DOUBLE, tier INTEGER,
        route VARCHAR NOT NULL {_in("route", ("held", "auto_draft", "planner", "manager"))},
        policy_reasons VARCHAR NOT NULL, conflict BOOLEAN NOT NULL,
        status VARCHAR NOT NULL {_in("status", PROPOSAL_STATUSES)}, policy_version VARCHAR NOT NULL,
        forecast_version VARCHAR NOT NULL, created_utc VARCHAR NOT NULL, audit_id VARCHAR NOT NULL,
        PRIMARY KEY (run_id, change_id)""",
    "consensus": """run_id VARCHAR NOT NULL, item_id VARCHAR NOT NULL, state_id VARCHAR NOT NULL,
        week_idx INTEGER NOT NULL, statistical DOUBLE NOT NULL, draft DOUBLE NOT NULL CHECK (draft >= 0),
        human_approved DOUBLE NOT NULL CHECK (human_approved >= 0), last_change_id VARCHAR,
        last_change_source VARCHAR NOT NULL, last_audit_id VARCHAR, PRIMARY KEY (run_id, item_id, state_id, week_idx)""",
    "decisions": f"""decision_id VARCHAR PRIMARY KEY, run_id VARCHAR NOT NULL, cycle VARCHAR NOT NULL,
        change_id VARCHAR NOT NULL, group_id VARCHAR NOT NULL, exception_id VARCHAR, item_id VARCHAR NOT NULL,
        state_id VARCHAR NOT NULL, week_idx INTEGER NOT NULL,
        decision VARCHAR NOT NULL {_in("decision", ("Approve", "Edit", "Reject", "Rollback"))},
        before DOUBLE NOT NULL, proposed DOUBLE NOT NULL, after DOUBLE NOT NULL, previous_status VARCHAR NOT NULL,
        new_status VARCHAR NOT NULL, tier INTEGER, approver VARCHAR NOT NULL, approver_role VARCHAR NOT NULL,
        approver_basis VARCHAR NOT NULL, os_user VARCHAR, reason_code VARCHAR, explanation VARCHAR, cause VARCHAR,
        policy_version VARCHAR NOT NULL, forecast_version VARCHAR NOT NULL, input_version VARCHAR NOT NULL,
        submission_id VARCHAR, decided_utc VARCHAR NOT NULL, audit_id VARCHAR NOT NULL""",
    "submissions": """submission_id VARCHAR PRIMARY KEY, run_id VARCHAR NOT NULL, revision INTEGER NOT NULL,
        file_name VARCHAR NOT NULL, file_sha256 VARCHAR NOT NULL UNIQUE, decisions INTEGER NOT NULL,
        new_adjustments INTEGER NOT NULL, imported_utc VARCHAR NOT NULL, reviews INTEGER""",
    "publications": f"""plan_version VARCHAR PRIMARY KEY, run_id VARCHAR NOT NULL, revision INTEGER NOT NULL,
        approver VARCHAR NOT NULL, approver_role VARCHAR NOT NULL, approver_basis VARCHAR NOT NULL, os_user VARCHAR,
        released_utc VARCHAR NOT NULL, plan_sha256 VARCHAR NOT NULL, planner_items_not_decided INTEGER NOT NULL,
        status VARCHAR NOT NULL {_in("status", ("PUBLISHED", "REOPENED", "SUPERSEDED"))}, note VARCHAR,
        audit_id VARCHAR NOT NULL, open_work_acknowledged BOOLEAN, summary VARCHAR""",
    "published_plan": """plan_version VARCHAR NOT NULL, item_id VARCHAR NOT NULL, state_id VARCHAR NOT NULL,
        week_idx INTEGER NOT NULL, week_start VARCHAR NOT NULL, statistical DOUBLE NOT NULL,
        published DOUBLE NOT NULL CHECK (published >= 0), PRIMARY KEY (plan_version, item_id, state_id, week_idx)""",
    "budget_cells": f"""run_id VARCHAR NOT NULL, item_id VARCHAR NOT NULL, state_id VARCHAR NOT NULL,
        cat_id VARCHAR NOT NULL, week_idx INTEGER NOT NULL, basis VARCHAR NOT NULL {_in("basis", ("actual", "forecast"))},
        plan_week_idx INTEGER, actual_units DOUBLE, budget_units DOUBLE, price DOUBLE, cause VARCHAR NOT NULL,
        PRIMARY KEY (run_id, item_id, state_id, week_idx)""",
    "accuracy_components": """run_id VARCHAR NOT NULL, dept_id VARCHAR NOT NULL, state_id VARCHAR NOT NULL,
        target_week_idx INTEGER NOT NULL, origin_week_idx INTEGER NOT NULL, horizon INTEGER NOT NULL,
        model VARCHAR NOT NULL, cells INTEGER NOT NULL CHECK (cells > 0), actual DOUBLE NOT NULL,
        absolute_error DOUBLE NOT NULL CHECK (absolute_error >= 0), signed_error DOUBLE NOT NULL,
        PRIMARY KEY (run_id, dept_id, state_id, target_week_idx, origin_week_idx, horizon, model)""",
    "observed_sales": """run_id VARCHAR NOT NULL, dept_id VARCHAR NOT NULL, state_id VARCHAR NOT NULL,
        week_idx INTEGER NOT NULL, units DOUBLE NOT NULL, PRIMARY KEY (run_id, dept_id, state_id, week_idx)""",
    "investigations": """run_id VARCHAR NOT NULL, investigation_id VARCHAR NOT NULL, exception_id VARCHAR NOT NULL,
        dataset VARCHAR NOT NULL CHECK (dataset = 'M5'), verification_status VARCHAR NOT NULL,
        source_type VARCHAR NOT NULL, record VARCHAR NOT NULL, PRIMARY KEY (run_id, investigation_id)""",
    "exception_reviews": f"""seq INTEGER PRIMARY KEY, run_id VARCHAR NOT NULL, cycle VARCHAR NOT NULL,
        exception_id VARCHAR NOT NULL, disposition VARCHAR NOT NULL {_in("disposition", REVIEW_STATUSES)},
        previous_status VARCHAR NOT NULL, reason VARCHAR NOT NULL, reviewer VARCHAR NOT NULL,
        reviewer_role VARCHAR NOT NULL, reviewer_basis VARCHAR NOT NULL, os_user VARCHAR, submission_id VARCHAR,
        revision INTEGER NOT NULL, linked_change_ids VARCHAR, recorded_utc VARCHAR NOT NULL, audit_id VARCHAR NOT NULL""",
    "audit_log": """seq INTEGER PRIMARY KEY, audit_id VARCHAR NOT NULL UNIQUE, run_id VARCHAR, event VARCHAR NOT NULL,
        record VARCHAR NOT NULL""",
}


def now_utc() -> str:
    return dt.datetime.now(dt.UTC).isoformat()


def store_path(cfg: Config, track: str) -> Path:
    """Track B lives in its own file whose name says SYNTHETIC; the two tracks never share a table."""
    p = cfg.path("planning_duckdb")
    return p if track == "A" else p.with_name(f"{p.stem}_trackB_SYNTHETIC{p.suffix}")


@contextmanager
def open_store(
    cfg: Config, track: str = "A", *, read_only: bool = False, create: bool = False
) -> Iterator[duckdb.DuckDBPyConnection]:
    """Open one track's planning database (serialized inside this process; DuckDB locks out other processes)."""
    if track not in TRACKS:
        raise ValueError("track must be 'A' or 'B'")
    path = store_path(cfg, track)
    if not path.exists() and not create:
        raise PlanningStateError("No planning cycle exists yet for this track. Run `mfa cycle` first.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        try:
            con = duckdb.connect(str(path), read_only=read_only)
        except duckdb.Error as e:
            raise PlanningStateError(
                "The planning database cannot be opened. Another import or cycle may be running, or the file is "
                f"damaged. Close other MFA windows and try again. ({type(e).__name__})"
            ) from e
        try:
            _check_identity(con, track, create and not read_only, read_only)
            yield con
        finally:
            con.close()


def _upgrade(con: duckdb.DuckDBPyConnection) -> None:
    """planning-1 -> planning-2: adds the review table and empty columns; every stored row stays as it is."""
    with transaction(con):
        con.execute(f"CREATE TABLE exception_reviews ({DDL['exception_reviews']})")
        con.execute("ALTER TABLE submissions ADD COLUMN reviews INTEGER")
        con.execute("ALTER TABLE publications ADD COLUMN open_work_acknowledged BOOLEAN")
        con.execute("ALTER TABLE publications ADD COLUMN summary VARCHAR")
        for name, kind in EXCEPTION_COLUMNS_V2.items():
            con.execute(f"ALTER TABLE exceptions ADD COLUMN {name} {kind}")
        con.execute("UPDATE store_meta SET value = ? WHERE key = 'schema_version'", [SCHEMA_VERSION])
        append_audit(con, None, "schema_upgraded", {"from": UPGRADABLE, "to": SCHEMA_VERSION})


def _check_identity(
    con: duckdb.DuckDBPyConnection, track: str, create: bool, read_only: bool = False
) -> None:
    have = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
    if not have and create:
        con.execute("BEGIN")
        for name, cols in DDL.items():
            con.execute(f"CREATE TABLE {name} ({cols})")
        con.execute(
            "INSERT INTO store_meta VALUES ('schema_version', ?), ('track', ?)", [SCHEMA_VERSION, track]
        )
        con.execute("COMMIT")
        have = set(DDL)
    if "store_meta" not in have:
        raise PlanningStateError("the planning database lacks its identity table")
    meta: dict[str, str] = dict(con.execute("SELECT key, value FROM store_meta").fetchall())
    if meta.get("track") != track:
        raise PlanningStateError(f"this planning database belongs to Track {meta.get('track')}, not {track}")
    if meta.get("schema_version") == UPGRADABLE:
        if read_only:
            raise PlanningStateError(
                "The planning database is from an earlier version. Run `mfa recover` once."
            )
        _upgrade(con)
        meta["schema_version"] = SCHEMA_VERSION
        have.add("exception_reviews")
    if meta.get("schema_version") != SCHEMA_VERSION:
        raise PlanningStateError(
            f"planning database schema {meta.get('schema_version')} is not {SCHEMA_VERSION}"
        )
    if missing := set(DDL) - have:
        raise PlanningStateError(f"the planning database lacks tables {sorted(missing)[:3]}")


@contextmanager
def transaction(con: duckdb.DuckDBPyConnection) -> Iterator[None]:
    """All or nothing: any error undoes every table change and audit record made inside."""
    con.execute("BEGIN TRANSACTION")
    try:
        yield
    except BaseException:
        con.execute("ROLLBACK")
        raise
    con.execute("COMMIT")


def insert_frame(con: duckdb.DuckDBPyConnection, table: str, df: pd.DataFrame) -> None:
    """Insert by column name; unknown or missing required columns fail loudly."""
    if df.empty:
        return
    unknown = set(df.columns) - {r[0] for r in con.execute(f"DESCRIBE {table}").fetchall()}
    if unknown:
        raise PlanningStateError(f"{table}: unknown columns {sorted(unknown)}")
    con.register("_ins", df)
    cols = ", ".join(df.columns)
    con.execute(f"INSERT INTO {table} ({cols}) SELECT {cols} FROM _ins")
    con.unregister("_ins")


def frame(con: duckdb.DuckDBPyConnection, sql: str, params: list[Any] | None = None) -> pd.DataFrame:
    return con.execute(sql, params or []).df()


def current_cycle(con: duckdb.DuckDBPyConnection) -> dict[str, Any] | None:
    """The one current cycle of this track (None before the first cycle)."""
    d = frame(con, "SELECT * FROM cycles WHERE is_current")
    if d.empty:
        return None
    if len(d) > 1:
        raise PlanningStateError("more than one current cycle: run `mfa check-state`")
    rec: dict[str, Any] = {str(k): v for k, v in d.iloc[0].to_dict().items()}
    rec["context"] = json.loads(rec["context"])
    return rec


def require_current(con: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    c = current_cycle(con)
    if c is None:
        raise PlanningStateError("No planning cycle exists yet for this track. Run `mfa cycle` first.")
    return c


# --------------------------------------------------------------------------------------------------- audit chain
def append_audit(
    con: duckdb.DuckDBPyConnection, run_id: str | None, event: str, payload: dict[str, Any]
) -> str:
    """Append one chained record inside the caller's transaction and return its audit id."""
    last = con.execute("SELECT seq, record FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
    seq, prev = (0, GENESIS) if last is None else (int(last[0]) + 1, str(json.loads(last[1])["hash"]))
    rec = chain_record(prev, event, {"run_id": run_id, **payload})
    con.execute(
        "INSERT INTO audit_log VALUES (?, ?, ?, ?, ?)",
        [seq, rec["audit_id"], run_id, event, json.dumps(rec)],
    )
    return str(rec["audit_id"])


def append_audit_many(
    con: duckdb.DuckDBPyConnection, run_id: str, event: str, payloads: list[dict[str, Any]]
) -> list[str]:
    """Same as `append_audit` for a batch (one read of the last record, one insert)."""
    if not payloads:
        return []
    last = con.execute("SELECT seq, record FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
    seq, prev = (-1, GENESIS) if last is None else (int(last[0]), str(json.loads(last[1])["hash"]))
    out = []
    for i, p in enumerate(payloads, start=1):
        rec = chain_record(prev, event, {"run_id": run_id, **p, "n": i})
        prev = rec["hash"]
        out.append((seq + i, rec["audit_id"], run_id, event, json.dumps(rec)))
    insert_frame(
        con, "audit_log", pd.DataFrame(out, columns=["seq", "audit_id", "run_id", "event", "record"])
    )
    return [str(r[1]) for r in out]


def audit_records(con: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    return [json.loads(r[0]) for r in con.execute("SELECT record FROM audit_log ORDER BY seq").fetchall()]


def verify_audit(con: duckdb.DuckDBPyConnection) -> tuple[bool, str]:
    return verify_records(audit_records(con))


def audit_mirror_path(cfg: Config, track: str) -> Path:
    suffix = "TrackA" if track == "A" else "TrackB_SYNTHETIC"
    return cfg.path("runs") / "planning_audit" / f"MFA_Planning_Audit_Trail_{suffix}.jsonl"


def write_audit_mirror(cfg: Config, track: str, con: duckdb.DuckDBPyConnection) -> Path:
    """Readable JSONL copy of the committed chain (the database is the record; the copy can always be rebuilt)."""
    path = audit_mirror_path(cfg, track)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [r[0] for r in con.execute("SELECT record FROM audit_log ORDER BY seq").fetchall()]
    atomic_write_text(path, "\n".join(lines) + ("\n" if lines else ""))
    return path
