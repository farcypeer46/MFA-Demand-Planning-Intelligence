"""Copilot settings, read from environment variables only (never from code or the page).

Live AI is OFF unless ``MFA_COPILOT_LIVE=1`` and the Anthropic SDK finds credentials in the server environment. Copilot
code never reads, names or stores the key: the SDK resolves it (see copilot/README.md).

Spending has three limits, all checked before every call:
- per-session budget (``MFA_COPILOT_SESSION_BUDGET_USD``),
- Copilot total ceiling across sessions (``MFA_COPILOT_TOTAL_CEILING_USD``, summed from the Copilot ledger),
- the project-wide hard stop (CLAUDE.md rule 8: $18 cumulative, $1 reserve), which also counts the project ledger.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

UI_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = UI_ROOT.parent

# USD per million tokens (input, output). Same table as mfa/ai_agents/llm.py; actual billing is authoritative.
PRICES: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}
PROJECT_HARD_STOP_USD = 18.0
PROJECT_RESERVE_USD = 1.0


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


def _i(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


def _project_ledger_default() -> Path:
    # The project's own ledger lives in the main checkout's reports/ (git-common-dir parent when in a worktree).
    for base in (REPO_ROOT, *REPO_ROOT.parents):
        p = base / "reports" / "MFA_LLM_Cost_Ledger.csv"
        if p.is_file():
            return p
    return REPO_ROOT / "reports" / "MFA_LLM_Cost_Ledger.csv"


@dataclass(frozen=True)
class CopilotConfig:
    live_enabled: bool
    model: str
    max_output_tokens: int
    max_input_chars: int
    timeout_s: float
    max_retries: int
    session_budget_usd: float
    total_ceiling_usd: float
    ledger_path: Path
    project_ledger_path: Path
    effort: str

    @property
    def model_known(self) -> bool:
        return self.model in PRICES

    @staticmethod
    def from_env() -> CopilotConfig:
        model = os.environ.get("MFA_COPILOT_MODEL", "").strip() or "claude-haiku-5-5"
        return CopilotConfig(
            live_enabled=os.environ.get("MFA_COPILOT_LIVE", "0").strip().lower() in ("1", "true", "yes", "on"),
            model=model,
            max_output_tokens=max(200, min(_i("MFA_COPILOT_MAX_OUTPUT_TOKENS", 900), 4000)),
            max_input_chars=max(2000, min(_i("MFA_COPILOT_MAX_INPUT_CHARS", 24000), 120000)),
            timeout_s=max(3.0, min(_f("MFA_COPILOT_TIMEOUT_S", 25.0), 120.0)),
            max_retries=max(0, min(_i("MFA_COPILOT_MAX_RETRIES", 1), 3)),
            session_budget_usd=max(0.0, _f("MFA_COPILOT_SESSION_BUDGET_USD", 0.25)),
            total_ceiling_usd=max(0.0, _f("MFA_COPILOT_TOTAL_CEILING_USD", 1.00)),
            ledger_path=Path(os.environ.get("MFA_COPILOT_LEDGER", "").strip() or UI_ROOT / "copilot" / "runs" / "copilot_cost_ledger.csv"),
            project_ledger_path=Path(os.environ.get("MFA_COPILOT_PROJECT_LEDGER", "").strip() or _project_ledger_default()),
            effort=os.environ.get("MFA_COPILOT_EFFORT", "").strip() or "low",
        )
