"""Data-source selection: an explicitly configured export wins; an invalid source is never silently replaced."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import write_export
from services import provider


def _bump_version(d: Path, version: str = "9.0") -> None:
    m = json.loads((d / "manifest.json").read_text())
    m["schema_version"] = version
    (d / "manifest.json").write_text(json.dumps(m))


def test_valid_export_is_used(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    d = write_export(tmp_path / "e")
    monkeypatch.setenv(provider.ENV_EXPORT_DIR, str(d))
    res = provider.resolve()
    assert res.status == "ok" and res.kind == "backend"
    assert res.provider is not None and res.provider.kind == "backend_export"


def test_no_export_or_package_uses_committed_evidence() -> None:
    res = provider.resolve()
    assert res.status == "ok" and res.kind == "committed"
    assert res.provider is not None and res.provider.kind == "committed_evidence"
    assert [s.status for s in res.sources if s.kind != "committed"] == ["missing", "missing"]


def test_package_is_used_when_no_export_is_configured(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv(provider.ENV_EXPORT_DIR)
    monkeypatch.setattr(provider, "DEFAULT_EXPORT_DIR", tmp_path / "absent_checkout_export")
    p = write_export(tmp_path / "pkg")
    monkeypatch.setenv(provider.ENV_PACKAGE_DIR, str(p))
    res = provider.resolve()
    assert res.kind == "package" and res.provider is not None


def test_invalid_export_is_never_silently_replaced(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    d = write_export(tmp_path / "e")
    _bump_version(d)
    monkeypatch.setenv(provider.ENV_EXPORT_DIR, str(d))
    res = provider.resolve()
    assert res.status == "invalid" and res.provider is None
    assert res.source is not None and res.source.incompatible_version
    chosen = provider.resolve("committed")  # only when the user picks another valid source
    assert chosen.status == "ok" and chosen.kind == "committed"


def test_choice_of_an_unavailable_source_is_ignored(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    d = write_export(tmp_path / "e")
    monkeypatch.setenv(provider.ENV_EXPORT_DIR, str(d))
    assert provider.resolve("package").kind == "backend"  # no package exists, so the default stands


def test_default_export_location_is_the_checkout() -> None:
    ui_root = Path(__file__).resolve().parents[1]
    assert ui_root.parent / "runs" / "ui_export" / "current" == provider.DEFAULT_EXPORT_DIR
    assert ui_root / "demo_bundle" == provider.DEFAULT_PACKAGE_DIR
