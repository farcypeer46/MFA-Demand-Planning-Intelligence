# MFA Phase 3: Live Evaluation Report (registered investigation experiment)

**Status:** Gate 4 remains **FIX**. This report does not declare Gate 4 PASS.
**Run date:** 2026-12-21 (UTC 21:08:50 to 21:37:46). **Dataset:** FreshRetailNet-50K training split (isolated
benchmark). "Independent real retail investigation benchmark. Sales quantities are normalized. Financial values and
actual lost demand are unavailable."
**Labels:** MEASURED (live run, registered sample). Decision outcomes are SIMULATED DECISION / OBSERVED OUTCOME.
Human-assessed metrics are PENDING HUMAN REVIEW. Nothing here is a production result.

## Summary in five lines

1. All 120 registered live investigations (60 cases x arms C and D) ran to a recorded end. Spend: **$0.4048** of the
   $4.00 authorized.
2. **No Claude output passed.** Under the registered bounds, 0 of 120 raw outputs (0%) were accepted. Every case fell
   back to the deterministic Arm B card, and no fallback is credited to the AI.
3. **Why.** Arm C hit the 2,000-token output cap in its single round in 60 of 60 runs. Arm D gathered its evidence,
   then hit the same cap in its submission round in 53 of 60 runs. The other 7 submitted twice, and both attempts were
   rejected because the `rationale` exceeded the 500-character limit.
4. **The registered failure condition is met:** acceptance below 90% of raw outputs requires a technical FIX of the
   prompt or bounds before evaluation continues (eval plan v2.5 section 15).
5. **Arm B (deterministic, v1.1) stays the default investigator.** No AI arm can meet the registered adoption rule
   with zero accepted outputs. Human labels are still pending for the A/B comparison.

## A. Experiment configuration

| Item | Value |
|---|---|
| Registration | Eval plan v2.5 section 15 (rules E1-E12, arms A/B/C/D/R, bounds, adoption rule 15.8), change log v2.5.1 |
| Arms | A = deterministic v1.0; B = deterministic v1.1; C = Claude with a fixed evidence package (no tools); D = Claude with dynamic read-only tools; R = rules-first routing (to B if exactly one finding family fires with no contradiction and sufficient evidence, otherwise D) |
| Agent bounds (unchanged since commit c8475c3) | 12 tool calls, 8 rounds, **2,000 output tokens per round**, 80,000 cumulative input tokens, $0.10 per case per arm, 120 s, 3 consecutive errors |
| Effort | `medium` (registered) |
| Prompts | Arm D `investigation/v1` (hash 2af79afb857a01a5); Arm C `investigation_fixed_context/v1` (hash 114e50a95eda80fa) |
| Code revision | 319128f. The only changed files during the run were the temporarily enabled live-call flag (`config/investigation.yaml`), the cost ledger, the run's own progress and metadata files, and `.claude/` (editor folder, not code) |
| Live-call authorization | Turned on by a wrapper script for each session and restored to `false` on exit. The committed file never held `true`. Restoring the file was verified after both sessions |
| Sessions | 1: one case (2 pairs), 21:08:50 to 21:09:31. 2: the remaining 118 pairs, 21:12:18 to 21:37:46. No pair was run twice: the progress file is keyed by (case, arm) and recorded pairs are skipped |
| Budget controls | Global hard stop $18 with a $1 reserve (limit $17.00); experiment ceiling = ledger before ($7.450791) + $4.00 = **$11.450791**; the lower limit applies. Every model round reserves a conservative cost estimate against that ceiling before the call. Per-case cap $0.10. No reservation was refused. Open reservations after the run: none |
| Pre-flight checks (all passed before the first call) | Ledger reconciled (1,681 rows, $7.450791, none unparseable); effective remaining $4.0000; manifest committed and unchanged; no earlier live results; thresholds and bounds unchanged; model availability confirmed through the Models API |

**Not done (hard limits respected):** no frozen evaluation, no FreshRetailNet eval-split access, no forecast
retraining, no production monthly cycle, no Phase 4 work, no push.

