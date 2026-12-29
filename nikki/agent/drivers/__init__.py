from __future__ import annotations

import os
import sys
from typing import Optional

from nikki.agent.drivers.base import ComputerDriver, NotSupported, Observation

BACKEND_ENV = "NIKKI_COMPUTER_BACKEND"
_driver: Optional[ComputerDriver] = None


def _default_windows_backend() -> str:
    return "python"


def selected_backend(backend: Optional[str] = None) -> str:
    raw = backend if backend is not None else os.getenv(BACKEND_ENV, "")
    value = str(raw or "").strip().lower()
    if not value:
        return _default_windows_backend() if sys.platform.startswith("win") else "python"
    if value not in ("python", "native"):
        raise ValueError(f"Unknown {BACKEND_ENV}={value!r}; expected 'python' or 'native'.")
    return value


def make_driver(platform: Optional[str] = None, backend: Optional[str] = None) -> ComputerDriver:
    plat = platform or sys.platform
    if plat.startswith("win"):
        chosen = selected_backend(backend)
        if chosen == "native":
            from nikki.agent.drivers.rust_ctl import RustControlDriver

            return RustControlDriver()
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


def reset_driver() -> None:
    """Shut down (best-effort) and clear the cached driver so env changes take effect."""
    global _driver
    prev, _driver = _driver, None
    if prev is not None:
        shutdown = getattr(prev, "shutdown", None)
        if callable(shutdown):
            try:
                shutdown()
            except Exception:
                pass


__all__ = [
    "BACKEND_ENV",
    "ComputerDriver",
    "NotSupported",
    "Observation",
    "get_driver",
    "make_driver",
    "reset_driver",
    "selected_backend",
    "set_driver",
]
