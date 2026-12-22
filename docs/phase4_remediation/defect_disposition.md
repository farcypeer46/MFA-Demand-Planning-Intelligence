# Phase 4 defect disposition (P4-01 to P4-38, FA-01 to FA-14)

Severity is the auditor's; none was changed. "Reproduced" = still present at the starting revision 352af56 when checked against the code.
Code paths are under `mfa/planning_outputs/` unless given. Tests are under `tests/planning/`: **IMP** = `test_import_scenarios.py`, **GOV** =
`test_governance_and_recovery.py`, **OUT** = `test_outputs.py`, **EVI** = `test_release_evidence.py`, **INV** = `test_investigation_integration.py`.
Dispositions: **FIXED** (corrected and tested), **MITIGATED** (risk reduced, a stated part remains), **ACCEPTED LIMIT** (reviewer decision).

## Critical
| ID | Reproduced | Root cause | Correction | Files | Regression test | Evidence | Remaining limitation | Disposition |
|---|---|---|---|---|---|---|---|---|
| P4-01 stale artifacts | Yes | The cycle read whatever lay in `reports/` | Only one completed, clean release run qualifies; method, plan, settings, code, data hashes, shape and metrics are compared first. Stale outputs moved to `reports/historical_v1/` | evidence_run.py, cycle.py | EVI: 7 incompatible manifests, changed settings, changed code, missing model / origin / values | Section Q; recomputed WAPE equals the released table to 1e-9 | HISTORICAL v1 reports stay in `reports/`, listed in the vintage index | FIXED |
| P4-02 partial cycle | Yes | Files and tables were written step by step; a missing model failed late | Checks before any write; one transaction; files rendered to a `.partial` folder and renamed; pointer written last | cycle.py, render.py, planning_store.py | GOV: failure injected in evidence, exceptions, DB write, audit, workbook, summary PDF, finance, Power BI, integrity check, commit and pointer | Database, audit chain, pointer and workbook bytes identical after each failure; the retry succeeds | Power loss was not tested physically; it relies on DuckDB transactions and atomic rename | FIXED |
| P4-03 duplicate decisions | Yes | Rows were applied one by one, the last one won | Whole workbook validated before anything is recorded; repeated ids and row-versus-group conflicts refused with sheet and row | approvals.py | IMP 07 (identical and contradictory, copy above and below), IMP 16 | All 4 duplicate variants refused, 0 decisions recorded | none known | FIXED |

## High
| ID | Reproduced | Root cause | Correction | Files | Regression test | Evidence | Remaining limitation | Disposition |
|---|---|---|---|---|---|---|---|---|
| P4-04 import not transactional | Yes | Audit file, two tables and an export committed separately | Audit chain moved into the planning database; one transaction | planning_store.py, plan_state.py, approvals.py | GOV: 7 stages + commit; IMP 15 | as P4-02 | The JSONL mirror can lag; `recover` rewrites it | FIXED |
| P4-05 money-at-stake labels | Yes | Labels predated the metric definition | Upside / downside exposure, retail sell-out value proxy, explanation beside the figures | finance.py, workbook.py, sop_onepager.py | OUT: forbidden phrases, hand-computed exposure | Section J | HISTORICAL files keep their old words | FIXED |
| P4-06 no published state | Yes | One consensus table | S1 to S4 stored separately; release, reopen, rollback events; published plan frozen | plan_state.py, commands.py | GOV: automatic change touches draft only; release, reopen, second version | Section G | none known | FIXED |
| P4-07 unauthenticated approver | Yes | Free text, fallback name | Name and required role per decision, generic names refused, basis "self-declared, not authenticated" and OS account stored | plan_state.py, approvals.py | IMP: names and roles; GOV: wrong role refused at the database layer | Reviewer decision 11 | **A person can type another name.** Needs a login in a real deployment | ACCEPTED LIMIT |
| P4-08 fragmented promotions, dead group rule | Yes | One proposal per week, no shared key | Approval groups by business event; one decision for a group; the > 20 items rule counts the group | plan_state.py, workbook.py | GOV: group escalates; IMP: group decision writes one record per cell | Track B: 56 proposals in 28 groups | Weeks of one event can still need two levels (locked weeks go to the manager) | FIXED |
| P4-09 trivial escalations | Yes | No floor on conflicts | $25 floor, planner review below it, high-risk rules first | `config/policy.yaml`, `governance_controls/policy.py` | `test_policy_audit.py` ($24.99 / $25), red team | Section Q | 10 manager items ($16 to $67) remain in the Track B cycle, all in the locked two weeks (4 of them also conflicts); the threshold is an assumption | FIXED |
| P4-10 Power BI sevenfold sums | Yes | Seven stacked views in one sheet | Star schema, additive components, ratio only in the measure | powerbi.py | OUT: totals against the raw forecasts, one row per key, documentation matches the tables | Section K | No Power BI report was built | FIXED (dataset) |
| P4-11 no protection | Yes | Never implemented | Every sheet locked except input cells; lists, number rules, formula-safe text; import compares every cell | workbook.py, approvals.py | OUT: structure; IMP 06, 12, 12b, 13, 14 | Section F | Excel protection can be removed; the import check is the control | FIXED |
| P4-12 terminal needed | Yes | CLI only | Planner menu and double-click launchers | `mfa/planner_menu.py`, `launchers/` | GOV: menu end to end | Section E | First set-up still needs an analyst; the Windows launcher was not run | MITIGATED |

