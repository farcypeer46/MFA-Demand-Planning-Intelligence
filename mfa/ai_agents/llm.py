"""Single entry point for every Claude call: cost ledger, budget hard stop, stop_reason checks, record/replay.

Modes: 'live' (calls the API), 'replay' (returns recorded outputs from tests/fixtures/llm, free and deterministic
for CI), 'record' (live + saves outputs as fixtures). Prices are USD per million tokens (cached 2026-11-03).
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import time
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

from pydantic import BaseModel

from mfa.log import get_logger

if TYPE_CHECKING:
    from mfa.ai_agents.budget import BudgetGuard

log = get_logger(__name__)
T = TypeVar("T", bound=BaseModel)

PRICES: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}
CACHE_READ_MULT = 0.10  # assumption for cost estimates; actual billing is authoritative
CACHE_WRITE_MULT = 1.25
FALLBACK_MODELS = {"claude-sonnet-5-5", "claude-opus-5-5"}
LEDGER_FIELDS = [
    "ts_utc",
    "task",
    "model",
    "input_tokens",
    "output_tokens",
    "cache_read",
    "cache_write",
    "cost_usd",
    "latency_s",
    "prompt_hash",
    "mode",
    "batch",
]


class BudgetExceeded(RuntimeError):
    """The cumulative spend reached the hard stop; no further calls are made."""


class LlmError(RuntimeError):
    """Refusal, truncation or an unparseable response."""


def cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_read: int = 0,
    cache_write: int = 0,
    batch: bool = False,
) -> float:
    """Estimated cost of one call (Batches API = 50%)."""
    pin, pout = PRICES[model]
    c = (
        input_tokens * pin
        + output_tokens * pout
        + cache_read * pin * CACHE_READ_MULT
        + cache_write * pin * CACHE_WRITE_MULT
    ) / 1e6
    return c * (0.5 if batch else 1.0)


def prompt_hash(*parts: str) -> str:
    """Hash logged instead of the full prompt (data minimization)."""
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class CallMeta:
    """Metadata for one call, written to the audit log."""

    model: str
    prompt_hash: str
    cost_usd: float
    latency_s: float
    stop_reason: str
    mode: str
    served_model: str = ""  # P3-17: the model the API reports (differs from `model` if a fallback served it)


class Ledger:
    """Append-only CSV ledger of every LLM call (reports/MFA_LLM_Cost_Ledger.csv)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            with path.open("w", newline="") as fh:
                csv.writer(fh).writerow(LEDGER_FIELDS)

    def total(self) -> float:
        with self.path.open() as fh:
            return float(sum(float(r["cost_usd"]) for r in csv.DictReader(fh)))

    def add(self, row: dict[str, Any]) -> None:
        with self.path.open("a", newline="") as fh:
            csv.DictWriter(fh, fieldnames=LEDGER_FIELDS).writerow(row)


