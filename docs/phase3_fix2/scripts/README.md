# How to reproduce the fix2 evidence

Run from the repository root with the local benchmark databases in `data/processed/`. Nothing here calls the API.

| Script | Writes to `docs/phase3_fix2/evidence/` |
|---|---|
| `offline_reevaluation.py` | `summary.json`, `deterministic_arms.json`, `recorded_ai_recheck.json`, `m5_arms.json` |
| `claim_disposition.py` | `claim_disposition.json` (24 confirmed claims) |
| `rejection_review.py` (after the first) | `rejection_review.json`, `additional_findings.json` |
| `live_cost_estimate.py` | `live_cost_estimate.json` (ESTIMATED) |

The defect tests can be run against the historical rules, where they must fail:
`MFA_TEST_RULESET=fix1 pytest tests/investigation/test_fix2_rules.py`
