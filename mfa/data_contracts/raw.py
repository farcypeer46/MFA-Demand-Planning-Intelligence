"""Raw data contracts: checked on the full source files BEFORE any pivot, coercion, dedupe, aggregation or filtering.

A violation raises `ContractViolation` with one line per broken rule (rule code, count, up to 5 example keys).
Nothing is repaired silently: missing POS is never turned into 0 and duplicates are never resolved by keep-last.

Missingness kinds kept apart (handbook data dictionary):
    absent price row            item not priced in that store-week (normal: not listed / not on sale) -> allowed
    price row with a missing value  a broken record -> violation `price_value_missing`
    missing sales value         a broken record -> violation `sales_value_missing` (never read as 0)
    genuine zero                an observed zero sale -> allowed
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from mfa.data_contracts.ids import SYNTHETIC_CATEGORY

SALES_ID_COLS = ("id", "item_id", "dept_id", "cat_id", "store_id", "state_id")
CAL_COLS = ("date", "wm_yr_wk", "d")
PRICE_COLS = ("store_id", "item_id", "wm_yr_wk", "sell_price")
ITEM_RE = re.compile(r"^(?P<cat>[A-Z]+)_(?P<dept>\d+)_(?P<num>\d{3})$")
SYN_ITEM_RE = re.compile(r"^SYN-(?P<pfx>H[BH])-(?P<num>\d{4})$")  # SYNTHETIC demonstration ids (ADR-047)
STORE_RE = re.compile(r"^(?P<state>[A-Z]{2})_(?P<n>\d+)$")
D_RE = re.compile(r"^d_(\d+)$")


class ContractViolation(RuntimeError):
    """Raw data broke a hard contract. The run stops with this message."""


@dataclass
class ContractReport:
    """Collected rule failures (rule -> (count, examples))."""

    failures: dict[str, tuple[int, list[str]]] = field(default_factory=dict)

    def add(self, rule: str, bad: Iterable[object], detail: str = "") -> None:
        items = [str(x) for x in bad]
        if items:
            label = f"{rule}{': ' + detail if detail else ''}"
            self.failures[label] = (len(items), items[:5])

    def flag(self, rule: str, condition: bool, detail: str) -> None:
        if condition:
            self.failures[f"{rule}: {detail}"] = (1, [])

    @property
    def ok(self) -> bool:
        return not self.failures

    def raise_if_failed(self, source: str) -> None:
        if self.failures:
            lines = [f"  - {rule}: {n} case(s); e.g. {ex}" for rule, (n, ex) in self.failures.items()]
            raise ContractViolation(f"Raw data contract failed for {source}:\n" + "\n".join(lines))


def _missing_cols(df: pd.DataFrame, cols: Iterable[str]) -> list[str]:
    return [c for c in cols if c not in df.columns]


def day_columns(sales: pd.DataFrame) -> list[str]:
    cols = [c for c in sales.columns if D_RE.match(str(c))]
    return sorted(cols, key=lambda c: int(c[2:]))


def _item_parts(ids: pd.Series) -> pd.DataFrame:
    """Category and department implied by each product id. A bundle whose ids are all SYNTHETIC (`SYN-HB-1042`) uses the
    SYNTHETIC rule (category from the prefix, department `<CATEGORY>_SYN`); any other bundle uses the M5 rule, so a
    SYNTHETIC id among real ones is malformed."""
    syn = ids.str.extract(SYN_ITEM_RE)
    if len(ids) and syn["pfx"].notna().all():
        cat = syn["pfx"].map(SYNTHETIC_CATEGORY)
        return pd.DataFrame({"cat": cat, "dept": "SYN", "num": syn["num"]}, index=ids.index)
    return ids.str.extract(ITEM_RE)


def check_sales(sales: pd.DataFrame, rep: ContractReport) -> None:
    """Sales file: ids, id format and consistency, duplicate keys, and every daily value."""
    rep.flag("empty_input", sales.empty, "sales file has no rows")
    miss = _missing_cols(sales, SALES_ID_COLS)
    rep.flag("missing_columns", bool(miss), f"sales lacks {miss}")
    dcols = day_columns(sales)
    rep.flag("no_day_columns", not dcols, "sales has no d_N columns")
    if miss or sales.empty or not dcols:
        return
    nums = [int(c[2:]) for c in dcols]
    rep.flag(
        "day_columns_not_contiguous", nums != list(range(1, len(nums) + 1)), f"d_1..d_{len(nums)} expected"
    )
    for c in SALES_ID_COLS:
        rep.add("missing_id", sales.index[sales[c].isna() | (sales[c].astype(str).str.strip() == "")], c)
    ok = sales[list(SALES_ID_COLS)].notna().all(axis=1)
    s = sales[ok]
    item_m = _item_parts(s["item_id"].astype(str))
    rep.add("malformed_item_id", s.loc[item_m["cat"].isna(), "item_id"])
    store_m = s["store_id"].astype(str).str.extract(STORE_RE)
    rep.add("malformed_store_id", s.loc[store_m["state"].isna(), "store_id"])
    good = item_m["cat"].notna() & store_m["state"].notna()
    rep.add("cat_id_mismatch", s.loc[good & (item_m["cat"] != s["cat_id"]), "item_id"])
    rep.add(
        "dept_id_mismatch", s.loc[good & (item_m["cat"] + "_" + item_m["dept"] != s["dept_id"]), "item_id"]
    )
    rep.add("state_id_mismatch", s.loc[good & (store_m["state"] != s["state_id"]), "store_id"])
    rep.add("malformed_row_id", s.loc[s["id"] != s["item_id"] + "_" + s["store_id"] + "_evaluation", "id"])
    rep.add("duplicate_sales_key", s.loc[s.duplicated(["item_id", "store_id"], keep=False), "id"])
    rep.add("duplicate_row_id", s.loc[s.duplicated(["id"], keep=False), "id"])
    rep.add(
        "item_attribute_inconsistent",
        s.groupby("item_id")[["dept_id", "cat_id"]].nunique().pipe(lambda g: g.index[(g > 1).any(axis=1)]),
    )
    rep.add(
        "store_state_inconsistent", s.groupby("store_id")["state_id"].nunique().pipe(lambda g: g.index[g > 1])
    )
    vals = sales[dcols]
    numeric = vals.apply(pd.to_numeric, errors="coerce")
    non_numeric = numeric.isna() & vals.notna()
    _cells(rep, "non_numeric_sales_value", non_numeric, sales, dcols)
    _cells(rep, "sales_value_missing", vals.isna(), sales, dcols)
    arr = numeric.to_numpy(dtype=float)
    finite = np.isfinite(arr)
    _cells(rep, "non_finite_sales_value", pd.DataFrame(~finite & ~np.isnan(arr)), sales, dcols)
    with np.errstate(invalid="ignore"):
        _cells(rep, "negative_units", pd.DataFrame(finite & (arr < 0)), sales, dcols)
        _cells(
            rep, "fractional_units", pd.DataFrame(finite & (np.abs(arr - np.round(arr)) > 1e-9)), sales, dcols
        )


def _cells(rep: ContractReport, rule: str, mask: pd.DataFrame, sales: pd.DataFrame, dcols: list[str]) -> None:
    m = mask.to_numpy(dtype=bool)
    if m.any():
        r, c = np.nonzero(m)
        ids = sales["id"].astype(str).to_numpy() if "id" in sales else np.arange(len(sales)).astype(str)
        rep.add(rule, [f"{ids[i]}@{dcols[j]}" for i, j in zip(r, c, strict=True)])


def check_calendar(calendar: pd.DataFrame, sales_days: list[str], rep: ContractReport) -> None:
    """Calendar: one row per day and date, consecutive dates, d_N in order, weeks of contiguous <= 7 days."""
    rep.flag("empty_input", calendar.empty, "calendar has no rows")
    miss = _missing_cols(calendar, CAL_COLS)
    rep.flag("missing_columns", bool(miss), f"calendar lacks {miss}")
    if miss or calendar.empty:
        return
    for c in CAL_COLS:
        rep.add("calendar_missing_value", calendar.index[calendar[c].isna()], c)
    rep.add("duplicate_calendar_day", calendar.loc[calendar.duplicated("d", keep=False), "d"])
    rep.add("duplicate_calendar_date", calendar.loc[calendar.duplicated("date", keep=False), "date"])
    cal = calendar.dropna(subset=list(CAL_COLS))
    dnum = cal["d"].astype(str).str.extract(D_RE)[0]
    rep.add("malformed_calendar_day", cal.loc[dnum.isna(), "d"])
    cal = cal[dnum.notna()].assign(_n=dnum[dnum.notna()].astype(int)).sort_values("_n")
    dates = pd.to_datetime(cal["date"], errors="coerce")
    rep.add("calendar_date_unparseable", cal.loc[dates.isna(), "d"])
    gaps = dates.diff().dt.days.iloc[1:]
    rep.add("calendar_gap", cal["d"].iloc[1:][gaps.to_numpy() != 1])
    rep.add("calendar_day_numbering_gap", cal["d"].iloc[1:][np.diff(cal["_n"].to_numpy()) != 1])
    wk = cal["wm_yr_wk"].to_numpy()
    change = np.r_[True, wk[1:] != wk[:-1]]
    rep.add("calendar_week_not_contiguous", pd.Series(wk[change]).loc[lambda s: s.duplicated()])
    sizes = cal.groupby("wm_yr_wk").size()
    rep.add("calendar_week_over_7_days", sizes.index[sizes > 7])
    rep.add("sales_day_not_in_calendar", sorted(set(sales_days) - set(cal["d"]), key=lambda c: int(c[2:])))


def check_prices(prices: pd.DataFrame, rep: ContractReport) -> None:
    """Prices: keys present, no duplicate store x item x week, values present, finite and positive."""
    rep.flag("empty_input", prices.empty, "price file has no rows")
    miss = _missing_cols(prices, PRICE_COLS)
    rep.flag("missing_columns", bool(miss), f"prices lack {miss}")
    if miss or prices.empty:
        return
    for c in ("store_id", "item_id", "wm_yr_wk"):
        rep.add("price_missing_key", prices.index[prices[c].isna()], c)
    key = (
        prices["item_id"].astype(str)
        + "|"
        + prices["store_id"].astype(str)
        + "|"
        + prices["wm_yr_wk"].astype(str)
    )
    rep.add("duplicate_price_key", key[prices.duplicated(["store_id", "item_id", "wm_yr_wk"], keep=False)])
    v = pd.to_numeric(prices["sell_price"], errors="coerce")
    rep.add("price_value_missing", key[prices["sell_price"].isna()])
    rep.add("price_value_non_numeric", key[v.isna() & prices["sell_price"].notna()])
    arr = v.to_numpy(dtype=float)
    rep.add("price_non_finite", key[np.isinf(arr)])
    with np.errstate(invalid="ignore"):
        rep.add("price_non_positive", key[np.isfinite(arr) & (arr <= 0)])


def check_relationships(
    sales: pd.DataFrame, calendar: pd.DataFrame, prices: pd.DataFrame, rep: ContractReport
) -> None:
    """Every price row maps to a sales item x store and to a calendar week."""
    pairs = set(zip(sales["item_id"], sales["store_id"], strict=True))
    pk = list(zip(prices["item_id"], prices["store_id"], strict=True))
    rep.add("price_without_sales_series", sorted({f"{a}|{b}" for a, b in pk if (a, b) not in pairs}))
    weeks = set(calendar["wm_yr_wk"].dropna().astype(int))
    rep.add("price_week_not_in_calendar", sorted(set(prices["wm_yr_wk"].dropna().astype(int)) - weeks))


def validate_raw(sales: pd.DataFrame, calendar: pd.DataFrame, prices: pd.DataFrame, source: str) -> None:
    """All raw contracts on the unfiltered inputs. Raises ContractViolation listing every broken rule."""
    rep = ContractReport()
    check_sales(sales, rep)
    check_calendar(calendar, day_columns(sales) if "id" in sales else [], rep)
    check_prices(prices, rep)
    if rep.ok:
        check_relationships(sales, calendar, prices, rep)
    rep.raise_if_failed(source)


def check_crosswalk(xwalk: pd.DataFrame, key_cols: tuple[str, ...], value_col: str) -> None:
    """A crosswalk maps one key to one value and one value to one key (no silent keep-last)."""
    rep = ContractReport()
    rep.flag("empty_input", xwalk.empty, "crosswalk has no rows")
    for c in (*key_cols, value_col):
        if c in xwalk:
            rep.add("crosswalk_missing_value", xwalk.index[xwalk[c].isna()], c)
    rep.add("duplicate_crosswalk_key", xwalk.loc[xwalk.duplicated(list(key_cols), keep=False), key_cols[0]])
    rep.add("duplicate_crosswalk_value", xwalk.loc[xwalk.duplicated([value_col], keep=False), value_col])
    rep.raise_if_failed("retailer item crosswalk")


def assert_join_cardinality(
    left: pd.DataFrame, right: pd.DataFrame, on: list[str], kind: str, name: str
) -> None:
    """kind 'm:1': right keys unique; '1:1': both unique. Raises ContractViolation naming the join."""
    rep = ContractReport()
    rep.add("join_right_key_not_unique", right.loc[right.duplicated(on, keep=False), on[0]], name)
    if kind == "1:1":
        rep.add("join_left_key_not_unique", left.loc[left.duplicated(on, keep=False), on[0]], name)
    rep.raise_if_failed(f"join {name}")
