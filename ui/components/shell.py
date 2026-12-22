"""Workspace shell: the persistent sidebar (logo, Planning and Resources) and the compact page header."""

from __future__ import annotations

from typing import Any

import streamlit as st
import streamlit.components.v1 as components
from services import labels as lb
from services import provider, state

from components import brand
from components.html import esc, show_html

PLANNING = (  # (page key, label, icon)
    ("overview", "Overview", ":material/space_dashboard:"),
    ("inbox", "Demand Review", ":material/table_rows:"),
    ("investigation", "AI Investigation", ":material/troubleshoot:"),
    ("decisions", "Decision Center", ":material/fact_check:"),
)
RESOURCES = (
    ("library", "Investigation Library", ":material/library_books:"),
    ("about", "About & Methodology", ":material/info:"),
    ("help", "Help", ":material/help:"),
)


def _link(key: str, label: str, icon: str, active: str) -> None:
    with st.container(key="nav_active" if key == active else f"nav_{key}"):
        params = None
        if key == "investigation" and state.get(state.KEY_CASE):
            params = state.case_params(state.get(state.KEY_CASE), state.get(state.KEY_ARM))
        st.page_link(state.page(key), label=label, icon=icon, query_params=params)


def sidebar(active: str) -> None:
    res = provider.current()
    with st.sidebar:
        show_html("<style>[data-testid='stSidebar'] .st-key-nav_brand [data-testid='stPageLink'] a::before {"
                  f"content:''; width:26px; height:26px; flex:0 0 26px; margin-right:8px; background:url('{brand.logo_data_uri()}') "
                  "center/contain no-repeat;}</style>")
        with st.container(key="nav_brand"):
            st.page_link(state.page("overview"), label="MFA", help="Monthly Forecast Assistant: Planning Overview")
        show_html('<div class="nav-sub">Monthly Forecast Assistant</div>')
        show_html('<div class="nav-group">Planning</div>')
        for key, label, icon in PLANNING:
            _link(key, label, icon, active)
        show_html('<div class="nav-group">Resources</div>')
        for key, label, icon in RESOURCES:
            _link(key, label, icon, active)
        show_html(status_html(res))
    _close_menu_on_phone(active)


# On a phone-width screen the sidebar is an overlay menu; Streamlit keeps it open after a page link is tapped. This closes it
# once per page shown (the frame is re-created only when the page changes), and never on wider screens. Browser-only: it
# sends nothing anywhere.
_CLOSE_MENU = """<script>
(function () {
  var w = window.parent; if (!w || w.innerWidth >= %d) return;
  var d = w.document, sb = d.querySelector('[data-testid="stSidebar"]');
  if (!sb || sb.getAttribute('data-collapsed') !== 'false') return;
  var b = d.querySelector('[data-testid="stSidebarCollapseButton"] button') || d.querySelector('[data-testid="stSidebarCollapseButton"]');
  if (b) b.click();
})();
</script><!-- page: %s -->"""
PHONE_MAX_WIDTH = 768


def _close_menu_on_phone(active: str) -> None:
    with st.container(key="nav_autoclose"):
        components.html(_CLOSE_MENU % (PHONE_MAX_WIDTH, esc(active)), height=0)


def copilot_available() -> bool:
    """True when the live Copilot package (phase4-live-copilot, ``copilot.component.render_copilot``) is installed here."""
    import importlib.util

    try:
        return importlib.util.find_spec("copilot.component") is not None
    except (ImportError, ValueError):
        return False


def copilot_runtime() -> tuple[bool, str]:
    """(live, plain reason) from the Copilot's own runtime: its configuration and its provider's availability check.

    Nothing here reads, prints or logs a credential: the provider reports only whether a client could be configured."""
    if not copilot_available():
        return False, "Copilot not installed"
    from copilot.component import _provider
    from copilot.config import CopilotConfig
    from copilot.providers.base import PLAIN_REASON

    cfg = CopilotConfig.from_env()
    prov = _provider(cfg)
    reason = prov.availability() if prov is not None else "disabled"
    if reason is None:
        return True, f"live AI on · {cfg.model}"
    return False, PLAIN_REASON.get(reason, "Live AI is unavailable.").rstrip(".")


