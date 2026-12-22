"""Numbers and files the planner, Finance and the UI see: exposure, budget gap, workbook, summary, Power BI, UI export."""

from __future__ import annotations

import json
import re

import numpy as np
import openpyxl
import pandas as pd
import pytest

from mfa.demand_forecasting.tracks import SYNTHETIC_ADVANCE_LABEL
from mfa.planning_outputs import plan_views as pv
from mfa.planning_outputs import ui_export as ui
from mfa.planning_outputs import workbook as wbk
from mfa.planning_outputs.approvals import import_workbook
from mfa.planning_outputs.finance import budget_summary, directional_exposure
from mfa.planning_outputs.planning_store import open_store, require_current
from mfa.planning_outputs.powerbi import RELATIONSHIPS, TABLES, check_tables
from mfa.planning_outputs.sop_onepager import build_markdown, write_pdf
from tests.planning.conftest import MANAGER, Book


# ------------------------------------------------------------------------------------------------------- financial
def test_exposure_by_hand():
    plan, p10, p90 = np.array([[10.0, 25.0, 3.0]]), np.array([[6.0, 5.0, 4.0]]), np.array([[18.0, 20.0, 9.0]])
    up, down = directional_exposure(plan, p10, p90, np.array([2.5]))
    assert up.tolist() == [[20.0, 0.0, 15.0]]  # plan above P90 gives 0, never a negative
    assert down.tolist() == [[10.0, 50.0, 0.0]]
    for bad in (np.nan, 0.0, -1.0, np.inf):
        up, down = directional_exposure(plan, p10, p90, np.array([bad]))
        assert np.isnan(up).all() and np.isnan(down).all()  # no price: not available, never $0


def test_budget_gap_by_hand():
    d = pd.DataFrame(
        {
            "item_id": ["A", "A", "B", "C", "D"],
            "state_id": "S",
            "cat_id": "X",
            "cause": "other",
            "plan_units": [12.0, 8.0, 5.0, 5.0, 5.0],
            "budget_units": [10.0, 9.0, 9.0, np.nan, 1.0],
            "price": [2.0, 2.0, 3.0, 4.0, np.nan],
        }
    )
    d["gap_usd"] = (d["plan_units"] - d["budget_units"]) * d["price"]
    s = budget_summary(d)
    # A: (2 - 1) x 2 = +2; B: -4 x 3 = -12; C has no budget, D has no price
    assert (s["signed_gap_usd"], s["gross_over_usd"], s["gross_under_usd"], s["absolute_gap_usd"]) == (
        -10,
        2,
        -12,
        14,
    )
    assert (s["cells_valued"], s["cells_without_budget"], s["cells_without_price"]) == (3, 1, 1)
    none = budget_summary(d[d["budget_units"].isna()])
    assert none["signed_gap_usd"] is None and none["plan_usd"] is None


def _state(plan) -> dict:
    return json.loads((plan.book().parent / "cycle_state.json").read_text())


def _export(plan) -> pd.DataFrame:
    return pd.read_csv(next(plan.book().parent.glob("*IBP*.csv")))


def test_totals_reconcile_across_every_output(plan):
    """Exposure recomputed from the planning export equals the database, the workbook, the state file and Power BI."""
    f, x = _state(plan)["financial"], _export(plan)
    near = x[x["h"] <= f["exposure_weeks"]]
    up = ((near["fcst_p90"] - near["draft_consensus"]).clip(lower=0) * near["reference_price"]).sum()
    down = ((near["draft_consensus"] - near["fcst_p10"]).clip(lower=0) * near["reference_price"]).sum()
    assert f["all_upside_usd"] == pytest.approx(up) and f["all_downside_usd"] == pytest.approx(down)
    assert f["plan_units"] == pytest.approx(x["draft_consensus"].sum())
    e = plan.q("SELECT * FROM exceptions WHERE surfaced AND run_id = ?", [plan.cycle()["run_id"]])
    k = near.merge(
        e[["item_id", "state_id"]], left_on=["product", "customer_region"], right_on=["item_id", "state_id"]
    )
    s_up = ((k["fcst_p90"] - k["draft_consensus"]).clip(lower=0) * k["reference_price"]).sum()
    assert e["upside_exposure_usd"].sum() == pytest.approx(s_up) == pytest.approx(f["surfaced_upside_usd"])
    wb = openpyxl.load_workbook(plan.book())
    head = [c.value for c in wb[wbk.INBOX][wbk.HEADER_ROW]]
    inbox = pd.DataFrame(wb[wbk.INBOX].iter_rows(min_row=5, values_only=True), columns=head)
    assert inbox[next(h for h in head if h.startswith("Upside"))].sum() == pytest.approx(s_up)
    bi = pd.read_excel(next(plan.book().parent.glob("*PowerBI*.xlsx")), sheet_name="fact_forecast")
    assert bi.loc[bi["h"] <= f["exposure_weeks"], "upside_exposure_usd"].sum() == pytest.approx(up)


