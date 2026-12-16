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

import re
import threading
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from nikki.ai import threads
from nikki.core.config import DATA_DIR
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

_EVERY_RE = re.compile(r"\bevery\s+(\d+|[a-z-]+)?\s*(day|hour|minute|min)s?\b")
_EVERY_UNIT_SECONDS = {"day": 86400, "hour": 3600, "minute": 60, "min": 60}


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
    if amount is None:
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
_DAY_RE = re.compile(
    rf"\b(?:on\s+)?(?P<prefix>(?:this|next|coming)\s+)?"
    rf"(?P<day>today|tomorrow|{'|'.join(tasks._WEEKDAYS)}|\d{{4}}-\d{{2}}-\d{{2}})(?!['’]s)"
    rf"(?:\s+(?P<part>{_PARTS}))?\b"
)
_PART_RE = re.compile(rf"\b(?:(?P<lead>in\s+the|this|at)\s+(?P<part>{_PARTS})|(?P<tonight>tonight))\b")
_CLOCK_RE = re.compile(
    r"\b(?P<at>at\s+)?(?:"
    r"(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*(?P<mer>[ap])\.?\s?m\b\.?"
    r"|(?P<hh>\d{1,2}):(?P<mm>\d{2})\b"
    r"|(?P<noon>noon|midday)\b"
    r")"
    r"|\b(?P<at2>at\s+)(?P<hb>\d{1,2})(?:\s*o'?clock)?\b"
    r"(?!\s*(?:%|percent|minutes?|mins?|hours?|hrs?|seconds?|secs?)\b|[:.]\d)"
    r"|\b(?P<ho>\d{1,2})\s*o'?clock\b"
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


def _rank_day(match: re.Match) -> int:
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
    return datetime.combine(day, time(hour, minute))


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
    part = None
    explicit_day = None
    day_match = _best(list(_DAY_RE.finditer(lowered)), _rank_day)
    if day_match is not None:
        spans.append(day_match.span())
        part = day_match.group("part")
        explicit_day = tasks.parse_due(day_match.group("day"), now.date())
        if explicit_day is None:
            return When(INVALID, day=day), spans
    part_match = None if part else _PART_RE.search(lowered)
    if part_match is not None:
        spans.append(part_match.span())
        if part_match.group("tonight"):
            part, explicit_day = "night", explicit_day or now.date()
        else:
            part = part_match.group("part")
            if part_match.group("lead") == "this":
                explicit_day = explicit_day or now.date()
    clock = None
    clock_match = _best(list(_CLOCK_RE.finditer(lowered)), _rank_clock)
    if clock_match is not None:
        spans.append(clock_match.span())
        clock = _clock_value(clock_match)
        if clock is None:
            return When(INVALID, day=explicit_day or day), spans
    if not spans:
        return None
    return _resolve(now, explicit_day or day, part, clock), spans


def _prefers_relative(text: str, scanned) -> bool:
    return parse_duration(text) is not None and (scanned is None or _RELATIVE_MARKER_RE.search(text.lower()) is not None)


def _relative(delta: timedelta, now: datetime) -> When:
    due = now + delta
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


def propose(state, what: str) -> None:
    """Hand a due reminder to the agenda (nikki/ai/agenda.py) instead of
    speaking it on the spot: the brain says it when you can hear it -- held
    while the screen is locked or a meeting is on, merged with any others
    that fell due meanwhile -- and opens the "done or later?" question
    (nikki/ai/threads.py) at that moment, so the next tap can answer it.
    Also publishes reminder_fired for the session journal."""
    bus = getattr(state, "bus", None)
    if bus is not None:
        bus.publish("reminder_fired", what=what)
    state.agenda.propose(
        "reminder",
        f"Reminder: {what}.",
        REMINDER_URGENCY,
        _REMINDER_TTL_S,
        merge_key="reminder",
        thread=(threads.REMINDER_ACK, {"what": what}),
        data={"what": what},
    )


class ReminderStore:
    """Persisted list of pending reminders. Thread-safe enough for one
    background-tick reader plus voice-command writers (small file, single
    process, same trust level as affection.py)."""

    def __init__(self, path=REMINDERS_FILE, fired_path=REMINDERS_FIRED_FILE) -> None:
        self._path = path
        self._fired_path = fired_path
        self._lock = threading.Lock()

    def _load(self) -> list[dict]:
        data = load_json(self._path, [])
        return data if isinstance(data, list) else []

    def _save(self, reminders: list[dict]) -> None:
        save_json_atomic(self._path, reminders)

    def add(self, what: str, due_in: timedelta, now: datetime | None = None) -> str:
        """Adds a one-shot reminder. Returns its id (mainly useful for
        recurring/app entries added via the other add_* methods, but every
        entry gets one uniformly)."""
        now = now or datetime.now()
        entry_id = uuid.uuid4().hex
        with self._lock:
            reminders = self._load()
            reminders.append({"id": entry_id, "what": what, "due": (now + due_in).isoformat()})
            self._save(reminders)
        return entry_id

    def add_at(self, what: str, due_at: datetime) -> str:
        entry_id = uuid.uuid4().hex
        with self._lock:
            reminders = self._load()
            reminders.append({"id": entry_id, "what": what, "due": due_at.isoformat()})
            self._save(reminders)
        return entry_id

    def add_recurring(self, what: str, interval: timedelta, now: datetime | None = None) -> str:
        """A reminder that reschedules itself by `interval` every time it
        fires, instead of being dropped once due() pops it."""
        now = now or datetime.now()
        entry_id = uuid.uuid4().hex
        with self._lock:
            reminders = self._load()
            reminders.append(
                {
                    "id": entry_id,
                    "what": what,
                    "due": (now + interval).isoformat(),
                    "repeat_seconds": interval.total_seconds(),
                }
            )
            self._save(reminders)
        return entry_id

    def add_app_trigger(self, what: str, app: str) -> str:
        """A reminder that fires the next time `app` is the focused window
        (see check_app_trigger), rather than at a specific time. One-shot:
        removed once it fires."""
        entry_id = uuid.uuid4().hex
        with self._lock:
            reminders = self._load()
            reminders.append({"id": entry_id, "what": what, "app": app.strip().lower()})
            self._save(reminders)
        return entry_id

    def due(self, now: datetime | None = None) -> list[str]:
        """Pops and returns the text of every time-based reminder whose time
        has come. A one-shot entry is removed; a recurring entry (has
        "repeat_seconds") is rescheduled to the next future slot instead of
        being dropped. App-triggered entries (no "due" field) are untouched
        here -- see check_app_trigger. Malformed entries are dropped
        silently rather than reappearing forever."""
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
                if due_at > now:
                    remaining.append(entry)
                    continue
                fired.append(entry)
                repeat_seconds = entry.get("repeat_seconds")
                if isinstance(repeat_seconds, (int, float)) and repeat_seconds > 0:
                    next_due = due_at
                    while next_due <= now:
                        next_due += timedelta(seconds=repeat_seconds)
                    remaining.append({**entry, "due": next_due.isoformat()})
            if fired:
                self._save(remaining)
            for entry in fired:
                self._log_fired(entry["what"], now)
            return [entry["what"] for entry in fired]

    def check_app_trigger(self, app: str) -> list[str]:
        """Pops and returns the text of every app-triggered reminder whose
        app matches the just-focused app (case-insensitive substring, same
        matching a user would expect from "when I open vs code" matching a
        focused-window title of "settings.py - my-world - Visual Studio
        Code")."""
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

    def pending(self, now: datetime | None = None) -> list[dict]:
        """Read-only: time-based reminders not yet due, soonest first (for
        the morning briefing). Never pops/mutates anything."""
        now = now or datetime.now()
        out = []
        for entry in self._load():
            due = entry.get("due")
            if not due:
                continue
            try:
                due_at = datetime.fromisoformat(due)
            except (TypeError, ValueError):
                continue
            if due_at > now:
                out.append({"what": entry.get("what", ""), "due": due_at})
        out.sort(key=lambda e: e["due"])
        return out

    def snooze_last(self, minutes: float, now: datetime | None = None) -> str | None:
        """Re-adds the most recently fired reminder `minutes` from now.
        Returns its text, or None if nothing has fired yet (or the fired
        log is empty). Snoozing a recurring reminder snoozes just this one
        occurrence -- its own repeat schedule is untouched since the
        re-added entry is a fresh one-shot."""
        now = now or datetime.now()
        with self._lock:
            fired_log = self._load_fired()
            if not fired_log:
                return None
            what = fired_log[-1]["what"]
            reminders = self._load()
            reminders.append(
                {"id": uuid.uuid4().hex, "what": what, "due": (now + timedelta(minutes=minutes)).isoformat()}
            )
            self._save(reminders)
        return what

    def cancel(self, what_substring: str) -> list[str]:
        """Removes every still-pending reminder (time-based, recurring, or
        app-triggered) whose "what" contains `what_substring`
        (case-insensitive). Returns the text of what was removed, so the
        caller can confirm which ones matched -- there was no way to take
        back a reminder once set until this, only wait it out or let it
        fire and ignore it."""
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
        """Read-only: what fired today, in firing order (for the end-of-day
        recap)."""
        today = today or datetime.now()
        day = today.date()
        out = []
        for entry in self._load_fired():
            fired_at = _safe_parse(entry.get("fired_at"))
            if fired_at and fired_at.date() == day:
                out.append(entry.get("what", ""))
        return out


def _safe_parse(value) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
