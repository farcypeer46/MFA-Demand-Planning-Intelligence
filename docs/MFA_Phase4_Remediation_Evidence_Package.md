# Phase 4 remediation evidence package

2026-12-21. Backend, governance, workbook, reporting and exports. Figures come from generated files:
`docs/phase4_remediation/verify_cycle.json`, `workflow_on_copy.json`, `test_run.txt` and the run manifests. All results are on
**development data**; no live AI call, no frozen data and no human evaluation case was used.

> **Superseded in part (2026-12-21).** The final acceptance audit found further defects after this package was written. Current state, tests and
> outputs: [`MFA_Phase4_Final_Business_Acceptance.md`](MFA_Phase4_Final_Business_Acceptance.md). The sections below are kept as written, with dated corrections in L. The cycles named here are
> kept in `runs/snapshots/phase4-remediation-2dc1a95/`. The JSON files in `phase4_remediation/` now describe the newer cycles.

## A. Executive summary
- The workflow now runs end to end: verified forecast, draft plan, exceptions, investigations, planner decisions in Excel, named
  publication, reopening and undo.
- **All 3 critical findings are fixed and tested.** Of the 9 high findings, 7 are fixed, 1 is mitigated (P4-12: the planner menu replaces
  the terminal, but set-up needs an analyst) and 1 is a limit the reviewer accepted (P4-07: names are self-declared).
- 570 automated tests pass. 28 of 28 independent reconciliation checks pass.
- **What is not shown:** no planner has used it, no approval on record is a real one, no time saving or business benefit was measured, and
  no revised forecast was tested on unseen weeks.

## B. Starting revision
Branch `phase0-remediation`, start `352af56`. The cycles below ran in release mode (clean tree) at `4f857e8`. Two untracked paths were
present, left untouched and listed in the manifests: `.claude/` and `docs/phase3_remediation/MFA_Blinded_AI_Review.xlsx` (a review workbook that
appeared during this work; not opened).

## C. Complete P4 defect disposition
[`docs/phase4_remediation/defect_disposition.md`](phase4_remediation/defect_disposition.md): all 38 findings with severity, cause, correction, files, test, evidence, limit and disposition.

| Severity | Fixed | Mitigated | Accepted limit |
|---|---|---|---|
| Critical (3) | 3 | 0 | 0 |
| High (9) | 7 | P4-12 | P4-07 |
| Medium (17) | 17 | 0 | 0 |
| Low and opportunity (9) | 8 | P4-37 (no decision deadline) | 0 |

## D. Applicable P5 corrections
Same file, second table: P5-01 to P5-11. Old management summary withdrawn, model card, traceability and vintage index updated, dated notes on
the old Gate 5 and Gate 6 verdicts, proposed (not registered) Gate 6 requirements.

## E. Revised planner workflow
Open the menu (`launchers/`), read *Start Here*, review exceptions, fill the yellow cells, save, submit, publish. Guide: Handbook section 10.
The documented steps were run on a **copy** of the real cycles with scripted input (test names, not planner use):

| Track | Time | Result |
|---|---|---|
| A | 35.9 s | Recorded: 0 approved, 0 edited, 0 rejected, 1 new. |
| A | 0.4 s | This exact workbook was already recorded on 2026-12-22 00:15 UTC (0 decision(s), 1 new adjustment(s)). Nothing was changed. |
| A | 5.5 s | Published as PLAN-2016-02-96da39-v1. |
| A | 5.0 s | Reopened. PLAN-2016-02-96da39-v1 stays stored as it was released. |
| B | 25.7 s | Recorded: 1 approved, 1 edited, 1 rejected, 0 new. |
| B | 0.0 s | this is the Track B scenario built on SYNTHETIC advance information; it can never be published |

## F. Excel design and usability
12 visible sheets, one purpose each; status, cycle and track on every sheet; product identifiers frozen; decision in column 10; filters;
dropdowns; only input cells unlocked. Structure, validation, protection and formula safety are tested (`test_outputs.py`).
**Visual check:** rendered with macOS Quick Look and reviewed as images. That is not native Excel: conditional formats, dropdown behavior
and the live *Check* column were **not** seen in Excel or on Windows. Review found and fixed a clipped column and a false statement on the Track B
investigations sheet.

