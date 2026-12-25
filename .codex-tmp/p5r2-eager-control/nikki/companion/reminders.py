"""Voice reminders/timers: "remind me in 10 minutes to stretch", "remind me
tomorrow at 9 AM to call Rahul." Parsing the time is separated from
storage/firing so it's independently testable, same split as
nikki/companion/games.py.

Reminders persist to data/reminders.json (same "plain JSON file, best-effort
save" pattern as affection.py/meetings.py) so a restart doesn't lose one set
five minutes ago. The background tick (ui.py, once a minute) calls due() to
pop and speak anything whose time has come; a reminder set for less than a
minute out may fire up to _BACKGROUND_TICK_MS late for the same reason.

Daily-help additions (additive, existing entries/behavior unchanged):
  - Each reminder gets a stable "id" so a fired-but-not-cleared one can be
    snoozed by voice ("snooze that for 10 minutes") without the caller having
    to track which one.
  - "repeat_seconds" turns a one-shot into a recurring reminder: due() still
    returns it once per firing, but instead of dropping it, advances "due" by
    the interval so it comes back around (skipping straight to the next
    future slot if the app was closed through more than one interval).
  - Fired reminders (time-based or app-triggered) are appended to a small
    "fired today" log (data/reminders_fired.json) so nikki/companion/daily.py's
    end-of-day recap has something to read -- due() only ever removes/
    reschedules, it never kept history before this.
  - App-triggered reminders ("remind me when I open vs code to commit") are
    stored the same way but with an "app" field instead of "due"; they're
    checked against app_focused bus events (see check_app_trigger), not the
    clock.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time as dt_time, timedelta, timezone
from pathlib import Path
from typing import Any

from nikki.ai import threads
from nikki.core.config import DATA_DIR
from nikki.core.db import Database, ensure_reminder_schema, mark_migrated, resolve_store_db
from nikki.core.save import load_json, save_json_atomic
from nikki.mind import tasks

REMINDERS_FILE = DATA_DIR / "reminders.json"
REMINDERS_FIRED_FILE = DATA_DIR / "reminders_fired.json"

_FIRED_LOG_RETENTION_DAYS = 2

_NUMBER_WORDS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "fifteen": 15,
    "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45, "sixty": 60,
}

_UNIT_SECONDS = {
    "second": 1, "seconds": 1, "sec": 1, "secs": 1,
    "minute": 60, "minutes": 60, "min": 60, "mins": 60,
    "hour": 3600, "hours": 3600, "hr": 3600, "hrs": 3600,
}

_DURATION_RE = re.compile(r"(\d+|[a-z-]+)\s*(second|minute|hour|sec|min|hr)s?\b")

_EVERY_RE = re.compile(r"\bevery\s+(\d+|[a-z-]+)?\s*(week|day|hour|minute|min)s?\b")
_EVERY_UNIT_SECONDS = {"week": 604800, "day": 86400, "hour": 3600, "minute": 60, "min": 60}


def parse_duration(text: str | None) -> timedelta | None:
    """Pulls a relative duration ("10 minutes", "an hour", "2 hours and 30
    minutes") out of spoken text. Returns None if nothing parseable is
    present. Multiple matches are summed, so "an hour and 15 minutes" works."""
    if not text:
        return None
    total_seconds = 0
    found = False
    for amount_str, unit in _DURATION_RE.findall(text.lower()):
        amount = _NUMBER_WORDS.get(amount_str)
        if amount is None and amount_str.isdigit():
            amount = int(amount_str)
        if amount is None:
            continue
        seconds_per = next((v for k, v in _UNIT_SECONDS.items() if k.startswith(unit)), None)
        if seconds_per is None:
            continue
        total_seconds += amount * seconds_per
        found = True
    if not found:
        return None
    return timedelta(seconds=total_seconds)


def parse_reminder(text: str) -> tuple[str, timedelta] | None:
    """Pulls (what, when) out of a full reminder request, handling both
    "remind me in 10 minutes to stretch" and "remind me to stretch in 10
    minutes" phrasings. Returns None if either half is missing."""
    lowered = text.lower()
    idx = lowered.find("remind me")
    if idx == -1:
        return None
    rest = text[idx + len("remind me") :].strip()
    duration = parse_duration(rest)
    if duration is None:
        return None
    what = _DURATION_RE.sub("", rest)
    what = re.sub(r"\bin\b|\bto\b|\band\b", " ", what, flags=re.IGNORECASE)
    what = re.sub(r"\s+", " ", what).strip(" .,")
    if not what:
        return None
    return what, duration


def is_calendar_repeat(text: str) -> bool:
    match = _EVERY_RE.search(text.lower())
    return bool(match and match.group(2) in ("day", "week"))


def parse_recurring_reminder(text: str) -> tuple[str, timedelta] | None:
    """Pulls (what, interval) out of "remind me every day/hour/30 minutes to
    X", handling both word orders like parse_reminder does. Returns None if
    either half is missing or the interval is unparseable."""
    lowered = text.lower()
    idx = lowered.find("remind me")
    if idx == -1:
        return None
    rest = text[idx + len("remind me") :].strip()
    match = _EVERY_RE.search(rest.lower())
    if match is None:
        return None
    amount_str, unit = match.group(1), match.group(2)
    amount = 1 if amount_str is None else (_NUMBER_WORDS.get(amount_str) or (int(amount_str) if amount_str.isdigit() else None))
    if not amount:
        return None
    interval = timedelta(seconds=amount * _EVERY_UNIT_SECONDS[unit])
    what = rest[: match.start()] + rest[match.end() :]
    what = re.sub(r"\bin\b|\bto\b|\band\b", " ", what, flags=re.IGNORECASE)
    what = re.sub(r"\s+", " ", what).strip(" .,")
    if not what:
        return None
    return what, interval


def parse_app_reminder(text: str) -> tuple[str, str] | None:
    """Pulls (what, app_name) out of "remind me when I open <app> to <what>"
    (either word order). Returns None if the "when I open" marker or either
    half is missing."""
    lowered = text.lower()
    idx = lowered.find("remind me")
    if idx == -1:
        return None
    rest = text[idx + len("remind me") :].strip()
    marker = "when i open"
    m_idx = rest.lower().find(marker)
    if m_idx == -1:
        return None
    after = rest[m_idx + len(marker) :].strip()
    before = rest[:m_idx].strip(" ,.")
    to_idx = after.lower().find(" to ")
    if to_idx != -1:
        app = after[:to_idx].strip(" ,.")
        what = after[to_idx + 4 :].strip(" ,.")
    else:
        app = after.strip(" ,.")
        what = before
    what = re.sub(r"\bto\b", " ", what, flags=re.IGNORECASE).strip(" ,.")
    if not app or not what:
        return None
    return what, app


EXACT = "exact"
CONFIRM = "confirm"
NEEDS_TIME = "needs_time"
PAST = "past"
INVALID = "invalid"

DAYPART_HOURS = {"morning": 9, "afternoon": 14, "evening": 18, "night": 20}
_DAYPART_WINDOWS = {"morning": (4, 11), "afternoon": (12, 17), "evening": (16, 23), "night": (18, 23)}
_DAY_NAMES = tuple(name.capitalize() for name in tasks._WEEKDAYS)
_MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July",
                "August", "September", "October", "November", "December")

_PARTS = "morning|afternoon|evening|night"
_MONTHS = {key.lower(): i for i, name in enumerate(_MONTH_NAMES, 1) for key in (name, name[:3])}
_MONTHS["sept"] = 9
_MONTH = "|".join(_MONTHS)
_ORDINAL = r"\d{1,2}(?:st|nd|rd|th)?"
_CALENDAR = (
    rf"(?:(?P<month>{_MONTH})\.?\s+(?P<number>{_ORDINAL})"
    rf"|(?P<first>{_ORDINAL})\s+(?:of\s+)?(?P<last>{_MONTH})\.?)"
    r"(?:,?\s+(?P<year>\d{4}))?"
)
_DAY_RE = re.compile(
    rf"\b(?:on\s+)?(?P<prefix>(?:this|next|coming)\s+)?"
    rf"(?P<day>today|(?:the )?day after tomorrow|tomorrow|{'|'.join(tasks._WEEKDAYS)}|"
    rf"\d{{4}}-\d{{2}}-\d{{2}}|{_CALENDAR})(?!['’]s)"
    rf"(?:\s+(?P<part>{_PARTS}))?\b"
)
_PART_RE = re.compile(rf"\b(?:(?P<lead>in\s+the|this|at)\s+(?P<part>{_PARTS})|(?P<tonight>tonight))\b")
_CLOCK_RE = re.compile(
    r"\b(?P<at>at\s+)?(?:"
    r"(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*(?P<mer>[ap])\.?\s?m\b\.?"
    r"|(?P<hh>\d{1,2}):(?P<mm>\d{2})\b"
    r"|(?P<noon>noon|midday)\b"
    r"|(?P<midnight>midnight)\b"
    r")"
    r"|\b(?P<at2>at\s+)(?P<hb>\d{1,2})(?:\s*o'?clock)?\b"
    r"(?!\s*(?:%|percent|minutes?|mins?|hours?|hrs?|seconds?|secs?)\b|[:.]\d)"
    r"|\b(?P<ho>\d{1,2})\s*o'?clock\b"
)
_ZONE_RE = re.compile(
    r"\s+(?P<zone>utc|gmt|ist|[ecmp][sd]t|cet|cest|bst)\b"
    r"(?:\s*(?P<sign>[+-])(?P<hours>\d{1,2})(?::?(?P<minutes>\d{2}))?)?"
)
_RELATIVE_MARKER_RE = re.compile(r"\b(?:in|after)\s+(?:\d+|[a-z-]+)\s*(?:second|minute|hour|sec|min|hr)s?\b")
_LEADING_FILLER_RE = re.compile(r"^(?:to|and)\s+", re.IGNORECASE)
_TRAILING_FILLER_RE = re.compile(r"\s+(?:to|and|at|on|by|for|in|this|next|before|until)$", re.IGNORECASE)


@dataclass(frozen=True)
class When:
    status: str
    due_at: datetime | None = None
    day: date | None = None
    spoken: str = ""
    delta: timedelta | None = None
    fixed_instant: datetime | None = None


def clock_text(moment: datetime) -> str:
    hour = moment.hour % 12 or 12
    suffix = "AM" if moment.hour < 12 else "PM"
    return f"{hour}:{moment.minute:02d} {suffix}" if moment.minute else f"{hour} {suffix}"


