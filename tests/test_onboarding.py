from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from nikki.core import permissions, setup_downloads, windows_privacy
from nikki.core.env_file import read_env
from nikki.interaction import stt
from nikki.ui import ui_onboarding, ui_setup, ui_step_aside
from nikki.ui.ui_onboarding import OnboardingWizard


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(permissions, "PERMISSIONS_FILE", tmp_path / "permissions.json")
    monkeypatch.setattr(permissions, "_cache", None)
    monkeypatch.setattr(ui_onboarding, "ONBOARDING_MARKER", tmp_path / "onboarding_done.json")
    monkeypatch.setattr(ui_setup, "SETUP_MARKER", tmp_path / "setup_done.json")
    monkeypatch.setattr(windows_privacy, "status", lambda *_a: windows_privacy.ALLOWED)
    monkeypatch.setattr(stt, "list_microphones", lambda: [(3, "USB Mic")])
    monkeypatch.setattr(QMessageBox, "exec", lambda *_a: pytest.fail("setup must not open a pop-up"))
    for key in ("NIKKI_MIC", "NIKKI_SPEAKER", "NIKKI_OPEN_APP", "NIKKI_OWNER_NAME", "NIKKI_HOME_LOCATION"):
        monkeypatch.setenv(key, "")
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


class FakeDownloads:
    def __init__(self):
        self.progress, self.started, self.paused = {}, [], 0

    def snapshot(self):
        return dict(self.progress)

    def busy(self):
        return any(p.status in setup_downloads.ACTIVE for p in self.progress.values())

    def start(self, keys):
        self.started.append(list(keys))
        for key in keys:
            self.progress[key] = setup_downloads.Progress(setup_downloads.WAITING)

    def pause(self):
        self.paused += 1


ITEMS = [
    setup_downloads.Item("voice", "Nikki's voice", "Natural.", 338, True),
    setup_downloads.Item("memory", "Better memory", "Finds things.", 91, True),
    setup_downloads.Item("camera", "Camera support", "Preview.", 46, False),
]


@pytest.fixture
def wizard(isolated):
    _app()
    made = []

    def make(**kwargs):
        wiz = OnboardingWizard(downloads=kwargs.pop("downloads", FakeDownloads()), **kwargs)
        wiz._catalog_asked = True
        made.append(wiz)
        return wiz

    yield make
    for wiz in made:
        wiz.deleteLater()


def test_every_step_opens_without_a_popup_and_asks_for_every_permission(wizard):
    wiz = wizard()
    for index in range(wiz._stack.count()):
        wiz._go(index)
    assert wiz._stack.count() == 5 == len(wiz.PAGE_TITLES)
    assert set(wiz._access_boxes) == set(permissions.DEFAULT_PERMISSIONS)
    assert wiz._next_btn.text() == "Finish"


def test_sensitive_permissions_start_off_and_recommended_never_turns_them_on(wizard):
    wiz = wizard()
    wiz._set_access(ui_onboarding.RECOMMENDED_KEYS)
    on = {key for key, box in wiz._access_boxes.items() if box.isChecked()}
    assert on == permissions.ESSENTIAL_PERMISSIONS
    assert not on & {"camera_access", "screen_inspection", "comms_send", "browser_agent", "network_lookup"}


def test_leaving_the_permissions_step_saves_it_so_the_mic_test_can_run(wizard):
    wiz = wizard()
    wiz._go(wiz.PERMISSIONS)
    wiz._access_boxes["mic_access"].setChecked(False)
    wiz._go(wiz.MICROPHONE)
    assert not permissions.is_granted("mic_access")
    assert not wiz._mic_off.isHidden() and not wiz._mic_test_btn.isEnabled()
    wiz._mic_allow_btn.click()
    assert permissions.is_granted("mic_access")
    assert wiz._mic_off.isHidden() and wiz._mic_test_btn.isEnabled()


