"""Regex baseline extractor: what a rule-based parser gets, to justify (or not) using an LLM."""

from __future__ import annotations

import datetime as dt
import re

from mfa.ai_agents.schemas import PromoEvent, SignalExtraction
from mfa.ai_agents.signal_agent import Email, explicit_dates
from mfa.data_contracts.ids import ITEM_PATTERN

ITEM = re.compile(rf"\b({ITEM_PATTERN})\b")
PCT = re.compile(r"(\d{1,2})% off")
PRICE = re.compile(r"now \$(\d+\.\d{2}) \(reg \$(\d+\.\d{2})\)")


def _states(line: str) -> list[str] | None:
    low = line.lower()
    if "all stores" in low or "all regions" in low or "every store" in low:
        return ["CA", "TX", "WI"]
    found = [s for s, n in (("CA", "california"), ("TX", "texas"), ("WI", "wisconsin")) if n in low]
    return found or None


def extract(email: Email) -> SignalExtraction:
    """Line-based extraction of item code, percent or price pair, explicit dates and states."""
    year = int(email.sent_date[:4])
    cancel = "cancel" in email.text.lower()
    events = []
    for line in email.text.splitlines():
        m = ITEM.search(line)
        if not m:
            continue
        dates = sorted(set(explicit_dates(line, year)))
        pct = PCT.search(line)
        price = PRICE.search(line)
        st = _states(line)
        start: dt.date | None = dates[0] if dates else None
        end: dt.date | None = dates[-1] if len(dates) > 1 else None
        events.append(
            PromoEvent(
                item_id=m.group(1),
                item_id_quote=m.group(1),
                states=st,
                states_quote=line if st else None,
                start_date=start.isoformat() if start else None,
                start_date_quote=line if start else None,
                end_date=end.isoformat() if end else None,
                end_date_quote=line if end else None,
                discount_pct=float(pct.group(1)) if pct else None,
                discount_quote=pct.group(0) if pct else None,
                promo_price=float(price.group(1)) if price else None,
                promo_price_quote=price.group(0) if price else None,
                regular_price=float(price.group(2)) if price else None,
                regular_price_quote=price.group(0) if price else None,
                amount_off=None,
                amount_off_quote=None,
                promo_type="tpr" if (pct or price) else None,
                promo_type_quote=pct.group(0) if pct else (price.group(0) if price else None),
                action="cancel" if cancel else ("revise" if "correction" in email.text.lower() else "new"),
                action_quote=None,
            )
        )
    return SignalExtraction(is_promo_related=bool(events), events=events)
