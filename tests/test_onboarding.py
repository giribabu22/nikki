from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from nikki.core import permissions, windows_privacy
from nikki.core.env_file import read_env
from nikki.ui import ui_onboarding
from nikki.ui.ui_onboarding import OnboardingWizard


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(permissions, "PERMISSIONS_FILE", tmp_path / "permissions.json")
    monkeypatch.setattr(permissions, "_cache", None)
    monkeypatch.setattr(ui_onboarding, "ONBOARDING_MARKER", tmp_path / "onboarding_done.json")
    monkeypatch.setattr(windows_privacy, "status", lambda *_a: windows_privacy.ALLOWED)
    for key in ("NIKKI_MIC", "NIKKI_SPEAKER", "NIKKI_OPEN_APP"):
        monkeypatch.delenv(key, raising=False)
    return tmp_path


def _app():
    return QApplication.instance() or QApplication([])


def test_fresh_install_needs_onboarding(isolated):
    assert ui_onboarding.needs_onboarding(isolated / "onboarding_done.json", isolated / "setup_done.json")


def test_existing_user_is_not_sent_through_it_again(isolated):
    permissions.mark_prompted()
    (isolated / "setup_done.json").write_text("{}")
    assert not ui_onboarding.needs_onboarding(isolated / "onboarding_done.json", isolated / "setup_done.json")


def test_done_marker_stops_onboarding(isolated):
    ui_onboarding.mark_onboarded(isolated / "onboarding_done.json")
    assert not ui_onboarding.needs_onboarding(isolated / "onboarding_done.json", isolated / "setup_done.json")


def test_finish_saves_permissions_devices_and_hub_choice(isolated):
    env = isolated / ".env"
    ui_onboarding.finish(
        {
            "permissions": {"camera_access": True, "browser_tabs": False},
            "mic": "Headset Mic",
            "speaker": "",
            "open_hub_on_start": True,
        },
        env_path=env, template=isolated / "missing.example", marker=isolated / "onboarding_done.json",
    )
    values = read_env(env)
    assert values["NIKKI_MIC"] == "Headset Mic"
    assert values["NIKKI_SPEAKER"] == ""
    assert values["NIKKI_OPEN_APP"] == "true"
    assert permissions.is_granted("camera_access")
    assert not permissions.is_granted("browser_tabs")
    assert permissions.has_been_prompted()
    assert (isolated / "onboarding_done.json").exists()


def test_mic_popup_answer_is_applied_immediately(isolated, monkeypatch):
    _app()
    from nikki.interaction import stt

    monkeypatch.setattr(stt, "list_microphones", lambda: [(3, "USB Mic")])
    asked = []
    wiz = OnboardingWizard(ask=lambda _p, title, *_r: asked.append(title) or False)
    wiz._go(1)
    assert asked and "microphone" in asked[0]
    assert not permissions.is_granted("mic_access")
    assert not wiz._mic_test_btn.isEnabled()
    wiz._go(2)
    wiz._go(1)
    assert len(asked) == 1
    wiz.deleteLater()


def test_onboarding_is_four_pages_and_never_asks_for_the_camera(isolated, monkeypatch):
    _app()
    from nikki.interaction import stt

    monkeypatch.setattr(stt, "list_microphones", lambda: [])
    asked = []
    wiz = OnboardingWizard(ask=lambda _p, title, *_r: asked.append(title) or True)
    assert wiz._stack.count() == 4 == len(wiz.PAGE_TITLES)
    for index in range(4):
        wiz._go(index)
    assert not any("camera" in title for title in asked)
    assert not permissions.is_granted("camera_access")
    assert "Finish" in wiz._next_btn.text()
    wiz.deleteLater()


def test_low_ram_pc_is_steered_to_a_cloud_brain(isolated, monkeypatch):
    _app()
    from nikki.core import resources

    monkeypatch.setattr(resources, "tiny_machine", lambda: True)
    monkeypatch.setattr(resources, "total_ram_gb", lambda: 2.0)
    wiz = OnboardingWizard(ask=lambda *_a: False)
    wiz._on_brain_checked(ui_onboarding.BRAIN_NONE, "basic mode")
    assert wiz._ollama_get_btn.isHidden()
    wiz.deleteLater()


def test_collect_includes_access_toggles_and_popup_answers(isolated, monkeypatch):
    _app()
    from nikki.interaction import stt

    monkeypatch.setattr(stt, "list_microphones", lambda: [(3, "USB Mic")])
    wiz = OnboardingWizard(ask=lambda *_a: True)
    wiz._go(1)
    wiz._mic_combo.setCurrentIndex(wiz._mic_combo.findData("USB Mic"))
    wiz._go(3)
    wiz._access_boxes["screen_inspection"].setChecked(False)
    choices = wiz.collect()
    assert choices["mic"] == "USB Mic"
    assert "speaker" not in choices
    assert "camera_access" not in choices["permissions"]
    assert choices["permissions"]["mic_access"] is True
    assert choices["permissions"]["screen_inspection"] is False
    wiz.deleteLater()


def test_skip_marks_onboarding_done(isolated):
    _app()
    wiz = OnboardingWizard(ask=lambda *_a: False)
    wiz._on_skip()
    assert ui_onboarding.ONBOARDING_MARKER.exists()
    assert permissions.has_been_prompted()


def test_brain_state_reports_basic_mode_when_nothing_is_connected(monkeypatch):
    from nikki.ai import llm, local_brain, ollama_manager

    monkeypatch.setattr(local_brain, "enabled", lambda: False)
    monkeypatch.setenv("NIKKI_LLM_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.setattr(ollama_manager, "is_running", lambda *_a: False)
    monkeypatch.setattr(ollama_manager, "is_installed", lambda: False)
    state, line = ui_onboarding.brain_state()
    assert state == ui_onboarding.BRAIN_NONE
    assert "basic mode" in line

    monkeypatch.setattr(ollama_manager, "is_installed", lambda: True)
    assert ui_onboarding.brain_state()[0] == ui_onboarding.BRAIN_INSTALLED_OFF

    monkeypatch.setattr(ollama_manager, "is_running", lambda *_a: True)
    assert ui_onboarding.brain_state()[0] == ui_onboarding.BRAIN_READY

    monkeypatch.setenv("NIKKI_LLM_BASE_URL", "https://api.example.com/v1")
    monkeypatch.setattr(llm, "available", lambda: False)
    assert ui_onboarding.brain_state()[0] == ui_onboarding.BRAIN_NONE


def test_speaker_selection_by_name(monkeypatch):
    from nikki.interaction import tts

    class FakeDefault:
        def __init__(self):
            self.device = [1, 3]
            self.reset_called = False

        def reset(self):
            self.reset_called = True

    class FakeSd:
        default = FakeDefault()

        @staticmethod
        def query_devices():
            return [
                {"name": "Mic", "max_output_channels": 0},
                {"name": "Speakers (Realtek)", "max_output_channels": 2},
                {"name": "Headphones (USB)", "max_output_channels": 2},
            ]

    monkeypatch.setattr(tts, "sd", FakeSd)
    assert tts.list_speakers() == [(1, "Speakers (Realtek)"), (2, "Headphones (USB)")]
    assert tts.set_output_device("headphones")
    assert FakeSd.default.device[1] == 2
    assert not tts.set_output_device("nothing like this")
    assert tts.set_output_device(None)
    assert FakeSd.default.reset_called
