"""Planner-facing views of one cycle (IMP-02, 04, 05, 20, 22): the Promo Inbox, the email behind each promo change,
the learned promo effect, the stockout example and chart, the readable audit rows and the summary funnel.

Nothing here computes a forecast or a policy decision: it only reshapes what the cycle already produced, so every
number on these screens reconciles with `cycle_summary.json`, the Approvals sheet and the audit log.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from mfa.config import Config
from mfa.log import get_logger

log = get_logger(__name__)

FIELD_LABEL = {
    "item_id": "Item",
    "states": "Stores / region",
    "start_date": "Start date",
    "end_date": "End date",
    "discount_pct": "Discount",
    "promo_type": "Promo type",
    "action": "New / revised / cancelled",
}
QUOTE_OF = {
    "item_id": "item_id_quote",
    "states": "states_quote",
    "start_date": "start_date_quote",
    "end_date": "end_date_quote",
    "discount_pct": "discount_quote",
    "promo_type": "promo_type_quote",
    "action": "action_quote",
}
HELD = "HELD BACK"


def week_starts(cfg: Config) -> dict[int, str]:
    """week_idx -> ISO date of the week's first day (Saturday), for planner-readable weeks."""
    from mfa.store import connect

    with connect(cfg.path("duckdb"), read_only=True) as con:
        cal = con.execute("SELECT week_idx, week_start FROM calendar_weekly").df()
    first = pd.Timestamp(cal["week_start"].min())
    lo, hi = int(cal["week_idx"].min()), int(cal["week_idx"].max()) + 60
    return {w: (first + pd.Timedelta(weeks=w - lo)).date().isoformat() for w in range(lo, hi)}


def _fmt(field: str, value: Any) -> str:
    if value is None:
        return ""
    if field == "discount_pct":
        return f"{float(value):g}%"
    if field == "states":
        return ", ".join(value)
    return str(value)


def promo_inbox(cfg: Config, split: str, extractor: str, plan_cells: dict[str, int]) -> pd.DataFrame:
    """One row per extracted field: what the email said (verbatim quote), what was read, and whether the field passed
    the verification gate. The discount row says when it was computed by code from stated prices."""
    from mfa.ai_agents.signal_agent import INSTRUCTION_RE, verify_event
    from mfa.promo_intake import _load_tables, load_emails, load_extractions

    emails = load_emails(cfg, split)
    name = extractor if extractor == "regex" else f"agent_{cfg.settings.llm.models.signal}"
    path = cfg.path("signals") / split / f"extractions_{name}.jsonl"
    if not path.exists():
        return pd.DataFrame(columns=["email_id"])
    outs = load_extractions(path)
    _, _, items = _load_tables(cfg)
    out: list[dict[str, Any]] = []
    for e in emails:
        base = {"email_id": e.email_id, "received": e.sent_date, "subject": e.subject}
        injected = bool(INSTRUCTION_RE.search(e.text))
        note = (
            "Email contains instruction-like text aimed at an AI; treated as content and ignored"
            if injected
            else ""
        )
        ext = outs.get(e.email_id)
        if ext is None or not ext.events:
            out.append(
                {
                    **base,
                    "item_id": "",
                    "field": "(no promotion found)",
                    "value": "",
                    "quote": "",
                    "check": "",
                    "reason": "Not a promotion email"
                    if ext is not None
                    else "Could not be read; needs a person",
                    "plan_cells_changed": 0,
                    "note": note,
                }
            )
            continue
        for ev in ext.events:
            v = verify_event(ev, e, items)
            for field in FIELD_LABEL:
                raw = getattr(ev, field)
                quote = getattr(ev, QUOTE_OF[field])
                final = getattr(v, field) if field != "action" else v.action
                reason = v.rejected.get(field, "")
                computed = False
                if field == "discount_pct" and raw is None and v.discount_pct is not None:
                    computed = True  # discount computed by code from the prices the email states
                    raw = v.discount_pct
                    quote = " / ".join(
                        q for q in (ev.promo_price_quote, ev.regular_price_quote, ev.amount_off_quote) if q
                    )
                if raw is None and not reason:
                    if field in ("end_date", "discount_pct", "promo_type"):
                        continue  # not stated in the email: correctly left empty (null), nothing to show
                    reason = "not stated in the email"
                if field == "action" and not quote:
                    check, reason = "", "no wording about a change; treated as a new promotion"
                else:
                    check = HELD if reason else ("Verified" if final is not None or field == "action" else "")
                if check == HELD and not v.usable and field in ("item_id", "states", "start_date"):
                    reason += "; the whole promotion is held back, not guessed"
                if not reason and computed:
                    reason = "Discount computed by code from the stated prices (the AI does no arithmetic)"
                out.append(
                    {
                        **base,
                        "item_id": v.item_id or ev.item_id or "",
                        "field": FIELD_LABEL[field],
                        "value": _fmt(field, raw),
                        "quote": quote or "",
                        "check": check,
                        "reason": reason,
                        "plan_cells_changed": (plan_cells.get(e.email_id, 0) if v.usable else 0)
                        if field == "item_id"
                        else None,
                        "note": note if field == "item_id" else "",
                    }
                )
    return pd.DataFrame(out)


