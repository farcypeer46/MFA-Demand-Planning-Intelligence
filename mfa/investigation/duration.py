"""Statements about how long a stockout lasted, compared with the counted days (fix3).

The reader looks for a statement of EXTENT (full, entire, all, every, continuous, opening to closing...) whose nearest
subject is unavailability, turns it into a requirement on the counts, and tests that requirement. No wording is forbidden:
the same sentence passes when the evidence supports it. Days without a record are unknown, never stockouts.

It is a safety net behind the typed `stockout_duration` statement, which the model must return and which must match exactly.
Known limits: approximations ("nearly a full day") and wording without an extent word are not judged.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from mfa.investigation.assessments import DAYS_PER_WEEK, Assessment, Duration
from mfa.investigation.claims import SENTENCE, Found, _segments
from mfa.investigation.evidence import EvidenceRecord
from mfa.investigation.tools import InvestigationCase

_I = re.IGNORECASE
_PRE = r"(?:(?:of|the|its|a|that|this|trading|opening|business|selling|store|calendar|consecutive)[- ])*"
_OUT = r"(?:stock-?outs?|out[- ]of[- ]stock|sell-?outs?|sold[- ]out)"
OUT = re.compile(
    rf"\b(?:{_OUT}|sells? out|outages?|unavailab\w+|no stock|zero stock|empty shel\w+|availability (?:gaps?|loss))\b",
    _I,
)
IN = re.compile(r"\b(?:in[- ]stock|on[- ]shelf|on the shelf|stocked|available|full availability)\b", _I)
OTHER = re.compile(
    r"\b(?:promotion\w*|promo|activity|discount\w*|sales|demand|forecasts?|actuals|baseline|revision|holidays?|"
    r"events?|records?|data|evidence|information|comparison|prices?)\b",
    _I,
)
NOT_AVAILABLE = re.compile(
    r"\b(?:not|never|\w+n't)\s+(?:\w+\s+)?(?:in[- ]stock|available|on[- ]shelf|on the shelf)\b|"
    r"\b(?:no|zero) stock\b",
    _I,
)
OTHER_PLACE = re.compile(r"\b(?:peers?|cit(?:y|ies)|nearby|other (?:products|stores|items|regions))\b", _I)
OTHER_WEEKS = re.compile(r"\b(?:earlier|prior|previous|past|recent|weeks|months?|since)\b", _I)

# extent of one day
DAY = re.compile(
    rf"\b(?:full|whole|entire|complete)[- ]{_PRE}(?:{_OUT}[- ])?(?:days?|(?:day'?s? )?(?:hours|session|period))\b|"
    rf"\ball[- ]{_PRE}(?:day|hours)\b(?![- ]of (?:the )?week)|"
    rf"\bthroughout {_PRE}(?:(?:each|every|entire|whole|full) )?(?:trading |opening )?(?:days?|hours)\b|"
    r"\bevery (?:single )?(?:trading |opening )?hour\b|"
    r"\bopen(?:ing)?(?: time)? (?:to|until|till|through) clos(?:e|ing)\b|"
    r"\bmorning (?:to|until|till|through) (?:evening|night|clos(?:e|ing))\b|"
    r"\b(?:round|around)[- ]the[- ]clock\b|\bday-?long\b|"
    r"\b(?:complete|total|full)[- ](?:stock-?outs?|outages?|unavailability)\b|"
    r"\b(?:completely|totally|entirely|fully) (?:out[- ]of[- ]stock|unavailable)\b",
    _I,
)
WEEK = re.compile(
    rf"\b(?:full|whole|entire|complete|all)[- ]{_PRE}(?:exception )?week\b|\bthroughout {_PRE}(?:exception |whole |entire )?week\b|"
    r"\bweek-?long\b",
    _I,
)
CONTINUOUS = re.compile(
    r"\b(?:continuous(?:ly)?|uninterrupted(?:ly)?|unbroken|non-?stop|constant(?:ly)?|permanent(?:ly)?|always)\b"
    r"(?!\s+(?:[\w-]+\s+)?(?:stretch|run|block|spell|hours))",
    _I,
)
EVERY_DAY = re.compile(
    r"\b(?:every|each)(?: single)? (?:trading |opening )?day\b|\ball (?:seven |the )?days\b|\bdaily\b", _I
)
SOLD_OUT = re.compile(
    r"\b(?:completely|totally|entirely|fully) sold out\b|\b(?:complete|total) sell-?outs?\b", _I
)
MOST_HOURS = re.compile(
    r"\bmost (?:of )?(?:the |its )?(?:trading |opening |store )?(?:hours|week|time)\b", _I
)
PARTIAL = re.compile(
    r"\bpartial[- ](?:trading[- ])?days?\b|\bpart[- ]days?\b|\b(?:only )?part of (?:the|each|a) (?:trading )?day\b|"
    r"\bpartial (?:stock-?outs?|sell-?outs?|outages?)\b",
    _I,
)

NUMBER = {w: i for i, w in enumerate(("one", "two", "three", "four", "five", "six", "seven"), 1)}
QUANTITY = re.compile(
    rf"\b(?:{'|'.join(NUMBER)}|single|several|multiple|many|numerous|repeated|some|few|couple|most|every|each)\b"
    r"(?! weeks?\b)",
    _I,
)
PLURAL = re.compile(r"\A(?:[- ]+(?:stock-?outs|sell-?outs|outages)\b)|days\Z|(?:outs|outages)\Z", _I)
APPROXIMATE = re.compile(
    r"\b(?:nearly|almost|close to|approaching|virtually|practically|up to|less than)\b", _I
)
NEGATED = re.compile(r"\b(?:no|not|never|none|without|neither|nor|rather than|instead of|\w+n't)\b", _I)
HEDGED = re.compile(
    r"\b(?:may|might|could|possibl[ey]|probabl[ey]|likely|perhaps|suggest\w*|appears?|seems?|potential\w*)\b",
    _I,
)
OPEN_QUESTION = re.compile(r"\b(?:whether|unclear|unknown|check|confirm|verify|if)\b", _I)


@dataclass(frozen=True)
class _Claim:
    """`holds(counts)` is True or False, or None when the evidence cannot settle it."""

    words: str
    needs: str
    holds: Callable[[Duration], bool | None]


def _at_least(need: int, d: Duration, *, window: bool, exact: bool = False) -> bool | None:
    n = d.window_full if window else d.full
    if n is None:
        return None
    ok = n == need if exact and not window else n >= need
    unseen = not window and (d.observed or 0) < DAYS_PER_WEEK
    return None if not ok and unseen else ok


def _day_need(seg: str, m: re.Match[str]) -> tuple[int, bool]:
    """(days, exact) that a full-day statement asserts, from the nearest quantity word or a plural."""
    near = [q for q in QUANTITY.finditer(seg) if q.start() >= m.end() or q.end() <= m.start()]
    near = [q for q in near if min(abs(q.start() - m.end()), abs(m.start() - q.end())) <= 30]
    if near:
        word = (
            min(near, key=lambda q: min(abs(q.start() - m.end()), abs(m.start() - q.end()))).group(0).lower()
        )
        if word in NUMBER or word == "single":
            return NUMBER.get(word, 1), True
        return {"most": DAYS_PER_WEEK // 2 + 1, "every": DAYS_PER_WEEK, "each": DAYS_PER_WEEK}.get(
            word, 2
        ), False
    if PLURAL.search(m.group(0)) or PLURAL.match(seg[m.end() :]):
        return 2, False
    return 1, False


def _claim(seg: str, share: float | None, sold_out_days: float | None) -> tuple[_Claim, re.Match[str]] | None:
    """The strongest extent statement in one segment."""
    window = OTHER_WEEKS.search(seg) is not None
    day = DAY.search(seg)
    if day:
        need, exact = _day_need(seg, day)
        if need == 2 and not exact and NEGATED.search(seg[: day.start()]):
            need = 1  # "no full-day stockouts" denies even one
        return (
            _Claim(
                day.group(0), f"{need} full day(s)", lambda d: _at_least(need, d, window=window, exact=exact)
            ),
            day,
        )
    for pat in (WEEK, CONTINUOUS):
        m = pat.search(seg)
        if m:
            return (
                _Claim(m.group(0), "every day full", lambda d: _at_least(DAYS_PER_WEEK, d, window=window)),
                m,
            )
    m = EVERY_DAY.search(seg)
    if m:

        def touched(d: Duration) -> bool | None:
            if window or d.full is None or d.partial is None:
                return None
            ok = d.full + d.partial >= DAYS_PER_WEEK
            return None if not ok and (d.observed or 0) < DAYS_PER_WEEK else ok

        return _Claim(m.group(0), "a stockout on all seven days", touched), m
    m = SOLD_OUT.search(seg)
    if m:
        ok = None if sold_out_days is None or window else sold_out_days >= 1
        return _Claim(m.group(0), "a day sold out until closing", lambda d: ok), m
    m = PARTIAL.search(seg)
    if m:

        def part(d: Duration) -> bool | None:
            return None if window or d.partial is None else d.partial >= 1

        return _Claim(m.group(0), "a partial day", part), m
    m = MOST_HOURS.search(seg)
    if m:
        more = None if share is None or window else share > 0.5
        return _Claim(m.group(0), "an out-of-stock share above half", lambda d: more), m
    return None


def _nearest(seg: str, m: re.Match[str], carried: str) -> str:
    """Which subject the extent words describe: 'out', 'in' or 'other'."""
    hits = [
        (max(t.start() - m.end(), m.start() - t.end(), 0), k)
        for k, pat in (("out", OUT), ("in", IN), ("other", OTHER))
        for t in pat.finditer(seg)
    ]
    return min(hits)[1] if hits else carried


def _value(recs: list[EvidenceRecord], case: InvestigationCase, metric: str) -> float | None:
    hits = [r.value for r in recs if r.metric == metric and r.period_end == case.period_end]
    return hits[-1] if hits else None


def _judge(seg: str, claim: _Claim, start: int, d: Duration) -> Found | None:
    if OPEN_QUESTION.search(seg) or APPROXIMATE.search(seg[:start]):
        return None
    if OTHER_PLACE.search(seg):
        return "unsupported_factual_statement", f"'{claim.words}': no duration evidence for other places"
    holds = claim.holds(d)
    if holds is None:
        return "unsupported_factual_statement", f"'{claim.words}': not settled by the evidence gathered"
    if holds is not (NEGATED.search(seg[:start]) is not None):
        return None
    detail = f"'{seg}' needs {claim.needs}; full days {d.full}, partial days {d.partial}"
    if HEDGED.search(seg):
        return "unsupported_factual_statement", detail
    return "stockout_duration_contradiction", detail


def check_duration(
    text: str, a: Assessment, recs: list[EvidenceRecord], case: InvestigationCase
) -> list[Found]:
    """Every statement of stockout duration that the counted days contradict or cannot support."""
    out: list[Found] = []
    share, sold_out = _value(recs, case, "oos_share"), _value(recs, case, "sellout_shape_days")
    for sentence in SENTENCE.split(text):
        carried = "other"
        for raw in _segments(sentence):
            seg = NOT_AVAILABLE.sub("unavailable", raw)
            hit = _claim(seg, share, sold_out)
            about = _nearest(seg, hit[1], carried) if hit else ""
            subjects = [
                (t.start(), k)
                for k, p in (("out", OUT), ("in", IN), ("other", OTHER))
                for t in p.finditer(seg)
            ]
            carried = max(subjects)[1] if subjects else carried
            if re.search(r"\bfull availability\b", seg, _I) or (about == "in" and hit):
                if OPEN_QUESTION.search(seg) or NEGATED.search(seg) or OTHER_PLACE.search(seg):
                    continue
                if share is None:
                    out.append(("unsupported_factual_statement", f"'{seg}': availability not in evidence"))
                elif share > 0:
                    out.append(
                        (
                            "stockout_duration_contradiction",
                            f"'{seg}' but the out-of-stock share is {share:.2f}",
                        )
                    )
                continue
            if hit and about == "out":
                found = _judge(seg, hit[0], hit[1].start(), a.duration)
                if found:
                    out.append(found)
    return out
