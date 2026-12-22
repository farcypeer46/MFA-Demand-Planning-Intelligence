"""NPI analogue benchmark `npi_analogue` (eval plan v2.4 14.9, ADR-025; exploratory unless the sample is adequate).

At origin T, for a series in the NPI segment (launch observed and not left-censored, 0 <= T - launch < npi_weeks):
- analogue pool: other series with a non-censored launch whose ages 0..A are all observed by T, where
  A = T - launch + H (the last age the forecast needs); the target series is excluded;
- group: the finest of dept x state, dept, cat, all with >= `min_analogues` analogues;
- profile P(a) = mean observed POS at age a (weeks since launch) over the group's analogues;
- forecast for target age a = T + h - launch: P(a) x (1 + w (s - 1)), with s = item POS over ages 0..k-1 / sum of P over
  ages 0..k-1 (clipped; 1 if the denominator is 0), k = T - launch + 1 observed weeks, w = k / (k + shrink_weeks);
- no qualifying group: the item's MA8 (counted).
Series without an observed launch are not NPI here (no launch date is invented); the benchmark is never a champion
candidate.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from mfa.config import NpiAnalogueCfg
from mfa.feature_engineering.arrays import WeeklyArrays

GROUP_LEVELS = (("dept_id", "state_id"), ("dept_id",), ("cat_id",), ())


@dataclass
class NpiInfo:
    """Counts for the run record."""

    npi_series_cells: int = 0  # (series, origin) pairs forecast by the analogue method
    fallback_ma8: int = 0
    group_counts: dict[str, int] | None = None


def _ma8(y: np.ndarray, launch: int, T: int) -> float:
    lo = max(T - 7, launch, 0)
    w = y[lo : T + 1]
    return float(np.mean(w)) if w.size else 0.0


def npi_analogue(
    arr: WeeklyArrays, origins: list[int], H: int, cfg: NpiAnalogueCfg, npi_weeks: int
) -> tuple[np.ndarray, NpiInfo]:
    """(n, O, H) forecasts for NPI series (NaN elsewhere) and counts."""
    n, O = arr.n, len(origins)
    out = np.full((n, O, H), np.nan)
    info = NpiInfo(group_counts={"+".join(g) or "all": 0 for g in GROUP_LEVELS})
    keys = {c: arr.keys[c].to_numpy().astype(str) for c in ("dept_id", "state_id", "cat_id")}
    lo_s, hi_s = cfg.scale_clip
    for o, T in enumerate(origins):
        a = arr.at(T)
        y = np.nan_to_num(a.y_raw)
        L = a.launch
        launched = (~a.censored) & (L <= T)
        age_now = T - L
        targets = np.nonzero(launched & (age_now >= 0) & (age_now < npi_weeks))[0]
        if not targets.size:
            continue
        for i in targets:
            k = int(age_now[i]) + 1
            need = k - 1 + H  # last age needed
            pool = launched & (L + need <= T)
            pool[i] = False
            chosen = None
            for g in GROUP_LEVELS:
                m = pool.copy()
                for c in g:
                    m &= keys[c] == keys[c][i]
                if int(m.sum()) >= cfg.min_analogues:
                    chosen = (g, np.nonzero(m)[0])
                    break
            info.npi_series_cells += 1
            if chosen is None:
                out[i, o, :] = _ma8(y[i], int(L[i]), T)
                info.fallback_ma8 += 1
                continue
            g, js = chosen
            assert info.group_counts is not None
            info.group_counts["+".join(g) or "all"] += 1
            ages = np.arange(need + 1)
            prof = y[js[:, None], L[js][:, None] + ages[None, :]].mean(axis=0)
            denom = float(prof[:k].sum())
            item = float(y[i, int(L[i]) : int(L[i]) + k].sum())
            s = float(np.clip(item / denom, lo_s, hi_s)) if denom > 0 else 1.0
            w = k / (k + cfg.shrink_weeks)
            for h in range(1, H + 1):
                out[i, o, h - 1] = prof[k - 1 + h] * (1 + w * (s - 1))
    return out, info
