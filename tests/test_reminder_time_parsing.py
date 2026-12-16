from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest

from nikki.ai import planner, request_router as rr, threads
from nikki.ai.planner import AIPlanner
from nikki.ai.threads import ThreadStore
from nikki.automation import commands
from nikki.companion import reminders
from nikki.companion.reminders import CONFIRM, EXACT, INVALID, NEEDS_TIME, PAST, ReminderStore
from nikki.core.intents import REGISTRY

WED_4PM = datetime(2026, 12, 16, 16, 0)
WED_6PM = datetime(2026, 12, 16, 18, 0)
WED_7PM = datetime(2026, 12, 16, 19, 0)
WED_2350 = datetime(2026, 12, 16, 23, 50)
THU_0005 = datetime(2026, 12, 17, 0, 5)
NYE_2350 = datetime(2026, 12, 31, 23, 50)


def _at(*parts):
    return datetime(*parts)


EXPLICIT_TIMES = [
    ("at 5 PM", WED_4PM, EXACT, _at(2026, 12, 16, 17, 0), "today at 5 PM"),
    ("at 5 PM", WED_6PM, EXACT, _at(2026, 12, 17, 17, 0), "tomorrow at 5 PM"),
    ("5 PM", WED_4PM, EXACT, _at(2026, 12, 16, 17, 0), "today at 5 PM"),
    ("5 p.m.", WED_4PM, EXACT, _at(2026, 12, 16, 17, 0), "today at 5 PM"),
    ("at 5", WED_4PM, EXACT, _at(2026, 12, 16, 17, 0), "today at 5 PM"),
    ("at 5", WED_6PM, CONFIRM, _at(2026, 12, 17, 17, 0), "tomorrow at 5 PM"),
    ("at 5 o'clock", WED_4PM, EXACT, _at(2026, 12, 16, 17, 0), "today at 5 PM"),
]

CLOCK_FORMATS = [
    ("17:30", WED_4PM, EXACT, _at(2026, 12, 16, 17, 30), "today at 5:30 PM"),
    ("at 17:30", WED_6PM, EXACT, _at(2026, 12, 17, 17, 30), "tomorrow at 5:30 PM"),
    ("9:15 AM", WED_4PM, EXACT, _at(2026, 12, 17, 9, 15), "tomorrow at 9:15 AM"),
    ("at 9:15am", WED_4PM, EXACT, _at(2026, 12, 17, 9, 15), "tomorrow at 9:15 AM"),
    ("at 12 PM", WED_4PM, EXACT, _at(2026, 12, 17, 12, 0), "tomorrow at 12 PM"),
    ("at 12 AM", WED_4PM, EXACT, _at(2026, 12, 17, 0, 0), "tomorrow at 12 AM"),
    ("at 09:00", WED_4PM, EXACT, _at(2026, 12, 17, 9, 0), "tomorrow at 9 AM"),
    ("at noon", WED_4PM, EXACT, _at(2026, 12, 17, 12, 0), "tomorrow at 12 PM"),
    ("tomorrow at 5 PM", WED_4PM, EXACT, _at(2026, 12, 17, 17, 0), "tomorrow at 5 PM"),
]

MIDNIGHT_ROLLOVER = [
    ("at 12:10 AM", WED_2350, EXACT, _at(2026, 12, 17, 0, 10), "tomorrow at 12:10 AM"),
    ("at 00:10", WED_2350, EXACT, _at(2026, 12, 17, 0, 10), "tomorrow at 12:10 AM"),
    ("in 20 minutes", WED_2350, EXACT, _at(2026, 12, 17, 0, 10), "tomorrow at 12:10 AM"),
    ("at 11:30 PM", THU_0005, EXACT, _at(2026, 12, 17, 23, 30), "today at 11:30 PM"),
    ("tomorrow at 9 AM", NYE_2350, EXACT, _at(2027, 1, 1, 9, 0), "tomorrow at 9 AM"),
]

WEEKDAYS = [
    ("next Monday at 9 AM", WED_4PM, EXACT, _at(2026, 12, 21, 9, 0), "on Monday at 9 AM"),
    ("on Friday at 17:00", WED_4PM, EXACT, _at(2026, 12, 18, 17, 0), "on Friday at 5 PM"),
    ("Thursday at 8:30 AM", WED_4PM, EXACT, _at(2026, 12, 17, 8, 30), "tomorrow at 8:30 AM"),
    ("wednesday at 10 AM", WED_4PM, EXACT, _at(2026, 12, 23, 10, 0), "on Wednesday, December 23 at 10 AM"),
    ("on 2026-12-28 at 9 AM", WED_4PM, EXACT, _at(2026, 12, 28, 9, 0), "on Monday, December 28 at 9 AM"),
]

