# Monthly Forecast Assistant (MFA) Architecture

This document maps each responsibility to the code that implements it; flow diagrams are in section 6. The
authoritative design record is the [handbook](MFA_Solution_Handbook.md) (data dictionary in section 3, business rules
in section 6, decision records in section 9).

## 1. Principles

| Principle | How the code enforces it |
|---|---|
| Deterministic orchestration | One Python pipeline runs each step in a fixed order (`mfa/pipeline.py`, `mfa/planning_outputs/cycle.py`). Models never call each other or choose the next step. |
| Numbers come from code | LLM output cites evidence ids; cards render numbers from evidence records. Root-cause numbers must cite a `query_id` that the gate re-runs (`mfa/governance_controls/citations.py`). |
| Planner stays in control | Every change passes `mfa/governance_controls/policy.py`. Only `cycle.change_state()` writes to the planning database, in one transaction with its audit records. |
| Configuration, not code | Thresholds and business rules live in `config/*.yaml` and are loaded by `mfa/config.py`. |
| Reproducibility | Every run gets a run id and a manifest (`mfa/run.py`): git commit, config hash, input and processed data hashes, evaluation-plan hashes, prompt and model versions. |

## 2. Layers and modules

| Layer | Package | Main modules | Responsibility |
|---|---|---|---|
| Ingestion and validation | `mfa/ingestion`, `mfa/data_contracts` | `download.py`, `build.py`, `hygiene.py`, `unconstrain.py`, `promo.py`, `adapters/` | Download M5, enforce raw contracts, aggregate to item × state × week, flag hygiene defects, estimate suspected stockouts, detect price cuts. Adapters map each source to the standard model (`m5.py`, `promo_feed.py`; `sap_ibp_export.py` is a documented stub). |
| Features | `mfa/feature_engineering` | `arrays.py`, `build.py` | As-of snapshots (`arrays.at(T)`) that mask everything observed after the origin; lag, rolling, price and calendar features. |
| Forecasting | `mfa/demand_forecasting` | `segment.py`, `baselines.py`, `lgbm.py`, `conformal.py`, `backtest.py`, `champion.py`, `metrics.py`, `tracks.py` | Segmentation, baselines, LightGBM point and quantile models, conformal calibration, rolling-origin backtest, forward champion selection, metric definitions, the Track A / Track B information-set register. |
| Inventory (SIMULATED) | `mfa/inventory_simulation` | `simulate.py` | Safety stock from lag-L forecast error and a periodic-review (R, S) simulation. |
| Investigation | `mfa/investigation` | `exceptions.py`, `tools.py`, `tools_m5.py`, `evidence.py`, `arms.py`, `agent.py`, `verification.py`, `cards.py`, `replay.py`, `rulesets.py` | Exception cases, typed read-only evidence tools, deterministic arms A and B, the bounded Claude loop (arms C and D), the verifier, decision cards and replay of recorded answers under each verifier version. |
| AI agents (secondary) | `mfa/ai_agents` | `llm.py`, `budget.py`, `signal_agent.py`, `rootcause_agent.py`, `schemas.py`, `prompts/` | The backend's only path to the Claude API: cost ledger, atomic budget reservation and stop; email extraction; root-cause classification; versioned prompt files. |
| Governance | `mfa/governance_controls` | `policy.py`, `sql_guard.py`, `citations.py`, `quote_check.py`, `audit.py`, `verify_demo.py` | Approval tiers, read-only SQL with a column allowlist, citation re-execution, verbatim-quote checks, the hash-chained audit log. |
| Planning outputs | `mfa/planning_outputs` | `cycle.py`, `planning_store.py`, `plan_state.py`, `approvals.py`, `reviews.py`, `workbook.py`, `sop_onepager.py`, `finance.py`, `powerbi.py`, `ui_export.py`, `consistency.py`, `feasibility.py` | Planning database per track, approval states, workbook export and import, exception reviews, S&OP summary, budget gap, Power BI dataset, UI export, pre-cycle rule checks. |
| Evaluation | `mfa/model_validation` | `run_all.py`, `eval_*.py`, `inject.py`, `email_gen.py`, `regex_baseline.py` | Development and frozen evaluation harness, injected cases, baselines, red-team suite. |
| Workspace | `ui/` | `app.py`, `services/`, `adapters/`, `components/`, `views/` | Read-only Streamlit pages over the UI export, a sanitized package or committed evidence. `components/copilot_panel.py` mounts the Copilot; without it the pages use the earlier fixed-rule assistant. |
| Planning Copilot | `ui/copilot` | `engine.py`, `nlu.py`, `resolve.py`, `tools/analytics.py`, `tools/scenario.py`, `verification/checks.py`, `providers/`, `spend.py`, `config.py`, `prompts/` | Question → validated `QuerySpec` (keyword rules offline, Claude when `MFA_COPILOT_LIVE=1`) → entity and period validation against the loaded data → deterministic tools (every number) → optional Claude explanation with `{F}` placeholders → verification → labelled answer. The provider wrapper checks session, Copilot and project spend limits before each call and writes a metadata-only ledger. |

