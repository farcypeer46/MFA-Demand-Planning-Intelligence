"""B3 units: independent SYNTHETIC product ids, planted scenario events and the sandbox investigation-database guard.
All data here is SYNTHETIC; nothing is a result."""

from __future__ import annotations

import re
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

from mfa.config import ROOT
from mfa.data_contracts.ids import ITEM_PATTERN, SYNTHETIC_ITEM_PATTERN, dept_of
from mfa.demo_package import make_package_bundle, scenario_role
from mfa.ingestion.synthetic import make_bundle
from mfa.investigation.m5_build import build_m5_database
from mfa.investigation.settings import load_investigation_settings

M5_ID = re.compile(r"\b(?:HOBBIES|HOUSEHOLD|FOODS)_\d_\d{3}\b")  # any M5-shaped product id


SYN_ID = re.compile(SYNTHETIC_ITEM_PATTERN)


def _pkg(n=30, weeks=130, seed=0, as_of=100):
    return make_package_bundle(n, weeks, seed, as_of)


def test_the_package_code_lies_outside_the_guarded_model_code():
    """A change under MODEL_CODE invalidates the registered forecasting evidence, so the package must live elsewhere."""
    from mfa import demo_package
    from mfa.planning_outputs.evidence_run import MODEL_CODE

    rel = Path(demo_package.__file__).resolve().relative_to(ROOT).as_posix()
    assert not any(rel.startswith(m + "/") for m in MODEL_CODE), rel


def test_package_ids_never_take_the_shape_of_an_m5_product_and_are_deterministic():
    b = _pkg()
    ids = set(b.sales["item_id"]) | set(b.prices["item_id"])
    assert len(set(b.sales["item_id"])) == 30
    assert all(SYN_ID.fullmatch(i) for i in ids)
    assert not any(M5_ID.search(i) for i in ids)
    assert set(b.sales["dept_id"]) == {"HOBBIES_SYN", "HOUSEHOLD_SYN"}
    assert (b.sales["item_id"].map(dept_of) == b.sales["dept_id"]).all()
    assert (b.sales["id"] == b.sales["item_id"] + "_" + b.sales["store_id"] + "_evaluation").all()
    assert _pkg().sales["item_id"].equals(b.sales["item_id"])
    assert not _pkg(seed=1).sales["item_id"].equals(b.sales["item_id"])


def test_planted_events_touch_only_their_items_and_only_the_last_four_weeks():
    n, as_of = 12, 100
    a = make_bundle(n_items=n, n_weeks=130)
    b = make_package_bundle(n, 130, 0, as_of)
    days = [c for c in a.sales.columns if c.startswith("d_")]
    early = days[: 7 * (as_of - 4)]
    np.testing.assert_array_equal(a.sales[early].to_numpy(), b.sales[early].to_numpy())
    roles = {k: scenario_role(k, n) for k in range(n)}
    assert {r for r in roles.values() if r} == {"level_drop", "level_rise", "stockout", "price_cut"}
    for k, role in roles.items():
        rows = slice(4 * k, 4 * k + 4)  # 4 stores per item
        same = np.array_equal(a.sales.iloc[rows][days].to_numpy(), b.sales.iloc[rows][days].to_numpy())
        assert same == (role is None), (k, role)
    late = days[7 * (as_of - 4) : 7 * as_of]
    drop = next(k for k, r in roles.items() if r == "level_drop")
    rise = next(k for k, r in roles.items() if r == "level_rise")
    d, r_ = slice(4 * drop, 4 * drop + 4), slice(4 * rise, 4 * rise + 4)
    assert b.sales.iloc[d][late].to_numpy().sum() < a.sales.iloc[d][late].to_numpy().sum()
    assert b.sales.iloc[r_][late].to_numpy().sum() > a.sales.iloc[r_][late].to_numpy().sum()
    cut = next(k for k, r in roles.items() if r == "price_cut")
    item = b.sales["item_id"].iloc[4 * cut]
    p = b.prices[b.prices["item_id"] == item].set_index(["store_id", "wm_yr_wk"])["sell_price"]
    q = a.prices[a.prices["item_id"] == a.sales["item_id"].iloc[4 * cut]].set_index(["store_id", "wm_yr_wk"])[
        "sell_price"
    ]
    changed = (p != q).groupby(level=1).any()
    assert changed[changed].index.tolist() == [11101 + as_of - 2]


def test_the_as_of_week_must_leave_room_for_the_events():
    with pytest.raises(ValueError):
        make_package_bundle(6, 50, 0, 60)
    with pytest.raises(ValueError):
        make_package_bundle(6, 50, 0, 5)


