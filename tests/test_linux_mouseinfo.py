import runpy
import sys
from pathlib import Path

import pytest

INIT = Path(__file__).resolve().parent.parent / "nikki" / "__init__.py"


def test_linux_blocks_mouseinfo_because_it_exits_the_app_without_tkinter(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setitem(sys.modules, "mouseinfo", None)
    monkeypatch.delitem(sys.modules, "mouseinfo")
    runpy.run_path(str(INIT))
    with pytest.raises(ImportError):
        import mouseinfo  # noqa: F401


def test_other_systems_are_left_alone(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "mouseinfo", None)
    monkeypatch.delitem(sys.modules, "mouseinfo")
    runpy.run_path(str(INIT))
    assert "mouseinfo" not in sys.modules
