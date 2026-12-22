"""The business-rule matrix must describe the rules that are really in force (ADR-039)."""

from __future__ import annotations

import re
from functools import reduce

import pytest
import yaml

from mfa.config import load_config
from mfa.investigation.settings import load_investigation_settings

CFG = load_config()
RULES = yaml.safe_load((CFG.root / "docs/phase4_remediation/business_rule_matrix.yaml").read_text())["rules"]
FIELDS = {"id", "name", "class", "objective", "decision", "inputs", "evidence", "assumptions", "calculation", "config",
          "threshold_origin", "eligibility", "missing_data", "contradictory", "expected", "prohibited", "approval", "audit",
          "implementation", "tests", "limitations"}  # fmt: skip
TESTS = set(
    re.findall(r"^def (test_\w+)", "\n".join(p.read_text() for p in (CFG.root / "tests").rglob("*.py")), re.M)
)


@pytest.mark.parametrize("rule", RULES, ids=lambda r: r["id"])
def test_rule_is_complete_and_in_force(rule):
    assert set(rule) == FIELDS and all(v not in (None, "", []) for v in rule.values())
    assert set(rule["class"]) <= set("ABCDEF")
    roots = {"settings": CFG.settings, "policy": CFG.policy, "investigation": load_investigation_settings()}
    for path, value in rule["config"].items():
        root, *rest = path.split(".")
        assert reduce(getattr, rest, roots[root]) == value, path
    assert (CFG.root / rule["implementation"]).is_file()
    assert not set(rule["tests"]) - TESTS, set(rule["tests"]) - TESTS


def test_rule_ids_are_unique():
    assert len({r["id"] for r in RULES}) == len(RULES)
