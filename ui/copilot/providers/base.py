"""Provider protocol, budget guard and the Copilot cost ledger (metadata only: no question or answer text is stored)."""

from __future__ import annotations

import csv
import datetime as dt
import threading
from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar

from pydantic import BaseModel

from copilot.config import PRICES, PROJECT_HARD_STOP_USD, PROJECT_RESERVE_USD, CopilotConfig
from copilot.spend import LedgerUnavailable, SpendReport, global_spend

T = TypeVar("T", bound=BaseModel)
LEDGER_FIELDS = ["ts_utc", "session", "task", "model", "input_tokens", "output_tokens", "cache_read", "cache_write", "cost_usd",
                 "latency_s", "outcome", "mode"]
_LOCK = threading.Lock()


class ProviderUnavailable(RuntimeError):
    """The live model cannot be used for this request. ``reason`` is a fixed code; the UI maps it to plain words."""

    REASONS = ("ledger_unavailable", "disabled", "no_key", "unknown_model", "session_budget", "total_ceiling", "project_hard_stop", "timeout",
               "rate_limit", "overloaded", "auth", "connection", "refusal", "truncated", "invalid_output", "error")

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(reason)
        self.reason = reason if reason in self.REASONS else "error"
        self.detail = detail


PLAIN_REASON = {
    "disabled": "Live AI is switched off in this workspace.",
    "no_key": "Live AI is not configured on this server.",
    "unknown_model": "The configured AI model is not recognised.",
    "session_budget": "This conversation reached its AI spending limit.",
    "total_ceiling": "The Copilot reached its approved AI spending ceiling.",
    "project_hard_stop": "The project's AI spending hard stop has been reached.",
    "ledger_unavailable": "The AI spending record could not be read, so live AI is paused.",
    "timeout": "The AI service took too long to respond.",
    "rate_limit": "The AI service is rate-limiting requests right now.",
    "overloaded": "The AI service is busy right now.",
    "auth": "The AI service rejected the server's credentials.",
    "connection": "The AI service could not be reached.",
    "refusal": "The AI model declined this request.",
    "truncated": "The AI response was cut off.",
    "invalid_output": "The AI response did not match the required format.",
    "error": "The AI service returned an error.",
}


@dataclass
class LlmResult(Generic[T]):
    parsed: T
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_s: float


class LlmProvider(Protocol):
    name: str
    live: bool

    def parse(self, *, system: str, user: str, schema: type[T], task: str, session_spend: float) -> LlmResult[T]: ...


def cost_usd(model: str, input_tokens: int, output_tokens: int, cache_read: int = 0, cache_write: int = 0) -> float:
    pin, pout = PRICES[model]
    return (input_tokens * pin + output_tokens * pout + cache_read * pin * 0.10 + cache_write * pin * 1.25) / 1e6


def estimate_max_cost(model: str, prompt_chars: int, max_output_tokens: int) -> float:
    """Upper-bound estimate before a call (≈3 characters per token, the full output allowance, cache write rate)."""
    pin, pout = PRICES[model]
    return (prompt_chars / 3.0 * pin * 1.25 + max_output_tokens * pout) / 1e6


class BudgetGuard:
    """Refuses a call whose worst-case cost would cross any limit: session budget, Copilot ceiling, or the project hard
    stop counted over BOTH execution paths (every copy of the project ledger + Copilot ledgers + adjustments; see
    copilot.spend). Fails closed when no project ledger can be read."""

    def __init__(self, cfg: CopilotConfig) -> None:
        self.cfg = cfg

    def spend(self) -> SpendReport:
        try:
            return global_spend(extra_project=[self.cfg.project_ledger_path], extra_copilot=[self.cfg.ledger_path])
        except LedgerUnavailable as exc:
            raise ProviderUnavailable("ledger_unavailable") from exc

    def copilot_total(self) -> float:
        return self.spend().copilot_total_usd

    def project_total(self) -> float:
        return self.spend().project_usd

    def check(self, session_spend: float, est: float) -> None:
        if session_spend + est > self.cfg.session_budget_usd:
            raise ProviderUnavailable("session_budget")
        sp = self.spend()
        if sp.copilot_total_usd + est > self.cfg.total_ceiling_usd:
            raise ProviderUnavailable("total_ceiling")
        if sp.total_usd + est > PROJECT_HARD_STOP_USD - PROJECT_RESERVE_USD:
            raise ProviderUnavailable("project_hard_stop")

    def record(self, *, session: str, task: str, model: str, input_tokens: int, output_tokens: int, cache_read: int, cache_write: int,
               cost: float, latency: float, outcome: str, mode: str = "live") -> None:
        p = self.cfg.ledger_path
        with _LOCK:
            p.parent.mkdir(parents=True, exist_ok=True)
            new = not p.is_file()
            with p.open("a", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=LEDGER_FIELDS)
                if new:
                    w.writeheader()
                w.writerow({"ts_utc": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "session": session, "task": task,
                            "model": model, "input_tokens": input_tokens, "output_tokens": output_tokens, "cache_read": cache_read,
                            "cache_write": cache_write, "cost_usd": f"{cost:.6f}", "latency_s": f"{latency:.2f}", "outcome": outcome, "mode": mode})
