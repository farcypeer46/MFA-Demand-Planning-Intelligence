"""SYNTHETIC test fixture: a scripted stand-in for the Anthropic Messages client (no network, no cost).

A script is a list of callables `step(messages) -> list[block]`; each returns the content blocks of one assistant
turn. Blocks are SimpleNamespace objects shaped like SDK blocks (type, id, name, input / text).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

Step = Callable[[list[dict[str, Any]]], list[Any]]


def tool_use(name: str, inp: dict[str, Any], i: int = 0) -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=f"tu_{name}_{i}", name=name, input=inp)


def text(t: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=t)


def last_results(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Parsed tool_result payloads of the latest user turn."""
    for m in reversed(messages):
        if m["role"] == "user" and isinstance(m["content"], list):
            return [json.loads(b["content"]) for b in m["content"] if b.get("type") == "tool_result"]
    return []


def all_evidence(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for m in messages:
        if m["role"] == "user" and isinstance(m["content"], list):
            for b in m["content"]:
                if b.get("type") == "tool_result":
                    out += json.loads(b["content"]).get("evidence", [])
    return out


class _Messages:
    def __init__(self, owner: FakeClient) -> None:
        self.owner = owner

    def create(self, **kwargs: Any) -> SimpleNamespace:
        o = self.owner
        o.calls.append(kwargs)
        if o.i >= len(o.script):
            blocks: list[Any] = [text("nothing more to say")]
        else:
            blocks = o.script[o.i](kwargs["messages"])
        o.i += 1
        stop = (
            o.stop_reasons[o.i - 1]
            if o.i - 1 < len(o.stop_reasons)
            else ("tool_use" if any(getattr(b, "type", "") == "tool_use" for b in blocks) else "end_turn")
        )
        usage = SimpleNamespace(
            input_tokens=o.input_tokens,
            output_tokens=o.output_tokens,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
        )
        return SimpleNamespace(content=blocks, stop_reason=stop, usage=usage, model=o.served_model)


class FakeClient:
    """`.messages.create` and `.beta.messages.create` both run the script."""

    def __init__(
        self,
        script: list[Step],
        *,
        served_model: str = "claude-sonnet-5-5",
        stop_reasons: list[str] | None = None,
        input_tokens: int = 1000,
        output_tokens: int = 200,
    ) -> None:
        self.script = script
        self.i = 0
        self.calls: list[dict[str, Any]] = []
        self.served_model = served_model
        self.stop_reasons = stop_reasons or []
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.messages = _Messages(self)
        self.beta = SimpleNamespace(messages=self.messages)
