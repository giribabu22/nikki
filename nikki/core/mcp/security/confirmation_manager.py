"""Confirmation Manager for Reversible and Destructive MCP actions."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

from nikki.core.mcp.security.risk_engine import RiskMode


@dataclass
class PendingConfirmation:
    request_id: str
    tool_name: str
    arguments: Dict[str, Any]
    risk_mode: RiskMode
    prompt_text: str
    timestamp: float
    callback: Optional[Callable[[bool], None]] = None


def project_tests_prompt(arguments: Dict[str, Any]) -> str:
    task = "build" if str(arguments.get("mode", "")).strip().lower() == "build" else "tests"
    project = arguments.get("project_dir") or "the current project"
    target = arguments.get("test_target")
    scope = f" for {target}" if target else ""
    return f"Run the {task}{scope} in {project}? This will execute project code."


class ConfirmationManager:
    """Coordinates voice and UI confirmation workflows for sensitive operations."""

    def __init__(self) -> None:
        self._pending: Dict[str, PendingConfirmation] = {}

    def create_confirmation_prompt(self, tool_name: str, arguments: Dict[str, Any], risk_mode: RiskMode) -> str:
        """Generates a natural spoken prompt asking the user for confirmation."""
        if tool_name == "kill_process":
            pid = arguments.get("pid")
            name = arguments.get("process_name", "process")
            return f"Are you sure you want to terminate {name} with process ID {pid}?"

        if tool_name == "organize_downloads":
            return "Should I go ahead and organize your Downloads folder into subfolders?"

        if tool_name == "flush_dns_cache":
            return "Should I flush your Windows DNS cache now?"

        if tool_name == "run_project_tests":
            return project_tests_prompt(arguments)

        if tool_name == "toggle_microphone_mute":
            mute = arguments.get("mute", True)
            state = "mute" if mute else "unmute"
            return f"Should I {state} your microphone?"

        return f"Are you sure you want to execute {tool_name}?"

    def request_ui_approval(self, tool_name: str, arguments: Dict[str, Any], risk_mode: RiskMode) -> bool:
        """Trigger explicit visual confirmation card for destructive operations if Qt UI is available."""
        if risk_mode != RiskMode.DESTRUCTIVE:
            return True

        try:
            from nikki.ui.ui_confirmation_dialog import request_ui_confirmation
            title = f"Confirm Action: {tool_name.replace('_', ' ').title()}"
            msg = self.create_confirmation_prompt(tool_name, arguments, risk_mode)
            return bool(request_ui_confirmation(title=title, message=msg, details=arguments, is_destructive=True))
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("core.mcp.security.confirmation_manager:69", _nikki_exc)
            return False

    def register_pending(
        self,
        request_id: str,
        tool_name: str,
        arguments: Dict[str, Any],
        risk_mode: RiskMode,
        callback: Optional[Callable[[bool], None]] = None,
    ) -> PendingConfirmation:
        prompt = self.create_confirmation_prompt(tool_name, arguments, risk_mode)
        entry = PendingConfirmation(
            request_id=request_id,
            tool_name=tool_name,
            arguments=arguments,
            risk_mode=risk_mode,
            prompt_text=prompt,
            timestamp=time.time(),
            callback=callback,
        )
        self._pending[request_id] = entry
        return entry

    def resolve(self, request_id: str, approved: bool) -> Optional[PendingConfirmation]:
        entry = self._pending.pop(request_id, None)
        if entry and entry.callback:
            entry.callback(approved)
        return entry