DAYPARTS = [
    ("tomorrow morning", WED_4PM, CONFIRM, _at(2026, 12, 17, 9, 0), "tomorrow at 9 AM"),
    ("tomorrow afternoon", WED_4PM, CONFIRM, _at(2026, 12, 17, 14, 0), "tomorrow at 2 PM"),
    ("tomorrow evening", WED_4PM, CONFIRM, _at(2026, 12, 17, 18, 0), "tomorrow at 6 PM"),
    ("tonight", WED_4PM, CONFIRM, _at(2026, 12, 16, 20, 0), "today at 8 PM"),
    ("this evening", WED_4PM, CONFIRM, _at(2026, 12, 16, 18, 0), "today at 6 PM"),
    ("in the morning", WED_4PM, CONFIRM, _at(2026, 12, 17, 9, 0), "tomorrow at 9 AM"),
    ("next Monday morning", WED_4PM, CONFIRM, _at(2026, 12, 21, 9, 0), "on Monday at 9 AM"),
    ("tonight at 9", WED_4PM, EXACT, _at(2026, 12, 16, 21, 0), "today at 9 PM"),
    ("tomorrow morning at 7", WED_4PM, EXACT, _at(2026, 12, 17, 7, 0), "tomorrow at 7 AM"),
    ("tomorrow evening at 7:30", WED_4PM, EXACT, _at(2026, 12, 17, 19, 30), "tomorrow at 7:30 PM"),
]


@pytest.mark.parametrize(
    "text, now, status, due_at, spoken",
    EXPLICIT_TIMES + CLOCK_FORMATS + MIDNIGHT_ROLLOVER + WEEKDAYS + DAYPARTS,
)
def test_parse_when_resolves_to_the_expected_moment(text, now, status, due_at, spoken):
    when = reminders.parse_when(text, now)
    assert (when.status, when.due_at, when.spoken) == (status, due_at, spoken)


@pytest.mark.parametrize(
    "text, now, day",
    [
        ("tomorrow", WED_4PM, date(2026, 12, 17)),
        ("on Monday", WED_4PM, date(2026, 12, 21)),
        ("next friday", WED_4PM, date(2026, 12, 18)),
        ("today", WED_4PM, date(2026, 12, 16)),
        ("on 2026-12-24", WED_4PM, date(2026, 12, 24)),
        ("this evening", WED_7PM, date(2026, 12, 16)),
    ],
)
def test_a_date_without_a_clock_time_needs_a_time(text, now, day):
    when = reminders.parse_when(text, now)
    assert (when.status, when.due_at, when.day) == (NEEDS_TIME, None, day)


@pytest.mark.parametrize(
    "text, now, status",
    [
        ("at 25:00", WED_4PM, INVALID),
        ("at 13 PM", WED_4PM, INVALID),
        ("at 5:75 pm", WED_4PM, INVALID),
        ("tonight at 12", WED_4PM, INVALID),
        ("tomorrow morning at 12", WED_4PM, INVALID),
        ("on 2026-02-30", WED_4PM, INVALID),
        ("on 2026-12-01 at 9 AM", WED_4PM, INVALID),
        ("today at 9 AM", WED_4PM, PAST),
        ("today at 3", WED_4PM, PAST),
        ("today at 5", WED_4PM, EXACT),
        ("today at 5", WED_6PM, PAST),
        ("tomorrow at 5", WED_4PM, CONFIRM),
        ("monday at 9", WED_4PM, CONFIRM),
    ],
)
def test_invalid_and_ambiguous_times_are_never_saved_silently(text, now, status):
    assert reminders.parse_when(text, now).status == status


@pytest.mark.parametrize("text", [None, "", "call mom", "buy 5 apples", "the 2 of us"])
def test_text_without_any_time_is_none(text):
    assert reminders.parse_when(text, WED_4PM) is None


def test_ambiguous_bare_hour_on_a_future_day_is_offered_not_assumed():
    when = reminders.parse_when("tomorrow at 9", WED_4PM)
    assert when.status == CONFIRM
    assert when.due_at == _at(2026, 12, 17, 9, 0)


