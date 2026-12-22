# Phase 3 final pilot result (fix6): FAILED

Run 2026-12-21 on five fresh development cases, both Claude arms, `claude-haiku-5-5`. Small technical sample, not an evaluation result. Gate 4 stays FIX.

| Criterion | Result | Met |
|---|---|---|
| At least 9 of 10 valid submissions | 10 of 10 (one after the single permitted retry) | Yes |
| Arm C: at least 4 of 5 accepted | **3 of 5** | **No** |
| Arm D: at least 4 of 5 accepted | 5 of 5 | Yes |
| No accepted wrong product or period, or unsupported number | None | Yes |
| No accepted statement that its evidence contradicts | None found (my reading, not an independent human review) | Yes |

No answer needed repair. The two rejected answers fell back to arm B and count as failures.

| Rejected answer | Reason | Cause |
|---|---|---|
| S550-P291-W06, arm C | Ruled out sales censoring, but the evidence shows the sell-out pattern (5 sell-out days, 4 late stockouts) | Model error. The prompt names this finding but never defines when it is shown |
| S709-P456-W04, arm C | Chose a downward adjustment, which none of its findings supports. Its main finding calls for a review of the promotion | Model error. The prompt never says which findings support which action |

Both rejections are correct under the registered rules. They are new failures; the four corrected failures did not come back.

**Arm D evidence:** 5 of 5 complete, both forecast weeks every time, no conflict missed (`live/pilot/retrieval_completeness.json`).
**Latency:** arm C median 18.3 s, p95 28.6 s; arm D median 20.1 s, p95 24.3 s; slowest 30.1 s (S709 arm C, the one with the retry). The limit is 30 s at p95.
**Cost:** pilot $0.049014, preflight $0.001262, total $0.050276. Ledger $8.551926.

One weakness the checks do not catch: S890 arm D (accepted) cites the previous week's forecast error as support for a finding about the exception week. No statement in the answer is false.
