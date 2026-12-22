"""Global spend accounting across both execution paths (offline; temporary fake worktrees only)."""

from __future__ import annotations

from pathlib import Path

import pytest

from copilot import spend
from copilot.config import CopilotConfig
from copilot.providers.base import BudgetGuard, ProviderUnavailable

HDR = "ts_utc,task,model,input_tokens,output_tokens,cache_read,cache_write,cost_usd,latency_s,prompt_hash,mode,batch\n"


def _row(i: int, cost: float, mode: str = "live") -> str:
    return f"2026-12-21T00:00:{i:02d}Z,investigation_C,claude-haiku-5-5,10,10,0,0,{cost:.6f},1.0,h{i},{mode},False\n"


def _worktree(root: Path, rows: list[str], copilot: list[str] | None = None) -> Path:
    (root / "reports").mkdir(parents=True)
    (root / "reports" / "MFA_LLM_Cost_Ledger.csv").write_text(HDR + "".join(rows))
    if copilot is not None:
        d = root / "ui" / "copilot" / "runs"
        d.mkdir(parents=True)
        (d / "copilot_cost_ledger.csv").write_text("ts_utc,session,task,model,cost_usd,mode\n" + "".join(copilot))
    return root


@pytest.fixture
def repo(tmp_path, monkeypatch):
    base = [_row(i, 1.0) for i in range(8)]  # $8 shared history
    main = _worktree(tmp_path / "main", base)  # stale copy
    integ = _worktree(tmp_path / "integ", [*base, _row(10, 0.25), _row(11, 0.5, "replay")])  # + $0.25 (+ replay, free)
    cop = _worktree(tmp_path / "copilot", base, copilot=["2026-12-22T05:58:00Z,s1,copilot_explain,claude-haiku-5-5,0.020000,live\n"])
    monkeypatch.setattr(spend, "worktree_roots", lambda start=None: [main, integ, cop])
    monkeypatch.setattr(spend, "ADJUSTMENTS_PATH", tmp_path / "adj.csv")
    (tmp_path / "adj.csv").write_text("ts_utc,task,model,input_tokens,output_tokens,cost_usd,mode,note\nx,diag,claude-haiku-5-5,1,1,0.000500,live,n\n")
    return tmp_path


def test_union_counts_stale_and_divergent_copies_once(repo):
    r = spend.global_spend(discover=True)
    assert r.project_rows == 9 and r.project_usd == pytest.approx(8.25)  # not 8 (stale copy) and not 24.25 (summed copies)
    assert r.copilot_usd == pytest.approx(0.02) and r.adjustments_usd == pytest.approx(0.0005)
    assert r.total_usd == pytest.approx(8.2705)


def test_hard_stop_counts_both_paths(repo, monkeypatch):
    # backend path at $16.95 in one worktree's copy; the Copilot's own ledger alone is tiny, but the global total binds
    (repo / "integ" / "reports" / "MFA_LLM_Cost_Ledger.csv").write_text(HDR + _row(30, 16.95))
    monkeypatch.setenv("MFA_SPEND_DISCOVERY", "1")
    monkeypatch.setenv("MFA_COPILOT_TOTAL_CEILING_USD", "5")
    g = BudgetGuard(CopilotConfig.from_env())
    sp = g.spend()
    assert sp.total_usd == pytest.approx(8 + 16.95 + 0.02 + 0.0005)
    with pytest.raises(ProviderUnavailable) as e:
        g.check(0.0, 0.01)
    assert e.value.reason == "project_hard_stop"


def test_copilot_ceiling_includes_adjustments(repo, monkeypatch):
    monkeypatch.setenv("MFA_SPEND_DISCOVERY", "1")
    monkeypatch.setenv("MFA_COPILOT_TOTAL_CEILING_USD", "0.0204")
    with pytest.raises(ProviderUnavailable) as e:
        BudgetGuard(CopilotConfig.from_env()).check(0.0, 0.0)  # 0.02 + 0.0005 > 0.0204
    assert e.value.reason == "total_ceiling"


def test_fail_closed_without_project_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(spend, "worktree_roots", lambda start=None: [tmp_path / "nowhere"])
    monkeypatch.setenv("MFA_COPILOT_PROJECT_LEDGER", str(tmp_path / "missing.csv"))
    monkeypatch.setenv("MFA_SPEND_DISCOVERY", "1")
    with pytest.raises(ProviderUnavailable) as e:
        BudgetGuard(CopilotConfig.from_env()).check(0.0, 0.001)
    assert e.value.reason == "ledger_unavailable"


def test_identical_rows_within_one_copy_both_count(tmp_path, monkeypatch):
    root = _worktree(tmp_path / "w", [_row(1, 0.5), _row(1, 0.5)])  # two real calls, same second, same values
    copy = _worktree(tmp_path / "w2", [_row(1, 0.5), _row(1, 0.5)])  # a second copy of the same history
    monkeypatch.setattr(spend, "worktree_roots", lambda start=None: [root, copy])
    monkeypatch.setattr(spend, "ADJUSTMENTS_PATH", tmp_path / "none.csv")
    r = spend.global_spend(discover=True)
    assert r.project_rows == 2 and r.project_usd == pytest.approx(1.0)
