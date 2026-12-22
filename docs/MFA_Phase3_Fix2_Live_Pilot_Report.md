# Phase 3 fix2: live pilot report

- **Date:** 2026-12-21. Branch `phase3-fix2`.
- **Result:** the pilot **failed**. The 60-case evaluation was **not run**. No further live calls were made.
- **Proposed Gate 4 status: FIX.** Not merged, not pushed. Live calls are switched off again.
- **Evidence:** `docs/phase3_fix2/live/pilot1/`. Authorization and execution log: `docs/phase3_fix2/MFA_Phase3_Fix2_Live_Authorization.md`.

## 1. Result against the registered criteria

| Criterion | Required | Measured | Met |
|---|---|---|---|
| Valid submissions | 9 of 10 | **7 of 10** | **No** |
| Arm C accepted or repaired | 4 of 5 | **2 of 5** | **No** |
| Arm D accepted or repaired | 4 of 5 | 4 of 5 | Yes |
| Accepted citations of the wrong product or period | 0 | 0 | Yes |
| Unsupported numerical claims accepted (automated check) | 0 | 0 | Yes |

## 2. What failed

**Arm C ran out of output space.** Three of its five answers hit the limit of 4,096 output tokens and were cut off. The two that finished used
4,025 and 4,050, so they were nearly cut off too.

| Final request, arm C | fix1, 60 cases | fix2 pilot, 5 cases |
|---|---|---|
| Mean output tokens | 3,032 | 4,073 |
| Cut off | 0 | 3 |
| Mean submission length, characters | 1,695 | 1,682 |

The submissions did not get longer, so the extra output is the model's own reasoning. The likely cause is that prompt v3 and the metric definitions
give it more to check. Arm D spreads its work over several requests; its longest was 3,351 tokens.

The remediation report's cost estimate scaled input size only, so it did not predict this. That was a gap in my preparation.

## 3. The seven complete answers

I compared each one with its evidence. This is my reading, not human validation.

| Question | Finding |
|---|---|
| Availability, revision and peer statements | All typed statements match the computed values, except one marked "not checked". No answer contradicts the direction of the evidence |
| Defects of the earlier review | None repeated: no improved availability called worse, no day-of-week claims, no wrong revision direction, no false "localized" |
| **False statement accepted** | **One.** Arm D, S781-P151-W05, says "several full-day sellouts". The longest stockout was 13 of 16 trading hours. Verifier 2.0 has no check for this |
| Overstated wording accepted | One. Arm D, S771-P860-W09, says promotion activity "does not explain the drop". Promotion had weakened, though by less than the registered size |
| Rejected answers | One. Arm D, S140-P345-W09, says its evidence is conflicting and also sufficient. The rule against that dates from verifier 1.0. The rejection is correct |
| Hypotheses rejected wrongly | None. One answer still listed a hypothesis it doubted (store-wide disruption), which the verifier does not reject |

## 4. The two open thresholds

- **Wrong rejections, limit 5%: still unresolved.** The offline finding stands: 14 of 105 (13%). The pilot had 0 wrong rejections in 7 valid
  answers, which is far too few to show a rate below 5%.
- **Acceptance, limit 90%: not measured.** It applies to the full run. The pilot accepted 6 of 10.

## 5. Arms A, B, C and D

The registered comparison needs the 60-case run, so it **was not done**. The table shows only the five development cases. It says nothing about which arm is better.

| Case | A | B | C | D |
|---|---|---|---|---|
| S781-P151-W05 | Check availability | Check availability | *Fallback to B (cut off)* | Check availability |
| S704-P23-W07 | Review regional demand | Review regional demand | *Fallback to B (cut off)* | Review a downward adjustment |
| S771-P860-W09 | Request information | Keep the forecast for now | Request information | Check availability |
| S406-P677-W05 | Local store check | Local store check | *Fallback to B (cut off)* | Check availability |
| S140-P345-W09 | Review promotion | Review promotion | Request information | *Fallback to B (rejected)* |

| | A | B | C | D |
|---|---|---|---|---|
| Genuine AI answers shown | - | - | 2 | 4 |
| Fallbacks to arm B | - | - | 3 | 1 |

