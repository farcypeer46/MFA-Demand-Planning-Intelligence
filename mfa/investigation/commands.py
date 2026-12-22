"""CLI commands for the Phase 3 investigation workflow (wired in mfa/cli.py). Offline by default; the live command
refuses to run without the registered authorization (config flag + explicit confirmation)."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

from mfa.log import get_logger

log = get_logger(__name__)
OUT_DIR = "docs/phase3_remediation"
MANIFEST = f"{OUT_DIR}/sampling_manifest.json"


def _det_file(out: str) -> str:
    """Arm A and B results of a registered correction, next to its live folders. Written once, by its scoring run."""
    return f"{Path(out).parent}/deterministic_arms_results.json"


def _say(obj: Any) -> None:
    """Investigation commands are interactive: their result is printed (the console is quiet by default)."""
    from mfa import console

    if console._out is None:
        console.enable()
    console.say(json.dumps(obj, indent=1, default=str) if not isinstance(obj, str) else obj)


def cmd_frn_build(a: argparse.Namespace) -> int:
    from mfa.investigation.frn_build import build_frn_database
    from mfa.investigation.settings import default_settings

    info = build_frn_database(default_settings())
    _say(
        {k: info[k] for k in ("database", "dataset", "revision", "split")} | {"rows": info["quality"]["rows"]}
    )
    return 0


def cmd_m5_investigation_build(a: argparse.Namespace) -> int:
    from mfa.investigation.m5_build import build_m5_database
    from mfa.investigation.settings import default_settings

    _say(build_m5_database(default_settings()))
    return 0


def _committed_clean(root: Path, rel: str) -> bool:
    tracked = (
        subprocess.run(["git", "ls-files", "--error-unmatch", rel], cwd=root, capture_output=True).returncode
        == 0
    )
    clean = subprocess.run(["git", "diff", "--quiet", "HEAD", "--", rel], cwd=root).returncode == 0
    return tracked and clean


def cmd_investigation_sample(a: argparse.Namespace) -> int:
    """Detect FRN exceptions and write the registered sampling manifest (commit it before scoring)."""
    from mfa.investigation import runner as rn
    from mfa.investigation.settings import default_settings
    from mfa.investigation.tools import frn_open
    from mfa.model_validation.eval_investigation import build_sampling_manifest
    from mfa.run import atomic_write_json, git_state, sha256_file

    s = default_settings()
    con = frn_open(s)
    cases = rn.detect_frn_cases(con, s)
    g = git_state(s.root)
    m = build_sampling_manifest(
        cases,
        s,
        data_sha256=s.frn.train_sha256,
        commit=str(g["revision"]),
        database_sha256=sha256_file(s.path(s.frn.database)),
    )
    m["working_tree_dirty_paths"] = g["dirty_paths"]
    s.path(MANIFEST).parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(s.path(MANIFEST), m)
    _say(
        {
            "manifest": MANIFEST,
            "human": m["human_sample_size"],
            "live": m["live_ai_sample_size"],
            "shortfall": m["human_shortfall_by_stratum"],
        }
    )
    return 0


def cmd_investigation_score(a: argparse.Namespace) -> int:
    """Deterministic arms A/B + sealed replay + dry-run costs + human workbook, on the committed manifest. Runs the
    historical ruleset, so the committed v1 results keep reproducing."""
    from mfa.investigation import runner as rn
    from mfa.investigation.rulesets import is_corrected
    from mfa.investigation.tools import frn_open
    from mfa.model_validation import eval_investigation as ev_mod
    from mfa.run import atomic_write_json

    _base, s, out = _exp_paths(a.experiment)
    if not _committed_clean(s.root, MANIFEST):
        _say(f"refusing to score: {MANIFEST} must be committed and unchanged before any arm is scored (15.4)")
        return 2
    m = json.loads(s.path(MANIFEST).read_text())
    if is_corrected(s.ruleset):
        e = _base.experiments.get(a.experiment)
        if e is None or e.purpose != "registered" or not _pilot_passed(_base, a.experiment):
            _say("NOT RUN: the corrected arms are scored only as part of a registered run whose pilot passed")
            return 3
        det = _det_file(out)
        if s.path(det).exists():
            _say(f"NOT RUN: {det} already exists; it is written once")
            return 3
        res = ev_mod.score_deterministic(frn_open(s), s, rn.load_frn_cases(s), m)
        s.path(det).parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(s.path(det), res)
        _say({k: v["verification"] for k, v in res["arms"].items()})
        return 0
    con = frn_open(s)
    cases = rn.load_frn_cases(s)
    res = ev_mod.score_deterministic(con, s, cases, m)
    atomic_write_json(s.path(f"{OUT_DIR}/deterministic_arms_results.json"), res)
    dry = ev_mod.dry_run_costs(con, s, cases, m)
    atomic_write_json(s.path(f"{OUT_DIR}/dry_run_costs.json"), dry)
    hw = ev_mod.human_workbook(
        con, s, cases, m, s.path(f"{OUT_DIR}/human_eval/MFA_Investigation_Human_Annotation.xlsx")
    )
    _say(
        {
            "arms": {
                k: {
                    kk: v[kk]
                    for kk in (
                        "verification",
                        "required_evidence_retrieval",
                        "mean_intervention_regret_uncensored",
                    )
                }
                for k, v in res["arms"].items()
            },
            "dry_run": dry["registered_model_rule"],
            "live_estimate": dry["live_run_estimate"],
            "human_workbook": hw,
        }
    )
    return 0


def cmd_investigate(a: argparse.Namespace) -> int:
    """One deterministic investigation (arm A or B) for an FRN store/product/week or an M5 case id; prints the card."""
    from mfa.investigation import runner as rn
    from mfa.investigation.cards import render_markdown
    from mfa.investigation.settings import default_settings

    s = default_settings()
    if a.m5_case:
        from mfa.investigation.tools_m5 import detect_m5, m5_case, m5_open

        con = m5_open(s)
        d = detect_m5(con, s, (232, 260))
        case = m5_case(d[d.case_id == a.m5_case].iloc[0]) if a.m5_case != "top" else m5_case(d.iloc[0])
    else:
        from mfa.investigation.tools import frn_open

        con = frn_open(s)
        case = rn.find_case(rn.load_frn_cases(s), a.store, a.product, a.week)
    r = rn.run_deterministic(con, s, case, a.arm, reveal=False)
    if r.card is None or r.report is None:
        _say({"status": "rejected", "failures": [f.kind for f in r.report.failures] if r.report else []})
        return 1
    _say(render_markdown(r.card, r.report.accepted.rationale if r.report.accepted else ""))
    return 0


def _exp_paths(experiment: str) -> tuple[Any, Any, str]:
    """(base settings, experiment settings, output folder). v1 = the original registered run and its folder."""
    from mfa.investigation.settings import default_settings, settings_for

    base = default_settings()
    s = settings_for(base, experiment)
    out = OUT_DIR if experiment == "v1" else base.experiments[experiment].output_dir
    return base, s, out


def _config_change_is_flag_only(root: Path) -> bool:
    """During a live session the only allowed config change is the temporarily enabled live-call flag."""
    diff = subprocess.run(
        ["git", "diff", "-U0", "HEAD", "--", "config/investigation.yaml"],
        cwd=root,
        capture_output=True,
        text=True,
    ).stdout
    changed = [
        ln
        for ln in diff.splitlines()
        if ln[:1] in "+-" and not ln.startswith(("+++", "---")) and ln[1:].strip()
    ]
    return all("live_calls_authorized:" in ln for ln in changed)


def _code_is_committed(root: Path) -> bool:
    """No uncommitted change under mfa/ or tests/ or in the prompts (a registered re-run needs a clean revision)."""
    return subprocess.run(["git", "diff", "--quiet", "HEAD", "--", "mfa", "tests"], cwd=root).returncode == 0


def _pilot_passed(base: Any, experiment: str) -> Path | None:
    """The pilot score file of a registered experiment if that pilot met every registered criterion, else None."""
    e = base.experiments[experiment]
    if not e.requires_pilot:
        return None
    p: Path = base.path(f"{base.experiments[e.requires_pilot].output_dir}/pilot_scores.json")
    ok = p.exists() and json.loads(p.read_text())["criteria"]["passes_without_budget_or_isolation_violation"]
    return p if ok else None


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _live_session(
    a: argparse.Namespace, experiment: str, ids: list[str], out: str, label: str, extra_meta: dict[str, Any]
) -> tuple[int, dict[tuple[str, str], dict[str, Any]], Any]:
    """One live session of an experiment (arms C and D on `ids`). Budget: every round reserves atomically against the
    lowest of the global limit (hard stop - reserve), the experiment ceiling (ledger before + increment) and, for a
    registered correction, the absolute authorization ceiling. Pairs already recorded are never re-run."""
    import datetime as dt

    from mfa.ai_agents.budget import BudgetGuard
    from mfa.ai_agents.llm import Ledger
    from mfa.investigation import runner as rn
    from mfa.investigation.agent import InvestigationAgent, LiveCallsNotAuthorized
    from mfa.investigation.cards import render_markdown
    from mfa.investigation.tools import frn_open
    from mfa.model_validation import eval_investigation as ev_mod
    from mfa.run import atomic_write_json, git_state

    base, s, _ = _exp_paths(experiment)
    chosen = json.loads(s.path(f"{OUT_DIR}/dry_run_costs.json").read_text())["model_for_live_comparison"]
    if a.model and a.model != chosen:
        _say(f"NOT RUN: --model {a.model} differs from the registered dry-run choice {chosen} (section 15.3)")
        return 3, {}, None
    ledger = Ledger(s.path("reports/MFA_LLM_Cost_Ledger.csv"))
    meta_path = s.path(f"{out}/live_ai_run_meta.json")
    progress = s.path(f"{out}/live_ai_progress.jsonl")
    auth_ceiling = (
        base.experiments[experiment].authorization_ceiling_usd if experiment != "v1" else float("inf")
    )
    if meta_path.exists():
        meta = json.loads(meta_path.read_text())
        if abs(float(meta["authorized_increment_usd"]) - a.max_spend_usd) > 1e-9 or meta["model"] != chosen:
            _say("NOT RUN: a started experiment must resume with the same increment and model")
            return 3, {}, None
    else:
        spent0 = ledger.total()
        prompts = {
            "D": s.path(f"mfa/ai_agents/prompts/investigation/{s.agent.prompt_version}.md"),
            "C": s.path(
                f"mfa/ai_agents/prompts/investigation_fixed_context/{s.agent.fixed_context_prompt_version}.md"
            ),
        }
        meta = {
            "label": label,
            "experiment_id": experiment,
            "started_utc": dt.datetime.now(dt.UTC).isoformat(),
            "model": chosen,
            "effort": s.agent.effort,
            "prompt_versions": {"D": s.agent.prompt_version, "C": s.agent.fixed_context_prompt_version},
            "prompt_file_sha256": {k: _sha(v) for k, v in prompts.items()},
            "agent_bounds": s.agent.model_dump(exclude={"live_calls_authorized"}),
            "manifest_sha256": _sha(s.path(MANIFEST)),
            "ledger_total_before_usd": spent0,
            "authorized_increment_usd": a.max_spend_usd,
            "ceiling_usd": min(spent0 + a.max_spend_usd, auth_ceiling),
            "authorization_ceiling_usd": None if experiment == "v1" else auth_ceiling,
            "global_limit_usd": s.budget.hard_stop_usd - s.budget.emergency_margin_usd,
            "git_state_at_start": git_state(s.root),
            "sessions": [],
            **extra_meta,
        }
    ceiling = min(float(meta["ceiling_usd"]), s.budget.hard_stop_usd - s.budget.emergency_margin_usd)
    guard = BudgetGuard(
        ledger,
        s.budget.hard_stop_usd,
        s.budget.emergency_margin_usd,
        s.path(s.budget.reservations_file),
        s.path(s.budget.lock_file),
        ceiling_usd=ceiling,
    )
    st = guard.status()
    _say(
        f"{experiment}: {len(ids)} cases x arms C and D on {chosen}; ledger ${st['spent_usd']:.4f}; open reservations "
        f"${st['reserved_usd']:.4f}; ceiling ${ceiling:.4f}; available ${st['available_usd']:.4f}"
    )
    if st["reserved_usd"] > 0:
        _say("NOT RUN: open budget reservations exist; resolve them first")
        return 3, {}, None
    try:
        agent = InvestigationAgent(s, ledger, guard, live=True, confirm_live=a.confirm_live, model=chosen)
    except LiveCallsNotAuthorized as e:
        _say(f"NOT RUN: {e}")
        return 3, {}, None
    try:  # model availability (no tokens are billed by this endpoint)
        info = agent.client.models.retrieve(chosen)
        meta.setdefault(
            "model_check",
            {"id": str(getattr(info, "id", chosen)), "checked_utc": dt.datetime.now(dt.UTC).isoformat()},
        )
    except Exception as e:
        _say(f"NOT RUN: registered model {chosen} is not available ({type(e).__name__})")
        return 3, {}, None
    con = frn_open(s)
    cases = rn.load_frn_cases(s)
    todo = ids[: a.limit] if a.limit else ids
    session = {
        "started_utc": dt.datetime.now(dt.UTC).isoformat(),
        "limit": a.limit,
        "git_state": git_state(s.root),
    }
    meta["sessions"].append(session)
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(meta_path, meta)
    _done, state = ev_mod.run_live_pairs(
        con, s, cases, todo, agent, progress, render_markdown, reveal=extra_meta.get("reveal_outcomes", True)
    )
    allp = ev_mod.load_progress(progress)
    session.update(
        ended_utc=dt.datetime.now(dt.UTC).isoformat(),
        state=state,
        pairs_recorded_total=len(allp),
        ledger_total_after_usd=ledger.total(),
        possibly_billed_without_usage_report_usd=guard.written_off,
    )
    meta["experiment_spend_usd"] = ledger.total() - float(meta["ledger_total_before_usd"])
    atomic_write_json(meta_path, meta)
    _say(
        {
            "state": state,
            "pairs_recorded": f"{len(allp)} of {2 * len(ids)}",
            "experiment_spend_usd": round(meta["experiment_spend_usd"], 6),
            "statuses": dict(Counter(r["status"] for r in allp.values())),
            "verification": dict(Counter(str(r["verification"]) for r in allp.values())),
        }
    )
    return (0 if state == "complete" else 4), allp, s


def cmd_investigation_preflight(a: argparse.Namespace) -> int:
    """One minimal request per arm: does the API accept this experiment's prompts and combined tool schemas? Counted
    against the same authorization. Writes preflight.json next to the pilot; the pilot refuses to start without it."""
    from mfa.ai_agents.budget import BudgetGuard
    from mfa.ai_agents.llm import Ledger
    from mfa.investigation.agent import InvestigationAgent, LiveCallsNotAuthorized
    from mfa.investigation.tools import FRN_TOOLS
    from mfa.run import atomic_write_json

    base, s, out = _exp_paths(a.experiment)
    path = s.path(f"{out}/preflight.json")
    if path.exists():
        _say(f"NOT RUN: {path.name} already exists; the preflight is done once")
        return 3
    ledger = Ledger(s.path("reports/MFA_LLM_Cost_Ledger.csv"))
    b = s.budget
    guard = BudgetGuard(
        ledger,
        b.hard_stop_usd,
        b.emergency_margin_usd,
        s.path(b.reservations_file),
        s.path(b.lock_file),
        ceiling_usd=min(
            base.experiments[a.experiment].authorization_ceiling_usd, b.hard_stop_usd - b.emergency_margin_usd
        ),
    )
    model = json.loads(s.path(f"{OUT_DIR}/dry_run_costs.json").read_text())["model_for_live_comparison"]
    before = ledger.total()
    try:
        agent = InvestigationAgent(s, ledger, guard, live=True, confirm_live=a.confirm_live, model=model)
    except LiveCallsNotAuthorized as e:
        _say(f"NOT RUN: {e}")
        return 3
    arms = agent.preflight(FRN_TOOLS)
    ok = all(x["accepted"] for x in arms.values())
    res = {"experiment_id": a.experiment, "model": model, "accepted": ok, "arms": arms}
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, res | {"cost_usd": ledger.total() - before})
    _say(res)
    return 0 if ok else 4


def cmd_investigation_live(a: argparse.Namespace) -> int:
    """Arms C and D on the registered live sample (R is scored from B and D). Refused unless config authorizes live
    calls AND --confirm-live is given AND --max-spend-usd sets the authorized increment. `--experiment v1` is the
    original registered run (already complete, so refused); a registered technical correction runs only after its
    pilot passed, from a committed code revision, with its own folder, ids and duplicate-run protection."""
    from mfa.run import atomic_write_json

    exp = a.experiment
    try:
        base, s, out = _exp_paths(exp)
    except KeyError as err:
        _say(f"NOT RUN: {err}")
        return 3
    if not _committed_clean(s.root, MANIFEST):
        _say(f"NOT RUN: {MANIFEST} must be committed and unchanged")
        return 3
    if s.path(f"{out}/live_ai_results.json").exists():
        _say(f"NOT RUN: live results for {exp} already exist; a registered live run happens once")
        return 3
    if not a.max_spend_usd or a.max_spend_usd <= 0:
        _say("NOT RUN: --max-spend-usd (the authorized increment) is required")
        return 3
    if not s.path(f"{OUT_DIR}/dry_run_costs.json").exists():
        _say("NOT RUN: run investigation-score first (the dry-run model rule decides the model)")
        return 3
    extra: dict[str, Any] = {}
    if exp != "v1":
        e = base.experiments[exp]
        if e.purpose != "registered":
            _say(f"NOT RUN: {exp} is a {e.purpose} experiment; use investigation-pilot")
            return 3
        pilot = _pilot_passed(base, exp)
        if pilot is None:
            _say(f"NOT RUN: the technical pilot {e.requires_pilot or '(none)'} has not passed")
            return 3
        if not (_code_is_committed(s.root) and _config_change_is_flag_only(s.root)):
            _say(
                "NOT RUN: a registered re-run needs committed code and an unchanged config apart from the live flag"
            )
            return 3
        extra = {
            "description": "technical re-evaluation on previously attempted cases (not an unseen sample)",
            "requires_pilot": e.requires_pilot,
            "pilot_scores_sha256": _sha(pilot),
        }
    label = (
        "Phase 3 registered live evaluation (eval plan v2.5 section 15)"
        if exp == "v1"
        else f"Phase 3 {base.experiments[exp].label}"
    )
    m = json.loads(s.path(MANIFEST).read_text())
    ids = [x["case_id"] for x in m["live_ai_sample"]]
    code, allp, _s = _live_session(a, exp, ids, out, label, extra)
    if code in (0, 4) and len(allp) == 2 * len(ids):
        atomic_write_json(
            s.path(f"{out}/live_ai_results.json"), [allp[(c, arm)] for c in ids for arm in ("C", "D")]
        )
    return code


def cmd_investigation_pilot(a: argparse.Namespace) -> int:
    """Technical pilot of a registered correction on development cases only (arms C and D). Refuses any case in the
    human or live sample, any case outside the development series, and a pilot that has already finished."""
    from mfa.investigation.rulesets import HISTORICAL_RULESET
    from mfa.model_validation import eval_investigation as ev_mod
    from mfa.run import atomic_write_json

    exp = a.experiment
    try:
        base, s, out = _exp_paths(exp)
    except KeyError as err:
        _say(f"NOT RUN: {err}")
        return 3
    e = base.experiments[exp] if exp != "v1" else None
    if e is None or e.purpose != "pilot":
        _say(f"NOT RUN: {exp} is not a registered pilot experiment")
        return 3
    if s.path(f"{out}/pilot_scores.json").exists():
        _say(f"NOT RUN: pilot {exp} already finished; it is not repeated")
        return 3
    if not a.max_spend_usd or a.max_spend_usd <= 0:
        _say("NOT RUN: --max-spend-usd (the authorized increment) is required")
        return 3
    if s.agent.prompt_version not in ("v1", "v2", "v3"):  # required from fix3 on
        pre = s.path(f"{out}/preflight.json")
        if not pre.exists() or not json.loads(pre.read_text())["accepted"]:
            _say("NOT RUN: the schema preflight has not passed; run investigation-preflight first")
            return 3
    m = json.loads(s.path(MANIFEST).read_text())
    protected = {x["case_id"] for x in m["human_sample"]} | {x["case_id"] for x in m["live_ai_sample"]}
    dev_series = {f"FRN-S{x}-P{y}" for x, y in s.sampling.development_series}
    lo, hi = s.sampling.debug_weeks  # section 15.4: these weeks are for development and prompt checks
    bad = [
        c
        for c in e.cases
        if c in protected or not (c.rsplit("-W", 1)[0] in dev_series or lo <= int(c.rsplit("-W", 1)[1]) <= hi)
    ]
    if bad or not e.cases:
        _say(f"NOT RUN: pilot cases must be development cases outside every sample: {bad}")
        return 3
    extra = {"cases": e.cases, "description": "development diagnostics only; previously inspected cases"}
    extra["reveal_outcomes"] = s.ruleset == HISTORICAL_RULESET
    code, allp, _s = _live_session(a, exp, list(e.cases), out, f"Phase 3 {e.label}", extra)
    if code in (0, 4) and len(allp) == 2 * len(e.cases):
        rows = [allp[(c, arm)] for c in e.cases for arm in ("C", "D")]
        res = {
            "experiment_id": exp,
            "label": "MEASURED technical pilot on development cases (not an evaluation result)",
            "criteria": ev_mod.pilot_criteria(rows),
            "technical": {
                arm: ev_mod.technical_summary([r for r in rows if r["arm"] == arm]) for arm in ("C", "D")
            },
        }
        atomic_write_json(s.path(f"{out}/pilot_scores.json"), res)
        _say(res["criteria"])
    return code


def cmd_investigation_live_score(a: argparse.Namespace) -> int:
    """Automated metrics for C, D and R from one experiment's stored live results, plus the technical reliability
    summary (offline; no API call)."""
    from mfa.investigation.rulesets import HISTORICAL_RULESET
    from mfa.model_validation import eval_investigation as ev_mod
    from mfa.run import atomic_write_json

    _base, s, out = _exp_paths(a.experiment)
    live_path = s.path(f"{out}/live_ai_results.json")
    if not live_path.exists():
        _say(f"NOT RUN: no live results for {a.experiment} (PENDING LIVE AI EVALUATION)")
        return 3
    live = json.loads(live_path.read_text())
    det_path = s.path(
        f"{OUT_DIR}/deterministic_arms_results.json" if s.ruleset == HISTORICAL_RULESET else _det_file(out)
    )
    if not det_path.exists():
        _say(
            f"NOT RUN: arms A and B must first be scored under ruleset {s.ruleset} ({det_path.name} is missing)"
        )
        return 3
    det = json.loads(det_path.read_text())
    res = ev_mod.score_live(live, det, s)
    atomic_write_json(s.path(f"{out}/live_ai_scores.json"), res)
    tech = {
        "experiment_id": a.experiment,
        "label": "MEASURED technical reliability (raw AI; fallbacks counted, never credited)",
        "arms": {arm: ev_mod.technical_summary([r for r in live if r["arm"] == arm]) for arm in ("C", "D")},
    }
    atomic_write_json(s.path(f"{out}/live_ai_technical_summary.json"), tech)
    _say({k: v.get("funnel", v) for k, v in res["arms"].items()})
    return 0


def cmd_investigation_blind(a: argparse.Namespace) -> int:
    """Blinded comparison workbook for the human sample: arms A, B, C, D shuffled per case (seeded). Refused until the
    experiment's live results exist, so the rater never sees a partial set of arms (no partial unblinding). A
    correction writes its own workbook and key; the original files are never overwritten."""
    from mfa.investigation import runner as rn
    from mfa.investigation.cards import render_markdown
    from mfa.investigation.tools import frn_open
    from mfa.model_validation import eval_investigation as ev_mod

    _base, s, out = _exp_paths(a.experiment)
    live_path = s.path(f"{out}/live_ai_results.json")
    if not live_path.exists():
        _say(
            "NOT RUN: the blinded comparison needs arms C and D (run investigation-live first); PENDING LIVE AI"
        )
        return 3
    m = json.loads(s.path(MANIFEST).read_text())
    live = {(x["case_id"], x["arm"]): x for x in json.loads(live_path.read_text())}
    con = frn_open(s)
    cases = rn.load_frn_cases(s)
    outputs: dict[str, dict[str, str]] = {}
    for item in m["human_sample"]:
        cid = item["case_id"]
        case = ev_mod._case(cases, cid)
        arms: dict[str, str] = {}
        for arm in ("A", "B"):
            r = rn.run_deterministic(con, s, case, arm)
            ok = r.card is not None and r.report is not None and r.report.accepted is not None
            arms[arm] = render_markdown(r.card, r.report.accepted.rationale) if ok else "rejected"  # type: ignore[union-attr,arg-type]
        for arm in ("C", "D"):
            arms[arm] = live.get((cid, arm), {}).get("card_markdown") or "no output"
        outputs[cid] = arms
    sub = "" if a.experiment == "v1" else f"/{a.experiment}"
    res = ev_mod.blinded_comparison(
        outputs,
        s.sampling.seed,
        s.path(f"{OUT_DIR}/human_eval{sub}/MFA_Investigation_Blinded_Comparison.xlsx"),
        s.path(f"{OUT_DIR}/blinding_key{sub}/blinded_comparison_key_DO_NOT_OPEN_BEFORE_RATING.json"),
    )
    _say(res)
    return 0


def register(sub: Any) -> None:
    s = sub.add_parser("frn-build", help="verify the FRN training split and build the isolated benchmark DB")
    s.set_defaults(fn=cmd_frn_build)
    s = sub.add_parser(
        "m5-investigation-build", help="isolated M5 investigation DB from dev data + Phase 2 forecasts"
    )
    s.set_defaults(fn=cmd_m5_investigation_build)
    s = sub.add_parser(
        "investigation-sample", help="detect FRN exceptions; write the registered sampling manifest"
    )
    s.set_defaults(fn=cmd_investigation_sample)
    s = sub.add_parser(
        "investigation-score", help="arms A/B, sealed replay, dry-run costs, human workbook (offline)"
    )
    s.add_argument(
        "--experiment", default="v1", help="v1 or fix1 (historical rules); fix2 once its pilot passed"
    )
    s.set_defaults(fn=cmd_investigation_score)
    s = sub.add_parser("investigate", help="one deterministic investigation card (arm A or B)")
    s.add_argument("--store", type=int)
    s.add_argument("--product", type=int)
    s.add_argument("--week", type=int)
    s.add_argument("--m5-case", help="M5 case id, or 'top' for the highest $ exposure case")
    s.add_argument("--arm", choices=["A", "B"], default="B")
    s.set_defaults(fn=cmd_investigate)
    s = sub.add_parser(
        "investigation-live", help="arms C/D live (needs config authorization AND --confirm-live)"
    )
    s.add_argument(
        "--confirm-live",
        action="store_true",
        help="owner confirms credential rotation and approves the experiment budget",
    )
    s.add_argument(
        "--limit", type=int, default=0, help="first N cases only (a later run resumes, never repeats)"
    )
    s.add_argument("--model", default=None, help="must equal the model recorded by the dry-run rule")
    s.add_argument(
        "--max-spend-usd", type=float, default=0.0, help="authorized incremental spend for this experiment"
    )
    s.add_argument(
        "--experiment", default="v1", help="v1 (original registered run) or a registered correction"
    )
    s.set_defaults(fn=cmd_investigation_live)
    s = sub.add_parser(
        "investigation-pilot", help="technical pilot of a registered correction on development cases (live)"
    )
    s.add_argument("--confirm-live", action="store_true", help="owner-approved live spending")
    s.add_argument(
        "--limit", type=int, default=0, help="first N cases only (a later run resumes, never repeats)"
    )
    s.add_argument("--model", default=None, help="must equal the model recorded by the dry-run rule")
    s.add_argument("--max-spend-usd", type=float, default=0.0, help="authorized incremental spend")
    s.add_argument("--experiment", required=True, help="a registered pilot experiment id")
    s.set_defaults(fn=cmd_investigation_pilot)
    s = sub.add_parser(
        "investigation-preflight", help="one minimal request per arm to check the tool schemas (live)"
    )
    s.add_argument("--confirm-live", action="store_true", help="owner-approved live spending")
    s.add_argument("--experiment", required=True, help="a registered pilot experiment id")
    s.set_defaults(fn=cmd_investigation_preflight)
    s = sub.add_parser("investigation-live-score", help="score stored live C/D/R results (offline)")
    s.add_argument("--experiment", default="v1")
    s.set_defaults(fn=cmd_investigation_live_score)
    s = sub.add_parser(
        "investigation-blind", help="blinded A/B/C/D comparison workbook for the human sample (after live)"
    )
    s.add_argument("--experiment", default="v1")
    s.set_defaults(fn=cmd_investigation_blind)