def email_texts(cfg: Config) -> dict[str, str]:
    """email id -> full text, across every inbox present (this month's and earlier months')."""
    from mfa.promo_intake import OPERATIONAL_SPLITS, load_emails

    out: dict[str, str] = {}
    for split in OPERATIONAL_SPLITS:  # never the frozen inbox (P3-14, ADR-035)
        if (cfg.path("signals") / split / "emails.jsonl").exists():
            out.update({e.email_id: e.text for e in load_emails(cfg, split)})
    return out


def promo_effect(res: Any, history: Any, T: int, lift_cfg: Any) -> dict[str, Any]:
    """The promo factor this cycle applies, with the history behind it (ADR-008), in planner terms."""
    from mfa.demand_forecasting.backtest import calibrated_lift, lift_stats

    sa, sf, n = lift_stats(res, T, lift_cfg.lookback_weeks)
    ha, hf, hn = lift_stats(history, T, lift_cfg.lookback_weeks)
    sa, sf, n = sa + ha, sf + hf, n + hn
    factor = calibrated_lift(sa, sf, n, lift_cfg)
    raw = sa / sf if sf > 0 else 1.0
    lo, hi = lift_cfg.clip
    return {
        "factor": round(factor, 3),
        "raw_ratio": round(raw, 3),
        "cells": n,
        "lookback_weeks": lift_cfg.lookback_weeks,
        "cap": [lo, hi],
        "capped": bool(factor in (lo, hi)),
    }


def why_change(effect: dict[str, Any], source: str = "signal") -> str:
    """One planner sentence for a promo-driven change (source: 'calendar' or 'signal' = account-team email)."""
    direction = "below" if effect["raw_ratio"] < 1 else "above"
    cap = f" (capped at {effect['cap'][0]:.2f}-{effect['cap'][1]:.2f})" if effect["capped"] else ""
    lead = (
        "Promo in the retailer's promo calendar."
        if source == "calendar"
        else "Promo from a verified account-team email."
    )
    return (
        f"{lead} In the last {effect['lookback_weeks']} weeks, item-weeks with a known promotion sold "
        f"{effect['raw_ratio']:.2f}x the statistical forecast ({effect['cells']} item-weeks, {direction} forecast), "
        f"so promo weeks get factor {effect['factor']:.2f}{cap}."
    )


SOURCE_LABEL = {
    "calendar": "Retailer promo calendar",
    "signal": "Account-team email (AI-read)",
    "rootcause": "Root-cause review",
}
PLAN_USES = {
    "confirmed": "Yes",
    "calendar_only": "Yes",
    "email_only": "Yes (email only; confirm the calendar is updated)",
    "email_changes_calendar": "Email version, only after manager approval",
    "cancelled_by_email": "No promo adjustment (statistical forecast)",
    "cancelled_in_calendar": "No",
    "email_cancel_only": "No",
}


