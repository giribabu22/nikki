"""Phase 7 live tests for M9 UI automation (docs/NIKKI_UI_AUTOMATION_PLAN.md),
against real windows -- but only disposable ones this file opens itself:
tests/fixtures/ui_test_form.ps1 (a Windows Forms window run by PowerShell)
and a File Explorer window on a temp folder. Never the user's Notepad or VS
Code.

Skipped unless NIKKI_UI_LIVE_TESTS=1 (windows pop up and take focus):
    NIKKI_UI_LIVE_TESTS=1 pytest tests/test_ui_live.py
"""
import os
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("NIKKI_UI_LIVE_TESTS") != "1" or os.name != "nt",
    reason="live UI tests: set NIKKI_UI_LIVE_TESTS=1 on Windows",
)

FORM_SCRIPT = Path(__file__).parent / "fixtures" / "ui_test_form.ps1"
FORM_TITLE = "Nikki Test Form"


@pytest.fixture(autouse=True)
def _allow_test_apps(monkeypatch):
    monkeypatch.setenv("NIKKI_UI_APPS", "powershell,explorer")
    monkeypatch.setenv("NIKKI_UI_AUTOMATION", "true")


def _wait_for(find, timeout=15.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        found = find()
        if found:
            return found
        time.sleep(0.25)
    raise AssertionError("window never appeared")


def _title(win):
    from nikki.perception import win32_windows

    info = win32_windows.window_info(win.hwnd)
    return info.title if info else None


@pytest.fixture
def form():
    from nikki.perception import win32_windows

    proc = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-STA",
                             "-WindowStyle", "Hidden", "-File", str(FORM_SCRIPT)])
    try:
        win = _wait_for(lambda: next((w for w in win32_windows.find_windows(FORM_TITLE.lower())
                                      if w.pid == proc.pid), None))
        time.sleep(0.5)
        yield SimpleNamespace(win=win, proc=proc)
    finally:
        proc.kill()


@pytest.fixture
def explorer(tmp_path):
    import uiautomation as auto

    from nikki.perception import win32_windows

    folder = tmp_path / "nikki_live_dir"
    (folder / "sub_a").mkdir(parents=True)
    (folder / "file_b.txt").write_text("x", encoding="utf-8")
    before = {w.hwnd for w in win32_windows.list_windows()}
    subprocess.Popen(["explorer.exe", str(folder)])
    win = _wait_for(lambda: next((w for w in win32_windows.find_windows("nikki_live_dir")
                                  if w.hwnd not in before), None))
    time.sleep(1.0)
    try:
        yield win
    finally:
        if win32_windows.window_info(win.hwnd) is not None:  # close only the window we opened
            auto.ControlFromHandle(win.hwnd).GetWindowPattern().Close()


# -- Discovery -------------------------------------------------------------------


def test_lists_the_forms_controls_and_spots_the_password_field(form):
    from nikki.automation import ui_automation as ui

    res = ui.list_controls(form.win)
    controls = {c["name"]: c for c in res.data["controls"]}
    assert {"Notes", "Password", "Status", "Apply", "Delete everything", "Hang"} <= controls.keys()
    assert controls["Password"]["is_password"] and not controls["Notes"]["is_password"]


# -- Typing and reading ----------------------------------------------------------


def test_type_verify_refuse_overwrite_then_replace(form):
    from nikki.automation import ui_automation as ui

    first = ui.type_into_control(form.win, "notes", "hello from the live test")
    assert first.ok and first.verified
    assert ui.read_control(form.win, "notes").data["value"] == "hello from the live test"
    again = ui.type_into_control(form.win, "notes", "overwrite?")
    assert not again.ok and again.data["error"] == "has_text"
    assert ui.read_control(form.win, "notes").data["value"] == "hello from the live test"
    replaced = ui.type_into_control(form.win, "notes", "replaced", replace=True)
    assert replaced.ok and replaced.verified


def test_password_field_is_never_typed_into_or_read(form):
    from nikki.automation import ui_automation as ui

    assert ui.type_into_control(form.win, "password", "hunter2").data["error"] == "password"
    assert ui.read_control(form.win, "password").data["error"] == "password"


def test_read_only_field_is_read_but_not_typed_into(form):
    from nikki.automation import ui_automation as ui

    assert ui.read_control(form.win, "status").data["value"] == "ready"
    assert ui.type_into_control(form.win, "status", "x", replace=True).data["error"] == "read_only"


# -- Clicking ----------------------------------------------------------------------


def test_click_is_verified_against_the_real_window(form):
    from nikki.automation import ui_automation as ui

    res = ui.click_control(form.win, "apply")
    assert res.ok and res.verified
    assert _title(form.win) == "Nikki Test Form - applied"


