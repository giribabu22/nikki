from __future__ import annotations

import sys
from typing import Optional

from nikki.agent.drivers.base import ComputerDriver, NotSupported, Observation

_driver: Optional[ComputerDriver] = None


def make_driver(platform: Optional[str] = None) -> ComputerDriver:
    plat = platform or sys.platform
    if plat.startswith("win"):
        from nikki.agent.drivers.windows import WindowsDriver

        return WindowsDriver()
    if plat == "darwin":
        from nikki.agent.drivers.stubs import MacOSDriver

        return MacOSDriver()
    from nikki.agent.drivers.stubs import LinuxDriver

    return LinuxDriver()


def get_driver() -> ComputerDriver:
    global _driver
    if _driver is None:
        _driver = make_driver()
    return _driver


def set_driver(driver: Optional[ComputerDriver]) -> None:
    global _driver
    _driver = driver


__all__ = ["ComputerDriver", "NotSupported", "Observation", "get_driver", "make_driver", "set_driver"]
