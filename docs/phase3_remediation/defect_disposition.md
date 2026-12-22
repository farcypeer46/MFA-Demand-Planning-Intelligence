# Phase 3 defect disposition (P3-01..P3-33 and reviewer items 1-16)

Source register: `docs/MFA_Phase3_Evidence_Package.md` (the original Phase 3 audit; unchanged). Tests named here are
in `tests/governance_controls/test_phase3_remediation.py` (G) and `tests/investigation/` (I). Status labels: FIXED
(code changed, regression test passes), ISOLATED (kept as a secondary capability, kept out of the primary workflow),
DOCUMENTED (known limitation, stated where results are reported), DEFERRED (scheduled for a later phase), PENDING
HUMAN REVIEW. Nothing was dropped because the architecture changed.

## A. Original register

| ID | Sev. | Original problem | Root cause | Correction or isolation | Regression test | Status | Remaining limitation |
|---|---|---|---|---|---|---|---|
| P3-01 | HIGH | Quote checked for existence, not for its record, field or value | Substring test on the whole email | Item quote naming another real item rejected; states must be named in their quote; date and discount quotes must sit in lines of this item (`bound_to_item`) | G `test_p301_*` (3) | FIXED | Binding is line-based; one sentence naming two items stays ambiguous and is allowed |
| P3-02 | HIGH | `action` (cancel or revise) never verified | No action quote in the schema check | Cancel or revise needs a verbatim action quote with a cancel/revise keyword, bound to the item; otherwise unusable and sent to review | G `test_p302_*` | FIXED | Keyword list is English and finite |
| P3-03 | HIGH | 2% supported by a quote of 20% | `str(int(d)) in quote` | Percent numbers parsed from the quote, +/- 1 pp | G `test_p303_*` | FIXED | - |
| P3-04 | HIGH | Year-end dates truncated | Year shift applied to the extracted date | Candidate dates of the quote for year and year + 1; the extracted date is never shifted | G `test_p304_*` | FIXED | - |
| P3-05 | HIGH | Unusable records silently dropped | No review route | `review_queue` lists every unplaceable event with a reason; the cycle reports `routed_to_review` | G `test_p302_*`, `test_p305_*` | FIXED | The planner review screen itself is Phase 4 (Excel Promo Inbox shows the queue) |
| P3-06 | HIGH | Email-only revision keeps both starts (double lift) | Key included the start week | Live email promotions per item x region; a revise or cancel retires the earlier email's start with a reconcile cancel record (`email_revises_email`, `email_cancels_email`) | G `test_p306_*` | FIXED | Window = registered reconciliation window |
| P3-07 | HIGH | Evaluation emails are template-generated; docs implied Claude generation | Generator built from templates only | Labeled SYNTHETIC-TEMPLATE everywhere; README now says the Signal results measure template recall (P3-09 edit); the email workflow is a secondary isolated capability (ADR-028); no regeneration (reviewer instruction) | n/a (documentation) | DOCUMENTED / ISOLATED | No real-email evidence beyond the 12 public announcements |
| P3-08 | HIGH | Gold labels contain facts not stated in the text (27/159 dev end dates) | Generator wrote calendar facts into the key | Not regenerated (reviewer instruction). The offline regression baseline is labeled as using this key; results quoting end-date accuracy carry the caveat | n/a | DOCUMENTED | End-date accuracy and hallucination on end dates are overstated by the key; a stated-facts-only gold audit is listed in section W |
| P3-09 | HIGH | Raw headline hid that regex hallucinates less after verification | Reporting choice | README shows raw and verified for both systems (agent 9.4% -> 5.0%, regex 14.9% -> 2.0%, from `reports/eval_results_test.json`) | n/a (documentation) | FIXED | Historical v1 report kept unchanged (integrity rule) |
| P3-10 | HIGH | Forecast ablations C, E, F missing | Not built | Not part of the approved Phase 3 scope (ADR-028 moved the primary AI use case to investigation). No Claude forecasting value is claimed | n/a | DEFERRED / NOT SUPPORTED | Claude's forecasting value remains unmeasured |
| P3-11 | HIGH | Root-Cause Agent forced to one cause, no abstention | Schema without abstention | Primary workflow (investigation) has `insufficient_evidence`, `conflicting_evidence`, `evidence_sufficient` and abstain actions; verification rejects inconsistent abstention. Legacy Root-Cause Agent kept as a secondary historical capability | I `test_consistency_checks`, `test_insufficient_case_abstains` | FIXED (primary) / ISOLATED (legacy) | Legacy agent's historical results unchanged |
| P3-12 | HIGH | Constant `citation_validity_after_gate = 1.0` | Hard-coded value | Measured on passed findings; full-population accuracy, blocked share, blocked-but-correct | G `test_p312_*` | FIXED | Historical v1 report keeps its published number (labeled HISTORICAL) |
| P3-13 | HIGH | Citation value accepted from any cell; x100 always allowed | No identity check | `CitationIdentity` (item, region, week window); bare aggregates need an identity filter; x100 only for a written percent of a ratio <= 1. The investigation layer uses full identity records instead of SQL | G `test_p313_*` (2), I `test_wrong_identity_or_value_is_rejected` | FIXED | Legacy path identity is item/region/window, not every column |
| P3-14 | HIGH | Production cycle loaded frozen test emails and answer key | `SPLITS` included test | `OPERATIONAL_SPLITS = (dev, cycle)`; `FrozenSplitAccess` unless `allow_frozen` (eval-final only) | G `test_p314_*` | FIXED | - |
| P3-15 | MEDIUM | Cache reused after a prompt change | Cache keyed by model only | `.meta.json` sidecar (model, prompt version and hash, schema hash, effort); mismatch refuses reuse | G `test_p315_*` | FIXED | Pre-existing caches are `legacy` (reused, flagged) |
| P3-16 | MEDIUM | No eval-regression gate | Never built | `reports/eval_baseline.json` + `offline_dev_metrics` recorded replay; CI test fails on a drop in F1 or a rise in hallucination | G `test_p316_*` | FIXED | Dev inbox only (template text) |
| P3-17 | MEDIUM | Served model not logged; dirty historical manifests | Logging gap | `CallMeta.served_model`; ledger uses the served model; agent records `served_models` and `model_switched`; manifests record full git state | I `test_sonnet_uses_server_side_fallback_*` | FIXED (new runs) / DOCUMENTED (history) | Historical frozen run stays `8edb904-dirty` (dev-grade evidence) |
| P3-18 | MEDIUM | SQL text and traces not stored | Prompt-hash logging | `VerifiedFinding.queries` and `trace_sha256`; investigation stores every structured step and tool call | I agent tests cover stored steps; no dedicated test for the legacy `trace_sha256` | FIXED | Audit-chain head anchoring is Phase 4 |
| P3-19 | MEDIUM | Verified metrics without one-to-one matching; 0.0 on empty denominators | Scoring shortcut | One-to-one `matched_v`, NaN on empty denominators, denominators reported | Exercised by G `test_p316_*` (replay through `score`); no dedicated assertion | FIXED | A dedicated one-to-one test is a cheap follow-up |
| P3-20 | MEDIUM | Email could close its delimiter | No escaping | `escape_delimiters`; quote binding stays the main defense | G `test_p320_*` | FIXED | Keyword filter for instruction lines is heuristic |
| P3-21 | MEDIUM | Tier 0 applies directly to the consensus; group rule never fires | Design | ADR-003 amendment 3: draft consensus + named publish, group rule | n/a | DEFERRED (Phase 4) | Stated in the demo |
| P3-22 | MEDIUM | Same-week source priority over timestamps | Tie rule | Knowledge order by the actual date within the week (D20, earlier remediation) | `tests/unit/test_promo_revision_order.py` | FIXED (earlier) | - |
| P3-23 | MEDIUM | Usefulness 0/20 rated; real-announcement labels unchecked | Owner time | Investigation human workbook (27 cases) and annotation guide delivered; ratings not filled | n/a | PENDING HUMAN REVIEW | Single rater = exploratory |
| P3-24 | MEDIUM | Root-Cause Agent added reviews without accuracy gain | No abstention | Primary workflow default is Arm B (deterministic) until an AI arm passes the registered adoption rule (15.8) | I harness test | ISOLATED | - |
| P3-25 | MEDIUM | Excel formula injection | No escaping | `set_text_safe`: leading `= + - @` stored as text with quote prefix | G `test_p325_*` | FIXED | - |
| P3-26 | MEDIUM | No repeat runs; variance unknown | Single runs | Live plan is one run per arm; the dependence-aware paired interval is reported; run-to-run spread not measured | n/a | DOCUMENTED | Model choice could flip on repeats |
| P3-27 | MEDIUM | Budget check without estimate or lock | Simple guard | `BudgetGuard`: fcntl-locked reservations, estimate before every call, stale-reservation expiry; limit = hard stop - $1 margin | I `test_concurrent_reservations_never_overspend`, `test_stale_*`, `test_budget_limits_*` | FIXED | Single machine (file lock) |
| P3-28 | LOW | 90%+ range rule untested | Test design | Test with a 95% quote | G `test_p328_*` | FIXED | - |
| P3-29 | LOW | `getvariable` allowed | Deny-list gap | `getvariable`, `setvariable` denied | G `test_p329_*` | FIXED | - |
| P3-30 | LOW | Unused `confidence`, ordered case ids, ledger tags | Cosmetic | Investigation layer uses content-hash ids and typed statuses | n/a | DOCUMENTED | Legacy cosmetics unchanged |
| P3-31 | LOW | Prompt contradictions in the legacy prompt | Prompt drift | New investigation prompts (`investigation/v1`, `investigation_fixed_context/v1`) written without them; legacy prompt unchanged (versioned history) | n/a | DOCUMENTED | - |
| P3-32 | OPP. | Batch API unused | - | Arm C is single-turn and could use batches; the live plan uses the standard API for comparable latency | n/a | DOCUMENTED | Up to 50% saving on C not taken |
| P3-33 | OPP. | Show "AI made a mistake, the system stopped it" | - | Demo can show the arm B v1.0 abstention bug caught by verification (4/60) and an AI fallback card | n/a | DOCUMENTED | - |

