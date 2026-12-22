"""Session-scoped conversation state. Lives in the Streamlit session (or a test object) only; never written to disk.

Switching dataset clears every business entity, evidence result and scenario, so nothing from one dataset can be
carried into an answer about another.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from copilot.schemas import CopilotResponse, ScenarioCard

MAX_TURNS = 30  # conversation history kept for follow-ups; older turns drop off


@dataclass
class ScenarioStep:
    label: str  # e.g. "+10%", "+50 units", "set to 400 units"
    value: float


@dataclass
class ScenarioState:
    product_id: str
    location_id: str
    period: str
    baseline: float
    unit: str
    steps: list[ScenarioStep] = field(default_factory=list)

    @property
    def current(self) -> float:
        return self.steps[-1].value if self.steps else self.baseline


@dataclass
class Session:
    dataset: str | None = None
    product_id: str | None = None
    region: str | None = None  # M5 region or FRN store, as the location of the selected series
    store_id: str | None = None
    investigation_id: str | None = None
    exception_id: str | None = None
    start_period: str | None = None
    end_period: str | None = None
    last_intent: str | None = None
    last_results: list[Any] = field(default_factory=list)  # ToolResult objects of the last answered turn
    last_response: CopilotResponse | None = None
    scenario: ScenarioState | None = None
    pending_spec: Any = None  # the question waiting for a clarification answer
    turns: list[CopilotResponse] = field(default_factory=list)
    spend_usd: float = 0.0
    calls: int = 0

    def switch_dataset(self, dataset: str | None) -> bool:
        """Set the dataset; when it changes, clear entities, evidence and scenarios. Returns True if it changed."""
        if dataset == self.dataset:
            return False
        self.dataset = dataset
        self.clear_entities()
        return True

    def clear_entities(self) -> None:
        self.product_id = self.region = self.store_id = None
        self.investigation_id = self.exception_id = None
        self.start_period = self.end_period = None
        self.last_intent = None
        self.last_results = []
        self.last_response = None
        self.scenario = None
        self.pending_spec = None

    def reset(self) -> None:
        """Visible 'reset conversation': forget everything except the spend counter (budget must stay enforced)."""
        spend, calls = self.spend_usd, self.calls
        self.__init__()  # type: ignore[misc]
        self.spend_usd, self.calls = spend, calls

    def remember(self, resp: CopilotResponse) -> None:
        self.turns.append(resp)
        del self.turns[:-MAX_TURNS]

    def context_label(self) -> str:
        names = {"M5": "M5 planning", "FRN": "FreshRetailNet benchmark", "SYNTHETIC_APPROVALS": "Synthetic approval demo"}
        parts = [names.get(self.dataset or "", "No dataset selected")]
        if self.product_id:
            parts.append(self.product_id)
        if self.region:
            parts.append(self.region)
        if self.start_period:
            parts.append(self.start_period + (f" to {self.end_period}" if self.end_period and self.end_period != self.start_period else ""))
        if self.scenario and self.scenario.steps:
            parts.append(f"scenario: {len(self.scenario.steps)} step(s)")
        return " · ".join(parts)

    def history_for_prompt(self, n: int = 4) -> list[dict[str, str]]:
        """The last few turns as plain text (questions and verified direct answers only; no evidence payloads)."""
        out = []
        for r in self.turns[-n:]:
            out.append({"planner": r.question[:300], "copilot": r.direct_answer[:300]})
        return out


def scenario_card(s: ScenarioState, label: str) -> ScenarioCard:
    cur = s.current
    diff = cur - s.baseline
    pct = diff / s.baseline * 100 if s.baseline else None
    return ScenarioCard(
        label=label,
        product_id=s.product_id,
        location_id=s.location_id,
        period=s.period,
        baseline=s.baseline,
        adjustment=" then ".join(st.label for st in s.steps) if s.steps else "none (baseline)",
        updated=cur,
        abs_diff=diff,
        pct_diff=pct,
        assumptions=[
            f"Baseline = the exported forecast for this product and location, week of {s.period} ({s.unit}).",
            "Scenario only: the forecast, the plan and every approval are unchanged.",
            "No cost, revenue, margin or inventory effect is calculated: the data has none of these.",
        ],
        history=[f"{st.label} → {st.value:,.2f} {s.unit}" for st in s.steps],
    )