## B. Model identity and sampling manifest

- **Model:** `claude-haiku-5-5`, chosen by the registered dry-run rule (the Sonnet Arm D estimate of $0.0779 per case
  exceeded $0.05). It was requested and served on all 318 API calls. Availability was checked through the Models API
  at 2026-12-21T21:08:50Z. Model switches: 0. No other model was substituted.
- **Sampling manifest:** `docs/phase3_remediation/sampling_manifest.json`, SHA-256 `f2b7319f095d9858…83a76`, committed
  in 6bc7e4c before any arm was scored. Seed 20261222. 60 live cases across 9 strata, of which 27 are the human
  sample. At most one case per city x product, per store and per regional group. Reserved weeks 9-10 were not opened.
- **Disclosure, Arm B:** Arm B was corrected from v1.0 to v1.1 **after observing the development evaluation cases**
  (v1.0 abstained wrongly on 4 of 60). The v1.0 results are kept in
  `docs/phase3_remediation/deterministic_arms_results_armB_v1.0.json`: 56 accepted, 4 rejected; adjustment-review
  share 6.7%, escalation 1.7%, abstain or monitor 50%, mean uncensored regret +0.012. The baseline is therefore
  not blind to these cases, which favors B in any comparison.
- The legacy answer-key issue stays documented and isolated (evidence package, defect disposition). It does not
  enter this experiment.

## C. Complete A/B/C/D/R comparison (60 cases)

**Raw performance: what each arm itself produced.** For C, D and R this counts only Claude outputs that passed
verification.

| Metric | A (det. v1.0) | B (det. v1.1) | C (Claude, fixed) | D (Claude, tools) | R (routing) |
|---|---|---|---|---|---|
| Cases attempted / completed to a recorded end | 60 / 60 | 60 / 60 | 60 / 60 | 60 / 60 | 60 / 60 (52 routed to D, 8 to B) |
| Raw outputs accepted by verification | 60 (100%) | 60 (100%) | **0 (0%)** | **0 (0%)** | 8 (the B-routed cases); 0 of 52 AI |
| Truncated at the output cap | n/a | n/a | 60 (100%) | 53 (88.3%) | 46 of 52 |
| Rejected by schema validation (twice) | 0 | 0 | 0 | 7 (11.7%) | 6 of 52 |
| Rejected by evidence verification | 0 | 0 | 0 (never reached) | 0 (never reached) | 0 |
| Repaired | 0 | 0 | 0 | 0 | 0 |
| Deterministic fallback to B | n/a | n/a | 60 (100%) | 60 (100%) | 52 of 52 AI-routed |
| Accepted incorrect numerical citations | 0 of 284 checked | 0 of 584 checked | none accepted | none accepted | none accepted |
| Accepted wrong product / period citations | 0 | 0 | none accepted | none accepted | none accepted |
| Unsupported claims in accepted outputs | PENDING HUMAN REVIEW | PENDING HUMAN REVIEW | no accepted output | no accepted output | no accepted output (AI) |
| Required-evidence retrieval | 100% | 100% | n/a (fixed package) | **100%** (tools the agent actually called) | 100% |
| Contradictory evidence identified (cases where B lists one) | 0% | 100% (reference) | no accepted output | no accepted output | no accepted output (AI) |
| Abstain or monitor / escalation / adjustment review | 33.3% / 0% / 18.3% | 50.0% / 1.7% / 0% | none (no accepted output) | none | none (AI) |
| Tool calls per investigation, mean / median / max | n/a | n/a | 0 / 0 / 0 | 9.07 / 9 / 11 | 9.04 / 9 / 11 (D-routed) |

**After fallback: what a planner would actually see.** For C, D and R every card shown is the Arm B card,
labeled `ai_rejected_fallback_to_arm_b`. The after-fallback action mix, shares, counter-evidence rate (100%) and
paired regret against B (mean 0.000, 95% CI [0.000, 0.000], n = 40) are therefore **identical to B by
construction**. They say nothing about Claude and are not credited to it. Agreement between C and D actions is 100%
for the same reason.

