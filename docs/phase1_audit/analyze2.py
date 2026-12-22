import json, os, sys
from pathlib import Path
import numpy as np, pandas as pd, duckdb
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from pathlib import Path
from mfa.config import load_config
from mfa.ingestion.adapters.m5 import M5Adapter
from mfa.ingestion.panel import build_panel, to_weekly
from mfa.ingestion.build import _state_aggregate
from mfa.ingestion.promo import PromoRule, promo_flags, reference_price
from mfa.ingestion.unconstrain import detect_false_zeros, _zero_runs
from mfa.model_validation.eval_hygiene import sample_bundle
OUT = Path(os.environ.get("OUT", Path(__file__).resolve().parent))
cfg = load_config(); s = cfg.settings; R = {}
bundle = M5Adapter(cfg.path("raw"), tuple(cfg.context.categories_in_scope)).load()
p = build_panel(bundle); idx = p.index; Wk = len(p.weeks)
con = duckdb.connect(str(ROOT / "data/processed/mfa.duckdb"), read_only=True)
db = con.execute("select * from sales_weekly order by item_id, state_id, week_idx").df()
keys_db = db[["item_id","state_id"]].drop_duplicates().reset_index(drop=True)
def align(keys, arr):
    pos = {(a, b): i for i, (a, b) in enumerate(zip(keys.item_id, keys.state_id))}
    order = [pos[(a, b)] for a, b in zip(keys_db.item_id, keys_db.state_id)]
    return arr[order]
cut_s = db.price_cut_flag.to_numpy().reshape(-1, Wk); promo_s = db.promo_flag.to_numpy().reshape(-1, Wk); onsale_s = db.on_sale.to_numpy().reshape(-1, Wk); price_s = db.price.to_numpy().reshape(-1, Wk)
cut_store = promo_flags(p.price, s.promo.discount_threshold, s.promo.lookback_weeks)
keys, anycut = _state_aggregate(idx, np.where(cut_store, 1.0, np.nan), "any"); anycut = align(keys, anycut) > 0
_, allcnt = _state_aggregate(idx, np.where(cut_store, 1.0, 0.0), "sum"); allcnt = align(keys, allcnt)
_, nstores = _state_aggregate(idx, p.price, "any")
_, priced_cnt = _state_aggregate(idx, np.where(np.isfinite(p.price), 1.0, 0.0), "sum"); priced_cnt = align(keys, priced_cnt)
R["store_vs_state_cut"] = dict(store_cut_weeks=int(cut_store.sum()), state_weeks_any_store_cut=int(anycut.sum()), state_cut_weeks=int(cut_s.sum()),
  any_store_cut_but_no_state_cut=int((anycut & ~cut_s).sum()), state_cut_without_store_cut=int((~anycut & cut_s).sum()),
  state_cut_all_priced_stores_cut=int((cut_s & (allcnt == priced_cnt) & (priced_cnt > 0)).sum()))
_, on_raw = _state_aggregate(idx, p.price, "any"); on_raw = align(keys, on_raw) > 0
R["inactive_effect_state"] = dict(raw_priced_state_weeks=int(on_raw.sum()), on_sale_state_weeks=int(onsale_s.sum()), removed_by_inactive=int((on_raw & ~onsale_s).sum()),
   onsale_not_raw=int((~on_raw & onsale_s).sum()))
# 44.5% reproduction: share of cut weeks inside temporary episodes
weeks_temp = 0; weeks_unres = 0
for i in np.flatnonzero(cut_s.any(1)):
    ref = reference_price(price_s[i:i+1], 8)[0]
    d = np.diff(np.r_[0, cut_s[i].astype(int), 0])
    for k, j in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1) - 1):
        after = price_s[i, j+1:j+3]; after = after[np.isfinite(after)]
        if after.size and after.max() >= 0.95 * ref[k]: weeks_temp += j - k + 1
        elif j + 2 > Wk - 1 and not after.size: weeks_unres += j - k + 1
R["precision_reproduction"] = dict(temporary_episode_weeks=weeks_temp, all_cut_weeks=int(cut_s.sum()), share=weeks_temp / int(cut_s.sum()),
   unresolved_end_weeks=weeks_unres, temp_weeks_le264=None)
