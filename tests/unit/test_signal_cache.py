"""A cached agent extraction covering the whole inbox is reused: no API client, no new LLM sample."""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from mfa import promo_intake as signals


def _cfg(root: Path) -> Any:
    llm = SimpleNamespace(hard_stop_usd=18.0, timeout_s=5)
    return SimpleNamespace(path=lambda key: root / key, root=root, settings=SimpleNamespace(llm=llm))


def _inbox(root: Path, ids: list[str]) -> None:
    d = root / "signals" / "dev"
    d.mkdir(parents=True)
    rows = [{"email_id": i, "sent_date": "2016-01-02", "subject": "s", "body": "b"} for i in ids]
    (d / "emails.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    (d / "answer_key.jsonl").write_text("")


def _cache(root: Path, ids: list[str]) -> None:
    lines = [json.dumps({"email_id": i, "output": {"is_promo_related": False, "events": []}}) for i in ids]
    (root / "signals" / "dev" / "extractions_agent_m.jsonl").write_text("\n".join(lines) + "\n")


def _no_api(*_: Any, **__: Any) -> None:
    raise AssertionError("API client must not be created when the cache covers the inbox")


def test_covering_cache_is_reused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _inbox(tmp_path, ["E1", "E2"])
    _cache(tmp_path, ["E1", "E2"])
    monkeypatch.setattr("mfa.ai_agents.llm.LlmClient", _no_api)
    out = signals.extract_inbox(_cfg(tmp_path), "dev", "agent", model="m")
    assert set(out) == {"E1", "E2"}
    assert out["E1"] is not None and out["E1"].events == []


def test_partial_cache_is_not_reused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _inbox(tmp_path, ["E1", "E2"])
    _cache(tmp_path, ["E1"])
    monkeypatch.setattr("mfa.ai_agents.llm.LlmClient", _no_api)
    monkeypatch.setattr(signals, "_load_tables", lambda cfg: (None, None, None))
    with pytest.raises(AssertionError, match="must not be created"):
        signals.extract_inbox(_cfg(tmp_path), "dev", "agent", model="m")
