"""Daily-help features: morning briefing, break/health nudges, and an
end-of-day recap -- layered on top of the existing roadmap infrastructure
(the event bus, reminders.py, meetings.py, needs.py) rather than duplicating
any of it.

- morning_briefing(state): a spoken summary assembled from the *existing*
  read-only accessors on reminders.py/meetings.py, plus battery (psutil,
  same read as battery.py) and weather (info.weather_line, if
  config.HOME_LOCATION is set; with the network_lookup permission off it
  says weather is unavailable and where to turn it on). Triggered on demand via "brief me", and
  automatically once a day by DailyAnnouncer (see below).
- evening_recap(state): a spoken summary of what fired/got joined today,
  reading reminders.fired_today() and meetings.joined_today() -- both of
  which had to be added since the existing modules only ever popped/joined
  without keeping history. Triggered on demand via "recap my day", and
  automatically once a day by DailyAnnouncer.
- DailyAnnouncer: fires the briefing/recap *once per calendar day*, checked
  on every 60s background tick rather than tied to the routine scheduler's
  bucket-TRANSITION event (Phase 7's routine_transition only fires the tick
  a boundary is crossed -- a pet that's started fresh already inside the
  morning bucket, or left running past midnight, would otherwise never
  hear either one that day). A tiny persisted date pair
  (data/daily_announcer.json) survives restarts so it can't double-fire
  within the same day either.
- SessionTracker: the one genuinely new signal (no existing continuous-
  activity clock exists anywhere in the codebase). Counts consecutive 60s
  background ticks and publishes "break_suggested" once
  config.BREAK_INTERVAL_MIN worth of ticks have passed since the last
  nudge (or the last explicit "I took a break"), then resets -- so it fires
  again after another full interval rather than nagging every tick.
- log_water() / water_count_today(): an EMO-style hydration tally -- "I
  drank water" increments a same-day counter (data/tally.json), reset
  automatically the first time it's touched on a new day, and mentioned in
  evening_recap() if it's above zero. Deliberately just a count, no goal or
  streak mechanic -- the vision here is a light nudge/acknowledgment, not
  another number to feel bad about.
- LaptopUptimeWatcher: distinct from SessionTracker above -- that one only
  counts ticks since NIKKI ITSELF started, so restarting the app resets it.
  This watches session_watch's last-unlock time -- only that: the last
  time you unlocked the laptop (or woke it, per Windows' event log when
  Nikki was closed) -- and fires "long_session" once past config.LONG_SESSION_HOURS
  (default 5). Deliberately NOT idle-gated in the Bubble's handler and walks to
  the mouse cursor (reusing the existing cursor-follow wander behavior) --
  the whole point is to interrupt rather than wait politely. Fires once per
  boot: a persisted marker keyed by the boot time itself (data/
  long_session.json) survives a Nikki restart on the same boot without
  re-nagging, but a genuine reboot resets it.
"""
from __future__ import annotations

import time
from collections import Counter
from datetime import datetime, timedelta

import psutil

from nikki.companion import info, meetings
from nikki.core import config
from nikki.core.config import BREAK_INTERVAL_MIN, DATA_DIR, HOME_LOCATION, LONG_SESSION_HOURS

_INITIAL_HOME_LOCATION = HOME_LOCATION
_INITIAL_BREAK_INTERVAL_MIN = BREAK_INTERVAL_MIN
from nikki.ai import session_journal
from nikki.ai.needs import describe_needs
from nikki.ai.routine import bucket_for_hour, care_prompt_for, normalize_phase
from nikki.core.save import load_json, save_json_atomic
from nikki.mind.digests import _TOUGH_CAUSES

DAILY_ANNOUNCER_FILE = DATA_DIR / "daily_announcer.json"
TALLY_FILE = DATA_DIR / "tally.json"
SESSION_TRACKER_FILE = DATA_DIR / "session_tracker.json"
LONG_SESSION_FILE = DATA_DIR / "long_session.json"
_HELD_RETRY_MIN = 15.0


def _weather_place() -> str:
    return HOME_LOCATION if HOME_LOCATION != _INITIAL_HOME_LOCATION else config.home_location()


def _weather_line() -> str | None:
    place = _weather_place()
    if not place:
        return None
    return info.weather_line(place)


