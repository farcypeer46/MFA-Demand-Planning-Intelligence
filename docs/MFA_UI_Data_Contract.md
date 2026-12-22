# MFA UI data contract, version 1.1 (1.2 opt-in)

What the backend gives the separate read-only user interface. Decision records: ADR-037, ADR-039. Producer:
`mfa/planning_outputs/ui_export.py`. The UI reads these files and nothing else: no database, no model, no API.

```bash
uv run python -m mfa.cli export-ui            # writes runs/ui_export/current/ (not committed)
uv run python -m mfa.cli export-ui --out DIR  # another empty folder, or an earlier export
uv run python -m mfa.cli export-ui --contract 1.0  # the previous contract, without the additions
uv run python -m mfa.cli export-ui --contract 1.2  # opt-in (ADR-045): 1.1 plus seven investigation fields
```

## Rules
- **Datasets.** `M5` = the planning backbone (Track A only). `FRN` = the FreshRetailNet investigation benchmark. Never add them
  together. FRN quantities are normalized units: no dollars, no decisions, no plan.
- **Values.** IDs are strings. Dates are ISO 8601. Percentages are in percentage points (28.36 means 28.36%). Unknown is
  `null` in JSON and an empty cell in CSV, never 0.
- **Publication.** Files are written to a temporary folder, validated, then swapped in. If validation fails the previous
  export stays. The replaced export is kept beside it as `current.previous-<id>`.
- **Never exported:** Track B, credentials, local paths, user names of the computer, raw model reasoning, human evaluation
  cases or answer keys. The export is refused if one is found.
- **No live AI.** `live_ai` is always `false`. AI rows are recorded development outputs, re-verified against stored evidence.
- **Changes.** A new optional file or manifest field keeps 1.x. A renamed, removed or re-defined field needs 2.0.

## From 1.0 to 1.1
**Additions only.** Every 1.0 file, column and key keeps its name, position, type and meaning. New CSV columns come after the old ones.
A 1.0 reader keeps working if it ignores unknown columns and accepts any `1.x` version. To adopt 1.1:
1. Read `schema_version`; use the added fields only from `1.1` on.
2. Show `display_status` for investigations instead of building a status from `source_type`. Show both verification results.
3. Show `review_status` and `adjustment_status` with each exception; show `rule_limitations` and `open_work` on the overview.
4. Read units and limits from `definitions.json`.
5. Treat an empty value as "not available". Never replace it with 0 or a guess.

The 1.0 text said that AI rows were "re-verified against stored evidence". That is true for the citations only. Seven of the nine answers accepted
originally fail the corrected verifier (2.2; six under 2.0). They now arrive as `recorded_fallback` with the reasons. On the integration 4.1
candidate the producer uses verifier 2.4 (ruleset `fix6`); the same seven fail, for the same reasons. Read the version from
`current_verifier_version`, never from this text. The contract stays 1.1: no field was added, removed or renamed.

## From 1.1 to 1.2 (opt-in, ADR-045, ruleset `fix7`)
**Additions only, and only in `investigations.json` and `definitions.json`.** The default stays 1.1 until the reviewer promotes 1.2. Every 1.1 file,
column and key keeps its name, position, type and meaning; the CSV files are byte-for-byte the 1.1 layout. A 1.1 reader keeps working.
1. Read `schema_version`; use the seven fields below only when it is `1.2`.
2. `null` means "not computed under the rules in force" (a recorded AI answer keeps the rules it was verified with; a FreshRetailNet benchmark
   investigation has no exception card). Never show `null` as a status.
3. If `card_consistency.unresolved` is true: show "UNRESOLVED: card and investigation disagree" (the record's `display_status` already starts
   with it), do not present the recommendation as a conclusion, and keep the exception in open work. The backend generated no proposal for it.
4. Show the card's `likely_cause` as a **screening signal** (`card_consistency.card_cause_role`), never as the cause.
5. Show `bias_status.bias_units` next to `bias_status.bias_ratio`; show "low base" when `bias_status.low_base` is true. Never cap the ratio.
6. Allowed values and definitions are also in `definitions.json` under `investigation_fields` (1.2 only).

