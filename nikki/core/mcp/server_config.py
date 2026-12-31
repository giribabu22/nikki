"""Configuration definitions for local and remote MCP servers in Nikki."""
from __future__ import annotations

import ipaddress
import json
import os
import sys
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from nikki.core import debug_log, settings
from nikki.core.config import DATA_DIR

VALID_TRANSPORTS = frozenset({"stdio", "sse", "http"})
_LOOPBACK_HOSTS = frozenset({"localhost", "localhost.localdomain", "ip6-localhost"})


def is_loopback_host(host: str) -> bool:
    """Return True if host is localhost or a loopback IP address."""
    cleaned = (host or "").strip().lower()
    if not cleaned:
        return False
    if cleaned in _LOOPBACK_HOSTS or cleaned.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(cleaned.split("%")[0]).is_loopback
    except ValueError:
        return False


def validate_remote_mcp_url(url: str, *, allow_insecure_http: bool = False) -> Tuple[bool, str]:
    """Validate a remote MCP server URL, enforcing HTTPS unless loopback or explicitly opted in."""
    raw = str(url or "").strip()
    if not raw:
        return False, "A non-empty remote MCP URL is required."
    try:
        parsed = urllib.parse.urlsplit(raw)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.server_config:40", _nikki_exc)
        return False, f"Malformed remote MCP URL: '{raw}'"
    scheme = (parsed.scheme or "").strip().lower()
    if scheme not in ("https", "http"):
        return False, f"Unsupported remote MCP URL scheme '{scheme}': only https/http allowed."
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "Remote MCP URL has no valid hostname."
    if scheme == "http" and not is_loopback_host(host) and not allow_insecure_http:
        return (
            False,
            f"Remote MCP server URL '{raw}' must use https:// (http:// is allowed only for loopback hosts or with allow_insecure_http=True).",
        )
    return True, "Allowed"


@dataclass
class MCPServerConfig:
    name: str
    command: str = ""
    args: List[str] = field(default_factory=list)
    env: Optional[Dict[str, str]] = None
    enabled: bool = True
    startup_timeout_s: float = 10.0
    restart_limit: int = 3
    categories: List[str] = field(default_factory=list)
    keywords: List[str] = field(default_factory=list)
    transport: str = "stdio"
    url: str = ""
    headers: Optional[Dict[str, str]] = None
    allow_insecure_http: bool = False

    def __post_init__(self) -> None:
        self.transport = str(self.transport or "stdio").strip().lower()
        if self.transport not in VALID_TRANSPORTS:
            raise ValueError(
                f"Unsupported MCP transport '{self.transport}'. Expected one of: stdio, sse, http."
            )
        if self.headers is not None:
            self.headers = {str(k): str(v) for k, v in dict(self.headers).items()}
        if self.env is not None:
            self.env = {str(k): str(v) for k, v in dict(self.env).items()}
        if self.transport in ("sse", "http"):
            self.url = str(self.url or "").strip()
            ok, reason = validate_remote_mcp_url(self.url, allow_insecure_http=self.allow_insecure_http)
            if not ok:
                raise ValueError(reason)


def _str_list(value) -> List[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if str(v).strip()]


