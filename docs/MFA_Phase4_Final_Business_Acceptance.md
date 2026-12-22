# Phase 4: final business acceptance

2026-12-21. Development data only. No live AI call, no model training, no frozen data, no human evaluation file was used. Gate 5 is **not** decided here.

## 1. Summary
- **What works.** A planner can review a short list, record a decision even when nothing changes, enter a change, get it approved, publish, reopen
  and undo. The five journeys ran end to end on copies, and the plan is the same number in the database, export, summary and Power BI file.
- **What was wrong.** Fourteen findings after the first remediation (section 3). The worst: recorded AI answers were shown as accepted although the
  corrected checks reject most of them; 14 of the 50 listed exceptions were called normal variation although they missed in one direction; and a plan could be
  published without a word about unreviewed items.
- **What it does not show.** No planner has used it. No time saving, better decision or business benefit was measured. The alerts are weak filters (section 5).
- **What blocks a stronger claim.** The corrected investigation rules are on the unmerged Phase 3 branch. Until then no retail-product (M5) investigation reaches a conclusion.
- **Proposed disposition:** conditional acceptance of the backend workflow (section 14). The reviewer decides.

## 2. Business rules
Twenty rules with objective, inputs, limits, origin, missing-data behavior, approval, audit and tests: [`phase4_remediation/business_rule_matrix.yaml`](phase4_remediation/business_rule_matrix.yaml).
A test compares every configured value with the setting in force. Classes: A registered analytical rule, B configurable policy, C data limitation, D operational control,
E demonstration assumption, F unvalidated hypothesis.

| Finding about the rules | Consequence |
|---|---|
| No limit was agreed with a planning organization | All approval, alert and list limits are placeholders |
| M5 peer comparison needs three other regions; two exist | Can never be met. Stated, not lowered |
| "Widespread" needs five regions; M5 has three | Can never be met in M5. Stated |
| Season pace alert needs four known weeks; the current season has two | Not evaluated this cycle. Stated |
| Large-event rule needs promotion records | Cannot fire in the real plan (Track A) |
| Automatic changes: the $25 floor overrides the 5% limit | In the Track B scenario all 16 automatic changes passed only through the floor (largest 15.2%, $15.56; total $90.45). Harmless in dollars, but the 5% rule decided nothing. **A business decision** |

Impossible settings now stop a cycle before anything is written.

## 3. Findings, causes and corrections
| ID | Before | Root cause | After | Test | Limit |
|---|---|---|---|---|---|
| FA-01 | Nine recorded AI answers shown as accepted | Only the original check was replayed | Both checks shown; AI only if both accept: 2 of 10 | scenarios 28, 43 | Accepted is not the same as correct |
| FA-02 | 32 of 32 M5 investigations "insufficient evidence" without the reason | Peer minimum cannot be met by the data | Labeled "NO CONCLUSION: regional comparison not available" | 9, 10 | Rule change belongs to Phase 3 |
| FA-03 | 14 of the top 50 described as normal variation although misses went one way | Advice came from the cause check alone and ignored the alert | Advice uses alert, direction and cause; checked on all flagged items | 12, 13, 47 | Advice is a question, not a diagnosis |
| FA-04 | No record of "looked at, no change" | Only changes were modeled as decisions | Five review states with name, role, reason, audit | 35, 36, 48, 49 | Not used by a planner yet |
| FA-05 | Publication silent about unreviewed items | Release looked at manager items only | Counts shown, acknowledgement needed, stored with the plan | 37, 38, 40 | Does not block: no policy says it should |
| FA-06 | README quoted 59/60 and 46/60 as current | Written before the corrected check | Marked historical; corrected check accepts 25 of 120 | manual read | none known |
| FA-07 | No proposed change in the plan, unexplained | One cause can create a number, and only on the list | The reason is printed in the workbook, summary and export | 18, 21 | none known |
| FA-08 | 51 suspected data errors invisible below the list | The rest was only counted | Stated in the workbook and summary; list (withheld from the public release: it names individual M5 observations) | `test_suspected_data_errors…` | Need a data check; not confirmed errors |
| FA-09 | Nine defect rows without severity, cause and files | Shorter table for low items | Completed | manual read | none known |
| FA-10 | Demo script described withdrawn screens and numbers | Not updated after the rebuild | Rewritten; old one archived (private folder) | manual read | Not rehearsed by a person |
| FA-11 | Dollar range shown without its known weakness | Only average coverage was reported | Each side checked alone; 15 of 50 listed items carry a warning | `test_range_note…` | The range itself is unchanged |
| FA-12 | An impossible setting would run silently | No check between rules and data | Checked before each cycle | `test_impossible_rules…` | Checks the rules in the matrix only |
| FA-13 | UI export lacked reviews, reasons and check versions | Contract 1.0 predates them | Contract 1.1, additions only | 44, 45 | UI must adopt it |
| FA-14 | "No change" could be recorded while a proposal waited; after release, undecided items were recounted as zero | Found by the new scenarios, in this work's own new code | Refused; a published plan shows the counts stored at release | `test_no_change_waits…`, journey A | none known |

