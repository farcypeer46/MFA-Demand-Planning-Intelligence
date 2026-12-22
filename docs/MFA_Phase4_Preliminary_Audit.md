# MFA Phase 4 Preliminary Audit: planner workflow, Excel, business controls, financial visibility and operational readiness

**Type:** strictly read-only independent audit of the EXISTING Phase 4 implementation. **No Gate 5 verdict is issued here.**
**Date:** 2026-12-21. **Revision audited:** `67cd9e9` (worktree branch `worktree-phase4-audit`), clean tracked tree.
**Active methodology:** `docs/MFA_Evaluation_Plan_v2_Revised.md` v2.5 (section 15 added 2026-12-21, ADR-028..035).
**Supporting evidence:** `docs/phase4_preliminary_audit/` (three diagnostic scripts and their JSON outputs; all offline, stdlib only).

**What this audit did not do.** No live AI calls, no API spend, no `.env` or credential reads, no model training, no
backtest, no production `make cycle`, no `make demo-synthetic`, no frozen evaluation, no read of
`data/signals/test/` (frozen emails, answer key, extractions), no read of frozen root-cause cases, no
FreshRetailNet data, no dependency install, no change to any tracked file, no commit, no push, no access to the
primary working directory `<repository-root>`.

**Finding labels.** VERIFIED BY EXECUTION (an offline diagnostic in this audit produced the result), VERIFIED BY
CODE INSPECTION, DOCUMENTED (stated in project docs, not independently checked), ASSUMED, MISSING, CONFLICTING,
NOT TESTED, PENDING PHASE 3.

**Important framing.** This project keeps an unusually honest Phase 4 work register. Handbook § 1.8 lists F13
(draft/release), F14 (group rule), F15 (exposure rename), F21 (productivity experiment) and F22 (UAT) as Phase 4
scope; handbook § 14 Phase-4 bullet adds "forecast-cell approval rate label, report generator fix, Power BI build,
re-run the cycle". Several findings below confirm those registered items with code and data evidence rather than
discovering them. Each such finding says so explicitly. The findings that are **not** on any register are marked
**NEW** in the defect register.

---

## A. Executive summary

### Confirmed defects by severity

| Severity | Count | IDs |
|---|---|---|
| CRITICAL | 3 | P4-01, P4-02, P4-03 |
| HIGH | 9 | P4-04 … P4-12 |
| MEDIUM | 17 | P4-13 … P4-29 |
| LOW | 5 | P4-30 … P4-34 |
| OPPORTUNITY | 4 | P4-35 … P4-38 |
| **Total** | **38** | |

Of the 38, **21 are NEW** (not on any existing register), 17 confirm or extend a registered Phase 4 item, a
Gate 5 risk, or a Phase 2/3 audit finding.

### Five strongest existing capabilities

1. **The approvals round-trip is genuinely hardened.** `_check_against_proposals` (`mfa/planning_outputs/approvals.py:23-58`)
   takes item, region, week, before and proposed values from DuckDB and refuses any row whose cells differ from the
   stored proposal; a decision on an auto-applied or held change is refused; every validation runs *before* the first
   audit write. The workbook is a carrier for a decision, never a source of a number. This is a stronger control than
   most production planning tools expose at the spreadsheet boundary.
2. **Consensus is a real system of record with reversibility.** `consensus_forecast` keeps the audit id behind every
   cell (`consensus.py:28-37`), and `rollback` refuses unless the log verifies, the id is known, the record actually
   changed a forecast, and the change is still the one in force (`consensus.py:92-139`). Three unit tests plus an
   integration test cover it.
3. **The runbook's failure table.** Handbook § 11 maps 18 concrete error messages to a planner action. This is the
   single most adoption-relevant document in the repository and is rare at this scale.
4. **The cause→action separation is real and enforced.** `actions.py` is a fixed table; `proposed_forecast` computes
   every number in Python; on a rule/agent disagreement nothing is proposed and the planner decides
   (`cycle.py:380-386`). The agent cannot invent an action or a number.
5. **`mfa verify-demo`.** A deterministic, zero-cost demonstration that the citation gate blocks a 20%-off number, a
   fabricated citation and an uncited number, using one real read-only query. The best verification artifact in the
   repository and currently under-used.

### The ten most important problems

| # | ID | Problem | Business consequence |
|---|---|---|---|
| 1 | P4-02 | `make cycle` cannot complete from the committed state: `cycle.py:709/741/742` index `planner_proxy_i0`, which is in **no** committed report. The crash lands after the workbook, IBP export, BI workbook and 105 audit records are written, but before `proposals`, `consensus_forecast` and `cycle_summary.json`. | The Phase 4 workflow is not runnable end to end today; a failure in that window leaves a planner workbook whose Approvals rows have no matching `proposals` row, so every decision on it is refused. |
| 2 | P4-01 | All committed `reports/forecast_*` artifacts predate ADR-019: **10 of 10** current track-separation assertions fail against them. The cycle evidence in README and handbook comes from run `cycle-20261220T095951Z`, written at commit `d2bd281` (39th of 57), since when 9 commits changed `planning_outputs/`, `governance_controls/` or `config/`. | Every Phase 4 number currently quoted describes code that no longer exists; the exposure $ among them is the figure Phase 2 P2-01 already labels contaminated by frozen-test actuals. |
| 3 | P4-03 | Duplicate `change_id` rows on the Approvals sheet are not detected. Two rows for one proposal with conflicting decisions are both written to the audit log and the last silently wins in consensus. | An approved and a rejected decision on the same forecast cell can both be "recorded", with no error and no reconciliation. |
| 4 | P4-05 | "Revenue at risk ($, next 4 wks)", "Under-forecast risk ($): lost sales" and "Over-forecast risk ($): excess stock" are the live headers, while handbook § 2 states of the same column: *"Not revenue at risk, lost revenue or excess inventory"*. | A planner and a Finance partner read an 80%-interval width as money at stake. The project's own risk register calls this R12. |
| 5 | P4-06 | No S3/S4 split. `consensus_forecast` is draft and published plan at once; `export_current` re-exports with no authorization check; the audit vocabulary has no `release` event. Tier 0 changes land directly in the exported plan. | "Nothing is published without me" (US-04) is not true as built. The handbook already says the demo must say so. |
| *[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]* | | | |
| 7 | P4-09 | Tier 2 escalations are economically trivial and conflict-driven: 13 items, $204 total, min $3.57, max $37.01; 10 of 13 fired on "conflicting signals", which has no materiality floor. | A planning manager asked to adjudicate a $3.57 change will stop opening the workbook. The $500 and $5,000 thresholds have never been reached by any recorded proposal (max $40.62). |
| 8 | P4-10 | The BI `accuracy` sheet stacks 7 dimensions, so `SUM(volume)` and `SUM(rows)` are exactly **7×** the truth, and it carries no `abs_error` numerator, so a correct pooled WAPE needs SUMX logic the spec forbids. An unweighted average of slice WAPE gives **30.97%** against a true **24.47%** — 6.5 points wrong. | Any leadership visual built without a dimension filter reports a wrong accuracy figure that reconciles with nothing. |
| 9 | P4-07 | Approver identity is user-entered free text; `FALLBACK_APPROVER = "planner"` for every Tier 0/1 row; the same operator can type the manager's name or pass `--approver`. No separation of duties. | Tier 2 "manager sign-off" is a typed string, not an authorization. It must never be described as verified identity. |
| 10 | P4-04 | The approvals import is not transactional: audit JSONL, `planner_decisions`, `consensus_forecast` and the export commit independently, although `store.transactional_refresh` exists and is used by `make data`. | A failure after the audit writes leaves decisions logged as made but not applied, with no compensating record. |

### Immediate corrections (no Phase 3 dependency, low effort, high return)

1. Re-run `make backtest` then `make cycle` on a clean commit, and restate every Phase 4 number in README and the
   handbook from the new `cycle_summary.json` (fixes P4-01, unblocks P4-02).
2. Reject duplicate `change_id` rows in `import_decisions` before any audit write (P4-03) — about five lines.
3. Rename the exposure columns and every label that reads them (P4-05, P4-22) — the correct wording already exists in
   handbook § 2.
4. Add a materiality floor to the conflicting-signal Tier 2 rule, or route sub-floor conflicts to the planner
   (P4-09) — a `policy.yaml` change plus one branch.
5. Wrap the approvals import in one DuckDB transaction and write the audit records last (P4-04).

### Phase 3 dependencies

Only the integration contract in section O and findings P4-16/P4-17 (exception identity and continuity) touch
Phase 3. `mfa/investigation/` does not exist at `67cd9e9`; every Phase 3 statement in this report is
PENDING PHASE 3 and no unfinished Phase 3 work is reported as a Phase 4 defect.

### What should be preserved

The approvals value-integrity check, the consensus/rollback design, the cause→action table with the disagreement
rule, the runbook failure table, the atomic-write discipline, the per-sheet data-provenance note rows, the
`$`-sorted Approvals sheet, `verify-demo`, the kill switch, and the golden-file Excel structure test.

### What should be simplified or removed

The Approvals sheet's 20 columns (`week_idx`, `source`, `policy_reason` and `cause` duplicate information already in
`why_change` and `tier`); the Exceptions sheet's technical columns in favour of segment identity; the Power BI
scorecard pages, which carry HISTORICAL v1 frozen-test numbers into a leadership surface and should be cut from the
demo rather than relabelled; and the `tiers` vs `held` split in the audit payload, which records a frozen-horizon
hold as `tier: 0`.

---

## B. Revision and audit boundaries

| Item | Value |
|---|---|
| Working directory | `<repository-root>` |
| Worktree | isolated, `locked`; git dir `<repository-root>/.git/worktrees/phase4-audit` |
| Branch | `worktree-phase4-audit` |
| Starting commit | `67cd9e96e04c53c9ae00fd23233c3c4cb52900fd` |
| Starting tree hash | `a757673368b03d3503899de0b3ab714f3cc36d84` |
| Starting status | clean (no modified, staged or untracked tracked-path entries) |
| Primary directory | `<repository-root>` on `phase0-remediation` at the same commit — **not accessed** |
| Symlinks in tree | none (`find . -type l` empty) |
| Audit paths | both free at start; no renaming needed |
| Tracked files | 331 |

### Evidence unavailable because this is an isolated worktree

`data/raw/`, `data/processed/` (so `mfa.duckdb`, `mfa_dev.duckdb`, `frn_benchmark.duckdb`, `champion_choice.json`),
`runs/` (so no generated planner workbook, BI workbook, one-pager PDF or IBP export), `mlruns/`, `.venv/`,
`docs/demo/` — all gitignored. Per the brief, their absence is **not** read as absent functionality. `reports/` and
`data/signals/` are tracked and were available.

No Python environment with `pandas`/`openpyxl` exists in this worktree and none was created, so **no workbook was
generated and none was rendered**. Section F therefore distinguishes structural analysis from visual validation and
claims no visual verification.

### Audit artifacts created (full absolute paths)

```
<repository-root>/docs/MFA_Phase4_Preliminary_Audit.md
<repository-root>/docs/phase4_preliminary_audit/scripts/p4_slice_aggregation.py
<repository-root>/docs/phase4_preliminary_audit/scripts/p4_workbook_geometry.py
<repository-root>/docs/phase4_preliminary_audit/scripts/p4_committed_reports_track_check.py
<repository-root>/docs/phase4_preliminary_audit/results/p4_slice_aggregation.json
<repository-root>/docs/phase4_preliminary_audit/results/p4_workbook_geometry.json
<repository-root>/docs/phase4_preliminary_audit/results/p4_committed_reports_track_check.json
```

---

## C. Current workflow architecture

### Actual active methodology

`docs/MFA_Evaluation_Plan_v2_Revised.md`, version **v2.5** (change log entry 2026-12-21, section 15 added by
ADR-028..035). v1 (`MFA_Evaluation_Plan_PreRegistered.md`, frozen 2026-12-20) governs HISTORICAL results only.
Design baseline for requirements is **v2** (Phase 0 remediation, handbook § 15.1).

### Module map and dependency direction

```
config/{settings,policy,context,planning_model}.yaml
        │
mfa/config.py ──► every module (no magic numbers found in the Phase 4 path)
        │
data/processed/mfa.duckdb ──┬── mfa/store.py (governed views, artifact_registry, transactional_refresh)
                            │
reports/*.csv|json ─────────┤   (10 loose files; read by the cycle with NO version check — P4-15)
                            │
                            ▼
mfa/planning_outputs/cycle.py  (829 lines, the Phase 4 orchestrator)
    ├─ load_arrays / load_signals / load_backtest        (Layer 1-2)
    ├─ run_backtest(..., cycle_origin=T) + fixed_champion  → stat, sig, p10, p90
    ├─ analytics.recent_performance → .exceptions → .budget_gap → .drift → .pace
    ├─ RootCauseAgent (top 20 only) + analytics.rule_based_cause
    ├─ PolicyGate.classify  → consensus[] (Tier 0 only)  + appr_rows (Tier 1/2)
    ├─ excel_export.write_workbook  (9 sheets)
    ├─ bi_export.write_bi (6 + 4 scorecard sheets)
    ├─ sop_onepager.build_markdown / write_pdf
    └─ write_table: cycle_forecast, exceptions, proposals, consensus_forecast
                            │
mfa/cli.py cmd_approvals ──► approvals.import_decisions ──► consensus.apply_decisions ──► export_current
mfa/cli.py cmd_rollback  ──► consensus.rollback
mfa/cli.py cmd_audit_verify ─► governance_controls.audit.verify
```

### Existing output artifacts (per run)

| Artifact | Writer | Contents |
|---|---|---|
| `MFA_DemandReview_PlannerWorkbook_<cycle>.xlsx` | `excel_export.write_workbook` | 9 sheets: Summary, Promotions, Promo Inbox, Exceptions, Approvals, Forecast, Accuracy, Inventory, Audit |
| `MFA_PowerBI_ReportDataset_<cycle>.xlsx` | `bi_export.write_bi` | 6 required flat sheets + 4 scorecard sheets |
| `MFA_SOP_ExecutiveSummary_<cycle>.md` / `.pdf` | `sop_onepager` | 6 numbered sections |
| `MFA_IBP_ConsensusDemandExport_<cycle>.csv` | `cycle.py:646` | the Forecast sheet + `information_set` |
| `..._CURRENT.csv` | `consensus.export_current` | re-exported after approvals or rollback |
| `reports/cycle_summary.json`, `reports/MFA_SOP_ExecutiveSummary_LATEST.md` | `cycle.py` | cycle state |
| `reports/MFA_Audit_Trail.jsonl` | `governance_controls.audit` | append-only hash chain |

### Documented design vs implemented behaviour

| Area | Documented | Implemented at `67cd9e9` | Label |
|---|---|---|---|
| Forecast approval states S1-S4 | Handbook § 6 table, ADR-003 amendment 3 | S1/S2/S3 only; no S4, no `release` event, no authorization check on export | DOCUMENTED as Phase 4 (F13); CONFIRMED absent |
| Group blast-radius rule (> 20 SKUs, common source) | Handbook § 6, F14 | `skus_in_proposal` exists in `ProposedChange` and is unit-tested, but `cycle.py` never sets it — unreachable from production | DOCUMENTED as Phase 4 (F14); CONFIRMED unreachable |
| Exposure rename and floor at 0 vs selected plan | Handbook § 2 and § 6, F15 | legacy names and no floor; reference plan is `sig`, not consensus | DOCUMENTED as Phase 4 (F15); CONFIRMED absent |
| "Forecast-cell approval rate" (not planner effort) | CLAUDE.md § 5, handbook § 2 | one-pager line 89 still reads "Planner effort"; `cycle_summary.json` key is `planner_effort_share` | CONFLICTING |
| Power BI report (5 pages) | Handbook § 12 | a flat Excel dataset only; `powerbi/` directory absent | DOCUMENTED as a gap (item 31); CONFIRMED |
| pandera contracts "at every layer boundary" | CLAUDE.md § 13 | 4 schemas (sales, availability runs, forecasts, promo events); **none** for `proposals`, `planner_decisions`, `consensus_forecast`, `exceptions`, `cycle_forecast` | NEW gap |
| CI eval-regression gate + coverage floors | CLAUDE.md § 13 | neither in `.github/workflows/ci.yml`; `reports/eval_baseline.json` and `tests/fixtures/llm` absent; no `--cov-fail-under` | CONFLICTING (extends P3-16) |
| NFR-4 "a failed step leaves no partial output" | Handbook § 1.9 | per-file atomic writes yes; the cycle and the import are not transactional | CONFLICTING |

---

## D. End-to-end planner journey

Reconstructed from `mfa/cli.py`, `cycle.py`, `approvals.py`, `consensus.py`, handbook § 10-11, and the recorded
cycle `cycle-20261220T095951Z`.