## 3. Planning cycle run order (`make cycle`)

1. Load data, run hygiene checks and the pre-cycle rule checks; read back the previous cycle's decisions.
2. Load promotion inputs (Track B only): calendar feed by code, account-team emails through the Signal Agent with
   schema and quote checks, reconciliation with conflicts routed to the manager.
3. Build the statistical forecast (S1) with P10 and P90.
4. Screen every item-region with the exception rules; rank by dollar exposure; keep the top 50 with stable ids.
5. Investigate each listed exception (rule-based arm B by default) and map the finding to an action from the rule
   table.
6. Route proposed changes through the policy gate; write the draft consensus (S3).
7. Write the planner workbook, S&OP summary, IBP-style export, Power BI dataset and audit records atomically.
8. After the planner returns the workbook: `make approvals` (all-or-nothing import), then `make release` for a named
   publication (S4). `make check-state` and `make recover` check and rebuild the current files from the database.

## 4. Data stores

| Store | Content | Access |
|---|---|---|
| `data/processed/mfa.duckdb` | M5 base tables and governed views | Agents query only the views `v_sales_weekly`, `v_prices`, `v_events`, `v_forecast`, `v_promo`, `v_exceptions`, cut at the as-of week |
| `data/processed/mfa_dev.duckdb` | Development copy truncated at week 264 | Development experiments only (ADR-020) |
| `data/processed/mfa_planning.duckdb` and `mfa_planning_trackB_SYNTHETIC.duckdb` | Planning database per track (cycles, forecast versions, exceptions, proposals, consensus, decisions, publications, audit log) | Written only by `cycle.change_state()` |
| `data/processed/m5_investigation_dev.duckdb` | Read-only investigation copy of M5 (weeks ≤ 264) | Investigation tools |
| `data/processed/frn_benchmark.duckdb` | FreshRetailNet benchmark | Its own read-only connection; never joined with M5 |
| `runs/<run_id>/` | Immutable cycle outputs and manifests | Read by `export-ui` and planners |
| `runs/ui_export/current/` | UI contract 1.1 files with SHA-256 manifest (default). `export-ui --contract 1.2` adds seven investigation fields (ADR-045 candidate); the workspace reads 1.x and ignores fields it does not use | Read-only for `ui/` |
| `ui/copilot/runs/` | Copilot cost ledger (time, model, tokens, cost, status; no question or answer text) | Written by the Copilot provider wrapper |

All of these are git-ignored and produced locally.

## 5. Industry patterns at analyst scale

| Pattern | Analyst-scale implementation |
|---|---|
| Planning data model with key figures at one planning level | `config/planning_model.yaml` |
| Preprocess, then forecast, then select on a holdout | Hygiene and stockout estimates feed the forecast; selection uses rolling-origin holdouts only |
| Algorithms compute, the LLM reasons | Rule 2: no arithmetic in model output |
| Governed semantic layer | DuckDB views with a column allowlist |
| Agents propose, planners approve | Policy tiers, named approvals, audit chain |
| Screen first, then diagnose | Exception rules and dollar ranking before any investigation |

Deliberately not used: web services, database servers, container orchestration, hosted agent platforms, a custom
front end beyond the Streamlit workspace, and any public endpoint or proxy for the Copilot (its calls run inside the
Streamlit server).