def status_html(res: Any) -> str:
    """Compact runtime indicators for the sidebar footer: data source, Copilot mode, investigations. Details in tooltips."""
    src = res.source.label if res is not None and res.source is not None else "None"
    data_tone = "ok" if res is not None and res.kind == "backend" else "info"
    data_word = ({"backend": "Planning export", "package": "Data package", "committed": "Recorded evidence"}.get(res.kind, "None")
                 if res is not None else "None")
    if res is not None and getattr(res.provider, "synthetic", False):
        data_word, data_tone, src = "SYNTHETIC data", "info", lb.SYNTHETIC_BANNER
    if copilot_available():
        live, why = copilot_runtime()
        cp_word, cp_tone = ("Live", "ok") if live else ("Offline", "neutral")
        cp_tip = (f"{why}. Every number comes from the planning data and is checked." if live
                  else f"{why}. Answers are calculated by code from the planning data.")
    else:
        cp_word, cp_tone, cp_tip = "Fixed rules", "neutral", "The Planning Copilot is not installed; the fixed-rule assistant answers."
    rows = [("Data", data_word, data_tone, f"Data source: {src}"), ("Copilot", cp_word, cp_tone, cp_tip),
            ("Investigations", "Recorded", "info", "AI investigations are replays of recorded runs; nothing is generated live.")]
    return ('<div class="nav-foot">' + "".join(
        f'<div class="nf-row" title="{esc(tip)}" tabindex="0" aria-label="{esc(k)}: {esc(v)}. {esc(tip)}"><span>{esc(k)}</span>'
        f'<b><span class="dot {tone}"></span>{esc(v)}</b></div>' for k, v, tone, tip in rows) + "</div>")


def ai_status() -> tuple[str, str]:
    """(short status, full reason) of the AI that actually runs here, from the runtime state (never a fixed claim)."""
    if not copilot_available():
        return "Assistant: fixed rules", "The Planning Copilot is not installed in this workspace."
    live, why = copilot_runtime()
    if live:
        return f"Copilot: {why}", "Live AI words the answers; every number comes from the planning data and is checked."
    return "Copilot: live AI off · answers by code", f"{why}. Every Copilot answer is calculated from the planning data."


def chips_html(chips: list[tuple[str, str]], cls: str = "") -> str:
    return "".join(f'<span class="ov-chip {cls}">{esc(k)} <b>{esc(v)}</b></span>' if k else f'<span class="ov-chip {cls}">{esc(v)}</span>'
                   for k, v in chips)


PLANNING_PAGES = frozenset({"overview", "inbox", "investigation", "decisions"})


def synthetic_banner(active: str) -> None:
    """On a planning page of a SYNTHETIC package: the one-line notice that the data is not M5 observations."""
    if active in PLANNING_PAGES and provider.synthetic():
        show_html(f'<div class="notice syn">{esc(lb.SYNTHETIC_BANNER)}.</div>')


def page_header(active: str, title: str, chips: list[tuple[str, str]] | None = None, sub: str = "",
                copilot_key: str | None = None) -> None:
    """Sidebar and one compact header row: page title, context chips and, when available, the Ask Copilot button."""
    sidebar(active)
    html = (f'<div class="ph"><div class="ws-title">{esc(title)}</div><div class="ph-chips">{chips_html(chips or [])}</div></div>'
            + (f'<div class="ws-sub">{esc(sub)}</div>' if sub else ""))
    if copilot_key and copilot_available():
        from components import copilot_panel

        left, right = st.columns([6, 1.15], vertical_alignment="top", gap="small")
        with left:
            show_html(html)
        with right, st.container(horizontal=True, horizontal_alignment="right"):
            copilot_panel.toggle_button(copilot_key)
    else:
        show_html(html)
    synthetic_banner(active)  # below the title row, so page titles sit at one height with or without it


def header(active: str, dataset: str | None = None, period: str | None = None, extra: str = "") -> None:
    """Sidebar plus an optional one-line context (kept for pages that need no title row)."""
    sidebar(active)
    bits = []
    if dataset:
        bits.append(f"<span>Data <b>{esc(provider.planning_label() if dataset == 'M5' else 'FreshRetailNet')}</b></span>")
    if period:
        bits.append(f"<span>Period <b>{esc(period)}</b></span>")
    if extra:
        bits.append(extra)
    if bits:
        show_html('<div class="ctxline">' + "".join(bits) + "</div>")
