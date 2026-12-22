"""P10: the data package builder copies every file a contract 1.1/1.2 manifest lists, so the package passes the same
contract check as its source. TEST FIXTURE export only; nothing is packaged for use."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest
from adapters.export_provider import load_export
from conftest import write_export

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_data_package.py"
FILES_11 = {
    "definitions.json": json.dumps({"metrics": {}, "evidence": {}, "review_status": {}, "exception_class": {}}),
    "decision_history.csv": "decision_id,exception_id,decision,person,role,reason,decided_at,audit_id\n",
    "review_history.csv": "exception_id,review_status,person,role,reason,reviewed_at,audit_id\n",
}


def _builder():
    spec = importlib.util.spec_from_file_location("build_data_package", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _export(root: Path, version: str) -> Path:
    d = write_export(root)
    for name, text in FILES_11.items():
        (d / name).write_text(text)
    m = json.loads((d / "manifest.json").read_text())
    m["schema_version"] = version
    m["files"] = {p.name: {"sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "rows": None}
                  for p in sorted(d.iterdir()) if p.name != "manifest.json"}
    (d / "manifest.json").write_text(json.dumps(m))
    return d


@pytest.mark.parametrize("version", ["1.1", "1.2"])
def test_package_keeps_every_listed_contract_file(version: str, tmp_path: Path) -> None:
    src = _export(tmp_path / "export", version)
    out = tmp_path / "package"
    assert _builder().main(["--export", str(src), "--out", str(out)]) == 0
    for name in FILES_11:
        assert (out / name).read_bytes() == (src / name).read_bytes(), name
    x = load_export(out)  # same contract check as the app, including manifest hashes
    assert x.hashes_verified
    man = json.loads((out / "manifest.json").read_text())
    assert "planning_workbook" not in man and man["package"]["approved_for_public_use"] is False
    contents = (out / "PACKAGE_CONTENTS.md").read_text()
    assert all(name in contents for name in FILES_11)


def test_package_never_copies_a_path_like_name(tmp_path: Path) -> None:
    src = _export(tmp_path / "export", "1.1")
    m = json.loads((src / "manifest.json").read_text())
    m["files"]["../escape.csv"] = {"sha256": "0" * 64}
    (src / "manifest.json").write_text(json.dumps(m))
    assert _builder().main(["--export", str(src), "--out", str(tmp_path / "package")]) == 2  # refused by the contract check
    assert not (tmp_path / "package").exists()


# ---- Track B extract: the dataset marker (B3) ---------------------------------------------------------------------
def _trackb_run(root: Path, dataset: str | None) -> Path:
    """A completed Track B run directory as the backend writes it (TEST FIXTURE values)."""
    import openpyxl

    b = _builder()
    run = root / "cycle-trackB-SYNTHETIC-fixture"
    rev = run / "rev_000"
    rev.mkdir(parents=True)
    st: dict[str, object] = {"track": "B", "run_id": run.name, "revision": 0, "identity": {"Data": "fixture"},
                             "counts": {"outstanding_decisions": 1}}
    if dataset is not None:
        st["dataset"] = dataset
    (rev / "cycle_state.json").write_text(json.dumps(st))
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Approvals"
    ws.append(list(b.APPROVAL_COLUMNS))
    ws.append(["SYN-HB-1042", "CA", "2016-01-04", 10, 12, 0.2, 40, "Planner", "Awaiting planner", "fixture", "8-14", "E1",
               "Tier 1", "G1", "C1"])
    wg = wb.create_sheet("Approval Groups")
    wg.append(list(b.GROUP_COLUMNS))
    wg.append(["Promotion", 1, 1, 40, 40, "Planner", "fixture", 1, "2016-01-04", "2016-01-04", 2, "E1", "G1"])
    wbp = rev / "MFA_DemandReview_PlannerWorkbook_2015-12_TrackB_SYNTHETIC.xlsx"
    wb.save(wbp)
    files = {f"runs/{run.name}/rev_000/{p.name}": b.sha256(p) for p in (rev / "cycle_state.json", wbp)}
    (run / "manifest.json").write_text(json.dumps({"kind": "cycle-trackB", "status": "completed",
                                                   "outputs": {"files_written": files}, "git": {"revision": "fixture"}}))
    return run


@pytest.mark.parametrize(("marker", "expected"), [("SYNTHETIC", "SYNTHETIC"), ("M5", "M5"), (None, "M5")])
def test_trackb_extract_carries_the_dataset_marker(marker: str | None, expected: str, tmp_path: Path) -> None:
    ext = _builder().extract_trackb(_trackb_run(tmp_path, marker))
    assert ext["dataset"] == expected and ext["synthetic"] is True and ext["source"]["verified"] is True
    assert ext["approvals"][0]["product_id"] == "SYN-HB-1042"


def test_trackb_extract_refuses_an_unknown_dataset(tmp_path: Path) -> None:
    run = _trackb_run(tmp_path, "OTHER")
    with pytest.raises(SystemExit, match="unknown dataset"):
        _builder().extract_trackb(run)


def test_package_carries_the_registered_evaluation_scores_verbatim(tmp_path: Path) -> None:
    from adapters.evidence_provider import REPO_ROOT
    from adapters.supplement import REGISTERED_FILE, REGISTERED_REPO_FILE

    scores = REPO_ROOT / REGISTERED_REPO_FILE
    if not scores.is_file():
        pytest.skip(f"{REGISTERED_REPO_FILE} not in this checkout")
    out = tmp_path / "package"
    assert _builder().main(["--export", str(_export(tmp_path / "export", "1.1")), "--out", str(out)]) == 0
    assert (out / REGISTERED_FILE).read_bytes() == scores.read_bytes()
    assert REGISTERED_FILE in (out / "PACKAGE_CONTENTS.md").read_text()
