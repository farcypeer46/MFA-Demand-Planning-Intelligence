# Contract 1.2 handover (ADR-045, ruleset fix7): CANDIDATE, not promoted

For the frontend and live Copilot sessions. The default export stays 1.1 until the reviewer promotes 1.2.

## Where (updated 2026-12-22 for correction P1; use these folders)
- **Current candidate (P1), code commit `a249b12`** (branch `phase3-fix7`, clean tree, release mode):
  - contract 1.2: `runs/ui_export/candidate-fix7-p1/`
  - contract 1.1 control, same cycle: `runs/ui_export/candidate-fix7-p1-contract1.1/`
  - cycles: Track A as of 259 `cycle-20261222T084417085464Z-b64c1e`, Track B (SYNTHETIC) as of 256
    `cycle-trackB-SYNTHETIC-20261222T084537660722Z-ff0119`, Track A as of 263 `cycle-20261222T084552723632Z-131240` (exported).
  - What changed and why: section "Correction P1" at the end. The earlier folders below are kept unchanged and are superseded.

## Where (earlier candidate, superseded by P1, kept for comparison)
- Worktree: `<worktree>/phase3-fix7`, branch `phase3-fix7` (local only, not pushed).
- Code commit that produced the export: `3c28708` (clean tree, release mode). It is the fix7 code of `331f336` plus the ADR-045 / plan v2.13 registration, so the manifests record plan v2.13. The export is generated, gitignored, and lives on disk only.
- Contract 1.2 candidate: `runs/ui_export/candidate-fix7/` (`manifest.json: schema_version = "1.2"`).
- Same cycle as contract 1.1 (control): `runs/ui_export/candidate-fix7-contract1.1/`.
- Cycles (release mode, clean tree at the same commit): Track A as of week 259 `cycle-20261222T072345671839Z-06c92e`, Track B (SYNTHETIC) as of 256 `cycle-trackB-SYNTHETIC-20261222T072615250199Z-ab329b`, Track A as of 263 `cycle-20261222T072643308208Z-1c941c` (the exported cycle, `data_as_of` 2016-02-06).
- Regenerate: `uv run python -m mfa.cli --release export-ui --contract 1.2 --out runs/ui_export/candidate-fix7`.

## Schema version
`1.2` is additive to `1.1`. Only `investigations.json` (7 new keys per record) and `definitions.json` (new key `investigation_fields`)
change. All other files are byte-identical to the 1.1 export of the same cycle (checked: `exceptions.csv`, `overview.json`,
`decisions.csv`, `forecast_history.csv`). A 1.1 reader keeps working.

## Authoritative field definitions
1. `docs/MFA_UI_Data_Contract.md`, section "From 1.1 to 1.2": rules 1-6 and the field table.
2. `definitions.json -> investigation_fields` in the export: values, definition and null rule per field. If the two disagree, the export wins
   and the difference is a defect to report.

## Allowed values and null behavior
| Field | Type | Allowed values / keys | null when |
|---|---|---|---|
| `peer_status` | string | regions_shared, regions_not_shared, regions_disagree, localized, widespread, mixed, insufficient, not_checked | recorded AI answer |
| `availability_status` | string | worsened, improved, stable, insufficient, not_checked | recorded AI answer |
| `bias_status` | object | `status` (persistent_over, persistent_under, none, not_assessed); `bias_ratio` (uncapped; null if no sales); `bias_units`; `units_sold_4wk`; `low_base` (M5 only, else null); `evidence_ids` | recorded AI answer |
| `investigated_period_reason` | object | `reason` (as_of_week_deviation, latest_deviation_in_lookback); `investigated_week`; `card_week`; `card_week_sales_to_forecast`; `trigger` (E4, E5, E9, null); `trigger_holds_at_card_week` (true, false, null) | FreshRetailNet; recorded AI answer |
| `card_consistency` | object | `card_cause`; `card_cause_role` = "screening_signal"; `cause` (consistent, conflicting, not_assessed); `period` (same_week, earlier_week); `unresolved` (= cause is conflicting); `recommendation_authoritative` | FreshRetailNet; recorded AI answer |
| `evidence_as_of` | object | `case_cutoff`, `last_observation`, `latest_forecast_origin` (ISO dates) | recorded AI answer |
| `claim_verification` | object | `verifier_version`, `state` (accepted, repaired), `text_repaired`, `findings: [{finding, status (verified, rejected), failure_kinds}]` | recorded AI answer |

`null` means "not computed under the rules in force". Never show it as a status value.

## Integration instructions
1. Read `manifest.json`, check the file hashes, then branch on `schema_version`. Use the seven fields only when it is `1.2`.
2. `card_consistency.unresolved = true`: show "UNRESOLVED" (the record's `display_status` already starts with it). Do not present the
   recommendation as a conclusion. Keep the exception in open work. The backend generated no proposal for it, and
   `exceptions.csv: adjustment_status` says so.
3. Show the card's `likely_cause` as a **screening signal**, never as the established cause. `not_assessed` is not "consistent".
   Event and price causes are always `not_assessed`, and never count as a resolved conflict.
4. Show `bias_status.bias_units` next to `bias_status.bias_ratio`. Show "low base" when `low_base` is true. Never cap the ratio.
5. When `investigated_period_reason.reason = latest_deviation_in_lookback`, show both weeks. When `trigger_holds_at_card_week = false`,
   the step was changed to monitoring. The record's `evidence_limitations` already carries the wording.
6. `claim_verification` is a technical check of evidence and citations. Never label it as business accuracy.
7. Do not compute anything from these fields in the UI. Every value is backend-computed.

*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*

*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*

*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*

## Correction P1 (2026-12-22): missing-information wording
- **Defect (reported by the live Copilot session):** five M5 cards read "Next week's sales against the forecast. Would confirm or
  rule out: insufficient evidence." `insufficient_evidence` and `conflicting_evidence` are states of the evidence, not hypotheses
  that a missing item can confirm or rule out.
- **Fix at the source** (`mfa/investigation/evidence.py`, `a249b12`): both states are removed from the `next_week_sales` entry of
  `MISSING_INFO_DETAIL` (that table is used only for this wording), and `missing_info_text` excludes `EVIDENCE_STATE_FINDINGS`.
  When no hypothesis of the case remains, the text falls back to what the item settles. Evidence records, verification states,
  submissions, statuses and every other field are unchanged.
- **Regression test:** `tests/investigation/test_fix7_units.py::test_r7_an_evidence_state_is_never_named_as_a_hypothesis_to_confirm_or_rule_out`.
  `tests/investigation` + `tests/planning`: 613 passed.
- **Export change (checked, `evidence/p1_export_comparison.txt`):** in both contracts exactly 5 `missing_information` strings in
  `investigations.json` change; all other export files are byte-identical; `manifest.json` changes only in run id, source commit,
  generation time, the planning workbook path and hash, and the `investigations.json` hash.

*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*
