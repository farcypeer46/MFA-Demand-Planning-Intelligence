# Data package contents

Built 2026-12-22T13:47:57+00:00 from export run `cycle-20261222T123606213013Z-c88c35`. Not approved for public use until the owner reviews this list.

| File | sha256 | Holds |
|---|---|---|
| ai_evaluation.json | `777c3740985eb805…` | Registered AI evaluation scores (ADR-046, automated verification only), verbatim copy of docs/phase3_armd/eval/armd_scores.json |
| decision_history.csv | `8c859af26107a2e7…` | Contract 1.1 decision history (header only when nothing was decided) |
| decisions.csv | `f02db8062cbdfec5…` | Track A planner decisions (header only when none exist) |
| definitions.json | `b0c31fe638d5f022…` | Contract 1.1 definitions: metric units, allowed values and their text |
| exceptions.csv | `4e19726e7ae52537…` | 5 FreshRetailNet demonstration exceptions and 50 SYNTHETIC exceptions |
| forecast_history.csv | `1eeb1b6517e1142e…` | SYNTHETIC weekly sales and forecasts for surfaced series. FRN benchmark rows (normalized). |
| investigation_history.csv | `ebe1badea28ea198…` | FRN weekly evidence rows for the demonstration cases (normalized), when present |
| investigations.json | `b506575677f245c5…` | Rule-based and recorded, re-verified investigations |
| manifest.json | `a0bbbdae98f4d17d…` | Contract manifest without the planning_workbook pointer |
| overview.json | `0ac322036af1f20b…` | SYNTHETIC Track A cycle summary (counts, development WAPE, bias, coverage) |
| performance.json | `ebd8af7c4e0dab9c…` | Historical benchmark: M5 development backtest aggregates (model WAPE, horizon, coverage) |
| review_history.csv | `d9449404aaf8ffcd…` | Contract 1.1 exception review history (header only when nothing was reviewed) |
| trackb_scenario.json | `70172c6face89e01…` | SYNTHETIC Track B approval scenario: counts and approval rows, no names or free text |
| validation.json | `9651372ca0331ae1…` | Phase 3 fix1 technical acceptance aggregates per investigator |

Never included: credentials, local paths, raw data, databases, planner workbooks, human-evaluation files.
