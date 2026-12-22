"""Free-text claims checked against the evidence (fix2).

The rationale is split into short segments. Each pattern below only recognizes *that* a statement about availability,
timing, a forecast revision, peers or promotion is being made; whether it holds is decided by comparing it with the
status computed from the evidence (assessments.py). Wording that states a cause or a demand conclusion must be qualified.

This is a safety net behind the typed checks (findings and `stated_facts`), not a language understanding system: a
paraphrase outside these patterns can pass, which is why the typed statements are required from the model.
"""

from __future__ import annotations

import re
from typing import Literal

from mfa.investigation.assessments import Assessment, Revision
from mfa.investigation.evidence import EvidenceRecord
from mfa.investigation.settings import ExceptionCfg
from mfa.investigation.tools import InvestigationCase

ClaimFailure = Literal[
    "availability_direction_contradiction",
    "within_week_timing_unsupported",
    "time_of_day_contradiction",
    "revision_direction_contradiction",
    "peer_evidence_contradiction",
    "zero_claim_contradicted",
    "unsupported_conclusion_in_free_text",
    "unsupported_factual_statement",
    "stockout_duration_contradiction",
    "revision_period_ambiguous",
]
Found = tuple[ClaimFailure, str]

_I = re.IGNORECASE
SENTENCE = re.compile(r"(?<=[.;!?])\s+")
SEGMENT = re.compile(
    r"[,;:]|\b(?:while|but|although|though|whereas|yet|and|so|as|with|once|when|because|then)\b", _I
)
HEDGE = re.compile(
    r"\b(may|might|could|likely|unlikely|possibl[ey]|probabl[ey]|plausibl[ey]|suggest\w*|appears?|seems?|looks?|"
    r"potential\w*|uncertain|unconfirmed|unclear|unknown|not|cannot|too|whether|if|before|separate|confirm)\b",
    _I,
)
STOCKOUT = (
    r"(?:(?:trading-hour |in-store |store-level |recorded |material )*"
    r"(?:stock-?outs?(?: (?:shares?|time|hours?|days?|levels?|exposure|rates?))?|"
    r"out-of-stock (?:hours?|time|share|days?|exposure)))"
)
AVAILABILITY_TOPIC = re.compile(
    r"stock-?outs?|out[- ]of[- ]stock|availability|sold out|sell-?out|outages?", _I
)
GAP = r"(?P<gap>(?:\s+[\w'-]+){0,4}?)\s+"
DID_NOT = r"\s+(?:did|do|does)\s+not(?:\s+\w+)?"
UP = r"(?:rose|risen|rising|increased|increasing|jumped|climbed|grew|worsened|spiked|surged)"
DOWN = (
    r"(?:fell|fallen|falling|declined|declining|decreased|eased|easing|dropped|cleared|ended|shrank|improved)"
)
# (pattern, direction it states)
AVAILABILITY_CLAIMS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(rf"\b{STOCKOUT}(?P<gap>{DID_NOT})\s+(?:rise|increase|worsen|climb|grow|jump)\b", _I),
        "worsened",
    ),
    (
        re.compile(rf"\b{STOCKOUT}(?P<gap>{DID_NOT})\s+(?:fall|drop|decline|ease|decrease|improve)\b", _I),
        "improved",
    ),
    (re.compile(rf"\b{STOCKOUT}{GAP}{UP}\b", _I), "worsened"),
    (re.compile(rf"\b{STOCKOUT}{GAP}{DOWN}\b", _I), "improved"),
    (
        re.compile(rf"\b(?P<gap>)(?:higher|more|rise in|increase in|jump in)\s+(?:\w+\s+)?{STOCKOUT}", _I),
        "worsened",
    ),
    (
        re.compile(rf"\b(?P<gap>)(?:fewer|lower|drop in|fall in|decline in)\s+(?:\w+\s+)?{STOCKOUT}", _I),
        "improved",
    ),
    (
        re.compile(
            rf"\bavailability(?! (?:drop|loss|issue|rise)){GAP}(?:improved|recovered|returned|rose)\b", _I
        ),
        "improved",
    ),
    (
        re.compile(
            rf"\bavailability(?! (?:drop|loss|issue|rise)){GAP}(?:fell|fall|dropped?|worsened|declined|deteriorated)\b",
            _I,
        ),
        "worsened",
    ),
)
NEGATION = re.compile(r"\b(not|no|never|without|n't|neither|nor)\b|n't\b", _I)
# fix5: "without a (clear) rise in stockouts", "did not show higher stockouts". Only an article or a size word may stand
# between, so "sales did not recover despite higher stockouts" stays a plain statement about stockouts
LEADING_NEGATION = re.compile(
    r"(?:\b(?:no|not|never|without)|n't)(?:\s+(?:see|show|record|have))?"
    r"(?:\s+(?:a|an|any|the|clear|marked|material|notable|significant|sharp|further|real|similar)){0,3}\s*$",
    _I,
)
OTHER_SCOPE = re.compile(
    r"\b(peers?|city|cities|other (?:products|stores|items)|nearby|baseline window)\b", _I
)
OTHER_PERIOD = re.compile(
    r"\b(earlier|prior|previous|past|over|since|before|after|recent weeks|weeks|month|months)\b", _I
)
WITHIN_WEEK = re.compile(
    r"\b(?:late|early|mid)-?week\b|"
    r"\b(?:late|later|early|earlier|end|start|beginning|middle|rest|first half|second half)\s+(?:in|of)\s+"
    r"(?:the\s+|that\s+|this\s+)?(?:\w+\s+)?week\b(?!\s*(?:over|to)\b)|"
    r"\b(?:weekends?|weekdays?|midweek|mondays?|tuesdays?|wednesdays?|thursdays?|fridays?|saturdays?|sundays?|"
    r"final days|last days|first days)\b",
    _I,
)
MORNING = re.compile(r"\b(mornings?|from opening|before midday|before noon)\b", _I)
AFTERNOON = re.compile(r"\b(afternoons?|evenings?|after midday|after noon|late in the day)\b", _I)
EXPLAIN = re.compile(r"\bexplain|\bexplanation", _I)
ZERO_STOCKOUT = re.compile(
    rf"\b(?:no|zero|without(?: any)?)\s+(?P<a>{STOCKOUT})(?!\s+(?:rise|increase|drop|fall|change|recovery|pattern))|"
    rf"\b(?P<b>{STOCKOUT})\s+(?:is|are|was|were)\s+(?:now\s+)?(?:zero|absent|nil)\b",
    _I,
)
ZERO_PROMOTION = re.compile(
    r"\bno\s+(?:active\s+)?(?:stockouts? or\s+)?promotions?\b(?!\s+(?:effect|change))", _I
)
WEEK_SPAN = re.compile(r"\b(two|three|four)\s+(?:\w+\s+)?weeks\b", _I)
SPAN = {"two": 2, "three": 3, "four": 4}
LATEST = re.compile(r"\b(now|latest|last|exception|final|current|focal)\b", _I)
FORECAST_TOPIC = re.compile(r"\b(forecasts?|revisions?|version)\b", _I)
_ADV = r"(?:\s+(?:slightly|modestly|sharply|partly|partially|only|further|gradually|barely|just))*"
REVISED_UP = re.compile(
    rf"\b(?:revis(?:ed|ing|es)|mov(?:ed|es|ing)|step(?:ped|s)|adjusted){_ADV}\s+up(?:ward)?s?\b|"
    r"\b(?:forecast|revision)s?(?: for the next week)?(?: has| was)?(?: also| already| only)?\s+(?:rose|raised|increased)\b",
    _I,
)
REVISED_DOWN = re.compile(
    rf"\b(?:revis(?:ed|ing|es)|mov(?:ed|es|ing)|step(?:ped|s)|adjusted){_ADV}\s+down(?:ward)?s?\b|"
    r"\b(?:trimmed|lowered|lowers)\b",
    _I,
)
NOT_REVISED = re.compile(
    r"\b(?:not|never)\s+(?:been\s+)?(?:revised|changed|updated|moved)\b|\bunrevised\b", _I
)
TOWARD = re.compile(
    r"\btoward\s+(?:the\s+)?(?:\w+\s+)?(?:sales|level|week)\b|\bclos(?:es|ed|ing) (?:part of )?the gap\b|\bresponding\b",
    _I,
)
EXCEPTION_TARGET = re.compile(r"\bexception[- ]week (?:forecast|version)|for the exception week\b", _I)
# fix6: which week a clause is about. "exception-week sales" names sales, not the forecast's target
_FCST_WORD = r"(?:\w+\s+)?(?:forecasts?|revisions?|versions?|one)"
NAMES_EXCEPTION = re.compile(
    rf"\b(?:exception[- ]week(?:'s)?\s+{_FCST_WORD}|this week's\s+{_FCST_WORD}|(?:for|of|in) (?:the exception|this)[- ]week)\b",
    _I,
)
# "forecast revision already responding" is a finding name, registered for the next week only
NAMES_NEXT = re.compile(
    r"\b(?:next|following|coming)[- ]week(?:'s)?\b(?!\s+sales)|\bforecast revision already responding\b", _I
)
NAMES_BOTH = re.compile(
    rf"\bboth\s+(?:weeks|weekly\s+{_FCST_WORD}|(?:latest\s+)?{_FCST_WORD})\b|\b{_FCST_WORD}\s+both\b|\beach week\b",
    _I,
)
JOINED_WEEKS = re.compile(
    r"\b(?:the\s+)?exception[- ]week\s+and\s+(?:the\s+)?next[- ]week\b|\b(?:the\s+)?next[- ]week\s+and\s+(?:the\s+)?exception[- ]week\b",
    _I,
)
PERIOD_PHRASE = re.compile(r"^(?:for|in)\b", _I)
LOCAL = re.compile(
    r"\b(?:confined|limited|specific|local|isolated|concentrated)\s+(?:to|in|at)\s+(?:this|the|that|one)\s+"
    r"(?:\w+\s+)?store\b|\blocali[sz]ed\b|\bstore[- ]specific\b",
    _I,
)
PEERS_FLAT = re.compile(
    r"\b(?:peers?|(?:nearby|comparable|city) stores)\b(?:\s+[\w'-]+){0,5}?\s+"
    r"(?:flat|stable|steady|steadier|held|(?:did|have|has) not (?:move|moved|fall|fallen|rise|risen|drop))\b",
    _I,
)
_CAUSE_TOPIC = r"(?:stock-?outs?|availability|supply|promotions?|promotional activity|discounts?)"
EXPLAINS = re.compile(rf"\b{_CAUSE_TOPIC}\b(?:\s+[\w'-]+){{0,3}}?\s+explain(?:s|ed)?\b", _I)
EXCLUDES = re.compile(
    r"\b(?:availability|stock-?outs?)\b(?:\s+[\w'-]+){0,3}?\s+(?:do(?:es)?|did|can)(?:\s*not|n't)\s+(?:\w+\s+)?explain\b",
    _I,
)
CONCLUSIONS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\brather than\s+(?:a\s+|any\s+)?(?:true\s+)?(?:lower|weaker|softer|falling|reduced|higher|stronger)?\s*"
        r"demand\b",
        _I,
    ),
    re.compile(
        r"\b(?:promotion(?:al)?|promo|stock-?out|availability|supply|demand|discount|event)-driven\b", _I
    ),
    re.compile(r"\breflects?\s+(?:the\s+)?(?:recovered|restored|improved|returning|lost)\s+\w+", _I),
    re.compile(r"\b(?:lost (?:sales|demand)|demand (?:was|is|has been) lost)\b", _I),
    re.compile(
        r"\b(?:permanent|lasting|structural)\s+(?:\w+\s+)?(?:change|shift|decline|increase|drop|rise|loss|reduction)\b",
        _I,
    ),
)


