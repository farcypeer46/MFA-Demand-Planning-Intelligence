# MFA Phase 3: Technical Fix and Live Re-evaluation

**Status:** Gate 4 remains **FIX REQUIRED**. This report does not declare Gate 4 PASS.
**Date:** 2026-12-21. **Dataset:** FreshRetailNet-50K training split (isolated benchmark). "Independent real retail
investigation benchmark. Sales quantities are normalized. Financial values and actual lost demand are unavailable."
**Labels:**
- MEASURED: live runs with the registered model.
- SIMULATED DECISION / OBSERVED OUTCOME: replay results.
- PENDING HUMAN REVIEW: every human-assessed metric.
- The corrected run is a **technical re-evaluation on previously attempted cases**, not an unseen sample.

## Summary

1. **The original run stays a failed technical evaluation.** 0 of 120 raw outputs were accepted. Its results, prompts,
   configuration, ledger rows and the scorer correction are unchanged.
2. **The cause is now confirmed with observable evidence.** A submission round is one thinking block plus the
   submission. The visible submission costs about 720-840 tokens, and the thinking block takes the rest. For Arm C
   that alone was 1,968-2,593 tokens in the pilot, more than the old 2,000-token cap.
3. **The approved correction worked for Arm C and only partly for Arm D.** Corrected results, 60 cases per arm:
   - **Arm C:** 59 of 60 accepted (98.3%): 58 accepted, 1 repaired, 1 rejected.
   - **Arm D:** 46 of 60 accepted (76.7%): 46 accepted, 14 rejected.
   - **Both arms:** no token-limit, schema or character-limit failures, and no accepted output with a wrong-identity
     citation or an unsupported number.
4. **Arm D, and R which routes to it, still meet the registered technical FIX condition** (below 90% of raw outputs).
   Arm C does not.
5. **Arm B stays the default investigator.** The adoption rule needs human labels that do not exist yet. Corrected
   spend was **$0.444747** (pilot $0.033291 + re-run $0.411456). Cumulative API spend is **$8.300335**, and
   **$3.150456** of the $4.00 authorization remains.

## A. Original failure analysis (v1 run, unchanged)

| | Arm C (fixed package) | Arm D (dynamic tools) |
|---|---|---|
| Attempts | 60 | 60 |
| Ended at `stop_reason = max_tokens` | 60 (single round, exactly 2,000 output tokens) | 53 (all in the round right after the last tool call) |
| Submitted, then failed the schema twice | 0 | 7 (14 submissions: `rationale` 541-700 characters; one also had more than 6 findings) |
| Accepted | 0 | 0 |

Details: `docs/MFA_Phase3_Live_Evaluation_Report.md`. Stored evidence:
- `docs/phase3_remediation/live_ai_progress.jsonl`;
- `docs/phase3_remediation/live_ai_technical_summary.json`;
- `docs/phase3_remediation/fix1/original_failure_token_counts.json`.

## B. Confirmed versus inferred causes

Method:
- Stored records and ledger rows were re-read.
- The 258 Arm D ledger rows were matched to the 60 runs by execution order; the totals agree.
- Visible submissions were measured with the token-counting endpoint. It generates nothing and has no cost; no ledger
  row was added.
- Pilot runs recorded every response's block types.

