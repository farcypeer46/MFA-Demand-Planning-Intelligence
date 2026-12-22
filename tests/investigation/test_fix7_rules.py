"""Phase 3 fix7 (ADR-045, evaluation plan v2.13): regression tests on the real development data.

Written before reviewer approval as strict expected failures; activated with the approved rules.
- preservation: ruleset fix6 still reproduces its recorded outputs on the 32 cycle cases and the 60 FRN cases (arms A
  and B), so historical results stay valid;
- fix7 (amendment section 4, T1, T2, T4, T6): arm B 1.5 on the same populations.

Both need the local development databases; without them the tests are skipped as BLOCKED (never as passing).
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from mfa.investigation import rulesets
from mfa.investigation.settings import default_settings

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "fix7" / "fix6_baseline.json"
HARNESS = ROOT / "docs" / "phase3_fix7" / "scripts" / "compare_rulesets.py"

_s = default_settings()
_DATA = [_s.path(_s.m5.database), _s.path(_s.frn.database)]
needs_data = pytest.mark.skipif(
    not all(p.exists() for p in _DATA),
    reason="BLOCKED: needs the local M5 investigation and FRN development databases",
)


def _harness() -> Any:
    spec = importlib.util.spec_from_file_location("compare_rulesets", HARNESS)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def pops() -> dict[str, list[tuple[Any, Any, str]]]:
    cr = _harness()
    allp = cr.populations(_s)
    return {"cr": cr, "a_cycle_32": allp["a_cycle_32"], "d_frn_60": allp["d_frn_60"]}  # type: ignore[dict-item]


def _outputs(pops: dict[str, Any], ruleset: str, name: str) -> list[dict[str, Any]]:
    cr, s = pops["cr"], _s.model_copy(update={"ruleset": ruleset})
    return [{"case_id": c.case_id, "arm": arm, **cr.run(con, s, c, arm)} for con, c, arm in pops[name]]


# ---------------------------------------------------------------- preservation (must pass before and after fix7)


@needs_data
@pytest.mark.parametrize("name", ["a_cycle_32", "d_frn_60"])
def test_fix6_reproduces_recorded_outputs(pops: dict[str, Any], name: str) -> None:
    want = json.loads(FIXTURE.read_text())[name]
    got = _outputs(pops, "fix6", name)
    assert len(got) == len(want)
    keys = ("case_id", "arm", "findings", "action", "sufficient", "missing")
    diff = [
        (w["case_id"], w["arm"]) for g, w in zip(got, want, strict=True) if any(g[k] != w[k] for k in keys)
    ]
    assert diff == []


def test_fix6_stays_registered() -> None:
    assert "fix6" in rulesets.VERIFIER_VERSIONS and rulesets.VERIFIER_VERSIONS["fix6"] == "2.4"
    assert rulesets.ARM_VERSIONS["fix6"] == {"A": "1.3", "B": "1.4"}


# ---------------------------------------------------------------- fix7 specifications (amendment T1, T2, T4, T6)


def test_fix7_is_registered_with_new_versions() -> None:
    assert rulesets.VERIFIER_VERSIONS.get("fix7") == "2.5"
    assert rulesets.ARM_VERSIONS.get("fix7") == {"A": "1.3", "B": "1.5"}


def _fix7_outputs(pops: dict[str, Any], name: str) -> list[dict[str, Any]]:
    assert "fix7" in rulesets.VERIFIER_VERSIONS, "fix7 not registered"
    return _outputs(pops, "fix7", name)


@needs_data
@pytest.mark.parametrize("name", ["a_cycle_32", "d_frn_60"])
def test_t1_fluctuation_and_bias_never_together(pops: dict[str, Any], name: str) -> None:
    assert [o["case_id"] for o in _fix7_outputs(pops, name) if o["violations"]["T1"]] == []


@needs_data
@pytest.mark.parametrize("name", ["a_cycle_32", "d_frn_60"])
def test_t2_fluctuation_only_from_a_test_that_can_fail(pops: dict[str, Any], name: str) -> None:
    assert [o["case_id"] for o in _fix7_outputs(pops, name) if o["violations"]["T2"]] == []


@needs_data
@pytest.mark.parametrize("name", ["a_cycle_32", "d_frn_60"])
def test_t4_no_wrong_period_citation(pops: dict[str, Any], name: str) -> None:
    assert [o["case_id"] for o in _fix7_outputs(pops, name) if o["violations"]["T4"]] == []


@needs_data
@pytest.mark.parametrize("name", ["a_cycle_32", "d_frn_60"])
def test_t6_insufficient_always_says_what_is_missing(pops: dict[str, Any], name: str) -> None:
    outs = _fix7_outputs(pops, name)
    assert [o["case_id"] for o in outs if o["violations"]["T6"]] == []
    # R7 (arm B 1.5): at least one missing item must bear on this case's hypotheses; the two standing data gaps are listed
    # for every case, so on their own they tell the planner nothing actionable. Arm A is unchanged by fix7 (1.3).
    standing = {"on_hand_inventory", "planner_override_history"}
    weak = [
        o["case_id"]
        for o in outs
        if o["arm"] == "B" and not o["sufficient"] and set(o["missing"]) <= standing
    ]
    assert weak == []


@needs_data
def test_household_2_336_ca_bias_is_reported_not_capped(pops: dict[str, Any]) -> None:
    """Defect item 6: the +915% bias on a one-unit base stays visible (R9 adds units); it is never suppressed or capped."""
    cr, s = pops["cr"], _s.model_copy(update={"ruleset": "fix7"})
    con, case, arm = next(x for x in pops["a_cycle_32"] if x[1].case_id.startswith("M5-HOUSEHOLD_2_336-CA"))
    assert "fix7" in rulesets.VERIFIER_VERSIONS
    res = cr.rn.run_deterministic(con, s, case, arm)
    bias = [r for r in res.registry.records.values() if r.metric == "forecast_bias_4wk"]
    assert bias and bias[0].value == pytest.approx(9.15, abs=0.01)
    assert any(
        r.metric.startswith("forecast_bias") and r.unit == "units" for r in res.registry.records.values()
    )
