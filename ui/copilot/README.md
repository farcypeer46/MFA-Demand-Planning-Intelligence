# Planning Copilot (live, evidence-grounded) — integration handover

Branch `phase4-live-copilot`, package `ui/copilot/`. No existing UI file is changed. Live AI is **off by default**.

## What it does

The planner types a question in plain language. The Copilot:

1. **Interprets** it into a validated `QuerySpec` (closed list of intents; no SQL, code, files or tool names). Live: Claude fills
   the schema. Offline: built-in keyword rules. Requests for inventory, profit, lost revenue, orders or approvals are caught by
   rules first and never sent to the model.
2. **Validates** every entity and period against the loaded export (`resolve.py`): unknown product → "not in the loaded data"
   (never substituted); ambiguous location → one-line clarification; date after the as-of week → refused; another dataset's
   product → refused (datasets are never combined).
3. **Runs deterministic tools** (`tools/analytics.py`, `tools/scenario.py`) on the export only. Every number comes from here.
4. **Explains** (live only): Claude writes an `ExplanationDraft` over numbered findings, with numbers only as `{F3}`
   placeholders that code fills in.
5. **Verifies** the draft (`verification/checks.py`): finding ids exist, every number matches verified material, only the
   selected product/location, no other dataset, above/below matches the data, no inventory/profit/lost-revenue/approval
   claims, no cause stated as confirmed, no change recommended on insufficient evidence, and **every figure is bound to its
   finding**: the words around a figure may not name a different metric, product, location or period (or the previous
   period for a current figure). Negations count only within their own clause ("none approved, and it was published"
   still fails). One retry with the failure list; if it still fails the draft is **withheld** and the verified figures are
   shown with a plain notice. The rejected text is kept only in `CopilotResponse.withheld_draft` for evaluation records;
   it is never rendered.

Each answer is labelled: *Live AI explanation · checked against the data*, *AI explanation withheld · verified figures
shown*, *Calculated from the planning data*, *Offline answer*, *Scenario calculation · session only*, *Not supported*,
*Not in the loaded data*, *Needs clarification*; plus *Includes a recorded AI investigation* when evidence quotes a
recorded Phase 3 investigation (accepted by the current verification only).

## Integration for Session 1 (one call)

```python
from copilot.component import render_copilot

# AI Investigation side column (case on screen):
render_copilot(dataset=ctx.dataset, product_id=ctx.product_id, location_id=ctx.location_id,
               investigation_id=ctx.investigation.investigation_id, key="inv")

# Workspace-wide (e.g. Overview), planner picks the dataset:
render_copilot(key="workspace")
```

- Reads the page's active data source (`services.provider.current()`); pass `data=DataContext(...)` to override.
- State lives in `st.session_state["_copilot"][key]` only; nothing is written to disk except the cost ledger (metadata, no text).
- `key` separates conversations (e.g. one per page). A different host case resets entities and scenarios for that key.
- Help → "Reset demonstration" can also clear it: `st.session_state.pop("_copilot", None)`.
- It does not replace `views/assistant_panel.py`; Session 1 decides where to mount it (suggested: a "Copilot" side tab next to
  Ask / Scenario / Replay).

Development preview (separate from the app):

```bash
cd ui
MFA_UI_EXPORT_DIR=<backend ui export> .venv/bin/streamlit run copilot/preview_app.py --server.port 8510
.venv/bin/python copilot/browser_check.py       # Playwright + local Chrome; writes copilot/runs/browser/
```

