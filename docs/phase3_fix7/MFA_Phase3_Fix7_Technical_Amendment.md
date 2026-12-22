# Phase 3 technical amendment: fix7 (rule-based investigator consistency)

- **Numbers:** ADR-045, evaluation plan v2.13 (no other branch uses either; checked 2026-12-22).
- **Draft revision 1 (2026-12-22, before approval):** R4 made finding-specific after measurement showed that a same-week rule would flag legitimate comparison evidence; D7 added.
- **Revision 2 (2026-12-22, after approval, before any candidate comparison was run):** records the reviewer's decisions D1 to D7 and the D2
  methodological clarification (section 4, band selection), written and committed before either band candidate was computed on the validation weeks.
- **Status:** **APPROVED by the reviewer on 2026-12-22** (D1 to D7; D2 with the clarification in section 4). Implementation follows in the same
  branch. Before approval, only diagnostics, test specifications, fixtures, the contract 1.2 design and the regression harness were built.
- **Registered:** ADR-045 in the handbook (section 9) and plan v2.13 (change log), 2026-12-22, after implementation and validation. Results:
  `MFA_Phase3_Fix7_Results_Report.md`. UI handover: `MFA_Contract_1_2_Handover.md`.
- **Branch:** `phase3-fix7` (local), from `integration-4.1` at `0df8bb4`.
- **Scope:** the deterministic investigator (arm B) and the verifier, its card-level consistency with the exception card, and additive UI contract
  fields. No live AI call, no new model or dataset, no threshold change, no frozen data (the M5 development database ends at week 264; frozen weeks
  265 to 277 are not in it). Every historical ruleset (fix1 to fix6) stays and every recording replays under its own rules. Gate 4 stays FIX.

## 1. Defects, measured under the current rules (fix6, arm B 1.4)
Script `scripts/diagnose.py`, output `diagnostics/before_fix7.json` (offline, deterministic).

| # | Defect | 32 cycle cases | 200 M5 dev cases (weeks 232-260) | 60 FRN cases, arm B |
|---|---|---|---|---|
| D-1 | "Temporary fluctuation" and "persistent bias" in the same investigation | 11 | 42 | 9 |
| D-2 | Noise band >= 100% | 22 | 123 | 5 |
| D-2a | Downward miss with band >= 100%: the fluctuation test **cannot fail** (a miss is never below -100%) | 3 of 3 flagged | 40 of 40 flagged | 0 |
| D-2b | Band exactly 100% (90th percentile reached by zero-sales weeks, \|0 - F\| / F = 1) | 9 (6 with a fluctuation finding) | 31 | 0 |
| D-3 | Investigated week differs from the card week, no reason recorded | 12 | n/a | n/a |
| D-3a | ... of which the bias condition (4 same-sign weeks, \|bias\| >= 20%) still holds at the card week | 5 of 12 | n/a | n/a |
| D-4 | Card cause contradicts the investigation (level shift or event vs fluctuation); the consistency check never compares them | 19 | n/a | n/a |

*[Line withheld: item-level M5 values are not redistributed; see docs/DATA_DISTRIBUTION.md.]*

## 2. Proposed rules (ruleset `fix7`; arm B 1.5; verifier 2.5; arm A 1.3, prompts v7 and AI arms unchanged)

**R1. Fluctuation and persistent bias are exclusive.** If the registered bias condition (E4) holds, `possible_temporary_fluctuation` is not
asserted. The band comparison stays in the evidence as a measured fact. In the action order, bias is evaluated before "within noise". Verifier 2.5
rejects any submission (any arm) that asserts both. *Reason:* a temporary fluctuation is, by definition, not a persistent one-way miss.

**R2. The fluctuation test must be able to fail.** For a downward miss with band >= 100%, the test is recorded as "not informative" and asserts
nothing. The band definition itself is chosen by the validation in section 4 between:
- **B1** (minimal): current band plus the R2 rule.
- **B2** (directional): the 90th percentile of prior misses **in the case's direction** only (same quantile 0.90, same window, same
  `min_prior_errors`), plus the R2 rule. Zero-sales weeks then count only towards downward bands.

