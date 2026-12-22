"""Rule-table forecast changes (ADR-009: level shift proposes no number)."""

import numpy as np

from mfa.planning_outputs.actions import ACTIONS, proposed_forecast


def test_level_shift_proposes_no_number() -> None:
    cur = np.array([10.0, 12.0, 11.0])
    out = proposed_forecast("level_shift", cur, cur * 2, recent_mean=30.0, robust_mean=9.0)
    assert np.allclose(out, cur)
    assert "no automatic change" in ACTIONS["level_shift"]


def test_data_error_and_promo_still_propose() -> None:
    cur = np.array([10.0, 12.0])
    assert np.allclose(proposed_forecast("data_error", cur, cur, 30.0, 9.0), [9.0, 9.0])
    assert np.allclose(
        proposed_forecast("promo_missing_or_misforecast", cur, cur * 1.1, 30.0, 9.0), cur * 1.1
    )
