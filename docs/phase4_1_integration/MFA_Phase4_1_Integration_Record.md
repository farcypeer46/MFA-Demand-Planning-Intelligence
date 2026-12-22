# Integration 4.1: Phase 3 merged into a backend candidate

- **Date:** 2026-12-21. **Branch:** `integration-4.1` (local only, worktree `<worktree>/integration-4.1`), based on `phase0-remediation` at
  `0176c83`. **Status:** candidate for review. Not merged into the main line, not promoted, not pushed. Gate 4 stays FIX; Gate 5 is not decided.
- **Scope:** backend only. The UI worktree (`phase4-ui`) and `docs/phase3_fix6/integration/phase4_ui.patch` are not touched. No live AI call,
  no new dependency, no threshold change, no fix7, no UI contract 1.2.

## 1. Starting points (rollback references)

| Ref | Commit | Role |
|---|---|---|
| `phase0-remediation` | `0176c83d21d526cdafac18f133b76b1070bee336` | Main line with Phase 4 (unchanged by this work) |
| `phase3-fix2` | `a059f46cf3a9fca1a3eedf2e14afc100216d3c74` | Phase 3 branch; code frozen at `1243065` (no `mfa/`, `config/` or `tests/` change after it) |
| `phase4-ui` | `9394805bbee37945af8da8c3a5878dba97ce300d` | UI worktree (read only here) |

Rollback: delete the branch and worktree (`git worktree remove <worktree>/integration-4.1`, `git branch -D integration-4.1`). Nothing else
refers to them.

## 2. Commits on the candidate

| Commit | What |
|---|---|
| `3a346b9` | `git merge --no-ff a059f46` (no text conflict, no cherry-pick). Brings rulesets fix1 to fix6, verifiers 1.0 to 2.4, prompts v1 to v7, all recordings, evidence and the Phase 3 cost ledger |
| `a8a3b41` | Backend compatibility (section 4) |
| `484b774` | Regression expectations (section 5) |
| `d562ad7` | Documentation and numbering reconciliation, replay reproduction |
| `8257ffa` | Format of the scenario 43 guard (ruff) |
| next | Candidate cycle, export and case evidence; sections 7 to 15 of this record |

## 3. Number mapping
Phase 3 registered its amendments with provisional numbers while Phase 4 used ADR-039 and plan v2.8. No local branch uses ADR-040 or later, or plan
v2.9 or later, outside Phase 3 (checked before renumbering).

| Amendment | ADR (provisional -> final) | Plan (provisional -> final) |
|---|---|---|
| fix2 technical | ADR-038 -> ADR-038 | v2.7 -> v2.7 |
| fix3 technical | ADR-039 -> **ADR-040** | v2.8 -> **v2.9** |
| fix3 M5 peer evidence | ADR-040 -> **ADR-041** | none |
| fix4 recovery | ADR-041 -> **ADR-042** | v2.9 -> **v2.10** |
| fix5 recovery | ADR-042 -> **ADR-043** | v2.10 -> **v2.11** |
| fix6 technical and final pilot | ADR-043 -> **ADR-044** | v2.11 -> **v2.12** |

The registered amendment texts are unchanged; each got a dated note at its end naming its final numbers. The handbook (section 9) holds the mapping and
one summary record per amendment; the plan change log holds the plan mapping. The plan's version line had stayed at 2.6 after v2.8, so manifests since
v2.8 record the label "v2.6" with the v2.8 file hash; the line now reads 2.12. Recorded manifests are not edited. Plan v2.8 is preserved in
`docs/evaluation_plan_history/` (checksums added for v2.6 and v2.8). Plan section 14 (forecasting) is byte-identical.

## 4. Backend patch and compatibility (`a8a3b41`)
- **`phase4_backend.patch`** (from the fix6 integration package): plain-language names for five evidence measures that fix3 to fix6 added
  (`full_day_stockout_days_window`, `partial_day_stockout_days`, `availability_days_observed`, `activity_share`, `promo_field_disagreement_days`).
  Without it the investigation cards would show raw measure names. Applied cleanly.
