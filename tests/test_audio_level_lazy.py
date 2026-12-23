"""Tests for lazy sounddevice/numpy loading in nikki/perception/audio_level.py."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from nikki.core import permissions
from nikki.perception import audio_level

ROOT = Path(__file__).resolve().parent.parent


def _env(tmp_path: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("NIKKI_")}
    env["NIKKI_DATA_DIR"] = str(tmp_path / "data")
    env["PYTEST_CURRENT_TEST"] = "fresh-interpreter"
    env["QT_QPA_PLATFORM"] = "offscreen"
    return env


def _fresh(code: str, tmp_path: Path, timeout: int = 60) -> dict:
    out = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env=_env(tmp_path),
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    assert out.returncode == 0, out.stdout + out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


class _FakeStream:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.started = False
        self.stopped = False
        self.closed = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def close(self, ignore_errors: bool = False):
        self.closed = True


def test_import_audio_level_does_not_load_sounddevice_or_numpy(tmp_path):
    code = (
        "import json, sys\n"
        "import nikki.perception.audio_level\n"
        "print(json.dumps({\n"
        "    'sounddevice': 'sounddevice' in sys.modules,\n"
        "    'numpy': 'numpy' in sys.modules,\n"
        "}))\n"
    )
    loaded = _fresh(code, tmp_path)
    assert loaded == {"sounddevice": False, "numpy": False}


def test_start_loads_sounddevice_and_numpy_and_callback_updates_level(tmp_path):
    code = (
        "import json, sys, types\n"
        "from nikki.core import permissions\n"
        "permissions.is_granted = lambda _name: True\n"
        "from nikki.perception import audio_level\n"
        "before = {\n"
        "    'sounddevice': 'sounddevice' in sys.modules,\n"
        "    'numpy': 'numpy' in sys.modules,\n"
        "}\n"
        "created = []\n"
        "class FakeStream:\n"
        "    def __init__(self, **kw):\n"
        "        self.kw = kw\n"
        "        self.started = False\n"
        "        self.stopped = False\n"
        "        self.closed = False\n"
        "    def start(self):\n"
        "        self.started = True\n"
        "    def stop(self):\n"
        "        self.stopped = True\n"
        "    def close(self, ignore_errors=False):\n"
        "        self.closed = True\n"
        "fake_sd = types.ModuleType('sounddevice')\n"
        "fake_sd.InputStream = lambda **kw: (created.append(FakeStream(**kw)) or created[-1])\n"
        "sys.modules['sounddevice'] = fake_sd\n"
        "meter = audio_level.LevelMeter()\n"
        "meter.start()\n"
        "after_start = {\n"
        "    'is_running': meter.is_running,\n"
        "    'stream_count': len(created),\n"
        "    'started': created[0].started,\n"
        "    'channels': created[0].kw['channels'],\n"
        "    'samplerate': created[0].kw['samplerate'],\n"
        "    'numpy_cached': meter._np is not None,\n"
        "    'numpy_loaded': 'numpy' in sys.modules,\n"
        "    'sd_real_is_fake': audio_level.sd.__dict__['_real'] is fake_sd,\n"
        "}\n"
        "import numpy as np\n"
        "created[0].kw['callback'](np.full((160, 1), 0.04, dtype=np.float32), 160, None, None)\n"
        "level_after_cb = round(meter.level, 6)\n"
        "meter.stop()\n"
        "after_stop = {\n"
        "    'is_running': meter.is_running,\n"
        "    'level': meter.level,\n"
        "    'stopped': created[0].stopped,\n"
        "    'closed': created[0].closed,\n"
        "}\n"
        "print(json.dumps({\n"
        "    'before': before,\n"
        "    'after_start': after_start,\n"
        "    'level_after_cb': level_after_cb,\n"
        "    'after_stop': after_stop,\n"
        "}))\n"
    )
    result = _fresh(code, tmp_path)
    assert result["before"] == {"sounddevice": False, "numpy": False}
    assert result["after_start"] == {
        "is_running": True,
        "stream_count": 1,
        "started": True,
        "channels": 1,
        "samplerate": 16_000,
        "numpy_cached": True,
        "numpy_loaded": True,
        "sd_real_is_fake": True,
    }
    assert result["level_after_cb"] == pytest.approx(0.04 * 15.0, abs=1e-6)
    assert result["after_stop"] == {
        "is_running": False,
        "level": 0.0,
        "stopped": True,
        "closed": True,
    }


def test_start_handles_missing_sounddevice_gracefully(tmp_path):
    code = (
        "import json, sys\n"
        "sys.modules['sounddevice'] = None\n"
        "from nikki.core import permissions\n"
        "permissions.is_granted = lambda _name: True\n"
        "from nikki.perception import audio_level\n"
        "meter = audio_level.LevelMeter()\n"
        "meter.start()\n"
        "meter.start(device=0)\n"
        "print(json.dumps({\n"
        "    'is_running': meter.is_running,\n"
        "    'level': meter.level,\n"
        "    'sd_real_is_none': audio_level.sd.__dict__['_real'] is None,\n"
        "}))\n"
    )
    result = _fresh(code, tmp_path)
    assert result == {"is_running": False, "level": 0.0, "sd_real_is_none": True}


def test_start_handles_missing_numpy_gracefully(tmp_path):
    code = (
        "import json, sys, types\n"
        "sys.modules['numpy'] = None\n"
        "called = []\n"
        "fake_sd = types.ModuleType('sounddevice')\n"
        "fake_sd.InputStream = lambda **kw: called.append(kw)\n"
        "sys.modules['sounddevice'] = fake_sd\n"
        "from nikki.core import permissions\n"
        "permissions.is_granted = lambda _name: True\n"
        "from nikki.perception import audio_level\n"
        "meter = audio_level.LevelMeter()\n"
        "meter.start()\n"
        "print(json.dumps({\n"
        "    'is_running': meter.is_running,\n"
        "    'level': meter.level,\n"
        "    'input_stream_called': bool(called),\n"
        "}))\n"
    )
    result = _fresh(code, tmp_path)
    assert result == {"is_running": False, "level": 0.0, "input_stream_called": False}


def test_stop_resets_level_and_is_running(monkeypatch):
    import numpy as np

    fake = _FakeStream()
    monkeypatch.setattr(permissions, "is_granted", lambda _name: True)
    monkeypatch.setattr(audio_level, "sd", SimpleNamespace(InputStream=lambda **kw: fake))

    meter = audio_level.LevelMeter()
    assert meter.is_running is False
    meter.start()
    assert meter.is_running is True

    meter._callback(np.full((160, 1), 0.05, dtype=np.float32), 160, None, None)
    assert meter.level == pytest.approx(0.05 * 15.0, abs=1e-6)

    meter.stop()
    assert fake.stopped is True
    assert fake.closed is True
    assert meter.is_running is False
    assert meter.level == 0.0


def test_start_caches_numpy_for_callbacks(monkeypatch):
    import numpy as np

    fake = _FakeStream()
    monkeypatch.setattr(permissions, "is_granted", lambda _name: True)
    monkeypatch.setattr(audio_level, "sd", SimpleNamespace(InputStream=lambda **kw: fake))

    meter = audio_level.LevelMeter()
    meter.start()
    assert meter._np is np

    def _unexpected_get_np():
        raise AssertionError("_get_np should not be called after start() caches self._np")

    monkeypatch.setattr(meter, "_get_np", _unexpected_get_np)
    meter._callback(np.full((160, 1), 0.03, dtype=np.float32), 160, None, None)
    assert meter.level == pytest.approx(0.03 * 15.0, abs=1e-6)
    meter.stop()


def test_lazy_sounddevice_proxy_monkeypatch_and_delattr():
    proxy = audio_level._LazySoundDevice()
    proxy.__dict__["_real"] = SimpleNamespace(InputStream="real")

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(proxy, "InputStream", "fake")
        assert proxy.InputStream == "fake"
    assert proxy.InputStream == "real"

    proxy.InputStream = "override"
    assert proxy.__dict__["_real"].InputStream == "override"
    del proxy.InputStream
    assert proxy.InputStream == "real"
