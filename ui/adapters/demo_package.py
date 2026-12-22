"""Recorded AI demonstrations: the frozen Phase 3 package (docs/phase3_fix6/integration/demo_investigations.json).

Read-only and kept apart from the planning export: the cases get their own ids (prefix ``DEMO-``) and appear only in the
Investigation Library, never in Overview, Demand Review or the Decision Center. Nothing here calls a model.

What each record contains, as the package labels it:
- ``ai_answer``, ``tool_trace``: a genuine Claude answer recorded in the live pilot (shown as a recorded AI run).
- ``card``, ``follow_up``: assembled by code from checked evidence; no model writes them.
- The verification result when recorded and now (both verifier 2.4 in this package). An answer is shown as an AI result
  only if both accept it; otherwise the rule-based fallback card is shown, as recorded (``decision_source``).
"""

from __future__ import annotations

import ast
import json
import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from adapters.card_parser import parse_card
from adapters.contract import EvidenceItem, ExceptionRecord, Investigation, ToolStep
from adapters.evidence_provider import CaseCatalogue, CommittedEvidenceProvider, _submission

ENV = "MFA_UI_DEMO_PACKAGE"
_UI = Path(__file__).resolve().parents[1]
CANDIDATES = (  # the package's home after the Phase 3 merge, then a local extract (gitignored)
    _UI.parent / "docs" / "phase3_fix6" / "integration" / "demo_investigations.json",
    _UI / "demo_bundle" / "demo_investigations.json",
)
PREFIX = "DEMO-"


@dataclass(frozen=True)
class FollowUp:
    question: str
    answer: str
    items: tuple[str, ...]


@dataclass
class DemoCase:
    exception: ExceptionRecord
    title: str  # the package's own one-line description
    investigations: dict[str, Investigation]
    catalogue: CaseCatalogue
    follow_up: dict[str, tuple[FollowUp, ...]]  # arm -> deterministic follow-up answers
    ai_answers: dict[str, dict[str, Any]] = field(default_factory=dict)  # arm -> recorded answer (ids only)


@dataclass
class DemoPackage:
    version: str
    label: str
    path: Path
    cases: dict[str, DemoCase]  # exception id -> case

    def order(self) -> list[str]:
        return list(self.cases)


def _path() -> Path | None:
    env = os.environ.get(ENV)
    if env:
        p = Path(env).expanduser()
        return p if p.is_file() else None
    return next((p for p in CANDIDATES if p.is_file()), None)


def _listish(v: Any) -> list[Any]:
    if isinstance(v, list):
        return v
    if isinstance(v, str) and v.startswith("["):
        try:
            x = ast.literal_eval(v)
            return list(x) if isinstance(x, (list, tuple)) else []
        except (ValueError, SyntaxError):
            return []
    return []


def _num(text: str | None) -> float | None:
    if not text:
        return None
    import re

    m = re.search(r"= ([+-]?[\d,]*\.?\d+)", text)
    return float(m.group(1).replace(",", "")) if m else None


def _investigation(x: dict[str, Any], exception_id: str, cat: CaseCatalogue) -> Investigation:
    card = parse_card(x.get("card_markdown") or "")
    rejected = str(x.get("verification_now")) == "rejected" or x.get("decision_source") != "ai"
    sub = x.get("ai_answer") if isinstance(x.get("ai_answer"), dict) else None
    submission = _submission(sub) if sub and not rejected else None
    trace = tuple(ToolStep(ts_utc=None, round=i, tool=str(t.get("tool")), status=str(t.get("status") or ""),
                           records=t.get("records")) for i, t in enumerate(_listish(x.get("tool_trace")), start=1)
                  if isinstance(t, dict))
    failures = tuple(str(f) for f in _listish(x.get("failures_now")))
    inv = CommittedEvidenceProvider._from_card(
        None,  # type: ignore[arg-type]  # the method does not use the provider instance
        card, exception_id=exception_id, arm=str(x["arm"]), model=x.get("model"),
        verification_status=str(x.get("verification_when_recorded") or ""),
        source_type="recorded_fallback" if rejected else "recorded_ai", cat=cat,
        provenance=f"Recorded AI demonstration package {x.get('ruleset', '')} ({x.get('recording', '')})",
        evidence_sufficient=x.get("evidence_sufficient") if isinstance(x.get("evidence_sufficient"), bool) else None,
        action_code=str(x.get("recommended_action") or "") or None, submission=submission,
        rejected_submission=_submission(sub) if sub and rejected else None, fallback_card_arm="B" if rejected else None,
        tool_trace=trace, prompt_version=x.get("prompt_version"), cost_usd=_f(x.get("cost_usd")), latency_s=_f(x.get("latency_s")),
        verification_failures=failures)
    hist = None
    if rejected and sub:
        hist = str(sub.get("recommended_action") or "").replace("_", " ")
    ext: dict[str, object] = {
        "original_verification": x.get("verification_when_recorded"),
        "original_verifier_version": x.get("verifier_when_recorded"),
        "current_verification": x.get("verification_now"),
        "current_verifier_version": x.get("verifier_now"),
        "verification_failures": list(failures),
        "historical_recommendation": hist,
        "fallback_shown": rejected,
        "ruleset": x.get("ruleset"),
        "demo_title": x.get("title"),
    }
    return replace(inv, dataset="FRN", product_id=str(x.get("product") or inv.product_id),
                   location_id=str(x.get("location") or inv.location_id), period=str(x.get("period") or inv.period),
                   investigation_id=f"INV-{x['arm']}-{exception_id}", ext=ext)