## 6. Flow diagrams

### 6.1 End-to-end architecture

```mermaid
flowchart LR
    subgraph M5["M5 planning data (real, Walmart POS)"]
        A1["Kaggle download<br/>mfa/ingestion/download.py"] --> A2["Contracts and hygiene<br/>mfa/data_contracts, mfa/ingestion"]
        A2 --> A3[("data/processed/mfa.duckdb")]
    end
    A3 --> B1["Origin-safe features<br/>mfa/feature_engineering"]
    B1 --> B2["Baselines, LightGBM, champion<br/>mfa/demand_forecasting"]
    B2 --> C1["Exception screen and $ ranking<br/>mfa/planning_outputs/analytics.py"]
    C1 --> D1["Investigation<br/>mfa/investigation"]
    D1 --> E1["Policy gate and approval states<br/>mfa/governance_controls, planning_store.py"]
    E1 --> F1["Planner workbook, S&OP summary,<br/>IBP-style and Power BI exports"]
    E1 --> F2["UI export, contract 1.1 default<br/>(1.2 opt-in)<br/>runs/ui_export/current"]
    F2 --> G1["Streamlit workspace<br/>ui/"]
    SP["SYNTHETIC demonstration package<br/>make demo-package, ui/demo_bundle"] --> G1
    G1 --> G2["Planning Copilot<br/>ui/copilot (deterministic tools)"]
    G2 -.->|"only if MFA_COPILOT_LIVE=1"| G3["Claude API<br/>interpret and word only"]
    subgraph FRN["FreshRetailNet-50K benchmark (real, separate)"]
        H1["train split only<br/>mfa/investigation/frn_build.py"] --> H2[("frn_benchmark.duckdb")]
    end
    H2 --> D1
```

### 6.2 Forecasting pipeline

```mermaid
flowchart TD
    P1["Weekly POS at item x state x week"] --> P2["Hygiene checks and suspected-stockout estimates<br/>(observed POS is never changed)"]
    P2 --> P3["As-of snapshot at each origin<br/>arrays.at(T): data after T masked"]
    P3 --> P4["Features: lags, rolling statistics, origin price,<br/>calendar events, segment"]
    P4 --> P5["Baselines: naive, seasonal naive, MA8,<br/>AutoETS, Croston, TSB, planner proxy I0"]
    P4 --> P6["LightGBM global direct model, h = 1-8<br/>Tweedie mean + P10/P90 quantile models"]
    P6 --> P7["Conformal calibration of P10/P90<br/>on the champion's matured errors"]
    P5 --> P8["Forward champion selection per segment<br/>(seasonal naive fallback)"]
    P7 --> P8
    P8 --> P9["Rolling-origin backtest: WAPE, bias, coverage,<br/>FVA, by segment and lag"]
```

### 6.3 Investigation workflow

```mermaid
flowchart LR
    X1["Listed exception<br/>(stable id EXC-item-region-NN)"] --> X2["Typed read-only evidence tools<br/>mfa/investigation/tools.py, tools_m5.py"]
    X2 --> X3["Evidence registry<br/>each record has an id, dataset and period"]
    X3 --> XB["Arm B: deterministic investigator<br/>(operational default)"]
    X3 --> XC["Arm C: Claude, fixed evidence<br/>(recorded runs only)"]
    X3 --> XD["Arm D: Claude with tool access<br/>(recorded runs only)"]
    XC --> V["Deterministic verifier<br/>mfa/investigation/verification.py"]
    XD --> V
    XB --> V
    V -->|accepted| R["Investigation card<br/>numbers rendered from evidence"]
    V -->|rejected| F["Fallback to the Arm B card,<br/>marked ai_rejected, reason kept"]
    F --> R
```

### 6.4 Evidence verification

