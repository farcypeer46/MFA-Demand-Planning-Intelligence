"""One planning cycle (`mfa cycle`), deterministic and all-or-nothing (P4-01/02, ADR-037).

Order: verify the forecasting evidence -> statistical forecast (S1) -> promotion proposals (Track B scenario only) ->
exceptions ranked by exposure against the draft -> rule proposals -> investigations -> integrity checks -> workbook,
one-page summary, planning export and Power BI data -> commit. The files are written to a new folder and the database
commits last, so a failed run leaves the previous cycle exactly as it was.

Track A (default) is the origin-safe plan and the only one that can be published. Track B is a separately stored
scenario built on SYNTHETIC advance promotion information. The cycle never trains a model and never calls one.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from mfa import artifacts, console
from mfa.config import Config
from mfa.data_contracts.ids import dept_of
from mfa.data_contracts.planning import EXCEPTIONS, FORECAST_VERSIONS, check
from mfa.demand_forecasting.tracks import PRIMARY_INFORMATION_SET, SYNTHETIC_ADVANCE_LABEL
from mfa.feature_engineering.build import ref_price
from mfa.frames import rows
from mfa.governance_controls.policy import ProposedChange
from mfa.log import get_logger
from mfa.planning_outputs import analytics as an
from mfa.planning_outputs import investigations as inv
from mfa.planning_outputs.actions import ACTIONS, proposed_forecast
from mfa.planning_outputs.consistency import exception_conflicts
from mfa.planning_outputs.evidence_run import TRACK_MODEL, VerifiedForecast, load_verified_forecast
from mfa.planning_outputs.feasibility import DataFacts, rule_checks
from mfa.planning_outputs.finance import directional_exposure
from mfa.planning_outputs.plan_state import (
    ActionRefused,
    ProposalMeta,
    bump_revision,
    forecast_version,
    integrity_problems,
    register_proposals,
)
from mfa.planning_outputs.planning_store import (
    PlanningStateError,
    append_audit,
    current_cycle,
    frame,
    insert_frame,
    now_utc,
    open_store,
    require_current,
    transaction,
    write_audit_mirror,
)
from mfa.run import RunContext, atomic_write_json

log = get_logger(__name__)

RUN_KIND = {"A": "cycle", "B": "cycle-trackB-SYNTHETIC"}
CAUSE_OWNER = {
    "data_error": "Data management",
    "stockout_censoring": "Supply / replenishment",
    "promo_missing_or_misforecast": "Commercial / promotions",
    "price_change": "Commercial / promotions",
    "event_holiday": "Demand planning",
    "level_shift": "Demand planning",
    "noise_no_action": "Demand planning",
}
CHANGE_EPS = 1e-6
LIMIT_EPS = 0.002  # rounding of quantities to 0.01 units moves the displayed factor slightly
SALES_HISTORY_WEEKS = 104  # observed weekly sales kept with a cycle for reporting


def credentials_available(root: Path) -> bool:
    """True if an Anthropic credential is configured (env var, .env file, or `ant auth login` profile)."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return True
    env = root / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if line.startswith("ANTHROPIC_API_KEY=") and line.split("=", 1)[1].strip():
                os.environ["ANTHROPIC_API_KEY"] = line.split("=", 1)[1].strip()
                return True
    return (Path.home() / ".config" / "anthropic").exists()


def agents_active(cfg: Config, mode: str) -> bool:
    """Kill switch (guardrail 7): policy `agents_enabled: false` turns every AI-derived proposal off."""
    if not cfg.policy.agents_enabled or mode == "off":
        return False
    return mode == "replay" or credentials_available(cfg.root)


# ------------------------------------------------------------------------------------------ one path for state changes
@dataclass
class StateChange:
    """Result of one committed change of the planning state."""

    run_id: str
    revision: int
    folder: Path
    result: Any
    outputs_current: bool = True


def pointer_path(cfg: Config, track: str) -> Path:
    name = "TrackA" if track == "A" else "TrackB_SYNTHETIC"
    return cfg.path("runs") / "planning_current" / f"{name}.json"


def revision_folder(cfg: Config, run_id: str, revision: int) -> Path:
    return cfg.path("runs") / run_id / f"rev_{revision:03d}"


def _point_to(cfg: Config, track: str, con: duckdb.DuckDBPyConnection, folder: Path) -> None:
    """After the commit: refresh the readable audit copy and the pointer to the current files (both rebuildable)."""
    cyc = require_current(con)
    write_audit_mirror(cfg, track, con)
    p = pointer_path(cfg, track)
    p.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(
        p,
        {
            "track": track,
            "run_id": cyc["run_id"],
            "revision": int(cyc["revision"]),
            "plan_state": cyc["plan_state"],
            "folder": folder.relative_to(cfg.root).as_posix(),
            "files": sorted(f.relative_to(folder).as_posix() for f in folder.rglob("*") if f.is_file()),
            "updated_utc": now_utc(),
        },
    )