def _f(v: Any) -> float | None:
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def load() -> tuple[DemoPackage | None, str]:
    """The package, or None with the reason. A malformed file is reported, never partially shown."""
    p = _path()
    if p is None:
        return None, "The recorded demonstration package is not present in this workspace."
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        items = raw["investigations"]
        cases: dict[str, DemoCase] = {}
        for x in items:
            cid = PREFIX + str(x["case_id"])
            case = cases.get(cid)
            if case is None:
                cat = CaseCatalogue()
                for ev in x.get("evidence") or []:
                    cat.add(_item(ev), str(x["arm"]))
                case = DemoCase(exception=_exception(x, cid), title="", investigations={}, catalogue=cat, follow_up={})
                cases[cid] = case
            else:
                for ev in x.get("evidence") or []:
                    case.catalogue.add(_item(ev), str(x["arm"]))
            arm = str(x["arm"])
            case.investigations[arm] = _investigation(x, cid, case.catalogue)
            case.follow_up[arm] = tuple(FollowUp(str(f.get("question")), str(f.get("answer")), tuple(str(i) for i in f.get("items") or []))
                                        for f in x.get("follow_up") or [] if isinstance(f, dict))
            if isinstance(x.get("ai_answer"), dict):
                case.ai_answers[arm] = x["ai_answer"]
            if str(x.get("verification_now")) != "rejected" or not case.title:
                case.title = str(x.get("title") or case.title)
        return DemoPackage(str(raw.get("package_version") or ""), str(raw.get("label") or ""), p, cases), ""
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return None, f"The recorded demonstration package could not be read ({type(exc).__name__})."


def _item(ev: dict[str, Any]) -> EvidenceItem:
    from adapters.card_parser import parse_item

    it = parse_item(str(ev.get("text") or ""))
    return replace(it, evidence_id=str(ev.get("evidence_id") or "") or None)


def _exception(x: dict[str, Any], cid: str) -> ExceptionRecord:
    card = x.get("card") or {}
    actual = _num((card.get("observed_sales") or {}).get("text"))
    fc = _num((card.get("eligible_forecast") or {}).get("text"))
    dev = _num((card.get("forecast_deviation") or {}).get("text"))  # the card's recorded deviation, not a recalculation
    if dev is None and actual is not None and fc:
        dev = 100 * (actual - fc) / fc
    return ExceptionRecord(
        exception_id=cid, dataset="FRN", product_id=str(x.get("product")), location_id=str(x.get("location")),
        period=str(x.get("period")), actual=actual, forecast=fc, deviation_pct=dev, priority=_f(card.get("priority")),
        severity=None, status="recorded demonstration", investigation_id=None, exposure_usd=None,
        exception_codes=tuple(str(c) for c in _listish(x.get("exception_codes"))),
        recommended_next_step=card.get("recommended_next_step"), priority_basis=card.get("priority_basis"),
        ext={"demo": "1"},
    )


