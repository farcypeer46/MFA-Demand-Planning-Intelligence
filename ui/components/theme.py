"""Visual system: design tokens and one stylesheet. Font: the operating system's UI font (no external font requests)."""

from __future__ import annotations

import streamlit as st

# ---- tokens --------------------------------------------------------------------------------------------------
BG = "#F5F7F7"  # light neutral gray
SURFACE = "#FFFFFF"
SUBTLE_BG = "#EFF3F2"
INK = "#202B2A"  # primary text
INK_2 = "#647370"  # secondary text
ACCENT = "#286858"  # deep forest teal: brand, links, active state, primary actions
ACCENT_BG = "#E6F0EC"
ACCENT_LINE = "#C7DDD6"
LINE = "#DFE5E2"
LINE_2 = "#ECF0EE"

# Chart series, validated with the dataviz palette validator (light, surface #FFFFFF). Green/orange sit in the CVD
# warning band, so every chart also encodes the series with line style (forecast dashed) and a legend.
SERIES_1 = "#1B8A69"  # observed sales / focal
SERIES_2 = "#C9762F"  # forecast / comparison
SERIES_3 = "#4C63B6"  # third series
CONTEXT = "#A7B0B4"  # context gray (not a categorical slot)
BAR_MUTED = "#D5DCDF"

# Status (always shown with a text label, never colour alone); amber and red only for genuine warnings.
OK, OK_BG = "#286858", "#E6F0EC"
WARN, WARN_BG = "#8A5A12", "#FFF6E5"
BAD, BAD_BG = "#B42318", "#FDECEA"
INFO, INFO_BG = "#2B5C8A", "#EAF1F8"
SYN, SYN_BG = "#6B5300", "#FFF8DD"

SANS = '-apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, "Helvetica Neue", Arial, sans-serif'
# Type scale (px) and spacing scale used by the stylesheet: title 24/600, section 16/600, card 14/600, body 14, secondary 12-13,
# KPI 25/600, table 13, buttons 13.5. Spacing 4 / 8 / 12 / 16 / 24 / 32. Radius 8 (controls 6).

