"""Phase 1 read-only audit analysis. Rebuilds Layer 1 IN MEMORY (writes nothing to the project) and measures."""
import hashlib, json, os, sys, time
from pathlib import Path
import numpy as np, pandas as pd, duckdb
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from pathlib import Path
from mfa.config import load_config
from mfa.ingestion.adapters.m5 import M5Adapter
from mfa.ingestion.build import build_layer1, _state_aggregate
from mfa.ingestion.panel import to_weekly
from mfa.ingestion.unconstrain import detect_false_zeros, _zero_runs
from mfa.ingestion.promo import PromoRule, promo_flags, temporary_promo_flags
from mfa.model_validation.feed_gen import price_cut_episodes
OUT = Path(os.environ.get("OUT", Path(__file__).resolve().parent))
R = {}
t0 = time.time()
cfg = load_config()
s = cfg.settings
bundle = M5Adapter(cfg.path("raw"), tuple(cfg.context.categories_in_scope)).load()
R["bundle"] = dict(sales_rows=len(bundle.sales), sales_cols=bundle.sales.shape[1], cal_rows=len(bundle.calendar), price_rows=len(bundle.prices))
out = build_layer1(bundle, cfg)
p = out.panel; fz = out.false_zeros
R["t_build_s"] = round(time.time() - t0, 1)
n, D = p.units.shape; Wk = len(p.weeks)
onsale_day = p.on_sale_day
R["panel"] = dict(series=n, days=D, weeks=Wk, days_in_complete_weeks=int((p.day_week >= 0).sum()), dropped_days=p.days.loc[p.day_week < 0, "d"].tolist(),
  price_matrix_shape=list(p.price.shape), store_weeks_priced=int(np.isfinite(p.price).sum()), store_weeks_total=int(p.price.size),
  on_sale_days=int(onsale_day.sum()), price_rows_in=len(bundle.prices), price_rows_dupkey=int(bundle.prices.duplicated(["item_id","store_id","wm_yr_wk"]).sum()),
  price_rows_outside_weeks=int((~bundle.prices["wm_yr_wk"].isin(p.weeks)).sum()))
# compare rebuilt table with DB
con = duckdb.connect(str(ROOT / "data/processed/mfa.duckdb"), read_only=True)
db = con.execute("select * from sales_weekly order by item_id, state_id, week_idx").df()
mem = out.sales_weekly.sort_values(["item_id","state_id","week_idx"]).reset_index(drop=True)
cmp = {}
for c in db.columns:
    a, b = db[c].to_numpy(), mem[c].to_numpy()
    if a.dtype.kind == "f" or b.dtype.kind == "f":
        a = a.astype(float); b = b.astype(float)
        cmp[c] = int((~((a == b) | (np.isnan(a) & np.isnan(b)))).sum())
    else:
        cmp[c] = int((a.astype(str) != b.astype(str)).sum())
R["db_vs_rebuild_mismatches"] = cmp
R["db_rows"] = len(db); R["mem_rows"] = len(mem)
# logical table hash (sorted rows, fixed column order, canonical float repr)
def logical_hash(df):
    h = hashlib.sha256()
    h.update(("|".join(f"{c}:{df[c].dtype}" for c in df.columns)).encode())
    h.update(pd.util.hash_pandas_object(df, index=False).values.tobytes())
    return h.hexdigest()[:16]
R["logical_hash_db"] = logical_hash(db); R["logical_hash_mem"] = logical_hash(mem[db.columns])
# ---------------- reconciliation
U = p.units
dw = p.day_week
weekly_store = to_weekly(U, dw, Wk)
idx = p.index
R["recon_overall"] = dict(raw_all_days=float(U.sum()), raw_complete_week_days=float(U[:, dw >= 0].sum()), dropped_partial_days=float(U[:, dw < 0].sum()),
  weekly_store=float(weekly_store.sum()), db_units=float(db.units.sum()), db_unconstrained=float(db.unconstrained_units.sum()))
def grp_sum(keycols):
    raw = pd.DataFrame(U[:, dw >= 0].sum(1), columns=["raw"]).join(idx[keycols]).groupby(keycols)["raw"].sum()
    drop = pd.DataFrame(U[:, dw < 0].sum(1), columns=["drop"]).join(idx[keycols]).groupby(keycols)["drop"].sum()
    dbs = db.groupby(keycols)[["units","unconstrained_units"]].sum()
    return pd.concat([raw, drop, dbs], axis=1)
