"""The 2026-11-18 optimization pass: low-RAM behaviour, "be quiet" in the
words people use, and Whisper's invented lines. The phrases are from the
user's own journal."""
from __future__ import annotations

import subprocess
import sys
from datetime import timedelta
from types import SimpleNamespace

import pytest

from nikki.automation import commands, quiet
from nikki.core import resources
from nikki.interaction import stt_filter

# ------------------------------------------------------------------ quiet --


@pytest.mark.parametrize("said, minutes", [
    ("Mute yourself. Mute.", None),
    ("Be quiet.", None),
    ("Sleep mute.", None),
    ("shut up", None),
    ("stop talking please", None),
    ("Okay, you can mute you can sit for a while", 10),
    ("Hey, I knew you were listening. Can you silent for some time?", 30),
    ("can you quite mute for some time because you are disturbing me", 30),
    ("be quiet for 20 minutes", 20),
    ("mute for an hour", 60),
])
def test_ways_people_ask_her_to_be_quiet(said, minutes):
    wants, duration = quiet.quiet_request(said)
    assert wants, said
    assert duration == (timedelta(minutes=minutes) if minutes else None)


@pytest.mark.parametrize("said", [
    "let me unmute.", "Unmute", "mute the volume", "my commute was brutal", "the mutex deadlocked",
    "I couldn't go to sleep last night", "don't be quiet", "it's quiet in here", "why are you quiet today",
    "You are not talking much today. What happened?", "Thank you very much",
    "I told my brother to shut up yesterday and then we went to the market and bought some vegetables for dinner",
])
def test_sentences_that_only_mention_quiet_words(said):
    assert quiet.quiet_request(said) == (False, None)


def _state():
    return SimpleNamespace(muted=False, focus_until=None, conversation=None, bus=None, threads=None)


def test_a_timed_quiet_request_mutes_and_expires(monkeypatch):
    said = []
    monkeypatch.setattr(commands, "_say", lambda state, text, *a, **k: said.append(text))
    monkeypatch.setattr(commands, "_action_done", lambda *a, **k: None)
    state = _state()
    commands.handle("can you be quiet for 20 minutes", None, state)
    assert state.muted is True
    assert state.focus_until is not None
    assert "20 minutes" in said[-1]


def test_muted_she_reminds_once_not_every_minute(monkeypatch):
    said = []
    monkeypatch.setattr(commands, "_say", lambda state, text, *a, **k: said.append(text))
    monkeypatch.setattr(commands, "_action_done", lambda *a, **k: None)
    state = _state()
    commands.handle("be quiet", None, state)
    clock = [1000.0]
    monkeypatch.setattr(commands.time, "monotonic", lambda: clock[0])
    for _ in range(5):  # a TV talking for five minutes
        commands.handle("and then the hokage said", None, state)
        clock[0] += 61
    assert said.count(commands._MUTED_REMINDER) == 1


# --------------------------------------------------------- stt hallucination --


@pytest.mark.parametrize("heard", [
    "Thank you very much. Thank you very much. Thank you very much. Thank you.",
    "Please like, comment and subscribe.",
    "I will be able to do this in a moment. I will be able to do this in a moment. I will be able to do this in a moment.",
    "Thanks for watching!",
])
def test_background_sound_boilerplate_is_dropped(heard):
    assert stt_filter.clean_transcript(heard) == ""


@pytest.mark.parametrize("heard", ["Thank you very much.", "Thank you.", "open notepad", "Mute yourself. Mute."])
def test_real_lines_survive(heard):
    assert stt_filter.clean_transcript(heard) == heard


def test_a_loop_inside_a_real_request_is_kept_once():
    assert stt_filter.clean_transcript("play music. play music. play music. and open chrome") == "play music. and open chrome"


def test_segment_quality_signals():
    assert stt_filter.keep_segment(0.1, -0.3, 1.5)
    assert not stt_filter.keep_segment(0.1, -0.3, 3.1)      # a decode loop
    assert not stt_filter.keep_segment(0.45, -1.4, 1.5)     # unsure it was speech at all
    assert stt_filter.keep_segment(0.1, -1.4, 1.5)          # mumbled but clearly speech
    assert stt_filter.keep_segment(0.2)                     # no signals: never dropped