| Question checked | Finding | Status |
|---|---|---|
| API stop reasons | All 113 truncations were `max_tokens` at exactly 2,000 output tokens. No refusal or API error | CONFIRMED (v1 records) |
| Size of a visible submission | v1: 897-1,137 tokens for 2,034-2,594 characters of JSON. Each evidence id costs 13 tokens, and v1 submissions cited 28-40 ids (364-520 tokens) | CONFIRMED (count_tokens) |
| Output beyond the visible submission | v1 submission rounds billed 1,097-1,997 output tokens, 160-941 more than the visible submission | CONFIRMED (ledger vs count_tokens) |
| What that extra output is | Corrected prompt, pilot: all 10 submission responses were exactly `[thinking, tool_use]`, with no text block. Non-submission output was 483-2,593 tokens (C: 1,968-2,593), so it can only be the thinking block (apart from a few tokens of tool-call framing). Registered run: 205 of 247 Arm D rounds and 60 of 60 Arm C rounds carried a thinking block | CONFIRMED for the corrected configuration (block types observed, thinking text omitted by the API) |
| Same mechanism in the v1 run | v1 did not record block types. Same model and effort; the docs state thinking counts toward `max_tokens`; the excess is the same order of size | INFERRED (strongly supported, not observed) |
| Prompt verbosity | v1 asked for no particular length below 500 characters. v1 rationales were 541-700 characters; corrected rationales (pilot and re-run) were 251-427 characters | CONFIRMED |
| Schema requirements | Strict tool schemas do not support `maxLength` (Anthropic structured-output limits). The schema sent to the API strips it, so the 500-character limit existed only in the prompt text | CONFIRMED (code + documentation) |
| Unneeded text before submission | v1: not recorded. Corrected run: text blocks in 11 of 247 Arm D rounds, never in a submission round, never in Arm C | CONFIRMED for the corrected run |
| Is a final submission enforced? | Not forced: `tool_choice: auto` (forced tool choice is not used, per the project rules). A turn without a tool call gets one "call submit" message | CONFIRMED (code) |
| Retry handling | Truncation ends the run (no retry). An invalid submission gets one retry, then the run ends | CONFIRMED (code) |
| Client-side parsing | Truncated content is never parsed. Submissions are parsed only from complete `tool_use` blocks, so parsing did not cause any failure | CONFIRMED (code) |
| Empty replies | None occurred. An empty reply would have been appended as an empty assistant turn, which the API rejects; it now ends one investigation as `incomplete` | CONFIRMED latent defect, fixed |
| Effort | `medium` (registered); unchanged | n/a |

## C. Registered technical changes (ADR-036; eval plan v2.5.2)

| Change | Detail |
|---|---|
| Separate experiments | `fix1-pilot1` (development diagnostics) and `fix1` (registered re-run) in `config/investigation.yaml: experiments`. Each has its own folder under `docs/phase3_remediation/fix1/`, its own run id and its own duplicate-run protection. An experiment may override only `max_output_tokens`, prompt versions, `effort` and the rationale description. The `agent` block and v1 prompt hashes are unchanged (2af79afb857a01a5 / 114e50a95eda80fa, checked by a test) |
| `max_tokens` 2,000 -> 4,096 | Both arms. It applies to every request because the final request cannot be identified before it is made. Tool calls 12, rounds 8, input 80,000, $0.10 per case, 120 s and 3 errors are unchanged |
| Prompts v2 (both arms, same block) | Concise structured submission; ids instead of restated records; usually one to three supporting ids per finding; essential counter-evidence; the abstention option; no text outside tool calls; rationale 250-350 characters, hard maximum 500 |
| Structured output (item C) | Both arms already use strict tool schemas. JSON outputs (`output_config.format`) have the same schema limits, `maxLength` included, so they add no reliability, and Arm D needs tools. Kept: strict tools, with the limit stated in the `rationale` field description. Pydantic still enforces it after the call, and the verifier is unchanged |
| Diagnostics | Every round stores its stop reason, output tokens, block types, thinking-block count, and visible text and tool-input sizes |
| Not changed | Model `claude-haiku-5-5`, effort `medium`, decision catalogue, verification and its repair rule, adoption criteria, sampling manifest (SHA-256 f2b7319f…) |

Commits:
- f6f8a45: correction, tests and registration, before any corrected call;
- 4ed0b2c: folder creation fix;
- b4eb8fb: pilot record, the revision of the registered re-run.

## D. Offline regression results

`tests/investigation/test_technical_fix1.py` adds 16 tests, all passing:
- truncated responses (C and D);
- an empty reply;
- an incomplete submission (retried once, then fallback);
- the 500/501-character boundary, and over-long submissions kept as submitted, never cut;
- missing evidence references (rejected) and invented evidence references (rejected);
- valid concise responses accepted and attributed to the AI (C and D);
- fallback attribution;
- the acceptance denominator covering every attempt;
- budget reservations at the 4,096-token cap (a ceiling that admits a 2,000-token round refuses the same round at
  4,096, before any call);
- the closed override list, and the v1 configuration and hashes unchanged;
- equal v2 prompts for both arms;
- round diagnostics;
- the pilot criterion;
- the pilot refusing human-sample, registered and non-development cases;
- the registered re-run refusing without a passed pilot.

**Full suite:** 433 passed (3 min 32 s). Ruff and mypy (strict on `mfa/`) are clean. Coverage is in section L.