| # | Step | Actor | Input | Action | System response | Output | Manual effort | Rule | Failure behaviour | Audit evidence |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Start a cycle | analyst (**not** the planner) | terminal | `make signals` then `make cycle` | 6 numbered console steps | workbook, BI file, one-pager, IBP CSV | two commands | `settings.cycle.as_of` | contract violation stops the run; **a mid-cycle crash leaves partial DB state (P4-02)** | `run_id`, manifest |
| 2 | Identify the period | planner | Summary A1 | read | — | "cycle as of the week starting YYYY-MM-DD" | none | `as_of: dev_end` | n/a | run manifest |
| 3 | Receive the baseline | planner | Forecast sheet | read | — | statistical / promo adjustment / consensus / P10 / P90 | none | ADR-001 grain | n/a | `cycle_forecast` |
| 4 | Identify material exceptions | planner | Exceptions sheet | read top-down | — | 50 rows, `$`-ranked | none | 4 rules, top 50 | silently truncated (**P4-17**) | `exceptions` table |
| 5 | Understand why | planner | Exceptions `rule_cause`/`agent_cause`/`cause_source` | read | — | two opinions + status | **judgement on 9 of 20 reviewed** | handbook § 6 side-by-side | disagreement ⇒ no proposal | `rootcause_finding` |
| 6 | Review history | planner | Accuracy sheet (dev backtest) | read | — | WAPE/accuracy/bias by method | none | — | **mixes Track A and B, unlabelled (P4-25)** | — |
| 7 | Review proposed changes | planner | Approvals sheet | read 20 columns | — | 27 rows | scroll right past 14 columns (**P4-18**) | tiers | — | `proposal` records |
| 8 | Evaluate exposure | planner / Finance | `change_usd`, exposure $ | read | — | $ per row | none | retail shelf price | **mislabelled (P4-05), mixed bases (P4-21)** | — |
| 9 | Accept / reject / modify | planner | Decision, Your value, Reason, Approver | type into 4 columns | none until import | filled workbook | 27 × up to 4 entries | `VALID`, `REASON_CODES` | dropdown only on 2 of 4; **no protection (P4-11)** | — |
| 10 | Escalate | planner → manager | Tier 2 rows | send the file | none | — | out-of-band email | Tier 2 rules | no routing, no aging, no owner field | — |
| 11 | Document justification | planner | `reason_code` | optional dropdown | accepted when blank | — | optional | — | **never required (P4-27)** | `planner_decision.reason_code` |
| 12 | Return decisions | planner | `make approvals WORKBOOK=… APPROVER=…` | terminal | validate → log → apply → export | `planner_decisions`, `..._CURRENT.csv` | **a command line (P4-12)** | `approvals.py` | all-or-nothing refusal; **not transactional (P4-04)** | `planner_decision` records |
| 13 | Resolve validation errors | planner | error text | re-edit | — | — | first 5 problems only | — | one bad row blocks every good row | — |
| 14 | Obtain management approval | manager | Approver column or `--approver` | type a name | accepted | — | typing | Tier 2 needs a name | **unauthenticated string (P4-07)** | `approver` field |
| 15 | Publish / release | — | — | — | — | — | — | — | **no such step exists (P4-06)** | — |
| 16 | Review the S&OP output | leader | one-pager MD/PDF | read | — | 6 sections | none | — | missing-input renders as 0.00 (**P4-13**) | — |
| 17 | Review prior decisions | planner | next cycle | — | `planner_decisions_fva` computed | **surfaced nowhere (P4-36)** | — | — | `decisions: 0` to date | `planner_decisions` |

### Could a nontechnical planner complete this without developer assistance?

**No.** Steps 1, 12 and the rollback path require a terminal (`make`, `uv run python -m mfa.cli`). Steps 10 and 15
have no system support at all. Steps 5 and 13 need interpretation a planner cannot resolve from the workbook alone.
This is partly a deliberate constraint (CLAUDE.md § 1b forbids a custom UI), so the fix is not a UI but a single
double-clickable wrapper script plus an in-workbook "what to do next" block — see section Q.

### Unnecessary manual handoffs, duplication and missing steps

- **Handoff:** Tier 2 rows leave the system entirely (step 10) and come back in the same file, with no record that
  they were sent, to whom, or when.
- **Duplication:** the same promotion is decided up to six times (P4-08).
- **Confusing terminology:** "Revenue at risk" (P4-05), "Planner effort" (P4-22), `week_idx` labelled
  "Week index (system)" on a planner sheet, and `tier` labelled "Approval level (1 planner, 2 manager)" while the
  sheet can contain tier 0 rows in colour.
- **Missing:** release/publish (P4-06), approval aging and deadlines (P4-37), carry-forward of unresolved exceptions
  (P4-17), and any in-workbook view of what the planner decided last cycle (P4-38).

No time saving is claimed anywhere in this report, and none is derivable from the available evidence.

---

## E. Exception management

### How exceptions are generated, ranked and cut

`analytics.exceptions` (`analytics.py:58-94`). A series is flagged if **any** rule fires:

| Rule | Condition | Source |
|---|---|---|
| `tracking_signal` | `abs(TS over 13 weeks) > 4` | `settings.monitoring.tracking_signal_alert` |
| `high_recent_error` | `recent_wape > 0.5` **and** `recent_volume >= 20` | hardcoded 0.5 / 20 in `analytics.py:84` |
| `pace` | season-to-date actual/forecast outside 0.85-1.15 after ≥ 4 weeks | `settings.pace` |
| `stockout` | any stockout day in the last 8 weeks | hardcoded `> 0` in `analytics.py:88` |

Flagged rows are sorted by `revenue_at_risk_usd` descending and cut to `settings.cycle.exceptions_top_n = 50`.

### Answers to the audit questions

| Question | Finding |
|---|---|
| Thresholds documented? | Yes, handbook § 6 "Exception screen". |
| Thresholds match the implementation? | Yes for tracking signal and pace (config-driven). **No** for `high_recent_error` (0.5 / 20) and `stockout` (`> 0`): these are magic numbers in `analytics.py:84,88`, against CLAUDE.md § 12 "no magic numbers". |
| Ranking reflects material business impact? | **No.** The rank metric is the dollar *width of the 80% interval*, which rewards uncertainty, not loss. A perfectly forecast high-volume item with wide intervals outranks a badly biased small one. |
| Positive and negative deviations distinguished? | Yes in the columns (`under_risk_usd`, `over_risk_usd`), but the **rank** uses their sum, which is the full interval width. |
| Forecast horizon considered? | **No.** Exposure sums h = 1..4 with no weighting and no flag for weeks inside the frozen horizon, where the decision is already lost. |
| Persistent errors get appropriate attention? | Partly: tracking signal and 13-week WAPE capture persistence; nothing carries a case forward. |
| Intermittent products treated appropriately? | **No.** No demand-pattern column reaches the sheet; `change_pct` returns 1.0 for a zero baseline, so intermittent items escalate to Tier 2 on any change. |
| New products handled separately? | **No.** The `npi` tag exists in Layer 1 but never reaches the exceptions frame or the workbook. |
| High-volume products dominate the queue? | **Yes**, structurally: exposure scales with units × price. |
| Low-volume percentage noise? | Suppressed by the `recent_volume >= 20` guard on `high_recent_error`, but **not** on `stockout` or `tracking_signal`. |
| Related regional exceptions duplicated? | **Yes.** item × state are independent rows; the same item appears in CA, TX and WI as three exceptions. |
| Multiple exceptions per item grouped? | **No** grouping of any kind. |
| Important cases silently excluded? | **Yes.** The number flagged before the top-50 cut is computed (`analytics.py:92`) and then discarded; it is in no report, no funnel step and no log. |
| Arbitrary top-N limit? | Yes, `exceptions_top_n = 50`, and separately `rootcause_max_items = 20` for the AI review. |
| What happens outside the limit? | Nothing. Not carried, not counted, not disclosed. |
| Unresolved cases carried forward? | **No.** |
| Previously reviewed cases re-raised? | **Yes**, with no suppression and no memory. `exception_id` is a per-cycle rank, so `EX0007` names a different item each cycle. |

### The historical workload claims, traced

All nine figures trace to **one** file, `reports/cycle_summary.json`, run `cycle-20261220T095951Z`, and are
reproduced verbatim in `README.md:141-143`. Independent reconstruction from `reports/MFA_Audit_Trail.jsonl`
(105 `proposal` records with that `run_id`) agrees exactly.

| Claim | Value | Source field | Denominator / construction | Verdict |
|---|---|---|---|---|
| Forecast cells | 38,688 | `forecast_cells` | `arr.n (4,836) × H (8)` | **Supportable as stated.** |
| Exceptions | 50 | `exceptions` | `len(exc)` after `head(50)` | **Supportable but misleading:** it equals the cap exactly, so it is a limit, not a count. The pre-cut count is unrecorded. |
| Proposed adjustments | 105 | `proposals` | `len(proposals)`; audit confirms 105 | **Supportable.** All 105 are promo-driven (81 `signal`, 24 `calendar`); **zero** from root cause. |
| Automatic applications | 51 | `tiers["0"]` | non-held Tier 0 | **Supportable.** All 51 cite "under $25 materiality floor"; **none** cites "within auto-apply limits". |
| Held proposals | 27 | `held.count` | frozen horizon, < $25, no other reason | **Supportable**, $233.50 total. |
| Planner reviews | 14 | `tiers["1"]` | Tier 1 | **Supportable**, $451.64 total. |
| Manager reviews | 13 | `tiers["2"]` | Tier 2 | **Supportable**, $203.98 total; 10 of 13 on "conflicting signals". |
| Human-reviewed cells | 27 | 14 + 13 | — | **Supportable as a count of routed proposals.** It is not a count of cells a planner looked at: the planner also reads 50 exception rows and the Promotions and Promo Inbox sheets. |
| Human-review rate | 0.07% | `planner_effort_share` = 27 / 38,688 = 0.000698 | — | **Arithmetically correct, conceptually unsupportable as a workload measure.** See below. |

**Have forecast cells, exceptions, proposals, decisions and planner workload been treated as equivalent?** Partly.
The funnel (`cycle_views.funnel`) keeps them as separate labelled steps, which is good practice, and the README
bullet states counts without claiming a saving. But the single ratio **27 / 38,688** places a numerator of
*proposals routed* over a denominator of *all forecast cells*, and the one-pager renders it as
`"Planner effort: 0.1% of SKU-weeks need review"` (`sop_onepager.py:89`). That is the equivalence the project's own
rename (CLAUDE.md § 5: "Not a time measure") was meant to prevent, and handbook item 24 registers it.

**Have excluded cases been counted as work eliminated?** Not in words, but the ratio has that effect
arithmetically. The numerator cannot exceed a structurally capped quantity:

- only cells where `sig ≠ stat` (promo-driven) or a root-cause action yields a number can become proposals;
- root-cause proposals require cause `data_error` or `promo_missing_or_misforecast` (`actions.py:29-33`) — neither
  occurred, so the AI path contributed **zero**;
- root cause only runs on the top 20 of the top 50 exceptions;
- one proposal per SKU-week (`cycle.py:409-412`).

So the ratio measures *how few changes this configuration proposes*, not how much review the solution removed. The
27 held proposals and the un-ranked flagged exceptions are outside both numerator and denominator.

**Supportable restatement:** "In cycle `cycle-20261220T095951Z`, 27 of 38,688 forecast cells (0.07%) carried a
proposed change that the policy gate routed to a person; 51 immaterial changes totalling $511 were applied
automatically and 27 totalling $234 were held. 50 item-regions were ranked for review. This is a routing measure of
one configuration on this dataset, not a measure of planner time."

**All of these figures are stale** — see P4-01.

---

## F. Excel usability

**Method.** Static analysis of `mfa/planning_outputs/excel_export.py` (459 lines) at `67cd9e9`, with the geometry
derived mechanically and re-checked against the source by
`docs/phase4_preliminary_audit/scripts/p4_workbook_geometry.py` (7 of 7 source checks pass). **No workbook was
generated and none was rendered. No visual verification was performed or is claimed.**

### A. Workbook structure

| Element | Finding |
|---|---|
| Sheet names and order | `Summary, Promotions, Promo Inbox, Exceptions, Approvals, Forecast, Accuracy, Inventory, Audit` — in the order a planner works. Asserted by `test_excel_golden_structure`. **Strength.** |
| Navigation | None beyond sheet tabs: no index links, no back-to-Summary. |
| Column ordering | Good on Exceptions (`EXCEPTION_FRONT` puts $ and causes first, asserted by test). **Poor on Approvals:** the four input columns sit at positions 15-18 of 20. |
| Input vs calculated separation | **Visual only.** `INPUT_FILL` (green) on four header cells. No locking. |
| Frozen panes | `A3` on every data sheet — rows 1-2 frozen, **no column frozen**. |
| Filters | **None.** `ws.auto_filter` appears nowhere in `mfa/`. |
| Sorting | Pre-sorted (Approvals by `change_usd` desc, Exceptions by exposure desc); the planner cannot re-sort without doing it manually, and doing so breaks nothing on import because values are re-read from DuckDB. |
| Column widths | `max(11, min(40, len×1.1))` with four explicit overrides on Approvals. Reasonable. |
| Readability | Row 1 = purpose + data provenance, row 2 = plain-language headers, data from row 3. Asserted by test (no `_` in any header outside Audit). **Strength.** |
| Conditional formatting | **None** in the Excel sense. Static `PatternFill` applied at build time to `tier`, `promo_status` and `check` cells only. Acceptable, but the fills do not follow re-sorted rows. |
| Visibility of important decisions | Tier colour on the `tier` cell only, not the row. |
| Accessibility | Colour is the sole carrier of tier and promo status; the `tier` cell also contains the number, and `promo_status`/`check` contain text, so colour is redundant rather than load-bearing. Font sizes 7.5-15. No alt text on the embedded stockout chart. |
| Print / presentation | No print area, no page setup, no repeat-rows. The Audit sheet and Forecast sheet (4,836 × 8 rows) are unprintable as laid out. |

### B. Business comprehension

Can a planner immediately understand…

| Question | Answer |
|---|---|
| Which products need attention | **Yes** — Exceptions, $-ranked, with a plain "Needs your review" flag. |
| Why the exception occurred | **Partly** — `rule` (flag raised) plus two causes and a Status column. On 9 of 20 reviewed items the answer is "two different causes; you decide". |
| What the baseline forecast is | **Yes** — Forecast sheet `statistical_forecast`. |
| What change is proposed | **Yes** — Approvals `current_fcst` → `proposed_fcst`. |
| Increase or decrease | **Only by comparing two numbers.** There is no direction column, no sign, no arrow; `change_usd` is an absolute value (`policy.py:28-30`). In the recorded cycle **all 105 proposals were decreases** (the learned promo factor is 0.852), which makes the omission easy to miss and dangerous when a cycle contains both. **NEW finding, P4-18 sub-item.** |
| Financial interpretation | **Mislabelled** — see P4-05 and P4-21. |
| Who owns the decision | Partly: `tier` is labelled "Approval level (1 planner, 2 manager)". No named owner, no function. |
| What action is required | **Yes** — `recommended_action` from the rule table. |
| What happens after approval | Only from the handbook, not the workbook (the Approvals note says "then import (make approvals)"). |
| Whether information is missing | **No.** A missing planned price produces a Tier 1 row whose `policy_reason` says "planned price unknown", which is good; a missing budget or a zero exposure is silent. |
| Whether a recommendation has enough evidence | Partly, via Exceptions `cause_source`. The Approvals sheet carries no evidence status at all. |

### C. Input controls

| Control | Finding |
|---|---|
| Editable cells | **All of them.** No protection anywhere. |
| Locked cells | **None.** |
| Dropdown validation | `decision` (Approve/Reject/Edit) and `reason_code` (6 codes), both `allow_blank=True`. Excel list validation does not apply to pasted values. |
| Numeric constraints | **None on `edited_value`.** Enforced only at import (`_bad_edit`: finite, ≥ 0). |
| Required comments | **None.** `reason_code` may be blank (P4-27). |
| Valid decision values | Enforced at import (`VALID`); an invalid value raises and blocks the whole import. |
| Invalid dates | `week_start` is display-only; `week_idx` is re-read from DuckDB. Safe. |
| Negative quantities | Rejected at import. |
| Decimal precision | Workbook shows 2 dp; `VALUE_TOLERANCE = 0.01` reconciles. Correct. |
| Missing values | Rows with a blank `decision` are dropped silently (`import_decisions:73`). |
| Row insertion | Not prevented; a new row with an unknown `change_id` is refused at import. Safe but loud. |
| Row deletion | **Not prevented and not detected.** A deleted proposal is silently skipped; nothing reconciles routed vs decided (P4-31). |
| Duplicate records | **Not prevented and not detected (P4-03, CRITICAL).** |
| Changed identifiers | Refused by `_check_against_proposals`. **Strength.** |
| Sorting / filtering effects | Harmless: the import keys on `change_id` and re-reads values from DuckDB. **Strength.** |
| Copying decisions between rows | Possible and undetectable — the likeliest route to P4-03. |
| Formula-containing cells | `pandas.read_excel` uses `data_only=True`, so a formula typed and saved by Excel yields its cached value (fine) while a programmatically inserted formula yields `None` and is read as blank. Low risk, untested. |
| Altered hidden columns | No hidden columns exist. |
| Unexpected structure | `read_sheet` tolerates both the current and the legacy header layout; a missing required column raises a `KeyError` rather than a planner-readable message. |

### D. User experience assessment

The workbook reads as a **well-documented data export with a decision form bolted to the right-hand end**, not yet
as a decision tool. The Summary funnel, the per-sheet provenance notes and the $-ranked Exceptions sheet are
genuinely good and better than most internal planning spreadsheets. The Approvals sheet is where it breaks down: a
planner deciding in column O cannot see the item in column A, has no direction indicator, no filter, and no
protection against the one error (a duplicated or copied row) that the import cannot catch.