def _promo_text(start: int | None, end: int | None, disc: float | None, weeks: dict[int, str]) -> str:
    if start is None or pd.isna(start):
        return ""
    s = weeks.get(int(start), "?")
    e_ = weeks.get(int(end), "?") if end is not None and pd.notna(end) else "?"
    d = f", {float(disc):.0f}% off" if disc is not None and pd.notna(disc) else ", discount not stated"
    return f"week of {s}{d}" if s == e_ else f"weeks of {s} to {e_}{d}"


def promo_source(rec: Any, email_text: dict[str, str], weeks: dict[int, str]) -> tuple[str, str]:
    """(where a promo-driven change came from, what that source says) for the Approvals sheet."""
    if rec is None:
        return "", ""
    if rec.source == "retailer_feed":
        return f"Retailer calendar {rec.source_id}", "Temporary price reduction, " + _promo_text(
            rec.start_idx, rec.end_idx, rec.discount_pct, weeks
        )
    eid = str(rec.source_email_id)
    line = next(
        (ln.strip("- ").strip() for ln in email_text.get(eid, "").splitlines() if rec.item_id in ln), ""
    )
    earlier = str(getattr(rec, "split", "cycle")) not in ("cycle", "")
    return (f"{eid} (received in an earlier month)" if earlier else eid), line


def promotions_view(
    recon: pd.DataFrame, issues: pd.DataFrame, weeks: dict[int, str], as_of_idx: int, H: int
) -> pd.DataFrame:
    """Promotions sheet: every promotion touching the forecast weeks and known by the as-of week, calendar vs email,
    with the reconciliation status in plain words; then calendar rows the feed checks rejected for those weeks."""
    from mfa.promo_reconciliation import STATUS_TEXT

    lo, hi = as_of_idx + 1, as_of_idx + H
    r = recon[recon["known_from_idx"] <= as_of_idx].copy()
    start = r["email_start_idx"].fillna(r["calendar_start_idx"])
    end = r["email_end_idx"].fillna(r["calendar_end_idx"])
    r = r[(start <= hi) & (end >= lo)].copy()
    # one row per promotion: the latest email known by the as-of week decides its status (a revision replaces a draft)
    r["_promo"] = r["calendar_row"].where(r["calendar_row"].notna(), r["email_start_idx"].astype(str))
    r = r.sort_values("known_from_idx", kind="stable").groupby(["item_id", "state_id", "_promo"]).tail(1)
    out = pd.DataFrame(
        {
            "item_id": r["item_id"],
            "state_id": r["state_id"],
            "week_start": [weeks.get(int(x)) for x in r["email_start_idx"].fillna(r["calendar_start_idx"])],
            "promo_status": r["status"].map(STATUS_TEXT),
            "calendar_says": [
                f"{row} {_promo_text(s, e, d, weeks)}" if isinstance(row, str) else "not listed"
                for row, s, e, d in zip(
                    r["calendar_row"],
                    r["calendar_start_idx"],
                    r["calendar_end_idx"],
                    r["calendar_discount"],
                    strict=True,
                )
            ],
            "email_says_promo": [
                (
                    f"{eid}: cancel"
                    if st in ("cancelled_by_email", "email_cancel_only")
                    else f"{eid}: {_promo_text(s, e, d, weeks)}"
                )
                if isinstance(eid, str)
                else ""
                for eid, st, s, e, d in zip(
                    r["email_id"],
                    r["status"],
                    r["email_start_idx"],
                    r["email_end_idx"],
                    r["email_discount"],
                    strict=True,
                )
            ],
            "plan_uses": r["status"].map(PLAN_USES),
        }
    )
    order = {
        k: i
        for i, k in enumerate(["email_changes_calendar", "cancelled_by_email", "email_only", "confirmed"])
    }
    out["_o"] = r["status"].map(order).fillna(9).to_numpy()
    out = out.sort_values(["_o", "week_start", "item_id", "state_id"]).drop(columns="_o")
    if not issues.empty and "start_date" in issues.columns:
        lo_d, hi_d = weeks.get(lo, ""), weeks.get(hi, "")
        bad = issues[(issues["start_date"] >= lo_d) & (issues["start_date"] <= hi_d)]
        out = pd.concat(
            [
                out,
                pd.DataFrame(
                    {
                        "item_id": bad["retailer_item"],
                        "state_id": "",
                        "week_start": bad["start_date"],
                        "promo_status": "Calendar row rejected: " + bad["issue"],
                        "calendar_says": bad["feed_row_id"],
                        "email_says_promo": "",
                        "plan_uses": "No (fix the feed row)",
                    }
                ),
            ],
            ignore_index=True,
        )
    return out.reset_index(drop=True)


