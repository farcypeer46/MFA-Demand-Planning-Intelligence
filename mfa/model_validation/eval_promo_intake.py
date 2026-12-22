"""Promo intake evaluation (ADR-010, development data only; the frozen test was spent before this channel existed).

1. Feed checks: planted SYNTHETIC calendar defects caught (recall per type) and good rows wrongly rejected.
2. Reconciliation on planted SYNTHETIC staleness (dates one week off, promo missing, draft discount, promo later
   cancelled): share the final reconciled calendar gets right, using the Signal Agent's real extractions of the emails.
3. Safety: email-vs-calendar conflicts where the calendar was right (an email misread or mistaken). Each would go to
   the manager as a conflict; none can apply on its own.
4. Promo-week calendar accuracy vs REAL M5 price-cut weeks, known at least one week ahead, over the dev email window:
   calendar only, emails only (the previous design), and calendar + emails reconciled.
"""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pandas as pd

from mfa.config import Config
from mfa.demand_forecasting.backtest import build_known
from mfa.frames import rows
from mfa.model_validation.feed_gen import price_cut_episodes
from mfa.pipeline import load_arrays
from mfa.promo_reconciliation import governing_records
from mfa.store import connect, tables

FINAL = 10_000  # an origin after every record is known


def _prf(pred: np.ndarray, truth: np.ndarray) -> dict[str, float]:
    tp = float((pred & truth).sum())
    p = tp / pred.sum() if pred.sum() else float("nan")
    r = tp / truth.sum() if truth.sum() else float("nan")
    f1 = 2 * p * r / (p + r) if p + r else float("nan")
    return {"precision": p, "recall": r, "f1": f1, "predicted": int(pred.sum()), "true": int(truth.sum())}


def _active(events: pd.DataFrame) -> pd.DataFrame:
    """Latest record per item x region x start week once everything is known; cancels removed."""
    ev = events.sort_values("known_from_idx", kind="stable")
    latest = ev.groupby(["item_id", "state_id", "start_idx"], sort=False).tail(1)
    return latest[latest["action"] != "cancel"]


def feed_checks(planted: dict[str, Any], issues: pd.DataFrame) -> dict[str, Any]:
    by_type: dict[str, dict[str, int]] = {}
    planted_ids = set()
    for d in planted["defects"]:
        planted_ids.add(d["promo_id"])
        t = by_type.setdefault(d["type"], {"planted": 0, "caught": 0})
        t["planted"] += 1
        t["caught"] += int(d["promo_id"] in set(issues["feed_row_id"]))
    return {
        "by_type": by_type,
        "caught": sum(t["caught"] for t in by_type.values()),
        "planted": sum(t["planted"] for t in by_type.values()),
        "good_rows_rejected": int((~issues["feed_row_id"].isin(planted_ids)).sum()),
    }


def staleness(
    planted: dict[str, Any], events: pd.DataFrame, truth_disc: dict[tuple[str, str, int], float]
) -> dict[str, Any]:
    act = _active(events)
    starts = set(zip(act["item_id"], act["state_id"], act["start_idx"], strict=True))
    gov = governing_records(events, FINAL, sorted({int(x) for x in act["start_idx"]}))
    out: dict[str, dict[str, int]] = {}

    def add(kind: str, ok: bool) -> None:
        o = out.setdefault(kind, {"planted": 0, "fixed": 0})
        o["planted"] += 1
        o["fixed"] += int(ok)

    for m in planted["moved"]:
        s = m["true_start_idx"]
        add(
            "dates one week off",
            all(
                (m["item_id"], st, s) in gov and (m["item_id"], st, s + 1) not in starts for st in m["states"]
            ),
        )
    for m in planted["missing"]:
        add("not in the calendar yet", all((m["item_id"], st, m["start_idx"]) in gov for st in m["states"]))
    for m in planted["stale_discount"]:
        recs = act[(act["item_id"] == m["item_id"]) & (act["start_idx"] == m["start_idx"])]
        ok = len(recs) > 0 and all(
            abs(float(r.discount_pct) - truth_disc.get((r.item_id, r.state_id, int(r.start_idx)), np.nan))
            <= 1.5
            for r in rows(recs)
        )
        add("draft discount", ok)
    for m in planted["cancelled_later"]:
        add("promo later cancelled", not any(k[0] == m["item_id"] and k[2] == m["start_idx"] for k in gov))
    return {
        "by_kind": out,
        "fixed": sum(v["fixed"] for v in out.values()),
        "planted": sum(v["planted"] for v in out.values()),
    }


def conflicts_where_calendar_right(
    recon: pd.DataFrame,
    truth: set[tuple[str, str, int, int]],
    truth_disc: dict[tuple[str, str, int], float],
    tol: float,
) -> dict[str, Any]:
    c = recon[recon["conflict"].astype(bool) & recon["split"].isin(["dev", "cycle"])]
    right = 0
    for r in rows(c):
        key = (r.item_id, r.state_id, int(r.calendar_start_idx), int(r.calendar_end_idx))
        d = truth_disc.get(key[:3])
        if key in truth and d is not None and abs(float(r.calendar_discount) - d) <= tol:
            right += 1
    return {"conflicts": len(c), "calendar_was_right": right}


