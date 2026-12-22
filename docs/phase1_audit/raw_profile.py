"""Read-only profile of raw M5 files (writes only raw_profile.json to $OUT, default this folder)."""
import hashlib, json, os, sys
import duckdb, pandas as pd, numpy as np
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
RAW = str(ROOT / "data/raw")
OUT = Path(os.environ.get("OUT", Path(__file__).resolve().parent))
out = {}
def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(1 << 20): h.update(b)
    return h.hexdigest()
for f in ["sales_train_evaluation.csv", "calendar.csv", "sell_prices.csv"]:
    p = f"{RAW}/{f}"
    out[f] = {"bytes": os.path.getsize(p), "sha256": sha(p)}
sales = pd.read_csv(f"{RAW}/sales_train_evaluation.csv")
dcols = [c for c in sales.columns if c.startswith("d_")]
idc = [c for c in sales.columns if not c.startswith("d_")]
s = out["sales_train_evaluation.csv"]
s.update(rows=len(sales), cols=sales.shape[1], id_cols=idc, day_cols=len(dcols), first_d=dcols[0], last_d=dcols[-1],
         dtypes={c: str(sales[c].dtype) for c in idc}, day_dtype=str(sales[dcols].dtypes.value_counts().to_dict()),
         nulls_id=int(sales[idc].isna().sum().sum()), nulls_days=int(sales[dcols].isna().sum().sum()),
         dup_id=int(sales["id"].duplicated().sum()), dup_item_store=int(sales.duplicated(["item_id","store_id"]).sum()),
         n_items=sales.item_id.nunique(), n_stores=sales.store_id.nunique(), n_states=sales.state_id.nunique(),
         n_cats=sales.cat_id.nunique(), n_depts=sales.dept_id.nunique(),
         items_by_cat=sales.groupby("cat_id").item_id.nunique().to_dict(),
         rows_by_cat=sales.groupby("cat_id").size().to_dict(),
         depts=sorted(sales.dept_id.unique().tolist()), stores=sorted(sales.store_id.unique().tolist()),
         stores_by_state=sales.groupby("state_id").store_id.nunique().to_dict())
U = sales[dcols].to_numpy()
s["neg_units"] = int((U < 0).sum()); s["nonint_units"] = int((np.abs(U - np.round(U)) > 1e-9).sum())
s["total_units_all"] = float(U.sum())
s["units_by_cat_all"] = {k: float(v) for k, v in sales.groupby("cat_id")[dcols].sum().sum(axis=1).items()}
s["zero_share_all"] = float((U == 0).mean())
# leading zeros (pre-first-sale) share, in-scope
ins = sales[sales.cat_id.isin(["HOBBIES","HOUSEHOLD"])].reset_index(drop=True)
Ui = ins[dcols].to_numpy()
first = np.where((Ui > 0).any(1), (Ui > 0).argmax(1), Ui.shape[1])
s["inscope"] = dict(rows=len(ins), items=ins.item_id.nunique(), stores=ins.store_id.nunique(),
    depts=ins.groupby("cat_id").dept_id.unique().apply(list).to_dict(), item_state=int(ins[["item_id","state_id"]].drop_duplicates().shape[0]),
    total_units=float(Ui.sum()), units_by_cat={k: float(v) for k,v in ins.groupby("cat_id")[dcols].sum().sum(axis=1).items()},
    units_by_state={k: float(v) for k,v in ins.groupby("state_id")[dcols].sum().sum(axis=1).items()},
    zero_share=float((Ui == 0).mean()), item_store_never_sold=int((first == Ui.shape[1]).sum()),
    item_store_first_sale_d1=int((first == 0).sum()),
    leading_zero_days=int(first[first < Ui.shape[1]].sum() + (first == Ui.shape[1]).sum() * Ui.shape[1]),
    units_last2days=float(Ui[:, -2:].sum()), units_d1939=float(Ui[:, :1939].sum()))
cal = pd.read_csv(f"{RAW}/calendar.csv", parse_dates=["date"])
c = out["calendar.csv"]
c.update(rows=len(cal), cols=cal.shape[1], columns=cal.columns.tolist(), dtypes={k: str(v) for k, v in cal.dtypes.items()},
    min_date=str(cal.date.min().date()), max_date=str(cal.date.max().date()), first_d=cal.d.iloc[0], last_d=cal.d.iloc[-1],
    nulls={k: int(v) for k, v in cal.isna().sum().items()}, dup_d=int(cal.d.duplicated().sum()), dup_date=int(cal.date.duplicated().sum()),
    gaps=int((cal.date.diff().dt.days.fillna(1) != 1).sum()), n_weeks=int(cal.wm_yr_wk.nunique()),
    days_per_week=cal.groupby("wm_yr_wk").size().value_counts().to_dict(),
    first_weekday=cal.weekday.iloc[0], wm_yr_wk_min=int(cal.wm_yr_wk.min()), wm_yr_wk_max=int(cal.wm_yr_wk.max()),
    event_days=int(cal.event_name_1.notna().sum()), event2_days=int(cal.event_name_2.notna().sum()),
    event_types=cal.event_type_1.value_counts().to_dict(), weekday_check=bool((cal.date.dt.day_name() == cal.weekday).all()))
# weeks per wm year (52 vs 53)
cal["wy"] = cal.wm_yr_wk // 100
c["weeks_per_wm_year"] = cal.groupby("wy").wm_yr_wk.nunique().to_dict()
# sales-day range
sd = cal[cal.d.isin(dcols)]
c["sales_days"] = dict(n=len(sd), min=str(sd.date.min().date()), max=str(sd.date.max().date()),
    complete_weeks=int((sd.groupby("wm_yr_wk").size() == 7).sum()), partial_weeks=sd.groupby("wm_yr_wk").size()[lambda x: x < 7].to_dict(),
    first_complete_week=int(sd.wm_yr_wk.min()), last_complete_week=int(sd.groupby("wm_yr_wk").size()[lambda x: x==7].index.max()))
con = duckdb.connect()
pp = f"{RAW}/sell_prices.csv"
p = out["sell_prices.csv"]
r = con.execute(f"""select count(*), count(distinct item_id), count(distinct store_id), min(wm_yr_wk), max(wm_yr_wk),
  count(*) filter (where sell_price is null), count(*) filter (where sell_price <= 0), min(sell_price), max(sell_price),
  count(distinct item_id||store_id) from read_csv_auto('{pp}')""").fetchone()
p.update(rows=r[0], items=r[1], stores=r[2], wk_min=r[3], wk_max=r[4], null_price=r[5], nonpos_price=r[6], min_price=r[7], max_price=r[8], item_store=r[9])
p["dup_key"] = con.execute(f"select count(*) from (select store_id,item_id,wm_yr_wk,count(*) n from read_csv_auto('{pp}') group by all having n>1)").fetchone()[0]
p["schema"] = con.execute(f"describe select * from read_csv_auto('{pp}')").fetchall()
p["inscope_rows"] = con.execute(f"select count(*) from read_csv_auto('{pp}') where item_id like 'HOBBIES\\_%' escape '\\' or item_id like 'HOUSEHOLD\\_%' escape '\\'").fetchone()[0]
p["rows_by_cat"] = dict(con.execute(f"select split_part(item_id,'_',1), count(*) from read_csv_auto('{pp}') group by 1").fetchall())
# price rows per item-store: first price week vs first sale
json.dump(out, open(OUT / "raw_profile.json", "w"), indent=1, default=str)
print(json.dumps(out, indent=1, default=str))
