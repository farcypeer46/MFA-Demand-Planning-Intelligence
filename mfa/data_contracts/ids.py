"""Product id rules shared by every layer: real M5 ids and the independent SYNTHETIC ids of the demonstration package.

- M5: `CATEGORY_DEPT_NUM`, e.g. `HOBBIES_1_001`; its department is everything before the last underscore.
- SYNTHETIC (ADR-047): `SYN-HB-1042` (hobbies) / `SYN-HH-2087` (household). The pattern can never match an M5 id, and an M5
  text can never contain it, so adding it to a parser changes nothing on real data. Its department is `<CATEGORY>_SYN`.
"""

from __future__ import annotations

import re

M5_ITEM_PATTERN = r"(?:HOBBIES|HOUSEHOLD)_\d_\d{3}"
SYNTHETIC_ITEM_PATTERN = r"SYN-H[BH]-\d{4}"
ITEM_PATTERN = (
    f"(?:{M5_ITEM_PATTERN}|{SYNTHETIC_ITEM_PATTERN})"  # promotion parsers: real or synthetic product
)
SYNTHETIC_CATEGORY = {"HB": "HOBBIES", "HH": "HOUSEHOLD"}
SYNTHETIC_PREFIX = {v: k for k, v in SYNTHETIC_CATEGORY.items()}
_SYN = re.compile(r"SYN-(H[BH])-\d{4}")


def is_synthetic_item(item_id: str) -> bool:
    return _SYN.fullmatch(item_id) is not None


def dept_of(item_id: str) -> str:
    """Department of a product id (M5: `HOBBIES_1`; SYNTHETIC: `HOBBIES_SYN`)."""
    m = _SYN.fullmatch(item_id)
    if m is not None:
        return f"{SYNTHETIC_CATEGORY[m.group(1)]}_SYN"
    return item_id.rsplit("_", 1)[0]
