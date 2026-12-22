"""The budget gap at origin T reads no price, unit or promo value after T (leak found and fixed in the Phase 1
remediation: forecast weeks used realized future prices)."""

from __future__ import annotations

import dataclasses

import numpy as np
import pandas as pd

from mfa.config import load_config
from mfa.pipeline import load_arrays, step_data
from mfa.planning_outputs import analytics as an


def test_budget_gap_ignores_everything_after_the_origin(tmp_path, bundle):
    cfg = load_config(root=tmp_path)
    step_data(cfg, download=False, bundle=bundle)
    arr = load_arrays(cfg)
    s = cfg.settings
    budget = an.budget_proxy(
        arr, s.forecast.planner_proxy.growth_window_weeks, s.forecast.planner_proxy.growth_clip
    )
    H = cfg.context.planning.horizon_weeks
    for T in (60, 100):
        fcst = np.full((arr.n, H), 3.0)
        known = np.zeros((arr.n, H), dtype=bool)
        q = cfg.context.calendar.fiscal_quarter_weeks
        a = an.budget_gap(arr, budget, T, fcst, q, known)
        changed = dataclasses.replace(
            arr,
            price=np.where(np.arange(arr.W)[None, :] > T, arr.price * 3 + 1, arr.price),
            y=np.where(np.arange(arr.W)[None, :] > T, arr.y + 50, arr.y),
            promo=np.where(np.arange(arr.W)[None, :] > T, ~arr.promo, arr.promo),
        )
        b = an.budget_gap(changed, budget, T, fcst, q, known)
        pd.testing.assert_frame_equal(a[0], b[0])
        assert a[1] == b[1]