def morning_briefing(state, now: datetime | None = None) -> str:
    """Assembles today's meetings, pending reminders, battery, weather, and
    a needs-based focus suggestion into one spoken briefing. Closes with a
    JARVIS-style prompt so the user knows Nikki is ready to go."""
    now = now or datetime.now()
    day_str = now.strftime("%A, %B %d")
    user_name = None
    if hasattr(state, "semantic_memory") and state.semantic_memory is not None:
        names = state.semantic_memory.facts_for("name")
        if names:
            user_name = names[-1]
    greeting = f"Good morning, {user_name}! It's {day_str}." if user_name else f"Good morning! It's {day_str}."
    parts = [greeting]

    agenda = meetings.today_agenda(now)
    if agenda:
        names = ", ".join(f"{m['name']} at {m['start']}" for m in agenda[:3])
        more = f" and {len(agenda) - 3} more" if len(agenda) > 3 else ""
        parts.append(f"You have {len(agenda)} meeting{'s' if len(agenda) != 1 else ''} today: {names}{more}.")
    else:
        parts.append("Your calendar is clear today.")

    pending = state.reminders.pending(now)
    if pending:
        first = pending[0]
        due_str = first['due'].strftime('%I:%M %p') if hasattr(first.get('due', None), 'strftime') else ''
        first_text = f"First up: {first['what']}" + (f" at {due_str}" if due_str else "") + "."
        if len(pending) == 1:
            parts.append(first_text)
        else:
            parts.append(f"You have {len(pending)} reminders pending. {first_text}")

    notes_store = getattr(state, "notes", None)
    if notes_store is not None and hasattr(notes_store, "pending_todos"):
        open_todos = notes_store.pending_todos()
        if open_todos:
            if len(open_todos) == 1:
                parts.append(f"On your to-do list: {open_todos[0]['text']}.")
            else:
                parts.append(f"You have {len(open_todos)} open to-dos, starting with {open_todos[0]['text']}.")

    carried = [i for i in (notes_store.pending_todos() if notes_store is not None else []) if int(i.get("carried_over") or 0) > 0]
    if carried:
        names = ", ".join(i["text"] for i in carried[:2])
        parts.append(f"{len(carried)} carried over from yesterday: {names}. I'll fit them in first.")

    weather_line = _weather_line()
    if weather_line:
        parts.append(f"Weather: {weather_line}.")
    elif _weather_place() and not info.lookup_allowed():
        parts.append(info.lookup_off_line("Weather"))

    battery = psutil.sensors_battery()
    if battery is not None and not battery.power_plugged and battery.percent < 30:
        parts.append(f"Heads up: battery is down to {int(battery.percent)} percent. Might want to plug in.")

    parts.extend(_yesterday_lines(state, now))

    parts.append("That's your briefing. What are we starting with?")

    return " ".join(parts)


def _yesterday_lines(state, now: datetime) -> list[str]:
    lines = []
    yesterday = (now - timedelta(days=1)).date()
    tough_yesterday = False
    journal = getattr(state, "journal", None)
    if journal is not None:
        y = session_journal.day_summary(journal, yesterday, now=now.timestamp())
        if y["plan"]:
            lines.append(f"Yesterday you started with {y['plan']}.")
        left = [r for r in y["reminders_snoozed"] if r not in y["reminders_done"]]
        if left:
            lines.append(f"You snoozed {left[-1]} yesterday and never got back to it.")
        tough_yesterday = any(
            (f.get("cause") or "") in _TOUGH_CAUSES
            for f in (y.get("feelings") or [])
            if isinstance(f, dict)
        )
    digests = getattr(state, "digests", None)
    if not tough_yesterday and digests is not None and hasattr(digests, "load"):
        yd = digests.load(yesterday)
        if isinstance(yd, dict) and yd.get("tough_day"):
            tough_yesterday = True
    if tough_yesterday:
        lines.append("Yesterday looked a bit heavy -- take things at a gentle pace today if you need to.")
    interviews = getattr(state, "interviews", None)
    last = interviews.last_session() if interviews is not None else None
    if last and str(last.get("date", "")).startswith((now - timedelta(days=1)).date().isoformat()):
        weak = (last.get("weak_areas") or [None])[0]
        score = last.get("score")
        line = f"Yesterday's {last.get('topic')} interview"
        line += f" scored {score} out of 100." if score is not None else " is done."
        if weak:
            line += f" Say 'practice my weak topic' to warm up on {weak}."
            threads_store = getattr(state, "threads", None)
            if threads_store is not None and hasattr(threads_store, "open"):
                from nikki.ai import threads
                threads_store.open(
                    threads.PRACTICE_OFFER,
                    f"Want to practice {weak} today?",
                    context={"topic": last.get("topic") or "general", "weak_area": weak},
                    now=now.timestamp(),
                )
        lines.append(line)
    return lines