def _segments(sentence: str) -> list[str]:
    return [p.strip() for p in SEGMENT.split(sentence) if p and p.strip()]


def _stockout_claims(sentence: str, a: Assessment, c: ExceptionCfg, leading: bool = True) -> list[Found]:
    """Direction statements about the focal store and week against the measured change."""
    out: list[Found] = []
    for seg in _segments(sentence):
        if OTHER_SCOPE.search(seg) or OTHER_PERIOD.search(seg):
            continue  # another place or period: not what the measured change describes
        for pat, says in AVAILABILITY_CLAIMS:
            m = pat.search(seg)
            if m is None:
                continue
            change = a.availability.change
            if change is None:
                out.append(("unsupported_factual_statement", f"availability change not in evidence: '{seg}'"))
                break
            negated = bool(NEGATION.search(m.group("gap") or ""))
            negated |= leading and LEADING_NEGATION.search(seg[: m.start()]) is not None
            if negated:  # "did not rise" is wrong only if a registered-size change happened
                wrong = (
                    change >= c.availability_delta if says == "worsened" else change <= -c.availability_delta
                )
            else:
                wrong = change <= 0 if says == "worsened" else change >= 0
            if wrong:
                out.append(("availability_direction_contradiction", f"'{seg}' vs change {change:+.2f}"))
            break
    return out


