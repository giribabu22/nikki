from __future__ import annotations

import os
from types import SimpleNamespace

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from nikki.interaction import kill_hotkey, talk_hotkey


def test_double_esc_pure_timestamp_detector_and_reset():
    triggered: list[bool] = []
    mon = kill_hotkey.DoubleEscMonitor(lambda: triggered.append(True), window_ms=400)

    # First press at t=0.0 (falsy timestamp edge case) never triggers
    assert mon.feed_escape_press(0.0) is False
    # Second press within 400ms triggers and resets state
    assert mon.feed_escape_press(250.0) is True
    # Third press right after trigger must NOT immediately re-fire
    assert mon.feed_escape_press(350.0) is False
    # Fourth press within window of 3rd DOES trigger
    assert mon.feed_escape_press(550.0) is True
    # Pure detector does not fire on_trigger by itself
    assert triggered == []


def test_double_esc_outside_window_does_not_trigger():
    mon = kill_hotkey.DoubleEscMonitor(lambda: None, window_ms=400)
    assert mon.feed_escape_press(1000.0) is False
    assert mon.feed_escape_press(1450.0) is False
    assert mon.feed_escape_press(1700.0) is True


def test_double_esc_enabled_env_and_callback(monkeypatch):
    monkeypatch.delenv("NIKKI_DOUBLE_ESC_KILL", raising=False)
    assert kill_hotkey.double_esc_enabled() is True

    monkeypatch.setenv("NIKKI_DOUBLE_ESC_KILL", "false")
    assert kill_hotkey.double_esc_enabled() is False

    triggered: list[bool] = []
    mon = kill_hotkey.DoubleEscMonitor(lambda: triggered.append(True), window_ms=400)
    assert mon._handle_escape_event(100.0) is False
    assert mon._handle_escape_event(200.0) is False
    assert triggered == []

    monkeypatch.setenv("NIKKI_DOUBLE_ESC_KILL", "true")
    assert mon._handle_escape_event(300.0) is False
    assert mon._handle_escape_event(450.0) is True
    assert triggered == [True]


def test_qt_filter_catches_double_esc_without_consuming_single_esc():
    app = QApplication.instance() or QApplication([])
    triggered: list[bool] = []
    mon = kill_hotkey.DoubleEscMonitor(lambda: triggered.append(True), window_ms=400, enabled_fn=lambda: True)
    flt = mon.install_qt_filter(app)
    assert flt is not None

    try:
        ev1 = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        # Filter must NOT consume single Esc
        assert flt.eventFilter(app, ev1) is False
        assert triggered == []

        # Auto-repeat Esc must be ignored
        ev_repeat = QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_Escape,
            Qt.KeyboardModifier.NoModifier,
            "",
            True,
            1,
        )
        assert flt.eventFilter(app, ev_repeat) is False
        assert triggered == []

        # Second genuine Esc within window triggers
        ev2 = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        assert flt.eventFilter(app, ev2) is False
        assert triggered == [True]

        # Non-Esc key never triggers
        ev_a = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier)
        assert flt.eventFilter(app, ev_a) is False
        assert triggered == [True]
    finally:
        mon.stop()

    # After stop(), filter is uninstalled and state is reset
    ev3 = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    ev4 = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    app.sendEvent(app, ev3)
    app.sendEvent(app, ev4)
    assert triggered == [True]


def test_non_windows_start_falls_back_gracefully(monkeypatch):
    monkeypatch.setattr(kill_hotkey.os, "name", "posix")
    mon = kill_hotkey.DoubleEscMonitor(lambda: None)
    assert mon.start() is False
    assert mon.status == "qt_fallback"
    mon.stop()


def test_talk_hotkey_backwards_compat_and_toggle_helpers():
    assert talk_hotkey._HOTKEY_ID != talk_hotkey.STOP_HOTKEY_ID
    assert talk_hotkey.TOGGLE_HOTKEY_ID not in (talk_hotkey._HOTKEY_ID, talk_hotkey.STOP_HOTKEY_ID)
    assert talk_hotkey.HUD_HOTKEY_ID not in (talk_hotkey._HOTKEY_ID, talk_hotkey.STOP_HOTKEY_ID, talk_hotkey.TOGGLE_HOTKEY_ID)
    assert talk_hotkey.parse("ctrl+alt+n") == (0x3, ord("N"))

    events: list[str] = []
    active = {"on": False}

    def start():
        active["on"] = True
        events.append("start")

    def stop():
        active["on"] = False
        events.append("stop")

    tog = talk_hotkey.ToggleHotkey(start, stop, is_active_fn=lambda: active["on"], spec="ctrl+alt+t")
    tog.trigger()
    tog.trigger()
    tog.trigger()
    assert events == ["start", "stop", "start"]

    # Internal toggle tracking when is_active_fn is omitted
    events.clear()
    tog2 = talk_hotkey.TalkHotkey(
        lambda: events.append("on"),
        spec="ctrl+alt+n",
        toggle=True,
        on_stop=lambda: events.append("off"),
    )
    tog2.trigger()
    tog2.trigger()
    assert events == ["on", "off"]

    hud_hk = talk_hotkey.make_hud_toggle_hotkey(lambda: events.append("hud"))
    assert hud_hk._id == talk_hotkey.HUD_HOTKEY_ID
    hud_hk.trigger()
    assert events[-1] == "hud"
