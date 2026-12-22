"""Configuration loading. All business rules and thresholds come from `config/*.yaml` (no magic numbers in code)."""

from __future__ import annotations

import hashlib
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Paths(_Strict):
    raw: str
    processed: str
    duckdb: str
    runs: str
    reports: str
    signals: str
    eval: str
    dev_duckdb: str  # ADR-020: isolated development database (sales and prices up to the dev end only)
    planning_duckdb: str  # ADR-037: operational planning state (Track B uses its own file next to it)


class M5Cfg(_Strict):
    competition: str
    files: list[str]


class HygieneCfg(_Strict):
    price_outlier_multiple: float


class FalseZeroCfg(_Strict):
    min_run_days: int
    trailing_days: int
    min_history_days: int
    min_positive_days: int
    p_threshold: float
    max_run_days: int
    method: str
    velocity_strata: list[float]
    impute_strata: list[str]


class UnknownStoreDay(_Strict):
    store_id: str
    date: str


class TradingCalendarCfg(_Strict):
    closed_month_days: list[str]
    unknown_store_days: list[UnknownStoreDay]


class StockoutEvalCfg(_Strict):
    seed: int
    masks_per_stratum: int
    min_length: int
    max_length: int
    max_draws: int
    weekday_window_days: int
    history_days: int
    min_slice_masks: int
    length_bins: list[int]
    rule1_max_drop_pp: float
    rule2_min_precision: float
    rule2_min_run_recall: float
    rule2_max_wape: float


class PromoCfg(_Strict):
    discount_threshold: float
    lookback_weeks: int


class PromoFeedSynthetic(_Strict):
    seed: int
    publish_lead_weeks: int
    moved_share: float
    missing_share: float
    stale_discount_share: float
    defect_rate: float


class PromoFeedCfg(_Strict):
    temporary_return_weeks: int
    temporary_return_share: float
    match_window_weeks: int
    discount_tolerance_pp: float
    synthetic: PromoFeedSynthetic


class SegmentationCfg(_Strict):
    adi_cutoff: float
    cv2_cutoff: float
    abc_cutoffs: list[float]
    xyz_cutoffs: list[float]
    npi_weeks: int
    window_weeks: int


class BacktestCfg(_Strict):
    test_weeks: int
    dev_blocks: int
    warmup_blocks: int
    block_weeks: int
    train_origin_lookback_weeks: int
    train_origin_step: int
    registered_weeks: int  # ADR-020: registered week positions; truncated inputs are padded to this length


class SelectionCfg(_Strict):
    """Forward champion selection (eval plan v2.4 14.6)."""

    candidates: list[str]
    min_cells: int
    min_units: float


class CalibrationCfg(_Strict):
    """Interval calibration (eval plan v2.4 14.7)."""

    min_rows_per_horizon: int


class NpiAnalogueCfg(_Strict):
    """NPI analogue benchmark (eval plan v2.4 14.9)."""

    min_analogues: int
    shrink_weeks: float
    scale_clip: list[float]
    min_series_adequate: int
    min_cells_adequate: int


class EvaluationCfg(_Strict):
    """Metric rules, challenger rule, uncertainty and sensitivity settings (eval plan v2.4 14.6, 14.10-14.12)."""

    small_sample_rows: int
    small_sample_units: float
    high_revenue_share: float
    bootstrap_draws: int
    bootstrap_seed: int
    block_length: int
    family_size: int
    segment_tolerance_pts: float
    min_blocks_won: int
    applicable_segment_rows: int
    applicable_segment_units: float
    bias_target: float
    coverage_target: float
    coverage_tolerance: float
    stockout_sensitivity_days: list[int]


class PlannerProxyCfg(_Strict):
    growth_window_weeks: int
    growth_clip: list[float]
    promo_uplift: float


class SignalLiftCfg(_Strict):
    lookback_weeks: int
    shrink_cells: int
    clip: list[float]


class LgbmCfg(_Strict):
    num_leaves: int
    learning_rate: float
    n_estimators: int
    min_data_in_leaf: int
    feature_fraction: float
    bagging_fraction: float
    bagging_freq: int
    tweedie_variance_power: float


class ForecastCfg(_Strict):
    min_history_weeks: int
    planner_proxy: PlannerProxyCfg
    signal_lift: SignalLiftCfg
    lgbm: LgbmCfg
    quantiles: list[float]
    history_input: str  # pos (registered, A46) | est
    selection: SelectionCfg
    calibration: CalibrationCfg
    npi_analogue: NpiAnalogueCfg
    track_b_scenario_model: bool  # ADR-022: separate promotion-aware Track B model


class MonitoringCfg(_Strict):
    psi_bins: int
    psi_watch: float
    psi_alert: float
    tracking_signal_alert: float
    current_weeks: int
    reference_weeks: int


class PaceCfg(_Strict):
    low: float
    high: float
    min_season_weeks: int


class CycleCfg(_Strict):
    as_of: str
    track_b_as_of_week_idx: int
    rootcause_max_items: int
    exceptions_top_n: int
    exposure_weeks: int
    high_error_wape: float
    high_error_min_units: float
    stockout_min_days: float
    range_miss_alert: float
    incident_gap_weeks: int
    severity_bands: tuple[float, float]
    quantity_decimals: int
    price_decimals: int
    method_version: str


class LlmModels(_Strict):
    signal: str
    rootcause: str
    email_generator: str


class LlmEffort(_Strict):
    signal: str
    rootcause: str


class LlmPromptVersions(_Strict):
    signal: str
    rootcause: str


class LlmCfg(_Strict):
    budget_usd: float
    hard_stop_usd: float
    ask_above_usd: float
    models: LlmModels
    effort: LlmEffort
    prompt_versions: LlmPromptVersions
    timeout_s: int


