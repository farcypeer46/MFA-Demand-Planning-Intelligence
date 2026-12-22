"""Run manifests (ADR-013): lifecycle, completeness of the nine fields for every run type, release mode, no secrets.
Isolated data roots; backtest, eval and cycle bodies are replaced by stubs (no model training, no AI call)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mfa import run as run_mod
from mfa.config import load_config
from mfa.pipeline import step_data
from mfa.run import DirtyTreeError, RunContext, manifest_completeness
from mfa.store import connect


def _manifests(root: Path, kind: str) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted((root / "runs").glob(f"{kind}-*/manifest.json"))]


@pytest.fixture()
def data_root(tmp_path, bundle):
    cfg = load_config(root=tmp_path)
    step_data(cfg, download=False, bundle=bundle)
    return cfg


def _complete(m: dict) -> None:
    c = manifest_completeness(m)
    assert all(c.values()), {k: v for k, v in c.items() if not v}


def test_data_run_manifest_is_complete(data_root):
    (m,) = _manifests(data_root.root, "data")
    assert m["status"] == "completed" and m["finished_utc"]
    _complete(m)
    written = m["outputs"]["processed_tables_written"]
    assert {"sales_weekly", "availability_runs", "price_episodes", "row_count_ledger"} <= set(written)
    assert all(len(v) == 64 for v in written.values())
    assert m["data_version"] == written["sales_weekly"]
    assert m["evidence_class"] in ("release (clean tree)", "development run (dirty)")
    assert m["inputs"]["processed_tables_read"] == {}  # inputs kept apart from outputs


def test_rebuild_reproduces_identical_logical_tables(data_root, bundle):
    step_data(data_root, download=False, bundle=bundle)
    a, b = _manifests(data_root.root, "data")
    assert a["outputs"]["processed_tables_written"] == b["outputs"]["processed_tables_written"]


def test_signals_and_inspect_manifests_are_complete(data_root):
    from mfa.ingestion.data_inspection import inspect_dataset
    from mfa.promo_intake import step_signals

    step_signals(data_root, "regex")
    inspect_dataset(data_root)
    (s,) = _manifests(data_root.root, "signals")
    (i,) = _manifests(data_root.root, "inspect")
    for m in (s, i):
        assert m["status"] == "completed"
        _complete(m)
    assert any(k.endswith("emails.jsonl") for k in s["inputs"]["raw_files"])
    assert "promo_events" in s["outputs"]["processed_tables_written"]
    assert "sales_weekly" in i["inputs"]["processed_tables_read"]


@pytest.mark.parametrize(
    ("module", "inner", "outer", "kind"),
    [
        ("mfa.pipeline", "_step_backtest", "step_backtest", "backtest-dev"),
        ("mfa.model_validation.run_all", "_run_eval", "run_eval", "eval"),
        ("mfa.planning_outputs.cycle", "_run_cycle", "run_cycle", "cycle"),
    ],
)
def test_backtest_eval_cycle_wrappers_write_complete_manifests(
    data_root, monkeypatch, module, inner, outer, kind
):
    import importlib

    mod = importlib.import_module(module)

    def stub(cfg, *args):
        run = args[-1]
        with connect(cfg.path("duckdb"), read_only=True) as con:
            run.record_table_read(con, "sales_weekly")
        run.record_seed("stub", 7)
        return run.run_id

    monkeypatch.setattr(mod, inner, stub)
    rid = getattr(mod, outer)(data_root)
    (m,) = _manifests(data_root.root, kind)
    assert m["run_id"] == rid and m["status"] == "completed"
    _complete(m)
    assert m["seeds"]["stub"] == 7 and "sales_weekly" in m["inputs"]["processed_tables_read"]

    def boom(cfg, *args):
        raise RuntimeError("stub failure")

    monkeypatch.setattr(mod, inner, boom)
    with pytest.raises(RuntimeError):
        getattr(mod, outer)(data_root)
    states = sorted(x["status"] for x in _manifests(data_root.root, kind))
    assert states == ["completed", "failed"]
    failed = next(x for x in _manifests(data_root.root, kind) if x["status"] == "failed")
    assert failed["error"]["type"] == "RuntimeError"


def test_failed_data_run_is_never_marked_completed(tmp_path, bundle):
    cfg = load_config(root=tmp_path)
    bad = bundle.sales.copy()
    bad.loc[0, "d_5"] = -1
    from mfa.data_contracts.raw import ContractViolation
    from mfa.ingestion.adapters.base import RawBundle

    with pytest.raises(ContractViolation):
        step_data(
            cfg, download=False, bundle=RawBundle(sales=bad, calendar=bundle.calendar, prices=bundle.prices)
        )
    (m,) = _manifests(tmp_path, "data")
    assert m["status"] == "failed" and m["error"]["type"] == "ContractViolation"
    assert not cfg.path("duckdb").exists()  # nothing was written


def test_interrupted_run_stays_running(tmp_path):
    cfg = load_config(root=tmp_path)
    ctx = RunContext(cfg, "data")
    ctx.__enter__()  # simulate a crash: no __exit__
    (m,) = _manifests(tmp_path, "data")
    assert m["status"] == "running" and m["finished_utc"] is None


def test_release_mode_refuses_a_dirty_tree(tmp_path, monkeypatch):
    cfg = load_config(root=tmp_path)
    monkeypatch.setattr(
        run_mod,
        "git_state",
        lambda root: {"revision": "a" * 40, "dirty": True, "dirty_paths": ["x"], "available": True},
    )
    with pytest.raises(DirtyTreeError), RunContext(cfg, "data", release=True):
        pass
    assert not (tmp_path / "runs").exists() or not list((tmp_path / "runs").iterdir())
    monkeypatch.setenv("MFA_RELEASE", "1")
    with pytest.raises(DirtyTreeError), RunContext(cfg, "data"):
        pass


def test_reserved_fields_cannot_be_overwritten(tmp_path):
    with RunContext(load_config(root=tmp_path), "data") as ctx, pytest.raises(ValueError):
        ctx.add("git", {})


def test_no_secret_reaches_a_manifest(tmp_path, bundle, monkeypatch):
    token = "sk-ant-TEST-do-not-log-9f8e7d"
    monkeypatch.setenv("ANTHROPIC_API_KEY", token)
    monkeypatch.setenv("OPENAI_API_KEY", token)
    cfg = load_config(root=tmp_path)
    step_data(cfg, download=False, bundle=bundle)
    text = next((tmp_path / "runs").glob("data-*/manifest.json")).read_text()
    assert token not in text and "ANTHROPIC_API_KEY" not in text