def test_a_thread_day_is_used_when_the_answer_names_no_day():
    when = reminders.parse_when("at 9 AM", WED_4PM, day=date(2026, 12, 21))
    assert (when.status, when.due_at, when.spoken) == (EXACT, _at(2026, 12, 21, 9, 0), "on Monday at 9 AM")


def test_a_day_in_the_answer_overrides_the_thread_day():
    when = reminders.parse_when("friday at 9 AM", WED_4PM, day=date(2026, 12, 21))
    assert when.due_at == _at(2026, 12, 18, 9, 0)


@pytest.mark.parametrize(
    "text, what, status, due_at",
    [
        ("Remind me to call Rahul tomorrow about AccessHub", "call Rahul about AccessHub", NEEDS_TIME, None),
        ("remind me tomorrow at 9 am to stretch", "stretch", EXACT, _at(2026, 12, 17, 9, 0)),
        ("remind me at 5 pm to call mom", "call mom", EXACT, _at(2026, 12, 16, 17, 0)),
        ("remind me next Monday at 9 AM to send the invoice", "send the invoice", EXACT, _at(2026, 12, 21, 9, 0)),
        ("remind me to water the plants tomorrow morning", "water the plants", CONFIRM, _at(2026, 12, 17, 9, 0)),
        ("remind me tonight to take my pills", "take my pills", CONFIRM, _at(2026, 12, 16, 20, 0)),
        ("remind me to pay rent by friday at 5 pm", "pay rent", EXACT, _at(2026, 12, 18, 17, 0)),
        ("remind me about the demo at 17:30", "about the demo", EXACT, _at(2026, 12, 16, 17, 30)),
        ("remind me to review today's notes at 5 pm", "review today's notes", EXACT, _at(2026, 12, 16, 17, 0)),
        ("remind me to prepare the monday report tomorrow at 9 am", "prepare the monday report", EXACT,
         _at(2026, 12, 17, 9, 0)),
        ("remind me tomorrow at 9 am to watch the 30 minute talk", "watch the 30 minute talk", EXACT,
         _at(2026, 12, 17, 9, 0)),
        ("remind me to the report at 5 pm", "the report", EXACT, _at(2026, 12, 16, 17, 0)),
    ],
)
def test_parse_request_splits_what_from_when(text, what, status, due_at):
    got_what, when = reminders.parse_request(text, WED_4PM)
    assert (got_what, when.status, when.due_at) == (what, status, due_at)


def test_parse_request_without_any_time_keeps_the_text_and_asks():
    assert reminders.parse_request("remind me to call Rahul", WED_4PM) == ("call Rahul", None)


@pytest.mark.parametrize("text", ["remind me", "remind me tomorrow at 9 am", "you remind me of my sister", "set a timer"])
def test_parse_request_rejects_requests_without_a_reminder_text(text):
    assert reminders.parse_request(text, WED_4PM) is None


@pytest.mark.parametrize(
    "text, what, delta",
    [
        ("remind me in 10 minutes to stretch", "stretch", timedelta(minutes=10)),
        ("remind me to check the oven in an hour", "check the oven", timedelta(hours=1)),
        ("remind me in 2 hours to call about the 5 pm meeting", "call about the 5 pm meeting", timedelta(hours=2)),
    ],
)
def test_relative_durations_still_win_when_said_with_in(text, what, delta):
    got_what, when = reminders.parse_request(text, WED_4PM)
    assert (got_what, when.status, when.delta, when.due_at) == (what, EXACT, delta, WED_4PM + delta)
    assert reminders.parse_reminder(text) == (what, delta)


def test_add_at_stores_an_absolute_time(tmp_path):
    store = ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json")
    store.add_at("call Rahul", _at(2026, 12, 17, 9, 0))
    assert store.pending(now=WED_4PM) == [{"what": "call Rahul", "due": _at(2026, 12, 17, 9, 0)}]
    assert store.due(now=_at(2026, 12, 17, 8, 59)) == []
    assert store.due(now=_at(2026, 12, 17, 9, 0)) == ["call Rahul"]


class _Frozen(datetime):
    current = WED_4PM

    @classmethod
    def now(cls, tz=None):
        return cls.current


