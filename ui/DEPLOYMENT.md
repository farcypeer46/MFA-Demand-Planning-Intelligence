# Deployment readiness

**Status: not deployed.** No public URL exists. Do not describe the application as publicly available until a
deployed URL has been opened and checked.

## Public package: SYNTHETIC planning data

The public release ships a **SYNTHETIC** planning package (built from a backend export whose run is
`SYNTHETIC-SANDBOX`, dataset code `SYNTHETIC`), so no M5 row is redistributed:

| Part of the package | What it holds |
|---|---|
| `exceptions.csv`, `forecast_history.csv`, `overview.json`, `investigations.json`, decisions and histories | SYNTHETIC planning data only (non-M5 product ids); labelled "SYNTHETIC demonstration data, not M5 observations" on every planning page |
| `trackb_scenario.json` | The SYNTHETIC practice scenario, extracted from a Track B run whose `cycle_state.json` says `"dataset": "SYNTHETIC"` |
| `performance.json`, `validation.json` | Aggregates only: the M5 development backtest (shown as "Historical benchmark: M5 development backtest") and per-investigator acceptance counts |
| FreshRetailNet cases | 5 benchmark exception rows (CC BY 4.0) when the export is built with `--frn-root`, as in the shipped package; the recorded AI demonstrations come from the repository's committed evidence |

Build it into a separate folder, so a local `ui/demo_bundle` used for recording is never overwritten:

```bash
.venv/bin/python scripts/build_data_package.py --export <synthetic export> \
    --trackb-run <synthetic Track B run> --out demo_bundle_synthetic
```

The release build ships that folder as `ui/demo_bundle`. The hosted Copilot stays offline (`MFA_COPILOT_LIVE` unset):
no key, no API call.

## Approach for a hosted demo (independent of the laptop)

The hosted app would read only a **sanitized data package** (`MFA_UI_DATA_PACKAGE`), never the backend, a database
or the repository's `runs/` folder.

1. Build the package: `scripts/build_data_package.py` (see `README.md`). It validates the export with the app's own
   loader, copies the contract files byte for byte, drops the private workbook pointer, extracts the SYNTHETIC
   Track B scenario without names or free text, adds performance and validation aggregates, and writes
   `PACKAGE_CONTENTS.md` with every file and hash.
2. The owner reviews `PACKAGE_CONTENTS.md` and approves it in writing.
3. Host `ui/` with `requirements.txt` and the approved package on a static-content Streamlit host. No secrets are
   needed: the app makes no API calls.
4. Open the deployed URL, run `scripts/visual_check.py --base <url>`, and only then call it deployed.

## Checklist before any upload

| Check | Current state |
|---|---|
| No local paths in any package file | Check `grep -r /Users <package>` before upload (empty for the packages built so far) |
| No credentials, `.env`, raw data, DuckDB files, workbooks, human-evaluation files | Verified by the builder's allowlist |
| Manifest hashes still match after copying | Verified: the package loads through the same validator |
| Track B labelled SYNTHETIC and "can never be published" | Yes, on every Track B view |
| FreshRetailNet notice verbatim on FRN views | Yes |
| **M5 terms of use** | SYNTHETIC package: no M5 rows, only backtest aggregates in `performance.json`. An M5 package (50 surfaced series of M5-derived weekly values) stays private: Kaggle's M5 terms do not allow redistribution. |
| **FreshRetailNet terms** for the 5 benchmark cases | CC BY 4.0: redistribution permitted with attribution (README, About; `docs/DATA_DISTRIBUTION.md` section 3) |
| Server settings | `.streamlit/config.toml`: no usage statistics, error details hidden. A host must not enable file uploads or arbitrary paths. |
| Gate 5 | Not decided here |

## What a hosted demo cannot do

It shows recorded runs only. It cannot approve, publish or roll back anything, and it has no live AI. Practice
decisions stay in the visitor's browser session.