**R3. The investigated period is explicit and current.** The registered case rule (latest E1/E2 week in the 4-week lookback) stays. Each M5
investigation records `investigated_period_reason`: either `as_of_week_deviation`, or `latest_deviation_in_lookback`, with the as-of week's measured
sales/forecast ratio. When the week differs from the card week, **the finding that triggers an action** (bias E4, availability change, revision)
is re-evaluated at the card week with the same deterministic functions. If it does not hold there, the action is not presented as sufficient: the
evidence is marked insufficient, the action becomes "monitor next period" and the missing information names "confirmation in the current week".

**R4. No wrong-period citations.** Each finding may cite only records inside its own window, in weeks relative to the investigated week w.
Reference windows that end before w by definition (noise band, baseline sales, baseline out-of-stock share) are always allowed.

| Finding | Allowed weeks |
|---|---|
| persistent forecast bias | w-3 to w (the registered 4-week window) |
| forecast revision already responding | forecasts for w and w+1 |
| availability, censoring, promotion, data-quality, emerging-demand changes | w-4 to w (the exception week against the 4 weeks before it) |
| recurring availability disruption | w-7 to w |
| every other finding (fluctuation, localized, widespread, regional, store-wide, ...) | w only |

Any other record cited as support is a verifier 2.5 failure (`wrong_period_citation`). Measured before any change
(`diagnostics/harness_fix6_vs_fix6.json`, `diagnostics/recorded_answers_periods.json`):
- arm B: 0 in all four populations;
- recorded AI answers: 26 of 177 (23 of the 120 fix1 registered, 3 of the 10 fix6 pilot). 25 of the 26 were accepted or repaired when recorded.
  This includes S890 arm D, accepted in the fix6 pilot while citing the previous week's forecast error for a finding about the exception week.
- Most cases (18) are fluctuation claims citing individual earlier weeks' sales. Whether that is context or wrong-period support is decision D7.
- Recorded answers keep replaying under their own rules. A verifier 2.5 re-check is diagnostic only.

**R5. Card-versus-investigation consistency.** A deterministic comparison gives `card_consistency` (cause part, period part):

| Card cause (screening rule) | consistent with | conflicting with | otherwise |
|---|---|---|---|
| level shift | persistent bias, emerging demand change | an informative temporary fluctuation | not assessed |
| stockout hiding demand | availability deterioration, sales censoring, recurring disruption | availability improvement with no censoring | not assessed |
| promotion | promotion-associated movement | — | not assessed |
| data error | data-quality concern | — | not assessed |
| event or holiday; price change | (M5 arm B has no event or price test) | — | not assessed |
| no cause found | fluctuation, retain, monitor | an adjustment review | — |

Period part: `same_week` or `earlier_week`.

**R6. Unresolved conflicts are flagged, not hidden.** A conflicting card and investigation are shown as "UNRESOLVED: card and investigation
disagree", the recommendation is marked not authoritative, no proposal is generated, and the item counts as open work. The cycle is **not** stopped
(the ADR-039 stop rule stays for contradictions inside one output).

**R7. Actionable missing information.** When the evidence is insufficient, every missing item states what it is, which hypothesis it would confirm
or rule out, and who provides it (from the existing responsible-function catalogue). At least one item is required; otherwise verifier 2.5 fails
`abstention_without_actionable_information`.

**R8. No unsupported causal conclusion or action.** "Retain pending evidence" needs an informative fluctuation finding (R1, R2) or a revision
already responding. An adjustment review needs R3 confirmation. No action may rest only on an `observed_pattern` (for example two M5 regions). The
card shows the screening cause as "screening signal", never as the cause.

**R9. Bias in units.** Next to the 4-week ratio, the bias is always shown in units (sum F - sum A, the same records). No cap, no suppression.

**R10. Contract 1.2 (additive; `--contract 1.1` stays the default until approved).** Every value comes from existing deterministic code; an
absent value means "not computed", never a guess.

