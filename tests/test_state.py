"""Tests for nikki/core/state.py -- the unified NikkiState object (Phase 0 audit
gap: this store previously had no direct test coverage).

Note: NikkiState() uses default store paths (data/affection.json, ...).
Personality is the one store that saves on first construction (its "persist
the birth chart at first run" intent), so constructing a NikkiState here
writes data/personality.json -- harmless, the file is gitignored and the
chart is random anyway."""
import pytest

from nikki.core.config import BREAK_INTERVAL_MIN
from nikki.companion.daily import DailyAnnouncer, LaptopUptimeWatcher, SessionTracker
from nikki.avatar.appearance import Appearance
from nikki.ai.memory import MemoryStore
from nikki.ai.mood_weighting import RecentEvents
from nikki.ai.needs import Needs
from nikki.ai.personality import Personality
from nikki.ai.routine import RoutineScheduler
from nikki.core.state import NikkiState


def test_state_holds_all_stores():
    state = NikkiState()
    assert state.muted is False
    assert state.gestures is not None
    assert state.affection is not None
    assert state.reminders is not None
    assert isinstance(state.needs, Needs)
    assert isinstance(state.personality, Personality)
    assert isinstance(state.appearance, Appearance)
    assert isinstance(state.recent_events, RecentEvents)
    assert isinstance(state.memory, MemoryStore)
    assert isinstance(state.routine, RoutineScheduler)
    assert isinstance(state.session, SessionTracker)
    assert isinstance(state.daily_announcer, DailyAnnouncer)
    assert isinstance(state.uptime_watcher, LaptopUptimeWatcher)
    assert state.guard_mode is False
    assert state.focus_until is None


def test_session_interval_scales_with_helpful_trait():
    state = NikkiState()
    factor = state.personality.helpful_break_interval_factor()
    assert state.session._interval_min == pytest.approx(BREAK_INTERVAL_MIN * factor)
    assert BREAK_INTERVAL_MIN * 0.5 <= state.session._interval_min <= BREAK_INTERVAL_MIN


def test_state_bus_starts_unattached():
    state = NikkiState()
    assert state.bus is None
    assert state.on_quit is None


def test_a_turn_dropped_from_the_live_window_becomes_an_episodic_memory():
    """Phase 2: the conversation.jsonl window is wired to episodic_memory,
    so a topic that falls out of the 40-turn window still surfaces in
    llm.py's build_context() talked_about, instead of vanishing with no
    trace (see nikki/ai/conversation.py's on_turn_dropped)."""
    from nikki.ai.conversation import _MAX_TURNS

    state = NikkiState()
    marker = f"the gold dragon quest {id(state)}"
    for i in range(_MAX_TURNS + 1):
        state.conversation.add_user(f"{marker} turn {i}")

    entries = state.episodic_memory.entries_since(86400)
    conversation_entries = [e for e in entries if e["kind"] == "conversation" and marker in e["content"]]
    assert len(conversation_entries) == 1
    assert conversation_entries[0]["content"] == f"{marker} turn 0"
