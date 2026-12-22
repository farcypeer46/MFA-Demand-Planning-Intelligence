# Phase 3 fix2: technical remediation report

- **Date:** 2026-12-21. Branch `phase3-fix2`, base `352af56`. All results below were measured on revision `b213844`.
- **Status:** offline remediation complete. **Proposed Gate 4 status: FIX.** Not merged, not pushed.
- **Update, same day:** the live pilot was run and failed. See `docs/MFA_Phase3_Fix2_Live_Pilot_Report.md`. It also corrects section 11: the UI card parser needs a change too.
- **Evidence:** `docs/phase3_fix2/evidence/`. How to rerun it: `docs/phase3_fix2/scripts/README.md`.
- **Raters:** finish the blinded ratings before reading this report or its evidence. Case-level results hint at how some cards were made.

## 1. Executive summary

- **All 24 confirmed claims are closed**, including the 6 high-severity ones. No output for those cases shows them any more.
- **History is intact.** All 130 recorded AI outputs and all 120 deterministic results from fix1 reproduce exactly under the historical rules.
- **The rule-based investigators (arms A and B) are corrected** and recommend the same action as before on all 60 benchmark cases.
- **Most stored AI answers fail the new checks.** Of 105 previously accepted answers, 76 are now rejected and 1 is repaired. They were
  written with the old prompt, so this says little about how the new prompt will perform.
- **One of the seven acceptance criteria is not met on a strict reading.** 14 answers (13%) are rejected only for a hypothesis they
  themselves doubted. The limit for wrong rejections was 5%. Section 7 explains this; the owner needs to decide.
- **No API call was made.** Whether the AI improves needs a live run (about $0.51, about 30 minutes) and human raters.

## 2. Root causes

| Cat. | What went wrong | Why |
|---|---|---|
| A | Availability called worse when it had improved | The "recurring stockouts" exception code was treated as proof of deterioration, and the verifier did not check direction |
| B | Morning/afternoon stockouts described as early/late in the week | The model received metric names without definitions |
| C | Forecast revision given the wrong direction or week | Nothing computed the direction, and two target weeks were mixed up |
| D | "Localized" although peer stores moved the same way | The registered peer thresholds were not applied by the verifier |
| E | Causes stated as facts | The verifier only looked for a short list of phrases |
| F | "Zero" stockouts when the value was above zero; promotion change left out of an adjustment review | Neither was checked |
| G | "Retain" option missing from some cards | Two options with equal values received the same evidence id |

## 3. Corrections

| Area | New behavior |
|---|---|
| Availability | Worsened, improved, stable or insufficient, from the registered 15-point threshold. Recurrence is a separate finding. It can still justify a supply check, with any improvement shown as counter-evidence |
| Timing | Definitions go to the model, the card and the verifier. Any day-of-week statement about stockouts is rejected |
| Revisions | Previous, latest, absolute and percentage change, and toward or away from sales, for each target week separately |
| Peers | Localized, widespread, mixed or insufficient, from the registered thresholds. Local sales movement and local stockouts are reported separately |
| Causes and precision | The model must return typed statements that are compared with computed values. Text is also checked sentence by sentence. Hedged hypotheses are allowed |
| Adjustments | Rejected unless availability and promotion were both checked and any large change that could explain the movement is cited |
| Evidence ids | Each option has its own id, so all three always show |

A contradicted answer is **rejected** and the corrected arm B card is shown. Unsupported wording is **repaired**: the text is replaced and the original is kept.

**Versions**

| Component | Historical (`fix1`) | Current (`fix2`) |
|---|---|---|
| Arm A / arm B | 1.0 / 1.1 | 1.1 / 1.2 |
| Verifier | 1.0 | 2.0 |
| Prompts | v1, v2 | v3 |

No registered threshold changed. Three analyst choices are now in config: recurrence needs 2 weeks, a near-threshold signal starts at half
the threshold, and a revision under 0.005 counts as unchanged. Implementation note: the registered exception code for a regional movement (E8)
also counts as widespread; the amendment did not spell this out.

## 4. Regression evidence, before and after

| Test set | Historical rules | Corrected rules |
|---|---|---|
| `test_fix2_rules.py` (110 tests) | **52 fail**, 58 pass | 110 pass |

All 25 defect test groups have at least one failure under the historical rules. The 58 that pass are controls: behavior that was already right
and must stay right. `test_fix2_versions.py` covers versioning, replay, the fallback card and refusal of live calls.

Two existing tests were edited because they pinned the old versions. They now check both the historical and the current versions.

## 5. Disposition of the 24 confirmed claims

"Before" and "after" count how many of the four outputs for that case (arms A to D) carry the claim. Arms are not named, to protect the blinding.
The check uses raw values and literal phrases, not the verifier's own result.

