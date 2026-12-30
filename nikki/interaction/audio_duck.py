"""Turn other apps' sound down while Nikki listens.

Music playing while you talk to her raised the speech threshold (the
recognizer's background-noise adjustment) above your own voice, so a tap
ended in "I didn't hear anything." While the mic is open, every other app
that is actually making sound is lowered to DUCK_LEVEL of its volume, and
put back exactly as it was afterwards. The levels to restore are written to
data/ducked.json first, so if Nikki stops mid-listen the next start puts
them back (restore_leftovers).

Windows only (pycaw, already used by music_sense); NIKKI_DUCK_WHILE_LISTENING
=false turns it off. Any audio-API problem just means no ducking.
"""
from __future__ import annotations

import os
from contextlib import contextmanager

from nikki.core.config import DATA_DIR
from nikki.core.save import load_json, save_json_atomic

DUCK_LEVEL = 0.2
_PEAK_PLAYING = 0.01
DUCKED_FILE = DATA_DIR / "ducked.json"


def enabled() -> bool:
    return os.name == "nt" and os.getenv("NIKKI_DUCK_WHILE_LISTENING", "true").strip().lower() != "false"


def _com_init() -> bool:
    try:
        from comtypes import CoInitialize

        CoInitialize()
        return True
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.audio_duck:37", _nikki_exc)
        return False


def _com_uninit(initialized: bool) -> None:
    if not initialized:
        return
    try:
        from comtypes import CoUninitialize

        CoUninitialize()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.audio_duck:48", _nikki_exc)


def _playing_sessions():
    """(process name, SimpleAudioVolume) for other apps making sound now."""
    from pycaw.pycaw import AudioUtilities, IAudioMeterInformation

    own_pid = os.getpid()
    for session in AudioUtilities.GetAllSessions():
        try:
            proc = session.Process
            if proc is None or proc.pid == own_pid:
                continue
            meter = session._ctl.QueryInterface(IAudioMeterInformation)
            if meter.GetPeakValue() < _PEAK_PLAYING:
                continue
            yield proc.name(), session.SimpleAudioVolume
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("interaction.audio_duck:66", _nikki_exc)
            continue


@contextmanager
def ducked():
    """Lower other apps' sound for the duration of the block."""
    restore: list[tuple[str, object, float]] = []
    initialized = False
    if enabled():
        initialized = _com_init()
        try:
            for name, volume in _playing_sessions():
                level = float(volume.GetMasterVolume())
                restore.append((name, volume, level))
            if restore:
                save_json_atomic(DUCKED_FILE, [{"name": n, "level": lv} for n, _v, lv in restore])
                for _name, volume, level in restore:
                    volume.SetMasterVolume(level * DUCK_LEVEL, None)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("interaction.audio_duck:85", _nikki_exc)
    try:
        yield len(restore)
    finally:
        for _name, volume, level in restore:
            try:
                volume.SetMasterVolume(level, None)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.audio_duck:93", _nikki_exc)
        if restore:
            try:
                DUCKED_FILE.unlink(missing_ok=True)
            except OSError:
                pass
        _com_uninit(initialized)


def restore_leftovers() -> int:
    """At startup: put back volumes a listen lowered but never restored
    (Nikki closed or crashed mid-listen). Returns how many were restored."""
    saved = load_json(DUCKED_FILE, [])
    if not saved or not enabled():
        return 0
    levels = {e["name"]: float(e["level"]) for e in saved if isinstance(e, dict) and "name" in e and "level" in e}
    restored = 0
    initialized = _com_init()
    try:
        from pycaw.pycaw import AudioUtilities

        for session in AudioUtilities.GetAllSessions():
            try:
                proc = session.Process
                if proc is not None and proc.name() in levels:
                    session.SimpleAudioVolume.SetMasterVolume(levels[proc.name()], None)
                    restored += 1
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.audio_duck:121", _nikki_exc)
                continue
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.audio_duck:123", _nikki_exc)
    finally:
        _com_uninit(initialized)
        try:
            DUCKED_FILE.unlink(missing_ok=True)
        except OSError:
            pass
    return restored
