"""Strict pydantic output schemas for every agent. Invalid output is retried once, then escalated (never coerced)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

State = Literal["CA", "TX", "WI"]
PromoType = Literal["tpr", "feature", "display", "bogo", "other"]
Action = Literal["new", "revise", "cancel"]
Cause = Literal[
    "data_error",
    "stockout_censoring",
    "promo_missing_or_misforecast",
    "price_change",
    "event_holiday",
    "level_shift",
    "noise_no_action",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PromoEvent(_Strict):
    """One promotion for one item, as stated in the email. Every non-null value has a verbatim quote.

    Discount: fill `discount_pct` only if the email states a percentage; otherwise fill the prices it states
    (`promo_price`, `regular_price`, `amount_off`) and Python computes the percentage (LLMs never do arithmetic).
    """

    item_id: str | None = Field(description="Item code as written, corrected only for obvious typos")
    item_id_quote: str | None
    states: list[State] | None = Field(description="CA/TX/WI; all three if the email says all stores")
    states_quote: str | None
    start_date: str | None = Field(description="ISO date YYYY-MM-DD of the first promo day")
    start_date_quote: str | None
    end_date: str | None = Field(description="ISO date YYYY-MM-DD of the last promo day")
    end_date_quote: str | None
    discount_pct: float | None = Field(description="Only if the email states a percent off")
    discount_quote: str | None
    promo_price: float | None
    promo_price_quote: str | None
    regular_price: float | None
    regular_price_quote: str | None
    amount_off: float | None
    amount_off_quote: str | None
    promo_type: PromoType | None
    promo_type_quote: str | None
    action: Action
    action_quote: str | None


class SignalExtraction(_Strict):
    """Signal Agent output for one email."""

    is_promo_related: bool
    events: list[PromoEvent]


class Evidence(_Strict):
    """A number the agent relies on, with the query that produced it."""

    claim: str
    value: float
    query_id: str


class ExceptionFinding(_Strict):
    """Root-Cause Agent output: a cause label from the fixed list plus cited evidence. No narrative, no action:
    actions come from the rule table and proposed changes are computed in Python."""

    exception_id: str
    cause: Cause
    evidence: list[Evidence]
    confidence: Literal["low", "medium", "high"]
