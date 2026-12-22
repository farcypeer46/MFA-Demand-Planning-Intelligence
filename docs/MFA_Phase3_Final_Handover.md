# Phase 3 final handover

2026-12-21, branch `phase3-fix2`. **Development is concluded and frozen. Gate 4 stays FIX.**

MFA is a governed AI investigation system with deterministic verification and a rule-based fallback. Claude investigates a flagged forecast exception and suggests a next step; code checks the answer against the evidence; a planner
decides. If the check fails, the rule-based result is shown.

## 1. Frozen state

| Item | Value |
|---|---|
| Implementation | commit `1243065`: ruleset `fix6`, verifier 2.4, prompts v7, `claude-haiku-5-5` |
| Default investigator | Arm B: rules, no AI |
| Arm D (Claude chooses its tools) | Kept for recorded demonstrations and controlled experiments |
| Arm C (Claude, fixed evidence) | Kept for comparison |
| Live calls | Off. No further prompt, model, pilot, call or evaluation run is authorized |

## 2. Implemented

- Typed, read-only tools for sales, forecasts, availability, peers, promotions and calendar, all limited to what was known on the investigation date.
- Four ways to investigate the same case: simple rules (A), advanced rules (B), Claude with fixed evidence (C), Claude with tools (D).
- Decision cards whose numbers come from evidence records, not from model text.
- Recordings that replay exactly under the rules of their time.
- Spending limits per investigation, per experiment and in total.

## 3. Measured pilot results

Five development cases per pilot, ten answers. Rules and cases changed between pilots, so the rows cannot be compared as a trend.

| Pilot | Valid | Arm C accepted | Arm D accepted | Registered criteria |
|---|---|---|---|---|
| fix2 | 7/10 | 2/5 | 4/5 | Fail |
| fix3 | 10/10 | 5/5 | 4/5 | Pass, but one accepted answer contradicted its evidence |
| fix4 | 10/10 | 4/5 | 3/5 | Fail |
| fix5 | 10/10 | 4/5 | 3/5 | Fail |
| **fix6 (final)** | **10/10** | **3/5** | **5/5** | **Fail** (arm C needs 4) |

In the final pilot, arm D fetched all needed evidence in 5 of 5 cases. The 95th percentile of latency was 28.6 s (C) and 24.3 s (D), against a limit of 30 s. The pilot and its preflight cost $0.050. Total project spend on AI is $8.55.

The only 60-case AI run is fix1. 105 of its 120 answers were accepted by the verifier of that time; verifier 2.4 accepts or repairs 20. The run was not repeated with later rules.

## 4. Verification safeguards

- Rejects invented evidence, a wrong product, place, period or unit, and values that do not reproduce.
- Rejects statements the evidence contradicts: availability, promotion, peers, forecast revision, stockout length.
- Finds conflicting evidence itself. An answer that calls such evidence sufficient is rejected.
- Rejects a next step that the findings do not support, as in the S709 demonstration.
- A rejected answer is never shown as an AI success. Arm B's result takes its place, labeled.

**Accepted does not mean correct.** In S890 an accepted answer cites the previous week's error for a finding about the exception week, and no check catches it.

## 5. Remaining limitations

- The final pilot failed. The prompt does not define when sales censoring is shown, or which findings support which next step. Both arms share this gap.
- Five cases per arm say little about reliability. Arm D's 5 of 5 is not proof of it.
- Wrong rejections were 14 of 105 (13%) in the offline review, against a limit of 5%. Nothing since shows that the limit is met.
- Verifier 2.4 is stricter: 7 recorded answers that 2.3 accepted are now rejected.
- Code finds a conflict only in evidence the agent fetched.
- Arm D rarely names missing information, even when it asks for more.
- No evidence shows that AI investigates better than the rules.
- The data is a public benchmark with normalized sales. It has no prices and no true lost demand.

## 6. Outstanding: independent human validation

No independent rater has rated any answer. The readings in these reports are the developer's (an AI assistant's), not human validation. Whether the advice is useful or right is unknown until the registered human
review is done. The blinding key has not been opened.

## 7. Handover

- Merge steps, patches, demonstration cases and display rules: `docs/phase3_fix6/integration/README.md`. Nothing was merged or pushed.
- Test evidence: the full Phase 3 suite passed at fix5 (668 tests). At fix6, 339 targeted tests passed, all 167 recordings replayed, and all 320 rule-based outputs were accepted. **The full suite was not run at fix6**; run it after the merge.
- Details: `docs/phase3_fix6/MFA_Phase3_Fix6_Pilot_Result.md` and `docs/MFA_Phase3_Fix3_Report.md` (fix3 to fix5). Correction to the latter: the S87 arm D rejection came from evidence the agent never fetched, not only from a wrong citation.