def render_revision(
    con: duckdb.DuckDBPyConnection, cfg: Config, cyc: dict[str, Any], *, rebuild: bool = False
) -> Path:
    """Write every output of the current revision to a new folder, complete or not at all."""
    from mfa.planning_outputs.render import render_all

    final = revision_folder(cfg, cyc["run_id"], int(cyc["revision"]))
    partial = final.with_name(final.name + ".partial")
    if final.exists():
        # the database is the record: a folder of this revision can only come from an uncommitted, interrupted change
        # (or an explicit rebuild), so it is set aside, never mixed with or deleted
        final.rename(final.with_name(f"{final.name}.superseded-{now_utc()[:19].replace(':', '')}"))
        if not rebuild:
            log.warning("uncommitted_output_folder_set_aside", folder=final.name)
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir(parents=True)
    render_all(con, cfg, cyc, partial)
    partial.rename(final)
    return final


def change_state(
    cfg: Config,
    track: str,
    mutate: Callable[[duckdb.DuckDBPyConnection], Any],
    *,
    create: bool = False,
    new_cycle: bool = False,
) -> StateChange:
    """The only way planning state changes: mutate, check every invariant, write the new files, then commit. Any error
    before the commit undoes everything."""
    with open_store(cfg, track, create=create) as con:
        folder: Path | None = None
        try:
            with transaction(con):
                result = mutate(con)
                cyc = require_current(con)
                if not new_cycle:
                    bump_revision(con, cyc["run_id"])
                    cyc = require_current(con)
                refresh_exposures(con, cyc["run_id"], cfg.settings.cycle.exposure_weeks)
                if problems := integrity_problems(con, cyc, cfg.policy):
                    raise PlanningStateError(
                        "integrity check failed, nothing was changed: " + "; ".join(problems)
                    )
                folder = render_revision(con, cfg, cyc)
        except BaseException:
            if folder is not None and folder.exists():  # files were ready but the commit failed: not current
                folder.rename(
                    folder.with_name(f"{folder.name}.not-committed-{now_utc()[:19].replace(':', '')}")
                )
            raise
        ok = True
        try:
            _point_to(cfg, track, con, folder)
        except OSError as e:
            ok = False  # the decision IS recorded; only the pointer or the readable audit copy is behind
            log.error("outputs_pointer_not_updated", error=str(e), hint="run `mfa recover`")
        return StateChange(cyc["run_id"], int(cyc["revision"]), folder, result, ok)


def recover(cfg: Config, track: str = "A") -> Path:
    """Rebuild the current files, the audit copy and the pointer from the database (after an interruption or a deleted
    file). Changes no planning state."""
    with open_store(cfg, track) as con:
        cyc = require_current(con)
        if problems := integrity_problems(con, cyc, cfg.policy):
            raise PlanningStateError("the planning database needs attention first: " + "; ".join(problems))
        folder = render_revision(con, cfg, cyc, rebuild=True)
        _point_to(cfg, track, con, folder)
    return folder


def refresh_exposures(con: duckdb.DuckDBPyConnection, run_id: str, weeks: int) -> None:
    """Exposure of every exception against the draft as it stands now. Queue order and membership stay fixed within a
    cycle, so a decision never reshuffles the planner's list."""
    con.execute(
        """UPDATE exceptions SET upside_exposure_usd = x.up, downside_exposure_usd = x.down,
               total_exposure_usd = x.up + x.down
           FROM (SELECT f.item_id, f.state_id,
                        sum(greatest(f.p90 - c.draft, 0) * f.reference_price) up,
                        sum(greatest(c.draft - f.p10, 0) * f.reference_price) down
                 FROM forecast_versions f JOIN consensus c USING (run_id, item_id, state_id, week_idx)
                 WHERE f.run_id = ? AND f.h <= ? AND f.reference_price IS NOT NULL GROUP BY 1, 2) x
           WHERE exceptions.run_id = ? AND exceptions.item_id = x.item_id AND exceptions.state_id = x.state_id""",
        [run_id, weeks, run_id],
    )


# ------------------------------------------------------------------------------------------------------ building blocks
def forecast_frame(vf: VerifiedForecast, cfg: Config, model: str = "champion") -> pd.DataFrame:
    """S1: the verified statistical forecast at planning precision, one row per item x region x week."""
    res, o, H, n = vf.res, vf.origin_index, vf.res.H, vf.arr.n
    q, p = cfg.settings.cycle.quantity_decimals, cfg.settings.cycle.price_decimals
    price = ref_price(vf.arr, vf.T)
    price = np.where(np.isfinite(price) & (price > 0), price, np.nan).round(p)
    wk = np.arange(vf.T + 2, vf.T + 2 + H)
    df = pd.DataFrame(
        {
            "item_id": np.repeat(vf.arr.keys["item_id"].to_numpy(), H),
            "state_id": np.repeat(vf.arr.keys["state_id"].to_numpy(), H),
            "week_idx": np.tile(wk, n),
            "h": np.tile(np.arange(1, H + 1), n),
            "fcst": res.forecasts[model][:, o, :].astype(float).round(q).ravel(),
            "p10": res.p10[model][:, o, :].astype(float).round(q).ravel(),
            "p90": res.p90[model][:, o, :].astype(float).round(q).ravel(),
            "reference_price": np.repeat(price, H),
            "model": model,
            "information_set": PRIMARY_INFORMATION_SET,
        }
    )
    df["week_start"] = df["week_idx"].map(vf.week_start)
    return check(FORECAST_VERSIONS, df, "statistical forecast")


def change_id(item: str, state: str, week: int, n: int = 1) -> str:
    return f"CHG-{item}-{state}-W{week}" + (f"-{n}" if n > 1 else "")


