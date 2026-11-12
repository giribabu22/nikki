"""Tests for nikki/memory.py -- the Phase 5 memory engine (habit learning)."""
import pytest

from nikki.ai.context import APP_REACTIONS
from nikki.ai.memory import MemoryStore, _DEFAULT_WINDOW_DAYS, _MIN_DISTINCT_DAYS, _MIN_OCCURRENCES, _env_window_days, habit_line


class _FakeBus:
    def __init__(self):
        self.events = []

    def publish(self, event_name, **payload):
        self.events.append((event_name, payload))


def _ts(days_ago: int, hour: int) -> float:
    """A synthetic timestamp `days_ago` days back at the given local hour."""
    from datetime import datetime, timedelta

    dt = datetime.now() - timedelta(days=days_ago)
    return dt.replace(hour=hour, minute=0, second=0, microsecond=0).timestamp()


@pytest.fixture
def store(tmp_path):
    return MemoryStore(
        bus=_FakeBus(),
        path=tmp_path / "events.jsonl",
        habits_path=tmp_path / "habits.json",
        window_days=14,
    )


# -- promotion --------------------------------------------------------------


def test_repeating_pattern_promotes_habit(store):
    for i in range(5):  # 5 days, same app, same hour
        store._append("app_focused", "vs code", _ts(i, 14))
    store.analyze()
    habits = store.habits()
    assert len(habits) == 1
    h = habits[0]
    assert h["event"] == "app_focused"
    assert h["value"] == "vs code"
    assert h["hour"] == 14
    assert h["occurrences"] == 5
    assert h["distinct_days"] == 5


def test_one_off_never_promoted(store):
    store._append("app_focused", "spotify", _ts(0, 14))
    store.analyze()
    assert store.habits() == []


def test_below_minimum_occurrences_not_promoted(store):
    for i in range(_MIN_OCCURRENCES - 1):  # 2 occurrences across 2 days
        store._append("game_win", "", _ts(i * 2, 18))
    store.analyze()
    assert store.habits() == []


def test_single_day_burst_not_a_habit(store):
    # 5 occurrences on ONE day don't clear the distinct-days bar.
    for _ in range(5):
        store._append("tap", "", _ts(0, 9))
    store.analyze()
    assert store.habits() == []


def test_old_events_outside_window_ignored(tmp_path):
    store = MemoryStore(
        bus=_FakeBus(),
        path=tmp_path / "events.jsonl",
        habits_path=tmp_path / "habits.json",
        window_days=14,
    )
    # A habit from 20 days ago (outside the 14-day window) plus 2 recent ones
    # -- only the recent ones count, so no promotion.
    for i in (20, 0, 1):
        store._append("app_focused", "edge", _ts(i, 10))
    store.analyze()
    assert store.habits() == []


# -- prune_old_events (retention) --------------------------------------


def test_prune_old_events_drops_entries_past_the_window(tmp_path):
    store = MemoryStore(
        bus=_FakeBus(),
        path=tmp_path / "events.jsonl",
        habits_path=tmp_path / "habits.json",
        window_days=14,
    )
    store._append("app_focused", "edge", _ts(20, 10))  # outside the window
    store._append("app_focused", "edge", _ts(1, 10))  # inside the window
    removed = store.prune_old_events(now=_ts(0, 12))
    assert removed == 1
    remaining = store.events_since(0.0)
    assert len(remaining) == 1
    assert remaining[0][1] == "edge"


def test_prune_old_events_keeps_everything_within_the_window(tmp_path):
    store = MemoryStore(
        bus=_FakeBus(),
        path=tmp_path / "events.jsonl",
        habits_path=tmp_path / "habits.json",
        window_days=14,
    )
    store._append("tap", "", _ts(1, 10))
    store._append("tap", "", _ts(2, 10))
    removed = store.prune_old_events(now=_ts(0, 12))
    assert removed == 0
    assert len(store.events_since(0.0)) == 2


def test_analyze_prunes_old_events_from_disk_on_its_own_tick(tmp_path):
    # analyze() (the existing 60s worker tick) calls prune_old_events()
    # itself -- no new timer/plumbing needed to get retention.
    store = MemoryStore(
        bus=_FakeBus(),
        path=tmp_path / "events.jsonl",
        habits_path=tmp_path / "habits.json",
        window_days=14,
    )
    store._append("app_focused", "edge", _ts(20, 10))
    store.analyze(now=_ts(0, 12))
    assert store.events_since(0.0) == []


def test_habits_round_trip(tmp_path):
    events = tmp_path / "events.jsonl"
    habits = tmp_path / "habits.json"
    a = MemoryStore(path=events, habits_path=habits, window_days=14)
    for i in range(5):
        a._append("app_focused", "chrome", _ts(i, 10))
    a.analyze()
    assert a.habits()
    b = MemoryStore(path=events, habits_path=habits, window_days=14)  # loads habits.json
    assert b.habits() == a.habits()


def test_corrupt_habits_file_falls_back_empty(tmp_path):
    habits = tmp_path / "habits.json"
    habits.write_text("{not json", encoding="utf-8")
    store = MemoryStore(path=tmp_path / "events.jsonl", habits_path=habits, window_days=14)
    assert store.habits() == []


