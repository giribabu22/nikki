"""Tests for the clipboard helpers in nikki/interaction/system_control.py. The rest of
that module is thin pyautogui/ctypes wrappers not worth mocking; clipboard
read/copy has actual branching logic worth covering.

Also covers say_system_status() (CPU/memory -- the "desktop awareness" the
project's own vision doc called for but never actually read) and the
clipboard/screenshot failure paths added in a later audit (pyperclip can
raise on systems with no clipboard mechanism; pyautogui.screenshot can fail
without display access) -- both used to propagate past these functions with
no spoken feedback at all."""
from types import SimpleNamespace

import pyperclip

from nikki.interaction import system_control


def test_read_clipboard_empty(monkeypatch):
    said = []
    monkeypatch.setattr(system_control, "_native_driver", lambda: None)
    monkeypatch.setattr(system_control.pyperclip, "paste", lambda: "")
    monkeypatch.setattr(system_control.tts, "say", said.append)
    system_control.read_clipboard()
    assert any("empty" in s for s in said)


def test_read_clipboard_short_text(monkeypatch):
    said = []
    monkeypatch.setattr(system_control, "_native_driver", lambda: None)
    monkeypatch.setattr(system_control.pyperclip, "paste", lambda: "hello world")
    monkeypatch.setattr(system_control.tts, "say", said.append)
    system_control.read_clipboard()
    assert any("hello world" in s for s in said)


def test_read_clipboard_long_text_truncated(monkeypatch):
    said = []
    monkeypatch.setattr(system_control, "_native_driver", lambda: None)
    monkeypatch.setattr(system_control.pyperclip, "paste", lambda: "x" * 500)
    monkeypatch.setattr(system_control.tts, "say", said.append)
    system_control.read_clipboard()
    assert any("500 characters" in s for s in said)


def test_copy_to_clipboard(monkeypatch):
    said = []
    copied = []
    monkeypatch.setattr(system_control, "_native_driver", lambda: None)
    monkeypatch.setattr(system_control.pyperclip, "copy", copied.append)
    monkeypatch.setattr(system_control.tts, "say", said.append)
    system_control.copy_to_clipboard("some text")
    assert copied == ["some text"]
    assert any("Copied" in s for s in said)


def test_clipboard_prefers_native_rust_driver(monkeypatch):
    said = []
    written = []
    drv = SimpleNamespace(
        clipboard_read=lambda: {"text": "from rust"},
        clipboard_write=lambda t: written.append(t) or {"verified": True},
    )
    monkeypatch.setattr(system_control, "_native_driver", lambda: drv)
    monkeypatch.setattr(system_control.pyperclip, "paste", lambda: (_ for _ in ()).throw(AssertionError("pyperclip used")))
    monkeypatch.setattr(system_control.pyperclip, "copy", lambda _t: (_ for _ in ()).throw(AssertionError("pyperclip used")))
    monkeypatch.setattr(system_control.tts, "say", said.append)
    system_control.read_clipboard()
    system_control.copy_to_clipboard("to rust")
    assert any("from rust" in s for s in said)
    assert written == ["to rust"]
    assert any("Copied" in s for s in said)


def test_copy_to_clipboard_empty_phrase(monkeypatch):
    said = []
    copied = []
    monkeypatch.setattr(system_control.pyperclip, "copy", copied.append)
    monkeypatch.setattr(system_control.tts, "say", said.append)
    system_control.copy_to_clipboard("   ")
    assert copied == []
    assert any("nothing to copy" in s for s in said)


def test_read_clipboard_no_mechanism_available(monkeypatch):
    def raise_pyperclip_error():
        raise pyperclip.PyperclipException("no clipboard mechanism")

    said = []
    monkeypatch.setattr(system_control.pyperclip, "paste", raise_pyperclip_error)
    monkeypatch.setattr(system_control.tts, "say", said.append)
    system_control.read_clipboard()
    assert any("can't access the clipboard" in s for s in said)


def test_copy_to_clipboard_no_mechanism_available(monkeypatch):
    def raise_pyperclip_error(_text):
        raise pyperclip.PyperclipException("no clipboard mechanism")

    said = []
    monkeypatch.setattr(system_control.pyperclip, "copy", raise_pyperclip_error)
    monkeypatch.setattr(system_control.tts, "say", said.append)
    system_control.copy_to_clipboard("some text")
    assert any("can't access the clipboard" in s for s in said)


def test_take_screenshot_failure_speaks_instead_of_raising(monkeypatch, tmp_path):
    def raise_screenshot_error(_path):
        raise OSError("no display")

    said = []
    monkeypatch.setattr(system_control.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(system_control.pyautogui, "screenshot", raise_screenshot_error)
    monkeypatch.setattr(system_control.tts, "say", said.append)
    system_control.take_screenshot()
    assert any("couldn't take a screenshot" in s for s in said)


def test_say_system_status_reports_cpu_and_memory(monkeypatch):
    said = []
    monkeypatch.setattr(system_control.psutil, "cpu_percent", lambda interval=0.3: 42.0)
    monkeypatch.setattr(system_control.psutil, "virtual_memory", lambda: SimpleNamespace(percent=61.0))
    monkeypatch.setattr(system_control.tts, "say", said.append)
    system_control.say_system_status()
    assert any("42" in s and "61" in s for s in said)