## G. Approval governance
Statistical forecast, draft, human-approved values and published plan are stored apart. Automatic changes touch the draft only. Publishing needs a
named person in the right role and every manager item decided. A published plan is never edited; reopening starts a new version. Track B can
never be published. Each decision stores 29 fields, including run, level, versions, actor, reason and time, in a hash-chained log.

## H. Workbook import scenarios
Executed on isolated databases. In every refusal the database, audit chain, pointer and workbook were compared before and after: unchanged.

| # | Scenario | Result | Test |
|---|---|---|---|
| 1 | Valid import | 4 decisions recorded, one new revision | `test_01…` |
| 2 | Duplicate import | reported as already recorded; nothing changes | `test_02…` |
| 3 | Stale workbook | refused: out of date | `test_03…` |
| 4 | Incorrect cycle (and wrong track) | refused | `test_04…` |
| 5 | Missing required column | refused, column named | `test_05…` |
| 6 | Modified product identifier | refused, row named | `test_06…` |
| 7 | Duplicate decision | refused in 4 variants: identical, contradictory, copy above, copy below | `test_07…` |
| 8 | Invalid decision | refused | `test_08…` |
| 9 | Missing mandatory reason | refused; also missing justification | `test_09…` |
| 10 | Invalid override | text, empty, boolean and value-without-Edit refused; a large edit needs the manager | `test_10…` |
| 11 | Negative forecast | refused | `test_11…` |
| 12 | Modified protected value | refused on every sheet | `test_12…` |
| 13 | Unexpected formula | refused in input and protected cells | `test_13…` |
| 14 | Deleted proposal | refused, change named | `test_14…` |
| 15 | Partially invalid workbook | nothing recorded | `test_15…` |
| 16 | Conflicting planner and manager decisions | refused; a decided change stays closed | `test_16…` |
| 17 | Re-import after publication | refused until the plan is reopened | `test_17…` |
| 18 | Forecast changed after approval | state refused; release blocked | `test_18…` |

Also tested: missing or generic names, wrong role, group decisions, new adjustments, two imports at the same time (one recorded, one told it is out
of date) and another program holding the database.

## I. Forecast adjustment reconciliation
| Track | Statistical units | Applied changes | Net units | Draft units |
|---|---|---|---|---|
| A | 777,346.87 | 0 | 0.00 | 777,346.87 |
| B (SYNTHETIC scenario) | 708,938.27 | 16 | -19.21 | 708,919.06 |

*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*

| Week | P10 | Draft | P90 | Price | Upside $ | Downside $ |
|---|---|---|---|---|---|---|
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | | | |

| Product / region | Upside, recomputed | Stored | Downside, recomputed | Stored |
|---|---|---|---|---|
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | | |

Track A totals, weeks 1-4: review list upside $74,809, downside $83,987; whole plan $751,933 and $755,048. Equal in
the database, workbook, summary, Power BI file and UI export. These sums rank uncertainty; they are not a range for the portfolio, a loss or a saving.
Quarter against the budget **proxy**: net -$483,853, over $613,571, under -$1,097,423, absolute $1,710,994. Cells without price or budget: 0 / 0.
The first check run also caught a wrong sentence in the new documents ("last price" instead of "highest of 8 weeks"); the calculation was right and the text was corrected.

## K. Power BI aggregation verification
| Model | WAPE from the dataset | Released WAPE | Bias | Average of slice WAPEs (wrong way) |
|---|---|---|---|---|
| Champion | 28.3593% | 28.3593% | -0.066% | 36.54% |
| ETS | 28.6606% | 28.6606% | 0.025% | 38.18% |
| LightGBM alone | 28.0355% | 28.0355% | -5.175% | 35.60% |
| Planner proxy I0 | 47.7298% | 47.7298% | -3.353% | 55.98% |
| Seasonal naive | 47.4582% | 47.4582% | -14.262% | 54.42% |

