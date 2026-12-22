# Phase 3 technical amendment: fix2

- **Date:** 2026-12-21. Written and committed **before** any corrected rule, verifier or prompt was implemented or measured.
- **Provisional numbers:** ADR-038 and evaluation plan v2.7. Both are reserved provisionally; check for conflicts at integration.
- **Scope:** the investigation layer (`mfa/investigation/`, its prompts, `config/investigation.yaml`). Offline only: no live AI
  call, no human score, no blinding key, no frozen outcome. Gate 4 stays FIX.
- This is a standalone file because Phase 4 is editing the evaluation plan, handbook, CLAUDE.md and changelog. It is merged into them later.

## 1. Defects and how they were found

An AI-generated supplementary review of the 108 blinded fix1 cards raised 29 claims. Each was checked against the evidence
records and source tables: **24 confirmed** (6 high, 12 medium, 6 low), 4 differences of interpretation, 1 false positive.
A separate pattern scan of the same cards added the candidates in the last column. The review is exploratory. It is not human validation.

| Cat. | Defect | Confirmed | Root cause | Extra candidates |
|---|---|---|---|---|
| A | Availability called worse when it improved | 7 | Exception code E6 (recurrence) was mapped to `availability_deterioration`; the verifier checked only the metric family | - |
| B | Time of day read as day of week ("late in the week") | 6 | `late_stockout_days` was sent to the model without a definition | - |
| C | Forecast revision direction or week misstated | 3 | No computed direction; the target weeks were not compared | - |
| D | "Localized" although peers moved the same way | 3 | The registered peer band was not applied by the verifier | 12 cards |
| E | Unsupported causal conclusions | 4 | The verifier matched a short phrase list only | - |
| F | "Zero" stockouts when the value was not zero | 1 | No check of zero claims | row 22: promotion withdrawal omitted from an adjustment review |
| G | Alternative "A retain" missing from the card | - | Scenario label was not part of the evidence id, so equal values collided | 3 cards |

## 2. Technical changes

**Rulesets.** `config/investigation.yaml: ruleset` selects the behavior. `fix1` = historical (v1 and fix1 experiments);
`fix2` = current default. Arm A 1.0 -> 1.1, arm B 1.1 -> 1.2, verifier 1.0 -> 2.0, prompts v3 (new files; v1 and v2 unchanged).

**A. Availability.** Status is computed from the change in out-of-stock share, exception week minus the mean of the 4 prior weeks:

| Status | Rule |
|---|---|
| worsened | change >= +0.15 (registered `availability_delta`) |
| improved | change <= -0.15 |
| stable | in between |
| insufficient | no baseline or no exception-week value |

Recurrence is separate: code E6, or material stockouts in >= 2 weeks of the window. E6 now maps to the new finding
`recurring_availability_disruption`, never to deterioration. New findings also cover improvement, stable and insufficient
availability evidence. A deterioration finding with a change between +0.075 and +0.15 is allowed only as an unconfirmed hypothesis (the
existing arm B sensitivity check); below that it is rejected. Improvement is treated the same way with the sign reversed.
Recurrence alone still justifies `investigate_availability`; improvement is then listed as counter-evidence.

**B. Timing.** Metric names are kept. Definitions state that the metrics describe the hour of day, and go to the model, the card and the
verifier. The tools have no day-of-week evidence, so any within-week timing statement about availability is rejected.

**C. Revision.** For each target week separately, code computes the previous forecast, latest forecast, absolute and percentage
revision, and the change in distance to the reference (exception-week sales). Direction: toward, away, equal distance, unchanged
(difference under 0.005, the displayed precision) or unavailable. `forecast_revision_already_responding` needs a next-week revision that moves toward the reference.

**D. Peers.** Status uses the registered thresholds: insufficient (< 3 peers); widespread (>= 50% of peers moved >= 30% the same way and
>= 5 stores including this one); localized (peer median moved < 0.10 in the same direction); otherwise mixed. A localized or
widespread finding must match. In a mixed case it may only be an unconfirmed hypothesis that cites peer counter-evidence.
Localized *sales movement* and localized *availability disruption* are reported separately. The size of the store's own movement is not a verification failure.

**E. Causes and precision.** The model must also return typed statements (`stated_facts`: availability direction, both revision
directions, peer pattern), compared exactly with the computed status. Free text is checked sentence by sentence against the
same evidence. Unhedged conclusions about demand, promotion or recovery are not allowed; qualified hypotheses are.

**F. Adjustment safety and scenario ids.** An adjustment review is rejected if availability or promotion evidence was not
gathered, or if a registered-size availability or promotion change that could account for the movement is not
cited. The scenario label becomes part of the evidence id.

**Outcome of a failed check.** Contradicted evidence, within-week timing, a wrong target week or omitted counter-evidence:
**rejected**, and the arm B card is shown. Unsupported causal wording, zero claims and statements about evidence that was not
gathered: **repaired**, as in v1.0 (the text is replaced; the original is kept in the report).

No registered threshold changes. New analyst choices are the recurrence minimum (2 weeks), the sensitivity share (0.5, previously
hard-coded in arm B) and the unchanged-forecast precision (0.005).

## 3. Acceptance criteria (fixed now)

1. Every recorded fix1 output (120 registered, 10 pilot) replays under `fix1` with the same evidence ids, verification state, final
   action and card text. The recorded arm A and B results reproduce for all 60 cases.
2. For each of the 24 confirmed claims, the corrected arm no longer makes the claim, or the corrected verifier rejects or
   repairs the text. All 6 high-severity claims must be closed.
3. Corrected arms A and B have no rejected output on the 60 registered cases and the synthetic scenarios.
4. Every newly rejected or repaired historical AI output is read and classified. Wrong rejections are reported and should not
   exceed 5% of previously accepted outputs.
5. No two scenario records share an id, and alternatives A, B and C all appear on every card where they apply.
6. Existing tests pass; coverage stays >= 90% on `mfa/governance_controls/` and >= 75% overall.
7. New regression tests fail against the historical behavior and pass against the corrected behavior.

## 4. Evaluation boundaries

- Data: the FRN training-split benchmark, evaluation weeks 7-8, and the five registered development cases (two are in week 9, as already
  registered). Reserved weeks 9-10 are not opened otherwise. Week w+1 outcomes are not revealed.
- Applying the new verifier to stored answers is a **diagnostic**, not a new AI evaluation. Those answers came from
  prompt v2 without definitions or typed statements.
- The text checks were written after reading the stored answers, so their results on them are **in-sample** and do not predict a future acceptance rate.

## 5. Compatibility

- Historical prompts, recordings, results and workbooks are not edited. The v1 and v2 tool schema and prompt hashes stay byte-identical.
- A stored answer keeps its original status as history. If it fails the new rules it must be shown as not currently verified, with the corrected arm B card.
- Metric names, function signatures used by Phase 4 and existing card fields stay; new fields are optional.

## 6. What still needs a live evaluation

Whether prompt v3 lowers these errors, its acceptance and fallback rates, and its cost and latency need a new live run that the
owner authorizes, with a pilot first. Whether the recommendations are good needs independent human raters.

---
*Integration note, 2026-12-21 (candidate branch `integration-4.1`, added after the registration above, which is kept as committed):* final numbers ADR-038 and evaluation plan v2.7 (unchanged). Mapping: `docs/MFA_Solution_Handbook.md` section 9, "Phase 3 decision records merged at integration 4.1".