```mermaid
flowchart TD
    S["Submission: findings, cited evidence ids,<br/>recommended action, free text"] --> C1{"Schema valid?<br/>(pydantic)"}
    C1 -->|no| REJ["Rejected"]
    C1 -->|yes| C2{"Every cited id exists for<br/>this case, dataset and period?"}
    C2 -->|no| REJ
    C2 -->|yes| C3{"Metric compatible with the finding,<br/>direction consistent with the evidence?"}
    C3 -->|no| REJ
    C3 -->|yes| C4{"Action from the fixed catalogue;<br/>contradicting evidence listed?"}
    C4 -->|no| REJ
    C4 -->|yes| C5{"Free-text claims match evidence?"}
    C5 -->|no| REP["Repaired: free text replaced<br/>by deterministic rendering"]
    C5 -->|yes| ACC["Accepted"]
    REJ --> FB["Rule-based (Arm B) result shown,<br/>rejection reason recorded"]
```

### 6.5 Human approval process

```mermaid
flowchart LR
    S1["S1 Statistical forecast<br/>(never edited)"] --> S2["S2 Proposed change"]
    S2 --> G{"Policy gate<br/>config/policy.yaml"}
    G -->|"Tier 0: small change"| D["S3 Draft consensus"]
    G -->|"Tier 1: 5-25% or $500-5,000"| PL["Planner approves,<br/>rejects or edits"]
    G -->|"Tier 2: >25%, >$5,000, conflict,<br/>frozen weeks, >20 items in one group"| MG["Planning manager"]
    G -->|"Frozen week, < $25"| H["Held and logged"]
    PL --> D
    MG --> D
    D --> REL["Named release<br/>(make release NAME=... ROLE=...)"]
    REL --> S4["S4 Published consensus"]
    S4 -->|reopen or roll back by audit id| D
```

Every step writes an entry to an append-only, hash-chained audit log (`mfa/governance_controls/audit.py`;
`mfa audit-verify` detects tampering). Workbook imports are all-or-nothing: one invalid row rejects the file.

### 6.6 Application data flow

```mermaid
flowchart LR
    CY["make cycle<br/>runs/&lt;run_id&gt;/"] --> EX["make export-ui<br/>runs/ui_export/current<br/>(manifest with SHA-256)"]
    DP["make demo-package<br/>SYNTHETIC export and Track B run"] --> PB
    EX --> PB["ui/scripts/build_data_package.py<br/>data package (ui/demo_bundle)"]
    EX --> PR{"ui/services/provider.py"}
    PB --> PR
    EV["Committed evidence<br/>docs/phase2_remediation, docs/phase3_*"] --> PR
    PR --> UI["Streamlit pages<br/>(read-only)"]
```

The workspace chooses its data source in this order: a backend export named by `MFA_UI_EXPORT_DIR`; a data package
(`MFA_UI_DATA_PACKAGE`, else `ui/demo_bundle`); the checkout's export `runs/ui_export/current`; committed evidence.
Every export and package is verified file by file with SHA-256 before use.

### 6.7 Planning Copilot request flow

```mermaid
flowchart TD
    Q["Planner question<br/>(or a suggested question)"] --> R0{"Inventory, profit, lost revenue,<br/>orders or approvals?"}
    R0 -->|yes| NS["Not supported<br/>(caught by rules, never sent to a model)"]
    R0 -->|no| I{"Live AI on?"}
    I -->|no| IO["Keyword rules<br/>ui/copilot/nlu.py"]
    I -->|yes| IL["Claude fills a QuerySpec<br/>(closed list of intents)"]
    IO --> V["Validate entities and period<br/>ui/copilot/resolve.py"]
    IL --> V
    V -->|"unknown, ambiguous, after the as-of week,<br/>other dataset"| CL["Not in the loaded data /<br/>Needs clarification / refused"]
    V --> T["Deterministic tools on the loaded data<br/>ui/copilot/tools/ (every number)"]
    T -->|live off| AO["Calculated from the planning data"]
    T -->|live on| E["Claude writes an explanation<br/>with {F1} placeholders"]
    E --> C{"Verification<br/>ui/copilot/verification/checks.py"}
    C -->|pass| AL["Live AI explanation ·<br/>checked against the data"]
    C -->|"fail after one retry"| AW["AI explanation withheld ·<br/>verified figures shown"]
```

Timeouts, rate limits, refusals, truncated or invalid output and budget stops fall back to the deterministic answer
with a plain notice.
