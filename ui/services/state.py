"""Session state shared across pages. Case and investigator also live in the URL, so a refresh or a shared link
restores them. Conversations and scenarios are kept per case and never carry over to another case."""

from __future__ import annotations

from typing import Any

import streamlit as st

KEY_DATASET = "sel_dataset"
KEY_CASE = "sel_case"
KEY_ARM = "sel_arm"
KEY_OUTCOME = "outcome_revealed"
KEY_REPLAY = "replay_step"  # dict case -> step
KEY_CONV = "conversations"  # dict case -> Conversation
KEY_SCEN = "scenarios"  # dict case -> scenario inputs
KEY_SANDBOX = "trackb_sandbox"  # dict change_id -> session-only practice decision

_PAGES: dict[str, Any] = {}


def register_pages(pages: dict[str, Any]) -> None:
    _PAGES.clear()
    _PAGES.update(pages)


def page(name: str) -> Any:
    return _PAGES.get(name)


def get(key: str, default: Any = None) -> Any:
    return st.session_state.get(key, default)


def per_case(store: str, case_id: str, factory: Any) -> Any:
    d = st.session_state.setdefault(store, {})
    if case_id not in d:
        d[case_id] = factory()
    return d[case_id]


def sync_from_url() -> None:
    """Adopt ?case=&arm=&ds= from the URL (direct links, refresh)."""
    qp = st.query_params
    if qp.get("case"):
        st.session_state[KEY_CASE] = qp.get("case")
    if qp.get("arm"):
        st.session_state[KEY_ARM] = qp.get("arm", "").upper()[:1]
    if qp.get("ds") in ("M5", "FRN"):
        st.session_state[KEY_DATASET] = qp.get("ds")


def set_case(case_id: str, dataset: str | None = None, arm: str | None = None) -> None:
    st.session_state[KEY_CASE] = case_id
    if dataset:
        st.session_state[KEY_DATASET] = dataset
    if arm is not None:
        st.session_state[KEY_ARM] = arm


def case_params(case_id: str, arm: str | None = None) -> dict[str, str]:
    p = {"case": case_id}
    if arm:
        p["arm"] = arm
    return p


def open_investigation(case_id: str, dataset: str, arm: str | None = None) -> None:
    set_case(case_id, dataset, arm)
    target = page("investigation")
    if target is not None:
        st.switch_page(target, query_params=case_params(case_id, arm))


def outcome_revealed(case_id: str) -> bool:
    return case_id in st.session_state.get(KEY_OUTCOME, set())


def reveal_outcome(case_id: str, show: bool) -> None:
    s = set(st.session_state.get(KEY_OUTCOME, set()))
    (s.add if show else s.discard)(case_id)
    st.session_state[KEY_OUTCOME] = s


def reset_demo() -> None:
    """Deterministic demo reset: clears every selection, conversation, scenario, replay position and sandbox entry."""
    keep = {"data_source_choice"}
    for k in list(st.session_state.keys()):
        if k not in keep:
            del st.session_state[k]