- **Current verification of the recorded pilot answers:** `docs/phase4_remediation/pilot_current_verification.json` is replaced by the fix6
  package file (ruleset `fix6`, verifier 2.4, built by `docs/phase3_fix6/scripts/build_integration_package.py`). It was the fix4 file (verifier 2.2,
  commit a9aac1c). The loader checks each answer's hash and original state; all ten match. Result unchanged: 2 of 10 pass both checks (S771 C, S406 C),
  for the same reasons per answer.
- **Arm descriptions:** arm C was called the "main AI demonstration candidate". It missed its criterion in the final pilot (3 of 5). Arm C is now
  "comparison arm, missed its criterion in the final fix6 pilot"; arm D is "experimental; the arm of the fix6 demonstration cases".
- **Not applied:** `phase4_ui.patch` (UI; not authorized).

## 5. Test patch and test changes (`484b774`)
- **`phase4_tests.patch`:** the stored rule check "Comparison with other regions" is `ok` instead of `limited`, because ADR-041 lets M5 use its two
  other regions as limited support. Business rule BR-17 now states the per-dataset rule (FreshRetailNet three peers, M5 two regions) and its limit:
  two regions never justify a conclusion on their own. Thresholds unchanged.
- **Scenario 43** replays recorded FreshRetailNet answers and needs the local benchmark (`data/processed/frn_benchmark.duckdb`, licensed data, not
  in the repository). Without it the test raised `FileNotFoundError`. It now reports **BLOCKED** (skip with that word in the reason), the same guard
  scenario 28 already used. With the data present the assertion runs unchanged and passes (section 7). No assertion, threshold or fixture changed.

## 6. Reproduction of recorded AI results (offline, no API call)
Script `scripts/replay_check.py` (a copy of the Phase 3 fix6 offline check plus a verifier 2.2 column, the fix6 pilot and counts by arm). Output:
`evidence/replay_check_summary.json` and `evidence/replay_check_answers.json`. A second run gave byte-identical files. On the 167 recordings that
the Phase 3 evidence covers, every row equals `docs/phase3_fix6/evidence/recorded_answers.json`.

Every recording replays under its own ruleset (`history.replay_recorded` raises on any difference). Re-checks under a later verifier are diagnostics,
not new AI evaluations. "Accepted" counts include repaired answers where stated.

| Experiment (answers) | Recorded | Verifier 2.2 | Verifier 2.4 |
|---|---|---|---|
| fix1 registered (120) | 104 accepted, 1 repaired, 15 rejected | 24 accepted, 1 repaired | 19 accepted, 1 repaired |
| of which arm C (60) | 58 accepted, 1 repaired | 19 accepted, 1 repaired | 14 accepted, 1 repaired |
| of which arm D (60) | 46 accepted | 5 accepted | 5 accepted |
| fix1 pilot (10) | 9 accepted | 2 accepted | 2 accepted |
| fix2 pilot (7 checked of 10 attempts) | 6 accepted | 5 accepted | 5 accepted |
| fix3 pilot (10) | 9 accepted | 8 accepted | 8 accepted |
| fix4 pilot 1 (10) | 7 accepted | 7 accepted | 6 accepted |
| fix4 pilot 2, under the fix5 amendment (10) | 7 accepted | 7 accepted | 7 accepted |
| fix6 pilot (10) | 8 accepted (C 3, D 5) | 8 accepted | 8 accepted |

So: 25 of 120 registered answers pass verifier 2.2 and 20 of 120 pass 2.4 (earlier reports: 105 of 120 under 1.0, historical). The final pilot
(fix6) **failed** its registered criteria: arm C 3 of 5, arm D 5 of 5, each arm needed 4 of 5.

**Deterministic arms under fix6 (verifier 2.4):** FreshRetailNet arms A and B on the 60 registered cases: 120 outputs, 120 accepted, 117 identical to fix5.
M5 arm B on the 200 development cases (weeks 232 to 260): 200 outputs, 200 accepted, 200 identical to fix5. Total 320, equal to the Phase 3 evidence.
Technical acceptance of rule output is not a measure of whether the rules are right.

## 7. Regression tests (`evidence/test_run.txt`)
Serial run (no `pytest-xdist`), no API key, no new dependency, clean tree at `8257ffa`.