| Field | Values | Source |
|---|---|---|
| `peer_status` | regions_shared, regions_not_shared, regions_disagree, localized, widespread, mixed, insufficient | `assessments.peers` |
| `availability_status` | worsened, improved, stable, insufficient | `assessments.availability` |
| `bias_status` | persistent_over, persistent_under, none, not_assessed (+ `bias_units`, `bias_ratio`, `low_base` if D5 is approved) | E4 rule and `forecast_bias_4wk` |
| `investigated_period_reason` | as R3 | case selection |
| `card_consistency` | {cause: consistent / conflicting / not_assessed, period: same_week / earlier_week} | R5 |
| `evidence_as_of` | last week of data read, and the case cutoff | evidence registry |
| `claim_verification` | per finding: verified / rejected, with failure kinds and verifier version | verification report |

## 3. Decisions (requested in revision 1; reviewer decisions of 2026-12-22 below the table)

| | Question | Recommended |
|---|---|---|
| D1 | Apply R1 to FreshRetailNet too (changes 9 of 60 FRN arm B outputs), or to M5 only? | both datasets: the rule is logical, not data-specific |
| D2 | Band: B1 or B2, by the pre-registered selection rule of section 4? | accept the selection rule |
| D3 | R3: re-check at the card week (as written), or only record the reason? | re-check |
| D4 | R5: is "event vs temporary fluctuation" a conflict (giving 19) or not assessed (giving 14 level-shift conflicts)? | not assessed: M5 arm B has no event test |
| D5 | Low-base flag for the bias ratio: reuse `min_forecast_volume` (2.0 units a week, so 8 units over 4 weeks), display only? | yes, display only; no new threshold |
| D6 | R6: flag conflicts (as written), or stop the cycle as ADR-039 does for internal contradictions? | flag: 19 of 32 would stop every cycle |
| D7 | R4: may a "temporary fluctuation" claim cite individual earlier weeks' sales as context (18 of the 26 recorded cases), or only the reference windows? | reference windows only: the band already summarizes earlier weeks |

**Reviewer decisions (2026-12-22):**
- **D1 approved:** R1 applies to M5 and FreshRetailNet.
- **D2 approved with a methodological clarification:** both candidates are judged against one common, predefined next-week outcome that does
  not depend on the candidate band being assessed. Weeks 221-231 are **model-selection validation**: baseline diagnostics on them were already
  inspected (revision 1), so they are never presented as an untouched final evaluation. The exact procedure is in section 4.
- **D3 approved:** action triggers are re-checked at the card week. If the trigger fails there, the evidence is marked insufficient and the
  step becomes monitoring, with actionable follow-up.
- **D4 approved:** event vs fluctuation is "not assessed", because the investigator does not evaluate the event hypothesis. All five such cases
  stay in reporting, and reclassifying them is never counted as a resolved conflict.
- **D5 approved:** the low-base flag reuses `min_forecast_volume` (8 units over 4 weeks), display only. The bias ratio stays uncapped, with
  the bias in units next to it.
- **D6 approved:** unresolved card-versus-investigation conflicts are flagged. The recommendation is not authoritative, and no proposal is
  generated for the affected case. The rest of the cycle continues. The ADR-039 controls for internal contradictions are unchanged.
- **D7 approved:** fluctuation claims may cite only their registered reference windows. Finding-specific citation logic and legitimate
  historical comparisons stay.

## 4. Evaluation design (registered before measurement)

**Populations.**
- (a) The 32 cycle cases, as of week 263.
- (b) The 200 M5 development cases of fix3/fix6 (weeks 232-260).
- (c) **Independent validation:** the top 200 M5 detections by exposure in weeks 221-231. No investigation rule has been designed on these weeks.
- (d) The 60 registered FRN cases, arms A and B.
- (e) All 177 recorded AI answers, as replay only.

**Band selection (D2, revision 2: the procedure as approved; it replaces the revision 1 text).** Script `scripts/band_selection.py`; it
uses the same deterministic functions as the investigator (`tools_m5` prior errors, the E4 rule of `detect_m5`).
- *Population:* (c), the top 200 M5 detections by exposure in weeks 221-231 (`detect_m5(weeks=(221, 231)).head(200)`). These weeks are
  **model-selection validation, not an untouched evaluation**: the revision 1 baseline counts (T1 48, T2 28) were computed on them.
- *Notation:* for case week w, e_w = (A_w - F_w) / F_w with the lag-1 forecast; prior errors are those of weeks w-30 to w-1 with F > 0
  (exactly as the tool computes them).
