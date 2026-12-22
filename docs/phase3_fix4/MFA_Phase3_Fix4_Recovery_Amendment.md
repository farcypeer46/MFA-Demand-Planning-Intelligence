# Phase 3 recovery amendment: fix4

- **Date:** 2026-12-21. Committed **before** any fix4 rule, prompt or live call. Provisional numbers: ADR-041, evaluation plan v2.9.
- **Authority:** reviewer instruction "controlled recovery", 2026-12-21: at most **two** more development pilots, separate development cases, no new money.
- Gate 4 stays FIX. Fix1, fix2 and fix3 results stay as recorded.

## 1. Why recovery is needed

The fix3 pilot passed its five criteria (10 of 10 valid, arm C 5 of 5, arm D 4 of 5). Two of the registered conditions for the 60-case run were not met:

| Condition | Result |
|---|---|
| No accepted answer contradicts its evidence | **Not met.** S704-P23-W07 arm D lists "promotion associated movement" as an observed pattern. Promotion and discount were zero in all six weeks |
| The conservative cost fits the authorization | **Not met.** $6.25 against $3.90 left |

So fix3 stopped. Its amendment allowed no repair, which is why this is a new one.

## 2. Diagnosis

| Problem | Class | Root cause | Kind |
|---|---|---|---|
| Fix2 pilot: 3 arm C answers cut off | Token exhaustion | Output limit | Configuration. Closed by fix3: 0 of 10 cut off |
| Fix2 pilot: arm D request refused | Tool-schema failure | 11 strict schemas | Implementation. Closed; the preflight now checks it |
| Fix2 S140 and fix3 S781, arm D: rejected | Invalid structured submission | "Conflicting evidence" together with "evidence sufficient". **The prompt never states this rule** | Implementation |
| Fix3 S704 arm D: promotion listed although there was none | Unsupported factual interpretation | A hypothesis that was checked and dismissed has **no place in the answer format**, and the verifier does not compare this finding with its evidence | Implementation |
| Fix1: 14 of 105 wrong rejections | Incorrect verification rejection | The same gap: a doubted hypothesis can only be listed as a finding, and the verifier reads every finding as asserted | Implementation |

The model's own text was right in the last two rows ("there was no promotion"). This points to the contract between model and verifier, not to a
limit of the model, so there is no reason to change model or effort.

## 3. Change: one factor, the answer contract

1. **New field `ruled_out`** (up to 4): hypotheses the evidence speaks against, each with the evidence against it. Findings are then assertions or open
   hypotheses only.
2. **Prompt v5** = v4 plus two rules: how to use `ruled_out`, and that `conflicting_evidence` or `insufficient_evidence` goes with `evidence_sufficient` false.
   The v4 rule about not listing dismissed hypotheses is replaced.
3. **Verifier 2.2** = 2.1 plus:

| Check (rejects the answer) | Rule, with registered thresholds |
|---|---|
| Promotion finding without a promotion | No activity, no discount and no change in either |
| Store-wide finding | Less than 50% of the store's products moved the same way, or fewer than 20 products |
| Persistent bias finding | 4-week bias under 20% |
| Data-quality finding | No invalid discount day and no disagreement day |
| Hypothesis wrongly ruled out | The evidence shows it at the registered size |
| Same hypothesis found and ruled out | Never allowed |

Nothing that verifier 2.1 rejects is accepted: a finding the evidence contradicts is still rejected, whatever label it has. A ruled-out hypothesis is checked in
the other direction. Older answers are not re-scored.

4. **Cost cap per investigation: $0.025 instead of $0.10** (a tighter limit, enforced before every request). The dearest investigation so far cost $0.008. For the
   60-case run this gives a conservative estimate of $2.31 and an enforced maximum of $3.00 (120 investigations).

**Unchanged:** model, effort, 8,192-token limit, all acceptance thresholds, the 60 cases, metrics, the 30 s latency threshold, baselines, and the findings and
actions of arms A and B. Ruleset `fix4`; the M5 rule of fix3 is unchanged.

## 4. Fresh development cases

Drawn by `scripts/draw_development_cases.py` with a fixed seed and committed with this amendment (`development_cases.json`). They come from weeks 4 to 6, which the
evaluation plan sets aside for development, and share no store or city-product with the 60 cases or the human sample. No AI arm has seen them.
Pilot 1 uses the first five. Pilot 2 uses the other five, and only if pilot 1 fails and a new dated amendment explains the change.

## 5. Pilot criteria and stopping rules (unchanged)

- 9 of 10 valid; at least 4 of 5 accepted or repaired for each arm; no accepted wrong product or period; no unsupported numerical claim accepted. Every attempt counts.
- The 60-case run starts only if the pilot passes, its conservative cost fits the money left, and my reading of every answer finds no accepted statement that the
  evidence contradicts.
- Otherwise stop. No paid call outside the two pilots, their preflights and that run.

## 6. Limits of what this can show

- The 60 cases were used in fix1, so a fix4 result on them is a **technical re-evaluation**, not an independent test.
- The offline 13% wrong-rejection result stands. Fix4 answers are judged by the same definition: a rejection is wrong if the answer only lists a hypothesis it doubts
  itself, or if the check misread it. The limit stays 5%.
- Whether the advice is good still needs independent human raters.

## 7. Entries added before the first fix4 call (2026-12-21)

- **Correction:** section 3 first called about $2.30 "a real maximum". That is the conservative estimate. The enforced maximum is $3.00.
- **Origin of the Store 704 defect.** Evidence: correct (activity and discount are zero in all six weeks). Reasoning: correct in words ("there was no promotion"), but
  the dismissed hypothesis was filed as an observed pattern, the only place the format had. Verification: missed it, because it only checked that promotion evidence was
  cited, not what it said. So the cause is the answer format plus a verification gap.
- **Offline result.** Verifier 2.2 rejects that answer. It accepts nothing that 2.1 rejects, and all 320 answers of the deterministic investigators (120 FreshRetailNet,
  200 M5) are unchanged and accepted. It also rejects 5 older AI answers that call a 4-week bias under 20% "persistent". Recorded results are not re-scored.
- **Reviewer instruction of 2026-12-21:** before the 60-case run, report the money left, expected cost, conservative maximum and any extra authorization needed.
  The run therefore waits for that report even if the pilot passes.

---
*Integration note, 2026-12-21 (candidate branch `integration-4.1`, added after the registration above, which is kept as committed):* final numbers **ADR-042** (provisional ADR-041) and evaluation plan **v2.10** (provisional v2.9). Mapping: `docs/MFA_Solution_Handbook.md` section 9, "Phase 3 decision records merged at integration 4.1".