Extra dependencies for the UI venv: `anthropic==2.23.0` (same as the backend lock) and `pydantic>=2.9,<3`.

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `MFA_COPILOT_LIVE` | `0` | `1` enables live AI. Off → deterministic answers, labelled. |
| Anthropic credentials | — | Resolved by the Anthropic SDK from the server environment (the standard API-key variable, or `ant auth login`). Copilot code never reads, names, logs or stores the key. Never put it in the page or the repo. |
| `MFA_COPILOT_MODEL` | `claude-haiku-5-5` | `claude-sonnet-5-5` / `claude-opus-5-5` also priced. |
| `MFA_COPILOT_EFFORT` | `low` | Output effort sent to the API. |
| `MFA_COPILOT_MAX_OUTPUT_TOKENS` | `900` | Per-request output cap (200–4000). |
| `MFA_COPILOT_MAX_INPUT_CHARS` | `24000` | Hard cap on context sent per request. |
| `MFA_COPILOT_TIMEOUT_S` | `25` | Per-request timeout. |
| `MFA_COPILOT_MAX_RETRIES` | `1` | SDK retries (0–3) for transient errors. |
| `MFA_COPILOT_SESSION_BUDGET_USD` | `0.25` | Per-conversation spend limit. |
| `MFA_COPILOT_TOTAL_CEILING_USD` | `1.00` | Copilot total across sessions (all Copilot ledgers + `spend_adjustments.csv`). **Set to the approved ceiling.** |
| `MFA_COPILOT_LEDGER` | `ui/copilot/runs/copilot_cost_ledger.csv` | Copilot ledger (gitignored; no question or answer text). |
| `MFA_COPILOT_PROJECT_LEDGER` | main checkout `reports/MFA_LLM_Cost_Ledger.csv` | Read-only; one more project-ledger copy to include (every worktree's copy is found automatically). |
| `MFA_SPEND_DISCOVERY` | `1` | `1` finds every worktree's ledger copies via `git worktree list`. `0` only in tests. |

Before every call the worst-case cost is checked against the session budget, the Copilot ceiling and the project hard stop
($18, $1 reserve). The hard stop uses **global spend** (`spend.py`). The project ledger is git-tracked, so each worktree
holds its own copy, possibly stale. Global spend is the multiset union of all those copies (rows shared by several copies
count once), plus every Copilot ledger, plus the committed `spend_adjustments.csv` (calls made outside the wrapper). If no
project ledger can be read, live AI pauses (`ledger_unavailable`). Read-only report: `.venv/bin/python
copilot/reconcile_spend.py`; findings are in `SPEND_RECONCILIATION.md`. The backend enforces the same rule only after
a prepared backend change is accepted by the reviewer; that change is not part of this release.
Timeouts, rate limits, overload, auth/connection errors, refusals, truncation and invalid output all fall back to the
deterministic answer with a plain-language notice. No public endpoint or proxy is created: calls run inside the Streamlit server.

## Tools (typed `ToolInput` → `ToolResult`)

get_planning_summary · get_prioritized_exceptions · get_exception_details · get_investigation_evidence ·
get_forecast_vs_actual · get_forecast_revision · simulate_forecast_change · get_missing_information · get_forecast_accuracy ·
get_bias_analysis · compare_regions · compare_periods · get_error_contribution · get_similar_exceptions · get_approval_summary ·
get_recommendation_evidence · get_seasonal_comparison · get_evidence_conflicts.

Scope rules: rankings/counts apply to the exceptions listed in the export (50 M5), never to all 4,836 product-regions;
portfolio accuracy is the backend's development backtest figure (labelled); series accuracy is computed from that series'
exported one-week-ahead history; nothing after the as-of week is treated as observed; dollar figures are the export's
retail value proxy for ranking only; FRN has no money values; the Track B approvals are SYNTHETIC and only shown on request.

## Tests

```bash
cd ui && .venv/bin/python -m pytest copilot/tests -q      # offline + mocked-provider; no network
```

`test_offline.py` (deterministic, real export read-only; skipped if absent — set `MFA_COPILOT_TEST_EXPORT`),
`test_mocked_provider.py` (scripted model output: verification, withholding, fallback, budget, credentials),
`test_reliability.py` (figure binding, status wording, negation scope, the withheld revision answer) and `test_spend.py`
(global spend union, both ceilings, fail-closed). Live results
come only from `live_eval.py` and are reported separately.

## Known limitations

- Rule-based interpretation (offline) covers common phrasings only; unusual wording gets the help message.
- Figure binding is a word-level check, not language understanding. It catches a figure whose surrounding words name
  another metric, product, location or period. A figure introduced with no label at all passes if its value is verified.
  Metric words outside its list are not recognised.
- Claim and negation checks are lexical and clause-scoped. A claim worded outside the patterns ("the change is now live")
  is not detected. A pattern-matching claim with a negation outside the word list is treated as a claim, and the answer is
  withheld.
- Entity names written in words ("the hobby item in Texas") are resolved only when a product id or the page context gives
  the product.
- The same-week-last-year comparison is unavailable for most series (exported history starts 2015-03-21).
- Conversation order is newest last; long conversations need scrolling.