| Field | Type | Values / keys | null when |
|---|---|---|---|
| `peer_status` | string | regions_shared, regions_not_shared, regions_disagree (M5, limited evidence), localized, widespread, mixed, insufficient, not_checked | recorded AI answer |
| `availability_status` | string | worsened, improved, stable, insufficient, not_checked (M5: suspected-stockout ESTIMATE) | recorded AI answer |
| `bias_status` | object | `status` (persistent_over, persistent_under, none, not_assessed), `bias_ratio` (sum(F - A) / sum(A), 4 weeks, uncapped; null if no sales), `bias_units` (sum(F - A)), `units_sold_4wk`, `low_base` (units_sold_4wk < 8, display only; M5 only, null for FRN normalized quantities), `evidence_ids` | recorded AI answer |
| `investigated_period_reason` | object | `reason` (as_of_week_deviation, latest_deviation_in_lookback), `investigated_week`, `card_week` (ISO week-end dates), `card_week_sales_to_forecast`, `trigger` (E4, E5, E9 or null), `trigger_holds_at_card_week` (true, false, null; false = step changed to monitoring) | FRN, recorded AI answer |
| `card_consistency` | object | `card_cause` (rule-table cause), `card_cause_role` ("screening_signal"), `cause` (consistent, conflicting, not_assessed), `period` (same_week, earlier_week), `unresolved` (= cause is conflicting), `recommendation_authoritative` (evidence sufficient, no internal conflict, not unresolved) | FRN, recorded AI answer |
| `evidence_as_of` | object | `case_cutoff` (last date the investigation may read), `last_observation`, `latest_forecast_origin` (ISO dates) | recorded AI answer |
| `claim_verification` | object | `verifier_version`, `state` (accepted, repaired), `text_repaired`, `findings`: [{`finding`, `status` (verified, rejected), `failure_kinds`}] | recorded AI answer |

"Verified" is a technical check of the evidence and citations. It is not a measure of business accuracy or decision quality.

## Files
### manifest.json
`schema_version`, `run_id` (planning cycle), `source_commit`, `generated_at` (UTC), `data_as_of` (start of the last known week),
`datasets`, `live_ai`, `files` (per file: `sha256`, `rows`). Additional field: `planning_workbook` (`file` relative to the project,
`sha256`, `revision`, `track`, `forecast_run_id`, `policy_version`). Check the hashes before showing data.

### Dataset codes (all contract versions)
- `M5`: the planning dataset of a real-data cycle (the default).
- `SYNTHETIC`: the planning dataset of a synthetic demonstration export, written only by
  `mfa export-ui --dataset-code SYNTHETIC` for a run whose `evaluation_class` is `SYNTHETIC-SANDBOX` (refused otherwise, so real
  data is never labelled synthetic). It replaces `M5` in `manifest.datasets`, `overview.dataset` and every planning row
  (exceptions, forecast history, decisions, histories, investigations); the rules that apply to M5 rows apply to SYNTHETIC rows.
  Show it as synthetic data wherever the dataset appears. Field names and columns are unchanged.
- `FRN`: the separate FreshRetailNet investigation benchmark, never relabelled.
- Allowed combinations in `manifest.datasets`: `["M5"]`, `["M5", "FRN"]`, `["SYNTHETIC"]`, `["SYNTHETIC", "FRN"]`; never M5 with SYNTHETIC.
  `make demo-package` (ADR-047) writes SYNTHETIC exports for contracts 1.1 and 1.2 to `<root>/runs/ui_export/synthetic-contract<version>/`, with
  FRN rows when the repository has the FRN benchmark files. Its product ids are `SYN-HB-NNNN` (HOBBIES) / `SYN-HH-NNNN` (HOUSEHOLD); the UI must not rely on an
  id format. Ids built from the dataset code carry SYNTHETIC (`INV-B-SYNTHETIC-...`); no SYNTHETIC row contains "M5". A SYNTHETIC-SANDBOX cycle's `cycle_state.json` also carries `"dataset": "SYNTHETIC"` (absent on real cycles).

### overview.json (M5)
`dataset`, `evaluation_class` (`REVISED-DEV`: development backtest, not unseen data), `model`, `wape_pct`, `bias_pct` (positive =
over-forecast), `coverage_pct` (share of sales inside P10-P90, target 80), `series_count`, `forecast_horizon_weeks`,
`eligible_exceptions` (all flagged), `surfaced_exceptions` (shown for review), `pending_decisions`, `published_status`, `warnings` (show them).
**1.1:** `forecast_origin_week`, `exposure_weeks`, `publication_summary` (counts behind the plan: reviews, information requests, escalations, waiting,
rejected, manual, automatic, revision), `open_work` (list of texts), `rule_limitations` (rules this data cannot satisfy), `no_proposal_reason`
(why the cycle has no proposed change, or null), `suspected_data_errors_not_listed`.

### exceptions.csv
| Column | Meaning |
|---|---|
| exception_id | stable incident id; joins to investigations and decisions |
| dataset, product_id, location_id, period | M5 location = customer region; period = start of the latest known week |
| actual, forecast | sales of that week and the forecast made one week before |
| deviation_pct | 100 x (actual - forecast) / forecast; empty if the forecast is 0 |
| priority | M5: 1 = largest exposure. FRN: empty (demonstration cases, not a queue) |
| severity | low / medium / high from the absolute deviation (30%, 50%) of that one week |
| status | M5: new, continuing, reopened. FRN: development demonstration |
| investigation_id | the deterministic investigation, if one exists |
| exposure_usd | M5: upside + downside exposure, weeks 1-4, draft plan, retail sell-out value proxy. FRN: empty |

