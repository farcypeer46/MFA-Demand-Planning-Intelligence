"""Consistent number and label formatting. Display only; no business calculation."""

from __future__ import annotations

from datetime import date
from typing import Any

from adapters.contract import EXCEPTION_CODE_LABELS, UNIT_LABELS

DASH = "\u2014"


def pct(x: float | None, decimals: int = 1, signed: bool = False) -> str:
    if x is None:
        return DASH
    if round(x, decimals) == 0:  # never print a signed zero ("−0%")
        return f"{0:.{decimals}f}%"
    s = f"{x:+.{decimals}f}" if signed else f"{x:.{decimals}f}"
    return s.replace("-", "\u2212") + "%"


def pts(x: float | None, decimals: int = 0) -> str:
    if x is None:
        return DASH
    if round(x, decimals) == 0:
        return f"{0:.{decimals}f} pts"
    return f"{x:+.{decimals}f}".replace("-", "\u2212") + " pts"


def num(x: float | None, decimals: int = 2) -> str:
    if x is None:
        return DASH
    return f"{x:,.{decimals}f}".replace("-", "\u2212")


def integer(x: int | float | None) -> str:
    if x is None:
        return DASH
    return f"{int(x):,}"


def usd(x: float | None, decimals: int = 0) -> str:
    if x is None:
        return DASH
    return f"${x:,.{decimals}f}"


def usd_small(x: float | None) -> str:
    if x is None:
        return DASH
    return f"${x:.4f}"


def ratio(x: float | None) -> str:
    if x is None:
        return DASH
    return f"{x:.2f}\u00d7"


def seconds(x: float | None) -> str:
    if x is None:
        return DASH
    return f"{x:.1f} s"


def units(dataset: str) -> str:
    return UNIT_LABELS.get(dataset, "units")


def unit_decimals(dataset: str, x: float | None = None) -> int:
    """Display precision of a sales quantity. M5: whole counts without decimals, fractional values (forecasts are means) with
    one decimal, so a small change never reads as no change. FreshRetailNet normalized units: 2 decimals."""
    if dataset != "M5":
        return 2
    return 0 if x is None or float(x).is_integer() else 1


def units_num(x: float | None, dataset: str) -> str:
    """A sales or forecast quantity at the dataset's display precision, without the unit."""
    if x is None:
        return num(None)
    return num(round(float(x), 1) if dataset == "M5" else x, unit_decimals(dataset, round(float(x), 1) if dataset == "M5" else x))


def evidence_value(value: float | None, text: str | None, dataset: str | None = None) -> str:
    """A recorded evidence value as displayed: M5 unit quantities at the M5 display precision (the recorded text keeps its own
    precision, shown in the evidence record); every other value exactly as recorded."""
    t = (text or "").replace("-", "\u2212")
    if dataset in (None, "M5") and value is not None and t.endswith(" units") and not t.endswith("normalized units"):
        return f"{units_num(value, 'M5')} units"
    return t


def quantity(x: float | None, dataset: str, decimals: int = 2) -> str:
    if x is None:
        return DASH
    return f"{num(x, decimals)} {units(dataset)}"


def period(p: str | None) -> str:
    """'2024-05-08..2024-05-14' -> '8 May – 14 May 2024'."""
    if not p:
        return DASH
    parts = p.replace("/", "..").split("..")
    try:
        a = date.fromisoformat(parts[0])
        if len(parts) == 1 or parts[1] == parts[0]:
            return f"{a.day} {a:%b %Y}"
        b = date.fromisoformat(parts[1])
        if a.year == b.year:
            return f"{a.day} {a:%b} \u2013 {b.day} {b:%b %Y}"
        return f"{a.day} {a:%b %Y} \u2013 {b.day} {b:%b %Y}"
    except ValueError:
        return p


def short_date(d: str | None) -> str:
    if not d:
        return DASH
    try:
        x = date.fromisoformat(d[:10])
        return f"{x.day} {x:%b %Y}"
    except ValueError:
        return d


def product(pid: str) -> str:
    if pid.isdigit():
        return f"Product {pid}"
    return pid.replace("product_", "Product ")


def location(loc: str) -> str:
    if loc.isdigit():
        return f"Store {loc}"
    if loc.startswith("store_"):
        return "Store " + loc[len("store_") :]
    if loc.startswith("state_"):
        return "State " + loc[len("state_") :]
    return loc


def code_labels(codes: tuple[str, ...] | list[str]) -> str:
    return ", ".join(EXCEPTION_CODE_LABELS.get(c, c) for c in codes)


_METRIC_WORDS = {
    "oos": "out-of-stock",
    "pct": "%",
    "4wk": "4-week",
    "lag1": "lag-1",
    "usd": "$",
    "iqr": "IQR",
    "abs": "absolute",
    "promo": "promotion",
}


