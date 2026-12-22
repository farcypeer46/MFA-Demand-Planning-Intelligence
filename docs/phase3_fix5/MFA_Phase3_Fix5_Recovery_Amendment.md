# Phase 3 recovery amendment: fix5 (second and last recovery pilot)

- **Date:** 2026-12-21. Committed **before** any fix5 rule, prompt or live call. Provisional numbers: ADR-042, evaluation plan v2.10.
- **Authority:** the same "controlled recovery" instruction. This is pilot 2 of 2; no third pilot is allowed.
- Gate 4 stays FIX. The fix4 pilot stays recorded as **failed**.

## 1. Result of recovery pilot 1 (fix4)

10 of 10 valid; arm C 4 of 5 accepted; arm D **3 of 5** (needs 4). The Store 704 defect did not come back: when there was no promotion, it was ruled out, not
reported as a finding.

| Rejected answer | Class | Root cause | Kind |
|---|---|---|---|
| S225-P4-W06, arm D | **Incorrect verification rejection** | "Without a rise in stockouts" is true (stockouts fell 14 points). The reader saw "rise in stockouts" and missed "without" | Verifier defect |
| S738-P112-W06, arms C and D | Model reasoning, from a missing definition | Both ruled promotion out because none ran that week. But one had just **ended** (all days to none) as sales fell. The prompt never says an ending promotion counts | Correct rejection |
| S738-P112-W06, arm D (second reason) | Incorrect evidence selection | Peers called "localized" at the edge of the registered band | Correct rejection |

## 2. Change: evidence and claim definitions only

1. **Prompt v6** = v5 plus the definition of promotion association: a promotion that started, **ended** or changed, compared with the weeks before, at the registered sizes
   (half of the days, or ten discount points).
2. **Verifier 2.3** = 2.2 with one reader fix: "no", "without" or "not" directly before "a rise in stockouts" (or higher, more, fewer, lower, a drop in) counts as a negation. The
   existing rule for negated statements then applies: it is wrong if a change of the registered size did happen.

Both rejections of S738 remain rejections. No check is removed, and no threshold moves. **Unchanged:** model, effort, output limit, cost cap ($0.025), answer format,
thresholds, the 60 cases and the deterministic arms.

## 3. Cases, criteria and stopping

- Cases: `fix4-pilot2` in `docs/phase3_fix4/development_cases.json`, drawn before pilot 1 and not opened since.
- The five pilot criteria are unchanged, and I again read every answer against its evidence. An accepted answer that its evidence contradicts stops the work.
- **Fails:** no more paid calls. **Passes:** report money left, expected cost, conservative maximum and extra authorization needed, then wait for the reviewer
  before the 60-case run.
- Five cases per arm are a small sample. A pass shows the technical criteria are met, not that the 5% limit on wrong rejections is.

---
*Integration note, 2026-12-21 (candidate branch `integration-4.1`, added after the registration above, which is kept as committed):* final numbers **ADR-043** (provisional ADR-042) and evaluation plan **v2.11** (provisional v2.10). Mapping: `docs/MFA_Solution_Handbook.md` section 9, "Phase 3 decision records merged at integration 4.1".