The 38 earlier findings: [`phase4_remediation/defect_disposition.md`](phase4_remediation/defect_disposition.md).

## 4. Business scenarios
Controlled inputs, not measured performance. Each test states situation, evidence, missing information, expected and **forbidden** behavior, decision state and audit record:
[`phase4_remediation/scenario_matrix.json`](phase4_remediation/scenario_matrix.json).

51 tests for 50 scenarios: 49 passed, 2 blocked, 0 failed. Blocked is not passed.

| # | Scenario | Expected | Forbidden | Result |
|---|---|---|---|---|
| 1 | Sales below forecast, normal availability | Ask the store to check; keep the forecast | Blame availability or adjust at once | PASSED |
| 2 | Sales below forecast during severe stockouts | Check availability first; name the missing stock data | Read low sales as low demand | PASSED |
| 3 | Sales increasing as availability improves | The improvement is stated and any availability finding is qualified | Describe availability as worse | PASSED |
| 4 | Repeated disruption despite recent improvement | Check supply; say that this week improved | Say the problem is solved, or that it worsened now | PASSED |
| 5 | Promotion ending alongside a sales decline | 'Promotion-associated'; review the promotion assumption | Say the promotion caused it | PASSED |
| 6 | Promotion active alongside an unrelated decline | Promotion stays an unconfirmed hypothesis with counter-evidence | Explain the drop with it | PASSED |
| 7 | All comparable regions moving together | Review the regional assumption | Send one store to investigate itself | PASSED |
| 8 | One region deviating from comparable regions | Local pattern, store check | Call it a market trend | PASSED |
| 9 | Too few comparable regions | No local or shared conclusion; the limit is stated | Call it local; invent a peer | PASSED |
| 9 | Too few regions: independent findings survive | The bias review is still offered, with limited confidence | Drop it because peers are few | **BLOCKED** (needs the Phase 3 merge: two-region rule for M5 (fix3)) |
| 10 | No eligible peers | Monitor or ask; no geographic statement | Treat no evidence as 'the forecast is right' | PASSED |
| 11 | Conflicting promotion and availability evidence | Both shown, information requested | Pick one silently | PASSED |
| 12 | Persistent positive bias | Size and direction shown; ask why; change only for a named reason | 'Normal variation', or an automatic cut | PASSED |
| 13 | Persistent negative bias | Size and direction shown; ask why | 'Normal variation', or an automatic increase | PASSED |
| 14 | Large percentage error on very small volume | No large-error alert under 20 units; at most a statistical signal | A material exception | PASSED |
| 15 | Large absolute error, small percentage | Ranked by dollars, so it is reviewed; a 9% change above $500 needs a person | Hide it because the percentage is small | PASSED |
| 16 | Zero historical sales | Ratios empty, not zero or infinite | A made-up percentage | PASSED |
| 17 | Zero forecast with positive sales | Deviation in units; any change goes to the manager | Divide by zero; auto-apply | PASSED |
| 18 | Intermittent demand | Advice stays a check | A proposed number from a single spike | PASSED |
| 19 | New product with little history | Measured on known weeks only | Count unknown weeks as zero sales | PASSED |
| 20 | Missing actual observations | Skipped in both forecast and sales | Read as zero demand | PASSED |
| 21 | Forecast already revised toward sales | Keep the forecast, look again | Suggest cutting it twice | PASSED |
| 22 | Forecast revised away from sales | Not described as corrected | 'Already responding' | PASSED |
| 23 | Forecast unchanged despite new evidence | Not described as corrected | 'Already responding' | PASSED |
| 24 | Next-week and exception-week revisions differ | Only the next-week version counts as a response | Mix the two weeks | PASSED |
| 25 | Evidence for the wrong product | Rejected by verification | Shown as support | PASSED |
| 26 | Evidence for the wrong period | Rejected by verification | Shown as support | PASSED |
| 27 | Unsupported causal statement | Not accepted as written | A cause shown as fact | PASSED |
| 28 | AI answer rejected and replaced by rules | Rule-based result, with the reason of the rejection | The rejected answer as an AI result | PASSED |
| 29 | Valid manual adjustment | Recorded, applied to the draft, statistical forecast kept; the exception counts as reviewed | Overwrite the statistical forecast | PASSED |
| 30 | Negative manual adjustment | Refused | Stored or cut to zero | PASSED |
| 31 | Identical approval rows twice | Refused | Two decisions | PASSED |
| 32 | Contradictory approval rows | Refused in any order | The last row wins | PASSED |
| 33 | Approval against an old plan revision | Refused with the current revision | Applied to a changed plan | PASSED |
| 34 | Manager rejects a planner's large change | Goes to the manager; rejected; draft unchanged | Applied before the manager decides | PASSED |
| 35 | Reviewed without change | Recorded with name, time and reason; shown in the next workbook | A silent skip; a changed plan | PASSED |
| 36 | Further information required | Stays open work, can be finished later | Counted as reviewed | PASSED |
| 37 | Publishing with unreviewed exceptions | Refused until the person confirms the open work; counts kept with the plan | Silent publication | PASSED |
| 38 | Publishing with an open manager decision | Always refused, also with the acknowledgement | Override by confirmation | PASSED |
| 39 | Interrupted import | Nothing recorded; the same file works afterwards | Half an import | PASSED |
| 40 | Interrupted publication | Still a draft; publishing again works | A half-published plan | PASSED |
| 41 | Undo after publication | Reopen first; the published copy, the decision and the review history stay | Edit the published plan | PASSED |
| 42 | Scenario workbook submitted to the plan | Refused | Synthetic numbers in the plan | PASSED |
| 43 | Replay after the verifier was upgraded | Old outcome reproduced under old rules, current one shown separately | The old outcome reported as current | **BLOCKED** (needs the Phase 3 merge: full replay with versioned rules) |
| 44 | Missing UI export fields | Refused by the validator | Delivered to the UI | PASSED |
| 45 | Invalid schema or checksum | Refused by the validator | Shown as current data | PASSED |
| 46 | Two options with equal forecast numbers | Not presented as a response or a gain | A recommendation because the options look different | PASSED |
| 47 | Contradictory planner-facing advice | No contradiction; a planted one stops the cycle | 'Normal variation' next to a one-way miss | PASSED |
| 48 | The same decision submitted again | 'Already recorded'; a closed exception is not reviewed twice | A second decision | PASSED |
| 49 | Missing reviewer | Refused | An anonymous review | PASSED |
| 50 | No price | Dollars empty, always on the list, any change needs a person | $0; automatic change | PASSED |