def test_exposure_follows_the_draft_and_the_statistical_forecast_stays(plan):
    """Reviewer decisions 4 and 5: approving an increase lowers the upside and raises the downside."""
    p = plan.q("SELECT * FROM proposals WHERE change_id = ?", [plan.ids["planner"]]).iloc[0]
    b = Book(plan.book())
    a = plan.q("SELECT * FROM forecast_versions f WHERE h = 3 AND item_id = ? AND state_id = ? AND run_id = ?",
               [p["item_id"], p["state_id"], p["run_id"]]).iloc[0]  # fmt: skip
    b.new(0, item_id=a["item_id"], state_id=a["state_id"], week_start=wbk.as_date(a["week_start"]),
          new_value=round(a["fcst"] + 2, 2), reason_code="customer_info", explanation="Confirmed extra shelf space")  # fmt: skip
    before, x0 = _state(plan)["financial"], _export(plan)
    import_workbook(plan.cfg, b.save())
    after, x1 = _state(plan)["financial"], _export(plan)
    assert (
        after["all_upside_usd"] < before["all_upside_usd"]
        and after["all_downside_usd"] > before["all_downside_usd"]
    )
    pd.testing.assert_series_equal(x0["statistical_forecast"], x1["statistical_forecast"])
    assert (x0["draft_consensus"] != x1["draft_consensus"]).sum() == 1


def test_adjustments_reconcile_statistical_to_draft(plan):
    s, x = _state(plan), _export(plan)
    applied = plan.q(
        "SELECT sum(approved_value - before) v FROM proposals WHERE status IN ('auto_applied','approved')"
    )
    assert x["draft_consensus"].sum() - x["statistical_forecast"].sum() == pytest.approx(applied.iloc[0, 0])
    c = s["counts"]
    assert c["proposals"] == 7 == sum(c[k] for k in ("automatic_draft_changes", "held", "awaiting_planner",
                                                     "awaiting_manager", "approved", "rejected", "undone"))  # fmt: skip
    assert c["eligible_exceptions"] == c["surfaced_exceptions"] + c["deferred_exceptions"]
    assert c["approval_groups"] == 6 and c["outstanding_decisions"] == 5


def test_missing_price_is_never_zero_exposure(sandbox):
    from mfa.planning_outputs.analytics import ExceptionRules, exceptions

    perf = pd.DataFrame({"item_id": ["A", "B"], "state_id": "S", "cat_id": "X", "recent_wape": 0.9, "recent_bias": 0.1,
                         "tracking_signal": 9.0, "recent_volume": 500.0, "stockout_days_8w": 0.0})  # fmt: skip
    a = np.array([[10.0] * 8] * 2)
    e = exceptions(perf, {"plan": a, "p10": a - 2, "p90": a + 3}, np.array([5.0, np.nan]),
                   ExceptionRules.from_config(sandbox), np.array([False, False])).set_index("item_id")  # fmt: skip
    assert (
        e.at["A", "upside_exposure_usd"] == 60 and e.at["A", "downside_exposure_usd"] == 40
    )  # 4 weeks x 3 or 2 x $5
    assert np.isnan(e.at["B", "total_exposure_usd"])


