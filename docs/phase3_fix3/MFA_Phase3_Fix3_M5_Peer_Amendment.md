# Phase 3 amendment: peer evidence for M5

- **Date:** 2026-12-21. Committed **before** the change. Provisional number: ADR-040.
- **Scope:** M5 investigations only (arms A and B; no AI arm runs on M5). FreshRetailNet keeps its registered requirements.

## 1. Defect

The Phase 4 acceptance audit found that the minimum of three peers can never be met on M5: it has three states, so a case has at most two others. Arm B then adds
`insufficient_evidence`, which forces "monitor the next period" and hides supported findings that do not depend on peers.

## 2. Corrected rule (ruleset `fix3`, dataset M5)

**Eligible region:** the same item in another state, in the same week, with a lag-1 forecast of at least 2 units, an observed price and at least one store that lists it.
A region that fails this is missing evidence. It is not a region without movement.

| Eligible regions | Both moved >= 30% the same way | Neither moved >= 10% the same way | Anything else |
|---|---|---|---|
| 2 | `regional_movement_shared` | `regional_movement_not_shared` | "regions disagree", no finding |
| 0 or 1 | "peer comparison not available", no finding | | |

The 30% and 10% limits are the registered ones. Each region must meet them; a median of two could hide a disagreement.

**What two regions may do**
- They are listed as an observed pattern, marked limited evidence. They are never an explanation, never make the evidence sufficient, and support no
  business action by themselves.
- If both regions fell as well, this counts as evidence against a local availability explanation, which becomes an unconfirmed hypothesis.
- Regions share national promotions, seasons and prices, so they are not independent of each other. The card keeps them apart from availability,
  promotion and forecast evidence.

**What a missing comparison may do**
- It is shown as not available. It no longer adds `insufficient_evidence`, and it is never treated as evidence against a finding.
- Findings from other evidence stand on their own. If there are none, the result is still insufficient evidence and "monitor".
- `insufficient_evidence` still applies when the exception itself says so (code E12: new item).

**Unchanged:** all thresholds, conflict rules, the action catalogue and the rule that an adjustment review needs sufficient evidence.

## 3. Checks

- Tests: zero, one, two agreeing and two disagreeing regions, missing observations, independent evidence without peers, contradictory signals, and unchanged FreshRetailNet results.
- Before and after on the 200 highest-priority M5 development cases, as in fix2 (weeks 232 to 260). Frozen weeks 265 to 277 are not read.
- The number of insufficient-evidence results is reported, not targeted. The comparison shows what changed. It does not show that the new results are better.

---
*Integration note, 2026-12-21 (candidate branch `integration-4.1`, added after the registration above, which is kept as committed):* final numbers **ADR-041** (provisional ADR-040). Mapping: `docs/MFA_Solution_Handbook.md` section 9, "Phase 3 decision records merged at integration 4.1".
