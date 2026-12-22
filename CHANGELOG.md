# Changelog

## [1.0.0-rc.1] - unreleased
### First repository release (release candidate)
- Public repository layout: release README, architecture, model card, demonstration guide, data distribution notes,
  security policy, contribution rules and citation metadata.
- CI split into backend, end-to-end smoke (SYNTHETIC data), UI and documentation-link jobs, with read-only permissions.
- `requirements.txt` exported from `uv.lock` for pip users; `uv sync --frozen` remains the supported install path.
- The Streamlit workspace (`ui/`) is included with its tests, in its final desktop layout: Overview as the opening
  page, Demand Review, AI Investigation, Decision Center, Investigation Library, About & Methodology and Help.
- Planning Copilot (`ui/copilot/`): questions answered by deterministic tools on the loaded planning data, with an
  optional Claude interpretation and explanation layer (off by default, `MFA_COPILOT_LIVE=1`), figure-level
  verification, spend limits checked against all ledgers before each call, and fallback to code-calculated answers.
- Investigation ruleset fix7 (ADR-045, evaluation plan v2.13) is the default; UI export contract 1.1 remains the
  default and contract 1.2 is available as an opt-in candidate. Missing-information text no longer names an evidence
  state as a hypothesis (fix7 correction P1).
- The UI shows the contract 1.2 investigation fields when a 1.2 export is loaded (a card that conflicts with its
  investigation reads "UNRESOLVED" and is not a recommendation); exception rank is the position among listed
  exceptions on every page; the data package builder copies every file its export manifest lists.
- Hosted demonstration guide for Streamlit Community Cloud (`docs/DEPLOYMENT.md`); the committed Streamlit settings
  set no server address or port, and the hosted app is offline unless secrets are added.
- SYNTHETIC demonstration package (ADR-047, `make demo-package`): 50 listed exceptions with independent product ids
  (`SYN-HB-NNNN`, `SYN-HH-NNNN`), rule-based investigations, a Track B practice scenario and FreshRetailNet benchmark
  rows. Shipped as `ui/demo_bundle/`; every planning page labels it as synthetic.
- Individual M5 observations are not distributed: promotion signal sets, item-level reports and per-case evidence are
  withheld and item-level lines redacted (`docs/DATA_DISTRIBUTION.md` section 6). Aggregate results are kept. The
  evaluation regression gate skips only in the public release (`PUBLIC_RELEASE` marker) when that set is absent.
- Recorded AI demonstrations re-checked offline with the current verifier 2.5
  (`docs/phase3_fix7/scripts/recheck_demo_package.py`); all four are withheld and show the rule-based result. The
  verifier 2.4 package is kept. The Investigation Library names each investigator and shows the checks now and when
  recorded.
- About & Methodology reads the development forecast evidence from the data package and shows the registered AI
  evaluation summary (`docs/phase3_armd/eval/armd_scores.json`: 48 of 60 and 40 of 60 passed automated verification).
- Public retailer announcements stored as original factual summaries with source URLs.
- README, architecture diagram (original SVG), screenshots and a demonstration GIF captured from the running
  workspace on the SYNTHETIC package.
- Private demonstration notes, blinded human-evaluation files, AI-assistant instructions, internal pre-release audits,
  and an unapproved Copilot amendment and backend patch awaiting review are not included. History starts from a sanitized snapshot.

## [Unreleased] - 2026-12-21
### Integration 4.1 candidate (local branch `integration-4.1`; not merged, not promoted)
- Phase 3 (`phase3-fix2` at `a059f46`) merged with `--no-ff`: versioned investigation rulesets fix1 to fix6, verifiers 1.0 to 2.4, prompts v1 to v7,
  recorded answers, evidence and the Phase 3 cost ledger. The investigation default becomes ruleset `fix6` (verifier 2.4). Gate 4 stays FIX.
- Backend compatibility: current verification of the recorded pilot answers read from the fix6 package (verifier 2.4; still 2 of 10 shown as AI);
  display names for the fix3 availability measures; arm descriptions corrected (arm C missed its criterion in the final pilot).
