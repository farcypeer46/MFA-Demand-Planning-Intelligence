"""Start page: a minimal product landing. Brand, headline, one action into the workspace and an illustrative visual.

No data, metrics or technical detail here; AI and data disclosures live in the workspace and investigation pages."""

from __future__ import annotations

import streamlit as st
from components import brand, theme
from components.html import esc, show_html
from services import state

HEADLINE = ("Anticipate demand.", "Make informed decisions.")
SUBTITLE = "An AI-powered demand planning and investigation platform."
DEMO_LABEL = "Demo mode · recorded data, no live AI calls"


def render() -> None:
    theme.hide_sidebar()
    show_html('<div class="lp-page"></div>')  # marker: start-page-only styles apply (theme.CSS, :has(.lp-page))
    show_html(f'<div class="lp-brand">{brand.logo_html(30)}<span>MFA</span></div>')
    with st.container(key="lp_hero"):
        left, right = st.columns([1.08, 0.92], gap="large", vertical_alignment="center")
        with left:
            show_html('<div class="hero-title">' + "".join(f"<span>{esc(line)}</span>" for line in HEADLINE) + "</div>"
                      f'<div class="hero-body">{esc(SUBTITLE)}</div>')
            with st.container(key="lp_cta"):
                if st.button("Explore workspace", type="primary", key="cta_workspace"):
                    st.switch_page(state.page("overview"))
        with right:
            show_html(f'<div class="lp-visual">{brand.HERO_SVG}</div>')
    show_html(f'<div class="lp-demo">{esc(DEMO_LABEL)}</div>')
