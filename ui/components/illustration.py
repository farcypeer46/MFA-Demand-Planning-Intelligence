"""Original shelf illustration for the landing screen: a shelving unit with one empty bay and a callout.

Flat SVG, no external assets, no animation. The callout text is passed in from recorded evidence.
"""

from __future__ import annotations

from components.html import esc
from components.theme import ACCENT, INK, INK_2, LINE, SURFACE

_PRODUCT = ("#C9B79C", "#B9A586", "#D7C9B1", "#A99474")


def _row(y: int, x0: int, bays: int, empty_bay: int | None, seed: int) -> str:
    out = []
    bay_w = 92
    for b in range(bays):
        bx = x0 + b * (bay_w + 8)
        if b == empty_bay:
            out.append(
                f'<rect x="{bx + 4}" y="{y - 70}" width="{bay_w - 8}" height="66" rx="6" fill="none" '
                f'stroke="{ACCENT}" stroke-width="2" stroke-dasharray="6 5"/>'
            )
            continue
        for i in range(3):
            h = 46 + ((seed + b * 3 + i) % 3) * 7
            c = _PRODUCT[(seed + b + i) % len(_PRODUCT)]
            px = bx + 6 + i * 28
            out.append(f'<rect x="{px}" y="{y - h - 4}" width="24" height="{h}" rx="4" fill="{c}"/>')
            out.append(f'<rect x="{px + 4}" y="{y - h + 8}" width="16" height="8" rx="2" fill="{SURFACE}" opacity=".75"/>')
    return "".join(out)


def shelf_svg(callout_value: str, callout_text: str, period: str) -> str:
    rows = [(150, None, 1), (262, 2, 4), (374, None, 7)]
    shelves = "".join(
        f'<rect x="38" y="{y}" width="512" height="10" rx="3" fill="#8F8A7C"/>'
        f'<rect x="38" y="{y + 10}" width="512" height="4" fill="#6F6B5F" opacity=".35"/>'
        for y, _e, _s in rows
    )
    products = "".join(_row(y, 46, 5, e, s) for y, e, s in rows)
    # empty bay centre (row 2, bay 2)
    ex, ey = 46 + 2 * 100 + 46, 262 - 36
    cx, cy = 264, 428  # callout box, kept inside the 600 x 530 drawing
    return f"""
<div class="illus" role="img" aria-label="Shelf illustration: one bay is empty. {esc(callout_value)} {esc(callout_text)}">
<svg viewBox="0 0 600 530" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
  <rect x="24" y="30" width="540" height="372" rx="14" fill="{SURFACE}" stroke="{LINE}" stroke-width="2"/>
  <rect x="24" y="30" width="540" height="34" rx="14" fill="#EFECE2"/>
  <rect x="24" y="50" width="540" height="14" fill="#EFECE2"/>
  <text x="44" y="53" font-family="Source Sans, sans-serif" font-size="13" font-weight="700" fill="{INK_2}" letter-spacing="1.2">STORE SHELF · ONE PRODUCT, ONE WEEK</text>
  {shelves}{products}
  <rect x="38" y="402" width="512" height="10" rx="3" fill="#8F8A7C"/>
  <line x1="{ex}" y1="{ey}" x2="{cx + 60}" y2="{cy}" stroke="{ACCENT}" stroke-width="2"/>
  <circle cx="{ex}" cy="{ey}" r="5" fill="{ACCENT}"/>
  <rect x="{cx}" y="{cy}" width="300" height="92" rx="12" fill="{SURFACE}" stroke="{ACCENT}" stroke-width="2"/>
  <text x="{cx + 20}" y="{cy + 40}" font-family="Source Serif, Georgia, serif" font-size="34" font-weight="600" fill="{ACCENT}">{esc(callout_value)}</text>
  <text x="{cx + 20}" y="{cy + 64}" font-family="Source Sans, sans-serif" font-size="15" font-weight="600" fill="{INK}">{esc(callout_text)}</text>
  <text x="{cx + 20}" y="{cy + 83}" font-family="Source Sans, sans-serif" font-size="13" fill="{INK_2}">{esc(period)}</text>
</svg></div>"""
