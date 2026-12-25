"""Tests for Skydive Live Control HUD (TaskChip), Hub settings/notices,
QuickChatBar voice-text toggle, and Bubble overlay/hotkey/streaming wiring."""
from __future__ import annotations

import queue
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QApplication

from nikki.core import settings
from nikki.core.bus import EventBus
from nikki.core.orchestrator import Trace
from nikki.interaction import stt, tts
from nikki.ui import bubble as bubble_mod
from nikki.ui.ui_app_window import NikkiAppWindow
from nikki.ui.ui_chat_bar import QuickChatBar
from nikki.ui.ui_coaching_overlay import CoachingOverlay
from nikki.ui.ui_task_chip import TaskChip


def _app():
    return QApplication.instance() or QApplication([])


def _pump(seconds: float = 0.08) -> None:
    app = _app()
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


@pytest.fixture(autouse=True)
def _clean_skydive_ui_env(monkeypatch):
    for key in (
        "NIKKI_AGENT_CURSOR_SPEED",
        "NIKKI_OVERLAY_ENABLED",
        "NIKKI_OVERLAY_TEXT_COLOR",
        "NIKKI_OVERLAY_BG_COLOR",
        "NIKKI_DOUBLE_ESC_KILL",
        "NIKKI_STREAM_CLAUSES",
        "NIKKI_HUD_PINNED",
        "NIKKI_PROACTIVE_VISION",
        "NIKKI_WAKE_WORD",
    ):
        monkeypatch.delenv(key, raising=False)


def _dummy_control():
    calls = []
    ctrl = SimpleNamespace(
        calls=calls,
        pause=lambda: calls.append("pause") or (True, "Paused"),
        resume=lambda: calls.append("resume") or (True, "Resumed"),
        stop=lambda: calls.append("stop") or (True, "Stopped"),
        steer=lambda text: calls.append(("steer", text)) or (True, "Steered"),
        stop_everything=lambda state=None, via="chip": calls.append(("stop_everything", via)) or (True, "Stopped all"),
    )
    return ctrl


def test_task_chip_mute_screen_override_and_pinned_mode(monkeypatch):
    _app()
    saved = []
    monkeypatch.setattr(settings, "save", lambda k, v: saved.append((k, v)) or True)
    monkeypatch.delenv("NIKKI_HUD_PINNED", raising=False)

    bus = EventBus()
    state = SimpleNamespace(muted=False, focus_until=object(), muted_by_meeting=True, bus=bus)
    ctrl = _dummy_control()
    chip = TaskChip(runner=None, control=ctrl, bus=bus, state=state)
    try:
        assert not chip.isVisible()
        assert chip.mute_btn.text() == "Mic On"
        assert not chip.mute_btn.isChecked()

        # Mic-Mute toggle updates state and emits mute_changed
        seen_mute = []
        bus.subscribe("mute_changed", lambda muted=False, **_: seen_mute.append(muted))
        chip.mute_btn.click()
        _pump()
        assert state.muted is True
        assert state.focus_until is None
        assert chip.mute_btn.isChecked()
        assert chip.mute_btn.text() == "Mic Off"
        assert seen_mute == [True]

        # External mute_changed syncs button back
        state.muted = False
        bus.publish("mute_changed", muted=False)
        _pump()
        assert not chip.mute_btn.isChecked()
        assert chip.mute_btn.text() == "Mic On"

        # Pin button persists NIKKI_HUD_PINNED and keeps HUD visible while idle
        chip.pin_btn.click()
        _pump()
        assert ("NIKKI_HUD_PINNED", True) in saved
        assert chip.isVisible()
        assert chip.pin_btn.text() == "Pinned"
        assert chip.screen_badge.isVisible()
        assert chip.screen_badge.text() == "Screen Off"
        assert not chip.stop_btn.isVisible()

        # Screen-Live & Sensitive-Window badges
        bus.publish("screen_visibility_changed", live=True, source="browser", detail="Checkout page")
        _pump()
        assert "Screen Live" in chip.screen_badge.text()
        assert "browser" in chip.screen_badge.text()

        bus.publish(
            "sensitive_window",
            sensitive=True,
            category="password_manager",
            app="1Password",
            reason="Password manager active",
            blocked=True,
        )
        _pump()
        assert "Blocked: 1Password" in chip.screen_badge.text()

        bus.publish("sensitive_window", sensitive=False, category="", app="", reason="", blocked=False)
        _pump()
        assert "Screen Live" in chip.screen_badge.text()

        bus.publish("screen_visibility_changed", live=False, source="", detail="")
        _pump()
        assert chip.screen_badge.text() == "Screen Off"

        # Mouse-Override feedback badge
        bus.publish("mouse_override", paused=True, resume_in_s=3.0)
        _pump()
        assert chip.override_badge.isVisible()
        assert "Mouse override" in chip.override_badge.text()
        assert "3s" in chip.override_badge.text()

        bus.publish("mouse_override", paused=False, resume_in_s=0.0)
        _pump()
        assert not chip.override_badge.isVisible()

        # Unpinning while idle hides the chip cleanly
        chip.pin_btn.click()
        _pump()
        assert ("NIKKI_HUD_PINNED", False) in saved
        assert not chip.isVisible()
    finally:
        chip.close()
        chip.deleteLater()