def test_click_with_no_effect_is_not_called_verified(form):
    from nikki.automation import ui_automation as ui

    res = ui.click_control(form.win, "do nothing")
    assert res.ok and not res.verified


def test_ambiguous_name_clicks_nothing(form):
    from nikki.automation import ui_automation as ui

    res = ui.click_control(form.win, "option")
    assert not res.ok and res.data["error"] == "ambiguous"
    assert _title(form.win) == FORM_TITLE


def test_destructive_button_needs_permission_and_its_exact_name(form):
    from nikki.automation import ui_automation as ui

    assert ui.click_control(form.win, "delete everything").data["error"] == "destructive"
    assert ui.click_control(form.win, "delete everythin", allow_destructive=True).data["error"] == "destructive"
    assert _title(form.win) == FORM_TITLE
    assert ui.click_control(form.win, "delete everything", allow_destructive=True).verified
    assert _title(form.win) == "Nikki Test Form - deleted"


@pytest.mark.parametrize("caption", ["close", "minimise", "maximise"])
def test_title_bar_buttons_are_refused(form, caption):
    from nikki.automation import ui_automation as ui

    assert ui.click_control(form.win, caption).data["error"] == "window_chrome"
    assert _title(form.win) == FORM_TITLE


# -- Reliability -------------------------------------------------------------------


def test_hung_app_times_out_keeps_other_threads_running_and_recovers(form, explorer, monkeypatch):
    from nikki.automation import ui_automation as ui

    monkeypatch.setattr(ui, "ACTION_TIMEOUT_S", 3.0)
    monkeypatch.setattr(ui, "READ_TIMEOUT_S", 3.0)
    ticks = []
    stop = threading.Event()

    def ticker():  # stands in for the Qt thread: must keep running throughout
        while not stop.is_set():
            ticks.append(time.monotonic())
            time.sleep(0.05)

    threading.Thread(target=ticker, daemon=True).start()
    started = time.monotonic()
    hung = ui.click_control(form.win, "hang")
    still_hung = ui.list_controls(form.win)
    elapsed = time.monotonic() - started
    stop.set()
    assert not hung.ok and hung.data["error"] == "timeout"
    assert not still_hung.ok and still_hung.data["error"] == "timeout"
    assert elapsed < 8.0  # two deadlines, not two 12-second hangs
    gaps = [b - a for a, b in zip(ticks, ticks[1:])]
    assert gaps and max(gaps) < 0.5  # nothing held the interpreter while the app hung
    other = ui.list_controls(explorer)  # a fresh helper serves the next app at once
    assert other.ok


def test_window_closed_before_the_call(form):
    from nikki.automation import ui_automation as ui

    win = form.win
    form.proc.kill()
    form.proc.wait(timeout=10)
    time.sleep(0.5)
    res = ui.click_control(win, "apply")
    assert not res.ok
    assert res.message == "That window closed." or res.data.get("error") == "no_window"


def test_explorer_folder_click_is_verified_by_navigation(explorer):
    from nikki.automation import ui_automation as ui

    res = ui.click_control(explorer, "sub_a")
    assert res.ok and res.verified
    assert _title(explorer).startswith("sub_a")
    assert ui.click_control(explorer, "close").data["error"] == "window_chrome"


# -- The whole voice pipeline ---------------------------------------------------------


@pytest.fixture
def voice(monkeypatch):
    from nikki.ai.threads import ThreadStore
    from nikki.automation import commands
    from nikki.interaction import tts

    spoken = []
    monkeypatch.setattr(tts, "say", lambda text, **_k: spoken.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **_k: spoken.append(text))
    monkeypatch.setattr(commands.llm, "available", lambda: False)
    store = ThreadStore()
    state = SimpleNamespace(bus=None, threads=store, muted=False, journal=None)
    return SimpleNamespace(say=lambda text: commands.handle(text, None, state), spoken=spoken)


def test_voice_click_asks_then_acts_and_verifies(form, voice):
    voice.say("click apply in nikki test form")
    assert voice.spoken[-1] == "Should I click apply in Powershell?"
    assert _title(form.win) == FORM_TITLE
    voice.say("yes")
    assert voice.spoken[-1] == "Clicked Apply."
    assert _title(form.win) == "Nikki Test Form - applied"


def test_voice_yes_after_the_window_changed_does_nothing(form, voice):
    from nikki.automation import ui_automation as ui

    voice.say("type hello into the notes in nikki test form")
    assert voice.spoken[-1] == 'Should I type "hello" into the notes in Powershell?'
    ui.click_control(form.win, "option a")  # the window changes before the answer
    voice.say("yes")
    assert "changed since I asked" in voice.spoken[-1]
    assert ui.read_control(form.win, "notes").data["value"] == ""
