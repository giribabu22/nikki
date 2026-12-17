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


class RiskLevel(str, Enum):
    READ_ONLY = "read_only"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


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

    "set_display_brightness": RiskMode.REVERSIBLE,
    "toggle_microphone_mute": RiskMode.REVERSIBLE,

    "get_git_status": RiskMode.READ_ONLY,
    "get_git_diff_summary": RiskMode.READ_ONLY,
    "run_project_tests": RiskMode.REVERSIBLE,
    "diagnose_terminal_error": RiskMode.READ_ONLY,
    "open_editor_file": RiskMode.READ_ONLY,

    "get_open_browser_tabs": RiskMode.READ_ONLY,
    "fetch_webpage_summary": RiskMode.READ_ONLY,
    "open_url_in_browser": RiskMode.REVERSIBLE,
}

# Phase 5B Office & Comms tools are kept in a separate map so existing
# test_tool_registry.py invariants over _TOOL_RISK_MAP remain intact.
_INTEGRATION_TOOL_RISK_MAP: Dict[str, RiskMode] = {
    "read_docx": RiskMode.READ_ONLY,
    "read_xlsx": RiskMode.READ_ONLY,
    "read_pdf": RiskMode.READ_ONLY,
    "email_list": RiskMode.READ_ONLY,
    "email_read": RiskMode.READ_ONLY,

    "fill_docx": RiskMode.REVERSIBLE,
    "write_xlsx": RiskMode.REVERSIBLE,
    "email_draft": RiskMode.REVERSIBLE,

    "email_send": RiskMode.DESTRUCTIVE,
    "calendar_create_event": RiskMode.DESTRUCTIVE,
}

_INTEGRATION_RISK_LEVELS: Dict[str, RiskLevel] = {
    "read_docx": RiskLevel.READ_ONLY,
    "read_xlsx": RiskLevel.READ_ONLY,
    "read_pdf": RiskLevel.READ_ONLY,
    "email_list": RiskLevel.READ_ONLY,
    "email_read": RiskLevel.READ_ONLY,

    "fill_docx": RiskLevel.MEDIUM,
    "write_xlsx": RiskLevel.MEDIUM,
    "email_draft": RiskLevel.LOW,

    "email_send": RiskLevel.HIGH,
    "calendar_create_event": RiskLevel.HIGH,
}


class RiskEngine:
    """Evaluates the risk profile and required confirmation mode for tool calls."""

    @staticmethod
    def evaluate(tool_name: str, arguments: Dict[str, Any]) -> RiskMode:
        if tool_name in _INTEGRATION_TOOL_RISK_MAP:
            return _INTEGRATION_TOOL_RISK_MAP[tool_name]

        mode = _TOOL_RISK_MAP.get(tool_name, RiskMode.DESTRUCTIVE)

        if tool_name == "organize_downloads" and arguments.get("dry_run", True):
            return RiskMode.READ_ONLY

        if tool_name == "kill_process":
            pid = arguments.get("pid")
            if not isinstance(pid, int) or pid <= 0:
                return RiskMode.DESTRUCTIVE

        return mode

    @staticmethod
    def evaluate_level(tool_name: str, arguments: Dict[str, Any]) -> RiskLevel:
        """Return fine-grained RiskLevel (READ_ONLY, LOW, MEDIUM, HIGH) for a tool call."""
        if tool_name in _INTEGRATION_RISK_LEVELS:
            return _INTEGRATION_RISK_LEVELS[tool_name]
        mode = RiskEngine.evaluate(tool_name, arguments)
        if mode == RiskMode.READ_ONLY:
            return RiskLevel.READ_ONLY
        if mode == RiskMode.REVERSIBLE:
            return RiskLevel.MEDIUM
        return RiskLevel.HIGH

    @staticmethod
    def requires_mandatory_confirmation(tool_name: str, arguments: Dict[str, Any]) -> bool:
        """Return True when tool execution is HIGH/DESTRUCTIVE and requires mandatory confirmation."""
        return RiskEngine.evaluate(tool_name, arguments) == RiskMode.DESTRUCTIVE

    @staticmethod
    def classify_agent_action(action: Any, element: Any = None, context: Any = None, policy: Any = None) -> Any:
        from nikki.agent.policy import classify

        return classify(action, element, context, policy)