_RECAP_FEELINGS = {
    "user_accomplished": "I was really proud of you for getting things done.",
    "build_success": "I was really proud of you for getting things done.",
    "user_praised": "Thanks for being so nice to me today.",
    "praise": "Thanks for being so nice to me today.",
    "user_thanked": "Thanks for being so nice to me today.",
    "game_win": "Those games were fun.",
    "game_loss": "Those games were fun.",
    "cursor_play": "Thanks for playing with me.",
    "petted": "Thanks for playing with me.",
    "chase_caught": "Thanks for playing with me.",
}


def _feeling_recap_line(feelings: list[dict]) -> str | None:
    lines = [_RECAP_FEELINGS[f["cause"]] for f in feelings if f.get("cause") in _RECAP_FEELINGS]
    return Counter(lines).most_common(1)[0][0] if lines else None


def _journal_recap_lines(state, now: datetime) -> list[str]:
    journal = getattr(state, "journal", None)
    if journal is None:
        return []
    today = session_journal.day_summary(journal, now.date(), now=now.timestamp())
    lines = []
    top = session_journal.top_app(today)
    if today["plan"]:
        line = f"This morning you said you'd start with {today['plan']}."
        if top:
            line += f" You spent the most time in {top[0]}, {session_journal.describe_minutes(top[1])}."
        lines.append(line)
    elif top and top[1] >= 15:
        lines.append(f"You spent the most time in {top[0]}, {session_journal.describe_minutes(top[1])}.")
    for interview in today["interviews"]:
        score = interview.get("score")
        lines.append(
            f"You practiced a {interview.get('topic')} interview"
            + (f" and scored {score} out of 100." if score is not None else ".")
        )
    if today["reminders_done"] or today["reminders_snoozed"]:
        lines.append(
            f"You finished {len(today['reminders_done'])} reminder{'s' if len(today['reminders_done']) != 1 else ''}"
            f" and snoozed {len(today['reminders_snoozed'])}."
        )
    if today["breaks"]:
        lines.append(f"You took {today['breaks']} break{'s' if today['breaks'] != 1 else ''}.")
    feeling = _feeling_recap_line(today.get("feelings", []))
    if feeling:
        lines.append(feeling)
    return lines


def evening_recap(state, now: datetime | None = None) -> str:
    """Assembles what actually happened today -- fired reminders, joined
    meetings, and a needs check-in -- into one spoken wind-down summary."""
    now = now or datetime.now()
    parts = ["Wrapping up the day."]
    parts.extend(_journal_recap_lines(state, now))

    fired = state.reminders.fired_today(now)
    if fired:
        counts = Counter(fired)
        summary = ", ".join(
            f"{what} ({count}x)" if count > 1 else what for what, count in counts.items()
        )
        parts.append(f"I reminded you about {len(fired)} thing{'s' if len(fired) != 1 else ''}: {summary}.")
    else:
        parts.append("No reminders fired today.")

    joined = meetings.joined_today(now.date())
    if joined:
        parts.append(f"Joined {len(joined)} meeting{'s' if len(joined) != 1 else ''}: {', '.join(joined)}.")

    water = water_count_today(now)
    if water:
        parts.append(f"You logged water {water} time{'s' if water != 1 else ''} today.")

    needs_line = describe_needs(state.needs)
    if "winding down" in needs_line:
        parts.append(needs_line)
    elif needs_line == "Everything feels pretty balanced right now.":
        parts.append("I'm winding down too.")
    elif needs_line.startswith("I'm "):
        parts.append(f"{needs_line.rstrip('.')} too, ready to wind down.")
    else:
        parts.append(f"I'm winding down too. {needs_line}")
    return " ".join(parts)


