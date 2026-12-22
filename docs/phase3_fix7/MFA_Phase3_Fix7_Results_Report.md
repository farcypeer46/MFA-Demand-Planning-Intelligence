# Phase 3 fix7: before-and-after report (ruleset fix6 -> fix7)

- **Label:** MEASURED offline, on development data only (M5 development weeks, FRN training split). No live AI call, no frozen week, no threshold change.
  "Verified" means technically verified (evidence and citations). It does not mean business accuracy. A different result is not by itself a better one.
- **Branch:** `phase3-fix7` (local), from `integration-4.1` at `0df8bb4`. Rules: ADR-045, plan v2.13, `MFA_Phase3_Fix7_Technical_Amendment.md`.
- **Evidence:** `diagnostics/harness_fix6_vs_fix7.json` (T1, T2, T4, T6 and actions per output), `diagnostics/band_selection.json`,
  `evidence/verify_cycle_candidate.json` (28 reconciliation checks), `evidence/replay_check_summary.json` and `evidence/replay_check_answers.json`
  (177 recordings), `evidence/test_run.txt` (full suite).
- **Status:** Gate 4 stays FIX. Nothing here is a gate verdict.

## 1. The defects the reviewer named (32 M5 cycle investigations)

| Defect | fix6 | fix7 | How |
|---|---|---|---|
| Temporary fluctuation reported together with persistent bias (T1) | 11 | 0 | R1: the two are mutually exclusive (arm B; verifier 2.5 rejects any arm that reports both) |
| Investigated week differs from the card week, with no reason given | 12 | 0 without a reason | R3: `investigated_period_reason` recorded for all 32 (20 card week, 12 latest deviation in the 4-week lookback) |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | |
| Wrong-period citation (T4) | 0 in arm B (26 in recorded AI answers) | 0 in arm B; verifier 2.5 rejects them in any arm | R4: per-finding reference windows |
| Card cause disagrees with the investigation | 19 | of the 19: 7 consistent, 6 unresolved, 6 not assessed; plus 1 new conflict (unresolved). All 32 cases: consistent 12, not assessed 13, unresolved 7 | R5/R6, below |
| Noise band of 100% or more | 22 of 32 (9 exactly 100%) | unchanged (B1 retained) | R2 applies to downward cases only, below |
| Abstention without actionable missing information (T6) | 0 in arm B | 0; every missing item names what it would settle and who provides it | R7 |

*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*

### Noise band (D2, registered and run before implementation)
Candidates on M5 weeks 221-231 (model-selection validation, not an untouched evaluation), 191 eligible cases, 82 series clusters, 1,000 resamples:
- Informativeness difference B2 - B1 = +0.049, 95% interval [-0.030, +0.136]. The lower bound is not above 0.
- Calibration error: B1 0.109, B2 0.150 (4.1 points worse). That is within the 5-point limit, but the interval rule already fails.
- **B1 retained.** Bands of 100% or more stay in 22 of 32 cycle cases.

*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*

*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*

## 2. All populations (arm B; T1/T2/T4/T6 counts per output)

| Population | n | T1 before -> after | T2 before -> after | T4, T6 | Verification | Evidence sufficient | Output identical |
|---|---|---|---|---|---|---|---|
| M5 cycle cases | 32 | 11 -> 0 | 3 -> 0 | 0 -> 0 | all accepted | 3 -> 13 (11 after R3) | 3 |
| M5 development 200 | 200 | 42 -> 0 | 40 -> 0 | 0 -> 0 | all accepted | 9 -> 43 | 7 |
| M5 validation 200 (weeks 221-231) | 200 | 48 -> 0 | 28 -> 0 | 0 -> 0 | all accepted | 26 -> 56 | 21 |
| FRN registered 60 (arms A and B) | 120 | 9 -> 0 | 2 -> 0 | 0 -> 0 | all accepted | 73 -> 76 | 84 |

Main transitions:
- Retain -> review upward: cycle 9, development 32, validation 24, FRN 3.
- Retain -> monitor (R2): cycle 1, development 9, validation 12.
- Smaller shifts: retain -> review downward and retain -> investigate availability.

Every newly conclusive case is a former fluctuation-plus-bias case. **More conclusive "review upward" steps is a mechanical consequence of R1, not a
target, and not evidence that the recommendations got better.** A review step never changes a forecast: any change still goes through the tiered
approval gate.

## 3. Preservation

- **Historical outputs:** fix6 reproduces its baseline (32 cycle + 120 FRN outputs) exactly. The fix6-vs-fix6 harness covered 552 outputs with no difference.
- **Recorded AI answers:** all 177 replay under their own rulesets, and any difference raises an error. The recorded state and verifiers 2.2 and 2.3
  are identical to the integration 4.1 evidence. As a diagnostic re-check with no historical verdict changed:
  - Verifier 2.5 accepts 33 of 177 (2.4: 55; 22 newly rejected).
  - The added failure kinds are wrong-period citation (36), abstention without actionable missing information (20) and fluctuation with persistent bias (4).
  - By arm under 2.5: C 20 accepted + 1 repaired of 87, D 13 of 90.
- **Planning:** the three release cycles (A as of 259, B SYNTHETIC as of 256, A as of 263) match integration 4.1 exactly in every count, $
  figure, cell, route and worked example. The only difference is one extra row in `definitions.json`. Reconciliation passes 28 of 28. The D6
  block removed no proposal in these cycles: no unresolved exception had a rule-table proposal.
- **Contract:** the 1.2 export is the 1.1 export plus seven keys. Every other file is byte-identical.

## 4. Case reading (Claude Code reading, not an independent human review)

*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*

A reading of 20 seeded development cases was not done in this workstream. That is a limitation.

*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*
