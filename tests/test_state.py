"""Tests for nikki/state.py -- the unified NikkiState object (Phase 0 audit
gap: this store previously had no direct test coverage).

Note: NikkiState() uses default store paths (data/affection.json, ...).
Personality is the one store that saves on first construction (its "persist
the birth chart at first run" intent), so constructing a NikkiState here
writes data/personality.json -- harmless, the file is gitignored and the
chart is random anyway."""
import pytest

from nikki.automation import commands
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
    # Phase 2: the immutable birth chart is part of the single state object.
    assert isinstance(state.personality, Personality)
    assert isinstance(state.appearance, Appearance)
    # Phase 3: the recent-event context for the mood engine's second pass
    # (named recent_events so it can't be confused with Phase 4's
    # DesktopContext, which lives on BrowserWorker, not in state).
    assert isinstance(state.recent_events, RecentEvents)
    # Phase 5: the memory engine (event log + learned habits) lives here too.
    assert isinstance(state.memory, MemoryStore)
    # Phase 7: the daily routine scheduler (hour-bucket transitions).
    assert isinstance(state.routine, RoutineScheduler)
    # Daily-help: the break-nudge tracker and the once-a-day announcer.
    assert isinstance(state.session, SessionTracker)
    assert isinstance(state.daily_announcer, DailyAnnouncer)
    # EMO-style additions: laptop-uptime watcher, guard mode, focus mode.
    assert isinstance(state.uptime_watcher, LaptopUptimeWatcher)
    assert state.guard_mode is False
    assert state.focus_until is None


def test_session_interval_scales_with_helpful_trait():
    # Helpful pets suggest a break sooner: the configured interval scales
    # down toward half at max Helpful (personality.py's previously-reserved
    # trait, wired to this exact knob) -- never longer than the configured
    # default, never less than half of it.
    state = NikkiState()
    factor = state.personality.helpful_break_interval_factor()
    assert state.session._interval_min == pytest.approx(BREAK_INTERVAL_MIN * factor)
    assert BREAK_INTERVAL_MIN * 0.5 <= state.session._interval_min <= BREAK_INTERVAL_MIN


def test_state_bus_starts_unattached():
    state = NikkiState()
    assert state.bus is None
    assert state.on_quit is None


def test_commands_state_is_nikki_state_alias():
    # Phase 0 ported commands.State onto state.NikkiState; the alias must
    # stay in place so existing call sites importing State keep working.
    assert commands.State is NikkiState
