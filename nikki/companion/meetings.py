"""Scheduled-meeting tracking and auto-join.

The original scraped meet.google.com's homepage for your upcoming meetings by
reading an internal CSS class (`wKIIs`) that Google's webpack build renames on
every deploy -- it was the most fragile part of the whole project. That
scrape is kept as an explicit, best-effort "collect" action (see
collect_from_google_meet below) rather than something run silently every
loop; day-to-day scheduling now reads from a plain local JSON file
(data/meetings.json) you maintain by hand:

    [{"name": "standup", "start": "09:30", "end": "09:45",
      "link": "https://meet.google.com/xxx-xxxx-xxx", "joined_on": null}]
"""
from __future__ import annotations

from datetime import date, datetime

from playwright.sync_api import TimeoutError as PWTimeoutError

from nikki.automation import web_actions
from nikki.companion import calendar_ics
from nikki.interaction import tts
from nikki.automation.browser import Browser
from nikki.core.config import MEETINGS_FILE
from nikki.core.save import load_json, save_json_atomic


_warned_no_file = False  # say the setup hint once, not every tick
_warned_malformed = False

# Sentinel default for load_json: a *missing* file and a *corrupt* file
# must be told apart from a valid-but-empty list ([] is a perfectly valid
# meetings state, e.g. right after you clear the file by hand).
_MISSING = object()


def _load() -> list[dict]:
    """Read data/meetings.json, with graceful handling of a missing or
    malformed file so the periodic tick never errors or spams the user.
    A legitimately-empty list returns silently; only genuinely missing or
    corrupt files get the one-time setup/malformed hints."""
    global _warned_no_file, _warned_malformed
    if not MEETINGS_FILE.exists():
        if not _warned_no_file:
            # Console only (M8): this ran on the first 60s tick of every
            # start, so it was spoken unprompted every single time.
            print(
                "Nikki: no meetings saved -- add data/meetings.json or say "
                "'collect my meetings' to grab them from Google Meet.",
                flush=True,
            )
            _warned_no_file = True
        return []
    # Phase 13: the unified save helper does the file I/O; the sentinel
    # default keeps the missing-vs-corrupt-vs-empty distinction intact.
    data = load_json(MEETINGS_FILE, _MISSING)
    if data is _MISSING or not isinstance(data, list):
        if not _warned_malformed:
            tts.say("The meetings file is malformed, so I can't use it.")
            _warned_malformed = True
        return []
    return data


def _save(meetings: list[dict]) -> None:
    save_json_atomic(MEETINGS_FILE, meetings)  # Phase 13: atomic write


def _valid(meeting) -> bool:
    """A meeting entry is usable if it has a name, parseable HH:MM start/end,
    and a joinable link. Invalid entries are skipped, not fatal."""
    if not isinstance(meeting, dict):
        return False
    if not meeting.get("name") or not meeting.get("link"):
        return False
    try:
        datetime.strptime(str(meeting["start"]), "%H:%M")
        datetime.strptime(str(meeting["end"]), "%H:%M")
    except (KeyError, TypeError, ValueError):
        return False
    return True


def current_meeting(now: datetime | None = None) -> str | None:
    """The scheduled meeting whose window contains `now`, if any. Checks both
    data/meetings.json and any configured read-only .ics calendar (timed
    events only, so all-day markers never mute Nikki all day)."""
    now = now or datetime.now()
    for meeting in _load():
        if not _valid(meeting):
            continue
        start = datetime.strptime(str(meeting["start"]), "%H:%M").time()
        end = datetime.strptime(str(meeting["end"]), "%H:%M").time()
        if start <= now.time() <= end:
            return str(meeting["name"])
    for event in calendar_ics.all_today_events(now):
        if event.get("all_day"):
            continue
        start = datetime.strptime(str(event["start"]), "%H:%M").time()
        end = datetime.strptime(str(event["end"]), "%H:%M").time()
        if start <= now.time() <= end:
            return str(event["name"])
    return None


MAX_JOIN_ATTEMPTS = 3  # per meeting per day; one try per background tick (~1 min apart)


