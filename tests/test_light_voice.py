"""The light voice (Windows' built-in speech) and the voice model's idle unload."""
import queue
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from nikki.core import resources
from nikki.interaction import light_voice, tts


# -- pure helpers ----------------------------------------------------------------

@pytest.mark.parametrize("speed, rate", [(1.0, 0), (1.2, 2), (0.8, -2), (5.0, 10), (0.0, -10), ("x", 0)])
def test_speed_maps_to_a_clamped_sapi_rate(speed, rate):
    assert light_voice.rate_for(speed) == rate


def test_voice_choice_prefers_a_known_voice_then_any_female_then_default():
    voices = [("Microsoft David Desktop", "Male"), ("Microsoft Zira Desktop", "Female")]
    assert light_voice.pick_voice(voices) == 1
    assert light_voice.pick_voice([("Some Voice", "Male"), ("Other", "Female")]) == 1
    assert light_voice.pick_voice([("Some Voice", "Male")]) is None
    assert light_voice.pick_voice([]) is None


def test_it_is_unavailable_off_windows(monkeypatch):
    monkeypatch.setattr(light_voice.sys, "platform", "linux")
    assert light_voice.installed() is False


# -- when she uses it ---------------------------------------------------------------

@pytest.fixture
def light_installed(monkeypatch):
    monkeypatch.setattr(light_voice, "installed", lambda: True)
    monkeypatch.delenv("NIKKI_TTS_BACKEND", raising=False)
    resources.profile.cache_clear()
    yield
    resources.profile.cache_clear()


def test_low_ram_uses_the_light_voice_and_big_machines_do_not(light_installed, monkeypatch):
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", True)
    monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", "low")
    assert tts._wants_light_voice() is True
    resources.profile.cache_clear()
    monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", "high")
    assert tts._wants_light_voice() is False


def test_it_covers_for_a_missing_omnivoice(light_installed, monkeypatch):
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", False)
    monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", "high")
    assert tts._wants_light_voice() is True


@pytest.mark.parametrize("backend, expected", [("light", True), ("omnivoice", False)])
def test_the_setting_decides_outright(light_installed, monkeypatch, backend, expected):
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", not expected)
    monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", "low" if not expected else "high")
    monkeypatch.setenv("NIKKI_TTS_BACKEND", backend)
    assert tts._wants_light_voice() is expected


def test_without_pywin32_it_is_never_chosen(monkeypatch):
    monkeypatch.setattr(light_voice, "installed", lambda: False)
    monkeypatch.setenv("NIKKI_TTS_BACKEND", "light")
    assert tts._wants_light_voice() is False


def test_a_light_voice_counts_as_having_a_voice(monkeypatch):
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", False)
    monkeypatch.setattr(tts, "_LIGHT_VOICE", False)
    assert tts.voice_available() is False
    monkeypatch.setattr(tts, "_LIGHT_VOICE", True)
    assert tts.voice_available() is True


def test_it_needs_no_voice_prompt():
    assert tts._load_or_bootstrap_voice(light_voice.LightVoice(24000)) is None


# -- the worker: light voice, and unloading an idle model ----------------------------

class _Model:
    def generate(self, **_kwargs):
        return [np.zeros(2400, dtype=np.float32)]


@pytest.fixture
def worker_rig(monkeypatch):
    """A real tts._worker on a private queue, with playback faked (each line
    is "played" instantly) and a shutdown at teardown."""
    loads, freed = [], []
    monkeypatch.setattr(tts, "_queue", queue.Queue())
    monkeypatch.setattr(tts, "_in_flight", 0)
    monkeypatch.setattr(tts, "_free_voice_memory", lambda: freed.append(1))
    monkeypatch.setattr(tts, "_load_or_bootstrap_voice", lambda m, voice=None: object())

    def fake_play_loop(playback, _listener):
        while True:
            playback.get()[-1].set()

    monkeypatch.setattr(tts, "_play_loop", fake_play_loop)
    state = {"model": _Model()}
    monkeypatch.setattr(tts, "_load_model", lambda: (loads.append(1), state["model"])[1])
    threads = []

    def start(idle_s):
        monkeypatch.setattr(tts, "_idle_unload_s", lambda: idle_s)
        worker = threading.Thread(target=tts._worker, daemon=True)
        worker.start()
        threads.append(worker)
        return worker

    def say(text):
        done = tts._Done(said=None)
        tts._in_flight += 1
        tts._queue.put((text, 1.0, 1.0, None, None, None, 1.0, done))
        assert done.wait(5), "the worker never finished the line"

    yield SimpleNamespace(start=start, say=say, loads=loads, freed=freed, state=state)
    tts._queue.put(None)
    for worker in threads:
        worker.join(timeout=5)


def test_an_idle_worker_unloads_the_model_and_reloads_it_for_the_next_line(worker_rig):
    worker_rig.start(idle_s=0.2)
    worker_rig.say("first")
    assert len(worker_rig.loads) == 1
    for _ in range(100):  # the idle spell passes: the model is dropped
        if worker_rig.freed:
            break
        time.sleep(0.05)
    assert worker_rig.freed, "the model was never unloaded"
    worker_rig.say("second")
    assert len(worker_rig.loads) == 2  # reloaded on demand, and the line was still spoken


def test_unloading_is_off_by_default_on_a_big_machine(worker_rig):
    worker_rig.start(idle_s=0.0)
    worker_rig.say("hello")
    time.sleep(0.4)
    worker_rig.say("again")
    assert worker_rig.loads == [1] and worker_rig.freed == []


def test_the_light_voice_is_never_unloaded(worker_rig):
    worker_rig.state["model"] = light_voice.LightVoice(24000)  # costs nothing to keep
    worker_rig.state["model"].generate = lambda **_k: [np.zeros(2400, dtype=np.float32)]
    worker_rig.start(idle_s=0.1)
    worker_rig.say("hello")
    time.sleep(0.5)
    assert worker_rig.freed == []


def test_a_failed_reload_releases_the_line_and_the_worker_survives(worker_rig):
    worker = worker_rig.start(idle_s=0.1)
    worker_rig.say("first")
    for _ in range(100):
        if worker_rig.freed:
            break
        time.sleep(0.05)

    def _broken():
        raise OSError("model files gone")

    tts._load_model = _broken  # restored by the rig's monkeypatch teardown
    done = tts._Done(said=None)
    tts._in_flight += 1
    tts._queue.put(("second", 1.0, 1.0, None, None, None, 1.0, done))
    assert done.wait(5)  # released, not stranded
    assert worker.is_alive()