def describe(moment: datetime, now: datetime) -> str:
    days = (moment.date() - now.date()).days
    clock = clock_text(moment)
    if days == 0:
        return f"today at {clock}"
    if days == 1:
        return f"tomorrow at {clock}"
    weekday = _DAY_NAMES[moment.weekday()]
    if 1 < days < 7:
        return f"on {weekday} at {clock}"
    return f"on {weekday}, {_MONTH_NAMES[moment.month - 1]} {moment.day} at {clock}"


def _calendar_day(match: re.Match, today: date) -> date | None:
    if match.group("day").endswith("day after tomorrow"):
        return today + timedelta(days=2)
    month = match.group("month") or match.group("last")
    if not month:
        return tasks.parse_due(match.group("day"), today)
    number = int(re.sub(r"(st|nd|rd|th)$", "", match.group("number") or match.group("first")))
    year = match.group("year")
    # Include the next leap day even across a non-leap century.
    years = [int(year)] if year else range(today.year, today.year + 9)
    for candidate in years:
        try:
            result = date(candidate, _MONTHS[month], number)
        except ValueError:
            continue
        if year or result >= today:
            return result
    return None


def _rank_day(match: re.Match) -> int:
    if match.group("number") or match.group("first") or match.group("day")[0].isdigit():
        return 3
    if match.group("day") in ("today", "tomorrow"):
        return 2
    return 1 if match.group("prefix") or match.group(0).startswith("on") else 0


def _rank_clock(match: re.Match) -> int:
    return 1 if match.group("at") or match.group("at2") else 0


def _best(matches: list[re.Match], rank) -> re.Match | None:
    if not matches:
        return None
    top = max(rank(m) for m in matches)
    return next(m for m in matches if rank(m) == top)


def _clock_value(match: re.Match) -> tuple[int, int, bool] | None:
    if match.group("midnight"):
        return 0, 0, True
    if match.group("noon"):
        return 12, 0, True
    if match.group("mer"):
        hour, minute = int(match.group("h")), int(match.group("m") or 0)
        if not 1 <= hour <= 12 or minute > 59:
            return None
        return hour % 12 + (12 if match.group("mer") == "p" else 0), minute, True
    raw = match.group("hh") or match.group("hb") or match.group("ho")
    hour, minute = int(raw), int(match.group("mm") or 0)
    if hour > 23 or minute > 59:
        return None
    return hour, minute, hour == 0 or hour > 12 or (len(raw) == 2 and raw.startswith("0"))


def _hour_in_part(hour: int, part: str) -> int | None:
    low, high = _DAYPART_WINDOWS[part]
    for candidate in (hour % 12, hour % 12 + 12):
        if low <= candidate <= high:
            return candidate
    return None


def _likely_hour(hour: int) -> int:
    return hour + 12 if 1 <= hour <= 6 else hour


def _at(day: date, hour: int, minute: int) -> datetime:
    return datetime.combine(day, dt_time(hour, minute))


def _exact(due: datetime, now: datetime) -> When:
    return When(EXACT, due_at=due, day=due.date(), spoken=describe(due, now))


def _resolve(now: datetime, day: date | None, part: str | None, clock: tuple[int, int, bool] | None) -> When:
    today = now.date()
    if day is not None and day < today:
        return When(INVALID)
    if clock is not None:
        hour, minute, exact = clock
        if not exact and part:
            fitted = _hour_in_part(hour, part)
            if fitted is None:
                return When(INVALID, day=day)
            hour, exact = fitted, True
        if exact:
            if day is None:
                due = _at(today, hour, minute)
                return _exact(due if due > now else due + timedelta(days=1), now)
            due = _at(day, hour, minute)
            return _exact(due, now) if due > now else When(PAST, due_at=due, day=day, spoken=describe(due, now))
        if day is None or day == today:
            for candidate in (hour % 12, hour % 12 + 12):
                due = _at(today, candidate, minute)
                if due > now:
                    return _exact(due, now)
            if day == today:
                due = _at(today, _likely_hour(hour), minute)
                return When(PAST, due_at=due, day=day, spoken=describe(due, now))
            day = today + timedelta(days=1)
        due = _at(day, _likely_hour(hour), minute)
        if due <= now:
            return When(PAST, due_at=due, day=day, spoken=describe(due, now))
        return When(CONFIRM, due_at=due, day=day, spoken=describe(due, now))
    if part:
        due = _at(day or today, DAYPART_HOURS[part], 0)
        if due <= now:
            if day is not None:
                return When(NEEDS_TIME, day=day)
            due += timedelta(days=1)
        return When(CONFIRM, due_at=due, day=due.date(), spoken=describe(due, now))
    return When(NEEDS_TIME, day=day)


def _scan(text: str, now: datetime, day: date | None = None) -> tuple[When, list[tuple[int, int]]] | None:
    lowered = text.lower()
    spans: list[tuple[int, int]] = []
    clock_match = _best(list(_CLOCK_RE.finditer(lowered)), _rank_clock)
    zone = None
    if clock_match is not None:
        spans.append(clock_match.span())
        zone = _ZONE_RE.match(lowered, clock_match.end())
    reference = now
    if zone:
        spans.append(zone.span())
        hours, minutes = int(zone["hours"] or 0), int(zone["minutes"] or 0)
        if zone["zone"] not in ("utc", "gmt") or hours > 23 or minutes > 59:
            return When(INVALID), spans
        offset = timedelta(hours=hours, minutes=minutes)
        reference = now.astimezone(timezone(-offset if zone["sign"] == "-" else offset))
    part = None
    explicit_day = None
    day_match = _best(list(_DAY_RE.finditer(lowered)), _rank_day)
    if day_match is not None:
        spans.append(day_match.span())
        part = day_match.group("part")
        explicit_day = _calendar_day(day_match, reference.date())
        if explicit_day is None:
            return When(INVALID, day=day), spans
    part_match = None if part else _PART_RE.search(lowered)
    if part_match is not None:
        spans.append(part_match.span())
        if part_match.group("tonight"):
            part, explicit_day = "night", explicit_day or reference.date()
        else:
            part = part_match.group("part")
            if part_match.group("lead") == "this":
                explicit_day = explicit_day or reference.date()
    clock = None
    if clock_match is not None:
        clock = _clock_value(clock_match)
        if clock is None:
            return When(INVALID, day=explicit_day or day), spans
    if not spans:
        return None
    # Resolve wall time in the requested zone before converting back to the caller's clock.
    result = _resolve(reference.replace(tzinfo=None), explicit_day or day, part, clock)
    if result.due_at is None:
        return result, spans
    due = result.due_at.replace(tzinfo=reference.tzinfo)
    # Different fold timestamps indicate a skipped or repeated local clock reading.
    try:
        if due.timestamp() != due.replace(fold=1).timestamp():
            return When(INVALID, day=result.day), spans
        fixed = due if zone else None
        if zone:
            due = due.astimezone(now.tzinfo)
            if now.tzinfo is None:
                due = due.replace(tzinfo=None)
    except (OverflowError, ValueError, OSError):
        return When(INVALID), spans
    return When(result.status, due_at=due, day=due.date(), spoken=describe(due, now), fixed_instant=fixed), spans


def _prefers_relative(text: str, scanned) -> bool:
    return parse_duration(text) is not None and (scanned is None or _RELATIVE_MARKER_RE.search(text.lower()) is not None)


def _after_duration(now: datetime, delta: timedelta) -> datetime:
    # A duration measures elapsed time even when the local clock changes.
    return datetime.fromtimestamp(now.timestamp() + delta.total_seconds(), now.tzinfo)


def _relative(delta: timedelta, now: datetime) -> When:
    due = _after_duration(now, delta)
    return When(EXACT, due_at=due, day=due.date(), spoken=describe(due, now), delta=delta)


def parse_when(text: str | None, now: datetime | None = None, day: date | None = None) -> When | None:
    if not text:
        return None
    now = now or datetime.now()
    scanned = _scan(text, now, day)
    if _prefers_relative(text, scanned):
        return _relative(parse_duration(text), now)
    return scanned[0] if scanned else None


def _clean_what(text: str, spans: list[tuple[int, int]]) -> str:
    kept, cursor = [], 0
    for start, end in sorted(spans):
        kept.append(text[cursor:start])
        cursor = max(cursor, end)
    kept.append(text[cursor:])
    what = re.sub(r"\s+", " ", " ".join(kept)).strip(" .,!?")
    previous = None
    while what != previous:
        previous = what
        what = _TRAILING_FILLER_RE.sub("", _LEADING_FILLER_RE.sub("", what)).strip(" .,!?")
    return what


def parse_request(text: str, now: datetime | None = None) -> tuple[str, When | None] | None:
    lowered = text.lower()
    idx = lowered.find("remind me")
    if idx == -1:
        return None
    now = now or datetime.now()
    rest = text[idx + len("remind me") :].strip()
    scanned = _scan(rest, now)
    if _prefers_relative(rest, scanned):
        legacy = parse_reminder(text)
        if legacy is None:
            return None
        what, delta = legacy
        return what, _relative(delta, now)
    if scanned is None:
        if not re.match(r"(?:to|that|about)\s", rest, re.IGNORECASE):
            return None
        what = _clean_what(rest, [])
        return (what, None) if what else None
    when, spans = scanned
    what = _clean_what(rest, spans)
    return (what, when) if what else None


REMINDER_URGENCY = 0.9
_REMINDER_TTL_S = 12 * 3600.0


def propose(state, what: str, reminder_id: str | None = None) -> None:
    """Hand a due reminder to the agenda (nikki/ai/agenda.py) instead of
    speaking it on the spot: the brain says it when you can hear it -- held
    while the screen is locked or a meeting is on, merged with any others
    that fell due meanwhile -- and opens the "done or later?" question
    (nikki/ai/threads.py) at that moment, so the next tap can answer it.
    Also publishes reminder_fired for the session journal."""
    context: dict[str, Any] = {"what": what}
    if reminder_id is not None:
        context["reminder_id"] = reminder_id
    data: dict[str, Any] = {"what": what}
    if reminder_id is not None:
        data["reminder_id"] = reminder_id
    proposal = state.agenda.propose(
        "reminder",
        f"Reminder: {what}.",
        REMINDER_URGENCY,
        _REMINDER_TTL_S,
        merge_key="reminder",
        thread=(threads.REMINDER_ACK, context),
        data=data,
    )
    if proposal is None:
        return
    bus = getattr(state, "bus", None)
    if bus is not None:
        payload = {"what": what}
        if reminder_id is not None:
            payload["reminder_id"] = reminder_id
        bus.publish("reminder_fired", **payload)