def phase_checkin_message(state, phase: str, now: datetime | None = None) -> str:
    """Build a natural, helpful companion check-in for a routine phase using real state."""
    now = now or datetime.now()
    canon = normalize_phase(phase)
    user_name = ""
    semantic = getattr(state, "semantic_memory", None)
    if semantic is not None and hasattr(semantic, "facts_for"):
        try:
            names = semantic.facts_for("name")
            if names:
                user_name = str(names[-1])
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("companion.daily:296", _nikki_exc)
    if not user_name:
        try:
            owner = config.owner_name()
            if owner:
                user_name = str(owner)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("companion.daily:303", _nikki_exc)

    water = water_count_today(now)
    base = care_prompt_for(canon, user_name=user_name, water_today=water)

    pending_count = 0
    reminders_store = getattr(state, "reminders", None)
    if reminders_store is not None and hasattr(reminders_store, "pending"):
        try:
            pending_count = len(reminders_store.pending())
        except Exception:
            pending_count = 0

    extras: list[str] = []
    if canon == "morning" and pending_count:
        extras.append(
            f"You have {pending_count} reminder{'s' if pending_count != 1 else ''} lined up today -- just say the word if you want to review them."
        )
    elif canon == "lunch" and water > 0:
        extras.append(f"You've already had water {water} time{'s' if water != 1 else ''} today -- nice job!")
    elif canon == "evening":
        journal = getattr(state, "journal", None)
        if journal is not None:
            try:
                today = session_journal.day_summary(journal, now.date(), now=now.timestamp())
                done_count = len(today.get("reminders_done") or ())
                if done_count:
                    extras.append(
                        f"You already checked off {done_count} reminder{'s' if done_count != 1 else ''} today."
                    )
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("companion.daily:334", _nikki_exc)
    elif canon == "night" and pending_count:
        extras.append(
            f"Don't worry about your {pending_count} remaining reminder{'s' if pending_count != 1 else ''} tonight unless something's urgent."
        )
    return " ".join([base, *extras]) if extras else base


def log_water(now: datetime | None = None) -> int:
    """Increments today's hydration tally (resets automatically the first
    time it's touched on a new day). Returns the new count."""
    now = now or datetime.now()
    today = now.date().isoformat()
    data = load_json(TALLY_FILE, {})
    if not isinstance(data, dict) or data.get("date") != today:
        data = {"date": today, "water": 0}
    data["water"] = int(data.get("water", 0)) + 1
    save_json_atomic(TALLY_FILE, data)
    return data["water"]


def water_count_today(now: datetime | None = None) -> int:
    """Read-only: today's hydration count, or 0 if nothing's been logged
    today (including on a fresh/missing file)."""
    now = now or datetime.now()
    data = load_json(TALLY_FILE, {})
    if not isinstance(data, dict) or data.get("date") != now.date().isoformat():
        return 0
    try:
        return int(data.get("water", 0))
    except (TypeError, ValueError):
        return 0


class SessionTracker:
    """Publishes "break_suggested" once BREAK_INTERVAL_MIN (or work_prefs.break_every_min)
    worth of active 60s background ticks have passed since the last nudge or break.
    Pauses while the user is away/idle and optionally persists same-day ticks."""

    def __init__(
        self,
        bus=None,
        interval_min: float | None = None,
        *,
        path=None,
        availability=None,
        factor: float = 1.0,
        respect_work_prefs: bool = False,
    ) -> None:
        self._bus = bus
        self._interval_min = BREAK_INTERVAL_MIN if interval_min is None else interval_min
        self._respect_work_prefs = respect_work_prefs or (interval_min is None)
        self._factor = factor
        self._path = path
        self._availability = availability
        self._paused_flags = {"locked": False, "idle": False, "camera_absent": False}
        self._ticks = self._load_ticks()

    def _effective_interval_min(self) -> float:
        if self._respect_work_prefs:
            try:
                from nikki.mind import work_prefs

                prefs = work_prefs.load()
                if work_prefs.PREFS_FILE.exists() or prefs.break_every_min != work_prefs.WorkPrefs.break_every_min:
                    return max(1.0, float(prefs.break_every_min) * float(self._factor))
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("companion.daily:401", _nikki_exc)
            if BREAK_INTERVAL_MIN == _INITIAL_BREAK_INTERVAL_MIN:
                return max(1.0, config.break_interval_min() * float(self._factor))
        return max(1.0, float(self._interval_min))

    def _load_ticks(self) -> int:
        if self._path is None:
            return 0
        data = load_json(self._path, {})
        if not isinstance(data, dict):
            return 0
        today = datetime.now().date().isoformat()
        if data.get("date") != today:
            return 0
        try:
            raw = int(data.get("ticks", 0))
        except (TypeError, ValueError):
            return 0
        cap = max(0, int(self._effective_interval_min()) - 1)
        return max(0, min(raw, cap))

    def _save_ticks(self) -> None:
        if self._path is None:
            return
        save_json_atomic(self._path, {"date": datetime.now().date().isoformat(), "ticks": self._ticks})

    def is_paused(self) -> bool:
        if self._availability is not None:
            return bool(getattr(self._availability, "away", False) or getattr(self._availability, "idle", False))
        return any(self._paused_flags.values())

    def subscribe_to(self, bus, availability=None) -> None:
        self._bus = bus
        if availability is not None:
            self._availability = availability
        bus.subscribe("background_tick", lambda **_ignored: self.tick())
        if self._availability is None:
            bus.subscribe("session_locked", lambda locked=False, **_: self._paused_flags.__setitem__("locked", bool(locked)))
            bus.subscribe("idle_state", lambda idle=False, **_: self._paused_flags.__setitem__("idle", bool(idle)))
            bus.subscribe("presence_state", lambda present=True, **_: self._paused_flags.__setitem__("camera_absent", not present))

    def tick(self, paused: bool | None = None) -> bool:
        """One 60s tick. Pauses when away/idle. Returns True (and publishes
        break_suggested) when the active interval is crossed, then resets."""
        if self.is_paused() if paused is None else paused:
            return False
        self._ticks += 1
        if self._ticks * 1.0 < self._effective_interval_min():
            self._save_ticks()
            return False
        minutes = self._ticks
        self._ticks = 0
        self._save_ticks()
        if self._bus is not None:
            self._bus.publish("break_suggested", minutes=minutes)
        return True

    def retry_later(self, minutes: float = _HELD_RETRY_MIN) -> None:
        self._ticks = max(self._ticks, int(self._effective_interval_min() - minutes), 0)
        self._save_ticks()

    def reset(self) -> None:
        """Called when the user says they took a break -- restarts the
        count instead of waiting out the rest of the current interval."""
        self._ticks = 0
        self._save_ticks()


