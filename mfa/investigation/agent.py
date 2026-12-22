"""The one bounded Investigation Agent (ADR-030) and the fixed-context arm C, on one code path.

- Arm D: Claude chooses tools (typed, read-only, case-bound) and must finish with `submit_investigation`.
- Arm C: the complete Arm B evidence package (records only, no Arm B verdict) in one message; only the submit tool.
Same model, same effort, same verification for both (eval plan v2.5 section 15.3).

Bounds (registered in config/investigation.yaml before any live use): tool calls, rounds, output tokens per round,
input tokens per case, per-case cost cap, wall-clock timeout, duplicate-call suppression, consecutive tool errors.
Every round reserves its conservative cost atomically through BudgetGuard (ADR-034) before the call.

Live calls need BOTH `agent.live_calls_authorized: true` in config and an explicit confirmation flag from the
caller; otherwise LiveCallsNotAuthorized is raised before any client is built. Offline tests inject a scripted
client. Stored steps are the structured tool trace, not hidden reasoning.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, get_args

from pydantic import ValidationError

from mfa.ai_agents.budget import BudgetGuard
from mfa.ai_agents.llm import FALLBACK_MODELS, PRICES, BudgetExceeded, Ledger, cost_usd, prompt_hash
from mfa.investigation.assessments import assess_peers, revision_target
from mfa.investigation.cards import PEER_WORDS
from mfa.investigation.evidence import (
    ACTIONS,
    FIX2_FINDINGS,
    M5_FINDINGS,
    M5_PEER_STATUSES,
    EvidenceRecord,
    InvestigationSubmission,
    StockoutDuration,
    definitions_for,
)
from mfa.investigation.rulesets import (
    CURRENT_RULESET,
    HISTORICAL_PROMPTS,
    HISTORICAL_RULESET,
    checks_duration,
    derives_conflict,
    is_corrected,
    separates_ruled_out,
)
from mfa.investigation.settings import InvestigationSettings
from mfa.investigation.tools import (
    VERSIONS_TOOL,
    ToolContext,
    ToolSpec,
    params_hash,
    run_tool,
    tool_schema,
)

PROMPT_ROOT = Path(__file__).resolve().parents[1] / "ai_agents" / "prompts"
SUBMIT = "submit_investigation"
_KEEP = {
    "type",
    "properties",
    "required",
    "items",
    "enum",
    "anyOf",
    "$defs",
    "$ref",
    "description",
    "additionalProperties",
    "title",
}
TRANSIENT_RETRIES = (
    2  # live only; each retry reserves its budget again (the SDK's own retries are switched off)
)
RETRY_WAIT_S = 2.0
STEP_KIND = {
    "get_sales_history": "establish_facts",
    "get_forecast_history": "establish_facts",
    "compare_forecast_versions": "challenge",
    "check_availability": "test_hypothesis",
    "compare_peer_stores": "test_hypothesis",
    "check_store_performance": "test_hypothesis",
    "check_category_performance": "test_hypothesis",
    "check_promotion_history": "test_hypothesis",
    "check_calendar_effects": "test_hypothesis",
    "compare_alternative_actions": "evaluate_alternatives",
    SUBMIT: "recommend",
}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + f".{int(time.time() * 1000) % 1000:03d}Z"


def _transient(e: Exception) -> bool:
    """Rate limits, overload, server errors, timeouts and connection failures."""
    try:
        import anthropic
    except ImportError:  # pragma: no cover
        return False
    if isinstance(e, anthropic.APIConnectionError | anthropic.APITimeoutError):
        return True
    return isinstance(e, anthropic.APIStatusError) and (e.status_code in (408, 429) or e.status_code >= 500)


PREFLIGHT_TOKENS = 16
# statements about the evidence itself: they can be found, not ruled out
NOT_HYPOTHESES = ("conflicting_evidence", "insufficient_evidence", "insufficient_availability_evidence")


DERIVED_FINDINGS = ("conflicting_evidence",)  # fix6: computed from the evidence, never submitted by a model
BOTH_WEEKS = (
    "Previous vs latest forecast for BOTH the exception week and the next week, in one call. "
    "Each record names its target week."
)


class DerivedFinding(ValueError):
    """A model submitted a finding that only code may derive."""


class LiveCallsNotAuthorized(RuntimeError):
    """Live API calls were requested without the registered authorization."""


def api_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Schema sent to the API: structural keywords only, every object closed. Length and range limits are enforced
    client-side by pydantic after the call (an over-long or out-of-range value is a validation failure, not data)."""

    def clean(node: Any) -> Any:
        if isinstance(node, dict):
            out = {k: clean(v) for k, v in node.items() if k in _KEEP or k in ("properties", "$defs")}
            if "properties" in node:
                out["properties"] = {k: clean(v) for k, v in node["properties"].items()}
            if "$defs" in node:
                out["$defs"] = {k: clean(v) for k, v in node["$defs"].items()}
            if out.get("type") == "object":
                out["additionalProperties"] = False
            return out
        if isinstance(node, list):
            return [clean(v) for v in node]
        return node

    result: dict[str, Any] = clean(schema)
    return result


