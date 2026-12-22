"""Browser validation: drives the running local app in headless Chrome, runs the planner walkthrough, saves screenshots.

Usage (app already running):
    .venv/bin/python scripts/visual_check.py [--base http://localhost:8501] [--out screenshots] [--sizes 1440x900,1280x800]

The product is desktop only (1280 px and wider). Walkthrough W (1440x900): Overview (the app opens here) -> Demand Review
-> select an exception -> AI Investigation -> ask the Copilot -> scenario preview -> Decision Center practice scenario.
Check V: verification wording of a recorded AI answer that passes the checks, a withheld one and a rule-based result.
Check D (1280x800): Overview, Demand Review and an investigation fit the narrowest supported desktop width, with every
sidebar label shown in full.

Uses the locally installed Google Chrome through Playwright (channel="chrome"); nothing is downloaded.
Per screen it records Streamlit exceptions, horizontal overflow, clipped headline numbers, local-path leaks and "nan"
text; console errors and failed HTTP responses are collected. Each check is reported as passed or failed with its reasons;
a check that did not run is never reported as passed. Exit 1 on any failure.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

FRN_NOTICE = "Independent real retail investigation benchmark. Sales quantities are normalized."
# Check V's cases, per source: (label, recorded AI answer that passes, withheld answer as "case&arm=X", rule-based case).
# A backend planning export carries the FRN cases with both verification results; a SYNTHETIC package carries none, so the
# recorded AI demonstrations (DEMO-) and the committed FRN cases are used. The first set whose passing case exists is used.
CASE_SETS = (
    ("planning export", "EXC-FRN-S406-P677-W05", "EXC-FRN-S771-P860-W09&arm=D", "EXC-FRN-S781-P151-W05"),
    ("recorded demonstrations", "DEMO-FRN-S557-P374-W06", "DEMO-FRN-S709-P456-W04&arm=C", "FRN-S781-P151-W05"),
)
NOT_FOUND = "Case not found"


CASE_SHOWN = ("rule-based result", "recorded ai run", "recommendation withheld")  # an investigation card is on screen


def case_exists(page: Page, base: str, case_id: str, timeout_ms: int = 30000) -> bool:
    """Open an investigation link and wait for a definite answer: the case's card, or the 'Case not found' page."""
    page.goto(f"{base}/investigation?case={case_id}")
    wait_ready(page)
    waited = 0
    while waited < timeout_ms:
        low = page.locator('[data-testid="stMain"]').inner_text().lower()
        if NOT_FOUND.lower() in low:
            return False
        if any(m in low for m in CASE_SHOWN):
            return True
        page.wait_for_timeout(500)
        waited += 500
    return False


def pick_case_set(page: Page, base: str) -> tuple[str, str, str, str]:
    return next((cs for cs in CASE_SETS if case_exists(page, base, cs[1])), CASE_SETS[-1])


def pages(passed: str) -> list[tuple[str, str]]:
    return [("01_overview", ""), ("02_demand_review", "demand-review"), ("03_investigation", f"investigation?case={passed}"),
            ("04_decisions", "decisions"), ("05_library", "library"), ("06_help", "help"), ("07_about", "about")]


def wait_ready(page: Page, timeout: int = 90000) -> None:
    page.wait_for_selector('[data-testid="stMain"]', timeout=timeout)
    page.wait_for_timeout(600)
    page.wait_for_function(
        "() => { const w = document.querySelector('[data-testid=\"stStatusWidget\"]');"
        " return !w || !/Running|Stop/.test(w.innerText); }",
        timeout=timeout,
    )
    page.wait_for_timeout(900)


def screen_checks(page: Page) -> dict[str, object]:
    return page.evaluate(
        """() => {
        const main = document.querySelector('[data-testid="stMain"]') || document.body;
        const overflowX = document.documentElement.scrollWidth > window.innerWidth + 2;
        const exc = document.querySelectorAll('[data-testid="stException"]').length;
        const clipped = [...document.querySelectorAll('.kpi .v, .ws-title, .hero-title, [data-testid="stPageLink"] a span')]
            .filter(e => getComputedStyle(e).overflow !== 'visible' && e.scrollWidth > e.clientWidth + 1)
            .map(e => e.innerText.slice(0, 40));
        const text = main.innerText;
        const kpiWrap = [...document.querySelectorAll('.kpi .v')].filter(e => e.getClientRects().length > 1 || e.offsetHeight > 60).map(e => e.innerText.slice(0, 30));
        return {overflowX, exceptions: exc, clipped, kpiWrap, pathLeak: /\\/Users\\//.test(text), nanText: /\\bNaN\\b|\\bnan\\b/.test(text),
                unitTwice: /(units|normalized units) \\1/.test(text), idVisible: /\\bev_[0-9a-f]{8}/.test(text)};
    }"""
    )


