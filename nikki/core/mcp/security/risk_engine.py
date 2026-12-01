"""Deterministic Risk Engine for MCP tool execution in Nikki.
Categorizes actions into Read-Only, Reversible, or Destructive execution modes.
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Dict


class RiskMode(str, Enum):
    READ_ONLY = "read_only"      # Low risk: immediate execution with argument sandboxing
    REVERSIBLE = "reversible"    # Medium risk: requires preview + user voice confirmation
    DESTRUCTIVE = "destructive"  # High risk: requires explicit target check + UI/Voice confirmation


# Base risk categorization for known tools
_TOOL_RISK_MAP: Dict[str, RiskMode] = {
    # Network
    "get_wifi_details": RiskMode.READ_ONLY,
    "ping_host": RiskMode.READ_ONLY,
    "flush_dns_cache": RiskMode.REVERSIBLE,
    
    # Files
    "search_files": RiskMode.READ_ONLY,
    "create_folder_backup": RiskMode.READ_ONLY,
    "organize_downloads": RiskMode.REVERSIBLE,
    
    # System
    "detailed_system_summary": RiskMode.READ_ONLY,
    "list_matching_processes": RiskMode.READ_ONLY,
    "kill_process": RiskMode.DESTRUCTIVE,
    
    # Hardware
    "set_display_brightness": RiskMode.READ_ONLY,
    "toggle_microphone_mute": RiskMode.REVERSIBLE,

    # Dev Tools (P10 Autonomy)
    "get_git_status": RiskMode.READ_ONLY,
    "get_git_diff_summary": RiskMode.READ_ONLY,
    "run_project_tests": RiskMode.READ_ONLY,
    "diagnose_terminal_error": RiskMode.READ_ONLY,
    "open_editor_file": RiskMode.READ_ONLY,
}


class RiskEngine:
    """Evaluates the risk profile and required confirmation mode for tool calls."""

    @staticmethod
    def evaluate(tool_name: str, arguments: Dict[str, Any]) -> RiskMode:
        # Check explicit tool mapping
        mode = _TOOL_RISK_MAP.get(tool_name, RiskMode.DESTRUCTIVE)

        # Dynamic escalation checks:
        # If organizing downloads with dry_run=False, it's REVERSIBLE. If dry_run=True, it's READ_ONLY.
        if tool_name == "organize_downloads" and arguments.get("dry_run", True):
            return RiskMode.READ_ONLY

        # If kill_process is invoked without an explicit positive PID, escalate
        if tool_name == "kill_process":
            pid = arguments.get("pid")
            if not isinstance(pid, int) or pid <= 0:
                return RiskMode.DESTRUCTIVE

        return mode
