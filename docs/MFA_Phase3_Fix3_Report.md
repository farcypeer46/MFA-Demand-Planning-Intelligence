# Phase 3 AI reliability: fix3 and controlled recovery (final report)

2026-12-21, branch `phase3-fix2`. **Recommended Gate 4 disposition: FIX.** The Store 704 safety defect is fixed, but the tool-using agent failed both recovery pilots. The 60-case run was not started.

## 1. Pilots

Ten answers each: five cases, two AI arms. C gets a fixed evidence package; D chooses its own tools. Every attempt counts, and fallbacks never count as AI successes.

| Pilot | Cases | Valid | C accepted | D accepted | Registered criteria | Cost |
|---|---|---|---|---|---|---|
| fix3 | The five development cases | 10/10 | 5/5 | 4/5 | **Pass**, but one accepted answer contradicted its evidence | $0.050 |
| fix4 (recovery 1) | Five fresh | 10/10 | 4/5 | **3/5** | **Fail** | $0.053 |
| fix5 (recovery 2, last) | Five fresh | 10/10 | 4/5 | **3/5** | **Fail** | $0.050 |

Over the three pilots C had 13 of 15 accepted and D 10 of 15. The rules differed between pilots, so this is a description, not a test result. No answer was cut off at 8,192 tokens. The 95th percentile of latency was 25 s
(C) and 28 s (D); the limit is 30 s. D made 155 tool calls, 2 with an error.

## 2. The Store 704 defect

| Question | Answer |
|---|---|
| Evidence? | Correct: no promotion in any of the six weeks |
| Model reasoning? | Correct in words ("there was no promotion"), but filed as an "observed pattern" of promotion |
| Verification? | Missed it. It checked that promotion evidence was cited, not what it said |
| **Root cause** | The answer format had no place for a dismissed hypothesis, and the verifier had a gap |

**Correction, for all cases.** The answer has a separate `ruled_out` list. The verifier now compares promotion, store-wide, bias and data-quality findings with their evidence, and rejects ruling out something the evidence
shows. Tests cover both directions. The defect did not recur in 20 further answers. The fix3 record is preserved as it was: accepted, and wrong.

## 3. Every rejection in the three pilots

| Answer | Cause | Class |
|---|---|---|
| fix3 S781 D | "Conflicting evidence" together with "evidence sufficient" | Invalid submission; the prompt did not state the rule |
| fix4 S225 D | True sentence ("without a rise in stockouts") misread | **Wrong rejection**; fixed in verifier 2.3 |
| fix4 S738 C and D | Ruled out a promotion that had just ended | Model reasoning; definition was missing, added in fix5 |
| fix5 S667 D | "Conflicting evidence" with "evidence sufficient" again, although the prompt now forbids it | Model did not follow the rule |
| fix5 S87 C | Said too few peer stores; there were enough | Evidence reading. The check also misread one true sentence about two forecast weeks (**not fixed**) |
| fix5 S87 D | Right statement about the forecast revision, wrong record cited | Evidence selection |

## 4. Other results

- **Stockout duration.** Statements such as "full-day sellouts" are checked against hourly records. Of the 137 earlier answers with a valid submission, this rejects one, the known false statement.
- **M5 regions** (separate from the AI comparison, 200 development cases). With two other regions as limited support, "insufficient evidence" falls from 200 to 27, but only 9 cases become sufficient for a conclusion. The next step changes in
  171, mostly from "monitor" to "keep the forecast until more evidence". This is a different result, not a proven better one.
- **Old and new verifier.** All 157 recorded answers replay exactly. Of the 120 answers in the fix1 run, 105 were accepted or repaired at the time; verifier 2.3 accepts or repairs 25.
- **Rule-based investigators.** All 320 answers are accepted by verifier 2.3. Fix4 and fix5 did not change them.

## 5. What is still open

- **Wrong rejections.** The earlier 14 of 105 (13%) stands against a limit of 5%. `ruled_out` removes the cause of those 14 for new answers, but 30 pilot answers cannot show that the limit is met.
- An accepted answer can still hold an unproven phrase. In S409, C says earlier stockouts "depressed" the baseline. The evidence does not contradict it, but does not prove it either.
- The tool-using agent never named missing information (0 of 15).
- No claim that AI beats the rules is supported. Whether the advice is good needs independent human raters, who have not rated anything yet.

## 6. Budget for the 60-case run

| | USD |
|---|---|
| Spent since the start of fix3, preflights included | 0.156 |
| **Authorization left** (ceiling 12.300335, ledger 8.501650) | **3.798685** |
| Expected cost | 0.63 |
| Conservative estimate | 2.31 |
| Enforced maximum (120 investigations x 0.025) | 3.00 |
| **Additional authorization required** | **0.00** |

Money is not what blocks the run: the pilot criterion is. With the earlier cap of $0.10 per investigation the conservative estimate was $6.25; the lower cap was registered before fix4.

## 7. Decision for the reviewer

Both permitted recovery pilots are used, so any further paid call needs a new instruction.

1. **One more pilot, one change (recommended).** Take `conflicting_evidence` out of what the model may submit and let code derive it, as the rule-based investigator does. It caused two of D's five rejections. Also fix the misread
   two-week sentence. Same model. Five new development cases, expected $0.05, at most $0.25. With the 60-case run after a pass, at most $3.25 plus preflights: no new money. It may still fail, since D's other errors had other causes.
2. **Go on with the fixed-package arm only.** C met its own criterion in all three pilots. This changes the registered design after seeing results, so it would need your approval and an "exploratory" label, and it gives up tool choice.
3. **A stronger model.** Sonnet costs about 20 times as much: about $1 for a pilot and $12 for 60 cases. That needs new money and is not justified yet.

## 8. Checks and state

- Phase 3 suite: 668 passed. Coverage 91% overall, 96% governance, 96% metrics, 91% investigation. Lint, format, types and the audit-chain check pass.
- Phase 4: see `docs/phase3_fix5/integration/README.md`. One test there must change at merge, because it expects the old M5 rule.
- Live calls are off. Nothing was merged or pushed. Frozen data, the blinding key and human ratings were not opened. No credential is in Git.
- Amendments: `docs/phase3_fix3/`, `docs/phase3_fix4/`, `docs/phase3_fix5/`, each committed before its change. Their ADR and plan numbers overlap with Phase 4 and must be renumbered at merge.
