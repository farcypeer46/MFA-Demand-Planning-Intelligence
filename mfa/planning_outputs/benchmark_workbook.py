"""Separate workbook for the FreshRetailNet (FRN) investigation benchmark (ADR-029/037). It shares no table, number or
decision with the M5 plan: quantities are normalized, there are no dollars, and nothing here can be approved."""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from mfa.config import Config
from mfa.planning_outputs import workbook as w
from mfa.planning_outputs.investigations import InvestigationRecord, frn_demonstrations, frn_history

FILE = "MFA_Investigation_Benchmark_FRN.xlsx"
STATUS = (
    "FRN benchmark: separate from the M5 plan | normalized quantities | no dollar values | nothing to approve"
)


def benchmark_path(cfg: Config) -> Path:
    return cfg.path("runs") / "investigation_benchmark" / FILE


def _row(r: InvestigationRecord) -> dict[str, str]:
    d = r.model_dump()
    return {
        "product_id": r.product_id,
        "location_id": r.location_id,
        "week": r.period.replace("/", " to "),
        "arm_label": r.arm_label,
        "display_status": r.display_status,
        "original": r.original_verification.replace("_", " "),
        "current": r.current_verification.replace("_", " "),
        "versions": f"rules {r.ruleset_version}, prompt {r.prompt_version or 'none'}",
        "failures": "\n".join(f"- {x}" for x in r.verification_failures) or "None",
        "historical": r.historical_recommendation or "Not an AI answer",
        "recommendation": r.recommendation,
        "supporting": w._bullets(d["explanations"] or d["supporting_evidence"]),
        "contradictory": w._bullets(d["contradictory_evidence"]),
        "facts": w._bullets(d["facts"]),
        "missing": "\n".join(f"- {x}" for x in r.missing_information) or "None listed",
        "owner": r.responsible_function,
        "refs": f"{r.evidence_references} checked",
        "steps": str(len(r.tool_trace)),
        "investigation_id": r.investigation_id,
    }


def build_benchmark(cfg: Config) -> Workbook:
    recs = frn_demonstrations(cfg)
    hist = frn_history(cfg)
    ai = [r for r in recs if r.original_verification != "not_applicable"]
    n_orig = sum(r.original_verification in ("accepted", "repaired") for r in ai)
    n_now = sum(r.current_verification in ("accepted", "repaired") for r in ai)
    wb = Workbook()
    first = wb.active
    assert isinstance(first, Worksheet)
    first.title = "Read Me"
    notes = [
        (
            "What this is",
            "Five real retail exceptions, each investigated by fixed rules and by two recorded Claude runs.",
        ),
        (
            "What it is not",
            "Not part of the M5 demand plan. No figure here enters a forecast, an approval or a dollar total.",
        ),
        (
            "Quantities",
            "Sales are normalized units, not pieces. Prices, stock and lost demand are not in the data.",
        ),
        (
            "Recorded AI",
            "Claude outputs were recorded in the Phase 3 development pilot. No model was called for this file.",
        ),
        (
            "Accepted / repaired / rejected",
            "Every AI answer is checked against the evidence. A rejected answer is not shown; the rule-based one replaces it.",
        ),
        (
            "Original and current verification",
            "The answers were first checked with verifier 1.0. The corrected verifier 2.0 also checks what the evidence "
            f"says. Of {len(ai)} recorded answers, {n_orig} passed originally and {n_now} pass now. Verifier 2.0 results "
            f"come from {ai[0].current_verification_source or 'no source: not established'}.",
        ),
        (
            "What acceptance means",
            "The citations and structure passed the checks. It does not mean the advice is right.",
        ),
    ]
    w._draw(
        first,
        w.TableSpec(
            "Investigation benchmark",
            "How the investigation tool behaves on real store data.",
            [w.Col("a", "Topic", 30), w.Col("b", "Meaning", 110)],
            [{"a": a, "b": b} for a, b in notes],
            "B5",
        ),
        STATUS,
    )
    cols = [
        w.Col("product_id", "Product", 14),
        w.Col("location_id", "Store", 12),
        w.Col("week", "Week", 24),
        w.Col("arm_label", "Investigator", 34),
        w.Col("display_status", "What is shown", 36),
        w.Col("original", "Original verification (1.0)", 16),
        w.Col("current", "Current verification (2.0)", 16),
        w.Col("recommendation", "Suggested next step", 34),
        w.Col("supporting", "Evidence for", 60),
        w.Col("contradictory", "Evidence against", 52),
        w.Col("facts", "Observed facts", 48),
        w.Col("missing", "What we do not know", 36),
        w.Col("owner", "Owner", 22),
        w.Col("failures", "Why the current check rejects it", 46),
        w.Col("historical", "What the AI answer had recommended", 30),
        w.Col("versions", "Versions", 26),
        w.Col("refs", "Evidence records", 13),
        w.Col("steps", "Steps", 8),
        w.Col("investigation_id", "Investigation ID", 28),
    ]
    w._draw(
        wb.create_sheet("Investigations"),
        w.TableSpec("Investigations", "Compare the three investigators on the same case.", cols,
                    [_row(r) for r in recs], "D5", row_height=200),
        STATUS,
    )  # fmt: skip
    hcols = [
        w.Col("product_id", "Product", 14),
        w.Col("location_id", "Store", 12),
        w.Col("period", "Week starting", 14, w.DATE),
        w.Col("sales", "Sales (normalized)", 12, "0.00"),
        w.Col("forecast", "Forecast made the week before", 14, "0.00"),
        w.Col("oos_pct", "Out of stock, % of hours", 13, "0.0"),
        w.Col("discount_pct", "Discount, %", 11, "0.0"),
        w.Col("peer_median_ratio", "Comparable stores vs their average", 16, "0.00"),
        w.Col("investigation_id", "Investigation ID", 28),
    ]
    rows = [{**r, "period": w.as_date(r["period"])} for r in w.records(hist)]
    w._draw(
        wb.create_sheet("History"),
        w.TableSpec(
            "History up to each investigated week",
            "Nothing after the investigated week is shown.",
            hcols,
            rows,
            "D5",
        ),
        STATUS,
    )
    return wb


def write_benchmark(cfg: Config) -> Path:
    path = benchmark_path(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    build_benchmark(cfg).save(tmp)
    tmp.replace(path)
    return path
