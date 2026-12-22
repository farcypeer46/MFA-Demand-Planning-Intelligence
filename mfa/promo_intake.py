"""Signals step (`make signals`): retailer promo calendar + account-team emails -> reconciled `promo_events` (ADR-010).

Two sources, the way retailers actually share promotions:
- Structured retailer promo calendar (supplier portal / EDI style): loaded by the config-driven feed adapter
  (`mfa/ingestion/adapters/promo_feed.py`), checked row by row, no AI.
- Unstructured account-team emails (late changes, cancellations, items not in the calendar yet): read by the Signal
  Agent (Claude) or the regex baseline, then verified (below).
`mfa/promo_reconciliation.py` combines them deterministically; a verified email that contradicts the calendar is a conflict.

Inboxes (all SYNTHETIC wording over REAL M5 price cuts, ADR-006):
- dev:   episodes inside the warm-up + dev backtest weeks (prompt iteration, dev eval, dev backtest "+ signals").
- cycle: episodes starting in the 8 weeks after the cycle as-of week (the "new emails this week" for `make cycle`).
         Not scored and never used for prompt iteration.
- test:  episodes inside the frozen test weeks. Written here, read ONLY by `make eval-final` (rule 3).

Extractor: the Signal Agent (Claude) when credentials exist and policy allows; otherwise the regex baseline.
Both go through the same verification gate (quote check, item master, explicit-date check, Python discount).
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from mfa import artifacts
from mfa.ai_agents.schemas import SignalExtraction
from mfa.ai_agents.signal_agent import Email, VerifiedEvent, events_to_records, review_queue, verify_event
from mfa.config import Config
from mfa.data_contracts.schemas import PROMO_EVENTS, validate
from mfa.demand_forecasting.backtest import make_windows, revision_order
from mfa.frames import rows
from mfa.ingestion.adapters.promo_feed import load_all
from mfa.log import get_logger
from mfa.model_validation import email_gen, feed_gen
from mfa.model_validation.regex_baseline import extract as regex_extract
from mfa.promo_reconciliation import reconcile
from mfa.run import RunContext, atomic_write_json
from mfa.store import connect, refresh_views, register_artifact, write_table

log = get_logger(__name__)

SPLITS = ("dev", "cycle", "test")  # every inbox (existence checks and one-time generation only)
OPERATIONAL_SPLITS = (
    "dev",
    "cycle",
)  # what cycles, demos and development evaluations may read (P3-14, ADR-035)
FROZEN_SPLITS = ("test",)


class FrozenSplitAccess(RuntimeError):
    """An operational code path tried to read a frozen inbox or answer key (ADR-035)."""


def _guard_split(split: str, allow_frozen: bool) -> None:
    if split in FROZEN_SPLITS and not allow_frozen:
        raise FrozenSplitAccess(f"inbox '{split}' is frozen; only the final evaluation may read it (ADR-035)")


N_EMAILS = {"dev": 120, "cycle": 40, "test": 80}
SEEDS = {"dev": 11, "cycle": 22, "test": 33}
# rough per-email token sizes for the pre-run cost estimate (system prompt is cached after the first call)
EST_INPUT_TOKENS, EST_OUTPUT_TOKENS = 1500, 450


def _load_tables(cfg: Config) -> tuple[pd.DataFrame, pd.DataFrame, set[str]]:
    with connect(cfg.path("duckdb"), read_only=True) as con:
        # The SYNTHETIC generators were written for the state-level v1 cut rule (episodes-v1); they read the kept
        # comparison column. The preserved inboxes and calendar are never regenerated (ADR-017).
        sw = con.execute(
            "SELECT item_id, state_id, week_idx, units, price, price_cut_state_v1 AS price_cut_flag FROM sales_weekly"
        ).df()
        cal = con.execute("SELECT * FROM calendar_weekly").df()
        items = set(con.execute("SELECT DISTINCT item_id FROM item_master").df()["item_id"])
    return sw, cal, items


def split_ranges(cfg: Config, W: int) -> dict[str, tuple[int, int]]:
    """week_idx ranges of promo start weeks for each inbox."""
    win = make_windows(W, cfg)
    H = cfg.context.planning.horizon_weeks
    first = (win.warmup[0] if win.warmup else win.dev[0]) + 2
    return {
        "dev": (first, win.dev_end + 1),
        "cycle": (win.dev_end + 2, win.dev_end + 1 + H),
        "test": (win.dev_end + 2, W),
    }


def generate_inboxes(cfg: Config, splits: tuple[str, ...] = SPLITS) -> dict[str, int]:
    """Write emails.jsonl + answer_key.jsonl per MISSING inbox (answer key created before any prompt work).
    Existing inboxes are never regenerated or overwritten."""
    sw, cal, items = _load_tables(cfg)
    ranges = split_ranges(cfg, int(sw["week_idx"].max()))
    counts = {}
    for split in splits:
        if (cfg.path("signals") / split / "emails.jsonl").exists():
            raise FileExistsError(f"inbox {split} exists; SYNTHETIC inboxes are never regenerated (ADR-017)")
        lo, hi = ranges[split]
        ep = email_gen.promo_episodes(sw, cal, lo, hi)
        if split == "cycle":
            ep = ep[ep["start_idx"] >= lo]
        # Send dates are kept as generated. The earlier back-dating of cycle emails to the as-of week (finding D19)
        # was removed; a cycle reads only emails whose original send date is on or before its as-of week.
        emails = email_gen.generate(
            ep, cal, N_EMAILS[split], SEEDS[split], f"{split[0].upper()}", sorted(items)
        )
        email_gen.save(emails, cfg.path("signals") / split)
        counts[split] = len(emails)
    log.info("inboxes_written", **counts)
    return counts


PROVENANCE_FILE = "sent_date_provenance.json"


def availability_dates(cfg: Config, split: str) -> dict[str, str]:
    """email_id -> the date the email became available (known_from). The cycle inbox file carries back-dated send
    dates (finding D19); its provenance file restores the original generated dates. Other inboxes: the file date."""
    path = cfg.path("signals") / split / PROVENANCE_FILE
    if not path.exists():
        return {}
    prov = json.loads(path.read_text())
    return {r["email_id"]: r["generated_sent_date"] for r in prov["records"]}


def load_emails(cfg: Config, split: str, *, allow_frozen: bool = False) -> list[Email]:
    """The emails of one inbox, without its answer key (operational use)."""
    _guard_split(split, allow_frozen)
    d = cfg.path("signals") / split
    return [
        Email(r["email_id"], r["sent_date"], r["subject"], r["body"])
        for r in email_gen.load_jsonl(d / "emails.jsonl")
    ]


def load_inbox(
    cfg: Config, split: str, *, allow_frozen: bool = False
) -> tuple[list[Email], list[dict[str, Any]]]:
    """Emails plus answer key: evaluation only. The frozen inbox needs allow_frozen=True (eval-final)."""
    emails = load_emails(cfg, split, allow_frozen=allow_frozen)
    key = email_gen.load_jsonl(cfg.path("signals") / split / "answer_key.jsonl")
    return emails, key


def week_lookup(cal: pd.DataFrame, extra_days: int = 400) -> dict[str, int]:
    """ISO date -> week_idx (Sat-Fri weeks), extended past the data end for forward-looking promos."""
    ws1 = pd.Timestamp(cal.loc[cal["week_idx"] == 1, "week_start"].iloc[0]).date()
    n_days = int(cal["week_idx"].max()) * 7 + extra_days
    return {(ws1 + dt.timedelta(days=d)).isoformat(): d // 7 + 1 for d in range(-28, n_days)}


def calendar_context(cal: pd.DataFrame, sent: str, weeks: int = 6) -> str:
    """Event weeks near the email date, so relative dates ('week after Easter') can be resolved."""
    d = pd.Timestamp(sent)
    near = cal[
        (cal["week_start"] >= d - pd.Timedelta(weeks=2))
        & (cal["week_start"] <= d + pd.Timedelta(weeks=weeks))
    ]
    lines = [
        f"week starting {pd.Timestamp(r.week_start).date().isoformat()} (Sat-Fri): {r.event_names}"
        for r in rows(near)
        if r.event_names
    ]
    return "\n".join(lines) if lines else "(no events)"


def choose_extractor(cfg: Config, requested: str) -> str:
    """'agent' (live), 'cached' (recorded agent extractions only; never calls a model), 'replay' (recorded test
    fixtures), or 'regex'. 'auto' picks agent only if credentials exist."""
    from mfa.planning_outputs.cycle import credentials_available

    if requested != "auto":
        return requested
    if cfg.policy.agents_enabled and credentials_available(cfg.root):
        return "agent"
    return "regex"


def estimate_cost(cfg: Config, n_emails: int) -> float:
    """Pre-run cost estimate for the Signal Agent (used for the $2 ask-first rule)."""
    from mfa.ai_agents.llm import cost_usd

    return n_emails * cost_usd(cfg.settings.llm.models.signal, EST_INPUT_TOKENS, EST_OUTPUT_TOKENS)


def extract_inbox(
    cfg: Config,
    split: str,
    extractor: str,
    model: str | None = None,
    refresh: bool = False,
    allow_frozen: bool = False,
) -> dict[str, SignalExtraction | None]:
    """Run the extractor over an inbox and cache raw outputs to data/signals/<split>/extractions_<name>.jsonl.

    A cached agent extraction that covers every email in the inbox is reused (no API call), so re-running a step
    never silently swaps in a new LLM sample behind an existing report. Pass refresh=True to re-extract on purpose.
    """
    emails = load_emails(cfg, split, allow_frozen=allow_frozen)
    name = extractor if extractor == "regex" else f"{extractor}_{model or cfg.settings.llm.models.signal}"
    path = cfg.path("signals") / split / f"extractions_{name}.jsonl"
    if extractor == "cached":
        agent_path = (
            cfg.path("signals") / split / f"extractions_agent_{model or cfg.settings.llm.models.signal}.jsonl"
        )
        cached = load_extractions(agent_path) if agent_path.exists() else {}
        if agent_path.exists():
            check_cache_metadata(agent_path, cache_metadata(cfg, "agent", model))
        missing = sorted({e.email_id for e in emails} - set(cached))
        if missing:
            raise RuntimeError(
                f"cached extractor: {len(missing)} {split} emails have no recorded agent extraction "
                f"({missing[:5]}); refusing to call a model"
            )
        log.info(
            "signal_extractions_cached", split=split, path=agent_path.name, emails=len(emails), live_calls=0
        )
        return {e.email_id: cached[e.email_id] for e in emails}
    if extractor == "agent" and not refresh and path.exists():
        check_cache_metadata(path, cache_metadata(cfg, "agent", model))
        cached = load_extractions(path)
        if {e.email_id for e in emails} <= set(cached):
            log.info("signal_extractions_cached", split=split, path=str(path.name), emails=len(emails))
            return {e.email_id: cached[e.email_id] for e in emails}
    _, cal, _ = _load_tables(cfg)
    outputs: dict[str, SignalExtraction | None] = {}
    if extractor == "regex":
        outputs = {e.email_id: regex_extract(e) for e in emails}
    else:
        from mfa.ai_agents.llm import Ledger, LlmClient
        from mfa.ai_agents.signal_agent import SignalAgent

        s = cfg.settings
        llm = LlmClient(
            Ledger(cfg.path("reports") / artifacts.COST_LEDGER),
            s.llm.hard_stop_usd,
            mode="replay" if extractor == "replay" else "live",
            fixtures=cfg.root / "tests" / "fixtures" / "llm",
            timeout_s=s.llm.timeout_s,
        )
        if extractor == "agent":
            llm.check_budget(estimate_cost(cfg, len(emails)))
        agent = SignalAgent(
            llm, model or s.llm.models.signal, s.llm.effort.signal, s.llm.prompt_versions.signal
        )
        for e in emails:
            out, _, status = agent.extract(e, calendar_context(cal, e.sent_date))
            outputs[e.email_id] = out
            if status != "ok":
                log.warning("signal_extract_failed", email_id=e.email_id, status=status)
    path.write_text(
        "\n".join(
            json.dumps({"email_id": k, "output": v.model_dump() if v else None}) for k, v in outputs.items()
        )
        + "\n"
    )
    if extractor != "regex":
        path.with_suffix(".meta.json").write_text(json.dumps(cache_metadata(cfg, extractor, model), indent=1))
    return outputs


def cache_metadata(cfg: Config, extractor: str, model: str | None) -> dict[str, str]:
    """What an agent extraction depends on (P3-15): model, prompt version and hash, output schema hash, effort."""
    import hashlib

    from mfa.ai_agents.signal_agent import load_prompt

    s = cfg.settings.llm
    version = getattr(getattr(s, "prompt_versions", None), "signal", None)
    try:
        prompt_sha = hashlib.sha256(load_prompt(version).encode()).hexdigest() if version else "unknown"
    except FileNotFoundError:
        prompt_sha = "missing"
    schema = json.dumps(SignalExtraction.model_json_schema(), sort_keys=True)
    return {
        "extractor": extractor,
        "model": model or str(getattr(getattr(s, "models", None), "signal", "unknown")),
        "prompt_version": str(version or "unknown"),
        "prompt_sha256": prompt_sha,
        "schema_sha256": hashlib.sha256(schema.encode()).hexdigest(),
        "effort": str(getattr(getattr(s, "effort", None), "signal", "unknown")),
    }


def check_cache_metadata(path: Path, expected: dict[str, str]) -> str:
    """'match', 'legacy' (cache written before metadata existed: reused, flagged) or raise on a mismatch."""
    side = path.with_suffix(".meta.json")
    if not side.exists():
        log.warning("signal_cache_without_metadata", path=path.name)
        return "legacy"
    got = json.loads(side.read_text())
    diff = {k: (got.get(k), v) for k, v in expected.items() if got.get(k) != v}
    if diff:
        raise RuntimeError(
            f"cached extraction {path.name} was made with different settings {diff}; "
            "re-extract on purpose (refresh) instead of reusing it"
        )
    return "match"


def load_extractions(path: Path) -> dict[str, SignalExtraction | None]:
    out: dict[str, SignalExtraction | None] = {}
    for r in email_gen.load_jsonl(path):
        out[r["email_id"]] = SignalExtraction.model_validate(r["output"]) if r["output"] else None
    return out


def verified_records(
    cfg: Config,
    split: str,
    outputs: dict[str, SignalExtraction | None],
    extractor: str,
    allow_frozen: bool = False,
) -> tuple[pd.DataFrame, list[VerifiedEvent]]:
    """Verification gate -> promo_events rows (known from the email's week, ADR-004)."""
    emails = load_emails(cfg, split, allow_frozen=allow_frozen)
    _, cal, items = _load_tables(cfg)
    by_id = {e.email_id: e for e in emails}
    verified = [
        verify_event(ev, by_id[eid], items) for eid, out in outputs.items() if out for ev in out.events
    ]
    avail = availability_dates(cfg, split)
    known = {k: Email(e.email_id, avail.get(k, e.sent_date), e.subject, e.body) for k, e in by_id.items()}
    rec = events_to_records(verified, known, week_lookup(cal))
    rec["split"], rec["extractor"] = split, extractor
    return rec, verified


INFORMATION_SET = {
    "retailer_feed": "I1_synthetic_calendar",
    "email": "I2_synthetic_email",
    "reconcile": "I2_synthetic_email",
}


def add_record_provenance(promo: pd.DataFrame, return_weeks: int, windows: Any) -> pd.DataFrame:
    """Stable record ids, revision order and the outcome week each SYNTHETIC record was generated from (ADR-017).

    record_id: source, source id, region, start week and action (plus a sequence number only for rows identical in
    all of these). revision_rank: order within (item, region, start week) by known_from_idx, then source priority
    (calendar < email), then the known-from date inside the week, then record_id (the same order as
    backtest.revision_order); the last record known at an origin wins. source_outcome_week_idx: the last
    week of realized prices the generator needed (end week + recovery window). dev_cutoff_ok: that week is inside the
    development period, so the record may be used in development experiments (strict cutoff). information_set: the
    calendar is synthetic advance information (I1), emails add synthetic late changes (I2); neither enters I0."""
    p = promo.copy()
    src_id = p["source_id"].where(p["source_id"].notna(), p.get("source_email_id")).astype(str)
    base = (
        p["source"].astype(str)
        + ":"
        + src_id
        + ":"
        + p["state_id"].astype(str)
        + ":"
        + p["start_idx"].astype(str)
        + ":"
        + p["action"].astype(str)
    )
    seq = base.groupby(base).cumcount()
    p["record_id"] = base + np.where(seq > 0, ":" + seq.astype(str), "")
    p = revision_order(p).sort_values(["item_id", "state_id", "start_idx"], kind="stable")
    p["revision_rank"] = p.groupby(["item_id", "state_id", "start_idx"]).cumcount() + 1
    p["source_outcome_week_idx"] = p["end_idx"].astype(int) + int(return_weeks)
    p["dev_cutoff_ok"] = p["source_outcome_week_idx"] <= windows.dev_end + 1
    p["information_set"] = p["source"].map(INFORMATION_SET).fillna("I2_synthetic_email")
    return p.reset_index(drop=True)


def ensure_calendar(
    cfg: Config, sw: pd.DataFrame, cal: pd.DataFrame, items: set[str], week_of: dict[str, int]
) -> None:
    """Write the SYNTHETIC demo retailer calendar if it is missing (first enabled feed). Staleness is keyed to the
    dev and cycle inboxes only; the frozen test inbox is never read here."""
    spec = next((s for s in cfg.context.promo_sources.feeds if s.enabled), None)
    if spec is None or (cfg.root / spec.path).exists():
        return
    keys = [k for split in ("dev", "cycle") for k in load_inbox(cfg, split)[1]]
    feed, xw, key = feed_gen.generate(
        sw, cal, sorted(items), keys, week_of, cfg.settings.promo_feed, cfg.settings.promo.lookback_weeks
    )
    feed_gen.save(feed, xw, key, spec, cfg.root)
    log.info(
        "retailer_calendar_written", rows=len(feed), planted={k: len(v) for k, v in key["planted"].items()}
    )


def step_signals(
    cfg: Config, extractor: str = "auto", include_test: bool = False, release: bool | None = None
) -> dict[str, Any]:
    """Generate inboxes (if missing), extract, verify, and write `promo_events` (dev + cycle; + test at eval-final).
    The three tables and the views are written in one transaction (ADR-014)."""
    with RunContext(cfg, "signals-final" if include_test else "signals", release=release) as run:
        return _step_signals(cfg, extractor, include_test, run)


def _step_signals(cfg: Config, extractor: str, include_test: bool, run: RunContext) -> dict[str, Any]:
    splits = ("dev", "cycle", "test") if include_test else ("dev", "cycle")
    missing = tuple(s for s in SPLITS if not (cfg.path("signals") / s / "emails.jsonl").exists())
    if missing:
        generate_inboxes(cfg, missing)
    ext = choose_extractor(cfg, extractor)
    if ext != "regex":
        s = cfg.settings.llm
        run.record_ai("signal", s.models.signal, s.prompt_versions.signal, ext)
    frames: list[pd.DataFrame] = []
    summary: dict[str, Any] = {"extractor": ext}
    for split in splits:
        for f in ("emails.jsonl", "answer_key.jsonl", PROVENANCE_FILE):
            run.record_raw_file(cfg.path("signals") / split / f)
        frozen_ok = include_test and split in FROZEN_SPLITS  # eval-final only
        outputs = extract_inbox(cfg, split, ext, allow_frozen=frozen_ok)
        rec, verified = verified_records(cfg, split, outputs, ext, allow_frozen=frozen_ok)
        queue = review_queue(verified, week_lookup(_load_tables(cfg)[1]))
        if not queue.empty:
            log.warning("promo_records_routed_to_review", split=split, n=len(queue))
        frames.append(rec)
        summary[split] = {
            "emails": len(outputs),
            "extracted_events": len(verified),
            "usable_events": sum(v.usable for v in verified),
            "promo_records": len(rec),
            "rejected_fields": sum(len(v.rejected) for v in verified),
            "routed_to_review": len(queue),
            "review_reasons": queue["reason"].value_counts().to_dict() if not queue.empty else {},
        }
    emails = pd.concat(frames, ignore_index=True)
    sw, cal, items = _load_tables(cfg)
    week_of = week_lookup(cal)
    ensure_calendar(cfg, sw, cal, items, week_of)
    feeds = load_all(cfg.context.promo_sources.feeds, cfg.root, set(sw["state_id"].unique()), week_of)
    pf = cfg.settings.promo_feed
    promo, recon = reconcile(feeds.records, emails, pf.match_window_weeks, pf.discount_tolerance_pp)
    promo = promo.astype({"start_idx": int, "end_idx": int, "known_from_idx": int})
    promo["discount_pct"] = promo["discount_pct"].astype(float)
    validate(PROMO_EVENTS, promo, "promo_events")
    summary["calendar"] = {
        "rows_accepted": len(feeds.records),
        "rows_rejected": len(feeds.issues),
        "rejected_by_reason": feeds.issues["issue"].value_counts().to_dict(),
    }
    summary["reconciliation"] = {
        split: recon[recon["split"] == split]["status"].value_counts().to_dict()
        for split in ("calendar", *splits)
    }
    promo = add_record_provenance(
        promo, pf.temporary_return_weeks, make_windows(int(cal["week_idx"].max()), cfg)
    )
    summary["record_ids_unique"] = bool(promo["record_id"].is_unique)
    with connect(cfg.path("duckdb")) as con:
        con.execute("BEGIN TRANSACTION")
        try:
            write_table(con, "promo_events", promo)
            write_table(con, "promo_reconciliation", recon)
            write_table(con, "promo_feed_issues", feeds.issues)
            register_artifact(con, "promo_events", run.run_id)
            refresh_views(con)
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
        for t in ("promo_events", "promo_reconciliation", "promo_feed_issues"):
            run.record_table_written(con, t)
    out_path = cfg.path("reports") / "signals_summary.json"
    atomic_write_json(out_path, summary)
    run.record_output_file(out_path)
    run.add("summary", summary)
    log.info("signals_done", **{k: v for k, v in summary.items() if k != "extractor"}, extractor=ext)
    return summary
