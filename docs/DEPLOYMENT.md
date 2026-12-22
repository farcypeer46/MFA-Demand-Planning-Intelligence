# Monthly Forecast Assistant (MFA) Hosted Demonstration: Streamlit Community Cloud

This guide deploys the read-only planning workspace (`ui/app.py`) so that a reviewer can open it in a browser without
installing anything. The hosted app never runs the backend pipeline, never writes to a planning database and, by
default, never calls an AI model.

## 1. What the hosted app shows

The repository ships a **SYNTHETIC demonstration package** at `ui/demo_bundle/`, and the workspace loads it by
default. The hosted app therefore needs no data upload.

| Area | What reviewers see | Source |
|---|---|---|
| Overview, Demand Review, AI Investigation, Decision Center | 50 listed exceptions with independently generated product ids (`SYN-HB-NNNN`, `SYN-HH-NNNN`), over- and under-forecasts, weekly sales and forecast-range charts, rule-based investigations, scenario previews and a Track B practice approval scenario. Every planning page reads "SYNTHETIC demonstration data, not M5 observations". | `ui/demo_bundle/` (SYNTHETIC; rebuilt with `make demo-package`) |
| Investigation Library and FreshRetailNet cases | Recorded investigations on the FreshRetailNet-50K benchmark, including recorded Claude investigations with their verification outcome | FreshRetailNet rows in the package and committed evidence (real data, CC BY 4.0) |
| About & Methodology | Forecast accuracy from the historical M5 development backtest (aggregate figures only) | Committed evaluation evidence |
| Planning Copilot | Answers calculated by code from the loaded package | Offline; no secrets |

No individual M5 observation is in the package (see [DATA_DISTRIBUTION.md](DATA_DISTRIBUTION.md)).

Not available on the host: the backend pipeline (`make data`, `make cycle`), the Excel planner workbook and its
approval import, named release and rollback, the S&OP PDF, live investigations and, unless enabled as in section 4,
live Copilot answers. Every page states when data comes from a recorded package rather than a live backend.

## 2. Settings for Community Cloud

| Setting | Value |
|---|---|
| Repository | `farcypeer46/MFA-Demand-Planning-Intelligence` |
| Branch | `main` |
| Main file path | `ui/app.py` |
| Python version (Advanced settings) | **3.11** (the default may be newer; the version can only be changed by deleting and redeploying the app) |
| Dependencies | `ui/requirements.txt`. Community Cloud looks in the entrypoint's folder first, so the backend's root `requirements.txt` and `uv.lock` are not installed. |
| Streamlit settings | `.streamlit/config.toml` at the repository root (also `ui/.streamlit/config.toml`; same content). Neither sets a server address or port. |
| Secrets | **Leave empty.** The app then runs offline: Copilot answers are calculated by code. |

## 3. Steps

1. Push the repository to GitHub. This repository is public, so the app deployed from it is public too.
2. Sign in at [share.streamlit.io](https://share.streamlit.io) with the GitHub account that owns the repository.
3. Choose **Create app**, then deploy from GitHub with the repository, branch and main file path from section 2.
4. Open **Advanced settings**, select Python **3.11**, leave **Secrets** empty and save.
5. Choose **Deploy** and wait for the build log to finish installing `ui/requirements.txt`.
6. Open the app and check each page: Overview, Demand Review, AI Investigation (Copilot and Scenario tabs), Decision
   Center, Investigation Library, About & Methodology and Help. The sidebar must read **Copilot: Offline**.
7. Share the app URL. An app deployed from a public repository can be opened by anyone with the link; it is
   read-only and, with **Secrets** left empty, makes no paid calls.

Do not describe the app as deployed until step 6 has been completed on the hosted URL.

## 4. Optional live Copilot (do not enable on the public app)

The Copilot can use Claude when two values are set under **Settings → Secrets**:

```toml
MFA_COPILOT_LIVE = "1"
ANTHROPIC_API_KEY = "..."            # entered only in the Community Cloud secrets box, never in the repository
MFA_COPILOT_TOTAL_CEILING_USD = "0.50"
MFA_COPILOT_SESSION_BUDGET_USD = "0.10"
```

Streamlit exposes these root-level secrets as environment variables when the app starts ([Streamlit secrets management](https://docs.streamlit.io/develop/concepts/connections/secrets-management)).

Before enabling it, note the limits of the spend controls on a hosted container:

- The Copilot ledger (`ui/copilot/runs/`) is stored on the container's temporary disk and is lost when the app
  restarts or is redeployed. The Copilot ceiling therefore applies per container lifetime, not in total.
- Every viewer of the app can trigger paid calls up to those limits.

Because the app deployed from this public repository is open to anyone with the link, do not set these secrets on
it. Use the live Copilot only on your own machine (README, Getting Started) or on a separately deployed private app with
invited viewers, and set a monthly spending limit for the API key in the Anthropic Console, which is the only limit
that survives restarts. Remove the secrets to return to offline mode.

## 5. The SYNTHETIC demonstration package

The repository ships the package in `ui/demo_bundle/`: SYNTHETIC planning data (product ids `SYN-HB-NNNN`,
`SYN-HH-NNNN`) plus 5 FreshRetailNet benchmark rows. It contains no M5 observation. To rebuild it:

1. `make demo-package` writes a synthetic run, rule-based investigations, a Track B scenario and UI exports to
   `runs/_synthetic_package`.
2. `cd ui && .venv/bin/python scripts/build_data_package.py --export <synthetic export> --trackb-run <synthetic Track B run> --out demo_bundle_synthetic`.
3. Review `demo_bundle_synthetic/PACKAGE_CONTENTS.md` (every file, its hash and what it holds), then replace
   `ui/demo_bundle/` with it.
4. Redeploy and repeat step 6 of section 3. With the shipped package, the Overview lists 50 prioritized exceptions out
   of 69 flagged, all labelled SYNTHETIC.

A package built from a real M5 export contains individual M5 observations: keep it private and never commit it
([data distribution](DATA_DISTRIBUTION.md)).