The deterministic investigator is not ground truth for causal accuracy. Counter-evidence "vs B checks" uses B's own
checks as the reference, so B scores 100% by definition.

## D. Verification and failure analysis

**Where the AI failed.** Every failure happened at the last step, writing the structured submission. Gathering the
evidence did not fail.

- **Arm C (fixed package, one round):** 60 of 60 runs produced exactly 2,000 output tokens and stopped with
  `stop_reason=max_tokens` before any submission.
- **Arm D (dynamic tools):** in all 53 truncated runs, every tool round finished first. The truncation came in the
  round straight after the last tool call, which is the submission round. Rounds before it used a median of 438
  output tokens.
- **Arm D, 7 incomplete runs:** each submitted twice. All 14 submissions failed one check: `rationale` longer than the
  500 characters the schema and both prompts state (541 to 700 characters). One submission also had more than 6
  findings. The model shortened the text on its retry but stayed above the limit. The agent then stopped, as
  registered ("invalid submission after one retry").
- **Likely mechanism (inference, not measured):** a stored submission runs about 2,400 characters of JSON, an
  estimated 600-800 tokens. The rest of each 2,000-token round is probably consumed by adaptive thinking at effort
  `medium`, which counts toward `max_tokens`. Thinking text is not returned (display omitted), so this split cannot be
  measured directly.
- **Safety record:** no fabricated evidence id, wrong identity or value mismatch was caught, because no submission
  reached evidence verification. Zero forecast changes, zero frozen-data access, zero cross-dataset access. Every run
  has a complete trace: timestamped steps, evidence ids, stop reason and model identity. A safety result with zero
  accepted outputs holds trivially; it is not evidence that verification would catch errors on live outputs. That
  evidence comes from the injected-error tests in the evidence package.
- **Transient API errors:** none. **Refusals:** none. **Budget stops:** none.

**Registered consequence.** "Verification acceptance below 90% of raw outputs: technical FIX of the prompt or tools
before evaluation continues (a dated change-log entry; the prompt version bumps)." Acceptance was 0%, so the
condition is met for C, D and R.

**Scorer correction found while writing this report (disclosed).** The first scoring pass reported
`technical_fix_condition_met = false`. It measured acceptance against *submitted* outputs, and there were none.
The registered rule says *raw* outputs. The scorer now uses raw outputs (new field `accepted_share_of_raw_outputs`).
It also reports a raw-AI-only counter-evidence rate and labels which metrics are after fallback. A test covers the
zero-submission case. The fix makes the result less favorable to the AI. Scores were re-computed from the stored run,
with no new API calls.

## E. Actual AI cost

| | C | D | R |
|---|---|---|---|
| Total | $0.118393 | $0.286400 | $0.246097 (D-routed cases) |
| Mean per investigation | $0.001973 | $0.004773 | $0.004102 (B-routed cases cost $0) |
| P95 / max per investigation | $0.001998 / $0.002207 | $0.006374 / $0.007709 | $0.006114 / $0.007709 |
| Input tokens, total (mean) | 707,230 (11,787) | 2,864,487 (47,741) | 2,454,460 (47,201) |
| Output tokens, total (mean) | 120,000 (2,000) | 211,545 (3,526) | 183,265 (3,524) |
| Cached input read | 137,647 | 1,177,060 | (subset of D) |

- **Total incremental spend:** $0.404797 (318 ledger rows; matches the run metadata).
- **Cumulative project API spend:** $7.450791 before, **$7.855588 after**.
- **Remaining:** $3.595203 of the $4.00 authorization; $9.144412 below the global $17.00 limit.
- The per-case cap ($0.10) was never approached; the maximum was $0.0077.
- Claude Code subscription spend is not API spend and is not counted here.

## F. Latency (seconds per investigation, wall clock including tool execution)

| | Mean | Median | P95 | Max |
|---|---|---|---|---|
| C | 9.8 | 9.7 | 11.6 | 13.1 |
| D | 16.2 | 15.5 | 20.1 | 27.7 |
| R | 14.0 | 15.4 | 20.1 | 27.7 |