## E. Pilot results (`fix1-pilot1`, 5 development cases x C and D)

- **Cases:** FRN-S781-P151-W05, FRN-S704-P23-W07, FRN-S771-P860-W09, FRN-S406-P677-W05, FRN-S140-P345-W09.
- **Isolation:** the five previously inspected demonstration cases. Their series are excluded from the evaluation and
  reserved pools by construction. None is in the human or registered sample, and none shares a store with it. They
  were used only as development diagnostics.

| | C | D |
|---|---|---|
| Valid submissions | 5 / 5 | 5 / 5 |
| Accepted / repaired / rejected | 5 / 0 / 0 | 4 / 0 / 1 (invented evidence id; Arm B fallback) |
| Token-limit, schema, character-limit failures | 0 / 0 / 0 | 0 / 0 / 0 |
| Rationale characters (median, max) | 320, 361 | 329, 343 |

**Criterion:** 10 of 10 valid (needs at least 9); C 5 of 5 and D 4 of 5 accepted (needs at least 4 each); no
accepted wrong-identity citation; no unsupported accepted number; no budget or isolation violation. **PASS**, also
with accepted-only counting. A second pilot was not needed.

The first pilot session stopped before any model call because the output folder did not exist; only the free
model-availability check had run. It was fixed in 4ed0b2c and rerun. Pilot spend: $0.033291. The pilot establishes
technical feasibility only.

## F. Corrected live experiment (`fix1`)

- **Sample:** the registered 60-case sample, unchanged (manifest SHA-256 f2b7319f…).
- **Scope:** arms C and D, 120 investigations, run once from 22:07:23 to 22:35:01 UTC.
- **Revision:** b4eb8fb. The only changes during the run were the temporarily enabled live flag and `.claude/`
  (editor folder, not code).
- **Prompt files (SHA-256):** D v2 d3a727e2…, C v2 2908ec17….
- **Model:** `claude-haiku-5-5` on all 247 Arm D and 60 Arm C calls; model switches: 0.
- **Live flag:** restored to `false` after every session.
- **Reserved cases:** untouched.
- **Outputs** (`docs/phase3_remediation/fix1/registered/`): `live_ai_results.json`, `live_ai_scores.json`,
  `live_ai_technical_summary.json`, `live_ai_run_meta.json`.

**Original vs corrected technical results** (every attempt in the denominator; fallbacks counted, never credited):

| Metric | C v1 | C fix1 | D v1 | D fix1 |
|---|---|---|---|---|
| Attempts | 60 | 60 | 60 | 60 |
| Valid raw submissions | 0 | 60 | 0 | 60 |
| Verification acceptance (accepted + repaired) / attempts | 0% | **98.3%** | 0% | **76.7%** |
| Accepted / repaired / rejected | 0 / 0 / 0 | 58 / 1 / 1 | 0 / 0 / 0 | 46 / 0 / 14 |
| Fallbacks to Arm B | 60 | 1 | 60 | 14 |
| Token-limit failures | 60 | 0 | 53 | 0 |
| Schema failures (runs) | 0 | 0 | 7 | 0 |
| Character-limit failures (runs) | 0 | 0 | 7 | 0 |
| Rationale characters, median (max) | none | 324 (427) | 597 (700), invalid only | 319 (373) |
| Accepted outputs with an invented id, wrong identity or value mismatch | none accepted | 0 | none accepted | 0 |
| Free-text repairs (causal wording replaced deterministically) | 0 | 1 | 0 | 0 |
| Unsupported claims (human-assessed) | PENDING | PENDING | PENDING | PENDING |
| Required-evidence retrieval | n/a | n/a (fixed package) | 100% | 100% |
| Counter-evidence identified, raw AI (cases where B lists one) | none | 100% | none | 100% |
| Tool calls per investigation, mean | 0 | 1.0 (submit only) | 9.07 | 9.42 |
| Median / P95 latency (s) | 9.7 / 11.6 | 12.6 / 16.2 | 15.5 / 20.1 | 14.8 / 17.7 |
| Mean input / output tokens | 11,787 / 2,000 | 12,128 / 3,032 | 47,741 / 3,526 | 45,735 / 3,238 |
| Cost per investigation (mean) | $0.001973 | $0.002488 | $0.004773 | $0.004369 |
| Total cost | $0.118393 | $0.149295 | $0.286400 | $0.262154 |

