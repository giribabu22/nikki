"""The platform seam under the Windows adapter: one interface per operating
system. Policy and approvals run before any driver call; a driver only acts."""
from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional

from nikki.agent.browser_session import AgentError


class NotSupported(AgentError):
    def __init__(self, platform: str, operation: str = "") -> None:
        what = f" ({operation})" if operation else ""
        super().__init__(
            "not_supported",
            f"Computer control{what} isn't available on {platform} yet.",
        )
        self.platform = platform
        self.operation = operation


@dataclass
class Observation:
    window: str = ""
    hwnd: Optional[int] = None
    summary: str = ""
    elements: tuple = ()
    screenshot_b64: str = ""
    taken_at: float = field(default_factory=time.time)
    raw: dict[str, Any] = field(default_factory=dict)


class ComputerDriver(ABC):
    name = "base"
    platform = ""

    @property
    def available(self) -> bool:
        return True

    @abstractmethod
    def observe(self, window: str = "", screenshot: bool = False) -> Observation: ...

    @abstractmethod
    def list_windows(self) -> dict: ...

    @abstractmethod
    def focus(self, app: str) -> dict: ...

    @abstractmethod
    def click_control(self, window: str, control: str) -> dict: ...

    @abstractmethod
    def click_point(self, x: Any, y: Any, *, button: str = "left", clicks: int = 1, window: str = "") -> dict: ...

    @abstractmethod
    def type_into(self, window: str, control: str, text: str, replace: bool = False) -> dict: ...

    @abstractmethod
    def send_keys(self, window: str, text: str, press_enter: bool = False) -> dict: ...

    @abstractmethod
    def hotkey(self, window: str, keys: Any) -> dict: ...

    @abstractmethod
    def scroll(self, x: Any, y: Any, delta: Any, window: str = "") -> dict: ...

    @abstractmethod
    def drag(self, x1: Any, y1: Any, x2: Any, y2: Any, window: str = "") -> dict: ...

    @abstractmethod
    def move(self, x: Any, y: Any, window: str = "") -> dict: ...

    @abstractmethod
    def wait(self, window: str, timeout_s: float = 10.0) -> dict: ...

    @abstractmethod
    def open_app(self, app: str) -> dict: ...

    @abstractmethod
    def close_app(self, app: str) -> dict: ...

    @abstractmethod
    def manage_window(self, app: str, action: str, side: str = "") -> dict: ...

    @abstractmethod
    def screen_info(self) -> dict: ...

    @abstractmethod
    def clipboard_read(self) -> dict: ...

    @abstractmethod
    def clipboard_write(self, text: str) -> dict: ...


DRIVER_OPERATIONS = tuple(
    n for n, v in vars(ComputerDriver).items()
    if getattr(v, "__isabstractmethod__", False)
)
