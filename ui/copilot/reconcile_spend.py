"""Read-only spend reconciliation across every worktree (no API calls).    .venv/bin/python copilot/reconcile_spend.py"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from copilot import spend
from copilot.config import PROJECT_HARD_STOP_USD, PROJECT_RESERVE_USD

for root in spend.worktree_roots():
    for rel in (spend.PROJECT_LEDGER_REL, spend.COPILOT_LEDGER_REL, spend.ADJUSTMENTS_REL):
        p = root / rel
        if p.is_file():
            rows = spend._rows(p)
            cost = sum(float(dict(r).get("cost_usd") or 0) for r in rows)
            print(f"{p}: rows={len(rows)} cost=${cost:.6f}")
r = spend.global_spend(discover=True)
print(f"\nproject ledger (union of copies): rows={r.project_rows} ${r.project_usd:.6f}")
print(f"copilot ledgers (union):          rows={r.copilot_rows} ${r.copilot_usd:.6f}")
print(f"adjustments (unledgered calls):   rows={r.adjustment_rows} ${r.adjustments_usd:.6f}")
print(f"COMBINED: ${r.total_usd:.6f}  | limit ${PROJECT_HARD_STOP_USD - PROJECT_RESERVE_USD:.2f} (hard stop ${PROJECT_HARD_STOP_USD:.2f} - "
      f"${PROJECT_RESERVE_USD:.2f} reserve) | headroom ${PROJECT_HARD_STOP_USD - PROJECT_RESERVE_USD - r.total_usd:.6f}")
