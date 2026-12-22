"""Promo reconciliation (ADR-010): retailer calendar (structured, no AI) vs account-team emails (read by the AI).

Deterministic rules. For each verified email record, in the order the emails arrived:
- find the calendar row for the same item and region, published by the time the email arrived, whose start is within
  `match_window_weeks` (closest start wins);
- email confirms the row (same weeks, discount within tolerance, or no discount stated) -> `confirmed`;
  a missing email discount is filled from the calendar;
- email differs (moved dates, other discount) -> `email_changes_calendar`, conflict;
- email cancels the row -> `cancelled_by_email`, conflict;
- email runs a promo the calendar had already cancelled by the time the email arrived -> `email_changes_calendar`,
  conflict;
- no row -> `email_only` (not in the calendar yet); an email cancel with no row -> `email_cancel_only`.
Calendar rows no email touches are `calendar_only`; rows the retailer cancelled are `cancelled_in_calendar`.

Time-aware output for the forecast (same rule as `backtest.build_known`: the latest record known at the origin wins,
per item x region x start week; a cancel removes it). When an email moves a promo, a cancel record for the calendar's
start week is added, known from the email's week, so earlier origins still see the calendar version.

Safety: a conflict never changes the plan on its own. Cells driven by a conflicting email reach the approval gate
flagged `conflicting signals` (Tier 2, planning manager); a cancel by email only removes a promo adjustment, which
leaves the statistical forecast in place.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from mfa.frames import rows

EVENT_COLUMNS = [
    "item_id",
    "state_id",
    "start_idx",
    "end_idx",
    "discount_pct",
    "promo_type",
    "action",
    "known_from_idx",
    "known_from_date",
    "source",
    "source_id",
    "source_email_id",
    "recon_status",
    "conflict",
    "split",
    "extractor",
]
RECON_COLUMNS = [
    "item_id",
    "state_id",
    "status",
    "conflict",
    "calendar_row",
    "calendar_start_idx",
    "calendar_end_idx",
    "calendar_discount",
    "email_id",
    "email_start_idx",
    "email_end_idx",
    "email_discount",
    "known_from_idx",
    "split",
]
STATUS_TEXT = {
    "confirmed": "Confirmed: calendar and email agree",
    "calendar_only": "Calendar only (no AI involved)",
    "email_only": "Email only: not in the retailer calendar yet",
    "email_changes_calendar": "Email changes the calendar: manager confirms",
    "cancelled_by_email": "Email cancels a calendar promo: confirm with the account team",
    "cancelled_in_calendar": "Cancelled in the retailer calendar",
    "email_cancel_only": "Email cancels a promo the calendar does not list",
}


def knowledge_order(df: pd.DataFrame, id_col: str) -> pd.DataFrame:
    """Records in the order they became known: week, then the exact date inside the week (email sent date, calendar
    publish date), then the source id as a deterministic tie-break for records known on the same day (D20)."""
    cols = ["known_from_idx"] + [c for c in ("known_from_date", id_col) if c in df]
    return df.sort_values(cols, kind="stable", na_position="first")


def _same(f: Any, e: Any, tol_pp: float) -> bool:
    if f.start_idx != e.start_idx or f.end_idx != e.end_idx:
        return False
    return bool(pd.isna(e.discount_pct) or abs(float(f.discount_pct) - float(e.discount_pct)) <= tol_pp)


def reconcile(
    calendar: pd.DataFrame, emails: pd.DataFrame, window_weeks: int, tol_pp: float
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (promo events for the forecast, one reconciliation row per promo for planners and the eval)."""
    cal = calendar.copy()
    cal["recon_status"] = np.where(cal["action"] == "cancel", "cancelled_in_calendar", "calendar_only")
    cal["conflict"] = False
    cal["source_email_id"] = None
    cal["split"], cal["extractor"] = "calendar", "none"
    em = emails.copy()
    if "source" not in em:
        em["source"] = "email"
    em["source_id"] = em["source_email_id"]
    em["recon_status"], em["conflict"] = "", False
    em = knowledge_order(em, "source_email_id")
    active = cal[cal["action"] == "new"]
    # When the retailer itself cancelled a calendar row: (item, region, start week) -> week the cancel was known.
    cal_cancel_known = (
        cal[cal["action"] == "cancel"]
        .groupby(["item_id", "state_id", "start_idx"])["known_from_idx"]
        .min()
        .to_dict()
    )
    by_key = {k: g for k, g in active.groupby(["item_id", "state_id"], sort=False)}
    matched: dict[int, int] = {}  # calendar index -> email row index of the last email that matched it
    # P3-06: live email-only promotions per item x region (start, end, promo type), so that a later email revision
    # or cancel without a calendar row retires the earlier email's weeks instead of adding a second lift.
    live_email: dict[tuple[str, str], list[tuple[int, int, Any]]] = {}
    extra: list[dict[str, Any]] = []
    recon: list[dict[str, Any]] = []
    for idx, e in em.iterrows():
        cand = by_key.get((e.item_id, e.state_id))
        f = None
        if cand is not None:
            c = cand[
                (cand["known_from_idx"] <= e.known_from_idx)
                & ((cand["start_idx"] - e.start_idx).abs() <= window_weeks)
            ]
            if len(c):
                f = c.loc[(c["start_idx"] - e.start_idx).abs().sort_values(kind="stable").index[0]]
        if e.action == "cancel":
            status = "cancelled_by_email" if f is not None else "email_cancel_only"
        elif f is None:
            status = "email_only"
        elif cal_cancel_known.get((f.item_id, f.state_id, f.start_idx), np.inf) <= e.known_from_idx:
            # the email still runs a promo the retailer had already cancelled in its calendar: a conflict
            status = "email_changes_calendar"
        elif _same(f, e, tol_pp):
            status = "confirmed"
            if pd.isna(e.discount_pct):
                em.at[idx, "discount_pct"] = float(f.discount_pct)
        else:
            status = "email_changes_calendar"
        prior = None
        if f is None:
            lst = [
                p_
                for p_ in live_email.get((e.item_id, e.state_id), [])
                if abs(p_[0] - e.start_idx) <= window_weeks
            ]
            if lst:
                prior = min(lst, key=lambda p_: abs(p_[0] - e.start_idx))
            if prior is not None and e.action in ("revise", "cancel"):
                status = "email_revises_email" if e.action == "revise" else "email_cancels_email"
        conflict = status in ("email_changes_calendar", "cancelled_by_email")
        em.at[idx, "recon_status"], em.at[idx, "conflict"] = status, conflict
        key = (e.item_id, e.state_id)
        if prior is not None and e.action in ("revise", "cancel"):
            live_email[key] = [p_ for p_ in live_email.get(key, []) if p_ is not prior]
            if (
                prior[0] != e.start_idx
            ):  # retire the earlier email's weeks (same start: latest record already wins)
                extra.append(
                    {
                        "item_id": e.item_id,
                        "state_id": e.state_id,
                        "start_idx": int(prior[0]),
                        "end_idx": int(prior[1]),
                        "promo_type": prior[2],
                        "discount_pct": np.nan,
                        "action": "cancel",
                        "known_from_idx": int(e.known_from_idx),
                        "known_from_date": e.get("known_from_date"),
                        "source": "reconcile",
                        "source_id": e.source_email_id,
                        "source_email_id": e.source_email_id,
                        "recon_status": status,
                        "conflict": conflict,
                        "split": e.get("split", ""),
                        "extractor": e.get("extractor", ""),
                    }
                )
        if f is None and e.action in ("new", "revise"):
            live_email.setdefault(key, []).append((int(e.start_idx), int(e.end_idx), e.get("promo_type")))
        if f is not None:
            matched[int(f.name)] = int(str(idx))
            if (
                f.start_idx != e.start_idx
            ):  # the email moves (or cancels) the calendar promo: retire the old weeks
                extra.append(
                    {
                        **{k: f[k] for k in ("item_id", "state_id", "start_idx", "end_idx", "promo_type")},
                        "discount_pct": np.nan,
                        "action": "cancel",
                        "known_from_idx": int(e.known_from_idx),
                        "known_from_date": e.get("known_from_date"),
                        "source": "reconcile",
                        "source_id": e.source_email_id,
                        "source_email_id": e.source_email_id,
                        "recon_status": status,
                        "conflict": conflict,
                        "split": e.get("split", ""),
                        "extractor": e.get("extractor", ""),
                    }
                )
        recon.append(
            {
                "item_id": e.item_id,
                "state_id": e.state_id,
                "status": status,
                "conflict": conflict,
                "calendar_row": None if f is None else f.source_id,
                "calendar_start_idx": None if f is None else int(f.start_idx),
                "calendar_end_idx": None if f is None else int(f.end_idx),
                "calendar_discount": None if f is None else float(f.discount_pct),
                "email_id": e.source_email_id,
                "email_start_idx": int(e.start_idx),
                "email_end_idx": int(e.end_idx),
                "email_discount": None if pd.isna(e.discount_pct) else float(e.discount_pct),
                "known_from_idx": int(e.known_from_idx),
                "split": e.get("split", ""),
            }
        )
    for ci in matched:
        cal.at[ci, "recon_status"] = "matched"
    for f in rows(cal):
        if f.recon_status == "matched":
            continue
        recon.append(
            {
                "item_id": f.item_id,
                "state_id": f.state_id,
                "status": f.recon_status,
                "conflict": False,
                "calendar_row": f.source_id,
                "calendar_start_idx": int(f.start_idx),
                "calendar_end_idx": int(f.end_idx),
                "calendar_discount": float(f.discount_pct),
                "email_id": None,
                "email_start_idx": None,
                "email_end_idx": None,
                "email_discount": None,
                "known_from_idx": int(f.known_from_idx),
                "split": "calendar",
            }
        )
    parts = [cal.reindex(columns=EVENT_COLUMNS), em.reindex(columns=EVENT_COLUMNS)]
    if extra:
        parts.append(pd.DataFrame(extra, columns=EVENT_COLUMNS))
    events = pd.concat(
        [p_ for p_ in parts if not p_.empty] or [pd.DataFrame(columns=EVENT_COLUMNS)], ignore_index=True
    )
    events["conflict"] = events["conflict"].astype(bool)
    events = events.sort_values("known_from_idx", kind="stable").reset_index(drop=True)
    return events, pd.DataFrame(recon, columns=RECON_COLUMNS)


def calendar_events_only(events: pd.DataFrame | None) -> pd.DataFrame | None:
    """Kill switch (guardrail 7): keep only retailer calendar records (structured, no AI). Email records, and the
    cancels reconciliation derived from emails, are dropped so nothing read from an email shapes the forecast."""
    if events is None or "source" not in events:
        return events
    return events[events["source"] == "retailer_feed"].reset_index(drop=True)


def governing_records(events: pd.DataFrame, T: int, targets: list[int]) -> dict[tuple[str, str, int], Any]:
    """(item, region, target week_idx) -> the promo record that drives that week at origin T, by the same rule as
    `backtest.build_known` (latest known record per item x region x start week; cancels remove)."""
    if events is None or events.empty:
        return {}
    from mfa.demand_forecasting.backtest import revision_order

    ev = revision_order(events)
    known = ev[ev["known_from_idx"] - 1 <= T]
    latest = known.groupby(["item_id", "state_id", "start_idx"], sort=False).tail(1)
    out: dict[tuple[str, str, int], Any] = {}
    for r in rows(latest):
        if r.action == "cancel":
            continue
        for t in targets:
            if r.start_idx <= t <= r.end_idx:
                out[(r.item_id, r.state_id, t)] = r
    return out