def test_a_sandbox_investigation_build_refuses_a_registered_development_database(tmp_path):
    s = load_investigation_settings(root=tmp_path)
    src = tmp_path / "dev.duckdb"
    with duckdb.connect(str(src)) as con:
        con.execute("CREATE TABLE dev_window_meta(key VARCHAR, value VARCHAR)")
    with pytest.raises(ValueError, match="refuses a registered development database"):
        build_m5_database(
            s, source=src, result=tmp_path / "r.pkl", out=tmp_path / "o.duckdb", sandbox_max_week=10
        )
    with pytest.raises(ValueError, match="explicit source, result and output"):
        build_m5_database(s, source=src, sandbox_max_week=10)
    assert not (tmp_path / "o.duckdb").exists()


def test_the_promotion_parsers_read_synthetic_ids_and_m5_ids_as_before():
    from mfa.ai_agents.signal_agent import ITEM_RE, ITEM_TOKEN_RE
    from mfa.model_validation.regex_baseline import ITEM

    assert ITEM_RE.match("SYN-HB-1042") and ITEM_RE.match("HOBBIES_1_001")
    assert not ITEM_RE.match("SYN-HB-104") and not ITEM_RE.match("FOODS_1_001")
    assert ITEM.search("- SYN-HH-2087: 20% off").group(1) == "SYN-HH-2087"
    assert ITEM.search("- HOUSEHOLD_2_336: 20% off").group(1) == "HOUSEHOLD_2_336"
    assert ITEM_TOKEN_RE.findall("syn-hb-1042 and HOBBIES_1_002") == ["syn-hb-1042", "HOBBIES_1_002"]
    assert re.fullmatch(ITEM_PATTERN, "SYN-HB-1042") and not re.search(ITEM_PATTERN, "SYN-HX-1042")


def test_department_of_an_m5_id_is_unchanged():
    assert dept_of("HOUSEHOLD_2_336") == "HOUSEHOLD_2" and dept_of("SYN-HH-2087") == "HOUSEHOLD_SYN"


def test_a_synthetic_export_carries_the_code_in_its_ids_and_refuses_any_leftover_m5():
    from mfa.planning_outputs import ui_export as ui

    def parts():
        ov = {"dataset": "M5", "evaluation_class": ui.SANDBOX_CLASS}
        exc = {
            "dataset": "M5",
            "investigation_id": "INV-B-M5-SYN-HB-1042-CA-W166",
            "product_id": "SYN-HB-1042",
        }
        frn = {"dataset": "FRN", "investigation_id": "INV-B-FRN-S1-P2-W8"}
        inv = [{"dataset": "M5", "investigation_id": "INV-B-M5-SYN-HB-1042-CA-W166", "facts": ["sales fell"]}]
        return ov, {"exceptions.csv": [exc, frn]}, inv, {"datasets": ["M5", "FRN"]}

    ov, rows, inv, head = parts()
    ui.relabel_dataset("SYNTHETIC", ov, rows, inv, head)
    assert rows["exceptions.csv"][0]["investigation_id"] == "INV-B-SYNTHETIC-SYN-HB-1042-CA-W166"
    assert (
        inv[0]["investigation_id"] == rows["exceptions.csv"][0]["investigation_id"]
    )  # cross-file reference kept
    assert rows["exceptions.csv"][1]["investigation_id"] == "INV-B-FRN-S1-P2-W8"  # FRN never touched
    assert head["datasets"] == ["SYNTHETIC", "FRN"]
    ov, rows, inv, head = parts()
    inv[0]["facts"] = ["the M5 location is a region"]
    with pytest.raises(ui.ExportError, match="still names M5"):
        ui.relabel_dataset("SYNTHETIC", ov, rows, inv, head)


def test_the_raw_contract_takes_an_all_synthetic_bundle_and_refuses_a_mixed_one():
    from mfa.data_contracts.raw import ContractViolation, validate_raw

    b = make_package_bundle(6, 60, 0, 50)
    validate_raw(b.sales, b.calendar, b.prices, "raw bundle")
    m5 = make_bundle(n_items=6, n_weeks=60)
    mixed = pd.concat([m5.sales.iloc[:4], b.sales.iloc[4:]], ignore_index=True)
    prices = pd.concat([m5.prices, b.prices], ignore_index=True)
    with pytest.raises(ContractViolation, match="malformed_item_id"):
        validate_raw(mixed, b.calendar, prices, "raw bundle")