def calendar_accuracy(
    cfg: Config, events: pd.DataFrame, lo: int, hi: int, temporary: np.ndarray
) -> dict[str, Any]:
    arr = load_arrays(cfg)
    origins = list(range(lo - 2, hi - 1))  # target week_idx = T + 2 (known by the week before)
    pos = np.array(origins) + 1  # 0-based position of the target week
    truth = arr.promo[:, pos].astype(bool)
    temp = temporary[:, pos]
    out: dict[str, Any] = {"weeks": f"week_idx {lo}-{hi}", "item_region_weeks": int(truth.size)}
    variants = {
        "calendar only (no AI)": events[events["source"] == "retailer_feed"],
        "emails only (AI, previous design)": events[events["source"] == "email"],
        "calendar + emails, reconciled": events,
    }
    for name, ev in variants.items():
        _, known = build_known(arr, ev, origins, 1)
        pred = known[:, :, 0]
        out[name] = {"all price cuts": _prf(pred, truth), "temporary reductions only": _prf(pred, temp)}
    return out


def run(cfg: Config, lo: int, hi: int) -> dict[str, Any] | None:
    """Score the intake; None when the calendar tables do not exist yet."""
    spec = next((s for s in cfg.context.promo_sources.feeds if s.enabled), None)
    with connect(cfg.path("duckdb"), read_only=True) as con:
        have = set(tables(con))
        if spec is None or "promo_reconciliation" not in have:
            return None
        events = con.execute("SELECT * FROM promo_events").df()
        recon = con.execute("SELECT * FROM promo_reconciliation").df()
        issues = con.execute("SELECT * FROM promo_feed_issues").df()
        # Truth uses the same state-level v1 cut rule the SYNTHETIC calendar was generated from (ADR-017).
        sw = con.execute(
            "SELECT item_id, state_id, week_idx, units, price, price_cut_state_v1 AS price_cut_flag FROM sales_weekly"
        ).df()
    key_path = (cfg.root / spec.path).parent / "feed_key.json"
    planted = json.loads(key_path.read_text())["planted"]
    pf = cfg.settings.promo_feed
    ep = price_cut_episodes(
        sw, cfg.settings.promo.lookback_weeks, pf.temporary_return_weeks, pf.temporary_return_share
    )
    ep["disc"] = 100 * (1 - ep["promo_price"] / ep["regular_price"])
    truth_disc = {(r.item_id, r.state_id, int(r.start_idx)): float(r.disc) for r in rows(ep)}
    truth = {(r.item_id, r.state_id, int(r.start_idx), int(r.end_idx)) for r in rows(ep)}
    arr = load_arrays(cfg)
    posmap = {(r.item_id, r.state_id): i for i, r in enumerate(rows(arr.keys))}
    temporary = np.zeros_like(arr.promo, dtype=bool)
    for r in rows(ep[ep["temporary"]]):
        i = posmap.get((r.item_id, r.state_id))
        if i is not None:
            temporary[i, int(r.start_idx) - 1 : int(r.end_idx)] = True
    return {
        "label": "DEVELOPMENT data; calendar layout, staleness and defects SYNTHETIC over REAL M5 price cuts",
        "feed_checks": feed_checks(planted, issues),
        "staleness": staleness(planted, events, truth_disc),
        "conflicts": conflicts_where_calendar_right(recon, truth, truth_disc, pf.discount_tolerance_pp),
        "calendar_accuracy": calendar_accuracy(cfg, events, lo, hi, temporary),
        "reconciliation_counts": recon.groupby("split")["status"]
        .value_counts()
        .unstack(fill_value=0)
        .to_dict("index"),
    }


def markdown(r: dict[str, Any]) -> str:
    fc, st, cf, ca = r["feed_checks"], r["staleness"], r["conflicts"], r["calendar_accuracy"]
    lines = [
        "## Promo intake: retailer calendar + AI-read emails (ADR-010)",
        "",
        f"{r['label']}. The frozen test was run once before this channel existed and is not re-run.",
        "",
        f"**Feed checks (no AI):** {fc['caught']} of {fc['planted']} planted calendar defects rejected; "
        f"{fc['good_rows_rejected']} good rows rejected.",
        "",
        "| Defect type | Planted | Caught |",
        "|---|---|---|",
        *[f"| {k} | {v['planted']} | {v['caught']} |" for k, v in fc["by_type"].items()],
        "",
        f"**Reconciliation on planted staleness** (dev and cycle inboxes, the Signal Agent's own extractions): "
        f"{st['fixed']} of {st['planted']} stale calendar entries end up right after reconciliation.",
        "",
        "| Planted staleness | Planted | Right after reconciliation |",
        "|---|---|---|",
        *[f"| {k} | {v['planted']} | {v['fixed']} |" for k, v in st["by_kind"].items()],
        "",
        f"**Safety:** {cf['conflicts']} email-vs-calendar conflicts (per item-region); in {cf['calendar_was_right']} "
        "the calendar matched the real price cut, so the email was misread or mistaken. Every conflict goes to the "
        "manager (Tier 2) and none applies on its own.",
        "",
        f"**Promo-week calendar accuracy** vs REAL M5 price-cut weeks, known at least one week ahead ({ca['weeks']}, "
        f"{ca['item_region_weeks']:,} item-region-weeks):",
        "",
        "| Promo source | Precision (is a real price-cut week) | Recall: all price cuts | Recall: temporary "
        "reductions | Promo weeks known |",
        "|---|---|---|---|---|",
    ]
    for name in (
        "calendar only (no AI)",
        "emails only (AI, previous design)",
        "calendar + emails, reconciled",
    ):
        a, t = ca[name]["all price cuts"], ca[name]["temporary reductions only"]
        lines.append(
            f"| {name} | {a['precision']:.1%} | {a['recall']:.1%} | {t['recall']:.1%} | {a['predicted']:,} |"
        )
    lines += [
        "",
        "Temporary reductions are what a promo calendar lists. Permanent markdowns (clearance) are not pre-announced by "
        "retailers, so the calendar does not find them; emails sometimes mention them, and the rest stay with the "
        "statistical forecast and the exception rules.",
        "",
    ]
    return "\n".join(lines)