# -------------------------------------------------------------------------------------------------------- workbook
def test_workbook_structure_protection_and_inputs(plan):
    wb = openpyxl.load_workbook(plan.book())
    assert wb.sheetnames == wbk.SHEETS and wb.security.lockStructure
    assert [n for n in wb.sheetnames if wb[n].sheet_state == "hidden"] == [wbk.META, wbk.LISTS]
    inputs = {(wbk.START, "B12"), (wbk.START, "B13")}
    for ws in wb.worksheets:
        assert ws.protection.sheet, ws.title
        unlocked = {(ws.title, c.coordinate) for r in ws.iter_rows() for c in r if not c.protection.locked}
        if ws.title == wbk.START:
            assert unlocked == inputs
        elif ws.title in (wbk.APPROVE, wbk.GROUPS, wbk.NEW, wbk.INBOX):
            assert unlocked, ws.title
            for _, a in unlocked:
                assert ws[a].value is None and ws[a].fill.start_color.rgb.endswith("FFF8DC")
        else:
            assert not unlocked, ws.title
    ap = wb[wbk.APPROVE]
    assert ap.freeze_panes == "D5" and ap.auto_filter.ref
    heads = [c.value for c in ap[wbk.HEADER_ROW]]
    assert heads[:3] == ["Product", "Region", "Week starting"] and heads.index("DECISION") == 9
    lists = {dv.formula1 for dv in ap.data_validations.dataValidation if dv.type == "list"}
    assert '"Approve,Reject,Edit"' in lists and any("promo_info" in x for x in lists)
    assert any(dv.type == "decimal" and dv.formula1 == "0" for dv in ap.data_validations.dataValidation)
    assert len(wb[wbk.NEW].data_validations.dataValidation) == 6
    links = [
        c.hyperlink.location or c.hyperlink.ref for r in wb[wbk.START].iter_rows() for c in r if c.hyperlink
    ]
    assert len(links) == 11
    for name in wbk.SHEETS[1:-2]:
        assert "Track A" in wb[name]["A3"].value and "DRAFT" in wb[name]["A3"].value, name
    open_rows = [r for r in range(5, ap.max_row + 1) if "Waiting" in str(ap.cell(r, 9).value)]
    assert len(open_rows) == 5 and open_rows == list(range(5, 10))  # what needs a decision comes first


def test_text_that_looks_like_a_formula_stays_text(plan):
    b = Book(plan.book())
    b.decide(
        plan.ids["planner"], "Reject", reason_code="promo_info", explanation="+SUM(A1:A9) is what they wrote"
    )
    # openpyxl stores only a leading "=" as a formula; "+..." arrives as text and must be written back as text
    import_workbook(plan.cfg, b.save())
    wb = openpyxl.load_workbook(plan.book())
    cells = [c for r in wb[wbk.HISTORY].iter_rows() for c in r if str(c.value).startswith("+SUM")]
    assert len(cells) == 1 and cells[0].data_type == "s" and cells[0].quotePrefix


FORBIDDEN_PHRASES = ("revenue at risk", "lost sales", "today's process", "planner effort", "time saved", "savings of",
                     "excess stock of", "ai improve")  # fmt: skip


def test_management_summary_claims_and_identity(plan):
    md = next(plan.book().parent.glob("*.md")).read_text()
    low = md.lower()
    assert not [p for p in FORBIDDEN_PHRASES if p in low]
    for x in ("DRAFT: not published", "Track A", plan.cycle()["run_id"], "Next: Planning manager", "self-declared",
              "retail sell-out value proxy", "not a finance-approved budget", "No unseen-week result exists"):  # fmt: skip
        assert x in md, x
    assert "Waiting: 4 for the planner, 1 for the planning manager" in md


def test_summary_must_fit_one_page(plan, tmp_path):
    md = next(plan.book().parent.glob("*.md")).read_text()
    with pytest.raises(ValueError, match="must fit on one"):
        write_pdf(md + "\n".join(f"- extra line {i}" for i in range(120)), tmp_path / "x.pdf")


def test_missing_values_print_as_not_available(plan):
    with open_store(plan.cfg, "A") as con:
        con.execute("UPDATE budget_cells SET budget_units = NULL")
        md = build_markdown(con, plan.cfg, require_current(con))
    assert "gap to the budget proxy: not available" in md and "$nan" not in md.lower()


# -------------------------------------------------------------------------------------------------------- Power BI
@pytest.fixture()
def bi(plan) -> dict[str, pd.DataFrame]:
    return pd.read_excel(next(plan.book().parent.glob("*PowerBI*.xlsx")), sheet_name=None)


