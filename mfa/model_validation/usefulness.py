"""Human-rated usefulness samples (docs/MFA_Evaluation_Plan_PreRegistered.md section 7): 20 Signal Agent records and 20 Root-Cause findings.

The code only draws the sample and summarizes ratings a person has typed in. It never fills a rating. A sheet that
already holds any rating is never overwritten, so a rerun cannot erase human work.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from mfa import artifacts
from mfa.config import Config
from mfa.store import connect, tables

RATING_COLS = ("rating_1_to_5", "rater", "note")
RUBRIC = (
    "5 = planner would act on it as is; 4 = act after a small check; 3 = useful pointer, needs work; "
    "2 = misleading in part; 1 = wrong or useless"
)


def has_ratings(path: Path) -> bool:
    """True if the sheet exists and at least one rating has been entered."""
    if not path.exists():
        return False
    df = pd.read_csv(path)
    return "rating_1_to_5" in df.columns and bool(df["rating_1_to_5"].notna().any())


def _write(path: Path, df: pd.DataFrame, n: int, seed: int) -> str:
    if has_ratings(path):
        return "kept (ratings present)"
    s = df.sample(n=min(n, len(df)), random_state=seed) if len(df) > n else df
    s = s.assign(**{c: None for c in RATING_COLS}, rubric=RUBRIC)
    s.to_csv(path, index=False)
    return f"written ({len(s)} rows)"


def signal_sample_frame(cfg: Config) -> pd.DataFrame:
    """One row per verified event of the production Signal Agent on the dev inbox, with its source email."""
    from mfa.promo_intake import load_extractions, load_inbox, verified_records

    model = cfg.settings.llm.models.signal
    path = cfg.path("signals") / "dev" / f"extractions_agent_{model}.jsonl"
    if not path.exists():
        return pd.DataFrame()
    rec, _ = verified_records(cfg, "dev", load_extractions(path), "agent")
    if rec.empty:
        return pd.DataFrame()
    emails, _ = load_inbox(cfg, "dev")
    by_id = {e.email_id: e for e in emails}
    ev = (
        rec.groupby(
            ["source_email_id", "item_id", "start_idx", "end_idx", "action"], dropna=False, as_index=False
        )
        .agg(states=("state_id", lambda x: ",".join(sorted(set(x)))), discount_pct=("discount_pct", "first"))
        .sort_values(["source_email_id", "item_id"])
    )
    ev["email_subject"] = ev["source_email_id"].map(lambda i: by_id[i].subject)
    ev["email_body"] = ev["source_email_id"].map(lambda i: by_id[i].body)
    ev["label"] = "SYNTHETIC email (facts from real M5 price records)"
    return ev.reset_index(drop=True)


def rootcause_sample_frame(cfg: Config) -> pd.DataFrame:
    """Exceptions of the superseded v1 cycle that the Root-Cause Agent investigated, with the cited evidence from its
    audit log. Empty when that cycle was never run here (the current workflow has no Root-Cause Agent, ADR-028)."""
    with connect(cfg.path("duckdb"), read_only=True) as con:
        if "exceptions" not in tables(con):
            return pd.DataFrame()
        exc = con.execute(
            "SELECT exception_id, item_id, state_id, rule, revenue_at_risk_usd, under_risk_usd, over_risk_usd, "
            "recent_wape, recent_bias, rule_cause, agent_cause, cause, action, cause_source, needs_planner_review "
            "FROM exceptions WHERE cause_source <> 'rule-based'"
        ).df()
    audit = cfg.path("reports") / artifacts.AUDIT_TRAIL
    latest: dict[str, dict[str, Any]] = {}
    if audit.exists():
        for line in audit.read_text().splitlines():
            r = json.loads(line)
            if r.get("event") == "rootcause_finding":
                latest[r["payload"]["exception_id"]] = r["payload"]  # last entry per exception wins

    def evidence(eid: str) -> str:
        p = latest.get(eid, {})
        items = p.get("evidence") or [{"claim": "", **c} for c in p.get("citations", [])]
        return " | ".join(
            f"{e.get('claim', '')} = {e.get('value')} [{e.get('query_id')}]".strip() for e in items
        )

    exc["agent_cause_raw"] = exc["exception_id"].map(lambda e: latest.get(e, {}).get("cause"))
    exc["evidence"] = exc["exception_id"].map(evidence)
    return exc


def write_samples(cfg: Config, n: int = 20) -> dict[str, str]:
    """Draw both rating sheets into reports/ unless they already hold ratings."""
    rep = cfg.path("reports")
    seed = cfg.settings.seed
    out = {}
    sig = signal_sample_frame(cfg)
    if not sig.empty:
        out["signal"] = _write(rep / "usefulness_signal_dev.csv", sig, n, seed)
    rc = rootcause_sample_frame(cfg)
    if not rc.empty:
        out["rootcause"] = _write(rep / "usefulness_rootcause_cycle.csv", rc, n, seed)
    return out


def summarize(path: Path) -> dict[str, Any]:
    """Mean and distribution of entered ratings (empty if nobody has rated yet)."""
    if not path.exists():
        return {"available": False}
    df = pd.read_csv(path)
    col = df["rating_1_to_5"] if "rating_1_to_5" in df.columns else pd.Series(dtype=float)
    r = pd.to_numeric(col, errors="coerce").dropna()
    return {
        "available": True,
        "rows": len(df),
        "rated": len(r),
        "mean": float(r.mean()) if len(r) else None,
        "distribution": {int(float(str(k))): int(v) for k, v in r.value_counts().sort_index().items()},
    }
