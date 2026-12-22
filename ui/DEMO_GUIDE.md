# Demo guide: the 5-minute route

Start the app as in `README.md` (backend export + Track B extract; live Copilot off), open http://localhost:8501 in a
desktop browser at 1440 × 900 or larger, and press Help → **Reset demonstration** before recording.

| Time | Screen | Do | Say (one line) |
|---|---|---|---|
| 00:00 | Overview | Point at the KPI row, the selected exception's chart and the priority work queue | "3,819 product–regions flagged, 50 prioritized for review; the plan is a draft." |
| 00:40 | Demand Review | **View all exceptions**; select a row; point at **Investigate** and **Ask Copilot** at the top of the panel | "Planners review a short, ranked list, not every SKU." |
| 01:20 | AI Investigation (M5) | Point at the investigation outcome: screening signal, main finding, next step, uncertainty | "The card's cause is a screening signal, not an established cause; when the evidence cannot separate explanations the tool says so." |
| 02:00 | Copilot tab | Click "Why was this product flagged?" | "Every figure is calculated by code from the planning data. Live AI is off here." |
| 02:30 | Scenario tab | Type −20 in Exact % | "Current and hypothetical forecast with the recorded range. Scenario preview: no changes saved." |
| 03:00 | Store 406 (FreshRetailNet) | Investigation Library → Store 406 | "A recorded AI investigation that passed the automated evidence checks when recorded and now." |
| 03:30 | Store 771, arm D | Compare investigators → show the tool-access investigator | "A withheld AI recommendation: the failed check is named and the rule-based result is shown instead." |
| 04:00 | Decision Center | Current cycle, then Practice scenario; select a row | "The practice scenario is SYNTHETIC and shows how approvals route; the planner decides." |
| 04:30 | About & Methodology | Forecast performance → "Why the champion is not the lowest-WAPE model" | "The champion is chosen forward, block by block, from weeks already observed." |

## Facts to keep exact

- Store 406: sales 33.5% below forecast (2.22 vs 3.34 normalized units); the recorded AI answer passed the checks when
  recorded and now. Passing checks is not correctness.
- Do not use Stores 781 or 704 as accepted AI examples: their recorded AI recommendations are withheld.
- fix1 acceptance: C 59/60 (98.3%), D 46/60 (76.7%). Not decision accuracy, no human validation yet.
- WAPE: champion 28.36%, ETS 28.66% (0.30 points, no registered significance result), LightGBM Tweedie 28.04% (one model
  judged over all weeks with hindsight), LightGBM median 27.41% (a challenger that fails the bias and segment criteria),
  seasonal naive 47.46%, planner benchmark 47.73% (an assumed rule, not real planners).

## Do not say

"Revenue at risk", "lost sales", "AI is more accurate than rules", "saves planner time", "deployed", or "live AI" for
anything shown with live mode off.

## Reset

Help → Reset demonstration clears conversations, scenarios, the replay position and the sandbox, and keeps the
chosen data source. A browser refresh keeps the case (it is in the URL); closing the tab clears the session.

## Public package route (SYNTHETIC planning data)

With the public package (`MFA_UI_DATA_PACKAGE` pointing at the SYNTHETIC package, or `ui/demo_bundle` in the release),
the same route works with these differences:

- Every planning page shows "SYNTHETIC demonstration data, not M5 observations"; the sidebar reads "SYNTHETIC data".
  Say: "The planning cycle here is synthetic demonstration data; the forecast benchmark under About is the real M5
  development backtest, shown as aggregates."
- Counts on Overview come from the package; read them from the screen, not from the M5 facts above.
- Recorded AI examples are the demonstration cases in the Investigation Library (for example Store 557, accepted by
  verifier 2.4 and rejected by the current verifier 2.5, and Store 709, whose context-package answer was withheld). The FreshRetailNet
  rule-based cases (Stores 781, 704, 406, 140, 771) come from the committed evidence: no current re-check is shown for
  them, and Stores 781 and 704 are never accepted AI examples.
- The practice scenario says it is SYNTHETIC advance information on SYNTHETIC demonstration data.