# -- forget_all (Section 21 gap-fill: "clear habit history") ----------------


def test_forget_all_clears_promoted_habits(store):
    for i in range(5):
        store._append("app_focused", "vs code", _ts(i, 14))
    store.analyze()
    assert store.habits()
    store.forget_all()
    assert store.habits() == []


def test_forget_all_truncates_the_raw_event_log_so_habits_dont_come_back(store):
    for i in range(5):
        store._append("app_focused", "vs code", _ts(i, 14))
    store.analyze()
    assert store.habits()
    store.forget_all()
    store.analyze()  # re-running analyze must NOT re-promote from the old log
    assert store.habits() == []


def test_forget_all_persists_the_cleared_habits(tmp_path):
    events = tmp_path / "events.jsonl"
    habits = tmp_path / "habits.json"
    a = MemoryStore(path=events, habits_path=habits, window_days=14)
    for i in range(5):
        a._append("app_focused", "chrome", _ts(i, 10))
    a.analyze()
    assert a.habits()
    a.forget_all()
    b = MemoryStore(path=events, habits_path=habits, window_days=14)
    assert b.habits() == []


# -- habit_detected firing --------------------------------------------------


def test_habit_detected_fires_on_recurrence_once_per_day(store):
    for i in range(5):
        store._append("app_focused", "vs code", _ts(i, 14))
    store.analyze()
    assert store.habits()
    store._bus.events.clear()
    store._fired_today.clear()

    store.record_event("app_focused", {"app": "vs code"}, ts=_ts(0, 14))
    store.record_event("app_focused", {"app": "vs code"}, ts=_ts(0, 14))  # same day -> deduped
    fired = [e for e in store._bus.events if e[0] == "habit_detected"]
    assert len(fired) == 1
    assert fired[0][1] == {"event": "app_focused", "value": "vs code", "hour": 14}


def test_no_habit_detected_before_promotion(store):
    store.record_event("app_focused", {"app": "vs code"}, ts=_ts(0, 14))  # first occurrence
    assert [e for e in store._bus.events if e[0] == "habit_detected"] == []


def test_analyze_announces_habit_at_its_usual_hour(store):
    for i in range(5):
        store._append("app_focused", "vs code", _ts(i, 14))
    store._bus.events.clear()
    # analyze at a 14:00 'now' -- the routine's usual-hour nudge fires once.
    store.analyze(now=_ts(0, 14))
    fired = [e for e in store._bus.events if e[0] == "habit_detected"]
    assert len(fired) == 1
    assert fired[0][1] == {"event": "app_focused", "value": "vs code", "hour": 14}
    # Same-day re-analysis is deduped.
    store._bus.events.clear()
    store.analyze(now=_ts(0, 14))
    assert [e for e in store._bus.events if e[0] == "habit_detected"] == []


def test_app_focus_without_value_is_skipped(store):
    store.record_event("app_focused", {"app": ""}, ts=_ts(0, 14))
    assert store.events_since(0) == []
    assert [e for e in store._bus.events if e[0] == "habit_detected"] == []


# -- habit lines ------------------------------------------------------------


def test_habit_line_app_reuses_reaction_table():
    vs_code_lines = [line for kws, lines in APP_REACTIONS if "vs code" in kws for line in lines]
    assert habit_line("app_focused", "vs code") in vs_code_lines


def test_habit_line_fallbacks():
    assert habit_line("game_win", "") == "Winning time!"
    assert habit_line("tap", "") == "Tap time!"
    assert habit_line("unknown", "thing") == "Looks like thing time!"


def test_app_habit_line_never_speaks_a_raw_process_name():
    assert habit_line("app_focused", "shellexperiencehost") == "Right on schedule, huh?"
    assert "windowsterminal" not in habit_line("app_focused", "windowsterminal").lower()


# -- window env override ----------------------------------------------------


def test_env_window_days(monkeypatch, tmp_path):
    import nikki.ai.memory as mem

    monkeypatch.setenv("NIKKI_HABIT_WINDOW_DAYS", "3")
    store = MemoryStore(path=tmp_path / "e.jsonl", habits_path=tmp_path / "h.json", window_days=None)
    assert store._window_days == 3
    monkeypatch.setenv("NIKKI_HABIT_WINDOW_DAYS", "not-a-number")
    assert mem._env_window_days() == _DEFAULT_WINDOW_DAYS
    assert _MIN_OCCURRENCES >= 2
    assert _MIN_DISTINCT_DAYS >= 2


def test_music_starting_is_a_learnable_habit_but_stopping_is_not(tmp_path):
    store = MemoryStore(path=tmp_path / "events.jsonl", habits_path=tmp_path / "habits.json")
    store.record_event("music_state", {"playing": False})
    assert store.events_since(0.0) == []
    store.record_event("music_state", {"playing": True})
    assert [(e, v) for e, v, _ in store.events_since(0.0)] == [("music_state", "music")]
    assert habit_line("music_state", "music") == "Music time!"
    assert habit_line("some_event", "") == "Looks like some event time!"  # no raw snake_case spoken aloud