def _timing_claims(sentence: str, recs: list[EvidenceRecord], case: InvestigationCase) -> list[Found]:
    if not AVAILABILITY_TOPIC.search(sentence):
        return []
    out: list[Found] = []
    m = WITHIN_WEEK.search(sentence)
    if m:
        out.append(("within_week_timing_unsupported", f"'{m.group(0)}': no day-of-week evidence exists"))
    for pat, metric in ((MORNING, "early_stockout_days"), (AFTERNOON, "late_stockout_days")):
        hit = pat.search(sentence)
        if hit is None:
            continue
        days = [r.value for r in recs if r.metric == metric and r.period_end == case.period_end]
        if not days or days[-1] is None:
            out.append(("unsupported_factual_statement", f"'{hit.group(0)}': {metric} not in evidence"))
        elif days[-1] == 0:
            out.append(("time_of_day_contradiction", f"'{hit.group(0)}' but {metric} = 0"))
    return out


def _about_explaining(rest: str) -> bool:
    """ "No stockout or promotion explains it" says nothing about the amount; "no stockouts, so ..." does."""
    m = EXPLAIN.search(rest)
    return m is not None and re.search(r"\b(so|but|while|and)\b", rest[: m.start()], _I) is None


def _zero_claims(
    sentence: str, a: Assessment, recs: list[EvidenceRecord], case: InvestigationCase
) -> list[Found]:
    """`no stockouts` and `no promotion` mean exactly zero; near zero must be described as such."""
    out: list[Found] = []
    m = ZERO_STOCKOUT.search(sentence)
    if m and _about_explaining(sentence[m.end() :]):
        m = None
    if m and not OTHER_SCOPE.search(sentence[: m.start()][-40:]):
        span = WEEK_SPAN.search(sentence)
        n = 1 if span is None or LATEST.search(sentence) else SPAN[span.group(1).lower()]
        if "material" in m.group(0).lower():
            days = [
                r.value
                for r in recs
                if r.metric == "material_stockout_days" and r.period_end == case.period_end
            ]
            values = [v for v in days if v is not None]
        else:
            values = list(a.availability.weekly_share[-n:])
        if not values:
            out.append(("unsupported_factual_statement", f"'{m.group(0)}': not in evidence"))
        elif max(values) > 0:
            out.append(
                ("zero_claim_contradicted", f"'{m.group(0)}' but the highest value is {max(values):.3f}")
            )
    p = ZERO_PROMOTION.search(sentence)
    if p and not _about_explaining(sentence[p.end() :]) and a.promotion.active_share:
        out.append(
            (
                "zero_claim_contradicted",
                f"'{p.group(0)}' but activity share is {a.promotion.active_share:.2f}",
            )
        )
    return out