class LlmClient:
    """Wraps the Anthropic SDK. All agents call `parse` (structured output) or `parse_with_tools`."""

    def __init__(
        self,
        ledger: Ledger,
        hard_stop_usd: float,
        mode: str = "live",
        fixtures: Path | None = None,
        timeout_s: float = 60.0,
        client: Any | None = None,
        guard: BudgetGuard | None = None,
    ) -> None:
        self.ledger = ledger
        self.hard_stop = hard_stop_usd
        self.mode = mode
        self.fixtures = fixtures
        self.timeout_s = timeout_s
        self._client = client
        self.guard = guard  # P3-27: atomic reservation across processes when set

    @property
    def client(self) -> Any:
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic(timeout=self.timeout_s, max_retries=3)
        return self._client

    def _fixture_path(self, task: str, phash: str) -> Path:
        if self.fixtures is None:
            raise LlmError("replay/record mode needs a fixtures directory")
        return self.fixtures / task / f"{phash}.json"

    def check_budget(self, estimate: float = 0.0) -> None:
        """Refuse to run if spend + estimate (+ open reservations, when a guard is set) would pass the stop."""
        spent = self.ledger.total()
        if self.guard is not None:
            st = self.guard.status()
            if estimate > st["available_usd"]:
                raise BudgetExceeded(
                    f"LLM spend ${st['spent_usd']:.2f} + reserved ${st['reserved_usd']:.2f} + est ${estimate:.2f} "
                    f"> limit ${st['limit_usd']:.2f}"
                )
            return
        if spent + estimate >= self.hard_stop:
            raise BudgetExceeded(
                f"LLM spend ${spent:.2f} + est ${estimate:.2f} >= hard stop ${self.hard_stop:.2f}"
            )

    def _reserve(self, task: str, model: str, chars: int, max_tokens: int) -> AbstractContextManager[Any]:
        """Conservative per-call reservation (chars / 3 input tokens, full output cap, x1.25) when a guard is set."""
        if self.guard is None:
            return nullcontext()
        est = cost_usd(model, int(chars / 3), max_tokens) * 1.25
        return self.guard.reserved(est, task)

    def _record_usage(
        self, task: str, model: str, usage: Any, latency: float, phash: str, batch: bool = False
    ) -> float:
        cr = int(getattr(usage, "cache_read_input_tokens", 0) or 0)
        cw = int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
        cost = cost_usd(model, int(usage.input_tokens), int(usage.output_tokens), cr, cw, batch)
        self.ledger.add(
            {
                "ts_utc": dt.datetime.now(dt.UTC).isoformat(),
                "task": task,
                "model": model,
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "cache_read": cr,
                "cache_write": cw,
                "cost_usd": f"{cost:.6f}",
                "latency_s": f"{latency:.2f}",
                "prompt_hash": phash,
                "mode": self.mode,
                "batch": batch,
            }
        )
        return cost

    def parse(
        self,
        task: str,
        model: str,
        system: str,
        user: str,
        output_model: type[T],
        effort: str,
        max_tokens: int = 4000,
    ) -> tuple[T, CallMeta]:
        """One structured-output call. Stable system prompt first (cached), per-item content last."""
        phash = prompt_hash(model, system, user)
        if self.mode == "replay":
            data = json.loads(self._fixture_path(task, phash).read_text())
            return output_model.model_validate(data), CallMeta(model, phash, 0.0, 0.0, "replay", "replay")
        self.check_budget()
        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": user}],
            "output_format": output_model,
            "output_config": {"effort": effort},
        }
        t0 = time.time()
        with self._reserve(task, model, len(system) + len(user), max_tokens):
            if model in FALLBACK_MODELS:
                resp = self.client.beta.messages.parse(
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
                )
            else:
                resp = self.client.messages.parse(**kwargs)
            latency = time.time() - t0
            served = str(getattr(resp, "model", "") or model)
            cost = self._record_usage(task, served if served in PRICES else model, resp.usage, latency, phash)
        if resp.stop_reason in ("refusal", "max_tokens"):
            raise LlmError(f"stop_reason={resp.stop_reason}")
        parsed = resp.parsed_output
        if parsed is None:
            raise LlmError("no parsed output")
        if self.mode == "record":
            p = self._fixture_path(task, phash)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(parsed.model_dump_json(indent=2))
        return parsed, CallMeta(model, phash, cost, latency, str(resp.stop_reason), self.mode, served)

    def tool_loop(
        self,
        task: str,
        model: str,
        system: str,
        user: str,
        tools: list[dict[str, Any]],
        handlers: dict[str, Any],
        final_tool: str,
        effort: str,
        max_turns: int = 8,
        max_tokens: int = 4000,
    ) -> tuple[dict[str, Any], CallMeta, list[dict[str, Any]]]:
        """Manual agent loop (ADR-002): the model calls our tools (strict schemas, tool_choice auto) until it calls
        `final_tool`, whose input is returned. Tool calls are executed only by our handlers (guardrails inside).

        Returns (final_input, meta, tool_trace). Replay mode re-executes the recorded tool calls (so query ids are
        registered again) and returns the recorded final input.
        """
        phash = prompt_hash(model, system, user)
        if self.mode == "replay":
            data = json.loads(self._fixture_path(task, phash).read_text())
            replay_trace: list[dict[str, Any]] = []
            for call in data["trace"]:
                out = handlers[call["name"]](call["input"])
                replay_trace.append({"name": call["name"], "input": call["input"], "output": out})
            return data["final"], CallMeta(model, phash, 0.0, 0.0, "replay", "replay"), replay_trace
        messages: list[dict[str, Any]] = [{"role": "user", "content": user}]
        trace: list[dict[str, Any]] = []
        total_cost, t0 = 0.0, time.time()
        for _ in range(max_turns):
            self.check_budget()
            kwargs: dict[str, Any] = {
                "model": model,
                "max_tokens": max_tokens,
                "tools": tools,
                "tool_choice": {"type": "auto"},
                "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                "messages": messages,
                "output_config": {"effort": effort},
            }
            ts = time.time()
            chars = len(system) + len(json.dumps(messages, default=str)) + len(json.dumps(tools))
            with self._reserve(task, model, chars, max_tokens):
                if model in FALLBACK_MODELS:
                    resp = self.client.beta.messages.create(
                        betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
                    )
                else:
                    resp = self.client.messages.create(**kwargs)
                served = str(getattr(resp, "model", "") or model)
                total_cost += self._record_usage(
                    task, served if served in PRICES else model, resp.usage, time.time() - ts, phash
                )
            if resp.stop_reason in ("refusal", "max_tokens"):
                raise LlmError(f"stop_reason={resp.stop_reason}")
            messages.append({"role": "assistant", "content": resp.content})
            calls = [b for b in resp.content if getattr(b, "type", "") == "tool_use"]
            if not calls:
                messages.append({"role": "user", "content": f"Call the {final_tool} tool with your finding."})
                continue
            results = []
            for b in calls:
                if b.name == final_tool:
                    meta = CallMeta(
                        model, phash, total_cost, time.time() - t0, str(resp.stop_reason), self.mode, served
                    )
                    if self.mode == "record":
                        p = self._fixture_path(task, phash)
                        p.parent.mkdir(parents=True, exist_ok=True)
                        p.write_text(
                            json.dumps(
                                {
                                    "trace": [{"name": t["name"], "input": t["input"]} for t in trace],
                                    "final": dict(b.input),
                                },
                                indent=2,
                                default=str,
                            )
                        )
                    return dict(b.input), meta, trace
                handler = handlers.get(b.name)
                try:
                    out = handler(dict(b.input)) if handler else {"error": f"unknown tool {b.name}"}
                except Exception as e:
                    out = {"error": str(e)}
                trace.append({"name": b.name, "input": dict(b.input), "output": out})
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": b.id,
                        "content": json.dumps(out, default=str)[:20000],
                    }
                )
            messages.append({"role": "user", "content": results})
        raise LlmError(f"no {final_tool} call within {max_turns} turns")