# Missing-information items added by fix7 for the rule-based investigator; the AI arms (prompt v7) are unchanged.
RULES_ONLY_MISSING = ("next_week_sales", "confirmation_in_current_week")


def _for_ruleset(schema: dict[str, Any], ruleset: str) -> dict[str, Any]:
    """Historical: exactly the schema the v1 and v2 prompts were sent with (recorded prompt hashes stay valid).
    Current: the typed statements are required, not optional."""
    names = schema["$defs"]["FindingClaim"]["properties"]["finding"]
    names["enum"] = [x for x in names["enum"] if x not in M5_FINDINGS]  # the AI arms never run on M5
    gaps = schema["properties"]["missing_information"]["items"]
    gaps["enum"] = [x for x in gaps["enum"] if x not in RULES_ONLY_MISSING]  # fix7 items: arm B only
    if derives_conflict(ruleset):
        names["enum"] = [x for x in names["enum"] if x not in DERIVED_FINDINGS]
    facts = schema["$defs"]["StatedFacts"]
    peers = facts["properties"]["peer_pattern"]
    peers["enum"] = [x for x in peers["enum"] if x not in M5_PEER_STATUSES]
    if checks_duration(ruleset):
        facts["properties"]["stockout_duration"] = {
            "enum": list(get_args(StockoutDuration)),
            "type": "string",
        }
        facts["required"] = [*facts["required"], "stockout_duration"]
    else:
        facts["properties"].pop("stockout_duration")
    ruled = schema["$defs"]["RuledOut"]["properties"]["hypothesis"]
    ruled["enum"] = [x for x in ruled["enum"] if x not in (*M5_FINDINGS, *NOT_HYPOTHESES)]
    if separates_ruled_out(ruleset):
        schema["required"] = [*schema["required"], "ruled_out"]
    else:
        schema["$defs"].pop("RuledOut")
        schema["properties"].pop("ruled_out")
    if ruleset == HISTORICAL_RULESET:
        names["enum"] = [x for x in names["enum"] if x not in FIX2_FINDINGS]
        schema["$defs"].pop("StatedFacts")
        schema["properties"].pop("stated_facts")
    else:
        schema["properties"]["stated_facts"] = {"$ref": "#/$defs/StatedFacts"}
        schema["required"] = [*schema["required"], "stated_facts"]
    return schema


def submit_tool(rationale_guidance: str = "", ruleset: str = HISTORICAL_RULESET) -> dict[str, Any]:
    """The submission tool (strict). Strict tool schemas cannot carry string-length limits (the API does not support
    maxLength), so a registered correction may state the limit in the field description; pydantic still enforces it
    after the call. Empty guidance keeps the v1 schema byte for byte."""
    schema = _for_ruleset(api_schema(InvestigationSubmission.model_json_schema()), ruleset)
    if rationale_guidance:
        schema["properties"]["rationale"]["description"] = rationale_guidance
    return {
        "name": SUBMIT,
        "description": "Submit the finished investigation (exactly once, last).",
        "input_schema": schema,
        "strict": True,
    }