def test_powerbi_totals_match_an_independent_calculation(plan, bi):
    """WAPE and bias from the additive table equal the ones computed straight from the backtest arrays."""
    from mfa.pipeline import backtest_path
    from mfa.planning_outputs.evidence_run import _load_result

    res, acc = _load_result(backtest_path(plan.cfg, "dev")), bi["fact_accuracy"]
    a = res.actual[res.scored]
    for m in acc["model"].unique():
        f, t = res.forecasts[m][res.scored], acc[acc["model"] == m]
        assert t["absolute_error"].sum() / t["actual"].sum() == pytest.approx(
            np.abs(f - a).sum() / a.sum(), abs=1e-9
        )
        assert t["signed_error"].sum() / t["actual"].sum() == pytest.approx((f - a).sum() / a.sum(), abs=1e-9)
        assert t["cells"].sum() == res.scored.sum()
    n_models = acc["model"].nunique()
    assert acc["actual"].sum() == pytest.approx(
        n_models * a.sum()
    )  # why the measures need one selected model


def test_powerbi_sales_are_counted_once(plan, bi):
    from mfa.store import connect

    s = bi["fact_observed_sales"]
    with connect(plan.cfg.path("duckdb"), read_only=True) as con:
        want = con.execute("SELECT sum(units) FROM sales_weekly WHERE week_idx BETWEEN ? AND ?",
                           [int(s["week_idx"].min()), int(s["week_idx"].max())]).fetchone()[0]  # fmt: skip
    assert s["units"].sum() == pytest.approx(want)
    assert s["week_idx"].max() == plan.cycle()["as_of_week_idx"]


def test_powerbi_model_documentation_matches_the_tables(plan, bi):
    assert set(TABLES) <= set(bi) and {"dictionary", "relationships", "measures", "README"} <= set(bi)
    d = bi["dictionary"]
    for t in TABLES:
        assert set(d.loc[d["table"] == t, "column"]) == set(bi[t].columns), t
    assert len(bi["relationships"]) == len(RELATIONSHIPS)
    for dax in bi["measures"]["DAX"]:
        for t, c in re.findall(r"(\w+)\[(\w+)\]", dax):
            assert c in bi[t].columns, (t, c)
        assert "AVERAGE" not in dax
    tables = {t: bi[t].copy() for t in TABLES}
    metrics = plan.cycle()["context"]["metrics"]
    check_tables(tables, metrics)
    tables["fact_accuracy"] = pd.concat([tables["fact_accuracy"]] * 2)
    with pytest.raises(ValueError, match="duplicate rows"):
        check_tables(tables, metrics)


# ------------------------------------------------------------------------------------------------- track separation
def test_track_b_is_labelled_everywhere_and_never_mixed(plan):
    from mfa.planner_menu import current_workbook

    folder = current_workbook(plan.cfg, "B").parent
    assert all("TrackB_SYNTHETIC" in p.name for p in folder.iterdir() if p.name.startswith("MFA_"))
    assert SYNTHETIC_ADVANCE_LABEL in next(folder.glob("*.md")).read_text()
    wb = openpyxl.load_workbook(current_workbook(plan.cfg, "B"))
    for name in wbk.SHEETS[1:-2]:
        assert SYNTHETIC_ADVANCE_LABEL in wb[name]["A3"].value, name
    note = wb[wbk.INVEST]["A2"].value  # the reason, never "nothing unusual was found"
    assert "Not run for the scenario" in note and "unusual enough" not in note
    with open_store(plan.cfg, "B", read_only=True) as con:
        assert {r[0] for r in con.execute("SELECT DISTINCT track FROM cycles").fetchall()} == {"B"}
    for p in plan.book().parent.glob("*"):
        if p.suffix in (".md", ".csv", ".json"):
            assert "SYNTHETIC ADVANCE" not in p.read_text(), p.name
    assert not set(plan.q("SELECT DISTINCT source FROM proposals")["source"]) & {"calendar", "signal"}
    x = pd.read_excel(next(plan.book().parent.glob("*PowerBI*.xlsx")), sheet_name="dim_model")
    assert set(x["track"]) == {"A"}


