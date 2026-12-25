"""Tests for Day 7: Dynamic runtime config, Hub presets/switches, profile sync, and .env.example."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from PySide6.QtWidgets import QApplication, QMessageBox
import pytest

from nikki.ai import character_brain, llm
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.companion import daily, special_days
from nikki.core import config, settings, speech_arbiter
from nikki.core.bus import EventBus
from nikki.interaction import stt, user_controls, voice_interrupt
from nikki.ui.ui_app_window import NikkiAppWindow


@pytest.fixture(autouse=True)
def _restore_runtime_env(monkeypatch):
    import os

    keys = (
        "NIKKI_OWNER_NAME",
        "NIKKI_HOME_LOCATION",
        "NIKKI_AMBIENT_SPEECH_GAP_S",
        "NIKKI_MIC",
        "NIKKI_APP_AWARENESS",
        "NIKKI_PASSIVE_MEMORY",
        "NIKKI_DUCK_WHILE_LISTENING",
    )
    saved = {k: os.environ.get(k) for k in keys}
    monkeypatch.setattr(stt, "_device_resolved", False)
    monkeypatch.setattr(stt, "_device_index", None)
    monkeypatch.setattr(stt, "_last_mic_spec", None)
    try:
        yield
    finally:
        for k, prev in saved.items():
            if prev is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = prev
        stt._device_resolved = False
        stt._device_index = None
        stt._last_mic_spec = None


def test_dynamic_runtime_config_propagates_without_reimport(tmp_path, monkeypatch):
    from nikki.automation import commands
    from datetime import date

    monkeypatch.setattr(config, "OWNER_NAME", config._INITIAL_OWNER_NAME)
    monkeypatch.setattr(commands, "OWNER_NAME", commands._INITIAL_OWNER_NAME)
    monkeypatch.setattr(special_days, "OWNER_NAME", special_days._INITIAL_OWNER_NAME)
    monkeypatch.setattr(daily, "HOME_LOCATION", daily._INITIAL_HOME_LOCATION)
    monkeypatch.setattr(stt, "MIC_DEVICE", stt._INITIAL_MIC_DEVICE)
    monkeypatch.setattr(stt, "_device_resolved", False)

    assert settings.save("NIKKI_OWNER_NAME", "Ananya")
    state = SimpleNamespace(
        semantic_memory=None,
        affection=SimpleNamespace(level="friend"),
        needs=SimpleNamespace(snapshot=lambda: {}),
        personality=SimpleNamespace(traits=lambda: {}, owner_name=lambda: "Ananya"),
        recent_events=SimpleNamespace(active=lambda: []),
        availability=SimpleNamespace(away=False, idle=False, last_absence_s=0.0),
        emotion=None,
        mood="content",
        conversation=None,
        episodic_memory=None,
        relationship_memory=None,
        reminders=None,
        memory=None,
        daily_life=None,
        plan_store=None,
        projects=None,
        context=None,
        session=None,
        daily_announcer=None,
        bus=None,
        journal=None,
        notes=None,
        goals=None,
        digests=None,
        learning=None,
        threads=None,
    )
    assert commands._user_name(state) == "Ananya"
    assert llm.build_context(state, query="hi")["user_name"] == "Ananya"

    said_bday = []
    monkeypatch.setattr(special_days, "BIRTHDAY_MMDD", "12-14")
    monkeypatch.setattr(special_days, "CELEBRATED_FILE", tmp_path / "cel.json")
    special_days.greet_if_special(today=date(2026, 12, 14), say=said_bday.append)
    assert said_bday and "Ananya" in said_bday[0]

    # Dynamic ambient gap propagates live into SpeechArbiter without re-import
    assert settings.save("NIKKI_AMBIENT_SPEECH_GAP_S", 40)
    sigs = speech_arbiter.SpeechSignals(now=100.0, since_unprompted_s=60.0)
    verdict = speech_arbiter.SpeechArbiter().check(
        speech_arbiter.SpeechRequest(kind="quip", text="Hey!", source="quip"),
        sigs,
    )
    assert verdict.allow is True

    # Dynamic mic device affects voice_interrupt.handoff_allowed & stt cache key
    assert settings.save("NIKKI_MIC", "USB Headset")
    assert voice_interrupt.handoff_allowed() is False
    assert settings.save("NIKKI_MIC", "")
    assert voice_interrupt.handoff_allowed() is True


def test_hub_behavior_preset_new_switches_and_profile_sync(tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    QApplication.instance() or QApplication([])

    controls = user_controls.UserControls(path=tmp_path / "controls.json")
    sem_mem = SemanticMemoryStore(tmp_path / "sem.json")
    bus = EventBus()
    worker = MagicMock()
    worker.bus = bus
    worker.state.appearance.avatar_3d_model = "girl"
    worker.state.appearance.skin_name = "original"
    worker.state.appearance.size_scale = 1.0
    worker.state.muted = False
    worker.state.gestures.running = False
    worker.state.user_controls = controls
    worker.state.semantic_memory = sem_mem
    worker.conversation_mode = True

    win = NikkiAppWindow(worker=worker)
    win.tabs.setCurrentIndex(3)

    # New Hub settings switches persist live
    win._app_awareness_chk.setChecked(True)
    win._passive_memory_chk.setChecked(True)
    win._duck_listening_chk.setChecked(False)
    assert settings.get_bool("NIKKI_APP_AWARENESS") is True
    assert settings.get_bool("NIKKI_PASSIVE_MEMORY") is True
    assert settings.get_bool("NIKKI_DUCK_WHILE_LISTENING") is False

    # Behavior preset selector updates live UserControls
    idx = win._behavior_preset_combo.findData("playful")
    assert idx >= 0
    win._behavior_preset_combo.setCurrentIndex(idx)
    assert controls.current_preset() == "playful"

    # Profile save syncs semantic_memory
    win._user_name_input.setText("Prem")
    win._city_input.setText("Hyderabad")
    win._on_save_profile()
    assert settings.get_str("NIKKI_OWNER_NAME") == "Prem"
    assert settings.get_str("NIKKI_HOME_LOCATION") == "Hyderabad"
    assert sem_mem.facts_for("name") == ["Prem"]
    assert sem_mem.facts_for("lives_in") == ["Hyderabad"]
    win.close()


def test_env_example_documents_all_settings_and_ai_first_default():
    root = Path(__file__).resolve().parent.parent
    text = (root / ".env.example").read_text(encoding="utf-8")
    assert "\nNIKKI_AI_FIRST=true\n" in text
    missing = [k for k in sorted(settings.SETTINGS) if k not in text]
    assert missing == []