- Tests: the M5 regional comparison is now "ok" with two regions (BR-17, ADR-041); scenario 43 is reported BLOCKED, not failed, when the local
  FreshRetailNet benchmark is absent. No threshold, fixture or expected outcome was changed to make a test pass.
- Numbering: Phase 3 amendments renumbered ADR-040 to ADR-044 and plan v2.9 to v2.12 (mapping in handbook section 9). Plan header corrected
  (it still read 2.6 after v2.8). README results corrected for the stricter verifiers.
- The UI patch (`phase4_ui.patch`) is not applied; the UI contract stays 1.1.

### Phase 4 business acceptance (ADR-039)
- Exception reviews (no change, information required, escalate) with name, role, reason and audit record; new columns in the workbook.
- Publishing with unfinished work needs an explicit acknowledgement; the counts are stored with the release.
- Advice for one-way misses no longer says "normal variation"; contradictions between evidence and advice stop a cycle.
- Rule checks before a cycle: impossible settings stop it, rules the data cannot satisfy are stated (M5 peer comparison, season pace).
- Recorded AI answers need both the original and the current verification to be shown as AI (2 of 10 pilot answers).
- UI export contract 1.1 (additions only; `--contract 1.0` still available); planning database schema `planning-2`, upgraded by `mfa recover`.
- 50 business scenario tests, a tested business-rule matrix, exploratory alert and ranking diagnostics (plan v2.8). No threshold, ranking, approval limit or model changed.

### Phase 4 remediation (ADR-037)
- Planning database per track; statistical, draft, human-approved and published plan kept apart; release, reopen, undo.
- All-or-nothing changes: database, audit records and files together; `check-state` and `recover`.
- New planner workbook, planner menu and launchers; import checks every protected cell and lists each problem by row.
- Stable exception ids, approval groups, $25 conflict floor, group rule for > 20 items, order-independent automatic cap.
- Exposure against the draft plan with honest labels; signed, gross and absolute budget gap; missing prices never $0.
- Power BI-ready star schema (sales no longer counted seven times); UI export contract 1.0; separate FRN workbook.
- The cycle accepts only a compatible, clean release run. v1 cycle code moved to `planning_outputs/legacy/`, stale outputs to `reports/historical_v1/`.
- Removed: `mfa fixtures`, `approvals --approver`.
- Evaluation plan v2.6 (definitions only). CI enforces coverage floors and the eval regression gate.

## [Unreleased] - 2026-12-20
### Phase 0 remediation (Gate 1 reopened after the independent audit; documentation only)
- Requirements rewritten (handbook section 1): general vs unverified company assumptions, stakeholder matrix, demand concepts, demo vs deployment grain, current-state hypothesis, benefits with evidence needed, user stories, F13-F23, measurable NFRs, 7-column risk register, monthly-outlook assessment (not implemented).
- Evaluation plan v2 (`docs/MFA_Evaluation_Plan_v2_Revised.md`); plan v1 frozen, exact historical copies with checksums in `docs/evaluation_plan_history/`.
- Metrics: forecast uncertainty exposure (was "revenue at risk"), upward/downward exposure vs plan, forecast-cell approval rate (was "planner effort"), MAE, RMSSE, interval width, cycle service level; canonical budget proxy.
- ADR-003 amendment 3 (draft vs published consensus; group blast-radius rule) and ADR-012 (design baseline v2), design only.
- Gate 1 re-review: remediation report; requirements traceability matrix and reference register (handbook section 15).
- No code, config, model, report or frozen-test change; no LLM calls.
### Phase 0 reviewer decisions (2026-12-20; documentation only)
- Eval plan v2.1: FOODS eligibility and pre-registered holdout protocol (not run); three promotion concepts with earliest availability; directional ablation formulas and operational-value dimensions; manifest requirements moved to Phase 1.
- Handbook: ADR-011 amendment 1 and correction; forecast approval states S1-S4; positioning as an operational demand-review assistant (6-month horizon deferred); private-material policy; F24; reviewer-decision addendum.
- `docs/demo/` added to `.gitignore`; company name removed from committed text.
### Added
- Retailer promo calendar feed (ADR-010): config-driven adapter (`promo_sources.feeds` in `config/context.yaml`) with feed checks, no AI; SYNTHETIC calendar layout over REAL M5 temporary price cuts (`data/signals/feeds/`).
- Deterministic reconciliation of calendar and AI-read account-team emails (`mfa/reconcile.py`); conflicts go to the manager (Tier 2); email cancels remove the promo adjustment.
- Planner workbook: Summary, Promotions and Promo Inbox sheets; plain-language headers; source and reason on every Approvals row.
- Frozen-week hold (IMP-24, ADR-003 amendment 2): changes under $25 inside the frozen two weeks are held, not applied or escalated.
- `mfa verify-demo` (live number check), `mfa fixtures` (demo examples chosen by rule), `mfa real-announcements-eval` (12 real public announcements, labels pending owner check).
- Eval: promo intake section (feed checks, staleness, conflicts, promo weeks known by source); FVA split into + calendar and + emails; 7 new red-team checks (48 on development).
- Power BI scorecard sheets (`scorecard_accuracy`, `scorecard_fva`, `scorecard_inventory`, `scorecard_ai`).

