"""Parse the backend's plain-language evidence statements (UI export contract 1.0) into evidence items.

The backend renders every verified card line with ``plain()`` (``mfa/planning_outputs/investigations.py``): it swaps
registry metric names for planning words, turns ``a..b`` into ``a to b`` and location tags into words. This module
reverses exactly that mapping, then reuses the card parser. Nothing is recomputed; a statement the parser cannot
read is kept verbatim with no value.

Statement shapes in the export:
- fact: ``sales that week = 1.90 normalized units, 2024-05-08 to 2024-05-14``
- fact, unavailable: ``comparable locations versus their own average: not available (note)``
- supporting: ``<finding>: item; item; ...`` (evidence ids in item order)
- contradicting: ``against <finding>: items`` or ``against the action: items``
- alternative: ``next-week forecast = 2.52 normalized units[ for target a to b], a to b (A retain ...; SIMULATED ...)``
"""

from __future__ import annotations

import re
from dataclasses import replace

from adapters.card_parser import parse_item, split_items
from adapters.contract import EvidenceItem

# (registry metric, plain words) exactly as the backend PLAIN table at contract 1.0 (commit 4f857e8).
PLAIN: tuple[tuple[str, str], ...] = (
    ("weekly sales", "sales that week"),
    ("baseline sales that week", "average weekly sales, 4 weeks before"),
    ("sales ratio to baseline", "sales versus the 4-week average"),
    ("sales change vs prior week", "sales versus the week before"),
    ("forecast lag1", "latest forecast"),
    ("forecast lag2", "forecast one version earlier"),
    ("forecast pct error", "sales versus the forecast"),
    ("forecast bias 4wk", "forecast bias, last 4 weeks"),
    ("noise band abs pct error", "usual size of forecast misses"),
    ("forecast revision pct", "change between forecast versions"),
    ("oos share baseline", "usual out-of-stock share"),
    ("oos share change", "change in out-of-stock share"),
    ("oos share", "out-of-stock share"),
    ("material stockout days", "days mostly out of stock"),
    ("late stockout days", "days sold out from midday"),
    ("early stockout days", "days out of stock from the morning"),
    ("sellout shape days", "days sold out until closing"),
    ("max consecutive oos hours", "longest out-of-stock stretch (hours)"),
    ("weeks with material stockout", "weeks with major stockouts"),
    ("first availability drop week", "first week availability fell (week number)"),
    ("estimated stockout store days", "estimated empty-shelf store-days"),
    ("first decline week", "first week sales fell (week number)"),
    ("peer count", "comparable locations"),
    ("peer median ratio", "comparable locations versus their own average"),
    ("peer share same direction", "comparable locations moving the same way"),
    ("store share same direction", "other products in the store moving the same way"),
    ("discount depth mean", "average discount depth"),
    ("discount depth change", "change in discount depth"),
    ("activity share change", "change in days on promotion"),
    ("scenario forecast", "next-week forecast"),
)
# Longest plain phrase first, so "change in out-of-stock share" is never read as "out-of-stock share".
_UNPLAIN = sorted(((words, raw) for raw, words in PLAIN), key=lambda t: -len(t[0]))
_LOCATIONS = (
    (" (comparable stores)", " [peers]"),
    (" (other regions)", " [peer_regions]"),
    (" (other products in this store)", " [store:other_products]"),
)
_DATES = re.compile(r"(\d{4}-\d\d-\d\d) to (\d{4}-\d\d-\d\d)")
_SPLIT = re.compile(r" = |: not available")


def _metric(words: str) -> str:
    # The backend replaces by substring ("store oos share" -> "store out-of-stock share"), so reverse the same way.
    w = words.strip()
    for plain_words, raw in _UNPLAIN:
        w = w.replace(plain_words, raw)
    return w


def unplain_item(text: str) -> str:
    """One plain item back to the card form ``metric = value, a..b [loc] (note)``."""
    t = text.strip()
    m = _SPLIT.search(t)
    if not m:
        return t
    head, tail = t[: m.start()], t[m.start() :]
    tail = _DATES.sub(r"\1..\2", tail)
    for words, tag in _LOCATIONS:
        tail = tail.replace(words, tag)
    return _metric(head) + tail


def parse_statement_item(text: str, statement_class: str | None = None) -> EvidenceItem:
    it = parse_item(unplain_item(text), statement_class)
    return replace(it, text=text.strip())  # show exactly what the backend wrote


def split_statement(statement: str) -> tuple[str | None, list[str]]:
    """('finding label' or None, [items]). A leading 'label:' exists only when the label holds no ' = '."""
    s = statement.strip()
    m = re.match(r"^([a-z][a-z0-9 ,'\-]*?): (?!not available)(.*)$", s)
    if m and " = " not in m.group(1):
        return m.group(1), split_items(m.group(2))
    return None, [s]


def parse_line(statement: str, statement_class: str | None, evidence_ids: list[str] | tuple[str, ...]) -> tuple[str | None, list[EvidenceItem]]:
    """Parse one exported evidence line. Ids attach to items in order only when the counts match exactly."""
    label, parts = split_statement(statement)
    ids = list(evidence_ids or [])
    items = []
    for i, p in enumerate(parts):
        it = parse_statement_item(p, statement_class)
        if len(ids) == len(parts):
            it = replace(it, evidence_id=ids[i], id_basis="recorded")
        items.append(it)
    return label, items
