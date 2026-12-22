"""Small HTML building blocks. Every data value passes through ``esc`` (HTML-escaped, '$' neutralised)."""

from __future__ import annotations

import html as _html
from collections.abc import Iterable

import streamlit as st
from adapters.contract import EvidenceItem
from services import formatting as fmt


def esc(x: object) -> str:
    return _html.escape("" if x is None else str(x)).replace("$", "&#36;")


def show_html(markup: str) -> None:
    # No blank lines inside, so Markdown leaves the HTML block untouched.
    st.markdown("\n".join(line for line in markup.splitlines() if line.strip()), unsafe_allow_html=True)


def badge(text: str, tone: str = "neutral", title: str | None = None) -> str:
    t = f' title="{esc(title)}"' if title else ""
    return f'<span class="badge b-{tone}"{t}>{esc(text)}</span>'


def page_header(title: str, subtitle: str = "", right: str = "") -> None:
    show_html(
        f'<div class="page-head"><div><div class="page-title">{esc(title)}</div>'
        f'<div class="page-sub">{esc(subtitle)}</div></div><div>{right}</div></div>'
    )


def section(title: str, hint: str = "") -> None:
    h = f'<span class="hint">{esc(hint)}</span>' if hint else ""
    show_html(f'<div class="sec">{esc(title)}{h}</div>')


def notice(text_html: str, tone: str = "info") -> None:
    show_html(f'<div class="notice {tone}">{text_html}</div>')


def context_strip(pairs: Iterable[tuple[str, str]]) -> None:
    show_html('<div class="ctx">' + "".join(f"<span>{esc(k)}: <b>{esc(v)}</b></span>" for k, v in pairs) + "</div>")


def kpi(label: str, value: str | None, sub: str = "", available: bool = True) -> str:
    cls = "v" if available and value is not None else "v na"
    v = value if (available and value is not None) else (value or "Not available")
    return (f'<div class="kpi"><div class="l"><span class="lt" title="{esc(label)}">{esc(label)}</span></div><div class="{cls}">{esc(v)}</div>'
            f'<div class="s" title="{esc(sub)}">{esc(sub)}</div></div>')


def kpi_row(tiles: list[str]) -> None:
    show_html('<div class="kpis">' + "".join(tiles) + "</div>")


def empty(title: str, body: str) -> None:
    show_html(f'<div class="empty"><b>{esc(title)}</b><br>{esc(body)}</div>')


TAGS = {
    "OBSERVED FACT": ("Recorded fact", "t-fact"),
    "DERIVED MEASURE": ("Derived measure", "t-fact"),
    "OBSERVED PATTERN": ("Observed pattern", "t-pattern"),
    "PLAUSIBLE EXPLANATION": ("Plausible explanation", "t-plausible"),
    "UNCONFIRMED HYPOTHESIS": ("Unconfirmed hypothesis", "t-hypo"),
    "CONTRADICTING EVIDENCE": ("Contradicting", "t-against"),
    "SIMULATED DECISION": ("Simulated decision", "t-sim"),
}


def _class_key(statement_class: str | None) -> str:
    """'PLAUSIBLE_EXPLANATION', 'plausible explanation' and 'Plausible Explanation' are the same class."""
    return " ".join((statement_class or "").replace("_", " ").replace("-", " ").split()).upper()


def tag(statement_class: str | None) -> str:
    key = _class_key(statement_class)
    label, cls = TAGS.get(key, (key.capitalize(), "t-sim"))
    return f'<span class="tag {cls}">{esc(label.upper())}</span>' if label else ""


def evidence_item(it: EvidenceItem, show_id: bool = False) -> str:
    """One evidence line: measure = value, period, scope."""
    idtxt = f' <span class="mono p">{esc(it.evidence_id)}</span>' if (show_id and it.evidence_id) else ""
    if it.metric is None:
        return f'<div class="ev-item">{esc(it.text)}{idtxt}</div>'
    metric = fmt.metric_label(it.metric)
    if not it.available:
        note = f" ({esc(it.note)})" if it.note else ""
        return f'<div class="ev-item"><span class="m">{esc(metric)}</span>: not available{note}{idtxt}</div>'
    scope = f" · {esc(it.location)}" if it.location else ""
    tgt = f" · for {esc(fmt.period(it.target_period))}" if it.target_period else ""
    note = f' <span class="p">({esc(it.note)})</span>' if it.note else ""
    val = esc((it.value_text or "").replace("-", "\u2212"))
    return (
        f'<div class="ev-item"><span class="m">{esc(metric)}</span> <b>{val}</b> '
        f'<span class="p">{esc(fmt.period(it.period))}{scope}{tgt}</span>{note}{idtxt}</div>'
    )


# ---- redesigned workspace helpers ---------------------------------------------------------------------------------

CLASS_TAGS = {
    # Section 9: observed fact, calculated measure, plausible explanation, unconfirmed hypothesis, missing information.
    "OBSERVED FACT": ("Observed fact", "t-fact"),
    "DERIVED MEASURE": ("Calculated measure", "t-calc"),
    "OBSERVED PATTERN": ("Observed pattern", "t-pattern"),
    "PLAUSIBLE EXPLANATION": ("Plausible explanation", "t-plausible"),
    "UNCONFIRMED HYPOTHESIS": ("Unconfirmed hypothesis", "t-hypo"),
    "CONTRADICTING EVIDENCE": ("Evidence against", "t-against"),
    "SIMULATED DECISION": ("Simulated option", "t-sim"),
    "MISSING": ("Missing information", "t-missing"),
}


def class_tag(statement_class: str | None) -> str:
    key = _class_key(statement_class)
    label, cls = CLASS_TAGS.get(key, (key.capitalize(), "t-fact"))
    return f'<span class="tag {cls}">{esc(label.upper())}</span>' if label else ""


def title(kicker: str, heading: str, sub: str = "") -> None:
    k = f'<div class="kicker">{esc(kicker)}</div>' if kicker else ""
    s = f'<div class="ws-sub">{esc(sub)}</div>' if sub else ""
    show_html(f'{k}<div class="ws-title">{esc(heading)}</div>{s}')


def ev_row(label: str, value: str, meta: str = "", tag_html: str = "", eid: str | None = None) -> str:
    """One evidence line. The evidence identifier is kept as a hover title only; it is listed in Technical details."""
    tip = f' title="Evidence {esc(eid)}"' if eid else ""
    return (
        f'<div class="ev"{tip}><div>{tag_html}</div><div><span class="m">{esc(label)}</span> '
        f'<span class="val">{esc(value)}</span> <span class="p">{esc(meta)}</span></div></div>'
    )


def table(columns: list[tuple[str, str]], rows: list[dict[str, object]], right: tuple[str, ...] = ()) -> str:
    """Plain HTML table; every cell is escaped. columns: (key, header)."""
    head = "".join(f'<th class="{"r" if k in right else ""}">{esc(h)}</th>' for k, h in columns)
    body = "".join(
        "<tr>" + "".join(f'<td class="{"r" if k in right else ""}">{esc(r.get(k, ""))}</td>' for k, _ in columns) + "</tr>"
        for r in rows
    )
    return f'<div class="tblwrap"><table class="tbl"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'