| Check | Result |
|---|---|
| `pytest --cov=mfa` (all folders: unit, integration, governance controls, investigation, planning scenarios, data contracts, model validation, export, release evidence) | **930 passed**, 0 failed, 0 skipped |
| Coverage floors | 91% overall (floor 75%); 96% governance controls and metrics (floor 90%) |
| Eval regression gate | 1 passed |
| `ruff check`, `ruff format --check`, `mypy mfa` | pass (format failed on the scenario 43 guard until `8257ffa`) |
| `mfa audit-verify` | historical v1, planning track A and track B chains intact |
| Without the FreshRetailNet benchmark (moved out, then restored) | 413 passed, 6 skipped with a named reason, 0 failed; scenarios 28 and 43 report BLOCKED |

Scenario 9 (two-region rule) was BLOCKED on the main line until the Phase 3 merge; it now runs and passes. Not executed: the UI test suite
(the UI is not part of this candidate), `make eval` and `make eval-final` (live or frozen: not authorized), any live AI call.

## 8. Candidate cycles and export
Release mode on the clean tree at `8257ffa`, same sequence as Phase 4, same forecast evidence (`phase2-dev-20261221T094157629101Z-91c571`, result
hash `76ce2ae2…`):

| Cycle | Original | Candidate |
|---|---|---|
| Track A, as of week 259 | `cycle-20261222T015248945474Z-af1d74` | `cycle-20261222T045329390211Z-25d84f` |
| Track B (SYNTHETIC), as of week 256 | `cycle-trackB-SYNTHETIC-20261222T015248945509Z-faa0d7` | `cycle-trackB-SYNTHETIC-20261222T045401446393Z-709b3a` |
| Track A, as of week 263 (current) | `cycle-20261222T015322934306Z-c3bbb5` | `cycle-20261222T045426572311Z-142f54` |

Then `benchmark-workbook` and `export-ui --out runs/ui_export/candidate-4.1` (inside the worktree). The original export
`runs/ui_export/current` of the primary checkout was not written, renamed or replaced. The candidate export holds the same ten files, no
credentials, no database and no workbook; it names the planner workbook by relative path and hash only, as the original does. Internal candidate:
not for a public package.

**Independent reconciliation** (`docs/phase4_remediation/verify_cycle.py`, read against the candidate export, output
`evidence/verify_cycle_candidate.json`): **28 of 28 checks pass**. Every measured detail (exposure, counts, routes, groups, WAPE and bias per model,
sales totals) equals the stored Phase 4 result; only run ids, pointers and the hashes of four export files differ.

## 9. Before and after (`evidence/export_reconciliation.json`)

| Value | Original | Candidate | Difference | Reason | Expected | Business impact |
|---|---|---|---|---|---|---|
| Product-regions, forecast cells | 4,836; 38,688 | same | 0 | forecasting not touched | yes | none |
| Flagged / listed / deferred (Track A, week 263) | 3,819 / 50 / 3,769 | same | 0 | exception rules not touched | yes | none |
| Track A week 259: flagged / proposals / waiting planner, manager | 3,891 / 8 / 1, 2 | same | 0 | | yes | none |
| Track A pending decisions (week 263) | 0 | 0 | 0 | | yes | none |
| Track B: proposals / automatic / held / planner / manager | 56 / 16 / 13 / 17 / 10 | same | 0 | policy not touched | yes | none |
| Suspected data errors (not listed) | 51 (51) | same | 0 | | yes | none |
| Dev WAPE / bias / coverage (champion) | 28.3593% / -0.0655% / 79.723% | same | 0 | same release run | yes | none |
| Seasonal naive / ETS / planner proxy WAPE | 47.4582% / 28.6606% / 47.7298% | same | 0 | | yes | none |
| Model ids, evidence run, datasets | champion; `…91c571`; M5 + FRN | same | none | | yes | none |
| UI contract | 1.1 | 1.1 | none | no field added | yes | none |
| Investigations (M5 + FRN) / history rows | 47 (32 + 15) / 36 | same | 0 | | yes | none |
| Ruleset of investigations | fix1: 47 | fix6: 45; fix1: 2 | 45 rows | Phase 3 default is fix6; the two FRN answers shown as AI keep their recorded ruleset | yes | rule-based content now follows the corrected rules |
| Arm B version | 1.1 | 1.4 | +3 versions | fix2 to fix6 | yes | as above |
| Current verifier of recorded FRN answers | 2.2 | 2.4 | 2 versions | fix6 package | yes | none: same 2 of 10 shown as AI, same reasons |
| M5 peer comparison available | 0 of 32 | 29 of 32 | +29 | ADR-041 two-region rule | yes | regions are now listed as limited evidence |
| M5 evidence sufficient | 0 of 32 | 3 of 32 | +3 | missing peers no longer force "insufficient" | yes (by rule) | three cases now recommend reviewing an upward change (section 10) |
| M5 next step | monitor 32 | retain 25, monitor 4, review upward 3 | 28 changed | arm B 1.4 action rules | yes (by rule) | wording planners see changes in 28 of 32 cases; correctness not shown |
| M5 "insufficient evidence" finding | 32 | 4 | -28 | as above | yes | |
| FRN evidence not sufficient | 3 | 3 | 0 | | yes | none |
| Card (`exceptions.csv`) fields changed | | 3 M5 sufficiency + adjustment text; 3 FRN wording | 9 cells | follows the investigation; measure label clarified | yes | |
| Overview rule limitations | 3 | 2 | -1 | the "needs 3 regions" limitation no longer applies to M5 | yes | |
| `definitions.json` rows (evidence measures) | 61 (50) | 68 (57) | +7 (7 reworded) | measures added in fix2 to fix6 | yes | |
| Evaluation plan label in manifests | v2.6 (stale) | v2.12 | label only | header corrected (section 3) | yes | none |