STATUS_PENDING = "pending"
STATUS_DUE = "due"
STATUS_DELIVERED = "delivered"
STATUS_ACKNOWLEDGED = "acknowledged"
STATUS_SNOOZED = "snoozed"
STATUS_CANCELLED = "cancelled"
STATUS_MISSED = "missed"

ALL_STATUSES = frozenset({
    STATUS_PENDING,
    STATUS_DUE,
    STATUS_DELIVERED,
    STATUS_ACKNOWLEDGED,
    STATUS_SNOOZED,
    STATUS_CANCELLED,
    STATUS_MISSED,
})

ACTIVE_STATUSES = frozenset({
    STATUS_PENDING,
    STATUS_DUE,
    STATUS_SNOOZED,
    STATUS_MISSED,
})

VALID_TRANSITIONS: dict[str, frozenset[str]] = {
    STATUS_PENDING: frozenset({STATUS_DUE, STATUS_MISSED, STATUS_CANCELLED}),
    STATUS_DUE: frozenset({STATUS_DELIVERED, STATUS_ACKNOWLEDGED, STATUS_SNOOZED, STATUS_MISSED, STATUS_CANCELLED}),
    STATUS_DELIVERED: frozenset({STATUS_ACKNOWLEDGED, STATUS_SNOOZED, STATUS_CANCELLED}),
    STATUS_SNOOZED: frozenset({STATUS_DUE, STATUS_MISSED, STATUS_CANCELLED}),
    STATUS_MISSED: frozenset({STATUS_DUE, STATUS_ACKNOWLEDGED, STATUS_SNOOZED, STATUS_CANCELLED}),
    STATUS_ACKNOWLEDGED: frozenset(),
    STATUS_CANCELLED: frozenset(),
}

DEFAULT_MISSED_GRACE_S = 3600.0
DEFAULT_RETRY_BACKOFF_S = 60.0
MAX_RETRY_BACKOFF_S = 900.0


@dataclass(frozen=True)
class DeliveryClaim:
    owner: str
    kind: str
    # One utterance may contain several reminders. Fence each by its snooze generation.
    members: tuple[tuple[str, str, int], ...]  # reminder ID, attempt ID, generation


# Never turn a possibly heard utterance into a retry or a missed announcement.
_UNCLAIMED = """
    SELECT * FROM reminders AS r WHERE r.status = ? AND NOT EXISTS (
        SELECT 1 FROM reminder_delivery_attempts AS a
        WHERE a.reminder_id = r.id AND a.generation = r.snooze_count
        AND a.status IN ('claimed', 'playing', 'succeeded', 'uncertain')
    ) ORDER BY coalesce(r.due_at, r.created_at) ASC
"""


class InvalidTransitionError(ValueError):
    """Raised when a reminder lifecycle transition is not allowed."""


@dataclass(frozen=True)
class MigrationResult:
    source: str
    digest: str
    status: str
    total: int = 0
    imported: int = 0
    already_present: int = 0
    rejected: int = 0
    backup_path: str | None = None
    already_migrated: bool = False
    detail: str | None = None


@dataclass(frozen=True)
class RecoveryReport:
    to_deliver: list[dict[str, Any]] = field(default_factory=list)
    missed: list[dict[str, Any]] = field(default_factory=list)
    awaiting_ack: list[dict[str, Any]] = field(default_factory=list)
    uncertain: list[dict[str, Any]] = field(default_factory=list)


def _norm_text(text: str) -> str:
    return " ".join(text.strip().lower().split())


def _dedupe_key(
    kind: str,
    what: str,
    *,
    due_ts: float | None = None,
    repeat_seconds: float | None = None,
    app_trigger: str | None = None,
    parent_id: str | None = None,
) -> str:
    norm_what = _norm_text(what)
    if parent_id is not None and due_ts is not None:
        return f"occ:{parent_id}:{due_ts}"
    if kind == "recurring":
        return f"recurring:{norm_what}:{round(float(repeat_seconds or 0.0), 3)}"
    if kind == "app":
        return f"app:{_norm_text(app_trigger or '')}:{norm_what}"
    return f"once:{norm_what}:{round(float(due_ts or 0.0))}"


def _dt_to_ts(dt: datetime) -> float:
    return dt.timestamp()


def _ts_to_dt(ts: float | None, local_due: str | None = None) -> datetime | None:
    if local_due:
        parsed = _safe_parse(local_due)
        if parsed is not None:
            return parsed
    if ts is None:
        return None
    return datetime.fromtimestamp(float(ts))


def _tz_offset_seconds(dt: datetime) -> int | None:
    offset = dt.utcoffset()
    if offset is None:
        local = dt.astimezone()
        offset = local.utcoffset()
    return int(offset.total_seconds()) if offset is not None else None


def _dt_from_ts_like(ts: float, reference_local: str | None) -> datetime:
    ref = _safe_parse(reference_local)
    if ref is not None and ref.tzinfo is not None:
        return datetime.fromtimestamp(ts, tz=ref.tzinfo)
    return datetime.fromtimestamp(ts)


_LOG = logging.getLogger(__name__)
_RUNTIME = uuid.uuid4().hex


def _clock_origin():
    return (time.time_ns() - time.monotonic_ns()) / 1e9


def _sync_clock(conn):
    """Rebase running timers once per wall-clock jump across store connections.

    Absolute deadlines and historical activation/claim times stay fixed. After
    process restart only persisted Unix timestamps are portable.
    """
    origin = _clock_origin()
    prior = conn.execute("SELECT runtime, origin FROM reminder_clock").fetchone()
    if prior and prior["runtime"] == _RUNTIME:
        shift = origin - prior["origin"]
        if abs(shift) < 1:
            return
        _LOG.warning("reminder_clock_jump", extra={"shift_seconds": shift})
        conn.execute("UPDATE reminder_delivery_attempts SET lease_shift = lease_shift + ? "
                     "WHERE status IN ('claimed','playing')", (shift,))
        conn.execute("UPDATE reminders SET retry_anchor = coalesce(retry_anchor, "
                     "max(coalesce(due_marked_at, 0), coalesce(last_attempt_at, 0))) + ?, "
                     "grace_shift = grace_shift + ? WHERE status IN ('due','missed')", (shift, shift))
        for row in conn.execute("SELECT id, due_at FROM reminders WHERE status = 'snoozed' "
                                "OR (status = 'pending' AND elapsed = 1)").fetchall():
            due = row["due_at"] + shift
            local = datetime.fromtimestamp(due).astimezone()
            conn.execute("UPDATE reminders SET due_at = ?, local_due = ?, tz_offset_s = ? WHERE id = ?",
                         (due, local.isoformat(), _tz_offset_seconds(local), row["id"]))
    conn.execute("INSERT OR REPLACE INTO reminder_clock VALUES (1, ?, ?)", (_RUNTIME, origin))


def _resolve_wall(wall, now):
    """Resolve only a unique local instant using the target date's zone rules."""
    try:
        candidate = wall.replace(tzinfo=now.tzinfo, fold=0)
        stamp = candidate.timestamp()
        if stamp != candidate.replace(fold=1).timestamp():
            return None
        if datetime.fromtimestamp(stamp, now.tzinfo).replace(tzinfo=None) != wall:
            return None
        return candidate if candidate.tzinfo else candidate.astimezone()
    except (OverflowError, ValueError, OSError, KeyError):
        return None


def _calendar_slot(wall, days, now, rid):
    # Never normalize a gap to another hour or choose a fold arbitrarily.
    for _ in range(3):
        due = _resolve_wall(wall, now)
        if due is not None:
            return due
        _LOG.warning("reminder_invalid_wall_time", extra={"reminder_id": rid, "wall_time": wall.isoformat()})
        if not days:
            break
        wall += timedelta(days=days)
    return None


def _refresh_calendar(conn, now):
    _sync_clock(conn)
    for row in conn.execute("SELECT * FROM reminders WHERE status = 'pending' "
                            "AND calendar_wall IS NOT NULL").fetchall():
        wall = _safe_parse(row["calendar_wall"])
        if row["last_error"] == "invalid_calendar_time" and not row["calendar_days"]:
            due = _resolve_wall(wall, now) if wall else None
        else:
            due = _calendar_slot(wall, row["calendar_days"], now, row["id"]) if wall else None
        if due is None:
            # Keep the original wall for re-evaluation on the next zone change.
            conn.execute("UPDATE reminders SET last_error = 'invalid_calendar_time' "
                         "WHERE id = ? AND last_error IS NOT 'invalid_calendar_time'", (row["id"],))
        elif due.timestamp() != row["due_at"] or row["last_error"] == "invalid_calendar_time":
            conn.execute("UPDATE reminders SET due_at = ?, local_due = ?, tz_offset_s = ?, "
                         "calendar_wall = ?, last_error = NULL WHERE id = ?",
                         (due.timestamp(), due.isoformat(), _tz_offset_seconds(due),
                          due.replace(tzinfo=None).isoformat(), row["id"]))


