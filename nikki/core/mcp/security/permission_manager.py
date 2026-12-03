"""Permission Manager and Argument Sandboxing for MCP execution."""
from __future__ import annotations

import os
import re
from typing import Any, Dict, Tuple

from nikki.core import permissions as os_permissions

_HOST_RE = re.compile(r"^[a-zA-Z0-9.-]+$")

_SYSTEM_CRITICAL_PIDS = {0, 4}
_PROTECTED_PROCESS_NAMES = frozenset({
    "system", "system idle process", "csrss.exe", "smss.exe", "wininit.exe",
    "services.exe", "lsass.exe", "explorer.exe", "svchost.exe", "winlogon.exe",
    "python.exe"
})

_TOOL_OS_PERMISSION: Dict[str, str] = {
    "flush_dns_cache": "win_control",
    "search_files": "win_control",
    "read_file": "win_control",
    "create_folder_backup": "win_control",
    "organize_downloads": "win_control",
    "detailed_system_summary": "win_control",
    "list_matching_processes": "win_control",
    "kill_process": "win_control",
    "set_display_brightness": "win_control",
    "toggle_microphone_mute": "win_control",
    "open_editor_file": "win_control",
    "get_git_status": "win_control",
    "get_git_diff_summary": "win_control",
    "run_project_tests": "win_control",
    "diagnose_terminal_error": "screen_inspection",
    "get_open_browser_tabs": "browser_tabs",
    "fetch_webpage_summary": "browser_tabs",
    "open_url_in_browser": "browser_tabs",
}


class PermissionManager:
    """Validates arguments, bounds, and permissions before executing any MCP tool."""

    @classmethod
    def validate_http_url(cls, url: str) -> Tuple[bool, str]:
        """Allow only public http/https URLs (rejects file://, localhost, and private IPs)."""
        return os_permissions.validate_public_http_url(url, resolve_dns=False)

    @classmethod
    def validate_tool_call(cls, tool_name: str, arguments: Dict[str, Any]) -> Tuple[bool, str]:
        """Returns (is_allowed, reason)."""
        required_perm = _TOOL_OS_PERMISSION.get(tool_name)
        if required_perm and not os_permissions.is_granted(required_perm):
            return False, f"Permission '{required_perm}' is disabled in Nikki permissions."

        if tool_name == "ping_host":
            host = str(arguments.get("host", "")).strip()
            if not host or not _HOST_RE.match(host):
                return False, f"Invalid or unsafe target host: '{host}'"

        elif tool_name in ("fetch_webpage_summary", "open_url_in_browser"):
            return cls.validate_http_url(str(arguments.get("url", "")))

        elif tool_name == "search_files":
            directory = str(arguments.get("directory", "Documents"))
            if ".." in directory or "/" in directory and "\\" in directory:
                return False, "Path traversal ('..') is not permitted."

        elif tool_name == "read_file":
            file_path = str(arguments.get("file_path", "")).strip()
            if not file_path or ".." in file_path:
                return False, "Invalid or unsafe file_path (path traversal not permitted)."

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
