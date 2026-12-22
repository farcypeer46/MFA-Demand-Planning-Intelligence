"""Re-export of the SYNTHETIC generator (lives in mfa.ingestion.synthetic so the CLI can use it)."""

from mfa.ingestion.synthetic import make_bundle

__all__ = ["make_bundle"]