def _advance_recurring(conn, entry, now):
    """Coalesce delayed ticks to the latest valid slot, including on restart."""
    stamp = now.timestamp()
    days = entry["calendar_days"]
    last = entry["due_at"]
    if days:
        wall = datetime.fromisoformat(entry["calendar_wall"])
        step = timedelta(days=days)
        count = max(0, (now.date() - wall.date()).days // days)
        for index in range(max(0, count - 2), count + 2):
            due = _calendar_slot(wall + index * step, days, now, entry["id"])
            if due is None:
                raise ValueError("Cannot resolve recurring reminder timezone")
            if due.timestamp() > stamp:
                break
            last = due.timestamp()
    else:
        interval = entry["repeat_seconds"]
        last += int((stamp - last) // interval) * interval
        due = datetime.fromtimestamp(last + interval, now.tzinfo)
    entry["local_due"] = datetime.fromtimestamp(last, now.tzinfo).isoformat()
    conn.execute("UPDATE reminders SET due_at = ?, local_due = ?, tz_offset_s = ?, "
                 "calendar_wall = ?, updated_at = ? WHERE id = ? AND status = 'pending'",
                 (due.timestamp(), due.isoformat(), _tz_offset_seconds(due),
                  due.replace(tzinfo=None).isoformat() if days else None, stamp, entry["id"]))
    return last


class ReminderStore:
    """Durable reminder store backed by SQLite (data/nikki.db) with JSON
    migration and legacy JSON fallback when an isolated non-default JSON path
    is passed without a Database instance."""

    def __init__(
        self,
        path=REMINDERS_FILE,
        fired_path=REMINDERS_FIRED_FILE,
        db: Database | None = None,
        use_default_db: bool | None = None,
    ) -> None:
        default_file = Path(REMINDERS_FILE)
        self._path = Path(path)
        self._fired_path = Path(fired_path)
        self._lock = threading.Lock()
        if use_default_db is None:
            try:
                use_default_db = self._path.resolve() == default_file.resolve()
            except OSError:
                use_default_db = str(self._path) == str(default_file)
        self._db = resolve_store_db(db, use_default_db, require_sqlite_if_enabled=True)
        self._delivery_owner = uuid.uuid4().hex
        self._migrated_json = False
        if self._db is not None:
            self._timers = ensure_reminder_schema(self._db) >= 4
            self._ensure_migrated()

    def _ensure_migrated(self) -> MigrationResult | None:
        if self._db is None or self._migrated_json:
            return None
        self._migrated_json = True
        if self._path.exists():
            return self.migrate_json(self._path)
        return None

    def _load(self) -> list[dict]:
        if self._db is not None:
            rows = self._db.query(
                "SELECT * FROM reminders WHERE status IN ('pending', 'due', 'snoozed', 'missed') ORDER BY due_at ASC, created_at ASC"
            )
            out = []
            for r in rows:
                item: dict[str, Any] = {"id": r["id"], "what": r["what"], "status": r["status"]}
                if r["due_at"] is not None:
                    due_dt = _ts_to_dt(r["due_at"], r.get("local_due"))
                    if due_dt is not None:
                        item["due"] = due_dt.isoformat()
                if r["repeat_seconds"] is not None:
                    item["repeat_seconds"] = r["repeat_seconds"]
                if r["app_trigger"] is not None:
                    item["app"] = r["app_trigger"]
                out.append(item)
            return out
        data = load_json(self._path, [])
        return data if isinstance(data, list) else []

    def _save(self, reminders: list[dict]) -> None:
        if self._db is not None:
            return
        save_json_atomic(self._path, reminders)

    def _insert_sql(
        self,
        *,
        entry_id: str,
        what: str,
        kind: str,
        status: str,
        due_dt: datetime | None,
        now_dt: datetime,
        repeat_seconds: float | None = None,
        app_trigger: str | None = None,
        parent_id: str | None = None,
        source: str = "user",
        session_id: str | None = None,
        request_id: str | None = None,
        duration_s: float | None = None,
        dedupe_key: str | None = None,
        due_marked_at: float | None = None,
        calendar_wall: str | None = None,
        calendar_days: int | None = None,
    ) -> str:
        assert self._db is not None
        clean_what = what.strip()
        if not clean_what:
            raise ValueError("Reminder text must not be empty.")
        due_ts = _dt_to_ts(due_dt) if due_dt is not None else None
        local_due = due_dt.isoformat() if due_dt is not None else None
        tz_offset_s = _tz_offset_seconds(due_dt) if due_dt is not None else None
        now_ts = _dt_to_ts(now_dt)
        key = dedupe_key or _dedupe_key(
            kind,
            clean_what,
            due_ts=due_ts,
            repeat_seconds=repeat_seconds,
            app_trigger=app_trigger,
            parent_id=parent_id,
        )
        if calendar_wall:
            key = f"calendar:{key}" if calendar_days else f"wall:{_norm_text(clean_what)}:{calendar_wall}"
        # A relative retry can calculate a different deadline. Identify the original
        # instruction by its duration, and keep its binding even after completion.
        if request_id is not None:
            if not isinstance(request_id, str) or not request_id.strip():
                raise ValueError("A reminder request ID must be a nonempty string.")
            payload = [kind, _norm_text(clean_what), duration_s, due_ts if duration_s is None else None,
                       repeat_seconds, app_trigger]
            legacy_fingerprint = hashlib.sha256(json.dumps(payload).encode()).hexdigest()
            if calendar_wall:
                payload[3] = ["calendar", calendar_days or calendar_wall]
            fingerprint = hashlib.sha256(json.dumps(payload).encode()).hexdigest()
        with self._db.transaction() as conn:
            if self._timers:
                _sync_clock(conn)
            if request_id is not None:
                prior = conn.execute(
                    "SELECT fingerprint, reminder_id FROM reminder_requests WHERE request_id = ?", (request_id,)
                ).fetchone()
                if prior is not None:
                    if prior["fingerprint"] not in (fingerprint, legacy_fingerprint):
                        raise ValueError("Reminder request ID already used for a different instruction.")
                    return str(prior["reminder_id"])
            existing = conn.execute(
                "SELECT id FROM reminders WHERE dedupe_key = ? AND status IN ('pending', 'due', 'snoozed', 'missed') LIMIT 1",
                (key,),
            ).fetchone()
            if existing is not None:
                entry_id = str(existing["id"])
            else:
                conn.execute(
                    "INSERT INTO reminders ("
                    "id, what, kind, status, due_at, original_due_at, local_due, tz_offset_s, "
                    "repeat_seconds, app_trigger, parent_id, dedupe_key, source, session_id, "
                    "created_at, updated_at, due_marked_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        entry_id,
                        clean_what,
                        kind,
                        status,
                        due_ts,
                        due_ts,
                        local_due,
                        tz_offset_s,
                        repeat_seconds,
                        app_trigger,
                        parent_id,
                        key,
                        source,
                        session_id,
                        now_ts,
                        now_ts,
                        due_marked_at,
                    ),
                )
                if self._timers:
                    conn.execute("UPDATE reminders SET calendar_wall = ?, calendar_days = ?, elapsed = ? WHERE id = ?",
                                 (calendar_wall, calendar_days, int(duration_s is not None and not calendar_days), entry_id))
            if request_id is not None:
                conn.execute(
                    "INSERT INTO reminder_requests (request_id, fingerprint, reminder_id) VALUES (?, ?, ?)",
                    (request_id, fingerprint, entry_id),
                )
        return entry_id

    def add(
        self,
        what: str,
        due_in: timedelta,
        now: datetime | None = None,
        *,
        source: str = "user",
        session_id: str | None = None,
        request_id: str | None = None,
    ) -> str:
        """Adds a one-shot reminder. Returns its id."""
        now = now or datetime.now()
        due_dt = _after_duration(now, due_in)
        entry_id = uuid.uuid4().hex
        if self._db is not None:
            return self._insert_sql(
                entry_id=entry_id,
                what=what,
                kind="once",
                status=STATUS_PENDING,
                due_dt=due_dt,
                now_dt=now,
                source=source,
                session_id=session_id,
                request_id=request_id,
                duration_s=due_in.total_seconds(),
            )
        with self._lock:
            reminders = self._load()
            reminders.append({"id": entry_id, "what": what, "due": due_dt.isoformat()})
            self._save(reminders)
        return entry_id

    def add_at(
        self,
        what: str,
        due_at: datetime,
        now: datetime | None = None,
        *,
        source: str = "user",
        session_id: str | None = None,
        request_id: str | None = None,
    ) -> str:
        now = now or datetime.now()
        entry_id = uuid.uuid4().hex
        if self._db is not None:
            wall = due_at.isoformat() if due_at.tzinfo is None else None
            if wall:
                due_at = _resolve_wall(due_at, now)
                if due_at is None:
                    raise ValueError("Ambiguous or nonexistent reminder time")
            return self._insert_sql(
                entry_id=entry_id,
                what=what,
                kind="once",
                status=STATUS_PENDING,
                due_dt=due_at,
                calendar_wall=wall,
                now_dt=now,
                source=source,
                session_id=session_id,
                request_id=request_id,
            )
        with self._lock:
            reminders = self._load()
            reminders.append({"id": entry_id, "what": what, "due": due_at.isoformat()})
            self._save(reminders)
        return entry_id

    def add_recurring(
        self,
        what: str,
        interval: timedelta,
        now: datetime | None = None,
        *,
        source: str = "user",
        session_id: str | None = None,
        request_id: str | None = None,
        calendar: bool = True,
    ) -> str:
        """A reminder that reschedules itself by `interval` every time it
        fires, instead of being dropped once due() pops it."""
        now = now or datetime.now()
        entry_id = uuid.uuid4().hex
        if interval <= timedelta(0):
            raise ValueError("Recurring interval must be positive")
        days = interval.days if calendar and interval == timedelta(days=interval.days) else None
        due_dt = (_calendar_slot(now.replace(tzinfo=None) + interval, days, now, entry_id)
                  if days else _after_duration(now, interval))
        if due_dt is None:
            raise ValueError("Cannot resolve recurring reminder time")
        if self._db is not None:
            return self._insert_sql(
                entry_id=entry_id,
                what=what,
                kind="recurring",
                status=STATUS_PENDING,
                due_dt=due_dt,
                now_dt=now,
                repeat_seconds=interval.total_seconds(),
                calendar_days=days,
                calendar_wall=due_dt.replace(tzinfo=None).isoformat() if days else None,
                source=source,
                session_id=session_id,
                request_id=request_id,
                duration_s=interval.total_seconds(),
            )
        with self._lock:
            reminders = self._load()
            reminders.append(
                {
                    "id": entry_id,
                    "what": what,
                    "due": due_dt.isoformat(),
                    "repeat_seconds": interval.total_seconds(),
                }
            )
            self._save(reminders)
        return entry_id

    def add_app_trigger(
        self,
        what: str,
        app: str,
        now: datetime | None = None,
        *,
        source: str = "user",
        session_id: str | None = None,
        request_id: str | None = None,
    ) -> str:
        """A reminder that fires the next time `app` is the focused window
        (see check_app_trigger), rather than at a specific time."""
        now = now or datetime.now()
        entry_id = uuid.uuid4().hex
        app_clean = app.strip().lower()
        if self._db is not None:
            return self._insert_sql(
                entry_id=entry_id,
                what=what,
                kind="app",
                status=STATUS_PENDING,
                due_dt=None,
                now_dt=now,
                app_trigger=app_clean,
                source=source,
                session_id=session_id,
                request_id=request_id,
            )
        with self._lock:
            reminders = self._load()
            reminders.append({"id": entry_id, "what": what, "app": app_clean})
            self._save(reminders)
        return entry_id

    def get(self, reminder_id: str) -> dict[str, Any] | None:
        if self._db is None:
            for r in self._load():
                if r.get("id") == reminder_id:
                    return dict(r)
            return None
        return self._db.one("SELECT * FROM reminders WHERE id = ?", (reminder_id,))

    def _spawn_recurring_occurrence(
        self,
        conn: sqlite3.Connection,
        parent: dict[str, Any],
        occ_due_ts: float,
        now_ts: float,
        *,
        status: str = STATUS_DUE,
    ) -> dict[str, Any] | None:
        occ_id = uuid.uuid4().hex
        occ_dt = _dt_from_ts_like(occ_due_ts, parent.get("local_due"))
        occ_key = _dedupe_key("once", parent["what"], due_ts=occ_due_ts, parent_id=parent["id"])
        # Caller holds BEGIN IMMEDIATE. Original slots survive snoozes and terminal
        # transitions, unlike the mutable active dedupe key.
        existing = conn.execute(
            "SELECT 1 FROM reminders WHERE parent_id = ? AND original_due_at = ? LIMIT 1",
            (parent["id"], occ_due_ts),
        ).fetchone()
        if existing is not None:
            return None
        due_marked_at = now_ts if status == STATUS_DUE else None
        missed_at = now_ts if status == STATUS_MISSED else None
        conn.execute(
            "INSERT INTO reminders ("
            "id, what, kind, status, due_at, original_due_at, local_due, tz_offset_s, "
            "parent_id, dedupe_key, source, session_id, created_at, updated_at, due_marked_at, missed_at"
            ") VALUES (?, ?, 'once', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                occ_id,
                parent["what"],
                status,
                occ_due_ts,
                occ_due_ts,
                occ_dt.isoformat(),
                _tz_offset_seconds(occ_dt),
                parent["id"],
                occ_key,
                parent.get("source") or "user",
                parent.get("session_id"),
                now_ts,
                now_ts,
                due_marked_at,
                missed_at,
            ),
        )
        row = conn.execute("SELECT * FROM reminders WHERE id = ?", (occ_id,)).fetchone()
        return dict(row)

    def poll_due(self, now=None, *, maintenance=False):
        """Keep idle seconds read-only. Recheck zone rules on maintenance ticks."""
        now = now or datetime.now()
        if self._db is None:
            return self.due_items(now)
        zone = (now.tzinfo, now.astimezone().utcoffset() if now.tzinfo is None else now.utcoffset(), time.tzname)
        if not maintenance and zone == getattr(self, "_poll_zone", None):
            row = self._db.one(
                "SELECT origin, EXISTS(SELECT 1 FROM reminders WHERE status IN ('pending','snoozed') "
                "AND due_at <= ? AND (kind != 'app' OR status = 'snoozed') "
                "AND last_error IS NOT 'invalid_calendar_time') AS ready FROM reminder_clock",
                (now.timestamp(),),
            )
            if row and not row["ready"] and abs(_clock_origin() - row["origin"]) < 1:
                return []
        result = self.due_items(now)
        self._poll_zone = zone
        return result

    def due_items(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """Transitions every time-based reminder whose time has come to `due`
        (or advances a recurring reminder and spawns a `due` occurrence) and
        returns the newly-due reminder rows. Does NOT delete reminders."""
        now = now or datetime.now()
        if self._db is None:
            return [{"what": w} for w in self.due(now=now)]
        now_ts = _dt_to_ts(now)
        fired_rows: list[dict[str, Any]] = []
        with self._db.transaction() as conn:
            _refresh_calendar(conn, now)
            rows = conn.execute(
                "SELECT * FROM reminders "
                "WHERE (kind IN ('once', 'recurring') OR (kind = 'app' AND status = 'snoozed')) "
                "AND status IN ('pending', 'snoozed') AND due_at IS NOT NULL AND due_at <= ? "
                "AND last_error IS NOT 'invalid_calendar_time' "
                "ORDER BY due_at ASC, created_at ASC",
                (now_ts,),
            ).fetchall()
            for r in rows:
                entry = dict(r)
                if entry["kind"] == "recurring":
                    last_slot = _advance_recurring(conn, entry, now)
                    occ = self._spawn_recurring_occurrence(conn, entry, last_slot, now_ts, status=STATUS_DUE)
                    if occ is not None:
                        fired_rows.append(occ)
                else:
                    cur = conn.execute(
                        "UPDATE reminders SET status = 'due', due_marked_at = ?, updated_at = ? "
                        "WHERE id = ? AND status IN ('pending', 'snoozed')",
                        (now_ts, now_ts, entry["id"]),
                    )
                    if cur.rowcount == 1:
                        updated = conn.execute("SELECT * FROM reminders WHERE id = ?", (entry["id"],)).fetchone()
                        if updated is not None:
                            fired_rows.append(dict(updated))
        return fired_rows

    def due(self, now: datetime | None = None) -> list[str]:
        """Transitions newly-due reminders to `due` and returns their text."""
        if self._db is not None:
            return [r["what"] for r in self.due_items(now=now)]
        now = now or datetime.now()
        with self._lock:
            reminders = self._load()
            fired, remaining = [], []
            for entry in reminders:
                if "due" not in entry:
                    remaining.append(entry)
                    continue
                try:
                    due_at = datetime.fromisoformat(entry["due"])
                except (KeyError, TypeError, ValueError):
                    continue
                if due_at.timestamp() > now.timestamp():
                    remaining.append(entry)
                    continue
                fired.append(entry)
                repeat_seconds = entry.get("repeat_seconds")
                if isinstance(repeat_seconds, (int, float)) and repeat_seconds > 0:
                    count = int((now.timestamp() - due_at.timestamp()) // repeat_seconds) + 1
                    next_due = datetime.fromtimestamp(due_at.timestamp() + count * repeat_seconds, now.tzinfo)
                    remaining.append({**entry, "due": next_due.isoformat()})
            if fired:
                self._save(remaining)
            for entry in fired:
                self._log_fired(entry["what"], now)
            return [entry["what"] for entry in fired]

    def check_app_trigger_items(self, app: str, now: datetime | None = None) -> list[dict[str, Any]]:
        app_l = app.strip().lower()
        if not app_l:
            return []
        if self._db is None:
            return [{"what": w} for w in self.check_app_trigger(app)]
        now = now or datetime.now()
        now_ts = _dt_to_ts(now)
        matched: list[dict[str, Any]] = []
        with self._db.transaction() as conn:
            _sync_clock(conn)
            rows = conn.execute(
                "SELECT * FROM reminders WHERE kind = 'app' AND status = 'pending' ORDER BY created_at ASC"
            ).fetchall()
            for r in rows:
                target = (r["app_trigger"] or "").strip().lower()
                if target and target in app_l:
                    cur = conn.execute(
                        "UPDATE reminders SET status = 'due', due_marked_at = ?, updated_at = ?, "
                        "triggered_at = ?, due_at = ?, original_due_at = ?, local_due = ?, tz_offset_s = ? "
                        "WHERE id = ? AND status = 'pending'",
                        (now_ts, now_ts, now_ts, now_ts, now_ts, now.isoformat(), _tz_offset_seconds(now), r["id"]),
                    )
                    if cur.rowcount == 1:
                        updated = conn.execute("SELECT * FROM reminders WHERE id = ?", (r["id"],)).fetchone()
                        if updated is not None:
                            matched.append(dict(updated))
        return matched

    def check_app_trigger(self, app: str) -> list[str]:
        """Transitions matching app-triggered reminders to `due` and returns their text."""
        if self._db is not None:
            return [r["what"] for r in self.check_app_trigger_items(app)]
        app_l = app.strip().lower()
        if not app_l:
            return []
        with self._lock:
            reminders = self._load()
            fired, remaining = [], []
            for entry in reminders:
                target = entry.get("app")
                if target and target in app_l:
                    fired.append(entry)
                else:
                    remaining.append(entry)
            if len(remaining) != len(reminders):
                self._save(remaining)
            for entry in fired:
                self._log_fired(entry["what"], datetime.now())
            return [entry["what"] for entry in fired]

    def claim_delivery(self, ids, *, kind="normal", now=None) -> DeliveryClaim | None:
        """Reserve a whole spoken line or none of it, across SQLite connections."""
        if self._db is None or kind not in ("normal", "missed"):
            return None
        stamp = (now or datetime.now()).timestamp()
        expected = STATUS_DUE if kind == "normal" else STATUS_MISSED
        members = []
        with self._db.transaction() as conn:
            _sync_clock(conn)
            for rid in dict.fromkeys(ids):
                row = conn.execute(
                    "SELECT snooze_count FROM reminders WHERE id = ? AND status = ?",
                    (rid, expected),
                ).fetchone()
                if row is None:
                    return None
                generation = row["snooze_count"]
                if conn.execute(
                    "SELECT 1 FROM reminder_delivery_attempts WHERE reminder_id = ? AND generation = ? "
                    "AND status IN ('claimed','playing','succeeded','uncertain') LIMIT 1",
                    (rid, generation),
                ).fetchone():
                    return None
                members.append((rid, uuid.uuid4().hex, generation))
            if not members:
                return None
            conn.executemany(
                "INSERT INTO reminder_delivery_attempts "
                "(id, reminder_id, generation, delivery_type, status, owner_id, claimed_at, lease_expires_at) "
                "VALUES (?, ?, ?, ?, 'claimed', ?, ?, ?)",
                [(aid, rid, gen, kind, self._delivery_owner, stamp, stamp + 300) for rid, aid, gen in members],
            )
        return DeliveryClaim(self._delivery_owner, kind, tuple(members))

    def _owned_attempt(self, conn, claim, member):
        rid, aid, generation = member
        if claim.owner != self._delivery_owner:
            return None
        return conn.execute(
            "SELECT r.*, a.status AS attempt_status, a.lease_expires_at + a.lease_shift AS lease_expires_at FROM reminders r "
            "JOIN reminder_delivery_attempts a ON a.reminder_id = r.id AND a.generation = r.snooze_count "
            "WHERE r.id = ? AND a.id = ? AND a.owner_id = ? AND a.generation = ? AND a.delivery_type = ? "
            "AND r.status = ? AND a.status IN ('claimed', 'playing')",
            (rid, aid, claim.owner, generation, claim.kind, STATUS_DUE if claim.kind == "normal" else STATUS_MISSED),
        ).fetchone()

    def start_playback(self, claim: DeliveryClaim, *, now=None) -> bool:
        """Commit the playback boundary before audio or silent display can begin."""
        stamp = (now or datetime.now()).timestamp()
        with self._db.transaction() as conn:
            _sync_clock(conn)
            for member in claim.members:
                row = self._owned_attempt(conn, claim, member)
                if row is None or row["attempt_status"] != "claimed" or row["lease_expires_at"] <= stamp:
                    return False
            conn.executemany(
                "UPDATE reminder_delivery_attempts SET status = 'playing', started_at = ? WHERE id = ?",
                [(stamp, aid) for _, aid, _ in claim.members],
            )
        return True

    def finish_delivery(self, claim: DeliveryClaim, outcome: str, *, error=None, now=None) -> int:
        """Record the attempt and lifecycle together. Stale callbacks are no-ops."""
        if outcome not in ("succeeded", "failed", "uncertain"):
            raise ValueError("Invalid delivery outcome")
        stamp = (now or datetime.now()).timestamp()
        changed = 0
        with self._db.transaction() as conn:
            _sync_clock(conn)
            for member in claim.members:
                rid, aid, _ = member
                row = self._owned_attempt(conn, claim, member)
                if row is None:
                    continue
                conn.execute(
                    "UPDATE reminder_delivery_attempts SET status = ?, finished_at = ?, error_code = ? WHERE id = ?",
                    (outcome, stamp, None if outcome == "succeeded" else outcome, aid),
                )
                if claim.kind == "normal" and outcome == "succeeded":
                    self._apply_transition(conn, dict(row), STATUS_DELIVERED, now_ts=stamp)
                elif outcome != "succeeded":
                    conn.execute(
                        "UPDATE reminders SET attempts = attempts + 1, last_attempt_at = ?, last_error = ?, "
                        "retry_anchor = ?, updated_at = ? WHERE id = ?", (stamp, error or outcome, stamp, stamp, rid),
                    )
                changed += 1
        return changed

    @staticmethod
    def _invalidate_delivery(conn, rid, stamp):
        conn.execute(
            "UPDATE reminder_delivery_attempts SET status = 'cancelled', finished_at = ? "
            "WHERE reminder_id = ? AND status IN ('claimed','playing')", (stamp, rid),
        )

    @staticmethod
    def _expire_attempts(conn, stamp):
        # Only an expired pre-output reservation is safe to retry. Once the
        # playback boundary was crossed, even a missing callback proves nothing.
        return conn.execute(
            "UPDATE reminder_delivery_attempts SET "
            "status = CASE status WHEN 'claimed' THEN 'failed' ELSE 'uncertain' END, "
            "error_code = CASE status WHEN 'claimed' THEN 'claim_expired' ELSE 'playback_unconfirmed' END, "
            "finished_at = ? WHERE status IN ('claimed','playing') AND lease_expires_at + lease_shift <= ?",
            (stamp, stamp),
        ).rowcount

    @staticmethod
    def _pending_missed(conn, stamp):
        # A missed row survives both a lost agenda proposal and successful
        # summary playback. Only the latter has a durable delivery receipt.
        rows = conn.execute(_UNCLAIMED, (STATUS_MISSED,))
        return [dict(row) for row in rows if row["last_attempt_at"] is None
                or row["last_attempt_at"] < (row["missed_at"] or 0)
                or stamp - (row["retry_anchor"] or row["last_attempt_at"]) >= DEFAULT_RETRY_BACKOFF_S]

    @staticmethod
    def _review_rows(conn):
        rows = conn.execute(
            "SELECT r.*, a.status AS delivery_outcome FROM reminders r "
            "LEFT JOIN reminder_delivery_attempts a ON a.reminder_id = r.id AND a.generation = r.snooze_count "
            "AND a.status IN ('uncertain','succeeded') "
            "WHERE r.status = 'delivered' OR (r.status = 'missed' AND a.status = 'succeeded') "
            "OR (r.status IN ('due','missed') AND a.status = 'uncertain') "
            "ORDER BY coalesce(a.finished_at, r.delivered_at, r.updated_at), r.id"
        )
        return [dict(row) for row in rows]

    def recovery_tick(self, now=None) -> RecoveryReport:
        """Revisit leases still live at startup and missed proposals lost before playback."""
        if self._db is None:
            return RecoveryReport()
        stamp = (now or datetime.now()).timestamp()
        with self._db.transaction() as conn:
            _sync_clock(conn)
            expired = self._expire_attempts(conn, stamp)
            return RecoveryReport(
                missed=self._pending_missed(conn, stamp),
                uncertain=[r for r in self._review_rows(conn) if r["delivery_outcome"] == "uncertain"] if expired else [],
            )

    def sweep_due(
        self,
        now: datetime | None = None,
        *,
        missed_grace_s: float = DEFAULT_MISSED_GRACE_S,
        retry_backoff_s: float = DEFAULT_RETRY_BACKOFF_S,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Inspects reminders currently in `due`:
        - Transitions `due` reminders past `missed_grace_s` to `missed`
        - Returns `(eligible_for_retry, newly_missed)` respecting exponential
          backoff based on `last_attempt_at` / `attempts` (or `due_marked_at`
          when an Agenda proposal expired without a delivery attempt).
        """
        if self._db is None:
            return [], []
        now = now or datetime.now()
        now_ts = _dt_to_ts(now)
        to_retry: list[dict[str, Any]] = []
        newly_missed: list[dict[str, Any]] = []
        with self._db.transaction() as conn:
            _sync_clock(conn)
            rows = conn.execute(_UNCLAIMED, (STATUS_DUE,)).fetchall()
            for r in rows:
                entry = dict(r)
                due_at = entry.get("due_at")
                if due_at is not None and (now_ts - float(due_at) - entry["grace_shift"]) > missed_grace_s:
                    updated = self._apply_transition(
                        conn,
                        entry,
                        STATUS_MISSED,
                        now_ts=now_ts,
                    )
                    newly_missed.append(updated)
                    continue
                attempts = int(entry.get("attempts") or 0)
                last_attempt = entry.get("last_attempt_at")
                marked_at = float(entry.get("due_marked_at") or entry.get("created_at") or 0.0)
                delay = min(retry_backoff_s * 2 ** min(30, max(0, attempts - 1)), MAX_RETRY_BACKOFF_S)
                basis = entry["retry_anchor"] or max(float(last_attempt or 0), marked_at)
                if now_ts - basis >= delay:
                    cur = conn.execute(
                        "UPDATE reminders SET due_marked_at = ?, retry_anchor = ?, updated_at = ? "
                        "WHERE id = ? AND status = 'due'",
                        (now_ts, now_ts, now_ts, entry["id"]),
                    )
                    if cur.rowcount == 1:
                        updated = conn.execute("SELECT * FROM reminders WHERE id = ?", (entry["id"],)).fetchone()
                        if updated is not None:
                            to_retry.append(dict(updated))
        return to_retry, newly_missed

    def due_for_retry(
        self,
        now: datetime | None = None,
        *,
        missed_grace_s: float = DEFAULT_MISSED_GRACE_S,
        retry_backoff_s: float = DEFAULT_RETRY_BACKOFF_S,
    ) -> list[dict[str, Any]]:
        """Returns `due` reminders eligible for delivery retry."""
        to_retry, _ = self.sweep_due(
            now=now,
            missed_grace_s=missed_grace_s,
            retry_backoff_s=retry_backoff_s,
        )
        return to_retry

    def _apply_transition(
        self,
        conn: sqlite3.Connection,
        row: dict[str, Any],
        target_status: str,
        *,
        now_ts: float,
        due_at: datetime | None = None,
        error: str | None = None,
    ) -> dict[str, Any]:
        reminder_id = str(row["id"])
        current = row["status"]
        allowed = VALID_TRANSITIONS.get(current, frozenset())
        if target_status not in allowed:
            raise InvalidTransitionError(
                f"Cannot transition reminder {reminder_id} from {current!r} to {target_status!r}"
            )
        if row["kind"] == "recurring" and target_status not in (STATUS_PENDING, STATUS_CANCELLED):
            raise InvalidTransitionError(
                f"Recurring schedule {reminder_id} cannot transition to {target_status!r}"
            )
        sets = ["status = ?", "updated_at = ?"]
        params: list[Any] = [target_status, now_ts]
        if target_status == STATUS_DUE:
            sets.append("due_marked_at = ?")
            params.append(now_ts)
        elif target_status == STATUS_DELIVERED:
            sets.extend(["delivered_at = ?", "attempts = attempts + 1", "last_attempt_at = ?", "last_error = NULL"])
            params.extend([now_ts, now_ts])
        elif target_status == STATUS_ACKNOWLEDGED:
            sets.append("acknowledged_at = ?")
            params.append(now_ts)
        elif target_status == STATUS_SNOOZED:
            if due_at is None:
                raise ValueError("Snooze transition requires due_at.")
            due_ts = _dt_to_ts(due_at)
            if due_ts <= now_ts:
                raise ValueError("Snooze deadline must be in the future.")
            new_key = _dedupe_key("once", row["what"], due_ts=due_ts)
            collision = conn.execute(
                "SELECT 1 FROM reminders WHERE dedupe_key = ? "
                "AND status IN ('pending', 'due', 'snoozed', 'missed') AND id != ?",
                (new_key, reminder_id),
            ).fetchone()
            if collision:
                new_key = f"snooze:{reminder_id}:{due_ts}"
            sets.extend([
                "snoozed_at = ?",
                "snooze_count = snooze_count + 1",  # Delivery generation, initially zero.
                "attempts = 0",
                "grace_shift = 0",
                "retry_anchor = NULL",
                "calendar_wall = NULL",
                "elapsed = 1",
                "last_attempt_at = NULL",
                "last_error = NULL",
                "due_marked_at = NULL",
                "missed_at = NULL",
                "due_at = ?",
                "local_due = ?",
                "tz_offset_s = ?",
                "dedupe_key = ?",
            ])
            params.extend([now_ts, due_ts, due_at.isoformat(), _tz_offset_seconds(due_at), new_key])
        elif target_status == STATUS_CANCELLED:
            sets.append("cancelled_at = ?")
            params.append(now_ts)
        elif target_status == STATUS_MISSED:
            sets.append("missed_at = ?")
            params.append(now_ts)
            if error is not None:
                sets.append("last_error = ?")
                params.append(str(error))
        params.extend([reminder_id, current])
        cur = conn.execute(
            f"UPDATE reminders SET {', '.join(sets)} WHERE id = ? AND status = ?",
            params,
        )
        if cur.rowcount != 1:
            raise InvalidTransitionError(
                f"Concurrent state change on reminder {reminder_id} from {current!r}"
            )
        if target_status in (STATUS_CANCELLED, STATUS_SNOOZED, STATUS_ACKNOWLEDGED):
            self._invalidate_delivery(conn, reminder_id, now_ts)
        updated = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
        return dict(updated)

    def transition(
        self,
        reminder_id: str,
        target_status: str,
        *,
        now: datetime | None = None,
        due_at: datetime | None = None,
        error: str | None = None,
    ) -> dict[str, Any]:
        """Validated lifecycle state transition. Raises InvalidTransitionError on
        disallowed or duplicate transitions, and KeyError if reminder_id is missing."""
        if self._db is None:
            raise RuntimeError("Lifecycle transitions require a SQLite database.")
        if target_status not in ALL_STATUSES:
            raise InvalidTransitionError(f"Unknown reminder status: {target_status!r}")
        now = now or datetime.now()
        now_ts = _dt_to_ts(now)
        with self._db.transaction() as conn:
            _sync_clock(conn)
            row = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
            if row is None:
                raise KeyError(f"Reminder not found: {reminder_id}")
            return self._apply_transition(
                conn,
                dict(row),
                target_status,
                now_ts=now_ts,
                due_at=due_at,
                error=error,
            )

    def mark_delivered(self, reminder_id: str, now: datetime | None = None) -> dict[str, Any]:
        return self.transition(reminder_id, STATUS_DELIVERED, now=now)

    def record_delivery_failure(
        self,
        reminder_id: str,
        error: str,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        if self._db is None:
            raise RuntimeError("Delivery tracking requires a SQLite database.")
        now = now or datetime.now()
        now_ts = _dt_to_ts(now)
        with self._db.transaction() as conn:
            _sync_clock(conn)
            row = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
            if row is None:
                raise KeyError(f"Reminder not found: {reminder_id}")
            if row["status"] != STATUS_DUE:
                raise InvalidTransitionError(
                    f"Cannot record delivery failure for reminder {reminder_id} in status {row['status']!r}"
                )
            conn.execute(
                "UPDATE reminders SET attempts = attempts + 1, last_attempt_at = ?, last_error = ?, "
                "retry_anchor = ?, updated_at = ? "
                "WHERE id = ? AND status = 'due'",
                (now_ts, str(error), now_ts, now_ts, reminder_id),
            )
            updated = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
            return dict(updated)

    def acknowledge(self, reminder_id: str, now: datetime | None = None) -> dict[str, Any]:
        return self.transition(reminder_id, STATUS_ACKNOWLEDGED, now=now)

    def snooze(self, reminder_id: str, minutes: float, now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now()
        new_due = _after_duration(now, timedelta(minutes=minutes))
        return self.transition(reminder_id, STATUS_SNOOZED, now=now, due_at=new_due)

    def cancel_by_id(self, reminder_id: str, now: datetime | None = None) -> dict[str, Any]:
        return self.transition(reminder_id, STATUS_CANCELLED, now=now)

    def pending(self, now: datetime | None = None) -> list[dict]:
        """Read-only: time-based reminders not yet due, soonest first (for
        the morning briefing and list commands). Never pops/mutates anything."""
        now = now or datetime.now()
        if self._db is not None:
            now_ts = _dt_to_ts(now)
            rows = self._db.query(
                "SELECT what, due_at, calendar_wall FROM reminders "
                "WHERE status IN ('pending', 'snoozed') AND due_at IS NOT NULL "
                "AND (calendar_wall IS NOT NULL OR due_at > ?) "
                "ORDER BY due_at ASC, created_at ASC",
                (now_ts,),
            )
            out = []
            for r in rows:
                wall = _safe_parse(r["calendar_wall"])
                due_dt = _resolve_wall(wall, now) if wall else datetime.fromtimestamp(r["due_at"], now.tzinfo)
                if due_dt is not None and due_dt.timestamp() > now_ts:
                    out.append({"what": r["what"], "due": datetime.fromtimestamp(due_dt.timestamp(), now.tzinfo)})
            out.sort(key=lambda item: item["due"].timestamp())
            return out
        out = []
        for entry in self._load():
            due = entry.get("due")
            if not due:
                continue
            try:
                due_at = datetime.fromisoformat(due)
            except (TypeError, ValueError):
                continue
            if due_at.timestamp() > now.timestamp():
                out.append({"what": entry.get("what", ""), "due": due_at})
        out.sort(key=lambda e: e["due"].timestamp())
        return out

    def list_active(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """Returns full records for all active reminders (pending, due, snoozed, delivered, missed)."""
        if self._db is None:
            return self.pending(now=now)
        return self._db.query(
            "SELECT * FROM reminders WHERE status IN ('pending', 'due', 'snoozed', 'delivered', 'missed') "
            "ORDER BY coalesce(due_at, created_at) ASC, created_at ASC"
        )

    def snooze_last(self, minutes: float, now: datetime | None = None) -> str | None:
        """Atomically snoozes the most recently delivered (or due/missed) reminder
        `minutes` from now."""
        now = now or datetime.now()
        if self._db is not None:
            now_ts = _dt_to_ts(now)
            new_due = _after_duration(now, timedelta(minutes=minutes))
            with self._db.transaction() as conn:
                _sync_clock(conn)
                row = conn.execute(
                    "SELECT * FROM reminders "
                    "WHERE status IN ('delivered', 'due', 'missed') "
                    "ORDER BY coalesce(CASE WHEN status = 'delivered' THEN delivered_at "
                    "WHEN status = 'due' THEN due_marked_at ELSE missed_at END, updated_at) DESC LIMIT 1"
                ).fetchone()
                if row is None:
                    return None
                updated = self._apply_transition(
                    conn,
                    dict(row),
                    STATUS_SNOOZED,
                    now_ts=now_ts,
                    due_at=new_due,
                )
                return str(updated["what"])
        with self._lock:
            fired_log = self._load_fired()
            if not fired_log:
                return None
            what = fired_log[-1]["what"]
            reminders = self._load()
            reminders.append(
                {"id": uuid.uuid4().hex, "what": what, "due": (_after_duration(now, timedelta(minutes=minutes))).isoformat()}
            )
            self._save(reminders)
        return what

    def cancel_items(self, what_substring: str, now: datetime | None = None) -> list[dict[str, Any]]:
        """Cancels every active reminder (pending, due, snoozed, delivered, missed)
        whose `what` contains `what_substring` (case-insensitive) and returns the
        cancelled records."""
        needle = what_substring.strip().lower()
        if not needle:
            return []
        if self._db is not None:
            now = now or datetime.now()
            now_ts = _dt_to_ts(now)
            with self._db.transaction() as conn:
                rows = conn.execute(
                    "SELECT * FROM reminders "
                    "WHERE status IN ('pending', 'due', 'snoozed', 'delivered', 'missed') "
                    "ORDER BY created_at ASC"
                ).fetchall()
                cancelled: list[dict[str, Any]] = []
                for r in rows:
                    if needle in r["what"].lower():
                        cur = conn.execute(
                            "UPDATE reminders SET status = 'cancelled', cancelled_at = ?, updated_at = ? "
                            "WHERE id = ? AND status = ?",
                            (now_ts, now_ts, r["id"], r["status"]),
                        )
                        if cur.rowcount == 1:
                            self._invalidate_delivery(conn, r["id"], now_ts)
                            updated = conn.execute("SELECT * FROM reminders WHERE id = ?", (r["id"],)).fetchone()
                            cancelled.append(dict(updated) if updated is not None else dict(r))
                return cancelled
        return [{"what": w} for w in self.cancel(what_substring, now=now)]

    def cancel(self, what_substring: str, now: datetime | None = None) -> list[str]:
        """Cancels every active reminder (pending, due, snoozed, delivered, missed)
        whose `what` contains `what_substring` (case-insensitive)."""
        if self._db is not None:
            return [str(r["what"]) for r in self.cancel_items(what_substring, now=now)]
        needle = what_substring.strip().lower()
        if not needle:
            return []
        with self._lock:
            reminders = self._load()
            removed, remaining = [], []
            for entry in reminders:
                if needle in entry.get("what", "").lower():
                    removed.append(entry["what"])
                else:
                    remaining.append(entry)
            if removed:
                self._save(remaining)
            return removed

    def _load_fired(self) -> list[dict]:
        data = load_json(self._fired_path, [])
        return data if isinstance(data, list) else []

    def _log_fired(self, what: str, when: datetime) -> None:
        log = self._load_fired()
        cutoff = when - timedelta(days=_FIRED_LOG_RETENTION_DAYS)
        log = [e for e in log if _safe_parse(e.get("fired_at")) and _safe_parse(e["fired_at"]) >= cutoff]
        log.append({"what": what, "fired_at": when.isoformat()})
        save_json_atomic(self._fired_path, log)

    def fired_today(self, today: datetime | None = None) -> list[str]:
        """Read-only: what fired today, in firing order (for the end-of-day recap)."""
        today = today or datetime.now()
        day = today.date()
        if self._db is not None:
            start = datetime.combine(day, dt_time.min, today.tzinfo).timestamp()
            end = datetime.combine(day + timedelta(days=1), dt_time.min, today.tzinfo).timestamp()
            rows = self._db.query(
                "SELECT what FROM reminders "
                "WHERE delivered_at IS NOT NULL AND delivered_at >= ? AND delivered_at < ? "
                "ORDER BY delivered_at ASC",
                (start, end),
            )
            return [str(r["what"]) for r in rows]
        out = []
        for entry in self._load_fired():
            fired_at = _safe_parse(entry.get("fired_at"))
            if fired_at and fired_at.date() == day:
                out.append(entry.get("what", ""))
        return out

    def migrate_json(self, json_path: Path | str | None = None, *, now: datetime | None = None) -> MigrationResult:
        """Idempotently imports a legacy reminders.json file into SQLite,
        keeping a verified backup and recording malformed records instead of
        silently discarding them."""
        if self._db is None:
            raise RuntimeError("JSON migration requires a SQLite database.")
        src_path = Path(json_path) if json_path is not None else self._path
        source = str(src_path)
        now = now or datetime.now()
        now_ts = _dt_to_ts(now)
        raw_bytes = src_path.read_bytes()
        digest = hashlib.sha256(raw_bytes).hexdigest()

        existing_mig = self._db.one(
            "SELECT * FROM reminder_migrations WHERE source = ? AND digest = ?",
            (source, digest),
        )
        if existing_mig is not None and existing_mig["status"] in ("verified", "unverified"):
            return MigrationResult(
                source=source,
                digest=digest,
                status=existing_mig["status"],
                total=int(existing_mig["total"]),
                imported=int(existing_mig["imported"]),
                already_present=int(existing_mig["already_present"]),
                rejected=int(existing_mig["rejected"]),
                backup_path=existing_mig.get("backup_path"),
                already_migrated=True,
                detail=existing_mig.get("detail"),
            )

        backup_path = src_path.with_name(f"{src_path.name}.{digest[:12]}.bak")
        if not backup_path.exists():
            shutil.copy2(src_path, backup_path)

        try:
            raw_text = raw_bytes.decode("utf-8")
            data = json.loads(raw_text)
            if not isinstance(data, list):
                raise ValueError("Root JSON value is not a list")
        except Exception as exc:
            detail = f"Failed to parse {src_path.name}: {type(exc).__name__}: {exc}"
            with self._db.transaction() as conn:
                conn.execute(
                    "INSERT INTO reminder_migrations "
                    "(source, digest, status, total, imported, already_present, rejected, backup_path, detail, created_at, updated_at) "
                    "VALUES (?, ?, 'unreadable', 0, 0, 0, 0, ?, ?, ?, ?) "
                    "ON CONFLICT(source, digest) DO UPDATE SET status='unreadable', detail=excluded.detail, updated_at=excluded.updated_at",
                    (source, digest, str(backup_path), detail, now_ts, now_ts),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO reminder_import_issues (digest, position, record, reason, created_at) "
                    "VALUES (?, -1, ?, ?, ?)",
                    (digest, raw_bytes.decode("utf-8", errors="replace")[:2000], detail, now_ts),
                )
            return MigrationResult(
                source=source,
                digest=digest,
                status="unreadable",
                backup_path=str(backup_path),
                detail=detail,
            )

        total = len(data)
        imported_ids: list[str] = []
        already_present = 0
        rejected = 0

        with self._db.transaction() as conn:
            for pos, entry in enumerate(data):
                reason = None
                if not isinstance(entry, dict):
                    reason = "record_not_dict"
                else:
                    what = str(entry.get("what") or "").strip()
                    if not what:
                        reason = "missing_what"
                if reason is not None:
                    rejected += 1
                    conn.execute(
                        "INSERT OR IGNORE INTO reminder_import_issues (digest, position, record, reason, created_at) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (digest, pos, json.dumps(entry, default=str)[:2000], reason, now_ts),
                    )
                    continue

                app_val = entry.get("app")
                due_val = entry.get("due")
                repeat_val = entry.get("repeat_seconds")
                kind = "once"
                due_dt: datetime | None = None
                repeat_s: float | None = None
                app_trigger: str | None = None

                if app_val is not None and str(app_val).strip():
                    kind = "app"
                    app_trigger = str(app_val).strip().lower()
                elif due_val is not None:
                    due_dt = _safe_parse(due_val)
                    if due_dt is None:
                        reason = "invalid_due"
                    elif repeat_val is not None:
                        if not isinstance(repeat_val, (int, float)) or float(repeat_val) <= 0:
                            reason = "invalid_repeat_seconds"
                        else:
                            kind = "recurring"
                            repeat_s = float(repeat_val)
                else:
                    reason = "missing_due_and_app"

                if reason is not None:
                    rejected += 1
                    conn.execute(
                        "INSERT OR IGNORE INTO reminder_import_issues (digest, position, record, reason, created_at) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (digest, pos, json.dumps(entry, default=str)[:2000], reason, now_ts),
                    )
                    continue

                entry_id = str(entry.get("id") or "").strip() or uuid.uuid4().hex
                due_ts = _dt_to_ts(due_dt) if due_dt is not None else None
                key = _dedupe_key(kind, what, due_ts=due_ts, repeat_seconds=repeat_s, app_trigger=app_trigger)
                dup = conn.execute(
                    "SELECT id FROM reminders WHERE id = ? OR (dedupe_key = ? AND status IN ('pending', 'due', 'snoozed', 'missed')) LIMIT 1",
                    (entry_id, key),
                ).fetchone()
                if dup is not None:
                    already_present += 1
                    continue

                conn.execute(
                    "INSERT INTO reminders ("
                    "id, what, kind, status, due_at, original_due_at, local_due, tz_offset_s, "
                    "repeat_seconds, app_trigger, dedupe_key, source, created_at, updated_at"
                    ") VALUES (?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, 'json_migration', ?, ?)",
                    (
                        entry_id,
                        what,
                        kind,
                        due_ts,
                        due_ts,
                        due_dt.isoformat() if due_dt is not None else None,
                        _tz_offset_seconds(due_dt) if due_dt is not None else None,
                        repeat_s,
                        app_trigger,
                        key,
                        now_ts,
                        now_ts,
                    ),
                )
                imported_ids.append(entry_id)

            verified_count = 0
            if imported_ids:
                placeholders = ",".join("?" for _ in imported_ids)
                verified_count = conn.execute(
                    f"SELECT COUNT(*) AS c FROM reminders WHERE id IN ({placeholders})",
                    imported_ids,
                ).fetchone()["c"]

            counts_ok = (len(imported_ids) + already_present + rejected) == total
            verified_ok = counts_ok and verified_count == len(imported_ids) and rejected == 0
            status = "verified" if verified_ok else "unverified"
            detail = None if verified_ok else f"rejected={rejected}, verified={verified_count}/{len(imported_ids)}"
            conn.execute(
                "INSERT INTO reminder_migrations "
                "(source, digest, status, total, imported, already_present, rejected, backup_path, detail, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(source, digest) DO UPDATE SET status=excluded.status, total=excluded.total, "
                "imported=excluded.imported, already_present=excluded.already_present, rejected=excluded.rejected, "
                "backup_path=excluded.backup_path, detail=excluded.detail, updated_at=excluded.updated_at",
                (
                    source,
                    digest,
                    status,
                    total,
                    len(imported_ids),
                    already_present,
                    rejected,
                    str(backup_path),
                    detail,
                    now_ts,
                    now_ts,
                ),
            )

        if verified_ok:
            mark_migrated(src_path)

        return MigrationResult(
            source=source,
            digest=digest,
            status=status,
            total=total,
            imported=len(imported_ids),
            already_present=already_present,
            rejected=rejected,
            backup_path=str(backup_path),
            detail=detail,
        )

    def import_issues(self, digest: str | None = None) -> list[dict[str, Any]]:
        if self._db is None:
            return []
        if digest is not None:
            return self._db.query(
                "SELECT * FROM reminder_import_issues WHERE digest = ? ORDER BY position ASC",
                (digest,),
            )
        return self._db.query("SELECT * FROM reminder_import_issues ORDER BY created_at ASC, position ASC")

    def migration_status(self) -> list[dict[str, Any]]:
        if self._db is None:
            return []
        return self._db.query("SELECT * FROM reminder_migrations ORDER BY updated_at DESC")

    def recover_on_startup(
        self,
        now: datetime | None = None,
        *,
        missed_grace_s: float = DEFAULT_MISSED_GRACE_S,
    ) -> RecoveryReport:
        """Recovers reminder state after a restart:
        - `due` reminders interrupted mid-delivery stay `due` (within grace) or become `missed`
        - overdue `pending`/`snoozed` reminders become `due` (within grace) or `missed`
        - `recurring` overdue schedules advance to the next future slot and spawn a `due`/`missed` occurrence
        - `delivered` reminders are preserved awaiting acknowledgement without re-delivery
        """
        if self._db is None:
            return RecoveryReport()
        now = now or datetime.now()
        now_ts = _dt_to_ts(now)
        to_deliver: list[dict[str, Any]] = []
        with self._db.transaction() as conn:
            _refresh_calendar(conn, now)
            self._expire_attempts(conn, now_ts)
            # 1. Interrupted `due` reminders
            due_rows = conn.execute(_UNCLAIMED, (STATUS_DUE,)).fetchall()
            for r in due_rows:
                entry = dict(r)
                due_at = entry.get("due_at")
                if due_at is not None and (now_ts - float(due_at) - entry["grace_shift"]) > missed_grace_s:
                    conn.execute(
                        "UPDATE reminders SET status = 'missed', missed_at = ?, updated_at = ? "
                        "WHERE id = ? AND status = 'due'",
                        (now_ts, now_ts, entry["id"]),
                    )
                else:
                    conn.execute(
                        "UPDATE reminders SET due_marked_at = ?, retry_anchor = NULL, updated_at = ? "
                        "WHERE id = ? AND status = 'due'",
                        (now_ts, now_ts, entry["id"]),
                    )
                    updated = conn.execute("SELECT * FROM reminders WHERE id = ?", (entry["id"],)).fetchone()
                    to_deliver.append(dict(updated) if updated is not None else entry)

            # 2. Overdue `pending` / `snoozed` reminders
            overdue_rows = conn.execute(
                "SELECT * FROM reminders "
                "WHERE (kind IN ('once', 'recurring') OR (kind = 'app' AND status = 'snoozed')) "
                "AND status IN ('pending', 'snoozed') AND due_at IS NOT NULL AND due_at <= ? "
                "AND last_error IS NOT 'invalid_calendar_time' "
                "ORDER BY due_at ASC, created_at ASC",
                (now_ts,),
            ).fetchall()
            for r in overdue_rows:
                entry = dict(r)
                if entry["kind"] == "recurring":
                    last_slot = _advance_recurring(conn, entry, now)
                    is_missed = (now_ts - last_slot) > missed_grace_s
                    occ = self._spawn_recurring_occurrence(
                        conn,
                        entry,
                        last_slot,
                        now_ts,
                        status=STATUS_MISSED if is_missed else STATUS_DUE,
                    )
                    if occ is None:
                        continue
                    if not is_missed:
                        to_deliver.append(occ)
                else:
                    is_missed = (now_ts - float(entry["due_at"])) > missed_grace_s
                    if is_missed:
                        conn.execute(
                            "UPDATE reminders SET status = 'missed', missed_at = ?, updated_at = ? "
                            "WHERE id = ? AND status IN ('pending', 'snoozed')",
                            (now_ts, now_ts, entry["id"]),
                        )
                    else:
                        cur = conn.execute(
                            "UPDATE reminders SET status = 'due', due_marked_at = ?, updated_at = ? "
                            "WHERE id = ? AND status IN ('pending', 'snoozed')",
                            (now_ts, now_ts, entry["id"]),
                        )
                        if cur.rowcount == 1:
                            updated = conn.execute("SELECT * FROM reminders WHERE id = ?", (entry["id"],)).fetchone()
                            if updated is not None:
                                to_deliver.append(dict(updated))

            missed = self._pending_missed(conn, now_ts)
            review = self._review_rows(conn)

        return RecoveryReport(
            to_deliver=to_deliver, missed=missed,
            awaiting_ack=[r for r in review if r["delivery_outcome"] != "uncertain"],
            uncertain=[r for r in review if r["delivery_outcome"] == "uncertain"],
        )


def _safe_parse(value) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
