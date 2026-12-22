"""Append-only, hash-chained audit log (JSONL). `mfa audit-verify` detects any edit, deletion or reorder of records
inside the chain. It cannot, on its own, detect records cut from the end or a chain regenerated from scratch: that
needs the chain head stored somewhere else (known limitation; see the handbook § Runbook)."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

GENESIS = "0" * 64


def _digest(record: dict[str, Any]) -> str:
    body = {k: v for k, v in record.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def chain_record(prev_hash: str, event: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Build the next chained record. The payload is normalized through JSON first, so the hash recomputed from the
    stored text always equals the hash written here."""
    now = dt.datetime.now(dt.UTC).isoformat()
    body = json.loads(json.dumps(payload, default=str))
    record: dict[str, Any] = {
        "audit_id": hashlib.sha256(f"{prev_hash}|{event}|{now}".encode()).hexdigest()[:12],
        "ts_utc": now,
        "event": event,
        "payload": body,
        "prev_hash": prev_hash,
    }
    record["hash"] = _digest(record)
    return record


class AuditLog:
    """Each record stores prev_hash and its own hash over all fields."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def last_hash(self) -> str:
        if not self.path.exists():
            return GENESIS
        last = GENESIS
        with self.path.open() as fh:
            for line in fh:
                if line.strip():
                    last = json.loads(line)["hash"]
        return last

    def append(self, event: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Append one record: timestamp, event, payload (agent, model, prompt hash, proposal, tier, approver...)."""
        record = chain_record(self.last_hash(), event, payload)
        with self.path.open("a") as fh:
            fh.write(json.dumps(record, default=str) + "\n")
        return record

    def records(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        with self.path.open() as fh:
            return [json.loads(line) for line in fh if line.strip()]


def verify_records(records: Iterable[dict[str, Any]]) -> tuple[bool, str]:
    """Recompute a chain of records (JSONL file or planning database)."""
    prev = GENESIS
    for n, rec in enumerate(records, start=1):
        if rec.get("prev_hash") != prev:
            return False, f"record {n}: prev_hash mismatch (deleted or reordered record)"
        if _digest(rec) != rec.get("hash"):
            return False, f"record {n}: content hash mismatch (edited record)"
        prev = rec["hash"]
    return True, "chain intact"


def verify(path: Path) -> tuple[bool, str]:
    """Recompute the chain of a JSONL log. Returns (ok, message naming the first broken record)."""
    if not path.exists():
        return True, "empty log"
    with path.open() as fh:
        return verify_records(json.loads(line) for line in fh if line.strip())