def test_whisper_path_applies_the_filter(monkeypatch):
    from nikki.interaction import stt

    seg = lambda text, nsp=0.05, lp=-0.2, cr=1.4: SimpleNamespace(text=text, no_speech_prob=nsp, avg_logprob=lp, compression_ratio=cr)  # noqa: E731
    model = SimpleNamespace(transcribe=lambda *a, **k: ([seg(" Thank you very much."), seg(" Thank you very much."),
                                                          seg(" Thank you very much.")], None))
    audio = SimpleNamespace(get_raw_data=lambda **k: b"\0\0" * 1600)
    assert stt._transcribe_whisper(audio, model) == ""


# --------------------------------------------------------------- resources --


def test_memory_pressure_steps_the_profile_down():
    assert resources.profile_for(32.0, 12.0) == "high"
    assert resources.profile_for(32.0, 1.5) == "balanced"
    assert resources.profile_for(16.0, 1.0) == "low"
    assert resources.profile_for(7.8, 0.5) == "low"
    assert resources.profile_for(32.0, None) == "high"
    assert resources.profile_for(32.0, 0.0) == "high"  # unknown free memory never steps down


def test_a_4gb_machine_gets_the_smallest_models(monkeypatch):
    monkeypatch.delenv("NIKKI_PERFORMANCE_PROFILE", raising=False)
    monkeypatch.setattr(resources, "total_ram_gb", lambda: 3.9)
    assert resources.tiny_machine()
    monkeypatch.setattr(resources, "total_ram_gb", lambda: 7.8)
    assert not resources.tiny_machine()
    monkeypatch.setattr(resources, "total_ram_gb", lambda: 0.0)
    assert not resources.tiny_machine()
    monkeypatch.setattr(resources, "total_ram_gb", lambda: 3.9)
    monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", "balanced")
    assert not resources.tiny_machine()


def test_a_tiny_machine_defaults_to_the_2d_avatar_but_keeps_a_saved_choice(monkeypatch, tmp_path):
    from nikki.avatar.appearance import Appearance

    monkeypatch.setattr(resources, "tiny_machine", lambda: True)
    assert Appearance(tmp_path / "fresh.json").avatar_mode == "2d"
    saved = tmp_path / "saved.json"
    saved.write_text('{"avatar_mode": "3d"}', encoding="utf-8")
    assert Appearance(saved).avatar_mode == "3d"


def test_the_slim_installer_skips_torch_unless_omnivoice_is_asked_for(monkeypatch):
    """Kokoro is her voice on every machine now, so the bootstrapper fetches
    the light stack everywhere -- even a big GPU machine -- and torch only
    for NIKKI_TTS_BACKEND=omnivoice."""
    sys.path.insert(0, "scripts")
    try:
        import bootstrap_dependencies as boot
    finally:
        sys.path.remove("scripts")
    monkeypatch.delenv("NIKKI_TTS_BACKEND", raising=False)
    monkeypatch.setattr(boot, "_cuda_available", lambda: True)
    monkeypatch.setattr(boot, "_total_ram_gb", lambda: 31.7)
    assert boot.light_install()
    assert "torch" not in boot._key_imports()
    assert not any(p.startswith("torch") for p in boot.PACKAGES_LIGHT)
    names = " ".join(boot.PACKAGES_LIGHT)
    assert "onnxruntime" in names and "phonemizer" in names and "espeakng-loader" in names
    monkeypatch.setenv("NIKKI_TTS_BACKEND", "omnivoice")
    assert not boot.light_install()


def test_startup_does_not_import_the_heavy_optional_stacks():
    """mediapipe (+matplotlib) and playwright cost ~7 s and ~60 MB at startup
    when they were imported at module level; they load on first use now."""
    code = (
        "import os, sys; os.environ['NIKKI_STT_BACKEND']='google'; os.environ['NIKKI_EMBED_MODEL']='off';"
        "import nikki.ui.bubble;"
        "heavy=[m for m in ('mediapipe','matplotlib','playwright','torch','transformers','omnivoice','faster_whisper') if m in sys.modules];"
        "print('HEAVY=' + ','.join(heavy))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=180)
    assert out.returncode == 0, out.stderr[-2000:]
    marker = [line for line in out.stdout.splitlines() if line.startswith("HEAVY=")]
    assert marker == ["HEAVY="], f"imported at startup: {marker}"
