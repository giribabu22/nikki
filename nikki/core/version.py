"""Application version metadata and semantic version comparison (Phase 3)."""
from __future__ import annotations

import re

APP_NAME = "Nikki"
APP_VERSION = "4.0.0"


def parse_version(version: str) -> tuple[int, ...]:
    """Parse 'v0.3.1' or '0.3.1-beta' into a comparable integer tuple."""
    nums = [int(part) for part in re.findall(r"\d+", str(version or ""))]
    return tuple(nums) if nums else (0,)


def is_newer(candidate: str, current: str = APP_VERSION) -> bool:
    """True when `candidate` is strictly newer than `current`."""
    a = list(parse_version(candidate))
    b = list(parse_version(current))
    width = max(len(a), len(b))
    a.extend([0] * (width - len(a)))
    b.extend([0] * (width - len(b)))
    return tuple(a) > tuple(b)