def promotion_proposals(
    vf: VerifiedForecast, cfg: Config, fv: pd.DataFrame
) -> tuple[list[ProposedChange], dict[str, ProposalMeta]]:
    """Track B only: the SYNTHETIC calendar and email records change promotion weeks; each change names its record and
    all changes of one record form one approval group."""
    from mfa.promo_reconciliation import governing_records

    if vf.signals is None:
        return [], {}
    res, o, T, H = vf.res, vf.origin_index, vf.T, vf.res.H
    q = cfg.settings.cycle.quantity_decimals
    stat = fv["fcst"].to_numpy().reshape(vf.arr.n, H)
    sig = res.forecasts[TRACK_MODEL["B"]][:, o, :].astype(float).round(q)
    price = fv["reference_price"].to_numpy().reshape(vf.arr.n, H)[:, 0]
    lo, hi = cfg.settings.forecast.signal_lift.clip
    gov = governing_records(vf.signals, T, list(range(T + 2, T + 2 + H)))
    out: list[ProposedChange] = []
    meta: dict[str, ProposalMeta] = {}
    items, states = vf.arr.keys["item_id"].tolist(), vf.arr.keys["state_id"].tolist()
    for i, j in zip(*np.nonzero(np.abs(sig - stat) > CHANGE_EPS), strict=True):
        item, state, wk = str(items[i]), str(states[i]), int(T + 2 + j)
        rec = gov.get((item, state, wk))
        if rec is None:
            raise PlanningStateError(f"promotion change without its record: {item} {state} week {wk}")
        calendar = rec.source == "retailer_feed"
        if not calendar and not cfg.policy.agents_enabled:
            continue  # kill switch: nothing derived from an email reading is proposed
        cid = change_id(item, state, wk)
        ref = str(rec.source_id)
        disc = "discount not stated" if pd.isna(rec.discount_pct) else f"{float(rec.discount_pct):.0f}% off"
        span = f"{vf.week_start[int(rec.start_idx)]} to week of {vf.week_start[int(rec.end_idx)]}"
        where = "Retailer promotion calendar" if calendar else "Account-team email"
        out.append(
            ProposedChange(
                cid,
                item,
                state,
                wk,
                T + 1,
                float(stat[i, j]),
                float(sig[i, j]),
                float(price[i]),
                "calendar" if calendar else "signal",
                conflicting_signal=bool(rec.conflict),
            )
        )
        factor = sig[i, j] / stat[i, j] if stat[i, j] > 0 else float("nan")
        at_limit = min(abs(factor - lo), abs(factor - hi)) < LIMIT_EPS
        meta[cid] = ProposalMeta(
            group_key=f"{rec.source}|{ref}",
            group_basis="promotion record",
            group_title=f"{where} {ref}",
            business_reason="Promotion planned for these weeks"
            + ("; the email and the calendar disagree" if rec.conflict else ""),
            why_change=(
                f"{where} lists a promotion ({disc}, {span}). The scenario method multiplies these weeks by "
                f"{factor:.2f}, a factor estimated from past promotion weeks and limited to {lo:.2f}-{hi:.2f}"
                + (
                    " (here it is at that limit, so the estimate itself was further from 1)."
                    if at_limit
                    else "."
                )
            ),
            evidence=f"SYNTHETIC record {ref}, known from week {int(rec.known_from_idx)}",
            cause="promo_missing_or_misforecast",
        )
    return out, meta


def rule_proposals(
    vf: VerifiedForecast, exc: pd.DataFrame, fv: pd.DataFrame, taken: set[tuple[str, str]], decimals: int
) -> tuple[list[ProposedChange], dict[str, ProposalMeta]]:
    """Numeric proposals of the cause rule table for surfaced exceptions. Only a suspected data error changes a number
    (ADR-009); every other cause is a review, not a change."""
    out: list[ProposedChange] = []
    meta: dict[str, ProposalMeta] = {}
    by = {k: g for k, g in fv.groupby(["item_id", "state_id"], sort=False)}
    for r in rows(exc[exc["surfaced"]]):
        if (r.item_id, r.state_id) in taken:
            continue  # a dated promotion proposal already covers this series: one proposal per cell
        g = by[(r.item_id, r.state_id)]
        cur = g["fcst"].to_numpy(dtype=float)
        new = proposed_forecast(r.cause, cur, cur, float(r.recent_mean_8w), float(r.robust_level_13w)).round(
            decimals
        )
        for j in np.nonzero(np.abs(new - cur) > CHANGE_EPS)[0]:
            wk = int(g["week_idx"].iloc[j])
            cid = change_id(r.item_id, r.state_id, wk)
            out.append(
                ProposedChange(
                    cid,
                    r.item_id,
                    r.state_id,
                    wk,
                    vf.T + 1,
                    float(cur[j]),
                    float(new[j]),
                    float(r.reference_price),
                    "rule",
                )
            )
            meta[cid] = ProposalMeta(
                group_key=f"exception|{r.exception_id}",
                group_basis="exception",
                group_title=f"{r.item_id} in {r.state_id}",
                business_reason="One recent week looks like a data error",
                why_change=(
                    "One of the last 8 weeks is far outside this item's usual range. The proposal uses the typical "
                    f"weekly level of the last 13 weeks ({float(r.robust_level_13w):,.1f} units)."
                ),
                evidence=f"Exception {r.exception_id}",
                cause=r.cause,
                exception_id=r.exception_id,
            )
    return out, meta


