"""Tests for Phase 3 Track 3: Accessibility Mode (Calibration Wizard,
Large-Target Mode, documentation, and hands-free browsing exit test)."""
from pathlib import Path

import pytest

from nikki.automation import commands, web_actions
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
    monkeypatch.setattr(web_actions, "_browse_page", None)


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


class _FakeLocator:
    def __init__(self, page, label):
        self._page = page
        self._label = label

    @property
    def first(self):
        return self

    def click(self, timeout=5000):
        self._page.clicks.append(self._label)
        self._page._title = f"{self._label} - Article"
        self._page._url = f"https://en.wikipedia.org/wiki/{self._label.replace(' ', '_')}"
        self._page._history.append(self._page._url)


class _FakePage:
    def __init__(self):
        self._closed = False
        self._url = ""
        self._title = "Blank"
        self._history = []
        self.styles = []
        self.scrolls = []
        self.clicks = []
        self._links = [{"label": "Python (programming language)"}, {"label": "History"}, {"label": "Help"}]

    def is_closed(self):
        return self._closed

    def goto(self, url):
        self._url = url
        self._title = "Wikipedia" if "wikipedia" in url else "Search Results"
        self._history.append(url)

    def title(self):
        return self._title

    def add_style_tag(self, content=""):
        self.styles.append(content)

    def evaluate(self, script, *args):
        if "scrollBy" in script or "scrollTo" in script:
            self.scrolls.append(script)
            return None
        return list(self._links)

    def get_by_text(self, label, exact=False):
        return _FakeLocator(self, label)

    def go_back(self):
        if len(self._history) > 1:
            self._history.pop()
            self._url = self._history[-1]
            self._title = "Wikipedia"

    def go_forward(self):
        self.scrolls.append("forward")


class _FakeBrowser:
    def __init__(self):
        self.page = _FakePage()
        self.context = type("Ctx", (), {"pages": [self.page]})()

    def new_page(self, url=None):
        if url:
            self.page.goto(url)
        return self.page


# -- Settings, persistence, and Large-Target Mode ----------------------------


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


# -- Calibration Wizard ------------------------------------------------------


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
    # Not running camera -> helpful fallback message instead of crashing.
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


# -- Exit test: hands-free browsing task -------------------------------------


def test_hands_free_tester_completes_browsing_task_without_mouse(monkeypatch):
    spoken = _disable_tts(monkeypatch)
    browser = _FakeBrowser()
    state = NikkiState()

    commands.handle("accessibility mode on", browser=browser, state=state)
    assert state.accessibility.enabled is True
    assert state.accessibility.large_target is True

    commands.handle("open website wikipedia.org", browser=browser, state=state)
    assert browser.page._url == "https://wikipedia.org"
    assert browser.page.styles  # Large-Target CSS injected

    commands.handle("scroll down", browser=browser, state=state)
    assert any("scrollBy(0, 500)" in s for s in browser.page.scrolls)

    commands.handle("read this page", browser=browser, state=state)
    assert "wikipedia" in spoken[-1].lower()
    assert "python" in spoken[-1].lower()

    commands.handle("click link Python", browser=browser, state=state)
    assert browser.page.clicks == ["Python (programming language)"]
    assert "Python" in browser.page._title

    commands.handle("go back", browser=browser, state=state)
    assert browser.page._url == "https://wikipedia.org"


def test_accessibility_mode_is_documented_as_a_named_feature():
    readme = Path("README.md").read_text(encoding="utf-8")
    assert "### Accessibility Mode" in readme
    assert "Calibration Wizard" in readme
    assert "Large-Target Mode" in readme

    voice_sections = dict(commands.HELP_SECTIONS)
    menu_sections = dict(commands.MENU_HELP_SECTIONS)
    assert "Accessibility Mode" in voice_sections
    assert "Accessibility Mode" in menu_sections