# promo calendar rows by period
feed = pd.read_csv(ROOT / "data/signals/feeds/retailer_promo_calendar.csv")
xw = pd.read_csv(ROOT / "data/signals/feeds/item_crosswalk.csv")
R["feed"] = dict(rows=len(feed), cols=feed.columns.tolist(), dtypes={k: str(v) for k, v in feed.dtypes.items()}, nulls=feed.isna().sum().to_dict(),
   dup_promo_id=int(feed.promo_id.duplicated().sum()), dup_full=int(feed.duplicated().sum()), status=feed.status.value_counts().to_dict(), regions=feed.region.value_counts().to_dict(),
   start_min=feed.start_date.min(), start_max=feed.start_date.max(), pub_min=feed.published_date.min(), pub_max=feed.published_date.max(), event_type=feed.event_type.value_counts().to_dict(),
   xw_rows=len(xw), xw_cols=xw.columns.tolist(), xw_dup_item=int(xw.item_id.duplicated().sum()), xw_dup_ri=int(xw.retailer_item_nbr.duplicated().sum()),
   unknown_ri=int((~feed.retailer_item_nbr.isin(xw.retailer_item_nbr)).sum()))
cal = con.execute("select week_idx, week_start from calendar_weekly").df()
ws = {str(pd.Timestamp(d).date()): w for w, d in zip(cal.week_idx, cal.week_start)}
feed["start_idx"] = feed.start_date.map(ws)
R["feed"]["rows_start_ge_265"] = int((feed.start_idx >= 265).sum()); R["feed"]["rows_start_263_264"] = int(feed.start_idx.isin([263, 264]).sum())
R["feed"]["rows_start_unmapped"] = int(feed.start_idx.isna().sum())
pe = con.execute("select * from promo_events").df()
R["promo_events_detail"] = dict(by_split_known_le264=pe[pe.known_from_idx <= 264].groupby("split").size().to_dict(),
   calendar_start_ge265_known_le264=int(((pe.split == "calendar") & (pe.start_idx >= 265) & (pe.known_from_idx <= 264)).sum()),
   action=pe.action.value_counts().to_dict(), dup_key=int(pe.duplicated(["item_id","state_id","start_idx","known_from_idx","source"]).sum()))
R["promo_feed_issues"] = con.execute("select issue, count(*) from promo_feed_issues group by all").fetchall()
R["recon_status"] = con.execute("select split, status, count(*) from promo_reconciliation group by all order by all").fetchall()
# --------- masking experiment re-run with detail (same code path as eval_false_zeros, same seed/sample)
sb = sample_bundle(bundle, 400, s.seed); sp = build_panel(sb); fzc = s.false_zero
on = sp.on_sale_day; units = sp.units.copy()
rate = np.where(on.sum(1) > 0, (units * on).sum(1) / np.maximum(on.sum(1), 1), 0)
fast = np.nonzero(rate >= 2.0)[0]
rng = np.random.default_rng(s.seed); masked = np.zeros(units.shape, bool); truth = units.copy(); runs = []; attempts = dict(total=0, short_series=0, overlap_or_zero=0)
for _ in range(200):
    attempts["total"] += 1
    i = int(rng.choice(fast)); sidx = np.nonzero(on[i])[0]; L = int(rng.integers(7, 22))
    if sidx.size < fzc.trailing_days + L + 10: attempts["short_series"] += 1; continue
    st = int(rng.integers(fzc.trailing_days, sidx.size - L)); cols = sidx[st:st+L]
    if masked[i, cols].any() or units[i, cols].sum() == 0: attempts["overlap_or_zero"] += 1; continue
    units[i, cols] = 0; masked[i, cols] = True; runs.append((i, cols, L))
clean = detect_false_zeros(sp.units, on, fzc.min_run_days, fzc.trailing_days, fzc.p_threshold, fzc.max_run_days)
res = detect_false_zeros(units, on, fzc.min_run_days, fzc.trailing_days, fzc.p_threshold, fzc.max_run_days)
new = res.flagged & ~clean.flagged
tp = int((res.flagged & masked).sum()); fp = int((new & ~masked).sum()); fn = int((masked & ~res.flagged).sum())
tn = int((on & ~masked & ~new).sum())
det = [res.flagged[i, c].mean() >= 0.5 for i, c, _ in runs]
inact_masked = int((res.inactive & masked).sum())
# baselines for imputation on masked days
def trailing_mean(i, cols, k):
    sidx = np.nonzero(on[i])[0]; pos = np.searchsorted(sidx, cols[0]); w = sidx[max(0, pos-k):pos]
    return truth[i, w].mean()
tm28 = np.zeros(units.shape); tm7 = np.zeros(units.shape); ly = np.zeros(units.shape)
for i, cols, L in runs:
    tm28[i, cols] = trailing_mean(i, cols, 28); tm7[i, cols] = trailing_mean(i, cols, 7)
    ly[i, cols] = truth[i, np.clip(cols - 364, 0, None)]