def load_external_server_configs(config_path: Optional[Path] = None) -> Dict[str, MCPServerConfig]:
    """Loads external MCP server configurations from DATA_DIR/mcp_servers.json if present."""
    path = config_path or (DATA_DIR / "mcp_servers.json")
    if not path.is_file():
        return {}

    configs: Dict[str, MCPServerConfig] = {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)

        servers_dict = data.get("mcpServers") or data.get("servers") or {}
        frozen = bool(getattr(sys, "frozen", False))
        for name, spec in servers_dict.items():
            if not isinstance(spec, dict):
                continue
            raw_transport = spec.get("transport")
            if raw_transport is None:
                transport = "http" if spec.get("url") and not spec.get("command") else "stdio"
            else:
                transport = str(raw_transport).strip().lower()

            cmd = str(spec.get("command") or "")
            args = list(spec.get("args") or [])
            url = str(spec.get("url") or "").strip()
            raw_headers = spec.get("headers")
            headers = {str(k): str(v) for k, v in raw_headers.items()} if isinstance(raw_headers, dict) else None
            allow_insecure_http = bool(spec.get("allow_insecure_http", False))

            if transport == "stdio":
                if not cmd:
                    continue
                resolved_to_self = False
                if cmd in ("python", "python.exe", "py"):
                    cmd = sys.executable
                    resolved_to_self = True
                if frozen and resolved_to_self and len(args) >= 2 and args[0] == "-m" and args[1].startswith("nikki."):
                    args = ["--mcp-server", args[1], *args[2:]]
            elif transport in ("sse", "http"):
                if not url:
                    continue
            else:
                debug_log.log("mcp", action="load_external_server_invalid", server=name, error=f"Unsupported transport '{transport}'")
                continue

            raw_env = spec.get("env")
            env = {str(k): str(v) for k, v in raw_env.items()} if isinstance(raw_env, dict) else None
            enabled = bool(spec.get("enabled", True))
            timeout = float(spec.get("startup_timeout_s", 25.0))
            restart_lim = int(spec.get("restart_limit", 3))

            try:
                configs[name] = MCPServerConfig(
                    name=name,
                    command=cmd,
                    args=args,
                    env=env,
                    enabled=enabled,
                    startup_timeout_s=timeout,
                    restart_limit=restart_lim,
                    categories=_str_list(spec.get("categories")),
                    keywords=_str_list(spec.get("keywords")),
                    transport=transport,
                    url=url,
                    headers=headers,
                    allow_insecure_http=allow_insecure_http,
                )
            except ValueError as exc:
                debug_log.log("mcp", action="load_external_server_invalid", server=name, error=str(exc))
                continue
    except Exception as exc:
        debug_log.log("mcp", action="load_external_servers_error", error=str(exc))
    return configs


def get_default_server_configs() -> Dict[str, MCPServerConfig]:
    """Returns the registered local MCP server configurations merged with any user external configs."""
    py_exe = sys.executable
    frozen = bool(getattr(sys, "frozen", False))

    def _module_args(module: str) -> List[str]:
        return ["--mcp-server", module] if frozen else ["-m", module]

    configs: Dict[str, MCPServerConfig] = {
        "windows_automation": MCPServerConfig(
            name="windows_automation",
            command=py_exe,
            args=_module_args("nikki.core.mcp.servers.windows_automation_server"),
            enabled=True,
            startup_timeout_s=25.0,
            restart_limit=3,
        ),
        "dev_tools": MCPServerConfig(
            name="dev_tools",
            command=py_exe,
            args=_module_args("nikki.core.mcp.servers.dev_tools_server"),
            enabled=settings.get_bool("NIKKI_DEV_TOOLS"),
            startup_timeout_s=15.0,
            restart_limit=3,
        ),
        "browser_automation": MCPServerConfig(
            name="browser_automation",
            command=py_exe,
            args=_module_args("nikki.core.mcp.servers.browser_mcp_server"),
            enabled=os.getenv("NIKKI_BROWSER_MCP_EXTERNAL", "").strip().lower() in ("1", "true", "yes"),
            startup_timeout_s=15.0,
            restart_limit=3,
        ),
    }
    configs.update(load_external_server_configs())
    return configs

_BUNDLED_SERVER_TOOLS: Dict[str, Tuple[str, ...]] = {
    "windows_automation_server": (
        "get_wifi_details", "ping_host", "flush_dns_cache", "search_files", "read_file",
        "create_folder_backup", "organize_downloads", "detailed_system_summary",
        "list_matching_processes", "kill_process", "set_display_brightness",
    ),
    "dev_tools_server": (
        "get_git_status", "get_git_diff_summary", "run_project_tests", "diagnose_terminal_error",
        "open_editor_file",
    ),
    "browser_mcp_server": ("get_open_browser_tabs", "fetch_webpage_summary", "open_url_in_browser"),
    "office_server": ("read_docx", "fill_docx", "read_xlsx", "write_xlsx", "read_pdf"),
    "comms_server": ("email_list", "email_read", "email_draft", "email_send", "calendar_create_event"),
}
BUNDLED_MODULE: Dict[str, str] = {
    tool: f"nikki.core.mcp.servers.{server}" for server, tools in _BUNDLED_SERVER_TOOLS.items() for tool in tools
}


def bundled_provider(tool: str, config: Optional[MCPServerConfig]) -> bool:
    module = BUNDLED_MODULE.get(tool)
    if not module or config is None:
        return False
    if str(getattr(config, "transport", "stdio") or "stdio") != "stdio" or getattr(config, "env", None):
        return False
    if str(getattr(config, "command", "")) != sys.executable:
        return False
    return list(getattr(config, "args", []) or []) in (["-m", module], ["--mcp-server", module])
