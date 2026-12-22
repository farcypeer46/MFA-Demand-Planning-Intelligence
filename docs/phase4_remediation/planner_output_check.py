"""Read-only checks of the CURRENT planner-facing files: contradictions over all flagged exceptions and investigations,
forbidden wording in every file, the suspected data errors outside the review list, and how automatic changes were decided.
Run: uv run python docs/phase4_remediation/planner_output_check.py"""

from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path
from typing import Any

import openpyxl

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1]))
from mfa.config import load_config  # noqa: E402
from mfa.planner_menu import current_workbook  # noqa: E402
from mfa.planning_outputs import plan_views as pv  # noqa: E402
from mfa.planning_outputs.consistency import exception_conflicts  # noqa: E402
from mfa.planning_outputs.planning_store import frame, open_store, require_current  # noqa: E402

CFG = load_config()
# Wording that would claim more than the data shows. "not lost sales" and similar denials are allowed.
CLAIM = re.compile(r"\b(caused by|proven|lost sales|lost revenue|excess inventory|hours saved|time saved|savings|normal "
                   r"variation|human.validated|better than planners)\b", re.I)  # fmt: skip
DENIAL = re.compile(r"\b(not|never|no|nor|cannot|without|neither|none)\b", re.I)


def texts(folder: Path) -> list[tuple[str, str]]:
    out = []
    for p in sorted(folder.iterdir()):
        if p.suffix == ".xlsx":
            wb = openpyxl.load_workbook(p, read_only=True)
            out += [(f"{p.name}/{ws.title}", c) for ws in wb for r in ws.iter_rows(values_only=True) for c in r if isinstance(c, str)]  # fmt: skip
        elif p.suffix in (".md", ".json") or (p.suffix == ".csv" and "IBP" not in p.name):
            out += [(p.name, x) for x in p.read_text().splitlines()]
    return out


def main() -> None:
    out: dict[str, Any] = {"label": "MEASURED on the current development cycles"}
    for t in ("A", "B"):
        with open_store(CFG, t, read_only=True) as con:
            run = str(require_current(con)["run_id"])
            e = pv.exceptions_view(con, run, surfaced_only=False)
            inv = pv.investigations_view(con, run)
            auto = frame(con, "SELECT change_id, before, proposed, change_pct, change_usd, policy_reasons FROM proposals "
                         "WHERE run_id = ? AND status = 'auto_applied'", [run])  # fmt: skip
            routes = frame(con, "SELECT route, count(*) n, sum(change_usd) usd FROM proposals WHERE run_id = ? GROUP BY 1 ORDER BY 1", [run])  # fmt: skip
        rows = e.to_dict("records")
        bad = {
            str(r["exception_id"]): c
            for r in rows
            if (c := exception_conflicts({str(k): v for k, v in r.items()}))
        }
        top = [r for r in rows if r["surfaced"]]
        pct = auto["change_pct"].abs()
        lim = CFG.policy.tiers
        out[t] = {
            "run_id": run,
            "flagged_checked": len(rows),
            "contradictions": bad,
            "surfaced": len(top),
            "one_way_miss_in_surfaced": sum("tracking_signal" in str(r["rule"]) for r in top),
            "investigations": len(inv),
            "investigations_with_stated_conflict": sum(bool(r.get("conflicts")) for r in inv),
            "investigations_shown_as_conclusion": sum("CONCLUSION" not in r["display_status"] and "INSUFFICIENT" not in r["display_status"] for r in inv),
            "automatic_changes": {
                "count": len(auto),
                "within_percent_and_dollar_limit": int(((pct <= lim.tier0_max_pct) & (auto["change_usd"] <= lim.tier0_max_usd)).sum()),
                "above_percent_limit_but_under_dollar_floor": int(((pct > lim.tier0_max_pct) & (auto["change_usd"] < lim.tier0_materiality_floor_usd)).sum()),
                "largest_percent": None if auto.empty else round(float(pct.max()), 4),
                "largest_usd": None if auto.empty else round(float(auto["change_usd"].max()), 2),
                "total_usd": round(float(auto["change_usd"].sum()), 2),
            },
            "routes": routes.round(2).to_dict("records"),
        }  # fmt: skip
        if t == "A":
            err = e[(e["cause"] == "data_error") & ~e["surfaced"].astype(bool)].sort_values(
                "total_exposure_usd", ascending=False
            )
            out[t]["suspected_data_errors"] = {
                "all": int((e["cause"] == "data_error").sum()),
                "not_listed": len(err),
            }
            cols = ["exception_id", "item_id", "state_id", "rule", "recent_bias", "recent_wape", "total_exposure_usd", "reference_price"]  # fmt: skip
            with (HERE / "suspected_data_errors.csv").open("w", newline="") as f:
                w = csv.writer(f)
                w.writerow([*cols, "status"])
                for r in err[cols].round(4).itertuples(index=False):
                    w.writerow([*r, "needs a data check; not a proposed change"])
    folders = [current_workbook(CFG, "A").parent, current_workbook(CFG, "B").parent,
               CFG.path("runs") / "investigation_benchmark", CFG.path("runs") / "ui_export" / "current"]  # fmt: skip
    seen = [(w, x) for f in folders for w, x in texts(f)]
    hits = sorted({(w, x.strip()[:220]) for w, x in seen if CLAIM.search(x) and not DENIAL.search(x)})
    out["wording"] = {"texts_checked": len(seen), "claims_without_denial": hits}
    (HERE / "planner_output_check.json").write_text(json.dumps(out, indent=1, default=str) + "\n")
    sys.stdout.write(json.dumps(out, indent=1, default=str)[:6000] + "\n")


if __name__ == "__main__":
    main()