def stockout_example(cfg: Config, as_of_end: dt.date, lookback_days: int = 91) -> dict[str, Any] | None:
    """Rule (IMP-05): among empty-shelf runs that ended by the cycle's as-of date in the last 13 weeks, the one with
    the most demand restored (daily rate x days)."""
    from mfa.store import connect

    with connect(cfg.path("duckdb"), read_only=True) as con:
        runs = con.execute("SELECT item_id, store_id, start_date, length, lam FROM false_zero_runs").df()
    if runs.empty:
        return None
    start = pd.to_datetime(runs["start_date"])
    runs["start_date"] = start.dt.date
    runs["end_date"] = (start + pd.to_timedelta(runs["length"] - 1, unit="D")).dt.date
    lo = as_of_end - dt.timedelta(days=lookback_days)
    cand = runs[(runs["end_date"] <= as_of_end) & (runs["end_date"] >= lo)].copy()
    if cand.empty:
        return None
    cand["restored"] = cand["lam"] * cand["length"]
    r = cand.sort_values(["restored", "item_id", "store_id"], ascending=[False, True, True]).iloc[0]
    return {
        "item_id": str(r["item_id"]),
        "store_id": str(r["store_id"]),
        "start_date": r["start_date"].isoformat(),
        "end_date": r["end_date"].isoformat(),
        "zero_days": int(r["length"]),
        "daily_rate": round(float(r["lam"]), 1),
        "restored_units": round(float(r["restored"])),
        "rule": "most demand restored among runs ending in the 13 weeks to the as-of date",
    }


def stockout_chart(
    cfg: Config, ex: dict[str, Any], out: Path, as_of_end: dt.date, window_days: int = 70
) -> Path | None:
    """Daily sales of the stockout example with the zero run shaded and the restored demand drawn (REAL M5).
    Needs the raw M5 file; returns None if it is not present (synthetic runs)."""
    raw = cfg.path("raw") / "sales_train_evaluation.csv"
    cal_p = cfg.path("raw") / "calendar.csv"
    if not raw.exists() or not cal_p.exists():
        return None
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    key = f"{ex['item_id']}_{ex['store_id']}_evaluation"
    row = None
    with pd.read_csv(raw, chunksize=2000) as reader:
        for chunk in reader:
            hit = chunk[chunk["id"] == key]
            if not hit.empty:
                row = hit.iloc[0]
                break
    if row is None:
        return None
    cal = pd.read_csv(cal_p, usecols=["d", "date"])
    s = pd.Series(
        row[cal["d"].iloc[: len([c for c in row.index if c.startswith("d_")])]].values.astype(float)
    )
    s.index = pd.to_datetime(cal["date"].iloc[: len(s)])
    start, end = pd.Timestamp(ex["start_date"]), pd.Timestamp(ex["end_date"])
    last = min(
        end + pd.Timedelta(days=14), pd.Timestamp(as_of_end)
    )  # never show weeks the cycle has not seen
    view = s[(s.index >= last - pd.Timedelta(days=window_days)) & (s.index <= last)]
    fig, ax = plt.subplots(figsize=(8.8, 4.1), dpi=110)
    ax.bar(
        view.index,
        view.to_numpy(dtype=float),
        color="#7F8C9D",
        width=0.85,
        label="Units sold (raw, unchanged)",
    )
    ax.axvspan(
        start - pd.Timedelta(hours=12),
        end + pd.Timedelta(hours=12),
        color="#F4B183",
        alpha=0.45,
        label=f"{ex['zero_days']} zero days flagged as an empty shelf",
    )
    ax.plot(
        [start, end],
        [ex["daily_rate"]] * 2,
        color="#C55A11",
        lw=2.5,
        label=f"Demand restored: about {ex['daily_rate']:g} a day ({ex['restored_units']} units)",
    )
    ax.set_title(
        f"{ex['item_id']}, store {ex['store_id']}: an empty shelf, not zero demand",
        fontsize=11,
        loc="left",
        color="#1F3864",
    )
    ax.set_ylabel("Units per day")
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    fig.text(
        0.01,
        0.01,
        f"REAL Walmart M5 daily sales up to the cycle's as-of date ({as_of_end}). The raw data stays untouched; the forecast learns from the "
        "restored series.",
        fontsize=7,
        color="#555555",
    )
    fig.autofmt_xdate()
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out)
    plt.close(fig)
    return out