- *Candidate bands:* B1 = q0.90 of |e_k| over all prior errors (the current band). B2 = q0.90 of |e_k| over prior errors **in the case's
  direction** (e_k < 0 for a downward case, e_k > 0 for an upward one; exact zeros belong to neither direction). Both use `min_prior_errors` (4)
  on their own sample. If a band has fewer than 4 errors, it is undefined.
- *Eligible population P:* cases of (c) with a defined B1 band (otherwise: "insufficient history", excluded and counted), and a next week with
  F_{w+1} > 0 and an observed A_{w+1} (otherwise: "zero or missing next-week denominator", excluded and counted). F_w > 0 always holds (E1/E2
  need F_w >= 2).
- *Label under candidate k:* L_k = 1 if fix7 would assert "temporary fluctuation" with band k: the band is defined, informative (R2: not a
  downward case with band >= 100%), |e_w| <= band, and the E4 bias condition does not hold (R1). Otherwise L_k = 0, including an undefined B2 band.
- *Common outcome R (next-week reversion; identical for both candidates):* R = 1 if e_{w+1} = 0, or the sign of e_{w+1} differs from the sign of
  e_w, or |e_{w+1}| <= band_ref. Here band_ref is the **existing baseline band** (fix6) at week w, which does not depend on the B2 candidate. The
  band part is not used where it cannot fail (band_ref >= 100% and e_{w+1} < 0, because a downward miss is never below -100%); there only the sign
  counts. *Limitation, stated before measurement:* band_ref equals the B1 band, so R is not independent of B1. Series with wide bands are more
  likely both to be labelled by B1 and to satisfy R. This favours B1, so the comparison is conservative: it can only make a switch to B2 less
  likely. *Sensitivity (reported, never decisive):* R_sign = 1 if e_{w+1} = 0 or the sign reverses, with no band at all.
- *Informativeness:* I_k = mean(R | L_k = 1) - mean(R | L_k = 0) over P. The statistic is the paired difference D = I_B2 - I_B1 on the same cases.
- *Calibration:* for candidate k, over the cases of P with a defined band k and a next-week miss in the case's direction (strict sign), coverage_k
  = share with |e_{w+1}| <= band_k. Absolute calibration error ACE_k = |coverage_k - 0.90| (nominal 0.90 = `noise_band_quantile`). Both
  denominators are reported.
- *Uncertainty:* cluster bootstrap by series (item x state), 1,000 resamples with replacement, `numpy.random.default_rng(20261222)`, 95%
  percentile interval of D. A resample in which any of the four groups (L_B1 = 1, L_B1 = 0, L_B2 = 1, L_B2 = 0) is empty leaves D undefined; it is
  discarded and counted. If more than 5% (50) of resamples are undefined, or D is undefined on the full sample, the result is "insufficient" and B1
  is kept.
- *Decision rule:* choose B2 only if the **lower bound** of the 95% interval of D is **above 0** and ACE_B2 <= ACE_B1 + 0.05. Otherwise B1.
- *Scope of the choice:* the chosen band applies to M5, the dataset it is validated on. FreshRetailNet keeps its current band with the R2 rule;
  using B2 there would need its own validation.
- The next-week outcome is read only by this script (weeks <= 232). It never enters a rule or an investigation.

**Technical acceptance (each must hold; counts of conclusions are reported, never targeted).**

| | Criterion | Populations |
|---|---|---|
| T1 | 0 investigations with both fluctuation and bias | a, b, c, d |
| T2 | 0 fluctuation findings from a test that cannot fail | a, b, c, d |
| T3 | Every M5 record carries `investigated_period_reason`; 0 adjustment reviews whose trigger fails at the card week | a |
| T4 | 0 wrong-period citations in arm B | a, b, c, d |
| T5 | `card_consistency` on all 32; every conflict shown as unresolved, none as authoritative | a |
| T6 | Every insufficient result has at least one actionable missing item | a, b, c, d |
| T7 | All 177 recordings replay identically under their own rulesets; fix6 outputs identical under `fix6` (320) | e, b, d |
| T8 | Backend suite passes; 28 of 28 reconciliation checks; every planning count, $ and accuracy figure equals the integration 4.1 candidate | export |