def test_finish_saves_everything_and_no_second_form_follows(wizard, isolated):
    from nikki.core import keystore

    remembered = {}

    class Memory:
        def remember(self, key, value):
            remembered[key] = value

    wiz = wizard(memory=Memory())
    wiz._name_edit.setText("Asha")
    wiz._city_edit.setText("Pune")
    wiz._go(wiz.MICROPHONE)
    wiz._mic_combo.setCurrentIndex(wiz._mic_combo.findData("USB Mic"))
    wiz._access_boxes["screen_inspection"].setChecked(True)
    wiz._go(wiz.READY)
    wiz._on_next()
    values = read_env(keystore.ENV_PATH)
    assert values["NIKKI_OWNER_NAME"] == "Asha" and values["NIKKI_HOME_LOCATION"] == "Pune"
    assert values["NIKKI_MIC"] == "USB Mic"
    assert remembered == {"name": "Asha", "lives_in": "Pune"}
    assert permissions.is_granted("screen_inspection")
    assert ui_onboarding.ONBOARDING_MARKER.exists() and not ui_setup.needs_setup(ui_setup.SETUP_MARKER)


def test_an_empty_name_leaves_the_saved_one_alone(isolated):
    env = isolated / ".env"
    env.write_text("NIKKI_OWNER_NAME=prem\n", encoding="utf-8")
    ui_onboarding.finish({"name": " "}, env_path=env, marker=isolated / "m.json")
    assert read_env(env)["NIKKI_OWNER_NAME"] == "prem"


def test_skip_marks_setup_done_and_escape_does_not_close_it(wizard):
    wiz = wizard()
    wiz.show()
    QTest.keyClick(wiz, Qt.Key_Escape)
    assert wiz.isVisible() and not ui_onboarding.ONBOARDING_MARKER.exists()
    wiz._skip_btn.click()
    assert not wiz.isVisible()
    assert ui_onboarding.ONBOARDING_MARKER.exists() and permissions.has_been_prompted()
    assert not ui_setup.needs_setup(ui_setup.SETUP_MARKER)


def test_setup_is_not_modal_so_nikki_can_still_be_dragged(isolated):
    _app()
    closed = []
    wiz = ui_onboarding.open_wizard(on_closed=lambda: closed.append(1))
    assert not wiz.isModal() and QApplication.activeModalWidget() is None
    assert ui_step_aside.front_window() is wiz
    assert ui_onboarding.open_wizard() is wiz
    wiz.reject()
    assert closed == [1] and ui_onboarding._wizard is None


def test_downloads_step_starts_what_is_chosen_and_then_lets_you_go_on(wizard):
    downloads = FakeDownloads()
    wiz = wizard(downloads=downloads)
    wiz._go(wiz.DOWNLOADS)
    wiz._show_catalog(ITEMS, {"voice": False, "memory": True, "camera": False})
    assert wiz._download_rows["memory"].chip.text() == "Installed"
    assert wiz._next_btn.text() == "Download 338 MB"
    wiz._on_next()
    assert downloads.started == [["voice"]] and wiz._stack.currentIndex() == wiz.DOWNLOADS
    assert wiz._next_btn.text() == "Continue"
    wiz._on_next()
    assert wiz._stack.currentIndex() == wiz.READY
    assert not wiz._ready_downloads.isHidden()


def test_a_row_shows_only_the_bytes_that_arrived(wizard):
    downloads = FakeDownloads()
    wiz = wizard(downloads=downloads)
    wiz._show_catalog(ITEMS, {})
    row = wiz._download_rows["voice"]
    downloads.progress["voice"] = setup_downloads.Progress(setup_downloads.DOWNLOADING, 85_000_000, 340_000_000, 5e6)
    wiz._refresh_live()
    assert row.chip.text() == "25%" and row.bar.value() == 25
    assert row.detail.text() == "85 MB of 340 MB · 5 MB/s · less than a minute left"
    downloads.progress["voice"] = setup_downloads.Progress(setup_downloads.ERROR, 85_000_000, 340_000_000, 0, "No internet.")
    wiz._refresh_live()
    assert row.detail.text() == "No internet." and row.chip.text() == "Didn't finish" and not row.retry.isHidden()
    row.retry.click()
    assert downloads.started == [["voice"]]


def test_brain_state_reports_basic_mode_when_nothing_is_connected(monkeypatch):
    from nikki.ai import llm, local_brain, ollama_client

    monkeypatch.setattr(local_brain, "enabled", lambda: False)
    monkeypatch.setenv("NIKKI_LLM_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.setattr(ollama_client, "is_running", lambda *_a: False)
    state, line = ui_onboarding.brain_state()
    assert state == ui_onboarding.BRAIN_NONE
    assert "basic mode" in line

    monkeypatch.setattr(ollama_client, "is_running", lambda *_a: True)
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
