"""SYNTHETIC retailer promo calendar built from REAL M5 price cuts (facts real, layout and staleness generated). ADR-010.

Retailers share agreed promotions with suppliers through portals and EDI (a structured calendar), and the account team
sends emails about late changes. This module writes the demo calendar the way such a feed would look:

- One row per REAL temporary price reduction (price cut that returns to >= 95% of the pre-cut reference within 2 weeks)
  per item x region. Permanent markdowns (clearance) are not listed: retailers do not pre-announce them.
- Each row is published `publish_lead_weeks` before the promo starts (known from that week on, ADR-004).
- Retailer item numbers differ from the supplier's item ids; a crosswalk maps them (as in real vendor setups).
- SYNTHETIC staleness keyed to the account-team emails (dev and cycle inboxes only; the frozen test answer key is never
  read): for promos an email covers, the calendar may still show dates one week off, may not list the promo yet, may
  show a revision's draft discount, or may list a promo that the account team later cancels.
- SYNTHETIC defects (unknown retailer item, end before start, promo price not below regular, duplicate row) are
  planted at `defect_rate` so the feed checks can be scored, like the planted hygiene defects.

The key of everything planted is written next to the feed (`feed_key.json`) before any reconciliation runs.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from mfa.config import FeedSpec, PromoFeedCfg
from mfa.frames import cell
from mfa.frames import rows as iter_rows

LABEL = "SYNTHETIC layout and staleness over REAL M5 price cuts"
# the demo feed's own column names (mapped to standard fields by the FeedSpec in config/context.yaml)
STATUS_OK, STATUS_CANCELLED = "APPROVED", "CANCELLED"


def price_cut_episodes(
    sw: pd.DataFrame, lookback: int, return_weeks: int, return_share: float
) -> pd.DataFrame:
    """Every REAL price-cut episode per item x state (consecutive price-cut weeks) with its reference price and
    whether the price came back within `return_weeks` (temporary reduction) or stayed down (permanent markdown).
    Episodes too close to the end of the data to tell are marked censored."""
    s = sw.sort_values(["item_id", "state_id", "week_idx"])
    out = []
    for (item, state), g in s.groupby(["item_id", "state_id"], sort=False):
        flags = g["price_cut_flag"].to_numpy(dtype=bool)
        if not flags.any():
            continue
        price = g["price"].to_numpy(dtype=float)
        ref = pd.Series(price).shift(1).rolling(lookback, 1).max().to_numpy()
        wk = g["week_idx"].to_numpy()
        k = 0
        while k < len(flags):
            if not flags[k]:
                k += 1
                continue
            j = k
            while j + 1 < len(flags) and flags[j + 1]:
                j += 1
            after = price[j + 1 : j + 1 + return_weeks]
            after = after[np.isfinite(after)]
            censored = len(after) == 0
            temporary = (not censored) and bool(after.max() >= return_share * ref[k])
            out.append(
                {
                    "item_id": item,
                    "state_id": state,
                    "start_idx": int(wk[k]),
                    "end_idx": int(wk[j]),
                    "promo_price": float(price[k]),
                    "regular_price": float(ref[k]),
                    "temporary": temporary,
                    "censored": censored,
                }
            )
            k = j + 1
    ep = pd.DataFrame(out)
    keep = np.isfinite(ep["regular_price"].to_numpy(dtype=float)) & (ep["regular_price"] > 0)
    return pd.DataFrame(ep[keep].reset_index(drop=True))


def crosswalk(items: list[str]) -> pd.DataFrame:
    """SYNTHETIC retailer item numbers for the supplier's item ids (stable: sorted order)."""
    return pd.DataFrame(
        {"retailer_item_nbr": [f"RI-{100001 + k}" for k in range(len(items))], "item_id": sorted(items)}
    )


def _week_start(cal: pd.DataFrame) -> dict[int, dt.date]:
    return {int(w): pd.Timestamp(d).date() for w, d in zip(cal["week_idx"], cal["week_start"], strict=True)}


