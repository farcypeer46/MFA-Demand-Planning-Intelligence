# UI validation report

Date 2026-12-22 · branch `phase4-ui` · data: the Fix7 candidate backend export
`phase3-fix7/runs/ui_export/candidate-fix7` (run `cycle-20261222T072643308208Z-1c941c`, contract 1.2 opt-in, source
commit `3c28708`, hashes verified) and its contract 1.1 control `candidate-fix7-contract1.1`; the updated exports
`candidate-fix7-p1` and `candidate-fix7-p1-contract1.1` (run `cycle-20261222T084552723632Z-131240`, source commit
`a249b12`) for the Library, `visual_check.py` and Copilot rows marked (a249b12); plus committed evidence (portable mode). Live Copilot off (`MFA_COPILOT_LIVE=0`); no AI API call was made. Everything below was executed;
nothing that did not run is counted as passed. Earlier reports are in the git history.

## 0. B3: public SYNTHETIC package (final build)

Data: backend commit `44934e7` (phase3-fix7, clean tree), export `synthetic-contract1.1` (run
`cycle-20261222T123606213013Z-c88c35`) with Track B run `cycle-trackB-SYNTHETIC-20261222T123626203308Z-9c3000`, built with
`scripts/build_data_package.py` into `ui/demo_bundle_synthetic/` (gitignored; the release ships it as `ui/demo_bundle`).
Everything in it is SYNTHETIC demonstration data, not a result. Live Copilot off; no AI API call was made. M5 regression
checks used `candidate-fix7-p1` (and its 1.1 control).

| Check | Result |
|---|---|
| Package content | 13 files; datasets SYNTHETIC + FRN; 55 exceptions (50 SYNTHETIC: 29 over-forecast, 21 under-forecast; 5 FRN); 61 investigations, every next-week alternative has a value; "M5" in no row file (only the shared definitions and the historical-benchmark line of `PACKAGE_CONTENTS.md`); no M5-shaped id; no local path; practice extract marked SYNTHETIC |
| Page sweep (AppTest, all 8 pages + Copilot panel) | 0 exceptions; SYNTHETIC banner on every planning page; no stray "M5"; FRN cases in the Library and on About |
| `pytest`, internal (M5 export fixtures) | **375 passed, 2 skipped** |
| `pytest`, release mode (`MFA_TEST_FRN_ONLY=1`) | **369 passed, 8 skipped** |
| `pytest`, public-like (no M5 export, the package above) | **301 passed, 76 skipped**: the 70 internal Copilot tests pinned to a real M5 export, and 6 committed-M5 variants whose export-fixture variants ran |
| Package suite (`copilot/tests/test_package_suite.py` + `test_record_ids.py`) on the package | **44 passed** |
| Practice-decision tests on the package's own practice extract | **2 passed** (none skipped) |
| Copilot tests on `candidate-fix7-p1` and its 1.1 control | **149 passed, 2 skipped** each (the SYNTHETIC-wording test, and the unresolved-next-step test, which finds no such case in its top 10) |
| Layout check, 1280/1366/1440/1920 | **232/232** on a SYNTHETIC case and on an M5 case |
| Sidebar labels | Passed |
| Copilot UI check | **15/15** on SYNTHETIC cases and on M5 |
| Copilot package browser check (M5) | **14/14** |
| `scripts/visual_check.py` on the package | **W, V, D passed**; 22 screens, 0 flagged; `screenshots/visual_check.json` (case set "planning export"; its PNGs are not committed) |
| `scripts/public_screenshots.py` on the package | 8 screens at 1440×900, 0 problems: `screenshots/public/` with `index.json` |

Fixed in B3: SYNTHETIC notice below the page title (titles at one height) and in the case column on AI Investigation;
Demand Review category from the SYNTHETIC id code (SYN-HB = Hobbies, SYN-HH = Household); search example and Copilot hint
taken from the loaded rows (they named a fixed M5 id); Copilot no longer reads exception, investigation or demonstration
ids as products; when the investigation card shows the next step as not resolved or not authoritative, the Copilot
answer says so the same way and gives no recommendation (it read "Recommendation: … Evidence sufficient: yes" on the top
SYNTHETIC case); Practice Scenario wording says what the advance information was applied to. Backend defect found and
fixed upstream (not in the UI): 32 of 46 SYNTHETIC investigations had no next-week forecast (sandbox cutoff), so the
Scenario tab could not calculate. The 41 older screenshot PNGs (phone, tablet and pre-redesign layouts) were removed.

## 1. Results

