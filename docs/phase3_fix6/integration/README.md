# Phase 3 to Phase 4: integration guide (final, fix6)

Replaces `docs/phase3_fix5/integration/`. **Gate 4 is FIX.** The AI investigations are recorded demonstrations. Arm B (rules) stays the default investigator.

## Commits

| What | Branch | Commit |
|---|---|---|
| Frozen Phase 3 implementation (code, prompts, config) | `phase3-fix2` | `1243065` (nothing under `mfa/` or `config/` has changed since) |
| Phase 3 handover (this package) | `phase3-fix2` | the branch head |
| Phase 4 backend, as tested | `phase0-remediation` | `0176c83` |
| Phase 4 UI, as tested | `phase4-ui` | `9d2b0d8` |

## Files here

| File | Use |
|---|---|
| `phase4_backend.patch` | Plain names for five new measures in `mfa/planning_outputs/investigations.py` |
| `phase4_ui.patch` | `ui/adapters/card_parser.py`: status lines, and definitions in parentheses |
| `phase4_tests.patch` | The obsolete M5 peer assertion, and row BR-17 of the business rule matrix |
| `pilot_current_verification.json` | The ten answers Phase 4 already shows, checked with verifier 2.4. Still 2 of 10 accepted: S771 C and S406 C |
| `demo_investigations.json` | Three accepted arm D investigations and one rejection with its fallback |

Do not apply the patches in `docs/phase3_fix2/integration/` or `docs/phase3_fix5/integration/` as well.

## Steps

Run in a clean checkout of the integration branch, after the reviewer approves the merge.

```bash
# 1. Merge: Phase 3 first, then the UI. No text conflicts at the commits above.
git switch phase0-remediation
git merge --no-ff phase3-fix2
git merge --no-ff phase4-ui

# 2. Compatibility patches and current verification
P=docs/phase3_fix6/integration
git apply --check $P/phase4_backend.patch $P/phase4_ui.patch $P/phase4_tests.patch
git apply $P/phase4_backend.patch $P/phase4_ui.patch $P/phase4_tests.patch
cp $P/pilot_current_verification.json docs/phase4_remediation/pilot_current_verification.json

# 3. Tests. UI tests run in the UI's own environment.
uv run pytest tests/planning tests/investigation
(cd ui && .venv/bin/python -m pytest)

# 4. Commit, then rebuild from the clean revision
make cycle
make benchmark-workbook
make export-ui            # writes runs/ui_export/current
make check-state
```

- **`make cycle` stops if the draft holds human decisions.** Do not add `--replace-draft` without the planner's agreement: it starts the review over.
- **M5 investigations will differ** after the rebuild, because two other regions are now enough for limited support. The FreshRetailNet minimum stays at three stores.
- If a hosted demo is used, rebuild its data package from the new export with `ui/scripts/build_data_package.py` (see `ui/README.md`).
- Keep the Phase 3 cost ledger, `reports/MFA_LLM_Cost_Ledger.csv`. It holds the paid calls of this branch.
- Renumber the provisional Phase 3 entries (ADR-039 to 043, plan v2.8 to v2.11). Phase 4 already uses ADR-039 and v2.8.
- Update `docs/phase4_remediation/phase3_interface.md`: it still names verifier 2.2 and an unmerged branch.

## Replay of recorded answers

- Leave every folder under `docs/phase3_remediation/` and `docs/phase3_fix*/live/` as it is. Do not reformat the JSONL files.
- Do not delete old prompts, rulesets or experiment entries. Each recording names its ruleset and replays under it.
- Read recordings through `mfa/investigation/history.py`: `replay_recorded` gives the original result, `recheck_recorded` the result under the current verifier.
- Verifier versions come from `mfa/investigation/rulesets.py`. Phase 4 already reads them from there.

## Showing the verification status

- Show an answer as an AI result only if **both** the original and the current check accept it. Otherwise show the arm B result and the reason. Phase 4 does this already.
- Show both versions, for example "accepted when recorded (1.0), rejected now (2.4)".
- "Accepted" means it passed the checks. It does not mean "correct" or "approved by a person".
- `ARM_LABEL` in `mfa/planning_outputs/investigations.py` calls arm C the "main AI demonstration candidate". That is out of date: C missed its criterion in the final pilot, and the demonstrations here are arm D.
- The UI does not read `demo_investigations.json` yet. Until it does, present the file on its own; do not mix it with the export.

Three things must stay apart on screen (`labels` in the JSON file):

| Kind | Fields | Say |
|---|---|---|
| Recorded investigation | `ai_answer`, `tool_trace` | "Recorded Claude investigation" |
| Deterministic answer | `follow_up`, `card` | "Assembled by code from checked evidence", not a live chat |
| Live execution | none | Live calls are off |

## Demonstration cases

| Case | Shows | Result |
|---|---|---|
| S557-P374-W06, arm D | One store sold 47% above its baseline while comparable stores did not move. Asks for a local store check | Accepted |
| S550-P291-W06, arm D | A promotion and worse availability at the same time. Does not conclude; checks supply first | Accepted |
| S709-P456-W04, arm D | Sales fell as a deep discount shrank. Asks for promotion facts before any change | Accepted |
| S709-P456-W04, **arm C** | Recommended a downward adjustment that none of its findings supports. The rule-based result is shown: review the promotion | **Rejected, fallback** |

Short version: S550, then the S709 rejection. Say that the cases were chosen as examples and that the pilot as a whole did not pass. The rejected answer comes from the arm with fixed evidence, so it has no tool choices to show.
S709 arm D asks for more information but leaves the structured "missing information" list empty, so that follow-up answer says that none was named.
S890 is left out: it cites the previous week's error for a finding about the exception week.

## What was tested

These steps were rehearsed on a scratch copy of the three commits, with the patches applied. No branch was merged.

| Tests | Result |
|---|---|
| Business scenarios, with the updated M5 test | 67 passed |
| Other planning tests, rule matrix included | 150 passed, 10 skipped (local release files not in the copy) |
| UI | 136 passed |
| Investigation versions, replay and fix6 | 117 passed, 1 failed only because the copy was not a Git repository; it passes in the worktree |

**Not tested:** step 4 on the real planning data. It writes to the planning database, which belongs to Phase 4.

---
*Integration note, 2026-12-21:* these steps were carried out on the local candidate branch `integration-4.1` (Phase 3 merged with `--no-ff`; backend and test patches applied, the UI patch not applied; renumbered as ADR-038, ADR-040 to ADR-044 and plan v2.7, v2.9 to v2.12). The candidate is not merged into the main line. Record: `docs/phase4_1_integration/MFA_Phase4_1_Integration_Record.md`.

*Re-check note, 2026-12-22:* `demo_investigations.json` now holds the same four recorded answers replayed and verified
offline with the current verifier (2.5, ruleset fix7), by `docs/phase3_fix7/scripts/recheck_demo_package.py`. No model was
called. All four are rejected under verifier 2.5: Store 557 arm D (wrong-period citation), Stores 550 and 709 arm D
(abstention without the missing information named) and Store 709 arm C (as before). The workspace therefore shows the
rule-based card for each, with the failure reason. Each result matches the committed fix7 replay record
(`docs/phase3_fix7/evidence/replay_check_answers.json`). The verifier 2.4 package is kept, byte for byte, as
`demo_investigations_verifier_2_4.json`.
