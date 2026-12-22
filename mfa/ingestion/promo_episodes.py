"""One versioned price-cut episode classifier for any price series (ADR-017, version `episodes-v2`).

Price-cut week (benchmark rule, unchanged): observed price < threshold x max observed price of the prior `lookback`
weeks (strict inequality: an exact 10% cut is not a cut; weeks without a price are never cuts).
Episode: a maximal run of consecutive cut weeks k..j. Recovery window: weeks j+1 .. j+return_weeks (it starts AFTER
the final cut week). Recovery: an observed price >= return_share x the reference price at week k.

Status of an episode as known at week position T (only prices up to T are used):
    ongoing                 the cut continues at T (j >= T)
    pending                 ended, window not closed, no recovery seen yet
    confirmed_temporary     a recovery was observed by T          -> temporary price-reduction proxy
    markdown_proxy          window closed, both window prices observed, no recovery
    unknown_missing_price   window closed, no recovery seen, a window price is missing
A missing-price window never proves either a promotion or a markdown. At the data end, `ongoing` and `pending` mean
"insufficient future observation". These are promotion *proxies* inferred from prices, not promotion records.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from mfa.ingestion.promo import PromoRule, reference_price

EPISODE_VERSION = "episodes-v2"
STATUSES = ("ongoing", "pending", "confirmed_temporary", "markdown_proxy", "unknown_missing_price")
PROMO_SO_FAR = ("ongoing", "pending", "confirmed_temporary")  # a cut not known to be anything but a promotion


def cut_weeks(price: np.ndarray, rule: PromoRule) -> tuple[np.ndarray, np.ndarray]:
    """(cut flags, reference price) per series x week. Uses only prices before each week for the reference."""
    ref = reference_price(price, rule.lookback)
    with np.errstate(invalid="ignore"):
        cut = (price < rule.threshold * ref) & np.isfinite(price) & np.isfinite(ref)
    return np.asarray(cut), ref


def episodes(price: np.ndarray, cut: np.ndarray, ref: np.ndarray, rule: PromoRule) -> pd.DataFrame:
    """One row per episode: series, k, j (week positions), ref_k, depth_k, recovery_pos (-1 if none observed in the
    window), window_missing (a window week inside the data has no price), window_end (j + return_weeks)."""
    w = price.shape[1]
    last = w - 1
    rows: list[tuple[int, int, int, float, float, int, bool]] = []
    for i in np.flatnonzero(cut.any(axis=1)):
        d = np.diff(np.r_[0, cut[i].astype(np.int8), 0])
        for k, j in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1) - 1, strict=True):
            target = rule.return_share * ref[i, k]
            rec = -1
            missing = False
            for t in range(j + 1, min(j + rule.return_weeks, last) + 1):
                p = price[i, t]
                if not np.isfinite(p):
                    missing = True
                elif p >= target and rec < 0:
                    rec = t
            depth = 1.0 - price[i, k] / ref[i, k]
            rows.append((int(i), int(k), int(j), float(ref[i, k]), float(depth), rec, missing))
    df = pd.DataFrame(
        rows, columns=["series", "k", "j", "ref_k", "depth_k", "recovery_pos", "window_missing"]
    )
    df["window_end"] = df["j"] + rule.return_weeks
    df["last_pos"] = last
    return df


def status_at(ep: pd.DataFrame, T: int) -> np.ndarray:
    """Status of each episode as known at week position T ('' for episodes starting after T)."""
    k, j, rec, end = (ep[c].to_numpy() for c in ("k", "j", "recovery_pos", "window_end"))
    miss = ep["window_missing"].to_numpy(dtype=bool)
    out = np.full(len(ep), "", dtype=object)
    vis = k <= T
    ongoing = vis & (j >= T)
    confirmed = vis & ~ongoing & (rec >= 0) & (rec <= T)
    closed = vis & ~ongoing & ~confirmed & (end <= T)
    out[ongoing] = "ongoing"
    out[confirmed] = "confirmed_temporary"
    out[closed & miss] = "unknown_missing_price"
    out[closed & ~miss] = "markdown_proxy"
    out[vis & ~ongoing & ~confirmed & ~closed] = "pending"
    return out


def known_from(ep: pd.DataFrame) -> pd.DataFrame:
    """Week position from which each final status is known (confirmed: recovery week; markdown/unknown: window end;
    otherwise -1 = not resolved within the data)."""
    final = status_at(ep, int(ep["last_pos"].max()) if len(ep) else 0)
    kf = np.where(
        final == "confirmed_temporary",
        ep["recovery_pos"].to_numpy(),
        np.where(
            np.isin(final, ["markdown_proxy", "unknown_missing_price"]), ep["window_end"].to_numpy(), -1
        ),
    )
    return ep.assign(final_status=final, status_known_from_pos=kf)


def weekly_flags(ep: pd.DataFrame, shape: tuple[int, int], T: int, statuses: tuple[str, ...]) -> np.ndarray:
    """(n, W) True on weeks k..min(j, T) of every episode whose status at T is in `statuses`; weeks after T False."""
    out = np.zeros(shape, dtype=bool)
    if ep.empty:
        return out
    st = status_at(ep, T)
    sel = np.isin(st, list(statuses))
    for i, k, j in zip(
        ep["series"].to_numpy()[sel], ep["k"].to_numpy()[sel], ep["j"].to_numpy()[sel], strict=True
    ):
        out[i, k : min(j, T) + 1] = True
    return out


def aggregate_any(flags: np.ndarray, groups: np.ndarray, n_groups: int) -> np.ndarray:
    """Store rows -> group rows: True where any member store is True."""
    out = np.zeros((n_groups, flags.shape[1]), dtype=np.int64)
    np.add.at(out, groups, flags.astype(np.int64))
    return out > 0
