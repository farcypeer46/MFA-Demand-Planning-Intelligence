"""Evidence the UI export contract 1.0 does not carry, each from its own named source and never merged into it.

- ``TrackBScenario``: the SYNTHETIC Track B approval scenario (contract 1.0 excludes Track B from the UI export). It is
  read from ``trackb_scenario.json``, an extract that ``scripts/build_data_package.py`` writes from the Track B run's
  own files after checking them against that run's manifest hashes. It is shown only on its own, labelled page.
- Forecast performance and validation aggregates: from ``performance.json`` / ``validation.json`` in a data package,
  or, locally, from the committed development evidence in this repository.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from adapters.contract import ModelResult

ENV_TRACKB = "MFA_UI_TRACKB_EXTRACT"
TRACKB_FILE = "trackb_scenario.json"
PERFORMANCE_FILE = "performance.json"
VALIDATION_FILE = "validation.json"
REGISTERED_FILE = "ai_evaluation.json"  # a data package's verbatim copy of the registered AI evaluation scores
REGISTERED_REPO_FILE = "docs/phase3_armd/eval/armd_scores.json"  # ADR-046 registered evaluation, committed scores
TRACKB_DATASETS = ("M5", "SYNTHETIC")
TRACKB_LABEL = "Track B scenario · SYNTHETIC advance information · can never be published"


@dataclass(frozen=True)
class TrackBScenario:
    identity: dict[str, str]
    counts: dict[str, int]
    approvals: tuple[dict[str, Any], ...]
    groups: tuple[dict[str, Any], ...]
    source: dict[str, Any] = field(default_factory=dict)
    dataset: str = "M5"  # the data the scenario was built on: "M5" (real M5 development data) or "SYNTHETIC"

    @property
    def synthetic_data(self) -> bool:
        return self.dataset == "SYNTHETIC"

    @property
    def outstanding(self) -> int | None:
        return self.counts.get("outstanding_decisions")


def _read(p: Path) -> Any:
    with p.open(encoding="utf-8") as fh:
        return json.load(fh)


def load_trackb(data_dir: Path | None) -> tuple[TrackBScenario | None, str]:
    """(scenario, reason). Reason explains an absent scenario in plain words."""
    candidates = []
    env = os.environ.get(ENV_TRACKB, "").strip()
    if env:
        candidates.append(Path(env).expanduser())
    if data_dir is not None:
        candidates.append(data_dir / TRACKB_FILE)
    for p in candidates:
        if not p.is_file():
            continue
        try:
            d = _read(p)
        except (OSError, json.JSONDecodeError) as exc:
            return None, f"The Track B extract could not be read ({type(exc).__name__})."
        if d.get("track") != "B" or not d.get("synthetic"):
            return None, "The Track B extract is not labelled as the SYNTHETIC Track B scenario; it is not shown."
        if not (d.get("source") or {}).get("verified"):
            return None, "The Track B extract was not verified against its run manifest; it is not shown."
        ds = d.get("dataset", "M5")  # extracts built before the marker existed are M5 scenarios
        if ds not in TRACKB_DATASETS:
            return None, "The Track B extract names an unknown dataset; it is not shown."
        return (
            TrackBScenario(
                identity={str(k): str(v) for k, v in (d.get("identity") or {}).items()},
                counts={str(k): int(v) for k, v in (d.get("counts") or {}).items() if isinstance(v, (int, float))},
                approvals=tuple(d.get("approvals") or ()),
                groups=tuple(d.get("groups") or ()),
                source=dict(d.get("source") or {}),
                dataset=ds,
            ),
            "",
        )
    return None, (
        "No Track B extract is configured. The UI export (contract 1.0) excludes Track B by design; "
        "build the labelled extract with scripts/build_data_package.py."
    )


# ---- performance and validation aggregates ----------------------------------------------------------------------


def forecast_to_json(fe: Any) -> dict[str, Any]:
    return asdict(fe)


def forecast_from_json(d: dict[str, Any]) -> Any:
    from adapters.evidence_provider import ForecastEvidence

    d = dict(d)
    d["models"] = tuple(ModelResult(**m) for m in d.get("models", []))
    return ForecastEvidence(**d)


def arms_from_json(d: dict[str, Any]) -> dict[str, Any]:
    from adapters.evidence_provider import ArmMetrics

    return {k: ArmMetrics(**v) for k, v in (d.get("arms") or {}).items()}


def pool_from_json(d: dict[str, Any]) -> Any:
    from adapters.evidence_provider import BenchmarkPool

    p = d.get("pool")
    return BenchmarkPool(**p) if p else None


@dataclass(frozen=True)
class RegisteredArm:
    """One investigator in the registered AI evaluation, as scored by the automated verifier (not human validation)."""

    arm: str
    cases: int
    passed: int  # accepted or repaired
    accepted: int
    repaired: int
    rate: float
    wilson_95: tuple[float, float] | None
    served_models: tuple[str, ...]


@dataclass(frozen=True)
class RegisteredEvaluation:
    label: str  # the artifact's own qualification, shown verbatim
    ruleset: str
    arms: dict[str, RegisteredArm]
    all_criteria_met: bool | None
    source: str


def registered_from_json(d: dict[str, Any], source: str) -> RegisteredEvaluation:
    """The registered evaluation scores file (armd_scores.json) as written by the backend; nothing is recomputed."""
    arms: dict[str, RegisteredArm] = {}
    for a, x in (d.get("arms") or {}).items():
        acc = x.get("D1_acceptance") or {}
        ver = x.get("verification") or {}
        w = acc.get("wilson_95")
        arms[str(a)] = RegisteredArm(
            arm=str(a), cases=int(x["cases"]), passed=int(acc["accepted_or_repaired"]), accepted=int(acc.get("accepted", 0)),
            repaired=int(ver.get("repaired", 0)), rate=float(acc["rate"]),
            wilson_95=(float(w[0]), float(w[1])) if isinstance(w, list) and len(w) == 2 else None,
            served_models=tuple(str(m) for m in ((x.get("D5_safety") or {}).get("served_models") or ())))
    if not arms:
        raise TypeError("no arms in the registered evaluation")
    met = d.get("all_criteria_met")
    return RegisteredEvaluation(label=str(d.get("label") or ""), ruleset=str(d.get("ruleset") or ""), arms=arms,
                                all_criteria_met=met if isinstance(met, bool) else None, source=source)


@dataclass
class Supplement:
    forecast: Any = None  # ForecastEvidence
    arms: dict[str, Any] = field(default_factory=dict)  # arm -> ArmMetrics
    pool: Any = None  # BenchmarkPool
    trackb: TrackBScenario | None = None
    trackb_reason: str = ""
    forecast_source: str = ""
    validation_source: str = ""
    registered: RegisteredEvaluation | None = None
    registered_source: str = ""


def _first_file(dirs: tuple[Path, ...], name: str) -> Path | None:
    return next((d / name for d in dirs if (d / name).is_file()), None)


def load_supplement(data_dir: Path | None, fallback_dir: Path | None = None) -> Supplement:
    """``fallback_dir``: the data package beside a backend export. An export carries no performance, validation or
    registered-evaluation file, so these are read from the package (verbatim copies of the committed evidence) and,
    failing that, from the committed evidence in this repository."""
    s = Supplement()
    s.trackb, s.trackb_reason = load_trackb(data_dir)
    dirs = tuple(d for d in (data_dir, fallback_dir) if d is not None)
    pf = _first_file(dirs, PERFORMANCE_FILE)
    if pf is not None:
        try:
            s.forecast = forecast_from_json(_read(pf))
            s.forecast_source = "Data package (copied from the committed development backtest summary)"
        except (OSError, json.JSONDecodeError, TypeError, KeyError) as exc:
            s.forecast_source = f"Data package performance file unreadable ({type(exc).__name__})"
    vf = _first_file(dirs, VALIDATION_FILE)
    if vf is not None:
        try:
            v = _read(vf)
            s.arms, s.pool = arms_from_json(v), pool_from_json(v)
            s.validation_source = "Data package (copied from the committed Phase 3 fix1 technical summary)"
        except (OSError, json.JSONDecodeError, TypeError, KeyError) as exc:
            s.validation_source = f"Data package validation file unreadable ({type(exc).__name__})"
    s.registered, s.registered_source = _load_registered(dirs)
    if s.forecast is None or not s.arms:
        try:
            from adapters.evidence_provider import CommittedEvidenceProvider, missing_evidence_files

            if not missing_evidence_files():
                ev = CommittedEvidenceProvider()
                if s.forecast is None:
                    s.forecast = ev.forecast_evidence()
                    s.forecast_source = "Committed development backtest summary in this repository"
                if not s.arms:
                    s.arms, s.pool = ev.arm_metrics(), ev.benchmark_pool()
                    s.validation_source = "Committed Phase 3 fix1 technical summary in this repository"
        except Exception as exc:
            s.forecast_source = s.forecast_source or f"Committed evidence unavailable ({type(exc).__name__})"
    return s


def _load_registered(dirs: tuple[Path, ...]) -> tuple[RegisteredEvaluation | None, str]:
    """The registered AI evaluation: a package's ``ai_evaluation.json``, else the committed scores file (ADR-046)."""
    from adapters.evidence_provider import REPO_ROOT

    pkg = _first_file(dirs, REGISTERED_FILE)
    candidates = [(pkg, "Data package (copied from the committed registered evaluation scores)")] if pkg else []
    candidates.append((REPO_ROOT / REGISTERED_REPO_FILE, f"{REGISTERED_REPO_FILE} in this repository"))
    for path, label in candidates:
        if path is None or not path.is_file():
            continue
        try:
            return registered_from_json(_read(path), label), label
        except (OSError, json.JSONDecodeError, TypeError, KeyError, ValueError) as exc:
            return None, f"Registered evaluation file unreadable ({type(exc).__name__})"
    return None, "The registered AI evaluation scores are not in this source."