class _Bus:
    def __init__(self):
        self.events = []

    def publish(self, name, **payload):
        self.events.append((name, payload))

    def named(self, name):
        return [payload for event, payload in self.events if event == name]


@pytest.fixture
def env(monkeypatch, tmp_path):
    _Frozen.current = WED_4PM
    monkeypatch.setattr(reminders, "datetime", _Frozen)
    monkeypatch.setattr(commands, "datetime", _Frozen)
    said = []
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.tts, "say", lambda text, **_k: said.append(text))
    monkeypatch.setattr(commands.tts, "perform", lambda text, *_a, **_k: said.append(text))
    bus = _Bus()
    store = ThreadStore()
    store.attach_bus(bus)
    reminder_file = tmp_path / "r.json"
    state = SimpleNamespace(
        muted=False,
        bus=bus,
        level_meter=None,
        threads=store,
        reminders=ReminderStore(path=reminder_file, fired_path=tmp_path / "f.json"),
        affection=SimpleNamespace(record=lambda *_a, **_k: None, unlocked_for=lambda _tier: True),
    )
    return SimpleNamespace(state=state, said=said, bus=bus, file=reminder_file)


def _rows(env):
    return env.state.reminders._load()


def test_scenario_a_asks_for_a_time_then_creates_exactly_one_reminder(env):
    commands.handle("Remind me to call Rahul tomorrow about AccessHub.", None, env.state)

    assert env.said == ["What time should I remind you?"]
    assert _rows(env) == []
    assert not env.file.exists()
    thread = env.state.threads.active()
    assert thread.kind == threads.REMINDER_TIME
    assert thread.context == {"what": "call Rahul about AccessHub", "day": "2026-12-17"}

    commands.handle("at 9 AM", None, env.state)

    rows = _rows(env)
    assert len(rows) == 1
    assert rows[0]["what"] == "call Rahul about AccessHub"
    assert rows[0]["due"] == "2026-12-17T09:00:00"
    assert env.said[-1] == "Okay, tomorrow at 9 AM I'll remind you to call Rahul about AccessHub."
    assert env.state.threads.active() is None
    assert env.bus.named("action_done") == [{"intent": "set_reminder", "detail": "call Rahul about AccessHub", "ok": True}]


def test_clarification_survives_a_bare_hour_answer_and_confirms_it(env):
    commands.handle("remind me to call Rahul tomorrow about AccessHub", None, env.state)
    commands.handle("9", None, env.state)

    assert _rows(env) == []
    assert env.said[-1] == "Should I remind you tomorrow at 9 AM?"
    assert env.state.threads.active().context["what"] == "call Rahul about AccessHub"

    commands.handle("yes", None, env.state)

    assert [(r["what"], r["due"]) for r in _rows(env)] == [("call Rahul about AccessHub", "2026-12-17T09:00:00")]
    assert env.said[-1] == "Okay, tomorrow at 9 AM I'll remind you to call Rahul about AccessHub."


def test_a_daypart_is_suggested_and_only_saved_after_yes(env):
    commands.handle("remind me tomorrow morning to water the plants", None, env.state)

    assert env.said == ["Should I remind you tomorrow at 9 AM?"]
    assert _rows(env) == []

    commands.handle("yes", None, env.state)

    assert [(r["what"], r["due"]) for r in _rows(env)] == [("water the plants", "2026-12-17T09:00:00")]
    assert env.said[-1] == "Okay, tomorrow at 9 AM I'll remind you to water the plants."


def test_declining_a_suggested_time_asks_for_one_and_saves_nothing(env):
    commands.handle("remind me tomorrow morning to water the plants", None, env.state)
    commands.handle("no", None, env.state)

    assert _rows(env) == []
    assert env.said[-1] == "What time should I remind you?"
    thread = env.state.threads.active()
    assert thread.context == {"what": "water the plants", "day": "2026-12-17"}

    commands.handle("8:30 AM", None, env.state)

    assert [(r["what"], r["due"]) for r in _rows(env)] == [("water the plants", "2026-12-17T08:30:00")]


def test_answering_a_suggestion_with_another_time_uses_that_time(env):
    commands.handle("remind me tonight to take my pills", None, env.state)
    commands.handle("at 10 PM", None, env.state)

    assert [(r["what"], r["due"]) for r in _rows(env)] == [("take my pills", "2026-12-16T22:00:00")]
    assert env.said[-1] == "Okay, today at 10 PM I'll remind you to take my pills."


