"""Scripted provider for tests: returns given outputs or raises given failures. Never calls the network."""

from __future__ import annotations

from typing import Any, Callable, TypeVar

from pydantic import BaseModel

from copilot.providers.base import LlmResult, ProviderUnavailable

T = TypeVar("T", bound=BaseModel)
Script = Callable[[str, str, str, type], Any]  # (task, system, user, schema) -> model instance | dict | Exception


class MockProvider:
    name = "mock"
    live = True  # behaves as a live provider for the engine; labelled "mocked" in test records

    def __init__(self, script: Script, cost_per_call: float = 0.0) -> None:
        self.script = script
        self.calls: list[dict[str, str]] = []
        self.cost_per_call = cost_per_call

    def availability(self) -> str | None:
        return None

    def parse(self, *, system: str, user: str, schema: type[T], task: str, session_spend: float) -> LlmResult[T]:
        self.calls.append({"task": task, "user": user})
        out = self.script(task, system, user, schema)
        if isinstance(out, Exception):
            raise out
        if isinstance(out, dict):
            try:
                out = schema.model_validate(out)
            except Exception as exc:
                raise ProviderUnavailable("invalid_output") from exc
        if not isinstance(out, schema):
            raise ProviderUnavailable("invalid_output")
        return LlmResult(parsed=out, model="mock", input_tokens=len(user) // 3, output_tokens=100, cost_usd=self.cost_per_call, latency_s=0.0)