"Expected" means the change follows from the merged, registered rules. It does not mean the new result is more correct.

## 10. The 32 M5 investigations (`evidence/m5_case_comparison.json`)
Definitions used (all computed from the two exports, no new rule): **contradiction** = the card names "Sales level may have shifted" or
"Holiday or event" while the investigation's explanation is "possible temporary fluctuation" with no level-shift or event finding;
**fluctuation and bias** = the investigation lists both "possible temporary fluctuation" and "persistent forecast bias"; **period mismatch** =
the investigated week differs from the card's week; **band 100%** = the usual size of forecast misses is exactly 100%.

| Defect | Original | Candidate | Changed cases |
|---|---|---|---|
| Card contradicts the investigation | 19 (14 level shift, 5 holiday or event) | 19 (same cases) | 0 |
| Fluctuation and bias in one investigation | 11 | 11 | 0 |
| Period mismatch (card week 2016-02-06; investigated 2016-01-16 to 2016-01-30) | 12 | 12 | 0 |
| Noise band exactly 100% | 6 | 6 | 0 |
| Any of the four / none | 27 / 5 | 27 / 5 | 0 |

Overlaps (same in both): contradiction and fluctuation-bias 10; contradiction and period mismatch 6; contradiction and band 100% 4;
fluctuation-bias and band 100% 4; fluctuation-bias and period mismatch 1; period mismatch and band 100% 1; all four 0. Counted from the card
instead, 21 of 32 have a fluctuation finding while their card says the misses ran one way.

**What changed:** only the peer handling and the action. 29 of 32 now show the two other regions (9 shared, 2 not shared, the rest disagreeing or
too small), always as limited evidence. 28 actions changed: 25 "retain pending further evidence", 3 "review a potential upward adjustment", 4 still
"monitor". Every per-case field is in the evidence file.

*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*

## 11. Frontend handover (read only; UI at `9394805`)

| Field | In the candidate export | Note |
|---|---|---|
| `missing_information` | yes (`investigations.json`) | M5: named in 32 of 32 |
| `peer_status` | no | export has `peer_comparison`, `peer_count`, `peers_needed`; the computed status exists only as a card text line (`mfa/investigation/cards.py`) |
| `availability_status` | no | card text line only |
| `bias_status` | no | appears only inside finding text |
| `investigated_period_reason` | no | `period` is exported, the reason is not |
| `card_consistency` | no | not computed anywhere (section 10) |
| `evidence_as_of` | no | not exported |
| `claim_verification` | no | per-answer `verification_failures`, `current_verification` and versions exist; no per-claim result |

The UI at `9394805` reads `peer_status` and `availability_status` only when present and says so when they are absent (its test
`test_audit_regressions.py`). Nothing was added to the export to fill these fields: that is contract 1.2, which needs its own authorization.

