from __future__ import annotations

from nikki.agent.drivers.base import DRIVER_OPERATIONS, ComputerDriver, NotSupported


class _StubDriver(ComputerDriver):
    @property
    def available(self) -> bool:
        return False


def _refuse(operation: str):
    def method(self, *args, **kwargs):
        raise NotSupported(self.platform, operation)

    method.__name__ = operation
    return method


class LinuxDriver(_StubDriver):
    name = "linux"
    platform = "Linux"


class MacOSDriver(_StubDriver):
    name = "macos"
    platform = "macOS"


for _cls in (LinuxDriver, MacOSDriver):
    for _op in DRIVER_OPERATIONS:
        setattr(_cls, _op, _refuse(_op))
    _cls.__abstractmethods__ = frozenset()
