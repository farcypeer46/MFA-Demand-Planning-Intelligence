# Gate 3 FIX: independent reviewer decisions (2026-12-21), as implemented

**Source.** Independent reviewer decision "GATE 3 FIX REQUIRED", received 2026-12-21 after the read-only Phase 2
evidence package (`docs/MFA_Phase2_Evidence_Package.md`, findings P2-01..P2-22, audit evidence in `docs/phase2_audit/`).

**Approval.** The reviewer approved every methodological decision. They are registered in eval plan v2.4 section 14
and ADR-020..027, before any revised outcome was measured.

## Findings added by the reviewer

| ID | Finding |
|---|---|
| P2-23 | Track A and Track B share one trained LightGBM model. Removing future promotion covariates from Track A must not silently remove Track B's promotion-response capability |
| P2-24 | The champion inherits LightGBM interval widths even when another model wins. They are not calibrated for ETS, Croston or other selected forecasts |
| P2-25 | ABC uses estimated demand x regional average price. It must use observed store-level revenue over an origin-safe trailing window |
| P2-26 | Inventory simulation input defects: silent `nan_to_num` on demand, no check that L + R <= horizon, no validation of dimensions, costs or consecutive periods |

## Constraints in force for this phase
- **No frozen data or outcomes:**
  - no frozen-test evaluation or rescoring;
  - no frozen sales outcomes in development work;
  - no frozen inboxes or answer keys.
- **No new data or calls:**
  - no FOODS;
  - no new synthetic promotion data;
  - no live AI calls;
  - no credential access.
- **No production cycle.**
- **No changes to results or thresholds:**
  - no threshold tuning to reach a PASS;
  - no retrospective change to historical results;
  - no unrelated expansion.
- **Git rules:**
  - local commits only, with explicit path staging;
  - no push;
  - no history rewrite.
- **Phase 3:** stop after Phase 2. The reviewer makes the Gate 3 decision.

## Preserved forecasting success criteria (unchanged)
- **Pooled h1-8 POS WAPE.** The forward champion must be below seasonal naive and below `planner_proxy_i0`.
- **Block stability.** The champion must beat seasonal naive in >= 3 of 4 development blocks.
- **Coverage.** Target 80% +/- 5 pp, reported (registered reporting role).
- **Challenger promotion requirements.** These are separate from the pass criteria:
  - better pooled WAPE;
  - better abs(bias);
  - no applicable segment worse by > 2 points;
  - >= 3 of 4 blocks won;
  - a paired whole-series bootstrap 95% interval that excludes 0.