## 12. Open issues after integration

| Priority | Issue | Status |
|---|---|---|
| P1 | 19 of 32 M5 cards name a cause (level shift, holiday) that the investigation explains as normal fluctuation; the consistency check does not compare them | unchanged by the merge; needs fix7 before planners rely on the investigation |
| P1 | 11 investigations report both "temporary fluctuation" and "persistent bias" | unchanged; fix7 |
| P1 | 12 investigations cover an earlier week than the card, without a stated reason; the 3 new "review upward" conclusions are among them | unchanged; fix7 and contract field `investigated_period_reason` |
| P1 | 6 noise bands of exactly 100%, which make almost any miss "normal" | unchanged; fix7 |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | |
| P1 | No Claude arm met its pilot criteria (final pilot: C 3 of 5); Gate 4 FIX | recorded; the rule-based arm stays the default; no AI result is presented as accuracy |
| P2 | Seven requested UI fields absent (section 11) | contract 1.2, separately authorized |
| P2 | Manifests since plan v2.8 carry the label "v2.6" | documented; hashes are right |
| P2 | The main line still shows verifier 2.2 results | resolved only if this candidate is merged |
| P2 | Signal Agent corrected-verifier figures exist for the development inbox only; Root-Cause still below the rule baseline | documented in the README |

No P0 was found in the integration itself: every count, dollar value and accuracy figure equals the Phase 4 result, and the recorded AI evidence
replays exactly. The P1 items are planner-facing reasoning defects of the rule-based investigator that the merge neither causes nor fixes.

## 13. Before contract 1.2: suggested order
1. Register fix7 (below) and decide the meaning of `card_consistency` and `investigated_period_reason` first. They depend on it.
2. Contract 1.2 text: additions only (`peer_status`, `availability_status`, `bias_status`, `investigated_period_reason`, `card_consistency`,
   `evidence_as_of`, `claim_verification`), each with allowed values and "absent means not computed". Keep `--contract 1.1`.
3. Producer: take the values from existing deterministic code (`mfa/investigation/cards.py` already computes availability and peer status),
   never from text. Extend `validate_export` and the golden tests.
4. Rebuild a candidate export and reconcile it with this one (only the new fields may differ).
5. Then, separately authorized, the UI patch in the UI worktree. The UI already treats these fields as optional.

## 14. What a fix7 registration must contain (not implemented here)
- The defect list of section 10 with this evidence file, written and committed before any rule change. Final numbers ADR-045 and plan v2.13 if
  nothing else is allocated first.
- For each defect, the exact rule: when card and investigation may differ and how a difference is shown or stops the cycle; whether fluctuation
  and persistent bias may coexist; which week is investigated and the reason recorded; the noise band definition, including bounds and a minimum
  forecast volume; the action when bias is extreme on very low volume.
- Registered thresholds stay unchanged unless a separate, dated amendment says otherwise.
- Before and after on the 200 M5 development cases (weeks 232 to 260) and on the 50 listed cases; frozen weeks never read. Counts are reported,
  not targeted; a human reading of a stated sample; "different" is not "better".
- No live AI call, no change to recorded answers; all recordings must still replay under their own rulesets.

## 15. Isolation and rollback
- Primary checkout: 24 fingerprinted files (`runs/ui_export/current/*`, `data/processed/*`, `runs/planning_current/*`) byte-identical before and
  after; git status unchanged (three untracked items, as before); HEAD `0176c83`. Only Finder `.DS_Store` files changed there.
- Branch heads unchanged: `phase0-remediation` `0176c83`, `phase3-fix2` `a059f46`, `phase4-ui` `9394805`, `worktree-phase4-audit` `6dc7980`.
- UI worktree: HEAD `9394805`, nothing written by this work. An untracked `ui/review_package/` appeared there during this work, made by another
  session's screenshot capture (a separate process, started 23:34:58); it is not part of this candidate.
- The worktree uses copies of the development databases (no symlinks); planning databases were created fresh inside it; frozen test files were not copied.
- Rollback: `git worktree remove --force <worktree>/integration-4.1` and `git branch -D integration-4.1`. Nothing else changes.