class ReconciliationCfg(_Strict):
    expected_m5: dict[str, float]


class Settings(_Strict):
    seed: int
    paths: Paths
    m5: M5Cfg
    hygiene: HygieneCfg
    false_zero: FalseZeroCfg
    trading_calendar: TradingCalendarCfg
    stockout_eval: StockoutEvalCfg
    reconciliation: ReconciliationCfg
    promo: PromoCfg
    promo_feed: PromoFeedCfg
    segmentation: SegmentationCfg
    backtest: BacktestCfg
    forecast: ForecastCfg
    monitoring: MonitoringCfg
    pace: PaceCfg
    cycle: CycleCfg
    llm: LlmCfg
    evaluation: EvaluationCfg


class Tiers(_Strict):
    tier0_max_pct: float
    tier0_max_usd: float
    tier0_materiality_floor_usd: float
    tier1_max_pct: float
    tier1_max_usd: float
    tier2_max_skus: int
    frozen_horizon_weeks: int
    frozen_hold_below_usd: float
    conflict_escalate_above_usd: float


class ApprovalPolicy(_Strict):
    """What a human decision must carry (ADR-037)."""

    reason_required_for: list[str]
    reason_codes: list[str]
    justification_min_chars: int
    planner_role: str
    manager_role: str
    max_new_adjustments: int
    generic_names: list[str]


class SqlPolicy(_Strict):
    max_rows: int
    timeout_s: float
    allowed_views: list[str]


class CitationPolicy(_Strict):
    float_tolerance: float


class Policy(_Strict):
    policy_version: str
    agents_enabled: bool
    tiers: Tiers
    cycle_auto_apply_cap_usd: float
    sql: SqlPolicy
    citation: CitationPolicy
    schema_retries: int
    approvals: ApprovalPolicy


class Terminology(_Strict):
    product: str
    customer: str
    location: str
    time_bucket: str


class CalendarCtx(_Strict):
    week_key: str
    week_start: str
    fiscal_quarter_weeks: int


class PlanningCtx(_Strict):
    horizon_weeks: int
    frozen_horizon_weeks: int
    report_lags: list[int]


class FinanceCtx(_Strict):
    assumed_gross_margin_pct: float
    annual_carrying_rate: float


class InventoryCtx(_Strict):
    lead_time_weeks: int
    review_period_weeks: int
    service_levels: list[float]
    sigma_window_weeks: int
    excess_cover_weeks: int
    warmup_weeks: int
    sigma_min_errors: int
    history_weeks: int  # opening stock and sigma fallback use the mean POS of this many weeks (A40)
    opening_cover_multiplier: float
    min_weeks_since_launch: int
    nominal_grid: list[float]
    fill_targets: list[float]
    match_tolerance_pp: float
    sensitivity_lead_times: list[int]
    sensitivity_warmup_weeks: list[int]
    sensitivity_opening_multipliers: list[float]


FEED_FIELDS = (
    "feed_row_id",
    "retailer_item",
    "region",
    "start_date",
    "end_date",
    "promo_price",
    "regular_price",
    "promo_type",
    "status",
    "published_date",
)


class FeedSpec(_Strict):
    """One retailer's structured promo feed: where it is and how its columns map to the standard promo record."""

    name: str
    retailer: str
    kind: str
    enabled: bool
    path: str
    crosswalk: str
    columns: dict[str, str]  # standard field -> the feed's own column name
    cancelled_values: list[str]
    region_map: dict[str, str] = {}  # feed region value -> state_id, when the feed does not use state codes


class PromoSources(_Strict):
    feeds: list[FeedSpec]


class Context(_Strict):
    company_label: str
    terminology: Terminology
    hierarchy: dict[str, list[str]]
    categories_in_scope: list[str]
    retailers: list[str]
    promo_sources: PromoSources
    calendar: CalendarCtx
    planning: PlanningCtx
    finance: FinanceCtx
    inventory: InventoryCtx


class Config(_Strict):
    settings: Settings
    policy: Policy
    context: Context
    root: Path

    def path(self, key: str) -> Path:
        """Absolute path for a key in `settings.paths`."""
        return self.root / str(getattr(self.settings.paths, key))

    def hash(self) -> str:
        """Stable hash of all config content, written to every run manifest."""
        payload = self.model_dump_json(exclude={"root"}).encode()
        return hashlib.sha256(payload).hexdigest()[:16]


def _read_yaml(path: Path) -> dict[str, Any]:
    with path.open() as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Config file {path} must contain a mapping")
    return data


def load_config(config_dir: Path | None = None, root: Path | None = None) -> Config:
    """Load and validate all config files. Invalid config stops the run with a clear pydantic error.

    Data, reports and runs live under `root`: the repo by default, or `MFA_ROOT` for an isolated copy (sandbox runs
    that must not touch real outputs). Config files always come from the repo."""
    cdir = config_dir or CONFIG_DIR
    return Config(
        settings=Settings(**_read_yaml(cdir / "settings.yaml")),
        policy=Policy(**_read_yaml(cdir / "policy.yaml")),
        context=Context(**_read_yaml(cdir / "context.yaml")),
        root=root or (Path(os.environ["MFA_ROOT"]) if os.environ.get("MFA_ROOT") else ROOT),
    )


@lru_cache(maxsize=1)
def get_config() -> Config:
    """Cached default config."""
    return load_config()


def load_env_file(root: Path | None = None) -> None:
    """Load KEY=VALUE lines from the gitignored `.env` into the environment (existing variables win).

    Secrets stay out of code and logs; nothing here is printed.
    """
    env = (root or ROOT) / ".env"
    if not env.exists():
        return
    for line in env.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
