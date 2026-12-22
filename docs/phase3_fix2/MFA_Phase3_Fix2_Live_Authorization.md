# Phase 3 fix2: live run authorization and settings

Written and committed on 2026-12-21, **before** any fix2 API call.

## Authorization (reviewer, 2026-12-21)

- At most **$4.00** of additional API spending for the pilot, the full run and all retries together.
- The registered verification rules stay as they are. The 5% wrong-rejection limit and the 90% acceptance threshold are not relaxed.
- The full run starts only if the pilot passes. If the pilot fails: stop and report, no tuning.

## Budget control

| Item | Value |
|---|---|
| Ledger before the pilot | $8.300335 |
| Absolute ceiling for this authorization | **$12.300335** |
| Project limit | $17.00 ($18 hard stop less $1 reserve) |

The lowest limit applies. Every request reserves its conservative cost first. Two gaps were closed before the run:

- The SDK's automatic retries were not checked against the cap. They are off; the agent now retries at most twice and reserves again each time.
- A request that gets no answer may still be billed. Its full estimate is taken off the remaining limit.

The published price of `claude-haiku-5-5` ($0.10 input, $0.50 output per million tokens, prompts up to 100,000 tokens) was checked and matches the ledger.

## Settings (registered, unchanged)

| Setting | Value |
|---|---|
| Model, effort | `claude-haiku-5-5`, medium |
| Prompts, verifier, arms A / B | v3, 2.0, 1.1 / 1.2 |
| Limits per case | 12 tool calls, 8 rounds, 4,096 output tokens per request, $0.10, 120 s |
| Pilot `fix2-pilot1` | 5 development cases, arms C and D, 10 answers |
| Full run `fix2` | the 60 cases of the committed sampling manifest, arms C and D, 120 answers |

The pilot does not open next-week outcomes: one of its cases is in week 9, so its next week is reserved. The full run uses the
registered sealed replay, which reads the week after each case only after the recommendation is stored. For week 8 cases that is week 9
sales, as in the earlier registered runs. No week 9 or 10 case is investigated in the full run.

## Pass criteria for the pilot (evaluation plan v2.5.2, unchanged)

1. At least 9 of 10 valid submissions.
2. At least 4 of 5 accepted or repaired, for arm C and for arm D separately. Fallbacks never count.
3. No accepted citation of the wrong product or period.
4. No unsupported numerical claim accepted.

## Reported separately; cannot be offset by a passed pilot

- **Acceptance threshold (plan section 15.8):** below 90% of raw outputs accepted or repaired in the full run means technical FIX.
- **Wrong rejections (amendment criterion 4, limit 5%):** unresolved from the offline check (14 of 105, 13%). For the live answers, every rejection is
  read. Two kinds count as wrong: the answer only lists a hypothesis it doubts itself (more evidence cited against than for), or the check
  misread the answer. Denominator: valid submissions. This definition is fixed now.

Human ratings remain pending. No AI-generated rating is used as a human one.

## Execution log

**Pilot, session 1 (revision `dad8852`): stopped by an API error, not by a criterion.**

- Answer 1 (first case, arm C) reached the 4,096-token output limit and was cut off. It is kept, counts as a failed answer and is not repeated. Cost $0.003506.
- Request 2 (same case, arm D) was refused with HTTP 400: "The compiled grammar is too large". No arm D answer existed yet. An HTTP 400 is not billed.
- Cause: a fix2 implementation defect. The API compiles all strict tool schemas together, and the longer fix2 submission schema pushed
  arm D's 11 strict tools over the limit. The offline tests use a scripted client and could not show this.
- Repair, made without having seen any arm D output: under fix2 only the submission tool is strict. Read-tool arguments are still validated in
  code before any query runs. Arm C's request, the prompts, model, limits, verifier, thresholds and pass criteria are unchanged.
- The pilot then resumes with the 9 remaining answers. No further repair is made: if a criterion fails, the work stops.
