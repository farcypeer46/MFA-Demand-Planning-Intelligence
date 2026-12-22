# MFA — Demand Planning Intelligence (interactive UI)

A local, read-only Streamlit workspace for desktop browsers (1280 px and wider) that takes a planner from the ranked
exceptions to one exception's evidence, the decision and the validation behind it. It reads the backend's UI export
(contract 1.1; the opt-in 1.2 investigation fields are read from a 1.2 export; 1.0 still loads). It never writes to the
backend and never changes a forecast.

- **Investigations are recorded, not generated here.** Claude investigations shown are recorded runs that the backend
  re-verified; the rule-based investigation is the operational default.
- **Planning Copilot: live AI off by default.** The Copilot (header button **Ask Copilot**, and the Copilot tab on an
  investigation) answers with figures calculated by code from the planning data. Live wording is opt-in
  (`MFA_COPILOT_LIVE=1`, credentials only in the server environment) and every figure is still checked; see
  `copilot/README.md`. Without the Copilot package a fixed-rule assistant answers.
- **One dataset at a time.** M5 (Walmart, real) is the planning data. FreshRetailNet is a separate investigation
  benchmark with normalized quantities and no money values. They are never combined.
- **No business logic is duplicated.** Every number comes from the export or committed evidence. The UI adds only
  the what-if arithmetic (forecast × (1 + %)), which writes nothing.

## Launch

