"""Choose the data source. Never substitutes one source for another silently.

Sources (each read-only):
- ``backend``: the backend UI export (contract 1.0). Folder = ``MFA_UI_EXPORT_DIR``, else ``<checkout>/runs/ui_export/current``.
- ``package``: a sanitized data package in the same contract format (``MFA_UI_DATA_PACKAGE``, else ``ui/demo_bundle``),
  built by ``scripts/build_data_package.py``. This is what a hosted demonstration would read.
- ``committed``: the committed Phase 3 demonstration evidence in this repository.

Default order: an explicitly configured export, then a data package, then the checkout's export, then committed
evidence. The user can switch to any other *valid* source on screen. An invalid export is never mixed with
anything: it produces an error page, and another source is shown only after the user chooses it.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Union

import streamlit as st
from adapters import demo_package
from adapters.committed_frn import WithCommittedFRN
from adapters.demo_package import WithDemos
from adapters.evidence_provider import (
    REPO_ROOT,
    CommittedEvidenceProvider,
    EvidenceUnavailable,
    evidence_signature,
    missing_evidence_files,
)
from adapters.export_provider import (
    BackendExportProvider,
    ExportInvalid,
    ExportMissing,
    export_signature,
    load_export,
)
from adapters.supplement import Supplement, load_supplement

ENV_EXPORT_DIR = "MFA_UI_EXPORT_DIR"
ENV_PACKAGE_DIR = "MFA_UI_DATA_PACKAGE"
UI_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EXPORT_DIR = REPO_ROOT / "runs" / "ui_export" / "current"
DEFAULT_PACKAGE_DIR = UI_ROOT / "demo_bundle"
CHOICE_KEY = "data_source_choice"

Kind = Literal["backend", "package", "committed"]
Provider = Union[BackendExportProvider, CommittedEvidenceProvider]
LABELS: dict[str, str] = {
    "backend": "Planning data source",
    "package": "Planning data package",
    "committed": "Recorded evidence only",
}


@dataclass(frozen=True)
class Source:
    kind: Kind
    directory: Path | None
    status: Literal["ok", "missing", "invalid"]
    problems: tuple[str, ...] = ()
    incompatible_version: bool = False

    @property
    def label(self) -> str:
        return LABELS[self.kind]


@dataclass
class Resolution:
    status: Literal["ok", "invalid", "unavailable"]
    source: Source | None
    provider: Provider | None
    supplement: Supplement = field(default_factory=Supplement)
    sources: tuple[Source, ...] = ()
    problems: tuple[str, ...] = ()

    @property
    def kind(self) -> str:
        return self.source.kind if self.source else ""


def _env_dir(name: str) -> Path | None:
    v = os.environ.get(name, "").strip()
    return Path(v).expanduser().resolve() if v else None


@st.cache_resource(show_spinner=False, max_entries=8)
def _export(directory: str, _sig: tuple[tuple[str, int, int], ...]) -> Any:
    return load_export(Path(directory))


@st.cache_resource(show_spinner=False, max_entries=4)
def _committed(_sig: tuple[tuple[str, int, int], ...]) -> CommittedEvidenceProvider:
    return CommittedEvidenceProvider()


@st.cache_resource(show_spinner=False, max_entries=8)
def _supplement(directory: str, _sig: tuple[tuple[str, int, int], ...], _env: str, fallback: str = "") -> Supplement:
    return load_supplement(Path(directory) if directory else None, Path(fallback) if fallback else None)


def _package_fallback(chosen: Source) -> str:
    """The data package folder beside a backend export (MFA_UI_DATA_PACKAGE or ui/demo_bundle), or "" when there is none:
    an export carries no forecast-performance or evaluation files, the package has verbatim copies of them."""
    if chosen.kind != "backend":
        return ""
    d = _env_dir(ENV_PACKAGE_DIR) or DEFAULT_PACKAGE_DIR
    return str(d) if d is not None and d.is_dir() and d != chosen.directory else ""


def _probe(kind: Kind, d: Path | None) -> Source:
    if kind == "committed":
        missing = missing_evidence_files()
        return Source(kind, None, "missing" if missing else "ok", tuple(missing))
    if d is None or not (d / "manifest.json").is_file():
        return Source(kind, d, "missing")
    try:
        _export(str(d), export_signature(d))
        return Source(kind, d, "ok")
    except ExportMissing:
        return Source(kind, d, "missing")
    except ExportInvalid as exc:
        return Source(kind, d, "invalid", tuple(exc.problems), exc.incompatible_version)


def candidates() -> list[Source]:
    out: list[Source] = []
    env_export = _env_dir(ENV_EXPORT_DIR)
    if env_export:
        out.append(_probe("backend", env_export))
    out.append(_probe("package", _env_dir(ENV_PACKAGE_DIR) or DEFAULT_PACKAGE_DIR))
    if not env_export:
        out.append(_probe("backend", DEFAULT_EXPORT_DIR))
    out.append(_probe("committed", None))
    return out


def resolve(choice: str | None = None) -> Resolution:
    srcs = tuple(candidates())
    valid = [s for s in srcs if s.status == "ok"]
    chosen = next((s for s in valid if s.kind == choice), None) if choice else None
    if chosen is None:
        # The first source that exists decides; an invalid one blocks the default instead of falling through.
        first = next((s for s in srcs if s.status != "missing"), None)
        if first is not None and first.status == "invalid":
            return Resolution("invalid", first, None, sources=srcs, problems=first.problems)
        chosen = valid[0] if valid else None
    if chosen is None:
        return Resolution("unavailable", None, None, sources=srcs, problems=("No data source is available.",))
    env_tb = os.environ.get("MFA_UI_TRACKB_EXTRACT", "")
    try:
        if chosen.kind == "committed":
            prov: Provider = _committed(evidence_signature())
            sup = _supplement("", evidence_signature(), env_tb)
        else:
            assert chosen.directory is not None
            sig = export_signature(chosen.directory)
            prov = BackendExportProvider(_export(str(chosen.directory), sig), label=chosen.label)
            fb = _package_fallback(chosen)
            sup = _supplement(str(chosen.directory), sig + evidence_signature() + (export_signature(Path(fb)) if fb else ()),
                              env_tb, fb)
    except (EvidenceUnavailable, ExportInvalid, ExportMissing) as exc:
        return Resolution("unavailable", chosen, None, sources=srcs, problems=(str(exc),))
    if chosen.kind != "committed" and "FRN" not in prov.datasets() and not missing_evidence_files():
        # A planning export without FRN rows (a SYNTHETIC package): the FRN cases come from the committed evidence,
        # read-only and never joined with the planning data (adapters/committed_frn.py).
        prov = WithCommittedFRN(prov, _committed(evidence_signature()))  # type: ignore[assignment]
    pkg = _demo_package(_demo_signature())
    if pkg is not None:
        prov = WithDemos(prov, pkg)  # type: ignore[assignment]
    return Resolution("ok", chosen, prov, sup, srcs)


def _demo_signature() -> tuple[str, int, int]:
    p = demo_package._path()
    if p is None:
        return ("", 0, 0)
    st_ = p.stat()
    return (str(p), int(st_.st_mtime), st_.st_size)


@st.cache_resource(show_spinner=False)
def _demo_package(_sig: tuple[str, int, int]) -> demo_package.DemoPackage | None:
    return demo_package.load()[0]


def demo_status() -> str:
    """Why the recorded demonstrations are missing, or an empty string when they are loaded."""
    return demo_package.load()[1] if _demo_package(_demo_signature()) is None else ""


def active() -> Resolution:
    res = resolve(st.session_state.get(CHOICE_KEY))
    st.session_state["_resolution"] = res
    return res


def current() -> Resolution | None:
    return st.session_state.get("_resolution")


def synthetic() -> bool:
    """The planning slot holds SYNTHETIC demonstration data (labels say SYNTHETIC, never M5)."""
    p = current_provider()
    return bool(getattr(p, "synthetic", False))


def planning_label() -> str:
    from services import labels as lb

    return lb.planning_data(synthetic())


def current_provider() -> Provider | None:
    r = current()
    return r.provider if r else None


def supplement() -> Supplement:
    r = current()
    return r.supplement if r else Supplement()


def practice_synthetic() -> bool:
    """True when the practice scenario is built on SYNTHETIC data: the loaded extract says so, or, with no extract, the
    planning data is SYNTHETIC."""
    res = current()
    tb = getattr(getattr(res, "supplement", None), "trackb", None) if res else None
    return bool(tb.synthetic_data) if tb is not None else synthetic()