# ------------------------------------------------------------------------------------------------------- UI export
def _snapshot(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def test_ui_export_contract(plan):
    b = Book(plan.book(), "Kim Example", MANAGER)
    b.decide(plan.ids["manager"], "Approve", explanation="Confirmed with the account team")
    b.decide(plan.ids["event_a"], "Reject", reason_code="data_issue")
    import_workbook(plan.cfg, b.save())
    r = ui.export_ui(plan.cfg)
    f = r["path"]
    assert f == plan.cfg.path("runs") / "ui_export" / "current" or f.name == "current"
    assert ui.validate_export(f, set()) == []
    man, ov = json.loads((f / "manifest.json").read_text()), json.loads((f / "overview.json").read_text())
    assert man["live_ai"] is False and man["datasets"] == ["M5"] and man["run_id"] == plan.cycle()["run_id"]
    assert ov["wape_pct"] == round(100 * plan.cycle()["context"]["metrics"]["champion"]["wape"], 4)
    assert ov["pending_decisions"] == 3 and any("FRN benchmark not included" in w for w in ov["warnings"])
    d = pd.read_csv(f / "decisions.csv").set_index("exception_id", drop=False)
    d = d.assign(change=d["decision_id"]).reset_index(drop=True)
    assert len(d) == 7 and set(d["decision"].dropna()) == {"approve", "reject"}
    assert d.loc[d["decision"] == "reject", "approved_at"].isna().all()
    assert d.loc[d["decision"] == "approve", "approved_at"].notna().all()
    e = pd.read_csv(f / "exceptions.csv")
    want = plan.q(
        "SELECT sum(total_exposure_usd) FROM exceptions WHERE surfaced AND run_id = ?", [man["run_id"]]
    )
    assert e["exposure_usd"].sum() == pytest.approx(want.iloc[0, 0], abs=0.05)
    h = pd.read_csv(f / "forecast_history.csv")
    assert set(h["track"]) == {"A"} and h.loc[h["period"] > man["data_as_of"], "actual"].isna().all()
    first = _snapshot(f)
    ui.export_ui(plan.cfg)  # a second export swaps in and keeps the previous one beside it
    assert any(".previous-" in p.name for p in f.parent.iterdir()) and set(_snapshot(f)) == set(first)


def test_synthetic_export_is_labelled_synthetic_and_otherwise_identical(plan, tmp_path):
    """B3 (owner decision 2026-12-22): --dataset-code SYNTHETIC relabels only the planning dataset of a sandbox run."""
    assert plan.cycle()["context"]["evaluation_class"] == ui.SANDBOX_CLASS
    for contract in ("1.1", "1.2"):
        m5 = ui.export_ui(plan.cfg, tmp_path / f"m5-{contract}", contract)["path"]
        syn = ui.export_ui(plan.cfg, tmp_path / f"syn-{contract}", contract, "SYNTHETIC")["path"]
        assert ui.validate_export(syn, set()) == []
        man, ov = (json.loads((syn / f).read_text()) for f in ("manifest.json", "overview.json"))
        assert man["datasets"] == ["SYNTHETIC"] and ov["dataset"] == "SYNTHETIC"
        assert ov["evaluation_class"] == ui.SANDBOX_CLASS
        for f in ("exceptions.csv", "forecast_history.csv", "decisions.csv", "decision_history.csv"):
            a, b = pd.read_csv(m5 / f, dtype=str), pd.read_csv(syn / f, dtype=str)
            assert set(b["dataset"].dropna()) <= {"SYNTHETIC"}
            assert a.drop(columns="dataset").equals(b.drop(columns="dataset")), f  # only the label differs
        inv = json.loads((syn / "investigations.json").read_text())
        assert all(r["dataset"] == "SYNTHETIC" for r in inv)
        assert "M5" not in {r["dataset"] for r in inv}


def test_real_data_is_never_relabelled_synthetic(plan):
    overview, rows, inv, head = ui.collect(plan.cfg)
    before = json.dumps([overview, rows, inv, head], default=str)
    ui.relabel_dataset("M5", overview, rows, inv, head)
    assert json.dumps([overview, rows, inv, head], default=str) == before  # M5 (the default) changes nothing
    overview["evaluation_class"] = "REVISED-DEV"
    with pytest.raises(ui.ExportError, match="only for a SYNTHETIC-SANDBOX run"):
        ui.relabel_dataset("SYNTHETIC", overview, rows, inv, head)
    with pytest.raises(ui.ExportError, match="dataset code must be one of"):
        ui.relabel_dataset("FRN", overview, rows, inv, head)


def test_validator_refuses_a_synthetic_label_on_a_non_sandbox_run(plan, tmp_path):
    f = ui.export_ui(plan.cfg, tmp_path / "syn", "1.1", "SYNTHETIC")["path"]
    ov = json.loads((f / "overview.json").read_text())
    (f / "overview.json").write_text(json.dumps({**ov, "evaluation_class": "REVISED-DEV"}, indent=2))
    assert any("SYNTHETIC-SANDBOX" in x for x in ui.validate_export(f, set()))


def test_ui_export_refusals_keep_the_previous_export(plan, monkeypatch, tmp_path):
    f = ui.export_ui(plan.cfg)["path"]
    before = _snapshot(f)
    real = ui.collect

    def broken(change):
        def run(cfg, frn_cfg=None):  # same signature as ui.collect
            ov, rows, inv, head = real(cfg, frn_cfg)
            change(ov, rows, inv, head)
            return ov, rows, inv, head

        return run

    def add_frn_dollars(ov, rows, inv, head):
        head["datasets"] = ["M5", "FRN"]
        rows["exceptions.csv"].append({**rows["exceptions.csv"][0], "exception_id": "EXC-FRN-1", "dataset": "FRN",
                                       "investigation_id": None, "exposure_usd": 5.0})  # fmt: skip

    def track_b(ov, rows, inv, head):
        rows["forecast_history.csv"][0]["track"] = "B"

    def path_leak(ov, rows, inv, head):
        ov["warnings"].append("see /Users/someone/file")

    def frn_decision(ov, rows, inv, head):
        head["datasets"] = ["M5", "FRN"]
        rows["decisions.csv"][0]["dataset"] = "FRN"

    def bad_column(ov, rows, inv, head):
        rows["exceptions.csv"][0]["secret"] = 1

    for change, why in ((add_frn_dollars, "dollar value"), (track_b, "Track A"), (path_leak, "local path"),
                        (frn_decision, "only M5 has decisions")):  # fmt: skip
        monkeypatch.setattr(ui, "collect", broken(change))
        with pytest.raises(ui.ExportError, match=why):
            ui.export_ui(plan.cfg)
        assert _snapshot(f) == before, why
    monkeypatch.setattr(ui, "collect", broken(bad_column))
    with pytest.raises(ui.ExportError, match="secret"):
        ui.export_ui(plan.cfg)
    monkeypatch.setattr(ui, "collect", real)
    with pytest.raises(ui.ExportError, match="never writes into ui/"):
        ui.export_ui(plan.cfg, plan.cfg.root / "ui" / "data")
    other = tmp_path / "docs"
    other.mkdir()
    (other / "notes.txt").write_text("mine")
    with pytest.raises(ui.ExportError, match="holds other files"):
        ui.export_ui(plan.cfg, other)
    plan.book().unlink()
    with pytest.raises(ui.ExportError, match="workbook is missing"):
        ui.export_ui(plan.cfg)
    assert _snapshot(f) == before and (other / "notes.txt").read_text() == "mine"


def test_evaluation_cases_can_never_be_exported(plan):
    f = ui.export_ui(plan.cfg)["path"]
    inv = json.loads((f / "investigations.json").read_text())
    (f / "investigations.json").write_text(json.dumps([*inv, {"note": "FRN-S1-P2-W3"}]))
    assert ui.validate_export(f, {"FRN-S1-P2-W3"}) != []


def test_population_counts_are_named_for_what_they_count(plan):
    with open_store(plan.cfg, "A", read_only=True) as con:
        p = pv.population(con, plan.cycle()["run_id"])
    for k in ("forecast_cells", "eligible_exceptions", "surfaced_exceptions", "deferred_exceptions", "investigation_groups",
              "proposals", "human_decisions", "automatic_draft_changes", "held", "manager_escalations",
              "outstanding_decisions"):  # fmt: skip
        assert isinstance(p[k], int), k
    assert p["forecast_cells"] == p["series"] * 8
