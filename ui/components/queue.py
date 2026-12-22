"""Queue table: the exception list used by Overview and Demand Review. One row per exception, every row with its own
Investigate action, so selecting a product always opens that product's case."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import streamlit as st

from components.html import esc, show_html


@dataclass(frozen=True)
class Col:
    key: str
    title: str
    width: float
    align: str = ""  # "r" for numbers
    narrow: bool = False  # lower-priority column, hidden on screens narrower than 1280 px


def deviation_text(pct: float | None) -> str:
    """'▲ +28.4%' / '▼ −0.5%': forecast deviations always carry one decimal (the same precision on every page)."""
    if pct is None:
        return "—"
    arrow = "▲ " if pct > 0 else ("▼ " if pct < 0 else "")
    return arrow + f"{pct:+.1f}%".replace("-", "−")


def cell(text: str, *, cls: str = "", sub: str = "", title: str = "", sub_narrow_only: bool = False) -> str:
    """One table cell; ``sub_narrow_only`` shows the second line only when lower-priority columns are hidden."""
    t = f' title="{esc(title)}"' if title else ""
    s = f"<span class='sub{' qw' if sub_narrow_only else ''}'>{esc(sub)}</span>" if sub else ""
    return f"<div class='q-td {cls}'{t}>{esc(text)}{s}</div>"


def tag(text: str, rank: int | None = None, title: str = "") -> str:
    kind = {1: " mon", 2: " unk"}.get(rank or 0, "")
    t = f' title="{esc(title)}"' if title else ""
    return f"<span class='q-tag{kind}'{t}>{esc(text)}</span>"


def render(key: str, cols: list[Col], rows: list[dict[str, Any]], *, selected: str | None = None,
           pick: Callable[[dict[str, Any]], None] | None = None, open_case: Callable[[dict[str, Any]], None]) -> None:
    """rows: dicts with 'id', 'label' (product), 'arm', and pre-rendered HTML per column key. The first column is the product
    (a button that selects the row when ``pick`` is given), the last is the Investigate action."""
    widths = [c.width for c in cols] + [1.05]
    with st.container(key=f"qt_{key}", gap=None):
        with st.container(key=f"qhead_{key}"):
            h = st.columns(widths, vertical_alignment="center", gap="small")
            for col, c in zip(h, cols, strict=False):
                with col:
                    show_html(f"<div class='q-th {c.align}{' qn' if c.narrow else ''}'>{esc(c.title)}</div>")
        for r in rows:
            on = selected == r["id"]
            with st.container(key=f"qrow_{'on' if on else 'off'}_{key}_{r['id']}"):
                c = st.columns(widths, vertical_alignment="center", gap="small")
                with c[0]:
                    if pick is not None:
                        if st.button(r["label"], key=f"qpick_{key}_{r['id']}", type="tertiary", help=r.get("label_help") or
                                     "Show in the forecast preview"):
                            pick(r)
                    else:
                        show_html(cell(r["label"], cls="id", title=r.get("label_help") or r["label"]))
                for i, col in enumerate(cols[1:], start=1):
                    with c[i]:
                        html = r.get(col.key, "")
                        show_html(f"<div class='qn'>{html}</div>" if col.narrow else html)
                with c[-1]:
                    if st.button("Investigate", key=f"qopen_{key}_{r['id']}", width="stretch",
                                 help=f"Open the investigation for {r['label']}"):
                        open_case(r)
