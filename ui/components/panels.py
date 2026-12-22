"""Shared workspace components: chart cards, legends, status badges for tables, and the compact empty state.

Every page uses these so charts, legends, table statuses and empty states look and behave the same."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import streamlit as st

from components.html import esc, show_html

# Planner-facing status words for tables (the column header carries the subject, so the words stay short).
INVESTIGATION_WORDS = {"Investigation available": "Available", "AI investigation": "AI investigation",
                       "Exception details only": "Sales data only"}
INVESTIGATION_COLORS = {"Available": "#DCEBE5", "AI investigation": "#DDE8F3", "Sales data only": "#ECEFF1"}
REVIEW_COLORS = {"Pending": "#ECEFF1", "Reviewed - no change": "#DCEBE5", "Adjustment proposed": "#DDE8F3",
                 "Escalated": "#F7E7C6", "Further information required": "#F7E7C6"}


def review_word(label: str | None) -> str:
    """Short review status for a table cell: "Pending review" -> "Pending"; other backend labels as defined."""
    s = (label or "").strip()
    return s[: -len(" review")] if s.lower().endswith(" review") else (s or "Not available")


def investigation_word(label: str) -> str:
    return INVESTIGATION_WORDS.get(label, label)


def badge_column(label: str, values: list[str], colors: dict[str, str], help_text: str = "", width: Any = None) -> Any:
    """A read-only table column that shows each status as a coloured label (values are one-item lists)."""
    options = list(dict.fromkeys([*colors, *values]))
    return st.column_config.MultiselectColumn(label, options=options, color=[colors.get(o, "#ECEFF1") for o in options],
                                              help=help_text or None, width=width)


def legend(items: list[tuple[str, str]], title: str = "") -> str:
    """Compact legend. items: (swatch class, label); swatch classes: ln a (actual line), ln f (forecast dash), bd (interval),
    rl (marker), sq s3 / sq ctx (bar colours)."""
    return ("<div class='ov-legend'>" + "".join(
        f"<span{(' title=' + chr(34) + esc(title) + chr(34)) if title and cls == 'bd' else ''}><i class='{cls}'></i>{esc(lab)}</span>"
        for cls, lab in items) + "</div>")


FORECAST_LEGEND = [("ln a", "Actual sales"), ("ln f", "Forecast"), ("bd", "P10–P90 interval"), ("rl", "Exception week")]


@contextmanager
def chart_card(key: str, kicker: str, heading: str, sub: str = "", legend_html: str = "") -> Iterator[None]:
    """One chart container: kicker (what kind of view), heading, one-line context, legend, then the chart."""
    with st.container(key=f"chart_{key}"):
        show_html(f"<div class='cc-k'>{esc(kicker)}</div><div class='panel-t'>{esc(heading)}</div>"
                  + (f"<div class='panel-s cc-s' title=\"{esc(sub)}\">{esc(sub)}</div>" if sub else "") + legend_html)
        yield


def empty_state(title: str, body: str = "", extra: str = "") -> None:
    """The one compact empty state: a title line, an optional supporting line."""
    show_html(f"<div class='es'><div class='es-t'>{esc(title)}</div>" + (f"<div class='es-b'>{esc(body)}</div>" if body else "")
              + (f"<div class='es-b'>{esc(extra)}</div>" if extra else "") + "</div>")
