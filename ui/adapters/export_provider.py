"""Backend export provider: reads the planning backend's UI export (contract version 1.0).

The export directory is fixed by configuration (``MFA_UI_EXPORT_DIR`` or the default ``runs/ui_export/current/``
of this checkout). Only the six contract file names are ever opened, read-only. A contract violation raises
``ExportInvalid`` with every problem found; the caller must show it and must not silently substitute other data.
"""

from __future__ import annotations

import csv
import dataclasses
import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from adapters.card_parser import parse_item
from adapters.contract import (
    ARMS,
    DATASETS,
    DECISIONS_COLUMNS,
    EXCEPTIONS_COLUMNS,
    EXPORT_FILES,
    FORECAST_HISTORY_COLUMNS,
    INVESTIGATION_FIELDS,
    MANIFEST_FIELDS,
    OVERVIEW_FIELDS,
    SCHEMA_MAJOR,
    SOURCE_TYPES,
    VERIFICATION_STATUSES,
    Decision,
    EvidenceItem,
    ExceptionRecord,
    Fact,
    Finding,
    Investigation,
    Overview,
    ProviderInfo,
    Recommendation,
    ToolStep,
)
from adapters.plain_parser import parse_line

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
INVESTIGATION_HISTORY = "investigation_history.csv"
INVESTIGATION_HISTORY_COLUMNS = (
    "investigation_id", "dataset", "product_id", "location_id", "period", "sales", "baseline", "forecast",
    "oos_pct", "discount_pct", "peer_median_ratio",
)
STALE_AFTER_DAYS = 14
INSUFFICIENT_LABEL = "insufficient evidence"


class ExportInvalid(ValueError):
    """The export violates contract 1.0. ``problems`` lists every violation found."""

    def __init__(self, problems: list[str], incompatible_version: bool = False) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems
        self.incompatible_version = incompatible_version


class ExportMissing(FileNotFoundError):
    """No export directory (or no manifest) at the configured location."""


