"""Planning Copilot in the workspace: one entry point (Ask Copilot), one right-side panel, one chat surface.

The Copilot itself is the isolated package ``copilot`` (phase4-live-copilot) and is called only through its documented
interface, ``copilot.component.render_copilot``. When that package is not installed, pages fall back to the existing
fixed-rule assistant, so two chat interfaces are never shown side by side. Live AI is decided by the Copilot's own runtime
configuration (MFA_COPILOT_LIVE, off by default); nothing here enables it or reads credentials.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from components import shell

KEY_OPEN = "cp_panel_open"
PANEL_RATIO = (2.35, 1)  # about 360 px for the panel at 1440 px; about 330-420 px from 1280 to 1920 px


def available() -> bool:
    return shell.copilot_available()


def render(*, dataset: str | None, product_id: str | None = None, location_id: str | None = None,
           investigation_id: str | None = None, key: str) -> bool:
    """Mount the Copilot for the given context. Returns False (and draws nothing) when the package is unavailable.

    ``investigation_id`` is optional: an exception without a recorded investigation still gets every analytical question the
    Copilot supports, and nothing dereferences a missing investigation."""
    if not available():
        return False
    from copilot.component import render_copilot

    with st.container(key=f"cp_panel_{key}"):
        render_copilot(dataset=dataset, product_id=product_id or None, location_id=location_id or None,
                       investigation_id=investigation_id or None, key=key)
    return True


def _toggle() -> None:
    st.session_state[KEY_OPEN] = not st.session_state.get(KEY_OPEN, False)


def toggle_button(key: str) -> None:
    """The Ask Copilot button of a page header (drawn only when the Copilot is available)."""
    if not available():
        return
    is_open = bool(st.session_state.get(KEY_OPEN, False))
    st.button("Close Copilot" if is_open else "Ask Copilot", key=f"cp_toggle_{key}", on_click=_toggle,
              type="secondary" if is_open else "primary", icon=":material/close:" if is_open else ":material/forum:")


def workspace(*, dataset: str | None, product_id: str | None = None, location_id: str | None = None, key: str) -> Any:
    """The page body container: the full width, or the page plus the Copilot panel on the right when it is open."""
    if not (available() and st.session_state.get(KEY_OPEN, False)):
        return st.container()
    body, panel = st.columns(list(PANEL_RATIO), gap="small")
    with panel:
        render(dataset=dataset, product_id=product_id, location_id=location_id, key=key)
    return body
