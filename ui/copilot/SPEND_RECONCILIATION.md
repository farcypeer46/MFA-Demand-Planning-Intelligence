# API spend reconciliation (2026-12-22)

Read-only; reproduced by `cd ui && .venv/bin/python copilot/reconcile_spend.py`. No paid call was made for this work.

## Finding

`reports/MFA_LLM_Cost_Ledger.csv` is a **git-tracked file**, so every worktree holds its own copy at the commit it has
checked out. The copies are one append-only history at different lengths:

| Copy | Rows | Total | Status |
|---|---:|---:|---|
| integration-4.1 · phase3-fix2 · phase3-fix7 (identical, sha256 de565fbc05…) | 2,472 | **$8.551926** | Most complete; last row 2026-12-22T02:53:56Z |
| main checkout (phase0-remediation) · phase4-ui · phase4-live-copilot | 2,331 | $8.300335 | Stale prefix: ends 2026-12-21T22:35:01Z |
| phase4-audit | 1,681 | $7.450791 | Older prefix |

- Each shorter copy is an **exact prefix** of the next (checked row by row). No copy has rows the integration copy lacks.
- **Missing from the main-checkout copy:** 141 rows, $0.251591 (Phase 3 fix2–fix6 pilots, 2026-12-22T01:08:22Z–02:53:56Z;
  111 `investigation_D`, 30 `investigation_C`). They exist in the integration copy.
- **Overlap:** the 2,331 shared rows appear in several copies. Summing copies would triple-count them. Counted once, there are
  no duplicate rows within any project-ledger copy.

**Authoritative project ledger:** the integration-4.1 copy ($8.551926), i.e. the union of all copies.

## Copilot path

| Source | Rows | Total | Notes |
|---|---:|---:|---|
| `ui/copilot/runs/copilot_cost_ledger.csv` (local, gitignored) | 83 | $0.020918 | 36 interpret ok, 31 explain ok, 16 interpret `error` (HTTP 400 "Schema is too complex": rejected, not billed, $0). Two of those 400 rows are identical (same second, same session); both are real calls and both are kept. |
| `ui/copilot/spend_adjustments.csv` (committed) | 2 | $0.000486 | **Previously unledgered:** two direct SDK calls I made outside the wrapper while diagnosing the 400 error (1,392 in / 181 out; 896 in / 333 out tokens, Haiku prices). A third direct call was itself rejected with 400 and not billed. |

## Combined

| | Total |
|---|---:|
| Project ledger (authoritative, union of copies) | $8.551926 |
| Copilot ledger | $0.020918 |
| Unledgered Copilot diagnostics (now recorded as adjustments) | $0.000486 |
| **Combined API spend** | **$8.573330** |
| Enforced limit ($18 hard stop − $1 reserve) | $17.000000 |
| Headroom | $8.426670 |

My earlier "≈ $8.32" was wrong: it used the stale main-checkout copy ($8.300335), added only the Copilot ledger, and missed
the two direct calls. The Copilot budget guard had the same blind spot: it read the stale copy, so it under-counted by
$0.252077. No limit was crossed.

All costs are computed from token counts and the project price table (the same method as the backend ledger). The
provider's invoice is authoritative and has not been compared here.

## Enforcement after this correction

- **Copilot path (in code now):** `copilot/spend.py` takes the multiset union of every worktree's project-ledger copy,
  plus every Copilot ledger, plus the adjustments. Before each call `BudgetGuard` refuses if the session budget, the Copilot
  ceiling, or **combined spend + worst-case estimate > $17** would be crossed. If no project ledger can be read, it refuses
  (fails closed, `ledger_unavailable`).
- **Backend path (prepared for review, not applied; not part of this release):** a backend change adds `Ledger.global_total()`, which
  applies the same rule, and uses it only in the three budget checks (`LlmClient.check_budget`, `BudgetGuard.status`,
  `BudgetGuard.reserve`). `Ledger.total()` is unchanged, so experiment accounting such as `ledger_total_before_usd` keeps
  its meaning. Checked against backend commit 0df8bb4:
  - it applies cleanly to phase3-fix7 (`git apply --check`);
  - its 3 new tests pass;
  - 412 existing backend tests pass with and without the patch, and the same 9 tests fail both ways (they need `docs/` and
    data the scratch copy did not have);
  - on the real ledgers the patched backend computes $8.573330, identical to the Copilot side.
- **Until the patch is applied**, the backend's hard stop does not see Copilot spend ($0.021404). Interim control: no
  backend paid run without first running `reconcile_spend.py`, and no further Copilot paid calls (none were made).
