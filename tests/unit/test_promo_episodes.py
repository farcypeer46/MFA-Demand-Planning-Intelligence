"""Store-level episode classifier `episodes-v2` (ADR-017): statuses, boundaries and origin safety."""

from __future__ import annotations

import numpy as np

from mfa.ingestion import promo_episodes as pe
from mfa.ingestion.promo import PromoRule

RULE = PromoRule(threshold=0.90, lookback=8, return_weeks=2, return_share=0.95)


def _ep(prices: list[float]):
    p = np.array([prices], dtype=float)
    cut, ref = pe.cut_weeks(p, RULE)
    return pe.episodes(p, cut, ref, RULE), cut[0]


def test_strict_inequality_an_exact_10pct_cut_is_not_a_cut():
    _, cut = _ep([10, 10, 10, 9.0, 10])
    assert not cut.any()
    _, cut2 = _ep([10, 10, 10, 8.99, 10])
    assert cut2.tolist() == [False, False, False, True, False]


def test_recovery_in_week_1_and_week_2_after_the_final_cut_week():
    ep1, _ = _ep([10, 10, 10, 8, 8, 10, 10])
    assert pe.status_at(ep1, 6).tolist() == ["confirmed_temporary"] and ep1["recovery_pos"].iloc[0] == 5
    ep2, _ = _ep([10, 10, 10, 8, 8.5, 10, 10])  # 8.5 is still a cut (< 9.0): the episode ends at week 4
    assert ep2["j"].iloc[0] == 4 and ep2["recovery_pos"].iloc[0] == 5
    ep3, _ = _ep(
        [10, 10, 10, 8, 9.2, 10, 10]
    )  # week 4 is not a cut (9.2 >= 9.0), but below 95%: recovery week 5
    assert ep3["j"].iloc[0] == 3 and ep3["recovery_pos"].iloc[0] == 5  # second week of the window


def test_no_recovery_is_a_markdown_proxy_once_the_window_closes():
    ep, _ = _ep([10, 10, 10, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8])
    # the cut weeks run 3..10 (reference falls to 8 after 8 weeks), window 11-12
    assert pe.status_at(ep, 5).tolist() == ["ongoing"]
    assert ep["j"].iloc[0] == 10 and pe.status_at(ep, 11).tolist() == ["pending"]
    assert pe.status_at(ep, 12).tolist() == ["markdown_proxy"]


def test_missing_price_window_is_unknown_not_markdown():
    ep, _ = _ep([10, 10, 10, 8, np.nan, np.nan, 10, 10])
    assert ep["window_missing"].iloc[0]
    assert pe.status_at(ep, 4).tolist() == ["pending"]  # ended, window open, nothing seen yet
    assert pe.status_at(ep, 5).tolist() == ["unknown_missing_price"]


def test_missing_then_recovery_in_window_is_confirmed():
    ep, _ = _ep([10, 10, 10, 8, np.nan, 10, 10])
    assert pe.status_at(ep, 5).tolist() == ["confirmed_temporary"]


def test_data_end_is_insufficient_future():
    ep, _ = _ep([10, 10, 10, 10, 8])
    assert pe.status_at(ep, 4).tolist() == ["ongoing"]
    ep2, _ = _ep([10, 10, 10, 8, 10 * 0.9])  # cut at 3, week 4 not recovered (9.0 < 9.5), data ends
    assert pe.status_at(ep2, 4).tolist() == ["pending"]
    kf = pe.known_from(ep2)
    assert kf["status_known_from_pos"].iloc[0] == -1  # not resolved within the data


def test_status_never_depends_on_later_prices():
    base = [10, 10, 10, 8, 8] + [10] * 6
    other = [10, 10, 10, 8, 8] + [7] * 6
    eb, _ = _ep(base)
    eo, _ = _ep(other)
    for T in range(0, 5):
        assert pe.status_at(eb, T).tolist() == pe.status_at(eo, T).tolist()
        fb = pe.weekly_flags(eb, (1, 11), T, pe.PROMO_SO_FAR)
        fo = pe.weekly_flags(eo, (1, 11), T, pe.PROMO_SO_FAR)
        assert np.array_equal(fb, fo) and not fb[:, T + 1 :].any()


def test_known_from_week():
    ep, _ = _ep([10, 10, 10, 8, 10, 10])
    kf = pe.known_from(ep)
    assert kf["final_status"].iloc[0] == "confirmed_temporary" and kf["status_known_from_pos"].iloc[0] == 4


def test_store_to_region_aggregation_is_any():
    flags = np.array([[True, False], [False, False], [False, True]])
    groups = np.array([0, 0, 1])
    assert pe.aggregate_any(flags, groups, 2).tolist() == [[True, False], [False, True]]


def test_composition_change_alone_is_not_a_store_cut():
    """A store that stops being priced raises/lowers a state mean without any store cutting its price."""
    p = np.array([[10, 10, 10, 10, 10, 10], [5, 5, 5, np.nan, np.nan, np.nan]], dtype=float)
    cut, _ = pe.cut_weeks(p, RULE)
    assert not cut.any()
