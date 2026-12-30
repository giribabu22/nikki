"""Working preferences (P6.3 of docs/NIKKI_INTELLIGENCE_PLAN.md): when you
work and how you like breaks, so a plan fits your day. Defaults until the
user says otherwise ("my work hours are 10 to 6"); nothing is inferred
without being asked.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from nikki.core.config import DATA_DIR
from nikki.core.save import load_json, save_json_atomic

PREFS_FILE = DATA_DIR / "work_prefs.json"

_HOURS_RE = re.compile(
    r"(?:work hours (?:are|is)|i work(?: from)?|working hours (?:are|is)|work from)\s+"
    r"(?P<a>\d{1,2})(?::(?P<am>\d{2}))?\s*(?P<ap>am|pm)?\s*(?:to|until|till|-)\s*"
    r"(?P<b>\d{1,2})(?::(?P<bm>\d{2}))?\s*(?P<bp>am|pm)?",
    re.I,
)
_BREAK_RE = re.compile(r"\bbreak every (?P<n>\d{2,3}) (?:minutes|mins)\b", re.I)


@dataclass
class WorkPrefs:
    work_start: float = 9.0
    work_end: float = 18.0
    deep_block_min: int = 90
    break_every_min: int = 90
    break_min: int = 10


def load(path=None) -> WorkPrefs:
    raw = load_json(PREFS_FILE if path is None else path, {})
    if not isinstance(raw, dict):
        return WorkPrefs()
    known = {k: v for k, v in raw.items() if k in WorkPrefs.__dataclass_fields__}
    try:
        return WorkPrefs(**known)
    except TypeError:
        return WorkPrefs()


def save(prefs: WorkPrefs, path=None) -> None:
    save_json_atomic(PREFS_FILE if path is None else path, asdict(prefs))


def forget_all(path=None) -> int:
    target = PREFS_FILE if path is None else path
    existed = target.exists()
    target.unlink(missing_ok=True)
    return int(existed)


def _hour(h: str, m: str | None, suffix: str | None, fallback_pm: bool) -> float:
    hour = int(h) % 24
    if suffix:
        hour = hour % 12 + (12 if suffix.lower() == "pm" else 0)
    elif fallback_pm and hour < 12:
        hour += 12
    return hour + (int(m) / 60 if m else 0.0)


def parse_work_hours(text: str) -> tuple[float, float] | None:
    """"i work from 10 to 6" -> (10.0, 18.0). Without am/pm an end time at or
    before the start is taken as the afternoon."""
    match = _HOURS_RE.search(text)
    if not match:
        return None
    start = _hour(match["a"], match["am"], match["ap"], False)
    end = _hour(match["b"], match["bm"], match["bp"], False)
    if end <= start and not match["bp"]:
        end += 12 if end + 12 <= 24 else 0
    if not (0 <= start < end <= 24):
        return None
    return start, end


def parse_break_every(text: str) -> int | None:
    match = _BREAK_RE.search(text)
    if not match:
        return None
    minutes = int(match["n"])
    return minutes if 20 <= minutes <= 240 else None


def describe(prefs: WorkPrefs) -> str:
    def clock(h: float) -> str:
        hour, minute = int(h), round((h - int(h)) * 60)
        return f"{hour % 12 or 12}{':%02d' % minute if minute else ''}{'am' if hour < 12 else 'pm'}"

    return f"You work {clock(prefs.work_start)} to {clock(prefs.work_end)}, with a break about every {prefs.break_every_min} minutes."
