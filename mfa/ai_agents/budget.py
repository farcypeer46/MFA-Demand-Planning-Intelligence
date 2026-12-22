"""Atomic LLM budget reservation (ADR-034; fixes P3-27: the old check read the ledger without a lock, so two
concurrent runs could both pass the check and overspend).

Protocol, under an exclusive file lock:
1. `reserve(amount)`: spent (ledger) + open reservations + amount must stay <= hard stop - emergency margin;
   otherwise BudgetExceeded and nothing is reserved.
2. The call runs; its actual cost is written to the ledger by LlmClient.
3. `release(reservation_id)`: the reservation is removed (the ledger now holds the actual cost).
Reservations older than `stale_after_s` are dropped on the next locked access (a crashed run cannot block the budget
forever); their actual cost, if any, is already in the ledger.
"""

from __future__ import annotations

import fcntl
import json
import os
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from mfa.ai_agents.llm import BudgetExceeded, Ledger


@dataclass(frozen=True)
class Reservation:
    reservation_id: str
    amount_usd: float
    task: str


class BudgetGuard:
    """Cross-process budget guard: an fcntl lock file plus a JSON file of open reservations."""

    def __init__(
        self,
        ledger: Ledger,
        hard_stop_usd: float,
        margin_usd: float,
        reservations: Path,
        lock: Path,
        stale_after_s: float = 3600.0,
        ceiling_usd: float | None = None,
    ) -> None:
        if margin_usd < 0 or hard_stop_usd <= margin_usd:
            raise ValueError("hard stop must exceed the emergency margin")
        self.ledger = ledger
        # `ceiling_usd`: an absolute cumulative-spend ceiling for one authorized experiment (spend before it + its
        # authorized increment). The lowest applicable limit is enforced.
        self.limit = (
            hard_stop_usd - margin_usd
            if ceiling_usd is None
            else min(hard_stop_usd - margin_usd, ceiling_usd)
        )
        self.written_off = 0.0
        self.hard_stop = hard_stop_usd
        self.reservations = reservations
        self.lock = lock
        self.stale_after_s = stale_after_s
        reservations.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def _locked(self) -> Iterator[dict[str, dict[str, float | str]]]:
        self.lock.parent.mkdir(parents=True, exist_ok=True)
        with self.lock.open("a+") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                state: dict[str, dict[str, float | str]] = (
                    json.loads(self.reservations.read_text()) if self.reservations.exists() else {}
                )
                now = time.time()
                state = {k: v for k, v in state.items() if now - float(v["ts"]) <= self.stale_after_s}
                yield state
                tmp = self.reservations.with_suffix(".tmp")
                tmp.write_text(json.dumps(state, indent=1, sort_keys=True))
                os.replace(tmp, self.reservations)
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

    def status(self) -> dict[str, float]:
        with self._locked() as st:
            reserved = sum(float(v["amount"]) for v in st.values())
            spent = self.ledger.total()
        return {
            "spent_usd": spent,
            "reserved_usd": reserved,
            "limit_usd": self.limit,
            "hard_stop_usd": self.hard_stop,
            "available_usd": self.limit - spent - reserved,
        }

    def reserve(self, amount_usd: float, task: str) -> Reservation:
        if amount_usd <= 0:
            raise ValueError("reservation must be positive")
        with self._locked() as st:
            spent = self.ledger.total()
            reserved = sum(float(v["amount"]) for v in st.values())
            if spent + reserved + amount_usd > self.limit:
                raise BudgetExceeded(
                    f"spent ${spent:.4f} + reserved ${reserved:.4f} + ${amount_usd:.4f} > limit ${self.limit:.2f} "
                    f"(lowest of hard stop ${self.hard_stop:.2f} - margin and any experiment ceiling)"
                )
            rid = uuid.uuid4().hex[:12]
            st[rid] = {"amount": amount_usd, "task": task, "ts": time.time()}
        return Reservation(rid, amount_usd, task)

    def release(self, r: Reservation) -> None:
        with self._locked() as st:
            st.pop(r.reservation_id, None)

    def write_off(self, amount_usd: float) -> None:
        """A request that failed without a usage report (timeout, lost connection) may still be billed. Its full
        conservative estimate is taken off the limit, so the cap holds even if every such request is charged."""
        self.written_off += amount_usd
        self.limit -= amount_usd

    @contextmanager
    def reserved(self, amount_usd: float, task: str) -> Iterator[Reservation]:
        r = self.reserve(amount_usd, task)
        try:
            yield r
        finally:
            self.release(r)