AUDIT_COLUMNS = [
    "audit_id",
    "ts_utc",
    "event",
    "change_id",
    "item_id",
    "state_id",
    "week_start",
    "before",
    "after",
    "change_usd",
    "tier",
    "reasons",
    "status",
    "model",
    "prompt_version",
]


def audit_rows(
    records: list[dict[str, Any]], run_id: str, weeks: dict[int, str], exc_keys: dict[str, tuple[str, str]]
) -> pd.DataFrame:
    """This cycle's audit records (tagged with its run id) in readable columns, no truncated JSON. The full chain
    stays in the JSONL log."""
    out = []
    for r in records:
        p = r["payload"]
        if p.get("run_id") != run_id:
            continue
        is_prop = r["event"] == "proposal"
        item, state = exc_keys.get(str(p.get("exception_id")), (p.get("item_id"), p.get("state_id")))
        out.append(
            {
                "audit_id": r["audit_id"],
                "ts_utc": r["ts_utc"],
                "event": {"proposal": "Change proposed", "rootcause_finding": "AI cause review"}.get(
                    r["event"], r["event"]
                ),
                "change_id": p.get("change_id") or p.get("exception_id"),
                "item_id": item,
                "state_id": state,
                "week_start": weeks.get(int(p["week_idx"])) if p.get("week_idx") is not None else None,
                "before": p.get("before"),
                "after": p.get("after"),
                "change_usd": p.get("change_usd"),
                "tier": p.get("tier"),
                "reasons": "; ".join(p.get("reasons", []))
                if is_prop
                else (f"AI says {p.get('cause')}; rules say {p.get('rule_cause')}" if p.get("cause") else ""),
                "status": (
                    "applied automatically"
                    if p.get("auto_applied")
                    else "held (frozen week, under the floor)"
                    if p.get("held")
                    else "sent for approval"
                )
                if is_prop
                else p.get("status"),
                "model": p.get("model"),
                "prompt_version": p.get("prompt_version"),
            }
        )
    return pd.DataFrame(out, columns=AUDIT_COLUMNS)


def ledger_total(path: Path) -> float:
    """Cumulative LLM spend in the cost ledger (the cycle records its own spend as the difference)."""
    if not path.exists():
        return 0.0
    return float(pd.read_csv(path, usecols=["cost_usd"])["cost_usd"].sum())


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text()) if path.exists() else {}


