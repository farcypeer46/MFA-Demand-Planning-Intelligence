"""Leakage rules (ADR-004): statistical forecast is blind to future promos; signals usable only from email week."""

from __future__ import annotations

import numpy as np
import pandas as pd

from mfa.demand_forecasting.backtest import build_known
from mfa.feature_engineering.build import statistical_known


class _Arr:
    def __init__(self) -> None:
        self.keys = pd.DataFrame({"item_id": ["HOBBIES_1_001"], "state_id": ["CA"]})
        self.n = 1


def test_statistical_forecast_has_no_future_promo_knowledge():
    ratio, promo = statistical_known(_Arr(), [1, 2, 3])  # type: ignore[arg-type]
    assert (ratio == 1).all() and not promo.any()


def test_signal_used_only_from_known_from_week():
    ev = pd.DataFrame(
        {
            "item_id": ["HOBBIES_1_001"],
            "state_id": ["CA"],
            "start_idx": [20],
            "end_idx": [20],
            "discount_pct": [25.0],
            "known_from_idx": [15],
            "action": ["new"],
        }
    )
    # origin positions: 12 (week_idx 13, before the email) and 15 (week_idx 16, after it)
    ratio, promo = build_known(_Arr(), ev, [12, 15], H=8)  # type: ignore[arg-type]
    assert not promo[0, 0].any()  # not known at week 13
    h = 20 - (15 + 1)  # target week_idx 20 from origin position 15
    assert promo[0, 1, h - 1] and np.isclose(ratio[0, 1, h - 1], 0.75)


def test_cancel_removes_promo_and_latest_revision_wins():
    ev = pd.DataFrame(
        {
            "item_id": ["HOBBIES_1_001"] * 3,
            "state_id": ["CA"] * 3,
            "start_idx": [20, 20, 22],
            "end_idx": [20, 20, 22],
            "discount_pct": [10.0, 30.0, 20.0],
            "known_from_idx": [10, 12, 11],
            "action": ["new", "revise", "new"],
        }
    )
    cancel = pd.DataFrame(
        {
            "item_id": ["HOBBIES_1_001"],
            "state_id": ["CA"],
            "start_idx": [22],
            "end_idx": [22],
            "discount_pct": [np.nan],
            "known_from_idx": [13],
            "action": ["cancel"],
        }
    )
    ratio, promo = build_known(_Arr(), pd.concat([ev, cancel]), [15], H=8)  # type: ignore[arg-type]
    assert np.isclose(ratio[0, 0, 20 - 16 - 1], 0.70)  # revision (30%) wins over the draft (10%)
    assert not promo[0, 0, 22 - 16 - 1]  # cancelled


# --- promotion flag (ADR-011): temporary cuts only, judged with prices known at the as-of week ---------------------
def _rule():
    from mfa.ingestion.promo import PromoRule

    return PromoRule(threshold=0.9, lookback=8, return_weeks=2, return_share=0.95)


def _flags(prices, as_of=None):
    import numpy as np

    from mfa.ingestion.promo import promo_flags, temporary_promo_flags

    p = np.array([prices], dtype=float)
    cut = promo_flags(p, 0.9, 8)
    return cut[0], temporary_promo_flags(p, cut, _rule(), as_of)[0]


def test_temporary_cut_is_a_promotion():
    cut, promo = _flags([10, 10, 10, 8, 10, 10])
    assert cut.tolist() == [False, False, False, True, False, False]
    assert promo.tolist() == cut.tolist()


def test_lasting_markdown_is_not_a_promotion():
    cut, promo = _flags([10, 10, 10, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7])
    assert cut[3:11].all()  # the old rule flags 8 weeks of a permanent markdown
    assert not promo.any()


def test_unresolved_cut_counts_as_promotion_at_as_of():
    _, promo = _flags([10, 10, 10, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7], as_of=4)
    assert promo[3:5].all() and not promo[5:].any()


def test_as_of_flags_never_depend_on_later_prices():
    import numpy as np

    base = [10, 10, 10, 8, 8] + [10] * 12
    other = [10, 10, 10, 8, 8] + [7] * 12  # same up to week 4, then a markdown instead of a return
    for as_of in range(0, 5):
        assert np.array_equal(_flags(base, as_of)[1], _flags(other, as_of)[1])
    assert _flags(base)[1][3:5].all() and not _flags(other)[1].any()
