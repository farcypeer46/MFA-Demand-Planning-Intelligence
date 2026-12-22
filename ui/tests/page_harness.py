"""AppTest harness: the real page set and navigation of app.py, opened on the page named in session state."""

import os
import sys

import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from components import theme
from services import provider, state
from views import about, decisions, help_page, inbox, investigation, landing, library, overview

theme.apply()
target = st.session_state.get("_harness_page", "overview")
views = {"landing": landing, "overview": overview, "inbox": inbox, "investigation": investigation, "decisions": decisions,
         "library": library, "help": help_page, "about": about}
pages = {k: st.Page(v.render, title=k, url_path=k, default=(k == target)) for k, v in views.items()}
state.register_pages(pages)
nav = st.navigation(list(pages.values()), position="hidden")
state.sync_from_url()
res = provider.active()
if res.provider is None:
    st.error("no provider: " + res.status)
else:
    nav.run()
