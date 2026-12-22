"""Typed domain model shared by every data provider, plus the backend export contract (version 1.0).

Both providers (the backend export provider and the committed-evidence provider) produce these objects, so the
views never know where a record came from except through the explicit ``source_type`` and provider labels.
Nothing here computes a business metric: values are carried exactly as the source recorded them.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

SCHEMA_MAJOR = 1
SCHEMA_VERSION = "1.0"

Dataset = Literal["M5", "FRN"]
DATASETS: tuple[Dataset, ...] = ("M5", "FRN")

DATASET_LABELS: dict[str, str] = {
    "M5": "M5 (Walmart retail sales, HOBBIES and HOUSEHOLD)",
    "FRN": "FreshRetailNet-50K (investigation benchmark)",
}
UNIT_LABELS: dict[str, str] = {"M5": "units", "FRN": "normalized units"}

FRN_NOTICE = (
    "Independent real retail investigation benchmark. Sales quantities are normalized. "
    "Financial values and actual lost demand are unavailable."
)

SourceType = Literal["deterministic", "recorded_ai", "recorded_fallback"]
SOURCE_TYPES: tuple[str, ...] = ("deterministic", "recorded_ai", "recorded_fallback")

VerificationStatus = Literal["accepted", "repaired", "rejected", "deterministic", "abstained", "incomplete"]
VERIFICATION_STATUSES: tuple[str, ...] = (
    "accepted",
    "repaired",
    "rejected",
    "deterministic",
    "abstained",
    "incomplete",
)

ARMS: tuple[str, ...] = ("A", "B", "C", "D", "R")
ARM_LABELS: dict[str, str] = {
    "A": "Simple rules",
    "B": "Rules with evidence (operational default)",
    "C": "Claude with a fixed evidence package (recorded)",
    "D": "Claude with tool access (recorded, experimental)",
    "R": "Routed investigation",
}
ARM_SHORT: dict[str, str] = {
    "A": "Simple rules",
    "B": "Rules with evidence",
    "C": "Claude · fixed evidence",
    "D": "Claude · tool access",
    "R": "Routed",
}

# Exception signal codes as registered in the Phase 3 detector (mfa/investigation/exceptions.py).
EXCEPTION_CODE_LABELS: dict[str, str] = {
    "E1": "Material decline",
    "E2": "Material increase",
    "E3": "Large forecast deviation",
    "E4": "Persistent forecast bias",
    "E5": "Availability deterioration",
    "E6": "Repeated availability disruption",
    "E7": "Localized movement",
    "E8": "Widespread movement",
    "E9": "Promotion-associated movement",
    "E10": "Emerging change",
    "E11": "Conflicting signals",
    "E12": "Insufficient history",
}

# ---- backend export contract v1.0 (files under runs/ui_export/current/) ----------------------------------------

MANIFEST_FIELDS = (
    "schema_version",
    "run_id",
    "source_commit",
    "generated_at",
    "data_as_of",
    "datasets",
    "live_ai",
    "files",
)
OVERVIEW_FIELDS = (
    "dataset",
    "evaluation_class",
    "model",
    "wape_pct",
    "bias_pct",
    "coverage_pct",
    "series_count",
    "forecast_horizon_weeks",
    "eligible_exceptions",
    "surfaced_exceptions",
    "pending_decisions",
    "published_status",
    "warnings",
)
EXCEPTIONS_COLUMNS = (
    "exception_id",
    "dataset",
    "product_id",
    "location_id",
    "period",
    "actual",
    "forecast",
    "deviation_pct",
    "priority",
    "severity",
    "status",
    "investigation_id",
    "exposure_usd",
)
FORECAST_HISTORY_COLUMNS = (
    "dataset",
    "product_id",
    "location_id",
    "period",
    "actual",
    "forecast",
    "p10",
    "p90",
    "forecast_origin",
    "model",
    "track",
)
DECISIONS_COLUMNS = (
    "decision_id",
    "exception_id",
    "dataset",
    "product_id",
    "location_id",
    "baseline",
    "proposed",
    "decision",
    "status",
    "reason",
    "owner",
    "approved_at",
)
INVESTIGATION_FIELDS = (
    "investigation_id",
    "exception_id",
    "dataset",
    "product_id",
    "location_id",
    "period",
    "arm",
    "model",
    "verification_status",
    "source_type",
    "facts",
    "supporting_evidence",
    "contradictory_evidence",
    "missing_information",
    "recommendation",
    "alternatives",
    "tool_trace",
)
EXPORT_FILES = (
    "manifest.json",
    "overview.json",
    "exceptions.csv",
    "investigations.json",
    "forecast_history.csv",
    "decisions.csv",
)


# ---- domain records ----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class EvidenceItem:
    """One recorded measurement as the source rendered it. ``value`` is parsed from the rendered text for charts."""

    text: str
    metric: str | None = None
    value_text: str | None = None
    value: float | None = None
    unit: str | None = None
    period: str | None = None
    period_start: str | None = None
    period_end: str | None = None
    target_period: str | None = None
    location: str | None = None
    note: str | None = None
    available: bool = True
    evidence_id: str | None = None
    statement_class: str | None = None
    id_basis: str | None = None  # how the evidence id was attached ("recorded", "submission order", "identical record")


@dataclass(frozen=True)
class Fact:
    label: str
    statement_class: str
    item: EvidenceItem | None  # None = "not available" on the source card


@dataclass(frozen=True)
class Finding:
    label: str
    assessment: str  # OBSERVED PATTERN / PLAUSIBLE EXPLANATION / UNCONFIRMED HYPOTHESIS
    supporting: tuple[EvidenceItem, ...]
    contradicting: tuple[EvidenceItem, ...] = ()


@dataclass(frozen=True)
class Recommendation:
    label: str
    action_code: str | None = None
    owner: str | None = None
    approval_required: bool | None = None
    review: str | None = None
    changes_if: str | None = None
    evidence_sufficient: bool | None = None


@dataclass(frozen=True)
class ToolStep:
    ts_utc: str | None
    round: int | None
    tool: str
    status: str
    params: dict[str, object] = field(default_factory=dict)
    evidence_ids: tuple[str, ...] = ()
    kind: str | None = None
    records: int | None = None  # evidence records the step returned (backend export)


@dataclass(frozen=True)
class SubmittedFinding:
    finding: str
    assessment: str
    supporting_ids: tuple[str, ...]
    contradicting_ids: tuple[str, ...]


@dataclass(frozen=True)
class Submission:
    """What a Claude investigator submitted, exactly as recorded (evidence ids only, no numbers)."""

    findings: tuple[SubmittedFinding, ...]
    recommended_action: str
    evidence_sufficient: bool | None
    action_supporting_ids: tuple[str, ...]
    action_contradicting_ids: tuple[str, ...]
    missing_information: tuple[str, ...]
    rationale: str | None


@dataclass(frozen=True)
class Outcome:
    """The recorded observation for the week after the investigation. Not known when the investigation ran."""

    label: str
    observed_sales: float | None
    outcome_oos_share: float | None
    censored: bool | None
    forecasts: dict[str, float]
    abs_errors: dict[str, float]
    adopted_alternative: str | None


@dataclass(frozen=True)
class Investigation:
    investigation_id: str
    exception_id: str
    dataset: str
    product_id: str
    location_id: str
    period: str
    arm: str
    model: str | None
    verification_status: str
    source_type: str
    facts: tuple[Fact, ...]
    findings: tuple[Finding, ...]
    action_contradicting: tuple[EvidenceItem, ...]
    action_supporting_ids: tuple[str, ...]
    missing_information: tuple[str, ...]
    recommendation: Recommendation
    alternatives: tuple[EvidenceItem, ...]
    tool_trace: tuple[ToolStep, ...]
    investigated_on: str | None = None
    exception_codes: tuple[str, ...] = ()
    priority: float | None = None
    priority_basis: str | None = None
    notice: str | None = None
    rationale: str | None = None
    verification_failures: tuple[str, ...] = ()
    prompt_version: str | None = None
    started_utc: str | None = None
    cost_usd: float | None = None
    latency_s: float | None = None
    insufficient_stated: bool = False  # the record states the finding "insufficient evidence"
    rejected_submission: Submission | None = None  # set only when an AI output was rejected
    submission: Submission | None = None  # the accepted AI submission (ids), when recorded
    fallback_card_arm: str | None = None  # "B" when the planner saw the deterministic fallback
    group_note: str | None = None
    provenance: str = ""
    ext: dict[str, object] = field(default_factory=dict)  # contract 1.1: display_status, original/current verification, ...


@dataclass(frozen=True)
class ExceptionRecord:
    exception_id: str
    dataset: str
    product_id: str
    location_id: str
    period: str
    actual: float | None
    forecast: float | None
    deviation_pct: float | None
    priority: float | None
    severity: str | None
    status: str
    investigation_id: str | None
    exposure_usd: float | None
    exception_codes: tuple[str, ...] = ()
    availability_change_pts: float | None = None
    recommended_next_step: str | None = None
    ai_verification: dict[str, str] = field(default_factory=dict)  # arm -> verification status
    scenario: str | None = None  # demonstration question, when this is a demonstration case
    priority_basis: str | None = None
    ext: dict[str, str] = field(default_factory=dict)  # contract 1.1 review/disposition fields, as exported


@dataclass(frozen=True)
class Decision:
    decision_id: str
    exception_id: str | None
    dataset: str
    product_id: str
    location_id: str
    baseline: float | None
    proposed: float | None
    decision: str | None
    status: str | None
    reason: str | None
    owner: str | None
    approved_at: str | None


@dataclass(frozen=True)
class ModelResult:
    model: str
    label: str
    wape_pct: float
    bias_pct: float | None
    role: str  # champion / challenger / baseline / benchmark
    note: str = ""


@dataclass(frozen=True)
class Overview:
    dataset: str
    evaluation_class: str
    model: str
    wape_pct: float | None
    bias_pct: float | None
    coverage_pct: float | None
    series_count: int | None
    forecast_horizon_weeks: int | None
    eligible_exceptions: int | None
    surfaced_exceptions: int | None
    pending_decisions: int | None
    published_status: str | None
    warnings: tuple[str, ...] = ()
    data_as_of: str | None = None
    source: str = ""
    ext: dict[str, object] = field(default_factory=dict)  # contract 1.1: publication_summary, open_work, rule_limitations, ...


@dataclass(frozen=True)
class ProviderInfo:
    kind: Literal["backend_export", "committed_evidence"]
    label: str
    location: str
    run_id: str | None = None
    source_commit: str | None = None
    generated_at: str | None = None
    data_as_of: str | None = None
    live_ai: bool = False
    notes: tuple[str, ...] = ()


def listed_ranks(exceptions: Iterable[ExceptionRecord]) -> dict[str, int]:
    """Rank of each listed exception, 1 = reviewed first, by its recorded priority. With a backend export this equals the
    backend rank (contiguous 1..N); a recorded development card carries a priority score, never shown as a rank."""
    ordered = sorted((e for e in exceptions if e.priority is not None), key=lambda e: (e.priority, e.exception_id))
    return {e.exception_id: i for i, e in enumerate(ordered, start=1)}
