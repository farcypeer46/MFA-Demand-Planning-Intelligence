"""Phase 3 fix5 (second recovery pilot): negated stockout statements and the end of a promotion (SYNTHETIC evidence; no
network, no API call)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mfa.investigation.settings import default_settings, settings_for
from tests.investigation.test_fix2_rules import book, text_check
from tests.investigation.test_fix4 import answer, signals

S = default_settings()
KIND = "availability_direction_contradiction"


@pytest.mark.parametrize(
    ("text", "change", "ok"),
    [
        # the pilot sentence and its relatives: true when stockouts did not rise
        ("Sales rose well above forecast without a rise in stockouts or an active promotion.", -0.14, True),
        ("Peers show a similar rise without any clear increase in stockouts.", -0.05, True),
        ("There was no increase in stockouts.", 0.02, True),
        ("The store did not show higher stockouts.", -0.10, True),
        ("There was no drop in stockouts.", 0.30, True),
        # still wrong when the evidence shows the change that is denied
        ("Sales fell without a rise in stockouts.", 0.30, False),
        ("There was no increase in stockouts.", 0.20, False),
        ("There was no drop in stockouts.", -0.30, False),
        # plain statements are checked as before
        ("There was a rise in stockouts.", -0.14, False),
        ("There was a rise in stockouts.", 0.20, True),
        # a negation about something else does not reach the stockouts
        ("Sales did not recover despite higher stockouts.", -0.14, False),
        ("Without a promotion there was a rise in stockouts.", -0.14, False),
    ],
)
def test_negated_stockout_statements_follow_the_evidence(text: str, change: float, ok: bool) -> None:
    rep = text_check(book(change=change, share=0.4, prior=0.4 - change), text)
    assert (KIND not in rep.counts()) is ok, rep.failures


@pytest.mark.parametrize(("activity", "depth"), [(-1.0, 0.0), (0.0, -0.20), (-0.5, -0.12)])
def test_a_promotion_that_just_ended_is_a_finding_and_cannot_be_ruled_out(
    activity: float, depth: float
) -> None:
    b = signals(activity=activity, depth=depth, active=0.0)  # none in the exception week, sales down
    promo = ("promotion_associated_movement", "activity_share_change")
    _, found = answer(b, [promo], assessment="plausible_explanation", ruleset="fix5")
    assert found.state == "accepted", found.failures
    _, out = answer(b, ruled_out=(promo,), ruleset="fix5")
    assert out.state == "rejected" and "ruled_out_but_shown" in out.counts()


def test_a_small_or_opposite_promotion_change_may_be_ruled_out() -> None:
    for activity in (-0.2, 0.6):  # sales are down in this case
        promo = ("promotion_associated_movement", "activity_share_change")
        _, rep = answer(signals(activity=activity, active=0.3), ruled_out=(promo,), ruleset="fix5")
        assert rep.state == "accepted", rep.failures


def test_only_the_prompt_changed_and_the_cases_are_the_committed_draw() -> None:
    a, b = settings_for(S, "fix4").agent, settings_for(S, "fix5").agent
    changed = {k for k, v in a.model_dump().items() if getattr(b, k) != v}
    assert changed == {"prompt_version", "fixed_context_prompt_version"}
    drawn = json.loads(Path("docs/phase3_fix4/development_cases.json").read_text())
    assert S.experiments["fix4-pilot2"].cases == [x["case_id"] for x in drawn["fix4-pilot2"]]