R["recon_cat"] = grp_sum(["cat_id"]).reset_index().to_dict("records")
R["recon_state"] = grp_sum(["state_id"]).reset_index().to_dict("records")
R["recon_cat_state"] = grp_sum(["cat_id","state_id"]).reset_index().to_dict("records")
it = "HOBBIES_1_001"
m = (idx.item_id == it) & (idx.state_id == "CA")
R["recon_item"] = dict(item=it, state="CA", raw=float(U[m.to_numpy()][:, dw >= 0].sum()), db=float(db[(db.item_id == it) & (db.state_id == "CA")].units.sum()))
r0 = int(np.flatnonzero(((idx.item_id == "HOUSEHOLD_1_118") & (idx.store_id == "TX_2")).to_numpy())[0])
wpos = 200
days_w = np.flatnonzero(dw == wpos)
R["recon_item_store_week"] = dict(item="HOUSEHOLD_1_118", store="TX_2", week_idx=wpos + 1, wm_yr_wk=int(p.weeks[wpos]),
  days=p.days.loc[days_w, "d"].tolist(), dates=[str(x.date()) for x in p.days.loc[days_w, "date"]], daily=U[r0, days_w].tolist(), weekly=float(weekly_store[r0, wpos]),
  store_price=float(p.price[r0, wpos]))
st = db[(db.item_id == "HOUSEHOLD_1_118") & (db.state_id == "TX") & (db.week_idx == wpos + 1)]
R["recon_item_store_week"]["state_row"] = st.to_dict("records")
R["recon_item_store_week"]["tx_stores"] = {idx.at[r, "store_id"]: [float(weekly_store[r, wpos]), float(p.price[r, wpos])] for r in np.flatnonzero(((idx.item_id == "HOUSEHOLD_1_118") & (idx.state_id == "TX")).to_numpy())}
# sales value
val_store = np.nansum(weekly_store * p.price)
R["sales_value"] = dict(store_level_usd=float(val_store), state_level_mean_price_usd=float(np.nansum(db.units * db.price)),
  units_sold_without_store_price=float((weekly_store * np.isnan(p.price)).sum()))
# ---------------- false zeros
fl = fz.flagged; ina = fz.inactive
runs = out.false_zero_runs
R["fz"] = dict(runs=len(runs), flagged_days=int(fl.sum()), inactive_runs=int(fz.inactive_runs), inactive_days=int(ina.sum()),
  imputed_units_daily=float((fz.unconstrained - U).sum()), on_sale_days=int(onsale_day.sum()),
  flagged_share_on_sale_days=float(fl.sum() / onsale_day.sum()),
  lam_quantiles={q: float(runs.lam.quantile(q)) for q in (0, .1, .25, .5, .75, .9, 1)},
  len_quantiles={q: float(runs.length.quantile(q)) for q in (0, .1, .25, .5, .75, .9, 1)},
  len_counts=runs.length.clip(upper=29).value_counts().sort_index().to_dict(),
  runs_lam_lt1=int((runs.lam < 1).sum()), runs_ending_last_day=None)