Observed sales are counted once: 8,970,815 units, equal to the database. (Summing the actuals inside `fact_accuracy` would give 107,692,735, so its
measures work only with one model selected.) Delivered: dataset, dictionary, relationships, DAX. **No dashboard was built and the DAX was not run in Power BI.**

## L. Investigation integration
- M5: rule-based investigator (arm B) on 32 of 50 surfaced exceptions; the others had no single recent week that deviated enough. All 32 end in "insufficient
  evidence", because M5 has only three regions to compare. No AI investigation of M5 exists.
- FRN benchmark: 5 development cases x 3 investigators = 15 records. Recorded Claude answers were replayed and re-verified offline: 9 accepted, 1 rejected and
  replaced by the rule-based result. No repaired output is among these five; the label is implemented and tested.
- Arm C 59/60 and arm D 46/60 are **technical verification acceptance**, not decision accuracy. Human comparison is pending.
- **Correction (2026-12-21).** These counts and the "9 accepted" above hold for verifier 1.0 only. The corrected verifier 2.2 (Phase 3 branch) accepts 2 of the 10 pilot
  answers and 25 of the 120 registered ones. And the M5 result has a different reason than stated: the rule asks for three other regions and M5 has two, so the
  rule can never be met. "Insufficient evidence" there says nothing about the products.

## M. Dataset and track isolation
The planning database refuses any row that is not M5. FRN has its own workbook and empty dollar fields. Track B has its own database, file names and
banner. Tested at the database, workbook, import, summary, Power BI and UI boundaries.

## N. Operational recovery
Failures were injected into evidence loading, exceptions, database write, audit, workbook, summary, finance, Power BI, integrity check, commit and pointer.
The previous plan stayed current each time and the same action then succeeded. `check-state` names the problem; `recover` rebuilds files. Procedures: Handbook section 11.

## O. UI export contract and validation
Contract 1.0: [`docs/MFA_UI_Data_Contract.md`](MFA_UI_Data_Contract.md). Rows: `overview.json` 1, `exceptions.csv` 55, `forecast_history.csv` 2786, `decisions.csv` 0, `investigation_history.csv` 36, `investigations.json` 47.
Validation covers schema, hashes, ids, datasets, track, dates, dollar isolation, local paths and evaluation cases; a refused export leaves the previous one in place.
`decisions.csv` has only a header because the current Track A cycle has no proposals. The UI itself was not built or tested here.

## P. Automated testing and coverage
```
Full suite at 4f857e812e6ea977e099d953397cae88dd5a7f2e, 7 parallel parts, 2026-12-22T00:18:35Z
u1: 146 passed, 1 warning in 82.12s (0:01:22)
u2: 142 passed in 59.47s
gov: 138 passed, 58 warnings in 48.75s
pipe: 18 passed, 6 warnings in 66.07s (0:01:06)
import: 49 passed, 3 warnings in 100.70s (0:01:40)
recov: 48 passed, 3 warnings in 94.18s (0:01:34)
out: 29 passed, 3 warnings in 129.52s (0:02:09)
Success: no issues found in 128 source files
All checks passed!
191 files already formatted
Combined 7 files
coverage overall: 90%
coverage governance controls + metrics: 96%
coverage planning_outputs without legacy: 94%
1 passed, 19 deselected in 0.52s
2026-12-21 19:18:39 [info     ] audit_verify                   message='chain intact' ok=True path=tests/fixtures/audit_ok.jsonl
```
CI now enforces the coverage floors (75% / 90%) and the eval regression. The CI service has not run, because nothing was pushed.

## Q. Dev cycle results
Forecast evidence: `phase2-dev-20261221T094157629101Z-91c571` (REVISED-DEV). Release mode, clean tree.

