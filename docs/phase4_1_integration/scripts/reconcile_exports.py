"""Before/after reconciliation: original Phase 4 outputs (primary checkout, read only) vs integration 4.1 candidate outputs.

Usage: python reconcile.py <primary root> <worktree root> <candidate TrackA run> <candidate TrackB run> <out json>
Reads files only. Writes only <out json>.
"""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from pathlib import Path

PRIMARY, WT, CAND_A, CAND_B, OUT = (Path(x) for x in sys.argv[1:6])
ORIG_A = "cycle-20261222T015322934306Z-c3bbb5"
ORIG_B = "cycle-trackB-SYNTHETIC-20261222T015248945509Z-faa0d7"


def manifest(root: Path, run: str) -> dict:
    return json.loads((root / "runs" / run / "manifest.json").read_text())


def cnt(it) -> dict:
    return {" | ".join(map(str, k)) if isinstance(k, tuple) else str(k): v for k, v in Counter(it).most_common()}


def export(folder: Path) -> dict:
    inv = json.loads((folder / "investigations.json").read_text())
    exc = list(csv.DictReader((folder / "exceptions.csv").open()))
    ov = json.loads((folder / "overview.json").read_text())
    man = json.loads((folder / "manifest.json").read_text())
    by_ds = Counter(r["dataset"] for r in inv)
    insuff = Counter(r["dataset"] for r in inv if r.get("evidence_sufficient") is False)
    insuff_finding = Counter(
        r["dataset"]
        for r in inv
        if any("insufficient" in json.dumps(x).lower() for x in (r.get("supporting_evidence") or []))
        or "insufficient" in json.dumps(r.get("facts") or "").lower()
    )
    m5 = [r for r in inv if r["dataset"] == "M5"]
    return {
        "schema_version": man["schema_version"],
        "run_id": man["run_id"],
        "source_commit": man["source_commit"],
        "datasets": man.get("datasets"),
        "files": {k: v["rows"] for k, v in man["files"].items()},
        "file_names": sorted(p.name for p in folder.iterdir()),
        "exceptions_by_dataset": dict(Counter(r.get("dataset") for r in exc)),
        "investigations_by_dataset": dict(by_ds),
        "evidence_not_sufficient_by_dataset": dict(insuff),
        "insufficient_mentioned_by_dataset": dict(insuff_finding),
        "ruleset_versions": cnt((r["dataset"], r.get("ruleset_version")) for r in inv),
        "current_verifier_versions": cnt((r["dataset"], r.get("current_verifier_version")) for r in inv),
        "original_verifier_versions": cnt((r["dataset"], r.get("original_verifier_version")) for r in inv),
        "arm_versions": cnt((r["dataset"], r.get("arm"), r.get("arm_version")) for r in inv),
        "prompt_versions": cnt((r["dataset"], r.get("prompt_version")) for r in inv),
        "display_status": cnt((r["dataset"], r.get("display_status")) for r in inv),
        "source_type": cnt((r["dataset"], r.get("source_type")) for r in inv),
        "frn_current_accepted_ai": sum(
            r["dataset"] == "FRN" and r.get("source_type") == "recorded_ai" for r in inv
        ),
        "frn_original_accepted_ai": sum(
            r["dataset"] == "FRN" and r.get("arm") in ("C", "D") and r.get("original_verification") in ("accepted", "repaired")
            for r in inv
        ),
        "m5_peer_comparison": dict(Counter(r.get("peer_comparison") for r in m5)),
        "m5_recommendation": dict(Counter(json.dumps(r.get("recommendation"))[:80] for r in m5).most_common(8)),
        "overview": {k: ov.get(k) for k in ("dataset", "model", "wape_pct", "bias_pct", "coverage_pct", "series_count",
                                              "eligible_exceptions", "surfaced_exceptions", "pending_decisions",
                                              "published_status", "rule_limitations", "data_as_of", "forecast_origin_week")},
        "publication_summary": ov.get("publication_summary"),
        "planning_workbook": {k: v for k, v in (man.get("planning_workbook") or {}).items() if k != "sha256"},
    }


def summary(m: dict) -> dict:
    s = dict(m["summary"])
    s["forecast_evidence_run"] = m["forecast_evidence"]["run_id"]
    s["forecast_evidence_result_sha256"] = m["forecast_evidence"]["result_sha256"]
    s["revision"] = m["git"]["revision"]
    s["dirty"] = m["git"]["dirty"]
    s["release_mode"] = m["release_mode"]
    s["evaluation_plan_v2"] = m["evaluation_plans"]["v2"]["version"]
    s["ai_used"] = m["ai"]["used"]
    return s


def perf(root: Path, run: str) -> dict:
    folder = root / "runs" / run
    hits = list(folder.rglob("*.json"))
    out = {}
    for p in hits:
        if p.name in ("manifest.json",):
            continue
        try:
            d = json.loads(p.read_text())
        except Exception:
            continue
        if isinstance(d, dict) and "wape_pct" in json.dumps(d)[:20000]:
            out[str(p.relative_to(folder))] = None
    return out


res = {
    "track_A": {"original": summary(manifest(PRIMARY, ORIG_A)), "candidate": summary(manifest(WT, CAND_A.name))},
    "track_A259": {"original": summary(manifest(PRIMARY, "cycle-20261222T015248945474Z-af1d74")), "candidate": summary(manifest(WT, sys.argv[6]))},
    "track_B": {"original": summary(manifest(PRIMARY, ORIG_B)), "candidate": summary(manifest(WT, CAND_B.name))},
    "export": {
        "original": export(PRIMARY / "runs" / "ui_export" / "current"),
        "candidate": export(WT / "runs" / "ui_export" / "candidate-4.1"),
    },
}
diff = {}
for sect in ("track_A259", "track_A", "track_B", "export"):
    o, c = res[sect]["original"], res[sect]["candidate"]
    for k in sorted(set(o) | set(c)):
        if o.get(k) != c.get(k):
            diff[f"{sect}.{k}"] = {"original": o.get(k), "candidate": c.get(k)}
res["differences"] = diff
OUT.write_text(json.dumps(res, indent=1, default=str) + "\n")
print(json.dumps(diff, indent=1, default=str)[:12000])
