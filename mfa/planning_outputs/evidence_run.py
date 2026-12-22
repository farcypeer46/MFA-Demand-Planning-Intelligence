"""Verified forecast evidence for the planning cycle (P4-01, ADR-037).

The cycle never trains a model and never reads loose files from `reports/`. It reads one forecasting run whose manifest,
method version, evaluation plan, forecast settings, model code, data identity and result shape all check out, and it
stops with a list of every mismatch otherwise. Nothing planner-facing is written before these checks pass.

Two sources qualify:
- `phase2-dev`: a completed release run (clean tree) of the registered development experiment (real M5, dev data only);
- `backtest-dev`: the development backtest of an isolated SYNTHETIC sandbox (`make demo-synthetic`, tests), never of
  the repository itself.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from mfa.config import Config
from mfa.demand_forecasting.backtest import METHOD_VERSION, BacktestResult
from mfa.demand_forecasting.tracks import (
    PRIMARY_INFORMATION_SET,
    SYNTHETIC_ADVANCE_LABEL,
    model_track,
    require_primary,
)
from mfa.feature_engineering.arrays import WeeklyArrays
from mfa.log import get_logger
from mfa.run import CODE_ROOT, RunContext, sha256_file
from mfa.store import connect, tables

log = get_logger(__name__)

RESULT_FILE = "phase2_dev_result.pkl"
FORECAST_SECTIONS = ("backtest", "forecast", "segmentation", "promo", "false_zero", "evaluation", "seed")
CONTEXT_SECTIONS = ("planning", "categories_in_scope", "calendar")
MODEL_CODE = ("mfa/demand_forecasting", "mfa/feature_engineering", "mfa/ingestion")
TRACK_MODEL = {"A": "champion", "B": "champion_signal"}
METRIC_TOLERANCE = 1e-9


class IncompatibleEvidence(RuntimeError):
    """The forecasting evidence is missing, stale or from another method, plan, dataset or configuration."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__(
            "The planning cycle stopped before writing anything. Forecast evidence problems: "
            + "; ".join(problems)
        )


@dataclass
class VerifiedForecast:
    """One verified forecasting run, cut to one planning origin."""

    kind: str
    run_id: str
    run_dir: Path
    res: BacktestResult
    arr: WeeklyArrays  # snapshot as known at the as-of week
    T: int  # origin position (week_idx = T + 1)
    checks: dict[str, str]
    metrics: dict[str, dict[str, float]]
    week_start: dict[int, str]
    signals: pd.DataFrame | None = None  # Track B only
    inventory: pd.DataFrame | None = None  # matched fill-rate table, SIMULATED
    revision: str | None = None
    result_sha256: str | None = None
    data_label: str = "REAL M5 development data"
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def origin_index(self) -> int:
        return int(np.nonzero(self.res.origins == self.T)[0][0])


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=CODE_ROOT, capture_output=True, text=True)


def _section(text: str, number: int) -> str:
    m = re.search(rf"^## {number}\. .*?(?=^## |\Z)", text, flags=re.S | re.M)
    return m.group(0).strip() if m else ""


def _check_plan(manifest: dict[str, Any], problems: list[str], checks: dict[str, str]) -> None:
    """The run's evaluation plan is the active one, or a preserved copy whose forecasting section 14 is unchanged."""
    rec = manifest.get("evaluation_plans", {}).get("v2", {})
    active = CODE_ROOT / str(rec.get("file", ""))
    if not rec.get("sha256") or not active.is_file():
        problems.append("the run records no evaluation plan hash")
        return
    if sha256_file(active) == rec["sha256"]:
        checks["evaluation_plan"] = f"{rec['version']} (active plan, same file)"
        return
    copies = [
        p
        for p in (CODE_ROOT / "docs" / "evaluation_plan_history").glob("*.md")
        if sha256_file(p) == rec["sha256"]
    ]
    if not copies:
        problems.append(
            f"evaluation plan {rec.get('version')} of the run is not the active or a preserved plan"
        )
        return
    if _section(copies[0].read_text(), 14) != _section(active.read_text(), 14):
        problems.append(
            "the registered forecasting method (evaluation plan section 14) changed since the run"
        )
        return
    checks["evaluation_plan"] = (
        f"{rec['version']} (preserved copy {copies[0].name}; forecasting section 14 unchanged in the active plan)"
    )