Arms A and B used the corrected rules, and all ten of their outputs were accepted. No next-week outcomes were opened, so there is no accuracy or regret figure.

## 6. Deviation during the pilot

The pilot ran in two sessions.

1. The first stopped at its second request. The API refused arm D's request because the combined strict tool schemas were too large, a defect in the fix2 code.
2. I repaired it before any arm D answer existed: only the submission tool is now strict. Read-tool arguments are still validated in our own code before any query runs.
3. The pilot then resumed with the nine remaining answers. The cut-off answer from session 1 was kept and counted as a failure.

No prompt, verifier rule, limit or threshold changed. The reviewer should confirm that resuming was acceptable. It did not change the outcome: arm C fails either way.

Before the run I also closed two gaps: retries now reserve budget like any other request, and the pilot no longer opens next-week outcomes.

## 7. Cost

| | USD |
|---|---|
| Spent in this pilot | **0.045453** (arm C 0.016215, arm D 0.029238) |
| Left of the $4.00 authorization | 3.954547 |
| Cumulative project spend | 8.345788 |
| Left under the $17.00 project limit | 8.654212 |

These are ledger costs at the published prices; the provider's invoice is authoritative. No request needed a retry or went unanswered.

## 8. Quality checks

| Check | Result |
|---|---|
| Tests | 563 passed, 0 failed |
| Coverage | 91% overall, 96% governance, 96% forecast metrics, 89% investigation |
| Lint, formatting, strict types | clean |
| Live-call authorization | restored to `false` |

## 9. Phase 4 compatibility

I tested this on a throwaway merged copy. No Phase 4 branch was changed. The patches are in `docs/phase3_fix2/integration/`.

**Without changes:** 3 of 12 investigation integration tests fail, because historical answers are replayed under the new rules. The UI card parser also
cannot read 31 of the evidence items on five fix2 cards. This corrects the remediation report, which did not list the UI parser.

| Change | File | Patch |
|---|---|---|
| Replay recordings under `fix1-pilot1`, then recheck them with `recheck_recorded`. If one fails now, show the corrected arm B investigation marked as a rejected AI output | `mfa/planning_outputs/investigations.py` | `phase4_backend.patch` |
| Plain names for the two new revision metrics | same file | same |
| Test expectation: 3 of the 10 recorded demonstration answers still pass, not 9 | `tests/planning/test_investigation_integration.py` | same |
| Accept a definition in parentheses after a metric name, and status lines followed by evidence | `ui/adapters/card_parser.py` | `phase4_ui.patch` |

**With the patches:** 128 planning tests pass (10 skipped), the 26 UI provider tests pass, and every evidence item on the five cards parses.

Still to do by those teams:
- Rebuild the stored investigation outputs after merging.
- Show which rules an answer was checked under. The export has no field for this yet.
- Do not show fix2 pilot answers as current AI results, because the pilot failed.
- Run the full UI page tests; I ran only the provider tests.

## 10. Proposed disposition

**Gate 4: FIX.** Open items:

1. Arm C does not finish reliably within the output limit.
2. The 5% wrong-rejection criterion is unresolved.
3. The 90% acceptance threshold and the comparison of all four arms are unmeasured under fix2.
4. The verifier accepts false statements about stockout length.
5. Independent human ratings are pending.

Arm B stays the default investigator.

**Decision for the reviewer: how to handle the output limit.** Each option needs a dated amendment and a new pilot id before any call.

| Option | For | Against |
|---|---|---|
| **Raise the limit to 8,192 for both arms (recommended)** | Fixes the measured cause; prompt, effort and rules stay the same; small cost | Slower answers. The registered limit is 30 s for the 95th percentile, and arm C already takes up to 20 s |
| Lower the effort setting | Faster and cheaper | May weaken the reasoning the corrections rely on |
| Drop arm C and test only arm D | No change to arm D | Loses the registered comparison of the two AI designs |

Item 4 should be fixed in the same amendment. The pilot cases have now been used for fix2 as well, so a second pilot can only show that the technical problem is solved.
