from __future__ import annotations

import sys
import threading
from typing import Optional

from nikki.agent.agent_common import AgentError
from nikki.agent.drivers.base import ComputerDriver, NotSupported, Observation

_driver: Optional[ComputerDriver] = None
_lock = threading.RLock()


def native_selected() -> bool:
    """True where the Rust engine (nikki-ctl) is the desktop driver."""
    return sys.platform.startswith("win")


def make_driver(platform: Optional[str] = None) -> ComputerDriver:
    plat = platform or sys.platform
    if plat.startswith("win"):
        from nikki.agent.drivers.rust_ctl import RustControlDriver

        return RustControlDriver()
    if plat == "darwin":
        from nikki.agent.drivers.stubs import MacOSDriver

        return MacOSDriver()
    from nikki.agent.drivers.stubs import LinuxDriver

    return LinuxDriver()


def get_driver() -> ComputerDriver:
    global _driver
    with _lock:
        if _driver is None:
            _driver = make_driver()
        return _driver


def require_driver(operation: str = "") -> ComputerDriver:
    """The driver, or a clear error where computer control can't work."""
    driver = get_driver()
    if getattr(driver, "available", False):
        return driver
    if getattr(driver, "name", "") == "rust":
        raise AgentError("sidecar_missing", "The Rust engine (nikki-ctl.exe) is missing. Reinstall Nikki, or build it "
                                            "with 'cargo build --release -p nikki-ctl' in the native folder.")
    raise NotSupported(driver.platform, operation)


def set_driver(driver: Optional[ComputerDriver]) -> None:
    global _driver
    with _lock:
        _driver = driver


def reset_driver() -> None:
    """Shut down (best-effort) and clear the cached driver."""
    global _driver
    with _lock:
        prev, _driver = _driver, None
    shutdown = getattr(prev, "shutdown", None)
    if callable(shutdown):
        try:
            shutdown()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("agent.drivers:68", _nikki_exc)


__all__ = [
    "ComputerDriver",
    "NotSupported",
    "Observation",
    "get_driver",
    "make_driver",
    "native_selected",
    "require_driver",
    "reset_driver",
    "set_driver",
]