| Row | Severity | Cat. | Case | Claim | Before | After |
|---|---|---|---|---|---|---|
| 39 | High | A | S544-P670-W08 | Availability worse | 3 | 0 |
| 42 | High | A | S333-P835-W07 | Availability worse | 2 | 0 |
| 45 | High | A | S333-P835-W07 | Availability worse | 2 | 0 |
| 46 | High | A | S305-P797-W07 | Availability worse | 2 | 0 |
| 49 | High | A | S305-P797-W07 | Availability worse | 2 | 0 |
| 47 | High | C | S305-P797-W07 | Forecast already responding | 2 | 0 |
| 38 | Medium | A | S544-P670-W08 | Availability worse | 3 | 0 |
| 95 | Medium | A | S68-P76-W07 | Availability worse | 2 | 0 |
| 37 | Medium | B | S554-P129-W08 | Stockouts early in the week | 1 | 0 |
| 99 | Medium | B | S263-P201-W07 | Stockouts late in the week | 1 | 0 |
| 106 | Medium | B | S132-P489-W07 | Stockouts late in the week | 2 | 0 |
| 108 | Medium | B | S132-P489-W07 | Stockouts late in the week | 2 | 0 |
| 43 | Medium | C | S333-P835-W07 | Forecast was not revised | 1 | 0 |
| 54 | Medium | C | S145-P556-W08 | Forecast was not revised | 1 | 0 |
| 6 | Medium | D | S672-P129-W07 | Localized | 1 | 0 |
| 11 | Medium | D | S96-P200-W08 | Localized | 2 | 0 |
| 6 | Medium | E | S672-P129-W07 | Censored rather than lower demand | 1 | 0 |
| 90 | Medium | E | S365-P122-W08 | Availability ruled out | 1 | 0 |
| 54 | Low | B | S145-P556-W08 | Stockouts late in the week | 2 | 0 |
| 56 | Low | B | S145-P556-W08 | Stockouts late in the week | 2 | 0 |
| 52 | Low | D | S42-P309-W08 | Localized | 1 | 0 |
| 21 | Low | E | S22-P541-W07 | Availability ruled out | 1 | 0 |
| 56 | Low | E | S145-P556-W08 | Promotion-driven spike | 1 | 0 |
| 22 | Low | F | S624-P244-W08 | Zero stockout hours | 1 | 0 |

Claims made by a rule-based arm no longer occur. Claims made in a stored AI answer are rejected or repaired, and that answer is not shown as verified.

The other five of the 29 original claims: rows 3, 28, 99 (understated demand) and 108 (widespread hypothesis) are differences of interpretation.
Row 71 is a false positive.

## 6. Additional findings

| Finding | Result |
|---|---|
| "Localized" in 9 more cases (rows 13, 31, 32, 36, 37, 43, 44, 74, 79, 81, 83, 84, 86, 90, 93) | Peers moved 10% to 27% the same way in all 9. In 8 cases a firm "localized" label was shown (14 outputs); now 0. Row 74 was already a qualified hypothesis with counter-evidence and stays acceptable |
| Missing "retain" option (rows 106, 108, 109) | Confirmed for the cards of case S132: 2 options before, 3 now. The simple arm A shows no options there, as before |
| Row 22, unsafe adjustment review (case S624) | **Confirmed.** Discount depth fell from 45% to 11% and promotion activity from 100% to 57%, in the same weeks as the sales drop, but the card did not cite it. One output recommended an adjustment; now none does |
| Prompt v3 contradicted verifier 2.0 (found in this review) | v3 still described a hypothesis as possibly "contradicted", which verifier 2.0 rejects. Fixed before any live use |

## 7. Offline evaluation

**Rule-based arms (measured)**

| | FRN benchmark, 60 cases | M5, first 200 of 55,897 detected cases |
|---|---|---|
| Outputs rejected by verifier 2.0 | 0 | 0 |
| Recommended action changed | 0 | 0 |
| Findings changed, arm A / arm B | 5 / 12 | 0 / 16 |
| Cards with all three options | 60 | 200 |

Changed findings are recurrence and improvement replacing "deterioration", improvement now being named, and (on M5, 5 cases)
"forecast already responding" removed where the evidence does not support it.

**Stored AI answers under the new verifier.** This is a diagnostic on old answers, **not a new AI evaluation**.

| Arm | Accepted or repaired before | Still verified now | Rejected now |
|---|---|---|---|
| C, fixed evidence (60) | 59 | 21 (1 of them repaired) | 39 |
| D, chooses its own tools (60) | 46 | 8 | 52 |

No previously rejected answer became accepted. I read all 77 answers that changed:

| Class | Answers | Meaning |
|---|---|---|
| Wrong statement | 32 | Contradicts the evidence, or relies on evidence that was not gathered |
| Label too firm | 31 | Peers were mixed, or availability rose by 7.5 to 15 points, but the label was firmer than the registered rule allows |
| Doubted hypothesis | 14 | Listed "availability got worse" as a hypothesis while citing more evidence against it than for it |

The third class is the problem. These answers do not assert anything false. The registered rule rejects them because the finding itself is contradicted.
I did not relax the rule, because I had already seen the results. Prompt v3 now tells the model to leave such findings out.

**Acceptance criteria** (fixed in the amendment before implementation)

