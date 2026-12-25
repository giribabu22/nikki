"""Tests for nikki/ai/threads.py: the store of questions Nikki is waiting on
(open / active / take / expiry / one per kind / bus events) and the small
yes-no / done-later / cancel parsers that read the answers."""
import pytest

from nikki.ai import threads
from nikki.ai.threads import THREAD_KINDS, ThreadStore


class _Bus:
    def __init__(self):
        self.events = []

    def publish(self, name, **payload):
        self.events.append((name, payload))


@pytest.fixture
def store():
    s = ThreadStore()
    s.attach_bus(_Bus())
    return s


def test_open_thread_is_active_with_its_kind_defaults(store):
    thread = store.open(threads.BREAK_OFFER, "Want a break?", now=100.0)
    assert store.active(now=101.0) is thread
    assert thread.expects == "yes_no"
    assert thread.expires_at == 100.0 + THREAD_KINDS[threads.BREAK_OFFER][1]


def test_nothing_active_initially(store):
    assert store.active() is None
    assert store.take() is None


def test_take_consumes_the_thread(store):
    store.open(threads.WEATHER_PLACE, "Weather where?", now=100.0)
    assert store.take(now=101.0).kind == threads.WEATHER_PLACE
    assert store.active(now=101.0) is None


def test_newest_thread_is_the_one_answered(store):
    store.open(threads.BREAK_OFFER, "Want a break?", now=100.0)
    store.open(threads.REMINDER_ACK, "Reminder: stretch.", {"what": "stretch"}, now=101.0)
    assert store.take(now=102.0).kind == threads.REMINDER_ACK
    assert store.take(now=102.0).kind == threads.BREAK_OFFER


def test_asking_the_same_kind_again_replaces_the_old_one(store):
    store.open(threads.REMINDER_ACK, "Reminder: stretch.", {"what": "stretch"}, now=100.0)
    store.open(threads.REMINDER_ACK, "Reminder: water.", {"what": "water"}, now=101.0)
    assert store.take(now=102.0).context == {"what": "water"}
    assert store.take(now=102.0) is None


def test_stale_question_expires_instead_of_swallowing_a_later_tap(store):
    ttl = THREAD_KINDS[threads.WEATHER_PLACE][1]
    store.open(threads.WEATHER_PLACE, "Weather where?", now=100.0)
    assert store.active(now=100.0 + ttl + 1) is None
    assert ("thread_closed", {"thread": threads.WEATHER_PLACE, "outcome": "expired"}) in store._bus.events


def test_open_and_finish_publish_for_the_journal(store):
    thread = store.open(threads.BREAK_OFFER, "Want a break?")
    store.take()
    store.finish(thread, "yes")
    assert store._bus.events == [
        ("thread_opened", {"thread": threads.BREAK_OFFER, "question": "Want a break?"}),
        ("thread_closed", {"thread": threads.BREAK_OFFER, "outcome": "yes"}),
    ]


def test_clear_drops_everything(store):
    store.open(threads.BREAK_OFFER, "Want a break?")
    store.open(threads.PLAN_TODAY, "What are we starting with?")
    store.clear()
    assert store.active() is None


def test_works_without_a_bus():
    s = ThreadStore()
    s.open(threads.BREAK_OFFER, "Want a break?")
    assert s.take().kind == threads.BREAK_OFFER


@pytest.mark.parametrize(
    "text, expected",
    [
        ("yes", True),
        ("Yeah, sure!", True),
        ("okay let's do it", True),
        ("good idea", True),
        ("no", False),
        ("not now", False),
        ("nah I'm good", False),
        ("no thanks, okay", False),
        ("maybe", None),
        ("I'm not sure", None),
        ("what's the weather in Delhi", None),
        ("nobody", None),
        ("later", None),
    ],
)
def test_parse_yes_no(text, expected):
    assert threads.parse_yes_no(text) is expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("later", True),
        ("snooze", True),
        ("in 10 minutes", True),
        ("maybe in 10 minutes", True),
        ("give me 5 minutes", True),
        ("not now", False),
        ("no", False),
        ("yes", False),
    ],
)
def test_parse_later(text, expected):
    assert threads.parse_later(text) is expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("done", "done"),
        ("I did it already", "done"),
        ("yes", "done"),
        ("later", "later"),
        ("not yet", "later"),
        ("snooze", "later"),
        ("in 20 minutes", "later"),
        ("give me ten minutes", "later"),
        ("open chrome", None),
    ],
)
def test_parse_done_or_later(text, expected):
    assert threads.parse_done_or_later(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("never mind", True),
        ("cancel", True),
        ("forget it", True),
        ("cancel my reminder about stretching", False),
        ("Hyderabad", False),
    ],
)
def test_is_cancel(text, expected):
    assert threads.is_cancel(text) is expected


def test_update_active_context_merges_into_matching_thread_and_expires(store):
    store.open(threads.CONFIRM, "Should I open notepad?", {"pending_intent": "OPEN_APP"}, now=100.0)
    assert store.update_active_context(kind=threads.AI_QUESTION, now=101.0, remaining_steps=[{"tool_name": "add_note"}]) is None
    updated = store.update_active_context(
        kind=threads.CONFIRM,
        now=101.0,
        remaining_steps=[{"tool_name": "add_note", "arguments": {"text": "hi"}}],
    )
    assert updated is not None
    assert updated.context["pending_intent"] == "OPEN_APP"
    assert updated.context["remaining_steps"] == [{"tool_name": "add_note", "arguments": {"text": "hi"}}]

    ttl = THREAD_KINDS[threads.CONFIRM][1]
    assert store.update_active_context(kind=threads.CONFIRM, now=100.0 + ttl + 1, extra=1) is None
    assert store.active(now=100.0 + ttl + 1) is None
