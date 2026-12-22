# Monthly Forecast Assistant

### AI-Enabled Demand Planning & Decision Intelligence

A demand planning assistant built on five years of real Walmart point-of-sale data. Each planning cycle, MFA forecasts weekly demand for
4,836 item × region series and screens every series with fixed exception rules. It ranks the flagged series by dollar
exposure and investigates each listed exception against cited evidence. Any forecast change it proposes goes to a named
planner for approval. On the development backtest (32 weekly origins, 1.1 million forecast cells) the selected
forecast has a **28.4% WAPE against 47.5% for seasonal naive, with a bias of −0.07%**. In the current planning cycle,
the exception screen reduces 3,819 flagged series to the **50 with the largest dollar exposure**.

**Under the hood:** a segment-based forecasting engine (LightGBM plus statistical baselines, with conformally
calibrated P10–P90 ranges) feeds a deterministic exception screen. Two bounded Claude agents handle the language work.
One extracts promotion records from unstructured emails, with a verbatim quote for every field. The other investigates
exceptions using typed, read-only evidence tools. Code computes every number and re-checks every citation before
anything is shown. A rejected AI answer falls back to the rule-based investigator. A policy gate routes each proposed
change to a planner or manager, and every decision is written to a hash-chained audit log. Planners act in Excel and
in a read-only Streamlit workspace with an offline-first Planning Copilot.

