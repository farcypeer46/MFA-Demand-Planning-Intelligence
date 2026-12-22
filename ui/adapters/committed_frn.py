"""The committed FreshRetailNet investigations next to a planning export that carries no FRN rows (B3).

A SYNTHETIC planning package holds no FRN benchmark rows. The Investigation Library and the FRN investigation pages then
read the FRN cases from the committed evidence: the same read-only, already-shipped source portable mode shows. The two
are never joined: every FRN call goes to the committed evidence, every other call to the export unchanged, and an export
that has its own FRN rows is never wrapped.
"""

from __future__ import annotations

from typing import Any

from adapters.contract import ExceptionRecord, Investigation

FRN = "FRN"


class WithCommittedFRN:
    """The planning export plus the committed FRN cases, kept apart by dataset and by exception id."""

    def __init__(self, base: Any, committed: Any) -> None:
        self._base = base
        self._committed = committed
        self._frn = [e for e in committed.exceptions(FRN) if e.dataset == FRN]
        self._ids = {e.exception_id for e in self._frn}
        self.frn_source = "committed"  # shown to nobody as a number; lets a page name where the FRN cases come from

    def __getattr__(self, name: str) -> Any:
        return getattr(self._base, name)

    def _owner(self, exception_id: str | None) -> Any:
        return self._committed if exception_id in self._ids else self._base

    # ---- datasets and lists --------------------------------------------------------------------------------------
    def datasets(self) -> tuple[str, ...]:
        base = tuple(self._base.datasets())
        return base + ((FRN,) if self._frn and FRN not in base else ())

    def overview(self, dataset: str) -> Any:
        return self._committed.overview(FRN) if dataset == FRN else self._base.overview(dataset)

    def exceptions(self, dataset: str) -> list[ExceptionRecord]:
        return list(self._frn) if dataset == FRN else self._base.exceptions(dataset)

    def all_exceptions(self) -> list[ExceptionRecord]:
        return list(self._base.all_exceptions()) + list(self._frn)

    def all_investigations(self) -> list[Investigation]:
        base = list(self._base.all_investigations()) if hasattr(self._base, "all_investigations") else []
        return base + [i for e in self._frn for i in self._committed.investigations_for(e.exception_id).values()]

    def forecast_history(self, dataset: str, product_id: str, location_id: str) -> Any:
        return None if dataset == FRN else self._base.forecast_history(dataset, product_id, location_id)

    def forecast_series(self, dataset: str) -> list[tuple[str, str]]:
        return [] if dataset == FRN else self._base.forecast_series(dataset)

    # ---- per case: the committed evidence answers for its own FRN cases ---------------------------------------------
    def investigations_for(self, exception_id: str) -> dict[str, Investigation]:
        return self._owner(exception_id).investigations_for(exception_id)

    def catalogue(self, exception_id: str) -> Any:
        return self._owner(exception_id).catalogue(exception_id)

    def outcome_for(self, exception_id: str) -> Any:
        return self._owner(exception_id).outcome_for(exception_id)

    def adopted_alternative(self, exception_id: str, arm: str) -> Any:
        return self._owner(exception_id).adopted_alternative(exception_id, arm)

    def question_for(self, exception_id: str) -> Any:
        return self._owner(exception_id).question_for(exception_id)

    def answer_evidence(self, exception_id: str) -> Any:
        return self._owner(exception_id).answer_evidence(exception_id)

    def case_history(self, exception_id: str) -> Any:
        if exception_id in self._ids:
            return None  # the committed evidence has no export case history (as in portable mode)
        return self._base.case_history(exception_id) if hasattr(self._base, "case_history") else None
