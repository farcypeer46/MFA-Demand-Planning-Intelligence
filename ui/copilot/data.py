"""Read-only view of the loaded planning data for the Copilot, with entity catalogs per dataset.

Wraps the UI's existing, validated provider (backend export or data package) and its supplement; it never opens
other files and never writes. Three experiences stay apart: M5 planning, the FreshRetailNet (FRN) investigation
benchmark, and the SYNTHETIC Track B approval demonstration.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from adapters.contract import ExceptionRecord, Investigation

M5_REGIONS = {"CA": "California", "TX": "Texas", "WI": "Wisconsin"}
REGION_WORDS = {
    "ca": "CA", "california": "CA", "cali": "CA",
    "tx": "TX", "texas": "TX",
    "wi": "WI", "wisconsin": "WI",
}
# Planning product ids: the M5 item pattern (any case), or an upper-case id of two or more segments joined by "-" or "_" with
# at least one letter and one digit (a SYNTHETIC package's ids, e.g. SYN-HB-1042; no format is assumed beyond that). The
# name is kept because verification imports it; every M5 id matches exactly as before. The general form matches a whole
# token only, and never a record id (exception, investigation or demonstration id, RECORD_ID_RE): those name a case, not a
# product, so INV-B-SYNTHETIC-SYN-HB-1042-CA-W166 is not read as an out-of-scope product.
RECORD_ID_PREFIXES = ("INV", "EXC", "DEMO")
RECORD_ID_RE = re.compile(r"(?<![A-Za-z0-9_-])(?:" + "|".join(RECORD_ID_PREFIXES) + r")-[A-Za-z0-9_-]*[A-Za-z0-9]")
M5_ITEM_RE = re.compile(r"\b((?i:(?:HOBBIES|HOUSEHOLD|FOODS)_\d_\d{3})"
                        r"|(?<![A-Za-z0-9_-])(?!(?:" + "|".join(RECORD_ID_PREFIXES) + r")-)"
                        r"(?=[A-Z0-9_-]*\d)(?=[A-Z0-9_-]*[A-Z][A-Z0-9_-]*[-_])[A-Z][A-Z0-9]*(?:[-_][A-Z0-9]+)+)\b")
FRN_PRODUCT_RE = re.compile(r"\bproduct[_ ]?(\d{1,4})\b", re.I)
FRN_STORE_RE = re.compile(r"\b(?:store|s)[_ ]?(\d{2,4})\b", re.I)


@dataclass
class DataContext:
    """Everything the tools may read. ``provider`` follows the UI provider protocol (adapters/*_provider.py)."""

    provider: Any
    supplement: Any = None
    source_label: str = ""
    _cache: dict[str, Any] = field(default_factory=dict)

    # ---- datasets --------------------------------------------------------------------------------------------
    def datasets(self) -> tuple[str, ...]:
        ds = tuple(d for d in self.provider.datasets() if d in ("M5", "FRN"))
        if self.trackb() is not None:
            ds = ds + ("SYNTHETIC_APPROVALS",)
        return ds

    def overview(self, dataset: str) -> Any:
        try:
            return self.provider.overview(dataset)
        except Exception:
            return None

    def definitions(self) -> dict[str, Any]:
        try:
            d = self.provider.definitions()
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def trackb(self) -> Any:
        return getattr(self.supplement, "trackb", None) if self.supplement is not None else None

    def forecast_evidence(self) -> Any:
        return getattr(self.supplement, "forecast", None) if self.supplement is not None else None

    def run_id(self) -> str:
        try:
            return str(self.provider.info().run_id or "")
        except Exception:
            return ""

    def data_as_of(self, dataset: str = "M5") -> str | None:
        ov = self.overview(dataset)
        if ov is not None:
            o = (ov.ext or {}).get("forecast_origin_week") or ov.data_as_of
            if o:
                return str(o)
        try:
            return self.provider.info().data_as_of
        except Exception:
            return None

    # ---- records ---------------------------------------------------------------------------------------------
    def exceptions(self, dataset: str) -> list[ExceptionRecord]:
        key = f"exc:{dataset}"
        if key not in self._cache:
            try:
                rows = [e for e in self.provider.exceptions(dataset) if e.dataset == dataset]
            except Exception:
                rows = []
            if dataset == "M5":
                rows.sort(key=lambda e: (e.priority is None, e.priority if e.priority is not None else 0))
            self._cache[key] = rows
        return self._cache[key]

    def exception_for(self, dataset: str, product: str, location: str | None) -> ExceptionRecord | None:
        """The listed exception for a product (and location). Without a location, only an unambiguous match counts."""
        hits = [e for e in self.exceptions(dataset) if e.product_id == product and (location is None or e.location_id == location)]
        if location is not None:
            return hits[0] if hits else None
        return hits[0] if len(hits) == 1 else None

    def locations_for(self, dataset: str, product: str) -> list[str]:
        locs = {e.location_id for e in self.exceptions(dataset) if e.product_id == product}
        locs |= {loc for (p, loc) in self.series(dataset) if p == product}
        return sorted(locs)

    def investigations(self, exception_id: str) -> dict[str, Investigation]:
        try:
            invs = self.provider.investigations_for(exception_id) or {}
        except Exception:
            invs = {}
        return {a: i for a, i in invs.items() if i is not None}

    def series(self, dataset: str) -> list[tuple[str, str]]:
        key = f"series:{dataset}"
        if key not in self._cache:
            try:
                self._cache[key] = list(self.provider.forecast_series(dataset) or [])
            except Exception:
                self._cache[key] = []
        return self._cache[key]

    def forecast_history(self, dataset: str, product: str, location: str) -> list[dict[str, Any]]:
        try:
            rows = self.provider.forecast_history(dataset, product, location) or []
        except Exception:
            rows = []
        return sorted(rows, key=lambda r: str(r.get("period") or ""))

    def case_history(self, exception_id: str) -> list[dict[str, Any]]:
        try:
            return list(self.provider.case_history(exception_id) or [])
        except Exception:
            return []

    def decisions(self) -> list[Any]:
        try:
            return list(self.provider.decisions() or [])
        except Exception:
            return []

    # ---- catalogs --------------------------------------------------------------------------------------------
    def products(self, dataset: str) -> set[str]:
        return {e.product_id for e in self.exceptions(dataset)} | {p for p, _ in self.series(dataset)}

    def locations(self, dataset: str) -> set[str]:
        return {e.location_id for e in self.exceptions(dataset)} | {loc for _, loc in self.series(dataset)}

    def product_dataset(self, product: str) -> list[str]:
        return [d for d in ("M5", "FRN") if product in self.products(d)]


def normalize_product(raw: str | None) -> str | None:
    """Canonical product id spelling (M5 upper-case, FRN 'product_<n>'). Returns None for empty input."""
    if not raw:
        return None
    s = raw.strip()
    m = M5_ITEM_RE.fullmatch(s)
    if m:
        return m.group(1).upper()
    m = FRN_PRODUCT_RE.fullmatch(s)
    if m:
        return f"product_{int(m.group(1))}"
    m = M5_ITEM_RE.fullmatch(s.upper())  # a planning id typed in lower case (FRN ids are matched first)
    if m:
        return m.group(1)
    return s


def normalize_region(raw: str | None) -> str | None:
    if not raw:
        return None
    return REGION_WORDS.get(raw.strip().lower(), raw.strip().upper())


def normalize_store(raw: str | None) -> str | None:
    if not raw:
        return None
    m = FRN_STORE_RE.fullmatch(raw.strip())
    return f"store_{int(m.group(1))}" if m else raw.strip()


def mentioned_entities(text: str) -> dict[str, list[str]]:
    """Entity ids written in the planner's text (deterministic; used to validate the model's interpretation)."""
    t = text or ""
    products = [m.upper() for m in M5_ITEM_RE.findall(t)] + [f"product_{int(n)}" for n in FRN_PRODUCT_RE.findall(t)]
    stores = [f"store_{int(n)}" for n in FRN_STORE_RE.findall(t)]
    words = re.findall(r"[A-Za-z]+", t)
    regions = []
    for w in words:
        r = REGION_WORDS.get(w.lower())
        # "ca"/"wi" are only regions when written in capitals; "texas" etc. in any case
        if r and (len(w) > 2 or w.isupper()):
            regions.append(r)
    return {"products": list(dict.fromkeys(products)), "stores": list(dict.fromkeys(stores)), "regions": list(dict.fromkeys(regions))}