# candidate-run enumeration with both formulas
cand = []
min_hist = max(1, s.false_zero.trailing_days // 2)
TD = s.false_zero.trailing_days
for i in range(n):
    sidx = np.flatnonzero(onsale_day[i])
    if sidx.size == 0: continue
    v = U[i, sidx]
    csum = np.concatenate([[0.0], np.cumsum(v)]); cnz = np.concatenate([[0], np.cumsum(v > 0)])
    for start, L in _zero_runs(v == 0):
        if L < s.false_zero.min_run_days or start < min_hist: continue
        lo = max(0, start - TD); w = start - lo
        lam = (csum[start] - csum[lo]) / w
        if lam <= 0: continue
        pnz = (cnz[start] - cnz[lo]) / w
        first_day = int(sidx[start]); last_day = int(sidx[start + L - 1])
        cand.append((i, first_day, last_day, L, w, lam, pnz, last_day == D - 1 or start + L == sidx.size, last_day - first_day + 1))
C = pd.DataFrame(cand, columns=["series","first_day","last_day","L","window","lam","pnz","ends_at_series_end","calendar_span"])
C["P_pois"] = np.exp(-C.lam * C.L); C["P_bern"] = (1 - C.pnz) ** C.L
C["flag_pois"] = C.P_pois < s.false_zero.p_threshold; C["flag_bern"] = C.P_bern < s.false_zero.p_threshold
C["too_long"] = C.L > s.false_zero.max_run_days
C["mean_size_nonzero"] = C.lam / C.pnz
C.to_parquet(OUT / "candidate_runs.parquet")
imp = C[C.flag_pois & ~C.too_long]
R["fz_formula"] = dict(candidates=len(C), pois_flag=int(C.flag_pois.sum()), bern_flag=int(C.flag_bern.sum()), both=int((C.flag_pois & C.flag_bern).sum()),
  pois_only=int((C.flag_pois & ~C.flag_bern).sum()), bern_only=int((~C.flag_pois & C.flag_bern).sum()),
  imputed_runs_pois=len(imp), imputed_runs_also_bern=int(imp.flag_bern.sum()),
  imputed_days_pois=int(imp.L.sum()), imputed_days_also_bern=int(imp[imp.flag_bern].L.sum()),
  imputed_units_pois=float((imp.L * imp.lam).sum()), imputed_units_pois_not_bern=float((imp[~imp.flag_bern].L * imp[~imp.flag_bern].lam).sum()),
  imputed_runs_window_lt28=int((imp.window < 28).sum()), imputed_runs_span_gt_L=int((imp.calendar_span > imp.L).sum()),
  imputed_runs_at_series_end=int(imp.ends_at_series_end.sum()), imputed_units_at_series_end=float((imp[imp.ends_at_series_end].L * imp[imp.ends_at_series_end].lam).sum()),
  inactive_runs=int((C.flag_pois & C.too_long).sum()), inactive_runs_at_end=int((C.flag_pois & C.too_long & C.ends_at_series_end).sum()),
  mean_size_nonzero_median_imputed=float(imp.mean_size_nonzero.median()), pnz_median_imputed=float(imp.pnz.median()), lam_median_imputed=float(imp.lam.median()))
# examples
ex = []
picks = []
for cat, stt in (("HOBBIES","CA"),("HOUSEHOLD","TX"),("HOBBIES","WI"),("HOUSEHOLD","CA")):
    ids = set(np.flatnonzero(((idx.cat_id == cat) & (idx.state_id == stt)).to_numpy()))
    sub = imp[imp.series.isin(ids) & (imp.first_day > 1000)].sort_values(["series","first_day"])
    picks.append(sub.iloc[0])
pn = C[C.flag_pois & ~C.flag_bern & ~C.too_long].sort_values(["series","first_day"]); picks.append(pn.iloc[len(pn)//2])
lg = C[C.flag_pois & C.too_long].sort_values(["series","first_day"]); picks.append(lg.iloc[0])
nf = C[~C.flag_pois & (C.L >= 10)].sort_values(["series","first_day"]); picks.append(nf.iloc[len(nf)//3])
for r in picks:
    i = int(r.series); sidx = np.flatnonzero(onsale_day[i]); pos = int(np.searchsorted(sidx, r.first_day))
    lo = max(0, pos - TD); win_days = sidx[lo:pos]
    ex.append(dict(item=idx.at[i,"item_id"], store=idx.at[i,"store_id"], run_first=p.days.at[int(r.first_day),"d"], run_first_date=str(p.days.at[int(r.first_day),"date"].date()),
      run_last=p.days.at[int(r.last_day),"d"], L=int(r.L), window_days=len(win_days), window_first=p.days.at[int(win_days[0]),"d"], window_last=p.days.at[int(win_days[-1]),"d"],
      window_units=U[i, win_days].astype(int).tolist(), window_sum=float(U[i, win_days].sum()), nonzero_days=int((U[i, win_days] > 0).sum()),
      lam=float(r.lam), pnz=float(r.pnz), P_pois=float(r.P_pois), P_bern=float(r.P_bern), flag_pois=bool(r.flag_pois), too_long=bool(r.too_long),
      imputed_per_day=float(fz.unconstrained[i, int(r.first_day)]) , flagged_mask=bool(fl[i, int(r.first_day)]), inactive_mask=bool(ina[i, int(r.first_day)]),
      raw_run_units=float(U[i, int(r.first_day):int(r.last_day)+1].sum()), unconstrained_run_units=float(fz.unconstrained[i, int(r.first_day):int(r.last_day)+1].sum()),
      after_run_next7=U[i, int(r.last_day)+1:int(r.last_day)+8].astype(int).tolist()))
R["fz_examples"] = ex
# weekday pattern in imputed days
wd = p.days["weekday"].to_numpy()
R["fz_flag_by_weekday"] = pd.Series(wd[np.nonzero(fl)[1]]).value_counts().to_dict()
# ---------------- origin dependence of false zeros and inactive
def asof_fz(T):
    Dt = 7 * (T + 1)
    r = detect_false_zeros(U[:, :Dt], onsale_day[:, :Dt], s.false_zero.min_run_days, TD, s.false_zero.p_threshold, s.false_zero.max_run_days)
    full_unc = fz.unconstrained[:, :Dt]; full_fl = fl[:, :Dt]; full_in = ina[:, :Dt]
    dfl = full_fl != r.flagged; din = full_in != r.inactive
    unc_diff = full_unc - r.unconstrained
    # weekly state aggregation of difference
    wk_diff = to_weekly(unc_diff, dw[:Dt], T + 1)
    _, sdiff = _state_aggregate(idx, wk_diff, "sum")
    last8 = np.abs(sdiff[:, max(0, T - 7):T + 1])
    # inactive -> price_eff for store-weeks
    return dict(origin_pos=T, origin_week_idx=T + 1, last_day=p.days.at[Dt - 1, "d"], days_flag_differ=int(dfl.sum()), days_flag_full_not_asof=int((full_fl & ~r.flagged).sum()),
      days_flag_asof_not_full=int((~full_fl & r.flagged).sum()), days_inactive_differ=int(din.sum()), days_inactive_full_not_asof=int((full_in & ~r.inactive).sum()),
      days_inactive_asof_not_full=int((~full_in & r.inactive).sum()),
      daily_unc_abs_diff_units=float(np.abs(unc_diff).sum()), item_state_weeks_changed=int((np.abs(sdiff) > 1e-9).sum()),
      item_state_weeks_changed_last8=int((last8 > 1e-9).sum()), abs_units_changed_last8=float(last8.sum()), series_changed_last8=int((last8 > 1e-9).any(1).sum()))
R["fz_origin_dependence"] = [asof_fz(230), asof_fz(263)]
# ---------------- promotions
rule = PromoRule.from_config(cfg)
price_s = db.price.to_numpy().reshape(-1, Wk); cut_s = db.price_cut_flag.to_numpy().reshape(-1, Wk); promo_s = db.promo_flag.to_numpy().reshape(-1, Wk)
onsale_s = db.on_sale.to_numpy().reshape(-1, Wk)
R["promo_counts"] = dict(on_sale_weeks=int(onsale_s.sum()), price_cut_weeks=int(cut_s.sum()), promo_weeks=int(promo_s.sum()), share_promo_of_cut=float(promo_s.sum() / cut_s.sum()),
  share_cut_of_onsale=float(cut_s.sum() / onsale_s.sum()), share_promo_of_onsale=float(promo_s.sum() / onsale_s.sum()))
hist = 264
R["promo_counts_hist_le264"] = dict(price_cut_weeks=int(cut_s[:, :hist].sum()), promo_weeks=int(promo_s[:, :hist].sum()), share=float(promo_s[:, :hist].sum() / cut_s[:, :hist].sum()))
# own episode classification
eps = []
for i in np.flatnonzero(cut_s.any(1)):
    d = np.diff(np.r_[0, cut_s[i].astype(int), 0]); ks = np.flatnonzero(d == 1); js = np.flatnonzero(d == -1) - 1
    from mfa.ingestion.promo import reference_price
    ref = reference_price(price_s[i:i+1], rule.lookback)[0]
    for k, j in zip(ks, js):
        after_all = price_s[i, j + 1: j + 1 + rule.return_weeks]; after = after_all[np.isfinite(after_all)]
        returned = after.size > 0 and after.max() >= rule.return_share * ref[k]
        end_of_data = j + rule.return_weeks > Wk - 1
        nxt = price_s[i, j + 1] if j + 1 < Wk else np.nan
        if j + 1 >= Wk: reason = "data_end"
        elif not np.isfinite(nxt): reason = "price_missing_next_week"
        elif np.isfinite(ref[j + 1]) and nxt >= rule.threshold * ref[j + 1]: reason = "price_back_above_90pct_of_ref"
        else: reason = "ref_decayed_to_cut_price"
        eps.append(dict(series=i, k=k, j=j, length=j - k + 1, returned=returned, after_n=after.size, after_window_full=not end_of_data, end_reason=reason,
                        depth=1 - price_s[i, k] / ref[k], hindsight_flag=bool(promo_s[i, k])))
E = pd.DataFrame(eps)
E["class_flagcode"] = np.where(E.returned, "temporary", np.where(E.after_window_full, "markdown", "unresolved_counted_as_promo"))
E["class_feedgen"] = np.where(E.after_n == 0, "censored", np.where(E.returned, "temporary", "markdown"))
fg = price_cut_episodes(db, rule.lookback, rule.return_weeks, rule.return_share)
R["episodes"] = dict(total_own=len(E), flagcode=E.class_flagcode.value_counts().to_dict(), feedgen_own=E.class_feedgen.value_counts().to_dict(),
  feedgen_fn_total=len(fg), feedgen_fn_temporary=int(fg.temporary.sum()), feedgen_fn_censored=int(fg.censored.sum()), feedgen_fn_markdown=int((~fg.temporary & ~fg.censored).sum()),
  censored_by_reason=E[E.after_n == 0].end_reason.value_counts().to_dict(), censored_at_data_end=int(((E.after_n == 0) & ~E.after_window_full).sum()),
  censored_mid_data_price_missing=int(((E.after_n == 0) & E.after_window_full).sum()),
  length_counts=E.length.clip(upper=9).value_counts().sort_index().to_dict(), length_by_class=E.groupby("class_feedgen").length.describe().round(2).to_dict(),
  end_reason=E.end_reason.value_counts().to_dict(), depth_median_by_class=E.groupby("class_feedgen").depth.median().round(3).to_dict(),
  hindsight_flag_by_feedgen_class=E.groupby("class_feedgen").hindsight_flag.mean().round(3).to_dict(),
  ref_nan_episodes=int(np.isnan([reference_price(price_s[r.series:r.series+1], 8)[0][r.k] for r in E.itertuples()]).sum()))
# old-flag precision (week-weighted)
R["old_flag_precision"] = dict(all_weeks=float(promo_s.sum() / cut_s.sum()), le_264=float(promo_s[:, :hist].sum() / cut_s[:, :hist].sum()),
  num_all=int(promo_s.sum()), den_all=int(cut_s.sum()), num_le264=int(promo_s[:, :hist].sum()), den_le264=int(cut_s[:, :hist].sum()))
# hindsight vs as-of at 263 (view as-of week 264)
asof = temporary_promo_flags(price_s, cut_s, rule, as_of=263)
d = (asof[:, :264] != promo_s[:, :264])
R["promo_view_exposure"] = dict(weeks_differ_le264=int(d.sum()), by_week={int(w + 1): int(c) for w, c in zip(*np.unique(np.nonzero(d)[1], return_counts=True))},
  hindsight_true_asof_false=int((promo_s[:, :264] & ~asof[:, :264]).sum()), hindsight_false_asof_true=int((~promo_s[:, :264] & asof[:, :264]).sum()))
# store-level vs state-level cuts
cut_store = promo_flags(p.price, s.promo.discount_threshold, s.promo.lookback_weeks)
_, anycut = _state_aggregate(idx, np.where(cut_store, 1.0, np.nan), "any")
R["store_vs_state_cut"] = dict(store_cut_weeks=int(cut_store.sum()), state_weeks_with_any_store_cut=int(anycut.sum()), state_cut_weeks=int(cut_s.sum()),
  state_weeks_any_store_cut_but_no_state_cut=int(((anycut > 0) & ~cut_s).sum()), state_cut_without_any_store_cut=int(((anycut == 0) & cut_s).sum()))
# ---------------- activity / NPI
sold_w = weekly_store > 0
priced_w = np.isfinite(p.price)
first_sale = np.where(sold_w.any(1), sold_w.argmax(1), Wk); first_price = np.where(priced_w.any(1), priced_w.argmax(1), Wk)
last_sale = np.where(sold_w.any(1), Wk - 1 - sold_w[:, ::-1].argmax(1), -1); last_price = np.where(priced_w.any(1), Wk - 1 - priced_w[:, ::-1].argmax(1), -1)
R["activity_store"] = dict(item_store=n, priced_before_first_sale=int((first_price < first_sale).sum()), first_sale_before_first_price=int((first_sale < first_price).sum()),
  same_week=int((first_sale == first_price).sum()), priced_zero_weeks_before_first_sale=int(sum(max(0, fs - fp) for fs, fp in zip(first_sale, first_price))),
  last_sale_ge_8wk_before_end=int((last_sale <= Wk - 9).sum()), of_which_still_priced_at_end=int(((last_sale <= Wk - 9) & (last_price == Wk - 1)).sum()),
  price_gaps_after_first_price=int(sum(int((~priced_w[r, first_price[r]:last_price[r]+1]).sum()) for r in range(n) if last_price[r] >= 0)))
_, on_any = _state_aggregate(idx, p.price, "any")
R["inactive_price_removed_state_weeks"] = int(((on_any > 0) & ~onsale_s).sum())
fs_state = db.groupby(["item_id","state_id"]).apply(lambda g: g.loc[g.units > 0, "week_idx"].min()).rename("first_sale")
R["npi"] = dict(series=len(fs_state), first_sale_week1=int((fs_state == 1).sum()), launch_after_week1=int((fs_state > 1).sum()),
  launch_in_dev_or_later=int((fs_state >= 232).sum()), launch_after_dev_end=int((fs_state > 264).sum()),
  npi_rows=int(db.npi.sum()), npi_rows_le264=int(db[db.week_idx <= 264].npi.sum()), npi_rows_weeks_1_26_censored=int(db[(db.week_idx <= 26) & db.npi].shape[0]),
  zero_unit_onsale_weeks=int(((db.units == 0) & db.on_sale).sum()), zero_unit_offsale_weeks=int(((db.units == 0) & ~db.on_sale).sum()), units_offsale_weeks=float(db[~db.on_sale].units.sum()),
  onsale_before_launch=int((db.on_sale & (db.weeks_since_launch < 0)).sum()), weeks_since_launch_min=int(db.weeks_since_launch.min()))
# business reconciliation by cat x state
b = db.assign(imputed=db.unconstrained_units - db.units, so=db.stockout_days > 0)
R["business_cat_state"] = b.groupby(["cat_id","state_id"]).agg(pos_units=("units","sum"), unconstrained=("unconstrained_units","sum"), imputed=("imputed","sum"),
   rows=("units","size"), onsale_rows=("on_sale","sum"), so_rows=("so","sum"), stockout_days=("stockout_days","sum"), cut_rows=("price_cut_flag","sum"), promo_rows=("promo_flag","sum"), npi_rows=("npi","sum")).reset_index().to_dict("records")
R["business_total"] = dict(pos=float(b.units.sum()), unc=float(b.unconstrained_units.sum()), imputed=float(b.imputed.sum()), so_rows=int(b.so.sum()), rows=len(b), onsale=int(b.on_sale.sum()))
R["business_by_period"] = b.assign(period=np.where(b.week_idx <= 264, "hist_le264", "frozen_265_277")).groupby("period").agg(pos=("units","sum"), unc=("unconstrained_units","sum")).reset_index().to_dict("records")
R["hygiene_db"] = con.execute('select "check", severity, count(*) from hygiene_issues group by all').fetchall()
R["promo_events_by_split_source"] = con.execute("select split, source, count(*), min(start_idx), max(start_idx), min(known_from_idx), max(known_from_idx) from promo_events group by all order by all").fetchall()
R["v_promo_visible_split"] = con.execute("select e.split, count(*) from v_promo v join promo_events e using (item_id,state_id,start_idx,end_idx,known_from_idx) group by all").fetchall()
R["t_total_s"] = round(time.time() - t0, 1)
json.dump(R, open(OUT / "analysis.json", "w"), indent=1, default=str)
print("done", R["t_total_s"])
