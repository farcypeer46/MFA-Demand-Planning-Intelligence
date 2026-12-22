"""SQL citation check: every number in an agent finding must cite a query_id whose re-run result contains it."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from mfa.governance_controls.sql_guard import ReadOnlySql, SqlRejected


@dataclass(frozen=True)
class CitationCheck:
    """Result of verifying one cited number."""

    value: float
    query_id: str
    supported: bool
    reason: str


def _numbers(rows: list[tuple[object, ...]]) -> list[float]:
    out = []
    for r in rows:
        for v in r:
            if isinstance(v, bool):
                continue
            if isinstance(v, (int, float)) and not (isinstance(v, float) and math.isnan(v)):
                out.append(float(v))
    return out


@dataclass(frozen=True)
class CitationIdentity:
    """What a cited row must belong to (ADR-032, P3-13): the exception's item, region and week window."""

    item_id: str | None = None
    state_id: str | None = None
    week_lo: int | None = None
    week_hi: int | None = None


def _row_matches_identity(cols: list[str], row: tuple[object, ...], ident: CitationIdentity) -> bool:
    """A row is attributable to the exception if every identity column it carries matches. A row that carries no
    identity column (an aggregate) is attributable only if the query itself filtered on the identity, which the
    caller checks via `query_filters_identity`."""
    d = {c.lower(): v for c, v in zip(cols, row, strict=False)}
    if ident.item_id is not None and "item_id" in d and d["item_id"] != ident.item_id:
        return False
    if ident.state_id is not None and "state_id" in d and d["state_id"] != ident.state_id:
        return False
    w = d.get("week_idx")
    if w is not None and isinstance(w, (int, float)):
        if ident.week_lo is not None and w < ident.week_lo:
            return False
        if ident.week_hi is not None and w > ident.week_hi:
            return False
    return True


def query_filters_identity(sql_text: str, ident: CitationIdentity) -> bool:
    """True when an aggregate query restricts itself to the exception's item (and region, if given)."""
    s = sql_text.replace('"', "'")
    ok = ident.item_id is None or f"'{ident.item_id}'" in s
    return ok and (ident.state_id is None or f"'{ident.state_id}'" in s)


def _value_in(v: float, value: float, tolerance: float) -> bool:
    if float(value).is_integer() and float(v).is_integer():
        return v == value
    return abs(v - value) <= tolerance * max(abs(v), 1e-9)


def verify_citation(
    sql: ReadOnlySql, value: float, query_id: str, tolerance: float, identity: CitationIdentity | None = None
) -> CitationCheck:
    """Re-run the cited query and check the value appears (exact for integers, relative tolerance for floats).

    With `identity` (P3-13), the value must sit in a row attributable to the exception: a row of another item,
    region or a week outside the window does not support it, and a bare aggregate supports it only if the query
    filtered on the exception's item and region."""
    original = sql.log.get(query_id)
    if original is None:
        return CitationCheck(value, query_id, False, "unknown query_id (fabricated citation)")
    try:
        rerun = sql.run(original.sql)
    except SqlRejected as e:
        return CitationCheck(value, query_id, False, f"re-run rejected: {e}")
    found_elsewhere = False
    for row in rerun.rows:
        nums = _numbers([row])
        if not any(_value_in(v, value, tolerance) for v in nums):
            continue
        if identity is None:
            return CitationCheck(value, query_id, True, "match")
        carries = {c.lower() for c in rerun.columns} & {"item_id", "state_id", "week_idx"}
        if not _row_matches_identity(rerun.columns, row, identity):
            found_elsewhere = True
            continue
        if not carries and not query_filters_identity(original.sql, identity):
            found_elsewhere = True
            continue
        return CitationCheck(
            value, query_id, True, "match in a row of the exception's item, region and window"
        )
    if found_elsewhere:
        return CitationCheck(
            value, query_id, False, "value found only in rows of another item, region or period"
        )
    return CitationCheck(value, query_id, False, "value not found in re-run result")


# Numbers written in free text: skip digits inside identifiers (HOBBIES_1_158, q_0420b152c3, h1, v2).
_NUM_RE = re.compile(r"(?<![A-Za-z_\d.])\d[\d,]*(?:\.\d+)?(?![A-Za-z_\d])")


def text_numbers(text: str) -> list[str]:
    """Numeric tokens as written (unsigned; '236-246' gives 236 and 246; commas allowed as thousands separators)."""
    return [m.group(0).rstrip(",") for m in _NUM_RE.finditer(text)]


def _matches(token: str, value: float, tolerance: float, as_percent: bool = False) -> bool:
    """A written number matches a known value if it equals the value rounded to the decimals shown or is within the
    float tolerance. The x100 reading (0.37 -> 37) is allowed only when the claim writes the token as a percent and
    the value is a ratio in [-1, 1] (P3-13: 12 units no longer matches a value of 0.12)."""
    n = float(token.replace(",", ""))
    decimals = len(token.split(".")[1]) if "." in token else 0
    half_step = 0.5 * 10 ** (-decimals) + 1e-9
    cands = [abs(value)] + ([abs(value) * 100] if as_percent and abs(value) <= 1.0 else [])
    return any(abs(n - v) <= half_step or abs(n - v) <= tolerance * max(v, 1e-9) for v in cands)


def verify_claim_text(
    claim: str, known_values: list[float], sql_texts: list[str], tolerance: float
) -> list[str]:
    """Return the numbers in an evidence claim that nothing supports (empty list = claim passes).

    A number is supported if it matches a known value (the caller passes the cited values, every number in the re-run
    results of the cited queries, and the exception row the agent was given) or a literal in the SQL of a cited query
    (a query parameter such as a week range). Anything else, such as a ratio the model computed itself, is an uncited
    number and blocks the finding (guardrail 4).
    """
    literals = {t.replace(",", "") for s in sql_texts for t in text_numbers(s)}
    bad = []
    for m in _NUM_RE.finditer(claim):
        tok = m.group(0).rstrip(",")
        if tok.replace(",", "") in literals:
            continue
        pct = bool(re.match(r"\s*(%|percent|pct\b)", claim[m.end() :], re.I))
        if any(_matches(tok, v, tolerance, pct) for v in known_values):
            continue
        bad.append(tok)
    return bad


def cited_result_numbers(sql: ReadOnlySql, query_ids: list[str]) -> list[float]:
    """Every number in the re-run results of the cited queries (unknown or rejected queries contribute nothing;
    `verify_citation` already blocks those)."""
    out: list[float] = []
    for qid in dict.fromkeys(query_ids):
        original = sql.log.get(qid)
        if original is None:
            continue
        try:
            out += _numbers(sql.run(original.sql).rows)
        except SqlRejected:
            continue
    return out
