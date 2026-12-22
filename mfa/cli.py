"""`mfa` command line: the only entry point the Makefile uses. Each command is one deterministic pipeline step."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from mfa import artifacts
from mfa.config import Config, load_config
from mfa.log import get_logger

log = get_logger(__name__)


def _confirm_cost(estimate: float, ask_above: float, yes: bool) -> bool:
    """Rule 8: runs estimated above the ask threshold need explicit approval (--yes)."""
    if estimate > ask_above and not yes:
        log.error(
            "cost_approval_needed",
            estimate_usd=round(estimate, 2),
            threshold_usd=ask_above,
            hint="re-run with --yes after the user approves this spend",
        )
        return False
    return True


def cmd_data(a: argparse.Namespace) -> int:
    from mfa.pipeline import step_data

    step_data(load_config(), download=not a.no_download)
    return 0


def cmd_dev_data(a: argparse.Namespace) -> int:
    from mfa.ingestion.dev_window import build_dev_database
    from mfa.run import RunContext

    cfg = load_config()
    with RunContext(
        cfg,
        "dev-data",
    ) as run:
        run.add("dev_window", build_dev_database(cfg, run))
    return 0


def cmd_phase2_dev(a: argparse.Namespace) -> int:
    from mfa.model_validation.phase2_dev import run_phase2_dev

    run_phase2_dev(load_config())
    return 0


def cmd_stockout_masking(a: argparse.Namespace) -> int:
    from mfa.model_validation.stockout_masking import run_experiment

    run_experiment(load_config())
    return 0


def cmd_origin_safety_real(a: argparse.Namespace) -> int:
    from mfa.model_validation.origin_safety_real import run_check

    run_check(load_config())
    return 0


def cmd_inspect(a: argparse.Namespace) -> int:
    from mfa.ingestion.data_inspection import inspect_dataset

    ok, _ = inspect_dataset(load_config())
    return 0 if ok else 1


def cmd_signals(a: argparse.Namespace) -> int:
    from mfa.promo_intake import choose_extractor, estimate_cost, step_signals

    cfg = load_config()
    if choose_extractor(cfg, a.extractor) == "agent" and not _confirm_cost(
        estimate_cost(cfg, 160), cfg.settings.llm.ask_above_usd, a.yes
    ):
        return 2
    step_signals(cfg, a.extractor, include_test=False)
    return 0


def cmd_backtest(a: argparse.Namespace) -> int:
    from mfa.pipeline import step_backtest

    step_backtest(load_config(), a.window, with_statsforecast=not a.no_statsforecast)
    return 0


def _planner_console(cfg: Config) -> None:
    """Interactive commands: planner-readable steps on screen, structured logs to runs/logs/mfa.log (IMP-17)."""
    from mfa import console
    from mfa.log import configure_file

    configure_file(cfg.path("runs") / "logs" / "mfa.log")
    console.enable()


def cmd_audit_verify(a: argparse.Namespace) -> int:
    from mfa.governance_controls.audit import verify

    if a.path:
        ok, msg = verify(Path(a.path))
        (log.info if ok else log.error)("audit_verify", ok=ok, message=msg, path=a.path)
        return 0 if ok else 1
    from mfa.planning_outputs.planning_store import TRACKS, open_store, store_path, verify_audit

    cfg, all_ok = load_config(), True
    old = cfg.path("reports") / artifacts.AUDIT_TRAIL
    if old.exists():  # chain of the superseded v1 workflow, kept as history
        all_ok, msg = verify(old)
        (log.info if all_ok else log.error)("audit_verify", chain="historical v1", ok=all_ok, message=msg)
    for t in TRACKS:
        if store_path(cfg, t).exists():
            with open_store(cfg, t, read_only=True) as con:
                ok, msg = verify_audit(con)
            (log.info if ok else log.error)("audit_verify", chain=f"planning track {t}", ok=ok, message=msg)
            all_ok = all_ok and ok
    return 0 if all_ok else 1


def cmd_eval(a: argparse.Namespace) -> int:
    from mfa.model_validation.run_all import run_eval

    run_eval(load_config(), final=False)
    return 0


def cmd_eval_final(a: argparse.Namespace) -> int:
    """Frozen test sets: test inbox, frozen test weeks, held-out root-cause cases. Run once, at the end."""
    from mfa.model_validation.run_all import run_eval
    from mfa.pipeline import step_backtest
    from mfa.promo_intake import choose_extractor, estimate_cost, step_signals

    cfg = load_config()
    if choose_extractor(cfg, a.extractor) == "agent" and not _confirm_cost(
        estimate_cost(cfg, 240), cfg.settings.llm.ask_above_usd, a.yes
    ):
        return 2
    step_signals(cfg, a.extractor, include_test=True)
    step_backtest(cfg, "test")
    if choose_extractor(cfg, a.extractor) == "agent":
        rc_cases = 35  # same stratified size as the dev evaluation, so the two are comparable
        if _rootcause_agent_run(cfg, "test", rc_cases, "live", a.yes) != 0:
            return 2
    run_eval(cfg, final=True)
    return 0


def cmd_signal_agent_eval(a: argparse.Namespace) -> int:
    """Run the Signal Agent on the dev inbox for one or more models (cached; scored by `mfa eval`)."""
    from mfa.ai_agents.llm import cost_usd
    from mfa.promo_intake import EST_INPUT_TOKENS, EST_OUTPUT_TOKENS, extract_inbox, load_inbox

    cfg = load_config()
    emails, _ = load_inbox(cfg, "dev")
    est = sum(len(emails) * cost_usd(m, EST_INPUT_TOKENS, EST_OUTPUT_TOKENS) for m in a.models)
    if not _confirm_cost(est, cfg.settings.llm.ask_above_usd, a.yes):
        return 2
    for m in a.models:
        extract_inbox(cfg, "dev", "agent", model=m, refresh=True)
    return 0


def cmd_rootcause_agent_eval(a: argparse.Namespace) -> int:
    """Run the Root-Cause Agent on the injected dev cases (results cached for `mfa eval`)."""
    return _rootcause_agent_run(load_config(), a.split, a.max_cases, a.mode, a.yes)


def _rootcause_agent_run(cfg: Config, split: str, max_cases: int, mode: str, yes: bool) -> int:
    """Run the Root-Cause Agent on stratified injected cases of one split; write reports/rootcause_agent_<split>.csv.

    The test split is reached only through `eval-final` (frozen held-out cases, run once).
    """
    from mfa.ai_agents.llm import Ledger, LlmClient, cost_usd
    from mfa.ai_agents.rootcause_agent import RootCauseAgent
    from mfa.governance_controls.sql_guard import ReadOnlySql, view_columns
    from mfa.model_validation.eval_rootcause import (
        EST_INPUT_TOKENS_PER_CASE,
        EST_OUTPUT_TOKENS_PER_CASE,
        run_agent,
        stratified,
    )
    from mfa.model_validation.run_all import rootcause_component

    s = cfg.settings
    rc = rootcause_component(cfg, split)
    from mfa.model_validation.inject import Case

    cases = stratified(
        [
            Case(**{k: r[k] for k in ("case_id", "item_id", "state_id", "cause", "as_of_week_idx", "detail")})
            for r in rc["cases"].to_dict("records")
        ],
        max_cases,
    )
    est = len(cases) * cost_usd(s.llm.models.rootcause, EST_INPUT_TOKENS_PER_CASE, EST_OUTPUT_TOKENS_PER_CASE)
    if mode != "replay" and not _confirm_cost(est, s.llm.ask_above_usd, yes):
        return 2
    db = cfg.path("processed") / f"rootcause_{split}.duckdb"
    allowed = view_columns(db, cfg.policy.sql.allowed_views)
    llm = LlmClient(
        Ledger(cfg.path("reports") / artifacts.COST_LEDGER),
        s.llm.hard_stop_usd,
        mode=mode,
        fixtures=Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "llm",
        timeout_s=s.llm.timeout_s,
    )
    agent = RootCauseAgent(
        llm,
        s.llm.models.rootcause,
        s.llm.effort.rootcause,
        s.llm.prompt_versions.rootcause,
        cfg.policy.citation.float_tolerance,
    )
    df = run_agent(
        cases, db, agent, lambda p: ReadOnlySql(p, allowed, cfg.policy.sql.max_rows, cfg.policy.sql.timeout_s)
    )
    df.to_csv(cfg.path("reports") / f"rootcause_agent_{split}.csv", index=False)
    return 0


def cmd_real_announcements_eval(a: argparse.Namespace) -> int:
    """Signal Agent on real public retailer announcements (IMP-21). About $0.01 of Haiku; cached afterwards."""
    from mfa.ai_agents.llm import cost_usd
    from mfa.model_validation.eval_real_announcements import run
    from mfa.promo_intake import EST_INPUT_TOKENS, EST_OUTPUT_TOKENS

    cfg = load_config()
    est = 12 * cost_usd(cfg.settings.llm.models.signal, EST_INPUT_TOKENS, EST_OUTPUT_TOKENS)
    if not _confirm_cost(est, cfg.settings.llm.ask_above_usd, a.yes):
        return 2
    res = run(cfg, refresh=a.refresh)
    log.info(
        "real_announcements_scored", **res["counts"], unquoted_raw=res["fields_without_verbatim_quote_raw"]
    )
    return 0


def cmd_verify_demo(a: argparse.Namespace) -> int:
    """Show the citation gate catching a wrong AI number (no model call, no cost)."""
    from mfa import console
    from mfa.governance_controls.verify_demo import run as verify_demo

    cfg = load_config()
    _planner_console(cfg)
    checks = verify_demo(cfg)
    console.say(
        "Verification check: every number the AI states is re-computed from the data before anyone sees it"
    )
    for c in checks:
        console.say(f"  {c['verdict']:<9} {c['claim']}")
        console.say(f"            AI says: {c['text']} (cites {c['query_id']})")
        console.say(f"            Re-run of the query gives {c['rerun_value']:,.10g}; {c['reason']}")
    n_blocked = sum(c["verdict"] == "BLOCKED" for c in checks)
    console.box(
        "Result", [f"{n_blocked} of {len(checks)} claims blocked; only the honest claim reaches the planner"]
    )
    return 0


def cmd_demo_synthetic(a: argparse.Namespace) -> int:
    """Whole pipeline on SYNTHETIC M5-shaped data in an isolated folder (CI integration test; no download, no API)."""
    from mfa.ingestion.synthetic import make_bundle
    from mfa.model_validation.run_all import run_eval
    from mfa.pipeline import step_backtest, step_data
    from mfa.planning_outputs.cycle import run_cycle
    from mfa.promo_intake import step_signals

    root = Path(a.root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    cfg = load_config(root=root)
    step_data(cfg, bundle=make_bundle(n_items=a.items, n_weeks=a.weeks))
    step_signals(cfg, "regex")
    step_backtest(cfg, "dev", with_statsforecast=not a.no_statsforecast, dev_input="synthetic_full")
    run_cycle(cfg, "A")
    run_cycle(cfg, "B")
    run_eval(cfg, final=False)
    return 0


def cmd_demo_package(a: argparse.Namespace) -> int:
    """SYNTHETIC demonstration package (B3, ADR-047); see `mfa/demo_package.py`."""
    from mfa.demo_package import build_package

    r = build_package(
        Path(a.root),
        items=a.items,
        weeks=a.weeks,
        seed=a.seed,
        contracts=tuple(a.contracts),
        with_frn=not a.no_frn,
        with_statsforecast=not a.no_statsforecast,
    )
    lines = [f"Track A cycle: {r.track_a}", f"Track B cycle: {r.track_b}"]
    lines += [f"UI export {c}: {p}" for c, p in r.exports.items()]
    lines.append("FRN benchmark rows: " + ("included" if r.frn_included else "not included"))
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mfa", description="Monthly Forecast Assistant")
    p.add_argument(
        "--release",
        action="store_true",
        help="release mode: refuse to run on an uncommitted tree (evidence runs; same as MFA_RELEASE=1)",
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("data", help="download M5 and build the processed DuckDB")
    s.add_argument("--no-download", action="store_true")
    s.set_defaults(fn=cmd_data)
    s = sub.add_parser(
        "dev-data", help="isolated development database: sales and prices up to the dev end only (ADR-020)"
    )
    s.set_defaults(fn=cmd_dev_data)
    s = sub.add_parser(
        "phase2-dev",
        help="Phase 2 registered development experiments E1-E15 + TB (dev data only; eval plan v2.4 14.14)",
    )
    s.set_defaults(fn=cmd_phase2_dev)
    s = sub.add_parser(
        "stockout-masking", help="matched masking experiment on dev data (SYNTHETIC masks; eval plan v2.2 3b)"
    )
    s.set_defaults(fn=cmd_stockout_masking)
    s = sub.add_parser("origin-safety-real", help="OS-1 perturbation and truncation on real dev origins")
    s.set_defaults(fn=cmd_origin_safety_real)
    s = sub.add_parser("inspect", help="check the clean modeling table is ready and profile it (read-only)")
    s.set_defaults(fn=cmd_inspect)
    s = sub.add_parser("signals", help="promo emails -> verified promo_events (dev + cycle inboxes)")
    s.add_argument("--extractor", default="auto", choices=["auto", "agent", "cached", "regex", "replay"])
    s.add_argument("--yes", action="store_true", help="approve the estimated LLM spend")
    s.set_defaults(fn=cmd_signals)
    s = sub.add_parser("backtest", help="rolling-origin backtest + champion selection")
    s.add_argument("--window", default="dev", choices=["dev"])  # test only through eval-final
    s.add_argument("--no-statsforecast", action="store_true")
    s.set_defaults(fn=cmd_backtest)
    from mfa.planning_outputs.commands import register as register_planning

    register_planning(sub)
    s = sub.add_parser("audit-verify", help="verify the audit log hash chain")
    s.add_argument("path", nargs="?")
    s.set_defaults(fn=cmd_audit_verify)
    s = sub.add_parser("eval", help="development evaluation report")
    s.set_defaults(fn=cmd_eval)
    s = sub.add_parser("eval-final", help="frozen test sets (run once)")
    s.add_argument("--extractor", default="auto", choices=["auto", "agent", "cached", "regex", "replay"])
    s.add_argument("--yes", action="store_true")
    s.set_defaults(fn=cmd_eval_final)
    s = sub.add_parser("signal-agent-eval", help="run the Signal Agent on the dev inbox for given models")
    s.add_argument("--models", nargs="+", default=["claude-haiku-5-5"])
    s.add_argument("--yes", action="store_true")
    s.set_defaults(fn=cmd_signal_agent_eval)
    s = sub.add_parser("rootcause-agent-eval", help="run the Root-Cause Agent on injected dev cases")
    s.add_argument("--split", default="dev", choices=["dev"])
    s.add_argument("--max-cases", type=int, default=35)
    s.add_argument("--mode", default="live", choices=["live", "replay", "record"])
    s.add_argument("--yes", action="store_true")
    s.set_defaults(fn=cmd_rootcause_agent_eval)
    s = sub.add_parser("real-announcements-eval", help="Signal Agent on real public retailer announcements")
    s.add_argument("--refresh", action="store_true")
    s.add_argument("--yes", action="store_true")
    s.set_defaults(fn=cmd_real_announcements_eval)
    s = sub.add_parser("verify-demo", help="show the checks blocking a wrong AI number (no model call)")
    s.set_defaults(fn=cmd_verify_demo)
    s = sub.add_parser("demo-synthetic", help="end-to-end run on SYNTHETIC data in an isolated folder")
    s.add_argument("root")
    s.add_argument("--items", type=int, default=8)
    s.add_argument("--weeks", type=int, default=180)
    s.add_argument("--no-statsforecast", action="store_true")
    s.set_defaults(fn=cmd_demo_synthetic)
    s = sub.add_parser(
        "demo-package",
        help="SYNTHETIC demonstration package: synthetic ids, investigations, Track B approvals, UI exports",
    )
    s.add_argument("root")
    s.add_argument("--items", type=int, default=30)
    s.add_argument("--weeks", type=int, default=180)
    s.add_argument("--seed", type=int, default=0)
    s.add_argument("--contracts", nargs="+", default=["1.1", "1.2"], choices=["1.1", "1.2"])
    s.add_argument("--no-frn", action="store_true", help="leave out the FRN benchmark rows")
    s.add_argument("--no-statsforecast", action="store_true")
    s.set_defaults(fn=cmd_demo_package)
    from mfa.investigation.commands import register as register_investigation

    register_investigation(sub)
    return p


def main(argv: list[str] | None = None) -> int:
    from mfa.config import load_env_file

    load_env_file()
    args = build_parser().parse_args(argv)
    if args.release:
        import os

        from mfa.run import RELEASE_ENV

        os.environ[RELEASE_ENV] = "1"
    return int(args.fn(args))


if __name__ == "__main__":
    sys.exit(main())
