"""Monthly Forecast Assistant (MFA) — Streamlit entry point.

Launch from the ui/ directory (so ui/.streamlit/config.toml applies):  .venv/bin/streamlit run app.py
Data source: see services/provider.py (MFA_UI_EXPORT_DIR, MFA_UI_DATA_PACKAGE, MFA_UI_TRACKB_EXTRACT).
"""

from __future__ import annotations

import streamlit as st

st.set_page_config(page_title="Monthly Forecast Assistant (MFA)", page_icon="assets/mark.svg", layout="wide",
                   initial_sidebar_state="expanded")

from components import theme  # noqa: E402
from components.html import esc, notice, show_html, title  # noqa: E402
from services import provider, state  # noqa: E402
from views import about, decisions, help_page, inbox, investigation, landing, library, overview  # noqa: E402

theme.apply()

PAGES = {  # forecast accuracy and AI verification live under About & Methodology
    "overview": st.Page(overview.render, title="Overview", url_path="overview", default=True),  # the app opens here
    "landing": st.Page(landing.render, title="Product introduction", url_path="intro"),  # optional introduction
    "inbox": st.Page(inbox.render, title="Demand Review", url_path="demand-review"),
    "investigation": st.Page(investigation.render, title="AI Investigation", url_path="investigation"),
    "decisions": st.Page(decisions.render, title="Decision Center", url_path="decisions"),
    "library": st.Page(library.render, title="Investigation Library", url_path="library"),
    "help": st.Page(help_page.render, title="Help", url_path="help"),
    "about": st.Page(about.render, title="About & Methodology", url_path="about"),
}
state.register_pages(PAGES)
nav = st.navigation(list(PAGES.values()), position="hidden")
state.sync_from_url()
res = provider.active()

if res.status == "invalid" and res.source is not None:
    title("Data source rejected", "The backend export does not meet the interface contract",
          "Nothing from it is displayed, and no other data is substituted automatically.")
    kind = "incompatible schema version" if res.source.incompatible_version else "contract violations"
    notice(f"<b>The {esc(res.source.label.lower())} was not loaded ({esc(kind)}).</b> Fix the export, or choose another source below.", "bad")
    with st.expander(f"Problems found ({len(res.problems)})", expanded=True):
        for p in res.problems:
            show_html(f"<div class='subtle'>• {esc(p)}</div>")
    others = [s for s in res.sources if s.status == "ok"]
    for s in others:
        if st.button(f"Show {s.label.lower()} instead", key=f"use_{s.kind}"):
            st.session_state[provider.CHOICE_KEY] = s.kind
            st.rerun()
    if not others:
        notice("No other valid source is available.", "warn")
    st.stop()

if res.status != "ok" or res.provider is None:
    title("Data unavailable", "No data source could be read", "")
    notice("<br>".join(esc(p) for p in res.problems) or "No data source is available.", "bad")
    st.stop()

try:
    nav.run()  # Streamlit's rerun/stop signals derive from BaseException and pass through untouched
except Exception:
    notice("<b>This view could not be displayed.</b> The data needed for it may be incomplete. Use Help → Reset demonstration, "
           "or return to Demand Review.", "bad")
    st.page_link(PAGES["inbox"], label="Open Demand Review", icon=":material/table_rows:")
