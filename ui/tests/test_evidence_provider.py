"""Committed demonstration evidence: values match the committed artifacts and the integrity rules hold."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from adapters.card_parser import parse_card
from adapters.evidence_provider import EVIDENCE_FILES, REPO_ROOT, SCENARIOS, CommittedEvidenceProvider
from conftest import committed_m5_case_ids

UI_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def prov() -> CommittedEvidenceProvider:
    return CommittedEvidenceProvider()


def _all_cards() -> list[str]:
    cards: list[str] = []
    worked = json.loads((REPO_ROOT / EVIDENCE_FILES["worked_examples"]).read_text())
    for x in worked:
        for arm in x["arms"].values():
            cards.append(arm["card_markdown"])
    for line in (REPO_ROOT / EVIDENCE_FILES["pilot_progress"]).read_text().splitlines():
        if line.strip():
            rec = json.loads(line)
            if rec.get("card_markdown"):
                cards.append(rec["card_markdown"])
    return cards


def test_every_committed_card_parses_completely() -> None:
    cards = _all_cards()
    assert len(cards) >= 20
    for md in cards:
        card = parse_card(md)
        assert card.unparsed_lines == [], card.unparsed_lines[:3]
        assert card.recommendation is not None


def test_forecast_headline_values(prov: CommittedEvidenceProvider) -> None:
    f = prov.forecast_evidence()
    by = {m.model: m for m in f.models}
    champ = next(m for m in f.models if m.role == "champion")
    assert round(champ.wape_pct, 2) == 28.36
    assert round(champ.bias_pct or 0, 2) == -0.07
    assert round(by["ets"].wape_pct, 2) == 28.66
    assert round(by["lgbm_median"].wape_pct, 2) == 27.41
    assert round(f.coverage_pct, 1) == 79.7
    assert f.series == 4836
    assert f.horizon_weeks == 8
    assert f.blocks_won == 4


def test_arm_metrics(prov: CommittedEvidenceProvider) -> None:
    m = prov.arm_metrics()
    assert (m["C"].accepted + m["C"].repaired, m["C"].repaired, m["C"].attempts) == (59, 1, 60)
    assert (m["D"].accepted + m["D"].repaired, m["D"].rejected) == (46, 14)
    assert round(100 * m["C"].acceptance_share, 1) == 98.3
    assert round(100 * m["D"].acceptance_share, 1) == 76.7
    assert m["B"].cost_mean_usd == 0


def test_benchmark_pool(prov: CommittedEvidenceProvider) -> None:
    pool = prov.benchmark_pool()
    assert (pool.all_cases, pool.evaluation_pool) == (186870, 32678)


def test_only_registered_demonstration_cases_are_shown(prov: CommittedEvidenceProvider) -> None:
    series = set(prov.demonstration_series())
    for e in prov.all_exceptions():
        if e.dataset == "FRN":
            assert e.exception_id.rsplit("-W", 1)[0] in series
    # Every registered scenario is shown, except an M5 case the committed evidence does not hold (the public release
    # withholds individual M5 observations); nothing unregistered is shown.
    m5_present = committed_m5_case_ids()
    expected = {cid for cid, _t, _a in SCENARIOS if not cid.startswith("M5-") or cid in m5_present}
    assert {e.exception_id for e in prov.all_exceptions()} == expected


def test_frn_has_no_financial_values(prov: CommittedEvidenceProvider) -> None:
    for e in prov.exceptions("FRN"):
        assert e.exposure_usd is None


def test_rejected_output_is_a_labelled_fallback(prov: CommittedEvidenceProvider) -> None:
    inv = prov.investigations_for("FRN-S771-P860-W09")["D"]
    assert inv.verification_status == "rejected"
    assert inv.source_type == "recorded_fallback"
    assert inv.fallback_card_arm == "B"
    assert inv.rationale is None
    assert inv.rejected_submission is not None


def test_accepted_ai_investigations_name_their_model(prov: CommittedEvidenceProvider) -> None:
    for e in prov.all_exceptions():
        for inv in prov.investigations_for(e.exception_id).values():
            if inv.source_type == "recorded_ai":
                assert inv.model and inv.verification_status in ("accepted", "repaired")
            if inv.source_type == "deterministic":
                assert not inv.tool_trace


def test_no_human_evaluation_or_registered_case_files_are_read() -> None:
    forbidden = re.compile(r"human_eval|blinding_key|live_ai_progress\.jsonl.*registered|registered/live_ai_results|data/signals/test|eval\.parquet")
    for rel in EVIDENCE_FILES.values():
        assert not forbidden.search(rel), rel
        assert "/registered/live_ai_results" not in rel and "registered/live_ai_progress" not in rel
    for py in UI_ROOT.rglob("*.py"):
        if ".venv" in py.parts or py.name.startswith("test_"):
            continue
        text = py.read_text()
        for word in ("human_eval", "blinding_key", "eval.parquet", "data/signals/test", "ANTHROPIC_API_KEY"):
            assert word not in text, f"{py}: {word}"
