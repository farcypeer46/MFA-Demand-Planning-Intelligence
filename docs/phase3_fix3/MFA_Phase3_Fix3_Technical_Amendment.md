# Phase 3 technical amendment: fix3

- **Date:** 2026-12-21. Committed **before** any fix3 rule, prompt or live call.
- **Provisional numbers:** ADR-039, evaluation plan v2.8. Check for conflicts at integration.
- **Reviewer decisions:** the mid-pilot schema repair of fix2 is accepted as a documented deviation. The failed fix2 pilot, its attempts, costs and
  results stay as they are. Gate 4 stays FIX.
- **Separate file:** the M5 peer correction is in `MFA_Phase3_Fix3_M5_Peer_Amendment.md`. It does not touch the FreshRetailNet comparison.

## 1. Reasons

1. Three of five arm C answers in the fix2 pilot were cut off at 4,096 output tokens. The submissions were not longer; the reasoning was.
2. The verifier accepted "several full-day sellouts" for a store whose longest stockout was 13 of 16 trading hours. No evidence record counted full days
   and no check covered duration.

## 2. Changes

| Item | fix2 | fix3 |
|---|---|---|
| Output limit per request, arms C and D | 4,096 | **8,192** |
| Prompts | v3 | **v4** = v3 plus the stockout-duration rule; nothing else |
| Verifier | 2.0 | **2.1** = 2.0 plus the duration checks |
| Arms A / B | 1.1 / 1.2 | **1.2 / 1.3**. On FreshRetailNet: same findings and actions, plus the typed duration statement |
| Evidence | - | four new availability measures, below |
| Ruleset | `fix2` | `fix3` (`fix1` and `fix2` stay available for replay) |

**Unchanged:** model (`claude-haiku-5-5`), effort (medium), acceptance thresholds, cases, metrics, the 30 s latency threshold, baselines, tool-call, round,
input-token, cost and time limits per case, and every rule of verifier 2.0.

### Stockout duration

New measures, computed from the recorded trading hours (06:00 to 22:00, 16 hours):

| Measure | Meaning |
|---|---|
| `full_day_stockout_days` | Exception-week days out of stock in all 16 hours |
| `partial_day_stockout_days` | Exception-week days out of stock in some hours, not all |
| `full_day_stockout_days_window` | Full days over the whole window that was gathered |
| `availability_days_observed` | Exception-week days with a complete hourly record. A day without one is never counted as a stockout |

The card shows a computed sentence about duration. The model must also return a typed statement, `stockout_duration`: full days, partial days only, none,
insufficient (days are missing), or not checked. It must match the computed status exactly, or the answer is rejected.

Free text is read for a statement of **extent** (full, entire, all, every, continuous, opening to closing...) about **unavailability** and
compared with the counts. It is not a list of forbidden phrases: the same words pass when the evidence supports them.

| Statement | Needs |
|---|---|
| One full day | at least 1 full day |
| Several full days, or a plural | at least 2; a stated number must match |
| Most days | more than half of the week |
| Every day, all week, continuous | all 7 days, all observed |
| No full day | 0 full days, all days observed |
| Partial days | at least 1 partial day |
| Most trading hours | an out-of-stock share above half |
| In stock throughout | an out-of-stock share of zero, all days observed |

A contradicted statement is **rejected**. A hedged one, or one about evidence that was not gathered, is **repaired** (text replaced). Morning or
afternoon statements and the ban on day-of-week statements keep their fix2 rules.

## 3. Checks before the paid pilot

1. Replay: every fix1 and fix2 recording reproduces under its own ruleset.
2. Regression tests with supported and unsupported statements for each row above.
3. FreshRetailNet arms A and B give the same findings and actions as under fix2 on the 60 cases.
4. **Schema preflight.** The scripted client cannot show whether the API accepts the combined tool schemas, which is how fix2 failed. So one minimal
   request per arm is sent first, with the real tools and prompt, no case data and a 16-token output limit. It is budget-checked, logged and counted against the
   authorization. If the API refuses either request, the pilot does not start.

## 4. Budget

No new authorization. The absolute ceiling stays **$12.300335** (ledger now $8.345788, so $3.954547 left), and the project limit stays $17.00. Every request,
including retries and the preflight, reserves its conservative cost first. The estimate is recalculated for 8,192 tokens before the pilot.

## 5. Pilot `fix3-pilot1` (criteria unchanged)

Same five development cases, arms C and D, 10 answers, each attempted once. Every failed attempt stays in the denominator.

1. At least 9 of 10 valid submissions.
2. At least 4 of 5 accepted or repaired, for arm C and for arm D separately.
3. No accepted citation of the wrong product or period.
4. No unsupported numerical claim accepted.

These cases have been used in every earlier pilot, so a pass shows technical reliability only.

## 6. When the 60-case run may start

All of the following:

1. All pilot criteria pass.
2. The conservative cost of the 120 answers fits the remaining authorization.
3. **No unresolved safety defect.** I read every complete pilot answer against its evidence first. An accepted answer that states something the evidence
   contradicts (availability, duration, timing, revision, peers or promotion) stops the work.

**Stop, with no further paid call,** if any of these fails, or on a schema refusal, a model mismatch, a budget refusal or three errors in a row.
No repair and second attempt within this amendment.

## 7. Reported whatever the outcome

- **Wrong rejections (limit 5%):** the offline result of 14 in 105 (13%) stands. Ten pilot answers cannot settle it.
- **Acceptance (limit 90%):** measured only by the 60-case run.
- **Latency:** compared with the 30 s threshold, which is an adoption rule and not a pilot criterion.
- Human ratings stay pending. My own reading is not human validation.

---
*Integration note, 2026-12-21 (candidate branch `integration-4.1`, added after the registration above, which is kept as committed):* final numbers **ADR-040** (provisional ADR-039, which Phase 4 uses) and evaluation plan **v2.9** (provisional v2.8, which Phase 4 uses). Mapping: `docs/MFA_Solution_Handbook.md` section 9, "Phase 3 decision records merged at integration 4.1".