def test_app_window_skydive_settings_and_screen_visibility_notice(monkeypatch):
    _app()
    saved = {}
    monkeypatch.setattr(settings, "save", lambda k, v: saved.__setitem__(k, v) or True)

    bus = EventBus()
    overlay_configs = []
    pin_events = []
    bus.subscribe("coaching_overlay_config", lambda **p: overlay_configs.append(p))
    bus.subscribe("hud_pin_changed", lambda **p: pin_events.append(p))

    worker = MagicMock()
    worker.bus = bus
    worker.state.appearance.avatar_3d_model = "girl"
    worker.state.appearance.skin_name = "original"
    worker.state.appearance.size_scale = 1.0
    worker.state.muted = False
    worker.state.gestures.running = False
    worker.conversation_mode = True

    win = NikkiAppWindow(worker=worker)
    try:
        win.tabs.setCurrentIndex(3)
        # Cursor speed combo
        fast_idx = win._agent_cursor_speed_combo.findData("fast")
        assert fast_idx >= 0
        win._agent_cursor_speed_combo.setCurrentIndex(fast_idx)
        assert saved["NIKKI_AGENT_CURSOR_SPEED"] == "fast"

        # Overlay toggle & colors emit coaching_overlay_config
        win._overlay_text_color_input.setText("#22C55E")
        win._overlay_bg_color_input.setText("#111827EE")
        win._overlay_enabled_chk.setChecked(False)
        _pump()
        assert saved["NIKKI_OVERLAY_TEXT_COLOR"] == "#22C55E"
        assert saved["NIKKI_OVERLAY_BG_COLOR"] == "#111827EE"
        assert saved["NIKKI_OVERLAY_ENABLED"] is False
        assert overlay_configs[-1] == {
            "enabled": False,
            "text_color": "#22C55E",
            "bg_color": "#111827EE",
        }

        # Double-Esc kill, Clause streaming, Pinned HUD toggles
        win._double_esc_kill_chk.setChecked(False)
        assert saved["NIKKI_DOUBLE_ESC_KILL"] is False

        win._stream_clauses_chk.setChecked(False)
        assert saved["NIKKI_STREAM_CLAUSES"] is False

        win._hud_pinned_chk.setChecked(True)
        assert saved["NIKKI_HUD_PINNED"] is True
        assert pin_events[-1] == {"pinned": True}

        # Live Screen Visibility Notice reacts to bus events
        assert "Idle" in win._screen_notice.text()
        bus.publish("screen_visibility_changed", live=True, source="desktop", detail="Capturing active app")
        _pump()
        assert "Screen Live" in win._screen_notice.text()
        assert "Capturing active app" in win._screen_notice.text()

        bus.publish(
            "sensitive_window",
            sensitive=True,
            app="Chase Bank",
            reason="Banking page detected",
            blocked=False,
        )
        _pump()
        assert "Sensitive window detected" in win._screen_notice.text()
        assert "Chase Bank" in win._screen_notice.text()

        bus.publish("sensitive_window", sensitive=False, app="", reason="", blocked=False)
        bus.publish("screen_visibility_changed", live=False, source="", detail="")
        _pump()
        assert "Idle" in win._screen_notice.text()
    finally:
        win.close()
        win.deleteLater()


