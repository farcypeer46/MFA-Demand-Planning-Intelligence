# Phase 3 technical amendment: fix6 (four confirmed corrections)

- **Date:** 2026-12-21. Committed **before** the change. Provisional numbers: ADR-043, evaluation plan v2.11.
- **Authority:** reviewer instruction "Step 2: implement confirmed corrections". It allows code and focused tests only. **No live pilot is registered here.**
- Gate 4 stays FIX. Every recorded result stays as it is and replays under its own rules.

| # | Defect (answer) | Change |
|---|---|---|
| 1 | The answer could say "conflicting evidence" and "evidence sufficient" together (S781, S667) | The model can no longer submit `conflicting_evidence`. Code derives it for every arm with arm B's registered rule, unchanged. If code finds a conflict, the answer must set `evidence_sufficient` to false. The next step may still be to investigate, but not to adjust the forecast |
| 2 | The agent did not fetch the next-week comparison (S87) | One `compare_forecast_versions` call returns both weeks, each record labeled with its target. Same records, same ids, same cutoff |
| 3 | The agent misjudged the peer pattern at the edge of the band (S738, S87) | The peer tool result and the fixed package carry the status code computes from the stored values (six decimals, not the rounded display). FreshRetailNet still needs three peers, M5 two regions |
| 4 | A true sentence about two weeks was rejected (S87, arm C) | Each clause is checked against the week it names; "both" is checked against both. If no week is named and the claim is true for only one of them, the answer is rejected as ambiguous |

**Abstention stays possible.** `insufficient_evidence` with `evidence_sufficient` false remains, and may now go with "escalate to a planning manager", which used to need `conflicting_evidence`.

**Effect to expect.** Change 1 is stricter in one way: an answer that claims sufficient evidence while code finds competing explanations is now rejected. The prompt states the rule. Arm A also marks such cases as not
sufficient, so that one rule applies to all arms.

**Versions:** ruleset `fix6`, verifier 2.4, prompts v7, arms A 1.3 and B 1.4. **Unchanged:** thresholds, model, effort, output limit, cost cap, the 60 cases, the promotion-ending rule (v6) and the negation fix (2.3).

## Final live pilot (registered 2026-12-21, before any live call)

- **Authority:** reviewer instruction "Step 3: final live pilot". One pilot, both Claude arms. At most $0.25, plus the schema preflight (ceiling $0.01). The ceiling is enforced in code.
- **Cases:** `development_cases.json`, drawn by seed from development weeks 4 to 6. One case from each of five strata where the corrected defects occurred: conflicting, localized, promotion, repeated availability,
  persistent or emerging. No case, store or city-product pair from an earlier sample or pilot. No evidence was read before the draw.
- **Unchanged criteria:** 9 of 10 valid; 4 of 5 accepted or repaired in each arm; no accepted wrong product or period; no accepted unsupported numerical claim; and no accepted statement that its evidence
  contradicts, from my reading of every answer. Every attempt counts. The report also shows accepted without repair.
- **Reported, not a criterion:** whether arm D fetched the evidence it needs (`scripts/retrieval_completeness.py`), latency against the 30-second limit, and cost.
- **No code, prompt or rule change during the pilot, and no retry outside the protocol.** Afterward: live calls off, results reported, stop. The 60-case run is not registered here.

---
*Integration note, 2026-12-21 (candidate branch `integration-4.1`, added after the registration above, which is kept as committed):* final numbers **ADR-044** (provisional ADR-043) and evaluation plan **v2.12** (provisional v2.11). Mapping: `docs/MFA_Solution_Handbook.md` section 9, "Phase 3 decision records merged at integration 4.1".