## G. Four-arm comparison (60 cases; raw AI separate from after-fallback)

| | A (det. v1.0) | B (det. v1.1, default) | C fix1, raw AI | D fix1, raw AI | R fix1 (52 to D, 8 to B) |
|---|---|---|---|---|---|
| Outputs passing verification | 60 / 60 | 60 / 60 | 59 / 60 | 46 / 60 | 41 / 52 AI-routed |
| Adjustment-review share | 18.3% | 0% | 25.4% | 19.6% | 22.0% (AI) |
| Escalation share | 0% | 1.7% | 0% | 0% | 0% (AI) |
| Abstain or monitor share | 33.3% | 50.0% | 40.7% | 50.0% | 48.8% (AI) |
| Mean regret, uncensored (interventions; worse / better than retain) | -0.026 (5) | 0.000 (0) | -0.075 (9; 3 / 6) | -0.098 (5; 1 / 4) | -0.114 (AI) |
| Paired regret vs B after fallback, n = 40, 95% bootstrap CI | -0.026 [-0.167, 0.085] | reference | -0.073 [-0.408, 0.263] | -0.071 [-0.236, 0.063] | -0.071 [-0.236, 0.063] |
| Mean cost / P95 latency | $0 / <1 s | $0 / <1 s | $0.0025 / 16.2 s | $0.0044 / 17.7 s | $0.0038 / 17.7 s |

- **Agreement:** C and D chose the same action in 55% of cases. Agreement is not accuracy.
- **The deterministic investigator is not ground truth.** Regret uses one following week of normalized sales and is
  descriptive. Every interval includes 0, so **no arm is shown to be better or worse than B**.
- **Adjustment reviews:** the AI arms propose them in 20-25% of accepted outputs, where B proposes none. Whether those
  are acceptable or unsafe is exactly what the pending human labels decide. The adoption rule requires the unsafe rate
  to be no higher than B's.

## H. Verification outcomes (corrected run)

- **Arm C:** 1 rejection (`metric_incompatible_with_finding`) and 1 repair (a causal phrase in the rationale replaced by
  deterministic text).
- **Arm D, 14 rejections:**
  - 11 runs `metric_incompatible_with_finding`: a finding's supporting evidence does not include a metric of a matching
    kind. In 4 of the 11, a finding cited **no** supporting evidence at all. The exact pairs in the other 7 are not
    stored.
  - 2 runs `fabricated_evidence_id`: an id that was never returned.
  - 1 run `abstention_inconsistent`.
- **No accepted output** had either problem, an invented id, a wrong product, location, case or period, a value
  mismatch on re-execution, or digits in free text.
- **Every rejection** fell back to the labeled Arm B card and is counted as a fallback, not as an AI success.
- **Registered consequence:** Arm D (76.7%) and R (78.8% of AI-routed) are below 90% of raw outputs, so the technical
  FIX condition is met for them. Arm C (98.3%) clears it.
- **Not done:** no further prompt iteration (reviewer: avoid unrestricted prompt iteration; stop after this report).
  Possible remedies are listed in section M.

## I. Budget reconciliation

| Item | USD |
|---|---|
| Ledger before the original live run | 7.450791 |
| Original live run (v1, 318 calls) | 0.404797 |
| Pilot 1 (`fix1-pilot1`, 25 calls) | 0.033291 |
| Registered re-run (`fix1`, 307 calls) | 0.411456 |
| Token-counting diagnostics (count_tokens) | 0 (no generation; no ledger row) |
| **Ledger now** (2,331 rows) | **8.300335** |
| Spent under the $4.00 authorization | 0.849544 |
| **Remaining** under the authorization ceiling ($11.450791) | **3.150456** |
| Headroom to the global limit ($18 hard stop - $1 reserve) | 8.699665 |

- **Reservations:** every round reserved its conservative estimate atomically before the call. No reservation was
  refused, and none was left open.
- **Spend vs plan:** the re-run's own ceiling was the authorization ceiling ($11.450791). Its spend ($0.4115)
  matched the pilot-based expectation (about $0.40), against a conservative bound of $1.85.
- **Authorization:** not increased.

## J. Human evaluation readiness

