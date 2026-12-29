"""Tests for Phase 3 Track 3: Accessibility Mode (Calibration Wizard,
Large-Target Mode, documentation, and hands-free browsing exit test)."""
from pathlib import Path

import pytest

from nikki.automation import commands
from nikki.core.bus import EventBus
from nikki.core.state import NikkiState
from nikki.interaction import tts
from nikki.perception import accessibility
from nikki.perception.gestures import GestureController
from nikki.ui.ui_accessibility_wizard import CalibrationWizardModel
from nikki.ui.ui_gaze_calibration import target_radii


@pytest.fixture(autouse=True)
def _isolate_a11y(tmp_path, monkeypatch):
    monkeypatch.setattr(accessibility, "ACCESSIBILITY_FILE", tmp_path / "accessibility.json")


def _disable_tts(monkeypatch):
    spoken = []
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", False)
    monkeypatch.setattr(tts, "_OMNIVOICE_MISSING", "disabled for tests", raising=False)
    monkeypatch.setattr(tts, "_said_listeners", [])
    tts.clear_interrupt()
    orig_notify = tts._notify_said

    def fake_say(text, mood=None, traits=None, body=None, priority=None, intensity=None, **kw):
        if not text:
            return None
        tts.last_said = text
        spoken.append(text)
        orig_notify(text, mood, priority)
        return None

    monkeypatch.setattr(tts, "say", fake_say)
    monkeypatch.setattr(tts, "perform", lambda text, emotion=None, **kw: fake_say(text, mood=emotion, **kw))
    return spoken


def test_accessibility_settings_persist_and_publish_bus_events(tmp_path):
    bus = EventBus()
    events = []
    bus.subscribe("accessibility_changed", lambda **p: events.append(p))

    path = tmp_path / "a11y.json"
    a11y = accessibility.AccessibilitySettings(path)
    a11y.attach_bus(bus)
    assert a11y.enabled is False
    assert a11y.large_target is False
    assert a11y.target_scale == 1.0

    a11y.enable(large_target=True)
    assert a11y.enabled is True
    assert a11y.large_target is True
    assert a11y.target_scale == accessibility.LARGE_TARGET_SCALE

    reloaded = accessibility.AccessibilitySettings(path)
    assert reloaded.enabled is True
    assert reloaded.large_target is True
    assert len(events) == 1 and events[0]["large_target"] is True

    assert accessibility.scale_px(20, True) > accessibility.scale_px(20, False)
    assert accessibility.target_hit_radius_px(True) > accessibility.target_hit_radius_px(False)
    assert accessibility.ui_font_point_size(9, True) > accessibility.ui_font_point_size(9, False)
    assert target_radii(True)[0] > target_radii(False)[0]


def test_gesture_controller_tracks_large_target_mode(tmp_path):
    state = NikkiState()
    gc = GestureController(mouse=object(), state=state)
    assert gc.large_target is False
    gc.set_large_target(True)
    assert gc.large_target is True
    assert gc.telemetry["large_target"] is True


def test_calibration_wizard_walks_through_all_steps_and_saves_state():
    state = NikkiState()
    recentered = []
    tuned = []
    calibrated_started = []
    state.gestures.recenter = lambda: recentered.append(True)
    state.gestures.tune = lambda ch: tuned.append(ch) or f"tuned {ch}"
    state.gestures.start_gaze_calibration = lambda: calibrated_started.append(True)

    wiz = CalibrationWizardModel(state)
    assert wiz.step_name == "welcome"
    assert wiz.can_go_back is False
    wiz.set_large_target(True)

    assert wiz.next_step() == "cursor"
    wiz.recenter_cursor()
    wiz.apply_cursor_preset("steady")
    wiz.record_target_hit()
    assert recentered == [True]
    assert tuned == ["slower", "steadier"]
    assert wiz.data.target_hit is True

    assert wiz.next_step() == "gaze"
    assert wiz.start_gaze_calibration() is False
    wiz.on_gaze_calibration_done(ok=True)
    assert wiz.data.gaze_calibrated is True

    assert wiz.next_step() == "ready"
    assert wiz.is_last_step is True
    snap = wiz.finish()
    assert wiz.data.completed is True
    assert snap["enabled"] is True
    assert snap["large_target"] is True
    assert snap["calibrated_at"] is not None


def test_hands_free_tester_completes_browsing_task_without_mouse(monkeypatch):
    from agent_harness import BASE, open_site

    spoken = _disable_tts(monkeypatch)
    site = open_site(monkeypatch)
    state = NikkiState()

    def say(text):
        commands.handle(text, None, state)

    say("accessibility mode on")
    assert state.accessibility.enabled is True and state.accessibility.large_target is True
    say("open website shop.example.test")
    assert site.driver.page["title"] == "Example Shop"
    say("scroll down")
    say("read this page")
    assert "example shop" in spoken[-1].lower()
    say("click link About us")
    assert site.driver.page["url"] == f"{BASE}/about.html"
    say("go back")
    assert any(command == "back" for command, *_rest in site.driver.actions)


def test_accessibility_mode_is_documented_as_a_named_feature():
    readme = Path("README.md").read_text(encoding="utf-8")
    assert "### Accessibility Mode" in readme
    assert "Calibration Wizard" in readme
    assert "Large-Target Mode" in readme

    voice_sections = dict(commands.HELP_SECTIONS)
    menu_sections = dict(commands.MENU_HELP_SECTIONS)
    assert "Accessibility Mode" in voice_sections
    assert "Accessibility Mode" in menu_sections
