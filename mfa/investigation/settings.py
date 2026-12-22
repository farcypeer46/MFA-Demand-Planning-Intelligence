"""Typed loader for config/investigation.yaml (every threshold of eval plan v2.5 section 15 lives there)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from mfa.config import CONFIG_DIR, ROOT
from mfa.investigation.rulesets import CURRENT_RULESET, HISTORICAL_RULESET, Ruleset


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FrnCfg(_Strict):
    dataset_id: str
    hf_repo: str
    revision: str
    version: str
    license: str
    citation: str
    train_file: str
    train_sha256: str
    database: str
    expected_rows: int
    expected_series: int
    days_per_series: int
    first_week_day_index: int
    n_weeks: int
    trading_hour_start: int
    trading_hour_end: int
    material_stockout_hours: int
    late_stockout_hour: int


class M5InvCfg(_Strict):
    database: str
    source_dev_database: str
    phase2_run_glob: str
    forecast_model: str
    max_week_idx: int
    peer_min_regions: int


class ExceptionCfg(_Strict):
    baseline_weeks: int
    min_forecast_volume: float
    decline_ratio: float
    increase_ratio: float
    deviation_min: float
    deviation_quantile: float
    min_prior_errors: int
    bias_weeks: int
    bias_threshold: float
    availability_delta: float
    repeat_min_days: int
    repeat_growth: float
    repeat_peer_share: float
    repeat_peer_multiple: float
    repeat_max_flag_share: float
    peer_min: int
    widespread_min_stores: int
    widespread_share: float
    move_threshold: float
    localized_peer_band: float
    promo_depth_delta: float
    promo_activity_delta: float
    emerging_threshold: float
    emerging_max_oos: float
    store_min_series: int
    store_share: float
    persistence_threshold: float
    persistence_max_weeks: int
    persistence_weight: float
    exception_weeks: tuple[int, int]
    noise_band_quantile: float
    revision_response_share: float
    availability_sensitivity_share: float
    recurrence_min_weeks: int
    revision_unchanged_abs: float


class SamplingCfg(_Strict):
    seed: int
    debug_weeks: tuple[int, int]
    evaluation_weeks: tuple[int, int]
    reserved_weeks: tuple[int, int]
    per_stratum_human: int
    live_ai_total: int
    development_series: list[tuple[int, int]]


class ToolsCfg(_Strict):
    max_weeks_back: int
    max_records_per_tool: int


class AgentCfg(_Strict):
    model_primary: str
    model_fallback: str
    effort: str
    prompt_version: str
    fixed_context_prompt_version: str
    max_tool_calls: int
    max_rounds: int
    max_output_tokens: int
    max_input_tokens: int
    per_case_cost_cap_usd: float
    timeout_s: float
    max_consecutive_errors: int
    adoption_cost_usd: float
    adoption_p95_latency_s: float
    live_calls_authorized: bool
    rationale_guidance: str = ""  # empty = v1 schema text; set only by a registered technical correction


class ExperimentCfg(_Strict):
    """A dated, registered technical correction (eval plan amendment + ADR). It overrides a closed list of agent
    fields; model, decision catalogue, verification and every other bound stay as registered."""

    label: str
    registered: str
    output_dir: str
    purpose: str  # pilot (development cases only) | registered (the committed 60-case sample)
    authorization_ceiling_usd: float  # absolute ledger total the authorized spending may reach
    agent_overrides: dict[str, Any]
    cases: list[str] = Field(default_factory=list)  # pilot only: development case ids
    ruleset: Ruleset = CURRENT_RULESET  # historical experiments name theirs explicitly
    requires_pilot: str = ""  # registered only: the pilot experiment that must have passed first


ALLOWED_OVERRIDES = {
    "max_output_tokens",
    "prompt_version",
    "fixed_context_prompt_version",
    "effort",
    "rationale_guidance",
    "per_case_cost_cap_usd",  # fix4: may only be tightened (settings_for)
}


class BudgetCfg(_Strict):
    hard_stop_usd: float
    emergency_margin_usd: float
    reservations_file: str
    lock_file: str
    chars_per_token_conservative: float
    chars_per_token_expected: float
    retry_factor: float


class InvestigationSettings(_Strict):
    ruleset: Ruleset = CURRENT_RULESET
    notice_frn: str
    notice_m5_availability: str
    frn: FrnCfg
    m5: M5InvCfg
    exceptions: ExceptionCfg
    sampling: SamplingCfg
    tools: ToolsCfg
    agent: AgentCfg
    budget: BudgetCfg
    experiments: dict[str, ExperimentCfg] = Field(default_factory=dict)
    root: Path = ROOT

    def path(self, rel: str) -> Path:
        """Repository-relative path -> absolute path under the configured root."""
        return self.root / rel


def load_investigation_settings(path: Path | None = None, root: Path | None = None) -> InvestigationSettings:
    """Load and validate config/investigation.yaml (strict: unknown keys fail)."""
    p = path or CONFIG_DIR / "investigation.yaml"
    with p.open() as fh:
        data = yaml.safe_load(fh)
    return InvestigationSettings(**data, root=root or ROOT)


@lru_cache(maxsize=1)
def default_settings() -> InvestigationSettings:
    return load_investigation_settings()


def settings_for(s: InvestigationSettings, experiment: str) -> InvestigationSettings:
    """Settings of one experiment: "v1" is the original registered agent configuration, unchanged, under the historical
    ruleset; any other name applies that experiment's registered overrides (closed list) to the agent block and its
    own ruleset. live_calls_authorized is never overridden."""
    if experiment == "v1":
        return s.model_copy(update={"ruleset": HISTORICAL_RULESET})
    if experiment not in s.experiments:
        raise KeyError(f"unknown experiment {experiment!r}; registered: v1, {', '.join(s.experiments)}")
    e = s.experiments[experiment]
    bad = set(e.agent_overrides) - ALLOWED_OVERRIDES
    if bad:
        raise ValueError(
            f"experiment {experiment} overrides fields outside the registered list: {sorted(bad)}"
        )
    if e.agent_overrides.get("per_case_cost_cap_usd", 0) > s.agent.per_case_cost_cap_usd:
        raise ValueError(f"experiment {experiment} may not raise the registered cost cap per case")
    agent = AgentCfg(**{**s.agent.model_dump(), **e.agent_overrides})
    return s.model_copy(update={"agent": agent, "ruleset": e.ruleset})