## B. Reviewer items 1-16

| # | Item | Where handled | Status |
|---|---|---|---|
| 1 | Incorrect product-to-quote attribution | P3-01 | FIXED |
| 2 | Fabricated cancellations | P3-02, P3-05 | FIXED |
| 3 | 2% matching 20% | P3-03 | FIXED |
| 4 | Year-boundary dates | P3-04 | FIXED |
| 5 | Incorrect answer-key assumptions | P3-08 | DOCUMENTED (no regeneration allowed) |
| 6 | Unsupported promotional end dates | P3-08 (key), P3-01 (end-date quote binding) | DOCUMENTED (key) / FIXED (verifier) |
| 7 | Citation values matching unrelated rows | P3-13; investigation re-execution by evidence id | FIXED |
| 8 | Wrong product, store, date or period citations | `verification.check_record`: dataset, case, product, location, period, origin | FIXED (I `test_wrong_identity_or_value_is_rejected`) |
| 9 | Wrong metric or unit | `unknown_metric`, `wrong_unit`; FRN has no usd or physical units | FIXED (I tests) |
| 10 | Frozen test emails in operational cycles | P3-14 | FIXED |
| 11 | Frozen answer keys | P3-14 (`load_inbox` guard) | FIXED |
| 12 | Unverified causal statements | Free text may contain no digits and no causal verbs; repaired by deterministic rendering; cards say "none is an established cause" | FIXED (I `test_free_text_*`) |
| 13 | Forced root-cause classification | P3-11 | FIXED (primary) / ISOLATED (legacy) |
| 14 | Budget enforcement and concurrency | P3-27 | FIXED |
| 15 | Misleading historical documentation | P3-07, P3-09; ETS wording per the Gate 3 decision | FIXED / DOCUMENTED |
| 16 | Inconsistent evaluation metrics | P3-12, P3-19 | FIXED |