def _resolve_now(now: datetime | float | None) -> datetime:
    if now is None:
        return datetime.now()
    if isinstance(now, (int, float)):
        return datetime.fromtimestamp(now)
    return now


def _chat_date_path(state=None):
    announcer = getattr(state, "daily_announcer", None)
    return getattr(announcer, "_path", None) or DAILY_ANNOUNCER_FILE


def peek_first_chat_today(state=None, now: datetime | float | None = None) -> bool:
    """Read-only: True when no chat turn has been marked yet on this calendar day."""
    today = _resolve_now(now).date().isoformat()
    path = _chat_date_path(state)
    data = load_json(path, {})
    last_chat = data.get("last_chat_date") if isinstance(data, dict) else None
    if last_chat is None:
        announcer = getattr(state, "daily_announcer", None)
        last_chat = getattr(announcer, "_last_chat_date", None)
    return last_chat != today


def mark_chatted_today(state=None, now: datetime | float | None = None) -> None:
    """Persist today's calendar date as having had a chat turn in DAILY_ANNOUNCER_FILE."""
    today = _resolve_now(now).date().isoformat()
    path = _chat_date_path(state)
    data = load_json(path, {})
    if not isinstance(data, dict):
        data = {}
    announcer = getattr(state, "daily_announcer", None)
    if data.get("last_chat_date") != today:
        data["last_chat_date"] = today
        save_json_atomic(path, data)
    if announcer is not None:
        announcer._last_chat_date = today


