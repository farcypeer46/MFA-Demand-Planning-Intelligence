# Monthly Forecast Assistant (MFA) Data Distribution

What data this repository contains, what it does not contain, and how to obtain the datasets lawfully.

## 1. Summary

| Data | In this repository | How to obtain | Terms |
|---|---|---|---|
| M5 raw files (`sales_train_evaluation.csv`, `calendar.csv`, `sell_prices.csv`) | No | `make data` (Kaggle API) | Kaggle M5 Forecasting – Accuracy competition rules. Not redistributed by this project. |
| Processed M5 databases (`data/processed/*.duckdb`) | No | Built locally by `make data` and `make dev-data` | Derived from M5; not redistributed. |
| FreshRetailNet-50K `train.parquet` | No | Manual download from Hugging Face (section 3) | CC BY 4.0; cite the dataset. |
| FreshRetailNet benchmark database | No | Built locally by `mfa frn-build` | Derived from FreshRetailNet-50K. |
| Run outputs (`runs/`, `mlruns/`) | No | Produced by the pipeline | Contain M5-derived rows. |
| SYNTHETIC demonstration package (`ui/demo_bundle/`) | Yes | `make demo-package`, then `ui/scripts/build_data_package.py` | SYNTHETIC planning data (product ids `SYN-HB-NNNN`, `SYN-HH-NNNN`) plus FreshRetailNet benchmark rows (CC BY 4.0). No M5 observation. A package built from a real M5 export stays private. |
| SYNTHETIC promotion emails, calendar and answer keys (`data/signals/dev`, `cycle`, `test`, `feeds`) | **No (withheld)** | Generated locally from M5 (section 6) | The wording is SYNTHETIC, but each promotion states a real M5 item, week and price cut: individual M5 observations. |
| Retailer announcements (`data/signals/real/announcements.jsonl`) | Yes | Committed | 12 public announcements as original factual summaries with source URLs and hand labels; no third-party text. |
| Evaluation evidence (`docs/phase*/`, `reports/`) | Yes, aggregates | Committed | Aggregate metrics (portfolio, segment, model, origin, horizon), recorded FreshRetailNet investigations and decision records. Files with item-level M5 values are withheld and item-level lines in the kept documents are marked "Line withheld" (section 6). |
| Test fixtures (`tests/fixtures/`) | Yes | Committed | SYNTHETIC M5-shaped data and recorded LLM responses. |

## 2. M5 (Walmart point-of-sale data)

1. Create a Kaggle account and accept the rules at
   https://www.kaggle.com/competitions/m5-forecasting-accuracy/rules.
2. Create an API token (Kaggle → Settings → API) and save it as `~/.kaggle/kaggle.json` with permissions `600`.
3. Run `make data`. The script downloads the three configured files into `data/raw/` (git-ignored), checks the raw
   data contracts and builds `data/processed/mfa.duckdb`.

Scope used by MFA: HOBBIES and HOUSEHOLD categories, aggregated from item × store × day to item × state × Walmart
week (4,836 series). Store-level data is used only for hygiene and stockout estimation.

## 3. FreshRetailNet-50K (optional, investigation benchmark)

| Field | Value |
|---|---|
| Source | https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-50K |
| Revision | `c374e85975c82816c495acfa904cc55ab14a47d3` |
| File | `train.parquet` only |
| SHA-256 | `6706832db892bbae4969c19d87e07975d2543d2ba7d7d4756360654785de5a3d` |
| Destination | `data/raw/freshretailnet50k/train.parquet` |
| License | CC BY 4.0 |
| Citation | Wang et al. (2025), FreshRetailNet-50K, arXiv:2505.16319 |

Download the file at the pinned revision, place it at the destination path and run
`uv run python -m mfa.cli frn-build`. The builder verifies the checksum and refuses any file whose name contains
`eval`: the evaluation split is never used.

Every FreshRetailNet output carries this notice: *"Independent real retail investigation benchmark. Sales quantities
are normalized. Financial values and actual lost demand are unavailable."*

## 4. SYNTHETIC elements

Every element that is not raw dataset content is labelled SYNTHETIC in its file name, header, display or the README of
its folder (withheld promotion files are labelled in their folders): the demonstration package in `ui/demo_bundle/`, promotion
email wording, the retailer promotion calendar layout and its planted defects, retailer item numbers, injected
root-cause cases, planted hygiene defects, assumed margin and supply caps, and the Track B approval scenario. The full
list with rationale and impact is the Assumptions register (handbook section 5).

## 5. Separation between datasets

M5 and FreshRetailNet are never joined. Each has its own database, data contract and read-only connection. Every
evidence record carries a `dataset` field. No dollar, revenue, margin, physical-unit or lost-sales value is computed
for FreshRetailNet.

## 6. Withheld from the public release: individual M5 observations

The M5 redistribution terms have not been confirmed, so the public repository contains no individual M5
observations: no unit, price, forecast, error or dollar value for a single item, item-region or item-week. Aggregate
results are kept. The release build withholds or redacts, and lists every affected file in its manifest:

| Withheld | Content | How to regenerate locally (after `make data`) |
|---|---|---|
| `data/signals/dev`, `cycle`, `test`, `feeds` | SYNTHETIC promotion emails, retailer calendar, answer keys and cached model extractions, built on real M5 price cuts | `mfa/model_validation/email_gen.py` and `feed_gen.py` (email wording needs the API) |
| `reports/MFA_Audit_Trail.jsonl`, `rootcause_cases_*.csv`, `usefulness_*.csv`, `forecast_worst_series*.csv`, `verify_demo.json`, one historical S&OP summary | Item-level proposals, injected cases, worst series and examples | `make eval`, `make cycle`, `uv run python -m mfa.cli verify-demo` |
| Per-case evidence files under `docs/phase*/` that name M5 items (JSON and CSV) | Case-level investigation inputs and outcomes | The commands named in each evidence package |
| The M5 worked investigation example; item-level lines in evidence packages, the handbook and validation reports | Single-item values | Same as above |
| `data/signals/real/extractions_*.jsonl` | Model extractions quoting announcement text verbatim | `uv run python -m mfa.cli real-announcements-eval` after restoring the excerpts from the source URLs |

Consequences: the offline evaluation regression gate needs the withheld promotion set. In the public release it
skips with a stated reason; the repository root carries a `PUBLIC_RELEASE` marker, and only there may the gate skip.
Anywhere else a missing set fails the gate. The recorded aggregate results stay in `reports/`. The workspace shows no
real M5 case: its planning pages use the SYNTHETIC demonstration package in `ui/demo_bundle/` (product ids
`SYN-HB-NNNN` and `SYN-HH-NNNN`, rebuilt with `make demo-package`), and every planning page labels it as synthetic.