def check_and_join_due(browser: Browser) -> str | None:
    """Call periodically; joins any meeting whose window we're inside and that
    hasn't already been joined today. Returns the name of the meeting that
    was joined this call (or None), so Phase 9 can publish a
    meeting_started event for the reaction registry's quiet-mode entry.

    A join that fails (the lobby didn't load, no join button) is retried on
    the following ticks, up to MAX_JOIN_ATTEMPTS a day, while the meeting is
    still on; only the last failed try tells the user to join by hand."""
    meetings = _load()
    if not meetings:
        return None
    now = datetime.now()
    today = date.today().isoformat()
    changed = False
    joined: str | None = None

    for meeting in meetings:
        if not _valid(meeting):
            continue
        if meeting.get("joined_on") == today:
            continue
        start = datetime.strptime(str(meeting["start"]), "%H:%M").time()
        end = datetime.strptime(str(meeting["end"]), "%H:%M").time()
        if not start <= now.time() <= end:
            continue
        attempts = int(meeting.get("attempts") or 0) if meeting.get("attempts_on") == today else 0
        if attempts >= MAX_JOIN_ATTEMPTS:
            continue  # gave up on this one today
        if attempts == 0:
            tts.say(f"You have the {meeting['name']} meeting, joining now.")
        attempts += 1
        last_try = attempts >= MAX_JOIN_ATTEMPTS
        ok = web_actions.join_meet(browser, meeting.get("link"), report_failure=last_try)
        if ok is False:
            meeting["attempts_on"] = today
            meeting["attempts"] = attempts
        else:
            meeting["joined_on"] = today
            meeting.pop("attempts", None)
            meeting.pop("attempts_on", None)
            joined = meeting["name"]
        changed = True

    if changed:
        _save(meetings)
    return joined


def _merge_agenda(local: list[dict], cal_events: list[dict]) -> list[dict]:
    seen = {(m["name"].strip().lower(), m["start"]) for m in local}
    merged = list(local)
    for event in cal_events:
        key = (event["name"].strip().lower(), event["start"])
        if key not in seen:
            seen.add(key)
            merged.append(event)
    merged.sort(key=lambda m: (0 if m.get("all_day") else 1, m["start"], m["name"].lower()))
    return merged


def all_today_agenda(now: datetime | None = None) -> list[dict]:
    """Read-only: all of today's valid meetings (ended, active, and upcoming)
    from both data/meetings.json and the configured .ics calendar."""
    now = now or datetime.now()
    local = [
        {"name": m["name"], "start": m["start"], "end": m["end"], "source": "local"}
        for m in _load()
        if _valid(m)
    ]
    return _merge_agenda(local, calendar_ics.all_today_events(now))


def today_agenda(now: datetime | None = None) -> list[dict]:
    """Read-only: today's valid meetings not yet ended, soonest first (for
    nikki/daily.py's morning briefing). Merges data/meetings.json and any
    read-only .ics calendar feed without mutating either."""
    now = now or datetime.now()
    local = []
    for meeting in _load():
        if not _valid(meeting):
            continue
        end = datetime.strptime(str(meeting["end"]), "%H:%M").time()
        if end >= now.time():
            local.append({"name": meeting["name"], "start": meeting["start"], "end": meeting["end"], "source": "local"})
    return _merge_agenda(local, calendar_ics.today_events(now))


def joined_today(today: date | None = None) -> list[str]:
    """Read-only: names of meetings Nikki auto-joined today (for the
    end-of-day recap). "Joined" here means Nikki opened it, not proof the
    user actually attended -- see the module docstring's caveat."""
    today_iso = (today or date.today()).isoformat()
    return [m["name"] for m in _load() if _valid(m) and m.get("joined_on") == today_iso]


def collect_from_google_meet(browser: Browser) -> list[dict]:
    """Best-effort: scrape today's scheduled meetings off meet.google.com.
    Requires you to already be signed into Google in the persistent browser
    profile. Google changes this page's markup often, so this can silently
    return nothing -- treat data/meetings.json as the source of truth and use
    this only to save typing when it happens to work."""
    page = browser.new_page("https://meet.google.com/")
    collected: list[dict] = []
    try:
        page.wait_for_selector("[class='wKIIs']", timeout=8_000)
    except PWTimeoutError:
        tts.say("I couldn't find any scheduled meetings on the Meet homepage.")
        return collected

    for el in page.query_selector_all("[class='wKIIs']"):
        label = (el.get_attribute("aria-label") or "").replace("This meeting has started. ", "")
        begin_ms = el.get_attribute("data-begin-time")
        end_ms = el.get_attribute("data-end-time")
        call_id = el.get_attribute("data-call-id")
        if not (label and begin_ms and end_ms and call_id):
            continue
        start_dt = datetime.fromtimestamp(int(begin_ms) / 1000)
        end_dt = datetime.fromtimestamp(int(end_ms) / 1000)
        collected.append(
            {
                "name": label,
                "start": start_dt.strftime("%H:%M"),
                "end": end_dt.strftime("%H:%M"),
                "link": f"https://meet.google.com/{call_id}",
                "joined_on": None,
            }
        )

    if collected:
        _save(collected)
        tts.say(f"Collected {len(collected)} meetings for today.")
    return collected
