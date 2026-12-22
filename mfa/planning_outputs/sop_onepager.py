"""One-page demand review summary for the S&OP meeting (P4-22/P5-01, ADR-037).

The same sections feed the Markdown file, the PDF and the Management Summary sheet. Every number is read from the
planning database; missing values print as "not available". The page makes no claim about planner performance, time
saved, money saved or lost, or AI improving the forecast.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from mfa.config import Config
from mfa.planning_outputs import plan_views as pv
from mfa.planning_outputs.finance import EXPOSURE_NOTE, PRICE_BASIS, VALUE_LABEL

NA = "not available"
MODEL_NAME = {
    "champion": "Selected forecast (champion)",
    "lgbm": "LightGBM for every item",
    "ets": "Exponential smoothing (ETS)",
    "snaive": "Same week last year (seasonal naive)",
    "planner_proxy_i0": "Spreadsheet-style baseline (planner proxy, a documented assumption)",
}
TOP_N = 5


def usd(x: float | None) -> str:
    if x is None or pd.isna(x):
        return NA
    return f"-${abs(x):,.0f}" if x < 0 else f"${x:,.0f}"


def pct(x: float | None, digits: int = 1, signed: bool = False) -> str:
    if x is None or pd.isna(x):
        return NA
    return f"{x:+.{digits}%}" if signed else f"{x:.{digits}%}"


def week(cyc: dict[str, Any], idx: int) -> str:
    return str(cyc["context"]["week_start"].get(str(idx), f"week {idx}"))


def identity(con: duckdb.DuckDBPyConnection, cyc: dict[str, Any]) -> list[tuple[str, str]]:
    """What every output states about itself."""
    c, w = cyc["context"], int(cyc["as_of_week_idx"])
    return [
        ("Planning cycle", str(cyc["cycle"])),
        ("Data through", f"week starting {week(cyc, w)}"),
        ("Forecast weeks", f"{week(cyc, w + 1)} to {week(cyc, w + int(c['horizon']))} (weeks starting)"),
        ("Plan status", pv.published_status(con, cyc)),
        ("Information track", str(c["track_label"])),
        ("Data", f"{c['data_label']} ({c['evaluation_class']})"),
        ("Cycle run", f"{cyc['run_id']}, revision {int(cyc['revision'])}"),
        ("Forecast run", str(c["evidence_run_id"])),
        ("Approval policy", str(cyc["policy_version"])),
    ]


def next_action(cyc: dict[str, Any], pop: dict[str, int]) -> tuple[str, str]:
    """(who, what) for the next step."""
    if cyc["track"] == "B":
        return "Demand planner", "Review the scenario. It is for analysis only and can never be published."
    if cyc["plan_state"] == "PUBLISHED":
        return "Supply planning", "Use the published plan. Reopen it only with a reason."
    if pop["awaiting_manager"] or pop["exceptions_escalated"]:  # an open manager item comes first
        return (
            "Planning manager",
            f"Decide {pop['awaiting_manager']} escalated change(s) and {pop['exceptions_escalated']} escalated "
            "exception(s).",
        )
    todo = [f"decide {pop['awaiting_planner']} change(s)"] if pop["awaiting_planner"] else []
    if pop["exceptions_pending_review"]:
        todo.append(f"review {pop['exceptions_pending_review']} exception(s)")
    text = " and ".join([*todo]) or "enter any last adjustments"
    return "Demand planner", f"{text[0].upper()}{text[1:]}, then release the plan."


def _bias_lines(cyc: dict[str, Any]) -> list[str]:
    seg = pd.DataFrame(cyc["context"]["bias_by_segment"])
    seg = seg[seg["actual"] > 0].assign(bias=lambda d: d["signed_error"] / d["actual"])
    if seg.empty:
        return [f"Recent bias by category and region: {NA}."]
    order = seg.sort_values("signed_error", kind="stable")
    hi, lo = order.iloc[-1], order.iloc[0]
    out = []
    if hi["signed_error"] > 0:
        out.append(
            f"Forecast most above sales: {hi['cat_id']} in {hi['state_id']} "
            f"({pct(hi['bias'], signed=True)}, {hi['signed_error']:,.0f} units over the last 13 weeks)."
        )
    if lo["signed_error"] < 0:
        out.append(
            f"Forecast most below sales: {lo['cat_id']} in {lo['state_id']} "
            f"({pct(lo['bias'], signed=True)}, {lo['signed_error']:,.0f} units over the last 13 weeks)."
        )
    return out


def performance_lines(cyc: dict[str, Any]) -> list[str]:
    m = cyc["context"]["metrics"]
    ch = m["champion"]
    out = [
        f"Selected forecast: WAPE {pct(ch['wape'])} (accuracy {pct(max(0.0, 1 - ch['wape']))}), "
        f"bias {pct(ch['bias'], 2, signed=True)}, P10-P90 range held {pct(ch['coverage'])} of sales (target 80%).",
    ]
    base = [f"{MODEL_NAME[k]} {pct(m[k]['wape'])}" for k in ("snaive", "planner_proxy_i0") if k in m]
    if base:
        out.append("WAPE of the simple baselines on the same weeks: " + "; ".join(base) + ".")
    if "lgbm" in m and m["lgbm"]["wape"] < ch["wape"]:
        gap = 100 * (ch["wape"] - m["lgbm"]["wape"])
        out.append(
            f"LightGBM alone has a {gap:.2f}-point lower WAPE but {pct(m['lgbm']['bias'], signed=True)} bias; it did not "
            "meet the registered bias rule, so it was not selected."
        )
    out.append(
        "These weeks were used to develop the method. No unseen-week result exists for the current method."
    )
    return out


def exposure_lines(fin: dict[str, Any]) -> list[str]:
    n = fin["exposure_weeks"]
    out = [
        f"Surfaced exceptions, next {n} weeks: demand could exceed the plan by {usd(fin['surfaced_upside_usd'])} "
        f"(upside) or fall short by {usd(fin['surfaced_downside_usd'])} (downside).",
        f"Whole plan, next {n} weeks: upside {usd(fin['all_upside_usd'])}, downside {usd(fin['all_downside_usd'])}.",
        "This is uncertainty valued at shelf prices, not lost revenue or excess stock, and the sum is a ranking "
        "measure, not a range for the total.",
    ]
    if fin["surfaced_without_price"] or fin["cells_without_price"]:
        out.append(
            f"No price available: {fin['surfaced_without_price']} surfaced exception(s) and "
            f"{fin['cells_without_price']:,} forecast cells; they are not in the dollar figures."
        )
    return out


def budget_lines(fin: dict[str, Any]) -> list[str]:
    b = fin["budget"]
    if b["signed_gap_usd"] is None:
        return [f"Quarter gap to the budget proxy: {NA} (no budget or no price)."]
    return [
        f"Quarter plan versus the budget proxy: net {usd(b['signed_gap_usd'])}; above {usd(b['gross_over_usd'])}, "
        f"below {usd(b['gross_under_usd'])}, absolute {usd(b['absolute_gap_usd'])}. "
        "The proxy is computed (last year x growth), not a finance-approved budget.",
    ]


def sections(con: duckdb.DuckDBPyConnection, cfg: Config, cyc: dict[str, Any]) -> list[tuple[str, list[str]]]:
    """(heading, sentences) of the page, except the exception table."""
    pop, fin, c = pv.population(con, cyc["run_id"]), pv.financial_summary(con, cyc), cyc["context"]
    inc = dict(
        con.execute(
            "SELECT incident_status, count(*) FROM exceptions WHERE run_id = ? AND surfaced GROUP BY 1",
            [cyc["run_id"]],
        ).fetchall()
    )
    changed = []
    prev = c.get("previous_cycle")
    if prev and prev["common_weeks"] and prev["previous_units"]:
        d = prev["current_units"] - prev["previous_units"]
        changed.append(
            f"On the {prev['common_weeks']} weeks shared with the previous cycle, the draft moved {d:+,.0f} units "
            f"({pct(d / prev['previous_units'], signed=True)}); {prev['exceptions_resolved']:,} exceptions cleared."
        )
    elif not prev:
        changed.append("First cycle in this planning database, so there is no earlier plan to compare with.")
    changed.append(
        f"Surfaced exceptions: {inc.get('new', 0)} new, {inc.get('continuing', 0)} continuing, "
        f"{inc.get('reopened', 0)} reopened."
    )
    changed.append(
        f"Approved or automatic changes move the draft by {usd(fin['applied_net_usd'])} net "
        f"({usd(fin['applied_absolute_usd'])} absolute) against the statistical forecast."
    )
    who, what = next_action(cyc, pop)
    decisions = [
        f"Waiting: {pop['awaiting_planner']} for the planner, {pop['awaiting_manager']} for the planning manager "
        f"({usd(fin['open_absolute_usd'])} of absolute change).",
        f"Already decided by people: {pop['approved']} approved, {pop['rejected']} rejected. Applied automatically to the "
        f"draft: {pop['automatic_draft_changes']}. Held in locked weeks: {pop['held']}.",
        f"Exception reviews: {pop['exceptions_pending_review']} of {pop['surfaced_exceptions']} not reviewed; "
        f"{pop['exceptions_reviewed_no_change']} reviewed without change, {pop['exceptions_adjustment_proposed']} with an "
        f"adjustment, {pop['exceptions_information_requested']} waiting for information, "
        f"{pop['exceptions_escalated']} escalated.",
        f"Next: {who}. {what}",
    ]
    decisions[2:2] = [x for x in (pv.no_proposal_reason(cyc, pop), pv.data_error_note(pop)) if x]
    inv = c.get("inventory_matched_SIMULATED") or []
    by = {r["model"]: r for r in inv}
    sim = []
    if "champion" in by and "snaive" in by:
        a, b = by["champion"], by["snaive"]
        sim = [
            f"SIMULATED inventory at an equal 95% fill rate: {usd(a['direct_avg_inventory_usd'])} with the selected "
            f"forecast versus {usd(b['direct_avg_inventory_usd'])} with same-week-last-year. A comparison of forecasts "
            "under assumed costs, not actual stock or savings."
        ]
    notes = [
        "Decisions carry self-declared names; nobody was authenticated. Data are historical public M5 sales.",
        f"Price basis: {VALUE_LABEL.lower()} at the item's regular shelf price over the last 8 weeks.",
        f"Data drift check: {c['drift_status']}.",
    ]
    if cyc["track"] == "B":
        notes.insert(0, c["track_label"])
    return [
        ("What changed", changed),
        ("Decisions", decisions),
        ("Uncertainty in dollars", exposure_lines(fin)),
        ("Plan versus budget proxy", budget_lines(fin)),
        ("Forecast performance (development backtest)", performance_lines(cyc) + _bias_lines(cyc)),
        *([("Inventory comparison (SIMULATED)", sim)] if sim else []),
        ("Limits", notes),
    ]


def top_exceptions(con: duckdb.DuckDBPyConnection, cyc: dict[str, Any]) -> tuple[list[str], list[list[str]]]:
    e = pv.exceptions_view(con, cyc["run_id"]).head(TOP_N)
    head = ["Product", "Region", "Why it is on the list", "Upside", "Downside", "Next action by"]
    body = [
        [
            r["item_id"],
            r["state_id"],
            r["why_flagged"],
            usd(r["upside_exposure_usd"]),
            usd(r["downside_exposure_usd"]),
            r["owner"],
        ]
        for r in e.to_dict("records")
    ]
    return head, body


def build_markdown(con: duckdb.DuckDBPyConnection, cfg: Config, cyc: dict[str, Any]) -> str:
    pop = pv.population(con, cyc["run_id"])
    ident = dict(identity(con, cyc))
    lines = [f"# Demand review summary, {cyc['cycle']}", ""]
    lines += [f"**{ident['Plan status']}** | {ident['Information track']} | {ident['Data']}", ""]
    lines += [
        f"{ident['Data through'][0].upper()}{ident['Data through'][1:]} is the last sales week. "
        f"Forecast weeks: {ident['Forecast weeks']}.",
        "",
    ]
    secs = sections(con, cfg, cyc)
    for title, body in secs[:1]:
        lines += [f"## {title}", *[f"- {x}" for x in body], ""]
    head, rows_ = top_exceptions(con, cyc)
    lines += [
        "## Exceptions needing attention",
        f"- {pop['surfaced_exceptions']} of {pop['eligible_exceptions']:,} flagged product-regions are on the review "
        f"list; {pop['deferred_exceptions']:,} are deferred and stored. The largest {len(rows_)}:",
        "",
        "| " + " | ".join(head) + " |",
        "|" + "---|" * len(head),
        *["| " + " | ".join(r) + " |" for r in rows_],
        "",
    ]
    for title, body in secs[1:]:
        lines += [f"## {title}", *[f"- {x}" for x in body], ""]
    lines.append(
        f"Run {ident['Cycle run']}; forecasts from {ident['Forecast run']}; policy {ident['Approval policy']}."
    )
    return "\n".join(lines) + "\n"


def write_pdf(md: str, path: Path) -> Path:
    """Render the Markdown summary to a one-page PDF; fails if it would need a second page."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ink, rule = colors.HexColor("#1F2A37"), colors.HexColor("#C9D1DB")
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=8, leading=10.2, textColor=ink)
    bullet = ParagraphStyle("bullet", parent=body, leftIndent=9, bulletIndent=1)
    h1 = ParagraphStyle("h1", parent=body, fontName="Helvetica-Bold", fontSize=14, leading=18)
    h2 = ParagraphStyle(
        "h2", parent=body, fontName="Helvetica-Bold", fontSize=9.2, leading=12, spaceBefore=5, spaceAfter=1
    )

    def rich(t: str) -> str:
        t = t.replace("&", "&amp;").replace("<", "&lt;")
        parts = t.split("**")
        return "".join(f"<b>{x}</b>" if i % 2 else x for i, x in enumerate(parts))

    story: list[Any] = []
    table: list[list[Any]] = []

    def flush() -> None:
        if table:
            t = Table(table, repeatRows=1, colWidths=[104, 44, 184, 58, 58, 104])
            t.setStyle(
                TableStyle(
                    [
                        ("LINEBELOW", (0, 0), (-1, -1), 0.4, rule),
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EDF3")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("TOPPADDING", (0, 0), (-1, -1), 2),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                    ]
                )
            )
            story.extend([Spacer(1, 3), t, Spacer(1, 3)])
            table.clear()

    for line in md.splitlines():
        if line.startswith("|"):
            if set(line) <= set("|-"):
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]
            table.append([Paragraph(rich(f"**{c}**" if not table else c), body) for c in cells])
            continue
        flush()
        if line.startswith("## "):
            story.append(Paragraph(rich(line[3:]), h2))
        elif line.startswith("# "):
            story.append(Paragraph(rich(line[2:]), h1))
        elif line.startswith("- "):
            story.append(Paragraph(rich(line[2:]), bullet, bulletText="\u2022"))
        elif line.strip():
            story.append(Paragraph(rich(line), body))
    flush()
    doc = SimpleDocTemplate(
        str(path),
        pagesize=letter,
        leftMargin=30,
        rightMargin=30,
        topMargin=24,
        bottomMargin=20,
        title="Demand review",
    )
    doc.build(story)
    if doc.page > 1:
        raise ValueError(f"the management summary needs {doc.page} pages; it must fit on one")
    return path


__all__ = ["EXPOSURE_NOTE", "PRICE_BASIS", "build_markdown", "identity", "sections", "write_pdf"]
