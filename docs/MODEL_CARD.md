# Monthly Forecast Assistant (MFA) Model Card

Summary of the demand forecast champion and the investigation components. The maintained, dated version is
[handbook section 7](MFA_Solution_Handbook.md); if the two differ, the handbook is authoritative.

## 1. Demand forecast champion

| Field | Content |
|---|---|
| Purpose | Weekly demand forecast at item × customer region (state), horizons 1–8 weeks: a point forecast (a mean) with a P10–P90 range, for the monthly demand review. |
| Intended use | Decision support. Planners approve changes by tier. Not for automatic ordering. |
| Out of scope | Supply constraints, lead-time scenarios, product transitions, orders and shipments. |
| Data | M5 Walmart POS, HOBBIES and HOUSEHOLD, 4,836 item × state series. Primary target: observed POS units. Prices and the event calendar. Track A uses no promotion record. |
| Method | Global LightGBM direct multi-horizon model; Tweedie objective for the point forecast; quantile objectives for P10 and P90, conformally calibrated per horizon bucket on the champion's own matured errors. Champion chosen per demand-pattern segment by forward selection, with seasonal naive as fallback. |
| Baselines | Naive, seasonal naive, 8-week moving average, AutoETS, Croston, TSB, planner proxy I0. |
| Validation | Rolling origin; weekly origins; retraining every 8 weeks; 2 warm-up and 4 development blocks; reported at lag 1, 2 and 4 and by segment. |
| Leakage controls | Features use data up to the origin only; the statistical forecast knows only the origin price; origin-safety tests OS-1 to OS-7; frozen and answer-key data unreachable from operational code. |
| Owner | Project author |

### Performance (development window, release run `phase2-dev-20261221T094157629101Z-91c571`)

| Model | WAPE | Bias | Note |
|---|---:|---:|---|
| **Champion** | **28.36%** | −0.07% | P10–P90 coverage 79.7% (target 80%) |
| LightGBM | 28.04% | −5.18% | lower WAPE, persistent under-forecast |
| LightGBM median challenger | 27.41% | −5.32% | not eligible: bias worse and one segment worse by more than 2 points |
| AutoETS | 28.66% | 0.02% | champion 0.30 points better; no significance claimed |
| Seasonal naive | 47.46% | −14.26% | FVA of the champion: +19.1 points |
| Planner proxy I0 | 47.73% | −3.35% | an assumed rule, not measured planner performance |

There is no unseen-data result for this method: the frozen test weeks were spent on the historical v1 method, and M5
has no later weeks.

### Limitations

- The margin over AutoETS is small.
- The interval width shape is inherited from the LightGBM quantile models.
- NPI items have little history; the launch-curve fallback is not implemented.
- The safety-stock formula assumes normal errors and misstates intermittent and seasonal items; the simulation is
  the check. Inventory outcomes are SIMULATED.
- Dollar values use regular retail price as a proxy.

### Monitoring design

PSI on forecast errors and key inputs (watch at 0.10, alert at 0.25); tracking signal (alert when the absolute value
exceeds 4); interval coverage. Two consecutive alerts produce a retraining recommendation for review.

## 2. Exception investigation

| Field | Content |
|---|---|
| Purpose | For one listed exception: gather evidence, list supporting and contradicting evidence, abstain when evidence is insufficient, and recommend a next step from a fixed catalogue. |
| Operational default | Arm B, a deterministic investigator (every evidence tool in a fixed order plus statistical checks). |
| AI arms | Arm C (Claude with a fixed evidence context) and arm D (Claude with typed read-only tools), `claude-haiku-5-5`. Recorded runs only. |
| Verification | Deterministic verifier 2.5 (ruleset `fix7`, ADR-045; earlier verifiers kept for replay): evidence identity, metric compatibility, direction, recurrence, revision, ruled-out explanations, counter-evidence and free-text claims. Rejected answers fall back to arm B. |
| Evaluation | Final pre-registered pilot failed (arm C 3 of 5, arm D 5 of 5; 4 of 5 required). 2 of 10 fix1-pilot answers pass the current verifier. Registered run on 60 fresh cases (verifier 2.5, automated verification only): tool-using agent 48 of 60 (80.0%, exactly the bar), fixed-evidence agent 40 of 60 (66.7%); difference not established (95% interval −1.7 to +28.3 points). No human comparison exists. |
| Ruleset fix7 | On the 32 M5 cycle investigations: fluctuation-plus-bias contradictions 11 → 0; card-versus-investigation conflicts 19 → 7, each flagged unresolved with no proposal; 10 of 32 recommendations authoritative. Diagnostic re-check of all 177 recorded Claude answers: 33 accepted under verifier 2.5 (55 under 2.4); no historical verdict changed. Development data only. |
| Limitations | Verification checks consistency with evidence; it does not measure decision accuracy. M5 availability is estimated from zero-sales runs. A long outage covering the four baseline weeks makes availability read "stable" (open defect). |

## 3. Secondary AI components (historical v1 evaluation)

| Component | Result | Comparison |
|---|---|---|
| Signal Agent (`claude-haiku-5-5`), SYNTHETIC emails | Record F1 92.7% development, 91.6% frozen test | Regex parser 68.1% and 76.4% |
| Root-Cause Agent (`claude-sonnet-5-5`), SYNTHETIC injected cases | Top-1 cause 68.6% development, 60.0% frozen test | Rule baseline 71.4% and 65.7% (the agent is not better) |

The emails are template-generated, so these results measure template recall, not performance on real retailer text.