Python 3.11 and [uv](https://docs.astral.sh/uv/). From `ui/`:

```bash
uv venv .venv --python 3.11
uv pip install --python .venv/bin/python -r requirements-dev.txt
MFA_UI_EXPORT_DIR=../runs/ui_export/current \
MFA_UI_TRACKB_EXTRACT=demo_bundle/trackb_scenario.json \
  .venv/bin/streamlit run app.py                  # http://localhost:8501
```

The server binds to localhost, sends no usage statistics and hides error details. Restart it after changing code.

### Data sources (chosen in this order; switch under Help)

| Source | Set with | What it is |
|---|---|---|
| Backend planning export | `MFA_UI_EXPORT_DIR`, else `<checkout>/runs/ui_export/current` | The backend's UI export (contract 1.1, or 1.2 opt-in), sha256-verified file by file |
| Sanitized data package | `MFA_UI_DATA_PACKAGE`, else `ui/demo_bundle` | The same contract files plus aggregates, built by `scripts/build_data_package.py`; what a hosted demo would read |
| Committed demonstration evidence | always available | Phase 3 artifacts in this repository ("portable mode"; the sidebar reads "Recorded evidence") |

An export that fails validation is **never replaced silently**: the app shows a "Data source rejected" page listing
the problems, and shows another source only after the visitor picks it. The Track B approval scenario is not in the
export (by contract). It is shown only from a separate, hash-verified extract (`MFA_UI_TRACKB_EXTRACT`, or
`trackb_scenario.json` inside a package), always labelled SYNTHETIC.

**SYNTHETIC planning data.** An export or package may carry SYNTHETIC planning rows instead of M5 rows: every planning
row has `dataset: "SYNTHETIC"` (any `evaluation_class`, e.g. `SYNTHETIC-SANDBOX`, is passed through), and the manifest
lists `"datasets": ["SYNTHETIC", "FRN"]` (an optional `"package": {"synthetic": true}` must be a boolean). M5 and
SYNTHETIC rows are never mixed: such an export is rejected, as are SYNTHETIC rows the manifest does not declare. The UI
then labels the planning data "SYNTHETIC demonstration data" in the sidebar, header chips, Copilot answers and a
banner on every planning page ("SYNTHETIC demonstration data, not M5 observations"). The M5 development backtest stays
under About as the "Historical benchmark: M5 development backtest"; the FreshRetailNet cases are unchanged. The Track B
practice scenario stays SYNTHETIC advance information on real M5 data unless the package brings its own extract.

A source with no planning cycle (for example the public evidence-only release) shows "No planning cycle in this data
source" on Overview and Demand Review, and "No planning cycle in this source" on the Decision Center, with links to the
Investigation Library and About.

Build a package (read-only on every source; output is gitignored):

```bash
.venv/bin/python scripts/build_data_package.py --export ../runs/ui_export/current \
    --trackb-run ../runs/<cycle-trackB-SYNTHETIC-run> --out demo_bundle
```

## Pages

The sidebar holds the planning pages (Overview, Demand Review, AI Investigation, Decision Center), then Investigation
Library, About & Methodology and Help, and below them the data source, Copilot mode and investigation status. The app
opens on Overview (`/`); the product introduction is optional (`/intro`).

| Page | Question it answers |
|---|---|
| **Overview** (`/`) | What needs attention: product–regions, flagged and prioritized exceptions, investigated count, pending approvals, development WAPE; the selected exception's actual vs forecast, prioritized exceptions by region and the priority work queue. |
| **Demand Review** (`/demand-review`) | Which exception to investigate: rank, product, region, actual, forecast, variance, deviation, exposure, investigation and review status, with search, filters and sort. The detail panel puts **Investigate** and **Ask Copilot** first, then the chart and the review signal. Rank is the position among listed exceptions by recorded priority (the backend rank in an export). |
| **AI Investigation** (`/investigation`) | Main column: headline, KPIs, actual vs forecast, the investigation outcome (screening signal, main finding, next step, uncertainty, verification), observed facts and evidence, then expanders for all evidence, findings, investigator comparison and technical details. Side tabs: Copilot, Scenario (session-only preview), Replay (recorded trace). With a 1.2 export it also shows comparable locations, availability, forecast bias (units next to the uncapped ratio, "low base"), the investigated period, evidence as-of dates and claim verification; an unresolved card reads "UNRESOLVED: card and investigation disagree" and its next step is not presented as a recommendation. |
| **Decision Center** (`/decisions`) | Current cycle (real plan: what waits, the backend's reason and publication summary) and the Practice scenario (SYNTHETIC Track B approvals, session-only practice decisions). |
| **Investigation Library** (`/library`) | FreshRetailNet benchmark investigations and recorded AI demonstrations: signal, outcome, check result and next step. No money values. |
| **About & Methodology**, **Help** | Forecast performance (including why the champion is chosen forward, from the recorded selection rule), methodology, data coverage, AI reliability, limitations; how to use the workspace, data-source choice and reset. |

**AI examples.** Only recorded AI answers that the *current* verification accepts are shown first or used as examples
(Store 406 and Store 771, arm C), labelled "Recorded AI run · Passed automated evidence checks". Answers that a later
verifier rejected (Stores 781 and 704, and Store 771 arm D) read "Recommendation withheld", show both checks and the
failed check, and display the rule-based investigation; the withheld AI recommendation is shown "for the record only".
Passing checks means an answer is well-formed and cites real evidence, not that it is correct.

Case, investigator and dataset live in the URL (`?case=…&arm=…`), so a refresh or a shared link restores them.
Help → **Reset demonstration** clears conversations, scenarios and the sandbox.

## Tests

```bash
.venv/bin/python -m pytest                 # about 360 tests, about 15 s, no network
MFA_TEST_FRN_ONLY=1 .venv/bin/python -m pytest   # as the public release: no M5 case in the committed evidence
.venv/bin/python scripts/visual_check.py   # app running; uses local Google Chrome via Playwright
```

`visual_check.py` screenshots every page at 1440 × 900 and 1280 × 800, runs the planner walkthrough (W), the
verification-wording check (V) and the narrowest-desktop check (D), and writes `screenshots/visual_check.json`. Check V
uses the planning export's FreshRetailNet cases when they are loaded, otherwise the recorded AI demonstrations
(`case_set` in the JSON). `scripts/public_screenshots.py` writes the public set (`screenshots/public/`, 1440 × 900,
with `index.json`).

Copilot tests: `copilot/tests/test_offline.py`, `test_mocked_provider.py` and the data-bound part of
`test_reliability.py` are the internal M5 integration suite (pinned M5 cases and values; they need
`MFA_COPILOT_TEST_EXPORT` and skip otherwise). `copilot/tests/test_package_suite.py` runs the same behaviours on the
shipped package (`ui/demo_bundle` or `MFA_COPILOT_TEST_PACKAGE`), with expected values taken from its rows.
Results: `UI_Validation_Report.md`.

## More

| File | Contents |
|---|---|
| `DEMO_GUIDE.md` | The 5-minute route, click by click, and the reset |
| `INTERACTION_MATRIX.md` | Every control: what it does, its data, and whether it works, is recorded, or needs backend/live AI |
| `BACKEND_INTEGRATION.md` | Contract reconciliation, verified figures, missing fields, the live-assistant (Mode C) contract |
| `DEPLOYMENT.md` | How a hosted demo would work, and what must be approved first. Nothing is deployed. |
| `UI_Validation_Report.md` | Test and browser results, defects found and fixed, what was not tested |

## Code map

`app.py` (pages, source check) · `services/` (provider resolution, case context, fixed-rule assistant, scenario, state, formatting) · `copilot/` (Planning Copilot) ·
`adapters/` (contract, export loader and plain-statement parser, committed evidence, Track B and aggregates) ·
`components/` (theme, shell, panels, HTML helpers, charts, illustration) · `views/` (one file per page and tab panel) ·
`scripts/` (package builder, browser check) · `tests/`.
