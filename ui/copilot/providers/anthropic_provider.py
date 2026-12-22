"""Live Claude provider (server-side only). Structured output via ``messages.parse``; key from the environment.

Follows CLAUDE.md section 8: exact model ids, explicit effort, no temperature/top_p/top_k, no forced tool choice, no
prefill, stop_reason checked before reading, server-side fallbacks for Sonnet/Opus, stable system prompt cached.
"""

from __future__ import annotations

import time
import uuid
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from copilot.config import CopilotConfig
from copilot.providers.base import BudgetGuard, LlmResult, ProviderUnavailable, cost_usd, estimate_max_cost

T = TypeVar("T", bound=BaseModel)
FALLBACK_MODELS = {"claude-sonnet-5-5", "claude-opus-5-5"}


class AnthropicProvider:
    name = "anthropic"
    live = True

    def __init__(self, cfg: CopilotConfig, guard: BudgetGuard | None = None, client: Any = None) -> None:
        self.cfg = cfg
        self.guard = guard or BudgetGuard(cfg)
        self._client = client
        self.session_tag = uuid.uuid4().hex[:8]

    def availability(self) -> str | None:
        """None when live calls are possible, else a ProviderUnavailable reason code."""
        if not self.cfg.live_enabled:
            return "disabled"
        if self._client is None:
            try:
                c = self.client
            except Exception:
                return "no_key"
            if not (getattr(c, "api_key", None) or getattr(c, "auth_token", None)):  # resolved by the SDK; never logged
                self._client = None
                return "no_key"
        if not self.cfg.model_known:
            return "unknown_model"
        return None

    @property
    def client(self) -> Any:
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic(timeout=self.cfg.timeout_s, max_retries=self.cfg.max_retries)
        return self._client

    def parse(self, *, system: str, user: str, schema: type[T], task: str, session_spend: float) -> LlmResult[T]:
        reason = self.availability()
        if reason:
            raise ProviderUnavailable(reason)
        if len(user) > self.cfg.max_input_chars:
            user = user[: self.cfg.max_input_chars]  # hard cap on context sent; tools already keep it small
        est = estimate_max_cost(self.cfg.model, len(system) + len(user), self.cfg.max_output_tokens)
        self.guard.check(session_spend, est)
        kwargs: dict[str, Any] = {
            "model": self.cfg.model,
            "max_tokens": self.cfg.max_output_tokens,
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": user}],
            "output_format": schema,
            "output_config": {"effort": self.cfg.effort},
        }
        t0 = time.time()
        outcome = "ok"
        resp: Any = None
        try:
            import anthropic

            try:
                if self.cfg.model in FALLBACK_MODELS:
                    resp = self.client.beta.messages.parse(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
                else:
                    resp = self.client.messages.parse(**kwargs)
            except anthropic.APITimeoutError as exc:
                outcome = "timeout"
                raise ProviderUnavailable("timeout") from exc
            except anthropic.RateLimitError as exc:
                outcome = "rate_limit"
                raise ProviderUnavailable("rate_limit") from exc
            except anthropic.AuthenticationError as exc:
                outcome = "auth"
                raise ProviderUnavailable("auth") from exc
            except anthropic.APIConnectionError as exc:
                outcome = "connection"
                raise ProviderUnavailable("connection") from exc
            except anthropic.APIStatusError as exc:
                code = getattr(exc, "status_code", 0)
                outcome = "overloaded" if code in (503, 529) else "rate_limit" if code == 429 else "error"
                raise ProviderUnavailable(outcome, f"status {code}") from exc
            except ValidationError as exc:
                outcome = "invalid_output"
                raise ProviderUnavailable("invalid_output") from exc
            if resp.stop_reason == "refusal":
                outcome = "refusal"
                raise ProviderUnavailable("refusal")
            if resp.stop_reason == "max_tokens":
                outcome = "truncated"
                raise ProviderUnavailable("truncated")
            parsed = getattr(resp, "parsed_output", None)
            if parsed is None or not isinstance(parsed, schema):
                outcome = "invalid_output"
                raise ProviderUnavailable("invalid_output")
        finally:
            latency = time.time() - t0
            u = getattr(resp, "usage", None)
            it = int(getattr(u, "input_tokens", 0) or 0)
            ot = int(getattr(u, "output_tokens", 0) or 0)
            cr = int(getattr(u, "cache_read_input_tokens", 0) or 0)
            cw = int(getattr(u, "cache_creation_input_tokens", 0) or 0)
            cost = cost_usd(self.cfg.model, it, ot, cr, cw) if u is not None else 0.0
            # Every attempt that reached the service is recorded, failed or not (metadata only).
            if resp is not None or outcome not in ("ok",):
                self.guard.record(session=self.session_tag, task=task, model=self.cfg.model, input_tokens=it, output_tokens=ot,
                                  cache_read=cr, cache_write=cw, cost=cost, latency=latency, outcome=outcome)
        return LlmResult(parsed=parsed, model=str(getattr(resp, "model", self.cfg.model)), input_tokens=it + cr + cw, output_tokens=ot,
                         cost_usd=cost, latency_s=latency)
