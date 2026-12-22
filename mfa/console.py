"""Planner-readable progress on the terminal for `make cycle` and `make approvals` (IMP-17).

This is the only module that writes plain text to the terminal. Structured logs (structlog) go to a log file
(`runs/logs/mfa.log`), so the screen shows numbered steps in planning language, a heartbeat during long steps, and a
closing summary box, never raw log lines.
"""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TextIO

_out: TextIO | None = None  # None = quiet (tests, library use); set by enable()
_t0 = time.monotonic()


def enable(stream: TextIO | None = None) -> None:
    """Turn the console view on (the CLI does this for interactive commands)."""
    global _out, _t0
    _out = stream or sys.stdout
    _t0 = time.monotonic()


def disable() -> None:
    global _out
    _out = None


def say(text: str = "") -> None:
    if _out is not None:
        _out.write(text + "\n")
        _out.flush()


def step(n: int, total: int, title: str, detail: str = "") -> None:
    """'Step 2 of 6  Promo emails .......... 41 read, 43 of 45 verified'."""
    head = f"Step {n} of {total}  {title}"
    say(f"{head} {'.' * max(2, 38 - len(head))} {detail}".rstrip())


def elapsed() -> float:
    return time.monotonic() - _t0


@contextmanager
def heartbeat(label: str, every_s: float = 15.0) -> Iterator[None]:
    """Print '... still working (45 s)' while a long step runs, so a recording never shows a silent screen."""
    if _out is None:
        yield
        return
    stop = threading.Event()
    start = time.monotonic()

    def beat() -> None:
        while not stop.wait(every_s):
            say(f"           ... {label} ({time.monotonic() - start:.0f} s)")

    th = threading.Thread(target=beat, daemon=True)
    th.start()
    try:
        yield
    finally:
        stop.set()
        th.join(timeout=1)


def box(title: str, lines: list[str]) -> None:
    """Closing summary in a simple frame."""
    width = max(len(title), *(len(x) for x in lines)) + 4
    say("+" + "-" * (width - 2) + "+")
    say("| " + title.ljust(width - 4) + " |")
    say("|" + "-" * (width - 2) + "|")
    for x in lines:
        say("| " + x.ljust(width - 4) + " |")
    say("+" + "-" * (width - 2) + "+")
