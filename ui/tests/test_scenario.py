"""Scenario engine: the what-if arithmetic, its limits, and request parsing. Nothing is written anywhere."""

from __future__ import annotations

import math

import pytest
from services import scenario as sc


def test_minus_twenty_percent_on_the_showcase_forecast() -> None:
    s = sc.by_percent(2.52, -20)
    assert math.isclose(s.value, 2.016) and math.isclose(s.abs_change, -0.504)
    assert sc.describe(s, "normalized units") == ("2.02 normalized units against 2.52: a change of \u22120.504 normalized units (\u221220.0%).")


@pytest.mark.parametrize(("base", "pct"), [(None, 10), (2.0, None), (float("nan"), 5), (2.0, float("inf")), (-1.0, 10), (2.0, 250), (2.0, -101)])
def test_invalid_percent_inputs_raise_a_planner_message(base: float | None, pct: float | None) -> None:
    with pytest.raises(sc.ScenarioError):
        sc.by_percent(base, pct)


def test_zero_base_has_no_percentage() -> None:
    assert sc.by_percent(0.0, 20).pct_change is None
    assert sc.by_value(0.0, 3.0).pct_change is None


@pytest.mark.parametrize("value", [-1.0, 1e9])
def test_custom_value_limits(value: float) -> None:
    with pytest.raises(sc.ScenarioError):
        sc.by_value(2.0, value)


def test_tiny_change_prints_as_zero() -> None:
    assert sc.fmt_signed(-0.0001, 3) == "0.000"


@pytest.mark.parametrize(
    ("text", "kind", "pct"),
    [("What if we cut the forecast by 20%?", "percent", -20.0), ("increase it 15 percent", "percent", 15.0),
     ("what if -10%", "percent", -10.0)],
)
def test_parse_percent_requests(text: str, kind: str, pct: float) -> None:
    r = sc.parse_request(text)
    assert r is not None and r.kind == kind and r.pct == pct


def test_parse_reference_requests() -> None:
    assert sc.parse_request("Use last week's sales instead").reference == "last_sales"  # type: ignore[union-attr]
    assert sc.parse_request("What if we keep the previous forecast?").reference == "previous"  # type: ignore[union-attr]


def test_plain_question_is_not_a_scenario() -> None:
    assert sc.parse_request("Why were sales below forecast?") is None
