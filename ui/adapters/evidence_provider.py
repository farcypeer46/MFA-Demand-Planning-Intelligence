"""Committed-evidence provider: genuine Phase 2 and Phase 3 development evidence already in the repository.

Read-only. Opens only the allowlisted files in ``EVIDENCE_FILES``. It never opens human-evaluation workbooks,
blinding keys, frozen-test artifacts or per-case outputs of the registered evaluation samples; from files that also
hold per-case data (deterministic arm results, sampling manifest) it keeps aggregate fields only.

The investigations shown are the five registered FreshRetailNet development-demonstration series (excluded from
every evaluation sample) and the top-priority M5 development exception: "Selected historical demonstration cases".
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from adapters.card_parser import ParsedCard, action_contradicting, findings_from_card, parse_card
from adapters.contract import (
    EvidenceItem,
    ExceptionRecord,
    Fact,
    Finding,
    Investigation,
    ModelResult,
    Outcome,
    Overview,
    ProviderInfo,
    Recommendation,
    Submission,
    SubmittedFinding,
    ToolStep,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

EVIDENCE_FILES: dict[str, str] = {
    "phase2_summary": "docs/phase2_remediation/results/phase2_dev_summary.json",
    "phase2_views": "docs/phase2_remediation/results/E6_E7_views_pos_primary.csv",
    "phase2_intervals": "docs/phase2_remediation/results/E9_intervals.csv",
    "phase2_pass": "docs/phase2_remediation/results/E8_pass_criteria.json",
    "phase2_manifest": "docs/phase2_remediation/results/manifest_phase2-dev-20261221T094157629101Z-91c571.json",
    "worked_examples": "docs/phase3_remediation/worked_examples.json",
    "demo_examples": "docs/phase3_remediation/fix1/demonstration_examples.json",
    "pilot_progress": "docs/phase3_remediation/fix1/pilot1/live_ai_progress.jsonl",
    "fix1_technical": "docs/phase3_remediation/fix1/registered/live_ai_technical_summary.json",
    "fix1_scores": "docs/phase3_remediation/fix1/registered/live_ai_scores.json",
    "deterministic_arms": "docs/phase3_remediation/deterministic_arms_results.json",
    "sampling_manifest": "docs/phase3_remediation/sampling_manifest.json",
}

DEMONSTRATION_LABEL = "Selected historical demonstration cases"

# Demonstration order and planner-facing titles (titles are UI labels; the question text is the recorded one).
SCENARIOS: tuple[tuple[str, str, str], ...] = (
    ("FRN-S781-P151-W05", "Sales decline before availability deterioration", "D"),
    ("FRN-S704-P23-W07", "Movement shared with comparable stores", "D"),
    ("FRN-S406-P677-W05", "Localized store performance issue", "D"),
    ("FRN-S140-P345-W09", "Promotion-associated movement", "D"),
    ("FRN-S771-P860-W09", "Rejected AI output and verified fallback", "D"),
    ("M5-HOBBIES_1_354-TX-W245", "Highest-exposure M5 development exception", "B"),
)
SHOWCASE_CASE = "FRN-S781-P151-W05"

MODEL_LABELS: dict[str, tuple[str, str]] = {
    "champion": ("Champion (per-segment model selection)", "champion"),
    "lgbm_median": ("LightGBM, median objective", "challenger"),
    "lgbm": ("LightGBM, global (Tweedie)", "challenger"),
    "lgbm_avail": ("LightGBM with availability features", "challenger"),
    "lgbm_est": ("LightGBM on estimated demand", "challenger"),
    "ets": ("ETS (exponential smoothing)", "baseline"),
    "ma8": ("8-week moving average", "baseline"),
    "croston": ("Croston (intermittent demand)", "baseline"),
    "tsb": ("TSB (intermittent demand)", "baseline"),
    "naive": ("Naive (last week)", "baseline"),
    "snaive": ("Seasonal naive (same week last year)", "baseline"),
    "planner_proxy_i0": ("Historical-rule planner benchmark (assumed rule)", "benchmark"),
}

ARM_B_VERSION = "1.1"


class EvidenceUnavailable(RuntimeError):
    """A committed evidence file is missing or unreadable."""


def _path(key: str) -> Path:
    return REPO_ROOT / EVIDENCE_FILES[key]


def _json(key: str) -> Any:
    p = _path(key)
    try:
        with p.open(encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:  # pragma: no cover - exercised through availability checks
        raise EvidenceUnavailable(f"{EVIDENCE_FILES[key]}: {exc}") from exc


def _jsonl(key: str) -> list[dict[str, Any]]:
    p = _path(key)
    try:
        with p.open(encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]
    except (OSError, json.JSONDecodeError) as exc:  # pragma: no cover
        raise EvidenceUnavailable(f"{EVIDENCE_FILES[key]}: {exc}") from exc


def _csv(key: str) -> list[dict[str, str]]:
    p = _path(key)
    try:
        with p.open(encoding="utf-8", newline="") as fh:
            return list(csv.DictReader(fh))
    except OSError as exc:  # pragma: no cover
        raise EvidenceUnavailable(f"{EVIDENCE_FILES[key]}: {exc}") from exc


def evidence_signature() -> tuple[tuple[str, int, int], ...]:
    """File version signature used to invalidate caches when committed evidence changes."""
    sig = []
    for rel in EVIDENCE_FILES.values():
        p = REPO_ROOT / rel
        try:
            st = p.stat()
            sig.append((rel, st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append((rel, -1, -1))
    return tuple(sig)


# Optional model-selection records (read when present; their absence never blocks the app).
SELECTION_FILES: dict[str, str] = {
    "challenger_rule": "docs/phase2_remediation/results/E2_E3_E5_challenger_rule.json",
    "champion_choices": "docs/phase2_remediation/results/E8_champion_choices.json",
}


def selection_records() -> dict[str, Any] | None:
    """The recorded champion choices per block and the challenger-rule results, exactly as committed, or None."""
    out: dict[str, Any] = {}
    for key, rel in SELECTION_FILES.items():
        try:
            with (REPO_ROOT / rel).open(encoding="utf-8") as fh:
                out[key] = json.load(fh)
        except (OSError, json.JSONDecodeError):
            return None
    out["source"] = ", ".join(SELECTION_FILES.values())
    return out


def missing_evidence_files() -> list[str]:
    return [rel for rel in EVIDENCE_FILES.values() if not (REPO_ROOT / rel).is_file()]


# ---- small helpers -------------------------------------------------------------------------------------------


def _strip_prefix(s: str, prefix: str) -> str:
    return s[len(prefix) :] if s.startswith(prefix) else s


def _case_parts(case_id: str) -> tuple[str, str, str]:
    """('FRN', product, location) from the case id; used only for display ordering when the card lacks it."""
    if case_id.startswith("FRN-"):
        _, s, p, _w = case_id.split("-")
        return "FRN", f"product_{p[1:]}", f"store_{s[1:]}"
    return "M5", case_id, ""


def _submission(sub: dict[str, Any]) -> Submission:
    return Submission(
        findings=tuple(
            SubmittedFinding(
                finding=f["finding"],
                assessment=f["assessment"],
                supporting_ids=tuple(f.get("supporting_evidence", [])),
                contradicting_ids=tuple(f.get("contradicting_evidence", [])),
            )
            for f in sub.get("findings", [])
        ),
        recommended_action=sub.get("recommended_action", ""),
        evidence_sufficient=sub.get("evidence_sufficient"),
        action_supporting_ids=tuple(sub.get("action_supporting_evidence", [])),
        action_contradicting_ids=tuple(sub.get("action_contradicting_evidence", [])),
        missing_information=tuple(sub.get("missing_information", [])),
        rationale=sub.get("rationale"),
    )


def _with_id(item: EvidenceItem, eid: str | None, basis: str) -> EvidenceItem:
    if eid is None:
        return item
    return EvidenceItem(**{**item.__dict__, "evidence_id": eid, "id_basis": basis})


def _assign_ids(items: list[EvidenceItem], ids: tuple[str, ...]) -> list[EvidenceItem]:
    """Card lines render one item per cited id, in order. Assign only when the counts agree exactly."""
    if len(items) != len(ids):
        return items
    return [_with_id(it, eid, "submission order") for it, eid in zip(items, ids, strict=True)]


@dataclass
class CaseCatalogue:
    """Every distinct evidence record rendered for one case across all recorded investigations."""

    by_text: dict[str, set[str]] = field(default_factory=dict)  # rendered text -> evidence ids seen with it
    items: dict[str, EvidenceItem] = field(default_factory=dict)  # rendered text -> item
    cited_by: dict[str, set[str]] = field(default_factory=dict)  # rendered text -> arms
    returned_by_tool: dict[str, str] = field(default_factory=dict)  # evidence id -> tool (from recorded traces)

    def add(self, item: EvidenceItem, arm: str) -> None:
        key = item.text
        self.items.setdefault(key, item)
        self.cited_by.setdefault(key, set()).add(arm)
        ids = self.by_text.setdefault(key, set())
        if item.evidence_id:
            ids.add(item.evidence_id)

    def unique_id(self, text: str) -> str | None:
        ids = self.by_text.get(text, set())
        return next(iter(ids)) if len(ids) == 1 else None

    def item_for_id(self, eid: str) -> EvidenceItem | None:
        for text, ids in self.by_text.items():
            if ids == {eid}:
                return _with_id(self.items[text], eid, self.items[text].id_basis or "identical record")
        return None

    def entries(self) -> list[tuple[EvidenceItem, str | None, list[str]]]:
        out = []
        for text, item in self.items.items():
            ids = self.by_text.get(text, set())
            eid = next(iter(ids)) if len(ids) == 1 else None
            out.append((item, eid, sorted(self.cited_by.get(text, set()))))
        return out


@dataclass(frozen=True)
class ArmMetrics:
    arm: str
    label: str
    model: str
    attempts: int
    accepted: int
    repaired: int
    rejected: int
    fallback_to_b: int
    acceptance_share: float
    cost_mean_usd: float | None
    latency_median_s: float | None
    latency_p95_s: float | None
    tool_calls_mean: float | None
    failure_kinds: dict[str, int]
    adjustment_review_share: float | None
    abstain_or_monitor_share: float | None
    paired_regret_vs_b: tuple[float, float, float, int] | None  # mean, lo, hi, n
    scope_note: str = ""


@dataclass(frozen=True)
class ForecastEvidence:
    run_id: str
    revision: str
    finished_utc: str
    evidence_class: str
    data_as_of: str
    series: int
    scored_cells: int
    horizon_weeks: int
    models: tuple[ModelResult, ...]
    by_horizon: dict[str, dict[str, float]]  # model -> {"h1": wape_pct, ...}
    blocks: dict[str, dict[str, float]]  # "champion"/"snaive" -> {block_start: wape_pct}
    coverage_pct: float
    coverage_below_pct: float | None
    coverage_above_pct: float | None
    pass_criteria: dict[str, bool]
    blocks_won: int
    blocks_total: int


@dataclass(frozen=True)
class BenchmarkPool:
    all_cases: int
    evaluation_pool: int
    strata: dict[str, int]
    dependence_control: str


class CommittedEvidenceProvider:
    """Read-only provider over the committed development evidence."""

    kind = "committed_evidence"

    def __init__(self) -> None:
        missing = missing_evidence_files()
        if missing:
            raise EvidenceUnavailable("Committed evidence files are missing: " + ", ".join(missing))
        self._forecast = self._load_forecast()
        self._pool, self._demo_series = self._load_pool()
        self._investigations, self._outcomes, self._questions, self._answers, self._catalogues = (
            self._load_investigations()
        )
        self._adopted: dict[tuple[str, str], str] = {}
        for r in _jsonl("pilot_progress"):
            oc = r.get("outcome") or {}
            if oc.get("adopted_alternative"):
                self._adopted[(r["case_id"], r["arm"])] = str(oc["adopted_alternative"])
        self._exceptions = self._build_exceptions()
        self._arm_metrics = self._load_arm_metrics()

    # ---- provider interface ------------------------------------------------------------------------------------

    def info(self) -> ProviderInfo:
        f = self._forecast
        return ProviderInfo(
            kind="committed_evidence",
            label="Committed demonstration evidence",
            location="docs/phase2_remediation, docs/phase3_remediation (this checkout)",
            run_id=f.run_id,
            source_commit=f.revision,
            generated_at=f.finished_utc,
            data_as_of=f.data_as_of,
            live_ai=False,
            notes=(
                "Backend planning export not found; showing genuine committed development evidence.",
                "Recorded AI investigations are replayed from stored artifacts; no AI service is called.",
            ),
        )

    def datasets(self) -> tuple[str, ...]:
        return ("M5", "FRN")

    def overview(self, dataset: str) -> Overview | None:
        f = self._forecast
        if dataset == "M5":
            champ = next(m for m in f.models if m.model == "champion")
            return Overview(
                dataset="M5",
                evaluation_class="Development backtest (rolling origin, 4 blocks); frozen test weeks spent, so not out-of-sample",
                model="Champion: forward per-segment selection among LightGBM, ETS and seasonal naive",
                wape_pct=champ.wape_pct,
                bias_pct=champ.bias_pct,
                coverage_pct=f.coverage_pct,
                series_count=f.series,
                forecast_horizon_weeks=f.horizon_weeks,
                eligible_exceptions=None,
                surfaced_exceptions=None,
                pending_decisions=None,
                published_status=None,
                warnings=(
                    "No completed planning cycle export is available; exceptions and decisions shown are demonstration cases.",
                ),
                data_as_of=f.data_as_of,
                source=f"{EVIDENCE_FILES['phase2_views']} (run {f.run_id})",
            )
        if dataset == "FRN":
            return Overview(
                dataset="FRN",
                evaluation_class="Investigation benchmark (training split only); not a forecast evaluation",
                model="Benchmark-supplied forecast; not an MFA model",
                wape_pct=None,
                bias_pct=None,
                coverage_pct=None,
                series_count=None,
                forecast_horizon_weeks=None,
                eligible_exceptions=self._pool.all_cases,
                surfaced_exceptions=None,
                pending_decisions=None,
                published_status=None,
                data_as_of=None,
                source=EVIDENCE_FILES["sampling_manifest"] + " (pool counts only)",
            )
        return None

    def forecast_evidence(self) -> ForecastEvidence:
        return self._forecast

    def benchmark_pool(self) -> BenchmarkPool:
        return self._pool

    def exceptions(self, dataset: str) -> list[ExceptionRecord]:
        return [e for e in self._exceptions if e.dataset == dataset]

    def all_exceptions(self) -> list[ExceptionRecord]:
        return list(self._exceptions)

    def investigations_for(self, exception_id: str) -> dict[str, Investigation]:
        return dict(self._investigations.get(exception_id, {}))

    def outcome_for(self, exception_id: str) -> Outcome | None:
        return self._outcomes.get(exception_id)

    def adopted_alternative(self, exception_id: str, arm: str) -> str | None:
        """Which simulated next-week option the investigator's recommended action corresponds to (recorded)."""
        if arm == "B":
            oc = self._outcomes.get(exception_id)
            return oc.adopted_alternative if oc else None
        return self._adopted.get((exception_id, arm))

    def question_for(self, exception_id: str) -> str | None:
        return self._questions.get(exception_id)

    def answer_evidence(self, exception_id: str) -> list[EvidenceItem]:
        return list(self._answers.get(exception_id, []))

    def catalogue(self, exception_id: str) -> CaseCatalogue:
        return self._catalogues.get(exception_id, CaseCatalogue())

    def forecast_history(self, dataset: str, product_id: str, location_id: str) -> None:
        """Series-level actual/forecast history is not part of the committed evidence."""
        return None

    def decisions(self) -> None:
        """No completed planning cycle export exists in the committed evidence."""
        return None

    def workbooks(self) -> list[Path]:
        return []

    def arm_metrics(self) -> dict[str, ArmMetrics]:
        return dict(self._arm_metrics)

    def demonstration_series(self) -> tuple[str, ...]:
        return self._demo_series

    # ---- loaders -----------------------------------------------------------------------------------------------

    def _load_forecast(self) -> ForecastEvidence:
        summ = _json("phase2_summary")
        man = _json("phase2_manifest")
        passc = _json("phase2_pass")
        views = _csv("phase2_views")
        intervals = _csv("phase2_intervals")
        models: list[ModelResult] = []
        by_h: dict[str, dict[str, float]] = {}
        for r in views:
            if r["target"] != "pos":
                continue
            m = r["model"]
            if r["dimension"] == "overall" and m in MODEL_LABELS:
                label, role = MODEL_LABELS[m]
                models.append(
                    ModelResult(
                        model=m,
                        label=label,
                        wape_pct=100 * float(r["wape"]),
                        bias_pct=100 * float(r["bias"]) if r["bias"] else None,
                        role=role,
                    )
                )
            if r["dimension"] == "horizon" and m in MODEL_LABELS:
                by_h.setdefault(m, {})[r["level"]] = 100 * float(r["wape"])
        cov = next(
            (x for x in intervals if x["model"] == "champion" and x["bounds"] == "calibrated" and x["dimension"] == "overall"),
            None,
        )
        horizons = sorted({h for d in by_h.values() for h in d}, key=lambda s: int(s[1:]))
        blocks = {
            "champion": {k: 100 * v for k, v in passc["block_wape_champion"].items()},
            "snaive": {k: 100 * v for k, v in passc["block_wape_snaive"].items()},
        }
        return ForecastEvidence(
            run_id=summ["run_id"],
            revision=man["git"]["revision"],
            finished_utc=man["finished_utc"],
            evidence_class=man.get("evidence_class", ""),
            data_as_of=summ["dev_window_meta"]["last_date_read"],
            series=int(summ["series"]),
            scored_cells=int(summ["scored_cells"]),
            horizon_weeks=len(horizons),
            models=tuple(sorted(models, key=lambda m: m.wape_pct)),
            by_horizon=by_h,
            blocks=blocks,
            coverage_pct=100 * float(passc["coverage_champion_interval"]),
            coverage_below_pct=100 * float(cov["under"]) if cov else None,
            coverage_above_pct=100 * float(cov["over"]) if cov else None,
            pass_criteria={
                "Beats seasonal naive": bool(passc["criterion_1_beats_snaive"]),
                "Beats the historical-rule planner benchmark": bool(passc["criterion_2_beats_planner_proxy_i0"]),
                "Wins a majority of development blocks": bool(passc["criterion_3_majority_of_blocks"]),
            },
            blocks_won=int(passc["blocks_won_vs_snaive"]),
            blocks_total=int(passc["blocks"]),
        )

    def _load_pool(self) -> tuple[BenchmarkPool, tuple[str, ...]]:
        raw = _json("sampling_manifest")
        # Aggregate fields only. Sample memberships are deliberately not retained.
        pool = BenchmarkPool(
            all_cases=int(raw["pool_counts"]["all_cases"]),
            evaluation_pool=int(raw["pool_counts"]["evaluation_weeks_7_8_after_grouping_and_exclusion"]),
            strata={k: int(v) for k, v in raw["evaluation_pool_strata"].items()},
            dependence_control=str(raw.get("dependence_control", "")),
        )
        demo = tuple(str(s) for s in raw["development_demonstration_series"])
        del raw
        return pool, demo

    def _load_investigations(
        self,
    ) -> tuple[
        dict[str, dict[str, Investigation]],
        dict[str, Outcome],
        dict[str, str],
        dict[str, list[EvidenceItem]],
        dict[str, CaseCatalogue],
    ]:
        worked = _json("worked_examples")
        demos = _json("demo_examples")
        pilot = _jsonl("pilot_progress")
        pilot_by = {(r["case_id"], r["arm"]): r for r in pilot}

        invs: dict[str, dict[str, Investigation]] = {}
        outcomes: dict[str, Outcome] = {}
        questions: dict[str, str] = {}
        answers: dict[str, list[EvidenceItem]] = {}
        cats: dict[str, CaseCatalogue] = {}

        from adapters.card_parser import parse_item  # local import keeps module import order simple

        # 1) Evidence with recorded ids: worked-example answer evidence, and AI submissions mapped by order.
        for x in worked:
            cid = x["case_id"]
            cat = cats.setdefault(cid, CaseCatalogue())
            questions[cid] = x["question"]
            ans: list[EvidenceItem] = []
            for line in x.get("answer_evidence", []):
                eid, rest = line.split(" ", 1)
                cls, text = rest.split("] ", 1)
                cls = cls.strip("[").replace("_", " ")
                it = _with_id(parse_item(text, cls), eid, "recorded")
                ans.append(it)
                cat.add(it, "answer evidence")
            answers[cid] = ans
            rep = x["arms"]["B"].get("replay") or {}
            if rep.get("available"):
                outcomes[cid] = Outcome(
                    label=rep.get("label", "OBSERVED OUTCOME"),
                    observed_sales=rep.get("observed_sales"),
                    outcome_oos_share=rep.get("outcome_oos_share"),
                    censored=rep.get("censored"),
                    forecasts={k: float(v) for k, v in rep.get("forecasts", {}).items()},
                    abs_errors={k: float(v) for k, v in rep.get("abs_errors", {}).items()},
                    adopted_alternative=rep.get("adopted_alternative"),
                )

        parsed_ai: dict[tuple[str, str], tuple[ParsedCard, dict[str, Any], dict[str, Any]]] = {}
        for d in demos:
            key = (d["case_id"], d["arm"])
            p = pilot_by.get(key)
            if p is None:
                continue
            card = parse_card(p["card_markdown"])
            parsed_ai[key] = (card, d, p)
            cat = cats.setdefault(d["case_id"], CaseCatalogue())
            for step in d.get("steps", []):
                for eid in step.get("evidence_ids", []):
                    cat.returned_by_tool.setdefault(eid, step["tool"])
            if d["verification"] in ("accepted", "repaired"):
                sub = _submission(d["submission"])
                for (_cls, _f, items), sf in zip(card.explanations, sub.findings, strict=False):
                    for it in _assign_ids(items, sf.supporting_ids):
                        cat.add(it, d["arm"])
                with_contra = [sf for sf in sub.findings if sf.contradicting_ids]
                for (_fname, items), sf in zip([a for a in card.against if a[0] != "the action"], with_contra, strict=False):
                    for it in _assign_ids(items, sf.contradicting_ids):
                        cat.add(it, d["arm"])
                for it in _assign_ids(action_contradicting(card), sub.action_contradicting_ids):
                    cat.add(it, d["arm"])

        # 2) Arm B (and A) worked-example cards: no ids recorded; attach an id only when the identical rendered
        #    record was cited with exactly one id elsewhere for the same case.
        for x in worked:
            cid = x["case_id"]
            cat = cats[cid]
            for arm in ("A", "B"):
                card = parse_card(x["arms"][arm]["card_markdown"])
                for _cls, _f, items in card.explanations:
                    for it in items:
                        cat.add(it, arm)
                for _f, items in card.against:
                    for it in items:
                        cat.add(it, arm)
                for fct in card.facts:
                    if fct.item:
                        cat.add(fct.item, arm)
            b = x["arms"]["B"]
            card_b = parse_card(b["card_markdown"])
            inv_b = self._from_card(
                card_b,
                exception_id=cid,
                arm="B",
                model=None,
                verification_status=b.get("verification", "accepted"),
                source_type="deterministic",
                cat=cat,
                provenance=f"{EVIDENCE_FILES['worked_examples']} (arm B v{ARM_B_VERSION}, deterministic, no AI)",
                evidence_sufficient=b.get("evidence_sufficient"),
                action_code=b.get("recommended_action"),
            )
            invs.setdefault(cid, {})["B"] = inv_b

        # 3) Recorded Claude investigations (pilot 1 of the corrected configuration, development cases only).
        for (cid, arm), (card, d, p) in parsed_ai.items():
            cat = cats[cid]
            for fct in card.facts:
                if fct.item:
                    cat.add(fct.item, arm)
            steps = tuple(
                ToolStep(
                    ts_utc=s.get("ts_utc"),
                    round=s.get("round"),
                    tool=s.get("tool", ""),
                    status=s.get("status", ""),
                    params=dict(s.get("params", {})),
                    evidence_ids=tuple(s.get("evidence_ids", [])),
                    kind=s.get("kind"),
                )
                for s in d.get("steps", [])
            )
            served = d.get("served_models") or []
            model = served[0] if served else d.get("model_requested")
            sub = _submission(d["submission"])
            common = dict(
                exception_id=cid,
                arm=arm,
                cat=cat,
                tool_trace=steps,
                prompt_version=d.get("prompt_version"),
                started_utc=d.get("started_utc"),
                cost_usd=d.get("cost_usd"),
                latency_s=d.get("latency_s"),
                verification_failures=tuple(d.get("verification_failures", [])),
            )
            if d["verification"] in ("accepted", "repaired"):
                inv = self._from_card(
                    card,
                    model=model,
                    verification_status=d["verification"],
                    source_type="recorded_ai",
                    submission=sub,
                    provenance=f"{EVIDENCE_FILES['demo_examples']} and {EVIDENCE_FILES['pilot_progress']}",
                    evidence_sufficient=sub.evidence_sufficient,
                    action_code=sub.recommended_action,
                    **common,  # type: ignore[arg-type]
                )
            else:
                inv = self._from_card(
                    card,
                    model=model,
                    verification_status="rejected",
                    source_type="recorded_fallback",
                    rejected_submission=sub,
                    fallback_card_arm="B",
                    provenance=(
                        f"{EVIDENCE_FILES['pilot_progress']} (card shown to the planner: arm B deterministic fallback)"
                    ),
                    evidence_sufficient=None,
                    action_code=None,
                    **common,  # type: ignore[arg-type]
                )
            invs.setdefault(cid, {})[arm] = inv
        return invs, outcomes, questions, answers, cats

    def _from_card(
        self,
        card: ParsedCard,
        *,
        exception_id: str,
        arm: str,
        model: str | None,
        verification_status: str,
        source_type: str,
        cat: CaseCatalogue,
        provenance: str,
        evidence_sufficient: bool | None,
        action_code: str | None,
        submission: Submission | None = None,
        rejected_submission: Submission | None = None,
        fallback_card_arm: str | None = None,
        tool_trace: tuple[ToolStep, ...] = (),
        prompt_version: str | None = None,
        started_utc: str | None = None,
        cost_usd: float | None = None,
        latency_s: float | None = None,
        verification_failures: tuple[str, ...] = (),
    ) -> Investigation:
        def ided(it: EvidenceItem) -> EvidenceItem:
            if it.evidence_id:
                return it
            eid = cat.unique_id(it.text)
            return _with_id(it, eid, "identical record") if eid else it

        findings = findings_from_card(card)
        if submission is not None:
            mapped: list[Finding] = []
            contra_map = {
                sf.finding.replace("_", " "): sf.contradicting_ids for sf in submission.findings if sf.contradicting_ids
            }
            for f, sf in zip(findings, submission.findings, strict=False):
                sup = _assign_ids(list(f.supporting), sf.supporting_ids)
                con = _assign_ids(list(f.contradicting), contra_map.get(f.label, ()))
                mapped.append(Finding(f.label, f.assessment, tuple(sup), tuple(con)))
            findings = mapped
            act_contra = _assign_ids(action_contradicting(card), submission.action_contradicting_ids)
        else:
            act_contra = action_contradicting(card)
        findings = [
            Finding(
                f.label,
                f.assessment,
                tuple(ided(i) for i in f.supporting),
                tuple(ided(i) for i in f.contradicting),
            )
            for f in findings
        ]
        facts = tuple(Fact(x.label, x.statement_class, ided(x.item) if x.item else None) for x in card.facts)
        reco = card.recommendation or Recommendation(label="not recorded")
        reco = Recommendation(
            label=reco.label,
            action_code=action_code,
            owner=reco.owner,
            approval_required=reco.approval_required,
            review=reco.review,
            changes_if=reco.changes_if,
            evidence_sufficient=evidence_sufficient,
        )
        ds, prod_fallback, loc_fallback = _case_parts(exception_id)
        return Investigation(
            investigation_id=f"INV-{arm}-{exception_id}",
            exception_id=exception_id,
            dataset=ds,
            product_id=card.product or prod_fallback,
            location_id=card.location or loc_fallback,
            period=card.period,
            arm=arm,
            model=model,
            verification_status=verification_status,
            source_type=source_type,
            facts=facts,
            findings=tuple(findings),
            action_contradicting=tuple(ided(i) for i in act_contra),
            action_supporting_ids=submission.action_supporting_ids if submission else (),
            missing_information=tuple(card.missing),
            recommendation=reco,
            alternatives=tuple(card.alternatives),
            tool_trace=tool_trace,
            investigated_on=card.investigated_on,
            exception_codes=card.exception_codes,
            priority=card.priority,
            priority_basis=card.priority_basis,
            notice=card.notice,
            rationale=(submission.rationale if submission else card.rationale) if source_type != "recorded_fallback" else None,
            verification_failures=verification_failures,
            prompt_version=prompt_version,
            started_utc=started_utc,
            cost_usd=cost_usd,
            latency_s=latency_s,
            rejected_submission=rejected_submission,
            submission=submission,
            fallback_card_arm=fallback_card_arm,
            group_note=card.group_note,
            provenance=provenance,
        )

    def _build_exceptions(self) -> list[ExceptionRecord]:
        out: list[ExceptionRecord] = []
        titles = {cid: (title, i) for i, (cid, title, _arm) in enumerate(SCENARIOS)}
        for cid, arms in self._investigations.items():
            b = arms.get("B")
            if b is None:
                continue
            facts = {f.label: f.item for f in b.facts}

            def val(label: str) -> float | None:
                it = facts.get(label)
                return it.value if it and it.available else None

            exposure = None
            if b.dataset == "M5":
                exp_item = next(
                    (i for i in self._answers.get(cid, []) if i.metric == "uncertainty exposure usd" and i.available),
                    None,
                )
                exposure = exp_item.value if exp_item else None
            out.append(
                ExceptionRecord(
                    exception_id=cid,
                    dataset=b.dataset,
                    product_id=b.product_id,
                    location_id=b.location_id,
                    period=b.period,
                    actual=val("Observed sales"),
                    forecast=val("Eligible forecast"),
                    deviation_pct=val("Forecast deviation"),
                    priority=b.priority,
                    severity=None,
                    status="Investigated (recorded)",
                    investigation_id=b.investigation_id,
                    exposure_usd=exposure,
                    exception_codes=b.exception_codes,
                    availability_change_pts=val("Availability change"),
                    recommended_next_step=b.recommendation.label,
                    ai_verification={a: inv.verification_status for a, inv in arms.items() if a in ("C", "D")},
                    scenario=titles.get(cid, ("", 99))[0] or None,
                    priority_basis=b.priority_basis,
                )
            )
        order = {cid: i for i, (cid, _t, _a) in enumerate(SCENARIOS)}
        return sorted(out, key=lambda e: order.get(e.exception_id, 99))

    def _load_arm_metrics(self) -> dict[str, ArmMetrics]:
        tech = _json("fix1_technical")["arms"]
        scores = _json("fix1_scores")["arms"]
        det_raw = _json("deterministic_arms")
        det = {a: det_raw["arms"][a] for a in ("A", "B")}  # aggregate fields only
        det_regret = det_raw.get("paired_regret_A_minus_B", {})
        del det_raw
        out: dict[str, ArmMetrics] = {}
        for arm, version in (("A", "1.0"), ("B", ARM_B_VERSION)):
            d = det[arm]
            v = d.get("verification", {})
            reg = (
                (float(det_regret["mean"]), float(det_regret["ci95"][0]), float(det_regret["ci95"][1]), int(det_regret["n"]))
                if arm == "A" and det_regret
                else None
            )
            out[arm] = ArmMetrics(
                arm=arm,
                label=f"Deterministic rules v{version}",
                model="none (deterministic code)",
                attempts=int(d["raw_outputs"]),
                accepted=int(v.get("accepted", 0)),
                repaired=int(v.get("repaired", 0)),
                rejected=int(v.get("rejected", 0)),
                fallback_to_b=0,
                acceptance_share=float(d["acceptance_rate"]),
                cost_mean_usd=0.0,
                latency_median_s=None,
                latency_p95_s=None,
                tool_calls_mean=None,
                failure_kinds={},
                adjustment_review_share=float(d["adjustment_review_share"]),
                abstain_or_monitor_share=float(d["abstain_or_monitor_share"]),
                paired_regret_vs_b=reg,
            )
        for arm in ("C", "D"):
            t = tech[arm]
            s = scores[arm]
            raw_ai = s.get("raw_ai_only", {})
            pr = s.get("paired_regret_minus_B")
            out[arm] = ArmMetrics(
                arm=arm,
                label="Fixed-context Claude" if arm == "C" else "Tool-using Claude (experimental)",
                model=", ".join(sorted(s.get("served_models", {}).keys())),
                attempts=int(t["attempts"]),
                accepted=int(t["accepted"]),
                repaired=int(t["repaired"]),
                rejected=int(t["rejected"]),
                fallback_to_b=int(t["fallback_to_B"]),
                acceptance_share=float(t["acceptance_share_of_attempts"]),
                cost_mean_usd=float(t["cost_usd"]["mean"]),
                latency_median_s=float(t["latency_s"]["median"]),
                latency_p95_s=float(t["latency_s"]["p95"]),
                tool_calls_mean=float(t["tool_calls_mean"]),
                failure_kinds={k: int(v) for k, v in t.get("verification_failure_kinds", {}).items()},
                adjustment_review_share=raw_ai.get("adjustment_review_share"),
                abstain_or_monitor_share=raw_ai.get("abstain_or_monitor_share"),
                paired_regret_vs_b=(float(pr["mean"]), float(pr["ci95"][0]), float(pr["ci95"][1]), int(pr["n"]))
                if pr
                else None,
                scope_note="Decision shares are raw AI outputs that passed verification; regret is after fallback.",
            )
        return out
