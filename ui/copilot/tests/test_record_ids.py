"""Record ids (exception, investigation, demonstration) are case references, not products: the entity check must not read
INV-B-SYNTHETIC-SYN-HB-1042-CA-W166 as an out-of-scope product, and the figure check must not read its digits as figures.
Pure unit tests: no export or package needed."""

from __future__ import annotations

import pytest

from copilot.data import M5_ITEM_RE, RECORD_ID_RE, normalize_product
from copilot.verification.checks import _strip_ids, _window_entities


@pytest.mark.parametrize("pid", ["SYN-HB-1042", "SYN-HH-0007", "HOBBIES_1_354", "HOUSEHOLD_2_101", "FOODS_3_090"])
def test_product_ids_still_match(pid: str) -> None:
    assert M5_ITEM_RE.fullmatch(pid)
    assert normalize_product(pid.lower()) == pid


@pytest.mark.parametrize("rid", ["INV-B-SYNTHETIC-SYN-HB-1042-CA-W166", "EXC-FRN-S406-P677-W05", "DEMO-FRN-S557-P374-W06"])
def test_record_ids_are_not_products(rid: str) -> None:
    assert not M5_ITEM_RE.fullmatch(rid)
    assert RECORD_ID_RE.fullmatch(rid)
    assert _window_entities(f"see {rid} for details")[0] == set()


def test_no_product_is_found_inside_a_synthetic_record_id() -> None:
    prods, locs = _window_entities("Case INV-B-SYNTHETIC-SYN-HB-1042-CA-W166 shows SYN-HB-1042 in California.")
    assert prods == {"SYN-HB-1042"} and locs == {"CA"}


def test_m5_item_inside_an_m5_record_id_is_still_found() -> None:
    """Unchanged M5 behaviour: the M5 item pattern is found wherever it is written."""
    assert "HOBBIES_1_354" in _window_entities("INV-B-M5-HOBBIES_1_354-CA-W166")[0]


def test_record_id_digits_are_not_figures() -> None:
    stripped = _strip_ids("INV-B-SYNTHETIC-SYN-HB-1042-CA-W166 and EXC-FRN-S406-P677-W05 had 42 units")
    assert "1042" not in stripped and "166" not in stripped and "406" not in stripped and "42 units" in stripped
