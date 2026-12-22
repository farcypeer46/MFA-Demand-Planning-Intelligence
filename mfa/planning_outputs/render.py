"""Writes every file of one cycle revision from the planning database. No number is computed anywhere else."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb

from mfa import artifacts
from mfa.config import Config
from mfa.planning_outputs import plan_views as pv
from mfa.planning_outputs.powerbi import write_powerbi
from mfa.planning_outputs.sop_onepager import build_markdown, identity, write_pdf
from mfa.planning_outputs.workbook import build_workbook
from mfa.run import atomic_write_json, atomic_write_text


def file_name(cyc: dict[str, Any], artifact: str, ext: str) -> str:
    return artifacts.deliverable(
        artifact, cyc["cycle"], ext, "" if cyc["track"] == "A" else "TrackB_SYNTHETIC"
    )


def render_all(con: duckdb.DuckDBPyConnection, cfg: Config, cyc: dict[str, Any], folder: Path) -> None:
    build_workbook(con, cfg, cyc).save(folder / file_name(cyc, artifacts.PLANNER_WORKBOOK, ".xlsx"))
    md = build_markdown(con, cfg, cyc)
    atomic_write_text(folder / file_name(cyc, artifacts.SOP_SUMMARY, ".md"), md)
    write_pdf(md, folder / file_name(cyc, artifacts.SOP_SUMMARY, ".pdf"))
    cells = pv.plan_cells(con, cyc["run_id"]).rename(
        columns={
            "item_id": "product",
            "state_id": "customer_region",
            "statistical": "statistical_forecast",
            "p10": "fcst_p10",
            "p90": "fcst_p90",
            "draft": "draft_consensus",
            "human_approved": "human_approved_consensus",
            "published": "published_plan",
        }
    )
    cells.insert(0, "track", cyc["track"])
    cells.to_csv(folder / file_name(cyc, artifacts.IBP_EXPORT, ".csv"), index=False)
    write_powerbi(con, cyc, folder / file_name(cyc, artifacts.POWERBI_DATASET, ".xlsx"))
    state: dict[str, Any] = {
        "identity": dict(identity(con, cyc)),
        "run_id": cyc["run_id"],
        "revision": int(cyc["revision"]),
        "track": cyc["track"],
        "forecast_version": cyc["forecast_version"],
        "counts": pv.population(con, cyc["run_id"]),
        "financial": pv.financial_summary(con, cyc),
        "earlier_decisions": pv.earlier_decisions_value(con, cyc),
    }
    # real cycles keep their exact layout (no key)
    if cyc["context"].get("evaluation_class") == artifacts.SANDBOX_CLASS:
        state["dataset"] = "SYNTHETIC"
    atomic_write_json(folder / "cycle_state.json", state)