def _check_config(cfg: Config, revision: str, problems: list[str], checks: dict[str, str]) -> None:
    """Forecast settings at the run's revision equal today's. Policy and presentation settings may differ."""
    for name, sections, now in (
        ("settings.yaml", FORECAST_SECTIONS, cfg.settings),
        ("context.yaml", CONTEXT_SECTIONS, cfg.context),
    ):
        show = _git("show", f"{revision}:config/{name}")
        if show.returncode != 0:
            problems.append(f"cannot read config/{name} at the run's revision {revision[:7]}")
            return
        old_raw = yaml.safe_load(show.stdout)
        model = type(now)
        now_raw = now.model_dump(mode="json")
        for sec in sections:
            ann = model.model_fields[sec].annotation
            validate = getattr(ann, "model_validate", None)
            old = validate(old_raw[sec]).model_dump(mode="json") if validate else old_raw[sec]
            if old != now_raw[sec]:
                problems.append(f"{name}: section '{sec}' changed since the forecasting run")
    checks["forecast_settings"] = (
        f"identical to revision {revision[:7]} for {len(FORECAST_SECTIONS) + len(CONTEXT_SECTIONS)} sections"
    )
    diff = _git("diff", "--name-only", revision, "--", *MODEL_CODE)
    if diff.returncode != 0 or diff.stdout.strip():
        problems.append(f"model code changed since the forecasting run: {diff.stdout.split()[:3]}")
    else:
        checks["model_code"] = f"unchanged since revision {revision[:7]}"


def _latest_manifest(runs: Path, kind: str) -> tuple[Path, dict[str, Any]] | None:
    """Newest completed run of a kind (release runs only for phase2-dev)."""
    hits = []
    for p in runs.glob(f"{kind}-*/manifest.json"):
        try:
            m = json.loads(p.read_text())
        except json.JSONDecodeError:
            continue
        if m.get("status") != "completed":
            continue
        if kind == "phase2-dev" and not (m.get("release_mode") and m.get("git", {}).get("dirty") is False):
            continue
        hits.append((str(m.get("finished_utc")), p.parent, m))
    if not hits:
        return None
    _, d, m = max(hits, key=lambda h: h[0])
    return d, m


def _load_result(path: Path) -> BacktestResult:
    from mfa.pipeline import _RenamingUnpickler

    with path.open("rb") as fh:
        res: BacktestResult = _RenamingUnpickler(fh).load()
    return res


def _shape_checks(res: BacktestResult, arr: WeeklyArrays, cfg: Config, model: str, T: int) -> list[str]:
    """Models, origins, horizon, series keys and finite values the cycle needs, checked before anything is written."""
    out: list[str] = []
    if res.method_version != cfg.settings.cycle.method_version or res.method_version != METHOD_VERSION:
        out.append(f"method version {res.method_version} (cycle accepts {cfg.settings.cycle.method_version})")
    for m in ("champion", "snaive", "planner_proxy_i0", model):
        if m not in res.forecasts:
            out.append(f"model '{m}' is missing from the forecasting run")
    if model not in res.p10 or model not in res.p90:
        out.append(f"P10/P90 of '{model}' are missing")
    if cfg.context.planning.horizon_weeks != res.H:
        out.append(f"horizon {res.H} differs from the configured {cfg.context.planning.horizon_weeks}")
    if T not in set(res.origins.tolist()):
        out.append(f"no verified forecast was issued at week_idx {T + 1}")
    if not (
        len(res.keys) == arr.n
        and (res.keys["item_id"].to_numpy() == arr.keys["item_id"].to_numpy()).all()
        and (res.keys["state_id"].to_numpy() == arr.keys["state_id"].to_numpy()).all()
    ):
        out.append("series in the forecasting run differ from the sales data")
    if out:
        return out
    o = int(np.nonzero(res.origins == T)[0][0])
    for name, a in (
        ("forecast", res.forecasts[model]),
        ("P10", res.p10[model]),
        ("P90", res.p90[model]),
    ):
        if not np.isfinite(a[:, o, :]).all() or (a[:, o, :] < 0).any():
            out.append(f"{name} of '{model}' has missing or negative values at week_idx {T + 1}")
    if (res.p90[model][:, o, :] < res.p10[model][:, o, :]).any():
        out.append("P90 is below P10 at the planning origin")
    return out


