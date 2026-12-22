"""The public screenshot set: one 1440 x 900 image per screen a reader of the repository should see, from the running app.

Usage (app already running on the data source to show, e.g. the SYNTHETIC package):
    .venv/bin/python scripts/public_screenshots.py [--base http://localhost:8503] [--out screenshots/public]

Each image is captured at the full height of the page. Each screen is checked for a Streamlit error, horizontal
overflow, a local path and a "Case not found" page; any failure is listed and the script exits 1. It also writes
``index.json``: what each image shows, the data label the sidebar showed, and the per-screen checks. Uses the locally
installed Google Chrome through Playwright (channel="chrome"); nothing is downloaded.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from visual_check import NOT_FOUND, pick_case_set, screen_checks, tab, text, wait_ready

SCREENS = (  # (file stem, route, About tab or None, what it shows)
    ("01_overview", "", None, "Planning Overview: the cycle's work queue"),
    ("02_demand_review", "demand-review", None, "Demand Review: every listed exception, with filters"),
    ("03_investigation_planning", "investigation", None, "AI Investigation of the top planning exception (rule-based result)"),
    ("04_investigation_frn_recorded", "investigation?case={passed}", None,
     "AI Investigation of a FreshRetailNet case with a recorded AI answer that passed the automated evidence checks"),
    ("05_decisions", "decisions", None, "Decision Center: approvals and the practice scenario"),
    ("06_library", "library", None, "Investigation Library: recorded FreshRetailNet investigations"),
    ("07_forecast_benchmark", "about", "Forecast performance", "Historical benchmark: M5 development backtest (aggregate)"),
    ("08_about", "about", "Limitations and governance", "About: limitations and governance"),
)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8503")
    ap.add_argument("--out", default="screenshots/public")
    args = ap.parse_args()
    base, out = args.base.rstrip("/"), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    shots: list[dict[str, object]] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        pg: Page = ctx.new_page()
        passed = pick_case_set(pg, base)[1]
        for stem, route, about_tab, shows in SCREENS:
            pg.goto(f"{base}/{route.format(passed=passed)}")
            wait_ready(pg)
            if about_tab:
                tab(pg, about_tab)
                wait_ready(pg)
            h = pg.evaluate("() => document.querySelector('[data-testid=\"stMain\"]').scrollHeight")
            pg.set_viewport_size({"width": 1440, "height": max(900, min(int(h) + 40, 7000))})
            pg.wait_for_timeout(800)
            chk = screen_checks(pg)
            data_label = pg.locator('[data-testid="stSidebar"]').inner_text()
            pg.screenshot(path=str(out / f"{stem}.png"))
            pg.set_viewport_size({"width": 1440, "height": 900})
            shots.append({"file": f"{stem}.png", "shows": shows, "route": route.format(passed=passed),
                          "synthetic_label_in_sidebar": "SYNTHETIC data" in data_label,
                          "not_found": NOT_FOUND.lower() in text(pg).lower(), **chk})
        ctx.close()
        browser.close()
    bad = [s["file"] for s in shots if s["overflowX"] or s["exceptions"] or s["pathLeak"] or s["not_found"]]
    (out / "index.json").write_text(json.dumps({"size": "1440x900", "screens": shots, "problems": bad}, indent=1))
    print(json.dumps({"screens": len(shots), "problems": bad}, indent=1))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