## Medium
| ID | Reproduced | Root cause | Correction | Files | Regression test | Evidence | Remaining limitation | Disposition |
|---|---|---|---|---|---|---|---|---|
| P4-13 missing input shown as zero | Yes | Default 0.0 | Missing prints "not available" | sop_onepager.py, finance.py | OUT: missing values, one-page limit | the new summary shows real values or "not available" | none known | FIXED |
| P4-14 no table contracts | Yes | Never written | pandera contracts plus database keys and checks | `mfa/data_contracts/planning.py`, planning_store.py | INV: FRN row refused; GOV: direct edits detected | Handbook section 3 | none known | FIXED |
| P4-15 loose inputs | Yes | as P4-01 | as P4-01 | evidence_run.py | EVI | as P4-01 | none known | FIXED |
| P4-16 no segments on exceptions | Yes | Not joined | ABC, XYZ, pattern, new-item flag stored and exported | cycle.py | contract of `exceptions` | Exception table | none known | FIXED |
| P4-17 no identity, silent cut | Yes | Rank used as id | Stable incident id; new, continuing, reopened, resolved; deferred count shown | cycle.py | GOV: identity over 5 cycles, order-independent | Track A second cycle: 11 new, 39 continuing | 8-week gap is an assumption (A54) | FIXED |
| P4-18 decision far from product | Yes | Column order | Decision is column 10, product identifiers frozen | workbook.py | OUT: structure | Rendered sheets reviewed | Text columns still need scrolling | FIXED |
| P4-19 exposure not floored, wrong plan | Yes | Difference to the model forecast | max(..., 0) against the draft, refreshed after each decision | finance.py, cycle.py | OUT: by hand; exposure follows the draft | Section J | none known | FIXED |
| P4-20 net budget gap only | Yes | Single sum | Signed, over, under, absolute; missing budget or price counted | finance.py | OUT: by hand | Section J | The budget is a proxy | FIXED |
| P4-21 two undisclosed price bases | Yes | Never stated | One basis (highest retail price of the last 8 weeks), printed in every output; simulated cost shown only with its label | finance.py | verify_cycle.py, own SQL | Section J | Not a manufacturer price | FIXED |
| P4-22 "planner effort" | Yes | Old label | Removed; counts say what they count | plan_views.py, sop_onepager.py | OUT: forbidden phrases | `test_outputs.py` | none known | FIXED |
| P4-23 cap depends on row order | Yes | Loop order | Smallest dollar value first, then id | `governance_controls/policy.py` | GOV: both orders give the same result | n/a | The cap value is an assumption | FIXED |
| P4-24 agent adds no proposal | Yes | Most causes map to "no change" by rule | Agent opinion removed from the planner view; investigations are advice; only the rule table proposes | cycle.py, investigations.py | INV | Track A first cycle: 8 rule proposals | AI adds no forecast change; no such claim is made | FIXED |
| P4-25 Track B unlabeled | Yes | One mixed cycle | Separate database, files, banner and refusal to publish | all output modules | OUT: labels; IMP 04b; GOV: wrong-track database | Section M | none known | FIXED |
| P4-26 CI gates missing | Yes | Never added | Coverage floors and eval regression in CI | `.github/workflows/ci.yml`, Makefile | the gates themselves, run locally | Section P | The CI service itself was not run (no push) | FIXED (local) |
| P4-27 reason not required | Yes | Not checked | Reject and Edit need a code; exceptional approvals need text | approvals.py | IMP 09 | Section H | Text quality is not judged | FIXED |
| P4-28 thin decision record | Yes | Few fields | 29 fields incl. run, level, policy, forecast and input version; Decision History sheet | planning_store.py, plan_views.py | IMP 01 | Handbook section 3 | none known | FIXED |
| P4-29 no recovery procedure | Yes | Not written | `check-state`, `recover`, recovery table | state_check.py, Handbook section 11 | GOV: interrupted commit, deleted files, damaged file | Section N | Backups are a manual step | FIXED |

