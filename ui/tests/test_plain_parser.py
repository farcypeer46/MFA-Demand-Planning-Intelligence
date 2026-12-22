"""Backend plain-language evidence statements are parsed back into metric, value, period and scope, unchanged."""

from __future__ import annotations

from adapters.plain_parser import parse_line, split_statement


def test_fact_with_scope_and_dates() -> None:
    label, items = parse_line("weekly sales = 1.9, 2024-05-08 to 2024-05-14 (comparable stores)", "observed_fact", ["e1"])
    it = items[0]
    assert label is None
    assert (it.metric, it.value, it.period, it.location, it.evidence_id) == ("weekly sales", 1.9, "2024-05-08..2024-05-14", "peers", "e1")
    assert it.text == "weekly sales = 1.9, 2024-05-08 to 2024-05-14 (comparable stores)"  # shown exactly as written


def test_reverse_mapping_uses_the_longest_phrase() -> None:
    it = parse_line("store out-of-stock share = 42%, 2024-05-08 to 2024-05-14", "observed_fact", ["e1"])[1][0]
    assert (it.metric, it.value, it.unit) == ("store oos share", 42.0, "percent")


def test_finding_with_several_items_attaches_ids_in_order() -> None:
    label, items = parse_line("availability deterioration: store out-of-stock share = 42%, 2024-05-08 to 2024-05-14; "
                              "weekly sales = 1.9, 2024-05-08 to 2024-05-14", "plausible_explanation", ["e1", "e2"])
    assert label == "availability deterioration"
    assert [i.evidence_id for i in items] == ["e1", "e2"]
    assert {i.statement_class for i in items} == {"plausible_explanation"}


def test_ids_are_not_guessed_when_counts_differ() -> None:
    _, items = parse_line("a finding: weekly sales = 1, 2024-05-08 to 2024-05-14; weekly sales = 2, 2024-05-15 to 2024-05-21",
                          "observed_fact", ["only_one"])
    assert all(i.evidence_id is None for i in items)


def test_unavailable_item_is_not_a_finding_label() -> None:
    label, items = parse_line("promotion share: not available (no promotion records)", "missing_information", ["e1"])
    assert label is None
    assert items[0].available is False and items[0].value is None


def test_label_requires_no_equals_sign() -> None:
    assert split_statement("weekly sales = 3, 2024-05-08 to 2024-05-14")[0] is None
