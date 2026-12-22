"""M5 (Walmart) adapter: reads the real Kaggle files, validates the FULL files against the raw contracts, then
keeps only the categories in scope and records every exclusion in a row-count ledger."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from mfa.data_contracts.raw import day_columns, validate_raw
from mfa.ingestion.adapters.base import RawBundle, ledger_row

ID_COLS = ["id", "item_id", "dept_id", "cat_id", "store_id", "state_id"]


@dataclass(frozen=True)
class M5Adapter:
    """Reads `sales_train_evaluation.csv`, `calendar.csv`, `sell_prices.csv` from `raw_dir`."""

    raw_dir: Path
    categories: tuple[str, ...]
    name: str = "m5"

    def paths(self) -> list[Path]:
        return [self.raw_dir / f for f in ("sales_train_evaluation.csv", "calendar.csv", "sell_prices.csv")]

    def load(self) -> RawBundle:
        """Load, validate (unfiltered), then filter to `categories` with a ledger of what was excluded."""
        sales_path, cal_path, price_path = self.paths()
        for p in (sales_path, cal_path, price_path):
            if not p.exists():
                raise FileNotFoundError(
                    f"Missing M5 file {p}. Run `make data` (needs Kaggle rules accepted)."
                )
        sales = pd.read_csv(sales_path, dtype={c: "string" for c in ID_COLS})
        sales[ID_COLS] = sales[ID_COLS].astype(object)
        calendar = pd.read_csv(cal_path)
        prices = pd.read_csv(price_path, dtype={"store_id": object, "item_id": object})
        validate_raw(sales, calendar, prices, "M5 raw files")
        calendar["date"] = pd.to_datetime(calendar["date"])
        return filter_bundle(sales, calendar, prices, self.categories)


def filter_bundle(
    sales: pd.DataFrame, calendar: pd.DataFrame, prices: pd.DataFrame, categories: tuple[str, ...]
) -> RawBundle:
    """Category filter after validation, with ledger rows for the input, the exclusion and the kept data."""
    dcols = day_columns(sales)
    keep = sales["cat_id"].isin(categories)
    pkeep = prices["item_id"].str.split("_").str[0].isin(categories)
    ledger = [
        ledger_row("raw_sales", sales, dcols, "all categories, before any filter"),
        ledger_row(
            "excluded_out_of_scope_category", sales[~keep], dcols, f"categories not in {list(categories)}"
        ),
        ledger_row("in_scope_sales", sales[keep], dcols, f"categories {list(categories)}"),
        {
            "stage": "raw_prices",
            "rows": len(prices),
            "items": prices["item_id"].nunique(),
            "item_stores": len(prices[["item_id", "store_id"]].drop_duplicates()),
            "units": None,
            "detail": "all categories",
        },
        {
            "stage": "excluded_out_of_scope_prices",
            "rows": int((~pkeep).sum()),
            "items": prices.loc[~pkeep, "item_id"].nunique(),
            "item_stores": None,
            "units": None,
            "detail": "price rows of excluded categories",
        },
        {
            "stage": "raw_calendar_days",
            "rows": len(calendar),
            "items": None,
            "item_stores": None,
            "units": None,
            "detail": f"{len(dcols)} days have sales columns",
        },
    ]
    return RawBundle(
        sales=sales[keep].reset_index(drop=True),
        calendar=calendar,
        prices=prices[pkeep].reset_index(drop=True),
        ledger=pd.DataFrame(ledger),
    )