def _week_starts(cal: pd.DataFrame) -> dict[int, str]:
    first, lo = pd.Timestamp(cal["week_start"].min()), int(cal["week_idx"].min())
    hi = int(cal["week_idx"].max()) + 60
    return {w: (first + pd.Timedelta(weeks=w - lo)).date().isoformat() for w in range(lo, hi)}


def _metrics(res: BacktestResult, cfg: Config) -> dict[str, dict[str, float]]:
    """Pooled development metrics of the Track A models, by the registered formulas (plan section 14.10)."""
    from mfa.model_validation.phase2_eval import metric_row

    out: dict[str, dict[str, float]] = {}
    a = res.actual[res.scored]
    for m in ("champion", "lgbm", "ets", "snaive", "planner_proxy_i0"):
        if m not in res.forecasts:
            continue
        require_primary([m])
        f = res.forecasts[m][res.scored]
        ok = np.isfinite(f)
        if not ok.all():
            continue
        r = metric_row(a, f, cfg.settings.evaluation)
        out[m] = {k: float(r[k]) for k in ("wape", "bias", "rows", "units", "mae")}
    lo, hi = res.p10["champion"][res.scored], res.p90["champion"][res.scored]
    out["champion"]["coverage"] = float(((a >= lo) & (a <= hi)).mean())
    return out


def _reconcile_metrics(
    run_dir: Path, metrics: dict[str, dict[str, float]], problems: list[str], checks: dict[str, str]
) -> None:
    """Recomputed WAPE and bias equal the run's own released table."""
    csv = run_dir / "E6_E7_views_pos_primary.csv"
    if not csv.exists():
        problems.append("the run's released metric table is missing")
        return
    t = pd.read_csv(csv)
    t = t[t["dimension"] == "overall"].set_index("model")
    for m, r in metrics.items():
        if m in t.index and (
            abs(float(str(t.at[m, "wape"])) - r["wape"]) > METRIC_TOLERANCE
            or abs(float(str(t.at[m, "bias"])) - r["bias"]) > METRIC_TOLERANCE
        ):
            problems.append(f"recomputed WAPE or bias of '{m}' differs from the released table")
    checks["metrics"] = "recomputed from the stored forecasts; equal to the released table"


def _as_of_position(cfg: Config, track: str, as_of_week_idx: int | None, res: BacktestResult) -> int:
    if as_of_week_idx is not None:
        return as_of_week_idx - 1
    if track == "B" and res.window[-1] == "dev" and cfg.root == CODE_ROOT:
        return cfg.settings.cycle.track_b_as_of_week_idx - 1
    return int(res.origins.max())