CSS = f"""
<style>
:root {{ --bg:{BG}; --surface:{SURFACE}; --ink:{INK}; --ink2:{INK_2}; --accent:{ACCENT}; --line:{LINE}; }}
html, body, [data-testid="stAppViewContainer"] {{ background:{BG}; color:{INK}; font-family:{SANS}; }}
[data-testid="stAppViewContainer"] * {{ font-variant-numeric: tabular-nums; }}
.block-container {{ padding: 18px 24px 32px 24px !important; max-width: 1680px; }}
/* Denser default rhythm for the analytical workspace (Streamlit defaults to 1rem gaps and tall controls). */
[data-testid="stMain"] [data-testid="stVerticalBlock"] {{ gap: 16px; }}
/* Streamlit pulls every Markdown block up by 1rem to cancel a trailing paragraph margin. HTML-only blocks have no such margin,
   so the pull made the next element overlap them (sidebar headings, KPI strip over charts). Keep those blocks in normal flow. */
[data-testid="stMarkdownContainer"]:not(:has(> p, > ul, > ol, > blockquote, > pre, > table, > h1, > h2, > h3, > h4, > h5, > h6)) {{
  margin-bottom: 0 !important; }}
[data-testid="stMain"] [data-testid="stHorizontalBlock"] {{ gap: 14px; }}
[data-testid="stMain"] .stSelectbox [data-baseweb="select"] > div, [data-testid="stMain"] .stMultiSelect [data-baseweb="select"] > div,
[data-testid="stMain"] .stTextInput input {{ min-height: 36px; font-size: 13.5px; }}
[data-testid="stMain"] .stTextInput [data-baseweb="input"] {{ min-height: 36px; }}
[data-testid="stMain"] [data-testid="stWidgetLabel"] p {{ font-size: 12.5px; font-weight: 600; color:{INK_2}; }}
[data-testid="stMain"] [data-testid="stWidgetLabel"] {{ margin-bottom: 2px; min-height: 0; }}
header[data-testid="stHeader"] {{ background: transparent; pointer-events: none; }}
header[data-testid="stHeader"] button {{ pointer-events: auto; }}
[data-testid="stToolbar"] {{ pointer-events: none; }} [data-testid="stToolbar"] button {{ pointer-events: auto; }}
/* The toolbar holds the sidebar toggle (needed on phones); only its other actions are hidden. */
[data-testid="stToolbarActions"], [data-testid="stAppDeployButton"], [data-testid="stDecoration"], [data-testid="stStatusWidget"],
[data-testid="stMainMenu"] {{ display:none !important; }}
p, li, label {{ line-height: 1.5; }}
[data-testid="stAppViewContainer"] :where(p, li, label, input, textarea, button, td, th, div, h1, h2, h3, h4, h5, h6) {{ font-family: {SANS}; }}
a:focus-visible, button:focus-visible, [tabindex]:focus-visible {{ outline: 2px solid {ACCENT}; outline-offset: 2px; border-radius: 6px; }}
h1, h2, h3, h4 {{ font-family:{SANS}; color:{INK}; letter-spacing: -0.005em; }}
a {{ color:{ACCENT}; }}
*:focus-visible {{ outline: 2px solid {ACCENT} !important; outline-offset: 2px !important; }}
@media (prefers-reduced-motion: reduce) {{ * {{ animation: none !important; transition: none !important; scroll-behavior: auto !important; }} }}

/* ---- sidebar ---- */
[data-testid="stSidebar"] {{ background:{SURFACE}; border-right: 1px solid {LINE}; min-width: 224px !important; max-width: 224px !important; }}
[data-testid="stSidebarContent"] {{ padding-left: 8px !important; padding-right: 8px !important; }}
[data-testid="stSidebarUserContent"] {{ padding: 0.2rem 8px 16px 8px !important; }}  /* room for the longest label: About & Methodology */
[data-testid="stSidebar"] [data-testid="stPageLink"] a p, [data-testid="stSidebar"] [data-testid="stPageLink"] a span:has(> div > p) {{ white-space: nowrap; overflow: visible; text-overflow: clip; }}
[data-testid="stSidebarHeader"] {{ height: 2.2rem; min-height: 2.2rem; padding-top: .4rem; }}
[data-testid="stSidebar"] [data-testid="stPageLink"] a {{ border-radius: 6px; padding: 0 10px; margin: 0; min-height: 34px; display:flex; align-items:center; }}
[data-testid="stSidebar"] [data-testid="stPageLink"] a p {{ font-size: 14px !important; font-weight: 600; color:{INK_2}; }}
[data-testid="stSidebar"] [data-testid="stPageLink"] a span[data-testid="stIconMaterial"] {{ color:{INK_2}; }}
[data-testid="stSidebar"] [data-testid="stPageLink"] a:hover {{ background:{SUBTLE_BG}; }}
[data-testid="stSidebar"] .st-key-nav_active [data-testid="stPageLink"] a {{ background:{ACCENT_BG}; box-shadow: inset 3px 0 0 {ACCENT}; }}
[data-testid="stSidebar"] .st-key-nav_active [data-testid="stPageLink"] a p,
[data-testid="stSidebar"] .st-key-nav_active [data-testid="stPageLink"] a span[data-testid="stIconMaterial"] {{ color:{ACCENT} !important; }}
[data-testid="stSidebar"] .st-key-nav_brand [data-testid="stPageLink"] a {{ padding: 4px 6px 2px 6px; }}
[data-testid="stSidebar"] .st-key-nav_brand [data-testid="stPageLink"] a:hover {{ background: transparent; }}
[data-testid="stSidebar"] .st-key-nav_brand [data-testid="stPageLink"] a p {{ color:{INK} !important; font-size: 17px !important; font-weight: 600; }}
[data-testid="stSidebar"] .st-key-nav_brand [data-testid="stPageLink"] a span[data-testid="stIconMaterial"] {{ color:{ACCENT} !important; }}
[data-testid="stSidebar"] [data-testid="stVerticalBlock"] {{ gap: 2px; }}
.nav-sub {{ font-size: 11.5px; color:{INK_2}; margin: 0; padding: 0 0 0 44px; line-height: 1.3; }}
[data-testid="stSidebar"] .stElementContainer:has(.nav-sub) {{ padding-bottom: 4px; }}
.nav-group {{ font-size: 11px; font-weight: 600; letter-spacing: .07em; text-transform: uppercase; color:#8A9599; margin: 0;
              padding: 16px 0 12px 10px; line-height: 13px; }}
[data-testid="stSidebar"] .stElementContainer:has([data-testid="stPageLink"]) {{ margin: 0 !important; }}
[data-testid="stSidebar"] .stElementContainer:has(.nav-group) {{ margin: 0 !important; }}
.nav-foot {{ font-size: 12px; color:{INK_2}; line-height: 1.5; border-top: 1px solid {LINE}; margin-top: 16px; padding: 10px 8px 0 8px; }}
.nav-foot b {{ color:{INK}; font-weight: 600; }}
.nf-row {{ display:flex; justify-content:space-between; align-items:center; gap: 8px; padding: 3px 2px; cursor: default; }}
.nf-row span:first-child {{ color:{INK_2}; }} .nf-row b {{ display:inline-flex; align-items:center; font-weight: 600; }}
.dot.neutral {{ background:#A7B0B4; }}
[data-testid="stSidebar"] .st-key-nav_brand [data-testid="stPageLink"] a {{ background: transparent !important; box-shadow: none !important; }}
[data-testid="stSidebar"] [data-testid="stPageLink"] a:focus-visible {{ outline: 2px solid {ACCENT}; outline-offset: -2px; }}
.dot {{ display:inline-block; width:7px; height:7px; border-radius:50%; margin-right:6px; vertical-align: 1px; }}
.dot.ok {{ background:{OK}; }} .dot.warn {{ background:#C9762F; }} .dot.bad {{ background:{BAD}; }} .dot.info {{ background:{INFO}; }}

/* ---- buttons ---- */
/* ---- page header ---- */
.ph-row {{ display:flex; align-items:baseline; gap: 12px; flex-wrap: wrap; }}
.st-key-ph_ctx {{ margin: 2px 0 12px 0; }}
.ov-chip {{ display:inline-block; font-size: 12.5px; color:{INK_2}; background:{SURFACE}; border:1px solid {LINE}; border-radius: 6px; padding: 3px 9px; white-space: nowrap; }}
.ov-chip b {{ color:{INK}; font-weight: 600; }}
.ov-chip.syn {{ background:{SYN_BG}; border-color:#EAD58A; color:{SYN}; }}

/* ---- summary strip ---- */
.st-key-ov_summary {{ background:{SURFACE}; border:1px solid {LINE}; border-radius: 10px; padding: 12px 16px; margin-bottom: 8px; }}
.ov-sum {{ padding-right: 28px; margin-right: 4px; border-right: 1px solid {LINE_2}; }}
.ov-sum:last-of-type {{ border-right: 0; }}
.ov-sum .l {{ font-size: 13px; color:{INK_2}; font-weight: 600; }}
.ov-sum .v {{ font-size: 28px; line-height: 1.15; color:{INK}; font-weight: 600; margin: 2px 0 1px 0; }}
.ov-sum .s {{ font-size: 12.5px; color:{INK_2}; }}
.st-key-ov_sum_actions {{ flex: 1 1 auto; }}

/* ---- queue table (Overview, Demand Review) ---- */
.q-th {{ font-size: 12px; font-weight: 600; letter-spacing: .04em; text-transform: uppercase; color:#7B8A87; line-height: 1.2;
         white-space: normal; overflow-wrap: normal; hyphens: none; }}
.q-th.r, .q-td.r {{ text-align: right; }}
.q-td {{ font-size: 14px; color:{INK}; line-height: 1.35; }}
.q-td.num {{ font-weight: 600; white-space: nowrap; font-variant-numeric: tabular-nums; }}
.q-td.id {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-weight: 600; }}
.q-td .sub {{ display:block; color:{INK_2}; font-size: 12.5px; font-weight: 400; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.q-tag {{ display:inline-block; font-size: 12px; font-weight: 600; color:{ACCENT}; background:{ACCENT_BG}; border-radius: 6px; padding: 1px 8px;
          white-space: normal; line-height: 1.35; max-width: 100%; }}
.q-tag.mon {{ color:{INK_2}; background:{SUBTLE_BG}; }}
.q-tag.unk {{ color:{WARN}; background:{WARN_BG}; }}
.q-up {{ color:{INK}; }} .q-dn {{ color:{INK}; }}
[class*="st-key-qt_"] {{ background:{SURFACE}; border:1px solid {LINE}; border-radius: 10px; padding: 6px 12px; }}
[class*="st-key-qt_"] [class*="st-key-qrow_"] {{ border-top: 1px solid {LINE_2}; padding: 4px 0; }}
[class*="st-key-qt_"] [class*="st-key-qrow_on_"] {{ background:{ACCENT_BG}; border-radius: 6px; box-shadow: inset 3px 0 0 {ACCENT}; }}
[class*="st-key-qt_"] [class*="st-key-qpick_"] button {{ min-height: 32px; justify-content: flex-start; padding-left: 2px; }}
[class*="st-key-qt_"] [class*="st-key-qpick_"] button p {{ white-space: nowrap; }}
[class*="st-key-qt_"] [class*="st-key-qopen_"] button {{ min-height: 32px; padding: 2px 12px; white-space: nowrap; }}
[class*="st-key-qt_"] [data-testid="stMarkdownContainer"] {{ margin-bottom: 0 !important; }}
/* Product identifier and Investigate action keep their full width; the other columns share the rest and wrap. */
[class*="st-key-qt_"] [data-testid="stHorizontalBlock"] {{ gap: 10px !important; }}
@media (min-width: 641px) {{ [class*="st-key-qt_"] [data-testid="stHorizontalBlock"] {{ flex-wrap: nowrap !important; }} }}
[class*="st-key-qt_"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:first-child {{ flex: 0 0 142px !important; min-width: 142px !important; }}
[class*="st-key-qt_"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:last-child {{ flex: 0 0 108px !important; min-width: 108px !important; }}
[class*="st-key-qt_"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {{ min-width: 0; }}
[class*="st-key-qt_"] .q-td .sub {{ white-space: normal; }}
.q-td .sub.qw {{ display: none; }}
.st-key-nav_autoclose {{ display: none !important; }}
[class*="st-key-qt_"] .stElementContainer:has(.q-th) {{ margin-bottom: 2px; }}
.ov-legend {{ display:flex; flex-wrap:wrap; gap: 4px 14px; font-size: 12.5px; color:{INK}; margin: 6px 0 0 0; }}
.ov-legend span {{ display:inline-flex; align-items:center; gap: 6px; }}
.ov-legend .ln {{ display:inline-block; width: 18px; height: 0; border-top: 2.2px solid {SERIES_1}; }}
.ov-legend .ln.f {{ border-top: 2.2px dashed {SERIES_2}; }}
.ov-legend .bd {{ display:inline-block; width: 14px; height: 10px; background:{SERIES_2}; opacity: .18; border-radius: 2px; }}
.ov-legend .rl {{ display:inline-block; width: 0; height: 12px; border-left: 1.5px dashed {INK_2}; }}
.ov-legend .sq {{ display:inline-block; width: 11px; height: 11px; border-radius: 2px; }}
.ov-legend .sq.s3 {{ background:{SERIES_3}; }} .ov-legend .sq.ctx {{ background:{CONTEXT}; }}
.cc-k {{ font-size: 11px; font-weight: 600; letter-spacing: .05em; text-transform: uppercase; color:{INK_2}; line-height: 14px; margin: 0 0 2px 0; }}
.cc-s {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin: 0 !important; }}
.st-key-ov_charts [data-testid="stHorizontalBlock"] {{ align-items: stretch; }}
.st-key-ov_charts [data-testid="stColumn"] > div, .st-key-ov_charts [data-testid="stColumn"] [class*="st-key-chart_"] {{ height: 100%; }}
.es {{ padding: 10px 0 6px 0; }} .es-t {{ font-size: 14px; font-weight: 600; color:{INK}; }} .es-b {{ font-size: 13px; color:{INK_2}; margin-top: 2px; }}
.lt.has-tip {{ cursor: help; }}  /* tooltip on hover and keyboard focus; no underline on plain labels */
.lt.has-tip.term {{ text-decoration: underline dotted {INK_2}; text-underline-offset: 3px; }}  /* technical terms only */
.lt.has-tip:focus-visible {{ outline: 2px solid {ACCENT}; outline-offset: 2px; border-radius: 2px; }}
.ov-ctx {{ font-size: 13px; color:{INK_2}; margin-bottom: 2px; }} .ov-ctx b {{ color:{INK}; }}
.ov-note {{ font-size: 12.5px; color:{INK_2}; line-height: 1.45; }}
.mini {{ display:grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin: 4px 0 6px 0; }}
.mini div {{ border:1px solid {LINE_2}; border-radius: 8px; padding: 6px 10px; }}
.mini span {{ display:block; font-size: 12px; color:{INK_2}; font-weight: 600; }}
.mini b {{ font-size: 18px; font-weight: 600; color:{INK}; }}
.st-key-ov_cats {{ margin-top: 10px; }}
.st-key-ov_cats .stButton button {{ min-height: 32px; border-radius: 999px; font-size: 13px; padding: 2px 12px; }}

/* ---- library cards ---- */
[class*="st-key-libcard_"] {{ background:{SURFACE}; border:1px solid {LINE}; border-radius: 10px; padding: 14px 16px 10px 16px; min-height: 236px; justify-content: space-between; }}
[class*="st-key-libcard_"] .k {{ font-size: 12px; font-weight: 600; letter-spacing: .04em; text-transform: uppercase; color:{ACCENT}; }}
[class*="st-key-libcard_"] .lib-t {{ font-size: 15.5px; font-weight: 600; color:{INK}; margin: 4px 0 6px 0; line-height: 1.35; }}
[class*="st-key-libcard_"] .m {{ font-size: 13px; color:{INK_2}; }}
[class*="st-key-libcard_"] .d {{ font-size: 14px; color:{INK}; font-weight: 600; margin: 6px 0 2px 0; }}

/* ---- help / methodology ---- */
.task {{ background:{SURFACE}; border:1px solid {LINE}; border-radius: 10px; padding: 12px 16px; margin-bottom: 8px; }}
.task h4 {{ font-size: 15px; font-weight: 600; margin: 0 0 4px 0; }}
.task ol {{ margin: 0; padding-left: 18px; }} .task li {{ font-size: 14px; margin: 2px 0; }}
.metric-big {{ font-size: 30px; font-weight: 600; color:{INK}; line-height: 1.1; }}

.stButton button, .stDownloadButton button, [data-testid="stPopover"] button {{ border-radius: 6px; font-weight: 600; min-height: 34px; padding-top: 2px; padding-bottom: 2px; }}
.stButton button p, .stDownloadButton button p {{ font-size: 13.5px; }}
.stButton button[data-testid="stBaseButton-primary"], .stDownloadButton button[data-testid="stBaseButton-primary"] {{ background:{ACCENT}; border-color:{ACCENT}; color:#FFFFFF; }}
.stButton button[data-testid="stBaseButton-primary"]:hover {{ background:#1F5447; border-color:#1F5447; color:#FFFFFF; }}
.stButton button[data-testid="stBaseButton-secondary"] {{ background:{SURFACE}; border-color:{LINE}; color:{INK}; }}
.stButton button[data-testid="stBaseButton-secondary"]:hover {{ border-color:{ACCENT}; color:{ACCENT}; background:{SURFACE}; }}
.stButton button[data-testid="stBaseButton-tertiary"] p {{ color:{ACCENT}; font-weight: 600; }}
.stButton button:disabled {{ opacity: .55; }}

/* ---- page headings ---- */
.kicker {{ font-size: 12px; font-weight: 600; letter-spacing: .06em; text-transform: uppercase; color:{INK_2}; }}
.ws-title {{ font-size: 24px; line-height: 1.25; font-weight: 600; color:{INK}; margin: 0; letter-spacing: -0.01em; }}
.ph {{ display:flex; align-items:center; justify-content:space-between; gap: 12px 20px; flex-wrap: wrap; margin: 0 0 2px 0; }}
.ph .ph-chips {{ display:flex; gap: 6px; flex-wrap: wrap; align-items:center; }}
.ws-sub {{ font-size: 13.5px; color:{INK_2}; margin: 2px 0 0 0; max-width: 920px; }}
.ctxline {{ display:flex; flex-wrap:wrap; gap: 4px 16px; font-size: 13px; color:{INK_2}; margin: 0 0 10px 0; }}
.ctxline b {{ color:{INK}; font-weight: 600; }}
.sec {{ font-size: 16px; font-weight: 600; color:{INK}; margin: 6px 0 2px 0; }}
.sec .hint {{ font-size: 12.5px; color:{INK_2}; font-weight: 400; margin-left: 8px; }}
.subtle {{ font-size: 13px; color:{INK_2}; }}

/* ---- cards / panels ---- */
.card {{ background:{SURFACE}; border:1px solid {LINE}; border-radius: 10px; padding: 12px 14px; margin-bottom: 8px; }}
.card h4 {{ font-size: 15px; margin: 0 0 4px 0; font-weight: 600; }}
.card-t {{ font-size: 13px; font-weight: 600; color:{INK}; margin-bottom: 6px; }}
.summary {{ font-size: 14.5px; line-height: 1.55; }}
.obs {{ margin: 0; padding-left: 18px; }} .obs li {{ font-size: 14px; margin: 3px 0; }}
.st-key-ib_split > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:first-child {{ flex: 1 1 0 !important; min-width: 0 !important; }}
.st-key-ib_split > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:last-child {{ flex: 0 0 clamp(280px, 22vw, 340px) !important; min-width: 280px !important; }}
.st-key-detail_ib [data-testid="stHorizontalBlock"], .st-key-detail_ib .stHorizontalBlock {{ margin: 2px 0 4px 0; }}
.sumrow {{ display:flex; flex-wrap:wrap; gap: 6px 28px; align-items:baseline; font-size: 13px; color:{INK_2}; padding: 2px 0; }}
.sumrow b {{ font-size: 15px; font-weight: 600; color:{INK}; margin-left: 8px; font-variant-numeric: tabular-nums; }}
.sr-only {{ position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden; clip:rect(0,0,0,0); white-space:nowrap; border:0; }}
.st-key-dc_empty {{ background:{SURFACE}; border:1px solid {LINE}; border-radius: 8px; padding: 14px 16px; gap: 10px; }}
.st-key-dc_empty .es {{ padding: 0; }}
.lbl-s {{ font-size: 11px; font-weight: 600; color:{INK_2}; text-transform: uppercase; letter-spacing:.05em; margin: 10px 0 4px 0; }}
.lib-f {{ display:flex; flex-direction:column; gap: 4px; font-size: 13.5px; }}
.lib-l {{ margin: 0; padding-left: 18px; font-size: 13.5px; }} .lib-l li {{ margin: 2px 0; }}
.lib-title {{ font-size: 16px; line-height: 1.35; margin-top: 2px; }}
.ds {{ background:{SURFACE}; border:1px solid {LINE}; border-radius: 8px; padding: 12px 16px 6px 16px; }}
.ds-r {{ display:grid; grid-template-columns: 168px 1fr; gap: 12px; padding: 8px 0; border-top: 1px solid {LINE_2}; font-size: 14px; line-height: 1.45; }}
.ds .cc-k + .ds-r {{ border-top: 0; }}
.ds-r > span {{ font-size: 13px; color:{INK_2}; font-weight: 600; }}
.ds-r ul {{ margin: 0; padding-left: 16px; }} .ds-r li {{ margin: 1px 0; }}
.reco {{ background:{SURFACE}; border:1px solid {ACCENT_LINE}; border-left: 4px solid {ACCENT}; border-radius: 10px; padding: 12px 16px; margin-bottom: 8px; }}
.reco .l {{ color:{ACCENT}; font-size: 11.5px; letter-spacing:.06em; text-transform: uppercase; font-weight:600; }}
.reco .v {{ font-size: 18px; line-height:1.3; margin: 3px 0 6px 0; color:{INK}; font-weight: 600; }}
.reco .e {{ font-size: 13.5px; color:{INK_2}; margin-bottom: 8px; line-height:1.5; }}
.reco .grid {{ display:grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 6px 14px; border-top: 1px solid {LINE_2}; padding-top: 8px; }}
.reco .grid div {{ font-size: 13px; }} .reco .grid span {{ display:block; font-size: 11.5px; color:{INK_2}; }}
.kpis {{ display:grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin: 0; }}
.kpis.four {{ grid-template-columns: repeat(4, minmax(0, 1fr)); }}
.kpis.five {{ grid-template-columns: repeat(5, minmax(0, 1fr)); }}
.kpis.six {{ grid-template-columns: repeat(6, minmax(0, 1fr)); }}
.kpis.three {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
.kpi .tag-scope {{ display:inline-block; font-size: 10.5px; font-weight: 600; letter-spacing:.04em; text-transform: uppercase; color:{INFO};
                   background:{INFO_BG}; border-radius: 4px; padding: 0 5px; margin-left: 0; flex: none; line-height: 15px; }}
.panel {{ background:{SURFACE}; border:1px solid {LINE}; border-radius: 8px; padding: 14px 16px; }}
.panel-t {{ font-size: 14px; font-weight: 600; color:{INK}; margin: 0 0 2px 0; }}
.panel-s {{ font-size: 12.5px; color:{INK_2}; margin: 0 0 6px 0; }}
.kpis.two {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
.kpi {{ background:{SURFACE}; border:1px solid {LINE}; border-radius: 8px; padding: 10px 14px; min-height: 0; }}
.kpi .l {{ font-size: 12.5px; color:{INK_2}; font-weight: 600; }}
.kpi .l:has(> .lt) {{ display:flex; align-items:center; gap: 6px; white-space: nowrap; line-height: 18px; height: 18px; }}
.kpi .l .lt {{ overflow: hidden; text-overflow: ellipsis; }}
.kpi .tip {{ flex: none; display:inline-flex; align-items:center; justify-content:center; width: 15px; height: 15px; border-radius: 50%;
            border: 1px solid #B7C1BE; color:{INK_2}; font-size: 10px; font-weight: 600; cursor: help; }}
.kpi .tip:focus-visible {{ outline: 2px solid {ACCENT}; outline-offset: 1px; }}
.kpi .v {{ font-size: 25px; line-height: 1.2; color:{INK}; margin: 2px 0 1px 0; font-weight: 600; }}
.kpi .v.na {{ font-size: 15px; color:{INK_2}; font-weight: 600; }}
.kpi .s {{ font-size: 12px; color:{INK_2}; line-height: 1.35; }}
.kpi .s[title] {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.vcheck {{ display:flex; flex-wrap:wrap; gap: 4px 18px; font-size: 13px; background:{SURFACE}; border:1px solid {LINE}; border-radius: 10px; padding: 8px 12px; margin: 6px 0 10px 0; }}

/* ---- badges and evidence tags ---- */
.badge {{ display:inline-block; font-size: 11.5px; font-weight: 600; padding: 2px 8px; border-radius: 6px; border:1px solid transparent; white-space: nowrap; margin: 0 4px 4px 0; }}
.b-ok {{ background:{OK_BG}; color:{OK}; border-color:{ACCENT_LINE}; }}
.b-warn {{ background:{WARN_BG}; color:{WARN}; border-color:#F1DDB5; }}
.b-bad {{ background:{BAD_BG}; color:{BAD}; border-color:#F4C7C1; }}
.b-info {{ background:{INFO_BG}; color:{INFO}; border-color:#CCDCEB; }}
.b-neutral {{ background:{SUBTLE_BG}; color:{INK_2}; border-color:{LINE}; }}
.b-syn {{ background:{SYN_BG}; color:{SYN}; border-color:#EAD58A; }}
.tag {{ display:inline-block; font-size: 10px; font-weight: 600; letter-spacing: .04em; padding: 1px 6px; border-radius: 4px; white-space: nowrap; }}
.t-fact {{ background:{SUBTLE_BG}; color:{INK}; }}
.t-calc {{ background:{INFO_BG}; color:{INFO}; }}
.t-pattern {{ background:{OK_BG}; color:{OK}; }}
.t-plausible {{ background:{WARN_BG}; color:{WARN}; }}
.t-hypo {{ background:#F1EDF7; color:#5B3F7C; }}
.t-against {{ background:{BAD_BG}; color:{BAD}; }}
.t-missing {{ background:{SUBTLE_BG}; color:{INK_2}; border:1px dashed #B9C2C6; }}
.t-sim {{ background:{SYN_BG}; color:{SYN}; }}

/* ---- notices ---- */
.notice {{ border-radius: 8px; padding: 8px 12px; font-size: 13.5px; line-height: 1.5; border:1px solid {LINE}; background:{SURFACE}; margin: 4px 0 10px 0; }}
.notice.info {{ background:{INFO_BG}; border-color:#CCDCEB; }}
.notice.warn {{ background:{WARN_BG}; border-color:#F1DDB5; }}
.notice.bad {{ background:{BAD_BG}; border-color:#F4C7C1; }}
.notice.ok {{ background:{OK_BG}; border-color:{ACCENT_LINE}; }}
.notice.syn {{ background:{SYN_BG}; border-color:#EAD58A; }}

/* ---- evidence list ---- */
.ev {{ display:grid; grid-template-columns: 136px 1fr; gap: 2px 10px; padding: 7px 0; border-bottom: 1px solid {LINE_2}; font-size: 13.5px; }}
.ev:last-child {{ border-bottom: 0; }}
.compact .ev {{ grid-template-columns: max-content 1fr; }}
.ev .m {{ font-weight: 600; }}
.ev .val {{ font-weight: 600; }}
.ev .p {{ color:{INK_2}; font-size: 12.5px; }}
.eid, .ev .id {{ font-family: ui-monospace, Menlo, monospace; font-size: 11px; color:{INK_2}; }}
.sig {{ display:grid; grid-template-columns: 1fr auto; gap: 0 10px; padding: 6px 0; border-bottom: 1px solid {LINE_2}; font-size: 13.5px; }}
.sig:last-child {{ border-bottom: 0; }} .sig .x {{ font-weight: 600; text-align:right; }} .sig .p {{ grid-column: 1 / -1; color:{INK_2}; font-size: 12px; }}

/* ---- landing (start page only) ---- */
[data-testid="stAppViewContainer"]:has(.lp-page) {{ background: radial-gradient(1200px 700px at 78% 45%, #E3EFEB 0%, rgba(227,239,235,0) 60%), #F7F8F6; }}
.block-container:has(.lp-page) {{ max-width: 1240px; padding-top: 2rem !important; padding-bottom: 1rem !important; }}
.mfa-logo {{ display:inline-block; line-height:0; }} .mfa-logo svg {{ width:100%; height:100%; }}
.lp-brand {{ display:flex; align-items:center; gap: 10px; font-size: 18px; font-weight: 600; color:{INK}; letter-spacing: .02em; }}
.st-key-lp_hero {{ min-height: calc(100vh - 170px); display:flex; flex-direction:column; justify-content:center; }}
.hero-title {{ font-size: 58px; line-height: 1.14; font-weight: 500; color:{INK}; letter-spacing: -0.022em; margin: 0 0 28px 0; }}
.hero-title span {{ display:block; white-space: nowrap; }}
.hero-body {{ font-size: 19px; line-height: 1.6; color:{INK_2}; font-weight: 400; max-width: 500px; margin-bottom: 40px; }}
.st-key-lp_cta .stButton button {{ min-height: 48px; padding: 0 26px; border-radius: 10px; font-size: 16px;
  box-shadow: 0 10px 24px -12px rgba(46,107,91,.65); }}
.st-key-lp_cta .stButton button p {{ font-size: 16px; font-weight: 600; }}
.lp-visual svg {{ width: 100%; height: auto; max-height: calc(100vh - 210px); display:block; margin-left:auto; }}
.lp-demo {{ font-size: 12px; color:#8A9599; letter-spacing: .02em; }}
.illus svg {{ width: 100%; height: auto; max-height: 460px; }}

/* ---- Copilot panel (right side) ---- */
[class*="st-key-cp_panel_"] {{ background:{SURFACE}; border:1px solid {LINE}; border-radius: 8px; padding: 12px 14px; gap: 8px; }}
[class*="st-key-cp_panel_"] .stButton button {{ min-height: 30px; }}
[class*="st-key-cp_panel_"] .stButton button p {{ font-size: 12.5px; text-align: left; }}
[class*="st-key-cp_panel_"] .msg-a ul {{ padding-left: 16px; }}
.st-key-assistant [class*="st-key-cp_panel_"] {{ border: 0; padding: 0; }}

/* ---- assistant ---- */
.st-key-assistant {{ background:{SURFACE}; border:1px solid {LINE}; border-radius: 12px; padding: 12px 12px 16px 12px; }}
.as-head {{ font-size: 15px; font-weight: 600; }}
.as-sub {{ font-size: 12px; color:{INK_2}; margin-bottom: 4px; line-height: 1.45; }}
.st-key-assistant .stButton button[data-testid="stBaseButton-secondary"] {{ justify-content: flex-start; text-align: left; min-height: 32px; padding: 4px 10px; background:{BG}; border-color:{LINE_2}; }}
.st-key-assistant .stButton button[data-testid="stBaseButton-secondary"] p {{ font-size: 13px; font-weight: 600; text-align: left; }}
.msg-q {{ background:{ACCENT_BG}; border-radius: 10px 10px 3px 10px; padding: 7px 11px; margin: 12px 0 6px auto; max-width: 88%; width: fit-content; font-size: 13.5px; }}
.msg-a {{ background:{SURFACE}; border:1px solid {LINE}; border-radius: 10px 10px 10px 3px; padding: 10px 12px; margin: 4px 0 4px 0; font-size: 13.5px; }}
.msg-a .src {{ font-size: 10.5px; font-weight: 600; letter-spacing: .05em; text-transform: uppercase; color:{INK_2}; margin-bottom: 4px; }}
.msg-a .direct {{ font-size: 14px; line-height: 1.5; }}
.msg-a .lbl {{ font-size: 11px; font-weight: 600; color:{INK_2}; text-transform: uppercase; letter-spacing:.05em; margin: 8px 0 2px 0; }}
.msg-a ul {{ margin: 2px 0 0 0; padding-left: 16px; }}
.msg-a li {{ font-size: 13px; margin: 2px 0; }}

/* ---- tables ---- */
[data-testid="stDataFrame"] {{ border:1px solid {LINE}; border-radius: 8px; background:{SURFACE}; }}
[data-testid="stMain"] [class*="st-key-chart_"], [data-testid="stMain"] [class*="st-key-detail_"] {{ gap: 6px; }}
[class*="st-key-chart_"] {{ background:{SURFACE}; border:1px solid {LINE}; border-radius: 8px; padding: 12px 14px 6px 14px; }}
[class*="st-key-detail_"] {{ background:{SURFACE}; border:1px solid {LINE}; border-radius: 8px; padding: 14px 16px; }}
.dl {{ display:grid; grid-template-columns: auto 1fr; gap: 4px 12px; font-size: 13.5px; margin: 4px 0 6px 0; }}
.dl span {{ color:{INK_2}; }} .dl b {{ font-weight: 600; color:{INK}; }}
.avail {{ display:inline-flex; align-items:center; gap: 6px; font-size: 12.5px; font-weight: 600; padding: 2px 8px; border-radius: 4px; }}
.av {{ display:flex; flex-direction:column; gap: 5px; margin: 6px 0 4px 0; }}
.av-row {{ display:grid; grid-template-columns: 92px 1fr; gap: 8px; align-items:start; line-height: 20px; font-size: 13px; color:{INK}; }}
.av-row .avail {{ justify-content:center; }}
.inv-ph {{ margin: 2px 0 10px 0; justify-content: flex-start; }}
.avail.yes {{ background:{OK_BG}; color:{OK}; }} .avail.no {{ background:{SUBTLE_BG}; color:{INK_2}; }} .avail.ai {{ background:{INFO_BG}; color:{INFO}; }}
.tbl {{ width:100%; border-collapse: collapse; font-size: 13.5px; background:{SURFACE}; border:1px solid {LINE}; }}
.tbl th {{ text-align:left; font-size: 12px; color:{INK_2}; font-weight:600; padding: 7px 10px; border-bottom:1px solid {LINE}; background:{SUBTLE_BG}; }}
.tbl td {{ padding: 7px 10px; border-bottom:1px solid {LINE_2}; vertical-align: top; }}
.tbl td.r, .tbl th.r {{ text-align:right; }}
.tbl tr:last-child td {{ border-bottom: 0; }}
.tblwrap {{ overflow-x: auto; border-radius: 8px; }}

/* ---- replay ---- */
.step {{ display:flex; gap: 10px; padding: 7px 8px; border-bottom: 1px solid {LINE_2}; font-size: 13.5px; }}
.step .n {{ font-size: 14px; min-width: 22px; color:{INK_2}; font-weight: 600; }}
.step.cur {{ background:{ACCENT_BG}; border-radius: 8px; }}
.step.cur .n {{ color:{ACCENT}; }}
.step.future {{ opacity: .5; }}

.empty {{ background:{SURFACE}; border:1px dashed #C5CDD1; border-radius: 10px; padding: 14px 16px; color:{INK_2}; font-size: 13.5px; line-height: 1.5; }}
.empty b {{ color:{INK}; font-size: 14.5px; }}
.empty-state {{ background:{SURFACE}; border:1px solid {LINE}; border-radius: 12px; padding: 28px 24px 14px 24px; margin: 4px 0 10px 0; }}
.empty-state .es-t {{ font-size: 20px; font-weight: 650; color:{INK}; margin-bottom: 4px; }}
.empty-state .es-b {{ font-size: 15px; color:{INK_2}; }}
.empty-state .es-n {{ font-size: 13px; color:{INK_2}; margin-top: 10px; max-width: 760px; line-height: 1.5; }}
[data-testid="stExpander"] details {{ border-radius: 10px; border-color:{LINE}; background:{SURFACE}; }}
[data-testid="stExpander"] summary p {{ font-weight: 600; font-size: 14px; }}
[data-baseweb="tab-list"] button p {{ font-size: 14px; font-weight: 600; }}

@media (max-width: 1279px) {{
  [class*="st-key-qt_"] [data-testid="stColumn"]:has(.qn) {{ display: none !important; }}
  .q-td .sub.qw {{ display: block; font-weight: 400; }}
  .st-key-ov_body > [data-testid="stHorizontalBlock"], .st-key-ov_body > div > [data-testid="stHorizontalBlock"] {{ flex-wrap: wrap; row-gap: 14px; }}
  .st-key-ov_body > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
  .st-key-ov_body > div > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {{ flex: 1 1 100% !important; min-width: 100% !important; }}
}}
@media (max-width: 1100px) {{
  .hero-title {{ font-size: 48px; }}
  .st-key-inv_toolbar [data-testid="stHorizontalBlock"] {{ flex-wrap: wrap; row-gap: 6px; }}
  .st-key-inv_toolbar [data-testid="stColumn"]:last-child {{ flex: 1 1 100% !important; min-width: 100% !important; }}
}}
@media (max-width: 640px) {{
  .hero-title {{ font-size: 38px; }} .hero-title span {{ white-space: normal; }} .hero-body {{ font-size: 16px; }} .ws-title {{ font-size: 23px; }}
  .st-key-lp_hero {{ min-height: 0; }}
  .kpi .v {{ font-size: 21px; }}
  .block-container {{ padding-left: 0.9rem !important; padding-right: 0.9rem !important; padding-top: 3rem !important; }}
  .msg-q {{ max-width: 94%; }} .tbl {{ font-size: 12.5px; }}
  .ev {{ grid-template-columns: 1fr; }}
  .st-key-inv_toolbar [data-testid="stButtonGroup"] > div {{ flex-wrap: wrap; row-gap: 4px; }}
  .ov-sum {{ border-right: 0; padding-right: 0; }}
  [class*="st-key-qhead_"] {{ display: none; }}
  [class*="st-key-qrow_"] {{ padding: 6px 10px !important; }}
  [data-testid="stLayoutWrapper"]:has(> .st-key-ov_sum_actions) {{ flex: 1 1 100% !important; }}
  .st-key-ov_sum_actions {{ justify-content: flex-start !important; flex-wrap: wrap; }}
  [class*="st-key-qt_"] [class*="st-key-qrow_"] [data-testid="stColumn"] {{ min-width: 100% !important; }}
  [class*="st-key-qt_"] [class*="st-key-qrow_"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:first-child,
  [class*="st-key-qt_"] [class*="st-key-qrow_"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:last-child {{ flex: 1 1 100% !important; min-width: 100% !important; }}
  .mini {{ grid-template-columns: 1fr 1fr; }}
}}
</style>
"""

HIDE_SIDEBAR = """
<style>
[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"], [data-testid="stExpandSidebarButton"] { display:none !important; }
</style>
"""


def apply() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def hide_sidebar() -> None:
    """The landing page is a full-width introduction without the workspace navigation."""
    st.markdown(HIDE_SIDEBAR, unsafe_allow_html=True)
