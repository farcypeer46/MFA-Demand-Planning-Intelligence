"""Root-Cause Agent: one flagged exception -> cause label + cited evidence, using read-only SQL only.

The action and any proposed forecast change come from the rule table in mfa/planning_outputs/actions.py, never from the
model. Every cited number is re-verified by re-running its query (guardrail 4).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from mfa.ai_agents.llm import CallMeta, LlmClient, LlmError
from mfa.ai_agents.schemas import ExceptionFinding
from mfa.governance_controls.citations import (
    CitationCheck,
    CitationIdentity,
    cited_result_numbers,
    verify_citation,
    verify_claim_text,
)
from mfa.governance_controls.sql_guard import ReadOnlySql, SqlRejected

PROMPT_DIR = Path(__file__).parent / "prompts" / "rootcause"

RUN_SQL_TOOL: dict[str, Any] = {
    "name": "run_sql",
    "description": "Run one read-only SELECT on the governed views. Returns query_id, columns and up to 1000 rows.",
    "input_schema": {
        "type": "object",
        "properties": {"sql": {"type": "string"}},
        "required": ["sql"],
        "additionalProperties": False,
    },
    "strict": True,
}


def submit_tool() -> dict[str, Any]:
    """Final-answer tool whose input schema is the ExceptionFinding model."""
    return {
        "name": "submit_finding",
        "description": "Submit the final finding (cause + cited evidence).",
        "input_schema": ExceptionFinding.model_json_schema(),
        "strict": True,
    }


def schema_text(allowed: dict[str, set[str]]) -> str:
    """Compact view/column listing for the prompt (the allowlist)."""
    return "; ".join(f"{v}({', '.join(sorted(c))})" for v, c in sorted(allowed.items()))


@dataclass
class VerifiedFinding:
    """Finding after the citation gate. blocked=True if any cited number is unsupported."""

    finding: ExceptionFinding | None
    checks: list[CitationCheck]
    blocked: bool
    status: str
    uncited_numbers: list[str] = field(default_factory=list)  # numbers in claim text that nothing supports
    queries: dict[str, str] = field(default_factory=dict)  # P3-18: query_id -> SQL text, for re-verification
    trace_sha256: str = ""  # P3-18: hash of the tool trace (name, input, output)


LOOKBACK_WEEKS = 52


def citation_identity(exception: dict[str, Any]) -> CitationIdentity:
    """The item, region and week window a cited row must belong to (ADR-032 binding for legacy citations)."""
    w = exception.get("week_idx")
    wk = int(w) if isinstance(w, (int, float)) and not isinstance(w, bool) else None
    return CitationIdentity(
        item_id=str(exception["item_id"]) if exception.get("item_id") else None,
        state_id=str(exception["state_id"]) if exception.get("state_id") else None,
        week_lo=None if wk is None else wk - LOOKBACK_WEEKS,
        week_hi=None if wk is None else wk + 8,
    )


@dataclass
class RootCauseAgent:
    llm: LlmClient
    model: str
    effort: str
    prompt_version: str
    tolerance: float

    def investigate(
        self, exception: dict[str, Any], sql: ReadOnlySql
    ) -> tuple[VerifiedFinding, CallMeta | None]:
        """Run the tool loop, validate the schema, then verify every citation."""
        system = (
            (PROMPT_DIR / f"{self.prompt_version}.md")
            .read_text()
            .replace("{schema}", schema_text(sql.allowed))
        )
        user = "Investigate this exception. Exception row (from v_exceptions):\n" + "\n".join(
            f"{k}: {v}" for k, v in exception.items()
        )

        def run_sql(inp: dict[str, Any]) -> dict[str, Any]:
            try:
                r = sql.run(str(inp["sql"]))
            except SqlRejected as e:
                return {"rejected": str(e)}
            return {"query_id": r.query_id, "columns": r.columns, "rows": r.rows[:200]}

        try:
            final, meta, trace = self.llm.tool_loop(
                "rootcause",
                self.model,
                system,
                user,
                [RUN_SQL_TOOL, submit_tool()],
                {"run_sql": run_sql},
                "submit_finding",
                self.effort,
            )
        except LlmError as e:
            return VerifiedFinding(None, [], True, f"error: {e}"), None
        try:
            finding = ExceptionFinding.model_validate(final)
        except ValidationError as e:
            return VerifiedFinding(None, [], True, f"schema_invalid: {e.error_count()} errors"), meta
        ident = citation_identity(exception)
        checks = [
            verify_citation(sql, ev.value, ev.query_id, self.tolerance, ident) for ev in finding.evidence
        ]
        known = (
            [ev.value for ev in finding.evidence]
            + cited_result_numbers(sql, [ev.query_id for ev in finding.evidence])
            + [
                float(v)
                for v in exception.values()
                if isinstance(v, (int, float)) and not isinstance(v, bool)
            ]
        )
        cited_sql = [sql.log[ev.query_id].sql for ev in finding.evidence if ev.query_id in sql.log]
        uncited = [
            n
            for ev in finding.evidence
            for n in verify_claim_text(ev.claim, known, cited_sql, self.tolerance)
        ]
        cite_fail = any(not c.supported for c in checks) or (
            finding.cause != "noise_no_action" and not checks
        )
        if cite_fail:
            status = "blocked_by_citation_gate"
        elif uncited:
            status = "blocked_by_claim_check"
        else:
            status = "ok"
        import hashlib
        import json

        queries = {qid: q.sql for qid, q in sql.log.items()}
        th = hashlib.sha256(json.dumps(trace, default=str, sort_keys=True).encode()).hexdigest()
        return VerifiedFinding(finding, checks, status != "ok", status, uncited, queries, th), meta
