# Interaction matrix

Status key: **Works** = deterministic, from the selected source · **Recorded** = replays a stored, re-verified AI run ·
**Session** = held in the browser session only, never saved · **Live (opt-in)** = needs `MFA_COPILOT_LIVE=1` and
server-side credentials; off by default. "Test" names the automated check that exercises it (`pytest` file, or the
browser checks W / V / D in `scripts/visual_check.py`).

## Shell (every page)

| Control | Behaviour | Status | Test |
|---|---|---|---|
| Sidebar (Overview, Demand Review, AI Investigation, Decision Center, Investigation Library, About & Methodology, Help) | Opens the page; labels shown in full from 1280 px; Investigation keeps the selected case and investigator | Works | test_app_shell, W, D |
| Sidebar status | Data source (Planning export / Data package / Recorded evidence), Copilot (Offline / Live), Investigations (Recorded) | Works | test_app_shell, test_portable_mode |
| Header chips | Planning week, plan status, dataset | Works | test_pages |
| Ask Copilot (header) | Opens the workspace Copilot panel | Works | copilot browser check |
| Help → data source | Switch among valid sources; invalid ones listed with their problems | Works | test_provider_resolution, test_app_shell |
| Help → Reset demonstration | Clears conversations, scenarios, replay position, sandbox; keeps the source | Session | test_pages |
| Direct link / refresh | `?case=&arm=` restores the view | Works | V |
| Invalid export page | Problems listed; another source only on request | Works | test_app_shell |

## Overview and Demand Review

| Control | Behaviour | Status | Test |
|---|---|---|---|
| KPI row | Product–regions, flagged, prioritized, investigated, pending approvals, development WAPE | Works | test_pages |
| Priority work queue | Top listed exceptions by rank; row selection updates the chart | Works | test_pages, W |
| View all exceptions / Investigate (top case) | Opens Demand Review / the investigation | Works | W |
| Search, Region, Category, Review status, Investigation, Direction, Sort by | Filter and order the table; count shown | Works | test_pages |
| Reset filters | Clears every filter and returns to priority order | Works | test_pages |
| Empty state | "No exception matches these filters" | Works | test_pages |
| Row select → detail panel | Investigate and Ask Copilot first, then chart, figures and review signal | Works | W |
| Rank | Position among listed exceptions by recorded priority (backend rank in an export) | Works | test_portable_mode |

## AI Investigation

| Control | Behaviour | Status | Test |
|---|---|---|---|
| Back / Previous / Next case | Moves through the Demand Review order | Works | test_pages |
| Investigation outcome | Screening signal, main finding, next step, uncertainty, verification; owner, timing, approval when exported | Works (B) · Recorded (C, D) | test_pages, V |
| Contract 1.2 status lines | Comparable locations, availability, forecast bias (units, uncapped ratio, low base), investigated period; null fields not shown | Works (1.2 export only) | test_contract_12 |
| Unresolved card | "UNRESOLVED: card and investigation disagree"; next step not a recommendation; no forecast change proposed | Works (1.2 export only) | test_contract_12 |
| Copilot tab: suggested questions and free text | Answers calculated by code from the planning data; every figure checked | Works · Live (opt-in) wording | copilot tests, W |
| Scenario tab: percent, exact value | Current vs hypothetical forecast, difference, recorded range; "Scenario preview · No changes saved" | Session | test_scenario, W |
| Replay tab | Steps through the recorded tool trace; withheld output explained | Recorded | test_pages |
| Expanders: all evidence, all findings, compare investigators, technical details | Progressive detail; "Show …" switches the investigator | Works / Recorded | test_pages |
| M5 exception without investigation | Decision support from the review rule; no investigation evidence claimed | Works | test_pages |

## Decision Center, Library, About

| Control | Behaviour | Status | Test |
|---|---|---|---|
| Current cycle | What waits, the backend's reason, publication summary; empty decisions.csv is a recorded result | Works | test_pages |
| Workbook download | Only for a hash-verified workbook named by the export; file name only | Works | test_export_provider |
| Practice scenario | SYNTHETIC Track B approvals; Approve / Edit / Reject recorded in the session only | Session | test_pages, W |
| Real approve / publish / rollback | Not in the UI; stays in the Excel workbook and CLI | By design | test_pages |
| Investigation Library | FreshRetailNet and recorded AI demonstrations; filters; detail panel; FRN notice; no money | Works | test_pages, test_remediation |
| About tabs | Forecast performance (champion selection and challenger rule from recorded results), methodology, coverage, AI reliability, limitations | Works | test_pages, test_portable_mode |