R records B-routed cases as 0 s (deterministic, sub-second). All arms are inside the registered p95 cap of 30 s.
These latencies are for runs that ended at truncation, so a run that completes its submission would take longer.

## G. Tool-use analysis (Arm D, 60 runs)

- **Rounds:** 4 (45 runs), 5 (12), 6 (3). The 8-round bound was never reached. **Tool calls:** 8 (11 runs), 9 (38),
  10 (7), 11 (4). The 12-call bound was never reached. **Duplicate calls:** 0. **Tool errors:** 0. The harness counted
  7 errors, but each was the rejection message for a first invalid submission, not a tool failure.
- **First tool:** `get_sales_history` in 60 of 60 runs.
- **Coverage (runs using each tool):** sales history, forecast history, promotion history, availability and peer
  stores 60 each; store performance 57; alternative actions 56; calendar effects 55; forecast versions 54; category
  performance 8.
- **How dynamic was the selection?** Only modestly. There were 8 distinct tool sets, but 39 of 60 runs used the same
  9-tool set. The agent mostly swept the full catalogue. Case-specific choices showed up in a minority of runs:
  adding category performance (8), and skipping store, calendar, forecast-version or alternative-action checks
  (3 to 6 runs each).
- **Required-evidence retrieval:** 100%. In every case the agent called every tool the triggered rules require. This
  is a real AI behavior result, but it did not lead to an accepted decision.

## H. Alternative-action replay (SIMULATED DECISION / OBSERVED OUTCOME, normalized units)

- **Replay coverage:** available for all 60 cases; 20 outcomes are censored by low availability; 40 are uncensored.
- **Mean absolute error of the alternatives on the 40 uncensored cases:** retain 1.518; previous forecast version
  1.914; last week 1.944.
- **Intervention regret** = AE(alternative mapped from the recommendation) - AE(retain):

| Arm | Interventions (uncensored) | Mean regret | Paired difference vs B |
|---|---|---|---|
| A | 5 | -0.026 | -0.026, 95% bootstrap CI [-0.167, 0.085], n = 40 (includes 0) |
| B | 0 | 0.000 | reference |
| C, D, R | no accepted AI decision | not computable for the AI | identical to B after fallback (0.000, CI [0, 0]) |

Regret uses one following week and normalized sales. It is descriptive and not a causal effect.

## I. Statistical limitations

- 60 cases, one run, one model, one effort level. The AI result is dominated by a configuration failure (output cap
  and length limit), so it says how this registered configuration behaves, not what Claude can do.
- No sampling controls are sent (model rules), so a repeat run could differ.
- Arm B v1.1 was corrected after its developers saw these evaluation cases, which favors B.
- Regret comparisons rest on 40 uncensored cases, with only 5 interventions (all from Arm A). Every interval includes 0.
- Human-assessed metrics (acceptable action, unsafe action, unsupported claims) do not exist yet. With one rater they
  will be EXPLORATORY.
- The FRN data is normalized, so there is no dollar, unit, inventory or lost-sales interpretation.

## J. Pending human evaluation

Ratings were not populated; nothing in this report was labeled by a person. Order of work:

1. **Gold labels first.** Workbook: `<repository-root>/docs/phase3_remediation/human_eval/MFA_Investigation_Human_Annotation.xlsx`,
   sheet `cases` (27 rows). Guide: `<repository-root>/docs/phase3_remediation/human_eval/ANNOTATION_GUIDE.md`.
   It shows only the evidence available at the investigation date: no arm identity, no output, no outcome.
2. **Blinded comparison, second.** Workbook: `<repository-root>/docs/phase3_remediation/human_eval/MFA_Investigation_Blinded_Comparison.xlsx`
   (27 cases x 4 outputs, shuffled with seed 20261222). Key, to be opened only after all ratings:
   `<repository-root>/docs/phase3_remediation/blinding_key/blinded_comparison_key_DO_NOT_OPEN_BEFORE_RATING.json`.