- **Essential and present:** `change_id`, `item_id`, `state_id`, `week_start`, `current_fcst`, `proposed_fcst`,
  `change_usd`, `tier`, `why_change`, `recommended_action`, and the four input columns.
- **Clutter:** `week_idx` ("Week index (system)"), `source` (duplicates `why_change`'s first sentence),
  `policy_reason` (duplicates `tier`), `cause` (duplicates `recommended_action`'s basis).
- **Missing:** direction (+/−), % change, ABC/XYZ class, item description, a "decide by" date, and the exception id
  that links a row back to the Exceptions sheet.

---

## G. Approval governance

### Tiers and thresholds, traced

| Rule | `config/policy.yaml` | `policy.py` | Handbook § 6 | Unit test |
|---|---|---|---|---|
| `tier0_max_pct` 0.05 | ✔ | `:93` | ✔ | `test_tier0_small_change_auto_applies` |
| `tier0_max_usd` 500 | ✔ | `:93` | ✔ | — (never reached in any recorded run) |
| `tier0_materiality_floor_usd` 25 | ✔ | `:94` | ✔ | `test_materiality_floor_*` (3 tests, both boundaries) |
| `tier1_max_pct` 0.25 | ✔ | `:81` | ✔ | `test_materiality_floor_is_strict` (exactly 25% ⇒ Tier 1) |
| `tier1_max_usd` 5000 | ✔ | `:83` | ✔ | `test_tier2_large_or_frozen` |
| `tier2_max_skus` 20 | ✔ | `:79` | ✔ ("cannot fire") | `test_frozen_window_hold_is_narrow` — **unit-tested but unreachable from `cycle.py`** |
| `frozen_horizon_weeks` 2 | ✔ | `:77` | ✔ | ✔ |
| `frozen_hold_below_usd` 25 | ✔ | `:86` | ✔ | `test_frozen_window_hold_is_narrow` (exactly $25 ⇒ Tier 2) |
| `cycle_auto_apply_cap_usd` 10000 | ✔ | `:101` | ✔ | accumulation only; **the $10,000 edge is not tested** |

Evaluation order (`policy.py:65-108`): Tier 2 reasons are collected first and always win, except the narrow
frozen-and-immaterial hold. Then unknown price ⇒ Tier 1. Then Tier 0. Else Tier 1. The order is correct and matches
the documentation.

### Boundary analysis

| Boundary | Behaviour | Correct? |
|---|---|---|
| exactly 5% | `<=` ⇒ Tier 0 | matches docs |
| exactly 25% | `>` is false ⇒ not Tier 2; falls to Tier 1 | matches docs, tested |
| exactly $500 | `<=` ⇒ Tier 0 | matches docs |
| exactly $5,000 | `>` is false ⇒ Tier 1 | matches docs, tested |
| exactly $25 (floor) | `<` strict ⇒ **not** floor ⇒ Tier 1 | matches docs, tested |
| exactly $25 (frozen hold) | `<` strict ⇒ **not** held ⇒ Tier 2 | matches docs, tested |
| `old == 0`, `new != 0` | `change_pct = 1.0` ⇒ Tier 2 | documented; floods Tier 2 for intermittent items |
| price NaN / 0 / negative | never Tier 0, never held ⇒ Tier 1 (or 2) | correct, tested |
| cap exactly $10,000 | `>` strict ⇒ the change that reaches exactly the cap still auto-applies | consistent, untested |
| cap ordering | changes are classified in `np.nonzero` row-major order, so **which** change consumes the cap is arbitrary with respect to materiality | **NEW, P4-23 sub-item** |

### S1-S4 states: what exists

| State | Exists? | Evidence |
|---|---|---|
| S1 statistical forecast | **Yes** — `forecast_sheet.statistical_forecast`, `cycle_forecast.fcst_statistical` | — |
| S2 proposed adjustment | **Yes** — `proposals` table + `proposal` audit event with source, before/after, $ , tier, reasons | — |
| S3 draft demand plan | **Yes** — `consensus_forecast` with `last_change_audit_id`, `last_change_source` | `consensus.py:28-37` |
| S4 approved and published consensus | **No.** No status column, no version id, no plan hash, no `release` event, no authorization check in `export_current` | `consensus.py:142-151` |
| Rejection | Yes — `decision = Reject` leaves the cell; recorded | `consensus.py:77-78` |
| Held | Yes — `Decision(held=True)`, never applied, never routed | `policy.py:86-88` |
| Expired decisions | **No concept.** | — |
| Escalations | Tier 2 classification only; no routing, no notification, no aging | — |
| Reopened decisions | **No concept** (`S4 → S3` is designed, not built). | — |

### Governance questions answered

| Question | Answer | Evidence |
|---|---|---|
| Tier 0 changes only the draft? | **No** — `consensus[i,j] = c.new` (`cycle.py:470`) feeds the exported IBP plan and the BI `forecast` sheet directly. | P4-06 |
| Can automatic actions bypass human publication approval? | **Yes**, because no publication approval exists. | P4-06 |
| Named approver required? | Only for Tier 2 Approve/Edit. Tier 0/1 fall back to the literal `"planner"`. | `approvals.py:17,119` |
| Can a user approve their own restricted proposal? | **Yes.** Nothing links the operator to the typed name, and `--approver` sets it globally. | P4-07 |
| Manager-only actions enforced? | Only as "a non-empty string is present". | P4-07 |
| Rejected changes stay rejected? | Within a cycle, yes. A new cycle rebuilds `consensus_forecast` from the fresh statistical forecast, so a rejection does not persist into the next plan. | `consensus.build_table` |
| Held changes stay out of the published plan? | **Yes** — `continue` before any write (`cycle.py:467`). Verified in the audit trail: 27 held, $233.50, none applied. **Strength.** |
| Can previous approvals be overwritten? | **Yes.** Re-import rewrites `consensus_forecast` and, for a duplicated `change_id`, the last row wins. | P4-03 |
| Does an approval survive a material change to its inputs? | **No, and correctly so:** `check_workbook_cycle` refuses a workbook whose run-id stamp is not the current cycle. **Strength** (this was a real-data bug fixed at Gate 5). |
| Can multiple decisions conflict? | **Yes** — duplicate `change_id` rows. | P4-03 |
| Can a stale workbook overwrite a newer cycle? | **No.** Refused on the run-id stamp and on unknown change ids. **Strength.** |
| Does changing the stated identity bypass restrictions? | It *is* the restriction. | P4-07 |
| Can repeated small changes evade thresholds? | Partly. One proposal per SKU-week is enforced, and floor changes count toward the $10,000 cycle cap. But a single item's promotion can auto-apply across up to 8 weeks at < $25 each with no aggregate view, and the > 25% guard is per week, not per item. In the recorded cycle this put $511 of change beyond any human view across 51 cells. | P4-23 |
| Are multiple adjustments on one product aggregated? | **No** (P4-08). |
| Thresholds applied consistently? | Yes within `PolicyGate`; the inconsistency is that the frozen-horizon rule has a materiality floor and the conflicting-signal rule does not. | P4-09 |

### Authorization taxonomy (required by the brief)

| Layer | What exists | What it is **not** |
|---|---|---|
| Implemented authorization | A non-empty `approver` string is **required** before a Tier 2 Approve/Edit is accepted | not an identity check |
| Workbook-level restriction | Two dropdown lists; colour-coded input headers | not protection — no locked cells, no sheet or workbook protection |
| User-entered identity | `Approver` column, or `--approver` on the command line | **must never be described as verified identity** |
| Documented organizational policy | Handbook § 1.3 RACI; § 6 tier table; pilot plan UAT-07 | not enforced by code |
| Actual authenticated identity | **none** | — |

---

## H. Workbook re-import and integrity

### Controls present

| Control | Implementation | Verdict |
|---|---|---|
| Workbook identity | `wb.properties.identifier = run_id` (`excel_export.py:314`), read back by `workbook_run_id` | present |
| Cycle identity | `check_workbook_cycle` compares the stamp to `MAX(run_id)` of `consensus_forecast`, then checks every `change_id` against `proposals` of that run | **strong** |
| Schema version | **absent** — no version field in the workbook or the sheets |
| Row identifiers | `change_id`, unique per cycle **by construction but not enforced on input** | P4-03 |
| Forecast versions | `last_change_audit_id` / `last_change_source` per cell | present |
| Input integrity | `_check_against_proposals` re-reads item, region, week, before and proposed from DuckDB | **strong** |
| Decision integrity | `VALID` set, `REASON_CODES` set, `_bad_edit` numeric guard, Tier 2 named-approver guard | present |
| Import timestamp | `new["imported_utc"]` on the `planner_decisions` row; `ts_utc` on each audit record | present |
| Actor information | `approver` string | weak (P4-07) |
| Business-rule revalidation | **Tier is re-read from the stored proposal** (`approvals.py:57`), so a planner cannot change their own tier. **Strength.** The policy gate itself is *not* re-run on the edited value — an Edit to an arbitrarily large number is accepted on a Tier 1 row without re-tiering. **NEW** |
| Duplicate detection | **absent** (P4-03) |
| Idempotency | Partial: `planner_decisions` dedups on `change_id`; `consensus` is rewritten to the same values; **the audit log accumulates a second set of `planner_decision` records**. Registered as Gate 5 risk 4. |
| Transactional behaviour | **absent** (P4-04) |
| Partial import handling | All-or-nothing by design: every validation precedes the first audit write. **Correct and a strength**, but only the first five problems are reported and there is no partial-accept path. |
| Error recovery | Error messages are planner-readable and mapped in the runbook. No recovery procedure for a failure *after* validation (P4-29). |

### The 18 scenarios

Executing these requires a DuckDB database and `pandas`/`openpyxl`, neither available in this worktree, so no
scenario was executed here. The table records the analysed behaviour and whether an existing test covers it.

| # | Scenario | Expected | Analysed actual | Verdict | Covered by test |
|---|---|---|---|---|---|
| 1 | Valid workbook | imported, consensus updated | as expected | PASS | `test_approvals_round_trip_and_audit`, `test_approvals_update_consensus_and_rollback_by_audit_id` |
| 2 | Duplicate import | no double effect | state idempotent; **audit log doubles** | PARTIAL | Gate 5 evidence (manual) |
| 3 | Stale workbook | refused | refused on run-id stamp | PASS | `test_pipeline.py:256,260` |
| 4 | Wrong cycle identifier | refused | refused | PASS | ✔ |
| 5 | Missing required column | clear error | `KeyError` on an internal name | PARTIAL | no |
| 6 | Modified product identifier | refused | refused by `_check_against_proposals` | PASS | `test_edited_proposal_cells_are_refused` |
| 7 | Duplicate decision (same `change_id` twice) | refused | **both logged; last wins** | **FAIL (P4-03)** | **no** |
| 8 | Invalid decision value | refused | refused | PASS | ✔ |
| 9 | Missing required explanation | refused | **accepted with `reason_code: null`** | **FAIL (P4-27)** | the test explicitly sets `reason_code` to `None` and asserts success |
| 10 | Invalid override (text) | refused | refused | PASS | `test_edit_value_must_be_a_non_negative_number` |
| 11 | Negative forecast | refused | refused | PASS | ✔ |
| 12 | Modified protected value | refused | refused | PASS | ✔ |
| 13 | Unexpected formula | handled | Excel-cached value read; a programmatic formula reads as blank and the row is dropped | NOT TESTED | no |
| 14 | Deleted proposal row | reported | **silently skipped** | **FAIL (P4-31)** | no |
| 15 | Partially invalid workbook | all-or-nothing, nothing logged | as expected; first 5 problems only | PASS | partial |
| 16 | Conflicting planner and manager decisions | refused | **both accepted** | **FAIL (P4-03)** | **no** |
| 17 | Re-import after publication | refused | **no publication state exists** | **FAIL (P4-06)** | no |
| 18 | Changed forecast after approval | approval invalidated or re-tiered | a new cycle rebuilds consensus from the fresh statistical forecast; the prior approval survives only in `planner_decisions` | PARTIAL / by design | `test_consensus_differs_from_statistical_only_by_tier0` |

**Side-effect check before execution:** `import_decisions` writes to the audit JSONL inside its final loop and
`cmd_approvals` writes three DuckDB tables plus a CSV. Nothing here is safe to run against a production database,
which is why the runbook's `MFA_ROOT` sandbox exists; this audit used neither.

---

## I. Forecast adjustments

### The calculation chain

```
stat  = res.forecasts["champion"][:, 0, :]          Track A champion              (cycle.py:171)
sig   = res.forecasts["champion_signal"][:, 0, :]   Track A champion × promo lift (cycle.py:172)
diff  = |sig - stat| > 1e-6                         one proposal per changed cell (cycle.py:402)
consensus = stat.copy()                                                           (cycle.py:433)
   Tier 0 → consensus[i,j] = c.new                                                (cycle.py:470)
   Tier 1/2 → appr_rows (not applied)
   held → skipped
Approve → after = proposed_fcst ; Edit → after = edited_value ; Reject → after = current_fcst
consensus_forecast.consensus_demand = round(after, 2)                             (consensus.py:84)
```

The promo lift itself (`views.promo_effect`) is learned from the last 52 weeks, shrunk toward 1.0 by
`shrink_cells: 200`, and clipped to `[0.85, 1.15]`. In the recorded cycle: `raw_ratio 0.844`, `factor 0.852`,
3,516 contributing item-weeks, not capped.

### Verification

| Question | Finding |
|---|---|
| Can promotion uplift be counted twice? | **No.** `sig` is computed once; the proposal is `stat → sig`; only one proposal per SKU-week is allowed (`cycle.py:409-412`); a root-cause `promo_missing_or_misforecast` proposal targeting the same cell is skipped. **Strength.** |
| Do manual overrides replace or compound? | **Replace.** `after = edited_value` absolute. Correct. |
| Can unapproved adjustments influence published numbers? | **Yes, in two places.** (a) The Forecast sheet's `promo_uplift` column is `sig - stat`, the **full** adjustment, regardless of tier, while `consensus_demand` contains only Tier 0 — so `statistical_forecast + promo_uplift ≠ consensus_demand` and a planner who adds the two columns gets a number the system never approved. **NEW, P4-19 sub-item.** (b) The budget gap and the one-pager's "next 8 weeks units and dollars" are computed from `sig`, not from `consensus` (P4-20). |
| Does a rejected proposal affect financial views? | The exposure $ and budget gap are computed before any decision, from `sig` and the P10/P90 of `champion_signal`, so yes — rejecting a change does not change the reported exposure until the next cycle. |
| Can an adjustment apply more than once? | **No** within a cycle (one proposal per cell). Across a re-import, `apply_decisions` writes an absolute value, so it is idempotent. **Strength.** |
| Does a revised proposal invalidate an earlier decision? | A new cycle issues new proposals and rebuilds consensus; the old decision stays in `planner_decisions` and is scored by `planner_decisions_fva`. Reasonable. |
| Does the approval record reconcile with the final forecast? | `last_change_audit_id` per cell gives a one-to-one link, and `test_consensus_differs_from_statistical_only_by_tier0` asserts the Tier 0 bound. **Strength.** No reconciliation report exists for the planner. |

### Independent recalculation

Four worked examples from `reports/MFA_Audit_Trail.jsonl`, run `cycle-20261220T095951Z`, recomputed from the stored
`before`, `after` and `change_usd`:

| change_id | before | after | ratio | `change_usd` | implied price | Tier | Reason | Check |
|---|---|---|---|---|---|---|---|---|
| S01788-7 | 69.13 | 58.90 | 0.8520 | $40.62 | $3.97 | 1 | within planner-approval limits | −14.8%, > $25 floor ⇒ Tier 1 ✔ |
| S03216-1 | 240.19 | 204.65 | 0.8520 | $34.84 | $0.98 | 2 | inside frozen horizon (2 weeks) | week 265, origin 264 ⇒ 1 week ahead ⇒ Tier 2 ✔ |
| S02311-3 | 5.27 | 4.49 | 0.8520 | $3.57 | $4.58 | 2 | conflicting signals | $3.57 ≪ floor, but conflict wins ⇒ Tier 2 ✔ (P4-09) |
| S00362-6 | 5.01 | 4.27 | 0.8523 | $8.70 | $11.76 | 2 | conflicting signals | ✔ |

Every ratio reproduces the published promo factor 0.852 to 4 dp, and every tier reproduces from `policy.py`. **The
arithmetic and the gate are correct.** The problems in this section are about which forecast version feeds which
view, not about the numbers themselves.

### Forecast version distinction

| Version | Where it lives | Labelled? |
|---|---|---|
| Model forecast (Track A champion) | `fcst_statistical`, Forecast sheet `statistical_forecast` | yes |
| Signal-adjusted (Track B) | `fcst`, Forecast sheet `promo_uplift`, `v_forecast.fcst` | partly — the Forecast sheet note and `CYCLE_FORECAST_BASIS` say so; `v_forecast` drops both `fcst_statistical` and `information_set` |
| Planner-adjusted | `consensus_forecast` with `last_change_source` | yes |
| Final approved | **does not exist** | — (P4-06) |

---

## J. Financial calculations

### Inventory of $ figures

| Figure | Formula | Price basis | Label today |
|---|---|---|---|
| `revenue_at_risk_usd` | `Σ_{h=1..4}(P90 − P10) × p` | retail shelf | "Revenue at risk ($, next 4 wks)" |
| `under_risk_usd` | `Σ(P90 − fcst) × p` | retail shelf | "Under-forecast risk ($): lost sales" |
| `over_risk_usd` | `Σ(fcst − P10) × p` | retail shelf | "Over-forecast risk ($): excess stock" |
| `change_usd` | `abs(new − old) × p` | retail shelf | "Change ($)" |
| `gap_usd` | `(plan − budget_proxy) × p` | retail shelf (mixed, see below) | "budget = PROXY" ✔ |
| `next8_usd` | `Σ consensus × p` | retail shelf | "$" |
| `safety_stock_usd`, `avg_inventory_usd` | units × `p × (1 − 0.35)` | **assumed unit cost** | "SIMULATED" ✔ |

### Findings

| Question | Finding |
|---|---|
| Price selection | `ref_price(arr, T)` = max observed state price over the 8 weeks to the origin (`feature_engineering/build.py:131-137`). Documented as A3. |
| Price availability at origin | **Origin-safe.** Only weeks ≤ T are read; the budget gap uses `arr.price[:, as_of]` for future weeks with an explicit comment and a dedicated test (`test_budget_gap_origin_safety.py`, commit `6186a8d`). **Strength.** |
| Future-price leakage | None found in the Phase 4 path. |
| Missing prices | `np.nan_to_num(price)` ⇒ **$0 exposure**, so a price-less item ranks last in the $-ranked queue and is invisible. The policy gate handles the same case correctly (never auto-applies). The *ranking* does not. **NEW** |
| Zero prices | Same path, same effect. |
| Aggregation | `rar`, `under`, `over` sum over h = 1..4 per series, then sum over series for the headline. Handbook § 2 correctly warns that "a sum of marginal intervals is not an interval for the total"; the headline does exactly that sum. The warning is in the handbook, not on the artifact. |
| Over-forecast exposure | `over_risk_usd`, not floored at 0, measured against `sig` rather than the selected plan. |
| Under-forecast exposure | `under_risk_usd`, same. |
| Gross vs net | Exposure is gross by construction (`rar = under + over`). **The budget gap is net** and only net: `gap_usd = Σ(plan − budget) × p` with offsetting signs cancelling, headline −$253,923 against `plan_usd` $5,480,129. No gross or absolute figure is reported at any level. |
| Budget comparisons | `budget_proxy` is computed, not invented, and labelled "budget = PROXY (assumption A9)" in the summary, the one-pager heading and the BI page. **Strength.** |
| Financial impact of approved changes | `change_usd` per row; `tier_usd` per tier; `auto_applied_usd` cumulative. Present. |
| Financial impact of pending proposals | `tier_usd[1]`, `tier_usd[2]` in `cycle_summary.json` and the funnel. Present. |
| Forecast revision valuation | `signal_usd = Σ(sig − stat) × p`, net and signed. |
| Currency and rounding | USD implicit, never stated. `MONEY_FMT = "$#,##0"` (0 dp) in the workbook while the audit log keeps 2 dp — a $0.49 rounding difference per row between the Audit sheet and the Approvals sheet. Immaterial. |

### Is retail price presented as something it is not?

| Misreading | Present? |
|---|---|
| Manufacturer revenue | **Yes, by omission.** `company_label` is "Demo CPG supplier (M5 data)" and the one-pager is "S&OP demand summary", yet every $ except the inventory block is the retailer's shelf price × units. Nothing says "retail sell-out value". A Finance reader would take `next8_usd` as the supplier's revenue, overstating it by the retail margin. **NEW, P4-21** |
| Gross profit | No. `assumed_gross_margin_pct` is used only in `inventory_simulation/simulate.py:77` and is documented as A41. |
| Actual financial losses | **Yes, in the labels** — "lost sales" and "excess stock" (P4-05). |
| Inventory carrying cost | No. Correctly cost-based and labelled SIMULATED. |
| Realized savings | No. No saving is claimed anywhere. **Strength.** |

**Is retail-value exposure clearly labelled as a proxy?** No. The *budget* is labelled a proxy and the *inventory* is
labelled SIMULATED, but the price basis of every other $ figure is undisclosed, and two different bases (shelf price
and assumed unit cost) appear in the same one-page summary without a note.

**Are budget figures actual, assumed or simulated?** Computed from real M5 history by the planner-proxy method frozen
at fiscal-year start (A9), labelled PROXY. One defect: `np.nan_to_num(budget[:, t])` (`analytics.py:200,210`) turns a
missing budget into **0**, so `gap_units = plan − 0 = plan` and `budget_units` prints as 0 — a Finance reader sees
"budget = $0" rather than "no budget". **NEW, P4-20 sub-item.**

### Cross-artifact consistency

| Pair | Consistent? |
|---|---|
| Forecast sheet ↔ IBP export | Yes, same frame. |
| Forecast sheet ↔ consensus table | Yes, `build_table` renames only. |
| Forecast sheet internal | **No** — `statistical_forecast + promo_uplift ≠ consensus_demand` (section I). |
| Exceptions sheet ↔ BI `risk` sheet | Yes, same frame. |
| One-pager §2 ↔ Forecast sheet | **No** — `next8_usd` uses `consensus`, `signal_usd` uses `sig − stat`; the budget gap uses `sig`. Three different plan versions in one document. |
| One-pager §4 ↔ BI `budget_gap` | Yes, both from `gap_df`, though BI pre-aggregates to cat × state × week × basis × cause. |
| Approval records ↔ final forecast | Yes, via `last_change_audit_id`. |
| Accuracy sheet ↔ BI `accuracy` sheet | Both stale and both mixing tracks (P4-01, P4-25). |

**Double counting:** none found in the arithmetic. The `rar = under + over` identity is not double counting but it
is presented as a third, larger risk number alongside its own two components, which reads as three risks.

**Improper netting:** yes, in the budget gap (net only) and in `signal_usd` (net only).

---

## K. S&OP and management reporting

`mfa/planning_outputs/sop_onepager.py` (132 lines) produces six sections: forecast performance (Track A, labelled),
next 8 weeks in units and $, top 8 risks table, budget gap by cause, inventory and service (SIMULATED), decisions and
monitoring.

### Does it answer the leader's questions?

| Question | Answered? |
|---|---|
| What changed since the previous cycle? | **No.** No prior-cycle comparison anywhere. |
| Largest planning risks? | Yes — top 8 by exposure, with cause and action. |
| Where is the forecast consistently biased? | Only in aggregate (`champion_bias`). **No bias by category, region or segment**, although `forecast_by_slice.csv` contains exactly that. |
| Which categories or regions need attention? | Only through `gap_by_cause_usd`; `gap_by_category_usd` is computed and **not printed**. |
| What decisions are pending? | Yes — Tier 1 and Tier 2 counts. No list, no owner, no value. |
| What needs management intervention? | Tier 2 count only. |
| What has already been approved? | **No.** `planner_decisions_fva` is computed and never printed (P4-36). |
| Demand plan vs budget? | Yes, §4, labelled PROXY. |
| Material assumptions? | Partly — one header line names backtest / SIMULATED / PROXY. Price basis undisclosed (P4-21). |
| What is uncertain? | Interval coverage and exposure $, both labelled "(P10-P90, 4 weeks)" in §2 — which is **more honest than the workbook** — then immediately called "revenue at risk". |
| Who owns the next action? | **No owner field anywhere.** |
| When is the decision required? | **No deadline anywhere.** |

### KPI definitions and separation

Accuracy %, WAPE, bias, coverage and FVA come from `forecast_overall.csv` / `forecast_summary.json` pass bars.
Section 1 is explicitly headed "dev backtest, Track A historical origin-safe" and names `planner_proxy I0` as
"an assumed planner-rule benchmark … not actual planner performance" — **this is exemplary labelling**. Section 1's
last bullet labels the Track B signals FVA with `SYNTHETIC_ADVANCE_LABEL`. Model performance (§1) and financial
scenario metrics (§5 inventory, SIMULATED) are in separate, labelled sections. **Strength.**

Three defects: the "Planner effort" line (P4-22); the `+0.00 WAPE pts` printed when
`forecast_fva_trackB_SYNTHETIC.csv` is simply missing (P4-13) — which is the state of the committed repository; and
"revenue at risk" (P4-05).

### Is it decision-oriented?

Mostly yes. The top-risk table carries cause and action per row, §4 bridges the gap by cause, §6 states what needs a
person. What is missing is ownership, deadline, and any statement of what changed — the three things a demand review
actually runs on.

### Unnecessary technical content

`psi_errors 0.003 / psi_units 0.004 (stable)`, `Agents: on`, interval coverage and the run id. A leader needs
"monitoring: stable" and a footnote.

### Recommended one-page structure (recommendation only, not implemented)

1. **Decisions needed this cycle** — count, $, owner, decide-by date, and the three largest by name.
2. **What changed since last cycle** — accuracy, bias, exposure, gap, each with a delta arrow.
3. **Plan vs budget proxy** — gap $, gross and net, bridged by cause, by category.
4. **Top 5 risks** — item, region, exposure $ (upward / downward), cause, action, owner.
5. **Accuracy and bias** — champion vs seasonal naive vs planner proxy I0, plus the two worst segments by bias.
6. **Did last cycle's decisions help?** — `planner_decisions_fva`, reject rate by cause.
7. **Footer** — data provenance, monitoring status, assumptions, run id.

---

## L. Power BI readiness

### What is actually delivered today

**An analytical dataset.** `runs/<run_id>/MFA_PowerBI_ReportDataset_<cycle>.xlsx`: 6 required flat sheets
(`accuracy`, `inventory`, `risk`, `budget_gap`, `model_health`, `forecast`) plus 4 scorecard sheets, written by
`bi_export.write_bi` (25 lines) with `pandas.ExcelWriter`.

**Not delivered:** no semantic model, no `.pbix`, no DAX measures in the repository, no dashboard, no screenshots.
The `powerbi/` directory referenced by CLAUDE.md § 9 and handbook § 12 **does not exist** at this revision. Handbook
item 31 already registers "Power BI stays a gap → Power BI build (Phase 4, owner)". This report does **not** describe
the Excel export as a completed dashboard.

### Dataset review

| Aspect | Finding |
|---|---|
| Data grain | **Inconsistent.** `risk` = item × state; `forecast` = **category** × state × week (aggregated in `cycle.py:674-679`, losing item grain); `accuracy` = dimension × value × model; `budget_gap` = cat × state × week × basis × cause; `inventory` = model × service level. |
| Primary keys | None declared; none enforced. |
| Date dimension | **None.** `week_idx` and `wm_yr_wk` are integers on the `forecast` and `budget_gap` sheets only. No date table, so no time intelligence, no month roll-up, no "vs last cycle". |
| Product dimension | **None.** `cat_id` is derived inline from `product.str.split("_").str[0]`; no item-attribute table. |
| Geography dimension | **None.** `state_id` is a string on each fact sheet. |
| Forecast version dimension | **None.** `information_set` is a long constant string repeated on every `forecast` row; `accuracy` has no track column at all. |
| Actual vs forecast relationship | **Not possible.** No actuals sheet. Accuracy arrives pre-aggregated; the `forecast` sheet is forward-looking only. A leader cannot see actual vs forecast over time in Power BI. **NEW, P4-10 sub-item.** |
| Approval information | **Absent.** No tier counts, no approval backlog, no decision history. The Risk page cannot show approval state. |
| Measure definitions | Five SUM measures in handbook § 12; ratios are precomputed columns with the instruction "Don't summarize or filter to one row". |
| Aggregation behaviour | **Broken without a filter** — measured, see below. |
| Duplicate records | By design: the `accuracy` sheet repeats every item-week once per dimension; `inventory` concatenates two views into one sheet distinguished only by a `view` column. |
| Refresh strategy | Manual: upload a new workbook and repoint the semantic model (runbook step 5). |
| Historical snapshots | **None.** Each cycle writes a new file; nothing accumulates. No trend is possible. |
| Drill-down | Not possible from category to item (grain loss) nor from accuracy to series. |
| Reconciliation with Excel and S&OP | `risk` and `inventory` come from the same frames as the workbook, so they reconcile. `accuracy` and `model_health` come from the same stale files as the workbook's Accuracy sheet, so they reconcile with each other and with nothing current. |

### Can WAPE and bias be recalculated at aggregate level? Measured answer: no.

`docs/phase4_preliminary_audit/results/p4_slice_aggregation.json` (VERIFIED BY EXECUTION, model `champion`):

| Measurement | Result |
|---|---|
| Dimensions stacked in one sheet | 7 (`abc`, `category`, `promo_week`, `segment`, `signal_week`, `state`, `xyz`) |
| `SUM(volume)` over the sheet | 157,704,666 vs a true 22,529,238 — **exactly 7.0×** |
| `SUM(rows)` over the sheet | 7,427,819 vs a true 1,061,117 — **exactly 7.0×** |
| `abs_error` numerator column present? | **No** |
| Unweighted average of slice WAPE | **0.3097** |
| True pooled WAPE | **0.2447** |
| Error | **+6.50 percentage points** |
| Volume-weighted over all slices | 0.2447 (correct, because each dimension partitions the same population) |

So: **percentage metrics would be incorrectly averaged by any default visual.** A correct pooled WAPE is reachable
only as `SUMX(accuracy, [wape] * [volume]) / SUM(accuracy[volume])` with a dimension filter — business logic in DAX,
which handbook § 12 explicitly forbids ("Python computes every ratio; DAX does simple sums only"). The spec's
mitigation ("Don't summarize", "filter to one row") covers the *ratio* columns but says nothing about summing
`rows` or `volume`, where the 7× error lives.

### Minimum viable Power BI structure (recommendation only, not built)

1. **Add two columns to the `accuracy` sheet:** `abs_error` (= WAPE numerator) and `track` (`A_I0` / `B_synthetic`).
   Pooled WAPE then becomes `SUM(abs_error)/SUM(volume)` — a genuine simple-sum measure.
2. **Add an `actuals` sheet** at item × state × week for the trailing 52 weeks so actual-vs-forecast is possible.
3. **Add three small dimension sheets** — `dim_date` (week_idx, wm_yr_wk, week_start, month, quarter, fiscal year),
   `dim_product` (item_id, cat_id, dept_id, abc, xyz, pattern, npi), `dim_region` — and accept three relationships.
   The "no relationships" rule costs more than it saves once a date dimension is needed.
4. **Add an `approvals` sheet** (change_id, item, region, week, tier, change_usd, decision, approver, reason_code,
   imported_utc) so the Risk page can show the approval backlog.
5. **Keep `forecast` at item grain** and let Power BI aggregate to category.
6. **Five pages**, exactly as handbook § 12, with the Accuracy page's KPI cards switched from `champion_signal` to
   the Track A champion, and a mandatory `dimension` slicer defaulted to one value.
7. **Cut the four scorecard sheets from the leadership report.** They carry HISTORICAL v1 frozen-test numbers
   (`TEST = "FROZEN TEST (HISTORICAL v1 methodology, pre-ADR-019)"`) into a current management surface; the label
   does not survive a screenshot.

---

## M. Operational controls

### Audit record completeness

| Field required by the brief | `proposal` | `rootcause_finding` | `planner_decision` | `rollback` |
|---|---|---|---|---|
| Run identifier | ✔ | ✔ | **✘** | ✔ |
| Planning cycle | via run_id | via run_id | **✘** | via run_id |
| Product | ✔ | via exception_id | ✔ | ✔ |
| Location | ✔ | via exception_id | ✔ | ✔ |
| Original forecast | ✔ (`before`) | — | ✔ (`before`) | ✔ (`restored`) |
| Proposed forecast | ✔ (`after`) | — | ✔ (`after`) | ✔ (`removed`) |
| Approved forecast | via `planner_decision.after` | — | ✔ | — |
| Actor | implicit (pipeline) | model id | ✔ (`approver`, unverified) | ✔ (`by`) |
| Decision | ✔ (`tier`, `auto_applied`, `held`) | ✔ (`status`) | ✔ | — |
| Reason | ✔ (`reasons`) | ✔ (`cause`, `rule_cause`) | **optional** (`reason_code`) | ✔ |
| Timestamp | ✔ | ✔ | ✔ | ✔ |
| Input version | **✘** | **✘** | **✘** | **✘** |
| Source evidence | ✔ (`source`) | ✔ (`citations`, `evidence`) | **✘** | ✔ (`target_audit_id`) |
| Approval status | ✔ | — | ✔ | — |
| Previous state | ✔ | — | ✔ | ✔ |
| New state | ✔ | — | ✔ | ✔ |

The chain itself is correct: `prev_hash` + `hash` over all other fields, `verify()` names the first broken record,
and the module docstring honestly states the two limitations it cannot detect (records cut from the end, a chain
regenerated from scratch). Consequence of the missing `run_id` on `planner_decision`: `cycle_views.audit_rows`
filters on `run_id`, so **planner decisions never appear in the workbook's Audit sheet**.

Observed state of `reports/MFA_Audit_Trail.jsonl`: 3,045 records (2,765 `proposal`, 280 `rootcause_finding`) across
15 cycle runs plus 200 evaluation records with `run_id: null`; 1.9 MB; chain not verified in this audit (verifying it
is read-only and safe, but requires no dependencies — it was not run because `mfa.cli` cannot import without pandas).

### Operational scenarios

| Scenario | Handled? |
|---|---|
| Duplicate execution | `allocate_run_dir` uses `exist_ok=False` and never reuses a run folder. **Strength.** Re-running `make cycle` overwrites `cycle_forecast`, `exceptions` and `consensus_forecast`, abandoning the previous cycle's plan without a record. |
| Interrupted runs | **Not handled at the cycle level.** Per-file atomic writes only; DuckDB writes and audit appends are not wrapped. The P4-02 crash point is a concrete example. |
| Missing files | Mixed: `load_json` returns `{}` and `signal_eval.json` is optional (good); `forecast_fva_trackB_SYNTHETIC.csv` silently becomes 0.00 (bad, P4-13); `forecast_overall.csv` raises a `KeyError` (bad message). |
| Failed imports | Validated before any write, loud, mapped in the runbook. **Strength.** No recovery path after validation. |
| Database unavailability | No handling, no message in the runbook. |
| Retry behaviour | SDK retries for LLM calls; nothing for the pipeline. |
| Recovery procedures | `MFA_ROOT` sandbox and `rollback` by audit id. **Strength.** No procedure for a half-written cycle. |
| Existing data preservation | `store.py`'s module docstring states operational state is never deleted by a data rebuild, and `transactional_refresh` enforces table ownership. **Strength** — but it is not used by the cycle or the import. |
| Logging | structlog JSON lines to `runs/logs/mfa.log`; planner console separate. **Strength.** |
| Reproducibility | `RunContext` writes a manifest with git state, config hash and, in release mode, refuses a dirty tree. **Strength.** The cycle's 10 loose `reports/` inputs carry no version check (P4-15). |
| Configuration management | All thresholds in `config/`, validated by pydantic, hashed into the manifest. **Strength**, except the two magic numbers in `analytics.py:84,88`. |
| Documentation | Runbook, user guide, business rules, ADRs — all strong. |
| Runbook quality | Among the best artifacts in the repository; gaps listed in P4-29. |

**Could an operator recover from ordinary failures without source changes?** For the documented failures, yes. For an
interrupted cycle, a locked database, or an import that failed between the audit write and the consensus write, no —
there is no documented procedure and no state-consistency check to detect it.

### Controls: implemented / documented assumption / future

| Implemented | Documented assumption | Future enhancement |
|---|---|---|
| Tiered gate, cycle cap, held changes | All thresholds "placeholders, tuned in pilot" | F13 release gate |
| Hash-chained audit log + `verify` | Chain head not externally anchored | External anchor / backup procedure |
| Rollback by audit id with four refusal conditions | — | — |
| Workbook run-id stamp and proposal reconciliation | — | Schema version on the workbook |
| Read-only SQL with column allowlist | — | — |
| Kill switch (`agents_enabled: false`) | — | — |
| Atomic file writes | NFR-4 claims "a failed step leaves no partial output" | Cycle- and import-level transactions |
| `MFA_ROOT` sandbox | — | — |
| Per-run manifests | — | Version check on `reports/` inputs |
| — | Separation of duties (RACI, handbook § 1.3) | Authenticated identity |
| — | Audit-log backup (runbook refers to one) | A backup procedure |

---

## N. Track A / Track B separation

`mfa/demand_forecasting/tracks.py` defines the split precisely and `CYCLE_FORECAST_BASIS` states it in full:
*"Track B demo cycle: Track A champion plus promotion adjustments from SYNTHETIC calendar and email records.
SYNTHETIC ADVANCE INFORMATION — generated from realized historical prices. Scenario analysis only."*

| Question | Finding |
|---|---|
| Does the planner workbook identify the active track? | **Partly.** The Forecast sheet note says "Promo adjustments come from SYNTHETIC calendar and email records (Track B demo, scenario only)" and the Summary labels row names SYNTHETIC sources. **The Exceptions sheet note says only "Data: REAL Walmart M5 sales"** — yet every number on it (`recent_wape`, `recent_bias`, `tracking_signal`, and all three exposure columns via `champion_signal` P10/P90) is Track B. **The Accuracy sheet carries no track column at all.** |
| Are synthetic promotion scenarios clearly labelled? | In the Promotions and Promo Inbox notes, the Forecast note, the IBP export column, the BI `forecast` sheet and the one-pager FVA bullet: **yes**. In Exceptions, Accuracy and the BI `accuracy`/`risk` sheets: **no**. |
| Do synthetic changes affect historical claims? | ADR-019 excludes Track B from pass bars, champion selection and headline FVA, and `test_track_a_and_track_b_outputs_are_separated` enforces it on freshly generated reports. **But that test has never been applied to the committed `reports/`, where 10 of 10 assertions fail** (P4-01). |
| Can scenario outputs be mistaken for business results? | **Yes.** The Power BI Accuracy page specifies KPI cards for `champion_signal`, and `scorecard_accuracy` labels `champion_signal` as "The assistant" with `SHOWN = True`. Both are Track B, both are HISTORICAL v1 frozen-test numbers, and both are headline positions. |
| Does the S&OP summary disclose enough? | **Yes, best in class.** §1 is headed "Track A historical origin-safe", names `planner_proxy I0` as an assumption, and attaches `SYNTHETIC_ADVANCE_LABEL` to the signals FVA. |
| Does the Power BI dataset identify information sets? | Only the `forecast` sheet (a constant string). `accuracy`, `risk` and the scorecards do not. |
| Can operational outputs accidentally combine incompatible definitions? | **Yes, and currently do.** The workbook's Accuracy sheet is `forecast_overall.csv`, which contains `naive`…`champion` (Track A) **and** `planner_proxy`, `lgbm_signal`, `champion_calendar`, `champion_signal_ml`, `champion_signal` (Track B) in one table under one note. |

**Should the demo include a dedicated Track A planning view?** Yes — and it is nearly free. `cycle.py` already
computes `stat` (Track A champion) alongside `sig`, writes both to `cycle_forecast` (`fcst_statistical`), and the
Forecast sheet already shows `statistical_forecast` separately. A Track A view needs only: the Accuracy sheet
filtered to `TRACK_A_MODELS` with a `track` column; the Exceptions note amended to name its forecast basis; and
`v_forecast` to stop dropping `fcst_statistical` and `information_set`. No methodology change, no re-registration.

---

## O. Phase 3 integration readiness

**`mfa/investigation/` does not exist at `67cd9e9`.** Everything in this section is **PENDING PHASE 3** and
provisional. No unfinished Phase 3 work is classified as a Phase 4 defect.

What is already registered (handbook ADR-028..035, eval plan v2.5 § 15): one bounded tool-using agent; typed
read-only tools with no SQL; two isolated contexts (FRN primary evaluation, M5 demonstration) that can never join;
a `dataset` field on every output; no $, revenue, margin, physical units or lost sales from FRN; statement tags
(OBSERVED FACT / DERIVED MEASURE / PLAUSIBLE EXPLANATION / UNCONFIRMED HYPOTHESIS / MISSING INFORMATION); causal
verbs blocked; numbers rendered from evidence records, never from model text; output states accepted / repaired /
rejected / abstained; and the explicit rule that **nothing in the investigation workflow changes or publishes a
forecast**.

### Proposed preliminary integration contract

A new DuckDB table `investigations`, written by Phase 3 and read by Phase 4. One row per investigation.

| Field | Type | Source | Phase 4 use |
|---|---|---|---|
| `investigation_id` | text PK | Phase 3 | joins the card to the exception and the audit chain |
| `dataset` | enum `m5` / `frn` | ADR-029 | **gates everything financial**: `frn` rows never reach a $ column, the Approvals sheet, consensus or the BI `risk` sheet |
| `item_id` / `product_id` | text | Phase 3 | key |
| `state_id` / `location_id` | text | Phase 3 | key |
| `investigated_at_utc` | timestamp | Phase 3 | aging |
| `forecast_origin_idx` | int | cycle | origin-safety check: evidence must not postdate it |
| `target_week_idx_from` / `_to` | int | cycle | which plan weeks the finding concerns |
| `exception_id` | text FK | cycle | links to the Exceptions sheet |
| `severity` | enum | deterministic code | ranking; for `m5` carries the exposure $, for `frn` a normalized rank only |
| `supporting_evidence` | JSON array of evidence ids + tags | Phase 3 | rendered as card lines |
| `contradicting_evidence` | JSON array | Phase 3 | **rendered with equal prominence** |
| `missing_information` | JSON array | Phase 3 | drives "insufficient evidence" display |
| `recommendation` | enum from a fixed catalogue | Phase 3 | maps to the existing `ACTIONS` table; **must not be free text** |
| `alternative_actions` | JSON array of catalogue entries + trade-off | Phase 3 | side-by-side comparison on the card |
| `evidence_refs` | JSON array of `{evidence_id, metric, period, dataset}` | Phase 3 | re-verification before display |
| `output_state` | enum `accepted` / `repaired` / `rejected` / `abstained` | § 15.7 | a non-accepted card falls back to the Arm B card marked `ai_rejected` |
| `human_decision` | enum `accept` / `reject` / `modify` / `defer` / null | **Phase 4** | written by the approvals import |
| `responsible_function` | enum `demand_planning` / `sales` / `supply` / `finance` / `data` | rule table | routing and the S&OP owner column |
| `approval_requirement` | enum `none` / `planner` / `manager` | `PolicyGate` | reuses the existing tiers |
| `status` | enum `open` / `in_review` / `decided` / `superseded` | **Phase 4** | carry-forward across cycles |

### Integration points, changes and risks

| Area | Existing point | Required change |
|---|---|---|
| Cycle order | `cycle.py` step 5 (`RootCauseAgent` over the top 20) | insert the Investigation Agent **beside**, not instead of, the rule classifier; keep `rule_based_cause` as the Arm B default per ADR-028 |
| Business rules | handbook § 6 cause→action table | add an `insufficient_evidence` outcome whose action is "gather X", and a `dataset`-gated rule that FRN cards never propose a forecast change |
| Data contracts | `mfa/data_contracts/schemas.py` | **new** pandera schema for `investigations`, with an allowed-values check on `dataset`, `output_state` and `recommendation` — and, while there, schemas for the four existing Phase 4 tables (P4-14) |
| Workbook | 9 sheets | **one new "Investigations" sheet** (one row per card, grouped by exception), not new columns on Approvals; a `dataset` column; evidence and contradicting-evidence as separate wrapped columns |
| Exception identity | `exception_id` is a per-cycle rank | **blocking prerequisite:** make it a stable key (`hash(item, state, first_flagged_week)`) so a card can be traced across cycles (P4-17) |
| Validation | citation gate | re-verify every `evidence_ref` against the registry at **display** time, not only at generation time |
| Regression tests | — | (a) an FRN card can never reach a $ column, the Approvals sheet or consensus; (b) a `rejected` card falls back to Arm B and is labelled; (c) an `abstained` card renders "insufficient evidence" and proposes nothing; (d) a card whose evidence postdates `forecast_origin_idx` is refused; (e) the golden-file test covers the new sheet; (f) causal verbs are absent from every rendered card |
| Fallback | agent-off path already exists (`agents_active`, kill switch) | extend it: no investigation ⇒ the Exceptions sheet is unchanged and the Investigations sheet says "not run (reason)" |
| Phase 3 schema dependency | `InvestigationSubmission` | the contract above is **provisional** and must be reconciled with the final schema before any Phase 4 code is written |

**Principal integration risk:** the Investigation Agent's primary evaluation context is FRN, which has no prices and
normalized sales, while Phase 4's entire ranking, approval and reporting apparatus is denominated in dollars. The
`dataset` gate must be a hard, tested boundary at every Phase 4 surface, not a label. The second risk is that
investigation cards become a third opinion alongside `rule_cause` and `agent_cause`, deepening the existing
decision paralysis (P4-24); ADR-028's demotion of the root-cause classifier to "secondary" should be carried into
the workbook by **removing** `agent_cause` from the Exceptions sheet when investigations are present.

---

## P. Business adoption assessment

### A. Demand planner

- **Objective:** review exceptions quickly, make defensible forecast decisions.
- **Supported today:** a $-ranked 50-row queue, a cause and an action per row, a 27-row approval form with
  dropdowns and dollar amounts, full reversibility.
- **Missing:** direction of change, % change, ABC/XYZ/NPI identity, volume, grouping by promotion, a decide-by date,
  a view of last cycle's decisions, and any way to act without a terminal.
- **Friction:** scrolling right past 14 columns to decide; six decisions for one promotion; nine of twenty reviewed
  items returning "two causes, you decide"; one typo refusing the whole import.
- **Risks:** duplicated rows silently overwriting a decision (P4-03); trusting "lost sales $" as money (P4-05).
- **Recommendation:** reorder the Approvals sheet (identity + decision inputs first, context after), freeze column A,
  add direction and % change, group by promotion, and ship a one-click import script.

### B. Demand planning manager

- **Objective:** material escalations, accountability, visibility into planning performance.
- **Supported today:** a Tier 2 count and tier dollars; a named-approver requirement; the audit chain; drift and
  tracking-signal status.
- **Missing:** a routing mechanism, an escalation inbox, approval aging, a materiality floor on conflicts, team-level
  performance, and any view of whether past decisions helped.
- **Friction:** 13 escalations worth $204 in total, the largest $37.01.
- **Risks:** the manager stops reading the queue; "named approver" is read as authenticated sign-off.
- **Recommendation:** add a materiality floor to the conflicting-signal rule; surface `planner_decisions_fva` and
  reject-rate-by-cause; add approval aging.

### C. Finance stakeholder

- **Objective:** financially interpretable demand movements and a budget comparison.
- **Supported today:** a computed budget proxy, a gap bridged by five causes, by category and state; everything
  labelled PROXY.
- **Missing:** the price basis (P4-21), gross as well as net gap (P4-20), margin on anything but inventory, and a
  statement that $ is retail sell-out value.
- **Friction:** "Revenue at risk" is not revenue; "budget = $0" where no budget exists.
- **Risks:** a defensibility failure in a demand review — this is the persona most likely to find the labelling
  defects first.
- **Recommendation:** rename the exposure metrics, state the price basis on every $ surface, report gross and net
  gap, and render a missing budget as "n/a" rather than 0.

### D. Sales stakeholder

- **Objective:** visibility into exceptional customer and promotional demand movements.
- **Supported today:** the Promotions sheet (calendar vs email, status, what the plan uses) and the Promo Inbox
  (field, value, the email's own words, check result). **This is the strongest part of the workbook for a
  non-planner.**
- **Missing:** a customer view — state is a region of one retailer, not a customer (handbook A1); no account
  roll-up; no promotion-level $ .
- **Friction:** none material.
- **Risks:** "customer region" read as a customer.
- **Recommendation:** none before submission; the limitation is documented.

### E. Operations stakeholder

- **Objective:** a clear approved demand signal and visibility into material changes.
- **Supported today:** the IBP-style export with `consensus_demand`, P10/P90 and `last_change_audit_id`; a
  `..._CURRENT.csv` re-exported after every decision.
- **Missing:** **the single most important thing — a published, authorized plan version** (P4-06). Operations cannot
  tell a draft from a release, and `statistical_forecast + promo_uplift ≠ consensus_demand` on the sheet they read.
- **Risks:** building supply to a draft that is still changing.
- **Recommendation:** implement F13 and stamp the export with a plan version, an approver and a timestamp.

### F. New user

- **Objective:** operate with minimal technical assistance.
- **Supported today:** `make setup` / `make data` / `make cycle`, a runbook with 18 mapped failures, a user guide, a
  `demo-synthetic` path needing no download or API key, and a `MFA_ROOT` sandbox.
- **Missing:** any non-terminal path; an in-workbook "what to do next"; a recovery procedure for an interrupted run.
- **Recommendation:** a `make planner-cycle` wrapper and a short "first 10 minutes" section at the top of the user
  guide.

### Highest-value opportunities for reducing manual effort

1. Group proposals by promotion so one commercial event is one decision (P4-08).
2. Add a materiality floor to the conflicting-signal escalation so the manager sees only material conflicts (P4-09).
3. Reorder the Approvals sheet and freeze column A so a decision takes one glance (P4-18).
4. Ship one script that runs the cycle and one that imports decisions (P4-12).
5. Carry unresolved exceptions forward and suppress repeats so the queue is a worklist, not a re-derivation (P4-17).

None of these is recommended because enterprise software has it; each removes a specific, evidenced manual step.

---

## Q. High-value improvement opportunities

| Capability | Business value | Existing support | Evidence needed | Complexity | Phase 3 dep. | Data supports it? | Demo value | Essential before submission? | **Class** |
|---|---|---|---|---|---|---|---|---|---|
| Planner exception inbox | High: a worklist instead of a fresh queue | Exceptions sheet only | stable `exception_id` | M | No | Yes | High | No | **HIGH VALUE** |
| Exception grouping | **Highest**: one event, one decision | None | none | M | No | Yes | **Highest** | **Yes** | **MUST FIX** (P4-08) |
| Decision-ready investigation cards | High | None | Phase 3 schema | L | **Yes** | FRN yes, M5 partly | High | No | **POST-SUBMISSION** |
| Forecast version comparison | Medium: stat vs signal vs consensus vs approved | Columns exist, no view | none | S | No | Yes | Medium | No | **HIGH VALUE** |
| Approval aging | Medium | None (`imported_utc` only) | none | S | No | Yes | Low | No | **OPTIONAL** |
| Decision deadlines | Medium: `week_start − lead time` is derivable | None | none | S | No | Yes | Medium | No | **HIGH VALUE** |
| Materiality-based escalation | High: fixes a $3.57 escalation | Tiers exist; conflicts have no floor | none | **XS** | No | Yes | High | **Yes** | **MUST FIX** (P4-09) |
| Cross-functional ownership | Medium | RACI in the handbook only | rule table | S | No | Yes | High (S&OP) | No | **HIGH VALUE** |
| Alternative decision comparison | Medium | None | Phase 3 catalogue | M | **Yes** | Yes | Medium | No | **POST-SUBMISSION** |
| Override performance tracking | High: closes the loop | `planner_decisions_fva` **computed, never shown** | none | **XS** | No | Yes | **High** | No | **HIGH VALUE** (P4-36) |
| Human vs model FVA | High | same function | realized weeks | S | No | Yes (0 realized today) | High | No | **HIGH VALUE** |
| Planner decision history | Medium | `planner_decisions` table, no view | none | S | No | Yes | Medium | No | **OPTIONAL** |
| Monitoring previous recommendations | Medium | reject rate by cause computed, not shown | none | XS | No | Yes | Medium | No | **HIGH VALUE** |
| Automatic unresolved-case identification | High | None | stable id | M | No | Yes | Medium | No | **HIGH VALUE** (P4-17) |
| Management-ready demand review summary | High | One-pager exists, 3 gaps | prior-cycle snapshot | S | No | Yes | High | **Yes** | **MUST FIX** (P4-05/13/22 labels) |

**MUST FIX before submission:** exception grouping; a materiality floor on conflict escalation; the exposure and
"planner effort" labels; and — above all — re-running the cycle on a clean commit so the numbers describe the code
(P4-01/P4-02).

---

## R. Demonstration readiness

### Strongest user-facing artifacts

1. **The planner workbook's Summary sheet** — the funnel reads as a story, in plain language, with dollars, and
   carries its own provenance labels. Best single screen in the project.
2. **The Promotions + Promo Inbox pair** — calendar vs email, field by field, with the email's own words and a
   Verified / HELD BACK result. This is the clearest demonstration of "AI proposes, code verifies" anywhere in the
   repository.
3. **`mfa verify-demo`** — four claims through the citation gate, three blocked, no model call, deterministic, free.

### Recommended five-minute flow

| Time | Screen | Point made | Source |
|---|---|---|---|
| 0:00-0:40 | Summary sheet funnel | "Every month a planner rebuilds thousands of numbers. This cycle produced 38,688 and asked a person about 27." Say the cap and the labels out loud. | workbook |
| 0:40-1:30 | Promo Inbox, one email | "The AI reads the account-team email; every field must quote the email's own words or it is held back." Show one HELD BACK row. | workbook |
| 1:30-2:10 | Promotions, one conflict row | "The retailer calendar said one thing, the email another. Nothing changes on its own — it goes to the manager." | workbook |
| 2:10-3:00 | Exceptions, top row | "Risks ranked by dollar exposure, with the rules' cause and the AI's cause side by side. Where they disagree, nothing is proposed and the planner decides." | workbook |
| 3:00-3:40 | `mfa verify-demo` in a terminal | "Here is the check that makes this trustworthy: a number 20% off, a fabricated citation and an uncited number are all blocked. Only the honest claim survives." | `reports/verify_demo.json` |
| 3:40-4:20 | Approvals → `make approvals` → Audit | "The planner approves; the value goes into the plan of record with an audit id; any change can be undone." | workbook + console |
| 4:20-5:00 | One-page S&OP summary | "And this is what the demand review sees — in units and dollars, with every assumption labelled." | one-pager PDF |

**Best starting point for an investigation:** the top Exceptions row where `cause_source` reads
"rule + agent agree (citations verified)" — the agreement case is the only one with a clean narrative. Pick it by
rule with `mfa fixtures`, never by eye.

**How verification is demonstrated:** `verify-demo` (deterministic, free) plus one HELD BACK row in the Promo Inbox.

**Keep in the background:** DuckDB, pandera, LightGBM, conformal calibration, PSI, run manifests, the worktree, and
the Power BI dataset's internals.

### Claims that must NOT be used

| Claim | Why |
|---|---|
| Any number from `cycle_summary.json` as current | Stale by 18 commits; the exposure $ is contaminated per P2-01 (P4-01). |
| "0.07% of planner work" or any time saving | Not a time measure; the numerator is structurally capped (P4-22). |
| "Revenue at risk" / "lost sales $" / "excess stock $" | The project's own metric definition forbids this reading (P4-05). |
| "Nothing is published without the planner" | No publication state exists (P4-06). |
| "The manager approves large changes" | The largest escalation on record is $37.01 (P4-09). |
| "A Power BI dashboard" | A flat Excel dataset; the report has not been built (section L). |
| "The AI proposes forecast changes" | All 105 proposals came from promo records; root cause proposed none (P4-24). |
| "Approved by the planning manager" as verified sign-off | A typed, unauthenticated string (P4-07). |
| `champion_signal` accuracy as the headline | Track B, HISTORICAL v1 (section N). |

### Visual changes that would materially improve clarity

1. Move Decision/Edit/Reason/Approver to columns E-H and freeze A:D.
2. Add a direction column (▲/▼) and `change_pct` to Approvals.
3. Add `abc`, `xyz`, `pattern` and `npi` to Exceptions and restore `recent_volume`.
4. Rename the three exposure headers.
5. Add one "Decisions needed" block at the top of the Summary sheet, above the funnel.

---

## S. Complete defect register

Format: **ID · Title · Severity · Evidence class · File:line · Current → Expected · Impact · Fix · Test · Phase 3 dep. · Complexity.** `NEW` marks a finding not on any existing register.

---

**P4-01 · Committed Phase 4 evidence is stale and track-contaminated · CRITICAL · VERIFIED BY EXECUTION · `reports/forecast_*.csv`, `reports/forecast_summary.json`, `reports/cycle_summary.json`**
*Current:* 10 of 10 assertions of `test_track_a_and_track_b_outputs_are_separated` fail against the committed reports
(`docs/phase4_preliminary_audit/results/p4_committed_reports_track_check.json`): `forecast_overall.csv` contains
`planner_proxy`, `lgbm_signal`, `champion_calendar`, `champion_signal_ml`, `champion_signal`; `by_slice` still has the
`signal_week` dimension; `pass_bars` has `planner_proxy_wape` and no `track`; the three `trackB_SYNTHETIC` files do
not exist. `cycle_summary.json` names run `cycle-20261220T095951Z` in a run-id format `allocate_run_dir` no longer
produces, and was last written at `d2bd281` (39th of 57 commits), since when 9 commits changed
`planning_outputs/`, `governance_controls/` or `config/` — including ADR-019 (`23f1d4f`) and the budget-gap
origin-safety fix (`6186a8d`). Phase 2 P2-01 additionally labels this run's P10/P90 and exposure $ as calibrated with
frozen-test actuals.
*Expected:* every Phase 4 number quoted in README and the handbook traces to a run on the current revision.
*Impact:* every Phase 4 figure currently published describes code that no longer exists; the $ exposure among them is
known-contaminated. *Fix:* `make backtest` then `make cycle` on a clean commit; restate README § Results and handbook
§ 14 from the new summary. *Test:* apply the track-separation assertions to committed `reports/` in CI, not only to a
generated demo run. *Phase 3:* no. *Complexity:* S (plus compute). *Registered:* partly (Phase 4 "re-run the cycle", R7).

**P4-02 · `make cycle` cannot complete from the committed state, and fails non-atomically · CRITICAL · VERIFIED BY EXECUTION (missing model) + CODE INSPECTION (failure site) · `mfa/planning_outputs/cycle.py:709,741,742` · NEW**
*Current:* the cycle indexes `over.at["planner_proxy_i0", …]` and `trade.at["planner_proxy_i0", …]`; `planner_proxy_i0`
appears in **no** file under `reports/`. The resulting `KeyError` lands after `cycle_forecast`, `exceptions`, 105
`proposal` audit records, the planner workbook, the IBP export and the BI workbook are written, and before
`proposals`, `consensus_forecast` and `cycle_summary.json`.
*Expected:* a missing required input fails before any output is written, with a message naming the missing model and
the command to regenerate it.
*Impact:* the Phase 4 workflow is not runnable end to end today. In that failure window a planner workbook exists whose
Approvals rows have no `proposals` row, so `check_workbook_cycle` refuses every decision on it; `exceptions` and
`cycle_forecast` hold the new run while `consensus_forecast` holds the old one.
*Fix:* validate the required models in `reports/forecast_overall.csv` and `forecast_inventory_tradeoff.csv` at the top
of `_run_cycle`; wrap the DuckDB writes in one transaction. *Test:* failure-injection test asserting no table and no
audit record is written when a required input is absent (NFR-4's "failure-injection suite to extend in Phase 4").
*Phase 3:* no. *Complexity:* S for the guard, M for the transaction.

**P4-03 · Duplicate `change_id` rows on the Approvals sheet are neither detected nor rejected · CRITICAL · VERIFIED BY CODE INSPECTION · `mfa/planning_outputs/approvals.py:61-151` · NEW**
*Current:* no `duplicated()` check exists anywhere in `mfa/planning_outputs/` or `mfa/governance_controls/`. Two rows
carrying the same `change_id` both pass `_check_against_proposals` (each matches the same stored proposal), both get an
`audit.append("planner_decision", …)` record, and `out.loc[out["change_id"] == r.change_id, "audit_id"]` overwrites the
first row's audit id with the second's. `apply_decisions` then iterates both and the last write wins in
`consensus_forecast`.
*Expected:* a repeated `change_id` is refused before any audit write, naming the duplicated ids.
*Impact:* an Approve and a Reject on the same forecast cell can both be "recorded", with no error; the surviving
consensus value depends on row order; the audit chain contains two contradictory decisions for one cell and the
rollback path can only reverse one of them. Copying a decision down a column — the most natural spreadsheet action —
is the likely trigger.
*Reproduction:* duplicate any Approvals row, set the copies to `Approve` and `Reject`, run `make approvals`.
*Fix:* `if df["change_id"].duplicated().any(): raise ValueError(...)` immediately after `read_approvals`.
*Test:* unit test in `tests/unit/test_approvals_import.py` asserting the refusal and that the audit log is unchanged.
*Phase 3:* no. *Complexity:* XS.

**P4-04 · The approvals import is not transactional · HIGH · VERIFIED BY CODE INSPECTION · `mfa/cli.py:116-148`, `mfa/store.py:112-116` · NEW**
*Current:* `import_decisions` appends every `planner_decision` record to the JSONL, then `write_table(planner_decisions)`,
then `apply_decisions` (which can raise `ValueError` for a missing consensus cell), then `export_current` — each on
autocommit `CREATE OR REPLACE TABLE`. `store.transactional_refresh` exists and is used by `make data`, but not here.
*Expected:* audit, `planner_decisions`, `consensus_forecast` and the export succeed or fail together.
*Impact:* a failure after the audit writes leaves decisions permanently logged as made and the plan unchanged, with no
compensating record and no way to detect the divergence.
*Fix:* one `BEGIN … COMMIT` around the three table writes; append the audit records last, after the commit.
*Test:* failure-injection test (`fail_after` already exists in `transactional_refresh` for exactly this purpose).
*Phase 3:* no. *Complexity:* M.

**P4-05 · Exposure columns are labelled as money at stake, contradicting the project's own metric definition · HIGH · VERIFIED BY CODE INSPECTION · `mfa/planning_outputs/excel_export.py:104-106`, `sop_onepager.py:46-47,60`, `cycle_views.py:558-565`, `cycle.py:199-203`, handbook § 2 line 288 and § 12**
*Current:* the live labels are "Revenue at risk ($, next 4 wks)", "Under-forecast risk ($): lost sales",
"Over-forecast risk ($): excess stock"; the one-pager says "revenue at risk (P10-P90, 4 weeks)" and the BI Risk page
measure is `At Risk USD`. Handbook § 2 says of the same column: *"Dollar width of the 80% interval… **Not** revenue at
risk, lost revenue or excess inventory."*
*Expected:* "Forecast uncertainty exposure ($)", "Upward demand exposure" and "Downward demand exposure" per F15.
*Impact:* a planner and a Finance partner read an interval width as money at risk; the headline also presents
`under + over` as a third, larger risk alongside its own two components.
*Fix:* rename the three columns, the three DISPLAY entries, the funnel text, the one-pager strings, the BI measures and
the user-guide table. The correct wording already exists in handbook § 2.
*Test:* assert the absence of "revenue at risk", "lost sales" and "excess stock" from every generated artifact.
*Phase 3:* no. *Complexity:* S. *Registered:* yes (F15, R12, item 21).

**P4-06 · No approved-and-published plan state · HIGH · VERIFIED BY CODE INSPECTION · `mfa/planning_outputs/consensus.py:21-151`, `mfa/governance_controls/audit.py` · handbook § 6 "Forecast approval states"**
*Current:* `consensus_forecast` has `last_change_source ∈ {statistical, tier0_auto, planner_approve, planner_edit, rollback}`
— no status, no version id, no plan hash, no approver, no release timestamp. `export_current` writes
`..._CURRENT.csv` with no authorization check. The audit vocabulary has no `release` or `reopen` event. Tier 0
auto-applies land directly in the exported plan and the BI `forecast` sheet.
*Expected:* S3 draft / S4 published, with a `release` event naming an authorized person and hashing the released plan.
*Impact:* US-04 ("nothing published without me") is untrue as built; Operations cannot distinguish a draft from a
release. *Fix:* F13. *Test:* integration test asserting no published change without an authorization record (already
specified in the RTM). *Phase 3:* no. *Complexity:* M. *Registered:* yes (F13, US-04, R11, item 26; handbook states
"the demo must say so until Phase 4").

**P4-07 · Approver identity is unauthenticated free text with no separation of duties · HIGH · VERIFIED BY CODE INSPECTION · `mfa/planning_outputs/approvals.py:17,110-119` · NEW (as a finding; the RACI is documented)**
*Current:* `FALLBACK_APPROVER = "planner"` is written for every Tier 0/1 decision with no name. Tier 2 requires a
non-empty string, supplied either in the workbook's Approver column or by `--approver`. Nothing links the string to
the operator, and nothing prevents the planner from typing the manager's name or passing it on the command line.
*Expected:* either an authenticated identity, or explicit documentation everywhere that the approver field is an
attestation, not an identity.
*Impact:* Tier 2 "manager sign-off" cannot be relied on in any audit or control review.
*Fix:* short term — rename the column "Approver (self-declared)", record the OS user alongside it, and state the
limitation in the handbook, the user guide and the demo script; long term — an authenticated identity is out of scope
for an analyst-sized footprint and should be a stated limitation.
*Test:* assert the audit record carries both the declared approver and the OS user. *Phase 3:* no. *Complexity:* S.

*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*

**P4-09 · Tier 2 escalations are economically trivial and dominated by conflicts with no materiality floor · HIGH · VERIFIED BY EXECUTION · `mfa/governance_controls/policy.py:75-90`, `config/policy.yaml:3-17` · NEW**
*Current:* in run `cycle-20261220T095951Z`, all 13 Tier 2 items total **$203.98** (min $3.57, max $37.01); 10 of 13
fired on "conflicting signals", which has no materiality floor, unlike the frozen-horizon rule which has
`frozen_hold_below_usd: 25`. The $500 and $5,000 thresholds have never been reached: the largest proposal on record is
$40.62.
*Expected:* escalation is reserved for material changes; immaterial conflicts are logged and routed to the planner.
*Impact:* a planning manager asked to adjudicate a $3.57 change stops opening the workbook, which defeats the
escalation control entirely.
*Fix:* add `conflict_escalate_above_usd` to `policy.yaml`; below it, route a conflict to Tier 1 (or hold it like a
frozen-week immaterial change) and record the reason. *Test:* unit tests at the new boundary; red-team test that a
material conflict still escalates. *Phase 3:* no. *Complexity:* XS.

**P4-10 · The BI accuracy dataset cannot be aggregated correctly in Power BI · HIGH · VERIFIED BY EXECUTION · `mfa/planning_outputs/cycle.py:650,687`, `reports/forecast_by_slice.csv`, handbook § 12**
*Current:* `docs/phase4_preliminary_audit/results/p4_slice_aggregation.json` — the sheet stacks 7 dimensions, so
`SUM(volume)` = 157,704,666 against a true 22,529,238 (**7.0×**) and `SUM(rows)` = 7,427,819 against 1,061,117 (7.0×);
there is no `abs_error` numerator; an unweighted average of slice WAPE gives **0.3097** against a true **0.2447**
(**+6.50 points**). The sheet also carries no `track` column and mixes Track A and Track B models.
*Expected:* a dataset whose documented simple-sum measures are correct without per-visual discipline.
*Impact:* any leadership visual built without a dimension filter reports an accuracy that reconciles with nothing.
*Fix:* add `abs_error` and `track` columns; publish `Pooled WAPE = SUM(abs_error)/SUM(volume)`; default the
`dimension` slicer to one value. *Test:* assert `abs(wape*volume - abs_error) < tol` per row, and assert the columns
exist. *Phase 3:* no. *Complexity:* S.

**P4-11 · The planner workbook has no cell, sheet or workbook protection · HIGH · VERIFIED BY CODE INSPECTION · `mfa/planning_outputs/excel_export.py` (whole file) · NEW**
*Current:* no `Protection`, `ws.protection`, `locked` or `auto_filter` appears anywhere in `mfa/` (verified by
grep; `p4_workbook_geometry.json` source checks `no_sheet_protection`, `no_autofilter`, `no_conditional_formatting`
all true). Input/output separation is a green fill on four header cells.
*Expected:* read-only columns locked, the four input columns unlocked, sheet protection on with sorting and filtering
permitted.
*Impact:* an accidental edit to any read-only column causes the entire import to be refused, with only the first five
problems reported and no partial accept — and the one error protection would not catch (a duplicated row, P4-03) is
the one the import also misses.
*Fix:* set `cell.protection = Protection(locked=True/False)` per column and `ws.protection.sheet = True` with
`autoFilter=False, sort=False` allowances; add `ws.auto_filter.ref` to Exceptions, Approvals, Promotions and Promo
Inbox. *Test:* extend the golden-file test to assert protection state and the autofilter range. *Phase 3:* no.
*Complexity:* S.

**P4-12 · Submitting and undoing a decision requires a terminal · HIGH · DOCUMENTED + CODE INSPECTION · handbook § 10-11, `mfa/cli.py:422-434` · NEW (as a severity call)**
*Current:* the user guide instructs the planner to run `make approvals WORKBOOK=… APPROVER="…"` and
`uv run python -m mfa.cli rollback <audit_id> --reason "…" --by <name>`.
*Expected:* a nontechnical planner completes the cycle without a command line.
*Impact:* the primary persona cannot operate the primary workflow unassisted; UAT and the pilot will fail on this
before anything else.
*Fix:* not a UI (CLAUDE.md § 1b forbids one) — two double-clickable scripts (`import_decisions.command` /
`.bat`) that prompt for the workbook path and the approver, plus an "After you decide" block inside the Approvals
sheet note. *Test:* UAT-0x case. *Phase 3:* no. *Complexity:* S.

**P4-13 · A missing input renders as a measured zero in the S&OP summary · MEDIUM · VERIFIED BY EXECUTION · `mfa/planning_outputs/cycle.py:653-657`, `sop_onepager.py:42-43` · NEW**
*Current:* `fva_sig = … if step_all.any() else 0.0` when `forecast_fva_trackB_SYNTHETIC.csv` is absent — and it **is**
absent from the committed `reports/`. The one-pager then prints "Promo signals scenario (…) FVA: +0.00 WAPE pts".
*Expected:* "n/a (not computed in this run)".
*Impact:* a leader reads a fabricated zero as a measured result, against integrity rule "never invent results".
*Fix:* render `None` as "n/a" and record the missing input in the run manifest. *Test:* unit test on
`build_markdown` with the key absent. *Phase 3:* no. *Complexity:* XS.

**P4-14 · No data contract for any Phase 4 operational table · MEDIUM · VERIFIED BY CODE INSPECTION · `mfa/data_contracts/schemas.py` · NEW**
*Current:* four pandera schemas exist (`SALES_WEEKLY`, `AVAILABILITY_RUNS`, `FORECASTS`, `PROMO_EVENTS`). There is
none for `proposals`, `planner_decisions`, `consensus_forecast`, `exceptions` or `cycle_forecast`.
*Expected:* CLAUDE.md § 13 — "pandera schemas validate data at every layer boundary".
*Impact:* the only unvalidated layer boundary is the one carrying approved business decisions; a malformed decision
row reaches DuckDB and the IBP export unchecked.
*Fix:* five schemas with key uniqueness and allowed-value checks (`decision ∈ VALID`, `tier ∈ {0,1,2}`,
`reason_code ∈ REASON_CODES`, `consensus_demand >= 0`). *Test:* contract tests. *Phase 3:* the same change should add
the `investigations` schema. *Complexity:* S.

**P4-15 · The cycle consumes ten loose artifacts with no version or compatibility check · MEDIUM · VERIFIED BY CODE INSPECTION · `mfa/planning_outputs/cycle.py:90,103,104,521,522,649,650,653,665,680` · NEW**
*Current:* the cycle reads `champion_choice.json` and nine files from `reports/` with no run-id, data-version or
schema check; `store.py`'s `artifact_registry` and stale-marking apply only to DuckDB tables.
*Expected:* the cycle verifies that its backtest inputs were produced from the same code and data version, or refuses.
*Impact:* a cycle silently mixes a current forecast with a stale backtest — or crashes obscurely, as in P4-02.
*Fix:* write a `backtest_manifest.json` with run id, git commit and data version; assert compatibility at cycle start.
*Test:* unit test that a mismatched manifest refuses. *Phase 3:* no. *Complexity:* M.

**P4-16 · Exceptions carry no segment identity · MEDIUM · VERIFIED BY CODE INSPECTION · `mfa/planning_outputs/analytics.py:42-55`, `cycle.py:527` · NEW**
*Current:* the exceptions frame carries `cat_id` and performance statistics only. No `abc`, `xyz`, demand pattern or
`npi` flag, no week or horizon, and `recent_volume` is explicitly dropped before writing the sheet.
*Expected:* the segments the project computes and reports on are visible where decisions are made.
*Impact:* a planner cannot distinguish an A item from a C item, an intermittent series from a smooth one, or a new
product from an established one — the first three questions any planner asks about an exception.
*Fix:* join the segment table into `recent_performance`; add four columns to `EXCEPTION_FRONT`; keep
`recent_volume`. *Test:* extend the golden-file test. *Phase 3:* prerequisite for investigation cards.
*Complexity:* S.

**P4-17 · The exception queue has no identity or continuity across cycles · MEDIUM · VERIFIED BY CODE INSPECTION · `mfa/planning_outputs/analytics.py:92-94` · NEW**
*Current:* `exception_id` is assigned as `EX{rank:04d}` after sorting, so the same id names a different item each
cycle. Nothing carries an unresolved case forward, nothing suppresses a repeat, and the count of items flagged before
`head(50)` is computed and discarded.
*Expected:* a stable key per item-region issue; carry-forward with an age; the pre-cut count recorded.
*Impact:* the queue is re-derived each cycle instead of worked; a planner cannot tell a new problem from one raised
three cycles running; `R{exception_id}-{j}` change ids are ambiguous across cycles (mitigated only by the run-id
stamp).
*Fix:* `exception_key = hash(item_id, state_id, rule, first_flagged_week)`; keep `exception_id` as a display rank;
persist an `exception_log` table with first-seen, last-seen and resolution; record `flagged_before_cut` in the funnel.
*Test:* unit test that the key is stable across two cycles. *Phase 3:* **prerequisite** for the integration contract.
*Complexity:* M.

**P4-18 · Decision inputs are unreachable without losing sight of the item · MEDIUM · VERIFIED BY EXECUTION (static geometry) · `mfa/planning_outputs/excel_export.py:36-57,232` · NEW**
*Current:* `p4_workbook_geometry.json` — `decision` is column **O** (15 of 20), with 14 read-only columns to its left;
`freeze_panes = A3` freezes rows 1-2 and **no column**. There is no direction indicator and no `change_pct`; `change_usd`
is an absolute value.
*Expected:* identity and decision visible together; direction unambiguous.
*Impact:* the planner decides while the item id, region and week are off screen. In the recorded cycle every proposal
was a decrease, which masks the missing direction column; a cycle mixing directions would be dangerous.
*Fix:* reorder to `change_id, item_id, state_id, week_start, direction, current_fcst, proposed_fcst, change_pct,
change_usd, tier, decision, edited_value, reason_code, approver, …`; `freeze_panes = "E3"`. *Test:* golden-file test on
the new order and the freeze cell. *Phase 3:* no. *Complexity:* S.

**P4-19 · Exposure is not floored at zero and uses the wrong reference plan · MEDIUM · VERIFIED BY CODE INSPECTION · `mfa/planning_outputs/analytics.py:74-78`, `demand_forecasting/conformal.py:63-73`**
*Current:* `under = Σ(p90 − fcst) × p` and `over = Σ(fcst − p10) × p` with no `max(0, ·)`, and the reference is `sig`
(the signal-adjusted forecast), not the published consensus. The conformal offset `q` is a quantile of
`max(lo − y, y − hi)` and can be negative, in which case `new_lo = max(lo − q, 0)` moves *up* and may exceed `fcst`,
making "lost-sales risk $" negative. Separately, the Forecast sheet's `promo_uplift` is the full `sig − stat`
regardless of tier, so `statistical_forecast + promo_uplift ≠ consensus_demand`.
*Expected:* `max(0, P90 − S)` and `max(0, S − P10)` against the selected plan `S = consensus`, per CLAUDE.md § Layer 5.
*Impact:* a negative "risk" dollar figure is possible in the planner's and the leader's artifacts; adding two Forecast
columns yields a number the system never approved. *Fix:* floor both at 0, pass `consensus` as the reference, and
either rename `promo_uplift` to "promo adjustment (proposed, not all applied)" or split it into applied/unapplied.
*Test:* unit test with crossed quantiles asserting non-negative exposure. *Phase 3:* no. *Complexity:* S.
*Registered:* partly (F15 covers the floor and the reference plan).

**P4-20 · The budget gap uses the wrong plan version, nets opposing movements and renders a missing budget as zero · MEDIUM · VERIFIED BY CODE INSPECTION + EXECUTION · `mfa/planning_outputs/analytics.py:187,200,210,219-227` · NEW**
*Current:* future weeks use `fcst[:, …]` = `sig`, not `consensus`; `gap_usd` is reported only net (recorded headline
−$253,923 against `plan_usd` $5,480,129, with `gap_by_cause_usd` netting within each cause); `np.nan_to_num(budget[:, t])`
turns a missing budget into 0, so `gap_units = plan` and `budget_units` prints as 0; `gap_by_category_usd` is computed
and never printed.
*Expected:* the gap reconciles with the published consensus; gross and net both reported; a missing budget renders as
n/a and is excluded from the total.
*Impact:* the Budget Gap page does not reconcile with the Forecast sheet; offsetting category movements are invisible;
Finance reads "budget = $0" instead of "no budget".
*Fix:* pass `consensus`; add `gap_usd_abs` alongside `gap_usd`; mask rather than zero-fill a missing budget and report
the excluded count; print `gap_by_category_usd` in the one-pager. *Test:* unit test on a NaN-budget week.
*Phase 3:* no. *Complexity:* S.

**P4-21 · Dollar figures mix two valuation bases with neither disclosed · MEDIUM · VERIFIED BY CODE INSPECTION · `config/context.yaml:46`, `mfa/inventory_simulation/simulate.py:77`, `mfa/planning_outputs/*` · NEW**
*Current:* exposure, `change_usd`, `gap_usd` and `next8_usd` use the retailer's shelf price (A3) with no margin and no
label; `safety_stock_usd` and `avg_inventory_usd` use an assumed unit cost of `price × (1 − 0.35)` (A41) and are
labelled SIMULATED. Both appear in the same one-page summary (§2-4 retail, §5 cost). `company_label` is
"Demo CPG supplier (M5 data)".
*Expected:* each $ figure states its basis; a CPG-supplier framing does not present retail sell-out value as revenue.
*Impact:* a Finance stakeholder reads `next8_usd` as supplier revenue, overstated by the retail margin, and compares
it directly with cost-based inventory dollars. This is the persona most likely to find the defect first.
*Fix:* add "(retail sell-out value at the retailer's shelf price)" to the one-pager header, the Forecast sheet note
and the BI pages; add an assumption-register row making the basis explicit. *Test:* assert the phrase appears in every
$-bearing artifact. *Phase 3:* no. *Complexity:* XS.

**P4-22 · "Planner effort" labelling survives the project's own rename, over a structurally capped numerator · MEDIUM · VERIFIED BY CODE INSPECTION + EXECUTION · `mfa/planning_outputs/sop_onepager.py:89`, `cycle.py:745,817`, `README.md:141`**
*Current:* the one-pager prints "Planner effort: 0.1% of SKU-weeks need review"; the JSON keys are `review_share` and
`planner_effort_share`; README heads the bullet "Planner effort". CLAUDE.md § 5 renamed the metric to
"forecast-cell approval rate … Not a time measure". The numerator (27) cannot exceed what the top-50 exception cut,
the top-20 agent cut, the one-proposal-per-cell rule and the two-cause-path rule allow; the denominator is all 38,688
cells. *Expected:* "Forecast-cell approval rate", with the Tier 1/Tier 2 counts and an explicit note that it is a
routing measure. *Impact:* 0.07% reads as 99.93% of work removed. *Fix:* rename the key, the label and the README
bullet; add the Tier counts and the caveat. *Test:* assert "planner effort" is absent from every artifact.
*Phase 3:* no. *Complexity:* XS. *Registered:* yes (item 24).

**P4-23 · Auto-apply is governed in practice only by the $25 floor, and cap consumption is order-arbitrary · MEDIUM · VERIFIED BY EXECUTION · `mfa/governance_controls/policy.py:93-105`, `cycle.py:403` · NEW**
*Current:* all 51 Tier 0 auto-applies in the recorded cycle cite "under $25 materiality floor"; **none** cites "within
auto-apply limits". The Summary funnel and the user guide both lead with "Under 5% and under $500". Separately,
proposals are classified in `np.nonzero` row-major order, so which change consumes the $10,000 cycle cap is arbitrary
with respect to materiality.
*Expected:* the planner-facing text reflects which rule actually applied; the cap is consumed by the least material
changes first.
*Impact:* "small changes applied automatically" reads as ≤5% when in this configuration every one was a ~15% change
waved through on immateriality; a future cap-bound cycle would auto-apply arbitrary changes and route material ones.
*Fix:* report the auto-apply reason breakdown in the funnel; sort proposals ascending by `change_usd` before
classification. *Test:* unit test that cap exhaustion routes the largest changes, not the earliest. *Phase 3:* no.
*Complexity:* S.

**P4-24 · The Root-Cause Agent contributes no forecast proposals · MEDIUM · VERIFIED BY EXECUTION · `mfa/planning_outputs/actions.py:18-33`, `cycle.py:415-430` · NEW**
*Current:* `proposed_forecast` returns a changed array only for `data_error` (13-week median) and
`promo_missing_or_misforecast` (signal-adjusted); every other cause returns `current` unchanged. In run
`cycle-20261220T095951Z` the 20 reviewed exceptions produced rule causes `level_shift` 8, `noise_no_action` 7,
`event_holiday` 3, `stockout_censoring` 2 — none of the two. All 105 proposals were promo-driven (81 `signal`,
24 `calendar`); **zero** from root cause. The agent and the rules also disagreed on 9 of 20 and 4 were blocked, so 13
of 20 ended with "you decide" or "treat as a hint".
*Expected:* either the AI layer reaches the approval queue, or the demo says plainly that it does not.
*Impact:* the claim "the AI proposes forecast changes" is unsupported; the planner receives conflicting advice on
nearly half the reviewed items with no tiebreaker. This is by design (ADR-009 removed the level-shift re-level because
it worsened the backtest) and is therefore a **disclosure** defect, not an arithmetic one.
*Fix:* state it in the demo script and the README; report "root-cause proposals: 0" as a funnel step.
*Test:* assert the funnel reports the count. *Phase 3:* ADR-028 already demotes this classifier; the Investigation
Agent is the intended replacement. *Complexity:* XS.

**P4-25 · Planner-facing accuracy and exception statistics are Track B and unlabelled · MEDIUM · VERIFIED BY CODE INSPECTION + EXECUTION · `mfa/planning_outputs/cycle.py:171-172,521`, `analytics.py:27-55`, `excel_export.py:165-167,174-175`, handbook § 12**
*Current:* `recent_performance`, `pace` and therefore every exception rule are computed on `champion_signal` (Track B);
the exposure columns use its P10/P90; the Accuracy sheet is `forecast_overall.csv`, which mixes five Track B models
with Track A and has no track column; the Power BI Accuracy page specifies KPI cards for `champion_signal` and
`scorecard_accuracy` labels it "The assistant" with `SHOWN = True`. The Exceptions note says only "Data: REAL Walmart
M5 sales". *Expected:* every planner- and leader-facing accuracy surface names its track; headline positions use
Track A. *Impact:* a reviewer who knows ADR-019 will find a Track B model in a headline KPI card.
*Fix:* add a `track` column to the Accuracy and BI accuracy frames; amend the Exceptions note to name its forecast
basis; switch the BI Accuracy KPI cards to the Track A champion; stop `v_forecast` dropping `fcst_statistical` and
`information_set`. *Test:* extend `test_track_a_and_track_b_outputs_are_separated` to the workbook and the BI sheets.
*Phase 3:* no. *Complexity:* S.

**P4-26 · CI has no eval-regression gate and no coverage enforcement · MEDIUM · MISSING / CONFLICTING · `.github/workflows/ci.yml`, `pyproject.toml`**
*Current:* the workflow runs lint, mypy, `pytest --cov` and `audit-verify` on a fixture. There is **no**
`--cov-fail-under` and no `fail_under` in `[tool.coverage.report]`; `reports/eval_baseline.json` and
`tests/fixtures/llm` do not exist, although `cycle.py:289` points the LLM replay client at the latter.
*Expected:* CLAUDE.md § 13 — coverage ≥ 90% on `governance_controls/` and `metrics.py`, ≥ 75% overall, and CI failing
on a Signal Agent F1 drop or a hallucination-rate rise. *Impact:* the two quality gates the project advertises are
not enforced; `--agents replay` cannot work. *Fix:* add `--cov-fail-under=75` plus per-module gates; record dev
fixtures from the cached extractions and write `eval_baseline.json`; add the regression step. *Test:* the gates are
the test. *Phase 3:* no. *Complexity:* M. *Registered:* yes (P3-16).

**P4-27 · A reason code is never required for a Reject or an Edit · MEDIUM · VERIFIED BY CODE INSPECTION · `mfa/planning_outputs/approvals.py:99-101` · NEW**
*Current:* `badrc` validates `reason_code` only when it is not null; the Excel validation is `allow_blank=True`;
`tests/integration/test_pipeline.py:196` explicitly sets `reason_code` to `None` on an Edit and asserts success.
*Expected:* CLAUDE.md design principle — "Overrides are logged with reason codes".
*Impact:* `planner_decisions.reason_code` can be null, so `reject_rate_by_cause` (the project's threshold-tuning
feedback loop) degrades to an "unknown" bucket, and an override reaches the plan with no recorded justification.
*Fix:* require a reason code for `Reject` and `Edit` (leave `Approve` optional); update the user guide and the runbook
failure table. *Test:* unit test that an Edit with no reason is refused. *Phase 3:* no. *Complexity:* XS.

**P4-28 · Audit decision records lack run, tier, policy and input version, and never reach the Audit sheet · MEDIUM · VERIFIED BY CODE INSPECTION · `mfa/planning_outputs/approvals.py:136-149`, `cycle_views.py:447-458` · NEW**
*Current:* the `planner_decision` payload carries change id, keys, decision, before/after, reason code and approver —
no `run_id`, no `tier`, no policy version, no input data version. `audit_rows` filters on `payload["run_id"] == run_id`,
so planner decisions never appear in the workbook's Audit sheet. The runbook instructs "restore the log from backup"
but no backup procedure exists anywhere.
*Expected:* each decision record identifies its cycle, tier and the policy version it was judged under; the audit
surface the planner reads includes their own decisions.
*Impact:* an auditor cannot reconstruct which cycle or which thresholds a decision belongs to without joining
externally; the planner has no in-workbook record of what they approved.
*Fix:* add `run_id`, `tier`, `policy_sha256` and `data_version` to the payload; re-emit the Audit sheet after an
import, or add a Decisions sheet; document a backup procedure. *Test:* assert the fields are present and the sheet
shows decisions. *Phase 3:* no. *Complexity:* S.

**P4-29 · The runbook has no recovery procedure for an interrupted cycle, an unavailable database or a partial import · MEDIUM · DOCUMENTED gap · handbook § 11 · NEW**
*Current:* 18 failure messages are mapped to planner actions — excellent — but none covers an interrupted `make cycle`,
a locked or unavailable DuckDB file, or an import that failed after the audit write. There is no state-consistency
check an operator could run.
*Expected:* a procedure per failure class and a `mfa doctor`-style consistency check.
*Impact:* the failures most likely to need a procedure are the ones without one. *Fix:* add three runbook rows and a
`mfa check-state` command comparing `proposals`, `consensus_forecast`, `planner_decisions` and the audit log for one
run id. *Test:* integration test on an injected partial state. *Phase 3:* no. *Complexity:* M.

**P4-30 · A held frozen-horizon change is recorded with `tier: 0` · LOW · VERIFIED BY EXECUTION · `mfa/governance_controls/policy.py:88` · NEW**
*Current:* `Decision(c, 0, (why,), False, held=True)`; the audit trail shows 78 records with `tier: 0` (51 applied + 27
held) while `cycle_summary.json` reports `tiers: {0: 51}` because the summary excludes held decisions.
*Expected:* a frozen-horizon change is a Tier 2 reason; held should carry `tier: 2` with `held: True`, or a distinct
`tier: null`. *Impact:* a reader of the raw audit log counts 78 Tier 0 changes. *Fix:* set the tier to 2 on a held
decision and keep the `held` flag as the discriminator. *Test:* update `test_frozen_window_hold_is_narrow`.
*Phase 3:* no. *Complexity:* XS.

**P4-31 · A deleted Approvals row is silently skipped with no completeness check · LOW · VERIFIED BY CODE INSPECTION · `mfa/planning_outputs/approvals.py:73` · NEW**
*Current:* `df = df[df["decision"].notna()]` drops undecided and deleted rows alike; nothing reconciles routed
proposals against decided ones. *Expected:* the import reports "n of m routed proposals decided; m−n still open".
*Impact:* a planner cannot tell whether they finished. *Fix:* one reconciliation line in the console box and the log.
*Test:* unit test on the count. *Phase 3:* no. *Complexity:* XS.

**P4-32 · The audit log re-reads itself on every append · LOW · VERIFIED BY CODE INSPECTION · `mfa/governance_controls/audit.py:28-47` · NEW**
*Current:* `append` calls `last_hash()` twice, each a full file scan; `reports/MFA_Audit_Trail.jsonl` is 1.9 MB /
3,045 records and a cycle appends ~125. *Expected:* the head hash is cached in memory. *Impact:* quadratic growth;
negligible today, material after a year of cycles. *Fix:* cache `_last` and update it on append. *Test:* none needed.
*Phase 3:* no. *Complexity:* XS.

**P4-33 · The `powerbi/` directory does not exist · LOW · MISSING · CLAUDE.md § 9, handbook § 12**
*Current:* both reference `powerbi/screenshots/`; the directory is absent at `67cd9e9`. *Expected:* either the
directory with screenshots, or the references removed until the report is built. *Impact:* a reviewer following the
repository map finds nothing. *Fix:* build the report (handbook item 31) or mark the path as pending.
*Test:* none. *Phase 3:* no. *Complexity:* S (doc) / M (build). *Registered:* yes (item 31).

**P4-34 · The existing Gate 5 PASS predates design baseline v2 · LOW · DOCUMENTED · handbook § 14 "Gate 5" (2026-12-19, refreshed 2026-12-20) · NEW (as a framing point)**
*Current:* Gate 5 is recorded as PASS, while handbook § 14 Phase-4 bullet still lists F13, F14, F15, the approval-rate
label, the report-generator fix, UAT, the productivity experiment, the Power BI build and "re-run the cycle" as
Phase 4 work. The review also cites "86 tests" where 77 were logged at the Phase 2 audit and ~39 test files exist now.
*Expected:* the Gate 5 record states which baseline it was issued against and what the Phase 0 remediation re-opened.
*Impact:* a reader takes Gate 5 as closed when its Phase 4 scope is open. *Fix:* a dated note at the head of the
Gate 5 subsection. *Test:* none. *Phase 3:* no. *Complexity:* XS.

**P4-35 · OPPORTUNITY · `verify-demo` is the best verification artifact and is unreferenced in the README** · `mfa/governance_controls/verify_demo.py`. Deterministic, free, no model call, and it demonstrates exactly the
"validation-first" positioning line. Add it to the README results section and the demo script. *Complexity:* XS.

**P4-36 · OPPORTUNITY · The learning loop is computed and never surfaced** · `mfa/planning_outputs/analytics.py:281-319`.
`planner_decisions_fva` returns WAPE before/after, FVA points and reject rate by cause every cycle, and reaches only
`cycle_summary.json`. Recorded value: `{"decisions": 0}` — never exercised with data. Surface it as one-pager § 6 and a
BI card. This is P10 in CLAUDE.md § 14 and the single cheapest credibility gain available. *Complexity:* XS to surface.

**P4-37 · OPPORTUNITY · No approval aging, deadline or owner** · derivable today from `week_start`, `imported_utc` and
the inventory lead time; needs no new data. Would make the Approvals sheet a worklist. *Complexity:* S.

**P4-38 · OPPORTUNITY · Consensus does not carry forward or mark prior planner decisions** · `consensus.build_table`
rebuilds from the fresh statistical forecast each cycle, so a cell approved last month shows as `statistical` this
month. Add a `previously_planner_adjusted` flag so a planner can see where they have intervened before.
*Complexity:* S.

---

## T. Recommended implementation sequence

### 1. Corrections independent of Phase 3

| Order | ID | Work | Complexity |
|---|---|---|---|
| 1 | P4-01, P4-02 | Add the required-model guard, then `make backtest` + `make cycle` on a clean commit; restate every Phase 4 number from the new run | S + compute |
| 2 | P4-03 | Refuse duplicate `change_id` rows before any audit write | XS |
| 3 | P4-27 | Require a reason code for Reject and Edit | XS |
| 4 | P4-09 | Materiality floor on the conflicting-signal escalation | XS |
| 5 | P4-05, P4-21, P4-22, P4-13 | Label corrections: exposure rename, price basis, approval rate, n/a instead of 0.00 | S |
| 6 | P4-04 | Wrap the approvals import in one transaction; append audit records last | M |
| 7 | P4-19, P4-20 | Floor exposure at 0 against consensus; gross and net gap; mask a missing budget | S |
| 8 | P4-11, P4-18 | Workbook protection, autofilters, column reorder, freeze E3, direction and % change | S |
| 9 | P4-14 | Data contracts for the five Phase 4 tables | S |
| 10 | P4-15 | Backtest manifest and a compatibility check at cycle start | M |
| 11 | P4-08 | Group proposals by promotion source; implement F14 end to end | M |
| 12 | P4-25, P4-10 | Track columns on accuracy surfaces; `abs_error` on the BI accuracy sheet | S |
| 13 | P4-06 | F13: S3/S4 split, `release` and `reopen` events, authorization on export | M |
| 14 | P4-26, P4-29 | CI coverage gates and the eval-regression gate; three runbook rows and `mfa check-state` | M |

### 2. Corrections requiring completed Phase 3

| ID | Work |
|---|---|
| P4-17 | Stable `exception_key` — **prerequisite** for linking investigation cards across cycles |
| P4-16 | Segment identity on exceptions — needed by the card's severity and peer logic |
| P4-24 | Remove `agent_cause` from the Exceptions sheet once investigations are present (ADR-028 demotion) |
| — | The `investigations` table, its pandera contract, the Investigations sheet, the `dataset` gate and the six regression tests in section O |

### 3. User experience improvements

P4-37 (aging, deadline, owner), P4-36 (surface the learning loop), P4-38 (previously-adjusted flag), P4-12 (one-click
scripts and an in-workbook "what to do next"), P4-31 (completeness line), the one-page summary restructure in
section K, and the minimum viable Power BI structure in section L.

### 4. Final integration requirements

Reconcile the section O contract with the final Phase 3 schema; extend the golden-file and track-separation tests to
the new sheet; run UAT (F22) including UAT-07 release; run the productivity experiment Phase A (F21); build the five
Power BI pages and capture screenshots (item 31); re-run the cycle once more and restate every number.

### 5. Post-submission enhancements

Authenticated identity; external anchoring of the audit chain head; historical BI snapshots for trend pages;
alternative-action comparison; automatic threshold tuning from reject rates.

---

## U. Outstanding reviewer decisions

1. **Re-run scope.** `make backtest` + `make cycle` must run on a clean commit before any Phase 4 number can be
   quoted (P4-01/P4-02). Confirm this is in Phase 4 scope and that the existing figures are withdrawn from README and
   the handbook until it is done.
2. **Conflict escalation floor.** Gate 5 improvement 1 left this open and answered "yes, keep frozen-horizon conflicts
   at Tier 2". The evidence now shows 10 of 13 escalations below $20 (P4-09). Set
   `conflict_escalate_above_usd`, or confirm that every conflict escalates regardless of value?
3. **Reference plan for exposure.** F15 says "against the selected plan". Is the selected plan the draft consensus
   (Tier 0 applied) or the statistical forecast? This changes every exposure number (P4-19).
4. **Price basis disclosure.** Confirm the wording for retail sell-out value, and whether a margin-adjusted $ view
   should be added for Finance or the limitation simply stated (P4-21).
5. **Power BI scorecard pages.** They carry HISTORICAL v1 frozen-test numbers into a leadership surface. Cut them from
   the demo, or keep them with a footer label (section L, recommendation 7)?
6. **Reason-code requirement.** Mandatory for Reject and Edit only, or for Approve as well (P4-27)?
7. **Approver field.** Accept "self-declared attestation" as the permanent answer with a documented limitation, or is
   an authenticated identity in scope (P4-07)?
8. **Exception key stability.** P4-17 is a prerequisite for Phase 3 integration. Should it be done in Phase 4 ahead of
   the Phase 3 schema freeze, or deferred until the schema is final?
9. **Gate 5 record.** Should the existing PASS carry a dated note naming the baseline it was issued against (P4-34)?

---

## V. Audit limitations

1. **No workbook was generated or rendered.** No `pandas`/`openpyxl` environment exists in this worktree and none was
   created (the brief discourages dependency installation). Section F is static analysis of `excel_export.py`, with
   the geometry mechanically derived and re-checked against the source. **No visual verification was performed and
   none is claimed.** Colour contrast, on-screen legibility, dropdown behaviour in Excel, and print layout are
   therefore NOT TESTED.
2. **No test was executed.** `make test`, `make lint`, `make typecheck`, `make ci`, `mfa audit-verify` and
   `mfa verify-demo` all require the project environment. Test coverage statements in this report come from reading
   the test files and from the Phase 2 evidence package (77 passed at that audit), not from a run.
3. **No pipeline step was executed.** No cycle, backtest, eval, `demo-synthetic`, training or live AI call. The
   P4-02 `KeyError` is established from the call sites plus the verified absence of `planner_proxy_i0` from every
   committed report, not from observing the exception.
4. **The 18 re-import scenarios were not executed.** They need a DuckDB database (gitignored) and the project
   environment. Section H records analysed behaviour and existing test coverage, labelled accordingly.
5. **Gitignored artifacts were unavailable:** `data/raw/`, `data/processed/`, `runs/`, `mlruns/`, `docs/demo/`,
   `.venv/`. Their absence is not read as absent functionality. In particular, the primary working directory may hold
   a newer local cycle than the committed `reports/`; this audit can only speak to the committed state, and P4-01 is
   scoped to that.
6. **Frozen and restricted data were not opened:** `data/signals/test/` (emails, answer key, extractions), frozen
   root-cause cases, FreshRetailNet, `.env`, credentials. Section E's claims rest only on
   `reports/cycle_summary.json`, `reports/MFA_Audit_Trail.jsonl` and committed documentation.
7. **Phase 3 is incomplete.** `mfa/investigation/` does not exist at `67cd9e9`. Section O is provisional and nothing
   in Phase 3's unfinished state is classified as a Phase 4 defect.
8. **The audit chain was not verified.** `mfa audit-verify` needs the project environment. The 3,045 records were
   parsed as JSON lines for counting only; no hash was recomputed.
9. **No Gate 5 verdict is issued, no correction was implemented, and Phase 5 was not begun.**

---

## Final integrity check

| Check | Result |
|---|---|
| Starting git revision | `67cd9e96e04c53c9ae00fd23233c3c4cb52900fd` |
| Ending git revision | `67cd9e96e04c53c9ae00fd23233c3c4cb52900fd` (unchanged) |
| Starting / ending tree hash | `a757673368b03d3503899de0b3ab714f3cc36d84` (unchanged) |
| Existing tracked files unchanged | ✔ `git diff --name-only HEAD` empty |
| Production data changed | none (no `data/processed/` present; nothing written) |
| Existing reports changed | none (`git diff --stat HEAD -- reports` empty) |
| Existing documentation changed | none (`git diff --stat HEAD -- docs config mfa tests README.md CLAUDE.md` empty) |
| Live AI calls | none |
| Model training | none |
| Frozen evaluation access | none |
| Production cycle | not run |
| Dependency changes | none (no environment created, nothing installed) |
| Commits | none (`git log -1` = `67cd9e9`) |
| Pushes | none |
| Primary implementation directory accessed | no |
| Git working-tree status at end | only `?? docs/phase4_preliminary_audit/` (new audit artifacts) |

### New audit artifacts (full absolute paths)

```
<repository-root>/docs/MFA_Phase4_Preliminary_Audit.md
<repository-root>/docs/phase4_preliminary_audit/scripts/p4_slice_aggregation.py
<repository-root>/docs/phase4_preliminary_audit/scripts/p4_workbook_geometry.py
<repository-root>/docs/phase4_preliminary_audit/scripts/p4_committed_reports_track_check.py
<repository-root>/docs/phase4_preliminary_audit/results/p4_slice_aggregation.json
<repository-root>/docs/phase4_preliminary_audit/results/p4_workbook_geometry.json
<repository-root>/docs/phase4_preliminary_audit/results/p4_committed_reports_track_check.json
```

### Tests that could not safely or feasibly be executed

`make test`, `make lint`, `make typecheck`, `make ci`, `mfa audit-verify`, `mfa verify-demo`, `make cycle`,
`make backtest`, `make eval`, `make demo-synthetic`, `make approvals`, `mfa rollback`, `mfa fixtures`, and all 18
re-import scenarios of section H — each requires the project Python environment (absent in this worktree) and most
require `data/processed/` (gitignored). None was attempted.

**STOP — preliminary audit delivered. No Gate 5 verdict issued. No corrections implemented. Phase 5 not begun.**