class WithDemos:
    """The active provider plus the demonstration cases. Every planning method is delegated unchanged; the demonstration
    cases are visible only through ``all_exceptions``/``investigations_for``/``catalogue`` (so the investigation page can open
    them) and ``demo_cases``. ``exceptions(dataset)`` never includes them, so planning lists stay export-only."""

    def __init__(self, base: Any, pkg: DemoPackage) -> None:
        self._base = base
        self.demo = pkg

    def __getattr__(self, name: str) -> Any:
        return getattr(self._base, name)

    def demo_cases(self) -> list[DemoCase]:
        return list(self.demo.cases.values())

    def is_demo(self, exception_id: str | None) -> bool:
        return bool(exception_id) and str(exception_id) in self.demo.cases

    def all_exceptions(self) -> list[ExceptionRecord]:
        return list(self._base.all_exceptions()) + [c.exception for c in self.demo.cases.values()]

    def investigations_for(self, exception_id: str) -> dict[str, Investigation]:
        c = self.demo.cases.get(exception_id)
        return dict(c.investigations) if c else self._base.investigations_for(exception_id)

    def catalogue(self, exception_id: str) -> Any:
        c = self.demo.cases.get(exception_id)
        if c:
            return c.catalogue
        return self._base.catalogue(exception_id) if hasattr(self._base, "catalogue") else None

    def answer_evidence(self, exception_id: str) -> list[EvidenceItem]:
        if exception_id in self.demo.cases:
            return []
        return self._base.answer_evidence(exception_id) if hasattr(self._base, "answer_evidence") else []

    def forecast_history(self, dataset: str, product_id: str, location_id: str) -> Any:
        return self._base.forecast_history(dataset, product_id, location_id) if hasattr(self._base, "forecast_history") else None

    def outcome_for(self, exception_id: str) -> Any:
        if exception_id in self.demo.cases:
            return None
        return self._base.outcome_for(exception_id) if hasattr(self._base, "outcome_for") else None

    def case_history(self, exception_id: str) -> Any:
        if exception_id in self.demo.cases:
            return None
        return self._base.case_history(exception_id) if hasattr(self._base, "case_history") else None

    def follow_up(self, exception_id: str, arm: str) -> tuple[FollowUp, ...]:
        c = self.demo.cases.get(exception_id)
        return c.follow_up.get(arm, ()) if c else ()


PILOT_CANDIDATES = (  # the fix6 pilot score file after the Phase 3 merge, then a local extract (gitignored)
    _UI.parent / "docs" / "phase3_fix6" / "live" / "pilot" / "pilot_scores.json",
    _UI / "demo_bundle" / "pilot_scores.json",
)


@dataclass(frozen=True)
class PilotArm:
    attempts: int
    accepted: int
    rejected: int
    latency_median_s: float | None
    cost_total_usd: float | None


@dataclass(frozen=True)
class PilotScores:
    """The measured fix6 technical pilot on development cases, as recorded (read only; never recomputed here)."""

    label: str
    experiment_id: str
    attempts: int
    valid: int
    passed: bool
    checks: dict[str, bool]
    arms: dict[str, PilotArm]
    source: str


def pilot_scores() -> PilotScores | None:
    """The recorded fix6 pilot scores, or None when the file is not in this workspace or is malformed."""
    p = next((c for c in PILOT_CANDIDATES if c.is_file()), None)
    if p is None:
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        crit, tech = raw["criteria"], raw["technical"]
        arms = {}
        for a, x in tech.items():
            lat = (x.get("latency_s") or {}).get("median")
            cost = (x.get("cost_usd") or {}).get("total")
            arms[a] = PilotArm(int(x["attempts"]), int(x["accepted"]) + int(x.get("repaired") or 0), int(x["rejected"]),
                               float(lat) if lat is not None else None, float(cost) if cost is not None else None)
        return PilotScores(str(raw.get("label") or ""), str(raw.get("experiment_id") or "not recorded"), int(crit["attempts"]), int(crit["valid_submissions"]),
                           bool(crit.get("passes_without_budget_or_isolation_violation")),
                           {str(k): bool(v) for k, v in (crit.get("checks") or {}).items()}, arms,
                           "docs/phase3_fix6/live/pilot/pilot_scores.json" + ("" if p == PILOT_CANDIDATES[0] else " (local copy)"))
    except (OSError, ValueError, KeyError, TypeError):
        return None
