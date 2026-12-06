"""Configuration definitions for local MCP servers in Nikki."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from nikki.core import debug_log, settings
from nikki.core.config import DATA_DIR


@dataclass
class MCPServerConfig:
    name: str
    command: str
    args: List[str] = field(default_factory=list)
    env: Optional[Dict[str, str]] = None
    enabled: bool = True
    startup_timeout_s: float = 10.0
    restart_limit: int = 3
    categories: List[str] = field(default_factory=list)
    keywords: List[str] = field(default_factory=list)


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
            cmd = spec.get("command", "")
            if not cmd:
                continue
            resolved_to_self = False
            if cmd in ("python", "python.exe", "py"):
                cmd = sys.executable
                resolved_to_self = True
            args = list(spec.get("args") or [])
            if frozen and resolved_to_self and len(args) >= 2 and args[0] == "-m" and args[1].startswith("nikki."):
                args = ["--mcp-server", args[1], *args[2:]]
            env = spec.get("env")
            enabled = bool(spec.get("enabled", True))
            timeout = float(spec.get("startup_timeout_s", 25.0))
            restart_lim = int(spec.get("restart_limit", 3))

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
            )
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
