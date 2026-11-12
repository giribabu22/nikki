"""Upgrade 2, hearing. Live logs: "I didn't hear anything." after 7 of ~22
taps, several with music playing (the recognizer's noise adjustment pushed
the speech bar above the user's voice)."""
import sys
import types

from nikki.interaction import audio_duck, stt


class _Volume:
    def __init__(self, level):
        self.level = level

    def GetMasterVolume(self):
        return self.level

    def SetMasterVolume(self, level, _ctx):
        self.level = level


def _fake_audio(monkeypatch, tmp_path, sessions):
    monkeypatch.setattr(audio_duck, "enabled", lambda: True)
    monkeypatch.setattr(audio_duck, "_com_init", lambda: False)
    monkeypatch.setattr(audio_duck, "_playing_sessions", lambda: iter(sessions))
    monkeypatch.setattr(audio_duck, "DUCKED_FILE", tmp_path / "ducked.json")


def test_other_apps_are_lowered_while_listening_and_restored(monkeypatch, tmp_path):
    spotify = _Volume(0.8)
    _fake_audio(monkeypatch, tmp_path, [("Spotify.exe", spotify)])
    with audio_duck.ducked() as count:
        assert count == 1
        assert spotify.level == 0.8 * audio_duck.DUCK_LEVEL
        assert audio_duck.DUCKED_FILE.exists()  # a crash here can be undone next start
    assert spotify.level == 0.8
    assert not audio_duck.DUCKED_FILE.exists()


def test_volume_is_restored_even_when_listening_fails(monkeypatch, tmp_path):
    chrome = _Volume(0.5)
    _fake_audio(monkeypatch, tmp_path, [("chrome.exe", chrome)])
    try:
        with audio_duck.ducked():
            raise OSError("mic unplugged")
    except OSError:
        pass
    assert chrome.level == 0.5


def test_ducking_off_touches_nothing(monkeypatch, tmp_path):
    vlc = _Volume(1.0)
    _fake_audio(monkeypatch, tmp_path, [("vlc.exe", vlc)])
    monkeypatch.setattr(audio_duck, "enabled", lambda: False)
    with audio_duck.ducked() as count:
        assert count == 0
        assert vlc.level == 1.0


def test_leftover_volumes_are_restored_at_startup(monkeypatch, tmp_path):
    _fake_audio(monkeypatch, tmp_path, [])
    audio_duck.DUCKED_FILE.write_text('[{"name": "Spotify.exe", "level": 0.7}]', encoding="utf-8")
    spotify = _Volume(0.14)
    session = types.SimpleNamespace(Process=types.SimpleNamespace(name=lambda: "Spotify.exe"), SimpleAudioVolume=spotify)
    fake = types.ModuleType("pycaw.pycaw")
    fake.AudioUtilities = types.SimpleNamespace(GetAllSessions=lambda: [session])
    monkeypatch.setitem(sys.modules, "pycaw", types.ModuleType("pycaw"))
    monkeypatch.setitem(sys.modules, "pycaw.pycaw", fake)
    assert audio_duck.restore_leftovers() == 1
    assert spotify.level == 0.7
    assert not audio_duck.DUCKED_FILE.exists()


def test_each_listen_starts_from_the_quiet_room_threshold(monkeypatch):
    monkeypatch.setattr(stt, "_baseline_threshold", 120.0)
    stt._recognizer.energy_threshold = 3900.0  # left high by a listen next to loud music
    seen = {}

    class _Mic:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_listen(source, phrase_time_limit=None, timeout=None):
        seen["threshold"] = stt._recognizer.energy_threshold
        raise stt.sr.WaitTimeoutError()

    monkeypatch.setattr(stt, "_microphone", lambda: _Mic())
    monkeypatch.setattr(stt._recognizer, "listen", fake_listen)
    monkeypatch.setattr(stt.audio_duck, "enabled", lambda: False)
    assert stt.listen(timeout=0.1) is None
    assert seen["threshold"] == 120.0