T = truth[masked]
def wape(f): return float(np.abs(f[masked] - T).sum() / T.sum())
def mae(f): return float(np.abs(f[masked] - T).mean())
R["masking"] = dict(sample_series=int(sp.units.shape[0]), fast_series=int(fast.size), rate_of_fast_quantiles={q: float(np.quantile(rate[fast], q)) for q in (0, .5, 1)},
  sample_rate_quantiles={q: float(np.quantile(rate, q)) for q in (0, .25, .5, .75, .9, 1)}, share_sample_series_fast=float(fast.size / sp.units.shape[0]),
  attempts=attempts, masks=len(runs), series_masked=len({i for i, _, _ in runs}), masked_days=int(masked.sum()), L_counts=pd.Series([L for _, _, L in runs]).value_counts().sort_index().to_dict(),
  cats_masked=pd.Series([sp.index.at[i, "cat_id"] for i, _, _ in runs]).value_counts().to_dict(),
  states_masked=pd.Series([sp.index.at[i, "state_id"] for i, _, _ in runs]).value_counts().to_dict(),
  TP_days=tp, FP_days=fp, FN_days=fn, TN_days=tn, day_precision=tp / (tp + fp), day_recall=tp / (tp + fn), day_f1=2 * tp / (2 * tp + fp + fn),
  run_detected=int(sum(det)), run_recall=float(np.mean(det)), masked_days_inactive=inact_masked,
  masked_days_already_flagged_in_clean=int((clean.flagged & masked).sum()),
  truth_units=float(T.sum()), imput_method_wape=wape(res.unconstrained), imput_method_mae=mae(res.unconstrained),
  no_correction_wape=wape(units), no_correction_mae=mae(units), oracle_trailing28_wape=wape(tm28), oracle_trailing7_wape=wape(tm7), same_day_last_year_wape=wape(ly),
  oracle_trailing28_mae=mae(tm28), method_bias=float((res.unconstrained[masked] - T).sum() / T.sum()))
# detection on slow series (rate < 2): mask same way, report recall by rate band
bands = [(0, 0.25), (0.25, 0.5), (0.5, 1.0), (1.0, 2.0), (2.0, 1e9)]
rng2 = np.random.default_rng(7); band_res = []
for lo, hi in bands:
    cand_i = np.nonzero((rate >= lo) & (rate < hi))[0]
    u2 = sp.units.copy(); m2 = np.zeros(u2.shape, bool); rr = []
    for _ in range(300):
        if cand_i.size == 0: break
        i = int(rng2.choice(cand_i)); sidx = np.nonzero(on[i])[0]; L = int(rng2.integers(7, 22))
        if sidx.size < 28 + L + 10: continue
        st = int(rng2.integers(28, sidx.size - L)); cols = sidx[st:st+L]
        if m2[i, cols].any() or u2[i, cols].sum() == 0: continue
        u2[i, cols] = 0; m2[i, cols] = True; rr.append((i, cols))
    if not rr: band_res.append(dict(band=f"{lo}-{hi}", masks=0)); continue
    c2 = detect_false_zeros(sp.units, on, 7, 28, 0.01, 28); r2 = detect_false_zeros(u2, on, 7, 28, 0.01, 28)
    nw = r2.flagged & ~c2.flagged
    band_res.append(dict(band=f"{lo}-{hi}", series=int(cand_i.size), masks=len(rr), run_recall=float(np.mean([r2.flagged[i, c].mean() >= .5 for i, c in rr])),
       day_precision=float((r2.flagged & m2).sum() / max(nw.sum(), 1)), clean_flagged_days_share_of_onsale=float(c2.flagged[cand_i].sum() / max(on[cand_i].sum(), 1))))
R["masking_by_rate_band_SUPPLEMENTARY"] = band_res
R["portfolio_rate_distribution"] = {q: float(np.quantile(np.where(p.on_sale_day.sum(1) > 0, (p.units * p.on_sale_day).sum(1) / np.maximum(p.on_sale_day.sum(1), 1), 0), q)) for q in (.25, .5, .75, .9, .99)}
pr = np.where(p.on_sale_day.sum(1) > 0, (p.units * p.on_sale_day).sum(1) / np.maximum(p.on_sale_day.sum(1), 1), 0)
R["portfolio_share_rate_ge2"] = float((pr >= 2).mean())
json.dump(R, open(OUT / "analysis2.json", "w"), indent=1, default=str)
print(json.dumps(R, indent=1, default=str))
