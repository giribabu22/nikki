"""Live tests for the Rust engine working inside apps, against real windows -- but only disposable ones this file opens itself:
tests/fixtures/ui_test_form.ps1 (a Windows Forms window run by PowerShell)
and a File Explorer window on a temp folder. Never the user's Notepad or VS
Code.

Skipped unless NIKKI_UI_LIVE_TESTS=1 (windows pop up and take focus):
    NIKKI_UI_LIVE_TESTS=1 pytest tests/test_ui_live.py
"""
import os
import subprocess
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
    monkeypatch.setattr("nikki.core.permissions.is_granted", lambda _key: True)


@pytest.fixture
def rust():
    from nikki.agent import drivers
    from nikki.agent.drivers.rust_ctl import RustControlDriver

    driver = RustControlDriver()
    assert driver.available, "nikki-ctl.exe is not built"
    drivers.set_driver(driver)
    yield driver
    drivers.set_driver(None)
    driver.close()


def _refused(act):
    from nikki.agent.agent_common import AgentError

    with pytest.raises(AgentError) as err:
        act()
    return err.value.code


def _value(win, name):
    from nikki.automation import ui_automation

    return ui_automation.read_control(win, name).data["value"]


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
        if win32_windows.window_info(win.hwnd) is not None:
            auto.ControlFromHandle(win.hwnd).GetWindowPattern().Close()


def test_lists_the_forms_controls_and_hides_the_password_field(form, rust):
    nodes = rust.observe(str(form.win.hwnd)).elements
    named = {n["name"]: n for n in nodes}
    assert {"Notes", "Status", "Apply", "Delete everything", "Hang"} <= named.keys()
    assert any(n.get("is_protected") for n in nodes)
    assert not named["Notes"].get("is_protected")


def test_type_verify_refuse_overwrite_then_replace(form, rust):
    hwnd = str(form.win.hwnd)
    assert rust.type_into(hwnd, "notes", "hello from the live test")["verified"]
    assert _value(form.win, "notes") == "hello from the live test"
    assert _refused(lambda: rust.type_into(hwnd, "notes", "overwrite?")) == "value_exists"
    assert _value(form.win, "notes") == "hello from the live test"
    assert rust.type_into(hwnd, "notes", "replaced", replace=True)["verified"]
    assert _value(form.win, "notes") == "replaced"


def test_password_and_read_only_fields_are_never_typed_into(form, rust):
    hwnd = str(form.win.hwnd)
    secret = next(n["id"] for n in rust.observe(hwnd).elements if n.get("is_protected"))
    assert _refused(lambda: rust.type_into(hwnd, secret, "hunter2")) == "protected_field"
    _refused(lambda: rust.type_into(hwnd, "status", "x", replace=True))
    assert _value(form.win, "status") == "ready"


def test_a_click_reaches_the_real_window(form, rust):
    rust.click_control(str(form.win.hwnd), "apply")
    _wait_for(lambda: _title(form.win) == "Nikki Test Form - applied", timeout=5)


def test_a_name_that_matches_nothing_clicks_nothing(form, rust):
    assert _refused(lambda: rust.click_control(str(form.win.hwnd), "option")) == "control_not_found"
    assert _title(form.win) == FORM_TITLE


def test_a_minimized_window_is_restored_before_keys_are_sent(form, rust):
    from nikki.perception import win32_windows

    hwnd = str(form.win.hwnd)
    rust.manage_window(hwnd, "minimize")
    _wait_for(lambda: win32_windows.window_info(form.win.hwnd).minimized, timeout=5)
    rust.hotkey(hwnd, "tab")
    assert not win32_windows.window_info(form.win.hwnd).minimized


def test_window_closed_before_the_call(form, rust):
    form.proc.kill()
    form.proc.wait(timeout=10)
    time.sleep(0.5)
    _refused(lambda: rust.click_control(str(form.win.hwnd), "apply"))


def test_a_folder_window_never_shows_its_path_to_the_model(explorer, rust):
    seen = rust.observe(str(explorer.hwnd))
    assert seen.elements
    named_after_folder = [line for line in seen.summary.splitlines()[1:] if "nikki_live_dir" in line]
    assert named_after_folder == []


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


def test_voice_click_asks_then_acts(form, rust, voice):
    voice.say("click apply in nikki test form")
    assert voice.spoken[-1] == "Should I click apply in PowerShell?"
    assert _title(form.win) == FORM_TITLE
    voice.say("yes")
    assert "clicked Apply" in voice.spoken[-1] or "Clicked Apply" in voice.spoken[-1]
    _wait_for(lambda: _title(form.win) == "Nikki Test Form - applied", timeout=5)


def test_voice_yes_after_the_window_changed_does_nothing(form, rust, voice):
    voice.say("type hello into the notes in nikki test form")
    assert voice.spoken[-1] == 'Should I type "hello" into the notes in PowerShell?'
    rust.click_control(str(form.win.hwnd), "option a")
    _wait_for(lambda: _title(form.win) != FORM_TITLE, timeout=5)
    voice.say("yes")
    assert "changed since I asked" in voice.spoken[-1]
    assert _value(form.win, "notes") == ""
