"""Numeric-claim guard for assistant answers.

Every number an answer states must be visible in the evidence it displays: either the value itself, or a simple
derivation of displayed values (a ratio read as a percentage change, the change between two displayed values, a
difference). A sentence with a number that cannot be traced is removed, never rephrased: the guard only deletes.
Dates and periods are context, not claims, and small whole-number counts (fewer than 10, e.g. "2 comparable
locations", "3 things") are allowed; neither carries an amount the planner could act on.

This is presentation-side bookkeeping, not a business calculation: it compares the answer's text with the evidence
rows it shows, using the same displayed values the planner sees."""

from __future__ import annotations

import re
from collections.abc import Iterable

_MONTHS = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
_DATE_PATTERNS = (
    re.compile(r"\b\d{4}-\d{2}-\d{2}(?:\s*(?:\.\.|/|to|–|-)\s*\d{4}-\d{2}-\d{2})?\b"),
    re.compile(rf"\b\d{{1,2}}\s+{_MONTHS}(?:\s+\d{{4}})?(?:\s*[–-]\s*\d{{1,2}}\s+{_MONTHS}(?:\s+\d{{4}})?)?", re.I),
    re.compile(rf"\b{_MONTHS}\s+\d{{4}}\b", re.I),
    re.compile(r"\b(?:19|20)\d{2}\b"),
    re.compile(r"\bchecks\s+\d+(?:\.\d+)?\b", re.I),
    re.compile(r"\b(?:v|version\s+)\d+(?:\.\d+)*\b", re.I),
    re.compile(r"\bP(?:10|50|90)\b"),
)
_NUM = re.compile(r"(?<![\w.])[+−-]?\d[\d,]*(?:\.\d+)?(?:%|x|×| pts)?")
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z“\"(])")
REL = 0.006  # values are displayed rounded; compare with a small relative tolerance
SMALL_COUNT = 10


def _strip_dates(text: str) -> str:
    for p in _DATE_PATTERNS:
        text = p.sub(" ", text)
    return text


def _value(tok: str) -> tuple[float, str] | None:
    """(number, kind) for a token: kind is '%', 'x', 'pts' or ''."""
    t = tok.replace("−", "-").replace(",", "").strip()
    kind = ""
    for suf, k in (("%", "%"), ("×", "x"), ("x", "x"), (" pts", "pts")):
        if t.endswith(suf):
            kind, t = k, t[: -len(suf)]
            break
    try:
        return float(t), kind
    except ValueError:
        return None


def numbers(text: str) -> list[tuple[str, float, str]]:
    out = []
    for m in _NUM.finditer(_strip_dates(text)):
        v = _value(m.group(0))
        if v is not None:
            out.append((m.group(0), v[0], v[1]))
    return out


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= max(REL * max(abs(a), abs(b)), 0.006)


def _pct_close(p: float, q: float) -> bool:
    """Percentages are displayed rounded to 0 or 1 decimal."""
    return abs(abs(p) - abs(q)) <= 0.55


def evidence_numbers(texts: Iterable[str]) -> list[tuple[float, str]]:
    return [(v, k) for t in texts for _, v, k in numbers(t or "")]


def is_supported(value: float, kind: str, ev: list[tuple[float, str]]) -> bool:
    if kind == "" and value.is_integer() and abs(value) < SMALL_COUNT:
        return True
    plain = [v for v, _ in ev]
    if any(_close(abs(value), abs(v)) for v in plain):
        return True
    if kind == "%":
        if any(k == "x" and _pct_close(value, (v - 1) * 100) for v, k in ev):
            return True
        if any(k == "%" and _pct_close(value, v) for v, k in ev):
            return True
        amounts = [v for v, k in ev if k == "" and v]
        return any(_pct_close(value, (a - b) / b * 100) for a in amounts for b in amounts if a != b)
    if kind == "":
        amounts = [v for v, k in ev if k == ""]
        return any(_close(abs(value), abs(a - b)) for a in amounts for b in amounts if a != b)
    return False


def unsupported(sentence: str, ev: list[tuple[float, str]]) -> list[str]:
    return [tok for tok, v, k in numbers(sentence) if not is_supported(v, k, ev)]


def guard(direct: str, evidence_texts: Iterable[str]) -> tuple[str, list[str]]:
    """(text with untraceable numeric sentences removed, removed sentences)."""
    ev = evidence_numbers(evidence_texts)
    kept, dropped = [], []
    for s in _SENT.split(direct.strip()):
        if unsupported(s, ev):
            dropped.append(s)
        else:
            kept.append(s)
    return " ".join(kept).strip(), dropped
