#!/usr/bin/env python3
"""Check that relative links and in-page anchors in Markdown files resolve. Offline: external URLs are not fetched.

Usage: python -I scripts/check_links.py README.md docs/ARCHITECTURE.md ...
Exit code 1 if any link is broken.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

LINK = re.compile(r"(?<!\!)\[[^\]]*\]\(([^)\s]+)\)|!\[[^\]]*\]\(([^)\s]+)\)")
HEADING = re.compile(r"^#{1,6}\s+(.*)$", re.M)
FENCE = re.compile(r"```.*?```", re.S)


def anchor(text: str) -> str:
    """GitHub-style heading anchor."""
    text = re.sub(r"[`*_]", "", text.strip().lower())
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def anchors(path: Path) -> set[str]:
    body = FENCE.sub("", path.read_text("utf-8"))
    return {anchor(h) for h in HEADING.findall(body)}


def main(files: list[str]) -> int:
    broken: list[str] = []
    for name in files:
        src = Path(name)
        body = FENCE.sub("", src.read_text("utf-8"))
        for m in LINK.finditer(body):
            target = m.group(1) or m.group(2)
            if re.match(r"^(https?|mailto):", target):
                continue
            file_part, _, frag = target.partition("#")
            dest = (src.parent / file_part).resolve() if file_part else src.resolve()
            if not dest.exists():
                broken.append(f"{src}: missing target {target}")
            elif frag and dest.suffix == ".md" and frag not in anchors(dest):
                broken.append(f"{src}: missing anchor {target}")
    for b in broken:
        print(b)
    print(f"checked {len(files)} files: {len(broken)} broken link(s)")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
