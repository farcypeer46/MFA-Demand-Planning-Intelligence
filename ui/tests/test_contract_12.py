"""Contract 1.2 (opt-in, additions only): the seven investigation fields load only from a 1.2 export, null means "not
computed" and is never shown, and an unresolved card is never presented as a conclusion. TEST FIXTURE values only."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest
from adapters.export_provider import INVESTIGATION_EXT_12, load_export
from conftest import write_export
from streamlit.testing.v1 import AppTest

HARNESS = str(Path(__file__).resolve().parent / "page_harness.py")

FIELDS_12: dict[str, Any] = {
    "peer_status": "localized",
    "availability_status": None,  # null = not computed
    "bias_status": {"status": "persistent_over", "bias_ratio": 1.85, "bias_units": 12.5, "units_sold_4wk": 6.0,
                    "low_base": True, "evidence_ids": ["ev_1"]},
    "investigated_period_reason": {"reason": "card week", "investigated_week": "2016-01-04..2016-01-10",
                                   "card_week": "2016-01-04..2016-01-10", "card_week_sales_to_forecast": 0.7,
                                   "trigger": "level_shift", "trigger_holds_at_card_week": False},
    "card_consistency": {"card_cause": "level_shift", "card_cause_role": "screening_signal", "cause": "conflicting",
                         "period": "consistent", "unresolved": True, "recommendation_authoritative": False},
    "evidence_as_of": {"case_cutoff": "2016-01-10", "last_observation": "2016-01-10", "latest_forecast_origin": "2015-12-28"},
    "claim_verification": {"verifier_version": "fixture", "state": "passed", "text_repaired": False, "findings": []},
}


def _export_12(root: Path, version: str) -> Path:
    d = write_export(root)
    invs = json.loads((d / "investigations.json").read_text())
    invs[0].update(copy.deepcopy(FIELDS_12))
    (d / "investigations.json").write_text(json.dumps(invs))
    m = json.loads((d / "manifest.json").read_text())
    m["schema_version"] = version
    (d / "manifest.json").write_text(json.dumps(m))
    return d


def test_12_fields_load_from_a_12_export(tmp_path: Path) -> None:
    x = load_export(_export_12(tmp_path / "e", "1.2"))
    ext = next(i for i in x.investigations if i.investigation_id == "INV-1").ext
    assert ext["card_consistency"]["unresolved"] is True
    assert ext["bias_status"]["bias_ratio"] == 1.85  # uncapped
    assert "availability_status" not in ext  # null is not computed, not a status
    assert not any("newer than" in w for w in x.warnings)


def test_12_fields_ignored_in_an_11_export(tmp_path: Path) -> None:
    x = load_export(_export_12(tmp_path / "e", "1.1"))
    ext = next(i for i in x.investigations if i.investigation_id == "INV-1").ext
    assert not set(INVESTIGATION_EXT_12) & set(ext)


@pytest.mark.parametrize("version", ["1.2", "1.1"])
def test_unresolved_card_is_not_a_conclusion(version: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("MFA_UI_EXPORT_DIR", str(_export_12(tmp_path / "e", version)))
    at = AppTest.from_file(HARNESS, default_timeout=60)
    at.session_state["_harness_page"] = "investigation"
    at.session_state["sel_case"] = "M5-FIX-1"
    at.session_state["sel_arm"] = "B"
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", " ".join(m.value for m in at.markdown)))
    if version == "1.2":
        assert "UNRESOLVED: card and investigation disagree" in text
        assert "No forecast change was proposed" in text
        assert "a screening signal, not an established cause" in text
        assert "persistent over-forecast" in text and "ratio +185.0%" in text and "low base" in text
        assert "Availability:" not in text  # null field is not shown
        assert "Not authoritative (unresolved)" in text and "Recommended action</div>" not in " ".join(m.value for m in at.markdown)
    else:
        assert "UNRESOLVED" not in text and "Forecast bias:" not in text