![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![LightGBM](https://img.shields.io/badge/Forecasting-LightGBM%20%2B%20statsforecast-2E7D32)
![DuckDB](https://img.shields.io/badge/Data-DuckDB-FFF000?logo=duckdb&logoColor=black)
[![Streamlit](https://img.shields.io/badge/Live_Demo-Streamlit-FF4B4B?logo=streamlit&logoColor=white)](https://mfa-demand-planning-intelligence-eppxrrn7ygys67pvm4gqza.streamlit.app/)
![MFA workspace walkthrough: SYNTHETIC planning data, recorded benchmark investigations, Copilot offline](docs/assets/demo.gif)

---

## Contents

- [The Problem](#the-problem)
- [Demo](#demo)
- [Architecture](#architecture)
- [Evaluation & Results](#evaluation--results)
- [Design Decisions](#design-decisions)
- [Tech Stack](#tech-stack)
- [Getting Started](#getting-started)
- [Project Structure](#project-structure)
- [Deployment & Scaling](#deployment--scaling)
- [Limitations & Roadmap](#limitations--roadmap)
- [About](#about)

---

## The Problem

**A forecast miss is a question, not an answer.** Take an illustrative case. A household-goods manufacturer sells a
cleaning product through a national retailer. In Texas, sales come in 40% below forecast for three weeks. The planner
has to decide whether to cut the forecast, and the right answer depends on why sales fell:

- **The shelf was empty.** A stockout means sales understate demand. Cutting the forecast lowers the next order, the
  shelf empties again, and the lower sales seem to confirm the cut.
- **A promotion ended.** The pre-promotion baseline is the right reference. Comparing against the promotion weeks
  overstates the decline.
- **Demand really shifted.** The forecast should move, and every week of delay adds excess stock.

Each wrong call costs money. Cutting after a stockout causes repeated stockouts and lost service. Raising after a
promotion spike builds excess inventory that ties up working capital. Getting the cause right is the job, and most
planning teams do it by hand.

The scale makes it worse. In MFA's development cycle, **3,819 of 4,836 item-regions (79%) trigger at least one
exception rule**. One of the standard alerts, the tracking signal for one-way misses, flags 40.9% of series, where
random error signs would flag 39.9%. A planner cannot investigate every alert. And an alert is not evidence of a cause.

MFA separates the three jobs:

1. **Forecast** with models chosen per demand segment and checked against baselines on a rolling-origin backtest.
2. **Screen and rank** exceptions by dollar exposure, so the planner sees the 50 that matter most. The rest are counted,
   not hidden.
3. **Investigate** each listed exception against cited evidence: sales and forecast history, forecast revisions,
   estimated availability, promotions, peer regions and calendar events. Suspected stockout zeros are flagged and never
   treated as low demand. The investigator abstains when the evidence cannot separate the explanations.

A proposed change then goes to the planner. MFA recommends; it does not change a forecast on its own.

## Demo

The workspace in the screens below runs on a fresh clone with no API key and no restricted data. The planning pages use
a **SYNTHETIC demonstration dataset** (50 exceptions with independently generated product identifiers). Every page
labels this data as synthetic. The Investigation Library shows **recorded investigations on the FreshRetailNet-50K
benchmark** (real data, CC BY 4.0). The forecast accuracy figures are the separate **historical M5 development
backtest**.

| Overview | Demand Review |
|---|---|
| ![Planning Overview with the priority work queue on SYNTHETIC data](docs/assets/screenshots/01_overview.png) | ![Demand Review with filters and the selected exception](docs/assets/screenshots/02_demand_review.png) |
| **AI Investigation with the Planning Copilot** | **Investigation Library (FreshRetailNet benchmark)** |
| ![AI Investigation of the top synthetic exception with the offline Copilot panel](docs/assets/screenshots/03_investigation_planning.png) | ![Investigation Library: a recorded AI answer withheld by the current verifier, rule-based result shown](docs/assets/screenshots/06_library.png) |
| **Historical M5 development backtest** | **Registered AI evaluation (automated verification)** |
| ![About and Methodology: development backtest accuracy by model](docs/assets/screenshots/07_forecast_benchmark.png) | ![About and Methodology: registered AI evaluation, automated verification only](docs/assets/screenshots/08_ai_reliability.png) |

| Page | What the planner does there |
|---|---|
| **Overview** | Sees the plan status, flagged and prioritized counts, the top of the priority queue and one exception against its P10–P90 range. |
| **Demand Review** | Works the ranked exception list with search, filters (region, category, review status, investigation, direction) and a detail panel. |
| **AI Investigation** | Reads one exception's finding, the recommended next step from a fixed catalogue, the cited evidence and what would change the conclusion. The side column holds the Copilot, Scenario and Replay tabs. |
| **Decision Center** | Reviews the approval queue, the decision history and a **SYNTHETIC** practice approval scenario. Practice decisions last for the session only. |
| **Investigation Library** | Searches recorded investigations by investigator, outcome and verification status. |
| **About & Methodology** | Reads the forecast performance, methodology, data coverage, AI reliability and governance limits. |

The workspace is read-only: it never writes to the planning database and never changes a forecast. Approvals happen
in the Excel planner workbook produced by each planning cycle. A walkthrough of the demonstration is in
[docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md).

## Architecture

![Monthly Forecast Assistant (MFA) architecture](docs/assets/architecture/MFA_Architecture.svg)

**Python runs the cycle; models are bounded tools.** The planning cycle is a fixed sequence of Python steps. Language
models never call each other, never decide the control flow and never write to the planning database. Code computes
every number a planner sees.

- **Data ingestion and processing.** M5 point-of-sale data is downloaded by script and validated against pandera
  contracts at every layer boundary. It is checked for duplicates, negative units, missing prices, price outliers and
  calendar gaps, then aggregated to item × state × week in DuckDB. Zero-sales runs that are statistically unlikely
  given recent sales are flagged as suspected stockouts. Observed sales are never changed.
- **Forecasting and segment-based model selection.** Seven baselines (naive, seasonal naive, 8-week moving average,
  AutoETS, Croston, TSB and a planner proxy) run alongside one global LightGBM model for horizons 1–8 weeks. LightGBM
  produces a mean forecast and P10/P90 quantiles, and the quantiles are conformally calibrated. At each block
  boundary, each demand segment (Syntetos–Boylan smooth, erratic, intermittent, lumpy, plus new, inactive and insufficient-history items) keeps the
  candidate with the lowest WAPE, if it beats seasonal naive. Features use only data available at the forecast
  origin.
- **Exception detection and prioritization.** An item-region is flagged if any rule fires: tracking signal beyond ±4,
  recent WAPE above 50%, season pace outside 0.85–1.15, or suspected stockout days. Flagged series are ranked by
  forecast uncertainty exposure, Σ (P90 − P10) × price over the next four weeks, with the upside and downside shown
  separately.
- **Signal Extraction Agent** (`claude-haiku-5-5`, opt-in). Turns account-team promotion emails into structured
  records. Each extracted field must carry a verbatim quote from the email, and missing information must stay null.
  Email text is treated as untrusted input. Code reconciles the records against the retailer promotion calendar and
  routes conflicts to the planning manager.
- **Root-Cause Investigation Agent** (recorded runs used `claude-haiku-5-5`; `config/investigation.yaml` names `claude-sonnet-5-5` as primary for any new authorized run). Investigates one exception at a time
  through typed, read-only evidence tools. It lists supporting and contradicting evidence, cites evidence ids only, and
  recommends a next step from a fixed catalogue. It can abstain with `insufficient_evidence`.
- **Evidence retrieval and verification.** Every evidence record has an id, a dataset and a period. The verifier checks
  that cited ids exist for the case, that metrics suit the finding, that the claimed direction matches the data, that
  contradicting evidence is listed and that free-text claims match the evidence. Numbers on the investigation card are
  rendered from evidence records, never copied from model text.
- **Rule-based fallback.** A deterministic investigator (arm B, ruleset fix7) runs every tool in a fixed order and is
  the operational default. A rejected AI answer is never shown as an AI result: the workspace states the reason and
  shows the rule-based investigation instead.
- **Interactive Planning Copilot.** Answers planners' questions ("Why was this flagged?", "Has the forecast
  changed?") from the loaded planning data through deterministic tools. Offline, it interprets questions with keyword
  rules and every answer is calculated by code. With live AI enabled on the server, Claude may only fill a validated
  query from a closed list of intents and word an explanation with `{F1}` placeholders that code fills in. The
  explanation is checked against the data and withheld if it fails.
- **Scenario analysis.** A what-if adjustment (a percentage or a custom value) against the latest forecast and its
  recorded range. It is labelled "Scenario preview · No changes saved"; nothing is saved.
- **Decision governance and approvals.** A policy gate written in `config/policy.yaml` routes every proposed change:
  - auto-apply small changes to the draft plan only;
  - send 5–25% or $500–$5,000 changes to the planner;
  - escalate changes above 25% or $5,000, conflicting signals above $25, frozen-horizon weeks and groups of more than 20 items
    to the manager.
  Publishing the consensus needs a named release. Every step is written to an append-only, hash-chained audit log,
  and `mfa audit-verify` detects tampering.
- **Excel workbooks and reporting.** Each cycle writes a planner workbook where planners approve, reject or edit
  proposed changes, with reason codes. It also writes a one-page S&OP summary in units and dollars, an IBP-style
  export and a flat Power BI dataset. Workbook imports are all-or-nothing: one invalid row rejects the file.

**An exception, end to end** (illustrative): a household item in Wisconsin sells below forecast for several weeks →

1. The tracking-signal rule flags it.
2. Its four-week exposure places it in the top 50, and the ranking reason is shown.
3. The rule-based investigator pulls sales history, forecast revisions, estimated availability and peer-region
   movement. It finds the forecast already revising toward sales and no availability problem. The evidence cannot
   separate a temporary fluctuation from a lasting shift, so it recommends monitoring rather than a change.
4. The planner reads the card, asks the Copilot what information is missing, and previews a −10% scenario.
5. The planner records "Reviewed – no change".

If a change had been proposed, the policy gate would have routed it by size, and the decision would have entered the
audit log.

| Component | Status in this release |
|---|---|
| Forecasting, exception screen, rule-based investigator, verifier, policy gate, audit log, workbook | **Deterministic code**, runs offline |
| Planning Copilot | **Offline by default** (answers calculated by code). Live wording only with `MFA_COPILOT_LIVE=1` and an API key |
| Root-Cause Investigation Agent | **Recorded runs** replayed without a model call and re-checked with the current verifier (2.5); an answer it rejects is withheld and the rule-based card is shown. Live calls need explicit authorization in `config/investigation.yaml` |
| Signal Extraction Agent | **Opt-in**: runs only when an API key is supplied |
| Revised investigation agent (arm D, prompt v8) | **Registered evaluation only** (automated verification, 60 fresh cases); summary shown in About & Methodology; not enabled in the workspace |

File-level detail and diagrams for each flow (forecasting pipeline, investigation, verification, approval states,
Copilot request flow) are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Evaluation & Results

Every figure below comes from committed reports generated by the evaluation harness. The evaluation design was
pre-registered before any model was trained ([v1 plan](docs/MFA_Evaluation_Plan_PreRegistered.md)), and later method
changes are recorded with dates and reasons ([v2 plan](docs/MFA_Evaluation_Plan_v2_Revised.md)).

| Evidence type | What it means here |
|---|---|
| **Development backtest** | Rolling-origin backtest on weeks the method was developed against. All current-method forecast results are this type. |
| **Held-out test** | The final 13 weeks, frozen and scored once with the historical v1 method. That data is now spent, so no current-method result on it can be called unseen. |
| **Automated verification** | Deterministic checks of AI output against source data. Passing verification means the claims are supported, not that the decision is correct. |
| **Human evaluation** | None yet. No planner has used MFA, and no human-rated comparison of investigation quality exists. |

### Forecasting performance

Development window; Track A (no promotion records); scored against observed POS; 4,836 series; 32 weekly origins ×
8 horizons = 1,102,508 forecast cells
([evidence package](docs/MFA_Phase2_Remediation_Evidence_Package.md)).

| Metric | What it measures | Seasonal naive | **Selected forecast** | Conditions |
|---|---|---:|---:|---|
| WAPE | Σ\|A − F\| / Σ\|A\|, volume-weighted error | 47.46% | **28.36%** | All cells, lags 1–8 |
| Forecast accuracy | max(0, 1 − WAPE) | 52.5% | **71.6%** | Same |
| Bias | Σ(F − A) / ΣA; negative = under-forecast | −14.26% | **−0.07%** | Same |
| P10–P90 coverage | Share of actuals inside the range (target 80%) | — | **79.7%** | Conformally calibrated |
| Stability | Development blocks won against seasonal naive | — | **4 of 4** | Registered pass criterion |
| Average inventory at 95% fill rate | (R, S) policy simulation on POS demand | $527,896 | **$224,903** | **SIMULATED**: relative comparison only |

The selected forecast also beats the planner proxy (47.73% WAPE). That proxy is an assumed rule: same weeks last year
× trailing growth. It is not measured planner performance. M5 has no weeks after the spent frozen test, so **no
unseen-data result exists for the current method.**

### Model comparison and selection

| Model | WAPE | Bias | Outcome |
|---|---:|---:|---|
| **Selected forecast** (per-segment forward selection) | **28.36%** | **−0.07%** | Champion |
| LightGBM median (challenger) | 27.41% | −5.32% | Rejected: under-forecasts |
| LightGBM mean | 28.04% | −5.18% | Rejected: under-forecasts |
| AutoETS | 28.66% | 0.02% | Higher WAPE |
| Seasonal naive | 47.46% | −14.26% | Baseline |
| Planner proxy | 47.73% | −3.35% | Baseline |

**Why a model with lower WAPE was not chosen.** Two separate reasons:

- **Hindsight.** LightGBM's 28.04% is measured over all scored weeks after the fact. The selected forecast's 28.36% is
  what forward selection achieved using only weeks already observed at each block boundary. In three of the four
  blocks, those observed weeks favoured AutoETS for the largest segment (smooth demand), so AutoETS forecasts were used
  there.
- **The challenger rule.** A challenger must have **lower WAPE and lower absolute bias**, no segment worse by more than
  2 WAPE points, a majority of blocks won, and a bootstrap interval of the gain above zero. The LightGBM median challenger
  (27.41%, bias −5.32%) and a LightGBM with availability features (27.84%, bias −4.69%) both fail the bias and segment
  criteria. LightGBM itself under-forecasts by 5.18%.
  In a replenishment process, persistent under-forecasting turns into shortages: an error of the same size costs more
  when it always points the same way.

The margin over AutoETS is 0.30 WAPE points. AutoETS was not in the registered bootstrap family, so no significance is
claimed.

**Exception screening** (current development cycle, week 263):

| Measure | Value |
|---|---:|
| Item-regions screened | 4,836 |
| Flagged by at least one rule | 3,819 (79%) |
| Listed for review (largest dollar exposure) | 50 |
| Deferred and counted | 3,769 |

The tracking-signal alert flags 40.9% of series against 39.9% expected from random error signs. The miss keeps its
direction in 49.5% of cases over the next four weeks, so this alert is a screening flag, not a finding. The high-error
alert is more informative: next-period WAPE is 48.7% for flagged series against 24.8% for unflagged ones
([handbook section 6](docs/MFA_Solution_Handbook.md)).

### Signal Extraction Agent evaluation

**Historical v1 method; SYNTHETIC emails.** The emails were generated from real M5 price cuts by a different model
(`claude-opus-5-5`) and include hard cases: relative dates, several items per email, revisions, cancellations, typos
and injected instructions. Source:
[held-out report](reports/MFA_Model_Validation_Report_FINAL.md),
[development report](reports/MFA_Model_Validation_Report_DEV.md).

| Metric | What it measures | Regex parser | **Agent (Haiku), held-out** | Agent (Haiku), development |
|---|---|---:|---:|---:|
| Record F1 | Promotion records matched to the answer key | 76.4% | **91.6%** | 92.7% |
| Verified record F1 | F1 after the quote and schema checks | 84.3% | **94.1%** | 94.5% |
| Hallucination rate, raw | Fields not supported by the email | 14.9% | **9.4%** | 9.3% |
| Hallucination rate, after verification | Same, after unsupported fields are rejected | 2.0% | **5.0%** | 4.6% |
| Schema-valid output | Parses into the strict output schema | 100% | **100%** | 100% |

**Model choice** (development set):

| Model | Record F1 | Cost per 1,000 emails | Mean latency |
|---|---:|---:|---:|
| **claude-haiku-5-5** (selected) | 92.7% | $0.26 | 1.7 s |
| claude-sonnet-5-5 | 94.0% | $4.65 | 2.6 s |
| claude-opus-5-5 | 95.3% | $8.96 | 2.6 s |

Haiku is within 2.6 F1 points of Opus at about 1/35 of the cost. Verification cuts the agent's hallucination rate
roughly in half, but not to zero. On 12 real public retailer announcements, the agent got the discount right in
12 of 12, the start date in 4 of 12 and the end date in 5 of 11. It produced no field without a verbatim quote. The
labels for that set have not been independently checked. The human-rated usefulness samples are drawn but not yet
rated.

### Root-Cause Investigation Agent evaluation

**Current investigation agent (arms C and D, `claude-haiku-5-5`).** Arm C gives Claude a fixed evidence context;
arm D gives it the typed read-only tools.

| Measure | Result |
|---|---|
| Final pre-registered pilot (5 cases per arm, 4 of 5 required per arm) | **Failed:** arm C 3 of 5, arm D 5 of 5 |
| Earlier registered run (fix6 sample, 60 cases × arms C and D) | Earlier verifier: 59 of 60 (C) and 46 of 60 (D) technically accepted. Corrected verifiers accept 25 (verifier 2.2) and 20 (verifier 2.4) of the 120. The earlier counts are historical. |
| Recorded demonstrations in the Investigation Library | 4 recorded answers from the fix6 pilot (Stores 557, 550, 709). All 4 are **rejected by the current verifier 2.5** (3 had been accepted by verifier 2.4), so each is shown withheld, with the rule-based card, the failed check and the result when recorded. Re-checked offline by `docs/phase3_fix7/scripts/recheck_demo_package.py` |
| **Registered evaluation** (60 fresh cases, prompt frozen before the run, `claude-haiku-5-5`, verifier 2.5) | **Tool-using agent (arm D): 48 of 60 (80.0%, 95% interval 68.2–88.2%) passed automated verification**, exactly the pre-registered 80% bar; all five registered criteria met. Fixed-evidence agent (arm C): 40 of 60 (66.7%; 38 accepted, 2 repaired). D − C: +13.3 points, 95% interval −1.7 to +28.3, so the difference is not established. Failed answers were withheld and the rule-based result shown (12 of 12 for D, 20 of 20 for C); no forecast changed. Cost $0.38 (D) and $0.27 (C) for 60 cases each. Source: [`docs/phase3_armd/eval/armd_scores.json`](docs/phase3_armd/eval/armd_scores.json) |
| Human comparison | None yet |

Passing automated verification means every cited figure exists and matches; it is not decision accuracy, and no person has rated these answers. Because the final pilot failed and no human comparison exists, the **rule-based investigator is the operational default**. The earlier, higher acceptance
counts are kept as history. They fell when verification was corrected, and the correction is part of the result.

**Historical v1 Root-Cause Agent** (`claude-sonnet-5-5`; cause label from a fixed list via read-only SQL; SYNTHETIC
injected cases):

| Metric | Rule baseline | Agent, held-out (35 cases) | Agent, development (35 cases) |
|---|---:|---:|---:|
| Top-1 cause accuracy | 65.7% (held-out) · 71.4% (dev) | 60.0% | 68.6% |
| Citation validity, before → after the citation gate | — | 96.2% → **100%** | 97.5% → **100%** |
| Unsupported-claim rate, before → after the gate | — | 8.6% → **0.0%** | 11.4% → **0.0%** |

The agent was **not more accurate than the rule baseline**. The citation gate worked as designed: no unsupported
number reached a finding.

### Planning Copilot validation

| Check | Result |
|---|---|
| Offline answers, scenario chain, clarifications, unsupported requests, dataset boundaries | 81 Copilot tests pass on the shipped SYNTHETIC package in a public clone, including a data-driven suite that takes its cases and expected values from the package. A further 70 tests are pinned to a real M5 export: with one, all 151 passed in the release validation run of 2026-12-22; without one, the 70 skip with a stated reason |
| Mocked-provider tests: live answers verified, numbers bound to findings, rejected drafts withheld, fallback on errors | Included in the counts above; no network |
| Spend controls: per-conversation budget, Copilot ceiling, project hard stop | Unit-tested |
| Live Copilot evaluation | **None reported.** The Copilot is offline by default, and a public deployment should keep it offline (docs/DEPLOYMENT.md). |

### Evidence verification and reliability

| Check | Result |
|---|---|
| Red-team attacks blocked (write SQL, fabricated citations and quotes, over-threshold auto-apply, tampered audit log, kill switch, prompt injection) | **48 of 48** (development) · **41 of 41** (held-out) |
| Recorded Claude investigations accepted on a diagnostic re-check (all 177 recordings) | 55 under verifier 2.4 → 33 under verifier 2.5 |
| Rule-based investigator consistency, fix6 → fix7 (32 M5 cycle investigations) | Card cause conflicting with the investigation: of the 19 under fix6, 7 now consistent, 6 flagged unresolved and 6 not assessed; plus 1 new conflict, also flagged unresolved (7 unresolved in all, with no proposal generated) |
| Planning workflow | 50 business scenarios run as executable tests; injected failures leave the plan, audit chain and files unchanged |

### Application and workflow testing

Measured on 2026-12-22 on this release, from a fresh copy with no credentials in the environment.

| Check | Result |
|---|---|
| Dependency lock | `uv sync --all-extras --frozen` and `uv lock --check` pass |
| Static checks | ruff lint and format clean (226 files); mypy strict: no issues in 140 source files |
| Backend tests | 968 passed, 28 skipped, 0 failed. The skipped tests need the FreshRetailNet benchmark databases (17), local release-run folders (10) or the withheld promotion set (1), none of which are distributed |
| Coverage | 90% overall; 96% on governance controls and metric code (floors 75% and 90%) |
| Audit-chain check, `make demo-synthetic`, `make demo-package` | Pass. The evaluation regression gate skips in the public release with a stated reason: it needs the withheld promotion set |
| UI tests | Full suite on the previous frontend commit: public clone with the shipped package 301 passed, 76 skipped (70 tests pinned to a real M5 export; 6 that need a real M5 case, each covered by a fixture variant that runs); with a real M5 export 371 passed, 6 skipped. The final two frontend commits (About evidence, Library investigators) were checked with the affected test files only: 156 passed, 6 skipped, 0 failed; Copilot tests 81 passed, 70 skipped |
| Hosted-style start | All eight pages load from the repository root with an empty environment and no credentials; the Copilot answers offline |

## Design Decisions

Each choice below has a recorded reason. The decision records (ADR-001 to ADR-044, with ADR-045 in the fix7 technical amendment) are in the
[handbook](docs/MFA_Solution_Handbook.md).

- **Why segment-based model selection?** Smooth, erratic, intermittent and lumpy demand fail in different ways. No
  single model wins everywhere, and new items have too little history for any model. Selecting per segment, with
  seasonal naive as the fallback whenever a candidate does not beat it, keeps each segment on the simplest model that
  earns its place.
- **Why WAPE and forecast bias?** WAPE weights errors by volume, so the high-selling items that drive inventory and
  service count most. It also stays defined when many weeks have zero sales, where MAPE does not. Bias catches what
  WAPE hides: a model that is persistently low builds shortages even when its average error looks better.
- **Why separate forecasting from investigation?** The forecast must be reproducible and testable against baselines.
  An investigation explains one exception and may end without a conclusion. Mixing them would let an unverified
  explanation change a number.
- **Why two specialized AI agents?** Extracting promotion facts from email and diagnosing a forecast miss are
  different jobs, with different evidence and different checks. Extraction is checked by verbatim quotes, and
  investigation by evidence ids and direction. Splitting them gives each agent a narrow schema and a verifier that
  fits it.
- **Why deterministic numerical calculations?** A wrong number with a citation attached is worse than no number.
  Language models never perform arithmetic in MFA. Python and SQL compute every figure, and model output may only
  reference values that code produced and re-checks.
- **Why evidence verification and fallback mechanisms?** Verification turns "the model said so" into a check that
  passes or fails. When an AI answer fails, the planner still gets the rule-based investigation, so the workflow never
  depends on the model behaving.
- **Why human approval?** The cost of a forecast change lands on inventory and service. Approval tiers scale
  oversight with the size of the change. Named approvers and reason codes let the team check later whether changes
  helped.
- **Why Excel integration?** Planners already work in Excel. Approvals in a workbook they know, with an all-or-nothing
  import back into the planning database, fit an existing review process instead of adding a new tool.
- **Why separate operational and experimental AI capabilities?** A capability that has not passed its pre-registered
  evaluation should not drive decisions. The default path is deterministic. AI results appear only as recorded, verified
  runs, and experimental arms stay out of the release until their evidence is published.
- **Deliberately analyst-scale.** DuckDB views instead of a knowledge graph, a Python pipeline instead of an
  orchestrator agent, and no web services or database servers. The design follows the patterns of commercial planning
  suites (a governed data layer, algorithms for the math, agents that propose, a planner who approves) without
  claiming parity with them.

## Tech Stack

In the order data moves from point-of-sale records to a planner decision:

| Layer | Choice |
|---|---|
| Data source | M5 Forecasting (Walmart POS, Kaggle); FreshRetailNet-50K (Hugging Face) for the investigation benchmark |
| Storage and query | DuckDB (read-only governed views); `sqlglot` for SQL allow-listing |
| Data contracts | pandera |
| Statistical baselines | `statsforecast` (AutoETS, Croston, TSB) |
| Machine learning | LightGBM (Tweedie mean, P10/P90 quantiles); conformalized quantile calibration |
| AI agents | Anthropic Claude (`claude-haiku-5-5`, `claude-sonnet-5-5`) via the Messages API with pydantic schemas |
| Governance | Policy-as-code (YAML), hash-chained JSONL audit log |
| Planner outputs | openpyxl (Excel workbook), ReportLab (S&OP PDF), flat Power BI dataset |
| Workspace | Streamlit and Altair; Planning Copilot with deterministic tools |
| Tracking | Run manifests with data, config and prompt hashes; MLflow (local file store); LLM cost ledger |
| Quality | pytest, hypothesis, ruff, mypy (strict), pre-commit, GitHub Actions |
| Environment | Python 3.11, uv with a lockfile |

## Getting Started

**Workspace only** (no download, no API key). Runs the SYNTHETIC demonstration package and the recorded benchmark
investigations:

```bash
git clone https://github.com/farcypeer46/MFA-Demand-Planning-Intelligence.git
cd MFA-Demand-Planning-Intelligence/ui
uv venv .venv --python 3.11
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/streamlit run app.py --server.address localhost     # http://localhost:8501
```

**Offline verification** (no network, no API key):

```bash
uv sync --all-extras --frozen     # environment from uv.lock
make lint typecheck               # ruff and strict mypy
make test                         # backend test suite
make demo-synthetic               # full pipeline on SYNTHETIC data in runs/_synthetic_demo
make ci                           # lint, types, tests with coverage, coverage floors, eval regression
```

**Rebuild the SYNTHETIC demonstration package** (no M5 download; FreshRetailNet rows are added only when its
benchmark database is present):

```bash
make demo-package    # synthetic run, rule-based investigations, Track B scenario and UI exports in runs/_synthetic_package
cd ui && .venv/bin/python scripts/build_data_package.py --export <synthetic export> \
    --trackb-run <synthetic Track B run> --out demo_bundle_synthetic
```

**Full pipeline on real M5 data** (Kaggle account; accept the M5 competition rules once):

```bash
make data          # download M5 and build data/processed/mfa.duckdb
make dev-data      # isolated development database (weeks <= 264)
make phase2-dev    # registered forecast experiments
make cycle         # draft plan, planner workbook, S&OP summary and exports
make export-ui     # read-only files for the workspace
```

| Requirement | Detail |
|---|---|
| Operating system | macOS or Linux (Windows through WSL2); CI runs on Ubuntu |
| Python and environment | Python 3.11 only; [uv](https://docs.astral.sh/uv/) (release validation used uv 0.11.28) |
| Disk | Measured on the validation machine: about 1.3 GB for the two environments (0.76 GB backend, 0.57 GB workspace); about 1.4 GB more for M5 data (0.4 GB download, 0.9 GB processed) |
| Optional | Kaggle token (M5); Anthropic API key (live agents or live Copilot only, in `.env`, never committed) |

All thresholds and business rules live in `config/`. Expected outputs, the optional FreshRetailNet benchmark and
troubleshooting are in [docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md) and the handbook runbook. What this repository
distributes, and what you must download yourself, is in [docs/DATA_DISTRIBUTION.md](docs/DATA_DISTRIBUTION.md).

## Project Structure

```
MFA-Demand-Planning-Intelligence/
├── mfa/                          # backend package (Python 3.11)
│   ├── ingestion/                # M5 download, hygiene, stockout estimates, promotion flags, source adapters
│   ├── data_contracts/           # pandera schemas for every layer boundary
│   ├── feature_engineering/      # origin-safe features (no data after the forecast origin)
│   ├── demand_forecasting/       # segmentation, baselines, LightGBM, conformal intervals, backtest, metrics
│   ├── inventory_simulation/     # safety stock and (R, S) policy simulation (SIMULATED)
│   ├── investigation/            # evidence tools, rule-based arms, agent loop, verifier, cards, replay
│   ├── ai_agents/                # LLM client with cost ledger and budget stop; Signal and Root-Cause agents; prompts/
│   ├── governance_controls/      # policy gate, SQL guard, citation and quote checks, audit hash chain
│   ├── planning_outputs/         # cycle, planning database, approvals, workbook, S&OP summary, UI export
│   └── model_validation/         # evaluation harness, injected cases, red-team suite
├── ui/                           # Streamlit workspace (separate environment, read-only)
│   ├── copilot/                  # Planning Copilot: interpretation, deterministic tools, verification, spend checks
│   └── demo_bundle/              # SYNTHETIC demonstration package (hash-verified)
├── config/                       # thresholds and business rules (YAML)
├── tests/                        # unit, integration, governance, investigation, 50 business scenarios
├── docs/                         # handbook, pre-registered evaluation plans, architecture, model card, evidence
├── reports/                      # generated evaluation reports, cost ledger
├── data/signals/real/            # public retailer announcements as original summaries with source URLs
└── launchers/                    # double-click planner menu (macOS, Windows)
```

## Deployment & Scaling

The workspace can be deployed to **Streamlit Community Cloud** from this repository: main file `ui/app.py`, Python 3.11,
dependencies from `ui/requirements.txt`, and **Secrets left empty**. With no secrets the app runs offline and makes no
paid calls. It is read-only and never runs the backend pipeline. Step-by-step settings and the checks to run after
deployment are in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). This repository does not maintain a hosted instance.

### Scaling path

MFA runs at analyst scale: one laptop and one DuckDB file. The interfaces were chosen so
that each layer could be replaced at larger scale. None of the production column is implemented.

| Layer | This repository | Production path |
|---|---|---|
| Source data | M5 download through one adapter | One adapter per source (ERP / IBP exports, retailer POS feeds) behind the same contract |
| Storage | DuckDB file with governed views | Cloud warehouse with the same view layer and access control |
| Forecasting | Laptop LightGBM, retrained every 8 weeks | Scheduled training jobs; the same backtest and champion rule |
| Orchestration | `make cycle` | A scheduler running the same fixed step order |
| Approvals | Excel workbook, self-declared approver names | Identity-backed approval in the planning system of record |
| Workspace | Streamlit, offline Copilot | Same read-only contract behind single sign-on |

**What stays the same at any scale:** numbers computed by code, never by a model; every citation re-checked; the
rule-based fallback; tiered human approval; and rolling-origin evaluation against baselines.

## Limitations & Roadmap

- **No unseen-data or production evidence for the current method.** All current forecast results come from the
  development window. Roadmap: a pilot with a planning team on new weeks, the only way to measure unseen accuracy,
  planner time and adoption.
- **AI investigation is not validated by people.** The final pilot failed; the later registered run met its automated
  verification bar exactly (48 of 60), and its advantage over the fixed-evidence agent is not established. The
  rule-based investigator is the default. Roadmap: human labels for the 27-case investigation workbook, then a blinded rule-based vs AI comparison.
- **Most alerts are not predictive.** 79% of item-regions are flagged, and the tracking-signal alert performs close to
  random. Roadmap: recalibrate the exception rules through a registered test on new weeks.
- **Small margin over AutoETS** (0.30 WAPE points; no significance claim).
- **Dollar figures are a proxy** (units × regular retail price), not margin, lost sales or savings. **Inventory
  outcomes are SIMULATED**: M5 has no inventory records, so stockouts are inferred from zero-sales runs.
- **Not possible with public data:** OTIF (no shipments or orders), product transitions (no successor mapping), real
  planner overrides. The NPI launch-curve fallback is not implemented. New items are reported as a separate segment.
- **The Copilot's checks are lexical.** A claim worded outside the patterns is not detected. The backend budget check
  counts only the project ledger, not Copilot spend; the Copilot's own check counts both.
- **No login or access control;** approver names are self-declared. The UI pins only its direct dependencies.
- **Individual M5 observations are not redistributed.** The public demonstration package uses SYNTHETIC planning data. M5
  results are aggregate figures, regenerable after downloading M5 yourself
  ([data distribution](docs/DATA_DISTRIBUTION.md)).

---

## About

**Salman Farcy**<br>
M.S. in Data Science Candidate<br>
University of Maryland, College Park<br>
GitHub: [@farcypeer46](https://github.com/farcypeer46)

The author framed the problem, wrote the pre-registered evaluation plan, the review gates and every decision record,
and checked the results. Code and first drafts of documentation were written with Claude Code under the author's
direction. The handbook section "What Claude Code built vs. what I designed and checked" lists which parts and how
they were checked.

**Data.** M5 Forecasting – Accuracy (University of Nicosia, MOFC, Walmart; Kaggle competition rules, not
redistributed). FreshRetailNet-50K (Dingdong-Inc, CC BY 4.0).

**References.** Makridakis, Spiliotis & Assimakopoulos (2022), *M5 accuracy competition*, IJF 38(4) · Wang et al.
(2025), *FreshRetailNet-50K*, arXiv:2505.16319 · Syntetos, Boylan & Croston (2005), *On the categorization of demand
patterns*, JORS 56(5) · Ke et al. (2017), *LightGBM*, NeurIPS 30 · Romano, Patterson & Candès (2019), *Conformalized
quantile regression*, NeurIPS 32 · Nixtla, [statsforecast](https://github.com/Nixtla/statsforecast).

**License.** No license has been granted yet. Until a `LICENSE` file is added, all rights are reserved. Dataset
terms apply independently of any code license. Security reports: [SECURITY.md](SECURITY.md).
