"""32 M5 investigations: original export vs candidate export (read only). Usage: m5_cases.py <orig export> <cand export> <out json>"""

from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

O, C, OUT = (Path(x) for x in sys.argv[1:4])
CAUSE_CONFLICTS = {"Sales level may have shifted": "level shift", "Holiday or event": "holiday or event"}


def load(folder: Path) -> tuple[dict, dict]:
    inv = {r["investigation_id"]: r for r in json.loads((folder / "investigations.json").read_text()) if r["dataset"] == "M5"}
    cards = {r["investigation_id"]: r for r in csv.DictReader((folder / "exceptions.csv").open()) if r["dataset"] == "M5" and r["investigation_id"]}
    return inv, cards


def finding_names(r: dict) -> list[str]:
    return [s["statement"].split(":")[0].strip() + f" ({s['statement_class'].lower()})" for s in r["supporting_evidence"]]


def band(r: dict) -> float | None:
    for s in r["supporting_evidence"]:
        m = re.search(r"usual size of forecast misses = \+?(-?[\d.]+)%", s["statement"])
        if m:
            return float(m.group(1))
    return None


def deviation(r: dict) -> float | None:
    for s in r["facts"]:
        m = re.match(r"sales versus the forecast = ([+-]?[\d.]+)%", s["statement"])
        if m:
            return float(m.group(1))
    return None


def bias_fact(r: dict) -> str | None:
    for s in r["facts"] + r["supporting_evidence"] + r["contradictory_evidence"]:
        if "bias" in s["statement"].lower():
            return s["statement"][:160]
    return None


def row(i: dict, c: dict) -> dict:
    names = finding_names(i)
    fluct = any(n.startswith("possible temporary fluctuation") for n in names)
    card_bias = "Forecast keeps missing in one direction" in c["exception_reason"]
    cause = c["likely_cause"]
    conflict = cause in CAUSE_CONFLICTS and fluct and not any(
        k in " ".join(names) for k in ("level shift", "event", "holiday")
    )
    inv_week = i["period"].split("/")[0]
    peer_find = [n for n in names if "regional" in n or "regions" in n or "comparable" in n or n.startswith("insufficient evidence")]
    return {
        "card_week": c["period"],
        "investigated_week": inv_week,
        "period_mismatch": inv_week != c["period"],
        "card_cause": cause,
        "card_pattern": c["observed_finding"][:120],
        "card_one_way_misses": card_bias,
        "findings": names,
        "fluctuation_finding": fluct,
        "noise_band_pct": band(i),
        "band_100": band(i) == 100.0,
        "deviation_pct": deviation(i),
        "peer_comparison": i["peer_comparison"],
        "peer_count": i["peer_count"],
        "peers_needed": i["peers_needed"],
        "peer_findings": peer_find,
        "bias_statement": bias_fact(i),
        "bias_finding": any("bias" in n for n in names),
        "evidence_sufficient": i["evidence_sufficient"],
        "action": i["recommendation"],
        "display_status": i["display_status"],
        "card_vs_investigation_contradiction": conflict,
        "fluctuation_with_one_way_misses": fluct and card_bias,
        "fluctuation_and_bias_findings": fluct and any("bias" in n for n in names),
        "investigation_conflicts": i["conflicts"],
        "contradictory_evidence": [s["statement"][:140] for s in i["contradictory_evidence"]],
        "missing_information": i["missing_information"],
        "evidence_limitations": [x[:140] for x in i["evidence_limitations"]],
        "ruleset": i["ruleset_version"],
        "arm_version": i["arm_version"],
        "card_evidence_sufficiency": c["evidence_sufficiency"],
        "card_adjustment_status": c["adjustment_status"],
    }


io, co = load(O)
ic, cc = load(C)
assert set(io) == set(ic) == set(co) == set(cc), "investigation ids differ"
cases = []
for k in sorted(io, key=lambda x: int(co[x]["priority"])):
    o, n = row(io[k], co[k]), row(ic[k], cc[k])
    changed = sorted(f for f in o if o[f] != n[f])
    cases.append({"investigation_id": k, "priority": int(co[k]["priority"]), "original": o, "candidate": n, "changed_fields": changed})


def tally(side: str) -> dict:
    rs = [c[side] for c in cases]
    flags = {
        "contradiction": [r["card_vs_investigation_contradiction"] for r in rs],
        "fluct_bias": [r["fluctuation_and_bias_findings"] for r in rs],
        "period_mismatch": [r["period_mismatch"] for r in rs],
        "band_100": [r["band_100"] for r in rs],
    }
    return {
        "contradictions": sum(flags["contradiction"]),
        "contradictions_by_cause": dict(Counter(r["card_cause"] for r in rs if r["card_vs_investigation_contradiction"])),
        "fluctuation_and_bias_findings": sum(flags["fluct_bias"]),
        "fluctuation_with_card_one_way_misses": sum(r["fluctuation_with_one_way_misses"] for r in rs),
        "period_mismatch": sum(flags["period_mismatch"]),
        "band_100": sum(flags["band_100"]),
        "fluctuation_findings": sum(r["fluctuation_finding"] for r in rs),
        "bias_findings": sum(r["bias_finding"] for r in rs),
        "evidence_sufficient": sum(bool(r["evidence_sufficient"]) for r in rs),
        "actions": dict(Counter(r["action"] for r in rs)),
        "peer_comparison": dict(Counter(r["peer_comparison"] for r in rs)),
        "peer_findings": dict(Counter(" + ".join(r["peer_findings"]) or "none" for r in rs).most_common()),
        "missing_information_named": sum(bool(r["missing_information"]) for r in rs),
        "investigation_conflicts": sum(bool(r["investigation_conflicts"]) for r in rs),
        "overlap": {
            "contradiction_and_fluct_bias": sum(a and b for a, b in zip(flags["contradiction"], flags["fluct_bias"])),
            "contradiction_and_period_mismatch": sum(a and b for a, b in zip(flags["contradiction"], flags["period_mismatch"])),
            "contradiction_and_band_100": sum(a and b for a, b in zip(flags["contradiction"], flags["band_100"])),
            "fluct_bias_and_period_mismatch": sum(a and b for a, b in zip(flags["fluct_bias"], flags["period_mismatch"])),
            "fluct_bias_and_band_100": sum(a and b for a, b in zip(flags["fluct_bias"], flags["band_100"])),
            "period_mismatch_and_band_100": sum(a and b for a, b in zip(flags["period_mismatch"], flags["band_100"])),
            "any_of_four": sum(any(t) for t in zip(*flags.values())),
            "all_four": sum(all(t) for t in zip(*flags.values())),
            "none": sum(not any(t) for t in zip(*flags.values())),
        },
    }


res = {"cases": cases, "summary": {"original": tally("original"), "candidate": tally("candidate")}}
res["summary"]["changed_field_counts"] = dict(Counter(f for c in cases for f in c["changed_fields"]))
for key in ("card_vs_investigation_contradiction", "fluctuation_and_bias_findings", "period_mismatch", "band_100"):
    res["summary"][f"{key}_transitions"] = dict(Counter(f"{c['original'][key]}->{c['candidate'][key]}" for c in cases))
OUT.write_text(json.dumps(res, indent=1) + "\n")
print(json.dumps(res["summary"], indent=1))
