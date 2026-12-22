# Phase 4 integration package (fix5-1)

For the backend and UI teams. Made from recorded answers by `docs/phase3_fix5/scripts/build_integration_package.py`; no model was called. **Gate 4 is FIX**, so these are development
demonstrations, not an approved AI feature.

| File | Use |
|---|---|
| `demo_investigations.json` | Five tool-using investigations: header, tool trace, evidence, card, next step, and answers to seven planner questions |
| `pilot_current_verification.json` | Replaces `docs/phase4_remediation/pilot_current_verification.json` (verifier 2.3; still 2 of 10 old answers accepted) |
| `phase4_backend.patch` | Plain names for five new measures in `mfa/planning_outputs/investigations.py` |
| `phase4_ui.patch` | Card parser: status lines and definitions in parentheses (unchanged from fix2) |

Do not apply `docs/phase3_fix2/integration/phase4_backend.patch`; Phase 4 already covers it.

## Demonstration cases, strongest first

| Case | Shows | Result |
|---|---|---|
| S428-P441-W06 | Sales halved in the week a promotion ended. The agent finds it, sees that the promotion fields disagree, and asks for facts first | Accepted |
| S671-P834-W05 | Sales fell while stockouts got worse and other stores held. It checks supply, not demand | Accepted |
| S236-P422-W06 | Sales rose with a promotion. It has the promotion plan checked before the baseline is raised | Accepted |
| S409-P789-W05 | No comparable stores. It abstains and monitors | Accepted |
| S738-P112-W06 | It ruled out a promotion that had just ended. The check caught it and the rule-based result is shown | **Rejected, fallback** |

For a short presentation use S428, then S738: a useful answer, and a wrong one that was stopped. Say that they were chosen as examples, and that the tool-using agent did not pass its pilot.

## Follow-up questions

The answers in `follow_up` are assembled **by code** from the checked answer and its evidence. Label them that way in the UI, not as a live chat. The tool-using agent never listed missing
information (0 of 15 answers), so that question often returns "The agent named no missing information".

## Merge steps

1. Merge `phase3-fix2` first, then Phase 4. A trial merge had no text conflicts.
2. Apply both patches and replace the verification file.
3. Update `test_impossible_rules_stop_the_cycle_and_limits_are_stated` and matrix row BR-17. They expect the M5 regional comparison to be "limited"; with the two-region rule it is available.
4. Rebuild the cycle, benchmark workbook and UI export. M5 investigations will differ.
5. Carry over the Phase 3 cost ledger. It holds the paid calls of this branch.
6. Renumber: Phase 4 uses ADR-039 and plan v2.8, which this branch also uses provisionally (ADR-039 to 042, v2.8 to v2.10).

## Tested on a scratch merge

Phase 4 snapshot 9965304. Investigations, outputs and rule matrix: 53 passed, 10 skipped (release files not in the copy). UI: 131 passed. Business scenarios: 66 passed, 1 failed (step 3). Governance and
imports: 96 passed, 1 failed on a message text; it passes with the test Phase 4 has since committed. All five cards parse. If a comparison is missing, the peer line shows as one text line.

---
*Integration note, 2026-12-21:* these steps were carried out on the local candidate branch `integration-4.1` (Phase 3 merged with `--no-ff`; backend and test patches applied, the UI patch not applied; renumbered as ADR-038, ADR-040 to ADR-044 and plan v2.7, v2.9 to v2.12). The candidate is not merged into the main line. Record: `docs/phase4_1_integration/MFA_Phase4_1_Integration_Record.md`.