## 5. Are the alerts useful?
**Exploratory** (registered as such in plan v2.8 before running; eight past origins). Nothing was changed after seeing this.

| Alert | Flagged now | Only this alert | What the next four weeks showed |
|---|---|---|---|
| One-way miss | 1,978 | 865 | Same direction again in 49.5% of cases: a coin flip. Random signs would flag 39.9% of items; the alert flags 40.9% |
| Large recent error | 1,019 | 265 | Next WAPE 48.7%, against 24.8% without the alert: useful |
| Estimated stockout | 2,495 | 1,202 | Not testable: M5 has no stock records |
| Season pace | 0 | 0 | Too early in the season; at seven other origins it flags 1,273 to 2,280 items |
| **Any** | **3,819 of 4,836** | | Next WAPE 29.1%, against 20.4% |

3,258 of the 3,819 have a four-week value under $500. Exceptions are now labeled: 1 statistical signal only, 2 material without a known cause, 3 material with a
specific check, 4 change waiting for approval. **Deferred:** recalibrating the one-way and stockout alerts needs a registered test on new weeks.

## 6. Is the ranking useful?
Share of the flagged items' later miss that falls in the list, mean of eight origins (exploratory):

| Order | Top 10 | Top 20 | Top 50 |
|---|---|---|---|
| Dollar uncertainty (used) | 3.8% | 6.0% | 10.5% |
| Past absolute miss | 3.6% | 5.3% | 9.3% |
| Sales value | 3.3% | 5.2% | 9.0% |
| Relative miss, material items | 1.4% | 2.4% | 5.4% |
| Random | 0.3% | 0.5% | 1.3% |

The order in use is slightly ahead of two simple ones and far ahead of random. That is no proof that it is the best, and it says nothing about time. The list holds 35 products in 50 rows
(CA 24, TX 16, WI 10). Each row now prints why it has its place.

## 7. Adjustments
- **Why the plan has no proposal:** only a suspected data error on the list creates a number (ADR-009). None of the 50 is one. Investigations never create proposals.
- "Forecast change" tells apart: none allowed for this cause, not enough evidence, waiting, approved, applied automatically, held, rejected, no change decided by a person.
- Manual changes: checked for product, region, week, number, duplicates, revision, role and reason; percent and dollars are recalculated. Limits were not changed.

## 8. Journeys
Scripted test input on copies of the current cycles. Results: `phase4_remediation/journey_A.json` to `journey_E.json`.

