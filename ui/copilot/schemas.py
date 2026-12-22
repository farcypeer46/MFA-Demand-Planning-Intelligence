"""Typed contracts of the Copilot: the analytical request (QuerySpec), tool results, the model's draft and the response.

The model fills only two schemas: ``QuerySpec`` (what the planner asked for) and ``ExplanationDraft`` (wording over
findings it is given). It can never name a tool, SQL, code or a file: intents and scenario types are closed lists, and
every entity it returns is checked against the loaded data before any tool runs.
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Intent(str, Enum):
    planning_summary = "planning_summary"
    top_exceptions = "top_exceptions"
    exception_details = "exception_details"
    investigation_evidence = "investigation_evidence"
    forecast_vs_actual = "forecast_vs_actual"
    forecast_revision = "forecast_revision"
    scenario = "scenario"
    missing_information = "missing_information"
    forecast_accuracy = "forecast_accuracy"
    bias_analysis = "bias_analysis"
    compare_regions = "compare_regions"
    compare_periods = "compare_periods"
    error_contribution = "error_contribution"
    similar_exceptions = "similar_exceptions"
    approval_summary = "approval_summary"
    recommendation_evidence = "recommendation_evidence"
    evidence_conflicts = "evidence_conflicts"
    seasonal_comparison = "seasonal_comparison"
    explain_previous = "explain_previous"  # "explain that in simpler terms", "which evidence supports that"
    help = "help"
    unsupported = "unsupported"


class Dataset(str, Enum):
    M5 = "M5"
    FRN = "FRN"
    SYNTHETIC_APPROVALS = "SYNTHETIC_APPROVALS"


class ScenarioType(str, Enum):
    percent = "percent"  # scenario_value = signed percent (+10 / -15)
    add_units = "add_units"  # scenario_value = signed units
    set_value = "set_value"  # scenario_value = units
    compare = "compare"
    undo = "undo"
    reset = "reset"


class UnsupportedReason(str, Enum):
    inventory = "inventory"
    profit_or_margin = "profit_or_margin"
    lost_revenue = "lost_revenue"
    operational_action = "operational_action"  # place an order, change a system
    approval_action = "approval_action"  # approve / reject decisions
    out_of_scope = "out_of_scope"


class QuerySpec(BaseModel):
    """A validated analytical request. Unknown fields are refused, never ignored."""

    model_config = ConfigDict(extra="forbid")

    intent: Intent
    dataset: Dataset | None = None
    product_id: str | None = Field(None, max_length=40)
    region: str | None = Field(None, max_length=20)
    store_id: str | None = Field(None, max_length=20)
    investigation_id: str | None = Field(None, max_length=80)
    start_period: str | None = Field(None, max_length=10, description="ISO date YYYY-MM-DD")
    end_period: str | None = Field(None, max_length=10, description="ISO date YYYY-MM-DD")
    metric: str | None = Field(None, max_length=40)
    aggregation: Literal["none", "sum", "mean", "count", "max", "min"] | None = None
    filters: dict[str, str] = Field(default_factory=dict)
    comparison_target: str | None = Field(None, max_length=40, description="a region, 'previous_period', 'seasonal_naive' or 'baseline'")
    scenario_type: ScenarioType | None = None
    scenario_value: float | None = None
    requested_evidence: bool = False
    clarification_required: bool = False
    clarification_question: str | None = Field(None, max_length=240)
    unsupported_reason: UnsupportedReason | None = None
    limit: int | None = Field(None, ge=1, le=50)
    refers_to_previous: bool = False
    simpler: bool = False


class Finding(BaseModel):
    """One verified fact a tool produced. The model may cite it by ``fid``; its number is rendered by code."""

    fid: str
    label: str
    value: float | None = None
    display: str  # the value as shown to the planner, e.g. "340 units", "+28.4%"
    unit: str | None = None
    period: str | None = None
    scope: str = ""  # "M5 · HOBBIES_1_354 · TX"
    source: str = ""  # where it came from in plain words
    evidence_id: str | None = None  # backend evidence id, when the fact comes from an investigation
    kind: Literal["measurement", "calculation", "status", "recorded_ai", "rule", "missing"] = "measurement"


class ToolResult(BaseModel):
    tool: str
    ok: bool = True
    dataset: str | None = None
    scope_note: str = ""  # e.g. "Rankings apply to the 50 listed exceptions only"
    findings: list[Finding] = Field(default_factory=list)
    table: list[dict[str, str]] = Field(default_factory=list)
    table_title: str = ""
    missing: list[str] = Field(default_factory=list)
    summary: str = ""  # deterministic one-paragraph answer assembled from findings
    error: str | None = None
    product_id: str | None = None
    location_id: str | None = None
    period: str | None = None
    investigation_id: str | None = None
    recommendation: str | None = None
    evidence_sufficient: bool | None = None
    scenario: ScenarioCard | None = None


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(..., max_length=400)
    finding_ids: list[str] = Field(default_factory=list, max_length=8)


class ExplanationDraft(BaseModel):
    """What the model writes. Numbers must be placeholders like {F3}; code substitutes the verified value."""

    model_config = ConfigDict(extra="forbid")
    direct_answer: str = Field(..., max_length=600)
    key_observations: list[Observation] = Field(default_factory=list, max_length=6)
    interpretation: str = Field("", max_length=600)
    uncertainty: list[str] = Field(default_factory=list, max_length=4)
    missing_information: list[str] = Field(default_factory=list, max_length=6)
    suggested_follow_up: str = Field("", max_length=300)
    next_questions: list[str] = Field(default_factory=list, max_length=4)


class Check(BaseModel):
    name: str
    passed: bool
    detail: str = ""


class VerificationReport(BaseModel):
    passed: bool
    checks: list[Check] = Field(default_factory=list)

    def failures(self) -> list[Check]:
        return [c for c in self.checks if not c.passed]


AnswerSource = Literal[
    "live_ai_verified",  # live model wording, every check passed
    "live_ai_withheld",  # live model wording failed verification; verified findings shown instead
    "deterministic",  # assembled by code from tool results
    "offline_fallback",  # live AI off/unavailable; deterministic answer shown
    "recorded_ai",  # quoting a recorded (Phase 3) AI investigation
]
ResponseKind = Literal["answer", "clarify", "unsupported", "not_found", "scenario", "error", "reset", "help"]


class ScenarioCard(BaseModel):
    label: str
    product_id: str
    location_id: str
    period: str
    baseline: float
    adjustment: str
    updated: float
    abs_diff: float
    pct_diff: float | None
    assumptions: list[str]
    history: list[str] = Field(default_factory=list)


class CopilotResponse(BaseModel):
    question: str
    kind: ResponseKind
    source: AnswerSource
    direct_answer: str
    observations: list[str] = Field(default_factory=list)
    interpretation: str = ""
    uncertainty: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    suggested_follow_up: str = ""
    next_questions: list[str] = Field(default_factory=list)
    evidence: list[Finding] = Field(default_factory=list)
    table: list[dict[str, str]] = Field(default_factory=list)
    table_title: str = ""
    scope_note: str = ""
    scenario: ScenarioCard | None = None
    verification: VerificationReport | None = None
    tools: list[str] = Field(default_factory=list)
    notice: str = ""  # planner-facing note (fallback reason, withheld reason)
    context_label: str = ""
    model: str | None = None
    latency_s: float = 0.0
    cost_usd: float = 0.0
    spec: QuerySpec | None = None
    interpreted_by: Literal["live_ai", "rules"] = "rules"
    includes_recorded_ai: bool = False
    live_attempted: bool = False
    withheld_draft: str = ""  # diagnostic only: the rejected model text (evaluation records); never rendered to the planner


ToolResult.model_rebuild()


class QuerySpecLLM(BaseModel):
    """Flat schema the model fills (the API rejects deeply optional schemas). Converted to QuerySpec by ``to_spec``.
    Empty string / "none" / 0 mean 'not given'."""

    model_config = ConfigDict(extra="forbid")
    intent: Intent
    dataset: Literal["none", "M5", "FRN", "SYNTHETIC_APPROVALS"]
    product_id: str
    region: str
    store_id: str
    start_period: str
    end_period: str
    metric: str
    comparison_target: str
    scenario_type: Literal["none", "percent", "add_units", "set_value", "compare", "undo", "reset"]
    scenario_value: float
    limit: int
    unsupported_reason: Literal["none", "inventory", "profit_or_margin", "lost_revenue", "operational_action", "approval_action", "out_of_scope"]
    requested_evidence: bool
    refers_to_previous: bool
    simpler: bool
    clarification_required: bool
    clarification_question: str

    def to_spec(self) -> QuerySpec:
        def s(v: str, n: int) -> str | None:
            v = (v or "").strip()
            return v[:n] if v and v.lower() not in ("none", "null", "n/a") else None

        st = None if self.scenario_type == "none" else ScenarioType(self.scenario_type)
        return QuerySpec(
            intent=self.intent, dataset=None if self.dataset == "none" else Dataset(self.dataset),
            product_id=s(self.product_id, 40), region=s(self.region, 20), store_id=s(self.store_id, 20),
            start_period=s(self.start_period, 10), end_period=s(self.end_period, 10), metric=s(self.metric, 40),
            comparison_target=s(self.comparison_target, 40), scenario_type=st,
            scenario_value=self.scenario_value if st in (ScenarioType.percent, ScenarioType.add_units, ScenarioType.set_value) else None,
            limit=self.limit if 1 <= self.limit <= 50 else None,
            unsupported_reason=None if self.unsupported_reason == "none" else UnsupportedReason(self.unsupported_reason),
            requested_evidence=self.requested_evidence, refers_to_previous=self.refers_to_previous, simpler=self.simpler,
            clarification_required=self.clarification_required, clarification_question=s(self.clarification_question, 240),
        )