def test_never_mind_drops_the_pending_reminder(env):
    commands.handle("remind me to call Rahul tomorrow about AccessHub", None, env.state)
    commands.handle("never mind", None, env.state)

    assert _rows(env) == []
    assert env.state.threads.active() is None


def test_a_new_reminder_request_is_not_taken_as_the_answer(env):
    commands.handle("remind me to call Rahul tomorrow about AccessHub", None, env.state)
    commands.handle("remind me to buy milk at 5 pm", None, env.state)

    assert [(r["what"], r["due"]) for r in _rows(env)] == [("buy milk", "2026-12-16T17:00:00")]


@pytest.mark.parametrize("phrase, due", [
    ("on December 25th, 2026 at 5 PM", datetime(2026, 12, 25, 17)),
    ("25 Dec 2026 at 17:30", datetime(2026, 12, 25, 17, 30)),
    ("at midnight on January 1", datetime(2027, 1, 1)),
    ("day after tomorrow at noon", datetime(2026, 12, 18, 12)),
    ("on 29th February 2028 at 09:30", datetime(2028, 2, 29, 9, 30)),
])
def test_calendar_request_preserves_task(phrase, due):
    what, when = reminders.parse_request(f"remind me {phrase} to call Rahul", WED_4PM)
    assert (what, when.status, when.due_at) == ("call Rahul", EXACT, due)


@pytest.mark.parametrize("phrase", ["February 30, 2027", "Dec 10 2026", "29 Feb 2027"])
def test_invalid_calendar_date_does_not_fall_back_to_clock(env, phrase):
    commands.handle(f"remind me to call Rahul on {phrase} at 5 pm", None, env.state)
    assert _rows(env) == []
    assert env.state.threads.active().kind == threads.REMINDER_TIME


def test_named_date_follow_up(env):
    commands.handle("remind me to call Rahul on December 25", None, env.state)
    assert _rows(env) == []
    commands.handle("at 09:30", None, env.state)
    assert [(r["what"], r["due"]) for r in _rows(env)] == [("call Rahul", "2026-12-25T09:30:00")]


def test_aware_clock_and_utc_date_boundary():
    india = timezone(timedelta(hours=5, minutes=30))
    now = WED_4PM.replace(tzinfo=india)
    assert reminders.parse_when("tomorrow at noon", now).due_at == datetime(2026, 12, 17, 12, tzinfo=india)
    what, when = reminders.parse_request("remind me on Dec 25 at 23:00 UTC to call Rahul", now)
    assert what == "call Rahul"
    assert when.due_at.isoformat() == "2026-12-26T04:30:00+05:30"


def test_explicit_offsets_and_ambiguous_zones():
    now = WED_4PM.replace(tzinfo=timezone.utc)
    assert reminders.parse_when("tomorrow at 09:00 UTC+05:30", now).due_at.hour == 3
    assert reminders.parse_when("at 5 PM GMT-4", now).due_at.hour == 21
    assert reminders.parse_when("at 5 PM IST", now).status == INVALID
    assert reminders.parse_when("at 5 PM UTC+05:60", now).status == INVALID


def test_dst_transition_times(tmp_path):
    try:
        eastern = ZoneInfo("America/New_York")
    except ZoneInfoNotFoundError:
        pytest.skip("No system timezone database")
    now = datetime(2027, 3, 14, 1, 30, tzinfo=eastern)
    assert reminders.parse_when("today at 2:30 AM", now).status == INVALID
    assert reminders.parse_when("November 7 at 1:30 AM", now).status == INVALID
    assert reminders.parse_when("in an hour", now).due_at.isoformat() == "2027-03-14T03:30:00-04:00"
    store = ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json")
    store.add("call Rahul", timedelta(hours=1), now=now)
    assert store.pending(now=now)[0]["due"].isoformat() == "2027-03-14T03:30:00-04:00"


def test_an_explicit_date_and_time_creates_one_reminder_straight_away(env):
    commands.handle("remind me next Monday at 9 AM to send the invoice", None, env.state)

    assert [(r["what"], r["due"]) for r in _rows(env)] == [("send the invoice", "2026-12-21T09:00:00")]
    assert env.said == ["Okay, on Monday at 9 AM I'll remind you to send the invoice."]
    assert env.state.threads.active() is None