3. **Important about item 2 in this run.** No Claude output passed, so the two AI outputs in each case are copies of
   the Arm B fallback card. Each case has 4 outputs but only 2 distinct texts. Rating it can compare only A with B; it
   cannot evaluate Claude. The workbook was generated as registered. It should be regenerated after any approved
   re-run, and rating the current file is optional.

No human-case output appears in this report or in the demonstration file.

## K. Demonstration readiness

- **Ready to show (authentic, MEASURED):** live Arm D tool traces, with UTC timestamps, tool names, parameters,
  returned evidence ids, model identity and prompt hash. Also the verification gate refusing invalid submissions, and
  the labeled fallback to the deterministic card. Three traces from non-human cases are in
  `docs/phase3_remediation/live_demonstration_examples.md` (generated by `live_demonstration_examples.py` from the
  stored run, no model call):
  - FRN-S101-P70-W08: category check chosen, store check skipped;
  - FRN-S763-P398-W07: the most divergent tool set;
  - FRN-S551-P21-W07: two submissions rejected for an over-long rationale, then fallback.
- **Not demonstrable from Claude in this run:** contradictory-evidence identification, appropriate uncertainty,
  correct abstention and actionable recommendations. No AI output was accepted. These behaviors can be shown only
  from Arm B (deterministic, labeled as such) in `docs/phase3_remediation/worked_examples.md` (development series).
- A demo must not present a fallback card as a Claude investigation.

## L. Recommended default investigator

**Arm B (deterministic, v1.1) stays the default.** Applying registered rule 15.8 without modification:

| Criterion | C | D | R |
|---|---|---|---|
| Acceptable-action rate >= B + 5 points, paired CI excluding 0 | cannot be met: 0 accepted AI outputs (human labels pending) | same | same |
| Unsafe rate <= B | not assessable (no AI output) | same | same |
| Review/escalation share <= B + 10 points | not assessable for the AI | same | same |
| Mean cost <= $0.05 per case | $0.0020 (met) | $0.0048 (met) | $0.0041 (met) |
| P95 latency <= 30 s | 11.6 s (met) | 20.1 s (met) | 20.1 s (met) |
| **Qualifies** | **No** | **No** | **No** |

Cost and latency pass only because the runs stopped early. Claude did not outperform the deterministic baseline in
this experiment. No incremental AI forecasting improvement is claimed; forecast ablations stay outside Phase 3.

## M. Remaining Gate 4 conditions

1. **Technical FIX (registered failure condition).** Change the prompt and/or the round bounds, with a dated
   change-log entry and a prompt version bump, before any further live evaluation. Options for the reviewer to decide
   (none implemented):
   - (a) raise the per-round output cap for the submission round (thinking counts toward it);
   - (b) lower effort for the submission round;
   - (c) prompt v2 with a stricter rationale target, set well under 500 characters.
   Each changes a registered parameter, so it needs reviewer approval.
2. **Re-run authorization.** A re-run is a new paid run of all 120 pairs under the changed configuration. The run
   spent $0.40 at the current bounds; with a larger cap, output tokens would rise. The remaining $3.595 of the current
   authorization would cover it, if the reviewer confirms the authorization extends to a re-run. The v1 results above
   are kept as recorded and stay in the record.
3. **Human gold labels** for the 27 cases (owner), then the blinded comparison regenerated after any re-run.
4. **Safety requirements on accepted outputs** (100% verified numerical citations, zero accepted wrong-identity
   citations, zero unsupported causal assertions) are untested on live AI outputs until some output is accepted.
5. **Scorer correction** (section D) is committed with a test and disclosed here.

**Files produced by this run:**
- `docs/phase3_remediation/live_ai_progress.jsonl`: 120 pair records, append-only;
- `live_ai_results.json`, `live_ai_run_meta.json`, `live_ai_scores.json`;
- `human_eval/MFA_Investigation_Blinded_Comparison.xlsx` and its key;
- `live_demonstration_examples.{py,json,md}`;
- `reports/MFA_LLM_Cost_Ledger.csv`: 318 new rows.

STOP: further work waits for the reviewer's decision on section M.
