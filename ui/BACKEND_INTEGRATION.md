# Backend integration (UI export contract 1.1)

Checked on 2026-12-22 against export run `cycle-20261222T001424798786Z-96da39` (schema 1.0), read-only. The UI
loaded it with every manifest sha256 verified and no contract violation.

## 1. How the UI reads the export

| Step | Rule |
|---|---|
| Locate | `MFA_UI_EXPORT_DIR`, else `<checkout>/runs/ui_export/current`. No user-typed paths. |
| Validate | Schema major version 1; every file in `manifest.files` must exist and match its sha256; names with `/`, `\` or a leading `.` are rejected; `live_ai: true` is rejected; row counts are compared with the manifest; required columns and types are checked per file. |
| Fail | Any violation produces the "Data source rejected" page with the list. Nothing from the export is shown and no other source is substituted until the visitor chooses one. |
| Warn | Missing hashes or an export older than 14 days produce a visible warning. |
| Workbook | `manifest.planning_workbook` is opened only if it lies under `runs/` of the same project and its sha256 matches. Only the file name is shown; the download button appears only for a verified file. |
| Statements | Evidence lines arrive as backend plain-language statements. `adapters/plain_parser.py` reverses the backend's wording table to recover metric, value, period and scope, and shows the statement text unchanged. On the current export: 807 items, 0 unparsed, 0 evidence-id count mismatches. Ids are attached only when their count equals the item count. |

## 2. Figures requested by the backend update, as the UI shows them

| Figure | Source field | Export value | Shown |
|---|---|---|---|
| Flagged product–regions | `overview.json` M5 `eligible_exceptions` | 3,819 | Overview, Inbox |
| Surfaced for review | `surfaced_exceptions`; `exceptions.csv` M5 rows | 50; 50 | Overview, Inbox |
| Pending Track A decisions | `pending_decisions`; `decisions.csv` | 0; header only | Overview, Decisions ("No forecast change waits… a recorded result, not missing data") |
| Track A investigations ending in insufficient evidence | `investigations.json` M5 arm B | 32 of 32 | Overview, Inbox, Investigation |
| Pending Track B decisions (SYNTHETIC) | Track B extract `counts.outstanding_decisions` | 27 (17 planner, 10 manager) of 56 proposals in 28 groups | Decisions → Track B tab only |
| Champion WAPE | `overview.json` `wape_pct`; `performance.json` champion | 28.3593; 28.359 | Overview, Performance (badge "Matches the planning export") |
| Seasonal naive WAPE | `performance.json` snaive | 47.458 | Performance |
| Bias, coverage | `bias_pct`, `coverage_pct` | −0.0655%, 79.723% | Overview, Performance |

FreshRetailNet: 5 demonstration exceptions; investigations B 5, C 5 (all accepted), D 4 accepted and 1 rejected
(Store 771, rule-based fallback shown). These are a demonstration set, not a portfolio; the Inbox says so.

## 3. Three separate experiences

| Experience | Data | Never mixed with |
|---|---|---|
| M5 planning (Overview, Inbox, Performance, Decisions Track A) | Export M5 rows, development backtest aggregates | FreshRetailNet; Track B |
| FreshRetailNet investigation and Q&A (Introduction, Investigation) | Export FRN rows and investigation history | Money values (none exist); M5 |
| Track B approval scenario (Decisions tab 2) | Separate verified extract | Track A counts; publishing |

## 4. Contract 1.1 fields used, and what is still not exported

Used when present (1.0 exports still load; missing fields show "Not available"):

| Field | Where it shows |
|---|---|
| `review_status` (labels from `definitions.json`), `exception_class`, `adjustment_status`, `deviation_units` | Demand Review columns and filters, Overview, investigation header |
| `forecast_origin_week`, `publication_summary`, `open_work`, `rule_limitations`, `no_proposal_reason`, `suspected_data_errors_not_listed` | Overview and Decision Center |
| `display_status`, `original_verification`, `current_verification`, `verification_failures`, `historical_recommendation` | Investigation header and verification strip; the default investigation source |
| `responsible_function`, `review_timing`, `approval_required`, `changes_if`, `evidence_sufficient`, `conflicts`, `evidence_limitations` | Recommended action panel and conflicting-evidence card |

A recorded AI answer is treated as accepted only when `current_verification` is accepted; otherwise the rule-based
investigation is shown first. Still not exported: the recorded AI rationale text.

## 5. Unsupported interactions (reported, not simulated)

- M5 exceptions without an investigation (18 of 50) open a summary page; the assistant and scenario are not offered.
- The sandbox records practice decisions in the browser session only; nothing reaches the backend or a workbook.
- No approve, edit, publish, rollback or reopen action exists in the UI. Those stay in the Excel workbook and CLI.
- Live Claude answers (Mode C) are shown as a disabled switch.

## 6. Data observation for the backend owner

*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*

## 7. Mode C: contract for a future live assistant (not built)

Enabling live answers needs explicit authorization. A conforming implementation would:

1. Run server-side only, through the project's `mfa/ai_agents/llm.py` (cost ledger, $18 stop); no key in the browser.
2. Send only the selected case's evidence records (ids, metric, value, period, scope) and the question, wrapped as
   untrusted text; never SQL, file paths or other cases.
3. Return a strict schema: `{answer_class, direct, cited_evidence_ids[], uncertainty[], next_action}`.
4. Pass the backend verification layer: every cited id exists in the case registry, every number is rendered from
   evidence (never from model text), no causal or confidence claims, refusal classes for money, future outcomes,
   approvals and other cases. Failed outputs are shown as rejected with the deterministic answer instead.
5. Log model, prompt version, tokens, cost, latency and the verification result per answer.
