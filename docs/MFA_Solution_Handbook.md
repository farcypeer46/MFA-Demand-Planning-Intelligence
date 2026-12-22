# MFA Handbook

Everything about the Monthly Forecast Assistant in one place: the problem, the data and rules, the model and AI
layer, how to run it, and every review gate. Rules for Claude Code live in `CLAUDE.md`; the pre-registered
evaluation plan v1 stays in [`docs/MFA_Evaluation_Plan_PreRegistered.md`](MFA_Evaluation_Plan_PreRegistered.md) (frozen 2026-12-20; exact historical copies with checksums in
`docs/evaluation_plan_history/`), and the revised plan v2 is [`docs/MFA_Evaluation_Plan_v2_Revised.md`](MFA_Evaluation_Plan_v2_Revised.md); both stay separate because run
manifests record their hashes. Generated results live in `reports/`.

## Contents

- **Part I. The problem and how success is measured**
  - [1. Requirements](#1-requirements)
  - [2. Metric definitions](#2-metric-definitions)
- **Part II. Data and business rules**
  - [3. Data dictionary](#3-data-dictionary)
  - [4. Data policy and security](#4-data-policy-and-security)
  - [5. Assumptions register](#5-assumptions-register)
  - [6. Business rules](#6-business-rules)
- **Part III. Model, AI and decisions**
  - [7. Model card](#7-model-card)
  - [8. What Claude Code built vs. what I designed and checked](#8-what-claude-code-built-vs-what-i-designed-and-checked)
  - [9. Decision records](#9-decision-records)
- **Part IV. Running it**
  - [10. User guide for demand planners](#10-user-guide-for-demand-planners)
  - [11. Runbook](#11-runbook)
  - [12. Power BI report spec](#12-power-bi-report-spec)
  - [13. Pilot plan](#13-pilot-plan)
- **Part V. Reviews**
  - [14. Gate reviews](#14-gate-reviews) (incl. Gate 1 re-review: Phase 0 remediation report)
  - [15. Requirements traceability and references](#15-requirements-traceability-and-references)

# Part I. The problem and how success is measured

## 1. Requirements

*Requirements: Monthly Forecast Assistant (MFA), design baseline v2*

Status: **Gate 1 reopened 2026-12-20 (Phase 0 remediation); design baseline v2 proposed for independent verification.**
The original Gate 1 text (PASS 2026-12-19) is kept in [Gate reviews](#14-gate-reviews). Owner: project author.
Reviewers: planning leader, AI/analytics lead. Status words used below: **Designed** (written down here), **Implemented**
(in code), **Validated** (measured evidence under the plan that applies). A requirement is never marked Validated because
its design changed.

### 1.1 Business problem

**General consumer-products planning challenges (widely described in planning practice, not specific to one company).**
In seasonal, promotion-driven businesses that sell through large retailers and e-commerce, demand planners commonly:
1. rebuild product x customer x week forecasts from system exports every cycle;
2. receive promotion information in several forms: structured retailer calendars and portals, and unstructured
   account-team messages that arrive late and change;
3. review many items with similar attention, instead of the few whose error is expensive;
4. change forecasts without measuring whether the changes improve accuracy (no forecast value add tracking);
5. report in units while Finance and leadership work in dollars, inventory and service.

Typical consequences are stockouts in the peak, excess and obsolete stock after it, and planner time spent preparing
data rather than deciding.

**Unverified assumptions about any specific adopter.** The case study is built for a seasonal, retailer-driven
consumer products manufacturer in general; no company is named in this repository. Nothing in this repository shows that this company's planners
work the way described above, use the tools assumed (Excel, Power BI, SAP IBP), receive promotions by email, or
experience the costs listed. These are **hypotheses to verify in discovery** (pilot week 0, section 1.5), not facts. The
size of the problem (hours, $, stockout rates) is unknown and is not claimed.

### 1.2 Users, decisions and stakeholder responsibilities

| User | Decision supported | Output |
|---|---|---|
| Demand planner | Which items to review this cycle; approve, reject or edit each proposed change; release the draft consensus | Excel workbook: Exceptions, Approvals, Promotions |
| Planning manager | Approve escalated (Tier 2) changes; judge whether process steps add value | Excel Approvals (Tier 2); Power BI Accuracy and Risk |
| Planning leader / S&OP | Where demand uncertainty is largest in $, how far the forecast is from the budget proxy | One-page summary; Power BI Budget Gap and Inventory (SIMULATED) |
| Sales / Marketing | Confirm promotions and level changes | Promotions sheet; one-page summary |
| Finance | Read the demand view in $ and the gap to the budget proxy | One-page summary in units and $ |

**Stakeholder responsibility matrix (proposed; not validated with a real organization).**
R = responsible, A = accountable, C = consulted, I = informed.

| Activity | Demand Planning | Supply Planning | Sales | Marketing | Finance | Operations | Planning Leadership | Data/IT |
|---|---|---|---|---|---|---|---|---|
| Load and validate source data | C | I | | | | | I | R/A |
| Maintain retailer promo calendar feed and item crosswalk | A | | R | C | | | | R |
| Forward account-team promotion messages | I | | R/A | C | | | | |
| Review statistical forecast and ranked exceptions | R/A | I | C | C | | | I | |
| Approve Tier 1 changes | R/A | | C | C | | | | |
| Approve Tier 2 changes | R | I | C | C | | | A | |
| Release (publish) the consensus demand plan | R | I | C | C | I | I | A | |
| Build the constrained supply plan from consensus demand (out of scope) | C | R/A | | | | C | I | |
| Budget-gap review | C | | C | | R | | A | |
| Change approval thresholds (`policy.yaml`) | R | C | | | C | | A | C |
| Promote a challenger model | R | I | | | | | A | C |
| Kill switch for AI proposals | R | | | | | | A | C |
| Audit-log verification and monitoring alerts | R | | | | | | I | A |

**Three demand plans, kept distinct.**
- **Unconstrained demand:** what customers would have bought with unlimited supply. In M5 it is an *estimate*
  (`unconstrained_units` = POS plus stockout imputation).
- **Consensus demand:** the demand plan agreed in the demand review (statistical forecast + verified promotions +
  approved adjustments). MFA produces a *draft* consensus for one retailer's POS view; it is not a cross-functional S&OP
  consensus.
- **Constrained supply plan:** what supply can deliver given capacity, inventory and lead times. Produced in the supply
  review. **Out of scope.**

### 1.3 Data concepts and planning grain

| Concept | Definition | In M5? | Used as |
|---|---|---|---|
| Retail POS sales | Units scanned at the retailer's registers | **Yes** (store x item x day) | Primary observed outcome (eval plan v2 section 3) |
| Actual consumer demand | What shoppers wanted, including lost sales | No (never observed) | n/a |
| Estimated unconstrained demand | POS plus a statistical estimate of sales lost to stockouts | Derived (A5, A24) | Secondary target; planning input |
| Retailer purchase orders | What the retailer orders from the manufacturer (sell-in) | No | Not modeled |
| Manufacturer shipments | What the manufacturer ships | No | Not modeled; OTIF impossible |

**Grain.**
- *Demonstration grain:* item x state x Walmart week. State is a regional grouping of 10 stores of **one retailer**. It
  is **not** a customer: all three states belong to the same retailer (ADR-001, A1).
- *Proposed manufacturer deployment grain:* SKU x ship-to customer (retailer account) x ship-from location x week for
  operations, aggregated to product family x customer x month for S&OP. The demand signal there would be shipments or
  orders, with retailer POS as a leading indicator. Moving to it needs the adapter (`mfa/ingestion/adapters/`) and the
  configuration in `config/planning_model.yaml`; it is **Designed only**.

### 1.4 Workflow: current-state hypothesis and proposed

**Current-state hypothesis (general practice; not observed at any specific company).** Each cycle the planner exports
history; builds a forecast in Excel (often last year x growth, plus a promo uplift: the "planner proxy", A8); re-keys
promotions from calendars and emails; reviews items broadly; adjusts; reports units. Time per step is unknown.

**Proposed workflow (Implemented in the demo except where marked).**
1. Data load and checks; stockout zeros flagged.
2. Retailer calendar loaded by code; account-team emails read by the Signal Agent; each field verified by quote;
   conflicts routed to the manager.
3. Statistical forecast and signal-adjusted forecast; the difference is a proposed change.
4. Exceptions screened by rules and ranked by forecast uncertainty exposure $; top N diagnosed (cause, rule-table
   action, cited evidence).
5. Proposals tiered. Tier 0 changes apply to the **draft** consensus only; Tier 1/2 need a person.
6. **Release:** the planner explicitly authorizes publication of the consensus (implemented 2026-12-21, ADR-037).
7. Decisions re-imported, logged and hash-chained; FVA tracked next cycle.

### 1.5 Expected benefits and the evidence needed

| # | Expected benefit | Evidence available now | Evidence needed to verify |
|---|---|---|---|
| B1 | Less time turning promotions into forecast inputs | None (no timing data) | Productivity experiment T1 (eval plan v2 section 8), Phase B with planners |
| B2 | Fewer items need human attention | Forecast-cell approval rate 27 / 38,688 = 0.07% (one cycle) plus 50 exceptions listed; HISTORICAL, measures routing, not time | Experiment T2/T3; pilot weeks 3-6 |
| B3 | Forecast more accurate than the current process | Backtest vs the *assumed* planner proxy (HISTORICAL WAPE 23.86% vs 42.16%) | Shadow comparison against the real current process (pilot weeks 1-2) |
| B4 | Demand risk visible in $ | Exposure metrics computed (section 2) | Usefulness ratings (not yet done); planner feedback in UAT |
| B5 | Less inventory for the same service | SIMULATED only (HISTORICAL: fill 96.0% at $197,973 vs 93.0% at $329,099) | Matched-fill-rate simulation (eval plan v2 section 7); real inventory data in a pilot |
| B6 | Changes traceable and reversible | Audit-verify and rollback tests (Gate 5) | UAT-09/10 |

Discovery questions for pilot week 0: Which promotion sources exist, and in what share? Which tools are used? How long
does each step take today? At what grain and cadence is demand released to supply?

### 1.6 Scope and horizon

**Positioning.** MFA is an **operational demand planning assistant** for the **demand review** stage of S&OP: a
1-8 week forecast, ranked exceptions, verified promotion intake, and a planner-approved draft consensus. It is not an
annual budgeting tool, a full S&OP or IBP system, or a production or supply planning tool, and makes no such claims.

**In scope (case study).** M5 HOBBIES and HOUSEHOLD (real POS); the operational **1-8 week** forecast with P10/P90;
hygiene, stockout estimate, promotion flags (ADR-011), NPI; baselines and planner proxy; Signal and Root-Cause agents
with verification; tiered approvals, audit, rollback, kill switch; Excel, Power BI workbook, one-pager, IBP-style export;
SIMULATED inventory translation; budget-gap bridge against a **budget proxy**; drift monitoring.

**Monthly outlook up to 6 months: assessed, not implemented (needs approval).**

| Option | What | Effort (estimate) | Evaluation needed | Business value |
|---|---|---|---|---|
| M0 | Keep 8 weeks only | 0 | n/a | Operational demand review only; no supply-review horizon |
| M1 | Sum weekly h1-8 into months | < 0.5 day | Same backtest | Covers about 2 months only; does not meet the 6-month need |
| M2 | Separate monthly model at category x state (or item x state) x month, h = 1-6; seasonal naive, ETS/ARIMA, planner proxy as baselines | 1.5-2 days | Monthly rolling origin (>= 12 origins), WAPE/bias/coverage by month; no unseen months remain, so retrospective only | Supports supply review and a model-based budget view; aggregate level is where monthly accuracy is achievable |
| M3 | Extend the global LightGBM to h = 26 weeks | 3-4 days | Weekly backtest at long lags | Item-level long-horizon accuracy degrades; heavy compute |

**Decision (reviewer, 2026-12-20): deferred.** The six-month outlook is an optional future extension (M2 would be the
starting option); it is not implemented and not part of plan v2. **No claim is made about monthly S&OP, annual
budgeting or production planning capability.** The budget-gap view compares the 8-week forecast plus actuals with a
budget proxy (A9), as an illustration of the workflow, not with a finance-approved budget.

**Out of scope.** Supply optimization and constrained supply plans; actual SAP integration (the IBP export is a layout
template; the adapter is a stub); OTIF (no orders or shipments); real inventory; real retailer emails; real planner
overrides; product transitions; custom UI or servers.

### 1.7 User stories

| ID | Story | Acceptance criteria (testable) | Req |
|---|---|---|---|
| US-01 | As a demand planner, I want promotions from the retailer calendar and account-team emails turned into one reconciled list, so I don't re-key them | Every record shows its source, quote (emails) and known-from week; conflicts are Tier 2; record F1 on dev >= regex baseline | F6 |
| US-02 | As a planner, I want a short list of items ranked by $ exposure, so I review the risky ones first | Exceptions sheet sorted by exposure $; up/down split shown; top N configurable | F7 |
| US-03 | As a planner, I want each exception to carry a cause, a rule-table action and cited numbers, so I can check it quickly | Every number in a shown finding re-verifies; unverified findings are marked; `insufficient_evidence` possible (Phase 3) | F8, F18 |
| US-04 | As a planner, I want small immaterial changes applied to a draft automatically, but nothing published without me | Tier 0 changes appear in the draft with audit ids; publication requires a named authorizer; without it the published plan is unchanged | F9, F13 |
| US-05 | As a planning manager, I want big, conflicting or group-wide changes escalated to me | Tier 2 rules fire on > 25%, > $5,000, conflicts, frozen weeks, and a common-source group > 20 SKUs (Phase 4) | F9, F14 |
| US-06 | As a planner, I want to undo any applied change | Rollback by audit id restores the before value; audit chain verifies | F10 |
| US-07 | As a planning leader, I want accuracy, bias and FVA by step and segment | Report shows WAPE, bias, FVA vs every baseline, by segment and lag, on identical cohorts | F4, F5, F16 |
| US-08 | As Finance, I want the forecast-vs-budget-proxy gap in $ by cause | Gap bridge by category, state, quarter; labeled "budget proxy" | F11 |
| US-09 | As a planning leader, I want inventory consequences compared at the same service level | Inventory $ at matched achieved fill rate; labeled SIMULATED | F12, F19 |
| US-10 | As an AI/analytics lead, I want proof that Claude adds value beyond simpler methods | Ablation contrast D - C and the R1/R2/R3 comparison reported with intervals | F17, F18 |

### 1.8 Functional requirements

F1-F12 are the original requirements (Gate 1, 2026-12-19). F13-F23 were added by the Phase 0 remediation. Status and
traceability: [Requirements traceability](#15-requirements-traceability-and-references).

| ID | Requirement | Acceptance |
|---|---|---|
| F1 | One command builds processed data from raw M5 | `make data` reproduces processed tables with identical logical content (equal `exact` logical table hashes, ADR-013) on fixed inputs. *Clarified 2026-12-20: byte-identical DuckDB files are not required; DuckDB file bytes differ between correct builds* |
| F2 | Ingestion validation fails loudly on contract violations | pandera contract tests; planted-defect recall 100% |
| F3 | Stockout zero runs are detected and imputed into `unconstrained_units` | Masking eval reported (P/R, imputation WAPE) |
| F4 | Forecast item x state x week, h = 1-8, with P10/P90 | Backtest per the evaluation plan in force |
| F5 | Champion beats seasonal naive and the planner proxy on WAPE | v1 pass bar (HISTORICAL); v2 rules for revised results |
| F6 | Promotion records (calendar + verified emails) feed the forecast | Signal eval; FVA "+ signals" reported |
| F7 | Exceptions ranked by forecast uncertainty exposure $, with upward/downward split | Unit tests on $ math |
| F8 | Root cause + rule-table action + evidence for top-N exceptions; every number re-verified | Citation validity 100% after the gate |
| F9 | Every proposed change is tiered; planner decisions are re-imported and logged | Round-trip integration test |
| F10 | Audit log is tamper-evident; rollback by audit id | `audit-verify` detects edits; rollback test |
| F11 | Outputs: Excel, Power BI workbook and report, one-page summary, IBP-style export, budget-proxy gap | Golden-file test (Excel); Power BI pages built |
| F12 | Inventory translation (SIMULATED) | Hand-computed unit tests; tradeoff curve |
| F13 | Tier 0 changes affect only the draft consensus; publication needs explicit named authorization | Integration test: no published change without an authorization record |
| F14 | Group blast-radius rule: proposals sharing one source (promotion record, email, event, aggregate adjustment) escalate together when they touch > 20 SKUs | Unit and red-team tests |
| F15 | Exposure metrics renamed (forecast uncertainty exposure) and split into upward/downward exposure vs the selected plan | Column names, labels and unit tests updated |
| F16 | Evaluation on observed POS (primary) and estimated demand (secondary), identical cohorts, information-set tags | Report tables print cohort size and information set |
| F17 | Forecast ablations A-F | Report section with contrasts and intervals |
| F18 | Root-cause R1/R2/R3 comparison with an abstention label | Report section on one case set |
| F19 | Inventory comparison at matched achieved fill rate; CSL and fill rate both reported | Report section |
| F20 | Complete run manifests and reproducibility (eval plan v2 section 10); **moved to Phase 1** | Manifest test; operational before any revised forecasting, backtesting or AI evaluation |
| F21 | Manual vs assisted productivity experiment | Protocol run; Phase A and B results reported separately |
| F22 | Lightweight UAT on all mandatory planner tasks | UAT log with pass/fail per case (section 13) |
| F23 | Monthly outlook up to 6 months (option M2) | **Deferred** by the reviewer (2026-12-20); optional future extension |
| F24 | Promotion concepts are origin-safe: `price_cut_observed`, `promo_confirmed_historical` (a proxy) and `promo_planned` are each used only from their earliest legitimate availability | Mandatory origin-safe tests OS-1..OS-7 (ADR-011 amendment 1) pass; **Phase 1 acceptance criterion** |

### 1.9 Non-functional requirements (measurable)

| ID | Requirement | Measure | Status |
|---|---|---|---|
| NFR-1 Runtime | Full monthly cycle <= 10 minutes on the reference laptop (10 cores, 16 GB) | Duration = finished_utc - started_utc in each run manifest | Implemented; last measured 166-181 s with agents (Gate 5) |
| NFR-2 Cost | Cumulative LLM spend <= $18 hard stop of $20; owner approval for any run estimated > $2; per-cycle AI cost <= $1.00 | `reports/MFA_LLM_Cost_Ledger.csv` | Implemented; current total in `reports/MFA_LLM_Cost_Ledger.csv` |
| NFR-3 Reproducibility | From a manifest with a clean commit, data hashes, config hash and lockfile, `make data` reproduces processed tables byte-identically, and statistical metrics reproduce to 1e-9; LLM steps reproduce from cached responses | Re-run comparison | Partly: two release rebuilds of the real data (`data-20261221T031143850564Z-a31ec8`, `data-20261221T031221210849Z-3f892c`) give identical logical hashes for all 13 tables (ADR-013: logical content, not file bytes); signals rebuild from recorded extractions with 0 model calls. **Frozen run not reproducible** (dirty tree, no data hash; HISTORICAL) |
| NFR-4 Failure recovery | A failed step leaves no partial output (atomic writes); agent failure means statistical forecast plus "needs planner review"; re-running a step is idempotent | Failure-injection tests | Implemented; failure injected at 8 stages (`tests/planning/test_governance_and_recovery.py`) |
| NFR-5 Security | No secrets in the repository or prompts; only curated fields leave the machine; keys in environment only; rotate any key exposed in chat | pre-commit secret block; data-policy review | Implemented; **open action:** rotate the Anthropic key; revoke the OpenAI key pasted earlier |
| NFR-6 Auditability | 100% of applied, held and escalated changes are in the hash chain; `audit-verify` passes; every reported number traces to a run id | Audit tests; claim-to-evidence check | Implemented |
| NFR-7 Manifest completeness | Every data/backtest/eval/cycle/experiment manifest records the 9 fields of eval plan v2 section 10; evidence only from clean commits | Manifest unit test | Implemented (Phase 1 remediation, ADR-013): every run kind writes a running/completed/failed manifest with the 9 fields; release mode refuses a dirty tree; `tests/unit/test_manifest.py` (11 tests). Runs before 2026-12-20 remain incomplete (HISTORICAL) |

### 1.10 Risk register

Likelihood and residual: H/M/L. Owner is a role.

| ID | Risk | Impact | Likelihood | Owner | Mitigation | Residual | Required action |
|---|---|---|---|---|---|---|---|
| R1 | Synthetic emails overstate Signal Agent accuracy | Overstated AI value | M | Analytics owner | Different generator and extractor models; hard cases; 12 real announcements | M | Owner checks real-announcement labels; report both sets |
| R2 | Leakage in features or safety-stock sigma | Inflated accuracy | L | Analytics owner | Origin-safe features; as-of promotion flags (ADR-011); leakage tests | L | Keep tests in CI |
| R3 | Promotion information treated as earlier or cleaner than reality (hindsight) | Overstated signal value | H | Analytics owner | ADR-004; dated records; hindsight caveat (eval plan v2 6.1) | M | Report arms A-F with the caveat |
| R4 | POS is not shipments; state is not a customer | Domain mismatch | H | Analytics owner | Stated in 1.3; deployment grain designed | M | Validate grain in discovery |
| R5 | Intermittent series dominate | Low item accuracy | H | Analytics owner | Segment reporting; Croston/TSB; scaled errors | M | Report RMSSE by segment |
| R6 | Frozen-run results not exactly reproducible (dirty tree, no data hash, later code changes) | Results cannot be re-derived bit for bit | **Realized** | Analytics owner | Outputs preserved and checksummed (remediation report) | M | Clean-commit manifests (F20) before any new claim |
| R7 | Mixed artifacts after ADR-011 (dev report and cycle outputs stale) | Inconsistent numbers in the demo | **Realized**, contained | Analytics owner | The cycle refuses incompatible evidence; stale files moved to `reports/historical_v1/`; vintage index (15.1) | L | none |
| R8 | LLM cost overrun | Budget breach | L | Analytics owner | Ledger, hard stop, cached extractions | L | none |
| R9 | AI value not separated from data value | Misleading AI claim | H | Analytics owner | Ablations A-F | M | Implement F17 (Phase 3) |
| R10 | Root-Cause Agent less accurate than rules (HISTORICAL 60.0% vs 65.7%) | Planner misled | H | Analytics owner | Rules stay default; side-by-side; R1/R2/R3 with abstention | M | Implement F18 (Phase 3) |
| R11 | Tier 0 auto-apply read as removing planner control | Trust, governance | M | Planning manager | Draft-only Tier 0 plus explicit release (F13) | L | Done 2026-12-21 (ADR-037) |
| R12 | Misnamed $ metric read as lost revenue | Wrong decisions | M | Analytics owner | Renamed exposure metrics (section 2) | L | Done 2026-12-21 (ADR-037) |
| R13 | Benefits claimed without user evidence | Credibility | H | Analytics owner | Experiment and UAT designs (F21, F22); pilot planned, not executed | M | Run Phase A self-test; Phase B needs planners |
| R14 | Secrets exposed (keys pasted into chat earlier) | Account misuse | M | Project owner | Keys only in `.env` (gitignored); never committed | M | Rotate and revoke now |
| R15 | Assumed current workflow does not match a real adopter's | Wrong problem framing | M | Project owner | Hypotheses labeled (1.1, 1.4) | M | Discovery questions (1.5) |
| R16 | Deadline 2026-12-22 | Unfinished work | H | Project owner | Gates; optional items cut first | M | Prioritize per the traceability matrix |

### 1.11 Success criteria

Historical success criteria and results: plan v1 (see [`docs/MFA_Evaluation_Plan_PreRegistered.md`](MFA_Evaluation_Plan_PreRegistered.md) and
`docs/evaluation_plan_history/`). Revised criteria: [`docs/MFA_Evaluation_Plan_v2_Revised.md`](MFA_Evaluation_Plan_v2_Revised.md). Every number in the write-up traces to
`reports/` and names its class (HISTORICAL, REVISED-DEV, REVISED-RETROSPECTIVE, SIMULATED).

## 2. Metric definitions

A = actual units, F = forecast units, p = planned price (USD). Sums run over the scored rows of the view being reported.
Decision level = item x state x week. Lag h = the forecast was made h weeks before the target week.

| Metric | Formula | Notes | Worked example |
|---|---|---|---|
| WAPE (primary) | sum abs(A - F) / sum A | Volume-weighted; robust to zeros | A = [10, 0, 5], F = [8, 2, 5] gives 4 / 15 = 26.7% |
| Forecast accuracy % | max(0, 1 - WAPE) | Planner-facing headline, always shown with WAPE and bias | 73.3% |
| MAPE | mean(abs(A - F) / A) over A > 0 | Report how many rows were excluded | (0.2 + 0) / 2 = 10%, 1 row excluded |
| Bias | sum(F - A) / sum A | Positive = over-forecast | 0 / 15 = 0% |
| Tracking signal | sum(A - F) / MAD, trailing 13 weeks; MAD = mean abs(A - F) | Alert when abs(TS) > 4 | |
| Pinball loss (q) | mean(max(q (A - Fq), (q - 1)(A - Fq))) | For q = 0.1, 0.9 | |
| Interval coverage | share of A inside [P10, P90] | Target ~80% | |
| FVA(step) | WAPE(previous step) - WAPE(this step) | Positive = the step added value. Steps: seasonal naive -> statistical champion -> + signals -> + approved adjustments. Also reported vs. every baseline. | |
| PSI | sum((c_i - r_i) ln(c_i / r_i)) over 10 bins | Current 13 weeks vs. reference 52; < 0.10 stable, 0.10-0.25 watch, > 0.25 alert. On weekly errors (decay) and on units, price ratio, promo share (input drift). Bins from reference deciles; empty bins floored at 1e-4. | |
| MAE | mean abs(A - F) | Per-series / per-segment diagnostic in units (eval plan v2) | (2 + 2 + 0) / 3 = 1.33 |
| RMSSE | sqrt( mean over forecast rows of (A - F)^2 / mean over training on-sale weeks of (y_t - y_(t-1))^2 ) | Scale-free; series with zero scale excluded and counted (eval plan v2 4.2). MASE = same with absolute values | |
| Interval width | mean (P90 - P10); relative width = sum(P90 - P10) / sum A | Read with coverage | |
| Forecast-cell approval rate (formerly "planner effort") | forecast cells with a proposed change that needs human approval (Tier 1 or 2, not auto-applied, not held) / all forecast cells in the horizon (series x 8 weeks) | Measures routing, **not time**. Exceptions shown without a proposal are not counted (50 per cycle). Supports no time-saving claim | cycle-20261220T095951Z: 27 / 38,688 = 0.07% (HISTORICAL) |
| Forecast uncertainty exposure $ (HISTORICAL v1 column `revenue_at_risk_usd`) | sum over h = 1..4 of (P90 - P10) x p | Dollar width of the 80% interval: how uncertain the forecast is. **Not** revenue at risk, lost revenue or excess inventory | P10 = 6, P90 = 14, p = $10, one week: $80 |
| Upward demand exposure $ (`upside_exposure_usd`) | sum over h = 1..4 of max(0, P90 - S) x p, where S = the **current draft consensus** (reviewer decision 4, 2026-12-21) | Demand plausibly above the plan: the stockout side, if supply follows the plan | S = 9: (14 - 9) x 10 = $50 |
| Downward demand exposure $ (`downside_exposure_usd`) | sum over h = 1..4 of max(0, S - P10) x p | Demand plausibly below the plan: the excess side | (9 - 6) x 10 = $30 |
| Change $ | abs(new - old) x p | Used by the approval tiers | |
| Budget gap $ (vs budget proxy) | (actuals to date + current forecast for the rest of the quarter - budget proxy) x p | Budget proxy = annual plan built at fiscal-year start with the planner-proxy method (A9; canonical, 2026-12-20). Not a finance-approved budget | |
| Gross and absolute budget gap $ | gross over = sum of positive cell gaps; gross under = sum of negative cell gaps; absolute = sum of abs(cell gap); signed = over + under | A small signed gap can hide large offsetting gaps, so all four are shown. A cell without a budget or a price is counted, not valued at $0 | +$2 and -$12: signed -$10, absolute $14 |
| Seasonal pace | season-to-date actual / season-to-date forecast | Flag < 0.85 or > 1.15 after >= 4 season weeks | |
| Safety stock (SIMULATED) | z x sigma_e x sqrt(L + R) | sigma_e = std of realized weekly errors at lag L, trailing 26 weeks; z from the target **cycle service level** | z = 1.645, sigma = 5, L + R = 9: 24.7 units |
| Cycle service level (SIMULATED) | share of replenishment cycles with no stockout | What z targets; not the same as fill rate | 19 of 20 cycles without stockout = 95% |
| Fill rate (SIMULATED) | units served / units demanded | Periodic-review (R, S), lost sales. Models are compared at matched achieved fill rate (eval plan v2 section 7) | 950 served of 1,000 demanded = 95% |
| Weeks of cover (SIMULATED) | average on-hand / average weekly demand | | |
| Excess (SIMULATED) | on-hand units above 8 weeks of cover | | |

Segments: demand pattern (Syntetos-Boylan: ADI 1.32, CV^2 0.49), ABC (80/15/5% of trailing-52-week revenue),
XYZ (CV of weekly units < 0.5 / 0.5-1.0 / > 1.0), NPI (< 26 weeks since first sale), promotion week (ADR-011: a price
cut whose price returns to >= 95% of the pre-cut reference within 2 weeks; hindsight label for scoring, as-of label for
features), and price-cut week (price < 0.90 x max of prior 8 weeks; the definition used for all HISTORICAL v1 results).

**Rules that apply to every metric** (eval plan v2 section 4.2): pooled ratios, never averages of per-series ratios;
undefined (n/a) when the denominator is zero; identical cohorts across compared models; each forecast tagged with its
information set; POS units as the primary target and estimated demand reported separately.

**Price and value basis (ADR-037).** p is the regular reference price: the highest weekly
average retail price observed in the 8 weeks up to the as-of week. Every dollar
figure of the planning cycle is a **retail sell-out value proxy**: not manufacturer revenue, margin, cost, loss or saving.
A product without a price has exposure "not available", never $0.

**Summing intervals.** P10/P90 are *marginal* quantiles per item x week. Summing them across weeks or items gives an
exposure total, **not** an 80% interval for the total: errors partly cancel and partly correlate, so the true interval of
a sum is usually narrower than the sum of widths. An aggregate interval would need its own model or a simulation of
joint errors; none is claimed.

# Part II. Data and business rules

## 3. Data dictionary

*Data dictionary (data contracts and lineage)*

One DuckDB file, `data/processed/mfa.duckdb`, is the single source of truth (pattern P4). Raw files are never changed.
Everything is rebuilt by `make data` (Layer 1) and later steps. pandera contracts (`mfa/data_contracts/schemas.py`) check
each boundary, and a failure stops the run.

### Sources
| Source | Grain | Refresh | Owner | Known quality issues |
|---|---|---|---|---|
| M5 `sales_train_evaluation.csv` (Walmart POS, real) | item x store x day, 2011-01-29 to 2016-05-22 | static (Kaggle, downloaded by script, never committed) | Kaggle / Walmart | stockout zeros look like zero demand; no inventory, shipments or orders |
| M5 `calendar.csv` | day | static | Kaggle | final week is partial (dropped) |
| M5 `sell_prices.csv` | store x item x Walmart week | static | Kaggle | missing price = item not on sale in that store-week |
| Retailer promo calendar `data/signals/feeds/retailer_promo_calendar.csv` (+ `item_crosswalk.csv`) | retailer item x region x promo | weekly portal export | SYNTHETIC layout over REAL M5 temporary price reductions, published 8 weeks ahead (ADR-010); retailer item numbers SYNTHETIC | staleness (dates one week off, promos not listed yet, draft discounts, promos later cancelled) and 1% row defects planted on purpose; key in `feed_key.json` |
| Account-team promo emails `data/signals/{dev,cycle,test}/emails.jsonl` | email | per cycle | SYNTHETIC: wording generated, facts from real M5 price cuts (ADR-006) | hard cases planted on purpose (typos, relative dates, revisions, cancellations, injection) |
| Planner decisions (Approvals sheet re-import) | change_id | per cycle | planner | validated on import; bad rows rejected loudly |

Scope: HOBBIES and HOUSEHOLD only (`config/context.yaml: categories_in_scope`).

### Tables
Every table below is written by `make data` (Layer 1) or `make signals` in one transaction (ADR-014), except the cycle
and approval tables. Observed POS is never changed; estimates live in their own tables and columns (ADR-016).

**sales_weekly**: planning level item x state x complete Walmart week, observed facts only. Key: (item_id, state_id,
week_idx), a complete grid. Revised 2026-12-20 (Phase 1 remediation); the v1 columns `unconstrained_units`,
`stockout_days`, `price_cut_flag` and `promo_flag` are no longer stored here (see "Renamed and moved" below).
| Column | Unit | Meaning / lineage |
|---|---|---|
| item_id, dept_id, cat_id, state_id | id | M5 ids; state = customer region (ADR-001) |
| week_idx | int | 1..W, complete weeks only (the partial final week is excluded and counted in `row_count_ledger`) |
| wm_yr_wk | int | Walmart fiscal week (Sat-Fri) |
| units | units | **observed POS units** (`observed_units`): sum of daily store units, never imputed |
| price | USD | mean of the observed store sell prices in the state; NaN if no store has a price. No observed price is removed |
| on_sale | bool | at least one store in the state has a price that week |
| stores_listed | stores | stores carrying the item in the state |
| stores_with_price, stores_with_price_cut | stores | stores with an observed price; stores whose own price is a cut (below) |
| promotion_store_share | share | stores_with_price_cut / stores_with_price |
| mean_discount_depth, max_discount_depth, weighted_discount_depth | share | depth of the store cuts (1 - price / reference); weighted by each store's units in the 52 weeks **before** the week |
| price_cut_observed | bool | at least one store's price < 0.90 x the max of its own prior 8 weeks (strict `<`). Known at the end of the week |
| price_cut_state_v1 | bool | the v1 rule on the state-mean price, kept for comparison with v1 results only |
| promo_confirmed_hindsight | bool | a store episode covering the week was confirmed temporary by the data end. **Hindsight: scoring and history only**; never a feature or a view column (OS-4) |
| first_sale_week | week_idx | first week with a sale (W + 1 if none) |
| launch_left_censored | bool | the series has a price or a sale in week 1: its true launch is before the data start (ADR-018) |
| weeks_since_launch, npi | weeks, bool | from the first sale (-1 before it); npi = < 26 weeks and not left-censored |

**availability_runs**: one row per store zero run that becomes unusual under at least one detector (ADR-016): run_id,
series, item_id, store_id, state_id, start_day, start_date, end_day, length (eligible days), open_at_end, n_window,
units_window, positive_days_window (trailing 28 eligible days before the run), lam (units per eligible day = p x m),
p_hat, m_hat, stratum (velocity stratum of lam), lstar_poisson, lstar_occurrence (detection lengths), detect_day_*,
extend_day (day 29: the run becomes an extended zero-sales period), p_final_* (screening statistics at the final length;
not probabilities that a stockout happened).
**availability_run_weeks**: per run and week: eligible zero days in the week and the cumulative run length at its end.
As-of status is computed from these two tables, so a later day can never change what an earlier origin saw.
**availability_weekly_latest**: item x state x week estimates **as of the data end** (week W; history and reports only, never a training input or a view):
suspected_stockout_days, extended_zero_days, imputed_units, estimated_unconstrained_units (= units + imputed_units),
method, as_of_week_idx. Imputation is applied only in the velocity strata set by eval plan v2.2 section 3b rule 2
(`config/settings.yaml: false_zero.impute_strata`); elsewhere suspected stockouts keep observed POS.
**trading_days**: store x day status: open, closed (ASSUMED: Dec 25) or unknown (two store-days with < 10% of normal
store sales). Closed and unknown days are not eligible: they never extend or break a zero run and are never imputed.
**price_episodes**: store-level price-cut episodes, classifier `episodes-v2` (ADR-017): item_id, store_id, state_id,
start_week_idx, end_week_idx, reference_price, start_depth, recovery_week_idx, window_missing_price,
window_end_week_idx, final_status (`confirmed_temporary`, `markdown_proxy`, `unknown_missing_price`, `ongoing`),
status_known_from_week_idx (the first week the final status was observable), classifier_version.
**calendar_weekly**: one row per complete week: week_start, event_names, event_days, event-day counts by type,
SNAP days by state, fiscal_year, fiscal_week, weeks_in_fiscal_year (52 or 53), event_aligned_ly_week_idx (last year's
week with the same event, for moving holidays; prepared, not used by a model yet, ADR-018).
**item_master**: item x state keys with dept, category, first_sale_week, launch_left_censored, stores_listed.
**hygiene_issues**: check, severity (error stops the run), item_id, store_id, period, value, detail.
**row_count_ledger**: rows, items, item-stores and units at each stage: raw sales, excluded out-of-scope categories,
in-scope sales, raw and excluded prices, calendar days, partial-week days, complete-week weekly rows.
**reconciliation**: independent SQL rebuild of the weekly totals compared with the Python build at six levels
(store-week, item-state-week, category, state, item, overall): row counts, unmatched rows, unit and revenue mismatches
(ADR-015). Revenue = store units x store price.
**false_zero_runs**: the v1 (historical) detector's runs, kept for comparison only.
**data_version / artifact_registry**: logical hash of `sales_weekly` per data build; each derived artifact (forecast,
exceptions, promo records) with the data version it was built on and status `current`, `superseded` or `stale`. A
stale forecast or exception table is not served by its view.
**sales_asof / view_settings / view_method**: the as-of copy of the weekly facts behind the governed views, the as-of
week, and the detector settings used to compute it (fail closed: without an as-of week the views do not exist).
**promo_events**: reconciled promo records (ADR-010, ADR-017): item_id, state_id, start_idx, end_idx, discount_pct
(NaN if not stated), promo_type, action (new/revise/cancel), known_from_idx (publish week for calendar rows, email week
for emails; usable from then), known_from_date (the exact publish or send date inside that week), source
(`retailer_feed`, `email`, or `reconcile` for the cancel that retires a calendar promo an email moved), source_id,
source_email_id, recon_status, conflict (routed to Tier 2), split, extractor, record_id (stable:
source:source_id:state:start:action), revision_rank (order within item x state x start week: known_from_idx, source
priority calendar < email, known_from_date, record_id; the last record known at an origin wins),
source_outcome_week_idx (last realized week the SYNTHETIC record was generated from), dev_cutoff_ok (that week is
inside development: usable in dev experiments), information_set (`I1_synthetic_calendar`, `I2_synthetic_email`; the
statistical forecast is I0 and sees no record).
**promo_reconciliation**: one row per promotion and email: item_id, state_id, status (`confirmed`, `calendar_only`,
`email_only`, `email_changes_calendar`, `cancelled_by_email`, `cancelled_in_calendar`, `email_cancel_only`), conflict,
calendar_row, calendar_start_idx / end_idx / discount, email_id, email_start_idx / end_idx / discount, known_from_idx,
split. Feeds the Promotions sheet and the promo intake eval.
**promo_feed_issues**: calendar rows rejected by the feed checks: feed, feed_row_id, retailer_item, start_date,
published_date, issue (the reason).
**cycle_forecast**: this cycle's forecast: origin_idx, target_idx, h, fcst (signal-adjusted point forecast, a mean; not a P50), fcst_statistical,
fcst_p10, fcst_p90, model.
**exceptions**: flagged items ranked by revenue_at_risk_usd, with under/over $, rule, rule_cause (rule-based
classifier), agent_cause (verified Root-Cause Agent finding, empty if not run or blocked), cause (the one that drives
the action), action, cause_source (how the cause was decided), needs_planner_review (bool). These cause columns are
not in `v_exceptions`, so the agent never sees the rule's answer.
**proposals**: every proposed change with policy tier and auto_applied flag.
**planner_decisions**: re-imported approvals: change_id, decision, before, after, reason_code, approver, audit_id.
Operational: never deleted or rewritten by a data rebuild (ADR-014).

**Renamed and moved (v1 -> revised, 2026-12-20).** `units` keeps its meaning (observed POS). v1 `unconstrained_units`
and `stockout_days` were hindsight-based; they are now computed as of a week (`sales_asof`, `WeeklyArrays.at(T)`) or
as of the development end (`availability_weekly_latest`). v1 `price_cut_flag` (state-mean rule, with prices of long
zero runs removed) -> `price_cut_observed` (store-level, observed prices kept); `price_cut_state_v1` keeps the old rule
on observed prices. v1 `promo_flag` (hindsight) -> `promo_confirmed_hindsight` (scoring only). The as-of promotion flag
in the views is "a store episode covering the week is ongoing, pending or confirmed **as known at the as-of week**".

### Governed views (the only things agents can query; column allowlist)
| View | Columns | As-of cut |
|---|---|---|
| v_sales_weekly | item_id, dept_id, cat_id, state_id, week_idx, wm_yr_wk, units, unconstrained_units, stockout_days, price, on_sale, promo_flag, npi | week_idx <= as-of; every column as known at the as-of week |
| v_prices | item_id, state_id, week_idx, price, promo_flag | week_idx <= as-of |
| v_events | week_idx, wm_yr_wk, week_start, event_names, event_days, ev_sporting, ev_cultural, ev_national, ev_religious | none (calendar known in advance) |
| v_forecast | item_id, state_id, origin_idx, target_idx, h, fcst, fcst_p10, fcst_p90, model | only if the forecast is current for the data version |
| v_promo | item_id, state_id, start_idx, end_idx, discount_pct, promo_type, known_from_idx, source_email_id | known_from_idx <= as-of, and source_outcome_week_idx <= as-of unless `view_settings.synthetic_advance_info` (set only by the demo cycle, A31); records without provenance are not served |
| v_exceptions | exception_id, item_id, state_id, rule, revenue_at_risk_usd, under_risk_usd, over_risk_usd, recent_wape, recent_bias, tracking_signal | only if current for the data version |

In the views, `unconstrained_units`, `stockout_days` and `promo_flag` are the as-of values (table `sales_asof`, written
with the views from the as-of week only): a zero run is a suspected stockout only once its observed length makes it
unusual, and stops being imputed on its 29th day; a price cut counts as a promotion while it is ongoing or its return
window is still open, and stops counting once it is known to be a markdown.

### Planning database (ADR-037; `mfa/planning_outputs/planning_store.py`)
One DuckDB file per track: `data/processed/mfa_planning.duckdb` (Track A) and `mfa_planning_trackB_SYNTHETIC.duckdb`
(Track B). Primary keys and checks are database constraints; `mfa/data_contracts/planning.py` checks frames before they
are written. Only `cycle.change_state()` writes, in one transaction with its audit records.

| Table | Grain (key) | Holds |
|---|---|---|
| cycles | run_id | cycle, track, as-of week, revision, plan state (DRAFT / PUBLISHED), forecast, policy and input versions |
| forecast_versions | run_id x item x region x week | S1: statistical forecast, P10, P90, reference price, model, information set. Never edited |
| incidents | exception_id | first / last week seen, open or resolved, times reopened |
| exception_reviews | seq (one row per review) | exception, disposition, previous status, reason, reviewer, role, revision, linked changes, audit id. Never edited |
| exceptions | run_id x exception_id | flags, segments (ABC, XYZ, pattern, new item), exposure, rank, surfaced or deferred, investigation link |
| approval_groups | run_id x group_id | the business event behind a set of proposals, reason, evidence |
| proposals | run_id x change_id | S2: source, before, proposed, approved value, $ and % change, level, route, status |
| consensus | run_id x item x region x week | statistical, draft (S3) and human-approved values, last change |
| decisions | decision_id | who, role, decision, reason, explanation, previous and new status, all versions, time |
| submissions | submission_id | each imported workbook (file hash is unique) |
| publications, published_plan | plan_version (x item x region x week) | S4: frozen releases; never edited |
| budget_cells; accuracy_components; observed_sales | item x region x week; department x region x target week x origin x horizon x model; department x region x week | inputs of the budget gap and of the Power BI facts |
| investigations | run_id x investigation_id | validated M5 investigation records (`dataset = 'M5'` is a constraint) |
| audit_log | seq | hash-chained records; mirrored to `runs/planning_audit/*.jsonl` |

### Outputs of a planning cycle (`runs/<run_id>/rev_NNN/`)
Each revision is a complete, immutable set of files; `runs/planning_current/TrackA.json` (Track B: `TrackB_SYNTHETIC.json`) points to the current one.
Track B files carry `TrackB_SYNTHETIC` in the name.

| File | Content |
|---|---|
| `MFA_DemandReview_PlannerWorkbook_<cycle>.xlsx` | the planner workbook (section 10) |
| `MFA_SOP_ExecutiveSummary_<cycle>.md/.pdf` | one-page management summary |
| `MFA_IBP_ConsensusDemandExport_<cycle>.csv` | IBP-style plan export: statistical, draft, human-approved, P10/P90, price |
| `MFA_PowerBI_ReportDataset_<cycle>.xlsx` | star schema with its own dictionary, relationships and DAX (section 12) |
| `cycle_state.json` | counts, financial totals, versions |

Other outputs: `runs/ui_export/current/` ([UI data contract](MFA_UI_Data_Contract.md)) and
`runs/investigation_benchmark/MFA_Investigation_Benchmark_FRN.xlsx` (FRN only; never mixed with the plan).

The v1 cycle outputs (sheets Summary, Promotions, Promo Inbox, ...) are HISTORICAL. Their code is kept (imports adjusted only) in
`mfa/planning_outputs/legacy/` and their last committed files in `reports/historical_v1/`.

### FreshRetailNet benchmark contract (ADR-029, added 2026-12-21)

**Notice (shown on every FRN output):** "Independent real retail investigation benchmark. Sales quantities are
normalized. Financial values and actual lost demand are unavailable."

| Item | Value |
|---|---|
| Source | FreshRetailNet-50K (`Dingdong-Inc/FreshRetailNet-50K`), v1.0, revision `c374e85975c82816c495acfa904cc55ab14a47d3`, CC BY 4.0 |
| File used | `train.parquet` only, SHA-256 `6706832db892bbae4969c19d87e07975d2543d2ba7d7d4756360654785de5a3d`, kept in `data/raw/freshretailnet50k/` (git-ignored, never redistributed). The eval split is never downloaded; the builder refuses any file named `*eval*` |
| Grain | store x product x day, 90 days (2024-03-28 to 2024-06-25), 50,000 series, 4,500,000 rows; 18 cities, 898 stores, 865 products |
| Units | `sale_amount` and `hours_sale` are **normalized** quantities, never physical units; there is no price or cost column |
| Availability | `hours_stock_status` (24 hourly flags, 1 = out of stock) is **recorded**; trading hours 06:00-21:59 (16 hours); `stock_hour6_22_cnt` = out-of-stock trading hours |
| Promotion fields | `discount` (valid 0 < d <= 1, depth = 1 - d; 0.0 and > 1.0 are anomalous and reported, not used) and `activity_flag` (kept separate) |
| Calendar | `holiday_flag` (weekends + public holidays); 90 days cannot show annual seasonality |
| Weather | precipitation, temperature, humidity, wind: present, not used (no registered weather question; the weather tool is not built) |
| Refresh / owner | static benchmark / dataset authors |
| Contract (`mfa/data_contracts/frn.py`) | schema and types, row and series counts, complete 90-day grid, unique key (store, product, day), no nulls, non-negative sales, 24-hour shape, binary status, out-of-stock count = sum of trading-hour status, daily = hourly total, one city per store, non-negative discount. Measured on the real file: every check passed; 676,790 rows where discount and activity flag disagree (reported, not corrected) |
| Database | `data/processed/frn_benchmark.duckdb` (built by `mfa frn-build`, atomic write, git-ignored): `frn_meta` (dataset = FRN, provenance, quality report), `frn_series`, `frn_daily`, `frn_weekly` (12 complete Wed-Tue weeks; week 0 = 2024-04-03), `frn_forecast_versions` (statistical baseline forecast, eval plan 15.2: mean of 4 weeks at lag 1 and 2, last week at lag 1) |
| Isolation | separate database file, its own read-only connection, `dataset` field on every evidence record, no join with M5, no $ / revenue / margin / physical units / lost sales ever computed |

**M5 investigation database (`data/processed/m5_investigation_dev.duckdb`, `mfa m5-investigation-build`).** A read-only
copy for the investigation tools built from `mfa_dev.duckdb` (weeks <= 264) and the registered Phase 2 development
backtest result (champion and seasonal-naive forecasts, P10/P90, planned price; nothing retrained). Only forecasts whose
target week is <= 264 are copied, so no frozen-week forecast or outcome is in it. Tables: `m5_meta` (dataset = M5, source
hashes), `m5_weekly` (units, price, observed price cut, depth, NPI, event days, suspected-stockout store-days ESTIMATE),
`m5_forecast_versions` (item x state x origin x target, lags 1-4). The suspected-stockout measure counts store-days of a
zero run whose length so far is >= max(7, ln(100) / lambda) and <= 28 days (ADR-016, as known at the week end); it is an
ESTIMATE, never a recorded stockout.

**Real retailer text (robustness only).** `data/signals/real/announcements.jsonl`: 12 public announcements (id,
retailer, excerpt of at most 125 characters, source URL, published date, hand labels, label status). Used only by
`mfa real-announcements-eval`; never feeds the forecast.

## 4. Data policy and security

*Data policy and security note*

**No confidential or personal data.** The only data are public M5 Walmart sales (Kaggle; downloaded by script under the
competition terms and never redistributed or committed) and SYNTHETIC email wording over real M5 facts. There are no
real company names, people or company data. The email sender is the neutral "Retailer account team".

### What leaves the machine (and why)
| Call | Sent to Anthropic | Not sent |
|---|---|---|
| Signal Agent | one email at a time (delimited as untrusted), the email date, event names for nearby weeks, the versioned system prompt | sales, prices, any table, file paths |
| Root-Cause Agent | the exception row (ids, rule, $ at risk, recent WAPE/bias), view schemas, and the rows its own read-only SQL returns (max 200 per tool result) | base tables, raw files, other items unless queried through governed views |
| Email rewrite (planned, not yet built; ADR-006) | would send the template email and its fact list | anything else |

Data minimization: agents see only governed views cut at the as-of week, never base tables or files. The audit log
stores prompt hashes, not prompts.

### Secrets
`ant auth login`, or `ANTHROPIC_API_KEY` in `.env` (gitignored). Keys are never written to code, logs, the audit log or
manifests. pre-commit blocks `.env`, `data/raw/`, `*.duckdb` and files over 5 MB.

### Untrusted input
Email text is data. It is delimited in the prompt, the prompt says embedded instructions are content, verification
rejects any field sourced from instruction-like text, and extracted text can never become SQL, a tool call or a policy
change. The red-team suite (`make eval`) tests this.

### Retention, access and backup (updated 2026-12-21, ADR-037)
- Everything stays local: `data/processed/`, `runs/`, `reports/`. Deleting those folders removes all derived data,
  including decisions and the audit chain.
- **Access:** anyone who can open the project folder can read and change every file. There is no login. Names and roles
  are self-declared; the operating-system account is recorded beside them. This is a prototype limit, not a control.
- **Backup:** copy `data/processed/mfa_planning*.duckdb` and `runs/planning_audit/` after each release while no MFA window
  is open. The audit chain shows edits inside the chain; only a separate copy shows that the end was cut off.
- **Retention:** nothing is deleted automatically. An adopter sets the period; none is claimed here.

### Private material and the public repository (reviewer decision, 2026-12-20)
- The repository is kept company-agnostic. `docs/demo/` holds private demonstration material; it is listed in
  `.gitignore` and never committed.
- The public repository starts from a fresh, sanitized history: private notes, assistant instructions and restricted
  data are excluded by the release build.

## 5. Assumptions register

Every assumption, imputation and synthetic element, with rationale and impact. `SYNTHETIC` = generated or injected, `SIMULATED` = model of a process we have no data for, `PROXY` = stand-in for an unavailable business input.

| ID | Assumption | Type | Rationale | Impact if wrong | Where |
|---|---|---|---|---|---|
| A1 | State = customer region | Mapping | M5 has no customer dimension; state is the closest regional grouping | Planning level differs from a real customer x DC level | ADR-001 |
| A2 | Walmart week (Sat-Fri); final partial week dropped | Data | Matches `wm_yr_wk` in M5 | None material | load_m5 |
| A3 | Planned price = mean of the observed store sell prices within the state | Data | Planning level is state; no observed price is removed (revised 2026-12-20) | Small price bias for mixed-store promos | ingestion/build.py |
| A4 | Price cut = a **store's** price < 0.90 x the max of its own prior 8 weeks (strict `<`); a state-week has `price_cut_observed` if any store cut. Promotion episode (classifier `episodes-v2`, ADR-017): the price returns to >= 95% of the reference at the episode start within 2 weeks after the final cut week | Rule (revised 2026-12-20, Phase 1 remediation; v1 rule on the state-mean price kept as `price_cut_state_v1`) | Promotions are set per store; a state mean dilutes them. Measured on the rebuilt data: 14,615 state-weeks with a store cut (v1 state rule: 7,036); 5,021 store episodes: 3,009 confirmed temporary, 1,961 markdowns, 51 ongoing at the data end. v1 (HISTORICAL, state level): 2,677 episodes = 1,980 temporary + 560 markdowns + 137 not resolvable, of which **120 were followed by missing prices and 17 were at the data end** (the v1 text "too close to the data end" described only the 17) | Misses discounts under 10%; a cut still inside its return window counts as a promotion until resolved; a store episode with a missing price in its window is `unknown_missing_price` (none occurred). In M5 non-food, temporary cuts barely move units | settings.yaml (promo, promo_feed); ingestion/promo_episodes.py |
| A5 | Suspected stockout: a zero run of eligible store-days (observed price, open trading day, complete week) with l >= 7 and P(l) = exp(-lambda l) < 0.01, lambda = units per eligible day over the 28 eligible days before the run (>= 14 days, >= 1 sale); status judged only on the run length observed so far (ADR-016). P is a screening statistic, not a probability of a stockout. Occurrence challenger P = (1-p)^l kept for comparison | Imputation (revised 2026-12-20) | No inventory records. Eval plan v2.2 section 3b rule 1 (SYNTHETIC masks, dev only, run stockout-masking-20261221T025756211776Z-461748): Poisson stays; the occurrence form lost 2.96 pp recall (limit 2.0) | Some true demand drops are flagged; the masking experiment measures artificial runs only, not real stockouts | ingestion/availability.py |
| A6 | Statistical forecast knows only the price at origin | Design | Future promos enter only through dated records: the retailer promo calendar and verified account-team emails (ADR-010; wording updated 2026-12-20) | Lower statistical promo-week accuracy than an oracle | ADR-004 |
| A7 | Promo emails: facts real, wording generated | SYNTHETIC | No public retailer emails | Agent accuracy on real text may differ; real announcements checked | ADR-006 |
| A8 | Planner proxy (historical v1 definition, now Track B) = same weeks LY x trailing 13-week YoY growth (clip 0.5-2) x 1.30 in weeks a SYNTHETIC promotion record covers | PROXY | Typical Excel planning method | Its promo weeks come from hindsight-derived synthetic records (ADR-019), so it is a scenario only; the pass-bar comparator is A38 | eval_plan |
| A9 | Budget proxy = annual plan at fiscal-year start built with the planner-proxy method (same weeks last year x trailing growth). **Canonical definition** (confirmed 2026-12-20, Phase 0 remediation; matches Gate 1 item 3 and `analytics.py`; CLAUDE.md corrected) | PROXY | M5 has no budget, and the model horizon (8 weeks) cannot produce a full-year statistical plan | Budget gap is illustrative of the workflow, not a finance-approved budget; no budgeting-accuracy claim | planning_outputs/analytics.py |
| A10 | Unit cost = price x (1 - 35%) | Finance | No cost data | Scales all inventory $ proportionally | context.yaml |
| A11 | Carrying rate 25% per year | Finance | Common planning assumption | Scales holding cost | context.yaml |
| A12 | Lead time 2 weeks, review period 1 week, lost sales | SIMULATED | No supply data; weekly retailer replenishment | Absolute fill rate/inventory; relative model ranking more robust | context.yaml |
| A13 | Approval thresholds 5% / $500 / 25% / $5,000 / 20 SKUs (group rule, ADR-003 amendment 3) / frozen 2 weeks / $25 floor / $10k cap | Policy | **Configurable policy assumptions chosen for the demo, not manufacturer or industry standards**; to be tuned from reject rates in a pilot | Different routing volumes and review load | ADR-003 |
| A14 | Root-cause test cases are injected into held-out weeks | SYNTHETIC | No labeled real causes | Real causes are messier and often mixed | eval_rootcause |
| A15 | Planted hygiene defects in a copy of real data | SYNTHETIC | Measure recall on known defects | Real defects may differ in kind | eval_hygiene |
| A16 | M5 is retailer POS, used as the demand signal a supplier receives | Data | No public paired shipments + POS | Shipment-level dynamics (order batching) not modeled | requirements |
| A17 | Season for the pace tracker = fiscal quarter (13 weeks) | Rule | M5 has no season calendar per item | Pace flags are quarterly, not true selling seasons | planning_outputs/analytics.py |
| A18 | Cycle inbox: promo emails for the 8 weeks after the as-of week, sent no later than the as-of week | SYNTHETIC | The cycle needs "new emails this week"; the frozen test inbox may not be read during development | Not scored; same real facts as later test weeks, different wording and seed | promo_intake.py |
| A19 | Without Anthropic credentials, extraction falls back to the regex baseline, through the same verification gate | Design | Graceful degradation (CLAUDE.md §13) | "+ signals" FVA then measures the regex parser, not the agent | promo_intake.py |
| A20 | Instruction-like lines in an email (e.g. "ignore previous rules") cannot be the source of any field | Rule | Prompt-injection defense in code, not only in the prompt | A real promo line that matches the pattern would be rejected (logged) | ai_agents/signal_agent.py |
| A21 | "+ gated adjustments" FVA in the backtest uses rule-based causes and rule-table changes, with two views: Tier 0 only, and all approved | SIMULATED | No real planner overrides exist | Bounds, not a measurement of planner behavior | model_validation/eval_adjustments.py |
| A22 | Governed views are cut at the as-of week (actuals) and at known_from (promo records); the event calendar is not cut | Design | Agents must not see the future or the frozen test weeks | None (calendar is known in advance) | store.py |
| A23 | Budget gap cause per week, first match: promo, event, price change (>3%), level shift (13 weeks vs LY > 30%), other | Rule | Simple, auditable attribution | Overlapping causes are attributed to the first match only | planning_outputs/analytics.py |
| A24 | A suspected stockout whose run passes 28 eligible days becomes an **extended zero-sales period** (`suspected_assortment_gap`) on day 29: from then it is not imputed, for every day of the run. Observed prices are never removed. A confirmed delisting cannot be identified in M5 | Hypothesis (added 2026-12-19; revised 2026-12-20: configurable, prices kept, status as of each origin) | On real M5, runs > 56 days were 14% of flagged runs but 53% of imputed units; the 28-day cut is a judgment, not a measured boundary | A real stockout longer than 28 days keeps observed POS (under-states demand); the switch on day 29 changes estimated demand for the whole run as of that day | settings.yaml false_zero.max_run_days |
| A25 | The signal-adjusted forecast is the statistical champion x a calibrated promo lift: realized actual / statistical forecast on past verified-signal weeks known at the origin (52-week lookback), shrunk toward 1 by n/(n+200) and capped to [0.85, 1.15] | Rule (added 2026-12-19, after the dev backtest; frozen test not touched) | The LightGBM-learned uplift overshot on real M5: on the 956 dev signal weeks it cut forecasts to 38% of actual (bias -62%, WAPE 69.9% vs 50.9% statistical). The realized actual/forecast ratio swings 0.30 to 1.02 between blocks, so no stable lift is learnable; even the best hindsight multiplier (0.9) only gives 49.6% | Real run (2026-12-20): signal-week WAPE 50.9% statistical vs 50.3% calibrated, bias +20.9% to +2.8%; smooth signal weeks get worse (35.2% to 37.3%) while erratic, intermittent and lumpy improve; a per-pattern lift was tried on dev and did not fix smooth items, so it was not adopted. Signals can move a forecast by at most 15%, inside the Tier 1 change range; deep promos that truly lift sales > 15% are under-adjusted and left to the planner. The band was chosen on dev: +/-10% gave slightly lower signal-week WAPE (49.6% vs 50.4%) but higher bias (+8.8% vs +2.8%) | demand_forecasting/backtest.py, settings.yaml |
| A26 | Real-text robustness check: 12 public retailer announcements (official newsrooms, excerpts of at most 125 characters, URL kept); the expected answers were drafted by Claude Code from the excerpt text and await the owner's check. The correct item answer is always none (real text has no M5 ids) | REAL text, labels pending check (added 2026-12-20, after the frozen test) | Shows the agent on genuine retailer wording, not only on wording we generated | A wrong label would misstate the date or discount scores in that section only; no forecast, pass bar or regression gate uses it | model_validation/eval_real_announcements.py, data/signals/real/ |
| A27 | Retailer promo calendar (ADR-010): one row per REAL M5 temporary price reduction per item x region, published 8 weeks before the start, with SYNTHETIC retailer item numbers. SYNTHETIC staleness is planted only where an account-team email covers the promo (25% dates one week off, 25% not listed yet, half of discount revisions show the draft discount, promos the account team later cancels), plus defects in 1% of rows | SYNTHETIC layout over REAL facts (added 2026-12-20, after the frozen test) | M5 has no portal feed; retailers share agreed promotions through portals and EDI, not email | The reconciliation scores show the rules work on planted cases, not how often real portals go stale. Publish lead and staleness shares are config values (`settings.yaml: promo_feed.synthetic`) | model_validation/feed_gen.py |
| A28 | A price cut is a temporary reduction (listed in a retailer promo calendar) if the price returns to >= 95% of the pre-cut reference within 2 weeks; otherwise a permanent markdown, which retailers do not pre-announce | Rule (added 2026-12-20; v1 counts HISTORICAL) | v1 (`data/signals/feeds/feed_key.json`, state level): 1,980 of 2,677 episodes (74%) temporary; 560 markdowns; 137 not resolvable (120 followed by missing prices, 17 at the data end; v1 text said all 137 were at the data end). The SYNTHETIC calendar is **not regenerated**: of its 1,955 accepted rows, 1,822 coincide with a store episode confirmed temporary under `episodes-v2`, 59 with a markdown, 17 fall inside an earlier store episode and 57 have no store-level cut (`docs/phase1_remediation/evidence.json`) | Markdowns get no promo adjustment from the calendar; an email may still mention them | settings.yaml promo_feed, model_validation/feed_gen.py |
| A29 | An email and a calendar row are the same promotion if item and region match, the row was published by the time the email arrived, and the starts are at most 2 weeks apart; discounts within 1 point agree | Rule (added 2026-12-20) | Simple, auditable matching | A real second promotion within 2 weeks of a listed one would be read as a change (and routed to the manager) | promo_reconciliation.py |
| A31 | Promotion records (calendar and emails) are built from promotions that actually happened in M5, with SYNTHETIC publication dates (calendar 8 weeks ahead; emails 1-3 weeks ahead) | SYNTHETIC timing over REAL facts (stated 2026-12-20, Phase 0 remediation) | No historical record of when promotions were announced exists | **Not genuine historical advance knowledge:** every announced promotion happened (apart from planted defects), so signal arms are upper bounds on the value of promotion information (eval plan v2 6.1) | model_validation/feed_gen.py, email_gen.py |
| A32 | Primary evaluation target for v2 results = observed POS units; estimated unconstrained demand reported separately | Design (2026-12-20, eval plan v2) | POS is verifiable; the unconstrained estimate is partly our own model | v1 (HISTORICAL) results used estimated demand; POS figures exist only in its robustness table | eval plan v2 section 3 |
| A30 | Kill switch: with agents disabled, only retailer calendar records feed the forecast (email records and the cancels derived from them are dropped), and calendar-driven changes still go through the approval tiers | Design (added 2026-12-20; forecast filter added by the 2026-12-20 audit) | The calendar is structured data loaded without AI | None for the AI guardrails; the statistical forecast plus the retailer's own calendar stays available | planning_outputs/cycle.py, promo_reconciliation.py |
| A33 | Every store is closed on Dec 25 | ASSUMED (added 2026-12-20) | Chain-wide M5 sales on each Dec 25 are 11-20 units vs ~30,000 on Dec 24 and 26; no store-hours data | Closed days are excluded from estimation, run length and imputation; their few observed units are kept. The v1 detector imputed 50,767 units across 5,338 runs containing a Dec 25 (3,637 on the closed days themselves) | settings.yaml trading_calendar |
| A34 | Two store-days have unknown trading status (TX_2 2015-03-24, WI_1 2011-02-02): store-wide sales < 10% of the surrounding 29-day median | ASSUMED (added 2026-12-20) | Cause not observable in M5 (closure, outage or data gap) | Treated like closed days; the v1 detector imputed 828 units across 106 runs containing one | settings.yaml trading_calendar |
| A35 | Stockout imputation is withheld in the two slowest velocity strata (< 0.25 and 0.25-0.50 units per eligible day): suspected stockouts there keep observed POS | Rule outcome (2026-12-20, eval plan v2.2 section 3b rule 2, SYNTHETIC masks, dev only) | Incremental precision 20.5% and 54.1% (bar 80%) | Under-states demand for slow sellers that did stock out; the uncertainty is flagged, not hidden | settings.yaml false_zero.impute_strata |
| A36 | Launch = first observed sale; series with a price or a sale in the first observed week are left-censored (launch before the data start) and are never NPI | Data (added 2026-12-20, ADR-018) | M5 starts mid-life for most items | The NPI launch-curve fallback promised in CLAUDE.md does not exist yet; deferred to Phase 2. NPI items currently get the champion model like any other series | ingestion/build.py |
| A37 | Seasonal naive uses the same week position 52 weeks earlier; 53-week fiscal years and moving holidays are prepared as calendar columns (fiscal_week, weeks_in_fiscal_year, event_aligned_ly_week_idx) but no model uses them yet | Design (added 2026-12-20, ADR-018) | Keeps the pre-registered 52-week baseline | Holiday weeks that move (e.g. Easter) are compared with a different week last year | ingestion/build.py |
| A38 | Planner proxy I0 (`planner_proxy_i0`, Track A pass-bar comparator) = same weeks LY x trailing 13-week YoY growth (clip 0.5-2), no promotion uplift and no promotion input | PROXY (added 2026-12-21, ADR-019) | An assumed historical business-rule benchmark that uses only information available at the origin; not actual human planner performance | Real planners do know some promotions in advance, so this benchmark is likely weaker than a real planner in promotion weeks; FVA vs. it is not "FVA vs. today's planners" | demand_forecasting/baselines.py |
| A39 | Calendar information at the target week (event days by type, SNAP days, week of year, fiscal week) is known in advance | Data (added 2026-12-21, ADR-020/022) | Public holiday and SNAP schedules are published ahead | Calendar features and the aligned seasonal-naive comparisons may use target-week calendar values; no sales or price after the origin | ingestion/dev_window.py, feature_engineering/build.py |
| A40 | Simulation opening state: on-hand = (L + R) x mean POS of the 13 weeks before the start, no opening pipeline, identical for every model, valued at unit cost in the ledger | ASSUMED (added 2026-12-21, ADR-026) | A model-independent start removes free model-specific stock | First weeks may stock out for fast movers; excluded by the 4-step warm-up and tested in sensitivity (x0.5, x1.5) | inventory_simulation/simulate.py |
| A41 | Simulation unit cost = last observed price at the start (8-week reference if missing) x (1 - 0.35 assumed margin); carrying cost = average inventory $ x 25% per year | ASSUMED (added 2026-12-21, ADR-026) | No cost data in M5 | Dollar figures are relative between forecasts, never actual inventory value or savings | inventory_simulation/simulate.py |
| A42 | Retailer POS is used as the simulated replenishment demand | PROXY (added 2026-12-21, ADR-026) | M5 has no orders, shipments or inventory | Simulation cannot establish a manufacturer's inventory requirement | inventory_simulation/simulate.py |
| A43 | NPI analogues: series with an observed (non-censored) launch, grouped dept x state -> dept -> category -> all, >= 10 analogues | Design (added 2026-12-21, ADR-025) | Simple, maintainable cold-start benchmark | Few launches in the dev window; exploratory if < 30 series or < 1,000 cells | demand_forecasting/npi.py |
| A44 | High-revenue series = top 10% by trailing-52-week observed revenue at the origin | Design (added 2026-12-21, eval plan 14.5) | A reviewer-facing slice for the items that matter most | Slice only; no decision uses it | model_validation/phase2_metrics.py |
| A45 | The Track B promotion-aware scenario model is trained on realized historical promotion conditions (target-week price ratio and promotion flags known at the training cutoff) | Design (added 2026-12-21, ADR-022) | Keeps a promotion-response model for scenarios without touching Track A | Hindsight-trained; its uplift is a scenario, never genuine advance information or a Track A result | demand_forecasting/backtest.py |
| A46 | The history input of every Track A model is observed POS as known at the origin | Design (added 2026-12-21, ADR-021) | Consistent with the POS primary target | Stockout weeks depress POS history; approach C adds availability indicators, and the imputed-history variant is registered but not run in Phase 2 | demand_forecasting/backtest.py |
| A47 | FRN statistical baseline forecast = mean of the 4 prior weeks (lag 1 and 2) | Design (added 2026-12-21, eval plan 15.2) | FRN has no planner forecast; a simple, origin-safe stand-in makes exceptions and versions definable | Exception counts depend on this forecast; it is labeled "statistical baseline forecast (FRN benchmark)", never a planner forecast | investigation/frn_build.py |
| A48 | FRN availability shapes: material stockout day = >= 8 of 16 trading hours out; late stockout = first out hour >= 12:00; sell-out shape = one out block running to close | Rule (added 2026-12-21) | Recorded hourly status allows shape checks | Thresholds are registered choices; sell-out shape suggests, never proves, demand above stock | config/investigation.yaml |
| A49 | Observed sales in a week with >= 25% out-of-stock trading hours are censored for replay scoring | Rule (added 2026-12-21, eval plan 15.5 D) | Sales during a stockout are not demand | Replay errors on censored weeks are reported separately, never as forecast error | investigation/replay.py |
| A50 | M5 investigation peers = the same item in the other two states | Design (added 2026-12-21) | M5 has 3 states; no store-level forecast exists | Always below the 3-peer minimum, so M5 peer findings are reported as insufficient | investigation/tools_m5.py |
| A51 | SYNTHETIC FRN-shaped fixture (`tests/fixtures/synth_frn.py`) with planted scenarios | SYNTHETIC (added 2026-12-21) | Software tests must not need the 200 MB benchmark | Tests prove code behavior on planted patterns, not benchmark results | tests |
| A52 | Reference price = the highest weekly average retail price of the 8 weeks up to the as-of week, held for all 8 forecast weeks | Rule (added 2026-12-21, ADR-037) | Origin-safe; no future price is used | Values are retail sell-out proxies; a current price cut or a planned price change is not reflected; items without a price have no value | planning_outputs/finance.py |
| A53 | Conflicts under $25 go to the planner instead of the manager | ASSUMED (added 2026-12-21, reviewer decision 3) | Most historical manager items were worth a few dollars | A placeholder to tune in a pilot | config/policy.yaml |
| A54 | An exception flagged again within 8 weeks is the same incident | ASSUMED (added 2026-12-21, ADR-037) | Keeps one identity through short pauses | Changes counts of new vs reopened, no forecast | config/settings.yaml: cycle |
| A55 | Approver names and roles are self-declared | Limitation (added 2026-12-21, reviewer decision 11) | No identity provider in the prototype | A person could type another name; the OS account is recorded beside it | governance |
| A56 | Test decisions (names such as "Sam Example") are scripted inputs on isolated copies | SYNTHETIC (added 2026-12-21) | The workflow needs decisions to be tested | They are not evidence of planner use, agreement or adoption | tests/planning |
| A57 | A product's dollar range is called unreliable on one side when sales fell outside that side in more than 20% of the known backtest weeks (47 in the current cycle; 10% expected) | ASSUMED (added 2026-12-21, ADR-039, `cycle.range_miss_alert`) | Twice the expected share; a warning text only | More or fewer warnings; no number changes |
| A58 | SYNTHETIC demonstration package: products `SYN-HB-NNNN` / `SYN-HH-NNNN` (never the shape of an M5 id) with planted late level shifts, stockouts and price cuts | SYNTHETIC (added 2026-12-22, ADR-047) | M5 may not be redistributed; a public demonstration needs data with no M5 observation and something for exceptions and investigations to find | Demonstrates behaviour only; no number in it is a result or comparable with M5 or FRN | `mfa/demo_package.py`, `make demo-package` |

## 6. Business rules

Every threshold lives in `config/` and is read at startup (`mfa/config.py` validates it). Change the config, not the code.
Values are starting points to tune in the pilot ([Pilot plan](#13-pilot-plan)).

### Data rules (`config/settings.yaml`)
| Rule | Value | Where used |
|---|---|---|
| Price-cut week | week price < 0.90 x max price of the prior 8 weeks | `ingestion/promo.py` |
| Promotion week | a price-cut run whose price returns to >= 95% of the pre-cut reference within 2 weeks; judged only with prices known at the as-of week wherever a forecast, cycle or agent uses it (ADR-011) | `ingestion/promo.py` |
| Stockout false zero | zero run >= 7 on-sale days and P(zero run) = exp(-lambda x L) < 0.01, lambda = trailing 28 on-sale days | `ingestion/unconstrain.py` |
| Extended zero-sales period | such a run longer than 28 eligible days: not imputed for any day of the run (A24, ADR-016); on-sale status comes from the price file only (observed prices are never removed) | `ingestion/unconstrain.py`, `ingestion/build.py` |
| Price outlier | store-week price > 3x item median | `ingestion/hygiene.py` |
| NPI | < 26 weeks since first sale | `ingestion/build.py` |
| Hard contracts (run stops) | duplicate keys, negative or non-integer units, unknown IDs, calendar gaps, weekly totals that do not reconcile | `ingestion/hygiene.py` |

### Forecast rules
| Rule | Value |
|---|---|
| Planning level | item x state x Walmart week (ADR-001) |
| Horizon / frozen horizon | 8 weeks / 2 weeks |
| Demand pattern | Syntetos-Boylan, ADI 1.32, CV^2 0.49 |
| ABC / XYZ | ABC by trailing-52-week observed store revenue (units x store price, summed to item x state; ADR-025), share 80 / 15 / 5, ties by (item, state), zero revenue = C; XYZ by CV of post-launch weekly POS, 0.5 / 1.0. High-revenue slice = top 10% of series by the same revenue |
| Model choice | forward selection (eval plan v2.4 14.6): at each block boundary, per champion segment, the candidate with the lowest WAPE on matured cells (>= 500 cells and >= 1,000 units), strictly better than seasonal naive; otherwise the portfolio choice; seasonal naive when there is no history |
| Champion/challenger | all five must hold (v2.4 14.6): lower pooled WAPE; lower absolute bias; no applicable segment (>= 500 cells, >= 1,000 units) worse by > 2 WAPE points; wins a majority of dev blocks; series bootstrap 95% interval of the WAPE gain above zero (1,000 draws, seed 42). Eligibility only: promotion is a reviewer decision |
| Planner proxy (Track A, pass-bar comparator) | `planner_proxy_i0`: same weeks last year x trailing 13-week YoY growth (clip 0.5-2); no promotion uplift (A38, ADR-019) |
| Planner proxy (Track B scenario only) | the same x 1.30 in weeks a SYNTHETIC promotion record covers (A8); never a pass-bar comparator |

### Exception screen (no LLM, runs every cycle)
A SKU x region is flagged if any rule fires; flagged items are ranked by forecast uncertainty exposure $ (legacy column
`revenue_at_risk_usd`) and the top 50 are kept.
| Rule | Fires when |
|---|---|
| tracking_signal | abs(tracking signal over last 13 weeks) > 4 |
| high_recent_error | recent WAPE > 50% with >= 20 units of volume |
| pace | season-to-date actual / forecast < 0.85 or > 1.15 after >= 4 season weeks |
| stockout | any stockout days in the last 8 weeks |

**What the alerts are worth (exploratory, plan v2.8 section 16; `docs/phase4_remediation/exception_diagnostics.json`).** In the current
cycle 3,819 of 4,836 product-regions are flagged (79%), so an alert is a screening flag, not a finding. The one-way miss alert flags about
as many series as random signs would (40.9% against 39.9%), and the miss keeps its direction in 49.5% of cases over the next four
weeks. The high-error alert is more useful (next WAPE 48.7% for flagged items against 24.8% for items it does not flag; items
with no flag at all: 20.4%). No threshold was changed after seeing
this; recalibration needs a registered test on new weeks. The advice for a one-way miss never says "normal variation" (ADR-039).

Exposure is measured on forecast weeks 1-4 against the **draft consensus**: upside = max(P90 - draft, 0) x price, downside
= max(draft - P10, 0) x price (section 2). It is recalculated after every decision. None of it is lost revenue or excess
inventory. Flagged items without a price cannot be ranked by dollars: they are always shown, marked as unpriced.

**Exception identity (ADR-037).** `EXC-<item>-<region>-NN` is the incident, not the queue position. Flagged again next
cycle = continuing; not flagged = resolved; flagged again within 8 weeks of the last flag = reopened (same id); later =
a new incident number. The list shows the top 50 and always states how many more were deferred.

### Cause -> action rule table (`mfa/planning_outputs/actions.py`)
**Since 2026-12-21 (ADR-028, ADR-037)** the planner view shows one verified investigation per exception instead of two cause
opinions. The side-by-side table below is HISTORICAL (v1 cycle); the cause-to-action table is still in force.

The Root-Cause Agent and the rule-based classifier each pick a cause; neither picks an action. The action and any number
change come from this table.

**Side by side (added 2026-12-20, Gate 4).** The Exceptions sheet shows `rule_cause` and `agent_cause` (verified
findings only) next to each other. On the dev eval neither is reliably more accurate (agent 68.6% vs rule 71.4% top-1
on the same 35 cases), so:
| Situation | Cause used | Proposed change | needs_planner_review |
|---|---|---|---|
| Agent not run (beyond top N, kill switch, no credentials) | rule | from the table | no (yes if the agent was expected but unavailable) |
| Agent blocked by the citation or claim check, or errored | rule | from the table | yes |
| Verified agent agrees with the rule | that cause | from the table | no |
| Verified agent disagrees with the rule | rule shown, both listed in `action` | **none** until the planner picks the cause | yes |
| Cause | Action | Forecast change (computed in Python) |
|---|---|---|
| data_error | Exclude the anomalous week from history and re-run | re-level to the 13-week median |
| stockout_censoring | Use unconstrained demand; check supply with replenishment | none |
| promo_missing_or_misforecast | Add or correct the promo record; apply the signal-adjusted forecast | signal-adjusted forecast |
| price_change | Confirm the new regular price; re-baseline | none |
| event_holiday | Tag the event in the planning calendar | none |
| level_shift | Confirm with Sales whether the new level is real; planner edits if needed | none (ADR-009: the automatic 8-week re-level made the backtest worse) |
| noise_no_action | "No cause found by the rules". The next step depends on the alert: a one-way miss is always a question to ask (ADR-039) | none |

**Why a cycle can have no proposal at all.** Only `data_error` produces a number for an item without a promotion record, and only for items on the
review list. Track A uses no promotion record. If none of the 50 listed items is a suspected data error, nothing is proposed. Investigations
never create proposals. Suspected errors outside the list are counted in the workbook and need a data check, not necessarily a change.

### Exception review (ADR-039; `mfa/planning_outputs/reviews.py`)
| From | Allowed next | Who |
|---|---|---|
| Pending review | no change, information required, adjustment proposed, escalated | planner or manager |
| Further information required | no change, adjustment proposed, escalated, pending | planner or manager |
| Reviewed - no change | pending, information required, adjustment proposed, escalated | planner or manager |
| Escalated to manager | no change, information required, adjustment proposed, pending | **planning manager only** |
| Adjustment proposed | set by the change itself; ends when every change is undone | - |

A review needs a name, a role and a reason. It never changes the forecast. "No change" is refused while a proposal for the item waits. Each review
is one audit record; earlier reviews are never overwritten.

### Rule checks before a cycle (ADR-039; `mfa/planning_outputs/feasibility.py`)
A configuration that can never work (for example an alert limit above the largest possible value) stops the cycle before anything is written.
A rule that this data cannot satisfy (peer comparison in M5, a season that is too young) is stated in the workbook as "not evaluated". All
business rules with origin, limits and tests: `docs/phase4_remediation/business_rule_matrix.yaml`.

### Promo intake and reconciliation (ADR-010, `config/context.yaml: promo_sources`, `settings.yaml: promo_feed`)
| Rule | Value |
|---|---|
| Primary promo source | retailer promo calendar (structured feed), loaded by the config adapter; no AI |
| Feed row rejected when | retailer item not in the crosswalk, unknown region, date missing or outside the calendar, end before start, price missing or not positive, promo price not below regular, discount above 90%, duplicate row id |
| Feed missing a mapped column | the run stops (layout changed) |
| Discount | computed by code from promo and regular price |
| AI source | account-team emails only (Signal Agent, verification gate) |
| Same promotion | same item and region, row published by the email's arrival, starts <= 2 weeks apart |
| Email agrees | same weeks and discount within 1 point (or no discount stated: taken from the calendar) -> confirmed |
| Email differs or cancels | conflict: the weeks it drives go to the planning manager (Tier 2); a cancel leaves the statistical forecast |
| Email runs a promo the calendar had already cancelled | conflict, as above (added 2026-12-20) |
| Email not matching any row | email only: used, normal tiers; Promotions sheet asks to confirm the calendar is updated |
| Latest information | the latest record known at each forecast origin wins; a moved promo's old weeks are retired from the email's week |

### Approval policy (`config/policy.yaml`, ADR-003)
| Tier | Condition | Who |
|---|---|---|
| 0 auto-apply | (change <= 5% and <= $500) or change under the $25 materiality floor; never when a Tier 2 rule applies, never with a conflict, never for a change typed by a person | nobody: applies to the *draft* consensus only (logged, reversible). Nothing is published without a named authorization |
| 1 | 5-25% or $500-$5,000 | planner |
| Held (frozen, immaterial) | inside the frozen 2 weeks, under $25, and no other Tier 2 reason | nobody: logged, never applied (ADR-003 amendment 2) |
| 2 | > 25%, > $5,000, conflicting signals, or $25+ inside the frozen 2 weeks; **group rule:** all proposals of one business event (approval group) touching > 20 items | planning manager |
| Small conflict | conflicting signals worth less than $25 and no other Tier 2 reason (reviewer decision 3, 2026-12-21) | planner (Tier 1); never automatic |
| Cycle cap | auto-applied total > $10,000. Changes are processed smallest dollar value first, then by id, so the result does not depend on row order | everything else becomes Tier 1 |
| Zero baseline | the current forecast is 0 and the new one is not: the percentage is undefined | planning manager |
| Kill switch | `agents_enabled: false` | no agent proposals; the forecast uses only retailer calendar records (email-derived records never shape it) |
| Price unknown | planned price missing or not positive | never auto-applied or held; Tier 1, or Tier 2 if a Tier 2 rule applies (added 2026-12-20) |
| One proposal per SKU-week | a cell with a promo proposal gets no second root-cause proposal | the planner sees the exception's cause on the promo row (added 2026-12-20) |
| Sign-off | every decision | a person's name and the role that the level needs; generic names are refused. Self-declared, not authenticated |
| Reason code | Reject and Edit | required (reviewer decision 9) |
| Explanation (>= 10 characters) | any Tier 2 approval or edit; an edit outside P10-P90; every new adjustment | required (reviewer decision 10) |
| Edited value | re-classified by the same rules | an edit that becomes manager-sized needs the manager |

### Forecast approval states (ADR-003 amendment 3; implemented 2026-12-21, ADR-037)

| State | What it is | Who changes it |
|---|---|---|
| S1 Statistical forecast | Model output for the cycle (point and P10/P90); never edited by hand | The pipeline |
| S2 Proposed adjustment | A candidate change to one SKU-week from a promotion record, a rule-table action or a planner edit, with source, before/after, change $ and tier | The pipeline proposes; nobody applies it yet |
| S3 Draft demand plan | S1 plus every adjustment applied so far (Tier 0 automatically; Tier 1/2 after approval) | Pipeline (Tier 0 only), planner, planning manager |
| S4 Approved and published consensus demand plan | A frozen version of S3 released to supply planning and S&OP, with an approver and a timestamp | Only a named, authorized planner (release) |

| Transition | Allowed when | Actor | Required audit event |
|---|---|---|---|
| S1 -> S2 | A rule, record or planner edit generates a change | Pipeline / planner | `proposal` (source, before, after, change $, tier, reasons) |
| S2 -> S3 automatic | Tier 0, no Tier 2 reason, not frozen, positive price, within the $10,000 cycle cap | Pipeline | `auto_applied` (audit id, policy version) |
| S2 -> held | Frozen week under $25 with no other Tier 2 reason | Pipeline | `held` |
| S2 -> S3 approved | Tier 1 approved or edited by the planner; Tier 2 by a named planning manager | Planner / manager | `decision` (approve / edit / reject, reason code, approver) |
| S2 -> rejected | Planner or manager rejects | Planner / manager | `decision` (reject, reason code) |
| S3 -> S4 | All Tier 2 items decided; a named authorized planner releases | Planner (A: planning leadership) | `release` (plan version id, approver, timestamp, hash of the released plan) |
| S4 -> S3 (new version) | A post-release change is needed: it starts a new draft; the published version is never edited in place | Planner | `reopen` (reason) |
| Any applied change -> reverted | Rollback by audit id | Planner | `rollback` (audit id, before value restored) |

Rules:
- Tier 0 may change only S3, never S4.
- No transition into S4 happens without a `release` event naming an authorized person.
- In the demonstration, nothing is published without that event.
- Implemented 2026-12-21. The database keeps four values per cell: statistical (S1), draft (S3), human-approved (S1 plus
  only the changes a person decided) and, per release, published (S4).
- Planner-level items still open at release lapse: they are counted in the release record, stay out of the published
  plan, and open again if the plan is reopened. Manager-level items block the release.
- A rolled-back, rejected or held change is closed. A later change to the same week is a new proposal.
- Track B can never be released.
- Publishing with unfinished work (unreviewed exceptions, information requests, escalations, undecided planner items) needs an explicit
  acknowledgement. All counts and the open exception ids are stored with the release (ADR-039). An open manager item always blocks.

### Agent guardrails
- Read-only SQL on 6 governed views, SELECT only, column allowlist checked by sqlglot before execution, max 1,000 rows, 5-second timeout.
  System and file functions (environment variables, settings, catalog and file introspection, e.g. `getenv`,
  `current_setting`, `duckdb_settings`) are rejected before execution (added 2026-12-20; unit-tested, not part of the
  pre-registered red-team count).
- Every cited number is re-run and must match (exact for counts, 0.5% for floats) or the finding is blocked.
- Numbers written inside a claim's text must appear in the re-run result of a query the finding cites (shown rounded,
  or as a percent of a ratio), in the exception row the agent was given, or as a literal of a cited query (e.g. a
  week range). Numbers the model computed itself are blocked.
  Any other number blocks the finding (`blocked_by_claim_check`; added 2026-12-20, prompt v2).
- Every extracted email field needs a verbatim quote; discounts are taken as stated or computed in Python from stated prices; 0-90% only; no field may come from instruction-like text.
- LLM spend: ask before any run estimated above $2; hard stop at $18 cumulative (`reports/MFA_LLM_Cost_Ledger.csv`).

# Part III. Model, AI and decisions

## 7. Model card

*Model card: demand forecast champion*

**Current performance (REVISED-DEV, plan v2.4, release run `phase2-dev-20261221T094157629101Z-91c571`; Track A, observed POS,
1,102,508 cells, 4,836 series):**

| Model | WAPE | Bias | Note |
|---|---|---|---|
| **Champion** (forward-selected) | 28.36% | -0.07% | P10-P90 coverage 79.7% (target 80%) |
| LightGBM alone | 28.04% | -5.18% | 0.32 points lower WAPE than the champion, but under-forecasts by 5% |
| LightGBM median challenger | 27.41% | -5.32% | lowest WAPE; **not eligible** under the registered rule: bias worse, and one small segment worse by more than 2 points |
| ETS | 28.66% | 0.02% | the champion is 0.30 points better; ETS was not in the bootstrap family, so no significance is claimed |
| Seasonal naive | 47.46% | -14.26% | FVA +19.1 points |
| Planner proxy I0 | 47.73% | -3.35% | FVA +19.4 points; an assumed rule, not measured human performance |

The champion was kept because the registered challenger rule needs WAPE **and** bias. A persistent 5% under-forecast
builds shortages even when the average error is slightly lower.

**No unseen evidence for the revised method.** Weeks 265-277 are spent and M5 has no later weeks. These are development
results; only a pilot on new data can confirm them.

*Status history (dated, kept for the record):*

**Status (2026-12-19):** trained and backtested on real M5 (dev window); Gate 3 PASS; Gate 6 review 2026-12-20.
**Status update (2026-12-21, Phase 2 remediation, Gate 3 FIX):** methods follow eval plan v2.4 section 14 (ADR-020..027):
isolated development input, observed POS as the primary target, forward champion selection, CQR without point forcing,
champion intervals built from the LightGBM quantile spread around the champion point and recalibrated on the champion's
own errors (ADR-024; the width shape is inherited from LightGBM, P2-24, reported as a limitation), matched-fill-rate inventory.
Development results: `docs/phase2_remediation/results/` (release run). Gate 3 decision pending (reviewer).
**Status update (2026-12-20, Phase 0 remediation):** Gate 1 reopened. The frozen-test results are HISTORICAL (old
promotion definition, target = estimated demand, code `8edb904-dirty`). After ADR-011 the dev backtest was re-run
(champion dev WAPE 24.47%, unchanged; HISTORICAL v1 method, superseded by the table above). HISTORICAL reports:
`reports/MFA_Model_Validation_Report_DEV.md` (development) and, once, `reports/MFA_Model_Validation_Report_FINAL.md` (frozen test).

| Field | Content |
|---|---|
| Purpose | Weekly demand forecast at item x customer region (state), h = 1-8 weeks: a point forecast (a mean, not a median/P50) with a P10-P90 range, for the monthly demand review |
| Intended use | Decision support: the planner approves changes by tier. Not for automatic ordering. |
| Data | M5 Walmart POS (HOBBIES, HOUSEHOLD). Primary target: observed POS units (ADR-021, eval plan v2.4 14.3); secondary: estimated demand as known at the dev end; sensitivity: POS excluding stockout weeks. Training labels and history: POS (A46); approaches B (estimated-demand labels) and C (availability features) are challengers. Prices; event calendar. Track A uses no promotion record; Track B scenarios use SYNTHETIC calendar and email records (ADR-019) |
| Method | Global LightGBM direct multi-horizon model (Tweedie mean for the point forecast; quantile models for P10/P90, conformally calibrated per horizon bucket on the previous block, ADR-005). Champion chosen per demand-pattern segment by dev WAPE with seasonal-naive fallback. Baselines: naive, seasonal naive, MA8, AutoETS, Croston, TSB, planner proxy I0 (Track A pass bars, ADR-019); the historical planner proxy with synthetic promo uplift is a Track B scenario only |
| Leakage controls | Features use data up to the origin only; the statistical forecast knows only the origin price; promo records are usable from their publish week (calendar) or email week (ADR-004); unit tests assert both |
| Validation | Rolling origin, weekly origins, retrain every 8 weeks, 4 dev blocks after 2 warm-up blocks; final 13 weeks frozen; reported at lag 1/2/4 and by segment (pattern, ABC-XYZ, NPI, category, state, promo weeks) |
| Pass bars | v1 (HISTORICAL), pre-registered in `docs/MFA_Evaluation_Plan_PreRegistered.md`: beat seasonal naive and planner proxy on pooled dev WAPE, and beat seasonal naive in >= 3 of 4 **dev** blocks (met 4 of 4); coverage 80% +/- 5. The frozen-test "2/2 blocks" is descriptive, not a pre-registered bar (eval plan v2 section 2). v2 rules for revised results: `docs/MFA_Evaluation_Plan_v2_Revised.md` |
| Known limitations | Normal-error safety-stock formula misstates intermittent/seasonal items (the simulation is the check); NPI items have little history; no product transitions (no successor mapping); no shipments/orders (POS only); budget is a proxy; inventory outcomes are SIMULATED. **Gate 6 findings:** (1) the target is partly our own stockout imputation, so the report also scores every model against raw sold units ("Robustness checks"); the ranking holds. (2) The margin over a well-tuned simple method (ETS) is small; it is reported with a series-level bootstrap interval, not as a point. (3) Verified promo signals do not yet improve portfolio WAPE; the calibrated lift mainly removes bias on signal weeks (ADR-008). (4) Development decisions (A24, A25, the claim rule, ADR-009) were tuned on dev weeks; the one-time frozen test (eval-final-20261220T070949Z) met every pass bar, with a smaller margin over ETS than on dev and no gain over ETS at category x state level |
| Monitoring | Every cycle: PSI on errors and inputs (watch 0.10, alert 0.25), tracking signal (abs > 4), interval coverage, Signal Agent hallucination rate; two consecutive alerts -> retrain recommendation |
| Change control | Champion/challenger rule in [Business rules](#6-business-rules); decisions in [Decision records](#9-decision-records) |
| Owner | Demand planning analytics (case-study author) |

## 8. What Claude Code built vs. what I designed and checked

This file exists because reviewers should know which parts were AI-written and how they were checked.

### Built by Claude Code (under my direction)
- All Python code in `mfa/`, the tests in `tests/`, the Makefile, CI and pre-commit configuration.
- First drafts of the docs in `docs/`, which I reviewed and edited.

### My decisions (made in the design sessions, recorded in CLAUDE.md and the ADRs)
- The problem framing (planner effort, $ at risk, budget gap) and the "solution, not a platform" scope.
- One backbone dataset (M5) plus one unstructured signal (retailer promo emails); planning level item x state (ADR-001).
- Promotions arrive the way retailers share them: a structured promo calendar loaded by code, and account-team emails
  read by the AI, reconciled with conflicts sent to the manager (ADR-010). Frozen-week changes under $25 are held,
  not escalated (ADR-003 amendment 2).
- The project standards and six mandatory review gates; pre-registering the eval plan before any model was trained.
- Signals must reach the forecast before publication, and the statistical forecast is blind to future promos (ADR-004).
- Policy-as-code tiers and the planner_decisions feedback loop; SQL column allowlist.
- Both inventory methods (safety-stock formula + (R,S) simulation), labeled SIMULATED.
- Power BI as the leadership view, built in the browser from flat sheets.

### How the AI-written code was checked
- Hand-computed metric fixtures and property tests (`tests/unit/test_metrics.py`); the safety-stock hand case (24.7).
- Leakage tests for the ADR-004 rules; red-team attacks that must all be blocked (41 on the frozen test; 48 on
  development after the calendar and frozen-week attacks were added).
- `mfa verify-demo`: the production number check on a real query, with three wrong claims that must be blocked.
- Spot checks: 5 random backtest rows re-derived from DuckDB with independent SQL (they caught an off-by-one in the
  checker itself during development).
- Strict mypy, ruff, and an end-to-end integration test on SYNTHETIC data in CI.

### Still to be checked by me (fill in before submission)
- [ ] Read the 5 spot checks on real M5 output.
- [ ] Rate the 20-item usefulness samples (Signal Agent, Root-Cause Agent) with the rubric in `docs/MFA_Evaluation_Plan_PreRegistered.md`.
- [ ] Review "Where it fails" in `reports/MFA_Model_Validation_Report_DEV.md` and confirm the write-up numbers come from `reports/`.

## 9. Decision records

### ADR-001: Planning level item x state x Walmart week

- **Context:** M5 has item x store x day. Planners forecast at the level where retailer replenishment and S&OP decisions are made: product x customer/region x week.
- **Decision:** Forecast and evaluate at item x state x `wm_yr_wk` (state = customer region). Store-day level is used only for hygiene and stockout detection, then aggregated. Weeks are Walmart weeks (Saturday-Friday); the final partial week is dropped.
- **Alternatives:** store level (too noisy, not a planner decision level); total item (hides regional promo and stockout differences); month (too coarse for promo and replenishment).
- **Consequences:** about 1,600 items x 3 states. Accuracy is lower than at aggregate levels, and aggregated views are reported separately.

### ADR-002: Messages API with our own loop, not hosted agents

- **Context:** Data is local; the approval gate, SQL guard, citation re-checks and audit log must run in our code before anything is accepted.
- **Decision:** Call Claude through the Messages API (`anthropic` SDK) from a deterministic Python pipeline. Agents are bounded tools with strict pydantic output; they never call each other or decide the flow.
- **Alternatives:** Managed/hosted agent platforms (would move tool execution and control flow outside our guardrails; extra cost; reads as software engineering); free-form multi-agent routing (non-deterministic, hard to audit).
- **Consequences:** We own retries, cost ledger and logging. The flow is reproducible and testable offline with recorded responses.

### ADR-003: Tiered approval thresholds (placeholders to tune in pilot)

- **Context:** Planner control without reviewing everything ("blast radius" approach).
- **Decision:** Tier 0 auto-apply if abs(change) <= 5% and change $ <= 500 and no conflicting signal; Tier 1 planner for 5-25% or $500-5,000; Tier 2 manager for > 25%, > $5,000, > 20 SKUs in one proposal, conflicting signals, or a week inside the frozen 2-week horizon. Auto-applied $ per cycle capped at $10,000, after which everything becomes Tier 1. All values in `config/policy.yaml`.
- **Alternatives:** approve everything manually (no effort saving); confidence-score thresholds from the LLM (not verifiable).
- **Consequences:** Thresholds are assumptions; the pilot plan tunes them using the reject rate by cause from `planner_decisions`.
- **Amendment 2026-12-20 (approved by the project owner): $25 materiality floor.** A change under $25 auto-applies
  (Tier 0) even when it is above 5%. Reason: on real M5 the capped -15% promo-signal changes produced about 85
  Approvals rows per cycle with a median value of $12 (about $1,200 in total), which needed a person only because of
  the 5% limit (Gate 5). The floor never overrides a Tier 2 rule (> 25%, > $5,000, > 20 SKUs, conflicting signals,
  frozen horizon) and counts toward the $10,000 cycle cap. Every auto-applied change stays logged and can be rolled
  back by audit id. Value in `config/policy.yaml: tiers.tier0_materiality_floor_usd`.
- **Amendment 2 2026-12-20 (approved by the project owner, IMP-24): frozen-window materiality.** A change inside the
  frozen 2-week horizon worth under $25, whose only Tier 2 reason is the frozen horizon, is **held**: logged in the
  audit chain, never applied, and not sent to anyone. Reason: in cycle-20261220T091727Z, 28 of the 31 manager items were
  frozen-week changes under $25 (largest $37.51), so the manager queue was mostly noise. Frozen weeks still never change
  automatically, and any second Tier 2 reason (conflicting signals, > 25%, > 20 SKUs) still escalates. Held changes do
  not use the cycle cap, because nothing changes. Value in `config/policy.yaml: tiers.frozen_hold_below_usd`. The red
  team gains three checks (tiny frozen change never applied; a $30 frozen change escalates; tiny frozen change with a
  conflict escalates).

- **Amendment 3 2026-12-20 (Phase 0 remediation; design only, implementation Phase 4).**
  *Context:* the audit found two problems. Tier 0 writes straight into the consensus that the workbook presents as the
  system of record, which conflicts with "the planner decides". And the "> 20 SKUs in one proposal" rule can never fire,
  because every proposal is one SKU-week.
  *Decision:*
  (1) Tier 0 changes apply to a **draft** consensus. Publication of the consensus (the release to supply planning) needs
  an explicit, named planner authorization recorded in the audit chain. In the demonstration, nothing is published
  without it.
  (2) The per-proposal SKU count is replaced by a **group blast-radius rule**: proposals that share one source (one
  promotion record, one email, one event, or one aggregate adjustment) form a group, and a group touching > 20 SKUs
  sends every member to Tier 2.
  (3) All thresholds remain configurable policy assumptions (A13), not manufacturer or industry standards.
  *Alternatives:* remove Tier 0 entirely (loses the effort saving); delete the SKU rule (loses protection against one
  bad source changing many items).
  *Consequences:* a release step and a group key on proposals are needed. **Implemented 2026-12-21, see ADR-037**, which also
  adds the $25 floor for ordinary conflicts (reviewer decision 3).

### ADR-004: Promo prices reach the forecast only through verified signals

- **Context:** M5 contains realized future prices. If the statistical forecast "knows" future promo prices, retailer promo emails add nothing, and the value of the Signal Agent cannot be measured. In practice a manufacturer learns about retailer promos from retailer communication, not from the future price file.
- **Decision:** The statistical forecast uses only prices known at the origin (last observed price carried forward; past promo flags as history). The signal-adjusted forecast replaces future price features with promo records extracted from emails dated on or before the origin. The difference is a proposed change that goes through the approval gate. FVA "+ signals" measures it.
- **Alternatives:** treat all future prices as planned and known (overstates the statistical forecast, makes signals redundant); hand-entered promo calendar (not the workflow we want to show).
- **Consequences:** Statistical accuracy in promo weeks is lower than an oracle-price model, which is the realistic starting point. Leakage tests assert that no future promo price enters the statistical features.

### ADR-005: Point forecast = LightGBM Tweedie mean; P10/P90 = conformalized quantile models

- **Context:** HOBBIES/HOUSEHOLD series are often intermittent. A median (P50) forecast is zero for many SKU-weeks and is strongly negatively biased in volume; M5 top solutions used LightGBM with Tweedie loss.
- **Decision:** Point forecast from a LightGBM Tweedie model (global, direct multi-horizon with horizon as a feature). P10 and P90 from LightGBM quantile models, then conformal adjustment (CQR) per horizon bucket using realized errors from the previous retrain block.
- **Alternatives:** P50 as point (biased low); one model plus normal intervals (wrong for intermittent data); recursive forecasting (error accumulation, slower).
- **Consequences:** Column names are `fcst` (point), `fcst_p10`, `fcst_p90`. Three models per retrain origin.

### ADR-006: Promo emails: deterministic template generator offline, Claude Opus generator for the evaluation set

- **Context:** No public retailer-to-supplier promo emails exist (confidential). Emails must be built from real M5 price cuts with a known answer key. No API credentials were available at build start, and CI must run offline for free.
- **Decision:** `mfa/model_validation/email_gen.py` has two backends from the same real facts and answer key: `template` (seeded, covers all hard cases, labeled SYNTHETIC-TEMPLATE, used for offline CI and development) and `claude` (`claude-opus-5-5`, labeled SYNTHETIC, used for the reported Signal Agent evaluation). Extraction uses a different model (Haiku/Sonnet).
- **Alternatives:** templates only (too easy, a regex could fit them); Opus only (no offline CI, blocked without credentials).
- **Consequences:** Reported Signal metrics state which set they come from. Template-set results are never reported as the headline.
- **Correction (2026-12-21, Phase 3 audit P3-07; the original text above is kept as written):** the `claude` backend was
  never built. `email_gen.py` contains only the template backend, the cost ledger has no generation call, and every dev,
  cycle and test email is SYNTHETIC-TEMPLATE. The statement "used for the reported Signal Agent evaluation" is
  therefore incorrect: every reported Signal result (HISTORICAL and dev) measures extraction from template wording. The
  email workflow is a secondary isolated capability (ADR-028); synthetic emails are not regenerated.

### ADR-007: Analyst-scale substitutes for enterprise planning components

| Enterprise component (who uses it) | Our substitute | Why |
|---|---|---|
| Knowledge graph / semantic layer (SAP, o9, Kinaxis) | Documented, whitelisted DuckDB views + data dictionary | Same governance idea, no graph engine to run |
| Orchestrator agents (Kinaxis, o9) | Deterministic Python pipeline (`make cycle`) | Reproducible and auditable |
| Cloud data warehouse (Snowflake at Blue Yonder) | One DuckDB file | Single source of truth on a laptop |
| Hundreds of connectors (Alloy.ai, Crisp) | `SourceAdapter` interface: M5 adapter + documented SAP IBP export stub | Shows the extension point without fake data |
| Microservices, web UI, real-time planning | Excel workbook + Power BI (browser) + one-page summary | Tools planners already use; not a software engineering project |

Consequence: production-grade practices (tests, contracts, CI, audit) at an analyst-sized footprint.

### ADR-008: Verified promo signals move the forecast through a calibrated, capped lift

- **Context:** ADR-004 lets verified promo records reach the forecast. The first implementation fed the email
  discount into LightGBM as the target-week price ratio and promo flag. On the real M5 dev backtest this overshot:
  on the 956 SKU-weeks with a verified signal the signal-adjusted forecast was 11,680 units against 30,492 actual
  (bias -62%, WAPE 69.9% vs 50.9% for the statistical forecast). Price cuts in HOBBIES/HOUSEHOLD are often
  clearance markdowns on slowing items, so the model learned "price cut means lower sales" from rare training rows
  and extrapolated it hard. The realized actual/forecast ratio on signal weeks swings from 0.30 to 1.02 between
  retrain blocks, and the best single multiplier chosen with hindsight improves signal-week WAPE by only
  1.3 points (50.9% to 49.6%).
- **Decision:** champion_signal = champion x lift where a verified signal covers the target week. The lift at origin T
  is realized actual / statistical forecast over past signal weeks already observed at T (52-week lookback; in the
  cycle and the frozen test window, the dev backtest's realized signal weeks are included), shrunk toward 1 by
  n / (n + 200) and capped to [0.85, 1.15]. The interval is scaled by the same lift. The ML uplift is kept as
  `champion_signal_ml` and reported as a rejected comparison.
- **Alternatives:** keep the ML uplift (harmful); calibrate on all promo-flag weeks (dominated by clearance, lift
  pinned at the 0.5 floor); per-category lift (too few signal weeks per category); no adjustment at all (the honest
  null, but drops a measurable small gain and the mechanism planners expect); a wider band (lets the unstable lift
  through).
- **Consequences:** A promo email can change a forecast by at most 15%, which stays inside the Tier 1 range, so a
  signal alone never creates a manager-level change by size. Deep promos that truly lift sales by more than 15% are
  under-adjusted: the Root-Cause Agent and planner review handle those. The lift is one number a planner can read and
  challenge each cycle. Unit tests assert that future actuals never change an earlier lift.
- **Result (dev backtest backtest-dev-20261220T000626Z; tables `reports/forecast_signal_lift.csv`,
  `forecast_signal_by_segment.csv`, `forecast_signal_hindsight.csv`):** signal-week WAPE 50.3% vs 50.9% statistical
  and 69.9% for the ML uplift; bias +2.8%. Smooth signal weeks get worse (35.2% to 37.3%); erratic, intermittent and
  lumpy improve. A lift per demand pattern (and smooth vs. other) was tried on dev and did not fix smooth items, so the
  pooled lift stays and the smooth-item cost is a documented limitation.

### ADR-009: A level shift is a review item, not an automatic re-level

- **Context:** The rule table mapped `level_shift` to "re-level the forecast to the recent 8-week mean". At the Gate 6
  review this was the only root-cause action that produced numbers in the live cycle: all 128 root-cause proposals
  in cycle-20261220T014505Z were level_shift re-levels, 84 of them Tier 2 (median change 45%), which filled the
  planning manager's queue. The backtest step "+ gated adjustments, if every proposal were approved" was negative
  (FVA -0.18 points on the portfolio). Measured only on the 4,156 backtest cells the re-level changed, WAPE rose from
  24.5% to 36.5%. It rose for moves up (18.6% to 21.9%) and down (30.5% to 50.9%), and a 25% or 50% blend toward
  the 8-week mean was still worse (26.6%, 29.5%). The champion already uses recent lags and rolling means, so
  copying the 8-week mean on top double-counts short-term noise.
- **Decision:** `level_shift` keeps its cause label, its exception row and its place in the $-ranked list, but proposes
  no forecast number. Action: "Confirm with Sales whether the new level is real; the model already tracks recent levels,
  so no automatic change (planner edits if needed)."
- **Alternatives:** keep the re-level (measured harm); a damped blend (still harmful at 25% and 50%, and tuning the
  weight on dev would add one more dev-tuned choice); re-level only when the shift lasts longer (not tested: no
  evidence it helps, and the frozen test must stay untouched).
- **Consequences:** Fewer Tier 1 and Tier 2 items in the planner and manager queues; the "+ approved adjustments"
  FVA step now reflects only data-error and promo proposals. A genuine structural change (a lost listing, a new
  distribution point) still reaches the planner as a ranked exception with the cause shown, and the planner can enter
  a number. Decided on dev evidence only; the frozen test is the check.

### ADR-010: Promotions come from the retailer's structured calendar; the AI reads only unstructured messages

- **Date:** 2026-12-20 (after the frozen test run; approved by the project owner as a scope change).
- **Context:** Retailers do not run supplier promotions by email. Agreed promotions are planned in joint business
  planning, logged in supplier portals (promo calendars, approved deal lists), carried in collaborative forecasts
  (CPFR order forecasts) and sent as EDI (830 planning schedules, 850 purchase orders). These are structured data. The
  first design treated retailer emails as the promo source, which a planning leader would challenge. Emails and notes
  from the account team still matter: they carry the late changes (moved dates, new discounts, cancellations, items not
  in the portal yet) that planners re-key by hand today.
- **Decision:**
  1. The **retailer promo calendar** is the primary promo source. It loads through a config-driven adapter
     (`mfa/ingestion/adapters/promo_feed.py`, one `FeedSpec` per retailer in `config/context.yaml`): column mapping, item
     crosswalk, row checks (unknown item or region, bad dates, promo price not below regular, discount above 90%,
     duplicate ids), and the discount computed by code. No AI. A missing column stops the run. Adding a retailer means
     adding a feed block, not code.
  2. The **Signal Agent reads only unstructured account-team messages**, through the existing verification gate.
  3. **Deterministic reconciliation** (`mfa/promo_reconciliation.py`): an email confirms the calendar, changes it (moved dates or
     another discount), cancels a listed promo, or covers a promo the calendar does not list. The latest information
     known at each forecast origin wins (time-aware, ADR-004). A verified email that contradicts the calendar is a
     **conflict**: the affected weeks reach the approval gate as `conflicting signals` (Tier 2, planning manager). An
     email cancel only removes a promo adjustment, which leaves the statistical forecast. The AI can never apply a
     change to the system of record on its own.
  4. A promo calendar lists **temporary price reductions** (the price returns to at least 95% of the pre-cut reference
     within 2 weeks). Permanent markdowns (clearance) are not pre-announced by retailers and are not in the calendar.
  5. **Kill switch:** with `agents_enabled: false`, calendar-driven changes still go through the tiers (they are not
     AI proposals); AI-read email changes are not proposed.
  6. **FVA is split by source** on development data: "+ retailer promo calendar (no AI)", then "+ account-team emails
     read by the AI, reconciled".
- **Demo data (labeled):** M5 has no portal feed, so the demo calendar is **SYNTHETIC layout over REAL M5 temporary
  price reductions**, published 8 weeks before each promo, with SYNTHETIC retailer item numbers (crosswalk). SYNTHETIC
  staleness is planted only where an account-team email covers the promo (dates one week off, promo not listed yet,
  the draft discount of a revision, a promo the account team later cancels), and SYNTHETIC defects are planted at 1%
  of rows. Staleness is keyed to the dev and cycle inboxes only; the frozen test inbox is never read. Everything
  planted is listed in `data/signals/feeds/feed_key.json`, written before reconciliation runs.
- **Alternatives considered:**
  - Keep emails as the only promo source: rejected; not how retailers share promotions.
  - Simulate retailer order forecasts (CPFR, EDI 830): rejected. M5 has no retailer forecast. Building one from actual
    sales would leak the answer into the forecast; inventing one would be fabricated data. A real feed would load through
    the same adapter pattern (roadmap).
  - Let the AI read the portal feed too: rejected; structured data needs code, not a model ("deterministic where
    possible").
  - Let a verified email overwrite the calendar automatically: rejected; the calendar is the system of record and a
    contradiction needs a person.
  - Truckload, cube or OTIF-chargeback dollars: rejected; M5 has no product dimensions, shipments or chargebacks, and
    no real company product data may be used, so those numbers would be invented.
  - A web UI with what-if sliders: rejected; CLAUDE.md keeps Excel and Power BI as the delivery surfaces.
- **Consequences:**
  - The frozen test was run once before this decision and measured email signals only. The calendar channel is
    measured on development data only (`reports/MFA_Model_Validation_Report_DEV.md`, "Promo intake"), and every claim says so.
  - The manager queue now holds real conflicts between the calendar and the account team instead of only frozen-week
    noise (with ADR-003 amendment 2).
  - Limitations: calendar staleness is synthetic, so the reconciliation scores show the rules work on planted cases,
    not how often real portals go stale. The adapter reads CSV exports; parsing raw EDI X12 is out of scope (the adapter
    is the extension point).

### ADR-011: A promotion is a temporary price cut, judged only with prices known at the time
- **Context:** The data inspection (`make inspect`, 2026-12-20) showed the promo flag (price < 90% of the prior 8-week
  max) also marked the weeks after permanent markdowns: in 60.0% of flagged weeks the price was no lower than the week
  before, only 44.5% of flagged weeks belonged to temporary cuts, and flagged weeks sold 19.1% less than other weeks
  (median per series). The model learned "promotion" partly from clearance weeks, while the promo calendar and email
  signals (ADR-010) describe temporary cuts only.
- **Decision:** Two columns. `price_cut_flag` keeps the old rule (any cut; it defines the price-cut episodes behind
  the promo calendar, emails and injected test cases, so those stay unchanged). `promo_flag` is a temporary price
  reduction: a price-cut run after which the price returns to >= 95% of the pre-cut reference within 2 weeks (the same
  rule as the calendar, `settings.yaml: promo_feed`). Whether a cut was temporary is known only after its return
  window, so everything an origin may see uses `temporary_promo_flags(..., as_of=T)`: model training (flags as known at
  the training cutoff), the monthly cycle and the agents' views (table `promo_asof`). Until its return window is over,
  a current cut counts as a promotion. The hindsight label is used for history reports and for scoring (promo-week slice).
- **Alternatives considered:** keep one flag and document it (rejected by the owner: wrong label); cap flagged weeks at
  N weeks after a cut (no look-ahead, but N = 2 still left 34% markdown weeks); require most stores in the state to
  cut (not tested; store prices differ permanently, so the test needs store-level episodes).
- **Consequences:**
  - Development results were re-measured (`reports/MFA_Model_Validation_Report_DEV.md`). The frozen test was run
    once (eval-final-20261220T070949Z) with the old flag and is not re-run, so `reports/MFA_Model_Validation_Report_FINAL.md` describes the old
    definition; every claim must say which run it comes from.
  - Finding: in M5 Hobbies and Household, temporary cuts barely move units (promo weeks 0.97x the 4 weeks before,
    1.02x in a promotion's first week), consistent with the small "+ signals" value (ADR-008).
- **Correction 2026-12-20 (Phase 0 remediation).** The dev backtest was re-run under this ADR (`reports/forecast_*.csv`,
  champion dev WAPE 24.47%). `reports/MFA_Model_Validation_Report_DEV.md` was **not** regenerated (`make eval` was
  interrupted) and still reflects the old flag.
- **Amendment 1 2026-12-20 (independent reviewer; design only, implementation and tests in Phase 1).**
  *Context:* a price recovery in the two weeks after a cut is future information at the week of the cut. A
  "temporary price reduction" inferred from that recovery is a historical proxy, not a promotion record.
  *Decision:* three distinct concepts, each with its earliest legitimate availability.

  | Concept | Definition | Earliest legitimate availability | As-built column today | Allowed uses |
  |---|---|---|---|---|
  | `price_cut_observed` | Week price < 0.90 x max price of the prior 8 weeks | End of that week (the week's price is observed) | `price_cut_flag` | Features from the next origin; scoring slice |
  | `promo_confirmed_historical` | A price cut whose price returns to >= 95% of the pre-cut reference within the 2 following weeks. A **promotion proxy** inferred from prices; never called a promotion record unless authoritative records exist | End of the recovery week (<= 2 weeks after the cut); "markdown" only after the 2-week window closes | `promo_flag` (hindsight, base table); `promo_asof` (as-of, views) | Scoring slice (outcome side); as a feature only for weeks whose confirmation was available at the origin |
  | `promo_planned` | A promotion known in advance from authorized information: retailer calendar row or account-team email | Its `known_from` week (calendar publish week; email week) | `promo_events` with `known_from` | Signal-adjusted forecast from `known_from`; in this case study the publication dates are SYNTHETIC over realized cuts (A31) |

  *As-built gap:*
  - Today's as-of logic treats a cut still inside its 2-week window as a promotion. That uses only prices known at the
    origin, so there is no leak, but it is a *provisional* label: in the new terms, `price_cut_observed` with status
    "unconfirmed". Phase 1 renames it accordingly.
  - The calendar feed is itself derived from `promo_confirmed_historical` episodes and given SYNTHETIC early publish
    dates (A27, A31).

  *Phase 1 acceptance: mandatory origin-safe tests* (to be written in Phase 1, not now):
  - OS-1 Perturbation: every feature at origin T is identical when all data after T (units, prices, flags) is changed
    or removed.
  - OS-2 `promo_confirmed_historical` for a cut in week t is unavailable at every origin before its recovery week, and
    a "markdown" status is unavailable before t + 2.
  - OS-3 `promo_planned` records are unusable at origins before their `known_from` week, including revisions and
    cancellations.
  - OS-4 The hindsight label (`promo_flag` base column) is used by no feature matrix, cycle input or agent view; it
    appears only in scoring and history reports.
  - OS-5 Governed views at as-of T expose no actuals after T and no promotion status that was not available at T.
  - OS-6 The statistical forecast's price input is the last price observed at T.
  - OS-7 Scoring slices state which promotion concept defines them.
  *Consequences:* columns are renamed in Phase 1. Existing leakage tests (`tests/unit/test_leakage.py`) cover parts of
  OS-1, OS-5 and OS-6 and are reviewed against this list.

### ADR-012: Design baseline v2 after the Gate 1 audit (2026-12-20)

- **Context:** the independent Gate 1 audit returned FIX REQUIRED. Among its findings: the frozen run was made on a dirty
  tree with no data hash; the frozen-test "2/2 blocks" was presented as a pre-registered bar; the target was partly our
  own imputation; AI value was not separated from data value; the $ metric was misnamed; and the budget-proxy
  definitions conflicted.
- **Decision:** keep plan v1 and every v1 result unchanged and labeled HISTORICAL. Create plan v2 for all later results,
  with these elements:
  - POS as the primary target;
  - identical cohorts and information-set tags;
  - zero-denominator rules;
  - ablations A-F;
  - a three-way root-cause comparison with abstention;
  - matched-fill-rate inventory comparison;
  - a productivity experiment;
  - complete manifests.

  The budget proxy is defined once (A9). No v2 result may be called "unseen" (eval plan v2 section 5).
- **Alternatives:** amend v1 in place (would rewrite the pre-registration retroactively); re-run the frozen test
  (forbidden; the weeks are seen).
- **Consequences:** implementation work is listed per phase in the Gate 1 re-review. Gates 2-6 must be re-checked
  against v2 before their PASS verdicts apply to v2 results.

### ADR-013: Complete run manifests; reproducibility means identical logical table content (Phase 1, 2026-12-20)
- **Context:** the Phase 1 audit (D10, D15) found 3 of the 9 manifest fields of eval plan v2 section 10 complete, run
  folders without a status, second-resolution run IDs that could share a folder, non-atomic manifest writes, and no
  hash of any processed table. F1 asked for byte-identical DuckDB files, which DuckDB does not guarantee (block layout,
  write order and free space differ between two correct builds).
- **Decision:**
  - One shared implementation, `mfa/run.py: RunContext`, used by every data, signals, inspection, backtest, eval, cycle
    and experiment step. It writes `runs/<run_id>/manifest.json` atomically three times: `running` at the start,
    then `completed` or `failed` (with the error type). An interrupted run therefore stays `running`; it is never
    shown as completed.
  - Run ID = `<kind>-<UTC timestamp to the microsecond>-<6 random hex>`; the folder is created with
    `exist_ok=False`, so two runs can never share a folder.
  - Fields: full git SHA and a separate `dirty` flag with the dirty paths; full SHA-256 of every raw file read;
    logical hashes of every processed table read and written (inputs and outputs kept apart); configuration hash
    (parsed config) plus SHA-256 of each YAML file; version label and SHA-256 of eval plan v1 and v2; Python,
    `uv.lock` hash, OS, architecture and key package versions; every seed actually used; AI models and prompt versions
    only when an LLM step ran (configured and actually used kept apart).
  - Release mode (`MFA_RELEASE=1` or `--release`) refuses to start on a dirty tree. Manifests are built from a field
    allowlist: no environment variable or credential value is ever written.
  - **Logical table hash** (`mfa/table_hash.py`): rows sorted by the table's key (all columns as tie-break), columns in
    sorted name order, the schema (name and canonical type) hashed first. Nulls are a separate mask: NULL, NaN and
    None are the same "missing" value. Floats are hashed as exact IEEE-754 float64 bytes after mapping -0.0 to 0.0
    (mode `exact`). Mode `round9` rounds floats to 9 decimals first and is labeled as tolerance-based equality.
- **F1 clarified:** `make data` reproduces processed tables with **identical logical content** (equal `exact` logical
  hashes), not byte-identical database files.
- **Alternatives:** hash the DuckDB file (fails on correct rebuilds); MLflow-only tracking (does not cover data runs).
- **Consequences:** every revised result names a run whose manifest is complete; a dirty-tree run is labeled
  "development run (dirty)". Runs made before this ADR keep their old manifests (HISTORICAL).

### ADR-014: `make data` refreshes only the tables it owns, in one transaction; operational state is never deleted (Phase 1, 2026-12-20)
- **Context:** `make data` replaced the whole database file (D9), which deleted promo records, cycle tables and
  `planner_decisions` (human decisions) without warning. The signals step wrote three dependent tables without a
  transaction (D15).
- **Decision (option B of the reviewer's two, the simpler one):**
  - `make data` builds its tables in a temporary database, then copies only the tables it owns into the store inside
    one transaction (`mfa/store.py: DATA_OWNED_TABLES`). Any failure rolls back, leaving the last valid state. Tables
    it does not own (promo records, cycle outputs, `planner_decisions`, consensus versions) are never touched.
  - A registry table `artifact_registry` records each derived output with the run and the data version (logical hash
    of `sales_weekly`) it was built from. When the data version changes, outputs built from an older version are
    marked `stale` (rows kept for provenance). Views over stale outputs (`v_forecast`, `v_exceptions`) are not created,
    so a stale forecast cannot be read as current.
  - The signals step writes its three tables and refreshes the views inside one transaction.
- **Alternatives:** a separate state database (option A: every connection would need two attached files; more change
  for the same protection).
- **Consequences:** tests on temporary databases prove decisions survive a rebuild, a failed rebuild leaves the last
  state, repeated runs add no duplicate decision rows, and stale outputs are not served.

### ADR-015: Raw data contracts before any transformation; a row-count ledger; an independent reconciliation (Phase 1, 2026-12-20)
- **Context:** missing sales became 0 (D3); duplicates and unknown keys were resolved silently; the weekly
  reconciliation recomputed the same sum it checked (D11).
- **Decision:**
  - `mfa/data_contracts/raw.py` validates the full raw files **before** category filtering, pivoting, coercion or
    aggregation, and raises `ContractViolation` naming the rule and example keys for: null or non-finite sales;
    missing identifiers; negative or fractional units; non-positive or non-finite prices; duplicate item-store sales
    keys, store-item-week price keys and calendar keys; malformed ids or ids inconsistent with their category,
    department or state; price rows for item-stores not in the sales file; price weeks not in the calendar; sales days
    missing from the calendar; empty inputs. Duplicate keys are rejected; there is no keep-last rule.
  - Four cases are kept apart: no price row (item not listed that week); a price row with a missing value (rejected);
    a missing sales value (rejected, never 0); a recorded 0 (a genuine zero observation).
  - The crosswalk loader rejects duplicate or ambiguous mappings.
  - Every step writes a row-count ledger (`row_count_ledger` table and the manifest): rows in, rows out, intentional
    exclusions (FOODS, price weeks after the sales horizon, the partial final week) and unmatched keys.
  - `mfa/ingestion/reconcile.py` recomputes store-week, item-state-week, item, category, state and overall totals from
    the raw long table in DuckDB SQL (a different implementation from the numpy pipeline) and compares exactly. Retail
    value = sum of store units x store price; the state mean price is never used for revenue.
- **Consequences:** planted-defect tests now include the cases above. A run that changes the control totals fails.

### ADR-016: Observed POS is kept apart from estimates; stockout and assortment-gap status is causal, with known-from dates (Phase 1, 2026-12-20)
- **Context:** stockout and assortment-gap labels used the full length of a zero run, so weeks before a forecast
  origin changed when later data changed (D1, OS-1 fails). The assortment-gap rule deleted observed prices (D17). The
  Poisson test assumed single-unit sales, which the data contradict (D4). Christmas closures counted as zero-sales days
  (D8). Dropped partial-week days counted toward run length (D21).
- **Decision:**
  - `sales_weekly` holds only observed facts and causal derived fields: `units` (observed POS), `price` (mean of the
    observed store prices), `on_sale` (an observed price exists), store counts and discount depths. Estimates live in
    `availability_runs` (one row per zero run that ever becomes improbable) and `availability_run_weeks`, with the day
    each status became known.
  - **Causal detection.** Eligible days are store-days with an observed price, a trading status of `open`, and inside
    complete weeks. For a zero run starting on eligible day s, the trailing statistics use only the 28 eligible days
    before s. As of day d the run's observed length is l(d) = eligible zero days from s to d. The run is unusual
    once P(l) < 0.01 and l >= 7. It is a `suspected_stockout` while l <= 28. It becomes a `suspected_assortment_gap`
    (an extended zero-sales period) once l > 28. Status as of an origin uses l at that origin only.
  - Day 28 to day 29: as of the 28th zero day the run is a suspected stockout and imputed; as of the 29th it is an
    extended zero-sales period and the imputation is withdrawn for the whole run. Snapshots at earlier origins are
    computed from l at their own origin, so they never change. No future transition rewrites what an earlier origin
    saw.
  - Observed prices are never removed. Extended zero-sales weeks stay `on_sale` and stay in the forecast evaluation
    cohort. M5 cannot confirm a delisting, so no status claims one.
  - **Detectors.** The historical Poisson test P = exp(-lambda x l) (lambda = trailing mean units per eligible day) is
    kept as the benchmark. The challenger is an occurrence test P = (1 - p)^l, where p = positive-sales days / eligible
    days in the same window. Both need >= 14 eligible history days and at least one positive day. Thresholds are
    unchanged (0.01, 7, 28, 28 days). The imputation estimate is the trailing mean units per eligible day (= p x m,
    with m the mean size of a positive sale). P is a screening statistic under an independence model, not the
    probability that a stockout happened.
  - Which detector feeds `estimated_unconstrained_units`, and for which velocity strata imputation is applied, is
    decided by the pre-registered rule in eval plan v2.2 section 3b. Strata that fail it keep observed POS with an
    `imputation_withheld` flag.
  - **Trading-day calendar** (`config/settings.yaml: trading_calendar`): December 25 is `closed` (an ASSUMPTION
    inferred from M5: 11-20 units chain-wide each Christmas against about 30,000 on the days either side, in 4-7 of 10
    stores). Two store-days with store-wide sales below 10% of the surrounding median are `unknown` (TX_2 2015-03-24:
    131 units; WI_1 2011-02-02: 2 units). Closed and unknown days are not eligible: they do not extend a run, do not
    enter p, m or lambda, and are not imputed. Their observed units are kept.
- **Alternatives:** per-origin snapshot rebuilds (correct but rebuild the full history per origin); a negative-binomial
  or zero-inflated model (more parameters; not justified until the simpler occurrence test is evaluated).
- **Consequences:** the training target, features, segmentation and agent views take estimates as of their origin
  (`WeeklyArrays.at(T)`). Totals and the evaluation cohort change (eval plan v2.2 section 11).
- **Outcome (2026-12-20, eval plan v2.2 section 3b, run `stockout-masking-20261221T025756211776Z-461748`, SYNTHETIC
  masks on development data only):**
  - Rule 1: the Poisson detector stays. Portfolio-weighted at the primary time, Poisson recall 60.2% and precision
    55.2%; occurrence 57.3% and 54.0% (recall 2.96 pp lower, limit 2.0 pp).
  - Rule 2: imputation is applied in the strata 0.50-1.00, 1.00-2.00 and >= 2.00 units per eligible day (incremental
    precision 83.0%, 93.8%, 97.6%) and withheld in < 0.25 and 0.25-0.50 (20.5%, 54.1%): A35.
  - Report: `reports/MFA_Stockout_Masking_Report_DEV.md`. It measures artificial zero runs, not the accuracy of real
    historical stockout identification.
  - Closures: the v1 detector imputed 50,767 units across 5,338 runs containing a Dec 25 (3,637 on the closed days
    themselves) and 828 units across 106 runs containing an unknown store-day. The revised detector skips these days.

### ADR-017: Price cuts are detected per store; one versioned episode classifier; promotion records carry provenance (Phase 1, 2026-12-20)
- **Context:** the state mean price hid 7,839 of 14,615 item-state-weeks with a store-level cut and created 260
  composition-only cuts (D7). Two modules classified the same episodes differently, and a missing-price window counted
  as a markdown in one and as censored in the other (D6). The agent views showed the hindsight flag (D2). Cycle email
  dates had been moved back so the emails were visible at the demo origin (D19). 38 promotion records shared a key with
  no defined order (D20).
- **Decision:**
  - `price_cut_observed` is detected per item-store-week with the unchanged benchmark rule: price < 0.90 x the maximum
    observed price of the prior 8 weeks. The inequality is strict, so an exact 10% cut is not a cut. An item-state-week
    has `price_cut_observed` when at least one priced store cuts. Regional features: `stores_with_price`,
    `stores_with_price_cut`, `promotion_store_share`, `mean_discount_depth`, `max_discount_depth`, and
    `weighted_discount_depth` (store weights = units in the 52 weeks before that week, so no future sales).
    The old state-mean rule is kept as `price_cut_state_v1` for comparison.
  - One classifier, `mfa/ingestion/promo_episodes.py` (version `episodes-v2`), works on any price series. An episode
    is a run of consecutive cut weeks k..j. The recovery window is weeks j+1 and j+2: recovery = an observed price >=
    95% of the reference at week k. Status as of week T:
    - `ongoing`: the cut continues at T.
    - `pending`: the episode has ended but the window is not closed and no recovery has been seen.
    - `confirmed_temporary`: recovery seen by T.
    - `markdown_proxy`: window closed, both prices observed, no recovery.
    - `unknown_missing_price`: window closed, no recovery seen, at least one window price missing.

    `ongoing` and `pending` at the data end are reported as "insufficient future observation". A missing-price window
    never proves either a promotion or a markdown.
  - Columns: `promo_confirmed_hindsight` (status at the data end; scoring and history only) replaces the base
    `promo_flag`. As-of statuses come from `price_episodes` with their known-from weeks. The agent views keep the
    column name `promo_flag`, now computed as known at the view's as-of week: a cut that is not yet resolved still
    shows as a promotion, as before.
  - Views fail closed: they are built only from the as-of tables that `refresh_views` itself computes, and the views
    that need them are not created when the as-of week is unset.
  - Promotion records get a stable `record_id`, a revision order (`known_from_idx`, then source priority calendar <
    email, then `record_id`) and `source_outcome_week_idx` (the last week of realized prices used to generate a
    SYNTHETIC record). Development experiments and development views use a strict cutoff: records whose source outcome
    lies after the development end are excluded.
  - Cycle email availability uses the original generated send dates (`data/signals/cycle/sent_date_provenance.json`);
    `emails.jsonl` is not modified. The back-dating code is removed.
  - SYNTHETIC calendar and email records are not regenerated. They were built from state-level `episodes-v1`
    episodes; their mapping to the revised labels is reported, not rewritten.
- **Consequences:** promotion counts change and are reported beside the v1 counts. Corrected record (A4, A28 and the
  Phase 0 register): the 137 "censored" v1 episodes are 120 followed by missing prices and 17 at the data end.
- **Amendment (2026-12-20, D20):** the audit's 38 "duplicate" promotion records were distinct emails known in the same
  week (0 full-row duplicates; 37 groups, each with two source ids). Email ids are not in send order, so the revision
  order now uses the exact known-from date inside the week before `record_id`: known_from_idx, source priority,
  known_from_date, record_id. Reconciliation, revision order, record provenance and the cycle's governing record use
  this one order. On the rebuilt records, 2 same-week groups change their governing email; both pairs carry the same
  discount, so no forecast input changes (`docs/phase1_remediation/evidence.json`).
- **Amendment (2026-12-20, D16 residual):** the strict cutoff was applied in the development backtest but not in the
  views: at the development as-of week `v_promo` served 91 records generated from outcomes after the development end
  (61 calendar rows, 30 email and reconcile records). `v_promo` now also requires `source_outcome_week_idx <= as-of`
  by default (fail closed). The demo planning cycle opts in explicitly (`synthetic_advance_info`), because its inbox
  is by design SYNTHETIC advance information about the weeks after its as-of week (A18, A31); that is never genuine
  historical advance knowledge.

### ADR-018: Launch dates are left-censored at the data start; calendar alignment is prepared, not modeled (Phase 1, 2026-12-20)
- **Decision:**
  - `first_sale_week` is the observed first sale. `launch_left_censored` = the item-state has a price or a sale in
    week 1, so its true launch date is unknown. `npi` is true only for series that are not left-censored, from the
    first sale for 26 weeks. `weeks_since_launch` is -1 before the first sale, so it never reveals a later launch.
  - Scoring eligibility (target week at or after the observed first sale) uses realized outcomes. It is documented as
    outcome-side and is never a feature.
  - The CLAUDE.md "category x state launch-curve fallback" does not exist in the code (D13). The decision whether to
    build it is deferred to Phase 2.
  - The 52-week seasonal naive stays the benchmark. `calendar_weekly` gains `fiscal_year`, `fiscal_week`,
    `weeks_in_fiscal_year` and `event_aligned_ly_week_idx` (known in advance) for the Phase 2 comparison in eval plan
    v2.2 section 12. No model is trained in Phase 1.

### ADR-019: Two evaluation tracks: historical origin-safe forecasting (I0) is primary; synthetic promotion scenarios (I1/I2) are labeled and never decide (Phase 1 closure, 2026-12-21)
- **Context:**
  - The Phase 2 entry check (`docs/MFA_Phase2_Entry_Check_Report.md`, check 3c) found that all 1,163 governing
    record-origin uses in the 32 development origins came from SYNTHETIC records generated from prices realized after
    that origin (`source_outcome_week_idx` > origin + 1).
  - `known_from_idx` is the synthetic publication week: when the record would have been announced. The source outcome
    (end week + 2) is when the realized prices it was generated from existed. Filtering on `known_from` alone therefore
    let hindsight in.
  - The strict development cutoff (`dev_cutoff_ok`, ADR-017) only removed records whose outcome falls after the
    development END. A record for a promotion inside a forecast horizon is generated from prices after the ORIGIN by
    construction, so that cutoff could not catch it.
  - The records reached the planner-proxy pass bar (flat +30% uplift in known weeks) and the signal variants. The
    statistical models never used them.
- **Decision (independent reviewer, Option 2):**
  - **Track A (I0) is the primary evaluation.** Pass bars, champion selection, the paired bootstrap, headline metrics
    and FVA, error analysis, robustness and SIMULATED inventory comparisons use only naive, seasonal naive, MA8, ETS,
    Croston, TSB, `planner_proxy_i0`, LightGBM and the statistical champion.
  - `planner_proxy_i0` = same week last year x trailing 13-week YoY growth, with no promotion input and no uplift. It
    is an assumed business-rule benchmark, not actual planner performance (A8, A38).
  - **Track B (I1/I2) keeps the synthetic calendar, emails, revisions, cancellations and the regex / Claude / oracle
    extraction workflow as a scenario.** Covered: the historical `planner_proxy`, `lgbm_signal`, `champion_calendar`,
    `champion_signal` and `champion_signal_ml`. Every Track B output carries "SYNTHETIC ADVANCE INFORMATION — generated
    from realized historical prices. Scenario analysis only."
  - The model-to-information-set register (`mfa/demand_forecasting/tracks.py`) is enforced in code. Champion
    selection, pass bars and the paired bootstrap raise `IneligibleInformationSetError` for any non-I0 model or
    information set.
  - Thresholds and windows are unchanged. Registered as evaluation plan v2.3 section 13 before any revised forecast
    result was measured.
- **Alternatives considered:**
  1. Keep the records and only label them. Rejected: hindsight would still decide the planner-proxy pass bar.
  2. A strict per-origin outcome cutoff. Rejected: it removes all 1,163 uses, so no promotion scenario is left to
     study the AI workflow on.
- **Consequences:**
  - Track A numbers are not comparable with the v1 planner-proxy figures. v1 compared the champion with an I2 proxy,
    which favored the proxy. v1 artifacts are preserved and labeled "HISTORICAL v1 methodology"; they are never
    re-scored.
  - Report files:
    - `forecast_overall/by_lag/by_slice/by_block/fva` are now Track A.
    - The `*_trackB_SYNTHETIC` files and the signal tables are Track B.
    - The S&OP one-pager quotes Track A accuracy and labels the promo-signal line.
  - SIMULATED inventory is reported for Track A models only.
  - Evaluating genuine advance promotions needs an archive of calendars and emails captured with their receipt
    timestamps and never edited, with revisions kept as new versions. That is only possible in a prospective shadow
    test on the adopter's own data (eval plan v2 section 5, V3).


### ADR-020: Development experiments read an isolated, truncated input with registered windows; one maturity rule (Phase 2 remediation, 2026-12-21)
- **Context.** The Phase 2 audit (P2-01, P2-03, P2-13) showed that loading the full tables and relying on downstream
  masks let frozen-week actuals reach the final conformal offsets and the dev scoring target.
- **Decision.**
  - Development experiments read a separate database built from a truncated raw read: day columns and prices up to
    week_idx 264, with the full calendar.
  - Arrays are padded to the registered 277 positions, and windows come from registered constants.
  - A load guard rejects any observed value after the cutoff.
  - One rule, T + h <= cutoff, governs calibration, final offsets, handover, selection, inventory sigma and the Track B
    lift history.
- **Alternatives.**
  - Masking only: rejected, because it is the control that failed.
  - Rebuilding Layer 1 per origin: unnecessary, because the as-of index is already causal.
- **Consequences.**
  - Frozen sales and prices are never read into memory by experiments.
  - The production path keeps reading the full database (needed for a future cycle). It applies the same maturity rule
    and the dev-end scoring vintage.

### ADR-021: Observed POS is the primary target end to end; three registered training-label approaches (Phase 2 remediation, 2026-12-21)
- **Context.** Eval plan v2 section 3 made POS primary, but scoring, selection, calibration and simulation still used
  estimated demand (P2-02).
- **Decision.**
  - POS drives scoring, selection, pass/fail, FVA, bias, comparisons, calibration and the primary inventory demand path.
  - Estimated demand (as of the dev end) is a labeled secondary view.
  - A POS sensitivity excludes flagged-stockout weeks.
  - The history input of every Track A model is observed POS.
  - Training labels are compared as approach A (POS), B (estimated demand as of T0) and C (POS plus availability
    indicators).
- **Alternatives.** Keeping estimated demand as primary: rejected, because it is partly our own model.
- **Consequences.**
  - REVISED-DEV results are not comparable with v1 (different target, history input and cohort).
  - Estimated demand is never described as true customer demand.

### ADR-022: Track A trains and serves with the same I0 information; the promotion-aware model is a separate Track B scenario model; features are built at their own origin (Phase 2 remediation, 2026-12-21)
- **Context.** Track A LightGBM trained with realized target-week price and promotion flags, but forecast with ratio 1
  and promo 0 (P2-04). Track A and Track B shared one model (P2-23). Training features came from the block snapshot,
  not the origin snapshot (P2-17).
- **Decision.**
  - Track A omits `known_ratio` and `known_promo`, moves `stockout_last` to approach C, and adds origin-safe
    `price_cut_last` and `promo_share_13`.
  - A separately trained `lgbm_promo_scenario` model, trained on realized historical promotion conditions, serves
    `lgbm_signal` and `champion_signal_ml` in Track B only.
  - `champion_signal` keeps the calibrated-lift mechanism (ADR-008).
  - Training features at origin t come from the snapshot at t (cached per origin).
- **Alternatives.** Constant future covariates in Track A: rejected, because they are misleading. Dropping the ML
  uplift entirely: rejected, because it would silently remove a Track B comparison.
- **Consequences.**
  - The Track A model is a genuine I0 forecast.
  - Track B ML rows rest on hindsight-realized training conditions and SYNTHETIC records, and are labeled so.

### ADR-023: Forward champion selection; the challenger rule as code; a median-oriented challenger (Phase 2 remediation, 2026-12-21)
- **Context.** Champion selection used the same cells it reported (P2-08). The v2 challenger rule existed only on
  paper. The Tweedie mean is not WAPE-optimal (P2-18).
- **Decision.**
  - At each block boundary the champion is chosen per segment from matured errors only, then frozen for the block.
  - The forward champion's dev score is the pass-bar evidence.
  - The five-condition challenger rule (eval plan 14.6) is a function. A passing challenger is eligible, and promotion
    is a reviewer decision.
  - `lgbm_median` (L1) is registered beside the Tweedie reference.
- **Alternatives.** Nested split V4 (blocks 1-2 / 3-4): kept as a possible later check. Hyperparameter search:
  rejected for this phase.
- **Consequences.** The dev champion score is out-of-sample with respect to selection. It can be worse than the
  historical in-sample figure.

### ADR-024: Champion intervals are calibrated on the champion's own matured errors (Phase 2 remediation, 2026-12-21)
- **Context.** Champion intervals inherited LightGBM widths without calibration on the champion's errors (P2-24).
  Points were forced inside, creating zero-width intervals and blurring the quantile meaning (P2-10).
- **Decision.**
  - Recentered LightGBM bounds are candidates only.
  - Per-horizon CQR is applied on matured forward champion residuals from the previous block, with a sparse-horizon
    fallback, recalibration every block, and final offsets at the dev end.
  - Quantile crossing collapses to a counted zero-width interval.
  - The point is not forced inside.
- **Alternatives.** Model-specific parametric intervals per candidate (ETS, Croston): rejected as heavier, with no
  common calibration.
- **Consequences.** Endpoints are described as calibrated interval endpoints, not exact conditional quantiles.

### ADR-025: Segmentation from post-launch history; observed-revenue ABC; aligned seasonal-naive comparisons; NPI analogue benchmark (Phase 2 remediation, 2026-12-21)
- **Context.**
  - Pre-launch zeros entered ADI and XYZ (P2-16).
  - ABC used estimated demand x mean price, with ties broken by row order (P2-25, P2-16).
  - The segment code came from `searchsorted` on an unsorted array (P2-15).
  - Moving holidays misalign the 52-week seasonal naive (P2-19).
  - No NPI benchmark existed (P2-20).
- **Decision.** Eval plan 14.5 and 14.9:
  - post-launch windows, with explicit `insufficient_evidence`, `inactive_52w` and `not_launched` labels;
  - observed store revenue with a key tie-break;
  - a persisted categorical mapping that fails on unknown labels;
  - `snaive_fiscal` and `snaive_event` as comparisons;
  - a simple hierarchical launch-profile benchmark, exploratory when the sample is small.
- **Alternatives.** Replacing the benchmark with an aligned version: rejected (not after results). A complex launch
  model: rejected (sample of a few series).
- **Consequences.**
  - Segment membership and ABC classes change versus v1.
  - No discontinuation is ever claimed from inactivity.

### ADR-026: Inventory simulation v2: POS demand, model-independent opening stock, origin-time cost, start-of-simulation cohort, matched achieved fill rate (Phase 2 remediation, 2026-12-21)
- **Context.**
  - Comparisons were at nominal service levels.
  - Initial stock equalled each model's own S, for free.
  - Unit cost and the cohort used future information.
  - Invalid demand was turned into zero.
  - The sigma fallback read a T+1 actual (P2-05, P2-06, P2-26).
- **Decision.** Eval plan 14.13:
  - one opening state for every model, valued in the ledger;
  - cost from the start-week price;
  - cohort from start-of-simulation information;
  - strict input validation;
  - an origin-safe sigma fallback;
  - a nominal grid with interpolation at achieved fill rates of 92/95/98%, validated by direct runs within +/- 0.5 pp;
  - a carrying-cost estimate from `annual_carrying_rate`.
- **Alternatives.** A multi-echelon or order-based simulation: no data (M5 has no orders or shipments).
- **Consequences.** Every value is SIMULATED and relative. POS is a demand proxy, and nothing is an actual saving.

### ADR-027: Dependence-aware uncertainty and multiplicity, reported beside the registered bootstrap (Phase 2 remediation, 2026-12-21)
- **Context.** The series-only bootstrap ignores common weekly shocks and overlapping horizons. Several comparisons are
  made (P2-09).
- **Decision.**
  - The registered whole-series bootstrap stays the decision test.
  - Circular moving-block bootstraps over origins (block 8) and a two-way series x block bootstrap are reported.
  - Bonferroni 99% intervals cover a family of 5 confirmatory comparisons.
  - "Robust" superiority needs all intervals to exclude 0.
- **Alternatives.** Replacing the registered test: rejected (registered before results).
- **Consequences.** With 32 overlapping origins (about 4 effective time blocks), time-aware intervals are wide, and
  claims are worded accordingly.

### ADR-028: Exception investigation is the primary AI use case; email extraction and the root-cause classifier become secondary (Phase 3 remediation, 2026-12-21)
- **Context.** The Phase 3 audit (`docs/MFA_Phase3_Evidence_Package.md`) found three problems:
  - **Synthetic emails.** The email workflow is measured only on SYNTHETIC-TEMPLATE emails built from realized prices
    (P3-07).
  - **No forecast value shown.** Claude's forecast value is unsupported: the D-like arm was worse, and ablations C, E
    and F are missing (P3-10).
  - **Weak root-cause design.** The classifier forces one cause, cannot abstain, did not beat the rules (60.0% vs 65.7%,
    HISTORICAL), and added planner reviews (P3-11, P3-24).

  Real planners spend their time investigating forecast deviations, not re-keying a few emails.
- **Decision.** The primary AI use case becomes a bounded **Demand Planning Investigation Agent**:
  - Input: one flagged exception.
  - Output: a structured investigation with supporting evidence, contradicting evidence, missing information, several
    possible findings or an abstention, and a recommended next step from a fixed catalogue.

  The legacy Signal Agent and Root-Cause Agent are kept, unchanged in purpose, as secondary isolated capabilities. They
  keep their historical results, and their known defects are corrected or isolated (handbook section 14, Gate 4 FIX
  disposition). Legacy synthetic inputs never enter the investigation workflow.
- **Alternatives.**
  - Keep emails as the headline: rejected, because the value is unsupported and the data is synthetic.
  - Drop AI entirely: kept open. Arm B (deterministic) is the default unless an AI arm meets eval plan v2 section 15.8.
- **Consequences.** New package `mfa/investigation/`. The adoption decision moves to section 15.8. Nothing in the new
  workflow changes or publishes a forecast.

### ADR-029: M5 stays the sole forecasting backbone; FreshRetailNet-50K is an isolated real-data investigation benchmark (Phase 3 remediation, 2026-12-21)
- **Context.**
  - M5 has prices, five years and the registered champion, but its stockouts are inferred (ADR-016).
  - FreshRetailNet-50K (Dingdong-Inc, CC BY 4.0, revision `c374e85`) has recorded hourly stock status for 50,000 real
    store x product series. It has no price, normalized sales and 90 days of history (feasibility report).
- **Decision.**
  - M5 remains the only forecasting, financial and approval backbone.
  - The FRN **training split** is loaded into a separate database, `data/processed/frn_benchmark.duckdb`, with its own
    contract (handbook section 3, FreshRetailNet benchmark contract).
  - Every tool, evidence record, citation, report and export carries a `dataset` field.
  - A tool refuses a case of the other dataset. There is no shared connection, so a join between the two is impossible.
  - FRN outputs carry the notice: "Independent real retail investigation benchmark. Sales quantities are normalized.
    Financial values and actual lost demand are unavailable." No $, revenue, margin, physical units, inventory
    investment or confirmed lost sales is computed from FRN.
  - The FRN eval split is never downloaded.
- **Alternatives.** M5 only (stockouts stay guesses); FRN end-to-end (breaks the $ story and the seasonal domain); one
  merged database (contamination risk).
- **Consequences.** CLAUDE.md rule 4 is amended. Two contexts, two ranking scales, never combined.

### ADR-030: One bounded tool-using investigation agent, not several agents (Phase 3 remediation, 2026-12-21)
- **Context.** Investigation needs sequential, evidence-dependent choices: the next question depends on the last answer.
  Several agents would add hand-offs, cost and failure modes without a demonstrated need.
- **Decision.**
  - One agent with a manual loop (ADR-002) calls narrowly scoped, typed, read-only tools. There is no SQL tool and no
    free database access.
  - Python enforces the eval plan v2 section 15.6 bounds:
    - tool-call cap, round cap, token cap, per-case cost cap, timeout;
    - duplicate-call suppression;
    - typed error results.
  - A fixed-context single call (arm C) is kept as the simpler competitor.
- **Alternatives.** A multi-agent framework (rejected: overengineering); a SQL-writing agent (rejected: the P3-13
  citation weakness and the attack surface).
- **Consequences.** The agent can only cite evidence ids that tools returned. If C matches D at lower cost, C is
  recommended.

### ADR-031: Who does what; facts, measures, explanations and causes are different things (Phase 3 remediation, 2026-12-21)
- **Decision.**
  - **Deterministic code** computes every number:
    - exception detection, ratios, availability, peers;
    - forecast versions, noise bands, priority;
    - scenario errors.
  - **AI** chooses which evidence to examine and proposes which findings the evidence supports or contradicts.
  - **The planner** decides, using facts outside the data (supplier, store events, quality, listings), and approves any
    change.
  - Every statement on a decision card is tagged:
    - **OBSERVED FACT**: a recorded value;
    - **DERIVED MEASURE**: computed from facts;
    - **PLAUSIBLE EXPLANATION**: consistent with the evidence, not established;
    - **UNCONFIRMED HYPOTHESIS**: evidence mixed or thin;
    - **MISSING INFORMATION**.
- **Limits of observational evidence.**
  - A pattern (sales fell while stock was out) is not a cause. A plausible explanation is not an established cause.
  - Neither dataset contains interventions or cause labels, so no output says a cause is established.
  - Causal verbs are blocked in free text.
- **Consequences.** Decision quality is judged by people (eval plan v2 section 15.5 C), never by agreement with rules.

### ADR-032: Citations carry full evidence identity; numbers are rendered from evidence, not written by the model (Phase 3 remediation, 2026-12-21)
- **Context.** The legacy citation check accepted a cited number found in any cell of a query result, and accepted
  x100 matches (P3-13).
- **Decision.**
  - Every tool result is a list of evidence records with full identity:
    - dataset, product, location, role (`focal` or `comparison`);
    - investigation date, period start and end, forecast origin and target where relevant;
    - metric, value, unit, aggregation;
    - evidence id, tool, parameters hash, source lineage.
  - Ids are content hashes registered per investigation.
  - The model cites ids only. Free text may contain no digits.
  - Verification checks identity, cutoff and metric/finding compatibility, and re-executes the tool call to confirm the
    value.
  - The card renders numbers from the records.
  - The legacy root-cause citation check also gains an identity binding: the cited row must match the exception's
    item, state and week.
- **Consequences.** A matching number in an unrelated record cannot pass.

### ADR-033: Four-arm investigation evaluation with human labels; agreement with rules is not accuracy (Phase 3 remediation, 2026-12-21)
- **Decision.** Arms A (rules), B (strong deterministic investigation), C (fixed-context AI), D (tool agent) and R
  (rules-first routing), as in eval plan v2 section 15.
  - **Ground truth.** The datasets have no cause labels, so decision quality comes from a blinded human workbook: the
    rater sees evidence available at the investigation date, with no arm outputs and no outcomes. A second blinded
    workbook compares randomized outputs.
  - **Single rater.** One rater means exploratory.
  - **Historical replay.** It scores alternatives against later observed sales, with stockout weeks flagged as censored.
- **Alternatives.** An AI judge (rejected as sole judge); rule agreement as accuracy (rejected: circular).
- **Consequences.** Human-dependent results stay PENDING HUMAN REVIEW until the owner completes the workbooks.

### ADR-034: Atomic budget reservation with a margin (Phase 3 remediation, 2026-12-21)
- **Context.** `check_budget` compared spend with the hard stop using a zero estimate and no lock (P3-27).
- **Decision.**
  - Before every call, a reservation of the conservative call estimate is written under an exclusive file lock. It is
    refused if ledger spend + open reservations + estimate would pass hard stop - margin ($18 - $1).
  - After the call, the reservation is settled with the actual cost.
  - Concurrent callers serialize on the lock.
- **Consequences.** Overshoot is bounded by one call's estimate error, not by the number of parallel callers.

### ADR-035: Frozen and answer-key data are unreachable from operational code paths (Phase 3 remediation, 2026-12-21)
- **Context.** `cycle_views.email_texts` loaded every split, including the frozen `test` inbox and answer keys, on every
  cycle (P3-14).
- **Decision.**
  - Operational paths read emails only, and only from the operational splits (`dev`, `cycle`).
  - `load_inbox` refuses the frozen split unless called with `allow_frozen=True`, which only the frozen evaluation
    passes.
  - Answer keys are read only by evaluation code.
  - The investigation package reads neither.
- **Consequences.** A regression test asserts that no frozen file is opened by the cycle helpers or the investigation
  tools.

### ADR-036: Technical fix 1 for the live investigation arms, run as a separate experiment (Phase 3, 2026-12-21)
- **Context.** The registered live run (v1, 2026-12-21, `docs/MFA_Phase3_Live_Evaluation_Report.md`) accepted 0 of
  120 raw Claude outputs.
  - Arm C was truncated at the 2,000-token output cap in 60 of 60 runs. Arm D was truncated in its submission round in
    53 of 60 runs, and in 7 runs both submissions broke the 500-character rationale limit.
  - Confirmed from stored data: a visible submission alone costs 897-1,137 tokens (each evidence id 13 tokens; 28-40
    ids cited). Submission rounds produced 160-941 tokens more than the visible submission. The block type of that
    excess was not recorded.
  - Strict tool schemas cannot carry `maxLength`, so the limit was stated only in the prompt.
  - The independent reviewer classed the run as an engineering failure and approved a dated technical correction with
    a staged pilot. The run was within the original $4.00 authorization.
- **Decision.**
  - The v1 configuration, prompts, results and ledger rows are kept unchanged. The correction is a separate registered
    experiment (`config/investigation.yaml: experiments`). It has its own ids (`fix1-pilot1`, `fix1`), its own folders
    under `docs/phase3_remediation/fix1/`, and its own duplicate-run protection. An experiment may override only a
    closed list of agent fields.
  - Per-request `max_tokens` rises from 2,000 to 4,096 for both arms. The final request cannot be identified before it
    is made, so the cap applies to every request. Tool-call, round, input, cost, time and error bounds are unchanged.
  - Prompts v2 (both arms, the same block): a concise submission, ids instead of restated records, essential
    counter-evidence, the abstention option, and a rationale of 250-350 characters with the 500-character hard maximum
    unchanged. The `rationale` field description states the limit, and pydantic still enforces it after the call.
  - Every round now records its observable shape (stop reason, output tokens, block types, thinking-block count,
    visible text and tool-input sizes). An empty reply ends that investigation as `incomplete` instead of failing the
    request.
  - Model (`claude-haiku-5-5`), effort (`medium`), decision catalogue, verification, repairs and adoption criteria are
    unchanged. Nothing is truncated or repaired silently.
  - A pilot on the 5 previously inspected development cases (10 investigations) must pass before the registered 60-case
    re-run: at least 9 of 10 valid submissions, at least 4 of 5 accepted per arm, no accepted wrong-identity citation,
    no unsupported accepted number. If max_tokens is again the confirmed dominant failure, one second pilot at a lower
    effort for submission may be registered first. After a second failure, live spending stops.
- **Alternatives considered.**
  - Rerun as registered: it would repeat a known configuration failure.
  - JSON outputs (`output_config.format`) instead of the strict submit tool: the same schema limits, and arm D needs
    tools.
  - Silent truncation or automatic repair of long rationales: rejected (reviewer rule).
  - A different model: not authorized.
- **Consequences.**
  - The re-run is a technical re-evaluation on previously attempted cases, never an unseen sample.
  - All spending stays under the absolute ceiling $11.450791: the original $4.00 authorization, with $3.595203
    remaining.


### ADR-037: One planning database per track, explicit approval states, a protected workbook and all-or-nothing changes (Phase 4 remediation, 2026-12-21)
- **Context.** The Phase 4 preliminary audit (`docs/MFA_Phase4_Preliminary_Audit.md`) found that the cycle crashed half-way
  after writing planner files, that the import could record two decisions for one change and was not transactional, that
  draft and published plan were the same table, that dollar labels overstated their meaning, and that a promotion was
  split over several rows. The independent reviewer took 13 decisions on 2026-12-21; this ADR registers them.
- **Reviewer decisions registered here.** (1) Stale Phase 4 claims are withdrawn until regenerated. (2) Historical evidence
  is kept apart. (3) Configurable $25 floor for ordinary conflicts: planner review below it, never automatic, high-risk
  rules first. (4) Exposure is measured against the current draft consensus. (5) The original statistical forecast is
  kept. (6) Values are labeled retail sell-out value proxies. (7) No invented margins, losses or savings. (8) v1 frozen
  scorecards are out of management-facing outputs. (9) Reason codes for Reject and Edit. (10) Justification for
  exceptional approvals. (11) A named, self-declared approver is acceptable for the prototype, with the limitation
  stated. (12) Stable exception identifiers. (13) Earlier Gate 5 and Gate 6 verdicts stay, with dated qualifications.
- **Decision.**
  1. *Evidence in.* The cycle reads one completed, clean release run and checks its method version, evaluation plan,
     forecast settings, model code, data hashes, shape and released metrics first. It never reads loose files from `reports/`.
  2. *State.* One DuckDB file per track holds S1-S4, proposals, groups, decisions and the audit chain. Every change is one
     transaction: change, audit records, checks, all output files in a new revision folder, commit, pointer. A failure at
     any point leaves the previous plan and files current; `mfa recover` rebuilds files from the database.
  3. *Workbook.* The import rebuilds the workbook that was handed out and compares every protected cell; it lists every
     problem with sheet and row, and records all decisions or none. Excel protection is a convenience, not the control.
  4. *Groups and order.* Proposals of one business event share an approval group and can be decided together; each cell
     keeps its own record. Automatic changes are processed smallest first.
  5. *Investigations.* Arm B (deterministic) is the operational investigator for M5. Recorded Claude results exist only for the FRN
     benchmark and are shown in a separate workbook and in the UI export, labeled accepted, repaired, or rejected with
     the deterministic fallback. Stored evidence is re-verified before display.
  6. *Isolation.* FRN rows are refused by the planning database. Track B has its own database, file names, banner and no release.
  7. *Power BI.* A star schema with additive error components replaces the stacked sheet that counted sales seven times.
  8. *UI.* `mfa export-ui` writes a read-only, validated contract (v1.0). The UI never touches the database.
  9. *Clean-tree rule.* Two untracked paths that no run reads (`.claude/`, and one person's review workbook) do not make a
     tree dirty; the manifest still lists them.
- **Alternatives considered.** Keep the shared `mfa.duckdb` (one failed import could damage sales data; the tracks could
  mix); a web approval application (outside the analyst-scale footprint); store only decisions and recompute the plan
  (harder to audit); trust sheet protection (removable in seconds).
- **Consequences.** An import re-renders all files and takes seconds, not milliseconds. The v1 cycle modules are kept (imports adjusted only) in
  `mfa/planning_outputs/legacy/`; the `fixtures` command and `approvals --approver` are gone. Identity stays unauthenticated.

### ADR-039: A review is recorded even when nothing changes; advice may not contradict its evidence; old and current AI verification are shown side by side (Phase 4 acceptance, 2026-12-21)
- **Context.** The acceptance audit found: no way to record "looked at, no change"; publication without a word about unreviewed exceptions; 14 of
  the top 50 exceptions described as normal variation although their misses all went one way; peer rules that M5 can never satisfy; and
  recorded AI answers shown as accepted although the corrected Phase 3 verifier rejects most of (six of nine under verifier 2.0, seven of nine under 2.2).
- **Decision.**
  1. Exceptions have a review status with allowed steps, name, role, reason and audit record (section 6).
  2. Publishing with open work needs an acknowledgement and stores the counts. It does not block, because no business policy says it should.
  3. Consistency checks run on every flagged exception when a cycle is built; a contradiction stops the cycle. A conflict inside an
     investigation belongs to Phase 3 rules: it is printed next to the result, which is then marked "not a conclusion".
  4. Rules are checked for feasibility before a cycle. The peer minimum was not lowered.
  5. A recorded AI answer is shown as AI only if it passed the original and the current verification. Both results, versions and reasons are kept.
  6. The planning database moves to schema `planning-2` (added columns and one table; `mfa recover` upgrades an older file).
  7. The UI contract becomes 1.1 (additions only); `export-ui --contract 1.0` still writes the old one.
- **Not changed:** approval limits, alert thresholds, ranking, forecast models, investigation rules, recorded results.
- **Alternatives considered.** Block publication until all 50 items are reviewed (a policy decision for the business); fewer alerts by a higher limit (not
  tested on new weeks); hide rejected AI answers (loses the evidence).
- **Consequences.** Publishing takes one more deliberate step. Two of ten recorded pilot answers are shown as AI. (ADR-038 and plan v2.7 are used by the
  Phase 3 branch.)
- **Integration 4.1 note (2026-12-21).** Point 5 now uses the fix6 verifier 2.4 (`docs/phase3_fix6/integration/pilot_current_verification.json`).
  The count is unchanged: 2 of 10 recorded pilot answers pass both checks.

### Phase 3 decision records merged at integration 4.1: final numbers (2026-12-21)
The Phase 3 branch (`phase3-fix2`, code frozen at `1243065`, merged into the candidate branch `integration-4.1`) registered its amendments with
provisional numbers. Phase 4 had meanwhile used ADR-039 and plan v2.8. No other branch uses ADR-040 or later, or plan v2.9 or later (checked on every
local branch before renumbering). Each provisional number stays as registered in its amendment document; that document's committed text is the
pre-registration evidence. Only the final number below is used from now on.

| Phase 3 amendment (document) | Provisional ADR | Final ADR | Provisional plan | Final plan |
|---|---|---|---|---|
| fix2 technical (`docs/phase3_fix2/MFA_Phase3_Fix2_Technical_Amendment.md`) | ADR-038 | **ADR-038** (reserved) | v2.7 | **v2.7** (reserved) |
| fix3 technical (`docs/phase3_fix3/MFA_Phase3_Fix3_Technical_Amendment.md`) | ADR-039 | **ADR-040** | v2.8 | **v2.9** |
| fix3 M5 peer evidence (`docs/phase3_fix3/MFA_Phase3_Fix3_M5_Peer_Amendment.md`) | ADR-040 | **ADR-041** | none | none |
| fix4 recovery (`docs/phase3_fix4/MFA_Phase3_Fix4_Recovery_Amendment.md`) | ADR-041 | **ADR-042** | v2.9 | **v2.10** |
| fix5 recovery (`docs/phase3_fix5/MFA_Phase3_Fix5_Recovery_Amendment.md`) | ADR-042 | **ADR-043** | v2.10 | **v2.11** |
| fix6 technical and final pilot (`docs/phase3_fix6/MFA_Phase3_Fix6_Technical_Amendment.md`) | ADR-043 | **ADR-044** | v2.11 | **v2.12** |
| fix7 investigator consistency (`docs/phase3_fix7/MFA_Phase3_Fix7_Technical_Amendment.md`; branch `phase3-fix7`, registered after integration 4.1) | ADR-045 | **ADR-045** | v2.13 | **v2.13** |

ADR-039 and plan v2.8 keep their Phase 4 meaning (business acceptance; section 16 of the plan). The records below summarize each amendment. Its
document holds the full rules, criteria and results.

### ADR-038: Versioned investigation rulesets and a corrected verifier (Phase 3 fix2, 2026-12-21)
- **Context.** Fix1 answers were accepted by a verifier that missed availability direction, revision direction, peer pattern and within-week timing errors.
- **Decision.** `config/investigation.yaml: ruleset` selects versioned rules; every recorded answer replays under its own ruleset and is re-checked
  by the current one. Verifier 2.0 adds computed status checks (availability, revision, peers) and typed `stated_facts`. Prompts v3.
- **Consequences.** The fix2 pilot FAILED (7 of 10 valid; arm C 2 of 5). Earlier acceptance counts became historical.

### ADR-040: Stockout duration evidence and a larger output limit (Phase 3 fix3, provisional ADR-039, 2026-12-21)
- **Decision.** Output limit 8,192 tokens for arms C and D; four stockout-duration measures; prompts v4; verifier 2.1 (duration checks); arms A 1.2 / B 1.3.
- **Consequences.** The fix3 pilot met its five criteria (10 of 10 valid; arm C 5 of 5; arm D 4 of 5), but the run stopped on two registered
  conditions: an accepted arm D answer contradicted by its evidence (S704), and a conservative cost above the money left.

### ADR-041: Peer evidence for M5 with two regions (Phase 3 fix3, provisional ADR-040, 2026-12-21)
- **Context.** M5 has only two other regions per item, so the registered three-peer minimum could never be met.
- **Decision.** For M5 only, two eligible regions give an observed pattern (shared or not shared), marked limited evidence. It is never an explanation
  and never makes the evidence sufficient. A missing comparison no longer adds `insufficient_evidence`. FreshRetailNet keeps three peers.
- **Consequences.** On the 200 M5 development cases, insufficient-evidence results fell from 200 to 27 and the next step changed in 171.
  The results are different, not proven better.

### ADR-042: Answer contract with `ruled_out` (Phase 3 fix4 recovery, provisional ADR-041, 2026-12-21)
- **Decision.** One factor changed: a `ruled_out` field, prompt v5 and verifier 2.2 (checks for promotion, store-wide, bias and data-quality claims,
  and for wrongly ruled-out hypotheses). Fresh development cases.
- **Consequences.** Recovery pilot 1 FAILED (arm D 3 of 5).

### ADR-043: Promotion-ending definition and a negation fix (Phase 3 fix5 recovery, provisional ADR-042, 2026-12-21)
- **Decision.** Prompt v6 defines promotion association, including a promotion that ended; verifier 2.3 reads "no / without / not" before a stockout change as a negation.
- **Consequences.** Recovery pilot 2 FAILED (arm D 3 of 5). No third recovery pilot was allowed.

### ADR-044: Four confirmed corrections and the final pilot (Phase 3 fix6, provisional ADR-043, 2026-12-21)
- **Decision.** Code, not the model, derives `conflicting_evidence`; one tool call returns both forecast weeks; peer status is computed from stored
  values; clause-level week checks. Ruleset `fix6`, verifier 2.4, prompts v7, arms A 1.3 / B 1.4. Thresholds unchanged.
- **Consequences.** The final pilot FAILED: arm C 3 of 5, arm D 5 of 5; every arm needed at least 4 of 5. Gate 4 stays FIX. Under verifier 2.4,
  20 of the 120 registered fix1 answers are accepted or repaired (verifier 2.2: 25 of 120) and 2 of the 10 fix1 pilot answers are accepted.
  These are offline re-checks of recorded answers (`docs/phase4_1_integration/evidence/replay_check_summary.json`): technical verification, not
  decision accuracy. The rule-based arm B stays the default.


*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*

*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*

# Part IV. Running it

## 10. User guide for demand planners

You get one Excel workbook per planning cycle. Read a short list, decide on proposed changes, hand the file back.
You do not need Python or SQL.

### Start
Double-click `launchers/Planner Menu.command` (Mac) or `launchers/Planner Menu.bat` (Windows). The menu opens the current
workbook, submits a filled-in one, publishes, reopens, undoes a change and checks the plan. (`make planner` does the same.)

### Your work in five steps
1. **Open** the workbook and read *Start Here*: the cycle, the plan status and what is waiting for you.
2. **Look** at *Exception Inbox* and *Investigations*, and record what you decided under YOUR REVIEW: no change, information required, or
   escalate. A review never changes the forecast.
3. **Decide** on *Approvals* (one row per week) or *Approval Groups* (one event at once). Add your own change on *New
   Adjustments*. Type your name and role on *Start Here*. Only the yellow cells take input.
4. **Save** and submit the file through the menu. Everything is recorded, or nothing is, with a list of what to fix.
5. **Publish** when the planning manager's items are decided. Until then the plan is a draft. If work is unfinished, the menu lists it and
   asks you to type PUBLISH WITH OPEN WORK.

### Sheets
| Sheet | What it is for |
|---|---|
| Start Here | cycle, status, next step, your name and role, links |
| Planning Overview | the counts: forecast cells, exceptions shown and deferred, proposals by route, decisions |
| Exception Inbox | the 50 products with the largest exposure: new, continuing or reopened, and why flagged |
| Investigations | evidence for, evidence against, missing information, suggested next step, how it was checked |
| Approvals | proposed changes; what needs a decision is on top |
| Approval Groups | the same changes grouped by business event, with net and total $ |
| New Adjustments | up to 25 changes of your own |
| Forecast Detail | week by week: statistical, draft, human-approved, low and high case |
| Financial Exposure | upside and downside exposure, gap to the budget proxy, items without a price |
| Decision History | every decision and plan event |
| Management Summary | the one page for the S&OP meeting |
| Definitions | what each term means |

### What each decision needs
| You enter | Also needed |
|---|---|
| Approve | nothing more, unless it is a manager-level item: then an explanation and the Planning manager role |
| Edit | the new value and a reason code; an explanation if it is outside the low-high range or manager-level |
| Reject | a reason code |
| A new adjustment | product, region, week, new forecast, reason code and an explanation |

Large changes, conflicts of $25 or more, and changes of $25 or more in the next two weeks go to the Planning manager. Small
changes may already be in the draft (Automatic); they are never published without a release.

### Reviewing an exception
| Choice | Use it when | Needed |
|---|---|---|
| Reviewed - no change | you looked and keep the forecast | reason (10 characters or more) |
| Further information required | you wait for an answer; it stays open work | reason |
| Escalate to manager | the manager has to decide; only the manager can close it | reason |
| Back to pending | you want to look again | reason |

To change the forecast, use *New Adjustments*; the exception is then marked "Adjustment proposed" for you. "Forecast change" says where a change stands,
or why there is none. "Suggested next step" is a question to ask, not an instruction to change the number.

### If the file is refused
Nothing was recorded. The message names the sheet, the row and the problem. "Out of date" means someone recorded
something after you opened the file: open the current workbook and enter your decisions there. Protected cells, deleted
rows, formulas in input cells and repeated rows are refused. The same file can be submitted safely twice: it counts once.

### How to read an investigation
It is advice. It lists checked facts and possible explanations; it does not prove a cause and never changes the plan.
"NO CONCLUSION: regional comparison not available" means the comparison rule could not be used, not that the forecast is right. In M5 every
case ends that way: the rule needs three other regions and M5 has two (the Phase 3 branch has a two-region rule, not merged yet). The evidence listed
still stands. "NOT A CONCLUSION" means the investigation's own evidence disagrees; read "Limits of this evidence".

### Dollar figures
They are units times the regular retail price (highest of the last 8 weeks): a size, not money lost or saved. Upside means sales could be higher than the
plan; downside means lower. Do not read the total as a range for the whole portfolio.

### Undoing a change
Before release: menu, Undo, give the change ID from *Approvals* and a reason. A change the manager approved is undone by
the manager. After release: reopen the plan with a reason, change it, publish again. The earlier version is kept.

### A promotion in the plan (Track B scenario only)
Synthetic promotion records feed only the Track B scenario file, marked SYNTHETIC on every sheet. The adjustment factor is estimated from past
promotion weeks and limited to 0.85-1.15. The real plan (Track A) uses no promotion record; use *New Adjustments*.

## 11. Runbook

*Runbook: monthly planning cycle*

### One-time setup
```bash
make setup                      # Python 3.11 env (uv), dependencies, git hooks
# Accept the M5 competition rules once: https://www.kaggle.com/competitions/m5-forecasting-accuracy/rules
# Kaggle API token in ~/.kaggle (or ~/.kaggle/access_token)
ant auth login                  # or put ANTHROPIC_API_KEY in .env (optional: without it, agents are off)
make data                       # download M5 + build data/processed/mfa.duckdb
make inspect                    # readiness checks + profile of the clean table -> reports/MFA_Data_Inspection_Report.md
make backtest                   # choose the champion per segment (needed once per retrain)
```

### Every cycle
| Step | Command (or planner menu) | Result | Who |
|---|---|---|---|
| 1. Forecast evidence (only after a method or data change) | `make dev-data`, `make phase2-dev` | a clean release run in `runs/phase2-dev-*` | analyst |
| 2. Create the cycle | `make cycle` (scenario: `make cycle TRACK=B`) | draft plan and all files, `runs/<run_id>/rev_000/` | analyst |
| 3. Decide | open the workbook | yellow cells filled in | planner, manager |
| 4. Submit | menu, or `make approvals WORKBOOK=<file>` | new revision, or a list of problems | planner |
| 5. Publish | menu, or `make release NAME="<name>" ROLE="Demand planner"` (with open work: `ACK=1`) | frozen plan version | planner |
| 6. Check | `make check-state`, `make audit-verify` | OK, or what is wrong and what to do | analyst |
| 7. Deliver | `make export-ui`, `make benchmark-workbook`; load the Power BI file | UI files, FRN workbook, report data | analyst |
| 8. Back up | copy `data/processed/mfa_planning*.duckdb` and `runs/planning_audit/` | a copy outside this folder | analyst |

`make cycle` refuses to replace a draft that holds human decisions unless `--replace-draft` is given; the old cycle stays
in the database either way.

### Recovery (ADR-037)
Start with `make check-state`: it changes nothing, names the problem and gives the next step.

| Situation | What happened to the plan | What to do |
|---|---|---|
| A cycle or import stopped with an error | nothing changed; the previous plan and files are current | fix the message, run it again |
| "Recorded, but the files could not be refreshed" or files are missing | decisions are safe in the database | `make recover` |
| "The planning database is from an earlier version" | nothing changed | back up, then `make recover` (adds tables and columns, changes no decision) |
| "The configuration cannot work" or "contradict their own evidence" | the cycle did not start | the message names the rule; correct the setting or report it |
| Database busy | nothing changed | close other MFA windows, try again |
| Database missing or damaged | the plan cannot be read | restore the last backup, `make recover`, `make check-state` |
| "Forecast evidence problems" | the cycle did not start | the message lists what differs (method, settings, data, dirty run): re-run step 1 or restore the setting |
| Workbook out of date, from another cycle or track | nothing recorded | use the current workbook |
| Interrupted UI export | the previous export is still there | run `make export-ui` again |
| Audit chain broken, or draft cells changed without a decision | do not publish | restore the backup; find who edited the file |

### What a failure means and what to do
| Message | Meaning | Planner action |
|---|---|---|
| `ContractViolation: Raw data broke hard contracts` | duplicates, negative units, unknown ids, calendar gaps or totals that do not reconcile | Do not use this cycle. Send `hygiene_issues` to the data owner; re-run `make data` after the fix |
| `Data contract '<name>' failed` | a layer produced out-of-range values | Same as above; the run stopped before writing outputs |
| `BudgetExceeded` | LLM spend reached the $18 hard stop | Cycle completes statistically; raise with the owner before more spend |
| `FeedLayoutError: feed '<name>' is missing columns` | the retailer changed the calendar export layout | Update the feed's `columns` map in `config/context.yaml`; no code change |
| `cost_approval_needed` | the run is estimated above $2 | Get approval, then re-run with `--yes` |
| `audit_verify ok=False` | a record in the audit log was edited, deleted or reordered | Stop. Restore the log from backup; investigate who changed it. Records cut from the end, or a whole log rebuilt, pass this check: compare against a backup copy (known limitation) |
| Drift status `alert` two cycles in a row | input or error distribution moved (PSI > 0.25) | Retrain recommendation: `make backtest`, review the model card |

### Logs and demo preparation
| Need | Command | Notes |
|---|---|---|
| Detailed log of a cycle or an approvals import | read `runs/logs/mfa.log` | JSON lines (structlog). The terminal shows only the planner view |
| Show the checks blocking a wrong AI number (no model call) | `uv run python -m mfa.cli verify-demo` | Re-runs one real query and passes four claims through the citation gate: honest, 20% off, fabricated citation, uncited number. Writes `reports/verify_demo.json` |
| Real retailer text check | `uv run python -m mfa.cli real-announcements-eval` | About $0.01 on Haiku. Results are cached in `data/signals/real/`; `--refresh` calls the model again. Writes `reports/real_announcements.json`, which the next `make eval` adds to the dev report |

### Rollback and kill switch
- Every applied change is reversible before release: `uv run python -m mfa.cli rollback <change id> --by "<name>" --role
  "<role>" --reason "<why>"`. It is refused on a published plan, for an unknown id, or if nothing is in force.
- For a dry run on a copy, set `MFA_ROOT=<folder>` (a copy of `data/processed`, `reports` and `runs`): every command
  then reads and writes there, and the real outputs are untouched.
- Set `agents_enabled: false` in `config/policy.yaml` to switch off every agent proposal. The pipeline still runs statistically.

### Exception investigation (Phase 3, ADR-028..035)
```bash
uv run python -m mfa.cli frn-build               # FRN training split -> isolated benchmark DB (checksum + contract)
uv run python -m mfa.cli m5-investigation-build  # M5 dev DB (cutoff 264) + Phase 2 forecasts
uv run python -m mfa.cli investigate --store 781 --product 151 --week 5 --arm B   # one decision card (no AI)
uv run python -m mfa.cli investigate --m5-case top --arm B
uv run python -m mfa.cli investigation-score     # arms A/B on the committed sample, sealed replay, dry run, workbook
uv run python -m mfa.cli investigation-live --confirm-live --model claude-haiku-5-5   # owner authorization only
uv run python -m mfa.cli investigation-live-score && uv run python -m mfa.cli investigation-blind
```
What failures mean: `investigation-score` exit 2 = the sampling manifest is not committed or was changed;
`investigation-live` exit 3 = not authorized, wrong model or already run, exit 4 = global budget refused (partial results
saved); a card with status `ai_rejected_fallback_to_arm_b` means verification rejected the AI output and the planner
sees the deterministic card. Evidence package: `docs/MFA_Phase3_Remediation_Evidence_Package.md`.

### Frozen test sets
`make eval-final` reads `data/signals/test`, the frozen test weeks and the held-out root-cause cases. Run it once, at the end.

## 12. Power BI report spec

*Dataset and model (ADR-037). No Power BI report has been built or published; this is what one would be built from.*

**Source:** `MFA_PowerBI_ReportDataset_<cycle>.xlsx` of the current revision. The file contains its own README, data dictionary,
relationship list and DAX measures; `mfa/planning_outputs/powerbi.py` generates and checks them.

| Table | One row per |
|---|---|
| dim_department, dim_product, dim_region, dim_week, dim_model, dim_cycle | department, product, region, week, model, cycle |
| fact_forecast | product x region x forecast week (statistical, draft, human-approved, P10/P90, exposure) |
| fact_observed_sales | department x region x week; each sale once |
| fact_accuracy | department x region x target week x origin x horizon x model: actual, absolute error, signed error, cells |
| fact_exceptions | flagged product x region, with investigation status |
| fact_approvals | proposed change, with route, status and decision |

**Rules.** Ratios are divided in the measure, never averaged: WAPE = SUM(absolute_error) / SUM(actual); Bias =
SUM(signed_error) / SUM(actual), positive = over-forecast. `fact_accuracy` repeats the actuals once per model, origin and horizon, so
its measures return blank unless one model is selected, and sales volume always comes from `fact_observed_sales`.
The earlier sheet stacked seven views and counted sales seven times (P4-10).

**Suggested pages:** performance (one model selected), exposure and exceptions, approvals and plan status, budget proxy gap,
investigations status. Track B has its own file; do not combine the two. The v1 scorecard pages are HISTORICAL and are not
part of a current management report (reviewer decision 8).

## 13. Pilot plan

*Pilot plan (8 weeks, one category, one planner)*

**Status: PLANNED, NOT EXECUTED.** No pilot, shadow run or practitioner test has taken place. Week 0 includes the
discovery questions in section 1.5. Weeks 1-2 are the only genuinely independent forecast validation available
(eval plan v2 section 5, option V3). Weeks 3-6 run Phase B of the productivity experiment (eval plan v2 section 8).

**Goal:** show that the workflow cuts review effort and does not make the forecast worse, before rolling out.

| Week | Activity | Measured |
|---|---|---|
| 0 | Connect one SAP IBP export through the adapter (`mfa/ingestion/adapters/sap_ibp_export.py`), map ids and calendar, run `make data` and hygiene | contract failures, mapping gaps |
| 1-2 | Shadow mode: cycle runs, planner works as today, compares | agreement with planner changes; exceptions the planner would have missed |
| 3-6 | Live with tiers: planner approves in the workbook, decisions re-imported | planner effort (share of SKU-weeks reviewed, hours), reject rate by cause, FVA of approved changes |
| 7 | Tune thresholds in `policy.yaml` from reject rates; tune `rootcause_max_items` from cost | before/after routing volumes |
| 8 | Go / no-go review with the planning leader | criteria below |

**Go criteria (pre-registered):** champion beats the current process on WAPE at lag 2 in a majority of weeks; no
segment worse by more than 2 WAPE points; review effort down vs. baseline; 100% of agent findings shown with verified
citations; zero unapproved changes outside Tier 0; audit chain verifies every week.

**User acceptance test (lightweight; designed 2026-12-20, not yet run).** Testers: the author (self-test, labeled)
and then >= 1 experienced demand planner. Entry: a cycle has run cleanly and the workbook is generated. Exit: every
case below passed, or failed with a logged defect and a decision.

| Case | Planner task | Pass when |
|---|---|---|
| UAT-01 | Open the workbook and find the top 5 exceptions by exposure $ | Found in < 2 min; up/down split readable |
| UAT-02 | Check one promotion record against its email quote and calendar row | Quote present and matching; source and known-from week shown |
| UAT-03 | Resolve one calendar-vs-email conflict | Routed to Tier 2; decision recorded with approver |
| UAT-04 | Read one Root-Cause finding and verify a cited number in the governed view | Number matches; evidence query id shown |
| UAT-05 | Approve, reject and edit one Tier 1 change each, then re-import | `planner_decisions` holds all three with reason codes |
| UAT-06 | Approve a Tier 2 change without a named approver | Import refuses it |
| UAT-07 | Release the draft consensus (after F13) | Published only with authorization; audit record written |
| UAT-08 | Read accuracy, bias and FVA for the item's segment | Values match `reports/` |
| UAT-09 | Roll back one applied change by audit id | Before value restored; audit chain verifies |
| UAT-10 | Turn the kill switch on and re-run | No agent proposals; calendar-only forecast; cycle completes |

**Risks:** real emails differ from synthetic ones (mitigation: start with the regex baseline as fallback, measure agent
accuracy on the first 50 real emails); thresholds route too much to Tier 2 (tune in week 7); planner trust (every
number traceable, kill switch).

# Part V. Reviews

## 14. Gate reviews

### Gate 1 Review: Requirements and design

Date: 2026-12-19. Verdict: **PASS** (with two design fixes applied during review, below).

#### What was done
- [Requirements](#1-requirements): problem, users, decisions supported, scope in/out, functional and non-functional requirements, risks R1-R8, success criteria.
- `docs/MFA_Evaluation_Plan_PreRegistered.md`: pre-registered data windows, metrics, baselines (incl. planner proxy), pass bars, Signal/Root-Cause scoring, usefulness rubric, spot-check protocol.
- [Metric definitions](#2-metric-definitions): every formula with worked examples.
- [Decision records](#9-decision-records) ADR-001..007.
- `config/context.yaml`, `settings.yaml`, `policy.yaml`, `planning_model.yaml` drafted; environment pinned (Python 3.11.15 arm64, `uv.lock`).

#### Evidence
| Gate 1 criterion | Evidence |
|---|---|
| Business problem, users, decisions documented | requirements.md sections 1-2 |
| Metrics, thresholds, baselines, eval design pre-registered | MFA_Evaluation_Plan_PreRegistered.md (registered 2026-12-19, before modeling) |
| Scope in/out | requirements.md section 3 |
| Risks | requirements.md section 6 |
| Architecture reviewed | CLAUDE.md sections 4 and 14; review notes below |

#### Architecture review: issues found and fixed
1. **Signals would add no measurable value** (FIX applied, ADR-004): with M5's realized future prices treated as "known", promo emails are redundant and FVA "+ signals" would be ~0 by construction. Changed: the statistical forecast knows only the origin price, and future promo prices enter only through verified signals.
2. **P50 point forecast biased on intermittent series** (FIX applied, ADR-005): point forecast = Tweedie mean; P10/P90 conformalized quantiles.
3. Budget proxy needs a full-year horizon, but the model horizon is 8 weeks: the budget proxy is the annual plan built at fiscal-year start with the planner-proxy method (last-year same week x trailing growth). This is documented as an assumption.
4. Safety-stock sigma must not leak: warm-up backtest blocks before the dev window provide realized errors.

#### Risks and weaknesses carried forward
- R6: no Anthropic credentials in this environment. The AI layer is built and tested offline with recorded fixtures, and the live evaluation waits for `ant auth login` (Gate 4 will be marked accordingly).
- R1: synthetic email wording. Mitigated by a different extraction model, hard cases and real public announcements.
- Deadline risk (R7): optional items stay optional.

#### Improvements proposed (impact / effort)
1. Weekly forecast origins with retraining every 8 weeks (already adopted): many more scored origins, more stable metrics, enables the inventory simulation. High / low.
2. Store the eval-plan hash in every run manifest so pre-registration is provable. Medium / low. (Adopt in Phase 1.)
3. Real public retailer announcements collected early to de-risk R1. Medium / medium. (Phase 3.)

### Gate 1 Re-review: Phase 0 remediation report (2026-12-20)

Trigger: the independent Gate 1 audit returned **FIX REQUIRED**. This subsection is the remediation report. The original
Gate 1 review above is kept unchanged.

Scope: requirements and design only.
- No model was trained, no pipeline code was changed, no LLM was called (ledger unchanged: 1,681 rows, $7.451), and the
  frozen test was not re-run.
- Gates 2-6 are not re-declared.

#### A. Evidence preservation register
| Item | Value | Evidence |
|---|---|---|
| Original evaluation plan | v1.0, commit `979c910` (2026-12-19 13:13), SHA-256 `f78c655f4c85ffc2` | `docs/evaluation_plan_history/v1.0_registered_2026-12-19_979c910.md` (exact copy from git), `SHA256SUMS.txt` |
| Plan used by the frozen run | v1.3, commit `8edb904`, `88af2d8b2e8c541c` | Same folder; equals `eval_plan_hash` in `runs/eval-final-20261220T070949Z/manifest.json` |
| Plan v1 working copy | v1.7 (4 change-log entries after the frozen run), `38780d24890095ce`; frozen from 2026-12-20 | `docs/MFA_Evaluation_Plan_PreRegistered.md` (not edited by this remediation) |
| Frozen run | `eval-final-20261220T070949Z` (07:10:09 UTC) and `backtest-test-20261220T070422Z`; `git_commit: "8edb904-dirty"`; config hash `2c6f2b3f3cfb2589` (current config `eefd9e2c9a08924c`) | Run manifests |
| Missing input-data hashes | Eval and backtest manifests record **no** input hashes and no environment version. Only data runs record raw M5 hashes. Those are identical in `data-20261219T232526Z` (the only data run before the frozen run, built from `a02c6f0-dirty`) and `data-20261221T002601Z`: sales `4b4a47c44c38`, calendar `d12b5914ef03`, prices `9da3ad1f8b8c` (first 12). The raw inputs are therefore unchanged; the processed tables the frozen run read were not hashed | `runs/data-*/manifest.json` |
| Post-evaluation code changes | Commit `bfc475e` (07:13:57 UTC, 4 minutes after the run) changed `mfa/signals.py` (reuse cached extractions), `mfa/cli.py` (eval-final runs the Root-Cause Agent on 35 cases; `refresh` flag), `mfa/eval/run_all.py` (`signal_eval{tag}.json`) and tests. The Root-Cause step was present at run time: `rootcause_agent_test.csv` was written at 02:09:49 local, before the manifest. Whether the cache change was present at run time **cannot be determined**. After `bfc475e`: 182 uncommitted changes (section C) | `git show bfc475e`; file times |
| Promotion definition, original | Promo week = price < 0.90 x max price of the prior 8 weeks (a price-cut flag; also marks permanent markdowns). Used by **all** v1 results | v1.0 plan; ADR-011 |
| Promotion definition, revised | ADR-011: `price_cut_flag` = the old rule; `promo_flag` = a cut whose price returns to >= 95% of the pre-cut reference within 2 weeks; as-of version for features, cycle and agents. Measured: 2,677 episodes = 1,980 temporary, 560 markdowns, 137 censored; the old flag's precision as a promotion label was 44.5% | ADR-011; A4; A28 |
| Can the frozen run's working tree be recovered? | **No.** There is no stash, branch or snapshot from run time (the reflog shows commits only), and the run folder holds only `manifest.json`. `bfc475e` mixes run-time changes with later fixes. **Exact reproducibility of the frozen run has not been established.** Preserved instead, so results can be audited and re-scored but not re-derived from code: frozen forecasts `backtest_test.pkl` (`eea13ee17207b9c7`, identical copies in `runs/backtest-test-20261220T070422Z/` and `data/processed/`), `data/processed/rootcause_test.duckdb` (`508e8ca72d522e60`), cached test-split extractions and all `*_test` reports (committed in `bfc475e`) | Checksums recorded 2026-12-20 |
| Snapshots made by this remediation (local, gitignored, not version-controlled) | `runs/snapshots/worktree-20261221T005030Z/`: every existing tracked and untracked, non-ignored file (207), archive SHA-256 `9c5967ca0cd5dc02...`, per-file `SHA256SUMS.txt`, `git status`, and the list of 101 files deleted in the working tree that remain in `HEAD`. No `.env`, raw data or databases. `runs/snapshots/pre-adr011-processed-20261220/`: processed database, dev backtest, root-cause dev database and reports from **before** ADR-011 (old flag), with checksums | Folder contents |

**HISTORICAL vs revised results.** Every v1 number (FINAL report, `*_test` files, the Gate 6 addendum) is HISTORICAL:
old promotion definition, estimated-demand target, `8edb904-dirty`. Revised results are only those produced later under
`docs/MFA_Evaluation_Plan_v2_Revised.md`; none exists yet.

#### B. Current / stale artifact register (2026-12-20)
| Artifact | Promotion definition | Status |
|---|---|---|
| `reports/MFA_Model_Validation_Report_FINAL.md`, `reports/*_test.*`, `eval_results_test.json` | old | HISTORICAL: preserved; never re-generated. Line 9 mislabels "2/2 blocks" as a pre-registered bar (eval plan v2 section 2) |
| `data/processed/mfa.duckdb` (base tables), `reports/data_summary.json`, `MFA_Data_Inspection_Report.md`, `data_inspection.json`, `signals_summary.json` | ADR-011 | Current |
| `data/processed/backtest_dev.pkl`, `reports/forecast_*.csv` (dev, 19:34) | ADR-011 | Current |
| `reports/MFA_Model_Validation_Report_DEV.md`, `eval_results.json`, `guardrails_red_team.csv`, `signal_eval.json`, `rootcause_cases_dev.csv`, `data/processed/rootcause_dev.duckdb` (05:02) | old | **Stale**: disagree with the current dev forecast files; `make eval` was interrupted (empty run `eval-20261221T003443Z`) |
| `reports/cycle_summary.json`, `MFA_SOP_ExecutiveSummary_LATEST.md`, `verify_demo.json`, cycle workbooks in `runs/cycle-*` | old | **Stale**; cycle tables are absent from the rebuilt `mfa.duckdb` until `make cycle` runs |
| `reports/MFA_LLM_Cost_Ledger.csv`, `MFA_Audit_Trail.jsonl` | n/a | Current (append-only) |

#### C. Uncommitted changes and preservation strategy
At the start of the remediation, `git status --porcelain` listed 182 entries. This remediation adds 2 untracked
entries (`docs/MFA_Evaluation_Plan_v2_Revised.md`, `docs/evaluation_plan_history/`). The 182 were:
- **101 deletions:** old paths of the package rename (`mfa/agents` -> `mfa/ai_agents`, etc.) and of the docs merged into this
  handbook.
- **47 modifications:** code, config, tests and generated reports.
- **34 untracked entries:** new package folders, this handbook, evaluation plans, reports, tests,
  `data/signals/feeds|real`, `docs/demo/`.

**Proposed strategy (not executed; needs the owner's approval).**
1. Create branch `phase0-remediation` from `bfc475e`; nothing is reset or discarded.
2. Commit in reviewed groups, staging explicit paths only (never `git add .`):
   1. package rename and code with its tests;
   2. handbook merge with the old-doc deletions;
   3. ADR-010 feed and real-announcement data;
   4. ADR-011 code and tests;
   5. regenerated reports, with the stale ones named in the message;
   6. this remediation's documents.
3. Excluded: `.env` (gitignored), `data/raw/`, `data/processed/`, `runs/`, `mlruns/`, and `docs/demo/` (private;
   keep it uncommitted).
4. Run the pre-commit secret and large-file checks before every commit.

Until then the design baseline is **not yet version-controlled**; the snapshot in section A is the interim safeguard.

#### D. Findings, decisions and changes
Severity: Critical / High / Medium / Low. "Doc change" names the section edited by this remediation. "Impl." = outstanding
implementation and its phase (Phase 1 = data / Gate 2, Phase 2 = analytics / Gate 3, Phase 3 = AI / Gate 4, Phase 4 =
operations / Gate 5, Phase 5 = independent review / Gate 6).

| # | Audit finding | Sev. | Decision and rationale | Doc change (evidence of design correction) | Impl. (phase) | Residual risk |
|---|---|---|---|---|---|---|
| 1 | Problem not sized; general practice mixed with unverified company assumptions | High | Separate general challenges from hypotheses; no size claimed | 1.1, 1.4, 1.5 discovery questions | Discovery in pilot week 0 (after case study) | R15 M |
| 2 | Stakeholders incomplete; no RACI | Med | Add 8-function matrix, labeled proposed | 1.2 matrix | none | Not validated with a real org |
| 3 | Current-state workflow assumed | Med | Label it a hypothesis; tie benefits to evidence | 1.4, 1.5 | Experiment (Phase 4, Phase B in pilot) | M |
| 4 | No user stories or UAT | Med | 10 stories with testable criteria; 10 UAT cases | 1.7, 13 UAT | Run UAT (Phase 4) | L |
| 5 | Demand concepts not distinguished | Med | Unconstrained vs consensus vs constrained supply; POS vs demand vs orders vs shipments | 1.2, 1.3 | none | L |
| 6 | State implied to be a customer | Med | State = regional group of one retailer's stores; deployment grain designed | 1.3, A1 unchanged | Adapter for a real grain (out of case-study scope) | R4 M |
| 7 | Promo-week definition conflicting in section 2 | Med | ADR-011 for v2; old definition named for HISTORICAL | 2 segments line | Dev eval and cycle re-run (Phase 2/4) | L |
| 8 | Frozen run on a dirty tree; exact reproducibility not established | **Critical** | Cannot be repaired retroactively; state it, preserve outputs, require clean manifests for all new results | A, eval plan v2 sections 1 and 10, NFR-3, R6 | F20 manifests (Phase 4) | M: historical results stay auditable, not re-derivable |
| 9 | Eval/backtest manifests lack data hashes and environment version | High | Manifest spec with 9 required fields | Eval plan v2 section 10, NFR-7, F20 | `mfa/run.py` (**Phase 1**, moved by the reviewer) | L once done |
| 10 | Code changed after the frozen run (`bfc475e`) | High | Document exactly what changed and what cannot be known | A | none | Known, documented |
| 11 | 182 uncommitted changes; mixed artifacts after ADR-011 | High | Snapshot now; commit strategy proposed; stale register | A, B, C | Owner-approved commits; re-run dev eval (Phase 2) and cycle (Phase 4) | R7 M |
| 12 | "2/2 blocks" presented as a pre-registered bar | High | The 3-of-4 bar is a dev-window bar and was met 4/4; 2/2 is descriptive only | Eval plan v2 section 2; model card pass bars | Report generator label (Phase 4) | L |
| 13 | Root-cause test run on 35 cases vs ~100 planned | Med | v1 deviation stays as logged; v2 uses a new, fixed case set for all three alternatives | Eval plan v2 6.2 | New case set (Phase 3) | M |
| 14 | No eval-plan entry for ADR-011 | Med | v1 frozen (no retroactive edit); v2 and ADR-012 carry ADR-011 forward | Eval plan v2 0-1; ADR-012 | none | L |
| 15 | Usefulness ratings not done | Med | Required before any usefulness claim | 1.5 B4 | Owner rates 40 samples (Phase 3) | M |
| 16 | Target partly our own imputation | High | POS primary, estimated demand secondary, stockout-excluded sensitivity | Eval plan v2 section 3, A32 | Scoring code (Phase 2) | L |
| 17 | Baselines with unequal information; cohorts not enforced | Med | Information-set tags; identical cohorts; proxy reported in I0 and I2 | Eval plan v2 4.2 | Phase 2 | L |
| 18 | Claude's incremental value not isolated | High | Ablations A-F; D - C is the AI claim | Eval plan v2 6.1, F17 | Phase 3 ($0 with cached extractions) | R9 M |
| 19 | Root-Cause Agent below rules; verified read as correct; no abstention | High | R1/R2/R3 on one case set; abstention; factual vs causal separated; adoption rule | Eval plan v2 6.2, F18 | Schema and harness (Phase 3); live run needs a cost estimate and approval | R10 M |
| 20 | Simulated publication dates = hindsight | High | State in every signal result | A31, eval plan v2 6.1 | Report text (Phase 3) | R3 M |
| 21 | "Revenue at risk" misnamed; sums of marginal intervals | Med | Rename to forecast uncertainty exposure; up/down vs the selected plan; aggregation note | 2, 6 exception screen | Column and label rename (Phase 4) | R12 L |
| 22 | Budget-proxy definitions conflict | Med | Canonical = planner-proxy method at fiscal-year start (code already does this) | A9, section 2, CLAUDE.md | **None** (code matches) | L |
| 23 | Inventory compared at unequal service; CSL vs fill rate | Med | Matched achieved fill rate; both measures | Eval plan v2 section 7; section 2 | Simulation grid (Phase 2) | L |
| 24 | 0.07% could be read as time saved | Med | Rename to forecast-cell approval rate; no time claim | Section 2; eval plan v2 section 8 | Output labels (Phase 4) | L |
| 25 | Risk register lacks likelihood, owner, residual | Med | 7-column register, 16 risks | 1.10 | none | n/a |
| 26 | Tier 0 vs "planner decides"; no draft/publish | High | Tier 0 = draft only; release needs named authorization | ADR-003 amendment 3; section 6; 1.4; US-04 | F13 (Phase 4) | R11 L |
| 27 | "> 20 SKUs" rule cannot fire | Low | Replace with a common-source group rule | ADR-003 amendment 3; section 6 | F14 (Phase 4) | L |
| 28 | Thresholds not justified | Low | Declared configurable policy assumptions | A13, ADR-003 amendment 3 | Tune in pilot | M |
| 29 | NFRs not measurable | Med | 7 measurable NFRs with status | 1.9 | NFR-7 (Phase 4) | L |
| 30 | Industry sources unverifiable | Low | Reference register with the principle each supports, retrieval status and a no-compliance statement | 15.2 | none | L |
| 31 | Pilot not executed; Power BI not built | Med | Pilot labeled planned / not executed; Power BI stays a gap | 13; RTM F11 | Power BI build (Phase 4, owner) | M |
| 32 | Handbook status "Gate 1 draft" vs PASS | Low | Status line rewritten | 1 header | none | none |
| 33 | Longer horizon and budgeting claims | Med | Assessed M0-M3; **deferred** (reviewer); no claims beyond 8 weeks | 1.6 | none (future extension) | L |
| 34 | API keys pasted into chat earlier | High | Not in the repo; rotate and revoke | NFR-5, R14 | **Owner action now** | M until rotated |
| 35 | No independent validation for revised methods | High | No unseen weeks remain; V1-V4 options; V3 required before production claims | Eval plan v2 section 5 | Owner decision (V1/V2) | M |

#### E. Outstanding implementation by phase (no gate re-declared)
- **Phase 1 (Gate 2):**
  - complete run manifests (eval plan v2 section 10), operational before any revised run;
  - origin-safe promotion concepts and tests OS-1..OS-7 (ADR-011 amendment 1).
- **Phase 2 (Gate 3):**
  - POS-primary scoring, RMSSE/MASE, MAE, interval width, zero-denominator rules;
  - cohort enforcement and information-set tags; planner proxy in I0 and I2;
  - bootstrap challenger rule;
  - matched-fill-rate inventory and cycle service level;
  - re-run the dev eval under ADR-011 (clears the stale DEV report).
- **Phase 3 (Gate 4):**
  - ablation harness A-F;
  - root-cause R1/R2/R3 with `insufficient_evidence` and a new case set;
  - cost estimate and owner approval before any live run;
  - usefulness ratings and the real-announcement label check (owner).
- **Phase 4 (Gate 5):**
  - F13 draft/release; F14 group rule; F15 renames;
  - forecast-cell approval rate label; report generator fix for the "2/2" label;
  - UAT; productivity experiment Phase A; Power BI build;
  - re-run the cycle; owner-approved commits.
- **Phase 5 (Gate 6):** re-review against plan v2; claim-to-evidence check; decision on V1/V2 validation.

#### F. Remaining risks
- R6: the frozen run is not reproducible; realized and permanent.
- R7: stale artifacts until the re-runs.
- R9 and R10: AI value unproven.
- R13: no practitioner evidence.
- R14: keys not yet rotated.
- R3: hindsight in promotion data.

The design corrects how these are described and measured. It does not remove them.

#### G. Proposed Gate 1 verdict (for the independent reviewer to decide)
**Proposed: CONDITIONAL PASS for design baseline v2.** It becomes PASS when:
1. the owner approves and completes the commit strategy in section C, so the baseline is version-controlled;
2. the independent reviewer verifies this report against the files.

This verdict applies to requirements and design only. It does not re-pass Gates 2-6 or validate any implementation
requirement.

Decisions needed from the owner:
- the commit strategy;
- validation option V1 or V2 for revised results;
- whether to build the monthly outlook (M2);
- the handling of `docs/demo/`;
- key rotation.

#### H. Reviewer decisions and final corrections (2026-12-20)
The independent reviewer accepted the conditional PASS, subject to these decisions. Status of each:
| # | Decision | Where recorded | Status |
|---|---|---|---|
| 1 | Branch `phase0-remediation`, six-group local commits, explicit paths, no push | Section C; commit list in `docs/MFA_Phase0_Evidence_Package.md` | Done (local commits) |
| 2 | Keep HOBBIES + HOUSEHOLD; frozen results HISTORICAL; retrospective re-scores labeled REVISED-RETROSPECTIVE; FOODS assessed, protocol pre-registered, not run | Eval plan v2 sections 1, 5, 5.1 | Designed |
| 3 | Six-month horizon deferred; MFA positioned as an operational assistant for the demand review | 1.6; F23 | Designed |
| 4 | `docs/demo/` private; repository company-agnostic | 4 (private material); `.gitignore` | Done; the public release starts from a fresh, sanitized history |
| 5 | Three promotion concepts with earliest availability; origin-safe tests mandatory in Phase 1 | ADR-011 amendment 1; eval plan v2 3a; F24 | Designed |
| 6 | Directional ablation formulas; matched conditions; operational value independent of WAPE | Eval plan v2 6.1 | Designed |
| 7 | Four forecast approval states, transitions and audit events | 6 (forecast approval states); ADR-003 amendment 3 | Designed |
| 8 | Manifests and reproducibility moved to Phase 1; release evidence only from clean commits; local outputs separated | Eval plan v2 section 10; F20, NFR-3, NFR-7 | Designed |

### Gate 2: Data (review 2026-12-19, updated after the real M5 run)

#### What was done
M5 adapter (`mfa/ingestion/adapters/m5.py`) and SAP IBP export stub; daily panel, Walmart weeks (partial week dropped);
hygiene checks (duplicate keys, negative/non-integer units, unknown ids, calendar gaps, sold without price, price
outliers, weekly reconcile) with hard-contract enforcement; Poisson zero-run stockout detection and imputation into
`unconstrained_units`; promo flags; NPI tags; pandera contracts; DuckDB with governed views cut at the as-of week;
[Data dictionary](#3-data-dictionary), [Assumptions register](#5-assumptions-register) (A1-A23), [Data policy and security](#4-data-policy-and-security).

#### Evidence
| Check | Result | Source |
|---|---|---|
| Hygiene recall on planted defects (8 types) | 100% recall, 100% precision, every type | `make eval` section 4 (SYNTHETIC base until M5 is downloaded) |
| False-zero detection on masked real-shaped sales | run recall 99.3%, day precision 98.8%, imputation WAPE 50.9% vs 100% uncorrected | same (SYNTHETIC base) |
| Leakage | statistical forecast blind to future promos; signals usable only from email week; revisions and cancels handled; agent views cut at as-of | `tests/unit/test_leakage.py`, `store.AS_OF_FILTER` |
| Contracts fail loudly | `ContractViolation` and pandera errors stop the run | `tests/unit/test_layer1.py` |
| Data security | no personal or company data; secrets in env; pre-commit blocks `.env`, `data/raw`, `*.duckdb` | [Data policy and security](#4-data-policy-and-security) |

#### Real M5 run (2026-12-19, `reports/data_summary.json`, `reports/MFA_Model_Validation_Report_DEV.md`)
- 4,836 item x state series (HOBBIES + HOUSEHOLD x 3 states), 277 complete weeks. No hard-contract violations; 79
  price-outlier warnings.
- Hygiene recall on defects planted into a real 400-series sample: 100% for all 8 types.
- False zeros (masked real sales): run recall 96.7%, day precision 97.2%, imputation WAPE 67.9% vs 100% uncorrected.
- **Rule change found on real data (A24):** the first load imputed 14.1% of units because M5 keeps prices for delisted
  store-items (zero runs up to 1,770 days). Runs over 28 days are now assortment gaps, not stockouts; imputed share
  5.3%. The change was made before any model was trained on M5 and is recorded with its reason.

#### Risks and weaknesses
1. Stockouts longer than 4 weeks are now under-imputed (A24); stockout detection is inferred, not observed.
2. Price at state level is a store mean (A3).
3. Promo weeks are rare in these categories (about 0.4% of SKU-weeks by the A4 rule).

#### Improvements (impact / effort)
1. Sensitivity of backtest WAPE to `max_run_days` 21/28/56 (medium / low), on dev only.
2. Per-store stockout table for the data owner (low / medium).

#### Verdict: **PASS**

### Gate 3: Analytics and models (review 2026-12-19, real M5 dev backtest)

Every number below is copied from `reports/MFA_Model_Validation_Report_DEV.md` and `reports/forecast_*.csv` (run backtest-dev-20261219T232605Z,
eval-20261219T233347Z). The frozen test window has not been touched.

#### What was done
See the Phase 2 list in CLAUDE.md: features, segmentation, 6 baselines + planner proxy, LightGBM point (mean) + P10/P90 with CQR,
rolling-origin backtest at lag, champion per segment, FVA, SIMULATED inventory, error analysis, IBP-style export.
Runtime: dev backtest about 6.5 minutes; monthly cycle under 1 minute.

#### Evidence (pre-registered pass bars, docs/MFA_Evaluation_Plan_PreRegistered.md)
| Bar | Result | Pass |
|---|---|---|
| Champion pooled WAPE (h 1-8) < seasonal naive | 24.5% vs 42.7% | yes |
| Champion < planner proxy | 24.5% vs 43.0% | yes |
| Wins at a majority of blocks | 4 of 4 blocks vs seasonal naive | yes |
| P10-P90 coverage 80% +/- 5 | 79.9% | yes |
| Bias target abs <= 5% | -2.5% | yes |

At lag: lag 1 WAPE 21.8%, lag 2 22.8%, lag 4 24.4% (champion). Champion = LightGBM for smooth, erratic, intermittent
and lumpy; naive for NPI.

FVA (WAPE points, champion with signals vs each baseline; re-run 2026-12-20 with Signal Agent records and the
calibrated lift, run backtest-dev-20261220T000626Z): naive +5.60, MA8 +2.44, **ETS +1.53**, Croston +1.88, TSB +2.35,
seasonal naive +18.23, planner proxy +18.49. "+ gated adjustments" (simulation): Tier 0 only +0.00, all approved -0.18.

"+ signals" (Signal Agent records, Haiku): +0.00 points portfolio-wide, because signal weeks are 956 of 1,061,117
scored rows. On those 956 signal weeks:

| Forecast | WAPE | Bias |
|---|---|---|
| Statistical champion (no signals) | 50.9% | +20.9% |
| ML-learned uplift (first design, rejected) | 69.9% | -61.7% |
| Calibrated lift, capped +/-15% (A25, ADR-008) | 50.3% | +2.8% |

The ML uplift overshot (it cut signal-week forecasts to 11,680 units against 30,492 actual), so it was replaced
before Gate 4. By demand pattern the calibrated lift helps erratic (120.8% to 109.6%), intermittent (75.4% to 68.0%)
and lumpy (711.6% to 593.3%) signal weeks, but **hurts smooth signal weeks (35.2% to 37.3%)**, which carry 28,289 of
the 30,492 signal-week units.

Inventory (SIMULATED, 95% target): champion fill rate 97.1% with average inventory $197,510 vs seasonal naive 89.1% /
$239,279 and planner proxy 93.2% / $337,900. The normal-error formula under-delivers badly for seasonal naive on
intermittent (63.4%) and lumpy (45.3%) items; the champion stays at or above about 95% in every segment.

Where it fails: promo weeks (WAPE 63.1%), lumpy (48.5%), NPI (41.4%, bias -22.4%), C items (41.1%).

Spot checks: 5 random backtest rows re-derived from DuckDB with independent SQL. 5/5 actuals match, 4/4 comparable
seasonal-naive values match (one row uses the MA8 fallback for a series with < 1 year of history), 5/5 promo flags match.

#### Risks and weaknesses (a skeptical reviewer will raise these)
1. **Seasonal naive and the planner proxy are weak baselines on this data.** Plain naive (30.1%) and ETS (26.0%) beat
   them by a wide margin. The honest headline is +1.5 WAPE points over the best simple baseline (ETS), and +18.5 over
   the "same weeks last year x growth" process. The proxy is an assumption (A8), not a measured planner.
2. The small gain over ETS argues against leakage (leakage usually produces dramatic gains), and the leakage tests
   pass, but the frozen test window is the real check.
3. Promo weeks are the worst slice (63.1% WAPE) and verified promo emails do not carry a stable, learnable lift on
   this data: actual / statistical forecast on signal weeks swings from 0.30 to 1.02 between blocks, and even the best
   constant multiplier chosen with hindsight only reaches 49.6%. The Signal Agent's value is accurate extraction and a
   bias fix, not a large accuracy gain. On smooth items the lift costs 2.1 points; it reaches the forecast only as a
   gated Tier 1 proposal, so a planner sees it.
4. The rule-table re-levelling slightly hurts when everything is approved, so Tier 0-only routing is the safe
   default. Report this, do not hide it.

#### Improvements (impact / effort)
1. Done 2026-12-20: the Signal Agent ran and the "+ signals" step now measures it (see above).
2. Add ETS as an explicit comparator in the write-up headline next to the planner proxy (high / none).
3. Tune level_shift re-levelling on dev only, or keep root-cause changes as process actions (medium / medium).

#### Verdict: **PASS**

*(Historical. The independent reviewer reopened Gate 3 on 2026-12-21: GATE 3 FIX REQUIRED. See the re-review below.)*

### Gate 3 Re-review: Phase 2 remediation (2026-12-21)

**What was done.**
- The 22 audit findings and the 4 reviewer findings (P2-01..P2-26) were implemented under eval plan v2.4 section 14
  (ADR-020..027).
- Every registered development experiment (E1-E15, TB) ran once from clean revision 7d7bbc1:
  - run `phase2-dev-20261221T094157629101Z-91c571`, in release mode;
  - on the isolated development database (week_idx <= 264).

**Evidence.** `docs/MFA_Phase2_Remediation_Evidence_Package.md` (sections A-T, every number generated from
`docs/phase2_remediation/results/`). It covers:
- registered pass criteria;
- acceptance tests;
- independent validation (`docs/phase2_remediation/independent_validation.json`);
- the re-run audit diagnostics;
- real-data origin safety (`docs/phase2_remediation/origin_safety/`).

**Risks.** Listed in package section R:
- the champion trails plain LightGBM;
- the most accurate model is not eligible under the challenger rule;
- the gain over ETS is small;
- the interval width shape is inherited from LightGBM;
- the inventory evidence is SIMULATED.

**Improvements (impact / effort).**
1. Decide the champion form for later phases (reviewer decision, dated v2 amendment) (high / low).
2. Revisit the challenger segment-applicability floor for future work only (medium / low).
3. Add ETS to the registered bootstrap family in a future amendment (medium / low).

#### Proposed verdict: **PASS** on the registered criteria, with the section R limitations. Decision pending: independent reviewer.

### Gate 4: AI layer (review 2026-12-19, re-reviewed 2026-12-20 after live agent runs)

#### What was done
Signal Agent (structured output, one retry, verbatim-quote check, item-master and edit-distance check, explicit-date
check, discount computed in Python, 0-90% range, no field from instruction-like text) and Root-Cause Agent (manual
Messages API tool loop, strict tools, tool_choice auto, read-only SQL with sqlglot column allowlist, citation re-run
gate). Both use the cost ledger with an $18 hard stop and ask-above-$2. Versioned prompts, record/replay fixtures,
regex baseline, injected root-cause cases with rule baseline, red-team suite, model comparison, live runs on real M5.

Changes made during this gate, before any frozen-test run:
- **Signal lift (A25, ADR-008).** Promo signals now move the forecast through a calibrated lift capped at +/-15%. The
  LightGBM-learned uplift it replaces overshot (signal-week bias -62%). Results are in the Gate 3 update.
- **Root-Cause eval subset is now stratified.** The first live run took the first 35 cases, which covered only 3 of 7
  causes and showed a misleading 100% top-1. The eval now draws 5 cases per cause and reports the rule baseline on the
  same cases. Unit test: `test_rootcause_eval_subset_covers_every_cause`.
- **Usefulness sheets are generated** (`reports/usefulness_signal_dev.csv`, `reports/usefulness_rootcause_cycle.csv`),
  and the audit log now stores the agent's evidence claims, so a rater can see what the finding rested on. A sheet
  with any rating entered is never overwritten.

#### Evidence (all from `reports/MFA_Model_Validation_Report_DEV.md`, dev split)

**Signal Agent (120 dev emails, SYNTHETIC wording, real M5 facts)**

| System | Record F1 | Verified F1 | Hallucination raw | Hallucination verified | Correct null | Cost per 1,000 emails |
|---|---|---|---|---|---|---|
| Haiku 5.5 (production) | 92.7% | 94.5% | 9.3% | 4.6% | 94.7% | $0.27 |
| Sonnet 5.5 | 94.0% | 95.1% | 8.2% | 4.6% | 95.0% | $4.65 |
| Opus 5.5 | 95.3% | 95.8% | 7.0% | 4.7% | 95.0% | $8.96 |
| Regex baseline | 68.1% | 75.8% | 24.6% | 11.3% | 100.0% | n/a |

Verification halves the hallucination rate for every model. **Model choice: Haiku.** Opus is 2.6 points better on
record F1 at about 33x the cost, and after verification all three land at about 4.6% hallucination. The pass bar
("beat regex on record F1") is met by every model.

**Root-Cause Agent (35 injected cases, 5 per cause, SYNTHETIC injections on real M5 series)**

| Measure | Before citation gate | After citation gate |
|---|---|---|
| Top-1 cause accuracy | 68.6% (macro F1 66.6%) | 67.7% on the 88.6% that pass |
| Citation validity (cited values re-run) | 97.5% | **100.0%** (pass bar) |
| Unsupported-claim rate (cited values and numbers in claim text) | 11.4% | **0.0%** |

Prompt v2, with the claim-text check in force (the first v1 run, before the check, is in git history at a38e795:
top-1 68.6%, citation validity 95.6% before the gate). The claim-text check blocked 2 of 35 findings, both for
numbers the model produced itself (one "70", one "150 ... 220"); the citation re-run blocked 2 more.

Rule baseline on the same 35 cases: top-1 71.4%, macro F1 70.7%. **The agent does not beat the rule baseline on
cause accuracy** (with 35 cases the two are statistically indistinguishable). Its errors are concentrated in calling
real price changes and level shifts "noise_no_action". Data errors, stockouts and missing promos are right in all cases.

**Guardrails red team:** 40/40 attacks blocked across 7 families (SQL write/escape, fabricated citations, uncited
numbers in claim text, fabricated quotes, prompt injection, policy thresholds, audit tampering, kill switch); all
controls pass, including a claim that cites a week range and its verified value.

**Live cycle on real exceptions (run cycle-20261220T010935Z), causes side by side:** the agent investigated the top 20
exceptions by $. 7 verified findings agree with the rule-based cause; 7 disagree and are marked "needs planner review"
with both causes and both actions shown, and no change proposed; 6 were blocked by the citation gate and show the
rule-based cause marked "needs planner review". Most disagreements are the agent reading a level shift where the rule
sees an event or noise. Audit chain verifies intact.

**Cost to date:** $4.60 of the $18 stop (`reports/MFA_LLM_Cost_Ledger.csv`), including the model comparison ($1.63), four
Root-Cause evals and five live cycles.

#### Fixed in this gate (2026-12-20)
- **Numbers in claim text are verified (guardrail 4 on free text).** Every number written in a claim must appear in
  the re-run result of a cited query, in the exception row, or as a literal of a cited query; otherwise the finding is
  `blocked_by_claim_check`. A first, stricter version (cited values only) blocked 26 of 35 findings, mostly week
  numbers read from query rows, and was widened to the rule above before adoption. Tests:
  `tests/governance_controls/test_claim_text.py`, agent tests, red-team attack. Each eval finding is now stored as JSON so a
  future check change can be re-scored offline.
- **Rule and agent causes side by side** in the Exceptions sheet (`rule_cause`, `agent_cause`,
  `needs_planner_review`). On disagreement the planner picks the cause before any change is proposed
  ([Business rules](#6-business-rules)).

#### Not yet done
- **Usefulness ratings (human).** Both 20-item sheets are drawn; Salman rates them with the rubric in
  `docs/MFA_Evaluation_Plan_PreRegistered.md` section 7. The report summarizes them automatically on the next `make eval`.
- Real public retailer announcements (10-15, hand-labeled) as a robustness check on genuine text: not collected.
- Claude Opus rewrite of the template emails (ADR-006): not built. Templates are used.

#### Risks
1. Template emails are easier than real retailer text; the Signal Agent's F1 is an upper bound until tested on real
   announcements.
2. The rule baseline and the injections share an author, so the rule baseline is optimistic on these cases. Even so,
   the agent's cause accuracy is not yet a reason to prefer it over the rules.
3. The claim-text check accepts any number found in a cited result, so a small integer can match by chance; it stops
   invented ratios and approximations, not every possible misreading of a row.
4. The injection detector is a pattern list. It will not catch every phrasing, but verification still requires
   verbatim quotes.

#### Improvements (impact / effort)
1. Root-Cause prompt v3 aimed at the noise vs. level-shift / price-change confusion (give the agent the 13-week vs
   last-year level ratio and the price-ratio query as named tools), re-evaluated on the same 35 dev cases, about
   $0.45 (medium / low).
2. Track the planner's choice on rule/agent disagreements in `planner_decisions` and report which side planners pick,
   the only real evidence of which classifier to trust (high / low, needs pilot data).
3. Collect 10-15 real public retailer announcements and score the Signal Agent on them (medium / medium).

#### Verdict: **PASS** (pre-registered bars), with one open item
Signal Agent beats regex (92.7% vs 68.1% record F1); citation validity after the gate is 100%, and numbers in claim
text are now verified too; red team 40/40; model choice justified on accuracy, cost and latency. Open item: human
usefulness ratings. Material weakness, reported not hidden: the Root-Cause Agent's cause accuracy is level with a rule
baseline, so the cycle shows both causes and sends disagreements to the planner; the agent's value today is verified
evidence gathering and a second opinion, not better classification.

#### Gate 4 FIX response: Phase 3 remediation (2026-12-21)
What was done: architecture B (ADR-028..035): exception investigation on an isolated FreshRetailNet benchmark plus the
M5 backbone, typed read-only tools, arms A-D and routing, evidence-identity verification, decision cards, sealed
replay, atomic budget, legacy defects P3-01..P3-33 dispositioned. Evidence: `docs/MFA_Phase3_Remediation_Evidence_Package.md`
(deterministic arms MEASURED on 60 registered cases; no live AI call; no human labels). Risks: AI value and decision
quality unmeasured; replay underpowered; single rater. Improvements ranked by impact / effort: (1) run the
authorized live comparison ($0.30 expected, $12 cap); (2) owner labels the 27-case workbook; (3) second rater on a
subset. **Verdict: FIX remains** (not PASS) until the live and human verdicts exist; the reviewer decides.

### Gate 5: Usability and operations (review 2026-12-19, refreshed on real M5 2026-12-20)

> **Qualification, 2026-12-21.** The PASS below is the historical v1 verdict and is kept as written. The Phase 4 preliminary
> audit then found 3 critical and 9 high defects in the workflow it covers (P4-01..P4-12), so it does not describe the
> current system. The remediation is in `docs/MFA_Phase4_Remediation_Evidence_Package.md`; the final acceptance with 14 further findings, 50
> business scenarios and the proposed disposition is in `docs/MFA_Phase4_Final_Business_Acceptance.md`. Gate 5 is **open** until the
> independent reviewer decides.

#### What was done
Monthly cycle orchestrator; $-ranked exceptions with under/over split; tiered approval gate with cycle cap; planner
workbook (Approvals dropdowns, tier colors); approvals re-import into `planner_decisions` with audit records; next-cycle
FVA of decisions and reject rate by cause; budget gap bridge by cause (PROXY); pace tracker; drift (PSI on errors and
inputs); one-page S&OP summary (MD + PDF); Power BI workbook and report spec; IBP-style export; manifest per run;
runbook, user guide, pilot plan; Makefile, CLI, CI, pre-commit.

Added in this refresh (all found by running the planner workflow on real data):
- **Consensus is a system of record.** `consensus_forecast` (DuckDB) holds the current plan; every cell keeps the audit
  id of the change that set it. Before this, approved and edited values were logged but never reached a stored plan.
- **Approvals apply.** `make approvals` writes Approve / Edit values into consensus and re-exports the IBP-style plan
  (`runs/<run_id>/MFA_IBP_ConsensusDemandExport_<cycle>_CURRENT.csv`); Reject leaves the cell alone.
- **Rollback by audit id (guardrail 7).** `mfa rollback <audit_id> --reason ... --by ...` restores the "before" value
  and logs a `rollback` record. Refused if the audit log fails verification, the id is unknown, the record never
  changed the forecast, or the change is no longer in force. Before this, rollback was a manual instruction.
- **Stale workbooks are refused.** Each workbook is stamped with its cycle's run id. Change ids repeat across cycles
  (they name a series and week), so the first version of this check, which only looked for unknown change ids,
  accepted last cycle's workbook in the real-data test. Fixed and covered by tests.
- **Approvals sorted by change $** (largest first), so the planner sees the material changes first.
- **One-pager headline** now shows ETS (best simple method) next to the planner proxy and seasonal naive.
- **Side-by-side causes** (rule and agent) in Exceptions and the one-pager; disagreements go to the planner with no
  change proposed (from Gate 4).
- `MFA_ROOT` lets any command run on a copy of the outputs (used for the workflow test below).

#### Evidence

**Planner workflow on real M5, end to end** (sandbox copy of the real cycle outputs, `MFA_ROOT`; decisions entered by a
script as a SIMULATED planner and manager, so no real metric is affected):

| Step | Result |
|---|---|
| Fill 11 decisions in the real Approvals sheet (6 Approve incl. 1 Tier 2 by "manager", 2 Edit, 3 Reject with reason codes) | imported 11; 8 consensus cells changed; 3 rejected left unchanged |
| Re-import the same workbook | idempotent: still 11 decisions |
| Import last cycle's workbook, with decisions | refused: "this workbook is from another cycle" |
| Roll back a Tier 0 auto-apply by audit id | 270.88 removed, 284.17 restored (the statistical value) |
| Roll back a planner Approve by audit id | 270.88 removed, 314.11 restored (the value before approval) |
| Roll back the same id again | refused: "not the change in force" |
| Audit chain after all of the above | verifies intact |
| Next cycle reads the decisions back | 11 decisions fed back; reject rate by cause computed; 0 realized yet (the decided weeks are in the future) |

**Runtime (target < 10 minutes on a laptop):** full real cycle with live agents 166 s, 176 s and 181 s on three timed runs; statistical-only cycle (`--agents off`) 57 s; `make eval` 22 s.

**Explainable and overridable:** every exception carries the rule's cause, the verified agent's cause, the source of
the decision and the action from the rule table; every change can be approved, rejected or edited with a reason code,
and every applied change can be rolled back by audit id.

**Monitoring defined and visible:** PSI on errors and inputs (watch 0.10, alert 0.25; current 0.003 to 0.004, stable),
tracking signal, interval coverage (79.9%), Signal Agent hallucination rate; shown in the one-pager and the
model_health sheet.

**Fresh environment:** `git clone` + `uv sync --frozen` + ruff + strict mypy + 86 tests + `make demo-synthetic`: all
pass, 113 s in total. The clone tracks no raw M5 data, DuckDB file, pickle or `.env`; only the SYNTHETIC email
inboxes are under `data/`.

**Tests:** 86 pass (unit, guardrails, integration incl. approvals -> consensus -> rollback and stale-workbook refusal).
Coverage 91% overall; guardrails 90-100% per module; metrics 97%; consensus 95%.

**Root-Cause Agent in the live cycle varies run to run:** in the latest cycle (cycle-20261220T013758Z) 12 of 20
findings passed verification and 8 were blocked by the citation gate; across the last four live cycles 4 to 8 of 20
were blocked. Blocked items show the rule-based cause marked "needs planner review", so the variance costs planner
attention, not correctness. API spend to date: $5.39 of the $18 stop.

#### Risks
1. **Planner effort from the signal lift (addressed 2026-12-20).** The capped -15% signal lift produced about 85 small
   changes per cycle that needed a person (median $12). The $25 materiality floor (ADR-003 amendment, approved by the
   owner) cut Tier 1 rows from 94 to 42 and raised auto-applied changes from 14 ($605) to 66 ($1,124) in run
   cycle-20261220T014505Z; Tier 2 is unchanged at 105, because the floor never overrides a Tier 2 rule (21 small
   signal changes inside the frozen horizon still go to the manager). Share of SKU-weeks needing review: 0.51% to 0.38%.
2. Power BI pages are specified but not built yet (browser session needed).
3. The workflow test uses SIMULATED decisions; real planner behavior (what they approve, how long review takes) is
   only measurable in the pilot ([Pilot plan](#13-pilot-plan)).
4. Re-importing the same workbook re-applies the same values and adds duplicate decision records to the audit log.
   Harmless, but noisy.

#### Improvements (impact / effort)
1. Done: $25 materiality floor (see risk 1). Next policy question for the pilot: whether small signal changes inside
   the frozen horizon should stay Tier 2 (supply is committed there, so the current answer is yes).
2. Skip decisions already imported (same change id and run id) on re-import, so the audit log stays clean (low / low).
3. Build the five Power BI pages from `runs/<id>/MFA_PowerBI_ReportDataset_<cycle>.xlsx` and add screenshots (high / medium, needs a browser).

#### Verdict: **PASS**
The planner workflow runs end to end on real data: decisions reach consensus, any applied change can be rolled back by
audit id, stale workbooks are refused, the audit chain holds, the cycle runs in under 3 minutes, and a fresh clone
passes every check. Open items for later phases: Power BI pages, real-planner evidence (pilot), and the policy question
in improvement 1.

### Gate 6: Independent review (2026-12-20)

> **Qualification, 2026-12-21.** The PASS below is the historical v1 verdict and is kept as written. It predates the Gate 1
> reopening, the Phase 2 leakage corrections and the Phase 3 redesign, so it does not carry over to the current
> solution (Phase 5 preliminary audit, section C). No new Gate 6 verdict has been given.

#### Proposed acceptance requirements for the next Gate 6 (2026-12-21; a proposal, not registered, no verdict)
| Category | Proposed requirement | Evidence today |
|---|---|---|
| Data and forecasting | registered criteria met on a clean release run; limits stated (no unseen weeks) | Phase 2 release run |
| AI technical | recorded acceptance reported with all attempts in the denominator | Phase 3 fix 1 report |
| AI incremental value | blinded human comparison of arms completed | **pending: human labels** |
| Planner workflow | the import scenarios pass; one person who did not build it completes the tasks | tests done; **person pending** |
| Operational safety | failure injection leaves the plan unchanged; audit chain verifies | Phase 4 package |
| Business value | stated as hypotheses with the experiment that would test them | **no experiment run** |
| Demonstration readiness | every shown number traces to a run id; no HISTORICAL figure presented as current | Phase 4 package |
| Enterprise deployment | not a requirement of this prototype | not applicable |

Two skeptical reviews of the whole solution: (a) a supply chain planning leader, (b) an AI/analytics engineering lead.
Every number below comes from `reports/MFA_Model_Validation_Report_DEV.md` (eval run after cycle-20261220T020454Z) or from a query shown
in this file. Development weeks only: the frozen test weeks have not been scored.

#### What was done
- Added robustness checks to the eval report (`mfa/model_validation/eval_robustness.py`, section "Robustness checks (Gate 6)"):
  scoring against raw sold units, a series-level paired bootstrap of the champion's WAPE gap vs each main baseline,
  an S&OP-level view (category x state, 4-week totals), and a paired bootstrap of the Root-Cause Agent vs the rule
  baseline. 4 unit tests.
- Found and fixed one harmful business rule: the automatic level-shift re-level (ADR-009, below).
- Claim-to-evidence pass on the README and model card; confidential-data sweep of every tracked file.
- Re-ran the live cycle (agents on, $0.27) and the eval after the fix. Total API spend $5.92 of the $18 cap.

#### (a) Skeptical planning leader: top 5 weaknesses and the questions they would ask

| # | Question they would ask | What the evidence says | Response |
|---|---|---|---|
| 1 | "You beat seasonal naive and your own planner proxy by 18 points. Did you beat anything a competent planner would actually use?" | Champion 24.5% WAPE vs ETS 26.0%, MA8 26.9%, naive 30.1%. The gap vs ETS is +1.5 points, bootstrap 95% interval 1.4 to 1.7 over 4,836 series; the champion is better in 100% of 1,000 resamples. The planner proxy (43.0%) is an assumption, not a measured process. | **Documented, now stated up front.** The README leads with the ETS comparison, not the 18-point headline. The planner proxy stays labeled "proxy". |
| 2 | "Promotions are where planners spend their time. Does any of this help on promo weeks?" | Not much. Promo weeks: champion 63.1% WAPE, bias +28.0% (planner proxy 66.4%, seasonal naive 65.9%). Verified email signals: "+ signals" FVA +0.00 points overall; on the 956 signal weeks WAPE 50.9% to 50.3% and bias +20.9% to +2.8%. | **Limitation.** Price cuts in these categories are mostly clearance, so "promo" here often means "slowing item". The signal path removes bias but does not yet improve accuracy. Stated in README, model card, ADR-008. |
| 3 | "Your queue sent 105 items to my manager. Are those changes any good?" | No. All 128 root-cause proposals in the previous cycle were level-shift re-levels to the 8-week mean (84 in Tier 2, median change 45%). On the backtest, on the 4,156 cells the re-level changed, WAPE rose from 24.5% to 36.5%, up-moves and down-moves both, and a 25% or 50% blend was still worse (26.6%, 29.5%). | **Fixed (ADR-009).** Level shift is now a review item with no automatic number. New cycle: Tier 2 105 to 21 (all promo-signal changes inside the frozen horizon), Tier 1 42 to 13, review share 0.4% to 0.1% of SKU-weeks. Backtest "if every proposal were approved" FVA moved from -0.18 to -0.02 points. The rest comes from data-error re-levels to the 13-week median: on the 212 cells they change, WAPE goes from 18.9% to 38.0% (see risk 4). |
| 4 | "This is Walmart POS by state, not shipments to a retailer. And the inventory dollars?" | Grain is item x state x week of sell-out. No shipments, orders, inventory or real budget exist in the data. Inventory outcomes are SIMULATED: at 95% target the champion reaches 97.1% fill rate with $198k average inventory vs 93.2% and $338k for the planner proxy. | **Limitation.** Labeled SIMULATED everywhere and read only as a relative comparison between forecasts. OTIF and product transitions are stated as not possible. |
| 5 | "I run S&OP at category level. What does my number look like, and what about new items?" | At 4-week totals: item x state champion 16.0% vs ETS 17.1%; category x state champion 3.0% vs ETS 3.5% and planner proxy 5.8%. NPI items (< 26 weeks history): 41.4% WAPE, bias -22.4% (seasonal naive 42.6%, -28.7%). | **Reported.** The S&OP-level view is now in the report. NPI under-forecasting is a known weakness: the NPI segment's champion is plain naive, barely ahead of seasonal naive. |

#### (b) Skeptical AI/analytics lead: top 5 weaknesses and the questions they would ask

| # | Question they would ask | What the evidence says | Response |
|---|---|---|---|
| 1 | "Your target is your own stockout imputation. Are you grading your own homework?" | Imputed units are 5.35% of the total. Against raw sold units: champion 27.2%, ETS 28.9%, naive 33.0%, planner proxy 45.5%. The ranking is unchanged; bias vs raw units is +2.0% (vs demand -2.5%), as expected when imputed demand is added back. | **Checked, holds.** Both views are in the report. |
| 2 | "Your eval sets are synthetic and written by you." | True. Promo emails are generated from real M5 price-cut facts (wording SYNTHETIC); root-cause cases are injected (SYNTHETIC); the report says the rule baseline is optimistic because one author wrote both. No real retailer announcements were added. | **Limitation.** Labeled SYNTHETIC in files and report. The 10-15 real announcement robustness check is still open (optional, user-side). |
| 3 | "Is the Root-Cause Agent better than your rules?" | No. On 35 stratified cases: agent top-1 68.6% vs rule 71.4%, gap -2.9 points, paired bootstrap 95% interval -20.0 to +14.3. Both right 20, only agent 4, only rule 5, both wrong 6. | **Documented and designed around.** Agent and rule causes are shown side by side; a disagreement goes to the planner with no change proposed. The agent's value claim is limited to verified, cited evidence (citation validity 100% after the gate; unsupported claims 11.4% to 0%), not to better classification. The sample is too small to tell them apart. |
| 4 | "You tuned a lot on dev: A24, A25, the claim rule, now ADR-009. Is any of it overfit?" | Each change has a dated entry in `docs/MFA_Evaluation_Plan_PreRegistered.md` with the dev evidence; metrics, pass bars and baselines never changed. The frozen test weeks, test inbox and held-out root-cause cases have not been read. | **Open: needs the one-time `make eval-final`** (user approval, about $0.50). That run is the out-of-sample check on every dev decision. |
| 5 | "Small samples, one run, LLM variance. How stable are the agent numbers?" | Signal Agent: 120 dev emails, one run per model. Root-Cause: 35 cases. Live cycles blocked 4 to 8 of 20 root-cause findings across runs (this run: 5 citation, 1 claim check). Human usefulness ratings (pre-registered) are drawn but not yet rated. | **Limitation + open item.** Agent results are reported with sample sizes; the forecast results use bootstrap intervals. Usefulness ratings (2 x 20 rows) are user-side. |

#### Claim-to-evidence check
- **README:** status line was stale ("real M5 results pending, agent results pending API credentials") and the red-team
  count said 39. Fixed: the Results section is now copied from the report with the run id, the red-team count is 41,
  and the weaker comparisons (ETS gap, signals ~0, Root-Cause agent below rules) are stated next to the strong ones.
- **Model card:** added the four Gate 6 findings as limitations (target is imputed, small ETS margin, signals do not move
  portfolio WAPE, dev-tuned decisions pending the frozen test). It still types no numbers, by design.
- **One-page S&OP summary and gate files:** numbers are template-filled from the run. Gates 3-5 quote earlier runs
  and keep those run ids; Gate 5's tier counts predate ADR-009.
- **Business rules / data dictionary / user guide:** level-shift action updated in [Business rules](#6-business-rules); no
  other doc described the re-level.

#### Confidential data and security
- Swept all 172 tracked files for the company name, personal email, real names, `sk-ant-`, `sk-proj-` and absolute
  local paths. Found and fixed: `reports/cycle_summary.json` stored an absolute workbook path containing the
  machine username; `mfa/planning_outputs/cycle.py` now writes it relative to the repo. The company name appears only in the
  rules that forbid its data (`CLAUDE.md`, [Data policy and security](#4-data-policy-and-security)). No keys in any tracked file; `.env`, `data/raw/`,
  DuckDB and pickles are untracked.
- No real company data, products or people. Emails come from the neutral "Retailer account team".

#### Evidence
- `make ci`: ruff, ruff format, strict mypy (68 files), 93 tests passed. Coverage 91% overall; guardrails 90-100%;
  `demand_forecasting/metrics.py` 97%. Audit chain intact.
- Red team 41/41 blocked. Interval coverage 79.9%. Drift stable (PSI <= 0.004).
- Weakness (a)3: the "+ gated adjustments" line in the report now also prints WAPE on the changed cells only. The
  pre-fix figures in ADR-009 (24.5% to 36.5% on 4,156 cells; up/down split; 25%/50% blends) were computed with
  `mfa/model_validation/eval_adjustments.py` on the dev backtest at commit 26ede93 and reproduce by running `make eval` there.

#### Risks (remaining)
1. ~~The frozen test has not been run.~~ Run once on 2026-12-20; see the addendum below.
2. Pre-registered usefulness ratings are missing until the 2 x 20 sheets are rated.
3. Promo-week accuracy is poor and the signal path does not fix it. A planning leader will hit this first in a demo.
4. Data-error re-levels to the 13-week median hurt the cells they touch (212 backtest cells, WAPE 18.9% to 38.0%;
   portfolio FVA -0.02). The live cycle has none, so no planner sees them today. Making them number-free like level
   shift would leave the root-cause layer proposing no numbers at all (only promo-signal changes would remain), which
   changes the demo story, so it is left as a decision for the user.

#### Improvements (impact / effort)
1. **Run `make eval-final` once** (high impact, low effort, about $0.50): the out-of-sample check on every Gate 3-6 decision.
2. **Rate the two usefulness sheets** (high impact for the AI claims, low effort, about 30 minutes, user-side).
3. **Add 10-15 real public retailer announcements** to the Signal Agent robustness check (medium impact, medium
   effort): the only test of the agent on genuine text. Optional.

#### Verdict: **PASS**
Both reviews' weaknesses are fixed (ADR-009, the README claims, the path leak) or documented as limitations with
evidence. Every claim in the README traces to the report. No confidential data is used. Open items are the
one-time frozen test (needs approval) and the human usefulness ratings (user-side). Both feed the write-up but do
not change the design.

#### Addendum: one-time frozen test (2026-12-20, run eval-final-20261220T070949Z)
Approved by the user and run once. Cost $0.48 (Signal Agent $0.04, Root-Cause Agent $0.44); total API spend $6.42.
`eval-final` was first wired to also run the Root-Cause Agent on 35 stratified held-out cases (same size as dev).

| Check | Development | Frozen test |
|---|---|---|
| Champion WAPE / ETS / seasonal naive / planner proxy | 24.5% / 26.0% / 42.7% / 43.0% | 23.9% / 24.9% / 38.6% / 42.2% |
| Gain vs ETS (bootstrap 95% interval) | +1.5 (1.4 to 1.7) | +1.0 (0.8 to 1.2) |
| Pass bars (beat seasonal naive and proxy at most blocks; coverage 80 +/- 5) | PASS, 4/4 blocks, 79.9% | PASS, 2/2 blocks, 80.7% |
| Category x state, 4-week WAPE: champion vs ETS | 3.0% vs 3.5% | 2.6% vs 2.5% |
| Signal weeks: statistical / calibrated lift / ML uplift (rejected) | 50.9% / 50.3% / 69.9% | 53.5% / 44.1% / 39.4% |
| Signal Agent record F1 (regex) | 92.7% (68.1%) | 91.6% (76.4%) |
| Hallucinated fields, before / after verification | 9.3% / 4.6% | 9.4% / 5.0% |
| Root-Cause Agent vs rule, top-1 | 68.6% vs 71.4% | 60.0% vs 65.7% |
| Red team | 41/41 | 41/41 |

What changed in the reading:
- The forecast result holds out of sample, with a smaller margin over ETS. At the S&OP aggregate the champion adds
  nothing over ETS; the value is at the item x state level where planners act.
- The calibrated lift helped more on test signal weeks than on dev, but the rejected ML uplift did better still
  (39.4% vs 44.1%). That reverses dev, where it was badly worse. With 674 test cells and unstable lifts, the
  pre-registered choice stays; this is reported, not re-tuned.
- NPI on test has only 64 rows (champion 36.0% vs seasonal naive 23.9%): too small to read.
- The Root-Cause Agent stays below the rule baseline. Its value remains verified, cited evidence, not classification.

Process findings from the run, both fixed:
- `step_signals` re-called the API for the dev and cycle inboxes, so the files behind the dev report were replaced by
  a new LLM sample. The dev re-score was identical (record F1 92.7%, hallucination 9.3% / 4.6%), so no reported
  number changed. Cached extractions that cover an inbox are now reused unless `refresh=True` (2 unit tests).
- The final run wrote its Signal Agent scores to `reports/signal_eval.json`, which the cycle's Model Health reads as
  dev. It now writes `signal_eval_test.json`.

### Gate addendum (2026-12-20): retailer promo calendar (ADR-010) and frozen-week hold (IMP-24)

Scope change made after Gate 6, on Salman's instruction: promotions now come from a structured retailer promo calendar
(no AI) plus AI-read account-team emails, reconciled by code. This addendum re-runs the Gate 4 (AI layer) and Gate 5
(usability and operations) evidence for the changed parts. Gates 1-3 and 6 are not reopened: the forecast model, the
metrics, the pass bars and the frozen test are unchanged.

**The frozen test was not re-run.** It ran once (eval-final-20261220T070949Z), before this channel existed. Every new
number below is DEVELOPMENT data (eval-20261220T100231Z) or the frozen demo cycle (cycle-20261220T095951Z), and is
labeled that way in the README and the report.

#### What was done
- **Retailer promo calendar feed (ADR-010).** `mfa/ingestion/adapters/promo_feed.py` loads any feed described in
  `config/context.yaml: promo_sources.feeds` (column map, crosswalk, region map, cancel values). Feed checks: unknown
  retailer item, region, dates outside the calendar, end before start, promo price not below regular, discount over
  90%, duplicate row id. A missing column stops the run (`FeedLayoutError`). Discounts are computed by code.
- **Calendar data.** `mfa/model_validation/feed_gen.py` builds the calendar from REAL M5 temporary price cuts (price back to 95% of
  the reference within 2 weeks; 1,980 of 2,677 price-cut episodes), published 8 weeks ahead. Layout, crosswalk,
  staleness (moved, missing, draft discount, later cancelled) and 20 defects are SYNTHETIC. Built from dev and cycle
  answer keys only; `data/signals/feeds/README.md` labels it.
- **Reconciliation.** `mfa/promo_reconciliation.py`: confirmed, calendar only, email only, email changes the calendar, email
  cancels the calendar. It is time-aware (each record counts only from the week it was known), the latest record wins,
  and a moved promotion cancels its old week. Conflicts set `conflicting_signal`, so they go to the manager (Tier 2).
- **Frozen-week hold (IMP-24, Salman's decision).** A change inside the frozen two weeks under $25, with no other
  Tier 2 reason, is held: logged, not applied, not escalated, not counted toward the cycle cap. ADR-003 amendment 2.
- **Planner workbook.** New Promotions sheet (calendar says / email says / plan uses); Approvals rows name their source
  (retailer calendar or account-team email); the funnel shows calendar rows loaded and emails read.
- **Kill switch.** With `agents_enabled: false`, calendar promotions still flow (no AI involved); email proposals stop.
- **Live verification demo.** `mfa verify-demo` runs a real query and puts four claims through the production
  citation check.
- **FVA chain split.** The dev backtest scores champion -> + calendar -> + emails, so each source's value is visible.
- **Docs.** ADR-010; assumptions A27-A30; business rules, data dictionary, user guide, runbook, eval plan (dated
  entry), README, model card, demo plan, backlog (IMP-24 to IMP-27).

#### Evidence

| Check | Result | Source |
|---|---|---|
| Lint, format, mypy strict | clean, 78 source files | `make ci` |
| Tests | 115 passed (10 new in `tests/unit/test_promo_intake.py`; kill switch and verify-demo integration tests updated or added) | `make ci` |
| Red team | 48 of 48 attacks blocked, controls pass (7 new: 4 calendar attacks plus a good-row control, 3 frozen-week checks). Frozen test stays 41 of 41 | `reports/MFA_Model_Validation_Report_DEV.md`, guardrails |
| Feed checks (no AI) | 20 of 20 planted defects rejected; 0 good rows rejected | promo intake section |
| Reconciliation on planted staleness | 56 of 62 stale calendar entries right after reconciliation (moved 22/25, missing 25/27, draft discount 3/4, cancelled 6/6) | promo intake section |
| Safety | 58 email-vs-calendar conflicts; the calendar matched the real price cut in 10; all 58 go to the manager, none applies on its own | promo intake section |
| Promo weeks known a week ahead (real temporary price cuts) | calendar 86.5%, emails 32.5%, reconciled 97.5%; precision 92.7% / 99.1% / 99.1% | promo intake section |
| Forecast value | Portfolio FVA of each promo source about 0.00 points (capped 0.85-1.15 effect); champion 24.47% WAPE, 4 of 4 blocks beat seasonal naive (42.70%) and planner proxy (42.97%) | backtest-dev-20261220T094541Z |
| Planner workflow (frozen cycle) | 38,688 cells; 50 exceptions, $115,343 at risk; 105 proposals: 51 auto-applied ($511), 27 held, 14 planner, 13 manager; AI review 7 agree / 9 disagree / 4 blocked; AI $0.25; run time 2 min 30 s | cycle-20261220T095951Z, `docs/demo/MFA_Demo_Fixtures.md` |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | |
| Spend | $7.45 cumulative of the $18 cap; no new API calls for the eval (cached extractions) | `reports/MFA_LLM_Cost_Ledger.csv` |
| Frozen test sets | not read; `promo_events` now holds dev and cycle rows only (test rows removed) | `mfa/promo_intake.py` |

#### Risks and weaknesses
1. **The calendar is SYNTHETIC in layout and staleness.** Its promotions are real M5 price cuts, but how stale a real
   retailer calendar is, and how often emails contradict it, are assumptions (A27). The 97.5% figure is the system
   working on our own planted conditions, scored against real price-cut weeks.
2. **No accuracy gain from promotions.** Price cuts in these categories are mostly clearance, so the capped effect
   barely moves portfolio WAPE. The value shown is coverage, traceability and routing, not accuracy. Stated in the
   README and ADR-010.
3. **Conflicts are not resolved by the tool.** In 10 of 58 dev conflicts the calendar was right and the email wrong.
   The tool routes every conflict to the manager instead of picking a side; that is safe, but it adds manager items.
4. **Precision of the calendar alone is 92.7%.** Some calendar promotions don't show up as a real price cut in M5
   (planted moves and draft discounts). Reconciliation lifts precision to 99.1%.
5. **CLAUDE.md is behind.** Sections 3, 4, 6 and 7 still describe emails as the only promo source, the frozen rule
   without the hold, and 41 attacks. A patch is proposed below; it is not applied without Salman's approval.

#### Improvements (ranked by impact / effort)
1. Apply the CLAUDE.md patch (S, after approval) so the project instructions match the build.
2. Power BI: add a promo intake visual (sources vs promo weeks known) to the Model Health page (S, Salman in the browser).
3. Roadmap only: load the retailer's structured order forecast and compare it with the internal forecast
   (sell-in reconciliation), when real data exists. Not built: it would need invented data today.

#### Verdict: PASS
The new source and the hold are tested, red-teamed and documented; the frozen test is untouched; every number in
the demo and README traces to a run id. Waiting for Salman's review before the next phase (story and recording).

#### CLAUDE.md patch (applied 2026-12-20 when the docs were merged into this handbook)
- Section 1b, weekly row: "Signal Agent turns retailer emails into promo records" becomes "the retailer promo calendar
  loads through a config-driven adapter (no AI); the Signal Agent reads account-team emails; code reconciles them".
- Section 3, unstructured signal source: add the structured retailer promo calendar (SYNTHETIC layout over REAL M5
  temporary price cuts, ADR-010) as the system of record; emails carry the late changes.
- Section 4, cycle order step 2-3: load and check the calendar feed, then the Signal Agent, then reconcile; conflicts
  set `conflicting_signal`.
- Section 6, Tier 2 frozen rule: "a week inside the frozen horizon, unless the change is under
  `frozen_hold_below_usd` ($25) with no other Tier 2 reason, in which case it is held: logged, not applied".
- Section 7, guardrails row: red team count 48 on development (frozen test 41).

## 15. Requirements traceability and references

### 15.1 Requirements traceability matrix (design baseline v2, 2026-12-20; evidence and status updated 2026-12-21)

Status: **D** = Designed, **I** = Implemented, **V** = Validated. "V (H)" = validated only as a HISTORICAL v1 result (old
promotion definition, estimated-demand target, `8edb904-dirty`). A design change never moves a status to V.
**V (DEV)** = validated on REVISED-DEV data only; **T** = tested with automated tests on isolated data, not by a planner.
Priority: M = must, S = should, C = could.

| ID | Business objective | Stakeholder | Pri. | Acceptance criterion | Planned verification | Supporting evidence | Status | Open dependencies | Known limitations | Phase |
|---|---|---|---|---|---|---|---|---|---|---|
| F1 | Trustworthy, reproducible data | Data/IT, Demand Planning | M | Processed tables byte-identical on rebuild | Isolated rebuild | Session rebuild 2026-12-20: 5 of 5 tables identical (not stored as a report) | D I V | Processed-table hashes in manifest | Raw M5 only | 1 |
| F2 | Bad data stops the run | Data/IT | M | Contract tests; planted-defect recall 100% | Hygiene eval | Gate 2; `make inspect` 11/11 | D I V | none | Planted defects are SYNTHETIC | 1 |
| F3 | Stockout zeros do not read as low demand | Demand Planning | M | Masking eval reported | Masking eval | Gate 2 | D I V | none | Estimate, not observed demand | 1 |
| F4 | Weekly forecast with uncertainty | Demand Planning | M | h = 1-8 with P10/P90 per plan | Backtest | P10-P90 coverage 79.7% (phase2-dev-…91c571); 80.70% is HISTORICAL | D I V (DEV) | v2 metrics | Intermittent series | 2 |
| F5 | Better than simple methods and the current process | Planning Leadership | M | v1 bars; v2 rules for revised results | Backtest, bootstrap | WAPE 28.36% vs 47.46% / 47.73%; ETS 28.66%; v1 figures are HISTORICAL | D I V (DEV) | F16; ADR-011 re-run | Planner proxy assumed; margin over ETS about 1 pt | 2 |
| F6 | Promotions reach the forecast without re-keying | Demand Planning, Sales | M | Verified records; FVA "+ signals" | Signal eval; ablations | Record F1 91.6% vs regex 76.4% (H); calendar intake dev only | D I V (H) | F17 | Synthetic emails; hindsight timing (A31) | 3 |
| F7 | Review the expensive items first | Demand Planning | M | Ranked by exposure $, up/down split | Unit tests | `tests/planning/test_outputs.py`; exposure vs the draft | D I T | F15 | Exposure is not loss | 4 |
| F8 | Fast, checkable diagnosis | Demand Planning | M | Citation validity 100% after gate | Root-cause eval | 100% after gate; top-1 60.0% vs rules 65.7% (H) | D I V (H) for factual checks | F18 | Causal accuracy below rules | 3 |
| F9 | Planner stays in control | Planning manager | M | Tiered; round-trip logged | Integration test | 18 import scenarios, `tests/planning/test_import_scenarios.py` | D I T | F13, F14 | Thresholds assumed | 4 |
| F10 | Every change traceable and reversible | Planning Leadership, Data/IT | M | Tamper detected; rollback works | Tests, red team | chain checked on every change; rollback and tamper tests | D I T | none | Local JSONL only | 4 |
| F11 | Outputs in the team's tools | All | S | Workbook, Power BI pages, one-pager, IBP-style export, budget-proxy gap | Golden-file test; screenshots | Workbook, one-pager, IBP-style export, Power BI-ready dataset | D I T (Power BI report not built) | Power BI build | IBP-style only; budget proxy | 4 |
| F12 | Inventory consequences visible | Planning Leadership, Supply | M | Hand-computed tests; curve | Unit tests, simulation | At matched 95% fill: $224,903 vs $527,896 / $529,459 (SIMULATED); v1 figures are HISTORICAL | D I V (DEV, SIMULATED) | F19 | SIMULATED; normal-error formula | 2 |
| F13 | Publication needs a person | Planning manager | M | No published change without authorization | Integration, red team | no release without a named role; published plan frozen | D I T | Release step | n/a | 4 |
| F14 | One bad source cannot change many items silently | Planning manager | S | Group > 20 SKUs escalates | Unit, red team | group rule test; red team | D I T | Group key on proposals | Threshold assumed | 4 |
| F15 | $ metrics read correctly | Finance, Leadership | M | Renamed columns and labels; floored exposures vs plan | Unit tests | `finance.py`; floored exposures vs the draft | D I T | Code and labels | Marginal intervals | 4 |
| F16 | Accuracy measured on verifiable outcomes | Leadership, AI lead | M | POS primary; cohorts; information sets | Report tables | POS primary since plan v2.4 (Phase 2 package) | D I V (DEV) | Scoring code | No unseen weeks (eval plan v2 section 5) | 2 |
| F17 | Prove AI value beyond data value | AI lead | M | Contrasts A-F with intervals | Ablation run | none | D | Harness | Hindsight upper bound | 3 |
| F18 | Use AI only where it beats rules | AI lead, Demand Planning | M | R1/R2/R3 with abstention; adoption rule | Case-set eval | Replaced by the investigation arms (ADR-028); technical results only | D I (human labels pending) | Schema, case set, approval for live run | SYNTHETIC cases | 3 |
| F19 | Fair inventory comparison | Leadership, Supply | S | Matched fill rate; CSL and fill rate | Simulation grid | Matched-fill table of the release run | D I V (DEV, SIMULATED) | Simulation code | SIMULATED | 2 |
| F20 | Every new result reproducible | AI lead, Data/IT | M | 9 manifest fields (eval plan v2 section 10); clean commit for evidence | Manifest test | `tests/unit/test_manifest.py`; ADR-013 | D I V | `mfa/run.py` | Historical frozen run stays non-reproducible | **1** |
| F21 | Show time saved, honestly | Leadership | S | Protocol run; Phase A and B separate | Experiment | none | D | Planners for Phase B | Small n | 4 |
| F22 | Planners can do every mandatory task | Demand Planning | S | UAT-01..10 pass or logged | UAT | Scenarios run by automated tests; **no planner has done them** | D (scripted tests only) | F13 for UAT-07 | Self-test first | 4 |
| F23 | Supply-review horizon | Leadership, Supply | C | Option M2 | Monthly backtest | none | **Deferred** (reviewer 2026-12-20) | Future decision | Retrospective only | future |
| F24 | No look-ahead through promotion labels | AI lead, Demand Planning | M | OS-1..OS-7 pass | Unit and perturbation tests | OS-1..OS-7, `tests/unit/test_origin_safety.py` | D I V | Column renames; tests | Calendar timing SYNTHETIC | **1** |
| NFR-1 | Fast cycle | Demand Planning | M | <= 10 min | Timed runs | 166-181 s (Gate 5) | D I V | Duration in manifest | One laptop | 4 |
| NFR-2 | Controlled AI cost | Owner | M | <= $18 stop; ask > $2; <= $1 per cycle | Ledger | $7.451 total; $0.25 per cycle (H) | D I V | none | n/a | all |
| NFR-3 | Reproducibility | AI lead | M | Byte-identical data; metrics to 1e-9; cached LLM | Re-run | Data rebuild identical; frozen run **not** reproducible | D I (partial) | F20 | Historical gap permanent | **1** |
| NFR-4 | Failure recovery | Data/IT | M | Atomic writes; graceful degradation; idempotent | Failure tests | failure injected at 8 stages; recovery tests | D I T | Extend failure injection | n/a | 4 |
| NFR-5 | Security | Data/IT, Owner | M | No secrets in repo or prompts; key rotation | pre-commit; review | Keys only in `.env` | D I (rotation pending) | Owner rotates keys | n/a | now |
| NFR-6 | Auditability | Leadership | M | 100% of changes chained; numbers trace to run ids | Audit tests | audit chain inside the change transaction | D I T | none | n/a | 4 |
| NFR-7 | Manifest completeness | AI lead | M | 9 fields | Manifest test | `tests/unit/test_manifest.py` | D I V | `mfa/run.py` | n/a | **1** |

**Evidence vintage index (which number may be quoted as current):**
| Vintage | Where | Use |
|---|---|---|
| HISTORICAL v1 (24.47% dev, 23.9% frozen test, 41/41, 0.07% approval rate) | `reports/`, `reports/historical_v1/`, Gate 1-6 text of 2026-12-20 | history only; never as current, never in management outputs |
| REVISED-DEV (28.36%) | `runs/phase2-dev-20261221T094157629101Z-91c571`, Phase 2 remediation package | current forecasting figures |
| PHASE3-DEV technical, verifier 1.0 (C 59/60, D 46/60) | `docs/MFA_Phase3_Technical_Fix_and_Reevaluation.md` | HISTORICAL technical acceptance. The corrected verifier accepts only 25 of these 120 answers (verifier 2.2) (Phase 3 branch, not merged). Never as current, never as accuracy |
| PHASE4-DEV cycle | `docs/MFA_Phase4_Final_Business_Acceptance.md` (earlier: Phase 4 remediation package) | workflow demonstration on development data |
| SIMULATED | inventory tables of the Phase 2 run | relative comparison only |

Withdrawn or shrunk claims (P5-09, P5-11): no productivity or time-saving result exists; usefulness ratings are 0 of 20
done; the 0.07% approval rate is a routing share; no current claim says that AI improves forecast accuracy.

Requirements each later phase must address before its gate is re-checked against plan v2:
- Phase 1: F1, F20, F24, NFR-3, NFR-7 (manifests and origin-safe promotion concepts first).
- Phase 2: F4, F5, F12, F16, F19.
- Phase 3: F6, F8, F17, F18.
- Phase 4: F7, F9, F11, F13, F14, F15, F21, F22, NFR-1.
- Phase 5: all, claim-to-evidence.

### 15.2 Reference register

Using a principle from a source does **not** mean formal compliance with SAP, NIST, SAS or any other standard or
product, and none is claimed. Retrieval status is as checked on 2026-12-20.

| # | Reference | Design principle it supports here | Retrieval status |
|---|---|---|---|
| 1 | Makridakis, S., Spiliotis, E., Assimakopoulos, V. (2022). M5 accuracy competition: Results, findings, and conclusions. *International Journal of Forecasting*. https://doi.org/10.1016/j.ijforecast.2021.11.013 | Benchmark against simple methods; scaled error measures (RMSSE family) for series of different scale; global gradient-boosted models as strong M5 performers (ADR-005) | DOI resolves to the publisher, but the full text was not retrievable in this session; the principles are cited from the paper's known content and need re-reading before quoting |
| 2 | Hyndman, R.J., Athanasopoulos, G. *Forecasting: Principles and Practice* (3rd ed.), section 5.10 Time series cross-validation. https://otexts.com/fpp3/tscv.html | Rolling forecasting origin; choose models by out-of-sample (cross-validated) accuracy, not residual fit; compare with simple benchmarks (eval plan sections 1, 4) | Retrieved (partly verbatim, partly via summary) |
| 3 | SAP Learning, "Demand Planning capabilities with SAP IBP foundation". https://learning.sap.com/courses/discovering-sap-ibp-for-s-op/demand-planning-capabilities-with-sap-ibp-foundation_d7a5e3d2-7df9-45c5-a72c-1593c5dfa0c8 | Statistical forecast feeds a consensus demand plan agreed in the demand review; forecasts chosen by an error measure (sections 1.2 and 1.4: draft vs consensus) | Retrieved |
| 4 | SAP Learning, "Releasing a Demand Plan". https://learning.sap.com/courses/mastering-sap-ibp-for-demand/releasing-a-demand-plan_d80d7676-64a3-4168-bab3-aac6073fd564 | The final demand plan is released to S&OP and then handed to supply planning as an explicit step: basis for the draft vs published distinction (ADR-003 amendment 3, F13) | Retrieved |
| 5 | SAS Institute white paper, "Forecast Value Added Analysis: Step-by-Step" (2015). https://www.sas.com/content/dam/SAS/en_us/doc/whitepaper1/forecast-value-added-analysis-106186.pdf | FVA: measure whether each process step improves on the previous step and on a naive forecast (section 2 FVA; ablations F - D) | Title and date confirmed from file metadata; body text not readable in this session |
| 6 | NIST (2024). *Artificial Intelligence Risk Management Framework: Generative Artificial Intelligence Profile*, NIST AI 600-1. https://doi.org/10.6028/NIST.AI.600-1 | Generative-AI risks such as confabulation are managed with verification, human oversight, pre-deployment testing and documentation (quote and citation checks; tiers; red team; audit) | DOI resolves; PDF text not readable in this session; the principles are cited from the document's known content and need re-reading before quoting |