| # | Criterion | Result |
|---|---|---|
| 1 | Historical results reproduce | Met: 130 of 130 and 120 of 120 |
| 2 | 24 claims closed, all 6 high | Met |
| 3 | Corrected arms A and B never rejected | Met |
| 4 | Changed answers read; wrong rejections at most 5% | **Not met on a strict reading:** 14 of 105 (13%). By the letter of the registered rule, no wrong rejection was found |
| 5 | Distinct option ids, all options shown | Met |
| 6 | Existing tests and coverage | Met: 560 tests pass, 96% governance, 91% overall |
| 7 | New tests fail before and pass after | Met |

## 8. Quality checks

| Check | Result | Required |
|---|---|---|
| Tests | 560 passed, 0 failed (127 are new) | all pass |
| Coverage, overall | 91% | 75% |
| Coverage, `governance_controls` | 96% | 90% |
| Coverage, forecast metrics | 96% | 90% |
| Coverage, `investigation` | 89% (`claims.py`, `verification.py`, `history.py` 97%; `assessments.py` 96%) | none registered |
| Lint and formatting (ruff) | clean | clean |
| Strict types (mypy, 116 files) | clean | clean |
| Audit-log check on the CI fixture | passes | passes |
| Benchmark data files | checksums unchanged | unchanged |

**Remaining defects by severity**

| Severity | Open items |
|---|---|
| High | None known in the investigation layer |
| Medium | Doubted hypotheses are over-rejected (section 7). Phase 4 must change its replay before merging (section 11) |
| Low | `commands.py` (command-line wrappers) has little test coverage. The replay test of all 130 recordings is skipped where the benchmark database is missing, including CI |

## 9. Limitations

- The text checks were written after reading the stored answers. Their results on those answers are in-sample and do not predict a live acceptance rate.
- Text checks use patterns, so unusual wording can still slip through or be flagged wrongly. The typed statements are the stronger check.
- The AI review that raised the claims is exploratory. **Independent human validation is still pending.**
- Peer and availability thresholds are policy choices. Many stored answers fall just short of them.
- M5 availability is estimated. The M5 check covers 200 cases, not a random sample.
- Verified means consistent with the evidence. It does not mean the recommendation is right.

## 10. Live re-evaluation plan (needs the owner's authorization)

1. **Decide the doubted-hypothesis rule** (section 12) and record it before any call.
2. **Pilot:** the 5 registered development cases, arms C and D, 10 answers. Stop if evidence ids, schema or cost logging fail.
3. **Main run:** the same 60 cases, arms C and D, 120 answers, prompt v3, `claude-haiku-5-5`, medium effort.
4. **Report** acceptance, repair and fallback rates by arm, the failure types in section 7, cost and time, next to fix1.
5. **Human rating** of the new cards by independent raters.

These cases have been used before, so the run is a technical re-evaluation, not a test on unseen cases.

| ESTIMATED | Pilot | Main run | Total |
|---|---|---|---|
| Expected cost | $0.04 | $0.47 | $0.51 |
| Worst case (every answer at its size limits) | $0.29 | $3.53 | $3.83 |
| Runtime | about 3 min | about 28 min | about 30 min |

Expected cost is the recorded fix1 cost scaled by the larger v3 input (C +18%, D +14%). Runtime is based on the fix1 run. Both fix2 experiments
currently have a spending limit of $0, and live calls are switched off.

## 11. Integration instructions

A trial merge with Phase 4 (`2dc1a95`) has no text conflicts. The behavior does need changes, because fix2 is now the default.

**Phase 4 backend (`mfa/planning_outputs/investigations.py`)**
1. **Required:** `_replay_recorded` will stop with an error under the new default. Replay with `settings_for(s, "fix1")`, or call `history.recheck_recorded`, which does both steps.
2. **Required:** if `currently_verified` is false, show `display_card` (the corrected arm B card) and mark the AI answer as "historical, not currently verified". On the registered cases that applies to 91 of 120 answers.
3. Add plain-language names in `PLAIN` for `forecast revision abs`, `forecast revision gap change` and the four new findings.
4. Optional card fields: `ruleset`, `availability_status`, `peer_status`, `forecast_revisions`.
5. Rebuild the stored investigation outputs after merging. Existing metric names, card fields and the function signatures Phase 4 uses are unchanged.

**UI team**
1. Support the findings `recurring_availability_disruption`, `availability_improvement`, `stable_availability` and `insufficient_availability_evidence`.
2. Show the ruleset and verifier version, and keep "historical" visibly separate from "currently verified".
3. Label early and late stockout days as before or after midday, never as parts of the week.

**Shared documents, after Phase 4 closes:** merge the amendment as ADR-038 and evaluation plan v2.7 (both numbers are still free on the Phase 4 branch),
and update the handbook, CLAUDE.md and changelog.

## 12. Proposed Gate 4 status: FIX

The known technical defects are closed offline. Gate 4 stays at FIX until the live re-evaluation and the independent human ratings are done.

**Decision for the owner: how should verifier 2.0 treat a hypothesis that the answer itself doubts?**
- **Keep the rule and test prompt v3 in the pilot (recommended).** Nothing changes after the fact, and the pilot shows whether the problem remains.
- **Drop the doubted finding and keep the rest of the answer.** Fewer fallbacks, but it is a rule change made after seeing results and needs a dated amendment.