| Check | Scope | Result |
|---|---|---|
| Unit and page tests (`pytest`) | Export contract and hashes, contract 1.2 fields and unresolved cards, package builder (1.1 and 1.2), portable-mode rank and About wording, provider resolution, scenario engine, Copilot (offline), every page on committed evidence and on export fixtures, SYNTHETIC planning labels (B1) | **297 passed** |
| Same, as the public release (`MFA_TEST_FRN_ONLY=1`: no M5 case in the committed evidence) | The 7 tests that needed a committed M5 case skip their committed variant (6 skips) and run an M5 export-fixture variant with unchanged assertions; planning pages show the no-cycle empty state | **291 passed, 6 skipped** |
| Copilot tests on the Fix7 exports | `copilot/tests` with `MFA_COPILOT_TEST_EXPORT` set to each export | 3c28708 exports: 87 passed, 1 failed (`test_no_raw_status_codes_in_tool_output`, backend P1). **a249b12 exports (1.2 and 1.1): 88 passed** |
| Render sweep on the Fix7 1.2 export (AppTest) | All 47 investigations × investigator, and every other page | 0 exceptions; the 7 unresolved cards (all M5, rule-based) show "UNRESOLVED: card and investigation disagree", no recommendation and "No forecast change was proposed"; no unresolved wording on any other case; FRN notice on every FRN case; no money on FRN |
| Layout check (Playwright, Chrome) | Every page at 1280×800, 1366×768, 1440×900, 1920×1080: clipped buttons, hidden ellipsis, overlaps, page-level horizontal scroll, title and KPI alignment, chart edges, Copilot panel | **232/232 passed** (a249b12); no table scrolls horizontally at any width |
| Sidebar labels | Every sidebar label and status row at 1280, 1366, 1440, 1920, with the export and in portable mode | Passed (no label clipped, no row overlap) |
| `scripts/visual_check.py` (a249b12) | 22 screens at 1440×900 and 1280×800; W walkthrough, V verification wording, D narrowest desktop | **W, V, D passed**; 0 screens flagged; result in `screenshots/visual_check.json` (the PNGs it names are not committed) |
| Investigation Library table (a249b12 and portable mode) | Frame width vs content width at 1280 and 1366; every row scrolled into view | Fits at both widths; long text wraps onto a second line; nothing cut off |
| Copilot UI check (a249b12) | 15 checks: workspace and investigation panels, suggestions, answers, badge "Live AI off", reset | **15/15 passed** |
| Copilot package browser check (a249b12) | 14 checks | **14/14 passed** |
| Console | All screens | Only Streamlit's own probes of `/<page>/_stcore/health` and `host-config` (404, then retried at the root). No application error. |

## 2. Defects fixed in this round

| Defect | Fix | Regression test |
|---|---|---|
| P10: `build_data_package.py` copied only the contract 1.0 files, so a 1.1/1.2 package failed its own check (definitions.json, decision_history.csv, review_history.csv missing) | Copies every file the manifest lists (path-like names refused) | `test_build_data_package.py` (fails on the previous builder with the reported error) |
| P4: portable mode showed a recorded priority score as a rank (Overview 18803, Copilot #18804) | Rank = position among listed exceptions by priority, shared by Overview, Demand Review and Copilot; equals the backend rank in an export | `test_portable_mode.py` |
| P5: portable About read "0 of 10 recorded AI answers pass the current checks" although committed evidence carries no current check | States that the answers are not re-checked in this source; an export still reads "2 of 10" | `test_portable_mode.py` |
| P6: README, demo guide, interaction matrix and `visual_check.py` described the removed start page, old assistant, phone layout and old labels | Rewritten for the current pages and labels; `visual_check.py` now runs desktop checks W, V, D | `visual_check.py` run above |
| P7: sidebar labels truncated ("About & Methodolo"); footer rows touching; "Recorded package" for committed evidence | 224 px sidebar with trimmed padding; spaced rows; "Recorded evidence" | Sidebar check, `test_app_shell.py` |
| Investigation Library table scrolled horizontally at 1280 and 1366 px | Rows of 66 px (Streamlit wraps cell text only above 4rem) and narrower text columns; badges sized to their longest value | Library width check above |
| B1: seven tests needed a committed M5 case, absent from the public release | Committed variant skips with a stated reason; an M5 export-fixture variant keeps the same assertions; still runs on the committed case where it exists | `MFA_TEST_FRN_ONLY=1` run above |
| B1: Overview showed zero counts and empty charts when the source had no planning cycle | One empty state ("No planning cycle in this data source") on Overview and Demand Review, links to the Library and About; no planning header chips without a cycle | `test_pages.py`, release-mode run |
| B1: SYNTHETIC planning data would have read as "M5 retail sales" | `dataset: "SYNTHETIC"` accepted (never mixed with M5); labelled SYNTHETIC in sidebar, chips, banner, Copilot; M5 backtest kept as the historical benchmark | `test_synthetic_labels.py` (18) |
| Contract 1.2 fields not displayed | Read only from a 1.2 export; null never shown; bias units shown next to the uncapped ratio; unresolved card never shown as a recommendation | `test_contract_12.py`, render sweep |

## 3. Not tested

- Screen readers, Safari, Firefox, touch input, Windows high-contrast mode, screens narrower than 1280 px (not supported).
- Live Copilot answers (off by default; no paid testing was run).
- A hosted deployment (none exists) and a built data package (the builder was tested on fixtures only).
- Human usability with planners. No claim is made that the UI saves time or improves decisions.

## 4. Known limitations

- Backend P1 affects only the 3c28708 exports; the a249b12 exports pass the Copilot test that detects it.
- The practice scenario is SYNTHETIC and session-only; it is not an approval.
- Performance and validation figures are development results; the frozen test weeks were used earlier, so none is
  an unseen-data result.
