"""Independent check of the current planning cycles (read-only). It recomputes prices, exposure, accuracy, sales totals and
adjustments from the release forecasts and the development database with its own SQL and numpy, not with the planning
code, and compares them with every published file. Run: uv run python docs/phase4_remediation/verify_cycle.py"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import openpyxl
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from mfa.config import load_config  # noqa: E402
from mfa.planning_outputs.evidence_run import _load_result  # noqa: E402  (unpickling only)
from mfa.planning_outputs.investigations import excluded_case_ids  # noqa: E402
from mfa.planning_outputs.ui_export import validate_export  # noqa: E402

CFG = load_config()
OUT: dict[str, Any] = {"checks": {}, "tracks": {}}


def check(name: str, ok: bool, detail: Any) -> None:
    OUT["checks"][name] = {"ok": bool(ok), "detail": detail}


def near(a: float, b: float, tol: float = 0.01) -> bool:
    return abs(float(a) - float(b)) <= tol


def one(folder: Path, pattern: str) -> Path:
    hits = list(folder.glob(pattern))
    assert len(hits) == 1, (folder, pattern, hits)
    return hits[0]


def track(t: str, model: str) -> None:
    ptr = json.loads(
        (
            CFG.path("runs") / "planning_current" / ("TrackA.json" if t == "A" else "TrackB_SYNTHETIC.json")
        ).read_text()
    )
    name = "mfa_planning.duckdb" if t == "A" else "mfa_planning_trackB_SYNTHETIC.duckdb"
    con = duckdb.connect(str(CFG.path("planning_duckdb").with_name(name)), read_only=True)
    run_id, asof, rev = con.execute(
        "SELECT run_id, as_of_week_idx, revision FROM cycles WHERE is_current"
    ).fetchone()
    folder = CFG.path("runs") / run_id / f"rev_{rev:03d}"
    st = json.loads((folder / "cycle_state.json").read_text())
    f = st["financial"]
    x = pd.read_csv(one(folder, "*IBP*.csv"), low_memory=False)
    ev = json.loads(con.execute("SELECT context FROM cycles WHERE is_current").fetchone()[0])[
        "evidence_run_id"
    ]
    res = _load_result(CFG.path("runs") / ev / "phase2_dev_result.pkl")
    o = int(np.nonzero(res.origins == asof - 1)[0][0])
    k = res.keys[["item_id", "state_id"]].reset_index(drop=True)
    src = pd.concat(
        [
            k.assign(
                h=h + 1,
                s=res.forecasts[model][:, o, h],
                lo=res.p10[model][:, o, h],
                hi=res.p90[model][:, o, h],
            )
            for h in range(res.H)
        ]
    )
    dev = duckdb.connect(str(CFG.path("dev_duckdb")), read_only=True)
    price = dev.execute(
        "SELECT item_id, state_id, max(price) AS px FROM sales_weekly WHERE price IS NOT NULL AND "
        "week_idx BETWEEN ? AND ? GROUP BY 1, 2",
        [asof - 7, asof],
    ).df()
    m = x.merge(
        src, left_on=["product", "customer_region", "h"], right_on=["item_id", "state_id", "h"], how="outer"
    )
    m = m.merge(price, on=["item_id", "state_id"], how="left")
    r: dict[str, Any] = {"run_id": run_id, "as_of_week_idx": asof, "revision": rev, "folder": folder.relative_to(ROOT).as_posix(),
                         "forecast_run_id": ev, "counts": st["counts"], "financial": f, "cells": len(x)}  # fmt: skip
    check(f"{t}: one row per product, region and forecast week", len(m) == len(x) == len(src), len(x))
    check(f"{t}: statistical forecast equals the release run (0.01-unit rounding)",
              (m["statistical_forecast"] - m["s"]).abs().max() <= 0.00501, float((m["statistical_forecast"] - m["s"]).abs().max()))  # fmt: skip
    check(f"{t}: P10 and P90 equal the release run",
          max((m["fcst_p10"] - m["lo"]).abs().max(), (m["fcst_p90"] - m["hi"]).abs().max()) <= 0.00501, "0.01-unit rounding")  # fmt: skip
    both = m["reference_price"].notna() & m["px"].notna()
    check(f"{t}: reference price is the highest price of the 8 weeks up to the as-of week",
          (m["reference_price"].notna() == m["px"].notna()).all() and (m["reference_price"] - m["px"])[both].abs().max() < 5.1e-5,
          {"priced_cells": int(both.sum()), "unpriced_cells": int((~both).sum())})  # fmt: skip
    w = m[m["h"] <= 4]
    up = np.maximum(w["fcst_p90"] - w["draft_consensus"], 0) * w["reference_price"]
    dn = np.maximum(w["draft_consensus"] - w["fcst_p10"], 0) * w["reference_price"]
    check(f"{t}: exposure of all products", near(up.sum(), f["all_upside_usd"]) and near(dn.sum(), f["all_downside_usd"]),
          {"upside_usd": round(up.sum(), 2), "downside_usd": round(dn.sum(), 2)})  # fmt: skip
    e = con.execute("SELECT * FROM exceptions WHERE surfaced AND run_id = ?", [run_id]).df()
    s = (
        w.assign(up=up, dn=dn)
        .groupby(["item_id", "state_id"], as_index=False)[["up", "dn"]]
        .sum()
        .merge(e, on=["item_id", "state_id"])
    )
    wb = openpyxl.load_workbook(one(folder, "*PlannerWorkbook*.xlsx"), read_only=True)
    rows = list(wb["Exception Inbox"].iter_rows(min_row=4, values_only=True))
    inbox = pd.DataFrame(rows[1:], columns=[str(h) for h in rows[0]])
    inbox = inbox[inbox["#"].notna()]
    col = next(h for h in inbox.columns if h.startswith("Upside"))
    check(f"{t}: exposure of the shown exceptions = database = workbook = summary state",
          near(s["up"].sum(), e["upside_exposure_usd"].sum()) and near(s["up"].sum(), f["surfaced_upside_usd"])
          and near(inbox[col].sum(), s["up"].sum()) and len(inbox) == len(e),
          {"exceptions": len(e), "upside_usd": round(s["up"].sum(), 2), "downside_usd": round(s["dn"].sum(), 2)})  # fmt: skip
    r["worked_examples"] = [
        {"product": q["item_id"], "region": q["state_id"],
         "weeks": [{"P10": a.fcst_p10, "draft": a.draft_consensus, "P90": a.fcst_p90, "price": a.reference_price}
                   for a in w[(w["item_id"] == q["item_id"]) & (w["state_id"] == q["state_id"])].sort_values("h").itertuples()],
         "upside_usd": round(q["up"], 2), "downside_usd": round(q["dn"], 2),
         "stored_upside_usd": round(q["upside_exposure_usd"], 2), "stored_downside_usd": round(q["downside_exposure_usd"], 2)}
        for q in s.sort_values("priority_rank").head(3).to_dict("records")]  # fmt: skip
    p = con.execute("SELECT * FROM proposals WHERE run_id = ?", [run_id]).df()
    applied = p[p["status"].isin(["auto_applied", "approved", "edited"])]
    moved = x["draft_consensus"].sum() - x["statistical_forecast"].sum()
    check(f"{t}: statistical + applied changes = draft", near(moved, (applied["approved_value"] - applied["before"]).sum(), 1e-6)
          and int((x["draft_consensus"] != x["statistical_forecast"]).sum()) == len(applied),
          {"statistical_units": round(x["statistical_forecast"].sum(), 2), "applied_changes": len(applied),
           "net_units": round(moved, 2), "draft_units": round(x["draft_consensus"].sum(), 2)})  # fmt: skip
    r["routes"] = p.groupby(["route", "status"]).size().reset_index(name="n").to_dict("records")
    r["change_usd"] = {str(a): round(b, 2) for a, b in p.groupby("route")["change_usd"].sum().items()}
    r["groups"] = int(p["group_id"].nunique())
    bi = pd.read_excel(one(folder, "*PowerBI*.xlsx"), sheet_name=None)
    acc, sales = bi["fact_accuracy"], bi["fact_observed_sales"]
    rel = pd.read_csv(CFG.path("runs") / ev / "E6_E7_views_pos_primary.csv")
    rel = rel[rel["dimension"] == "overall"].set_index("model")
    bm: dict[str, Any] = {}
    for mod, g in acc.groupby("model"):
        a = res.actual[res.scored]
        fc = res.forecasts[str(mod)][res.scored]
        wape, bias = (
            g["absolute_error"].sum() / g["actual"].sum(),
            g["signed_error"].sum() / g["actual"].sum(),
        )
        slice_avg = (g.groupby(["dept_id", "state_id", "horizon"])[["absolute_error", "actual"]].sum()
                     .pipe(lambda d: d["absolute_error"] / d["actual"]).mean())  # fmt: skip
        bm[str(mod)] = {"wape": wape, "bias": bias, "released_wape": rel.at[mod, "wape"] if mod in rel.index else None,
                        "average_of_slice_wapes_WRONG": slice_avg,
                        "ok": near(wape, np.abs(fc - a).sum() / a.sum(), 1e-9) and near(bias, (fc - a).sum() / a.sum(), 1e-9)}  # fmt: skip
    check(f"{t}: Power BI WAPE and bias = straight from the forecasts", all(v["ok"] for v in bm.values()), bm)
    want = dev.execute("SELECT sum(units) FROM sales_weekly WHERE week_idx BETWEEN ? AND ?",
                       [int(sales["week_idx"].min()), int(sales["week_idx"].max())]).fetchone()[0]  # fmt: skip
    check(f"{t}: Power BI sales counted once", near(sales["units"].sum(), want) and sales["week_idx"].max() == asof,
          {"units": float(want), "last_week": int(sales["week_idx"].max()),
           "sum_of_actuals_in_fact_accuracy": float(acc["actual"].sum())})  # fmt: skip
    fb = bi["fact_forecast"]
    check(
        f"{t}: Power BI exposure = planning export",
        near(fb.loc[fb["h"] <= 4, "upside_exposure_usd"].sum(), up.sum()),
        round(up.sum(), 2),
    )
    text = "\n".join(q.read_text() for q in folder.iterdir() if q.suffix in (".md", ".csv", ".json"))
    label = "SYNTHETIC ADVANCE INFORMATION"
    check(
        f"{t}: track label",
        (label in text) == (t == "B")
        and all(("TrackB_SYNTHETIC" in q.name) == (t == "B") for q in folder.glob("MFA_*")),
        t,
    )
    n_frn = con.execute("SELECT count(*) FROM investigations WHERE dataset <> 'M5'").fetchone()[0]
    check(
        f"{t}: no FRN content in the plan", n_frn == 0 and "store_" not in text and "FRN" not in text, n_frn
    )
    check(
        f"{t}: pointer names the current revision",
        folder.name in json.dumps(ptr) and run_id in json.dumps(ptr),
        ptr,
    )
    if t == "A":
        ui = CFG.path("runs") / "ui_export" / "current"
        ue = pd.read_csv(ui / "exceptions.csv")
        m5 = ue[ue["dataset"] == "M5"]
        man = json.loads((ui / "manifest.json").read_text())
        check(
            "UI export: contract valid, no evaluation case",
            validate_export(ui, excluded_case_ids(ROOT)) == [],
            man["files"],
        )
        check("UI export: same cycle and exposure", man["run_id"] == run_id and near(m5["exposure_usd"].sum(), s["up"].sum() + s["dn"].sum(), 0.5),
              round(m5["exposure_usd"].sum(), 2))  # fmt: skip
        r["ui_rows"] = {a: b["rows"] for a, b in man["files"].items()}
    OUT["tracks"][t] = r


if __name__ == "__main__":
    track("A", "champion")
    track("B", "champion")  # same statistical forecast; the scenario model only proposes changes
    OUT["all_ok"] = all(c["ok"] for c in OUT["checks"].values())
    (Path(__file__).parent / "verify_cycle.json").write_text(json.dumps(OUT, indent=1, default=str) + "\n")
    sys.stdout.write("\n".join(f"{'OK ' if c['ok'] else 'BAD'} {n}" for n, c in OUT["checks"].items()) + "\n")
