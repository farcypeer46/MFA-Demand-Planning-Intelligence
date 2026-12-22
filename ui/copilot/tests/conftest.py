"""Copilot test setup. Uses the backend UI export read-only (default: the integration-4.1 candidate export)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

UI_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(UI_ROOT))

DEFAULT_EXPORT = UI_ROOT.parents[1] / "integration-4.1" / "runs" / "ui_export" / "candidate-4.1"


def export_dir() -> Path | None:
    p = Path(os.environ.get("MFA_COPILOT_TEST_EXPORT", "") or DEFAULT_EXPORT)
    return p if (p / "manifest.json").is_file() else None


M5_SUITE_SKIP = ("Internal M5 integration suite: pinned to a real M5 backend export (set MFA_COPILOT_TEST_EXPORT); "
                 "the public build runs copilot/tests/test_package_suite.py on the shipped package instead")


@pytest.fixture(scope="session")
def data():
    d = export_dir()
    if d is None:
        pytest.skip(M5_SUITE_SKIP)
    from adapters.export_provider import BackendExportProvider, load_export
    from adapters.supplement import load_supplement

    from copilot.data import DataContext

    exp = load_export(d)
    if exp.synthetic:  # the pinned M5 cases and values cannot exist in a SYNTHETIC export
        pytest.skip(M5_SUITE_SKIP)
    return DataContext(BackendExportProvider(exp), load_supplement(d))


def package_dir() -> Path | None:
    """The data package the data-driven suite runs on: MFA_COPILOT_TEST_PACKAGE, else the shipped ui/demo_bundle."""
    p = Path(os.environ.get("MFA_COPILOT_TEST_PACKAGE", "") or UI_ROOT / "demo_bundle")
    return p if (p / "manifest.json").is_file() else None


@pytest.fixture(scope="session")
def pkg_data():
    """The package as the app reads it: the export, its supplement, and the committed FRN cases when the export has
    none (services.provider does the same). Expected values in the suite come from these rows, never from literals."""
    d = package_dir()
    if d is None:
        pytest.skip("No data package (ui/demo_bundle or MFA_COPILOT_TEST_PACKAGE)")
    from adapters.committed_frn import WithCommittedFRN
    from adapters.evidence_provider import CommittedEvidenceProvider, missing_evidence_files
    from adapters.export_provider import BackendExportProvider, load_export
    from adapters.supplement import load_supplement

    from copilot.data import DataContext

    prov = BackendExportProvider(load_export(d))
    if "FRN" not in prov.datasets() and not missing_evidence_files():
        prov = WithCommittedFRN(prov, CommittedEvidenceProvider())
    return DataContext(prov, load_supplement(d))


@pytest.fixture(autouse=True)
def _no_live(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No test ever calls the network or writes to a real ledger."""
    monkeypatch.setenv("MFA_COPILOT_LIVE", "0")
    monkeypatch.setenv("MFA_COPILOT_LEDGER", str(tmp_path / "ledger.csv"))
    proj = tmp_path / "project_ledger.csv"
    proj.write_text("ts_utc,task,model,cost_usd,mode\n2026-01-01T00:00:00Z,fixture,claude-haiku-5-5,0,live\n")
    monkeypatch.setenv("MFA_COPILOT_PROJECT_LEDGER", str(proj))
    monkeypatch.setenv("MFA_SPEND_DISCOVERY", "0")  # tests never read the real ledgers of other worktrees
    from copilot import spend

    monkeypatch.setattr(spend, "ADJUSTMENTS_PATH", tmp_path / "no_adjustments.csv")
