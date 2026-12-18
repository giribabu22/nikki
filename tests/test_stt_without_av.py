from __future__ import annotations

import subprocess
import sys

_CODE = r"""
import sys, importlib.abc
class Hide(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name == "av" or name.startswith("av."):
            raise ModuleNotFoundError(name)
        return None
sys.meta_path.insert(0, Hide())
from nikki.interaction import stt
stt._stub_av()
import faster_whisper
print("ok", hasattr(sys.modules["av"], "open"))
"""


def test_faster_whisper_imports_when_pyav_is_left_out():
    out = subprocess.run([sys.executable, "-c", _CODE], capture_output=True, text=True, timeout=180)
    assert out.stdout.strip().splitlines()[-1] == "ok False", out.stderr[-500:]


def test_the_real_pyav_is_kept_when_installed(monkeypatch):
    from nikki.interaction import stt

    monkeypatch.delitem(sys.modules, "av", raising=False)
    stt._stub_av()
    assert "av" not in sys.modules or hasattr(sys.modules["av"], "open")
