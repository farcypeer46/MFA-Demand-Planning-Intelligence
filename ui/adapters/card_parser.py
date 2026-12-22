"""Parse the committed Phase 3 decision-card Markdown back into structured records.

The cards were rendered by ``mfa/investigation/cards.py::render_markdown``. Every number on a card was rendered from
a verified evidence record, so parsing the card recovers exactly the values the planner saw. Nothing is recomputed.

Format facts relied on (from the renderer):
- one card line per finding, built from that finding's supporting evidence ids, in order, joined with "; ";
- one "against <finding>:" line per finding that cites contradicting evidence, in finding order, then
  "against the action:" built from the action's contradicting ids;
- an item is ``metric = value[ for target T], period[ [location]][ (note)]`` or ``metric: not available (note)``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from adapters.contract import EvidenceItem, Fact, Finding, Recommendation

_HEADER = re.compile(
    r"^\*\*(?P<product>.+?) at (?P<location>.+?)\*\*, week (?P<period>\S+) "
    r"\(investigated (?P<inv>[\d-]+)\)\. Exception codes: (?P<codes>[^.]+)\. "
    r"Priority (?P<prio>[\d,]+(?:\.\d+)?) \((?P<basis>.+)\)\.$"
)
_RECO = re.compile(
    r"^\*\*Recommended next step:\*\* (?P<step>.+?)\. Owner: (?P<owner>.+?)\. "
    r"Approval required: (?P<appr>yes|no)\. Review: (?P<review>.+?)\. Would change if: (?P<changes>.+)\.$"
)
_STATUS = re.compile(r"^\*\*Status:\*\* (?P<status>\S+) \((?P<rest>.+)\)\.$")
_FACT = re.compile(r"^- \*\*(?P<label>.+?)\*\* \((?P<cls>[A-Z ]+)\): (?P<text>.+)$")
_FACT_NA = re.compile(r"^- \*\*(?P<label>.+?)\*\*: not available$")
_EXPL = re.compile(r"^- (?P<cls>OBSERVED PATTERN|PLAUSIBLE EXPLANATION|UNCONFIRMED HYPOTHESIS): (?P<finding>[^:]+): (?P<items>.*)$")
_AGAINST = re.compile(r"^- against (?P<finding>[^:]+): (?P<items>.*)$")
# a metric name may be followed by a short definition in parentheses (cards from ruleset fix2 on)
_ITEM_NA = re.compile(r"^(?P<metric>[a-z0-9 ]+?)(?: \([^)]*\))?: not available(?: \((?P<note>.*)\))?$")
_ITEM = re.compile(
    r"^(?P<metric>[a-z0-9 ]+?)(?: \([^)]*\))? = (?P<val>.+?)(?: for target (?P<target>\d{4}-\d{2}-\d{2}(?:\.\.\d{4}-\d{2}-\d{2})?))?, "
    r"(?P<period>\d{4}-\d{2}-\d{2}(?:\.\.\d{4}-\d{2}-\d{2})?)(?: \[(?P<loc>[^\]]+)\])?(?: \((?P<note>.+)\))?$"
)
_VALUE = re.compile(r"^(?P<num>[+-]?[\d,]*\.?\d+)(?P<suffix>x|%| pts)?(?: (?P<unit>.+))?$")
_GROUP = re.compile(r"^Regional group (?P<gid>\S+): (?P<n>\d+) member cases")

# computed status followed by its evidence: "<status>: item; item" (ruleset fix2 on)
_STATUS_FACT = re.compile(r"^(?P<status>[^=]+?): (?P<items>[a-z0-9 ]+(?: \([^)]*\))? = .+)$")

SECTION_FACTS = "**Facts and measures**"
SECTION_EXPL = "**Possible explanations**"
SECTION_AGAINST = "**Evidence against**"
SECTION_MISSING = "**What we do not know**"
SECTION_ALTS = "**Alternatives for next week"
RATIONALE_PREFIX = "**Rationale (verified free text):** "


def split_items(text: str) -> list[str]:
    """Split a card line on '; ' that is not inside parentheses (notes may contain '; ')."""
    out: list[str] = []
    depth = 0
    buf: list[str] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if depth == 0 and text.startswith("; ", i):
            out.append("".join(buf).strip())
            buf = []
            i += 2
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        out.append(tail)
    return out


def _period_bounds(period: str | None) -> tuple[str | None, str | None]:
    if not period:
        return None, None
    if ".." in period:
        a, b = period.split("..", 1)
        return a, b
    return period, period


def parse_item(text: str, statement_class: str | None = None) -> EvidenceItem:
    """Parse one rendered evidence item. Unparseable text is kept verbatim with no value (never guessed)."""
    t = text.strip()
    m = _ITEM_NA.match(t)
    if m:
        return EvidenceItem(
            text=t,
            metric=m.group("metric"),
            note=m.group("note"),
            available=False,
            statement_class=statement_class,
        )
    m = _ITEM.match(t)
    if not m:
        return EvidenceItem(text=t, statement_class=statement_class)
    val_text = m.group("val")
    value: float | None = None
    unit: str | None = None
    vm = _VALUE.match(val_text)
    if vm:
        value = float(vm.group("num").replace(",", ""))
        suffix = vm.group("suffix")
        if suffix == "x":
            unit = "ratio"
        elif suffix == "%":
            unit = "percent"
        elif suffix == " pts":
            unit = "points"
        else:
            unit = vm.group("unit") or "count"
    period = m.group("period")
    start, end = _period_bounds(period)
    return EvidenceItem(
        text=t,
        metric=m.group("metric"),
        value_text=val_text,
        value=value,
        unit=unit,
        period=period,
        period_start=start,
        period_end=end,
        target_period=m.group("target"),
        location=m.group("loc"),
        note=m.group("note"),
        statement_class=statement_class,
    )


@dataclass
class ParsedCard:
    investigation_id: str = ""
    notice: str | None = None
    product: str = ""
    location: str = ""
    period: str = ""
    investigated_on: str | None = None
    exception_codes: tuple[str, ...] = ()
    priority: float | None = None
    priority_basis: str | None = None
    recommendation: Recommendation | None = None
    status: str = ""
    status_detail: str = ""
    facts: list[Fact] = field(default_factory=list)
    explanations: list[tuple[str, str, list[EvidenceItem]]] = field(default_factory=list)  # (class, finding, items)
    against: list[tuple[str, list[EvidenceItem]]] = field(default_factory=list)  # (finding or "the action", items)
    missing: list[str] = field(default_factory=list)
    alternatives: list[EvidenceItem] = field(default_factory=list)
    rationale: str | None = None
    group_note: str | None = None
    unparsed_lines: list[str] = field(default_factory=list)


def parse_card(md: str) -> ParsedCard:
    card = ParsedCard()
    section = ""
    for raw in md.splitlines():
        line = raw.rstrip()
        if not line:
            continue
        if line.startswith("### "):
            card.investigation_id = line[4:].strip()
            continue
        if line.startswith("> "):
            card.notice = line[2:].strip()
            continue
        if line.startswith(RATIONALE_PREFIX):
            card.rationale = line[len(RATIONALE_PREFIX) :].strip()
            continue
        gm = _GROUP.match(line)
        if gm:
            card.group_note = f"Part of regional group {gm.group('gid')} ({gm.group('n')} member cases)."
            continue
        if line.startswith("**") and not line.startswith("**Recommended") and not line.startswith("**Status"):
            hm = _HEADER.match(line)
            if hm:
                card.product = hm.group("product")
                card.location = hm.group("location")
                card.period = hm.group("period")
                card.investigated_on = hm.group("inv")
                card.exception_codes = tuple(c.strip() for c in hm.group("codes").split(","))
                card.priority = float(hm.group("prio").replace(",", ""))
                card.priority_basis = hm.group("basis")
                continue
            for marker in (SECTION_FACTS, SECTION_EXPL, SECTION_AGAINST, SECTION_MISSING, SECTION_ALTS):
                if line.startswith(marker):
                    section = marker
                    break
            else:
                card.unparsed_lines.append(line)
            continue
        rm = _RECO.match(line)
        if rm:
            card.recommendation = Recommendation(
                label=rm.group("step"),
                owner=rm.group("owner"),
                approval_required=rm.group("appr") == "yes",
                review=rm.group("review"),
                changes_if=rm.group("changes"),
            )
            continue
        sm = _STATUS.match(line)
        if sm:
            card.status = sm.group("status")
            card.status_detail = sm.group("rest")
            continue
        if section == SECTION_FACTS:
            fm = _FACT.match(line)
            if fm:
                cls = fm.group("cls").strip()
                sf = _STATUS_FACT.match(fm.group("text"))
                if sf:
                    card.facts.append(Fact(fm.group("label"), cls, EvidenceItem(text=sf.group("status"), statement_class=cls)))
                    card.facts += [Fact(fm.group("label"), cls, parse_item(x, cls)) for x in split_items(sf.group("items"))]
                    continue
                card.facts.append(Fact(fm.group("label"), cls, parse_item(fm.group("text"), cls)))
                continue
            fna = _FACT_NA.match(line)
            if fna:
                card.facts.append(Fact(fna.group("label"), "", None))
                continue
        elif section == SECTION_EXPL:
            em = _EXPL.match(line)
            if em:
                cls = em.group("cls")
                items = [parse_item(x) for x in split_items(em.group("items"))]
                card.explanations.append((cls, em.group("finding").strip(), items))
                continue
        elif section == SECTION_AGAINST:
            if line == "- none found by the checks that ran":
                continue
            am = _AGAINST.match(line)
            if am:
                items = [parse_item(x, "CONTRADICTING EVIDENCE") for x in split_items(am.group("items"))]
                card.against.append((am.group("finding").strip(), items))
                continue
        elif section == SECTION_MISSING:
            if line.startswith("- "):
                card.missing.append(line[2:].strip())
                continue
        elif section == SECTION_ALTS:
            if line.startswith("- "):
                body = line[2:].strip()
                if body != "not available":
                    card.alternatives.append(parse_item(body, "SIMULATED DECISION"))
                continue
        card.unparsed_lines.append(line)
    return card


def findings_from_card(card: ParsedCard) -> list[Finding]:
    """Pair each explanation with its 'against' line (same finding label), keeping the card's order."""
    against = {f: items for f, items in card.against if f != "the action"}
    return [
        Finding(label=f, assessment=cls, supporting=tuple(items), contradicting=tuple(against.get(f, [])))
        for cls, f, items in card.explanations
    ]


def action_contradicting(card: ParsedCard) -> list[EvidenceItem]:
    for f, items in card.against:
        if f == "the action":
            return items
    return []
