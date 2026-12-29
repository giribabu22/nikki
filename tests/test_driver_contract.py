from __future__ import annotations

from dataclasses import replace

import pytest

from nikki.agent import drivers
from nikki.agent.drivers.base import DRIVER_OPERATIONS, ComputerDriver, NotSupported
from nikki.agent.drivers.stubs import LinuxDriver, MacOSDriver
from nikki.agent.schemas import AgentAction


@pytest.fixture(autouse=True)
def _reset_driver():
    drivers.set_driver(None)
    yield
    drivers.set_driver(None)


ARGS = {
    "observe": (), "list_windows": (), "focus": ("Notepad",), "click_control": ("w", "c"),
    "click_point": (1, 2), "type_into": ("w", "c", "t"), "send_keys": ("w", "t"),
    "hotkey": ("w", ["ctrl", "s"]), "scroll": (1, 2, 3), "drag": (1, 2, 3, 4), "move": (1, 2),
    "wait": ("w",), "open_app": ("Notepad",), "close_app": ("Notepad",),
    "manage_window": ("Notepad", "minimize"), "screen_info": (), "clipboard_read": (),
    "clipboard_write": ("x",),
}


def test_every_operation_is_covered_by_the_contract():
    assert set(DRIVER_OPERATIONS) == set(ARGS)


@pytest.mark.parametrize("cls", [LinuxDriver, MacOSDriver])
def test_stub_drivers_refuse_every_operation(cls):
    driver = cls()
    assert isinstance(driver, ComputerDriver)
    assert driver.available is False
    for op in DRIVER_OPERATIONS:
        with pytest.raises(NotSupported) as err:
            getattr(driver, op)(*ARGS[op])
        assert err.value.code == "not_supported"
        assert driver.platform in err.value.message


def test_make_driver_picks_by_platform():
    assert drivers.make_driver("darwin").name == "macos"
    assert drivers.make_driver("linux").name == "linux"
    assert drivers.make_driver("win32").name == "rust"


def test_adapter_refuses_desktop_tools_on_an_unsupported_platform():
    from nikki.agent.adapters import WindowsAdapter

    drivers.set_driver(LinuxDriver())
    outcome = WindowsAdapter().call(AgentAction("windows", "app_click", {"window": "w", "control": "c"}))
    assert outcome.ok is False
    assert outcome.error == "not_supported"


def test_adapter_dispatches_migrated_tools_through_the_driver():
    from nikki.agent.adapters import WindowsAdapter

    class Recorder(LinuxDriver):
        available = True

        def __init__(self):
            self.calls = []

        def hotkey(self, window, keys):
            self.calls.append(("hotkey", window, keys))
            return {"window": window, "evidence": "ok"}

        def click_point(self, x, y, *, button="left", clicks=1, window="", expected_hwnd=0, expected_pid=0):
            assert (expected_hwnd, expected_pid) == (7, 70)
            self.calls.append(("point", x, y, button, clicks))
            return {"x": x, "y": y, "button": button}

    rec = Recorder()
    drivers.set_driver(rec)
    adapter = WindowsAdapter()
    assert adapter.call(AgentAction("windows", "app_hotkey", {"window": "W", "keys": ["ctrl", "s"]})).ok
    click = AgentAction("windows", "mouse_double_click", {"x": 3, "y": 4})
    assert adapter.call(click).error == "stale_target"
    assert adapter.call(replace(click, point_target={"hwnd": 7, "pid": 70})).ok
    assert rec.calls == [("hotkey", "W", ["ctrl", "s"]), ("point", 3, 4, "left", 2)]
