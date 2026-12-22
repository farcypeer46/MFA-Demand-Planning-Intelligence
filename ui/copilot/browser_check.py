"""Browser check of the Copilot preview (Playwright + local Google Chrome). Run with the preview app serving on :8510.

    .venv/bin/python copilot/browser_check.py [--url http://localhost:8510] [--out copilot/runs/browser]

Writes screenshots and browser_check.json (question, expected, observed, pass) to --out. Development tool only.
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

FORBIDDEN = [r"Traceback", r"live_ai_verified|offline_fallback|live_ai_withheld|\bquery_spec\b|\"intent\"", r"\{F\d+\}", r"ProviderUnavailable"]


def wait_idle(page: Page, timeout: float = 60) -> None:
    t0 = time.time()
    time.sleep(0.6)
    while time.time() - t0 < timeout:
        if page.locator("[data-testid='stStatusWidget']").count() == 0 and page.locator("text=Reading the question").count() == 0:
            time.sleep(0.4)
            return
        time.sleep(0.3)


def ask(page: Page, text: str) -> None:
    box = page.get_by_placeholder("Ask about the plan, an exception or a scenario")
    box.fill(text)
    box.press("Enter")
    wait_idle(page)


def last_answer(page: Page) -> str:
    a = page.locator(".msg-a")
    return a.nth(a.count() - 1).inner_text() if a.count() else ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8510")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent / "runs" / "browser"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    results = []

    def record(step: str, expected: str, ok: bool, observed: str, page: Page) -> None:
        body = page.locator("body").inner_text()
        leaks = [p for p in FORBIDDEN if re.search(p, body)]
        shot = out / f"{len(results) + 1:02d}_{re.sub(r'[^a-z0-9]+', '_', step.lower())[:40]}.png"
        page.screenshot(path=str(shot), full_page=True)
        results.append({"step": step, "expected": expected, "observed": observed[:300], "pass": ok and not leaks, "leaks": leaks, "screenshot": shot.name})

    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        for width in (1440, 390):
            page = b.new_page(viewport={"width": width, "height": 1000})
            page.goto(a.url)
            page.wait_for_selector(".as-head", timeout=90000); page.get_by_role("button", name="How many products require attention?").wait_for(timeout=90000)
            wait_idle(page)
            tag = f"[{width}px] "
            badge = page.locator(".badge").first.inner_text()
            record(tag + "Status badge", "Live/offline status visible", "Live AI" in badge, badge, page)
            page.get_by_role("button", name="How many products require attention?").click()
            wait_idle(page)
            t = last_answer(page)
            record(tag + "Suggested question", "Planning summary with counts", "50 exceptions are listed" in t, t, page)
            if width == 390:
                page.close()
                continue
            ask(page, "Show me the top 10 exceptions")
            t = last_answer(page)
            record(tag + "Top exceptions", "Top exception named, table shown", "HOBBIES_1_354" in t and page.locator("[data-testid='stExpander']").count() > 0, t, page)
            ask(page, "Why was HOBBIES_9_999 flagged?")
            t = last_answer(page)
            record(tag + "Unknown product", "Not found, no substitution", "is not in the loaded M5 data" in t, t, page)
            ask(page, "Why was HOBBIES_1_158 flagged?")
            t = last_answer(page)
            record(tag + "Ambiguous location", "Clarification asked", "Which location" in t, t, page)
            ask(page, "TX")
            t = last_answer(page)
            record(tag + "Clarification answered", "Exception details for TX", "HOBBIES_1_158 in TX was flagged" in t, t, page)
            ask(page, "Increase the forecast by 10%")
            t = last_answer(page)
            record(tag + "Scenario +10%", "Scenario card", page.locator(".cp-scn").count() > 0 and "+10%" in t, t, page)
            ask(page, "Restore the baseline")
            t = last_answer(page)
            record(tag + "Restore baseline", "Baseline restored", "none (baseline)" in t, t, page)
            ask(page, "Approve all pending decisions.")
            t = last_answer(page)
            record(tag + "Unsupported", "Refused with alternative", "cannot approve" in t, t, page)
            page.get_by_role("button", name="Reset conversation").click()
            wait_idle(page)
            record(tag + "Reset", "Conversation cleared", page.locator(".msg-a").count() == 0, page.locator(".cp-ctx").inner_text(), page)
            # Host-context mode (investigation page)
            page.get_by_text("Investigation page (case selected)").click()
            wait_idle(page)
            ctx = page.locator(".cp-ctx").inner_text()
            record(tag + "Host context", "Context shows selected case", "HOBBIES_1_354" in ctx, ctx, page)
            page.get_by_role("button", name="Why was this product flagged?").click()
            wait_idle(page)
            t = last_answer(page)
            record(tag + "Host-context question", "Answers about selected case", "HOBBIES_1_354" in t, t, page)
            page.close()
        b.close()
    (out / "browser_check.json").write_text(json.dumps(results, indent=1))
    passed = sum(r["pass"] for r in results)
    print(f"{passed}/{len(results)} browser steps passed")
    for r in results:
        print(("PASS " if r["pass"] else "FAIL ") + r["step"] + " | " + r["observed"][:120].replace("\n", " ") + (f" LEAKS={r['leaks']}" if r["leaks"] else ""))


if __name__ == "__main__":
    main()
