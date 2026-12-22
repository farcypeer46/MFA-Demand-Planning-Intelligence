"""Portable mode (no backend export, committed evidence only): ranks are positions among listed exceptions, never a
recorded priority score (P4); recorded AI answers that are not re-checked here are not reported as failing (P5); the
sidebar names the source (P7)."""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

import pytest
from adapters.contract import ExceptionRecord, listed_ranks
from adapters.evidence_provider import CommittedEvidenceProvider
from adapters.export_provider import BackendExportProvider, load_export
from conftest import write_export
from streamlit.testing.v1 import AppTest

HARNESS = str(Path(__file__).resolve().parent / "page_harness.py")
APP = str(Path(__file__).resolve().parents[1] / "app.py")


def _e(eid: str, priority: float | None) -> ExceptionRecord:
    return ExceptionRecord(exception_id=eid, dataset="M5", product_id="P", location_id="CA", period="2016-01-04..2016-01-10",
                           actual=1.0, forecast=1.0, deviation_pct=0.0, priority=priority, severity=None, status=None, investigation_id=None,
                           exposure_usd=None)


def test_listed_ranks_are_positions_by_priority() -> None:
    assert listed_ranks([_e("a", 18803.6), _e("b", 3.0), _e("c", None)]) == {"b": 1, "a": 2}
    assert listed_ranks([_e(str(i), float(i)) for i in range(1, 51)]) == {str(i): i for i in range(1, 51)}  # backend ranks kept


def _run(page: str) -> AppTest:
    at = AppTest.from_file(HARNESS, default_timeout=60)
    at.session_state["_harness_page"] = page
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def _text(at: AppTest) -> str:
    raw = " ".join([m.value for m in at.markdown] + [c.value for c in at.caption])
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw))


def _assert_overview_and_copilot_agree(prov: Any, expect_score_ranks: dict[str, int] | None = None) -> None:
    listed = prov.exceptions("M5")
    ranks = listed_ranks(listed)
    assert sorted(ranks.values()) == list(range(1, len(ranks) + 1))
    if expect_score_ranks is not None:
        assert ranks == expect_score_ranks
    at = _run("overview")
    shown = [int(v) for df in at.dataframe if "Rank" in df.value.columns for v in df.value["Rank"].dropna()]
    assert shown and all(v <= len(listed) for v in shown)  # never the recorded priority score
    from copilot.data import DataContext
    from copilot.tools.analytics import Ctx, ToolInput, get_exception_details

    for e in (x for x in listed if x.exception_id in ranks):
        res = get_exception_details(Ctx(DataContext(prov), ToolInput(dataset="M5", product_id=e.product_id, location_id=e.location_id)))
        rank_findings = [f for f in res.findings if f.label == "Priority rank among listed exceptions"]
        assert rank_findings and rank_findings[0].display == f"#{ranks[e.exception_id]}"


def test_portable_overview_and_copilot_agree_on_rank() -> None:
    prov = CommittedEvidenceProvider()
    if not prov.exceptions("M5"):
        pytest.skip("No M5 case in the committed evidence (public release); "
                    "test_score_priorities_are_ranked_alike_everywhere covers the rule")
    _assert_overview_and_copilot_agree(prov)


def test_score_priorities_are_ranked_alike_everywhere(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """P4 on an export fixture whose priorities are scores, not ranks (TEST FIXTURE values)."""
    d = write_export(tmp_path / "e")
    with (d / "exceptions.csv").open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    m5 = next(r for r in rows if r["exception_id"] == "M5-FIX-1")
    m5["priority"] = "18803.6"
    rows.append({**m5, "exception_id": "M5-FIX-2", "product_id": "ITEM_2", "priority": "3.0", "investigation_id": ""})
    with (d / "exceptions.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    monkeypatch.setenv("MFA_UI_EXPORT_DIR", str(d))
    _assert_overview_and_copilot_agree(BackendExportProvider(load_export(d)), {"M5-FIX-2": 1, "M5-FIX-1": 2})


def test_portable_about_does_not_report_unchecked_answers_as_failed() -> None:
    text = _text(_run("about"))
    assert "are not re-checked here" in text
    assert "0 of 10 recorded AI answers" not in text


def test_portable_sidebar_names_recorded_evidence() -> None:
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert "Recorded evidence" in _text(at) and "Recorded package" not in _text(at)