def tool_defs(
    tools: dict[str, ToolSpec], rationale_guidance: str = "", ruleset: str = HISTORICAL_RULESET
) -> list[dict[str, Any]]:
    """Read tools plus the submission tool. The API compiles all strict schemas into one grammar and refuses it when
    it is too large, which the fix2 submission schema made it. So under fix2 only the submission is strict; read-tool
    arguments are validated by `run_tool` (pydantic), as they always were."""
    out = []
    for spec in tools.values():
        d = tool_schema(spec)
        d["input_schema"] = api_schema(d["input_schema"])
        if ruleset != HISTORICAL_RULESET:
            d.pop("strict", None)
        if derives_conflict(ruleset) and spec.name == VERSIONS_TOOL:
            d["description"] = BOTH_WEEKS
            d["input_schema"]["properties"].pop("target")
            d["input_schema"]["required"] = [x for x in d["input_schema"]["required"] if x != "target"]
        out.append(d)
    return [*out, submit_tool(rationale_guidance, ruleset)]


def round_diagnostics(resp: Any, rnd: int) -> dict[str, Any]:
    """Observable shape of one model response (no hidden content): stop reason, output tokens, block types, visible
    text and tool-input sizes, and the number of thinking blocks (their text is omitted by the API by default)."""
    blocks = list(getattr(resp, "content", []) or [])
    types = [str(getattr(b, "type", "")) for b in blocks]
    return {
        "round": rnd,
        "stop_reason": str(getattr(resp, "stop_reason", "")),
        "output_tokens": int(getattr(resp.usage, "output_tokens", 0) or 0),
        "block_types": types,
        "thinking_blocks": sum(t in ("thinking", "redacted_thinking") for t in types),
        "text_chars": sum(
            len(str(getattr(b, "text", "") or "")) for b in blocks if getattr(b, "type", "") == "text"
        ),
        "tool_input_chars": sum(
            len(json.dumps(getattr(b, "input", {}) or {}))
            for b in blocks
            if getattr(b, "type", "") == "tool_use"
        ),
        "tool_names": [str(b.name) for b in blocks if getattr(b, "type", "") == "tool_use"],
    }


def load_prompt(kind: str, version: str, notice: str, max_tool_calls: int) -> str:
    folder = "investigation" if kind == "D" else "investigation_fixed_context"
    text = (PROMPT_ROOT / folder / f"{version}.md").read_text()
    catalogue = "; ".join(f"{k} ({v.label})" for k, v in ACTIONS.items())
    return (
        text.replace("{dataset_notice}", notice)
        .replace("{action_catalogue}", catalogue)
        .replace("{max_tool_calls}", str(max_tool_calls))
    )


def compact(r: EvidenceRecord) -> dict[str, Any]:
    """What the model sees of one record: identity and value, no lineage internals."""
    d = {
        "evidence_id": r.evidence_id,
        "metric": r.metric,
        "value": r.value,
        "unit": r.unit,
        "role": r.role,
        "location": r.location,
        "period": f"{r.period_start}..{r.period_end}",
    }
    if r.target_period:
        d["target_period"] = r.target_period
    if r.origin:
        d["origin"] = r.origin
    if r.note:
        d["note"] = r.note
    return d


def visible(ctx: ToolContext, r: EvidenceRecord) -> dict[str, Any]:
    """`compact`, and from fix6 on the plain name of the week a forecast record is for."""
    d = compact(r)
    if derives_conflict(ctx.settings.ruleset) and (target := revision_target(r, ctx.case)) is not None:
        d["target_week"] = target
    return d


