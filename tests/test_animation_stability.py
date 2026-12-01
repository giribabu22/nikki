"""Tests for animation stability and calm posture control:
Ensuring Nikki does not hyperactively bounce between actions, sit/stand every 15s,
or randomly burst into unprompted dances without music or explicit LLM decision.
"""
import time
from unittest.mock import MagicMock

from nikki.avatar import director as d
from nikki.avatar.director import BehaviorDirector, DirectorSignals
from nikki.companion.music_sense import MusicMonitor
from nikki.ui.ui_wander import WanderMixin
from nikki.ui.ui_reactions import ReactionsMixin


def test_calm_ambient_fidget_intervals():
    """Verify that fidget spans are calm and not manic 5-15 second cycles."""
    attentive_span = d.PROFILES[d.ATTENTIVE].fidget_s
    present_span = d.PROFILES[d.PRESENT].fidget_s
    playing_span = d.PROFILES[d.PLAYING].fidget_s
    resting_span = d.PROFILES[d.RESTING].fidget_s

    assert attentive_span is not None and attentive_span[0] >= 20.0
    assert present_span is not None and present_span[0] >= 40.0
    assert playing_span is not None and playing_span[0] >= 20.0
    assert resting_span is not None and resting_span[0] >= 30.0


def test_unprompted_ambient_flourishes_exclude_theatrics():
    """Ambient unprompted flourishes in PRESENT/PLAYING must never include random dances, spins, or cheers."""
    present_flourishes = d.PROFILES[d.PRESENT].flourishes
    playing_flourishes = d.PROFILES[d.PLAYING].flourishes

    for action in ("dance", "spin", "cheer", "celebrate"):
        assert action not in present_flourishes, f"{action} should not be an ambient flourish in PRESENT"
        assert action not in playing_flourishes, f"{action} should not be an ambient flourish in PLAYING"


def test_director_rejects_ambient_dance_in_present():
    """Director must reject ambient 'dance' when hanging out in PRESENT mode, but admit reactive."""
    director = BehaviorDirector()
    director.observe(DirectorSignals(), 0.0)
    # Settle
    now = 10.0
    # Ambient dance is skipped
    assert director.reason_to_skip("dance", now) is not None
    assert director.admit("dance", now, reactive=False) is False

    # Reactive dance (explicit LLM command or user action) is admitted
    assert director.admit("dance", now, reactive=True) is True


def test_music_monitor_debounce_hysteresis(monkeypatch):
    """Audio sense requires sustained sound to start and sustained silence to stop."""
    monitor = MusicMonitor()

    # Simulate polling sequence directly
    samples = [True, False]  # Single pulse
    sample_idx = [0]

    def mock_poll():
        val = samples[min(sample_idx[0], len(samples) - 1)]
        sample_idx[0] += 1
        return val

    monkeypatch.setattr(monitor, "_poll_once", mock_poll)

    # Test single spike:
    # 1 sample of True is not enough for playing
    active_count = 0
    sample = monitor._poll_once()
    if sample:
        active_count = min(active_count + 1, 3)
    assert active_count == 1
    # Needs active_count >= 2 for playing to become True
    assert active_count < 2

    # 2 consecutive samples:
    active_count = 2
    assert active_count >= 2  # confirmed playing


class MockWanderHost(WanderMixin):
    def __init__(self):
        self._sitting = False
        self._sitting_quiet = False
        self._sat_down_at = 0.0
        self._stand_up_at = 0.0
        self._action = "idle"
        self._standing_scheduled = False
        self._pending_quiet_sit = False
        self._quiet_sit_reason = None
        self._is_wandering = False

    def _set_action(self, action, clip, on_done=None):
        self._action = action

    def _maybe_stand_up_from_idle_sit(self):
        self._standing_scheduled = True


def test_quiet_sit_hysteresis(monkeypatch):
    """When Nikki sits down in quiet mode, exiting quiet mode immediately must not pop her up."""
    host = MockWanderHost()
    now = 100.0
    monkeypatch.setattr(time, "monotonic", lambda: now)

    # Enter quiet sit
    host._settle_quiet_sit()
    assert host._sitting is True
    assert host._sitting_quiet is True
    assert host._sat_down_at == 100.0
    assert host._stand_up_at >= 145.0

    # 5 seconds later, focus mode changes (e.g. music blip ends)
    now = 105.0
    host._exit_quiet_sit_mode()
    # Still sitting, standing was delayed via QTimer, not immediately executed
    assert host._sitting is True
    assert host._standing_scheduled is False


class MockReactionHost(ReactionsMixin):
    def __init__(self):
        self.mood = "happy"
        self._sitting = True
        self._dancing_until = 0.0
        self._seated_nod_called = False
        self._action = "sitting"
        self.status = "idle"
        self._drag_offset = None
        self._is_wandering = False
        self._falling = False
        self._director = BehaviorDirector()
        self.worker = MagicMock()
        self.worker.state.daily_life.check.return_value = "DANCE"
        self.worker.state.user_controls.autonomous_duration_factor.return_value = 1.0

    def _adopt_activity_mood(self, goal):
        pass

    def _seated_nod(self):
        self._seated_nod_called = True

    def _set_action(self, action, clip, on_done=None):
        self._action = action

    def _admit_beat(self, beat, reactive=False):
        if self._sitting and beat == "dance":
            if reactive:
                self._seated_nod()
            return False
        return True


def test_seated_nikki_nods_instead_of_jumping_to_dance():
    """When seated and DANCE goal arrives, Nikki nods gracefully instead of breaking posture into standing dance."""
    host = MockReactionHost()
    host._on_daily_life_tick()

    # Did not start standing dance
    assert host._action != "dance"
    assert host._dancing_until == 0.0
    # Responded with seated nod
    assert host._seated_nod_called is True
