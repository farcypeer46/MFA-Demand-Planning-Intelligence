"""Structured logging (structlog). No print statements anywhere in the pipeline."""

from __future__ import annotations

import atexit
import logging
from pathlib import Path

import structlog


def configure(level: int = logging.INFO) -> None:
    """Configure structlog for console output with ISO timestamps."""
    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.dev.ConsoleRenderer(colors=False),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
    )


def configure_file(path: Path, level: int = logging.INFO) -> None:
    """Send structured logs to a file (one JSON object per line), keeping the terminal for the planner view."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = path.open("a")
    atexit.register(fh.close)
    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.WriteLoggerFactory(file=path.open("a")),
        cache_logger_on_first_use=False,
    )


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Return a named structured logger."""
    return structlog.get_logger(name)  # type: ignore[no-any-return]
