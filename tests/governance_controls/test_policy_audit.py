from __future__ import annotations

import json

from mfa.governance_controls.audit import AuditLog, verify
from mfa.governance_controls.policy import PolicyGate, ProposedChange


def _c(old, new, price=1.0, target=110, origin=100, **kw):
    return ProposedChange("c", "HOBBIES_1_001", "CA", target, origin, old, new, price, "signal", **kw)


def test_tier0_small_change_auto_applies(cfg):
    d = PolicyGate(cfg.policy).classify(_c(100, 104))
    assert d.tier == 0 and d.auto_applied


def test_tier1_between_limits(cfg):
    assert PolicyGate(cfg.policy).classify(_c(100, 115, price=5.0)).tier == 1  # 15%, $75


def test_materiality_floor_auto_applies_small_dollar_changes(cfg):
    d = PolicyGate(cfg.policy).classify(_c(100, 115, price=1.0))  # 15% but only $15
    assert d.tier == 0 and d.auto_applied and "materiality floor" in d.reasons[0]


def test_materiality_floor_never_overrides_tier2(cfg):
    g = PolicyGate(cfg.policy)
    assert g.classify(_c(10, 14)).tier == 2  # $4 but 40%
    held = g.classify(_c(100, 101, target=101))  # $1 inside the frozen horizon: held, never applied
    assert held.held and not held.auto_applied
    assert g.classify(_c(100, 101, price=25.0, conflicting_signal=True)).tier == 2  # exactly $25: not under


def test_small_conflict_goes_to_the_planner_and_never_auto_applies(cfg):
    """ADR-037: the $25 floor lowers an ordinary conflict to planner review; every high-risk rule still wins."""
    g = PolicyGate(cfg.policy)
    d = g.classify(_c(100, 101, price=24.99, conflicting_signal=True))
    assert d.tier == 1 and not d.auto_applied and not d.held and d.route == "planner"
    assert g.auto_applied_usd == 0
    assert g.classify(_c(100, 101, target=101, conflicting_signal=True)).tier == 2  # frozen week
    assert g.classify(_c(10, 14, conflicting_signal=True)).tier == 2  # > 25%
    assert g.classify(_c(100, 101, price=0.0, conflicting_signal=True)).tier == 2  # value unknown
    assert g.classify(_c(0, 1, conflicting_signal=True)).tier == 2  # zero baseline


def test_materiality_floor_is_strict_and_counts_toward_cap(cfg):
    g = PolicyGate(cfg.policy)
    assert (
        g.classify(_c(100, 125, price=1.0)).tier == 1
    )  # exactly 25% is not over 25%; $25 is not under the floor
    assert g.classify(_c(100, 120, price=1.25)).tier == 1  # 20%, exactly $25: not under the floor
    before = g.auto_applied_usd
    g.classify(_c(100, 110, price=2.0))  # 10%, $20: floor
    assert g.auto_applied_usd == before + 20.0


def test_tier2_large_or_frozen(cfg):
    g = PolicyGate(cfg.policy)
    assert g.classify(_c(100, 130)).tier == 2
    assert g.classify(_c(100, 110, price=3.0, target=101)).tier == 2  # $30 inside the frozen 2-week horizon
    assert g.classify(_c(1000, 1001, price=6000)).tier == 2  # change_usd > $5,000


def test_frozen_window_hold_is_narrow(cfg):
    """IMP-24: only a tiny change whose sole Tier 2 reason is the frozen horizon is held; held changes never apply
    and never use the auto-apply cap."""
    g = PolicyGate(cfg.policy)
    d = g.classify(_c(100, 110, price=2.0, target=101))  # 10%, $20, frozen
    assert d.held and not d.auto_applied and d.tier == 0
    assert g.auto_applied_usd == 0.0
    assert g.classify(_c(100, 110, price=2.5, target=101)).tier == 2  # exactly $25: not under the hold floor
    assert g.classify(_c(10, 14, target=101)).tier == 2  # $4 but 40%: a second Tier 2 reason
    assert not g.classify(_c(100, 101, target=101, conflicting_signal=True)).held
    assert not g.classify(_c(100, 101, target=101, skus_in_proposal=25)).held


def test_zero_old_forecast_counts_as_full_change(cfg):
    assert PolicyGate(cfg.policy).classify(_c(0, 1)).tier == 2


def test_audit_chain_detects_tampering(tmp_path):
    p = tmp_path / "a.jsonl"
    log = AuditLog(p)
    for k in range(3):
        log.append("proposal", {"k": k})
    assert verify(p)[0]
    lines = p.read_text().splitlines()
    rec = json.loads(lines[1])
    rec["payload"]["k"] = 99
    p.write_text("\n".join([lines[0], json.dumps(rec), lines[2]]) + "\n")
    ok, msg = verify(p)
    assert not ok and "record 2" in msg


def test_unknown_price_never_auto_applies_or_holds(cfg):
    """A missing planned price (NaN, or 0 after nan_to_num) makes change_usd 0. That must not unlock the $25 floor,
    the Tier 0 dollar rule or the frozen hold: the planner sees it instead."""
    g = PolicyGate(cfg.policy)
    for price in (0.0, float("nan"), -1.0):
        d = g.classify(_c(100, 115, price=price))  # 15%: would be floor Tier 0 if $0 counted
        assert d.tier == 1 and not d.auto_applied and "price unknown" in d.reasons[0]
        assert g.classify(_c(100, 101, price=price)).tier == 1  # 1%: would auto-apply if $0 counted
        frozen = g.classify(_c(100, 101, price=price, target=101))  # would be held if $0 counted
        assert frozen.tier == 2 and not frozen.held
    assert g.auto_applied_usd == 0.0