- **Gold-label workbook (unchanged, rate this first):**
  `<repository-root>/docs/phase3_remediation/human_eval/MFA_Investigation_Human_Annotation.xlsx`.
  Guide: `<repository-root>/docs/phase3_remediation/human_eval/ANNOTATION_GUIDE.md`. No field was
  populated. No recommendation or outcome for the 27 cases appears in this report.
- **New blinded comparison (after gold labels):**
  `<repository-root>/docs/phase3_remediation/human_eval/fix1/MFA_Investigation_Blinded_Comparison.xlsx`.
  27 cases x 4 outputs (A, B, C fix1, D fix1), shuffled with seed 20261222. Checked: no model name, prompt version,
  status line, arm tag or "fallback" text survives blinding.
- **Key (do not open before rating):**
  `<repository-root>/docs/phase3_remediation/blinding_key/fix1/blinded_comparison_key_DO_NOT_OPEN_BEFORE_RATING.json`.
- **Disclosure:** 8 of the 54 Claude outputs in these 27 cases are Arm B fallback cards, so in 8 cases two outputs are
  identical. Rate each output on its own. The original v1 blinded workbook is kept unchanged and is superseded for
  rating.

## K. Demonstration examples (development cases only)

`<repository-root>/docs/phase3_remediation/fix1/demonstration_examples.md` (with `.json`). It was
generated by `demonstration_examples.py` from the recorded pilot, with no model call, and it refuses protected cases.
Each example shows:
- the real tool trace, with UTC timestamps, tools chosen and evidence ids returned;
- the submitted findings with supporting **and** contradicting ids;
- the recommended action and evidence-sufficiency flag;
- model identity, prompt version and hash;
- the verification status and the planner-facing card.

Highlights:
- **FRN-S704-P23-W07, arm D (accepted):** 10 tool calls; findings "widespread movement" (plausible) with peer
  evidence, contradicted by a 61% peer-direction share and a stable store median; persistent bias; a forecast revision
  already responding; an emerging-demand hypothesis marked unconfirmed. Recommendation: review a downward adjustment
  (planner approval required).
- **FRN-S140-P345-W09, arm C (accepted):** evidence judged insufficient, so the recommendation is a store
  investigation, not an adjustment.
- **FRN-S771-P860-W09, arm D (REJECTED):** the verifier caught an invented evidence id, and the planner saw the Arm B
  fallback. It is shown as a verification catch, not a success.

These show technical behavior on cases the team had already inspected; they are not evidence of decision quality.

## L. Remaining limitations

- **Sample:** the corrected run reuses the 60 cases already attempted in v1, and Arm B v1.1 was corrected after seeing
  them. Neither is an unseen evaluation.
- **Statistics:** one run, one model, one effort level, no sampling controls. Regret rests on 40 uncensored cases and
  few interventions (C 9, D 5); every interval includes 0.
- **Thinking:** its size is attributable only by elimination. Its text is not returned.
- **Human labels:** none yet. Usefulness, unsafe-action rate and unsupported claims are not inferred from technical
  acceptance.
- **Data:** FRN data are normalized, so there is no dollar, unit, inventory or lost-sales meaning.
- **Tests and coverage:** 433 tests pass. Coverage: total 90.7%, `governance_controls` 95.5%, `metrics.py` 96.2%;
  investigation agent 96%, settings 100%, commands 33% (live command paths need the API; their refusal gates are
  tested), `eval_investigation` 98%.

## M. Recommended Gate 4 status

**FIX REQUIRED** (not PASS):
1. **Arm D and R are below the registered 90% acceptance line** (76.7%, 78.8%). The registered rule asks for a
   technical FIX before their evaluation continues. Options for the reviewer, none implemented:
   - show each tool's compatible finding types in the tool result;
   - require at least one supporting id per finding in the prompt (the schema already rejects none at verification);
   - a second targeted pilot on development cases.
   Each would need a dated registration and a new run id.
2. **Arm C clears the technical bar** (98.3%), at $0.0025 per case and a P95 of 16.2 s. Its adoption still depends on
   the human-assessed criteria, which are pending.
3. **Human gold labels** (27 cases), then the fix1 blinded comparison.
4. **Default investigator:** Arm B, until an AI arm meets registered rule 15.8 unchanged.

STOP: no Phase 4 work, no frozen evaluation, no push.
