# Phase 4 and the Phase 3 investigation rules: interface, tests and merge notes

Phase 3 owns `mfa/investigation/` and `config/investigation.yaml`. Phase 4 did not change them.

**Status after integration 4.1 (2026-12-21, candidate branch `integration-4.1`, not merged into the main line).** Phase 3 (`phase3-fix2` at
`a059f46`, code frozen at `1243065`) is merged into the candidate. The candidate runs ruleset `fix6` (verifier 2.4, arms A 1.3 / B 1.4); every
recorded answer still replays under its own ruleset. The main line (`phase0-remediation` at `0176c83`) still runs `fix1` (verifier 1.0) and shows
current results from verifier 2.2. The text below was written before the merge, against commit a9aac1c (`fix4`, verifier 2.2); its numbered steps
in section 3 have been carried out on the candidate. Record: `docs/phase4_1_integration/MFA_Phase4_1_Integration_Record.md`.

## 1. The M5 peer rule
**Problem.** The rule asks for three comparable regions. M5 has three states, so a product has two at most. This is a mismatch between a
configuration and a dataset, not a finding about any product. Arm B then adds "insufficient evidence", which overrides every other finding.

| What Phase 4 does now | What it does not do |
|---|---|
| Detects the mismatch before each cycle and states it in the workbook and the UI export | Lower the minimum, for M5 or in general |
| Labels the M5 investigations "NO CONCLUSION: regional comparison not available" | Read a missing comparison as "the forecast is right" |
| Shows the evidence that needs no peers | Change the investigation's own finding or next step |

**What the change must do** (the acceptance criteria used by the Phase 4 contract tests):
1. FreshRetailNet keeps the registered peer minimum of three.
2. M5 may use two eligible regions as limited corroboration: an observed pattern, never a cause, never enough alone.
3. Zero or one eligible region: no regional statement. Two that disagree: no regional statement.
4. A missing comparison does not cancel a finding that rests on other evidence (bias, availability, promotion, revision).
5. With nothing but regions to go on, the result stays "insufficient evidence".
6. The change is registered with a date before it is measured.

**Status.** Phase 3 registered and implemented such a rule on its branch (`docs/phase3_fix3/MFA_Phase3_Fix3_M5_Peer_Amendment.md`, setting
`m5.peer_min_regions: 2`, findings `regional_movement_shared` and `regional_movement_not_shared`). By its own report, on 200 development cases
insufficient-evidence findings fall from 200 to 27, but only 9 cases become sufficient for a conclusion. That is a different result, not a proven better one.

## 2. Recorded AI answers
The answers were accepted under verifier 1.0. The corrected verifier 2.0 rejects six of the nine accepted pilot answers (2.1 the same), and
verifier 2.2 a seventh. "Now" below means 2.2. Verifier 2.4 (fix6, used on the candidate) gives the same result and the same reasons for all ten
answers (`docs/phase3_fix6/integration/pilot_current_verification.json`).

| Development case | Fixed evidence (C) | Tool-using (D) |
|---|---|---|
| Store 781, product 151 | accepted, now **rejected** (peers were mixed, not local) | accepted, now **rejected** (peers; unsupported weekday statement) |
| Store 704, product 23 | accepted, now **rejected** (availability had improved) | accepted, now **rejected** (2.2: forecast bias below the registered size) |
| Store 771, product 860 | accepted, accepted | **rejected** both times (invented evidence id; unqualified "lost sales") |
| Store 406, product 677 | accepted, accepted | accepted, now **rejected** (availability change below the limit; wrong forecast week) |
| Store 140, product 345 | accepted, now **rejected** (peers; availability) | accepted, now **rejected** (peers; availability) |

Phase 4 shows an answer as AI only if both checks accept it: two of ten. All others show the rule-based result with the reason. The current
result is copied from committed Phase 3 evidence (`pilot_current_verification.json`, matched by a hash of the answer text). An answer without
such a row is labeled "not checked under the current rules". **Accepted does not mean correct**: the Phase 3 report notes that an accepted answer
can still contain a statement that no check covers.

## 3. Merging
1. Merge the reviewed Phase 3 branch first, then this branch. Do **not** apply `docs/phase3_fix2/integration/phase4_backend.patch`: this
   branch already covers it (version-aware replay, both verification results).
2. Expected text conflicts: see the merge check in `docs/MFA_Phase4_Final_Business_Acceptance.md`, section 10.
3. Run `uv run pytest tests/planning tests/investigation`. The tests that are BLOCKED here (scenarios 9 and 43) must then run and pass.
4. Change the matrix row BR-17 to the setting then in force, and rebuild the cycle, the benchmark workbook and the UI export: M5 investigations will differ.
5. The Phase 3 pilots on fix3 (met its five criteria; the run then stopped on an accepted contradicted answer and on cost), fix4 (failed),
   fix5 (failed) and fix6 (failed: arm C 3 of 5, arm D 5 of 5) are not shown anywhere here: Gate 4 is still FIX and no new AI result is eligible.
6. If Phase 3 records new answers, refresh `pilot_current_verification.json` from its committed evidence.

Numbers: ADR-038 and plan v2.7 belong to Phase 3; ADR-039 and plan v2.8 to this work. The later Phase 3 amendments are ADR-040 to ADR-044 and
plan v2.9 to v2.12 (mapping: handbook section 9, "Phase 3 decision records merged at integration 4.1").
