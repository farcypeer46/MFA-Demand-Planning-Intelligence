"""SAP IBP export adapter: documented extension point (no fake data).

A real implementation would read an IBP planning-view export (e.g. Excel add-in download or a CPI-DS flat file)
with columns PRDID, CUSTID/LOCID, PERIODID, ACTUALSQTY, PRICE and map them to the RawBundle layout:
sales (item x customer x day or week), calendar, prices. Mapping rules belong in `config/context.yaml`.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from mfa.ingestion.adapters.base import RawBundle


@dataclass(frozen=True)
class SapIbpExportAdapter:
    """Placeholder. Raises until a real export and mapping are provided."""

    export_path: Path
    name: str = "sap_ibp_export"

    def load(self) -> RawBundle:
        """Not implemented on purpose: there is no real SAP export in this project."""
        raise NotImplementedError(
            "SapIbpExportAdapter is an extension point. Provide a real IBP export and column mapping in config."
        )
