from __future__ import annotations

import inspect
import json
import os
from unittest.mock import MagicMock

from PySide6.QtWidgets import QApplication, QMessageBox

from nikki.core.bus import EventBus
from nikki.ui.ui_app_window import NikkiAppWindow

SLOTS = [
    "_on_ollama_status_updated",
    "_on_ollama_service_started",
    "_on_external_mute_changed",
    "_on_thread_state_changed",
    "_on_voice_interrupted_ui",
    "_on_screen_visibility_changed",
    "_on_sensitive_window_changed",
    "_refresh_companion_status",
    "_refresh_companion_continuity",
    "_refresh_pending_thread",
    "_sync_states_from_companion",
    "_sync_switches",
    "_sync_stt_widgets",
    "_sync_brain_config",
    "_refresh_permissions",
    "_refresh_windows_privacy",
    "_on_speech_status_changed",
    "_append_chat_message",
    "_toggle_avatar_visibility",
    "_apply_advanced",
    "_on_llm_models_fetched",
    "_on_llm_test_done",
    "_on_embed_done",
    "_on_tts_done",
    "_on_stt_done",
    "_on_mic_test_done",
    "_on_bootstrapper_done",
    "_apply_model_statuses",
]

ARGS = {
    "_on_ollama_status_updated": [(True, "ok"), (True,), ({},)],
    "_on_ollama_service_started": [(True, "ok"), (True,)],
    "_on_external_mute_changed": [(True,)],
    "_on_thread_state_changed": [({},), ()],
    "_on_voice_interrupted_ui": [("hello",), ()],
    "_on_screen_visibility_changed": [(True, "screen"), (True,), ({},)],
    "_on_sensitive_window_changed": [(True, "bank"), (True,), ({},)],
    "_on_speech_status_changed": [("listening",)],
    "_append_chat_message": [("assistant", "hi")],
    "_on_llm_models_fetched": [(True, ["m"]), (["m"],)],
    "_on_llm_test_done": [(True, "ok")],
    "_on_embed_done": [(True, "ok"), (True,)],
    "_on_tts_done": [(True, "ok"), (True,)],
    "_on_stt_done": [(True, "ok"), (True,)],
    "_on_mic_test_done": [(True, "ok"), (True,)],
    "_on_bootstrapper_done": [(True, "ok"), (True,)],
    "_apply_model_statuses": [({"voice": None, "embed": None, "stt": None, "local_brain": False},)],
}


def _worker():
    worker = MagicMock()
    worker.bus = EventBus()
    worker.state.appearance.avatar_3d_model = "girl"
    worker.state.appearance.skin_name = "original"
    worker.state.appearance.size_scale = 1.0
    worker.state.muted = False
    worker.state.gestures.running = False
    worker.conversation_mode = True
    return worker


def test_lazy_hub_slots_before_tabs_open(monkeypatch):
    for name in ("information", "warning", "critical", "question"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.Ok))
    monkeypatch.setattr(NikkiAppWindow, "_check_all_model_statuses", lambda self, *a, **k: None, raising=False)
    monkeypatch.setattr(NikkiAppWindow, "_refresh_camera_devices", lambda self, *a, **k: None, raising=False)
    monkeypatch.setattr(NikkiAppWindow, "_scan_cameras_once", lambda self, *a, **k: None, raising=False)
    _app = QApplication.instance() or QApplication([])
    win = NikkiAppWindow(worker=_worker())
    results = {}
    for slot in SLOTS:
        fn = getattr(win, slot, None)
        if fn is None:
            results[slot] = "absent"
            continue
        outcome = None
        for args in ARGS.get(slot, [()]):
            try:
                fn(*args)
                outcome = "ok"
                break
            except TypeError as exc:
                outcome = f"TypeError: {exc}"
                continue
            except Exception as exc:
                outcome = f"{type(exc).__name__}: {exc}"
                break
        results[slot] = outcome
    out = os.environ.get("LAZY_PROBE_OUT")
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(results, fh, indent=1)
    win.close()