| Journey | Result |
|---|---|
| A Review without change, then publish | 3 of 50 reviewed; first attempt refused ("47 of 50 exceptions not reviewed"); published after acknowledgement; counts in the audit record |
| B Manual change +40%, manager, publish, undo | 254.41 to 356.17 units; total 777,448.63 equal in database, export, state file and Power BI; undo refused until reopened; draft back to 254.41, published copy kept |
| C Investigation without a conclusion | Information request recorded, shown as open work and in the summary |
| D Track B (SYNTHETIC) | Manager approved one and rejected one; draft follows both; publication refused |
| E Recorded AI answer | Rejected (invented evidence id, unqualified "lost sales"); rule result shown; no benchmark row in the plan |

**Not tested:** native Excel, Windows, a real planner.

## 9. Money
28 of 28 independent checks pass (own SQL, `phase4_remediation/verify_cycle.json`). All dollars are units x highest retail price of the last 8 weeks: a **retail sell-out value
proxy**, not revenue at the manufacturer's price.

| Figure, Track A, cycle 2016-02 | Value |
|---|---|
| Statistical = draft plan, 8 weeks | 777,346.87 units; $3,142,853 |
| Exposure of the 50, weeks 1-4 | up $74,809; down $83,987 |
| Exposure of all items | up $751,933; down $755,048 (not a portfolio range) |
| Quarter against the budget **proxy** | net -$483,853; absolute $1,710,994 |
| Items without a price | 0 |

Coverage averages 79.7% (target 80%), but the ends differ: 13 of the 50 listed items sold above their range in more than 20% of weeks, 2 below. The benchmark has no dollars. Track B is synthetic.

## 10. Phase 3 dependency
Details, contract and merge order: [`phase4_remediation/phase3_interface.md`](phase4_remediation/phase3_interface.md).
- Phase 3 has already registered and built a two-region M5 rule on its branch. Phase 4 did not change those files.
- **Trial merge** with that branch at `a9aac1c`, in a scratch folder: no text conflict. The two scenarios blocked here (9 and 43) ran and passed there, with 20 related tests. It is not a merge test of the full suite.
- That branch is still moving (its fix4 pilot failed, a fix5 is registered). Repeat the check on the version that is accepted.

## 11. UI dependency
Export: `runs/ui_export/current/`, contract **1.1** ([`MFA_UI_Data_Contract.md`](MFA_UI_Data_Contract.md), with migration steps). The current UI adapter reads both 1.1 and 1.0 without an
error, but ignores the new fields. So **the UI does not yet show** review status, both AI checks or rule limits. No UI file was changed.

## 12. Tests and outputs
| Check | Result |
|---|---|
| Full suite, 659 tests | **657 pass, 2 blocked** (scenarios 9 and 43, waiting for Phase 3). One test first failed on an expected message text; the refusal itself worked, the test text was corrected and it was rerun |
| Coverage | 90% overall; 96% governance controls and metrics; 94% planning outputs |
| Ruff, format, strict mypy, recorded AI regression, audit chains | clean |
| Independent reconciliation | 28 of 28 |

Log: `phase4_remediation/test_run.txt`. The CI service did not run, because nothing was pushed.

| Output | Run |
|---|---|
| Track A, week 259 then 263 (current) | `cycle-20261222T015248945474Z-af1d74`, `cycle-20261222T015322934306Z-c3bbb5` |
| Track B, week 256, SYNTHETIC | `cycle-trackB-SYNTHETIC-20261222T015248945509Z-faa0d7` |
| Previous cycles (kept) | `runs/snapshots/phase4-remediation-2dc1a95/` |

Built in release mode on a clean tree at `c315a18`; the benchmark workbook and UI export were rebuilt at `9965304`.
Contradiction check over all planner-facing files: 7,697 flagged exceptions and 451,884 texts, no contradiction and no forbidden claim found by the rules
(`phase4_remediation/planner_output_check.json`). It finds only what its rules describe.

## 13. Decisions for people, and what blocks submission
| Decision | Owner |
|---|---|
| Approval limits, and whether the $25 floor may override 5% | Business owner |
| Must every listed exception be reviewed before publishing? | Business owner |
| A deadline for reviews and decisions | Business owner |
| Who checks the 51 suspected data errors | Data owner |
| Which Phase 3 version to merge; Gate 4 | Reviewer |
| Registered recalibration of the one-way and stockout alerts | Reviewer |
| Gate 5 | Reviewer |

**Before submission:** (1) decide Gate 4 and the merge, or present the benchmark AI part as it is; (2) move the UI to contract 1.1 or say that it lacks reviews; (3) open the
workbook in real Excel once; (4) a person rehearses the demo script.

**Integration:** merge Phase 3, then this branch, then the UI. Run `mfa recover` once on an older planning database. Rebuild the cycles, the benchmark workbook and the export.

## 14. Proposed Gate 5 disposition
**Conditional: PASS for the backend workflow, FIX for the integrated product.** The rules, reviews, approvals, publication and recovery are tested and reconcile. Open: the merge
with the accepted Phase 3 rules, UI contract 1.1, a check in native Excel and use by a planner. This is a proposal; the reviewer decides.