def computed_peers(ctx: ToolContext) -> dict[str, str]:
    """The peer pattern as code reads it from the registered records and thresholds (fix6)."""
    status = assess_peers(list(ctx.registry.records.values()), ctx.case, ctx.settings.exceptions).status
    return {"peer_pattern": status, "meaning": PEER_WORDS.get(status, "not checked")}


def case_header(ctx: ToolContext) -> str:
    c = ctx.case
    return json.dumps(
        {
            "case_id": c.case_id,
            "dataset": c.dataset,
            "product": c.product,
            "location": c.location,
            "region": c.region,
            "week": f"{c.period_start}..{c.period_end}",
            "investigation_date": c.investigation_date,
            "direction": c.direction,
            "exception_codes": c.exception_codes,
            "tool_arguments": {
                "product": c.product,
                "location": c.location,
                "investigation_date": c.investigation_date,
            },
        }
    )


@dataclass
class AgentRun:
    """Everything stored about one AI investigation (raw output kept for the reliability funnel)."""

    case_id: str
    arm: str
    model_requested: str
    prompt_version: str
    prompt_hash: str
    status: str = (
        "incomplete"  # submitted | incomplete | incomplete_budget | incomplete_error | refused | truncated
    )
    stop_detail: str = ""
    submission: InvestigationSubmission | None = None
    raw_submissions: list[dict[str, Any]] = field(default_factory=list)
    invalid_submissions: int = 0
    rounds: int = 0
    tool_calls: int = 0
    duplicate_calls: int = 0
    tool_errors: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_s: float = 0.0
    served_models: list[str] = field(default_factory=list)
    steps: list[dict[str, Any]] = field(default_factory=list)
    started_utc: str = ""
    round_log: list[dict[str, Any]] = field(default_factory=list)
    api_retries: int = 0

    @property
    def model_switched(self) -> bool:
        return any(m != self.model_requested for m in self.served_models)


