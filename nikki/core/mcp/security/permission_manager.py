"""Permission Manager and Argument Sandboxing for MCP execution."""
from __future__ import annotations

import os
import re
from typing import Any, Dict, Tuple

_HOST_RE = re.compile(r"^[a-zA-Z0-9.-]+$")

_SYSTEM_CRITICAL_PIDS = {0, 4}  # System Idle and System
_PROTECTED_PROCESS_NAMES = frozenset({
    "system", "system idle process", "csrss.exe", "smss.exe", "wininit.exe",
    "services.exe", "lsass.exe", "explorer.exe", "svchost.exe", "winlogon.exe",
    "python.exe"  # Protected if it's Nikki itself
})


class PermissionManager:
    """Validates arguments, bounds, and permissions before executing any MCP tool."""

    @classmethod
    def validate_tool_call(cls, tool_name: str, arguments: Dict[str, Any]) -> Tuple[bool, str]:
        """Returns (is_allowed, reason)."""

        if tool_name == "ping_host":
            host = str(arguments.get("host", "")).strip()
            if not host or not _HOST_RE.match(host):
                return False, f"Invalid or unsafe target host: '{host}'"

        elif tool_name == "search_files":
            directory = str(arguments.get("directory", "Documents"))
            if ".." in directory or "/" in directory and "\\" in directory:
                return False, "Path traversal ('..') is not permitted."

        elif tool_name == "kill_process":
            pid = arguments.get("pid")
            if not isinstance(pid, int):
                return False, "A valid integer PID is required to terminate a process."
            if pid in _SYSTEM_CRITICAL_PIDS or pid == os.getpid():
                return False, f"Cannot terminate protected system or current process (PID {pid})."

        elif tool_name == "set_display_brightness":
            level = arguments.get("level")
            if not isinstance(level, (int, float)) or not (0 <= level <= 100):
                return False, "Brightness must be an integer between 0 and 100."

        return True, "Allowed"
