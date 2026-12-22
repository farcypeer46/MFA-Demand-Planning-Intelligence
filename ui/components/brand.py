"""MFA brand mark: three demand signals converging into one planning decision. Original, flat SVG, no external assets.

One definition serves the start page, the sidebar (as a CSS data URI) and the favicon (assets/mark.svg)."""

from __future__ import annotations

import base64

from components.theme import ACCENT, SERIES_1

LOGO_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img" aria-label="MFA">'
    '<defs><linearGradient id="mfa-g" x1="0" y1="0" x2="1" y2="1">'
    f'<stop offset="0" stop-color="{SERIES_1}"/><stop offset="1" stop-color="{ACCENT}"/></linearGradient></defs>'
    '<rect width="64" height="64" rx="15" fill="url(#mfa-g)"/>'
    '<path d="M11 18C25 18 31 31 44 32" fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round" opacity=".55"/>'
    '<path d="M11 32H44" fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round" opacity=".85"/>'
    '<path d="M11 46C25 46 31 33 44 32" fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round" opacity=".55"/>'
    '<circle cx="47" cy="32" r="6.5" fill="#fff"/><circle cx="47" cy="32" r="2.6" fill="url(#mfa-g)"/>'
    "</svg>"
)


def logo_data_uri() -> str:
    return "data:image/svg+xml;base64," + base64.b64encode(LOGO_SVG.encode()).decode()


def logo_html(size: int = 30) -> str:
    return f'<span class="mfa-logo" style="width:{size}px;height:{size}px">{LOGO_SVG}</span>'


# Start-page centerpiece: three small overlapping, purely illustrative panels with minimal labels and no axes,
# numbers or data. Forecast (front): actual and predicted demand. Investigate (back left): deviation bars with one
# highlighted signal. Decide (back right): two planning scenarios compared.
_SLATE_BLUE = "#6B7FA8"
_AMBER = "#D9A35B"
_GRID = "#E7EDEC"
_MUTED_BAR = "#B9CFC8"
_LABEL = 'font-family="Source Sans, -apple-system, Segoe UI, sans-serif" font-size="12" font-weight="600" fill="#6B777C"'
_BARS = (18, 26, 14, 22, 30, 16, 52, 20)  # illustrative shape only; index 6 is the highlighted signal


def _grid(x0: int, x1: int, ys: tuple[int, ...]) -> str:
    return "".join(f'<line x1="{x0}" y1="{y}" x2="{x1}" y2="{y}" stroke="{_GRID}" stroke-width="1"/>' for y in ys)


def _bars() -> str:
    out = []
    for i, h in enumerate(_BARS):
        x = 66 + i * 24
        hi = i == 6
        out.append(f'<rect x="{x}" y="{160 - h}" width="10" height="{h}" rx="3" fill="{_AMBER if hi else _MUTED_BAR}"'
                   f' opacity="{1 if hi else .9}"/>')
        if hi:
            out.append(f'<circle cx="{x + 5}" cy="{160 - h - 10}" r="3.2" fill="{_AMBER}"/>'
                       f'<circle cx="{x + 5}" cy="{160 - h - 10}" r="8" fill="{_AMBER}" opacity=".18"/>')
    return "".join(out)


HERO_SVG = f"""
<svg viewBox="0 0 640 600" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Illustration: forecast, investigate and decide panels">
<defs>
  <linearGradient id="h-band" x1="0" y1="0" x2="1" y2="0">
    <stop offset="0" stop-color="{_SLATE_BLUE}" stop-opacity="0"/><stop offset="1" stop-color="{_SLATE_BLUE}" stop-opacity=".14"/></linearGradient>
  <filter id="h-shadow" x="-30%" y="-30%" width="160%" height="190%">
    <feDropShadow dx="0" dy="14" stdDeviation="18" flood-color="#22282B" flood-opacity=".09"/></filter>
</defs>
<!-- Investigate: deviation bars with one highlighted signal -->
<rect x="40" y="58" width="252" height="160" rx="18" fill="#FFFFFF" filter="url(#h-shadow)"/>
<text x="62" y="88" {_LABEL}>Investigate</text>
{_grid(62, 270, (120, 160))}
{_bars()}
<!-- Decide: two planning scenarios -->
<rect x="352" y="346" width="258" height="176" rx="18" fill="#FFFFFF" filter="url(#h-shadow)"/>
<text x="374" y="432" {_LABEL}>Decide</text>
{_grid(374, 588, (458, 498))}
<path d="M376 488 C420 484 452 476 488 470 S556 452 586 446" fill="none" stroke="{ACCENT}" stroke-width="1.8" stroke-linecap="round"/>
<path d="M376 488 C420 486 456 488 492 490 S556 496 586 500" fill="none" stroke="{_AMBER}" stroke-width="1.8" stroke-dasharray="5 5"
  stroke-linecap="round"/>
<circle cx="586" cy="446" r="3.4" fill="{ACCENT}"/><circle cx="586" cy="500" r="3.4" fill="{_AMBER}"/>
<!-- Forecast (front): actual and predicted demand -->
<rect x="138" y="168" width="366" height="236" rx="20" fill="#FFFFFF" filter="url(#h-shadow)"/>
<text x="162" y="200" {_LABEL}>Forecast</text>
{_grid(162, 480, (240, 290, 340, 380))}
<line x1="356" y1="222" x2="356" y2="384" stroke="#C9D2D6" stroke-width="1" stroke-dasharray="3 4"/>
<path d="M356 296 C400 286 440 266 480 258 L480 318 C440 318 400 320 356 312 Z" fill="url(#h-band)"/>
<path d="M164 330 C190 318 206 338 230 322 S272 288 298 306 S340 310 356 304" fill="none" stroke="{SERIES_1}" stroke-width="2"
  stroke-linecap="round"/>
<path d="M164 322 C210 316 280 312 356 304" fill="none" stroke="{_SLATE_BLUE}" stroke-width="1.4" stroke-dasharray="4 5" opacity=".6"/>
<path d="M356 304 C400 300 440 290 480 288" fill="none" stroke="{_SLATE_BLUE}" stroke-width="1.8" stroke-dasharray="5 5"
  stroke-linecap="round"/>
<circle cx="356" cy="304" r="3.6" fill="{SERIES_1}"/><circle cx="480" cy="288" r="3.4" fill="{_SLATE_BLUE}"/>
</svg>
"""