def _sign(r: Revision, tol: float) -> int | None:
    if r.absolute is None:
        return None
    return 0 if abs(r.absolute) < tol else (1 if r.absolute > 0 else -1)


def _revision_claims(sentence: str, a: Assessment, tol: float) -> list[Found]:
    """The latest forecast is the next-week one unless the text names the exception week."""
    out: list[Found] = []
    if not FORECAST_TOPIC.search(sentence):
        return out
    unseen = a.next_revision.status == "not_checked"  # only the exception-week versions were gathered
    rev = a.exception_revision if unseen or EXCEPTION_TARGET.search(sentence) else a.next_revision
    label = rev.target.replace("_", " ")
    actual = _sign(rev, tol)
    for seg in _segments(sentence):
        if not FORECAST_TOPIC.search(seg):
            continue  # "sales stepped up" is not a statement about the forecast
        toward = TOWARD.search(seg) is not None
        said = next(
            (
                v
                for pat, v in ((NOT_REVISED, 0), (REVISED_UP, 1), (REVISED_DOWN, -1))
                if pat.search(seg) is not None
            ),
            None,
        )
        if said is None and not toward:
            continue
        if actual is None:
            out.append(("unsupported_factual_statement", f"'{seg}': no {label} revision in evidence"))
        elif said is not None and said != actual:
            out.append(
                ("revision_direction_contradiction", f"'{seg}' vs {label} revision {rev.absolute:+.2f}")
            )
        elif toward and rev.status != "toward_sales":
            out.append(
                ("revision_direction_contradiction", f"'{seg}' but the {label} revision is {rev.status}")
            )
    return out