### Changed
- Documentation merged into one `docs/HANDBOOK.md` (requirements, metrics, data, rules, model card, ADR-001..010, guides, gate reviews); project standards moved into `CLAUDE.md` Section 0; demo preparation moved to `docs/demo/`; `docs/eval_plan.md` stays separate.
- Gate 6 fixes: level-shift re-level removed (ADR-009); calibrated promo lift (ADR-008); $25 materiality floor (ADR-003 amendment 1).
- Frozen test run once (eval-final-20261220T070949Z); later changes are measured on development data only.

### Fixed (architecture audit, 2026-12-20; no reported metric changes, frozen test untouched)
- Approvals import: item, week and forecast values come from the stored proposals, not editable cells; decisions on auto-applied or held changes, invalid edited values, and unnamed Tier 2 approvals are refused (`make approvals ... APPROVER=name`).
- Approval gate: a change with an unknown planned price is never auto-applied or held (Tier 1, or Tier 2 if a Tier 2 rule applies).
- Kill switch: with agents disabled, only retailer calendar records feed the forecast.
- SQL guard: system and file functions (`getenv`, `current_setting`, `duckdb_*`, `pragma_*`, `file_*`, ...) rejected before execution.
- Reconciliation: an email that runs a promo the calendar had already cancelled is a conflict (Tier 2).
- One proposal per SKU-week in the cycle; email records with a date outside the calendar are dropped; audit-log docstring states the tail-truncation limit.

### Changed (promotion flag, ADR-011, 2026-12-20; development results re-measured, frozen test not re-run)
- `promo_flag` now marks temporary price reductions only (price returns to >= 95% of the reference within 2 weeks);
  the old rule is kept as `price_cut_flag`. The model, cycle and agents' views see promotions as known at their as-of
  week (no look-ahead). Promo calendar, emails and injected cases are unchanged (they use `price_cut_flag`).
- `make inspect`: readiness checks and a profile of the clean modeling table (`reports/MFA_Data_Inspection_Report.md`).

## [0.2.0] - 2026-12-19
### Added
- Layer 1 data pipeline (M5 adapter, hygiene contracts, stockout false zeros, promo flags, NPI), DuckDB with governed views cut at the as-of week.
- Forecast engine: baselines, planner proxy, LightGBM P10/P50/P90 with conformal calibration, rolling-origin backtest, champion selection.
- SIMULATED inventory translation: safety stock and (R,S) lost-sales simulation, tradeoff curve.
- Signal Agent and Root-Cause Agent (Messages API loop), verification gate (quotes, SQL guard, citations), prompt-injection defense in code.
- Monthly cycle: $-ranked exceptions, tiered approval gate, audit hash chain, planner workbook, Power BI workbook, S&OP one-pager, IBP-style export, planner_decisions feedback loop.
- Eval harness: hygiene and false-zero injection, root-cause injected cases, signal scoring vs regex, red team, gated-adjustment FVA, spot checks.
- CLI, Makefile, CI, pre-commit; unit, guardrail and integration tests.

## [0.1.0] - 2026-12-19
### Added
- Phase 0: requirements, pre-registered eval plan, metrics, assumptions, ADR-001..007, config (Gate 1 PASS).
