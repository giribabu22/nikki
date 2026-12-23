"""Tool Executor with per-operation timeouts, cancellation, and security gates."""
from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional

from nikki.core import audit, debug_log
from nikki.core.mcp.connection_manager import ConnectionManager
from nikki.core.mcp.security.confirmation_manager import ConfirmationManager
from nikki.core.mcp.security.permission_manager import PermissionManager
from nikki.core.mcp.security.risk_engine import RiskEngine, RiskMode
from nikki.core.mcp.security.sanitizer import OutputSanitizer
from nikki.core.redact import redact_text

_OPERATION_TIMEOUTS: Dict[str, float] = {
    "get_wifi_details": 4.0,
    "ping_host": 8.0,
    "flush_dns_cache": 6.0,

    "search_files": 15.0,
    "read_file": 6.0,
    "create_folder_backup": 120.0,
    "organize_downloads": 30.0,

    "detailed_system_summary": 10.0,
    "list_matching_processes": 6.0,
    "kill_process": 6.0,

    "set_display_brightness": 5.0,
    "toggle_microphone_mute": 5.0,

    "get_git_status": 10.0,
    "get_git_diff_summary": 10.0,
    "run_project_tests": 120.0,
    "diagnose_terminal_error": 12.0,
    "open_editor_file": 10.0,

    "get_open_browser_tabs": 10.0,
    "fetch_webpage_summary": 15.0,
    "open_url_in_browser": 10.0,
}
_DEFAULT_TIMEOUT_S = 10.0


_INPROCESS_BROWSER_TOOLS = frozenset({"get_open_browser_tabs", "fetch_webpage_summary", "open_url_in_browser"})


def _call_inprocess_browser_tool(tool_name: str, arguments: Dict[str, Any]) -> str:
    from nikki.core.mcp.servers import browser_mcp_server

    fn = getattr(browser_mcp_server, tool_name)
    return str(fn(**dict(arguments or {})))


class ToolExecutor:
    """Executes MCP tools under deterministic security controls and timeouts."""

    def __init__(
        self,
        connection_manager: ConnectionManager,
        confirmation_manager: Optional[ConfirmationManager] = None,
    ) -> None:
        self.connection = connection_manager
        self.confirmation = confirmation_manager or ConfirmationManager()

    async def execute(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        confirmed: bool = False,
    ) -> str:
        """Execute a tool with permissions check, risk gating, and timeout enforcement."""

        def refusal() -> str:
            try:
                from nikki.agent import gateway

                allowed, reason = PermissionManager.validate_tool_call(tool_name, arguments)
                if allowed:
                    denial = gateway.tool_denial(tool_name)
                    if denial is None:
                        return ""
                    reason = denial.reason
            except Exception as exc:
                reason = f"the permission check failed ({type(exc).__name__})"
            debug_log.log("mcp", action="blocked", reason=reason, tool=tool_name)
            _audit(tool_name, arguments, None, "blocked", reason, confirmed)
            return f"Action blocked: {reason}"

        if blocked := refusal():
            return blocked

        risk_mode = RiskEngine.evaluate(tool_name, arguments)

        if risk_mode in (RiskMode.REVERSIBLE, RiskMode.DESTRUCTIVE):
            if not confirmed:
                prompt = self.confirmation.create_confirmation_prompt(tool_name, arguments, risk_mode)
                debug_log.log("mcp", action="needs_confirmation", mode=risk_mode.value, tool=tool_name)
                _audit(tool_name, arguments, risk_mode, "asked to confirm", None, confirmed)
                return f"CONFIRMATION_REQUIRED: {prompt}"
            elif risk_mode == RiskMode.DESTRUCTIVE:
                ui_approved = self.confirmation.request_ui_approval(tool_name, arguments, risk_mode)
                if not ui_approved:
                    debug_log.log("mcp", action="ui_cancelled", tool=tool_name)
                    _audit(tool_name, arguments, risk_mode, "cancelled", None, confirmed)
                    return f"Action '{tool_name}' was cancelled in the confirmation dialog."

                if blocked := refusal():
                    return blocked

        timeout_s = _OPERATION_TIMEOUTS.get(tool_name, _DEFAULT_TIMEOUT_S)

        debug_log.log("mcp", action="executing", tool=tool_name, timeout=timeout_s)
        try:
            coro = (
                asyncio.to_thread(_call_inprocess_browser_tool, tool_name, arguments)
                if tool_name in _INPROCESS_BROWSER_TOOLS
                else self.connection.call_tool(tool_name, arguments)
            )
            raw_result = await asyncio.wait_for(
                coro,
                timeout=timeout_s,
            )
        except asyncio.TimeoutError:
            debug_log.log("mcp", action="timeout", tool=tool_name, timeout=timeout_s)
            _audit(tool_name, arguments, risk_mode, "timeout", None, confirmed)
            return f"Operation '{tool_name}' timed out after {timeout_s:.0f} seconds."
        except Exception as e:
            err_msg = redact_text(str(e))
            debug_log.log("mcp", action="exec_failed", tool=tool_name, error=err_msg)
            _audit(tool_name, arguments, risk_mode, "error", err_msg, confirmed)
            return f"Error executing '{tool_name}': {err_msg}"

        sanitized = OutputSanitizer.sanitize(tool_name, raw_result)
        _audit(tool_name, arguments, risk_mode, "ok", None, confirmed)
        return sanitized


def _audit(
    tool_name: str, arguments: Dict[str, Any], risk_mode: Optional[RiskMode], outcome: str,
    detail: Optional[str], confirmed: bool,
) -> None:
    audit.record(
        "mcp",
        tool_name,
        actor="nikki",
        risk=risk_mode.value if risk_mode is not None else None,
        args={"arguments": arguments, "confirmed": confirmed},
        outcome=outcome,
        detail=detail,
    )
