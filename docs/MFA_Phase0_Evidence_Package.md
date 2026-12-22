# MFA Phase 0 evidence package (Gate 1 re-review)

Prepared 2026-12-20 for the independent reviewer. Every excerpt below is copied verbatim from the files **as committed at
`7e3a8ac`** on local branch `phase0-remediation`, with the file path and line range. Headings inside excerpts are demoted
two levels. Nothing here was measured anew: no model was trained, no frozen evaluation was re-run and no live AI API
was called during Phase 0.

| Item | Section |
|---|---|
| A. Business problem statement | [A](#a-business-problem-statement) |
| B. Objectives, in scope, out of scope | [B](#b-business-objectives-in-scope-and-out-of-scope) |
| C. Stakeholder responsibility matrix | [C](#c-stakeholder-responsibility-matrix) |
| D. Functional and non-functional requirements | [D](#d-functional-and-non-functional-requirements) |
| E. Evaluation plan v2 (complete) | [E](#e-revised-evaluation-plan-v2-complete) |
| F. Risk register | [F](#f-revised-risk-register) |
| G. Requirements traceability matrix | [G](#g-requirements-traceability-matrix) |
| H. Architecture and remaining dependencies | [H](#h-architecture-overview-and-remaining-implementation-dependencies) |
| I. ADRs and evaluation-plan amendments | [I](#i-relevant-adrs-and-evaluation-plan-amendments) |
| J. Git commits and working tree | [J](#j-git-commit-hashes-and-working-tree-status) |
| K. Historical frozen-test artifacts preserved | [K](#k-evidence-that-historical-frozen-test-artifacts-are-preserved) |
| L. Unresolved assumptions and limitations | [L](#l-unresolved-assumptions-and-limitations) |
| M. Proposed final Gate 1 verdict | [M](#m-proposed-final-gate-1-verdict) |

## A. Business problem statement

*Source: `docs/MFA_Solution_Handbook.md` lines 44-62 at commit `7e3a8ac` (verbatim).*

##### 1.1 Business problem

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

## B. Business objectives, in scope and out of scope

Objectives are stated as expected benefits, each with the evidence needed to verify it; scope and positioning follow.

*Source: `docs/MFA_Solution_Handbook.md` lines 137-149 at commit `7e3a8ac` (verbatim).*

##### 1.5 Expected benefits and the evidence needed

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

*Source: `docs/MFA_Solution_Handbook.md` lines 151-178 at commit `7e3a8ac` (verbatim).*

##### 1.6 Scope and horizon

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

Data concepts and planning grain (what the demonstration grain is and is not):

*Source: `docs/MFA_Solution_Handbook.md` lines 102-118 at commit `7e3a8ac` (verbatim).*

##### 1.3 Data concepts and planning grain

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

## C. Stakeholder responsibility matrix

*Source: `docs/MFA_Solution_Handbook.md` lines 64-100 at commit `7e3a8ac` (verbatim).*

##### 1.2 Users, decisions and stakeholder responsibilities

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

## D. Functional and non-functional requirements

*Source: `docs/MFA_Solution_Handbook.md` lines 180-193 at commit `7e3a8ac` (verbatim).*

##### 1.7 User stories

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

*Source: `docs/MFA_Solution_Handbook.md` lines 195-225 at commit `7e3a8ac` (verbatim).*

##### 1.8 Functional requirements

F1-F12 are the original requirements (Gate 1, 2026-12-19). F13-F23 were added by the Phase 0 remediation. Status and
traceability: [Requirements traceability](#15-requirements-traceability-and-references).

| ID | Requirement | Acceptance |
|---|---|---|
| F1 | One command builds processed data from raw M5 | `make data` reproduces processed tables byte-identically on fixed inputs |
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

*Source: `docs/MFA_Solution_Handbook.md` lines 227-237 at commit `7e3a8ac` (verbatim).*

##### 1.9 Non-functional requirements (measurable)

| ID | Requirement | Measure | Status |
|---|---|---|---|
| NFR-1 Runtime | Full monthly cycle <= 10 minutes on the reference laptop (10 cores, 16 GB) | Duration recorded per run (to be added to the manifest) | Implemented; last measured 166-181 s with agents (Gate 5) |
| NFR-2 Cost | Cumulative LLM spend <= $18 hard stop of $20; owner approval for any run estimated > $2; per-cycle AI cost <= $1.00 | `reports/MFA_LLM_Cost_Ledger.csv` | Implemented; $7.451 to date |
| NFR-3 Reproducibility | From a manifest with a clean commit, data hashes, config hash and lockfile, `make data` reproduces processed tables byte-identically, and statistical metrics reproduce to 1e-9; LLM steps reproduce from cached responses | Re-run comparison | Partly: data rebuild byte-identical (2026-12-20); **frozen run not reproducible** (dirty tree, no data hash) |
| NFR-4 Failure recovery | A failed step leaves no partial output (atomic writes); agent failure means statistical forecast plus "needs planner review"; re-running a step is idempotent | Failure-injection tests | Implemented (Gate 5); failure-injection suite to extend in Phase 4 |
| NFR-5 Security | No secrets in the repository or prompts; only curated fields leave the machine; keys in environment only; rotate any key exposed in chat | pre-commit secret block; data-policy review | Implemented; **open action:** rotate the Anthropic key; revoke the OpenAI key pasted earlier |
| NFR-6 Auditability | 100% of applied, held and escalated changes are in the hash chain; `audit-verify` passes; every reported number traces to a run id | Audit tests; claim-to-evidence check | Implemented |
| NFR-7 Manifest completeness | Every data/backtest/eval/cycle/experiment manifest records the 9 fields of eval plan v2 section 10; evidence only from clean commits | Manifest unit test | **Not implemented** (eval/backtest manifests lack data hashes, dirty flag field and environment version); **Phase 1** |

Metric definitions (formulas and worked examples used by the acceptance criteria):

*Source: `docs/MFA_Solution_Handbook.md` lines 268-312 at commit `7e3a8ac` (verbatim).*

#### 2. Metric definitions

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
| Forecast uncertainty exposure $ (legacy column `revenue_at_risk_usd`) | sum over h = 1..4 of (P90 - P10) x p | Dollar width of the 80% interval: how uncertain the forecast is. **Not** revenue at risk, lost revenue or excess inventory | P10 = 6, P90 = 14, p = $10, one week: $80 |
| Upward demand exposure $ (legacy `under_risk_usd`) | sum over h = 1..4 of max(0, P90 - S) x p, where S = the selected plan (draft or published consensus; the point forecast F if no plan exists) | Demand plausibly above the plan: the stockout side, if supply follows the plan | S = 9: (14 - 9) x 10 = $50 |
| Downward demand exposure $ (legacy `over_risk_usd`) | sum over h = 1..4 of max(0, S - P10) x p | Demand plausibly below the plan: the excess side | (9 - 6) x 10 = $30 |
| Change $ | abs(new - old) x p | Used by the approval tiers | |
| Budget gap $ (vs budget proxy) | (actuals to date + current forecast for the rest of the quarter - budget proxy) x p | Budget proxy = annual plan built at fiscal-year start with the planner-proxy method (A9; canonical, 2026-12-20). Not a finance-approved budget | |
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

**Summing intervals.** P10/P90 are *marginal* quantiles per item x week. Summing them across weeks or items gives an
exposure total, **not** an 80% interval for the total: errors partly cancel and partly correlate, so the true interval of
a sum is usually narrower than the sum of widths. An aggregate interval would need its own model or a simulation of
joint errors; none is claimed.

## E. Revised evaluation plan v2 (complete)

*Source: `docs/MFA_Evaluation_Plan_v2_Revised.md` lines 1-360 at commit `7e3a8ac` (complete file, verbatim).*

### Evaluation Plan, version 2 (revised design)

Version 2.1, 2026-12-20 (v2.0 written during the Phase 0 remediation that reopened Gate 1; v2.1 adds the independent
reviewer's decisions of 2026-12-20, see the change log). **Status: design only.** No result
in this file has been measured. No model was trained, no LLM was called and the frozen test was not re-run to write it.

#### 0. Relationship to version 1 (preserved, not altered)

| Version | Where | SHA-256 (first 16) | Status |
|---|---|---|---|
| v1.0, registered 2026-12-19 before any model | `docs/evaluation_plan_history/v1.0_registered_2026-12-19_979c910.md` (exact copy of `docs/eval_plan.md` at commit 979c910) | `f78c655f4c85ffc2` | Original pre-registration |
| v1.3, the plan the frozen test was scored against | `docs/evaluation_plan_history/v1.3_used_by_frozen_run_8edb904.md` (exact copy at commit 8edb904) | `88af2d8b2e8c541c` | Matches `eval_plan_hash` in `runs/eval-final-20261220T070949Z/manifest.json` |
| v1.7, the working copy with change-log entries made after the frozen run | `docs/MFA_Evaluation_Plan_PreRegistered.md` | `38780d24890095ce` | Frozen from 2026-12-20: no further edits. Its pass bars are identical to v1.0 |
| **v2.0** (this file) | `docs/MFA_Evaluation_Plan_v2_Revised.md` | recorded in future manifests (see section 10) | Applies to every result produced after 2026-12-20 |

Version 1 stays the basis of every **historical** result. Version 2 does not reinterpret, re-score or re-label any v1
result, except where section 2 corrects how one v1 result was *described*.

#### 1. Two classes of result, never mixed

| Label | Meaning | Source |
|---|---|---|
| **HISTORICAL (v1)** | Measured once under plan v1.3. Old promotion definition (price < 0.90 x max of prior 8 weeks). Target = estimated unconstrained demand. Code = 8edb904 plus uncommitted changes (`8edb904-dirty`); the exact working tree was not preserved | `reports/MFA_Model_Validation_Report_FINAL.md`, `reports/*_test.csv`, `reports/eval_results_test.json`, `runs/eval-final-20261220T070949Z/`, `runs/backtest-test-20261220T070422Z/` |
| **REVISED-DEV (v2)** | Development-window results under v2 methods and the ADR-011 promotion definition | Future `make eval` runs whose manifest records the v2 hash |
| **REVISED-RETROSPECTIVE (v2)** | Any v2 score on frozen-test weeks 265-277. These weeks have already been seen; the result is **not** an independent or unseen evaluation and supports no pass claim | Approved by the reviewer 2026-12-20 (section 5, option V1) |
| **ROBUSTNESS-FOODS (v2)** | The optional FOODS holdout of section 5.1, if ever run. Robustness evidence only; never replaces the primary HOBBIES + HOUSEHOLD study | Not run; protocol pre-registered in section 5.1 |

Every table and sentence that quotes a number names its class.

#### 2. Resolution: the "3 of 4 blocks" stability bar vs the "2 of 2" frozen-test statement

- **What v1 pre-registered.** v1.0 section 4, Forecast (champion): "Pooled h1-8 WAPE, **dev window**, decision level |
  lower than seasonal naive and planner proxy overall, and lower than seasonal naive in >= 3 of 4 retrain blocks".
  The block bar is defined on the **dev window**, which has 4 retrain blocks. v1 defines no block bar for the frozen test.
- **What was measured on dev.** Champion WAPE was below seasonal naive in **4 of 4** dev blocks, both under the old
  promotion flag (backup `runs/snapshots/pre-adr011-processed-20261220/reports.tgz`, `forecast_by_block.csv`) and under
  ADR-011 (`reports/forecast_by_block.csv`, 2026-12-20 19:34). Example block 232: champion 23.7% vs seasonal naive 42.5%.
  The v1 stability bar is **met as written**.
- **What was mis-described.** Line 9 of `reports/MFA_Model_Validation_Report_FINAL.md` lists "blocks won vs seasonal
  naive 2/2 (stable: yes)" under "Pass bars (pre-registered)". That is wrong in labeling, not in arithmetic: the frozen
  window holds only 2 retrain blocks, and v1 pre-registered no block bar for it.
- **Decision.** The frozen-test 2/2 is a **descriptive statistic**, not a pre-registered criterion. The v1 frozen-test
  pass claim rests only on the overall comparisons (champion pooled WAPE below seasonal naive and below the planner
  proxy). The generated report is not hand-edited; the report generator must print the 2/2 under "Descriptive" (later
  work, Phase 4, see the remediation report).
- **v2 rule.** Stability = wins in >= 3 of 4 dev blocks (unchanged). For any window with fewer than 4 blocks, block
  results are printed as descriptive only, with the number of blocks stated.

#### 3. Evaluation target

| Role | Target | Why |
|---|---|---|
| **Primary (v2)** | Observed POS units sold (`units`, item x state x week) | Directly verifiable from the source; not produced by our own model |
| Secondary, reported separately | Estimated unconstrained demand (`unconstrained_units` = POS plus stockout imputation, A5/A24) | What planning should aim at, but partly our own estimate, so scoring against it is partly circular |
| Sensitivity | POS excluding item x state x weeks with any flagged stockout day | Lost sales make POS understate demand; the exclusion shows how much that changes the ranking |

Change from v1: v1 scored against estimated unconstrained demand. Historical POS-based figures exist only as a
robustness table (`MFA_Model_Validation_Report_FINAL.md`, "Robustness checks": champion 26.5% vs seasonal naive 40.4%
vs planner proxy 44.7% WAPE on raw units, HISTORICAL).

#### 3a. Promotion labels used in evaluation (ADR-011 amendment 1)

| Concept | Meaning | Earliest legitimate availability | Use in evaluation |
|---|---|---|---|
| `price_cut_observed` | Week price < 0.90 x max price of the prior 8 weeks | End of the week itself (when that week's price is observed) | Feature from the next origin on; scoring slice "price-cut weeks" |
| `promo_confirmed_historical` | A price cut whose price returns to >= 95% of the pre-cut reference within the 2 following weeks: a **promotion proxy** inferred from prices, not an authoritative promotion record | End of the recovery week (at most 2 weeks after the cut); a markdown is known only after the 2-week window closes | Scoring slice "promotion weeks" (hindsight label, outcome side only). Never a feature at an origin earlier than its availability |
| `promo_planned` | A promotion known in advance from authorized information (retailer calendar row, account-team email) | Its `known_from` week (publish week or email week) | Feature (signal-adjusted forecast) from `known_from` on; in this case study the publication dates are SYNTHETIC (A31) |

#### 4. Metrics: intended use, calculation rules

##### 4.1 Intended use
| Metric | Role in v2 | Notes |
|---|---|---|
| WAPE | **Primary** point-accuracy metric at the decision level and for aggregated views | sum abs(A-F) / sum A |
| Forecast accuracy % | Planner-facing restatement of WAPE | max(0, 1 - WAPE); never shown without WAPE and bias |
| Bias | Primary directional metric | sum(F-A) / sum A; positive = over-forecast |
| MAE | Per-series and per-segment diagnostic in units | Not used to rank models across items of different scale |
| RMSSE (preferred) / MASE | Scale-free secondary metric for comparing segments with different volumes and for comparison with the M5 literature | Scale = mean squared (RMSSE) or mean absolute (MASE) one-step naive difference over the series' on-sale training history up to the origin |
| FVA | Value of each process step and of each model vs each baseline | WAPE(previous) - WAPE(this), same cohort, same target |
| Interval coverage | Calibration of [P10, P90] | Target 80% +/- 5 pp (project choice) |
| Interval width | Sharpness, read together with coverage | Mean (P90 - P10) and relative width sum(P90 - P10) / sum A |
| Pinball loss | Quantile accuracy at q = 0.1 and 0.9 | Reported as sum over rows / sum A (scaled) so segments compare |
| MAPE | Kept only for continuity with v1 | Rows with A = 0 excluded; the excluded count is printed |
| Segment views | ABC, XYZ, demand pattern, NPI, category, state | Each with WAPE, bias, row count, and the share of total volume it holds |
| Promotion and horizon views | Promotion weeks (ADR-011 hindsight label) and price-cut weeks reported separately; every h = 1..8; lag 1, 2, 4 | Lag 2 is the operational decision lag (2-week frozen horizon) |

##### 4.2 Calculation rules
- **Aggregation.** Headline ratios are pooled (sum of errors / sum of actuals over all rows of the cohort), never an
  average of per-series ratios. Aggregated views (category x state x 4 weeks) sum F and A first, then compute WAPE.
  RMSSE/MASE are averaged across series twice: weighted by trailing-52-week revenue (M5-style) and as an unweighted median.
- **Zero denominators.** WAPE, accuracy % and bias are **undefined** when sum A = 0 in a slice: printed as "n/a" with
  the absolute error sum, never as 0% or infinity. MAPE excludes A = 0 rows and prints the count. RMSSE/MASE exclude
  series with zero scale (for example an all-zero or constant history) and print the count. Slices with < 50 rows or
  < 100 actual units are flagged "small sample".
- **Forecast lag.** Lag h = target week - origin week. The headline is pooled h1-8, unchanged from v1. Lag 2 and lag 4
  are always printed next to it.
- **Identical cohorts.** Every compared model is scored on the same rows: the intersection of (series, origin, h) for
  which every model in the table produced a forecast and the target week is on sale. Each table prints its row count.
  A model missing rows makes the comparison invalid: no imputation, no silent dropping.
- **Comparable information.** Each forecast is tagged with its information set:
  - I0: history plus the price known at the origin (no future promotion knowledge).
  - I1: I0 plus retailer promo-calendar records published by the origin.
  - I2: I1 plus email records known by the origin.
  - Model-vs-model comparisons are made within one information set. Comparisons across sets are FVA steps that measure
    the value of the information, and are labeled that way.
  - Note on the historical comparison: in v1 the planner proxy used verified signals (`backtest.py`, `k_promo`), an I2
    input, while the statistical champion used I0. That comparison favored the proxy (conservative for the champion).
    In v2 the planner proxy is reported twice: I0 (no uplift) and I2 (uplift in known promotion weeks).
- **Model comparison and promotion.** A challenger replaces the champion only if, on the dev window and the primary
  target:
  - it is better on pooled WAPE **and** on abs(bias);
  - no segment is worse by > 2 WAPE points;
  - it wins >= 3 of 4 dev blocks;
  - **(new in v2)** the 95% interval of a series-level paired bootstrap of the WAPE gap (1,000 draws, whole series
    resampled) excludes 0.

##### 4.3 Industry practice vs project choices
| Industry-established practice (supported by the references in the handbook's reference register) | Project-specific choice (an assumption, not a standard) |
|---|---|
| Rolling-origin, time-ordered evaluation; no random splits | 4 dev blocks of 8 weeks; 2 warm-up blocks; 13-week frozen window |
| Benchmarking against naive / seasonal-naive methods; FVA | The planner-proxy formula (A8) as the "current process" |
| WAPE, bias, scaled errors (MASE/RMSSE), pinball loss, interval coverage | Pass thresholds: beat both baselines; 3 of 4 blocks; coverage 80% +/- 5 pp; abs(bias) <= 5%; 2-point segment tolerance |
| Reporting by segment and by horizon | ABC 80/15/5, XYZ 0.5/1.0, Syntetos-Boylan cutoffs 1.32/0.49 (common published values, chosen here) |

#### 5. Independent validation strategy for revised methods

M5 contains no weeks after 2016-05-22. The frozen window (weeks 265-277) is spent, so **no genuinely unseen M5 weeks
remain for HOBBIES and HOUSEHOLD**. Options:

| Option | What it is | Independence | Cost / effort | Needs approval? |
|---|---|---|---|---|
| V1 Retrospective re-score | Score v2 methods on weeks 265-277, labeled REVISED-RETROSPECTIVE; no pass claim | Low (weeks seen; decisions since then were made knowing the v1 result) | Low; statistical parts reuse stored data, LLM parts reuse cached responses ($0) | Yes: it touches the frozen weeks |
| V2 Cross-sectional holdout | Never-used M5 FOODS items over the same weeks | Partial: new series, same calendar period; food differs from durable goods | Medium; config scope change | Yes: scope expansion |
| V3 Prospective shadow test | Pilot weeks 1-2 shadow mode on the adopter's own new data (handbook pilot plan) | **High: the only genuinely independent test** | Needs a real deployment | Yes |
| V4 Nested split inside dev | Decide on dev blocks 1-2, confirm on blocks 3-4 | Low (dev has been examined many times) | Low | No |

**Decision (reviewer, 2026-12-20).**
- HOBBIES and HOUSEHOLD stay the main scope.
- V1 is allowed, labeled REVISED-RETROSPECTIVE only, and never called independent or unseen.
- V2 (FOODS) is assessed below as optional robustness evidence. It is not run now.
- V3 remains the required independent validation before any production claim.
- No revised result is described as validated on unseen data.

##### 5.1 FOODS cross-category holdout: eligibility and pre-registered protocol (not run)

**Eligibility check (2026-12-20):**
- *Pipeline:* the M5 adapter keeps only `categories_in_scope: [HOBBIES, HOUSEHOLD]` (`config/context.yaml:12`). Sales are
  filtered on load (`mfa/ingestion/adapters/m5.py:35`) and prices by item prefix (`m5.py:37`). The processed database
  holds only HOBBIES and HOUSEHOLD (`SELECT DISTINCT cat_id FROM sales_weekly`).
- *Code and outputs:* no code, config, test, report or committed document mentions FOODS except this plan. No FOODS
  row was ever modeled, scored or profiled by this project.
- *Exposure outside the pipeline, stated honestly:*
  - Public M5 literature and exploratory articles read during development show **aggregate** M5 sales, which FOODS
    dominates.
  - All categories share the same calendar weeks, and development decisions (A24, A25, ADR-009) were made on non-food
    dev weeks of the same period.
- *Conclusion:* FOODS **item-level evaluation outcomes have not influenced development**. FOODS is eligible as a
  **partly** independent holdout: new series, but a period already seen in other categories.

**Two designs. They answer different questions.**
| Design | Question | Training data | Evaluation data |
|---|---|---|---|
| F-ZS Zero-shot transfer | Does a model trained only on non-food categories forecast a new category without retraining? | The committed champion pipeline trained on HOBBIES + HOUSEHOLD, as at its retrain points; FOODS history enters only as input features at each origin. `cat_id`/`dept_id` codes unseen in training are mapped to "unknown" | FOODS weeks 265-277 |
| F-RT Within-category retrain | Does the *method* (features, fixed hyperparameters, selection rule) generalize when trained on a new category's own history? | FOODS history up to each origin; per-segment model choice by the fixed rule on the FOODS dev window | FOODS weeks 265-277, scored once |

F-RT is the closer model of deploying the tool to a new category and would be the primary FOODS design; F-ZS is
secondary.

**Protocol rules:**
1. Run only after the Phase 1 manifests are operational, from a clean commit.
2. Use a separate database file, so the primary study is untouched.
3. Statistical forecasting only: no AI layer, no synthetic emails, no inventory simulation.
4. Planner proxy in its I0 form only (no promotion knowledge).
5. Promotion features from `price_cut_observed` and as-of `promo_confirmed_historical` only.
6. No feature, hyperparameter or rule change after any FOODS result is seen.
7. One scoring run per design.
8. Snap (SNAP) days, which matter for food, are not a model feature: an expected handicap, stated in advance.

**Acceptance criteria (pre-registered before any FOODS outcome is inspected; POS target; pooled h1-8; FOODS weeks
265-277; identical cohorts):**
- AC-F1: champion WAPE < seasonal naive WAPE.
- AC-F2: champion WAPE < planner proxy (I0) WAPE.
- AC-F3: coverage of [P10, P90] within 80% +/- 5 pp.
- AC-F4: abs(bias) <= 5%.
- Reported without a bar:
  - the gap to ETS with a series-level paired bootstrap;
  - segment and lag tables;
  - per-block results, labeled descriptive (only 2 blocks).

**Interpretation.**
- Robustness evidence only. Failure is reported as a limitation and does not change any primary result.
- After a FOODS run, FOODS counts as development data: any follow-up loses holdout status.
- Running it needs the owner's approval. Cost $0 (no LLM).

#### 6. AI value-add experiments (design; not run in Phase 0)

##### 6.1 Forecast ablations
All arms run on the same cohort, target and dev window, through the same verification, reconciliation and approval gates.

| Arm | Promotion information | Information set |
|---|---|---|
| A | None: statistical / ML champion | I0 |
| B | A + retailer promo-calendar records (structured, no AI) | I1 |
| C | B + email records extracted by the regex parser | I2 (regex) |
| D | B + email records extracted by Claude (cached extractions; no new API calls needed) | I2 (Claude) |
| E | B + answer-key email records: perfect extraction, a SYNTHETIC upper bound | I2 (oracle) |
| F | D + gated adjustments (rule-table changes through the tiers; approvals SIMULATED, two views: Tier 0 only, all approved; A21) | I2 + process |

**Direction convention: positive always means improvement.**
- Lower-is-better metrics (WAPE, abs(bias), pinball, unsupported claims, corrections, time):
  improvement(X over Y) = metric(Y) - metric(X).
- Higher-is-better metrics (F1, precision, recall, accuracy):
  improvement(X over Y) = metric(X) - metric(Y).

| Contrast | Forecast formula (lower is better) | Isolates |
|---|---|---|
| Calendar data value | WAPE(A) - WAPE(B) | Value of structured calendar data (data availability, no AI) |
| Parser email value | WAPE(B) - WAPE(C) | Value of email information read by a simple parser |
| **AI forecasting FVA** | **WAPE(C) - WAPE(D)** | **Claude's incremental effect on forecast accuracy** |
| Extraction headroom | WAPE(D) - WAPE(E) | What perfect extraction would still add |
| Total email information value | WAPE(B) - WAPE(E) | Upper bound of email information if read perfectly |
| Adjustment workflow value | WAPE(D) - WAPE(F) | Value of the gated adjustment step |

**AI extraction improvement** = F1(D) - F1(C) (record F1, higher is better). The same direction rule applies to
precision, recall and correct-null rate.

**Conditions for a valid C vs D comparison:**
- matched evaluation cohorts (same rows, same weeks, same emails);
- identical available input information (same inbox, same calendar, same known-from weeks);
- consistent extraction policies (same verification gate, quote check, null policy and reconciliation rules);
- consistent downstream forecasting logic (same calibrated lift and caps, same approval policy).

Only the extractor differs.

**Dimensions measured for every arm** (series-level paired bootstrap intervals where applicable):
| Dimension | Metric |
|---|---|
| Overall portfolio | Pooled WAPE and bias (POS target) |
| Promotion-affected SKU-weeks | WAPE and bias on cells with any promotion record (about 0.1% of rows, so portfolio numbers dilute the effect) |
| Extraction accuracy | Record F1, field accuracy, correct-null rate |
| Manual intervention | Records routed to a person (conflicts, rejected fields, Tier 1/2 rows) per 100 emails |
| Processing time | Machine time per email (logged); human time only from the productivity experiment (section 8) |
| Unsupported information and incorrect recommendations | Hallucination rate before/after verification; verified-but-wrong records (wrong item, week or discount); forecast changes caused by wrong records |

**Decision rules:**
- Claude is said to improve forecast accuracy only if AI forecasting FVA > 0 with a bootstrap interval excluding 0,
  and verified-but-wrong records are not more frequent than with the parser.
- An AI component may show **operational value independently of aggregate WAPE**: fewer manual interventions, less
  processing time, or fewer unsupported records at equal accuracy. Such value is reported as operational value, not
  as forecast value.
- The report never assumes Claude improves forecast accuracy. A null or negative FVA is reported as measured.
- **Hindsight caveat (required in every report of these arms).** Calendar rows and emails are built from promotions
  that actually happened in M5, with SYNTHETIC publication dates (calendar 8 weeks ahead, `feed_gen.py`; emails 1-3
  weeks ahead, `email_gen.py`). This is **not** genuine historical advance knowledge. Apart from planted defects, every
  announced promotion happened, so these arms bound the value of promotion information from above. Real promotion
  intelligence is later, noisier and sometimes wrong.

##### 6.2 Root-Cause diagnosis comparison
| Alternative | How it decides |
|---|---|
| R1 Rules only | The rule-based classifier |
| R2 Claude only | The agent without the rule result in its context |
| R3 Rules first, Claude assisted | Rules decide when exactly one rule cause fires with supporting evidence; Claude is called only when rules conflict or none fires; an unverified Claude finding becomes an abstention |

- **Same cases for all three.** A new SYNTHETIC case set with a new seed; the answer key is fixed before any run. The
  spent frozen case set is not reused for selection. It includes about 15% ambiguous or mixed cases whose gold answer is
  `insufficient_evidence`.
- **Abstention option.** Every alternative can return `insufficient_evidence` (a schema change, implemented in Phase 3).
  Reported: coverage (share answered), accuracy on answered cases, macro F1, and correct abstentions.
- **Factual verification vs causal correctness.** Citation validity and the claim check measure whether the numbers are
  true. Top-1 accuracy against the injected cause measures whether the diagnosis is right. A finding can be fully
  verified and still causally wrong; the two are always reported separately, and "verified" is never written as "correct".
- **Unsafe error** = a wrong cause whose rule-table action would change the forecast (`data_error` re-level or
  `promo_missing_or_misforecast` adjustment).
- **Adoption rule (project-specific).** R2 or R3 replaces R1 only if all of these hold:
  - accuracy on answered cases >= R1 + 5 points, with a paired bootstrap interval excluding 0;
  - unsafe-error rate <= R1;
  - planner review burden (share routed to a person) no more than 10% above R1;
  - cost <= $0.05 per case;
  - p95 latency <= 30 s.

  Otherwise rules stay the default, and Claude stays a side-by-side second opinion or is removed. Complexity is not
  adopted because it uses AI.
- Historical context (v1, HISTORICAL): agent top-1 60.0% vs rule baseline 65.7% on the frozen cases; unsupported claims
  8.6% before vs 0.0% after verification.

#### 7. Inventory and financial evaluation (all SIMULATED)

- **Matched service comparison.** Run the (R, S) simulation per model over a grid of target service levels (for
  example 0.80 to 0.995). Interpolate average inventory $ at common **achieved** fill rates (92%, 95%, 98%), and compare
  models at equal achieved fill rate. The v1 comparison (96.0% at $197,973 vs 93.0% at $329,099, HISTORICAL) was at
  equal *target* service level. The champion is better on both axes there, so the direction holds, but the size of the
  saving at matched fill rate has not been measured.
- **Cycle service level vs fill rate.** Cycle service level (CSL) = probability of no stockout in a replenishment cycle;
  this is what z in the safety-stock formula targets. Fill rate = units served / units demanded. Both are reported; they
  are not interchangeable.
- Forecast uncertainty exposure (handbook section 2) is reported as exposure, never as lost revenue or excess inventory.

#### 8. Planner productivity experiment (design)

| Element | Specification |
|---|---|
| Tasks | T1 promotion processing (calendar plus emails into promo records); T2 exception identification; T3 investigation of K exceptions (cause plus action); T4 demand-review preparation (one-page summary) |
| Arms | Manual (raw exports, emails, Excel) vs assisted (MFA workbook and one-pager) |
| Material | Two matched task sets (A, B) from dev or cycle weeks with answer keys; never the frozen test |
| Design | Within-subject crossover: half do A-manual then B-assisted, half the reverse |
| Timing protocol | Clock starts when the task file opens and stops at submission; screen recording with timestamps; 30-minute cap per task; same machine and Excel version |
| Measures | Time per task; manual corrections (edits after first submission); accuracy and completeness against the answer key; errors that would change the plan |
| Comparison | Paired per-participant differences; report every participant's numbers, the median and the range; no extrapolation to annual hours |
| Phase A: self-test | The author runs the protocol to debug it; labeled SELF-TEST; not evidence of benefit (familiarity bias) |
| Phase B: practitioners | >= 3 experienced demand planners during the pilot; only Phase B results may support a productivity claim |
| Limitations | Small n; learning effects; synthetic emails; author-built tool; tasks shorter than a real cycle |

The current cycle metric "27 of 38,688" is the **forecast-cell approval rate** (cells with a proposed change that needs
human approval / all forecast cells in the horizon). It is not a time measure and supports no time-saving claim.

#### 9. Change control for v2

Same rule as v1: any change after 2026-12-20 is added to the change log below with a date and a reason before results
under the changed rule are reported. Results are never used to move a criterion silently.

#### 10. Run manifest and reproducibility requirements (implementation moved to Phase 1)

Moved to **Phase 1** by the reviewer (2026-12-20). The manifest must be operational before any revised forecasting,
backtesting or AI evaluation begins.

Every data, backtest, eval, cycle and experiment run records:
1. run ID;
2. git revision and dirty status, recorded as separate fields;
3. SHA-256 of every raw input file;
4. SHA-256 of every processed table it reads;
5. configuration hash;
6. evaluation-plan hash **and** version label (v1 and v2);
7. dependency and environment versions: Python version, `uv.lock` hash, OS and architecture;
8. random seeds;
9. model IDs and prompt versions, when an LLM is involved.

**Release and submission evidence** may only come from runs whose code revision is committed and clean. Results from a
dirty tree may be used during development but are labeled "development run (dirty)" and never quoted as evidence.
Missing fields mean "non-compliant manifest".

**Separation of local outputs from version-controlled source:**
- Version-controlled: code, config, tests, hand-written docs, evaluation plans, answer keys and synthetic signal
  data, and the generated `reports/` files that are cited as evidence.
- Local only (gitignored): `data/raw/` (M5 licence: not redistributed), `data/processed/`, `runs/` (manifests and
  per-run outputs, including snapshots), `mlruns/`, `.env`, and `docs/demo/` (private).
- A committed report must name the run ID whose manifest produced it. That manifest stays in `runs/` locally.
  Submission evidence therefore needs both: the committed report and the preserved run folder.

#### Change log
- 2026-12-20: v2.0 created during the Phase 0 remediation (Gate 1 reopened). No result measured under it yet.
- 2026-12-20 (v2.1, independent reviewer decisions; no result measured):
  - V1 retrospective re-scoring allowed as REVISED-RETROSPECTIVE only.
  - FOODS eligibility checked and its protocol pre-registered (section 5.1), not run.
  - Promotion labels split into `price_cut_observed`, `promo_confirmed_historical` and `promo_planned`, with earliest
    availability (section 3a).
  - Ablation direction convention, valid-comparison conditions and the operational-value dimensions (section 6.1).
  - Manifest requirements moved to Phase 1, with dirty status, eval-plan version, environment and seeds (section 10).
  - The 6-month horizon is deferred, not part of v2.

## F. Revised risk register

*Source: `docs/MFA_Solution_Handbook.md` lines 239-260 at commit `7e3a8ac` (verbatim).*

##### 1.10 Risk register

Likelihood and residual: H/M/L. Owner is a role.

| ID | Risk | Impact | Likelihood | Owner | Mitigation | Residual | Required action |
|---|---|---|---|---|---|---|---|
| R1 | Synthetic emails overstate Signal Agent accuracy | Overstated AI value | M | Analytics owner | Different generator and extractor models; hard cases; 12 real announcements | M | Owner checks real-announcement labels; report both sets |
| R2 | Leakage in features or safety-stock sigma | Inflated accuracy | L | Analytics owner | Origin-safe features; as-of promotion flags (ADR-011); leakage tests | L | Keep tests in CI |
| R3 | Promotion information treated as earlier or cleaner than reality (hindsight) | Overstated signal value | H | Analytics owner | ADR-004; dated records; hindsight caveat (eval plan v2 6.1) | M | Report arms A-F with the caveat |
| R4 | POS is not shipments; state is not a customer | Domain mismatch | H | Analytics owner | Stated in 1.3; deployment grain designed | M | Validate grain in discovery |
| R5 | Intermittent series dominate | Low item accuracy | H | Analytics owner | Segment reporting; Croston/TSB; scaled errors | M | Report RMSSE by segment |
| R6 | Frozen-run results not exactly reproducible (dirty tree, no data hash, later code changes) | Results cannot be re-derived bit for bit | **Realized** | Analytics owner | Outputs preserved and checksummed (remediation report) | M | Clean-commit manifests (F20) before any new claim |
| R7 | Mixed artifacts after ADR-011 (dev report and cycle outputs stale) | Inconsistent numbers in the demo | **Realized** | Analytics owner | Current/stale register in the remediation report | M | Re-run dev eval and cycle in Phase 2/4 after Gate 1 |
| R8 | LLM cost overrun | Budget breach | L | Analytics owner | Ledger, hard stop, cached extractions | L | none |
| R9 | AI value not separated from data value | Misleading AI claim | H | Analytics owner | Ablations A-F | M | Implement F17 (Phase 3) |
| R10 | Root-Cause Agent less accurate than rules (HISTORICAL 60.0% vs 65.7%) | Planner misled | H | Analytics owner | Rules stay default; side-by-side; R1/R2/R3 with abstention | M | Implement F18 (Phase 3) |
| R11 | Tier 0 auto-apply read as removing planner control | Trust, governance | M | Planning manager | Draft-only Tier 0 plus explicit release (F13) | L | Implement F13 (Phase 4) |
| R12 | Misnamed $ metric read as lost revenue | Wrong decisions | M | Analytics owner | Renamed exposure metrics (section 2) | L | Implement F15 (Phase 4) |
| R13 | Benefits claimed without user evidence | Credibility | H | Analytics owner | Experiment and UAT designs (F21, F22); pilot planned, not executed | M | Run Phase A self-test; Phase B needs planners |
| R14 | Secrets exposed (keys pasted into chat earlier) | Account misuse | M | Project owner | Keys only in `.env` (gitignored); never committed | M | Rotate and revoke now |
| R15 | Assumed current workflow does not match a real adopter's | Wrong problem framing | M | Project owner | Hypotheses labeled (1.1, 1.4) | M | Discovery questions (1.5) |
| R16 | Deadline 2026-12-22 | Unfinished work | H | Project owner | Gates; optional items cut first | M | Prioritize per the traceability matrix |

## G. Requirements traceability matrix

*Source: `docs/MFA_Solution_Handbook.md` lines 1893-1938 at commit `7e3a8ac` (verbatim).*

##### 15.1 Requirements traceability matrix (design baseline v2, 2026-12-20)

Status: **D** = Designed, **I** = Implemented, **V** = Validated. "V (H)" = validated only as a HISTORICAL v1 result (old
promotion definition, estimated-demand target, `8edb904-dirty`). A design change never moves a status to V.
Priority: M = must, S = should, C = could.

| ID | Business objective | Stakeholder | Pri. | Acceptance criterion | Planned verification | Supporting evidence | Status | Open dependencies | Known limitations | Phase |
|---|---|---|---|---|---|---|---|---|---|---|
| F1 | Trustworthy, reproducible data | Data/IT, Demand Planning | M | Processed tables byte-identical on rebuild | Isolated rebuild | Session rebuild 2026-12-20: 5 of 5 tables identical (not stored as a report) | D I V | Processed-table hashes in manifest | Raw M5 only | 1 |
| F2 | Bad data stops the run | Data/IT | M | Contract tests; planted-defect recall 100% | Hygiene eval | Gate 2; `make inspect` 11/11 | D I V | none | Planted defects are SYNTHETIC | 1 |
| F3 | Stockout zeros do not read as low demand | Demand Planning | M | Masking eval reported | Masking eval | Gate 2 | D I V | none | Estimate, not observed demand | 1 |
| F4 | Weekly forecast with uncertainty | Demand Planning | M | h = 1-8 with P10/P90 per plan | Backtest | Coverage 80.70% | D I V (H) | v2 metrics | Intermittent series | 2 |
| F5 | Better than simple methods and the current process | Planning Leadership | M | v1 bars; v2 rules for revised results | Backtest, bootstrap | WAPE 23.86% vs 38.59% / 42.16%; POS robustness 26.5% vs 40.4% / 44.7% | D I V (H) | F16; ADR-011 re-run | Planner proxy assumed; margin over ETS about 1 pt | 2 |
| F6 | Promotions reach the forecast without re-keying | Demand Planning, Sales | M | Verified records; FVA "+ signals" | Signal eval; ablations | Record F1 91.6% vs regex 76.4% (H); calendar intake dev only | D I V (H) | F17 | Synthetic emails; hindsight timing (A31) | 3 |
| F7 | Review the expensive items first | Demand Planning | M | Ranked by exposure $, up/down split | Unit tests | $ math tests | D I (legacy names) | F15 | Exposure is not loss | 4 |
| F8 | Fast, checkable diagnosis | Demand Planning | M | Citation validity 100% after gate | Root-cause eval | 100% after gate; top-1 60.0% vs rules 65.7% (H) | D I V (H) for factual checks | F18 | Causal accuracy below rules | 3 |
| F9 | Planner stays in control | Planning manager | M | Tiered; round-trip logged | Integration test | Gate 5 | D I V | F13, F14 | Thresholds assumed | 4 |
| F10 | Every change traceable and reversible | Planning Leadership, Data/IT | M | Tamper detected; rollback works | Tests, red team | 41/41 (H); audit-verify | D I V | none | Local JSONL only | 4 |
| F11 | Outputs in the team's tools | All | S | Workbook, Power BI pages, one-pager, IBP-style export, budget-proxy gap | Golden-file test; screenshots | Excel golden test; Power BI dataset written; **report not built** | D I (partial) | Power BI build | IBP-style only; budget proxy | 4 |
| F12 | Inventory consequences visible | Planning Leadership, Supply | M | Hand-computed tests; curve | Unit tests, simulation | Fill 96.0% at $197,973 vs 93.0% at $329,099 (H, SIMULATED) | D I V (SIMULATED) | F19 | SIMULATED; normal-error formula | 2 |
| F13 | Publication needs a person | Planning manager | M | No published change without authorization | Integration, red team | none | D | Release step | n/a | 4 |
| F14 | One bad source cannot change many items silently | Planning manager | S | Group > 20 SKUs escalates | Unit, red team | none | D | Group key on proposals | Threshold assumed | 4 |
| F15 | $ metrics read correctly | Finance, Leadership | M | Renamed columns and labels; floored exposures vs plan | Unit tests | none | D | Code and labels | Marginal intervals | 4 |
| F16 | Accuracy measured on verifiable outcomes | Leadership, AI lead | M | POS primary; cohorts; information sets | Report tables | none (POS robustness table exists, H) | D | Scoring code | No unseen weeks (eval plan v2 section 5) | 2 |
| F17 | Prove AI value beyond data value | AI lead | M | Contrasts A-F with intervals | Ablation run | none | D | Harness | Hindsight upper bound | 3 |
| F18 | Use AI only where it beats rules | AI lead, Demand Planning | M | R1/R2/R3 with abstention; adoption rule | Case-set eval | none | D | Schema, case set, approval for live run | SYNTHETIC cases | 3 |
| F19 | Fair inventory comparison | Leadership, Supply | S | Matched fill rate; CSL and fill rate | Simulation grid | none | D | Simulation code | SIMULATED | 2 |
| F20 | Every new result reproducible | AI lead, Data/IT | M | 9 manifest fields (eval plan v2 section 10); clean commit for evidence | Manifest test | none (data runs record raw hashes only) | D | `mfa/run.py` | Historical frozen run stays non-reproducible | **1** |
| F21 | Show time saved, honestly | Leadership | S | Protocol run; Phase A and B separate | Experiment | none | D | Planners for Phase B | Small n | 4 |
| F22 | Planners can do every mandatory task | Demand Planning | S | UAT-01..10 pass or logged | UAT | none | D | F13 for UAT-07 | Self-test first | 4 |
| F23 | Supply-review horizon | Leadership, Supply | C | Option M2 | Monthly backtest | none | **Deferred** (reviewer 2026-12-20) | Future decision | Retrospective only | future |
| F24 | No look-ahead through promotion labels | AI lead, Demand Planning | M | OS-1..OS-7 pass | Unit and perturbation tests | Partial coverage in `tests/unit/test_leakage.py` (not yet mapped to OS-1..7) | D | Column renames; tests | Calendar timing SYNTHETIC | **1** |
| NFR-1 | Fast cycle | Demand Planning | M | <= 10 min | Timed runs | 166-181 s (Gate 5) | D I V | Duration in manifest | One laptop | 4 |
| NFR-2 | Controlled AI cost | Owner | M | <= $18 stop; ask > $2; <= $1 per cycle | Ledger | $7.451 total; $0.25 per cycle (H) | D I V | none | n/a | all |
| NFR-3 | Reproducibility | AI lead | M | Byte-identical data; metrics to 1e-9; cached LLM | Re-run | Data rebuild identical; frozen run **not** reproducible | D I (partial) | F20 | Historical gap permanent | **1** |
| NFR-4 | Failure recovery | Data/IT | M | Atomic writes; graceful degradation; idempotent | Failure tests | Gate 5 | D I V | Extend failure injection | n/a | 4 |
| NFR-5 | Security | Data/IT, Owner | M | No secrets in repo or prompts; key rotation | pre-commit; review | Keys only in `.env` | D I (rotation pending) | Owner rotates keys | n/a | now |
| NFR-6 | Auditability | Leadership | M | 100% of changes chained; numbers trace to run ids | Audit tests | Gate 5 | D I V | none | n/a | 4 |
| NFR-7 | Manifest completeness | AI lead | M | 9 fields | Manifest test | Eval/backtest manifests incomplete | D | `mfa/run.py` | n/a | **1** |

Requirements each later phase must address before its gate is re-checked against plan v2:
- Phase 1: F1, F20, F24, NFR-3, NFR-7 (manifests and origin-safe promotion concepts first).
- Phase 2: F4, F5, F12, F16, F19.
- Phase 3: F6, F8, F17, F18.
- Phase 4: F7, F9, F11, F13, F14, F15, F21, F22, NFR-1.
- Phase 5: all, claim-to-evidence.

## H. Architecture overview and remaining implementation dependencies

Summary (written for this package): MFA is a deterministic Python pipeline. Layers: (1) data hygiene and estimated
unconstrained demand, (2) statistical/ML forecasting and SIMULATED inventory translation, (3) bounded Claude agents
(Signal, Root-Cause) that only propose, (4) policy-as-code verification and tiered approval with a hash-chained audit
log, (5) Excel / Power BI workbook / one-page outputs. One DuckDB file is the governed data layer; agents read only
whitelisted views. The orchestration order and layer responsibilities are in `CLAUDE.md` section 4 (excerpt below);
the approval states added in Phase 0 and the remaining dependencies follow.

*Source: `CLAUDE.md` lines 235-255 at commit `7e3a8ac` (verbatim).*

#### 4. Architecture (5 layers; Python orchestrates, agents are bounded tools)

Orchestration is a deterministic Python pipeline. Agents never call each other or decide the flow.

**Cycle order (`make cycle`).** The numbered layers describe responsibilities, not run order. Signals must reach the
forecast before it is published, so the run order is:

1. Load + hygiene + false zeros + promo flags (Layer 1). Read back last cycle's `planner_decisions`.
2. Promotions: the retailer calendar feed is loaded and checked by code (no AI); the Signal Agent reads new
   account-team emails (Layer 3), and each record must pass the schema check and the quote check (Layer 4).
   `mfa/promo_reconciliation.py` compares the two per item x region x start week (latest known record wins; a moved promo
   cancels its old week). A conflict sets `conflicting_signal` (Tier 2); an email cancel removes the adjustment.
3. Reconciled promo records go into `promo_events` (with `known_from` = the week the record was known) and become
   forecast features (planned promo flag, discount, event).
4. Forecast is built twice (Layer 2): **statistical** (no email signals) and **signal-adjusted**. The difference per
   SKU-week is a proposed change and goes through the tiered gate like any other change. FVA step "+ signals" measures it.
5. Exceptions are ranked by $, and the top N go to the Root-Cause Agent (Layers 3-4).
6. Outputs are written (Layer 5). The planner approves in Excel.
7. **Feedback loop:** the re-imported Approvals sheet is written to DuckDB table `planner_decisions` (audit_id, SKU-week,
   decision approve/reject/edit, before, after, reason code, approver, timestamp) and hash-chained in the audit log.
   Next cycle's FVA ("+ approved adjustments") and reject-rate-by-cause use this table, so nothing is typed in twice.

*Source: `docs/MFA_Solution_Handbook.md` lines 581-605 at commit `7e3a8ac` (verbatim).*

##### Forecast approval states (design, ADR-003 amendment 3; implementation Phase 4)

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
- As built today there is no S3/S4 split: the consensus table plays both roles. The demo must say so until Phase 4.

*Source: `docs/MFA_Solution_Handbook.md` lines 1329-1349 at commit `7e3a8ac` (verbatim).*

###### E. Outstanding implementation by phase (no gate re-declared)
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

## I. Relevant ADRs and evaluation-plan amendments

*Source: `docs/MFA_Solution_Handbook.md` lines 683-688 at commit `7e3a8ac` (verbatim).*

##### ADR-001: Planning level item x state x Walmart week

- **Context:** M5 has item x store x day. Planners forecast at the level where retailer replenishment and S&OP decisions are made: product x customer/region x week.
- **Decision:** Forecast and evaluate at item x state x `wm_yr_wk` (state = customer region). Store-day level is used only for hygiene and stockout detection, then aggregated. Weeks are Walmart weeks (Saturday-Friday); the final partial week is dropped.
- **Alternatives:** store level (too noisy, not a planner decision level); total item (hides regional promo and stockout differences); month (too coarse for promo and replenishment).
- **Consequences:** about 1,600 items x 3 states. Accuracy is lower than at aggregate levels, and aggregated views are reported separately.

*Source: `docs/MFA_Solution_Handbook.md` lines 697-734 at commit `7e3a8ac` (verbatim).*

##### ADR-003: Tiered approval thresholds (placeholders to tune in pilot)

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
  *Consequences:* a release step and a group key on proposals are needed (`planning_outputs/consensus.py`,
  `governance_controls/policy.py`). The red team gains a group-rule attack. Until implemented, the as-built behavior is
  the earlier one, and the demo must say so.

*Source: `docs/MFA_Solution_Handbook.md` lines 736-741 at commit `7e3a8ac` (verbatim).*

##### ADR-004: Promo prices reach the forecast only through verified signals

- **Context:** M5 contains realized future prices. If the statistical forecast "knows" future promo prices, retailer promo emails add nothing, and the value of the Signal Agent cannot be measured. In practice a manufacturer learns about retailer promos from retailer communication, not from the future price file.
- **Decision:** The statistical forecast uses only prices known at the origin (last observed price carried forward; past promo flags as history). The signal-adjusted forecast replaces future price features with promo records extracted from emails dated on or before the origin. The difference is a proposed change that goes through the approval gate. FVA "+ signals" measures it.
- **Alternatives:** treat all future prices as planned and known (overstates the statistical forecast, makes signals redundant); hand-entered promo calendar (not the workflow we want to show).
- **Consequences:** Statistical accuracy in promo weeks is lower than an oracle-price model, which is the realistic starting point. Leakage tests assert that no future promo price enters the statistical features.

*Source: `docs/MFA_Solution_Handbook.md` lines 819-872 at commit `7e3a8ac` (verbatim).*

##### ADR-010: Promotions come from the retailer's structured calendar; the AI reads only unstructured messages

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

*Source: `docs/MFA_Solution_Handbook.md` lines 874-930 at commit `7e3a8ac` (verbatim).*

##### ADR-011: A promotion is a temporary price cut, judged only with prices known at the time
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

*Source: `docs/MFA_Solution_Handbook.md` lines 932-953 at commit `7e3a8ac` (verbatim).*

##### ADR-012: Design baseline v2 after the Gate 1 audit (2026-12-20)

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

Evaluation plan v1 change log (the amendments made to the pre-registered plan; the file is frozen from 2026-12-20):

*Source: `docs/MFA_Evaluation_Plan_PreRegistered.md` lines 79-126 at commit `7e3a8ac` (verbatim).*

#### Change log

- 2026-12-19: initial registration.
- 2026-12-19 (after the dev backtest with Signal Agent records; frozen test not touched): the "+ signals" step now
  measures the **calibrated promo lift** (A25, ADR-008) instead of the LightGBM-learned uplift. Reason: the ML uplift
  overshot (signal-week bias -62%). The ML uplift is still computed and reported as a rejected comparison row
  ("+ signals, ML-learned uplift"), and a "signal weeks" slice is added so the effect is visible where it applies
  (signal weeks are about 0.1% of scored rows, so the portfolio FVA dilutes it). Metrics, pass bars and baselines
  are unchanged.
- 2026-12-20 (Gate 4 fixes; frozen test not touched): the Root-Cause "unsupported-claim rate" now also counts numbers
  written in a claim's text that no cited value, exception-row value or cited-query literal supports (guardrail 4
  applied to free text). Root-Cause prompt bumped to v2 (one added rule about claim numbers) and re-evaluated on the
  same 35 stratified dev cases. v1 results stay in git history (commit a38e795). The red team gains one attack
  (uncited number in claim text) and one control.
- 2026-12-20 (Gate 6; frozen test not touched): the `level_shift` action no longer proposes a forecast number
  (ADR-009). Reason: on the dev backtest the 8-week re-level raised WAPE on the cells it changed (24.5% to 36.5%) and
  made the "+ approved adjustments" step negative. Robustness checks are added to the report: scoring against raw sold
  units, a series-level paired bootstrap of the champion's WAPE gap vs each main baseline, an S&OP-level
  (category x state, 4-week) view, and a paired bootstrap of Root-Cause Agent vs rule baseline. Metrics, pass bars
  and baselines are unchanged.
- 2026-12-20 (frozen test run once, eval-final-20261220T070949Z, after Gate 6): `eval-final` now also runs the
  Root-Cause Agent on 35 stratified held-out cases (same size as dev) before scoring; before this it scored only the
  rule baseline on test. No metric, pass bar or baseline changed. Results: `reports/MFA_Model_Validation_Report_FINAL.md`.
- 2026-12-20 (after the frozen test run; frozen test NOT re-run): two changes found by the new real-text check (IMP-21).
  (1) **Verification-layer fix:** the date check now recognizes day ranges written in the email ("Oct. 6-12",
  "March 25–27") as explicit dates. Before this, a correctly quoted end date written as a range was held back (result before the fix kept in
  `reports/real_announcements_before_date_fix.json`; it used an older scoring layout). Counts of
  rejected fields per inbox in `signals_summary` are unchanged (dev 23, cycle 2, test-split emails 6), so no synthetic
  result moved. The frozen-test numbers in `reports/MFA_Model_Validation_Report_FINAL.md` stand as measured with the earlier check and
  are not re-measured. (2) **New robustness section (dev report only):** 12 short public retailer announcements
  (official newsrooms, excerpts of at most 125 characters, URL kept, `data/signals/real/announcements.jsonl`). Labels
  were drafted by Claude Code from the excerpt text; the owner check is pending, and the report says so. It is not a
  pass bar and does not enter record F1, the hallucination baseline or the CI regression gate. Its Signal Agent calls are
  logged under ledger task `signal_real` from now on; the first 12 were logged as `signal`, which moved the dev model
  comparison's Haiku average by about 1% (cost per 1,000 emails $0.258 to $0.255; latency 1.74 s to 1.73 s). The
  frozen-test model comparison is unaffected.
- 2026-12-20 (scope change after the frozen test, ADR-010 and ADR-003 amendment 2; frozen test NOT re-run): promotions
  now come from a retailer promo calendar (structured feed, no AI) reconciled with AI-read account-team emails. Added
  to the dev report, not as pass bars: feed-check recall on planted defects, reconciliation on planted staleness, conflicts
  where the calendar was right, and promo-week calendar accuracy vs real M5 price-cut weeks (calendar only, emails only,
  reconciled). The FVA chain on development data splits "+ signals" into "+ retailer promo calendar" and "+ AI-read
  emails, reconciled". `build_known` now sorts records stably by known week (ties keep arrival order, calendar before
  email). The red team gains five calendar checks and three frozen-window checks (48 attacks). The champion, metrics,
  pass bars and baselines are unchanged; the dev pass bars still hold (eval-20261220T100231Z). Frozen-test numbers
  measure email signals only and stay as measured.
- 2026-12-20 (editorial only): the other hand-written docs were merged into `docs/MFA_Solution_Handbook.md`, so the link to the
  metric formulas now points to its Metric definitions section. No metric, threshold, baseline or design changed. This
  file stays separate because every run manifest records its hash; the hash changes from this run on.

Evaluation plan v2 amendments: see the change log at the end of section E.

## J. Git commit hashes and working-tree status

Branch `phase0-remediation`, created from `bfc475e` (the commit that recorded the frozen run). Local commits only;
`git remote -v` returns nothing (no remote configured, nothing pushed).

| Commit | Date | Subject | Files |
|---|---|---|---|
| `7e3a8ac` | 2026-12-20 20:15:20 -0500 | Phase 0 reviewer decisions: eval plan v2.1, promotion concepts, approval states, Phase 1 manifests | 5 |
| `5249f5c` | 2026-12-20 20:15:13 -0500 | Phase 0 remediation (Gate 1 reopened): requirements v2, evaluation plan v2.0, history | 7 |
| `d2bd281` | 2026-12-20 20:15:13 -0500 | Generated reports: renamed to product names; current and stale outputs named | 32 |
| `0227cdd` | 2026-12-20 20:14:57 -0500 | Add retailer promo calendar feed (SYNTHETIC layout over REAL M5 price cuts) and real announcements | 6 |
| `b2b3670` | 2026-12-20 20:14:52 -0500 | Merge hand-written docs into one handbook; pre-registered eval plan renamed | 33 |
| `fc7cb6e` | 2026-12-20 20:14:38 -0500 | Restructure packages; promo intake (ADR-010), audit fixes, promotion flags (ADR-011), make inspect | 112 |
| `bfc475e` | 2026-12-20 02:13:57 -0500 | Frozen test run once (eval-final): all pass bars met; signal cache fix | 37 |

**Deviation from the approved six-group plan, stated plainly.** The approved groups were: (1) package rename and code,
(2) handbook merge, (3) ADR-010 data, (4) ADR-011 code, (5) reports, (6) remediation documents. ADR-010 and ADR-011
code edits live inside the renamed files, so groups 1 and 4 could not be separated at file level without rewriting
history by hand; they are one commit (`fc7cb6e`). The sixth commit carries the reviewer's decisions instead, and this
evidence package is a seventh commit. The intermediate document versions in `b2b3670` and `5249f5c` are the saved
pre-remediation and post-remediation copies, with one deliberate edit: the company name was replaced by neutral words
before committing.

**How staging was done.** Every path was listed from `git status --porcelain -uall`, reviewed by group, and staged
with explicit file lists (`git add -- <files>`, `git rm --cached -- <files>`); intermediate document versions were
staged as blobs (`git hash-object -w` + `git update-index --cacheinfo`) without touching the working tree. No
`git add .`, `-A` or `-u`.

**Checks before committing.** Secret patterns (Anthropic, OpenAI, AWS, GitHub, Slack keys, private keys, assigned API
key variables), personal e-mail addresses, files > 5 MB, `.env`, `data/raw/`, `*.duckdb`, `*.pkl`: none found in the
156 changed files. ruff (lint and format) and mypy strict passed; `make test`: 154 passed. The pre-commit hook is not
installed in `.git/hooks`, so its checks were run by hand. Package rename: no code or test imports an old module path
(the old names appear only in the deliberate compatibility map in `mfa/pipeline.py`); no live document links to a
deleted doc path; key modules import cleanly.

**Excluded from every commit:** `.env` and any credentials; `data/raw/` (M5, not redistributable); `data/processed/`
(databases, backtest pickles); `runs/` (manifests, per-run outputs, snapshots); `mlruns/`; `.venv/`, caches;
`docs/demo/` (private; now in `.gitignore`).

**Committed tree checks at `7e3a8ac`:** company name occurrences 0; files under `docs/demo/` 0; `.env`, raw or processed
data, run folders, databases or pickles 0.

**Working tree after the commits:** clean (`git status --porcelain -uall` empty, ignored files aside). This package is
committed after this table was generated.

## K. Evidence that historical frozen-test artifacts are preserved

| Artifact | Evidence |
|---|---|
| Frozen-run manifest | `runs/eval-final-20261220T070949Z/manifest.json` (local, gitignored): `git_commit` `8edb904-dirty`, `config_hash` `2c6f2b3f3cfb2589`, `eval_plan_hash` `88af2d8b2e8c541c`, models haiku / sonnet / opus, prompts signal v1 / rootcause v2, seed 42 |
| Frozen forecasts | `backtest_test.pkl` SHA-256 `eea13ee17207b9c7...`, identical in `runs/backtest-test-20261220T070422Z/` and `data/processed/` (local) |
| Frozen root-cause database | `data/processed/rootcause_test.duckdb` SHA-256 `508e8ca72d522e60...` (local) |
| Frozen report | `reports/MFA_Model_Validation_Report_FINAL.md` is a 100% identical rename of `reports/eval_report_test.md` from `bfc475e` (`git diff -M bfc475e HEAD` shows R100, 0 lines changed) |
| Frozen result files | `git diff bfc475e HEAD -- 'reports/*_test*' data/signals/test` is empty: every `*_test` report file and the test inbox, answer key and cached extractions are byte-identical to the commit that recorded the run |
| Plan used by the run | `docs/evaluation_plan_history/v1.3_used_by_frozen_run_8edb904.md`, SHA-256 `88af2d8b2e8c541c...` = manifest `eval_plan_hash` |
| Original plan | `docs/evaluation_plan_history/v1.0_registered_2026-12-19_979c910.md`, SHA-256 `f78c655f4c85ffc2...` |
| Working-tree snapshot before any remediation commit | `runs/snapshots/worktree-20261221T005030Z/` (local): 207 files, archive SHA-256 `9c5967ca0cd5dc02...`, per-file sums |
| Pre-ADR-011 processed data and reports | `runs/snapshots/pre-adr011-processed-20261220/` (local), with SHA-256 sums |

Limits that remain (not repaired, cannot be): the frozen run's exact working tree was not preserved, so its results
can be audited and re-scored from the preserved outputs but not re-derived from code; the run manifest lacks data
hashes. The preservation register, verbatim:

*Source: `docs/MFA_Solution_Handbook.md` lines 1234-1250 at commit `7e3a8ac` (verbatim).*

###### A. Evidence preservation register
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

*Source: `docs/MFA_Solution_Handbook.md` lines 1252-1260 at commit `7e3a8ac` (verbatim).*

###### B. Current / stale artifact register (2026-12-20)
| Artifact | Promotion definition | Status |
|---|---|---|
| `reports/MFA_Model_Validation_Report_FINAL.md`, `reports/*_test.*`, `eval_results_test.json` | old | HISTORICAL: preserved; never re-generated. Line 9 mislabels "2/2 blocks" as a pre-registered bar (eval plan v2 section 2) |
| `data/processed/mfa.duckdb` (base tables), `reports/data_summary.json`, `MFA_Data_Inspection_Report.md`, `data_inspection.json`, `signals_summary.json` | ADR-011 | Current |
| `data/processed/backtest_dev.pkl`, `reports/forecast_*.csv` (dev, 19:34) | ADR-011 | Current |
| `reports/MFA_Model_Validation_Report_DEV.md`, `eval_results.json`, `guardrails_red_team.csv`, `signal_eval.json`, `rootcause_cases_dev.csv`, `data/processed/rootcause_dev.duckdb` (05:02) | old | **Stale**: disagree with the current dev forecast files; `make eval` was interrupted (empty run `eval-20261221T003443Z`) |
| `reports/cycle_summary.json`, `MFA_SOP_ExecutiveSummary_LATEST.md`, `verify_demo.json`, cycle workbooks in `runs/cycle-*` | old | **Stale**; cycle tables are absent from the rebuilt `mfa.duckdb` until `make cycle` runs |
| `reports/MFA_LLM_Cost_Ledger.csv`, `MFA_Audit_Trail.jsonl` | n/a | Current (append-only) |

## L. Unresolved assumptions and limitations

Written for this package; each item points to where it is documented.

1. **Frozen run not reproducible** from code (dirty tree, no data hash, later code changes). Permanent. (Gate 1
   re-review A; R6)
2. **Stale outputs** after ADR-011: dev validation report, `eval_results.json`, red-team dev file, cycle outputs.
   Until re-run they must not be quoted next to current dev forecasts. (Re-review B; R7)
3. **Hindsight in promotion data:** calendar and email records are realized M5 price cuts with SYNTHETIC publication
   dates; every announced promotion happened. Signal value is an upper bound. (A31; eval plan v2 6.1)
4. **Promotion concept as built** still uses a provisional "unconfirmed cut = promotion" label and the old column
   names; origin-safe tests OS-1..OS-7 are not yet written. (ADR-011 amendment 1; F24, Phase 1)
5. **Manifests incomplete** (no data hashes, dirty flag field, environment versions) until Phase 1. (F20, NFR-7)
6. **AI value unproven:** Claude's forecast FVA vs the parser is unmeasured; the Root-Cause Agent was below the rule
   baseline in the HISTORICAL test (60.0% vs 65.7%). (F17, F18; R9, R10)
7. **No unseen evaluation data** remain for HOBBIES/HOUSEHOLD; FOODS is only partly independent and not run; the only
   fully independent test is a future shadow pilot. (Eval plan v2 section 5)
8. **Primary target change:** HISTORICAL results scored estimated demand; v2 scores observed POS. (A32)
9. **Domain gaps:** POS is not shipments or orders; state is not a customer; no inventory, OTIF, supply plan or real
   budget; budget gap is against a proxy. (1.3, 1.6; A1, A9, A16)
10. **Assumed current process:** the planner proxy (A8) and the current-state workflow are hypotheses; no time or
    effort baseline exists; the forecast-cell approval rate is a routing measure, not time saved. (1.4, 1.5)
11. **Approval policy as built:** no draft/published split yet; the per-proposal "> 20 SKUs" rule cannot fire; all
    thresholds are assumptions. (ADR-003 amendment 3; A13)
12. **No user evidence:** usefulness ratings not done; UAT and productivity experiment designed, not run; pilot planned,
    not executed; Power BI report not built. (1.5; section 13; F11, F21, F22)
13. **Synthetic test material:** emails, injected root-cause cases and planted defects are SYNTHETIC; 12 real
    announcements have labels pending the owner's check. (A7, A14, A15, A26)
14. **Public-release exposure:** early local commits contained private notes in the assistant instructions. A public copy
    needs fresh, sanitized history (applied in the public release).
    Nothing has been pushed. (Handbook section 4, private material)
15. **Secrets:** API keys were pasted into a chat earlier; they are not in the repository; rotation and revocation are
    pending (owner). (NFR-5; R14)
16. **References:** three of six references could not be read in full in this session and are marked "re-read before
    quoting". (Section 15.2)

*Source: `docs/MFA_Solution_Handbook.md` lines 1940-1952 at commit `7e3a8ac` (verbatim).*

##### 15.2 Reference register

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

## M. Proposed final Gate 1 verdict

**Proposed: PASS for the Phase 0 design baseline (v2.1).**

Basis:
- the reviewer's eight decisions are recorded (re-review section H, excerpted below);
- the design baseline is committed locally on `phase0-remediation`;
- historical evidence is preserved with checksums (K);
- every requirement has a measurable acceptance criterion and a responsible phase (D, G).

The verdict covers requirements and design only:
- it validates no implementation requirement;
- it re-passes none of Gates 2-6;
- every design-only item stays "Designed" until its phase implements and validates it.

Phase 1 may start only on the reviewer's go-ahead, with complete run manifests (F20) and origin-safe promotion tests
(F24) as its first acceptance criteria.

Open owner actions that do not block Gate 1 but are recorded:
- rotate and revoke the API keys;
- rate the usefulness samples;
- check the real-announcement labels;
- decide on public-release sanitization before any push.

*Source: `docs/MFA_Solution_Handbook.md` lines 1376-1387 at commit `7e3a8ac` (verbatim).*

###### H. Reviewer decisions and final corrections (2026-12-20)
The independent reviewer accepted the conditional PASS, subject to these decisions. Status of each:
| # | Decision | Where recorded | Status |
|---|---|---|---|
| 1 | Branch `phase0-remediation`, six-group local commits, explicit paths, no push | Section C; commit list in `docs/MFA_Phase0_Evidence_Package.md` | Done (local commits) |
| 2 | Keep HOBBIES + HOUSEHOLD; frozen results HISTORICAL; retrospective re-scores labeled REVISED-RETROSPECTIVE; FOODS assessed, protocol pre-registered, not run | Eval plan v2 sections 1, 5, 5.1 | Designed |
| 3 | Six-month horizon deferred; MFA positioned as an operational assistant for the demand review | 1.6; F23 | Designed |
| 4 | `docs/demo/` private; repository company-agnostic | 4 (private material); `.gitignore` | Done; known exposure in history and in `CLAUDE.md` positioning recorded |
| 5 | Three promotion concepts with earliest availability; origin-safe tests mandatory in Phase 1 | ADR-011 amendment 1; eval plan v2 3a; F24 | Designed |
| 6 | Directional ablation formulas; matched conditions; operational value independent of WAPE | Eval plan v2 6.1 | Designed |
| 7 | Four forecast approval states, transitions and audit events | 6 (forecast approval states); ADR-003 amendment 3 | Designed |
| 8 | Manifests and reproducibility moved to Phase 1; release evidence only from clean commits; local outputs separated | Eval plan v2 section 10; F20, NFR-3, NFR-7 | Designed |

*Source: `docs/MFA_Solution_Handbook.md` lines 1361-1374 at commit `7e3a8ac` (verbatim).*

###### G. Proposed Gate 1 verdict (for the independent reviewer to decide)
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