def test_quick_chat_bar_keep_open_and_voice_toggle():
    _app()
    submitted = []
    voice_toggles = []
    bar = QuickChatBar(
        on_submit=submitted.append,
        on_voice_toggle=lambda: voice_toggles.append(True),
    )
    try:
        bar.show_at(300, 300)
        assert bar.isVisible()

        # Default keep_open=False hides on submit
        bar._input.setText("hello")
        bar._submit()
        assert submitted == ["hello"]
        assert not bar.isVisible()

        # Keep-open mode retains visibility and switches smoothly with voice toggle
        bar.show_at(300, 300)
        bar._pin_btn.setChecked(True)
        assert bar.keep_open is True
        bar._input.setText("focus on pricing")
        bar._submit()
        assert submitted == ["hello", "focus on pricing"]
        assert bar.isVisible()

        bar._input.setText("draft text")
        bar._voice_btn.click()
        assert voice_toggles == [True]
        assert bar._input.text() == "draft text"
        assert bar.isVisible()

        bar.set_voice_active(True)
        assert bar._voice_btn.text() == "●"
        bar.set_voice_active(False, muted=True)
        assert bar._voice_btn.text() == "🔇"
    finally:
        bar.close()
        bar.deleteLater()


def test_bubble_overlay_double_esc_streaming_and_typed_continuity(monkeypatch):
    _app()
    from nikki.agent import control

    bus = EventBus()
    stop_calls = []
    prewarm_calls = []
    early_calls = []
    undo_calls = []
    back_calls = []

    monkeypatch.setattr(control, "stop_everything", lambda state=None, via="voice": stop_calls.append((state, via)) or (True, "Stopped"), raising=False)
    monkeypatch.setattr(control, "prewarm", lambda state=None: prewarm_calls.append(state), raising=False)
    monkeypatch.setattr(
        control,
        "early_start_or_append",
        lambda state, text, finalize=False, source="voice": early_calls.append((text, finalize, source)) or (True, "Ok"),
        raising=False,
    )
    monkeypatch.setattr(control, "undo_last", lambda state=None: undo_calls.append(state) or (True, "Undone"), raising=False)
    monkeypatch.setattr(control, "go_back", lambda state=None: back_calls.append(state) or (True, "Back"), raising=False)

    b = bubble_mod.Bubble.__new__(bubble_mod.Bubble)
    b.status = "idle"
    b._coaching_overlay = CoachingOverlay()
    state = SimpleNamespace(muted=False, focus_until=None, muted_by_meeting=False, bus=bus)
    b.worker = SimpleNamespace(state=state, bus=bus, _listening=False, submit_tap=lambda: None, submit_command=lambda _c: None)
    bus.subscribe("coaching_overlay_show", b._coaching_overlay.show_item)
    bus.subscribe("coaching_overlay_clear", b._coaching_overlay.clear_items)
    bus.subscribe("coaching_overlay_config", b._coaching_overlay.apply_config)
    bus.subscribe("kill_switch_triggered", b._coaching_overlay.on_kill_switch)

    try:
        bus.publish("coaching_overlay_show", id="guide1", kind="pointer", x=50, y=50, label="Here", duration_ms=0)
        _pump()
        assert "guide1" in b._coaching_overlay.active_items()

        said = []
        monkeypatch.setattr(tts, "say", lambda text, **_k: said.append(text))
        b._on_double_esc()
        _pump()
        assert stop_calls == [(state, "double_esc")]
        assert b._coaching_overlay.active_items() == {}
        assert not b._coaching_overlay.isVisible()

        monkeypatch.setenv("NIKKI_STREAM_CLAUSES", "true")
        b._on_streaming_clause("open notepad", clause_idx=0, is_final=False)
        b._on_streaming_clause("and type hello", clause_idx=1, is_final=True)
        assert prewarm_calls == [state]
        assert early_calls == [("open notepad", False, "voice"), ("and type hello", True, "voice")]

        b._on_streaming_interrupt("undo that")
        b._on_streaming_interrupt("go back")
        b._on_streaming_interrupt("stop")
        assert undo_calls == [state]
        assert back_calls == [state]
        assert stop_calls[-1] == (state, "voice_stream")

        # BrowserWorker.submit_typed ignores blank lines and preserves smooth job flow
        w = bubble_mod.BrowserWorker.__new__(bubble_mod.BrowserWorker)
        w.bus = bus
        w.state = state
        w._jobs = queue.Queue()
        w._typed_waiting = 0
        w._wake_idle = SimpleNamespace(clear=lambda: None, set=lambda: None, is_set=lambda: True)
        w.wake_monitor = SimpleNamespace(interrupt=lambda: None)
        w._listening = False
        w._in_conversation = False
        w.orchestrator = SimpleNamespace(trace=Trace(), say=lambda *_a, **_k: None)
        monkeypatch.setattr(tts, "is_speaking", lambda: False)
        monkeypatch.setattr(tts, "is_busy", lambda: False)
        monkeypatch.setattr(stt, "cancel_listen", lambda: None)

        w.submit_typed("   ")
        assert w._jobs.empty()
        assert not w._typed_pending()

        w.submit_typed("focus on pricing")
        assert w._typed_pending()
        assert w._can_listen_for_wake_word() is False
        assert w._jobs.get_nowait() == ("command", "focus on pricing", "typed")

        # Real DoubleEscMonitor Qt filter integration on Bubble
        monkeypatch.setenv("NIKKI_DOUBLE_ESC_KILL", "true")
        stop_calls.clear()
        bus.publish("coaching_overlay_show", id="g2", kind="circle", x=60, y=60, duration_ms=0)
        _pump()
        assert "g2" in b._coaching_overlay.active_items()

        monitor = b._init_double_esc_monitor()
        assert monitor is not None
        try:
            from PySide6.QtCore import QEvent, Qt
            from PySide6.QtGui import QKeyEvent
            from PySide6.QtWidgets import QWidget

            target_w = QWidget()
            app = _app()
            ev1 = QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier)
            ev2 = QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier)
            app.sendEvent(target_w, ev1)
            assert stop_calls == []
            app.sendEvent(target_w, ev2)
            _pump()
            assert stop_calls == [(state, "double_esc")]
            assert b._coaching_overlay.active_items() == {}
            target_w.deleteLater()
        finally:
            monitor.stop()

        # Real ClauseStreamListener integration on Bubble
        listener = b._init_clause_listener()
        assert listener is not None
        try:
            import numpy as np

            prewarm_calls.clear()
            early_calls.clear()
            stop_calls.clear()
            partial_events = []
            bus.subscribe("stt_partial_clause", lambda **p: partial_events.append(p))
            transcripts = iter(["open calculator", "stop"])
            listener._transcribe_fn = lambda _pcm, _rate: next(transcripts, None)
            listener._min_speech_ms = 20.0
            listener._pause_ms = 40.0
            speech_pcm = (np.ones(640, dtype=np.int16) * 2000).tobytes()
            silence_pcm = np.zeros(960, dtype=np.int16).tobytes()

            listener.feed_audio_chunk(speech_pcm, 16000)
            listener.feed_audio_chunk(silence_pcm, 16000)
            listener.feed_audio_chunk(speech_pcm, 16000)
            listener.feed_audio_chunk(silence_pcm, 16000, finalize=True)
            _pump()

            assert [p["text"] for p in partial_events] == ["open calculator", "stop"]
            assert prewarm_calls == [state]
            assert early_calls == [("open calculator", False, "voice")]
            assert stop_calls == [(state, "voice_stream")]
        finally:
            listener.stop()

        # Idle mic privacy gate on ClauseStreamListener & local API bus wiring
        monkeypatch.setenv("NIKKI_WAKE_WORD", "false")
        monkeypatch.setattr(control, "active_runner", lambda: None, raising=False)
        b._task_stream_active = False
        b._live_controls_started = True
        started_calls = []
        stopped_calls = []
        b._clause_listener = SimpleNamespace(
            running=False,
            start=lambda: started_calls.append(1) or setattr(b._clause_listener, "running", True),
            stop=lambda: stopped_calls.append(1) or setattr(b._clause_listener, "running", False),
        )
        b._double_esc_monitor = SimpleNamespace(start=lambda: True, stop=lambda: None)
        b.start_live_controls()
        assert b._should_stream_clauses() is False
        assert started_calls == []

        monkeypatch.setattr(control, "active_runner", lambda: object(), raising=False)
        b.sync_clause_listener()
        assert b._should_stream_clauses() is True
        assert started_calls == [1]

        monkeypatch.setattr(control, "active_runner", lambda: None, raising=False)
        b.sync_clause_listener()
        assert stopped_calls == [1]

        attached = []
        ensured = []
        fake_server = SimpleNamespace(
            app=SimpleNamespace(
                state=SimpleNamespace(
                    attach_bus=lambda target_bus: attached.append(target_bus) or True,
                    ensure_listeners=lambda: ensured.append(True),
                )
            )
        )
        bubble_mod._wire_bus_to_local_api(b.worker, fake_server)
        assert attached == [bus]
    finally:
        b._coaching_overlay.close()