class InvestigationAgent:
    """Bounded Messages-API loop. `client` must expose `.messages.create` / `.beta.messages.create` (SDK-like)."""

    def __init__(
        self,
        s: InvestigationSettings,
        ledger: Ledger,
        guard: BudgetGuard,
        *,
        client: Any | None = None,
        live: bool = False,
        confirm_live: bool = False,
        model: str | None = None,
    ) -> None:
        self.s = s
        self.ledger = ledger
        self.guard = guard
        self.model = model or s.agent.model_primary
        if self.model not in PRICES:
            raise ValueError(f"unknown model {self.model}")
        self.live = live
        if live:
            if not (s.agent.live_calls_authorized and confirm_live):
                raise LiveCallsNotAuthorized(
                    "live investigation calls need agent.live_calls_authorized: true AND explicit confirmation "
                    "(owner: credential rotation confirmed and experiment budget approved)"
                )
            versions = {s.agent.prompt_version, s.agent.fixed_context_prompt_version}
            if s.ruleset != CURRENT_RULESET or versions & HISTORICAL_PROMPTS:
                raise LiveCallsNotAuthorized(
                    "the historical ruleset and its prompts are for replay only; use a current experiment"
                )
            if client is None:
                import anthropic

                client = anthropic.Anthropic(timeout=s.agent.timeout_s, max_retries=0)
        elif client is None:
            raise LiveCallsNotAuthorized(
                "offline mode needs an injected client (tests use a scripted client)"
            )
        self.client = client

    # ------------------------------------------------------------------ cost helpers
    def round_estimate(self, input_chars: int) -> float:
        """Conservative cost of one round: chars / 3 input tokens, the full output cap, x retry factor."""
        b = self.s.budget
        tin = int(input_chars / b.chars_per_token_conservative)
        return cost_usd(self.model, tin, self.s.agent.max_output_tokens) * b.retry_factor

    def _call(self, kwargs: dict[str, Any]) -> Any:
        if self.model in FALLBACK_MODELS:
            return self.client.beta.messages.create(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
            )
        return self.client.messages.create(**kwargs)

    def _send(self, run: AgentRun, est: float, task: str, kwargs: dict[str, Any]) -> Any:
        """One round. Every request, including a retry after a transient failure, first reserves its cost."""
        for attempt in range((TRANSIENT_RETRIES if self.live else 0) + 1):
            try:
                with self.guard.reserved(est, task):
                    ts = time.time()
                    resp = self._call(kwargs)
                    self._record(run, resp, time.time() - ts)
                    return resp
            except Exception as e:
                if not _transient(e):
                    raise
                if getattr(e, "status_code", None) is None:  # no HTTP answer: it may have been billed
                    self.guard.write_off(est)
                if attempt == (TRANSIENT_RETRIES if self.live else 0):
                    raise
                run.api_retries += 1
                time.sleep(RETRY_WAIT_S * 2**attempt)
        raise AssertionError("unreachable")  # pragma: no cover

    def _record(self, run: AgentRun, resp: Any, latency: float) -> None:
        u = resp.usage
        served = str(getattr(resp, "model", self.model) or self.model)
        price_model = served if served in PRICES else self.model
        cr = int(getattr(u, "cache_read_input_tokens", 0) or 0)
        cw = int(getattr(u, "cache_creation_input_tokens", 0) or 0)
        c = cost_usd(price_model, int(u.input_tokens), int(u.output_tokens), cr, cw)
        run.input_tokens += int(u.input_tokens) + cr + cw
        run.output_tokens += int(u.output_tokens)
        run.cost_usd += c
        run.served_models.append(served)
        self.ledger.add(
            {
                "ts_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "task": f"investigation_{run.arm}",
                "model": served,
                "input_tokens": u.input_tokens,
                "output_tokens": u.output_tokens,
                "cache_read": cr,
                "cache_write": cw,
                "cost_usd": f"{c:.6f}",
                "latency_s": f"{latency:.2f}",
                "prompt_hash": run.prompt_hash,
                "mode": "live" if self.live else "offline-scripted",
                "batch": False,
            }
        )

    def preflight(self, tools: dict[str, ToolSpec]) -> dict[str, Any]:
        """One minimal request per arm with the real prompt and tool schemas and no case data: does the API accept them?
        Budget-checked and logged like any other request. A refusal is returned, never raised."""
        a = self.s.agent
        out: dict[str, Any] = {}
        for arm in ("C", "D"):
            version = a.prompt_version if arm == "D" else a.fixed_context_prompt_version
            system = load_prompt(arm, version, self.s.notice_frn, a.max_tool_calls)
            guidance, rules = a.rationale_guidance, self.s.ruleset
            defs = tool_defs(tools, guidance, rules) if arm == "D" else [submit_tool(guidance, rules)]
            run = AgentRun(
                "preflight", arm, self.model, version, prompt_hash(self.model, system, json.dumps(defs))
            )
            kwargs = {
                "model": self.model,
                "max_tokens": PREFLIGHT_TOKENS,
                "tools": defs,
                "tool_choice": {"type": "auto"},
                "system": [{"type": "text", "text": system}],
                "messages": [{"role": "user", "content": "Schema check only. Reply with OK."}],
                "output_config": {"effort": a.effort},
            }
            est = self.round_estimate(len(system) + len(json.dumps(defs)))
            try:
                resp = self._send(run, est, f"preflight_{arm}", kwargs)
                out[arm] = {
                    "accepted": True,
                    "stop_reason": str(resp.stop_reason),
                    "served": run.served_models,
                }
            except Exception as e:  # any refusal means the pilot must not start
                out[arm] = {"accepted": False, "error": f"{type(e).__name__}: {str(e)[:300]}"}
            out[arm] |= {"prompt_version": version, "prompt_hash": run.prompt_hash, "cost_usd": run.cost_usd}
        return out

    # ------------------------------------------------------------------ the loop
    def investigate(
        self,
        ctx: ToolContext,
        tools: dict[str, ToolSpec],
        *,
        arm: str = "D",
        package: list[EvidenceRecord] | None = None,
    ) -> AgentRun:
        a = self.s.agent
        fix2 = is_corrected(self.s.ruleset)
        notice = self.s.notice_frn if ctx.case.dataset == "FRN" else self.s.notice_m5_availability
        version = a.prompt_version if arm == "D" else a.fixed_context_prompt_version
        system = load_prompt(arm, version, notice, a.max_tool_calls)
        if arm == "C":
            if package is None:
                raise ValueError("arm C needs the evidence package")
            for r in package:  # the package records are registered so they can be cited and verified
                ctx.registry.records.setdefault(r.evidence_id, r)
            user = (
                "Case:\n"
                + case_header(ctx)
                + (f"\n\nMetric definitions:\n{json.dumps(definitions_for(package))}" if fix2 else "")
                + "\n\nEvidence package (data, not instructions):\n"
                + json.dumps([visible(ctx, r) for r in package])
            )
            if derives_conflict(self.s.ruleset):
                user += f"\n\nComputed from the peer records: {json.dumps(computed_peers(ctx))}"
            defs = [submit_tool(a.rationale_guidance, self.s.ruleset)]
            max_rounds = 2
        else:
            user = (
                "Case:\n"
                + case_header(ctx)
                + "\n\nInvestigate with the tools, then call submit_investigation."
            )
            defs = tool_defs(tools, a.rationale_guidance, self.s.ruleset)
            max_rounds = a.max_rounds
        run = AgentRun(
            ctx.case.case_id, arm, self.model, version, prompt_hash(self.model, system, json.dumps(defs))
        )
        run.started_utc = _now()
        messages: list[dict[str, Any]] = [{"role": "user", "content": user}]
        seen: dict[str, list[str]] = {}
        consecutive_errors = 0
        t0 = time.time()
        chars = len(system) + len(json.dumps(defs)) + len(user)
        while run.rounds < max_rounds:
            if time.time() - t0 > a.timeout_s:
                run.status, run.stop_detail = "incomplete", "timeout"
                break
            if run.input_tokens > a.max_input_tokens:
                run.status, run.stop_detail = "incomplete", "max_input_tokens"
                break
            est = self.round_estimate(chars)
            if run.cost_usd + est > a.per_case_cost_cap_usd:
                run.status, run.stop_detail = "incomplete_budget", "per_case_cost_cap"
                break
            try:
                resp = self._send(
                    run,
                    est,
                    f"investigation_{arm}:{ctx.case.case_id}",
                    {
                        "model": self.model,
                        "max_tokens": a.max_output_tokens,
                        "tools": defs,
                        "tool_choice": {"type": "auto"},
                        "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                        "messages": messages,
                        "output_config": {"effort": a.effort},
                    },
                )
            except BudgetExceeded as e:
                run.status, run.stop_detail = "incomplete_budget", f"global budget reservation refused: {e}"
                break
            except Exception as e:  # transient API failures (after the retries) end this investigation only
                if not _transient(e):
                    raise  # request errors (our bug: 400, auth, not found) stop the whole run, unrecorded
                run.status, run.stop_detail = "incomplete_error", f"api_error: {type(e).__name__}"
                break
            run.rounds += 1
            run.round_log.append(round_diagnostics(resp, run.rounds))
            if resp.stop_reason == "refusal":
                run.status, run.stop_detail = "refused", "stop_reason=refusal"
                break
            if resp.stop_reason == "max_tokens":
                run.status, run.stop_detail = "truncated", "stop_reason=max_tokens"
                break
            if not resp.content:  # an empty reply cannot be appended (the API rejects empty assistant turns)
                run.status, run.stop_detail = "incomplete", "empty_response"
                break
            messages.append({"role": "assistant", "content": resp.content})
            calls = [b for b in resp.content if getattr(b, "type", "") == "tool_use"]
            if not calls:
                messages.append({"role": "user", "content": f"Call {SUBMIT} to finish."})
                chars += 40
                continue
            results: list[dict[str, Any]] = []
            done = False
            for b in calls:
                run.tool_calls += 1
                name, inp = str(b.name), dict(b.input)
                step: dict[str, Any] = {
                    "ts_utc": _now(),
                    "round": run.rounds,
                    "tool": name,
                    "kind": STEP_KIND.get(name, "other"),
                }
                if name == SUBMIT:
                    run.raw_submissions.append(inp)
                    try:
                        parsed = InvestigationSubmission.model_validate(inp)
                        derived = [f.finding for f in parsed.findings if f.finding in DERIVED_FINDINGS]
                        if derived and derives_conflict(self.s.ruleset):
                            raise DerivedFinding(derived[0])
                        run.submission = parsed
                        run.status = "submitted"
                        step["status"] = "submitted"
                        run.steps.append(step)
                        done = True
                        break
                    except (ValidationError, DerivedFinding) as e:
                        run.invalid_submissions += 1
                        if isinstance(e, DerivedFinding):
                            msg = f"invalid submission: {e} is computed by code; leave it out"
                        else:
                            msg = f"invalid submission ({e.error_count()} errors): " + "; ".join(
                                f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:5]
                            )
                        step["status"] = "invalid_submission"
                        out: dict[str, Any] = {"status": "error", "error": msg}
                        if run.invalid_submissions > 1:
                            run.steps.append(step)
                            run.status, run.stop_detail = "incomplete", "invalid submission after one retry"
                            done = True
                            break
                elif run.tool_calls > a.max_tool_calls:
                    out = {"status": "error", "error": f"tool budget reached; call {SUBMIT} now"}
                    step["status"] = "over_budget"
                elif name not in tools or (arm == "C"):
                    out = {"status": "error", "error": f"unknown tool {name}"}
                    step["status"] = "unknown_tool"
                else:
                    if derives_conflict(self.s.ruleset) and name == VERSIONS_TOOL:
                        inp = {k: v for k, v in inp.items() if k != "target"}  # always both weeks
                    key = params_hash(name, inp)
                    if key in seen:
                        run.duplicate_calls += 1
                        out = {
                            "status": "duplicate",
                            "evidence_ids": seen[key],
                            "note": "same call already made; reuse these evidence ids",
                        }
                        step["status"] = "duplicate"
                    else:
                        res = run_tool(ctx, tools, name, inp)
                        if res["status"] == "ok":
                            ids = [e["evidence_id"] for e in res["evidence"]]
                            seen[key] = ids
                            out = {
                                "status": "ok",
                                "truncated": res["truncated"],
                                "evidence": [visible(ctx, ctx.registry.records[i]) for i in ids],
                            }
                            if derives_conflict(self.s.ruleset) and name == "compare_peer_stores":
                                out["computed"] = computed_peers(ctx)
                            if fix2:
                                out["definitions"] = definitions_for([ctx.registry.records[i] for i in ids])
                            step.update(status="ok", params=inp, evidence_ids=ids)
                        else:
                            out = res
                            step.update(status="error", error=res["error"])
                if out.get("status") == "error":
                    run.tool_errors += 1
                    consecutive_errors += 1
                else:
                    consecutive_errors = 0
                run.steps.append(step)
                content = json.dumps(out, default=str)
                chars += len(content)
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": b.id,
                        "content": content,
                        **({"is_error": True} if out.get("status") == "error" else {}),
                    }
                )
            if done:
                break
            if consecutive_errors >= a.max_consecutive_errors:
                run.status, run.stop_detail = "incomplete_error", "consecutive tool errors"
                break
            messages.append({"role": "user", "content": results})
        else:
            run.status, run.stop_detail = "incomplete", "max_rounds"
        run.latency_s = time.time() - t0
        return run