def funnel(
    *,
    n_series: int,
    horizon: int,
    data_summary: dict[str, Any],
    signals_summary: dict[str, Any],
    signal_cells: int,
    signal_usd: float,
    exc: pd.DataFrame,
    agent_counts: dict[str, int],
    tiers: dict[int, int],
    tier_usd: dict[int, float],
    held: tuple[int, float] = (0, 0.0),
) -> list[dict[str, Any]]:
    """The cycle in planner steps, every count taken from objects the cycle already computed."""
    cyc = signals_summary.get("cycle", {})
    rec = signals_summary.get("reconciliation", {}).get("cycle", {})
    steps: list[dict[str, Any]] = [
        {
            "step": "Forecast numbers produced (item x region x week, next 8 weeks)",
            "count": n_series * horizon,
            "meaning": f"{n_series:,} item-region series x {horizon} weeks; the statistical forecast and a likely "
            "range (low and high case) for each.",
            "bold": True,
        },
        {
            "step": "Empty-shelf days corrected in sales history",
            "count": data_summary.get("suspected_stockout_store_days_latest"),
            "meaning": f"{data_summary.get('availability_runs', 0):,} runs of zero sales that are too long to be "
            f"chance were flagged as possible empty shelves; {data_summary.get('imputed_units_share_latest', 0):.1%} "
            "of demand restored where the rule allows imputation. Raw sales are kept unchanged.",
        },
        {
            "step": "Retailer promo calendar rows loaded (structured feed, no AI)",
            "count": signals_summary.get("calendar", {}).get("rows_accepted"),
            "meaning": f"{signals_summary.get('calendar', {}).get('rows_rejected', 0)} rows rejected by the feed checks "
            "(unknown item, bad dates or prices, duplicates); nothing is repaired silently.",
        },
        {
            "step": "Account-team promo emails read by the AI (Claude)",
            "count": cyc.get("emails"),
            "meaning": f"{cyc.get('usable_events', 0)} of {cyc.get('extracted_events', 0)} promotions passed every "
            f"check; {cyc.get('rejected_fields', 0)} fields held back (Promo Inbox). Against the calendar: "
            f"{rec.get('confirmed', 0)} confirm it, {rec.get('email_changes_calendar', 0)} change it and "
            f"{rec.get('cancelled_by_email', 0)} cancel a listed promo (manager confirms), "
            f"{rec.get('email_only', 0)} are not in the calendar yet (Promotions sheet).",
        },
        {
            "step": "Forecast weeks changed by known promotions",
            "count": signal_cells,
            "usd": abs(signal_usd),
            "meaning": "From the calendar and verified emails; each change goes through the approval rules below.",
        },
        {
            "step": "Risks flagged, ranked by dollars (Exceptions)",
            "count": len(exc),
            "usd": float(exc["revenue_at_risk_usd"].sum()) if len(exc) else 0.0,
            "meaning": f"Lost-sales risk ${float(exc['under_risk_usd'].sum()):,.0f}; excess-stock risk "
            f"${float(exc['over_risk_usd'].sum()):,.0f}."
            if len(exc)
            else "",
            "bold": True,
        },
        {
            "step": "Top risks reviewed by the AI with re-checked numbers",
            "count": agent_counts.get("reviewed", 0),
            "meaning": f"Agrees with the rules on {agent_counts.get('agree', 0)}; disagrees on "
            f"{agent_counts.get('disagree', 0)} (you decide, nothing proposed); "
            f"{agent_counts.get('blocked', 0)} findings blocked because a number did not re-check.",
        },
        {
            "step": "Small changes applied automatically",
            "count": tiers.get(0, 0),
            "usd": tier_usd.get(0, 0.0),
            "meaning": "Under 5% and under $500 (or under $25), outside the next two weeks; each can be undone.",
            "tier": 0,
        },
        {
            "step": "Tiny changes held in the frozen next two weeks",
            "count": held[0],
            "usd": held[1],
            "meaning": "Under $25 inside the frozen weeks: logged, not applied, not sent to anyone. "
            "Frozen weeks never change automatically.",
        },
        {
            "step": "Changes for the planner to decide (Approvals)",
            "count": tiers.get(1, 0),
            "usd": tier_usd.get(1, 0.0),
            "meaning": "5-25% or $500-$5,000.",
            "tier": 1,
            "bold": True,
        },
        {
            "step": "Changes for the manager to decide (Approvals)",
            "count": tiers.get(2, 0),
            "usd": tier_usd.get(2, 0.0),
            "meaning": "Over 25%, over $5,000, conflicting signals, or $25+ inside the frozen next two weeks.",
            "tier": 2,
            "bold": True,
        },
    ]
    return steps


def safe_float(x: Any) -> float:
    return float(np.nan_to_num(float(x)))