| | Track A, week 263 (current plan) | Track B, week 256 (SYNTHETIC scenario) |
|---|---|---|
| Forecast cells | 38,688 | 38,688 |
| Flagged exceptions (eligible) | 3,819 | 3,878 |
| Surfaced for review | 50 | 50 |
| Deferred (stored, counted) | 3,769 | 3,828 |
| Investigated | 32 | 0 |
| Related-exception groups | 16 | 21 |
| Proposed changes | 0 | 56 |
| Approval groups | 0 | 28 |
| Automatic, draft only | 0 | 16 |
| Held | 0 | 13 |
| Waiting for the planner | 0 | 17 |
| Waiting for the manager | 0 | 10 |
| Human decisions | 0 | 0 |

An earlier Track A cycle (week 259, `cycle-20261222T001405654566Z-0bd698`) ran first, so the current one shows real continuity: 11 new and 39 continuing exceptions. It had 8
proposals (5 automatic, 1 planner, 2 manager).
Forecast performance: WAPE 28.36%, bias -0.07%, P10-P90 coverage 79.7%; seasonal naive 47.46%, ETS 28.66%.

## R. Generated artifact locations
Not committed (generated; `runs/` is ignored).

| Artifact | Path |
|---|---|
| Planner workbook, Track A | `runs/cycle-20261222T001424798786Z-96da39/rev_000/MFA_DemandReview_PlannerWorkbook_2016-02.xlsx` |
| Planner workbook, Track B (SYNTHETIC; shows approvals) | `runs/cycle-trackB-SYNTHETIC-20261222T001405654558Z-500780/rev_000/MFA_DemandReview_PlannerWorkbook_2015-12_TrackB_SYNTHETIC.xlsx` |
| Investigation workbook (FRN) | `runs/investigation_benchmark/MFA_Investigation_Benchmark_FRN.xlsx` |
| Management summary | `runs/cycle-20261222T001424798786Z-96da39/rev_000/MFA_SOP_ExecutiveSummary_2016-02.pdf` (and `.md`) |
| Planning export | `runs/cycle-20261222T001424798786Z-96da39/rev_000/MFA_IBP_ConsensusDemandExport_2016-02.csv` |
| Power BI-ready dataset | `runs/cycle-20261222T001424798786Z-96da39/rev_000/MFA_PowerBI_ReportDataset_2016-02.xlsx` |
| UI export | `runs/ui_export/current/` |
| Manifest | `runs/cycle-20261222T001424798786Z-96da39/manifest.json` |

A first pass of the cycles (revision 65545a7) was set aside in `runs/snapshots/phase4-first-pass-20261221/` after the Track B wording error; it held no decisions.

## S. Business limitations
- Development data only; weeks 265-277 are spent, so there is no unseen result for the revised method.
- The current Track A cycle has **no proposed change**. Approvals are shown by the Track B scenario or by a planner's own adjustment.
- The champion's WAPE is 0.32 points worse than plain LightGBM; it was kept for its much smaller bias. Its gain over ETS is 0.30 points.
- **Range for the largest sellers is lopsided.** For cells with a forecast of 150 units or more, development sales fell below P10 in 18% of cases and above P90
  in 7% (10% each intended). Read upside and downside of the top items with care. Changing the model needs the registered challenger process.
- Dollar values are retail proxies. The budget is computed. Inventory results are SIMULATED.
- Some investigation wording (scenario options) is still technical for a planner.
- An import takes about 25 to 35 seconds because every file is checked and rebuilt (measured while other jobs were running).

## T. Outstanding human verification
1. A planner completes the workflow in native Excel, on Mac and Windows, including the launchers.
2. The blinded comparison of investigators is rated.
3. The reviewer confirms the policy values ($25, $500, $5,000, 25%, > 20 items) and sets a decision deadline.
4. Someone builds the Power BI report and compares three totals with section K.
5. The UI session reads the export and confirms the contract.
6. The project owner rotates the API keys noted in Handbook NFR-5.

## U. Proposed Gate 5 status
**Proposed: ready for the independent reviewer's Gate 5 decision, with conditions T1 and T2 open.** This is not a PASS. No Gate 6 verdict is given.
