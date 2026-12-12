"""Deterministic Risk Engine for MCP tool execution in Nikki.
Categorizes actions into Read-Only, Reversible, or Destructive execution modes.
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Dict


class RiskMode(str, Enum):
    READ_ONLY = "read_only"
    REVERSIBLE = "reversible"
    DESTRUCTIVE = "destructive"


_TOOL_RISK_MAP: Dict[str, RiskMode] = {
    "get_wifi_details": RiskMode.READ_ONLY,
    "ping_host": RiskMode.READ_ONLY,
    "flush_dns_cache": RiskMode.REVERSIBLE,

    "search_files": RiskMode.READ_ONLY,
    "read_file": RiskMode.READ_ONLY,
    "create_folder_backup": RiskMode.REVERSIBLE,
    "organize_downloads": RiskMode.REVERSIBLE,

    "detailed_system_summary": RiskMode.READ_ONLY,
    "list_matching_processes": RiskMode.READ_ONLY,
    "kill_process": RiskMode.DESTRUCTIVE,

    "set_display_brightness": RiskMode.READ_ONLY,
    "toggle_microphone_mute": RiskMode.REVERSIBLE,

    "get_git_status": RiskMode.READ_ONLY,
    "get_git_diff_summary": RiskMode.READ_ONLY,
    "run_project_tests": RiskMode.READ_ONLY,
    "diagnose_terminal_error": RiskMode.READ_ONLY,
    "open_editor_file": RiskMode.READ_ONLY,

    "get_open_browser_tabs": RiskMode.READ_ONLY,
    "fetch_webpage_summary": RiskMode.READ_ONLY,
    "open_url_in_browser": RiskMode.REVERSIBLE,
}


class RiskEngine:
    """Evaluates the risk profile and required confirmation mode for tool calls."""

    @staticmethod
    def evaluate(tool_name: str, arguments: Dict[str, Any]) -> RiskMode:
        mode = _TOOL_RISK_MAP.get(tool_name, RiskMode.DESTRUCTIVE)

        if tool_name == "organize_downloads" and arguments.get("dry_run", True):
            return RiskMode.READ_ONLY

        if tool_name == "kill_process":
            pid = arguments.get("pid")
            if not isinstance(pid, int) or pid <= 0:
                return RiskMode.DESTRUCTIVE

        return mode

    @staticmethod
    def classify_agent_action(action: Any, element: Any = None, context: Any = None, policy: Any = None) -> Any:
        from nikki.agent.policy import classify

        return classify(action, element, context, policy)