# Planner wording for registry metric names (same words the backend export uses).
NICE: dict[str, str] = {
    "weekly sales": "Sales that week",
    "baseline weekly sales": "Average weekly sales, 4 weeks before",
    "sales ratio to baseline": "Sales against the 4-week average",
    "forecast lag1": "Forecast for that week",
    "forecast lag2": "Forecast one version earlier",
    "forecast pct error": "Sales against forecast",
    "forecast error": "Forecast error",
    "forecast bias 4wk": "Forecast bias, last 4 weeks",
    "noise band abs pct error": "Usual size of forecast misses",
    "forecast revision pct": "Change between forecast versions",
    "oos share": "Out-of-stock share",
    "oos share baseline": "Usual out-of-stock share",
    "oos share change": "Change in out-of-stock share",
    "material stockout days": "Days mostly out of stock",
    "late stockout days": "Days sold out from midday",
    "early stockout days": "Days out of stock from the morning",
    "sellout shape days": "Days sold out until closing",
    "max consecutive oos hours": "Longest out-of-stock stretch (hours)",
    "weeks with material stockout": "Weeks with major stockouts",
    "first availability drop week": "First week availability fell",
    "first decline week": "First week sales fell",
    "estimated stockout store days": "Estimated empty-shelf store-days",
    "peer count": "Comparable locations",
    "peer median ratio": "Comparable locations against their own average",
    "peer share same direction": "Comparable locations moving 30%+ the same way",
    "peer share oos rise": "Comparable locations with rising out-of-stock time",
    "peer ratio iqr": "Spread among comparable locations",
    "store median ratio": "Other products in the store against their own average",
    "store share same direction": "Other products moving 30%+ the same way",
    "store oos share": "Other products' out-of-stock share",
    "discount depth mean": "Average discount depth",
    "discount depth change": "Change in discount depth",
    "activity share": "Days on promotion",
    "activity share change": "Change in days on promotion",
    "promo field disagreement days": "Days the promotion flag and discount disagree",
    "anomalous discount days": "Days with an unusual discount",
    "holiday days": "Holiday days",
    "event days": "Event days",
    "price cut weeks": "Weeks with a price cut",
    "scenario forecast": "Next-week forecast option",
    "scenario difference vs retain": "Difference from keeping the latest forecast",
    "uncertainty exposure usd": "Uncertainty exposure ($)",
}


def metric_label(metric: str | None) -> str:
    """Card metric names ('oos share change') in planner wording ('Change in out-of-stock share')."""
    if not metric:
        return DASH
    if metric in NICE:
        return NICE[metric]
    words = [_METRIC_WORDS.get(w, w) for w in metric.replace("_", " ").split()]
    s = " ".join(words).replace(" %", " (%)").replace(" $", " ($)")
    return s[:1].upper() + s[1:]


def week_end(p: str | None) -> str:
    """Last day of a period ('2024-05-08..2024-05-14' -> '14 May 2024')."""
    if not p:
        return DASH
    last = p.replace("/", "..").split("..")[-1]
    try:
        d = date.fromisoformat(last)
    except ValueError:
        return p
    return f"{d.day} {d:%b %Y}"


def humanize(code: str | None) -> str:
    if not code:
        return DASH
    s = code.replace("_", " ")
    return s[:1].upper() + s[1:]


def metric_value(item_value_text: str | None, unit: str | None) -> str:
    if item_value_text is None:
        return "not available"
    return item_value_text.replace("-", "\u2212")


# ---- contract 1.1 labels (taken from definitions.json when the source provides it) ----------------------------------

REVIEW_FALLBACK = {
    "pending_review": "Pending review", "reviewed_no_change": "Reviewed - no change",
    "information_requested": "Further information required", "adjustment_proposed": "Adjustment proposed",
    "escalated": "Escalated", "not_applicable": "Not part of the plan",
}


def review_label(code: str | None, definitions: dict[str, Any] | None = None) -> str:
    """Planner-facing wording of a review_status code; empty means 'Not available'."""
    if not code:
        return "Not available"
    labels = (definitions or {}).get("review_status") or REVIEW_FALLBACK
    return str(labels.get(code, REVIEW_FALLBACK.get(code, code.replace("_", " ").capitalize())))


def class_label(raw: str | None) -> str:
    """'3 Material, with a specific check' -> 'Material, with a specific check' (the number is the class order)."""
    if not raw:
        return ""
    head, _, rest = raw.partition(" ")
    return rest if head.isdigit() and rest else raw


def class_rank(raw: str | None) -> int:
    head = (raw or "").partition(" ")[0]
    return int(head) if head.isdigit() else 0