**Added in 1.1**
| Column | Meaning |
|---|---|
| deviation_units | actual - forecast, last known week |
| exception_reason, observed_finding, likely_cause, recommended_next_step, responsible_owner | the alert, what was measured, the rule's cause check (not a proven cause), a question to ask, who acts next |
| exception_class | statistical signal only / material / material with a possible cause / change waiting for approval |
| priority_reason, ranking_exposure_usd, forecast_units_ranked, reference_price | why the item has its rank; exposure when the cycle was made |
| upside_exposure_usd, downside_exposure_usd, exposure_limitation | the two sides now, and a warning if one side was unreliable |
| adjustment_status | where a forecast change stands, or why there is none |
| review_status, review_reason, reviewer, reviewer_role, reviewed_at | pending_review, reviewed_no_change, information_requested, adjustment_proposed, escalated; FRN: not_applicable |
| next_review_date | always empty: no business rule sets a deadline |
| evidence_sufficiency | from the linked investigation; empty without one |

M5 rows are ranked by exposure over four future weeks, so a high priority can go with a low severity in the last week.

### forecast_history.csv
`dataset, product_id, location_id, period, actual, forecast, p10, p90, forecast_origin, model, track`. M5: surfaced exceptions only; each past
week with the forecast made one week before (REVISED-DEV backtest), then the 8 planned weeks without an actual. FRN: weeks up to the investigated week.

### decisions.csv (M5)
One row per proposed change. `decision_id` (human decision id, or the change id while there is none), `exception_id`, `baseline` (value before),
`proposed`, `decision` (approve / edit / reject, or empty), `status` (`auto_applied`, `held`, `awaiting_planner`, `awaiting_manager`,
`approved`, `edited`, `rejected`, `rolled_back`, `lapsed`), `reason`, `owner` (who decided, or who has to), `approved_at` (only for a
person's approval still in force).
**1.1:** `change_id`, `period`, `consensus` (draft value now), `change_units`, `change_pct`, `change_usd` (absolute), `approval_route`, `approval_reason`,
`approval_status`, `proposed_because`, `approver_role`.
 An `auto_applied` change is in the draft; no person approved it. The file has only a header when a cycle has no proposals.

### investigations.json
Array. `facts`, `supporting_evidence`, `contradictory_evidence` are objects: `statement`, `statement_class` (observed fact, calculated measure,
possible explanation, ...), `evidence_ids`. `missing_information` is a list of strings. `recommendation` is a string. `alternatives` and
`tool_trace` are lists; `tool_trace` holds the evidence steps, not model reasoning.

| source_type | verification_status | Show as |
|---|---|---|
| deterministic | accepted | rule-based investigation (arm B); `model` is null |
| recorded_ai | accepted | recorded AI, passed the checks |
| recorded_ai | repaired | recorded AI, passed after one correction round |
| recorded_fallback | rejected | the AI answer was rejected; the content shown is rule-based |

"Accepted" means the citations and structure passed. It is not a measure of decision quality. Arm C = fixed context, arm D = tool use (experimental).
Both arms are recorded development answers only: in the final Phase 3 pilot (fix6) arm C missed its criterion (3 of 5) and arm D met it (5 of 5);
the pilot as a whole failed and Gate 4 is FIX.

**1.1:** `display_status` (use this wording), `evidence_sufficient`, `ruleset_version`, `arm_version`, `prompt_version`, `original_verification`,
`original_verifier_version`, `current_verification` (accepted / repaired / rejected / not_established / not_applicable), `current_verifier_version`,
`current_verification_source`, `verification_failures`, `historical_recommendation` (what a rejected answer had said; for the record only),
`fallback_shown`, `peer_comparison` (available / unavailable / not_checked), `peer_count`, `peers_needed`, `conflicts` (where the investigation's own
evidence disagrees), `evidence_limitations`, `evidence_references`, `responsible_function`, `approval_required`, `review_timing`, `changes_if`.
In the table above, `recorded_ai` now also requires that the current verification accepted the answer.

### decision_history.csv and review_history.csv (1.1, M5)
One row per human decision, and one per exception review, oldest first, with person, role, reason, time and `audit_id`. Names are self-declared.
Only a header when nothing was decided.

### definitions.json (1.1)
`metrics` and `evidence`: name, unit, definition, valuation basis and limitations. `review_status` and `exception_class`: the allowed values and their text.

### investigation_history.csv (optional, FRN)
`sales`, `baseline` (mean of the four weeks before; empty if fewer), `forecast`, `oos_pct` (share of trading hours out of stock),
`discount_pct`, `peer_median_ratio` (median of comparable stores against their own average). It stops at the investigated week.