**Reporting.**
- Before and after per population: every finding, action and sufficiency count, the transition matrix, and every changed case listed.
- A reading of all 32 cases and of 20 development cases drawn by seed, labelled "Claude Code reading, not an independent human review".
- "Different" is not "better": nothing here measures decision accuracy. AI arms are not re-run; their recordings are only re-checked (diagnostic).

## 5. Unchanged
All thresholds in `config/investigation.yaml`: `bias_threshold` 0.20, `noise_band_quantile` 0.90, `min_prior_errors` 4, `decline_ratio` 0.70,
`increase_ratio` 1.30, `min_forecast_volume` 2.0, `peer_min` 3, `m5.peer_min_regions` 2, the availability, promotion and store limits. Also
unchanged: the case detection rule, the 4-week lookback, the action catalogue, approval policy, forecasts, exception ranking, the planning workflow,
models, prompts and recorded results.

## 6. Work done before approval (no rule change)
- Diagnostics (`scripts/diagnose.py`, `diagnostics/before_fix7.json`).
- Test specifications for T1 to T6, marked expected-to-fail until the rules exist.
- A fixture of the 32 cases; the contract 1.2 design (above).
- A regression harness that compares any two rulesets over populations (a) to (d); it is checked now as fix6 against fix6 (must be identical).

## 7. Implementation notes (after approval; decisions made while implementing, for the reviewer)
- **Band (D2):** the registered selection kept **B1** (`diagnostics/band_selection.json`): D = +0.049, 95% interval [-0.030, +0.136] (the
  lower bound is not above 0); calibration ACE B1 0.109 (n 129), B2 0.150 (n 108). 191 eligible of 200 (6 insufficient history, 3 zero or missing
  next-week denominator); 0 undefined resamples. The band value is unchanged; fix7 adds only the R2 rule. `rulesets.FIX7_M5_BAND = "B1"`.
- **Verifier 2.5 scope:** it enforces the checks this amendment registers for the verifier: R1 (`fluctuation_with_persistent_bias`), R4
  (`wrong_period_citation`) and R7 (`abstention_without_actionable_information`). R2 and R8 are rules of arm B 1.5 and are measured on its
  outputs (T2). Enforcing R8 on every arm would reject 35 of 60 unchanged arm A 1.3 outputs (measured during implementation), which act on
  observed patterns by design.
- **R8, one interpretation to confirm:** read literally ("no action may rest only on an observed pattern"), R8 also turned "check supply" after
  recorded material stockouts in several weeks into monitoring. That contradicts business scenario 4, which registers that supply check as the
  expected outcome. Implemented: an observed pattern that is itself direct evidence for the step still supports it (recurring material
  stockouts for `investigate_availability`). Every other observed pattern supports no claiming step alone, for example the two M5 regions
  (the amendment's example). Data-quality escalation is not a claiming step. If the literal reading is wanted, it changes 3 of 60 FRN arm B
  outputs and scenario 4.
- **R3 triggers:** adjustment reviews -> E4 at the card week in the same direction; investigate availability -> E5; review promotion -> E9. The
  re-check reads the card week only (never after the cycle's as-of week) through `tools_m5.m5_screen`, the function `detect_m5` uses. Steps that
  claim nothing (retain, monitor, request information, escalate) have no trigger.
- **R7:** an insufficient arm B result names `next_week_sales` first (and `confirmation_in_current_week` first after an R3 change). Every
  missing item is shown with the hypotheses of this case it would confirm or rule out and its provider (owner functions of the action
  catalogue). The two new items exist for the rule-based investigator only. The AI schema never offers them, so recorded prompt and schema
  hashes reproduce.
- **R9:** new evidence metric `forecast_bias_4wk_units` (sum F - A), recorded only under fix7, so earlier rulesets keep their evidence ids.
- **D6:** in the cycle, investigations now run before the rule proposals, and an exception with an unresolved disagreement gets no rule
  proposal. It stays in open work through the existing review status ("not reviewed" until a planner decides). No summary key was added, so
  the 1.1 overview is unchanged.
