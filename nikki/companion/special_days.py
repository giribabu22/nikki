"""Birthday and holiday awareness: lets the pet know today is special and
say something appropriate -- a birthday greeting (NIKKI_BIRTHDAY, format
MM-DD, in .env) or a short holiday line from a fixed-date calendar plus a
small movable-feast calendar.

Easter is computed exactly (Gauss's algorithm, Gregorian calendar) since
it's just arithmetic on the date. Diwali and Ramadan are genuinely lunar
and would need an external ephemeris/calendar library to compute honestly
-- rather than pull in that dependency, MOVABLE_FEASTS below is a plain
lookup table of their well-known public dates for a handful of nearby
years; it goes quiet (says nothing, doesn't crash) once a year runs off
the end of the table. Add more years to the table as they're published.
The greeting is spoken once per day and tracked in data/celebrated.json so
a long-running pet doesn't re-greet the same holiday on every background
tick.
"""
from __future__ import annotations

import os
from datetime import date

from nikki.interaction import tts
from nikki.core.config import DATA_DIR, OWNER_NAME
from nikki.core.save import load_json, save_json_atomic


def _easter(year: int) -> date:
    """Western (Gregorian) Easter Sunday via Gauss's algorithm."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    lval = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * lval) // 451
    month = (h + lval - 7 * m + 114) // 31
    day = ((h + lval - 7 * m + 114) % 31) + 1
    return date(year, month, day)


# Lunar-calendar holidays: real dates for the years listed, sourced from
# published civil calendars (not computed). See the module docstring for why.
MOVABLE_FEASTS: dict[int, dict[str, date]] = {
    2025: {"Diwali": date(2025, 10, 20), "Eid al-Fitr": date(2025, 3, 30)},
    2026: {"Diwali": date(2026, 11, 8), "Eid al-Fitr": date(2026, 3, 19)},
    2027: {"Diwali": date(2027, 10, 29), "Eid al-Fitr": date(2027, 3, 9)},
}

_MOVABLE_LINES = {
    "Diwali": "Happy Diwali! Here's to light beating darkness.",
    "Eid al-Fitr": "Eid Mubarak!",
    "Easter": "Happy Easter!",
}

BIRTHDAY_MMDD = os.getenv("NIKKI_BIRTHDAY", "").strip()
CELEBRATED_FILE = DATA_DIR / "celebrated.json"

# Fixed-date holidays. Movable feasts deliberately absent (see docstring).
HOLIDAYS = {
    (1, 1): "New Year's Day",
    (2, 14): "Valentine's Day",
    (3, 8): "International Women's Day",
    (4, 22): "Earth Day",
    (10, 31): "Halloween",
    (11, 1): "New month, fresh start",
    (12, 24): "Christmas Eve",
    (12, 25): "Christmas Day",
    (12, 31): "New Year's Eve",
}

_HOLIDAY_LINES = {
    "New Year's Day": "Happy New Year! Fresh start and all that.",
    "Valentine's Day": "Happy Valentine's Day. I'd be your valentine, if I could hold things.",
    "International Women's Day": "Happy Women's Day to the amazing humans out there!",
    "Earth Day": "Happy Earth Day. Let's keep this planet cozy.",
    "Halloween": "Boo! Happy Halloween.",
    "New month, fresh start": "New month! Fresh start energy.",
    "Christmas Eve": "Merry Christmas Eve!",
    "Christmas Day": "Merry Christmas! Hope yours is warm and happy.",
    "New Year's Eve": "Almost a new year. Thanks for a great one.",
}


def celebration_for(today: date) -> str | None:
    """Returns the name of today's celebration (holiday or the owner's
    birthday), or None. Birthday takes precedence over a same-day holiday;
    fixed-date holidays take precedence over movable feasts, which is only
    ever a tie-break since they don't share dates in practice."""
    if BIRTHDAY_MMDD:
        try:
            mm, dd = BIRTHDAY_MMDD.split("-")
            if (int(mm), int(dd)) == (today.month, today.day):
                return "birthday"
        except ValueError:
            pass
    fixed = HOLIDAYS.get((today.month, today.day))
    if fixed:
        return fixed
    if _easter(today.year) == today:
        return "Easter"
    for name, day in MOVABLE_FEASTS.get(today.year, {}).items():
        if day == today:
            return name
    return None


def was_celebrated(today: date) -> bool:
    # Phase 13: unified save helper returns {} on missing/corrupt files.
    return load_json(CELEBRATED_FILE, {}).get("last") == today.isoformat()


def mark_celebrated(today: date) -> None:
    save_json_atomic(CELEBRATED_FILE, {"last": today.isoformat()})  # Phase 13



def greet_if_special(today: date | None = None, say=None) -> bool:
    """Says the day's celebration line if today is special and it hasn't
    already been said today. Returns whether anything was said. `say`
    receives the line; the default speaks it on the spot, the background
    tick hands it to the agenda so it never talks over a live conversation.
    Thread-safe enough for the background tick (single writer, small file)."""
    say = say or tts.say
    today = today or date.today()
    special = celebration_for(today)
    if special is None or was_celebrated(today):
        return False
    if special == "birthday":
        say(f"Happy birthday, {OWNER_NAME}! Hope today's a great one.")
    else:
        line = _HOLIDAY_LINES.get(special) or _MOVABLE_LINES.get(special) or f"Happy {special}!"
        say(line)
    mark_celebrated(today)
    return True