def export_signature(directory: Path) -> tuple[tuple[str, int, int], ...]:
    sig = []
    for name in EXPORT_FILES:
        p = directory / name
        try:
            st = p.stat()
            sig.append((name, st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append((name, -1, -1))
    return tuple(sig)


# ---- value parsing -----------------------------------------------------------------------------------------------


def _is_iso_date(s: str) -> bool:
    if not _DATE.match(s):
        return False
    try:
        date.fromisoformat(s)
        return True
    except ValueError:
        return False


def valid_period(s: str) -> bool:
    """ISO date, ISO interval 'start/end', or 'start..end' (the Phase 3 card convention)."""
    for sep in ("/", ".."):
        if sep in s:
            a, b = s.split(sep, 1)
            return _is_iso_date(a) and _is_iso_date(b) and a <= b
    return _is_iso_date(s)


def valid_timestamp(s: str) -> bool:
    try:
        datetime.fromisoformat(s.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def _num(v: str | None, where: str, problems: list[str]) -> float | None:
    if v is None or v.strip() == "":
        return None
    try:
        x = float(v)
    except ValueError:
        problems.append(f"{where}: '{v}' is not a number")
        return None
    if math.isnan(x) or math.isinf(x):
        problems.append(f"{where}: non-finite value")
        return None
    return x


def _txt(v: str | None) -> str | None:
    if v is None:
        return None
    v = v.strip()
    return v or None


SYNTHETIC_CODE = "SYNTHETIC"  # a SYNTHETIC demonstration planning dataset (never M5 observations)
PLANNING_SLOT = "M5"  # the planning workspace's dataset slot; SYNTHETIC rows fill it, and every label then says SYNTHETIC


def _dataset(v: Any, where: str, problems: list[str]) -> str:
    """Dataset code of a row. SYNTHETIC rows take the planning slot so filters, Copilot, scenarios and decisions work
    unchanged; the export is then flagged synthetic and no M5 label is shown."""
    s = str(v or "").strip().upper()
    if s == SYNTHETIC_CODE:
        return PLANNING_SLOT
    if s not in DATASETS:
        problems.append(f"{where}: dataset '{v}' is not one of {', '.join((*DATASETS, SYNTHETIC_CODE))}")
    return s


def synthetic_declared(manifest: Any) -> bool:
    """The export declares SYNTHETIC demonstration data: dataset code SYNTHETIC in the manifest, or package.synthetic."""
    if not isinstance(manifest, dict):
        return False
    codes = {str(d).strip().upper() for d in manifest.get("datasets") or [] if isinstance(d, str)}
    pkg = manifest.get("package")
    return SYNTHETIC_CODE in codes or (isinstance(pkg, dict) and pkg.get("synthetic") is True)


# ---- loading ---------------------------------------------------------------------------------------------------


# Contract 1.1 additions, read when present and kept exactly as exported (docs/MFA_UI_Data_Contract.md).
EXCEPTION_EXT = ("deviation_units", "exception_reason", "observed_finding", "likely_cause", "recommended_next_step",
                 "responsible_owner", "exception_class", "priority_reason", "upside_exposure_usd", "downside_exposure_usd",
                 "exposure_limitation", "adjustment_status", "review_status", "review_reason", "reviewer", "reviewer_role",
                 "reviewed_at", "evidence_sufficiency", "category")  # category: optional product category (SYNTHETIC ids)
OVERVIEW_EXT = ("forecast_origin_week", "exposure_weeks", "publication_summary", "open_work", "rule_limitations",
                "no_proposal_reason", "suspected_data_errors_not_listed")
INVESTIGATION_EXT = ("display_status", "evidence_sufficient", "original_verification", "original_verifier_version",
                     "current_verification", "current_verifier_version", "verification_failures", "historical_recommendation",
                     "fallback_shown", "peer_comparison", "peer_count", "peers_needed", "conflicts", "evidence_limitations")
# Contract 1.2 (opt-in, ADR-045): seven investigation fields, used only when the manifest says 1.2 or later. null = not
# computed under the rules in force, so a null value is dropped, never shown as a status.
INVESTIGATION_EXT_12 = ("peer_status", "availability_status", "bias_status", "investigated_period_reason", "card_consistency",
                        "evidence_as_of", "claim_verification")
KNOWN_MINOR = 2  # the newest 1.x this interface reads in full


@dataclass(frozen=True)
class Export:
    directory: Path
    manifest: dict[str, Any]
    overviews: dict[str, Overview]
    exceptions: tuple[ExceptionRecord, ...]
    investigations: tuple[Investigation, ...]
    forecast_rows: tuple[dict[str, Any], ...]
    decisions: tuple[Decision, ...]
    warnings: tuple[str, ...]
    history_rows: tuple[dict[str, Any], ...] = ()
    workbook: dict[str, Any] | None = None  # {"name", "verified", "reason", "track", "revision", ...}; never a path
    hashes_verified: bool = False
    generated_age_days: float | None = None
    definitions: dict[str, Any] = field(default_factory=dict)  # contract 1.1 definitions.json (labels, units)
    synthetic: bool = False  # SYNTHETIC demonstration data in the planning slot; never labelled M5


def _read_json(p: Path, problems: list[str]) -> Any:
    try:
        with p.open(encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        problems.append(f"{p.name}: file missing")
    except (OSError, json.JSONDecodeError) as exc:
        problems.append(f"{p.name}: unreadable JSON ({exc})")
    return None


def _read_csv(p: Path, required: tuple[str, ...], problems: list[str], warnings: list[str]) -> list[dict[str, str]]:
    try:
        with p.open(encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            header = reader.fieldnames or []
            missing = [c for c in required if c not in header]
            if missing:
                problems.append(f"{p.name}: missing columns {', '.join(missing)}")
                return []
            extra = [c for c in header if c not in required]
            if extra:
                warnings.append(f"{p.name}: extra columns ignored ({', '.join(extra)})")
            return list(reader)
    except FileNotFoundError:
        problems.append(f"{p.name}: file missing")
    except (OSError, csv.Error, UnicodeDecodeError) as exc:
        problems.append(f"{p.name}: unreadable CSV ({exc})")
    return []


def check_manifest(m: Any, problems: list[str], warnings: list[str]) -> bool:
    """Returns False when the schema version is incompatible (nothing else is then trusted)."""
    if not isinstance(m, dict):
        problems.append("manifest.json: must be a JSON object")
        return True
    missing = [k for k in MANIFEST_FIELDS if k not in m]
    if missing:
        problems.append(f"manifest.json: missing fields {', '.join(missing)}")
    ver = str(m.get("schema_version", ""))
    mv = re.match(r"^(\d+)\.(\d+)$", ver)
    if not mv:
        problems.append(f"manifest.json: schema_version '{ver}' is not MAJOR.MINOR")
        return False
    if int(mv.group(1)) != SCHEMA_MAJOR:
        problems.append(
            f"manifest.json: schema_version {ver} is incompatible with this interface (supports {SCHEMA_MAJOR}.x)"
        )
        return False
    if int(mv.group(2)) > KNOWN_MINOR:
        warnings.append(f"Export schema {ver} is newer than 1.{KNOWN_MINOR}; fields added after 1.{KNOWN_MINOR} are ignored.")
    if not isinstance(m.get("live_ai", False), bool):
        problems.append("manifest.json: live_ai must be true or false")
    ds = m.get("datasets")
    if not isinstance(ds, list) or not ds:
        problems.append("manifest.json: datasets must be a non-empty list")
    else:
        for d in ds:
            _dataset(d, "manifest.json datasets", problems)
        codes = {str(d).strip().upper() for d in ds}
        if {"M5", SYNTHETIC_CODE} <= codes:
            problems.append("manifest.json: datasets lists both M5 and SYNTHETIC; they are never combined")
    pkg = m.get("package")
    if isinstance(pkg, dict) and "synthetic" in pkg and not isinstance(pkg["synthetic"], bool):
        problems.append("manifest.json: package.synthetic must be true or false")
    for k in ("generated_at",):
        if k in m and m[k] is not None and not valid_timestamp(str(m[k])):
            problems.append(f"manifest.json: {k} '{m[k]}' is not an ISO 8601 timestamp")
    if "data_as_of" in m and m["data_as_of"] is not None and not _is_iso_date(str(m["data_as_of"])[:10]):
        problems.append(f"manifest.json: data_as_of '{m['data_as_of']}' is not an ISO 8601 date")
    files = m.get("files")
    if not isinstance(files, (list, dict)):
        problems.append("manifest.json: files must be a list or an object")
    return True


def _overview(o: Any, where: str, problems: list[str]) -> Overview | None:
    if not isinstance(o, dict):
        problems.append(f"{where}: must be an object")
        return None
    missing = [k for k in OVERVIEW_FIELDS if k not in o]
    if missing:
        problems.append(f"{where}: missing fields {', '.join(missing)}")
        return None

    def f(k: str) -> float | None:
        v = o.get(k)
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            problems.append(f"{where}: {k} must be a number or null")
            return None
        return float(v)

    def i(k: str) -> int | None:
        v = f(k)
        return None if v is None else int(v)

    warnings = o.get("warnings") or []
    if not isinstance(warnings, list):
        problems.append(f"{where}: warnings must be a list")
        warnings = []
    return Overview(
        ext={k: o[k] for k in OVERVIEW_EXT if o.get(k) is not None},
        dataset=_dataset(o.get("dataset"), where, problems),
        evaluation_class=str(o.get("evaluation_class") or ""),
        model=str(o.get("model") or ""),
        wape_pct=f("wape_pct"),
        bias_pct=f("bias_pct"),
        coverage_pct=f("coverage_pct"),
        series_count=i("series_count"),
        forecast_horizon_weeks=i("forecast_horizon_weeks"),
        eligible_exceptions=i("eligible_exceptions"),
        surfaced_exceptions=i("surfaced_exceptions"),
        pending_decisions=i("pending_decisions"),
        published_status=o.get("published_status"),
        warnings=tuple(str(w) for w in warnings),
        source="overview.json",
    )


def _evidence(x: Any) -> EvidenceItem:
    """A single evidence item: a contract statement object, an older structured object, or a rendered string."""
    if isinstance(x, dict) and "statement" in x:
        _label, items = parse_line(str(x["statement"]), x.get("statement_class"), x.get("evidence_ids") or [])
        return items[0]
    if isinstance(x, str):
        return parse_item(x)
    if not isinstance(x, dict):
        return EvidenceItem(text=str(x))
    text = x.get("text")
    period = x.get("period")
    if not period and x.get("period_start"):
        ps, pe = x.get("period_start"), x.get("period_end") or x.get("period_start")
        period = ps if ps == pe else f"{ps}..{pe}"
    value = x.get("value")
    unit = x.get("unit")
    metric = x.get("metric")
    if not text:
        vt = "not available" if value is None else f"{value}{(' ' + unit) if unit else ''}"
        text = f"{metric or 'value'} = {vt}" + (f", {period}" if period else "")
    return EvidenceItem(
        text=str(text),
        metric=metric,
        value_text=None if value is None else str(value),
        value=float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None,
        unit=unit,
        period=period,
        period_start=x.get("period_start"),
        period_end=x.get("period_end"),
        location=x.get("location"),
        note=x.get("note"),
        available=value is not None or x.get("available", True) is True,
        evidence_id=x.get("evidence_id"),
        statement_class=x.get("statement_class"),
        id_basis="recorded" if x.get("evidence_id") else None,
    )


def _lines(raw: list[Any]) -> list[tuple[str | None, str | None, list[EvidenceItem]]]:
    """(finding label, statement class, items) per exported line."""
    out = []
    for x in raw:
        if isinstance(x, dict) and "statement" in x:
            label, items = parse_line(str(x["statement"]), x.get("statement_class"), x.get("evidence_ids") or [])
            out.append((label, x.get("statement_class"), items))
        else:
            key = x.get("finding") if isinstance(x, dict) else None
            cls = x.get("assessment") if isinstance(x, dict) else None
            out.append((key, cls, [_evidence(x)]))
    return out


def _investigation(o: Any, idx: int, problems: list[str]) -> Investigation | None:
    where = f"investigations.json[{idx}]"
    if not isinstance(o, dict):
        problems.append(f"{where}: must be an object")
        return None
    missing = [k for k in INVESTIGATION_FIELDS if k not in o]
    if missing:
        problems.append(f"{where}: missing fields {', '.join(missing)}")
        return None
    ds = _dataset(o.get("dataset"), where, problems)
    arm = str(o.get("arm") or "").upper()
    if arm not in ARMS:
        problems.append(f"{where}: arm '{o.get('arm')}' is not one of {', '.join(ARMS)}")
    vs = str(o.get("verification_status") or "")
    if vs not in VERIFICATION_STATUSES:
        problems.append(f"{where}: verification_status '{vs}' is not allowed")
    st = str(o.get("source_type") or "")
    if st not in SOURCE_TYPES:
        problems.append(f"{where}: source_type '{st}' is not one of {', '.join(SOURCE_TYPES)}")
    # Integrity rules: an AI output that failed verification can never be presented as an accepted AI response.
    if st == "recorded_ai" and vs not in ("accepted", "repaired"):
        problems.append(f"{where}: source_type recorded_ai requires verification_status accepted or repaired (got {vs})")
    if st == "recorded_ai" and not o.get("model"):
        problems.append(f"{where}: recorded_ai requires the exact model identity")
    if vs == "rejected" and st != "recorded_fallback":
        problems.append(f"{where}: a rejected output must be delivered as source_type recorded_fallback")
    if st == "deterministic" and o.get("model"):
        problems.append(f"{where}: deterministic investigations must not name an AI model")
    period = str(o.get("period") or "")
    if period and not valid_period(period):
        problems.append(f"{where}: period '{period}' is not an ISO 8601 date or interval")
    for k in ("facts", "supporting_evidence", "contradictory_evidence", "missing_information", "alternatives", "tool_trace"):
        if o.get(k) is not None and not isinstance(o.get(k), list):
            problems.append(f"{where}: {k} must be a list")
            return None

    facts = []
    for label, cls, items in _lines(o.get("facts") or []):
        for it in items:
            facts.append(Fact(label=str(it.metric or label or "Fact"), statement_class=str(cls or "OBSERVED FACT"), item=it))
    groups: dict[str, list[EvidenceItem]] = {}
    assess: dict[str, str] = {}
    for label, cls, items in _lines(o.get("supporting_evidence") or []):
        key = label or "supporting evidence"
        groups.setdefault(key, []).extend(items)
        if cls:
            assess.setdefault(key, str(cls).replace("_", " ").upper())
    contra_groups: dict[str, list[EvidenceItem]] = {}
    action_contra: list[EvidenceItem] = []
    for label, _cls, items in _lines(o.get("contradictory_evidence") or []):
        key = (label or "").removeprefix("against ").strip()
        if not key or key == "the action":
            action_contra.extend(items)
        else:
            contra_groups.setdefault(key, []).extend(items)
    findings = tuple(
        Finding(
            label=k.replace("_", " "),
            assessment=assess.get(k, "OBSERVED PATTERN"),
            supporting=tuple(v),
            contradicting=tuple(contra_groups.get(k, [])),
        )
        for k, v in groups.items()
    )
    orphan_contra = [it for k, v in contra_groups.items() if k not in groups for it in v]
    # Contract 1.0 has no evidence_sufficient field; the backend states it as the finding "insufficient evidence".
    stated_insufficient = INSUFFICIENT_LABEL in groups
    rec = o.get("recommendation")
    if isinstance(rec, dict):
        reco = Recommendation(
            label=str(rec.get("label") or rec.get("action") or "not recorded"),
            action_code=rec.get("action"),
            owner=rec.get("owner"),
            approval_required=rec.get("approval_required"),
            review=rec.get("review"),
            changes_if=rec.get("changes_if"),
            evidence_sufficient=rec.get("evidence_sufficient"),
        )
    else:
        reco = Recommendation(
            label=str(rec or "not recorded"),
            action_code=str(rec) if rec else None,
            owner=o.get("responsible_function"),
            approval_required=o.get("approval_required"),
            review=o.get("review_timing"),
            changes_if=o.get("changes_if"),
            evidence_sufficient=o.get("evidence_sufficient", False if stated_insufficient else None),
        )
    trace: list[ToolStep] = []
    for s in o.get("tool_trace") or []:
        if not isinstance(s, dict) or "tool" not in s:
            problems.append(f"{where}: every tool_trace entry needs a tool name")
            continue
        trace.append(
            ToolStep(
                ts_utc=s.get("ts_utc"),
                round=s.get("step", s.get("round")),
                tool=str(s["tool"]),
                status=str(s.get("status", "")),
                params=dict(s.get("params") or {}),
                evidence_ids=tuple(s.get("evidence_ids") or []),
                kind="deterministic" if st == "deterministic" else "recorded",
                records=s.get("evidence_records"),
            )
        )
    return Investigation(
        investigation_id=str(o["investigation_id"]),
        exception_id=str(o["exception_id"]),
        dataset=ds,
        product_id=str(o["product_id"]),
        location_id=str(o["location_id"]),
        period=period,
        arm=arm,
        model=o.get("model"),
        verification_status=vs,
        source_type=st,
        facts=tuple(facts),
        findings=findings,
        action_contradicting=tuple(action_contra + orphan_contra),
        action_supporting_ids=(),
        missing_information=tuple(str(m) for m in (o.get("missing_information") or [])),
        recommendation=reco,
        alternatives=tuple(_evidence(a) for a in (o.get("alternatives") or [])),
        tool_trace=tuple(trace),
        notice=o.get("display_status") or o.get("notice"),
        rationale=o.get("rationale") if st == "recorded_ai" else None,
        ext={k: o[k] for k in INVESTIGATION_EXT if k in o},
        verification_failures=tuple(o.get("verification_failures") or []),
        fallback_card_arm="B" if st == "recorded_fallback" else None,
        provenance="investigations.json",
    )


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_hashes(directory: Path, manifest: dict[str, Any], problems: list[str]) -> bool:
    """Every file the manifest lists must exist with the recorded sha256 (contract 1.0: check before showing)."""
    files = manifest.get("files")
    if not isinstance(files, dict):
        return False
    checked = 0
    for name, meta in files.items():
        n = str(name)
        if "/" in n or "\\" in n or n.startswith(".") or n == "manifest.json":
            problems.append(f"manifest.json: file name '{n}' is not allowed")
            continue
        p = directory / n
        if not p.is_file():
            if n == INVESTIGATION_HISTORY:
                continue
            problems.append(f"{n}: listed in the manifest but missing")
            continue
        want = meta.get("sha256") if isinstance(meta, dict) else None
        if not want:
            problems.append(f"{n}: manifest has no sha256")
            continue
        if _sha256(p) != want:
            problems.append(f"{n}: content does not match the manifest hash (partial, edited or corrupt file)")
            continue
        checked += 1
    return checked > 0


def _workbook(directory: Path, manifest: dict[str, Any], warnings: list[str]) -> dict[str, Any] | None:
    """The planner workbook the export names. Only its file name is ever shown; the file must sit under runs/."""
    wb = manifest.get("planning_workbook")
    if not isinstance(wb, dict) or not wb.get("file"):
        return None
    rel = str(wb["file"]).replace("\\", "/")
    out = {
        "name": rel.rsplit("/", 1)[-1],
        "track": wb.get("track"),
        "revision": wb.get("revision"),
        "forecast_run_id": wb.get("forecast_run_id"),
        "policy_version": wb.get("policy_version"),
        "verified": False,
        "reason": "",
        "_path": None,
    }
    if rel.startswith("/") or ".." in rel.split("/") or not rel.startswith("runs/"):
        out["reason"] = "named outside the runs folder; not opened"
        return out
    # The export folder is <project>/runs/ui_export/current, so the project root is three levels up.
    root = directory.parent.parent.parent
    p = (root / rel).resolve()
    if not p.is_relative_to((root / "runs").resolve()):
        out["reason"] = "named outside the runs folder; not opened"
        return out
    if not p.is_file():
        out["reason"] = "not present on this computer (export copied without the workbook)"
        return out
    if wb.get("sha256") and _sha256(p) != wb["sha256"]:
        out["reason"] = "does not match the hash in the export; not offered"
        warnings.append("The planner workbook named by the export does not match its recorded hash.")
        return out
    out.update(verified=True, reason="hash verified", _path=p)
    return out


def load_export(directory: Path) -> Export:
    """Load and validate every contract file. Raises ExportMissing or ExportInvalid."""
    if not directory.is_dir() or not (directory / "manifest.json").is_file():
        raise ExportMissing(str(directory))
    problems: list[str] = []
    warnings: list[str] = []
    manifest = _read_json(directory / "manifest.json", problems)
    if not check_manifest(manifest, problems, warnings):
        raise ExportInvalid(problems, incompatible_version=True)
    hashes_ok = verify_hashes(directory, manifest, problems) if isinstance(manifest, dict) else False
    if not hashes_ok and not problems:
        warnings.append("The manifest carries no file hashes, so file integrity could not be checked.")
    if problems:
        raise ExportInvalid(problems)
    if manifest.get("live_ai"):
        problems.append("manifest.json: live_ai is true, but this interface displays recorded or rule-based results only")
    age = None
    try:
        gen = datetime.fromisoformat(str(manifest.get("generated_at")).replace("Z", "+00:00"))
        age = (datetime.now(gen.tzinfo) - gen).total_seconds() / 86400
        if age > STALE_AFTER_DAYS:
            warnings.append(f"This export was generated {int(age)} days ago; a newer planning cycle may exist.")
    except (TypeError, ValueError):
        pass

    ov_raw = _read_json(directory / "overview.json", problems)
    overviews: dict[str, Overview] = {}
    ov_list = ov_raw if isinstance(ov_raw, list) else [ov_raw] if ov_raw is not None else []
    for i, o in enumerate(ov_list):
        ov = _overview(o, f"overview.json[{i}]", problems)
        if ov:
            overviews[ov.dataset] = ov

    exc_rows = _read_csv(directory / "exceptions.csv", EXCEPTIONS_COLUMNS, problems, warnings)
    exceptions: list[ExceptionRecord] = []
    seen: set[str] = set()
    for n, r in enumerate(exc_rows, start=2):
        where = f"exceptions.csv line {n}"
        ds = _dataset(r.get("dataset"), where, problems)
        eid = _txt(r.get("exception_id"))
        if not eid:
            problems.append(f"{where}: exception_id is empty")
            continue
        if eid in seen:
            problems.append(f"{where}: duplicate exception_id {eid}")
        seen.add(eid)
        period = _txt(r.get("period")) or ""
        if not valid_period(period):
            problems.append(f"{where}: period '{period}' is not an ISO 8601 date or interval")
        exposure = _num(r.get("exposure_usd"), f"{where} exposure_usd", problems)
        if ds == "FRN" and exposure is not None:
            problems.append(f"{where}: FreshRetailNet rows must not carry financial values (exposure_usd must be empty)")
        exceptions.append(
            ExceptionRecord(
                exception_id=eid,
                dataset=ds,
                product_id=_txt(r.get("product_id")) or "",
                location_id=_txt(r.get("location_id")) or "",
                period=period,
                actual=_num(r.get("actual"), f"{where} actual", problems),
                forecast=_num(r.get("forecast"), f"{where} forecast", problems),
                deviation_pct=_num(r.get("deviation_pct"), f"{where} deviation_pct", problems),
                priority=_num(r.get("priority"), f"{where} priority", problems),
                severity=_txt(r.get("severity")),
                status=_txt(r.get("status")) or "not recorded",
                investigation_id=_txt(r.get("investigation_id")),
                exposure_usd=None if ds == "FRN" else exposure,
                recommended_next_step=_txt(r.get("recommended_next_step")),
                ext={k: v for k in EXCEPTION_EXT if (v := _txt(r.get(k)))},
            )
        )

    mm = re.match(r"^\d+\.(\d+)$", str(manifest.get("schema_version", "")) if isinstance(manifest, dict) else "")
    minor = int(mm.group(1)) if mm else 0
    inv_raw = _read_json(directory / "investigations.json", problems)
    investigations: list[Investigation] = []
    if inv_raw is not None:
        if not isinstance(inv_raw, list):
            problems.append("investigations.json: must be a JSON array")
        else:
            for i, o in enumerate(inv_raw):
                inv = _investigation(o, i, problems)
                if inv:
                    if minor >= 2 and isinstance(o, dict):  # 1.2 fields, only from a 1.2 export
                        added = {k: o[k] for k in INVESTIGATION_EXT_12 if o.get(k) is not None}
                        inv = dataclasses.replace(inv, ext={**inv.ext, **added})
                    investigations.append(inv)
    known = {e.exception_id for e in exceptions}
    for inv in investigations:
        if inv.exception_id not in known:
            warnings.append(f"Investigation {inv.investigation_id} refers to an exception not in exceptions.csv")

    fh_rows = _read_csv(directory / "forecast_history.csv", FORECAST_HISTORY_COLUMNS, problems, warnings)
    forecast_rows: list[dict[str, Any]] = []
    for n, r in enumerate(fh_rows, start=2):
        where = f"forecast_history.csv line {n}"
        ds = _dataset(r.get("dataset"), where, problems)
        period = _txt(r.get("period")) or ""
        if not valid_period(period):
            problems.append(f"{where}: period '{period}' is not an ISO 8601 date or interval")
        forecast_rows.append(
            {
                "dataset": ds,
                "product_id": _txt(r.get("product_id")) or "",
                "location_id": _txt(r.get("location_id")) or "",
                "period": period,
                "period_start": period.split("..")[0].split("/")[0],
                "actual": _num(r.get("actual"), f"{where} actual", problems),
                "forecast": _num(r.get("forecast"), f"{where} forecast", problems),
                "p10": _num(r.get("p10"), f"{where} p10", problems),
                "p90": _num(r.get("p90"), f"{where} p90", problems),
                "forecast_origin": _txt(r.get("forecast_origin")),
                "model": _txt(r.get("model")),
                "track": _txt(r.get("track")),
            }
        )
        if len(problems) > 200:
            break

    dec_rows = _read_csv(directory / "decisions.csv", DECISIONS_COLUMNS, problems, warnings)
    decisions: list[Decision] = []
    for n, r in enumerate(dec_rows, start=2):
        where = f"decisions.csv line {n}"
        ds = _dataset(r.get("dataset"), where, problems)
        if ds == "FRN":
            problems.append(f"{where}: FreshRetailNet records must not appear in planning decisions")
        appr = _txt(r.get("approved_at"))
        if appr and not valid_timestamp(appr):
            problems.append(f"{where}: approved_at '{appr}' is not an ISO 8601 timestamp")
        did = _txt(r.get("decision_id"))
        if not did:
            problems.append(f"{where}: decision_id is empty")
            continue
        decisions.append(
            Decision(
                decision_id=did,
                exception_id=_txt(r.get("exception_id")),
                dataset=ds,
                product_id=_txt(r.get("product_id")) or "",
                location_id=_txt(r.get("location_id")) or "",
                baseline=_num(r.get("baseline"), f"{where} baseline", problems),
                proposed=_num(r.get("proposed"), f"{where} proposed", problems),
                decision=_txt(r.get("decision")),
                status=_txt(r.get("status")),
                reason=_txt(r.get("reason")),
                owner=_txt(r.get("owner")),
                approved_at=appr,
            )
        )
    history: list[dict[str, Any]] = []
    if (directory / INVESTIGATION_HISTORY).is_file():
        for n, r in enumerate(_read_csv(directory / INVESTIGATION_HISTORY, INVESTIGATION_HISTORY_COLUMNS, problems, warnings), start=2):
            where = f"{INVESTIGATION_HISTORY} line {n}"
            period = _txt(r.get("period")) or ""
            if not valid_period(period):
                problems.append(f"{where}: period '{period}' is not an ISO 8601 date")
            row: dict[str, Any] = {"investigation_id": _txt(r.get("investigation_id")) or "",
                                   "dataset": _dataset(r.get("dataset"), where, problems), "period": period}
            for c in ("sales", "baseline", "forecast", "oos_pct", "discount_pct", "peer_median_ratio"):
                row[c] = _num(r.get(c), f"{where} {c}", problems)
            history.append(row)
    else:
        warnings.append("investigation_history.csv is not in this export; weekly history comes from forecast_history.csv only.")
    # Row counts must match the manifest (a truncated file with a re-written hash is still caught here).
    files = manifest.get("files") if isinstance(manifest.get("files"), dict) else {}
    counts = {"exceptions.csv": len(exc_rows), "forecast_history.csv": len(fh_rows), "decisions.csv": len(dec_rows),
              "investigations.json": len(inv_raw) if isinstance(inv_raw, list) else None,
              INVESTIGATION_HISTORY: len(history) if history else None}
    for name, n in counts.items():
        meta = files.get(name)
        if isinstance(meta, dict) and meta.get("rows") is not None and n is not None and int(meta["rows"]) != n:
            problems.append(f"{name}: {n} rows, but the manifest records {meta['rows']}")
    definitions: dict[str, Any] = {}
    if (directory / "definitions.json").is_file():  # contract 1.1
        d = _read_json(directory / "definitions.json", problems)
        if isinstance(d, dict):
            definitions = d
    # The planning rows must agree with the manifest: a SYNTHETIC export holds no M5 row, an M5 export no SYNTHETIC row,
    # so real M5 values are never labelled SYNTHETIC and SYNTHETIC values never labelled M5.
    raw = [*exc_rows, *fh_rows, *dec_rows, *(o for o in (inv_raw if isinstance(inv_raw, list) else []) if isinstance(o, dict))]
    codes = {str(r.get("dataset") or "").strip().upper() for r in raw}
    if synthetic_declared(manifest) and "M5" in codes:
        problems.append("SYNTHETIC export: rows with dataset M5 found; SYNTHETIC and M5 data are never combined")
    if not synthetic_declared(manifest) and SYNTHETIC_CODE in codes:
        problems.append("rows with dataset SYNTHETIC found, but the manifest does not declare SYNTHETIC")
    if problems:
        raise ExportInvalid(problems[:60] + ([f"... and {len(problems) - 60} more"] if len(problems) > 60 else []))
    return Export(
        directory=directory,
        manifest=manifest,
        overviews=overviews,
        exceptions=tuple(exceptions),
        investigations=tuple(investigations),
        forecast_rows=tuple(forecast_rows),
        decisions=tuple(decisions),
        warnings=tuple(warnings),
        history_rows=tuple(history),
        workbook=_workbook(directory, manifest, warnings),
        hashes_verified=hashes_ok,
        generated_age_days=age,
        definitions=definitions,
        synthetic=synthetic_declared(manifest),
    )


class BackendExportProvider:
    """Provider over a validated backend export (contract 1.x; 1.1 fields used when present). Reads only what the export contains.

    Fields the export does not carry (owner, review timing, "changes if", next-week outcome, AI run cost) are reported
    as absent; they are never filled from another source.
    """

    kind = "backend_export"
    #: Investigation fields the backend computes but the export does not carry (reported on screen and in docs).
    #: Contract 1.1 added responsible function, review timing, changing conditions, evidence sufficiency and display status.
    NOT_EXPORTED = ("recorded AI rationale",)

    def __init__(self, export: Export, label: str = "Backend planning export") -> None:
        self._x = export
        self._label = label
        self._catalogues: dict[str, Any] = {}

    @property
    def export(self) -> Export:
        return self._x

    def info(self) -> ProviderInfo:
        m = self._x.manifest
        return ProviderInfo(
            kind="backend_export",
            label=self._label,
            location=self._x.directory.name,
            run_id=str(m.get("run_id") or ""),
            source_commit=str(m.get("source_commit") or ""),
            generated_at=str(m.get("generated_at") or ""),
            data_as_of=str(m.get("data_as_of") or ""),
            live_ai=bool(m.get("live_ai")),
            notes=self._x.warnings,
        )

    def definitions(self) -> dict[str, Any]:
        """definitions.json (contract 1.1): display labels for review statuses, exception classes and metrics."""
        return self._x.definitions

    def schema_version(self) -> str:
        return str(self._x.manifest.get("schema_version") or "")

    def datasets(self) -> tuple[str, ...]:
        ds = [PLANNING_SLOT if str(d).upper() == SYNTHETIC_CODE else str(d).upper() for d in self._x.manifest.get("datasets", [])]
        return tuple(d for d in DATASETS if d in ds)

    @property
    def synthetic(self) -> bool:
        """SYNTHETIC demonstration data fills the planning slot (labels say SYNTHETIC, never M5)."""
        return self._x.synthetic

    def overview(self, dataset: str) -> Overview | None:
        return self._x.overviews.get(dataset)

    def exceptions(self, dataset: str) -> list[ExceptionRecord]:
        return [e for e in self._x.exceptions if e.dataset == dataset]

    def all_exceptions(self) -> list[ExceptionRecord]:
        return list(self._x.exceptions)

    def investigations_for(self, exception_id: str) -> dict[str, Investigation]:
        out: dict[str, Investigation] = {}
        for inv in self._x.investigations:
            if inv.exception_id == exception_id:
                out[inv.arm] = inv
        return out

    def all_investigations(self) -> list[Investigation]:
        return list(self._x.investigations)

    def catalogue(self, exception_id: str) -> Any:
        from adapters.evidence_provider import CaseCatalogue

        if exception_id not in self._catalogues:
            cat = CaseCatalogue()
            for arm, inv in self.investigations_for(exception_id).items():
                for f in inv.facts:
                    if f.item:
                        cat.add(f.item, arm)
                for fd in inv.findings:
                    for it in (*fd.supporting, *fd.contradicting):
                        cat.add(it, arm)
                for it in (*inv.action_contradicting, *inv.alternatives):
                    cat.add(it, arm)
            self._catalogues[exception_id] = cat
        return self._catalogues[exception_id]

    def outcome_for(self, exception_id: str) -> None:
        return None  # contract 1.0 carries no after-the-fact outcome

    def adopted_alternative(self, exception_id: str, arm: str) -> None:
        return None

    def question_for(self, exception_id: str) -> None:
        return None

    def answer_evidence(self, exception_id: str) -> list[EvidenceItem]:
        return []

    def case_history(self, exception_id: str) -> list[dict[str, Any]] | None:
        """Recorded weekly rows for the case: investigation_history.csv (FRN) or forecast_history.csv (M5)."""
        invs = self.investigations_for(exception_id)
        exc = next((e for e in self._x.exceptions if e.exception_id == exception_id), None)
        ids = {i.investigation_id for i in invs.values()} | ({exc.investigation_id} if exc and exc.investigation_id else set())
        rows = [r for r in self._x.history_rows if r["investigation_id"] in ids]
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            out.setdefault(r["period"], {"period": r["period"], "sales": r["sales"], "forecast": r["forecast"],
                                         "baseline": r["baseline"], "oos_pct": r["oos_pct"],
                                         "discount_pct": r["discount_pct"], "peer_median_ratio": r["peer_median_ratio"]})
        if not out and exc is not None:
            for r in self.forecast_history(exc.dataset, exc.product_id, exc.location_id) or []:
                out.setdefault(r["period_start"], {"period": r["period_start"], "sales": r["actual"], "forecast": r["forecast"],
                                                   "p10": r["p10"], "p90": r["p90"], "forecast_origin": r["forecast_origin"]})
        return [out[k] for k in sorted(out)] or None

    def forecast_history(self, dataset: str, product_id: str, location_id: str) -> list[dict[str, Any]] | None:
        rows = [
            r
            for r in self._x.forecast_rows
            if r["dataset"] == dataset and r["product_id"] == product_id and r["location_id"] == location_id
        ]
        return rows or None

    def forecast_series(self, dataset: str) -> list[tuple[str, str]]:
        return sorted({(r["product_id"], r["location_id"]) for r in self._x.forecast_rows if r["dataset"] == dataset})

    def decisions(self) -> list[Decision]:
        return list(self._x.decisions)

    def workbook(self) -> dict[str, Any] | None:
        wb = self._x.workbook
        return {k: v for k, v in wb.items() if k != "_path"} if wb else None

    def workbook_bytes(self) -> bytes | None:
        """The planner workbook, only when it is present locally and its hash matched."""
        wb = self._x.workbook
        if not wb or not wb.get("verified") or not wb.get("_path"):
            return None
        return Path(wb["_path"]).read_bytes()

    def workbooks(self) -> list[Path]:
        return []
