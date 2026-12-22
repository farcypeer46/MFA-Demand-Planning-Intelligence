# Monthly Forecast Assistant (MFA) Demonstration Guide

This guide explains how to show MFA to someone else, which data each demonstration mode uses, and what may and may
not be claimed.

## 1. Choose a mode

| Mode | Setup | What the audience sees | Limits |
|---|---|---|---|
| **Public package** (fresh clone, or your own deployment) | `ui/` environment only; no download, no key | All eight pages and the offline Copilot. The planning pages show the **SYNTHETIC** demonstration package: 50 listed exceptions (product ids `SYN-HB-NNNN`, `SYN-HH-NNNN`), rule-based investigations, scenario previews and a Track B practice approval scenario. The Investigation Library shows recorded FreshRetailNet investigations, including recorded Claude answers re-checked with the current verifier. About & Methodology shows the historical M5 development backtest and the registered AI evaluation summary. | Planning values are synthetic: they show how the workflow behaves, not results. |
| **Full local** | Full research pipeline (`make data`, `make cycle`, `make export-ui`) | The same pages on the real M5 planning cycle, read from the backend export, plus the Excel planner workbook and the S&OP summary. | Needs Kaggle access and several GB of disk (README, Getting Started). |

The Copilot is offline in every mode unless the presenter starts the server with `MFA_COPILOT_LIVE=1` and an
Anthropic credential (configuration in `ui/copilot/README.md`). Offline answers are calculated by code and labelled as
such. Do not enable live AI on a public deployment.

## 2. Public package route (about 4 minutes when presented; an estimate)

Start the workspace as in the README's Getting Started section and open http://localhost:8501. Use a browser window
of 1440 × 900 or larger. Press Help → **Reset demonstration** before you start.

| Step | Page | Action | Point to make |
|---|---|---|---|
| 1 | Overview (opens first) | Point at the sidebar (**SYNTHETIC data**, **Copilot: Offline**) and the notice under the title | The planning data here is synthetic demonstration data, not M5 observations; no backend runs and no model is called. |
| 2 | Overview | Open the top exception, **SYN-HH-4437 · CA** | Planners review a queue ranked by dollar exposure instead of every series; the ranking reason is stated. |
| 3 | AI Investigation | Show the exception week, the investigation outcome and the supporting evidence records | When evidence cannot separate explanations, the recommended action is to monitor, not to change the forecast. |
| 4 | AI Investigation, Copilot tab | Click **Why was this product flagged?**, then **What information is missing?** | The answer label reads "Calculated from the planning data": every number comes from code. |
| 5 | AI Investigation, Scenario tab | Enter −20 in **Exact %** | "Scenario preview · No changes saved": no forecast, plan or approval changes. |
| 6 | Demand Review | Filter by direction or category | 29 of the 50 listed exceptions are over-forecasts and 21 are under-forecasts. |
| 7 | Decision Center | Open the practice scenario and select a row | The practice scenario is SYNTHETIC and shows how approvals route by tier; the planner decides, and nothing is saved. |
| 8 | Investigation Library | Select the row for Store 557 | A recorded Claude investigation on the FreshRetailNet benchmark. Recorded, not live. Verifier 2.4 accepted it when recorded; the current verifier (2.5) rejects it for a wrong-period citation, so the recommendation is withheld and the rule-based result is shown. The detail panel shows **Checks now** and **Checks when recorded**. |
| 9 | Investigation Library | Select the two Store 709 rows (Tool-using and Fixed-evidence AI investigator) | Two recorded Claude answers for one case, kept apart by investigator. Both are withheld under the current checks; the rule-based result is shown. |
| 10 | About & Methodology | Open **Forecast performance**, **AI reliability**, then **Limitations and governance** | The accuracy figures are the historical M5 development backtest (aggregate), separate from the synthetic planning data. The registered AI evaluation is automated verification, not accuracy or human validation. |

## 3. Facts to state exactly

- Development WAPE: champion 28.36%, AutoETS 28.66% (0.30 points, no significance claim), seasonal naive 47.46%,
  planner proxy 47.73% (an assumed rule, not measured planners).
- 3,819 of 4,836 item-regions flagged in the M5 development cycle; 50 listed by dollar exposure. The synthetic
  package's own counts are not results.
- Recorded Claude investigations: 2 of 10 fix1-pilot answers pass the current checks; the 4 Library demonstrations are
  all withheld under verifier 2.5. The final pilot failed (arm C 3 of 5, arm D 5 of 5; 4 of 5 required).
- Registered AI evaluation (60 fresh cases, automated verification only): tool-using agent 48 of 60 (80.0%, exactly
  the bar), fixed-evidence agent 40 of 60 (66.7%); the difference (+13.3 points, 95% interval −1.7 to +28.3) is not
  established. Not human validation and not decision accuracy. The rule-based investigator is the default.
- The recorded AI demonstrations in the Investigation Library were chosen for illustration from a development pilot
  that, as a whole, did not meet its criteria. They are not evidence of overall performance.
- Inventory figures are SIMULATED relative comparisons.
- The Copilot was offline in this demonstration, unless its badge reads "Live AI on".

## 4. What the synthetic package is and is not

| Question | Answer |
|---|---|
| Where do the planning numbers come from? | From `make demo-package`: the full MFA pipeline run on generated, M5-shaped series with independent product ids. Forecasts, exceptions, rankings and investigations are produced by the same code as the real cycle. |
| Are they results? | No. They demonstrate the workflow. Accuracy and evaluation results come only from the M5 and FreshRetailNet evidence described in the README. |
| Why not show the real M5 cycle? | Individual M5 observations are not redistributed (see [DATA_DISTRIBUTION.md](DATA_DISTRIBUTION.md)). The full local mode shows the real cycle after downloading M5. |

## 5. Do not say

"Live AI" (unless the badge reads "Live AI on"), "deployed", "revenue at risk", "lost sales", "saves planner time",
"AI is more accurate than rules", "validated in production". Do not present Stores 781 or 704 as accepted AI examples.

## 6. Reset

Help → **Reset demonstration** clears conversations, scenarios and the replay position and keeps the data source. A
browser refresh keeps the selected case, because it is stored in the URL.