class DailyAnnouncer:
    """Fires "morning_briefing_due" / "evening_recap_due" once per calendar
    day, checked every 60s tick against the CURRENT hour bucket rather than
    routine.py's bucket-transition event -- so it still fires the same day
    even if the pet was started (or was already running) inside the target
    bucket, not just at the exact moment a boundary is crossed. Persists the
    last-announced date for each so a restart later the same day doesn't
    repeat it."""

    def __init__(self, bus=None, path=DAILY_ANNOUNCER_FILE) -> None:
        self._bus = bus
        self._path = path
        data = load_json(path, {})
        self._briefed_on = data.get("briefed_on") if isinstance(data, dict) else None
        self._recapped_on = data.get("recapped_on") if isinstance(data, dict) else None
        self._briefed_delivered_on = data.get("briefed_delivered_on") if isinstance(data, dict) else None
        self._recapped_delivered_on = data.get("recapped_delivered_on") if isinstance(data, dict) else None
        self._last_chat_date = data.get("last_chat_date") if isinstance(data, dict) else None

    def subscribe_to(self, bus) -> None:
        self._bus = bus

    def _save(self) -> None:
        data = load_json(self._path, {})
        if not isinstance(data, dict):
            data = {}
        data["briefed_on"] = self._briefed_on
        data["recapped_on"] = self._recapped_on
        if self._briefed_delivered_on is not None:
            data["briefed_delivered_on"] = self._briefed_delivered_on
        if self._recapped_delivered_on is not None:
            data["recapped_delivered_on"] = self._recapped_delivered_on
        if self._last_chat_date and "last_chat_date" not in data:
            data["last_chat_date"] = self._last_chat_date
        save_json_atomic(self._path, data)

    def mark_delivered(self, kind: str, now: datetime | None = None) -> None:
        today = (now or datetime.now()).date().isoformat()
        if kind == "briefing":
            self._briefed_delivered_on = today
            self._briefed_on = today
        elif kind == "recap":
            self._recapped_delivered_on = today
            self._recapped_on = today
        self._save()

    def check(self, now: datetime | None = None, agenda=None) -> None:
        """One tick's worth of work: publish briefing/recap once per day,
        allowing morning briefing across active daytime hours (6..16) and
        evening recap in evening/late-evening hours (19..23, never pre-dawn),
        and re-proposing if an earlier proposal expired undelivered."""
        now = now or datetime.now()
        today = now.date().isoformat()
        if agenda is not None and hasattr(agenda, "pending"):
            try:
                pending = agenda.pending(now.timestamp())
            except Exception:
                pending = []
            if (
                self._briefed_on == today
                and self._briefed_delivered_on != today
                and not any(getattr(p, "source", None) == "briefing" for p in pending)
            ):
                self._briefed_on = None
            if (
                self._recapped_on == today
                and self._recapped_delivered_on != today
                and not any(getattr(p, "source", None) == "recap" for p in pending)
            ):
                self._recapped_on = None
        if 6 <= now.hour < 17 and self._briefed_on != today:
            self._briefed_on = today
            self._save()
            if self._bus is not None:
                self._bus.publish("morning_briefing_due")
        if now.hour >= 19 and self._recapped_on != today:
            self._recapped_on = today
            self._save()
            if self._bus is not None:
                self._bus.publish("evening_recap_due")


class LaptopUptimeWatcher:
    """Watches how long the LAPTOP screen has been unlocked and active,
    distinct from SessionTracker's app-level tick count. Fires
    "long_session" (payload: hours) once past config.LONG_SESSION_HOURS --
    once per unlocked session, not once per tick: a persisted marker keyed by the
    unlocked time means a Nikki restart on the same unlocked session won't re-nag,
    but locking the screen or an actual reboot resets it. check() is meant for
    the same 60s background tick everything else in this module uses -- no second timer."""

    def __init__(
        self,
        bus=None,
        path=LONG_SESSION_FILE,
        boot_time_fn=None,
        threshold_hours: float | None = None,
        uptime_fn=None,
    ) -> None:
        self._bus = bus
        self._path = path
        self._threshold = LONG_SESSION_HOURS if threshold_hours is None else threshold_hours
        if uptime_fn is not None:
            self._uptime_fn = uptime_fn
        elif boot_time_fn is not None:
            self._uptime_fn = boot_time_fn
        else:
            from nikki.companion import session_watch

            self._uptime_fn = session_watch.get_last_unlocked_time
        self._retry_at = 0.0
        data = load_json(path, {})
        self._alerted_session = data.get("alerted_session") or data.get("alerted_boot") if isinstance(data, dict) else None

    def subscribe_to(self, bus) -> None:
        self._bus = bus

    def retry_later(self, minutes: float = _HELD_RETRY_MIN) -> None:
        self._alerted_session = None
        self._retry_at = time.monotonic() + minutes * 60.0
        save_json_atomic(self._path, {})

    def check(self) -> None:
        from nikki.companion import session_watch

        if time.monotonic() < self._retry_at:
            return
        if session_watch.is_screen_locked():
            return
        uptime_ts = self._uptime_fn()
        if uptime_ts is None:
            return
        hours = max(0.0, (time.time() - uptime_ts) / 3600.0)
        if hours < self._threshold:
            return
        session_key = repr(uptime_ts)
        if self._alerted_session == session_key:
            return
        self._alerted_session = session_key
        save_json_atomic(self._path, {"alerted_session": session_key, "alerted_boot": session_key})
        if self._bus is not None:
            self._bus.publish("long_session", hours=hours)