def text(page: Page) -> str:
    return page.locator('[data-testid="stMain"]').inner_text()


def tab(page: Page, name: str) -> None:
    page.get_by_role("tab", name=name).first.click()
    page.wait_for_timeout(700)


def click(page: Page, name: str, role: str = "button") -> None:
    page.get_by_role(role, name=name).first.click()
    wait_ready(page)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8501")
    ap.add_argument("--out", default="screenshots")
    ap.add_argument("--sizes", default="1440x900,1280x800")
    ap.add_argument("--tests-only", action="store_true")
    args = ap.parse_args()
    base = args.base.rstrip("/")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    screens: list[dict[str, object]] = []
    tests: dict[str, dict[str, object]] = {}
    console: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)

        def new_page(w: int, h: int) -> tuple[object, Page]:
            ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1)
            pg = ctx.new_page()
            pg.on("console", lambda m: console.append(m.text[:200]) if m.type == "error" else None)
            pg.on("response", lambda r: console.append(f"HTTP {r.status} {r.url}") if r.status >= 400 else None)
            return ctx, pg

        def shot(pg: Page, size: str, name: str, full: bool = False) -> None:
            path = out / f"{size}_{name}.png"
            old = pg.viewport_size
            if full and old:  # Streamlit scrolls inside its own container: grow the viewport to the content height
                h = pg.evaluate("() => document.querySelector('[data-testid=\"stMain\"]').scrollHeight")
                pg.set_viewport_size({"width": old["width"], "height": max(old["height"], min(int(h) + 40, 7000))})
                pg.wait_for_timeout(800)
            pg.screenshot(path=str(path))
            screens.append({"size": size, "screen": name, "file": path.name, **screen_checks(pg)})
            if full and old:
                pg.set_viewport_size(old)
                pg.wait_for_timeout(300)

        probe_ctx, probe = new_page(1440, 900)
        case_set = pick_case_set(probe, base)
        probe_ctx.close()  # type: ignore[attr-defined]
        set_name, S_PASS, S_WITHHELD, S_RULE = case_set
        PAGES = pages(S_PASS)

        if not args.tests_only:
            for size in args.sizes.split(","):
                w, h = (int(x) for x in size.split("x"))
                ctx, pg = new_page(w, h)
                for name, route in PAGES:
                    pg.goto(f"{base}/{route}")
                    wait_ready(pg)
                    shot(pg, size, name, full=size == "1440x900")
                ctx.close()  # type: ignore[attr-defined]

        ctx, pg = new_page(1440, 900)

        def run(test_id: str, title: str, fn: Callable[[], list[str]]) -> None:
            t0 = time.time()
            try:
                problems = fn()
                tests[test_id] = {"title": title, "status": "passed" if not problems else "failed", "problems": problems}
            except Exception as exc:
                tests[test_id] = {"title": title, "status": "failed", "problems": [f"{type(exc).__name__}: {str(exc)[:300]}"]}
            tests[test_id]["seconds"] = round(time.time() - t0, 1)

        def need(t: str, phrases: tuple[str, ...], where: str) -> list[str]:
            low = t.lower()  # CSS text-transform changes innerText case
            return [f"{where} lacks '{x}'" for x in phrases if x.lower() not in low]

        def side(name: str) -> None:
            pg.locator('[data-testid="stSidebar"]').get_by_role("link", name=name).first.click()
            wait_ready(pg)

        def walkthrough() -> list[str]:
            pr: list[str] = []
            pg.goto(f"{base}/")
            wait_ready(pg)
            t = text(pg)
            pr += need(t, ("Planning Overview", "Pending approvals", "Priority work queue", "View all exceptions"), "overview")
            pr += [f"overview shows '{x}'" for x in ("fix1", "Store 781", "Store 704") if x in t]
            if not pg.locator('[data-testid="stSidebar"]').is_visible():
                pr.append("sidebar hidden on the overview")
            shot(pg, "walk", "w1_overview")
            click(pg, "View all exceptions")
            if "/demand-review" not in pg.url:
                pr.append(f"View all exceptions went to {pg.url}")
            pr += need(text(pg), ("Demand Review", "Review status", "Selected exception"), "demand review")
            box = pg.locator('[data-testid="stDataFrame"]').first.bounding_box()
            if box:  # the row-marker column selects a row
                pg.mouse.click(box["x"] + 14, box["y"] + 36 + 35 * 1 + 17)
                wait_ready(pg)
            pr += need(text(pg), ("Selected exception · rank 2",), "row selection")
            shot(pg, "walk", "w2_demand_review")
            click(pg, "Investigate")
            if "/investigation" not in pg.url or "case=" not in pg.url:
                pr.append(f"Investigate went to {pg.url}")
            pr += need(text(pg), ("Sales were", "Exception week"), "investigation")
            ask = pg.get_by_role("button", name="Why was this product flagged?")
            if ask.count():
                ask.first.click()
                wait_ready(pg)
                if pg.locator(".msg-a").count() < 1:
                    pr.append("no Copilot answer after a suggested question")
                elif not re.search(r"calculated from the planning data|live ai", pg.locator(".msg-a").first.inner_text(), re.I):
                    pr.append("Copilot answer source not labelled")
            else:
                pr.append("no suggested Copilot question on the investigation")
            shot(pg, "walk", "w3_investigation")
            tab(pg, "Scenario")
            num = pg.get_by_label("Exact %").first
            num.fill("-20")
            num.press("Enter")
            wait_ready(pg)
            pr += need(text(pg), ("Current forecast", "Hypothetical forecast", "Absolute difference", "Scenario preview · No changes saved"),
                       "scenario")
            shot(pg, "walk", "w4_scenario")
            side("Decision Center")
            pr += need(text(pg), ("Decision Center",), "decision center")
            tab(pg, "Practice scenario")
            pr += need(text(pg), ("SYNTHETIC",), "practice scenario")
            shot(pg, "walk", "w5_decisions")
            return pr

        def verification() -> list[str]:
            pr: list[str] = []
            pg.goto(f"{base}/investigation?case={S_PASS}")
            wait_ready(pg)
            pr += need(text(pg), ("Recorded AI run · Passed automated evidence checks", "passed when recorded", "passed now"),
                       f"{S_PASS} default")
            pg.goto(f"{base}/investigation?case={S_WITHHELD}")
            wait_ready(pg)
            pr += need(text(pg), ("Recommendation withheld", "The rule-based result is shown instead"), S_WITHHELD)
            pg.goto(f"{base}/investigation?case={S_RULE}")
            wait_ready(pg)
            t = text(pg)
            pr += need(t, ("Rule-based result",), f"{S_RULE} default")
            if "Recorded AI run · Passed" in t:
                pr.append("S781 shown as an accepted AI example")
            return pr

        def desktop_min() -> list[str]:
            pr: list[str] = []
            dctx, dpg = new_page(1280, 800)
            for name, route in (("d1_overview", ""), ("d2_demand_review", "demand-review"), ("d3_investigation", f"investigation?case={S_PASS}")):
                dpg.goto(f"{base}/{route}")
                wait_ready(dpg)
                shot(dpg, "1280x800", name)
                chk = screens[-1]
                if chk.get("overflowX") or chk.get("exceptions") or chk.get("clipped"):
                    pr.append(f"{name}: overflow={chk.get('overflowX')} exceptions={chk.get('exceptions')} clipped={chk.get('clipped')}")
            dctx.close()  # type: ignore[attr-defined]
            return pr

        for tid, title, fn in (("W", "Walkthrough: overview, review, investigation, Copilot, scenario, decisions", walkthrough),
                               ("V", f"Verification wording ({set_name}): passed {S_PASS}, withheld {S_WITHHELD}, "
                                     f"rule-based {S_RULE}", verification),
                               ("D", "Desktop 1280x800: overview, review, investigation", desktop_min)):
            run(tid, title, fn)
        ctx.close()  # type: ignore[attr-defined]
        browser.close()

    flags = ("overflowX", "exceptions", "clipped", "kpiWrap", "pathLeak", "nanText", "unitTwice", "idVisible")
    bad_screens = [{k: s[k] for k in ("size", "screen", *flags) if s.get(k)} for s in screens if any(s.get(f) for f in flags)]
    report = {"case_set": set_name, "screens": screens, "tests": tests, "console_errors": sorted(set(console))}
    (out / "visual_check.json").write_text(json.dumps(report, indent=1))
    summary = {"screens": len(screens), "screens_with_problems": bad_screens,
               "tests": {k: {"status": v["status"], "problems": v["problems"]} for k, v in tests.items()},
               "console_errors": report["console_errors"]}
    print(json.dumps(summary, indent=1))
    return 1 if bad_screens or any(v["status"] != "passed" for v in tests.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
