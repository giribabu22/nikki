"""Memory engine (Phase 5 of the living-companion roadmap): habit learning.

history.py stays the write-only transcript/word-frequency log it always was;
this module adds a *separate* append-only event log (data/memory/events.jsonl)
fed by the Phase 0 bus (app_focused, tap, game_win) with timestamps. A
frequency/time-bucket analysis runs on the existing 60s background tick:
(event, value, hour-of-day) triples that repeat over a configurable window
(default 14 days -- `NIKKI_HABIT_WINDOW_DAYS` overrides it, which is how the
manual test simulates weeks in two days) get promoted to
data/memory/habits.json. When a promoted habit's action recurs -- or its
usual hour simply rolls around -- a "habit_detected" bus event fires and the
subscriber speaks a line (e.g. "Coding time!"), reusing the existing TTS
path with no new speech plumbing.

Keep-as-is respected: history.py is untouched; this is additive state.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import date, datetime

from nikki.core import debug_log
from nikki.core.config import MEMORY_EVENTS_FILE, MEMORY_HABITS_FILE
from nikki.ai.context import display_name, reaction_for
from nikki.core.save import load_json, save_json_atomic, save_jsonl_atomic

# Bus events the pet logs (with a timestamp) as potential habits.
_RECORDED_EVENTS = ("app_focused", "tap", "game_win", "music_state")

# A (event, value, hour) triple becomes a habit once it has happened this
# many times across at least this many distinct days within the window -- so
# a one-off or a single-day burst never counts.
_MIN_OCCURRENCES = 3
_MIN_DISTINCT_DAYS = 2

_DEFAULT_WINDOW_DAYS = 14


def _env_window_days() -> int:
    """Configurable habit window (the manual test lowers this to 1)."""
    try:
        return max(1, int(os.getenv("NIKKI_HABIT_WINDOW_DAYS", str(_DEFAULT_WINDOW_DAYS))))
    except ValueError:
        return _DEFAULT_WINDOW_DAYS


def _hour_of(ts: float) -> int:
    return int(datetime.fromtimestamp(ts).hour)


def _day_kind(ts: float) -> str:
    return "weekends" if datetime.fromtimestamp(ts).weekday() >= 5 else "weekdays"


def _date_of(ts: float) -> str:
    return datetime.fromtimestamp(ts).date().isoformat()


def habit_line(event: str, value: str, friend: bool = False) -> str:
    """Spoken line for a detected habit -- pure so tests can drive it. App
    habits reuse the Phase 4 reaction table ("Coding time!"), everything
    else gets a small template. Phase 6: at Friend tier and above (`friend`)
    the recurring-routine lines warm up a notch ("Winning time, buddy!")
    -- a content unlock, not a different mechanism."""
    if event == "app_focused":
        line = reaction_for(value)
        if line:
            return line
        # Never a raw process name ("Looks like windowsterminal time!").
        name = display_name(value)
        return f"Looks like {name} time!" if name else "Right on schedule, huh?"
    if event == "game_win":
        return "Winning time, buddy!" if friend else "Winning time!"
    if event == "music_state":
        return "Music time, buddy!" if friend else "Music time!"
    if event == "tap":
        return "Hello again, friend!" if friend else "Tap time!"
    return f"Looks like {(value or event).replace('_', ' ')} time!"


class MemoryStore:
    """Append-only event log plus habit promotion. Subscribe to the bus to
    feed it; call analyze() on the 60s tick to promote and persist habits."""

    def __init__(
        self,
        bus=None,
        path=MEMORY_EVENTS_FILE,
        habits_path=MEMORY_HABITS_FILE,
        window_days: int | None = None,
    ) -> None:
        self._bus = bus
        self._path = path
        self._habits_path = habits_path
        self._window_days = window_days if window_days is not None else _env_window_days()
        self._lock = threading.Lock()
        self._habits: list[dict] = self._load_habits()
        self._promoted: dict[tuple, dict] = {
            (h["event"], h["value"], h["hour"]): h for h in self._habits
        }
        self._fired_today: dict[tuple, str] = {}  # habit key -> date it was announced

    def subscribe_to(self, bus) -> None:
        self._bus = bus
        for event in _RECORDED_EVENTS:
            bus.subscribe(event, lambda _e=event, **payload: self.record_event(_e, payload))

    # -- event log ---------------------------------------------------------

    def record_event(self, event: str, payload: dict, ts: float | None = None) -> None:
        """Append one bus event to the log and, if it recurs a promoted
        habit, publish habit_detected (once per habit per day)."""
        ts = time.time() if ts is None else ts
        if event == "app_focused":
            value = str(payload.get("app") or payload.get("value") or "")
            if not value:
                return  # desktop/shell focus isn't a habit
        elif event == "music_state":
            if not payload.get("playing"):
                return  # only a song starting is a routine, not it stopping
            value = "music"
        else:
            value = str(payload.get("value") or "")
        self._append(event, value, ts)
        debug_log.log("memory", action="record", event=event, value=value)
        self._maybe_fire(event, value, ts)

    def _append(self, event: str, value: str, ts: float) -> None:
        try:
            with self._path.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"event": event, "value": value, "ts": ts}) + "\n")
        except OSError:
            pass  # best-effort; never crash the pet over a memory file

    def events_since(self, since_ts: float) -> list[tuple[str, str, float]]:
        """(event, value, ts) records newer than since_ts, in log order.
        Tolerates a torn tail write (crash mid-append)."""
        events: list[tuple[str, str, float]] = []
        try:
            with self._path.open("r", encoding="utf-8") as f:
                for line in f:
                    try:
                        rec = json.loads(line)
                        if rec.get("ts", 0.0) >= since_ts:
                            events.append(
                                (rec.get("event", ""), rec.get("value", ""), float(rec.get("ts", 0.0)))
                            )
                    except (ValueError, json.JSONDecodeError, TypeError):
                        continue
        except OSError:
            return []
        return events

    def prune_old_events(self, now: float | None = None) -> int:
        """Retention: drops event-log entries older than the habit window --
        events that old can never feed a promotion (analyze()'s own
        events_since cutoff already ignores them), so keeping them on disk
        forever only grows the file for no benefit. Same "drop what can't
        matter anymore" idea as episodic_memory.prune_old(), just not
        previously applied here. Runs once per analyze() tick (the existing
        60s worker tick) rather than on its own timer."""
        now = time.time() if now is None else now
        cutoff = now - self._window_days * 86400
        all_events = self.events_since(0.0)
        kept = [(e, v, ts) for e, v, ts in all_events if ts >= cutoff]
        removed = len(all_events) - len(kept)
        if removed:
            save_jsonl_atomic(self._path, [{"event": e, "value": v, "ts": ts} for e, v, ts in kept])
        return removed

    # -- habit promotion ---------------------------------------------------

    def _maybe_fire(self, event: str, value: str, ts: float) -> None:
        key = (event, value, _hour_of(ts))
        today = date.today().isoformat()
        with self._lock:
            if key not in self._promoted or self._fired_today.get(key) == today:
                return
            # M3: a weekday-only routine (Monday standup) isn't announced on
            # a Saturday. Habits saved before M3 have no "days" -> any day.
            habit_days = self._promoted[key].get("days", "any")
            weekday_name = datetime.fromtimestamp(ts).strftime("%A")
            if habit_days not in ("any", _day_kind(ts), weekday_name):
                return
            self._fired_today[key] = today
        debug_log.log("memory", action="habit_fired", event=event, value=value, hour=key[2])
        if self._bus is not None:
            self._bus.publish("habit_detected", event=event, value=value, hour=key[2])

    def analyze(self, now: float | None = None) -> None:
        """Promote (event, value, hour) triples repeated across the window,
        persist habits.json, then announce any habit whose hour matches the
        current hour -- the occurrence that completed it just happened (and
        on later days this doubles as the routine's usual-time nudge)."""
        now = time.time() if now is None else now
        self.prune_old_events(now)
        counts: dict[tuple, tuple[int, set[str]]] = {}
        kinds: dict[tuple, set[str]] = {}
        weekdays_seen: dict[tuple, set[str]] = {}
        for event, value, ts in self.events_since(now - self._window_days * 86400):
            key = (event, value, _hour_of(ts))
            count, days = counts.get(key, (0, set()))
            days.add(_date_of(ts))
            counts[key] = (count + 1, days)
            kinds.setdefault(key, set()).add(_day_kind(ts))
            weekdays_seen.setdefault(key, set()).add(datetime.fromtimestamp(ts).strftime("%A"))
        habits = []
        for (event, value, hour), (count, days) in counts.items():
            if count >= _MIN_OCCURRENCES and len(days) >= _MIN_DISTINCT_DAYS:
                day_kinds = kinds[(event, value, hour)]
                w_seen = weekdays_seen[(event, value, hour)]
                if len(w_seen) == 1:
                    days_label = next(iter(w_seen))
                elif len(day_kinds) == 1:
                    days_label = next(iter(day_kinds))
                else:
                    days_label = "any"
                habits.append(
                    {
                        "event": event,
                        "value": value,
                        "hour": hour,
                        "occurrences": count,
                        "distinct_days": len(days),
                        "last_seen": max(days),
                        "days": days_label,
                    }
                )
        habits.sort(key=lambda h: (h["hour"], h["event"], h["value"]))
        with self._lock:
            self._habits = habits
            self._promoted = {(h["event"], h["value"], h["hour"]): h for h in habits}
            self._save_habits()
        debug_log.log("memory", action="analyze", habit_count=len(habits))
        hour_now = _hour_of(now)
        for habit in habits:
            if habit["hour"] == hour_now:
                self._maybe_fire(habit["event"], habit["value"], now)

    def habits(self) -> list[dict]:
        with self._lock:
            return [dict(h) for h in self._habits]

    def forget_all(self) -> None:
        """Clears promoted habits AND truncates the raw event log --
        "clear habit history" (Section 21). Truncating just habits.json
        wouldn't be enough: the next analyze() would simply re-promote the
        same habits straight back out of the untouched events.jsonl."""
        with self._lock:
            self._habits = []
            self._promoted = {}
            self._fired_today = {}
            self._save_habits()
        try:
            self._path.write_text("", encoding="utf-8")
        except OSError:
            pass  # best-effort, same as _append -- never crash the pet over a memory file

    def _save_habits(self) -> None:
        save_json_atomic(self._habits_path, self._habits)  # Phase 13: atomic write

    def _load_habits(self) -> list[dict]:
        # Phase 13: unified save helper returns [] on missing/corrupt files.
        data = load_json(self._habits_path, [])
        if isinstance(data, list):
            return [
                h
                for h in data
                if isinstance(h, dict) and h.get("event") and "value" in h and "hour" in h
            ]
        return []
