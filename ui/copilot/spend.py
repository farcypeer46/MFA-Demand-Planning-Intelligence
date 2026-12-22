"""Global API spend across both execution paths (backend agents and the Copilot), for the $18 project hard stop.

Why this exists: ``reports/MFA_LLM_Cost_Ledger.csv`` is a git-tracked file, so every worktree holds its own copy at its
own commit. On 2026-12-22 the main checkout's copy (2,331 rows, $8.300335) was a stale prefix of the integration copy
(2,472 rows, $8.551926). A guard that reads one copy can under-count. The global total is therefore:

    multiset union of rows over every copy of the project ledger in this repository's worktrees (shared history once)
  + union of rows over every Copilot ledger (ui/copilot/runs/copilot_cost_ledger.csv per worktree, plus the configured one)
  + recorded adjustments for calls made outside both wrappers (ui/copilot/spend_adjustments.csv, committed)

Replay rows cost nothing and are excluded. If no project ledger can be read the caller must refuse (fail closed).
A backend change applying the same rule to the backend budget checks was prepared for review; it is not released.
"""

from __future__ import annotations

import csv
import os
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from copilot.config import REPO_ROOT, UI_ROOT

PROJECT_LEDGER_REL = Path("reports") / "MFA_LLM_Cost_Ledger.csv"
COPILOT_LEDGER_REL = Path("ui") / "copilot" / "runs" / "copilot_cost_ledger.csv"
ADJUSTMENTS_REL = Path("ui") / "copilot" / "spend_adjustments.csv"
ADJUSTMENTS_PATH = UI_ROOT / "copilot" / "spend_adjustments.csv"


class LedgerUnavailable(RuntimeError):
    """No copy of the project ledger could be read; spending must not proceed."""


@dataclass
class SpendReport:
    project_usd: float
    copilot_usd: float
    adjustments_usd: float
    project_rows: int
    copilot_rows: int
    adjustment_rows: int
    sources: list[str] = field(default_factory=list)

    @property
    def total_usd(self) -> float:
        return self.project_usd + self.copilot_usd + self.adjustments_usd

    @property
    def copilot_total_usd(self) -> float:
        """Copilot-path spend: its ledgers plus adjustments (all current adjustments are Copilot diagnostics)."""
        return self.copilot_usd + self.adjustments_usd


def worktree_roots(start: Path = REPO_ROOT) -> list[Path]:
    """Every worktree of this repository (main checkout first). Falls back to ``start`` alone."""
    try:
        out = subprocess.run(["git", "-C", str(start), "worktree", "list", "--porcelain"], capture_output=True, text=True,
                             timeout=10, check=True).stdout
        roots = [Path(line[len("worktree "):].strip()) for line in out.splitlines() if line.startswith("worktree ")]
        return roots or [start]
    except (OSError, subprocess.SubprocessError):
        return [start]


def _rows(path: Path) -> list[tuple[tuple[str, str], ...]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return [tuple(sorted(r.items())) for r in csv.DictReader(fh) if (r.get("mode") or "") != "replay"]


def _union(paths: list[Path], sources: list[str]) -> tuple[float, int]:
    """Multiset union: each distinct row counts as often as it appears in the copy holding it most often. Copies share
    history (counted once); two real calls that happen to produce identical rows in one file both count."""
    best: Counter[tuple[tuple[str, str], ...]] = Counter()
    for p in dict.fromkeys(p.resolve() for p in paths):
        if p.is_file():
            best |= Counter(_rows(p))
            sources.append(str(p))
    total = 0.0
    for row, n in best.items():
        try:
            total += n * float(dict(row).get("cost_usd") or 0)
        except ValueError:
            continue
    return total, sum(best.values())


def global_spend(extra_project: list[Path] | None = None, extra_copilot: list[Path] | None = None,
                 discover: bool | None = None) -> SpendReport:
    """Total spend across all ledgers. ``discover`` (default: env MFA_SPEND_DISCOVERY != '0') scans every worktree."""
    if discover is None:
        discover = os.environ.get("MFA_SPEND_DISCOVERY", "1").strip() != "0"
    roots = worktree_roots() if discover else []
    proj = [r / PROJECT_LEDGER_REL for r in roots] + list(extra_project or [])
    cop = [r / COPILOT_LEDGER_REL for r in roots] + list(extra_copilot or [])
    adj = [r / ADJUSTMENTS_REL for r in roots] + [ADJUSTMENTS_PATH]
    sources: list[str] = []
    p_usd, p_n = _union(proj, sources)
    if p_n == 0:
        raise LedgerUnavailable("no project cost ledger could be read")
    c_usd, c_n = _union(cop, sources)
    a_usd, a_n = _union(adj, sources)
    return SpendReport(p_usd, c_usd, a_usd, p_n, c_n, a_n, sources)
