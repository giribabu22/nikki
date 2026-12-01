"""How much machine there is, as one answer everything heavy can ask.

Nikki loads several models (speech recognition, her voice, optionally an
on-device brain) next to a 3D avatar and a camera. On a 32 GB desktop the
defaults are fine; on an 8 GB laptop the same defaults swap the machine to
a crawl. `profile()` is "low", "balanced" or "high", from installed RAM
unless NIKKI_PERFORMANCE_PROFILE says otherwise, and the heavy defaults
(config.py, main.py, the avatar, the local brain) read it.

Only defaults move: an explicit setting (NIKKI_STT_MODEL, NIKKI_CAMERA_FPS,
...) always wins over the profile.
"""
from __future__ import annotations

import functools
import os

_GB = float(2**30)
# An "8 GB" PC reports ~7.6-7.9 GB, a "16 GB" one ~15.6-15.9.
LOW_RAM_GB = 8.5
BALANCED_RAM_GB = 16.5
PROFILES = ("low", "balanced", "high")


def total_ram_gb() -> float:
    """Installed RAM in GB; 0.0 if it can't be read."""
    try:
        import psutil

        return psutil.virtual_memory().total / _GB
    except Exception:
        return 0.0


def available_ram_gb() -> float:
    """RAM free for a new allocation right now, in GB; 0.0 if unknown."""
    try:
        import psutil

        return psutil.virtual_memory().available / _GB
    except Exception:
        return 0.0


# Free memory at startup below this steps the profile down one level: a
# 16 GB laptop with 1.5 GB free swaps just like an 8 GB one if Nikki loads
# her full-size models next to whatever is already open.
PRESSURE_FREE_GB = 2.0
# Below this much installed RAM (a 4 GB machine) even the low profile's
# models are too big; tiny_machine() picks the smallest ones.
TINY_RAM_GB = 6.0


def profile_for(ram_gb: float, free_gb: float | None = None) -> str:
    """The profile a machine with `ram_gb` of RAM gets (and `free_gb` free
    right now, if known). Unknown RAM (0) is "balanced": never assume the
    best machine, never cripple an unknown one."""
    if ram_gb <= 0:
        return "balanced"
    if ram_gb < LOW_RAM_GB:
        level = 0
    elif ram_gb < BALANCED_RAM_GB:
        level = 1
    else:
        level = 2
    if free_gb is not None and 0 < free_gb < PRESSURE_FREE_GB:
        level = max(0, level - 1)
    return PROFILES[level]


def tiny_machine() -> bool:
    """A machine under ~6 GB installed RAM: the smallest speech model and the
    2D avatar by default. Never true when the RAM can't be read."""
    if os.getenv("NIKKI_PERFORMANCE_PROFILE", "").strip().lower() in ("balanced", "high"):
        return False
    ram = total_ram_gb()
    return 0 < ram < TINY_RAM_GB


@functools.lru_cache(maxsize=1)
def profile() -> str:
    """ "low" | "balanced" | "high". NIKKI_PERFORMANCE_PROFILE forces one;
    empty or "auto" picks from installed RAM. Read once per process."""
    forced = os.getenv("NIKKI_PERFORMANCE_PROFILE", "").strip().lower()
    if forced in PROFILES:
        return forced
    return profile_for(total_ram_gb(), available_ram_gb())


def is_low() -> bool:
    return profile() == "low"


def pick(low, balanced, high=None):
    """The value for this machine's profile (`high` defaults to `balanced`)."""
    current = profile()
    if current == "low":
        return low
    if current == "balanced" or high is None:
        return balanced
    return high


def describe() -> str:
    """One line for the startup log and Feature Status."""
    return f"{profile()} profile ({total_ram_gb():.0f} GB RAM, {available_ram_gb():.1f} GB free)"