def load_verified_forecast(
    cfg: Config, track: str = "A", as_of_week_idx: int | None = None, run: RunContext | None = None
) -> VerifiedForecast:
    """Find, check and load the forecasting evidence for one planning origin. Raises `IncompatibleEvidence` with every
    problem found; writes nothing."""
    from mfa.ingestion.dev_window import load_dev_arrays
    from mfa.pipeline import backtest_path, load_arrays

    if track not in TRACK_MODEL:
        raise ValueError("track must be 'A' or 'B'")
    model = TRACK_MODEL[track]
    if model_track(model) != track:
        raise IncompatibleEvidence([f"model '{model}' is not registered for Track {track}"])
    runs = cfg.path("runs")
    found = _latest_manifest(runs, "phase2-dev")
    sandbox = None if cfg.root == CODE_ROOT else _latest_manifest(runs, "backtest-dev")
    problems: list[str] = []
    checks: dict[str, str] = {}
    digest: str | None = None
    if found is not None:
        kind = "phase2-dev"
        run_dir, manifest = found
        path = run_dir / RESULT_FILE
        if not path.exists():
            raise IncompatibleEvidence([f"{run_dir.name} has no stored forecasts ({RESULT_FILE})"])
        digest = sha256_file(path)
        revision = str(manifest["git"]["revision"])
        _check_plan(manifest, problems, checks)
        _check_config(cfg, revision, problems, checks)
        if not cfg.path("dev_duckdb").exists():
            raise IncompatibleEvidence([*problems, "development database missing: run `make dev-data`"])
        from mfa.table_hash import table_hash

        with connect(cfg.path("dev_duckdb"), read_only=True) as con:
            want = manifest["inputs"]["processed_tables_read"]
            for t in ("sales_weekly", "calendar_weekly", "availability_runs", "price_episodes"):
                if want.get(t) != table_hash(con, t):
                    problems.append(f"development table '{t}' is not the data the run used")
            cal = con.execute("SELECT week_idx, week_start FROM calendar_weekly").df()
        checks["dataset"] = "development tables identical to the run's inputs (table hashes)"
        if problems:
            raise IncompatibleEvidence(problems)
        res = _load_result(path)
        full = load_dev_arrays(cfg, run)
        label = "REAL M5 development data"
    elif sandbox is not None and sandbox[1].get("dev_input") == "synthetic_full":
        kind = "backtest-dev"
        run_dir, manifest = sandbox
        revision = str(manifest.get("git", {}).get("revision"))
        path = backtest_path(cfg, "dev")
        if not path.exists():
            raise IncompatibleEvidence(["the sandbox backtest has no stored forecasts"])
        digest = sha256_file(path)
        from mfa.table_hash import table_hash

        with connect(cfg.path("duckdb"), read_only=True) as con:
            want = manifest["inputs"]["processed_tables_read"]
            if want.get("sales_weekly") != table_hash(con, "sales_weekly"):
                raise IncompatibleEvidence(
                    ["sandbox sales data changed since its backtest: re-run the backtest"]
                )
            cal = con.execute("SELECT week_idx, week_start FROM calendar_weekly").df()
        res = _load_result(path)
        full = load_arrays(cfg, run)
        checks["dataset"] = "sandbox tables identical to the backtest's inputs"
        label = "SYNTHETIC sandbox data"
    else:
        raise IncompatibleEvidence(
            ["no completed, clean, released development forecasting run found (`make phase2-dev`)"]
        )
    T = _as_of_position(cfg, track, as_of_week_idx, res)
    problems += _shape_checks(res, full, cfg, model, T)
    if problems:
        raise IncompatibleEvidence(problems)
    checks["result"] = f"method {res.method_version}; model '{model}' complete at week_idx {T + 1}"
    checks["information_track"] = f"Track {track}" + (
        f" ({PRIMARY_INFORMATION_SET}, origin-safe)" if track == "A" else f": {SYNTHETIC_ADVANCE_LABEL}"
    )
    metrics = _metrics(res, cfg)
    if kind == "phase2-dev":
        _reconcile_metrics(run_dir, metrics, problems, checks)
        if problems:
            raise IncompatibleEvidence(problems)
    inv_path = run_dir / "E15_inventory_matched_SIMULATED.csv"
    signals = None
    if track == "B":
        signals = _track_b_signals(cfg, kind, run)
    vf = VerifiedForecast(
        kind=kind,
        run_id=run_dir.name,
        run_dir=run_dir,
        res=res,
        arr=full.at(T),
        T=T,
        checks=checks,
        metrics=metrics,
        week_start=_week_starts(cal),
        signals=signals,
        inventory=pd.read_csv(inv_path) if inv_path.exists() else None,
        revision=revision,
        result_sha256=digest,
        data_label=label,
    )
    log.info("forecast_evidence_verified", run_id=vf.run_id, track=track, as_of_week_idx=T + 1)
    return vf


def _track_b_signals(cfg: Config, kind: str, run: RunContext | None) -> pd.DataFrame | None:
    """SYNTHETIC promotion records that stay inside the development window (`dev_cutoff_ok`)."""
    if not cfg.path("duckdb").exists():
        return None
    with connect(cfg.path("duckdb"), read_only=True) as con:
        if "promo_events" not in tables(con):
            return None
        cols = {r[0] for r in con.execute("DESCRIBE promo_events").fetchall()}
        if "dev_cutoff_ok" not in cols:
            raise IncompatibleEvidence(["promotion records carry no development cutoff flag (Track B)"])
        df = con.execute("SELECT * FROM promo_events WHERE dev_cutoff_ok").df()
        if run is not None:
            run.record_table_read(con, "promo_events")
    return df