def _revision_problem(seg: str, rev: Revision, tol: float) -> str | None:
    """What is wrong with one clause if it is about this target week; None if it holds."""
    said = next(
        (
            v
            for pat, v in ((NOT_REVISED, 0), (REVISED_UP, 1), (REVISED_DOWN, -1))
            if pat.search(seg) is not None
        ),
        None,
    )
    label = rev.target.replace("_", " ")
    if said is not None and said != _sign(rev, tol):
        return f"'{seg}' vs {label} revision {rev.absolute:+.2f}"
    if TOWARD.search(seg) is not None and rev.status != "toward_sales":
        return f"'{seg}' but the {label} revision is {rev.status}"
    return None


def _named_weeks(seg: str, a: Assessment) -> list[Revision]:
    exc, nxt = NAMES_EXCEPTION.search(seg) is not None, NAMES_NEXT.search(seg) is not None
    if NAMES_BOTH.search(seg) or (exc and nxt):
        return [a.exception_revision, a.next_revision]
    return [a.exception_revision] if exc else [a.next_revision] if nxt else []


def _revision_claims_by_clause(sentence: str, a: Assessment, tol: float) -> list[Found]:
    """fix6: every clause is checked against the week it names ("both" against both). A clause that names no week holds
    only if it is true for every week in evidence; true for one and false for the other is ambiguous and rejected."""
    out: list[Found] = []
    segs = _segments(JOINED_WEEKS.sub("both weeks", sentence))
    for i, seg in enumerate(segs):
        said = any(p.search(seg) for p in (NOT_REVISED, REVISED_UP, REVISED_DOWN, TOWARD))
        weeks = _named_weeks(seg, a)
        if not said or not (FORECAST_TOPIC.search(seg) or (weeks and FORECAST_TOPIC.search(sentence))):
            continue  # "sales stepped up" is not a statement about the forecast
        if (
            not weeks
        ):  # "For the next week, the forecast moved ..." / "the forecast moved ..., for the next week"
            for near in (segs[i - 1 : i] if i else []) + segs[i + 1 : i + 2]:
                if PERIOD_PHRASE.search(near) and not FORECAST_TOPIC.search(near):
                    weeks = weeks or _named_weeks(near, a)
        named = bool(weeks)
        weeks = weeks or [a.exception_revision, a.next_revision]
        known = [r for r in weeks if r.absolute is not None]
        if not known or (named and len(known) < len(weeks)):
            gone = next(r for r in weeks if r.absolute is None)
            out.append(
                (
                    "unsupported_factual_statement",
                    f"'{seg}': no {gone.target.replace('_', ' ')} revision in evidence",
                )
            )
        wrong = [p for r in known if (p := _revision_problem(seg, r, tol)) is not None]
        if wrong and not named and len(wrong) < len(known):
            out.append(("revision_period_ambiguous", f"no week named, and {wrong[0]}"))
        else:
            out += [("revision_direction_contradiction", p) for p in wrong]
    return out