## Low and opportunity
| ID | Severity | Reproduced | Root cause | Correction | Files | Regression test | Evidence | Remaining limitation | Disposition |
|---|---|---|---|---|---|---|---|---|---|
| P4-30 held = tier 0 | LOW | Yes | "Held" was stored as an approval level | Held has its own route and no level | `governance_controls/policy.py`, plan_state.py | GOV: routes | Track B: 13 held, level empty | none known | FIXED |
| P4-31 deleted row skipped | LOW | Yes | Import read only the rows it found | Deleted rows are refused, open items counted | approvals.py | IMP 14 | Section H | none known | FIXED |
| P4-32 log re-read on append | LOW | Yes | Every append verified the whole file | The next record reads only the last one | planning_store.py, `governance_controls/audit.py` | audit tests | Full check still reads all (intended) | none known | FIXED |
| P4-33 `powerbi/` missing | LOW | Yes | The document promised a folder that was never made | The handbook no longer points to it | Handbook section 12 | none (documentation) | Handbook section 12 | No Power BI report was built | FIXED (documentation) |
| P4-34 old Gate 5 PASS | LOW | Yes | Verdict given before design baseline v2 | Dated qualification, verdict text kept | Handbook section 14 | none (documentation) | Handbook section 14 | The reviewer decides Gate 5 | FIXED (documentation) |
| P4-35 `verify-demo` not in README | OPPORTUNITY | Yes | Never linked | Added | README.md | none (documentation) | "How results are checked" | none known | FIXED (documentation) |
| P4-36 learning loop hidden | OPPORTUNITY | Yes | Computed, never displayed | Result of earlier decisions shown when real decisions exist | plan_views.py, workbook.py | OUT: workbook content | Decision History sheet | No human decision exists yet, so nothing to show | FIXED |
| P4-37 aging, deadline, owner | OPPORTUNITY | Yes | No field for age or owner | Weeks open, owner and review status shown; `next_review_date` stays empty in the UI export | plan_views.py, workbook.py, ui_export.py | GOV: identity over cycles | Exception Inbox | **No decision deadline**: a business rule nobody has set | MITIGATED |
| P4-38 earlier planner changes | OPPORTUNITY | Yes | Earlier decisions were not joined | Number of earlier human changes per exception; review history | plan_views.py, reviews.py | GOV: identity over cycles; `test_business_scenarios.py` 35, 41 | Exception Inbox | Old edits are not carried forward, on purpose | FIXED |

## Final acceptance findings (2026-12-21)
Found after the 38 above. Root causes, corrections and tests: [`../MFA_Phase4_Final_Business_Acceptance.md`](../MFA_Phase4_Final_Business_Acceptance.md), section 3.

# Phase 5 findings handled here (backend and documents only)
| ID | Severity | Action | Where | Remaining |
|---|---|---|---|---|
| P5-01 stale management summary | CRITICAL | Withdrawn to `reports/historical_v1/`; new summary generated from the verified run | sop_onepager.py | none |
| P5-02 stale traceability matrix | HIGH | Evidence and status updated for 18 requirements | Handbook 15.1 | F17, F21, F22 stay open |
| P5-03 no vintage index | HIGH | Index added | Handbook 15.1 | none |
| P5-04 model card | HIGH | Current table; ETS margin 0.30 points without a significance claim | Handbook 7 | none |
| P5-05 old Gate 6 PASS | HIGH | Dated qualification | Handbook 14 | Reviewer decides |
| P5-06 no acceptance definition | MEDIUM | **Proposed** requirements, not registered | Handbook 14 | Reviewer decision |
| P5-07 champion costs 0.32 points | MEDIUM | Stated with the bias reason | Model card, README, summary | none |
| P5-08 no unseen evidence | MEDIUM | Stated in every performance output | Model card, summary, UI warnings | Permanent for M5 |
| P5-09 productivity claims | MEDIUM | Removed; no experiment exists | README, Handbook | Needs people |
| P5-10 retention, access, backup | LOW | Statement added | Handbook 4 | Manual backup |
| P5-11 shrunk findings | OPPORTUNITY | Recorded | Handbook 15.1 | none |