## C. Found during this remediation

| ID | Problem | Found by | Correction | Test | Status |
|---|---|---|---|---|---|
| R-01 | Arm B v1.0 recommended an adjustment review with `evidence_sufficient = False` (4/60 evaluation cases) | Its own verification (`abstention_inconsistent`) | Arm B v1.1: adjustment only on sufficient evidence, availability checked first; v1.0 results kept in `deterministic_arms_results_armB_v1.0.json` | I `test_arms_pass_verification_on_planted_cases` | FIXED |
| R-02 | A rejected AI output was scored on its own (rejected) action instead of the arm B fallback the planner would see | Code review while building the live scorer | Outcome of the fallback decision; raw AI outcome kept separately | I `test_agent_rejected_output_falls_back_to_arm_b`, harness test | FIXED |
| R-03 | Opening a database of the other context raised an untyped error | M5 tests | Typed refusal in `frn_open` and `m5_open` | I `test_m5_open_refuses_*`, `test_frn_open_refuses_*` | FIXED |
| R-04 | Live command accepted any `--model` | Review against 15.3 | Only the dry-run-rule model; a completed live run cannot be repeated by accident | n/a (refusal path) | FIXED |
| R-05 | Investigation commands printed nothing (the console is quiet unless enabled) | Running the runbook commands | Commands enable the console before printing | Manual run (card and live refusal message shown) | FIXED |
