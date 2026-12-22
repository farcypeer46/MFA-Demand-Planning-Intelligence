"""Source-quote check for the Signal Agent: every extracted field needs a verbatim quote from the email."""

from __future__ import annotations

import re


def normalize(text: str) -> str:
    """Collapse whitespace and normalize quotes/dashes; matching stays verbatim otherwise (case-sensitive)."""
    t = text.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    t = t.replace("\u2013", "-").replace("\u2014", "-")
    return re.sub(r"\s+", " ", t).strip()


def is_verbatim(quote: str | None, source: str) -> bool:
    """True if `quote` is a non-trivial substring of `source` after whitespace normalization."""
    if not quote or len(normalize(quote)) < 2:
        return False
    return normalize(quote) in normalize(source)
