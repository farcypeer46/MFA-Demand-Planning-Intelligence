"""Download M5 from Kaggle (terms: do not redistribute; data/raw is gitignored)."""

from __future__ import annotations

import subprocess
import zipfile
from pathlib import Path

from mfa.config import Config
from mfa.log import get_logger

log = get_logger(__name__)


def download_m5(cfg: Config) -> Path:
    """Fetch the configured M5 files into data/raw if missing. Needs Kaggle credentials and accepted rules."""
    raw = cfg.path("raw")
    raw.mkdir(parents=True, exist_ok=True)
    for name in cfg.settings.m5.files:
        target = raw / name
        if target.exists():
            continue
        log.info("downloading", file=name)
        res = subprocess.run(
            [
                "kaggle",
                "competitions",
                "download",
                "-c",
                cfg.settings.m5.competition,
                "-f",
                name,
                "-p",
                str(raw),
            ],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0 or "403" in res.stdout + res.stderr:
            raise RuntimeError(
                "Kaggle download failed. Accept the rules at "
                f"https://www.kaggle.com/competitions/{cfg.settings.m5.competition}/rules and retry.\n"
                + res.stdout[-500:]
                + res.stderr[-500:]
            )
        zipped = raw / f"{name}.zip"
        if zipped.exists():
            with zipfile.ZipFile(zipped) as zf:
                zf.extractall(raw)
            zipped.unlink()
    return raw