def test_explicit_time_after_the_hour_rolls_to_tomorrow(env):
    _Frozen.current = WED_6PM
    commands.handle("remind me at 5 PM to call mom", None, env.state)

    assert [(r["what"], r["due"]) for r in _rows(env)] == [("call mom", "2026-12-17T17:00:00")]
    assert env.said == ["Okay, tomorrow at 5 PM I'll remind you to call mom."]


def test_a_time_that_already_passed_today_asks_again(env):
    commands.handle("remind me today at 9 AM to stretch", None, env.state)

    assert _rows(env) == []
    assert env.said == ["Today at 9 AM has already passed. What time should I remind you?"]
    commands.handle("at 4:30 PM", None, env.state)
    assert [(r["what"], r["due"]) for r in _rows(env)] == [("stretch", "2026-12-16T16:30:00")]


def test_an_invalid_time_asks_again_and_saves_nothing(env):
    commands.handle("remind me at 25:00 to stretch", None, env.state)

    assert _rows(env) == []
    assert env.said == ["I couldn't work out that time. What time should I remind you?"]


def test_a_reminder_with_no_time_asks_when(env):
    commands.handle("remind me to call Rahul", None, env.state)

    assert _rows(env) == []
    assert env.said == ["When should I remind you?"]
    commands.handle("in 20 minutes", None, env.state)
    assert [(r["what"], r["due"]) for r in _rows(env)] == [("call Rahul", "2026-12-16T16:20:00")]


def test_relative_reminders_still_go_through_add_with_a_duration(env):
    added = []
    env.state.reminders = SimpleNamespace(add=lambda what, due: added.append((what, due)))
    commands.handle("remind me in 10 minutes to stretch", None, env.state)

    assert added == [("stretch", timedelta(minutes=10))]
    assert env.said == ["Okay, today at 4:10 PM I'll remind you to stretch."]


@pytest.mark.parametrize(
    "text",
    [
        "Remind me to call Rahul tomorrow about AccessHub",
        "remind me next Monday at 9 AM to send the invoice",
        "remind me tomorrow morning to water the plants",
        "remind me at 17:30 to leave",
    ],
)
def test_absolute_reminders_route_to_the_one_shot_intent(text):
    assert REGISTRY.match(text.lower())[0].name == "REMIND_ONESHOT"


def test_set_reminder_tool_accepts_an_optional_when():
    tool = next(t for t in planner.TOOL_DEFINITIONS if t["function"]["name"] == "set_reminder")
    params = tool["function"]["parameters"]
    assert "when" in params["properties"]
    assert params["required"] == ["text"]


@pytest.mark.parametrize(
    "args, command",
    [
        ({"text": "call Rahul about AccessHub", "when": "tomorrow at 9 am"},
         "remind me tomorrow at 9 am to call Rahul about AccessHub"),
        ({"text": "about the report", "when": "at 5"}, "remind me at 5 about the report"),
        ({"text": "eat", "when": "in an hour"}, "remind me in an hour to eat"),
        ({"text": "stretch in 30 minutes"}, "remind me to stretch in 30 minutes"),
        ({"text": "stretch in 30 minutes", "when": ""}, "remind me to stretch in 30 minutes"),
        ({"text": "call mom at 6 pm", "when": "at 6 pm"}, "remind me to call mom at 6 pm"),
        ({"text": "remind me to call mom", "when": "at 6 pm"}, "remind me to call mom at 6 pm"),
    ],
)
def test_set_reminder_maps_when_onto_the_reminder_command(args, command):
    assert AIPlanner(state=None)._map_tool_to_command("set_reminder", args) == command


def test_router_plan_runs_a_set_reminder_with_when():
    decision = rr.Decision("tool", "set_reminder", {"text": "call Rahul about AccessHub", "when": "tomorrow at 9 am"})
    step = rr.plan("remind me to call Rahul tomorrow at 9 am about AccessHub", decision)
    assert (step.action, step.intent) == ("run", "REMIND_ONESHOT")
    assert step.command == "remind me tomorrow at 9 am to call Rahul about AccessHub"
    assert reminders.parse_request(step.command, WED_4PM)[0] == "call Rahul about AccessHub"


def test_router_prompt_shows_the_when_argument():
    assert "set_reminder(text='call rahul about accesshub', when='tomorrow')" in rr.SYSTEM_PROMPT
    assert "when='in an hour'" in rr.SYSTEM_PROMPT
