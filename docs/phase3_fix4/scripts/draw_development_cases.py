"""Draw the fresh development cases of recovery pilots 1 and 2 (seeded; no evidence, answer or outcome is read).

Pool: exception weeks 4 to 6, which evaluation plan section 15.4 reserves for development and prompt checks. Excluded: the
five development series and every store or city x product of the human and 60-case samples. One case per stratum.
Writes docs/phase3_fix4/development_cases.json once. Run from the repository root.
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path
from typing import Any

from mfa.investigation import runner as rn
from mfa.investigation.settings import default_settings
from mfa.model_validation.eval_investigation import _draw, _pool

SEED = 20261223
OUT = Path("docs/phase3_fix4/development_cases.json")
PILOTS = {
    "fix4-pilot1": (
        "availability_decline",
        "promotion",
        "widespread",
        "persistent_or_emerging",
        "conflicting",
    ),
    "fix4-pilot2": ("repeated_availability", "localized", "other_deviation", "insufficient", "promotion"),
}


def main() -> None:
    if OUT.exists():
        raise SystemExit(f"{OUT} exists; the draw is made once")
    s = default_settings()
    cases = rn.load_frn_cases(s)
    manifest = json.loads(Path("docs/phase3_remediation/sampling_manifest.json").read_text())
    protected = {x["case_id"] for k in ("human_sample", "live_ai_sample") for x in manifest[k]}
    kept = cases[cases.case_id.isin(protected)]
    used: dict[str, set[Any]] = {
        "city_product": set(zip(kept.city_id.astype(int), kept.product_id.astype(int), strict=True)),
        "store": set(kept.store_id.astype(int)) | {a for a, _ in s.sampling.development_series},
        "group": set(),
    }
    pool = _pool(cases, s, s.sampling.debug_weeks, exclude_dev=True)
    rng = random.Random(SEED)
    out = {
        name: [
            {"stratum": st, "case_id": pool.loc[i, "case_id"]}
            for st in strata
            for i in _draw(pool[pool.primary_stratum == st], rng, 1, used)
        ]
        for name, strata in PILOTS.items()
    }
    OUT.write_text(
        json.dumps({"seed": SEED, "weeks": s.sampling.debug_weeks, "pool": len(pool), **out}, indent=1) + "\n"
    )
    sys.stdout.write(OUT.read_text())


if __name__ == "__main__":
    main()
