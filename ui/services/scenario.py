"""What-if scenario arithmetic for one forecast value. Display only: nothing here is written anywhere.

One engine serves both the scenario panel and the investigation assistant, so a number quoted in a chat answer is
always the number the panel shows. Calculations keep full precision; rounding happens only when formatting.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

SCENARIO_LABEL = "Scenario only · Forecast unchanged"
PCT_MIN, PCT_MAX = -100.0, 200.0  # allowed adjustment range, percent
ABS_MAX_FACTOR = 100.0  # a custom forecast above 100x the reference is treated as an entry error


@dataclass(frozen=True)
class Reference:
    """A forecast value the planner can compare against (latest forecast, previous version, last observed sales)."""

    key: str
    label: str
    value: float | None
    unit: str
    period: str | None
    source: str  # where the value comes from, in plain words
    evidence_id: str | None = None  # the recorded evidence row, where the value came from one


@dataclass(frozen=True)
class Scenario:
    base: float
    value: float
    abs_change: float
    pct_change: float | None  # None when the base is zero
    method: str  # "percent" or "absolute" or "reference"
    pct_input: float | None = None


class ScenarioError(ValueError):
    """The requested scenario cannot be computed; the message is shown to the planner."""


def _finite(x: float | None, what: str) -> float:
    if x is None:
        raise ScenarioError(f"The {what} is not available for this case.")
    try:
        v = float(x)
    except (TypeError, ValueError) as exc:
        raise ScenarioError(f"The {what} is not a number.") from exc
    if not math.isfinite(v):
        raise ScenarioError(f"The {what} is not a finite number.")
    return v


def by_percent(base: float | None, pct: float | None) -> Scenario:
    """Adjust a reference forecast by a signed percentage (−20 means 20% lower)."""
    b = _finite(base, "reference forecast")
    p = _finite(pct, "percentage")
    if b < 0:
        raise ScenarioError("The reference forecast is negative, so a percentage change is not meaningful.")
    if not PCT_MIN <= p <= PCT_MAX:
        raise ScenarioError(f"Use an adjustment between {PCT_MIN:+.0f}% and {PCT_MAX:+.0f}%.")
    value = b * (1 + p / 100)
    return Scenario(base=b, value=value, abs_change=value - b, pct_change=p if b else None, method="percent", pct_input=p)


def by_value(base: float | None, value: float | None, method: str = "absolute") -> Scenario:
    """Replace the reference forecast with a specific quantity."""
    b = _finite(base, "reference forecast")
    v = _finite(value, "custom forecast")
    if v < 0:
        raise ScenarioError("A forecast quantity cannot be negative.")
    if b > 0 and v > ABS_MAX_FACTOR * b:
        raise ScenarioError("That value is more than 100 times the reference forecast; check the entry.")
    pct = (v - b) / b * 100 if b else None
    return Scenario(base=b, value=v, abs_change=v - b, pct_change=pct, method=method)


def fmt_qty(x: float, decimals: int = 2) -> str:
    return f"{x:,.{decimals}f}".replace("-", "\u2212")


def fmt_signed(x: float, decimals: int = 2, suffix: str = "") -> str:
    if abs(x) < 0.5 * 10**-decimals:
        return f"0{'.' + '0' * decimals if decimals else ''}{suffix}"
    s = f"{x:+,.{decimals}f}{suffix}"
    return s.replace("-", "\u2212")


def describe(s: Scenario, unit: str) -> str:
    """One sentence, consistent with the panel: value, signed change in units and in percent."""
    pct = "" if s.pct_change is None else f" ({fmt_signed(s.pct_change, 1, '%')})"
    return (
        f"{fmt_qty(s.value)} {unit} against {fmt_qty(s.base)}: a change of "
        f"{fmt_signed(s.abs_change, 3)} {unit}{pct}."
    )


# ---- parsing requests from the assistant -------------------------------------------------------------------------

_DOWN = r"(?:reduce|reduc|lower|decrease|cut|drop|down|less|minus|shrink|trim)"
_UP = r"(?:increase|raise|lift|up|more|plus|grow|boost|add)"
_PCT = r"(\d+(?:\.\d+)?)\s*(?:%|percent|per cent|pct)"


@dataclass(frozen=True)
class ScenarioRequest:
    kind: str  # "percent", "absolute", "reference", "ambiguous"
    pct: float | None = None
    value: float | None = None
    reference: str | None = None


def parse_request(text: str) -> ScenarioRequest | None:
    """Recognise a what-if request. Returns None when the text is not a scenario request."""
    t = text.lower()
    if re.search(r"last week'?s? sales|last observed|use (the )?sales|actual sales of last week", t):
        return ScenarioRequest("reference", reference="last_sales")
    if re.search(r"(keep|use|retain|stay with|go back to|revert to)\s+(the\s+)?previous (forecast|version)", t):
        return ScenarioRequest("reference", reference="previous")
    if re.search(r"(keep|retain|leave|hold)\s+(the\s+)?(latest|current) forecast|unchanged", t) and re.search(r"what if|scenario|simulate|if i|if we", t):
        return ScenarioRequest("reference", reference="latest")
    m = re.search(_PCT, t)
    if m:
        pct = float(m.group(1))
        before = t[: m.start()]
        after = t[m.end() :]
        window = before[-40:] + " " + after[:20]
        if re.search(r"[-−]\s*$", before) or re.search(_DOWN, window):
            return ScenarioRequest("percent", pct=-pct)
        if re.search(r"\+\s*$", before) or re.search(_UP, window):
            return ScenarioRequest("percent", pct=pct)
        return ScenarioRequest("ambiguous", pct=pct)
    m = re.search(r"(?:forecast|it|to|of|at|use)\s+(?:to\s+|of\s+|at\s+)?(\d+(?:\.\d+)?)\s*(?:units|normalized units)?\b", t)
    if m and re.search(r"what if|scenario|simulate|if i|if we|set", t):
        return ScenarioRequest("absolute", value=float(m.group(1)))
    return None