def generate(
    sw: pd.DataFrame,
    cal: pd.DataFrame,
    items: list[str],
    email_keys: list[dict[str, Any]],
    week_of: dict[str, int],
    cfg: PromoFeedCfg,
    lookback: int,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Return (calendar rows in the demo feed layout, crosswalk, key of planted staleness and defects).

    email_keys: answer-key rows of the dev and cycle inboxes ({email_id, tags, expected: [...]}).
    """
    syn = cfg.synthetic
    rng = np.random.default_rng(syn.seed)
    ws = _week_start(cal)
    max_idx = max(ws)
    xw = crosswalk(items)
    to_retailer = dict(zip(xw["item_id"], xw["retailer_item_nbr"], strict=True))
    ep = price_cut_episodes(sw, lookback, cfg.temporary_return_weeks, cfg.temporary_return_share)
    tpr = ep[ep["temporary"]].copy()
    tpr["key"] = list(zip(tpr["item_id"], tpr["state_id"], tpr["start_idx"], strict=True))
    cal_rows: dict[tuple[str, str, int], dict[str, Any]] = {
        k: {
            "item_id": r.item_id,
            "state_id": r.state_id,
            "start_idx": int(r.start_idx),
            "end_idx": int(r.end_idx),
            "promo_price": round(float(r.promo_price), 2),
            "regular_price": round(float(r.regular_price), 2),
            "status": STATUS_OK,
        }
        for k, r in zip(tpr["key"], iter_rows(tpr), strict=True)
    }
    planted: dict[str, list[dict[str, Any]]] = {
        "moved": [],
        "missing": [],
        "stale_discount": [],
        "cancelled_later": [],
        "defects": [],
    }
    revised = {
        (ev["item_id"], ev["start_date"])
        for k in email_keys
        if "revision" in k.get("tags", [])
        for ev in k["expected"]
    }
    seen: set[tuple[str, str]] = set()
    for k in email_keys:
        tags = k.get("tags", [])
        for ev in k["expected"]:
            item, start = ev["item_id"], ev["start_date"]
            s_idx, e_idx = week_of.get(start), week_of.get(ev["end_date"])
            if s_idx is None or e_idx is None:
                continue
            if (
                "cancel_setup" in tags
            ):  # a promo the retailer listed and the account team later cancels (never ran)
                ref = _regular_price(sw, item, s_idx)
                if ref is None:
                    continue
                for st in ev["states"]:
                    cal_rows[(item, st, s_idx)] = {
                        "item_id": item,
                        "state_id": st,
                        "start_idx": s_idx,
                        "end_idx": e_idx,
                        "promo_price": round(ref * (1 - (ev["discount_pct"] or 20.0) / 100), 2),
                        "regular_price": round(ref, 2),
                        "status": STATUS_OK,
                    }
                planted["cancelled_later"].append(
                    {"item_id": item, "start_idx": s_idx, "email_id": k["email_id"]}
                )
                continue
            if ev["action"] != "new" or (item, start) in seen:
                continue
            seen.add((item, start))
            keys = [(item, st, s_idx) for st in ev["states"] if (item, st, s_idx) in cal_rows]
            if not keys:
                continue  # a markdown or an episode the calendar does not list: the email is the only source
            if (item, start) in revised and ev["discount_pct"] is not None:
                if rng.random() < syn.stale_discount_share:
                    for key in keys:  # the calendar still shows the draft (the first email's) discount
                        r = cal_rows[key]
                        r["promo_price"] = round(r["regular_price"] * (1 - ev["discount_pct"] / 100), 2)
                    planted["stale_discount"].append({"item_id": item, "start_idx": s_idx})
                continue
            u = rng.random()
            if u < syn.moved_share and e_idx + 1 <= max_idx:
                for key in keys:
                    r = cal_rows.pop(key)
                    r["start_idx"], r["end_idx"] = s_idx + 1, e_idx + 1
                    cal_rows[(item, key[1], s_idx + 1)] = r
                planted["moved"].append(
                    {"item_id": item, "true_start_idx": s_idx, "states": [k_[1] for k_ in keys]}
                )
            elif u < syn.moved_share + syn.missing_share:
                for key in keys:
                    cal_rows.pop(key)
                planted["missing"].append(
                    {"item_id": item, "start_idx": s_idx, "states": [k_[1] for k_ in keys]}
                )

    feed = (
        pd.DataFrame(list(cal_rows.values()))
        .sort_values(["start_idx", "item_id", "state_id"])
        .reset_index(drop=True)
    )
    feed["promo_id"] = [f"PC-{k + 1:06d}" for k in range(len(feed))]
    feed["retailer_item_nbr"] = feed["item_id"].map(to_retailer)
    feed["start_date"] = feed["start_idx"].map(lambda w: ws[int(w)].isoformat())
    feed["end_date"] = feed["end_idx"].map(lambda w: (ws[int(w)] + dt.timedelta(days=6)).isoformat())
    feed["published_date"] = feed["start_idx"].map(
        lambda w: ws[max(1, int(w) - syn.publish_lead_weeks)].isoformat()
    )
    feed["event_type"] = "TPR"
    feed = feed.rename(
        columns={"state_id": "region", "promo_price": "promo_retail", "regular_price": "base_retail"}
    )
    feed = _plant_defects(feed, rng, syn.defect_rate, planted)
    cols = [
        "promo_id",
        "retailer_item_nbr",
        "region",
        "start_date",
        "end_date",
        "promo_retail",
        "base_retail",
        "event_type",
        "status",
        "published_date",
    ]
    planted_key: dict[str, Any] = {
        "label": LABEL,
        "episodes_total": len(ep),
        "temporary": int(ep["temporary"].sum()),
        "markdowns": int((~ep["temporary"] & ~ep["censored"]).sum()),
        "censored": int(ep["censored"].sum()),
        "rows": len(feed),
        "planted": planted,
    }
    return feed[cols], xw, planted_key


def _regular_price(sw: pd.DataFrame, item: str, week_idx: int) -> float | None:
    p = sw[(sw["item_id"] == item) & (sw["week_idx"] <= week_idx)]["price"].dropna()
    return float(p.iloc[-8:].max()) if len(p) else None


def _plant_defects(
    feed: pd.DataFrame, rng: np.random.Generator, rate: float, planted: dict[str, list[dict[str, Any]]]
) -> pd.DataFrame:
    """Plant SYNTHETIC feed defects on a random `rate` share of rows (round-robin over the defect types)."""
    n = round(rate * len(feed))
    picks = rng.choice(len(feed), size=n, replace=False) if n else np.array([], dtype=int)
    types = ["unknown_retailer_item", "end_before_start", "promo_not_below_regular", "duplicate_row"]
    dupes = []
    for k, i in enumerate(sorted(int(x) for x in picks)):
        t = types[k % len(types)]
        pid = str(feed.at[i, "promo_id"])
        if t == "unknown_retailer_item":
            feed.at[i, "retailer_item_nbr"] = f"RI-9{900000 + k}"
        elif t == "end_before_start":
            feed.at[i, "end_date"] = (
                dt.date.fromisoformat(str(feed.at[i, "start_date"])) - dt.timedelta(days=1)
            ).isoformat()
        elif t == "promo_not_below_regular":
            feed.at[i, "promo_retail"] = round(float(cell(feed, i, "base_retail")) * 1.05, 2)
        else:
            dupes.append(feed.loc[[i]])
        planted["defects"].append({"promo_id": pid, "type": t})
    return pd.concat([feed, *dupes], ignore_index=True) if dupes else feed


def save(feed: pd.DataFrame, xw: pd.DataFrame, key: dict[str, Any], spec: FeedSpec, root: Path) -> Path:
    """Write the calendar, crosswalk, planted key and a README stating the label."""
    path = root / spec.path
    path.parent.mkdir(parents=True, exist_ok=True)
    feed.to_csv(path, index=False)
    xw.to_csv(root / spec.crosswalk, index=False)
    (path.parent / "feed_key.json").write_text(json.dumps(key, indent=2))
    (path.parent / "README.md").write_text(
        "# Retailer promo calendar (SYNTHETIC layout over REAL M5 price cuts)\n\n"
        "Generated by `mfa signals` (mfa/model_validation/feed_gen.py, ADR-010). Every promotion row is a real M5 temporary price\n"
        "reduction; the layout, retailer item numbers, publish dates, staleness (dates one week off, late additions,\n"
        "draft discounts, later-cancelled promos) and the planted defects are SYNTHETIC. `feed_key.json` lists everything\n"
        "planted. Derived from M5 prices: regenerate it from the Kaggle download, do not redistribute it.\n"
    )
    return path
