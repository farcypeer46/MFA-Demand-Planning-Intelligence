"""Development-only preview of the Planning Copilot (not part of the main app's navigation).

    cd ui
    MFA_UI_EXPORT_DIR=<export dir> .venv/bin/streamlit run copilot/preview_app.py --server.port 8510
    # live AI (optional): MFA_COPILOT_LIVE=1 and Anthropic credentials in the server environment (see copilot/README.md)
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st  # noqa: E402
from components import theme  # noqa: E402
from services import provider as src  # noqa: E402

from copilot.component import render_copilot  # noqa: E402
from copilot.data import DataContext  # noqa: E402

st.set_page_config(page_title="MFA Copilot preview (development)", layout="wide")
theme.apply()
res = src.active()
st.caption("Development preview · Planning Copilot · not the main application")
if res.status != "ok" or res.provider is None:
    st.error("No valid data source. Set MFA_UI_EXPORT_DIR to a backend UI export.")
    st.stop()
dc = DataContext(res.provider, res.supplement, res.source.label if res.source else "")
mode = st.sidebar.radio("Host context", ["Workspace (no case selected)", "Investigation page (case selected)"], key="pv_mode")
if mode.startswith("Investigation"):
    ds = st.sidebar.selectbox("Dataset", [d for d in ("M5", "FRN") if d in dc.datasets()], key="pv_ds")
    cases = [(e.product_id, e.location_id) for e in dc.exceptions(ds)]
    pick = st.sidebar.selectbox("Case", cases, format_func=lambda c: f"{c[0]} · {c[1]}", key="pv_case")
    left, right = st.columns([1.2, 1])
    with left:
        st.subheader(f"{pick[0]} · {pick[1]}")
        st.caption("Host page content would be here.")
    with right:
        render_copilot(dc, dataset=ds, product_id=pick[0], location_id=pick[1], key="pv_inv")
else:
    _, mid, _ = st.columns([0.15, 1, 0.15])
    with mid:
        render_copilot(dc, key="pv_ws")
