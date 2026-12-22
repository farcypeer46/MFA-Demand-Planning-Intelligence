"""Guardrail 4 on free text: numbers written in an evidence claim must be supported."""

from __future__ import annotations

from mfa.governance_controls.citations import text_numbers, verify_claim_text

TOL = 0.005


def test_identifiers_are_not_numbers() -> None:
    assert text_numbers("HOBBIES_1_158 in TX, query q_0420b152c3, horizon h1") == []


def test_ranges_and_thousands() -> None:
    assert text_numbers("weeks 236-246 sold 1,234.5 units") == ["236", "246", "1,234.5"]


def test_value_shown_rounded_passes() -> None:
    assert verify_claim_text("avg weekly units = 195.18", [195.18333], [], TOL) == []
    assert verify_claim_text("avg weekly units about 195", [195.18333], [], TOL) == []


def test_percent_form_of_a_ratio_passes() -> None:
    assert verify_claim_text("bias of -5% recently", [-0.0507], [], TOL) == []


def test_query_parameters_pass() -> None:
    sql = ["SELECT AVG(units) FROM v_sales_weekly WHERE week_idx BETWEEN 254 AND 264"]
    assert verify_claim_text("level in weeks 254-264", [264.0], sql, TOL) == []


def test_uncited_numbers_are_returned() -> None:
    sql = ["SELECT AVG(units) FROM v_sales_weekly WHERE week_idx BETWEEN 254 AND 264"]
    bad = verify_claim_text("up from about 120, price constant 22.98", [264.0], sql, TOL)
    assert bad == ["120", "22.98"]


def test_rounding_does_not_stretch_to_a_different_number() -> None:
    assert verify_claim_text("about 120", [123.0], [], TOL) == ["120"]