def update_incidents(
    con: duckdb.DuckDBPyConnection, flagged: pd.DataFrame, as_of: int, gap_weeks: int
) -> pd.DataFrame:
    """Stable exception identity (P4-17). An incident is one item x region problem over time:
    flagged while open -> same id, continuing; flagged within `gap_weeks` of last being seen -> same id, reopened;
    flagged later than that -> a new incident number; not flagged any more -> resolved."""
    old = frame(con, "SELECT * FROM incidents")
    if not old.empty and int(old["last_seen_week"].max()) > as_of:
        raise ActionRefused(
            "a later cycle already exists for this track; incident history cannot run backwards"
        )
    old_rows: list[dict[str, Any]] = [
        {str(k): v for k, v in r.items()} for r in old.sort_values("incident_no").to_dict("records")
    ]
    last = {(r["item_id"], r["state_id"]): r for r in old_rows}  # the highest incident number wins
    out: list[dict[str, Any]] = []
    new_rows: list[dict[str, Any]] = []
    for item, state in zip(flagged["item_id"], flagged["state_id"], strict=True):
        p = last.get((item, state))
        if p is not None and as_of - int(p["last_seen_week"]) <= gap_weeks:
            reopened = p["status"] == "resolved"
            label = "reopened" if reopened else "new" if int(p["first_seen_week"]) == as_of else "continuing"
            rec: dict[str, Any] = {
                **p,
                "last_seen_week": as_of,
                "status": "open",
                "times_reopened": int(p["times_reopened"]) + int(reopened),
                "resolved_week": None,
            }
        else:
            k = 1 if p is None else int(p["incident_no"]) + 1
            label = "new"
            rec = {
                "exception_id": f"EXC-{item}-{state}-{k:02d}",
                "item_id": item,
                "state_id": state,
                "incident_no": k,
                "first_seen_week": as_of,
                "last_seen_week": as_of,
                "status": "open",
                "times_reopened": 0,
                "resolved_week": None,
            }
        new_rows.append(rec)
        out.append(
            {
                "exception_id": rec["exception_id"],
                "incident_status": label,
                "first_seen_week": int(rec["first_seen_week"]),
                "weeks_open": as_of - int(rec["first_seen_week"]),
            }
        )
    seen = {r["exception_id"] for r in new_rows}
    keep = [r for r in old_rows if r["exception_id"] not in seen]
    for r in keep:
        if r["status"] == "open":
            r["status"], r["resolved_week"] = "resolved", as_of
    con.execute("DELETE FROM incidents")
    all_rows = pd.DataFrame(new_rows + keep)
    if not all_rows.empty:
        all_rows["resolved_week"] = all_rows["resolved_week"].astype("Int64")
    insert_frame(con, "incidents", all_rows)
    return pd.DataFrame(
        out, columns=["exception_id", "incident_status", "first_seen_week", "weeks_open"], index=flagged.index
    )


def explained(exc: pd.DataFrame) -> list[dict[str, Any]]:
    """Every flagged exception with the words a planner would read (the same functions the views use)."""
    from mfa.planning_outputs.plan_views import with_advice

    d = with_advice(exc)
    d["exception_id_"] = d["item_id"] + " " + d["state_id"]
    return [{str(k): v for k, v in r.items()} for r in d.to_dict("records")]


