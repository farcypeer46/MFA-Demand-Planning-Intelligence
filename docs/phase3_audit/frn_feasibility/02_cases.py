"""Step 2-3: count naturally occurring investigation cases and draw five real worked examples.

Rules are fixed in 02_case_rules.md (written before this ran). Training split only. No AI calls.
Run: uv run python -I docs/phase3_audit/frn_feasibility/02_cases.py
Writes outputs/02_cases.json and outputs/03_worked_examples.md.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frn_common import OUT, dump, load

SEED = 20261221
N_DAYS, N_WEEKS, FIRST_DAY = 90, 12, 6  # 0-based day 6 .. 89 = 12 complete weeks
BASE_WEEKS, MIN_BASE = 4, 2.0
DECLINE, PEER_OK, OOS_UP, OOS_OK, OOS_DRIFT = 0.70, 0.90, 0.15, 0.10, 0.05
PROMO_STEP, LIFT, NO_PROMO_END = 0.10, 1.30, -0.05
MAT_SO, RECUR_WEEKS = 8, 6


def weekly(arr: np.ndarray, how: str) -> np.ndarray:
    x = arr[:, FIRST_DAY:].reshape(arr.shape[0], N_WEEKS, 7)
    return x.sum(2) if how == "sum" else x.mean(2)


def trailing(x: np.ndarray) -> np.ndarray:
    """Mean of the previous BASE_WEEKS weeks (origin-safe); NaN where not available."""
    out = np.full_like(x, np.nan, dtype=float)
    for w in range(BASE_WEEKS, x.shape[1]):
        out[:, w] = x[:, w - BASE_WEEKS : w].mean(1)
    return out


def main() -> None:
    df, _, hst = load(with_hours=True)
    assert hst is not None
    keys = df.iloc[::N_DAYS][["city_id", "store_id", "product_id", "first_category_id"]].reset_index(
        drop=True
    )
    S = len(keys)
    sales = df.sale_amount.to_numpy().reshape(S, N_DAYS)
    cnt = df.stock_hour6_22_cnt.to_numpy().reshape(S, N_DAYS)
    disc = (1 - df.discount.to_numpy()).reshape(S, N_DAYS)
    act = df.activity_flag.to_numpy().reshape(S, N_DAYS).astype(float)
    dates = df.dt.iloc[:N_DAYS].dt.date.astype(str).to_numpy()

    sw, ow = weekly(sales, "sum"), weekly(cnt, "sum") / (16 * 7)
    dw, aw = weekly(disc, "mean"), weekly(act, "mean")
    bs, bo, bd = trailing(sw), trailing(ow), trailing(dw)
    with np.errstate(invalid="ignore", divide="ignore"):
        ratio = sw / bs
    elig = bs >= MIN_BASE
    elig[:, :BASE_WEEKS] = False
    decl = elig & (ratio <= DECLINE)

    # long frame of eligible series-weeks
    si, wi = np.nonzero(elig)
    L = pd.DataFrame(
        {
            "s": si,
            "w": wi,
            "ratio": ratio[si, wi],
            "oos": ow[si, wi],
            "boos": bo[si, wi],
            "disc": dw[si, wi],
            "bdisc": bd[si, wi],
            "decl": decl[si, wi],
        }
    )
    L = L.join(keys, on="s")
    L["d_oos"] = L.oos - L.boos
    L["d_disc"] = L.disc - L.bdisc

    # peers: same city + product + week, excluding focal
    g = L.groupby(["city_id", "product_id", "w"])
    L["n_cp"] = g.ratio.transform("size")
    L["n_cp_decl"] = g.decl.transform("sum")

    def peer_median(grp: pd.DataFrame) -> pd.Series:
        r = grp.ratio.to_numpy()
        if len(r) < 4:
            return pd.Series(np.nan, index=grp.index)
        med = [np.median(np.delete(r, i)) for i in range(len(r))]
        return pd.Series(med, index=grp.index)

    multi = L[L.n_cp >= 4]
    L["peer_med"] = np.nan
    L.loc[multi.index, "peer_med"] = multi.groupby(["city_id", "product_id", "w"], group_keys=False).apply(
        peer_median
    )
    gs = L.groupby(["store_id", "w"])
    L["n_store"] = gs.ratio.transform("size")
    L["store_decl_share"] = gs.decl.transform("mean")

    D = L[L.decl].copy()
    D["c1"] = D.d_oos >= OOS_UP
    D["c3"] = D.peer_med >= PEER_OK
    D["c4a"] = (D.n_cp >= 5) & (D.n_cp_decl / D.n_cp >= 0.5)
    D["c4b"] = (D.n_store >= 20) & (D.store_decl_share >= 0.5)
    D["promo_end"] = D.d_disc <= -PROMO_STEP
    # C2 persistent with healthy availability (needs week w+1, at week-w baseline)
    nxt_ok = np.zeros(len(D), bool)
    s_, w_ = D.s.to_numpy(), D.w.to_numpy()
    m = w_ <= N_WEEKS - 2
    w1 = np.minimum(w_ + 1, N_WEEKS - 1)
    nxt_ok[m] = (sw[s_[m], w1[m]] <= DECLINE * bs[s_[m], w_[m]]) & (ow[s_[m], w1[m]] <= OOS_OK)
    D["c2"] = (
        m & nxt_ok & (D.oos <= OOS_OK) & (D.d_oos <= OOS_DRIFT) & (D.d_disc >= NO_PROMO_END)
    ).to_numpy()
    cues = D[["c1", "promo_end", "c4a"]].sum(1) + (D.c3 & D.c4a)
    D["c7"] = cues >= 2
    D["unexplained"] = ~(D.c1 | D.promo_end | D.c4a | D.c4b)

    r: dict[str, object] = {
        "eligible_series_weeks": len(L),
        "eligible_series": int(L.s.nunique()),
        "decline_exceptions": len(D),
        "decline_rate": len(D) / len(L),
    }
    n_decl = len(D)
    r["cases_among_declines"] = {
        "C1_stockout_associated": int(D.c1.sum()),
        "C2_persistent_healthy_availability": {
            "count": int(D.c2.sum()),
            "denominator_declines_w4_10": int(m.sum()),
        },
        "C3_localized_vs_peers": {
            "count": int(D.c3.sum()),
            "denominator_declines_with_ge3_peers": int(D.peer_med.notna().sum()),
        },
        "C4a_widespread_product_city": {
            "count": int(D.c4a.sum()),
            "denominator_declines_with_ge5_stores": int((D.n_cp >= 5).sum()),
        },
        "C4b_store_wide": {
            "count": int(D.c4b.sum()),
            "denominator_declines_store_ge20_series": int((D.n_store >= 20).sum()),
        },
        "promo_ended_cue": int(D.promo_end.sum()),
        "C7_conflicting_ge2_cues": int(D.c7.sum()),
        "unexplained_no_cue": int(D.unexplained.sum()),
        "denominator_all_declines": n_decl,
    }
    sw_dec = D.groupby(["store_id", "w"]).size()
    r["store_weeks_C4b"] = int(D[D.c4b].drop_duplicates(["store_id", "w"]).shape[0])
    r["store_weeks_with_any_decline"] = len(sw_dec)
    # C5 promotional changes on all eligible series-weeks
    starts, ends = L[L.d_disc >= PROMO_STEP], L[L.d_disc <= -PROMO_STEP]
    r["C5_promo"] = {
        "promo_start_weeks": len(starts),
        "starts_with_lift_ge_1_30": int((starts.ratio >= LIFT).sum()),
        "promo_end_weeks": len(ends),
        "ends_with_decline_le_0_70": int((ends.ratio <= DECLINE).sum()),
        "median_ratio_start": float(starts.ratio.median()),
        "median_ratio_end": float(ends.ratio.median()),
        "median_ratio_no_change": float(L[L.d_disc.abs() < 0.03].ratio.median()),
        "denominator_eligible_series_weeks": len(L),
    }
    # C6 recurring stockouts
    mat = cnt >= MAT_SO
    weeks_with = weekly(mat.astype(int), "sum") > 0
    nweeks = weeks_with.sum(1)
    r["C6_recurring"] = {
        "series_with_material_stockout_in_ge6_of_12_weeks": int((nweeks >= RECUR_WEEKS).sum()),
        "denominator_series": S,
        "distribution_weeks_with_material_stockout": {
            int(k): int(v) for k, v in zip(*np.unique(nweeks, return_counts=True))
        },
        "material_stockout_days_share": float(mat.mean()),
    }
    # early vs late stockouts (first OOS hour in 6..21)
    h = hst.reshape(S, N_DAYS, 24)[:, :, 6:22]
    any_so = h.any(2)
    first = np.where(any_so, h.argmax(2) + 6, -1)
    tail_runs = np.where(any_so, (np.cumprod(h[:, :, ::-1], axis=2).sum(2)), 0)  # consecutive OOS to 21:59
    last_hours_only = any_so & (tail_runs == h.sum(2))  # OOS block reaches end of day: a sell-out shape
    r["stockout_shape"] = {
        "days_any_oos_6_21": int(any_so.sum()),
        "first_oos_before_12": int(((first >= 6) & (first < 12)).sum()),
        "first_oos_12_or_later": int((first >= 12).sum()),
        "single_block_running_to_close_sellout_shape": int(last_hours_only.sum()),
    }
    # sales on material stockout days vs the series' healthy days (same weekday, prior 4 weeks)
    dow = np.arange(N_DAYS) % 7
    ratios = []
    for d in range(28, N_DAYS):
        prev = [d - 7 * k for k in range(1, 5)]
        healthy = cnt[:, prev] == 0
        ref = np.where(healthy, sales[:, prev], np.nan)
        with np.errstate(invalid="ignore"):
            refm = np.nanmean(ref, 1)
        ok = mat[:, d] & (healthy.sum(1) >= 2) & (refm > 0)
        ratios.append(sales[ok, d] / refm[ok])
    rr = np.concatenate(ratios)
    r["C1_day_level"] = {
        "material_stockout_days_with_healthy_reference": len(rr),
        "median_sales_vs_healthy_same_weekday": float(np.median(rr)),
        "share_below_0_5": float((rr < 0.5).mean()),
    }
    del dow
    dump("02_cases.json", r)

    # ---------- worked examples ----------
    rng = np.random.default_rng(SEED)
    classes = {
        "C1 stockout-associated decline": D[D.c1 & ~D.c7],
        "C2 persistent decline, healthy availability": D[D.c2],
        "C3 localized decline vs peer stores": D[D.c3 & ~D.c1 & ~D.promo_end],
        "C5 promotion ended, sales fell": D[D.promo_end & ~D.c1 & ~D.c4a],
        "C7 conflicting evidence (ambiguous)": D[D.c7],
    }
    lines = [
        "# Five real worked examples (FreshRetailNet-50K training split)",
        "",
        "Drawn at random (seed 20261221) from cases meeting the rules in 02_case_rules.md. "
        "Numbers are the publisher's normalized sales (not units, not $). Weeks run Wed-Tue. "
        "`oos` = share of 06:00-21:59 hours flagged out of stock. No explanation below is a verified cause: "
        "the data has no ground-truth cause labels.",
        "",
    ]
    picked = []
    for name, pool in classes.items():
        row = pool.iloc[int(rng.integers(len(pool)))]
        s, w = int(row.s), int(row.w)
        k = keys.iloc[s]
        lines += [
            f"## {name}",
            "",
            f"store {k.store_id}, product {k.product_id}, city {k.city_id}, category {k.first_category_id}; "
            f"exception week {dates[FIRST_DAY + 7 * w]} .. {dates[FIRST_DAY + 7 * w + 6]}",
            "",
            "| week start | sales | ratio to 4-wk baseline | oos | discount depth | activity |",
            "|---|---|---|---|---|---|",
        ]
        for ww in range(max(0, w - 4), min(N_WEEKS, w + 2)):
            rt = f"{ratio[s, ww]:.2f}" if ww >= BASE_WEEKS else "n/a"
            mark = " **<- exception**" if ww == w else ""
            lines.append(
                f"| {dates[FIRST_DAY + 7 * ww]}{mark} | {sw[s, ww]:.2f} | {rt} | {ow[s, ww]:.2f} | "
                f"{dw[s, ww]:.2f} | {aw[s, ww]:.2f} |"
            )
        peers = L[(L.city_id == k.city_id) & (L.product_id == k.product_id) & (L.w == w) & (L.s != s)]
        lines += [
            "",
            f"Peers (same city and product, eligible) this week: n={len(peers)}, "
            f"median ratio={peers.ratio.median():.2f}, declining={int(peers.decl.sum())}"
            if len(peers)
            else "",
            "",
            f"Store-wide: {int(row.n_store)} eligible series in this store-week, "
            f"{row.store_decl_share:.0%} declining.",
            "",
            "Daily detail, exception week (sales / oos hours of 16 / discount):  "
            + "; ".join(
                f"{dates[FIRST_DAY + 7 * w + i][5:]} {sales[s, FIRST_DAY + 7 * w + i]:.2f}/"
                f"{cnt[s, FIRST_DAY + 7 * w + i]}/{1 - disc[s, FIRST_DAY + 7 * w + i]:.2f}"
                for i in range(7)
            ),
            "",
            f"Cues fired: stockout={bool(row.c1)}, promo_end={bool(row.promo_end)}, "
            f"localized={bool(row.c3)}, widespread={bool(row.c4a)}, store_wide={bool(row.c4b)}, "
            f"persistent_healthy={bool(row.c2)}",
            "",
        ]
        picked.append(
            {"class": name, "store_id": int(k.store_id), "product_id": int(k.product_id), "week": w}
        )
    (OUT / "03_worked_examples.md").write_text("\n".join(lines))
    dump("03_worked_examples.json", picked)


if __name__ == "__main__":
    main()
