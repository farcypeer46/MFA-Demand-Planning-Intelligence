"""Robustness check on REAL retailer text (IMP-21, G6-2): the Signal Agent and the same verification gate run on
short verbatim excerpts of public retailer promotion announcements (official newsrooms, URL kept).

What it tests: dates, discounts and correct nulls on genuine wording. What it cannot test: item codes, because real
announcements don't use M5 item ids, so the right answer for the item is "none" (null, or held back by the checks).
"Up to X% off" is not one item-level discount: either null or X counts as correct for the discount field.
Labels are only facts written in each excerpt. Separate from the frozen test, which stays spent and untouched.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mfa import artifacts
from mfa.ai_agents.schemas import SignalExtraction
from mfa.ai_agents.signal_agent import Email, verify_event
from mfa.config import Config
from mfa.governance_controls.quote_check import is_verbatim
from mfa.log import get_logger

log = get_logger(__name__)

FIELDS = ("item_id", "states", "start_date", "end_date", "discount_pct", "promo_type")
QUOTE = {f: f"{f}_quote" if f != "discount_pct" else "discount_quote" for f in FIELDS}


@dataclass
class Announcement:
    id: str
    retailer: str
    url: str
    published: str
    excerpts: list[str]
    labels: dict[str, Any]
    label_status: str

    def email(self) -> Email:
        """The excerpt as the agent sees it: untrusted text, a neutral subject, the publication date as sent date."""
        return Email(
            self.id, self.published, f"Public announcement ({self.retailer})", "\n".join(self.excerpts)
        )


def load(path: Path) -> list[Announcement]:
    return [Announcement(**json.loads(x)) for x in path.read_text().splitlines() if x.strip()]


def extract(
    cfg: Config, items: list[Announcement], refresh: bool = False
) -> dict[str, SignalExtraction | None]:
    """Run the Signal Agent (cached: an extraction that covers every excerpt is reused, no API call)."""
    model = cfg.settings.llm.models.signal
    cache = cfg.path("signals") / "real" / f"extractions_agent_{model}.jsonl"
    if cache.exists() and not refresh:
        got = {
            r["id"]: SignalExtraction.model_validate(r["output"]) if r["output"] else None
            for r in map(json.loads, cache.read_text().splitlines())
        }
        if {a.id for a in items} <= set(got):
            return got
    from mfa.ai_agents.llm import Ledger, LlmClient
    from mfa.ai_agents.signal_agent import SignalAgent

    s = cfg.settings
    llm = LlmClient(
        Ledger(cfg.path("reports") / artifacts.COST_LEDGER),
        s.llm.hard_stop_usd,
        mode="live",
        fixtures=cfg.root / "tests" / "fixtures" / "llm",
        timeout_s=s.llm.timeout_s,
    )
    agent = SignalAgent(llm, model, s.llm.effort.signal, s.llm.prompt_versions.signal, task="signal_real")
    out: dict[str, SignalExtraction | None] = {}
    for a in items:
        res, _, status = agent.extract(a.email(), "(no calendar events supplied)")
        out[a.id] = res
        if status != "ok":
            log.warning("real_extract_failed", id=a.id, status=status)
    cache.write_text(
        "\n".join(json.dumps({"id": k, "output": v.model_dump() if v else None}) for k, v in out.items())
        + "\n"
    )
    return out


def score(
    items: list[Announcement], outs: dict[str, SignalExtraction | None], known_items: set[str]
) -> dict[str, Any]:
    """Per-field accuracy on the first extracted event, plus made-up fields before and after the checks."""
    per: list[dict[str, Any]] = []
    hits = {"start_date": [0, 0], "end_date": [0, 0], "discount": [0, 0], "item_none": [0, 0]}
    filled = unquoted = filled_after = 0
    for a in items:
        out = outs.get(a.id)
        ev = out.events[0] if out and out.events else None
        lab = a.labels
        row: dict[str, Any] = {"id": a.id, "retailer": a.retailer, "events": len(out.events) if out else 0}
        if ev is None:
            row.update({"start_date": None, "end_date": None, "discount": None, "item": None})
            v = None
        else:
            v = verify_event(ev, a.email(), known_items)
            text = a.email().text
            for f in FIELDS:
                if getattr(ev, f) is not None:
                    filled += 1
                    unquoted += not is_verbatim(getattr(ev, QUOTE[f]), text)
            filled_after += sum(
                x is not None
                for x in (v.item_id, v.states, v.start_date, v.end_date, v.discount_pct, v.promo_type)
            )
            row.update(
                {
                    "start_date": v.start_date,
                    "end_date": v.end_date,
                    "discount": v.discount_pct,
                    "item": v.item_id,
                }
            )
            row["held_back"] = v.rejected
        for f in ("start_date", "end_date"):
            if lab[f] != "skip":
                hits[f][1] += 1
                hits[f][0] += row[f] == lab[f]
        hits["discount"][1] += 1
        hits["discount"][0] += row["discount"] is None or (
            lab["up_to"] is not None and row["discount"] == lab["up_to"]
        )
        hits["item_none"][1] += 1
        hits["item_none"][0] += row["item"] is None
        row["labels"] = lab
        per.append(row)
    made = [r for r in per if r["events"]]
    scored_end = [r for r in made if r["labels"]["end_date"] != "skip"]
    return {
        "records_created": len(made),
        "no_record_store_wide": len(per) - len(made),
        "start_right_where_recorded": f"{sum(r['start_date'] == r['labels']['start_date'] for r in made)} of {len(made)}",
        "end_right_where_recorded": f"{sum(r['end_date'] == r['labels']['end_date'] for r in scored_end)} of "
        f"{len(scored_end)}",
        "end_dates_held_back": sum("end_date" in (r.get("held_back") or {}) for r in made),
        "label": "REAL TEXT: public retailer announcements (excerpts <= 125 characters, URL kept)",
        "label_status": items[0].label_status if items else "",
        "announcements": len(items),
        "accuracy": {k: (h[0] / h[1] if h[1] else None) for k, h in hits.items()},
        "counts": {k: f"{h[0]} of {h[1]}" for k, h in hits.items()},
        "fields_filled_raw": filled,
        "fields_without_verbatim_quote_raw": unquoted,
        "unquoted_rate_raw": unquoted / filled if filled else None,
        "fields_kept_after_checks": filled_after,
        "per_announcement": per,
    }


def run(cfg: Config, refresh: bool = False) -> dict[str, Any]:
    from mfa.store import connect

    items = load(cfg.path("signals") / "real" / "announcements.jsonl")
    outs = extract(cfg, items, refresh)
    with connect(cfg.path("duckdb"), read_only=True) as con:
        known = set(con.execute("SELECT DISTINCT item_id FROM item_master").df()["item_id"])
    res = score(items, outs, known)
    (cfg.path("reports") / "real_announcements.json").write_text(json.dumps(res, indent=2, default=str))
    return res


def markdown(res: dict[str, Any]) -> str:
    """Report section for the development report (not the frozen test)."""
    if not res:
        return ""
    c = res["counts"]
    lines = [
        "## Robustness on real retailer text (IMP-21)",
        "",
        f"{res['label']}. {res['announcements']} announcements from official newsrooms; labels: {res['label_status']}.",
        "Item codes cannot be tested (real text has no M5 ids): the correct item answer is none.",
        "",
        f"The AI made an item-level promo record for {res['records_created']} announcements; for the other "
        f"{res['no_record_store_wide']} (store-wide, no item named) it made none, which is its job: it records "
        "item-level promotions only.",
        "",
        "| Check | Result |",
        "|---|---|",
        f"| No item invented (null or held back) | {c['item_none']} |",
        f"| Discount right (null or the 'up to' figure) | {c['discount']} |",
        f"| Start date right, where a record was made | {res['start_right_where_recorded']} |",
        f"| End date right, where a record was made (ambiguous not scored) | {res['end_right_where_recorded']} |",
        f"| End dates held back by the date check | {res['end_dates_held_back']} |",
        "",
        f"Fields filled by the AI: {res['fields_filled_raw']}; without a verbatim quote: "
        f"{res['fields_without_verbatim_quote_raw']}; fields kept after the checks: {res['fields_kept_after_checks']}.",
        "",
    ]
    return "\n".join(lines)