def check_rules(cfg: Config, vf: VerifiedForecast) -> list[dict[str, str]]:
    """Stop before writing anything if a configured rule is impossible; return every check for the outputs."""
    from mfa.investigation.settings import load_investigation_settings
    from mfa.planning_outputs.investigations import peers_required

    s = cfg.settings
    inv = load_investigation_settings(root=cfg.root)
    done = {int(t) + 1 for t in vf.res.origins if t + 1 <= vf.T}
    fy = an.fiscal_year(vf.arr.wm_yr_wk)
    in_year = np.nonzero(fy == fy[vf.T])[0]
    q = cfg.context.calendar.fiscal_quarter_weeks
    pos = int(np.searchsorted(in_year, vf.T))
    season = [int(t) for t in in_year[(pos // q) * q : pos + 1]]
    keys = vf.arr.keys
    facts = DataFacts(
        regions=int(keys["state_id"].nunique()),
        products=int(keys["item_id"].nunique()),
        horizon=int(vf.res.H),
        quarter_weeks_seen=sum(t in done for t in season),
        error_weeks=sum(t > vf.T - s.monitoring.current_weeks for t in done),
    )
    checks = rule_checks(cfg, facts, peers_required(inv, "M5"), inv.exceptions.widespread_min_stores)
    if bad := [f"{c.rule}: {c.detail}" for c in checks if c.status == "impossible"]:
        raise PlanningStateError("The configuration cannot work, so no cycle was made: " + "; ".join(bad))
    return [asdict(c) for c in checks]


def _exceptions(
    con: duckdb.DuckDBPyConnection, vf: VerifiedForecast, cfg: Config, fv: pd.DataFrame, run_id: str
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """The eligible exception population with stable ids, causes, owners and exposure against the current draft."""
    s = cfg.settings
    res, arr, T, o, H, n = vf.res, vf.arr, vf.T, vf.origin_index, vf.res.H, vf.arr.n
    perf = an.recent_performance(res, arr, T, "champion", s.monitoring.current_weeks)
    _, pace_flag = an.pace(
        res,
        arr,
        T,
        "champion",
        cfg.context.calendar.fiscal_quarter_weeks,
        s.pace.low,
        s.pace.high,
        s.pace.min_season_weeks,
    )
    draft = frame(con, "SELECT item_id, state_id, week_idx, draft FROM consensus WHERE run_id = ?", [run_id])
    plan = fv[["item_id", "state_id", "week_idx"]].merge(draft, how="left")["draft"].to_numpy().reshape(n, H)
    arr3 = {"plan": plan} | {c: fv[c].to_numpy().reshape(n, H) for c in ("p10", "p90")}
    price = fv["reference_price"].to_numpy().reshape(n, H)[:, 0]
    seg = pd.DataFrame(
        {
            "abc": res.abc[:, o],
            "xyz": res.xyz[:, o],
            "pattern": (res.pattern if res.pattern is not None else res.segment)[:, o],
            "npi": res.segment[:, o] == "npi",
            "last_actual": arr.y_raw[:, T],
        }
    )
    lag1 = np.nonzero(res.origins == T - 1)[0]
    seg["last_forecast"] = res.forecasts["champion"][:, int(lag1[0]), 0] if len(lag1) else np.nan
    perf = pd.concat(
        [perf.reset_index(drop=True), seg.reset_index(drop=True), an.range_reliability(res, T, "champion")],
        axis=1,
    )
    exc = an.exceptions(perf, arr3, price, an.ExceptionRules.from_config(cfg), pace_flag)
    exc = exc.astype({c: str for c in ("abc", "xyz", "pattern")})
    pos = {(a, b): i for i, (a, b) in enumerate(zip(arr.keys["item_id"], arr.keys["state_id"], strict=True))}
    exc["cause"] = [an.rule_based_cause(arr, pos[(r.item_id, r.state_id)], T) for r in rows(exc)]
    exc["action"] = exc["cause"].map(ACTIONS)
    exc["owner"] = exc["cause"].map(CAUSE_OWNER)
    if bad := [f"{r['exception_id_']}: {c}" for r in explained(exc) for c in exception_conflicts(r)]:
        raise PlanningStateError(
            f"{len(bad)} recommendation(s) contradict their own evidence; nothing was written: "
            + "; ".join(bad[:3])
        )
    ids = update_incidents(con, exc, T + 1, s.cycle.incident_gap_weeks)
    exc = pd.concat([exc, ids], axis=1)
    human = frame(
        con,
        "SELECT item_id, state_id, count(*) AS n FROM decisions WHERE decision IN ('Approve', 'Edit') AND run_id <> ? "
        "GROUP BY 1, 2",
        [run_id],
    )
    exc["earlier_human_changes"] = (
        exc[["item_id", "state_id"]].merge(human, how="left")["n"].fillna(0).astype(int).to_numpy()
    )
    monitoring = {
        "tracking_signal_alerts": int(
            (perf["tracking_signal"].abs() > s.monitoring.tracking_signal_alert).sum()
        ),
        "pace_flags": int(pace_flag.sum()),
        "series": n,
    }
    return check(EXCEPTIONS, exc, "exceptions"), monitoring


def _bias_view(vf: VerifiedForecast, weeks: int) -> list[dict[str, Any]]:
    """Recent lag-1 WAPE and bias by category x region: where directional bias concentrates (additive components)."""
    res, T = vf.res, vf.T
    o = np.nonzero((res.origins + 1 <= T) & (res.origins + 1 > T - weeks))[0]
    a, f = res.actual[:, o, 0], res.forecasts["champion"][:, o, 0]
    ok = np.isfinite(a) & np.isfinite(f)
    d = pd.DataFrame(
        {
            "cat_id": vf.arr.keys["cat_id"].to_numpy(),
            "state_id": vf.arr.keys["state_id"].to_numpy(),
            "actual": np.where(ok, a, 0).sum(axis=1),
            "abs_error": np.where(ok, np.abs(f - a), 0).sum(axis=1),
            "signed_error": np.where(ok, f - a, 0).sum(axis=1),
        }
    )
    g = d.groupby(["cat_id", "state_id"], as_index=False)[["actual", "abs_error", "signed_error"]].sum()
    out: list[dict[str, Any]] = json.loads(g.to_json(orient="records"))
    return out


def accuracy_components(vf: VerifiedForecast, run_id: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Additive accuracy parts per department x region x target week x origin x horizon x model over the registered
    scored cells (P4-10), and observed sales once per department x region x week. Ratios are never stored: WAPE and
    bias are sums divided by sums for whatever is selected."""
    res = vf.res
    i, o, h = np.nonzero(res.scored)
    base = pd.DataFrame(
        {
            "dept_id": vf.arr.keys["item_id"].map(dept_of).to_numpy()[i],
            "state_id": vf.arr.keys["state_id"].to_numpy()[i],
            "origin_week_idx": res.origins[o] + 1,
            "horizon": h + 1,
        }
    )
    base["target_week_idx"] = base["origin_week_idx"] + base["horizon"]
    a = res.actual[res.scored]
    keys = ["dept_id", "state_id", "target_week_idx", "origin_week_idx", "horizon"]
    out = []
    for m in vf.metrics:
        f = res.forecasts[m][res.scored]
        d = base.assign(cells=1, actual=a, absolute_error=np.abs(f - a), signed_error=f - a)
        out.append(d.groupby(keys, as_index=False).sum().assign(model=m))
    acc = pd.concat(out, ignore_index=True).assign(run_id=run_id)
    y = vf.arr.y_raw[:, : vf.T + 1]
    n, w = y.shape
    sales = pd.DataFrame(
        {
            "dept_id": np.repeat(vf.arr.keys["item_id"].map(dept_of).to_numpy(), w),
            "state_id": np.repeat(vf.arr.keys["state_id"].to_numpy(), w),
            "week_idx": np.tile(np.arange(1, w + 1), n),
            "units": np.nan_to_num(y.astype(float)).ravel(),
        }
    )
    sales = sales[sales["week_idx"] > w - SALES_HISTORY_WEEKS]
    return acc, sales.groupby(["dept_id", "state_id", "week_idx"], as_index=False).sum().assign(run_id=run_id)


def _budget_cells(
    vf: VerifiedForecast, cfg: Config, fv: pd.DataFrame, run_id: str
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Budget proxy, price and cause tag per quarter week; the plan side is joined from the live draft when shown."""
    s, H = cfg.settings, vf.res.H
    budget = an.budget_proxy(
        vf.arr, s.forecast.planner_proxy.growth_window_weeks, s.forecast.planner_proxy.growth_clip
    )
    price = fv["reference_price"].to_numpy().reshape(vf.arr.n, H)[:, 0]
    stat = fv["fcst"].to_numpy().reshape(vf.arr.n, H)
    no_promo = np.zeros((vf.arr.n, H), dtype=bool)  # Track A knows no future promotion; Track B is a scenario
    df, summ = an.budget_gap(
        vf.arr, budget, vf.T, stat, cfg.context.calendar.fiscal_quarter_weeks, no_promo, forecast_price=price
    )
    last = vf.T + 1 + H
    out = pd.DataFrame(
        {
            "run_id": run_id,
            "item_id": df["item_id"],
            "state_id": df["state_id"],
            "cat_id": df["cat_id"],
            "week_idx": df["week_idx"],
            "basis": df["basis"],
            "plan_week_idx": df["week_idx"].clip(upper=last).where(df["basis"] == "forecast").astype("Int64"),
            "actual_units": df["plan_units"].where(df["basis"] == "actual"),
            "budget_units": df["budget_units"],
            "price": df["price"],
            "cause": df["cause"].astype(str),
        }
    )
    return out, {k: summ[k] for k in ("quarter_weeks_idx", "weeks_beyond_horizon")}


def _plan_exposure(fv: pd.DataFrame, weeks: int) -> dict[str, float]:
    d = fv[fv["h"] <= weeks]
    up, down = directional_exposure(
        d["fcst"].to_numpy(), d["p10"].to_numpy(), d["p90"].to_numpy(), d["reference_price"].to_numpy()
    )
    return {
        "statistical_upside_usd": float(np.nansum(up)),
        "statistical_downside_usd": float(np.nansum(down)),
    }


def run_cycle(
    cfg: Config,
    track: str = "A",
    as_of_week_idx: int | None = None,
    *,
    replace_draft: bool = False,
    release: bool | None = None,
) -> str:
    """Create the planning cycle of one track. Returns its run id."""
    with RunContext(cfg, RUN_KIND[track], release=release) as run:
        return _run_cycle(cfg, track, as_of_week_idx, replace_draft, run)


def _run_cycle(cfg: Config, track: str, as_of: int | None, replace_draft: bool, run: RunContext) -> str:
    console.say(f"Demand planning cycle {run.run_id}")
    console.step(1, 5, "Forecast evidence", "checking run, plan, settings, data and models...")
    vf = load_verified_forecast(cfg, track, as_of, run)
    run.add(
        "forecast_evidence",
        {
            "run_id": vf.run_id,
            "kind": vf.kind,
            "revision": vf.revision,
            "result_sha256": vf.result_sha256,
            "checks": vf.checks,
        },
    )
    change = change_state(
        cfg,
        track,
        lambda con: build_cycle(con, cfg, vf, track, run.run_id, replace_draft),
        create=True,
        new_cycle=True,
    )
    for f in sorted(change.folder.rglob("*")):
        if f.is_file():
            run.record_output_file(f)
    run.add("summary", change.result)
    r = change.result
    console.box(
        "Cycle complete",
        [
            f"Forecast cells:                 {r['forecast_cells']:,}",
            f"Exceptions flagged / surfaced:  {r['eligible_exceptions']:,} / {r['surfaced_exceptions']:,}",
            f"Changes proposed:               {r['proposals']}",
            f"Waiting for planner / manager:  {r['awaiting_planner']} / {r['awaiting_manager']}",
            f"Folder:                         {change.folder.relative_to(cfg.root).as_posix()}",
        ],
    )
    log.info(
        "cycle_done",
        run_id=run.run_id,
        track=track,
        **{k: r[k] for k in ("proposals", "surfaced_exceptions")},
    )
    return run.run_id


def _supersede(
    con: duckdb.DuckDBPyConnection, run_id: str, as_of: int, replace_draft: bool
) -> dict[str, Any] | None:
    """Close the previous cycle. A cycle for the same week that already holds human work is only replaced on request."""
    prev = current_cycle(con)
    if prev is None:
        return None
    human = con.execute("SELECT count(*) FROM decisions WHERE run_id = ?", [prev["run_id"]]).fetchone()
    reviewed = con.execute(
        "SELECT count(*) FROM exception_reviews WHERE run_id = ?", [prev["run_id"]]
    ).fetchone()
    n_human = (int(human[0]) if human else 0) + (int(reviewed[0]) if reviewed else 0)
    if as_of < int(prev["as_of_week_idx"]):
        raise ActionRefused(f"a later cycle (week {prev['as_of_week_idx']}) already exists for this track")
    if (
        as_of == int(prev["as_of_week_idx"])
        and (n_human or prev["plan_state"] == "PUBLISHED")
        and not replace_draft
    ):
        raise ActionRefused(
            f"the current cycle for this week already holds {n_human} human decision(s) and review(s) or a published plan; "
            "use --replace-draft to start over (the old cycle stays stored)"
        )
    con.execute("UPDATE cycles SET is_current = FALSE WHERE run_id = ?", [prev["run_id"]])
    append_audit(
        con,
        prev["run_id"],
        "cycle_superseded",
        {"by_run": run_id, "plan_state": prev["plan_state"], "human_decisions": n_human},
    )
    return prev


def build_cycle(
    con: duckdb.DuckDBPyConnection,
    cfg: Config,
    vf: VerifiedForecast,
    track: str,
    run_id: str,
    replace_draft: bool = False,
) -> dict[str, Any]:
    """All database writes of a new cycle (inside the caller's transaction)."""
    s, as_of = cfg.settings, vf.T + 1
    rules = check_rules(cfg, vf)
    fv = forecast_frame(vf, cfg)
    version = forecast_version(fv)
    prev = _supersede(con, run_id, as_of, replace_draft)
    cycle = vf.week_start[as_of + 1][:7]
    drift = an.drift(
        vf.res,
        vf.arr,
        vf.T,
        "champion",
        s.monitoring.current_weeks,
        s.monitoring.reference_weeks,
        s.monitoring.psi_bins,
    )
    worst = max(drift["psi_errors"], drift["psi_units"], drift["psi_price_ratio"])
    budget_cells, budget_meta = _budget_cells(vf, cfg, fv, run_id)
    inv_table = None
    if vf.inventory is not None:
        m = vf.inventory
        keep = m[
            (m["target"] == 0.95) & m["available"].astype(bool) & m["direct_within_tolerance"].astype(bool)
        ]
        cols = ["model", "direct_fill_rate", "direct_avg_inventory_usd", "direct_weeks_of_cover"]
        inv_table = json.loads(keep[cols].to_json(orient="records"))
    context: dict[str, Any] = {
        "data_label": vf.data_label,
        "track_label": "Track A, origin-safe (no advance promotion information)"
        if track == "A"
        else f"Track B scenario. {SYNTHETIC_ADVANCE_LABEL}",
        "evaluation_class": "REVISED-DEV" if vf.kind == "phase2-dev" else artifacts.SANDBOX_CLASS,
        "company_label": cfg.context.company_label,
        "evidence_run_id": vf.run_id,
        "evidence_kind": vf.kind,
        "evidence_revision": vf.revision,
        "evidence_result_sha256": vf.result_sha256,
        "evidence_checks": vf.checks,
        "metrics": vf.metrics,
        "drift": drift,
        "drift_status": "alert"
        if worst > s.monitoring.psi_alert
        else "watch"
        if worst > s.monitoring.psi_watch
        else "stable",
        "bias_by_segment": _bias_view(vf, s.monitoring.current_weeks),
        "inventory_matched_SIMULATED": inv_table,
        "budget_quarter": budget_meta,
        "statistical_exposure": _plan_exposure(fv, s.cycle.exposure_weeks),
        "exposure_weeks": s.cycle.exposure_weeks,
        "horizon": vf.res.H,
        "week_start": {str(w): d for w, d in vf.week_start.items() if as_of - 60 <= w <= as_of + 26},
        "previous_run_id": None if prev is None else prev["run_id"],
        "agents_enabled": cfg.policy.agents_enabled,
        "rule_checks": rules,
    }
    input_version = f"{vf.run_id}@{str(vf.result_sha256)[:12]}"
    cyc_row = {
        "run_id": run_id,
        "cycle": cycle,
        "track": track,
        "as_of_week_idx": as_of,
        "revision": 0,
        "plan_state": "DRAFT",
        "is_current": True,
        "forecast_version": version,
        "policy_version": cfg.policy.policy_version,
        "input_version": input_version,
        "context": json.dumps(context, default=str),
        "created_utc": now_utc(),
    }
    insert_frame(con, "cycles", pd.DataFrame([cyc_row]))
    append_audit(
        con,
        run_id,
        "cycle_created",
        {
            k: cyc_row[k]
            for k in (
                "cycle",
                "track",
                "as_of_week_idx",
                "forecast_version",
                "policy_version",
                "input_version",
            )
        },
    )
    insert_frame(con, "forecast_versions", fv.assign(run_id=run_id, forecast_version=version))
    con.execute(
        "INSERT INTO consensus SELECT run_id, item_id, state_id, week_idx, fcst, fcst, fcst, NULL, 'statistical', NULL "
        "FROM forecast_versions WHERE run_id = ?",
        [run_id],
    )
    insert_frame(con, "budget_cells", budget_cells)
    components, sales = accuracy_components(vf, run_id)
    insert_frame(con, "accuracy_components", components)
    insert_frame(con, "observed_sales", sales)
    cyc = require_current(con)

    console.step(
        2, 5, "Proposed changes", "promotion records" if track == "B" else "Track A uses no promotion records"
    )
    changes, meta = promotion_proposals(vf, cfg, fv) if track == "B" else ([], {})
    register_proposals(con, cyc, cfg.policy, changes, meta)

    console.step(3, 5, "Exceptions", "ranking by exposure against the draft plan...")
    exc, monitoring = _exceptions(con, vf, cfg, fv, run_id)

    console.step(
        4,
        5,
        "Investigations",
        "deterministic investigator (Arm B) on the surfaced exceptions..."
        if track == "A"
        else "not run for the scenario",
    )
    records, why = _investigate(cfg, vf, track, exc[exc["surfaced"]])
    by_exc = {r.exception_id: r for r in records}
    # ADR-045 R6 / D6: no proposal for an exception whose card and investigation disagree (unresolved until reviewed)
    unresolved = {e for e, r in by_exc.items() if r.card_consistency and r.card_consistency["unresolved"]}
    taken = {(c.item_id, c.state_id) for c in changes}
    blocked = {(r.item_id, r.state_id) for r in rows(exc) if r.exception_id in unresolved}
    r_changes, r_meta = rule_proposals(vf, exc, fv, taken | blocked, s.cycle.quantity_decimals)
    register_proposals(con, cyc, cfg.policy, r_changes, r_meta)
    exc["investigation_id"] = [
        by_exc[e].investigation_id if e in by_exc else None for e in exc["exception_id"]
    ]
    exc["investigation_status"] = [
        by_exc[e].display_status if e in by_exc else why.get(e, "Deferred: outside this cycle's review list")
        for e in exc["exception_id"]
    ]
    db_cols = {r[0] for r in con.execute("DESCRIBE exceptions").fetchall()}
    exc_db = exc[[c for c in exc.columns if c in db_cols]].assign(run_id=run_id)
    insert_frame(con, "exceptions", exc_db)
    insert_frame(
        con,
        "investigations",
        pd.DataFrame(
            [
                {
                    "run_id": run_id,
                    "investigation_id": r.investigation_id,
                    "exception_id": r.exception_id,
                    "dataset": r.dataset,
                    "verification_status": r.verification_status,
                    "source_type": r.source_type,
                    "record": r.model_dump_json(),
                }
                for r in records
            ]
        ),
    )
    context["monitoring"] = monitoring
    context["previous_cycle"] = _versus_previous(con, prev, run_id)
    con.execute("UPDATE cycles SET context = ? WHERE run_id = ?", [json.dumps(context, default=str), run_id])

    console.step(5, 5, "Outputs", "planner workbook, one-page summary, planning export, Power BI data...")
    from mfa.planning_outputs.plan_views import population

    pop = population(con, run_id)
    return {
        **pop,
        "track": track,
        "as_of_week_idx": as_of,
        "cycle": cycle,
        "forecast_version": version,
        "evidence_run_id": vf.run_id,
    }


def _investigate(
    cfg: Config, vf: VerifiedForecast, track: str, surfaced: pd.DataFrame
) -> tuple[list[inv.InvestigationRecord], dict[str, str]]:
    ids = surfaced["exception_id"].tolist()
    if track == "B":
        return [], dict.fromkeys(ids, "Not run for the scenario; see the Track A workbook")
    reason = inv.m5_unavailable_reason(cfg, vf.run_id, vf.result_sha256)
    if reason:
        log.warning("m5_investigations_unavailable", reason=reason)
        return [], dict.fromkeys(ids, f"Not available: {reason}")
    return inv.investigate_m5(cfg, surfaced, vf.T + 1)


def _versus_previous(
    con: duckdb.DuckDBPyConnection, prev: dict[str, Any] | None, run_id: str
) -> dict[str, Any] | None:
    """What changed since the last cycle, on the weeks both cycles cover, plus the incident movement."""
    if prev is None:
        return None
    r = con.execute(
        "SELECT count(DISTINCT n.week_idx), sum(o.draft), sum(n.draft), sum(abs(n.draft - o.draft)) FROM consensus n "
        "JOIN consensus o ON o.run_id = ? AND o.item_id = n.item_id AND o.state_id = n.state_id "
        "AND o.week_idx = n.week_idx WHERE n.run_id = ?",
        [prev["run_id"], run_id],
    ).fetchone()
    resolved = con.execute(
        "SELECT count(*) FROM incidents i JOIN cycles c ON c.run_id = ? WHERE i.status = 'resolved' "
        "AND i.resolved_week = c.as_of_week_idx",
        [run_id],
    ).fetchone()
    return {
        "run_id": prev["run_id"],
        "as_of_week_idx": int(prev["as_of_week_idx"]),
        "common_weeks": int(r[0]) if r else 0,
        "previous_units": None if r is None or r[1] is None else float(r[1]),
        "current_units": None if r is None or r[2] is None else float(r[2]),
        "absolute_change_units": None if r is None or r[3] is None else float(r[3]),
        "exceptions_resolved": int(resolved[0]) if resolved else 0,
    }