def _peer_claims(sentence: str, a: Assessment) -> list[Found]:
    out: list[Found] = []
    for seg in _segments(sentence):
        if AVAILABILITY_TOPIC.search(seg):
            continue  # a local availability problem is a different statement from a local sales movement
        m = LOCAL.search(seg) or PEERS_FLAT.search(seg)
        if m is None:
            continue
        if a.peers.status in ("insufficient", "not_checked"):
            out.append(
                ("unsupported_factual_statement", f"'{m.group(0)}': peer evidence is {a.peers.status}")
            )
        elif a.peers.status == "widespread":
            out.append(("peer_evidence_contradiction", f"'{m.group(0)}' but most peers moved the same way"))
    return out


def _conclusions(sentence: str, a: Assessment, case: InvestigationCase, c: ExceptionCfg) -> list[Found]:
    """Causes and demand conclusions need a qualifier; ruling availability out needs evidence that allows it."""
    out: list[Found] = []
    segs = _segments(sentence)
    for seg in segs:
        hedged = HEDGE.search(seg) is not None
        m = next((x for x in (p.search(seg) for p in (*CONCLUSIONS, EXPLAINS)) if x), None)
        if m and not hedged and not NEGATION.search(seg):
            out.append(
                ("unsupported_conclusion_in_free_text", f"'{m.group(0)}' stated without qualification")
            )
        ex = EXCLUDES.search(seg)
        change = a.availability.change
        if ex is None:
            continue
        half = c.availability_sensitivity_share * c.availability_delta
        # sales rose while stockouts fell (recovery), or sales fell while stockouts rose: availability is not ruled out
        if (
            change is None
            or (case.direction == "up" and change <= -half)
            or (case.direction == "down" and change >= half)
        ):
            out.append(
                ("unsupported_conclusion_in_free_text", f"'{ex.group(0)}' is not supported by the evidence")
            )
    return out


def check_text(
    text: str,
    a: Assessment,
    recs: list[EvidenceRecord],
    case: InvestigationCase,
    c: ExceptionCfg,
    leading: bool = True,
    by_clause: bool = True,
) -> list[Found]:
    """Every contradicted or unsupported statement found in the rationale."""
    out: list[Found] = []
    for sentence in SENTENCE.split(text):
        out += _stockout_claims(sentence, a, c, leading)
        out += _timing_claims(sentence, recs, case)
        out += _zero_claims(sentence, a, recs, case)
        read = _revision_claims_by_clause if by_clause else _revision_claims
        out += read(sentence, a, c.revision_unchanged_abs)
        out += _peer_claims(sentence, a)
        out += _conclusions(sentence, a, case, c)
    return out
