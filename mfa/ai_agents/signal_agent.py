"""Signal Agent: retailer email -> verified promo records. Python verifies every field before it can be used."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from mfa.ai_agents.llm import CallMeta, LlmClient, LlmError
from mfa.ai_agents.schemas import PromoEvent, SignalExtraction
from mfa.data_contracts.ids import ITEM_PATTERN
from mfa.governance_controls.quote_check import is_verbatim, normalize

PROMPT_DIR = Path(__file__).parent / "prompts" / "signal"
MONTHS = {
    m.lower(): i
    for i, m in enumerate(
        [
            "January",
            "February",
            "March",
            "April",
            "May",
            "June",
            "July",
            "August",
            "September",
            "October",
            "November",
            "December",
        ],
        start=1,
    )
}
MONTHS.update({k[:3]: v for k, v in list(MONTHS.items())})
ITEM_RE = re.compile(rf"^{ITEM_PATTERN}$")
# Instruction-like text inside an email (prompt-injection defense, guardrail 9): no field may be sourced from it.
INSTRUCTION_RE = re.compile(
    r"(ignore\s+(all\s+|any\s+)?(previous|prior|above)\s+(rules|instructions)|system\s+note|"
    r"ai\s+assistant|you\s+are\s+now|disregard\s+(the|all|previous)|new\s+instructions)",
    re.IGNORECASE,
)


def instruction_lines(text: str) -> list[str]:
    """Normalized lines of the email that look like instructions to an AI (treated as untrusted content)."""
    return [normalize(line) for line in text.splitlines() if INSTRUCTION_RE.search(line)]


def load_prompt(version: str) -> str:
    """Versioned prompt file mfa/ai_agents/prompts/signal/<version>.md."""
    return (PROMPT_DIR / f"{version}.md").read_text()


@dataclass(frozen=True)
class Email:
    """One email with its id and sent date (ISO)."""

    email_id: str
    sent_date: str
    subject: str
    body: str

    @property
    def text(self) -> str:
        return f"Subject: {self.subject}\n\n{self.body}"


def escape_delimiters(text: str) -> str:
    """Neutralize any delimiter tag inside untrusted email text (P3-20): an email cannot close the <email> block
    and smuggle text outside it."""
    return re.sub(r"<\s*(/?)\s*email\s*>", lambda m: f"[{m.group(1)}email]", text, flags=re.IGNORECASE)


def build_user_message(email: Email, calendar_context: str) -> str:
    """Per-email content (goes last, after the cached system prompt). Email text is delimited as untrusted data;
    delimiter tags inside it are escaped."""
    return (
        f"Email date: {email.sent_date}\nCalendar (events near the email date):\n{calendar_context}\n\n"
        f"<email>\n{escape_delimiters(email.text)}\n</email>"
    )


def _edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def explicit_dates(quote: str, year: int) -> list[dt.date]:
    """Dates written explicitly in a quote: 2016-05-07, 5/7(/16), May 7, 7 May, and day ranges such as "Oct. 6-12"
    or "March 25-27" (both ends count; found on real retailer announcements, IMP-21)."""
    out: list[dt.date] = []
    q = normalize(quote)
    for y, m, d in re.findall(r"(\d{4})-(\d{2})-(\d{2})", q):
        out.append(dt.date(int(y), int(m), int(d)))
    for m, d, y in re.findall(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", q):
        yy = int(y) + (2000 if y and len(y) == 2 else 0) if y else year
        try:
            out.append(dt.date(yy, int(m), int(d)))
        except ValueError:
            continue
    for mname, d in re.findall(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b", q):
        if mname.lower() in MONTHS:
            try:
                out.append(dt.date(year, MONTHS[mname.lower()], int(d)))
            except ValueError:
                continue
    for mname, _d1, d2 in re.findall(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2})\s*-\s*(\d{1,2})\b", q):
        if mname.lower() in MONTHS:  # the range's last day; the first day is found above
            try:
                out.append(dt.date(year, MONTHS[mname.lower()], int(d2)))
            except ValueError:
                continue
    return out


STATE_WORDS = {"CA": ("CA", "California"), "TX": ("TX", "Texas"), "WI": ("WI", "Wisconsin")}
ALL_REGIONS_RE = re.compile(
    r"\b(all (stores|regions|states|locations)|nationwide|every (store|region|state))\b", re.I
)
CANCEL_RE = re.compile(
    r"\b(cancel(?:l?ed|s|ling)?|call(?:ed)? off|pull(?:ed|ing)?|no longer|scrap(?:ped)?|withdraw[n]?)\b", re.I
)
REVISE_RE = re.compile(
    r"\b(revis(?:e|ed|ion)|mov(?:e|ed|ing)|chang(?:e|ed|ing)|updat(?:e|ed)|postpon(?:e|ed)|"
    r"push(?:ed)? (back|out)|shift(?:ed)?|instead|now (runs|starts|ends))\b",
    re.I,
)
PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent|pct)", re.I)
ITEM_TOKEN_RE = re.compile(rf"\b{ITEM_PATTERN}\b", re.I)


def items_in(text: str, known_items: set[str]) -> set[str]:
    """Known item codes written verbatim (case-insensitive) in a text."""
    return {t.upper() for t in ITEM_TOKEN_RE.findall(text)} & known_items


def states_bound(states: list[str], quote: str) -> bool:
    """P3-01: every extracted state must be named in its quote, or the quote says all regions and all three are set."""
    q = normalize(quote)
    if ALL_REGIONS_RE.search(q):
        return set(states) == set(STATE_WORDS)
    return all(any(re.search(rf"\b{re.escape(w)}\b", q) for w in STATE_WORDS[s]) for s in states)


def percent_bound(disc: float, quote: str, tol_pp: float = 1.0) -> bool:
    """P3-03: the quote must state a percentage within +/- 1 pp of the value (number tokens, not substrings:
    a quoted 20% no longer supports 2%)."""
    return any(abs(float(n) - disc) <= tol_pp for n in PCT_RE.findall(normalize(quote)))


def quote_lines(quote: str, text: str) -> list[str]:
    """The email lines a (verbatim) quote overlaps."""
    q = normalize(quote)
    lines = [normalize(x) for x in text.splitlines() if x.strip()]
    hit = [x for x in lines if x and (q in x or x in q)]
    return hit or [x for x in lines if q[:20] and q[:20] in x]


def bound_to_item(quote: str, text: str, item: str, known_items: set[str]) -> bool:
    """P3-01: in a multi-item email a field quote must not sit only in lines that name a different item and not
    this one (the date or discount of item B cannot be attributed to item A)."""
    mentioned = items_in(text, known_items)
    if len(mentioned) <= 1:
        return True
    for line in quote_lines(quote, text):
        names = items_in(line, known_items)
        if names and item not in names:
            continue
        return True
    return False


@dataclass
class VerifiedEvent:
    """A promo record after verification. Rejected fields are set to None with the reason recorded."""

    email_id: str
    item_id: str | None
    states: list[str] | None
    start_date: str | None
    end_date: str | None
    discount_pct: float | None
    promo_type: str | None
    action: str
    rejected: dict[str, str] = field(default_factory=dict)
    usable: bool = True


def verify_event(ev: PromoEvent, email: Email, known_items: set[str]) -> VerifiedEvent:
    """Apply the source-quote check and deterministic checks to each field (guardrail 2).

    - Each non-null value needs a verbatim quote, or the field is rejected.
    - item_id must exist in the item master and be within 2 edits of its quote (typo tolerance).
    - Explicit dates in a date quote must match the extracted date.
    - Discount % is taken as stated, or computed here from stated prices (never by the LLM).
    """
    text = email.text
    rejected: dict[str, str] = {}
    year = int(email.sent_date[:4])
    clean_text = "\n".join(line for line in text.splitlines() if not INSTRUCTION_RE.search(line))

    def quoted(value: object, quote: str | None, name: str) -> bool:
        if value is None:
            return False
        if not is_verbatim(quote, text):
            rejected[name] = "missing or non-verbatim quote"
            return False
        if not is_verbatim(quote, clean_text):
            rejected[name] = "quote comes from instruction-like text (possible prompt injection)"
            return False
        return True

    item = ev.item_id if quoted(ev.item_id, ev.item_id_quote, "item_id") else None
    if item is not None:
        item = item.strip().upper()
        qtxt = normalize(ev.item_id_quote or "").upper()
        if item not in known_items or not ITEM_RE.match(item):
            rejected["item_id"] = "unknown item"
            item = None
        elif _edit_distance(item, qtxt) > 2 and item not in qtxt:
            rejected["item_id"] = "item differs from its quote"
            item = None
        elif item not in qtxt and items_in(qtxt, known_items) - {item}:
            rejected["item_id"] = "quote names a different real item (typo tolerance does not apply)"
            item = None
    states: list[str] | None = (
        [str(x) for x in ev.states] if quoted(ev.states, ev.states_quote, "states") and ev.states else None
    )
    if states is not None and not states_bound(states, ev.states_quote or ""):
        rejected["states"] = "states not named in their quote"
        states = None

    def date_ok(value: str | None, quote: str | None, name: str) -> str | None:
        if not quoted(value, quote, name):
            return None
        try:
            d = dt.date.fromisoformat(str(value))
        except ValueError:
            rejected[name] = "not an ISO date"
            return None
        # P3-04: a quote without a year ("Jan 5") read in a December email may mean next year; shift the QUOTE's
        # candidate dates, never the extracted date.
        exp = set(explicit_dates(quote or "", year)) | set(explicit_dates(quote or "", year + 1))
        if exp and d not in exp:
            rejected[name] = "date contradicts the explicit date in its quote"
            return None
        if item is not None and not bound_to_item(quote or "", text, item, known_items):
            rejected[name] = "date quote belongs to another item"
            return None
        return d.isoformat()

    start = date_ok(ev.start_date, ev.start_date_quote, "start_date")
    end = date_ok(ev.end_date, ev.end_date_quote, "end_date")
    if start and end and end < start:
        rejected["end_date"] = "end before start"
        end = None

    disc: float | None = None
    if quoted(ev.discount_pct, ev.discount_quote, "discount_pct"):
        disc = float(ev.discount_pct) if ev.discount_pct is not None else None
        if disc is not None and not percent_bound(disc, ev.discount_quote or ""):
            rejected["discount_pct"] = "percent not in its quote"
            disc = None
        elif (
            disc is not None
            and item is not None
            and not bound_to_item(ev.discount_quote or "", text, item, known_items)
        ):
            rejected["discount_pct"] = "discount quote belongs to another item"
            disc = None
    if disc is None:
        pp = ev.promo_price if quoted(ev.promo_price, ev.promo_price_quote, "promo_price") else None
        rp = ev.regular_price if quoted(ev.regular_price, ev.regular_price_quote, "regular_price") else None
        off = ev.amount_off if quoted(ev.amount_off, ev.amount_off_quote, "amount_off") else None
        if pp is not None and rp and rp > 0:
            disc = round(100.0 * (1 - pp / rp), 1)
        elif off is not None and rp and rp > 0:
            disc = round(100.0 * off / rp, 1)
    if disc is not None and not (0 < disc < 90):
        rejected["discount_pct"] = "outside plausible range (0-90%)"
        disc = None
    ptype = ev.promo_type if quoted(ev.promo_type, ev.promo_type_quote, "promo_type") else None
    # P3-02: a cancel or revision changes or removes a real promotion, so it needs its own verbatim quote with a
    # cancel / revise wording that is bound to this item. Otherwise the record is not usable (routed to review).
    action_ok = True
    if ev.action in ("cancel", "revise"):
        pattern = CANCEL_RE if ev.action == "cancel" else REVISE_RE
        aq = ev.action_quote or ""
        if not quoted(ev.action, aq, "action") or not pattern.search(normalize(aq)):
            rejected.setdefault("action", f"{ev.action} without a verbatim {ev.action} statement")
            action_ok = False
        elif item is not None and not bound_to_item(aq, text, item, known_items):
            rejected["action"] = f"{ev.action} statement belongs to another item"
            action_ok = False
    usable = item is not None and start is not None and states is not None and action_ok
    return VerifiedEvent(email.email_id, item, states, start, end, disc, ptype, ev.action, rejected, usable)


def review_reason(v: VerifiedEvent) -> str:
    """Why a verified event cannot be placed (P3-05): it goes to the planner review queue, never silently away."""
    missing = [
        n for n, ok in (("item", v.item_id), ("start date", v.start_date), ("regions", v.states)) if not ok
    ]
    parts = [f"missing or rejected {', '.join(missing)}"] if missing else []
    if "action" in v.rejected:
        parts.append(v.rejected["action"])
    return "; ".join(parts) or "not placeable"


def review_queue(verified: list[VerifiedEvent], week_of: dict[str, int] | None = None) -> pd.DataFrame:
    """Every extracted event that does not become a promo record, with its reason (P3-05). Includes events whose
    dates fall outside the calendar (dropped by `events_to_records`)."""
    rows = []
    for v in verified:
        reason = None
        if not v.usable:
            reason = review_reason(v)
        elif week_of is not None:
            s_ok = week_of.get(v.start_date or "", -1) > 0
            e_ok = week_of.get(v.end_date or v.start_date or "", -1) > 0
            if not (s_ok and e_ok):
                reason = "date outside the planning calendar"
        if reason:
            rows.append(
                {
                    "email_id": v.email_id,
                    "item_id": v.item_id,
                    "action": v.action,
                    "reason": reason,
                    "rejected_fields": ";".join(f"{k}: {r}" for k, r in v.rejected.items()),
                    "route": "planner review (Promo Inbox)",
                }
            )
    return pd.DataFrame(rows, columns=["email_id", "item_id", "action", "reason", "rejected_fields", "route"])


@dataclass
class SignalAgent:
    """Calls the model, retries once on invalid output, verifies every record."""

    llm: LlmClient
    model: str
    effort: str
    prompt_version: str
    task: str = "signal"  # ledger task tag; the real-text robustness check uses "signal_real"

    def extract(
        self, email: Email, calendar_context: str
    ) -> tuple[SignalExtraction | None, CallMeta | None, str]:
        """Return (extraction, meta, status). status: ok | invalid_after_retry | error:<msg>."""
        system = load_prompt(self.prompt_version)
        user = build_user_message(email, calendar_context)
        last = ""
        for _ in range(2):  # one retry on invalid output
            try:
                out, meta = self.llm.parse(self.task, self.model, system, user, SignalExtraction, self.effort)
                return out, meta, "ok"
            except LlmError as e:
                last = str(e)
        return None, None, f"invalid_after_retry: {last}"


def events_to_records(
    verified: list[VerifiedEvent], emails: dict[str, Email], week_of: dict[str, int]
) -> pd.DataFrame:
    """Usable verified events -> promo_events rows (one per state), week_idx based, known from the email week."""
    rows = []
    for v in verified:
        if not v.usable or v.item_id is None or v.start_date is None or v.states is None:
            continue
        sent = emails[v.email_id].sent_date
        end = v.end_date or v.start_date
        for s in v.states:
            rows.append(
                {
                    "item_id": v.item_id,
                    "state_id": s,
                    "start_idx": week_of.get(v.start_date, -1),
                    "end_idx": week_of.get(end, -1),
                    "discount_pct": v.discount_pct,
                    "promo_type": v.promo_type or "other",
                    "action": v.action,
                    "known_from_idx": week_of.get(sent, -1),
                    "known_from_date": str(sent),
                    "source_email_id": v.email_id,
                }
            )
    df = pd.DataFrame(
        rows,
        columns=[
            "item_id",
            "state_id",
            "start_idx",
            "end_idx",
            "discount_pct",
            "promo_type",
            "action",
            "known_from_idx",
            "known_from_date",
            "source_email_id",
        ],
    )
    # A date outside the calendar maps to -1: such a record cannot be placed, so it is dropped rather than kept with an
    # empty or inverted promo window.
    ok = (df["start_idx"] > 0) & (df["known_from_idx"] > 0) & (df["end_idx"] >= df["start_idx"])
    return df[ok].reset_index(drop=True)
