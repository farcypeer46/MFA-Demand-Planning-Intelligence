"""Build a sanitized, self-contained data package for the UI (local use or an approved hosted demo).

    ui/.venv/bin/python scripts/build_data_package.py --export <runs/ui_export/current> \
        [--trackb-run <runs/cycle-trackB-SYNTHETIC-...>] [--out ui/demo_bundle]

What it does (read-only on every source):
1. Validates the backend UI export with the same loader the app uses; refuses an invalid export.
2. Copies the contract files byte for byte (their manifest hashes stay valid) and rewrites ``manifest.json`` without
   the ``planning_workbook`` pointer (the private workbook is never packaged) plus a ``package`` provenance block.
3. Optionally extracts the SYNTHETIC Track B approval scenario: the run's ``cycle_state.json`` counts and the
   workbook's Approvals and Approval Groups rows. Both files are checked against the Track B run manifest hashes;
   free-text input cells (names, explanations, decisions) are not copied.
4. Writes ``performance.json`` / ``validation.json`` aggregates from the committed development evidence, and copies the
   registered AI evaluation scores verbatim as ``ai_evaluation.json``.
5. Writes ``PACKAGE_CONTENTS.md``: every file, its hash and what it holds, for the owner's approval.

The package is written to a gitignored folder. It holds M5-derived weekly values: the owner must approve it (M5 terms
of use, see ui/DEPLOYMENT.md) before it is uploaded anywhere.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import sys
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

UI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(UI))

from adapters.contract import EXPORT_FILES  # noqa: E402
from adapters.export_provider import INVESTIGATION_HISTORY, ExportInvalid, load_export  # noqa: E402
from adapters.supplement import (  # noqa: E402
    PERFORMANCE_FILE,
    REGISTERED_FILE,
    REGISTERED_REPO_FILE,
    TRACKB_FILE,
    VALIDATION_FILE,
    forecast_to_json,
    registered_from_json,
)

APPROVAL_COLUMNS = {
    "Product": "product_id",
    "Region": "location_id",
    "Week starting": "week",
    "Current plan (units)": "current",
    "Proposed (units)": "proposed",
    "Change %": "change_share",
    "Change ($)": "change_usd",
    "Who decides": "who_decides",
    "Status": "status",
    "Why this change": "why",
    "Likely range (units)": "likely_range",
    "Evidence": "evidence",
    "Policy reason": "policy_reason",
    "Approval group": "group_id",
    "Change ID": "change_id",
}
GROUP_COLUMNS = {
    "Business event": "event",
    "Changes": "changes",
    "Still open": "open",
    "Total size ($)": "total_usd",
    "Net effect ($)": "net_usd",
    "Highest approval needed": "highest_level",
    "Business reason": "reason",
    "Products": "products",
    "First week": "first_week",
    "Last week": "last_week",
    "Net units": "net_units",
    "Evidence": "evidence",
    "Approval group": "group_id",
}


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _cell(v: Any) -> Any:
    if isinstance(v, (datetime, date)):
        return v.date().isoformat() if isinstance(v, datetime) else v.isoformat()
    if isinstance(v, float):
        return round(v, 6)
    return v


def _sheet(ws: Any, columns: dict[str, str]) -> list[dict[str, Any]]:
    rows = list(ws.iter_rows(values_only=True))
    hdr = next((i for i, r in enumerate(rows) if r and columns and next(iter(columns)) in r), None)
    if hdr is None:
        raise SystemExit(f"sheet {ws.title}: header row not found")
    names = list(rows[hdr])
    out = []
    for r in rows[hdr + 1 :]:
        if not r or r[0] in (None, "") or str(r[0]).startswith("Nothing to show"):
            continue
        rec = {}
        for col, key in columns.items():
            if col in names:
                rec[key] = _cell(r[names.index(col)])
        out.append(rec)
    return out


def extract_trackb(run: Path) -> dict[str, Any]:
    import openpyxl

    man = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    if "trackB" not in str(man.get("kind", "")) or man.get("status") != "completed":
        raise SystemExit("Track B run manifest is not a completed Track B scenario run")
    written: dict[str, str] = (man.get("outputs") or {}).get("files_written") or {}
    state = run / "rev_000" / "cycle_state.json"
    wbs = sorted((run / "rev_000").glob("MFA_DemandReview_PlannerWorkbook_*_TrackB_SYNTHETIC.xlsx"))
    if not state.is_file() or len(wbs) != 1:
        raise SystemExit("Track B run: cycle_state.json or the planner workbook is missing")

    def recorded(p: Path) -> str | None:
        return next((h for k, h in written.items() if k.endswith(f"{run.name}/rev_000/{p.name}")), None)

    for p in (state, wbs[0]):
        if recorded(p) != sha256(p):
            raise SystemExit(f"Track B run: {p.name} does not match its manifest hash; refusing to extract")
    st = json.loads(state.read_text(encoding="utf-8"))
    if st.get("track") != "B":
        raise SystemExit("cycle_state.json is not Track B")
    dataset = st.get("dataset", "M5")  # runs recorded before the marker existed are M5 scenarios
    if dataset not in ("M5", "SYNTHETIC"):
        raise SystemExit(f"cycle_state.json names an unknown dataset {dataset!r}; refusing to extract")
    wb = openpyxl.load_workbook(wbs[0], read_only=True, data_only=True)
    approvals = _sheet(wb["Approvals"], APPROVAL_COLUMNS)
    groups = _sheet(wb["Approval Groups"], GROUP_COLUMNS)
    wb.close()
    return {
        "track": "B",
        "synthetic": True,
        "dataset": dataset,
        "label": "Track B scenario. SYNTHETIC ADVANCE INFORMATION. Scenario analysis only; can never be published.",
        "identity": st.get("identity", {}),
        "counts": st.get("counts", {}),
        "approvals": approvals,
        "groups": groups,
        "source": {
            "run_id": st.get("run_id"),
            "revision": st.get("revision"),
            "git_revision": (man.get("git") or {}).get("revision"),
            "workbook": wbs[0].name,
            "workbook_sha256": sha256(wbs[0]),
            "cycle_state_sha256": sha256(state),
            "verified": True,
            "note": "Free-text input cells (decision, names, explanations) are not copied.",
        },
    }


def _dataset_counts(path: Path) -> dict[str, int]:
    """Rows per dataset code in a contract CSV (for the contents list; never typed by hand)."""
    if not path.is_file():
        return {}
    with path.open(newline="", encoding="utf-8") as fh:
        found = Counter(r.get("dataset") or "" for r in csv.DictReader(fh))
    return {d: found[d] for d in sorted(found) if d}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--export", required=True, type=Path)
    ap.add_argument("--trackb-run", type=Path)
    ap.add_argument("--out", type=Path, default=UI / "demo_bundle")
    a = ap.parse_args(argv)
    src = a.export.expanduser().resolve()
    try:
        x = load_export(src)
    except ExportInvalid as exc:
        print("Export refused:\n- " + "\n- ".join(exc.problems), file=sys.stderr)
        return 2
    out = a.out.expanduser().resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    copied = []
    listed = x.manifest.get("files") or {}
    # Every file the manifest lists (contract 1.1/1.2 adds definitions.json, decision_history.csv, review_history.csv),
    # plus the 1.0 files. load_export has already rejected path-like names, so each name is a plain file in src.
    for name in dict.fromkeys((*EXPORT_FILES, INVESTIGATION_HISTORY, *(listed if isinstance(listed, (dict, list)) else ()))):
        if not isinstance(name, str) or name == "manifest.json" or "/" in name or "\\" in name or name.startswith("."):
            continue
        if not (src / name).is_file():
            continue
        shutil.copyfile(src / name, out / name)
        copied.append(name)
    manifest = dict(x.manifest)
    removed = [k for k in ("planning_workbook",) if k in manifest]
    for k in removed:
        manifest.pop(k)
    manifest["package"] = {
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "built_from_run_id": x.manifest.get("run_id"),
        "removed_fields": removed,
        "sanitized": True,
        "approved_for_public_use": False,
        "synthetic": x.synthetic,  # SYNTHETIC planning rows (B3); the UI labels them as SYNTHETIC demonstration data
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    extra = []
    if a.trackb_run:
        (out / TRACKB_FILE).write_text(json.dumps(extract_trackb(a.trackb_run.expanduser().resolve()), indent=1), encoding="utf-8")
        extra.append(TRACKB_FILE)
    try:
        from adapters.evidence_provider import CommittedEvidenceProvider

        ev = CommittedEvidenceProvider()
        (out / PERFORMANCE_FILE).write_text(json.dumps(forecast_to_json(ev.forecast_evidence()), indent=1), encoding="utf-8")
        arms = {k: v.__dict__ for k, v in ev.arm_metrics().items()}
        pool = ev.benchmark_pool().__dict__
        (out / VALIDATION_FILE).write_text(json.dumps({"arms": arms, "pool": pool}, indent=1), encoding="utf-8")
        extra += [PERFORMANCE_FILE, VALIDATION_FILE]
    except Exception as exc:
        print(f"Committed evidence not packaged: {exc}", file=sys.stderr)
    from adapters.evidence_provider import REPO_ROOT

    reg = REPO_ROOT / REGISTERED_REPO_FILE
    if reg.is_file():  # the registered AI evaluation scores, copied byte for byte after checking they parse
        registered_from_json(json.loads(reg.read_text(encoding="utf-8")), REGISTERED_REPO_FILE)
        shutil.copyfile(reg, out / REGISTERED_FILE)
        extra.append(REGISTERED_FILE)
    else:
        print(f"Registered AI evaluation not packaged: {REGISTERED_REPO_FILE} is not in this checkout", file=sys.stderr)
    load_export(out)  # the package itself must pass the contract checks
    lines = [
        "# Data package contents",
        "",
        f"Built {manifest['package']['built_at']} from export run `{x.manifest.get('run_id')}`. "
        "Not approved for public use until the owner reviews this list.",
        "",
        "| File | sha256 | Holds |",
        "|---|---|---|",
    ]
    plan = "SYNTHETIC" if x.synthetic else "M5"
    counts = _dataset_counts(out / "exceptions.csv")
    exc_text = " and ".join(f"{n} {'FreshRetailNet demonstration' if d == 'FRN' else d} exceptions" for d, n in counts.items())
    frn_hist = " FRN benchmark rows (normalized)." if "FRN" in _dataset_counts(out / "forecast_history.csv") else ""
    holds = {
        "overview.json": f"{plan} Track A cycle summary (counts, development WAPE, bias, coverage)",
        "exceptions.csv": exc_text or "No exceptions",
        "forecast_history.csv": f"{plan} weekly sales and forecasts for surfaced series.{frn_hist}",
        "decisions.csv": "Track A planner decisions (header only when none exist)",
        "investigation_history.csv": "FRN weekly evidence rows for the demonstration cases (normalized), when present",
        "investigations.json": "Rule-based and recorded, re-verified investigations",
        "manifest.json": "Contract manifest without the planning_workbook pointer",
        "definitions.json": "Contract 1.1 definitions: metric units, allowed values and their text",
        "decision_history.csv": "Contract 1.1 decision history (header only when nothing was decided)",
        "review_history.csv": "Contract 1.1 exception review history (header only when nothing was reviewed)",
        TRACKB_FILE: "SYNTHETIC Track B approval scenario: counts and approval rows, no names or free text",
        PERFORMANCE_FILE: "Historical benchmark: M5 development backtest aggregates (model WAPE, horizon, coverage)",
        VALIDATION_FILE: "Phase 3 fix1 technical acceptance aggregates per investigator",
        REGISTERED_FILE: f"Registered AI evaluation scores (ADR-046, automated verification only), verbatim copy of {REGISTERED_REPO_FILE}",
    }
    for name in sorted(copied + ["manifest.json"] + extra):
        lines.append(f"| {name} | `{sha256(out / name)[:16]}…` | {holds.get(name, '')} |")
    lines += ["", "Never included: credentials, local paths, raw data, databases, planner workbooks, human-evaluation files."]
    (out / "PACKAGE_CONTENTS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Package written: {out.name}/ ({len(copied) + 1 + len(extra)} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
