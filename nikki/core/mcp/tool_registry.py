"""Dynamic Category-Based MCP Tool Registry.
Enforces tool subsetting to optimize local LLM context window and inference speed.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set

from nikki.core.mcp.schema_mapper import SchemaMapper


# Category definitions mapping tool names to categories
_CATEGORY_TOOLS: Dict[str, Set[str]] = {
    "network": {"get_wifi_details", "ping_host", "flush_dns_cache"},
    "files": {"search_files", "create_folder_backup", "organize_downloads"},
    "system": {"detailed_system_summary", "kill_process", "list_matching_processes"},
    "hardware": {"set_display_brightness", "toggle_microphone_mute"},
    "developer": {"get_git_status", "get_git_diff_summary", "run_project_tests", "diagnose_terminal_error", "open_editor_file"},
}

# Vocabulary hints to match user intent to categories
_CATEGORY_KEYWORDS: Dict[str, re.Pattern] = {
    "network": re.compile(r"\b(wifi|wi-fi|internet|ping|dns|latency|ip|network|offline|online|connection)\b", re.IGNORECASE),
    "files": re.compile(r"\b(file|files|search|find|pdf|document|documents|download|downloads|folder|backup|zip|organize)\b", re.IGNORECASE),
    "system": re.compile(r"\b(system|process|processes|task|tasks|cpu|ram|memory|health|kill|terminate|stop|uptime|crash)\b", re.IGNORECASE),
    "hardware": re.compile(r"\b(brightness|screen|display|monitor|mic|microphone|mute|unmute)\b", re.IGNORECASE),
    "developer": re.compile(r"\b(git|branch|commit|diff|test|tests|pytest|unittest|error|traceback|failing|diagnose|code|editor)\b", re.IGNORECASE),
}


class ToolRegistry:
    """Manages discovered MCP tools, categorized indexing, and dynamic subsetting."""

    def __init__(self) -> None:
        self._tools: Dict[str, Any] = {}
        self._openai_schemas: Dict[str, Dict[str, Any]] = {}
        self._seed_default_schemas()

    def _seed_default_schemas(self) -> None:
        """Pre-seed standard tool definitions so schemas are instantly available without blocking."""
        defaults = [
            {
                "type": "function",
                "function": {
                    "name": "get_wifi_details",
                    "description": "Get current WiFi connection status, connected network SSID, and signal quality percentage.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "ping_host",
                    "description": "Ping a network host or domain to test connectivity and packet latency.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "host": {"type": "string", "description": "Host name or IP (e.g. google.com)"},
                            "count": {"type": "integer", "description": "Number of pings (1 to 10)"},
                        },
                        "required": ["host"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "flush_dns_cache",
                    "description": "Flush the Windows local DNS resolver cache to fix domain resolution issues.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "search_files",
                    "description": "Search for files by wildcard pattern (e.g. '*.pdf', '*resume*') in allowed folders (Downloads, Documents, Desktop, Projects).",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "pattern": {"type": "string", "description": "Wildcard pattern e.g. '*.pdf' or '*report*'"},
                            "directory": {"type": "string", "description": "Target directory: 'Downloads', 'Documents', 'Desktop', or 'Projects'"},
                            "max_results": {"type": "integer", "description": "Maximum number of results to return (default 25)"},
                        },
                        "required": ["pattern"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "create_folder_backup",
                    "description": "Create a compressed .zip archive of a folder in Documents/Backups.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "source_dir": {"type": "string", "description": "Source folder path or name (e.g. 'Projects' or 'Documents')"},
                            "backup_name": {"type": "string", "description": "Optional custom name for the backup archive"},
                        },
                        "required": ["source_dir"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "organize_downloads",
                    "description": "Preview (dry_run=True) or organize files in Downloads into categorized folders (Documents, Images, Media, Archives, Installers).",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "dry_run": {"type": "boolean", "description": "If true, only returns a preview of planned moves without moving files."},
                        },
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "detailed_system_summary",
                    "description": "Get a comprehensive health summary: CPU load, memory usage, disk space, running process count, system uptime, and battery.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "kill_process",
                    "description": "Safely terminate a specific process by verified PID (Process ID). Requires user confirmation.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "pid": {"type": "integer", "description": "The exact integer Process ID to terminate"},
                            "process_name": {"type": "string", "description": "Expected name of the process (e.g. 'node.exe')"},
                        },
                        "required": ["pid"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "list_matching_processes",
                    "description": "Find active processes matching a name (e.g. 'python', 'node', 'chrome') to inspect their PIDs and RAM before deciding to terminate.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "process_name": {"type": "string", "description": "Process name or part of name to search (e.g. 'python')"},
                        },
                        "required": ["process_name"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "set_display_brightness",
                    "description": "Set the primary monitor screen brightness (0 to 100 percent).",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "level": {"type": "integer", "description": "Brightness percentage from 0 to 100"},
                        },
                        "required": ["level"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_git_status",
                    "description": "Get git branch status, modified files, untracked files, and staged changes.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_git_diff_summary",
                    "description": "Summarize uncommitted diff stats across modified files.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "limit_files": {"type": "integer", "description": "Max files to summarize (default 5)"},
                        },
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "run_project_tests",
                    "description": "Run the project test suite using pytest, returning pass/fail counts and details of any failing tests.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "test_target": {"type": "string", "description": "Optional test file or target path (e.g. 'tests/test_screen_inspector.py')"},
                            "timeout_s": {"type": "integer", "description": "Timeout in seconds (default 60)"},
                        },
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "diagnose_terminal_error",
                    "description": "Inspect active terminal buffer or editor window to diagnose tracebacks, syntax errors, or failing commands.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "open_editor_file",
                    "description": "Open a file at a specific line number in VS Code or Notepad and bring the editor to front.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "file_path": {"type": "string", "description": "Path to the file to open"},
                            "line_number": {"type": "integer", "description": "Line number to focus (default 1)"},
                        },
                        "required": ["file_path"],
                    },
                },
            },
        ]
        for schema in defaults:
            name = schema["function"]["name"]
            self._openai_schemas[name] = schema
            # Also register name in _tools placeholder
            self._tools[name] = schema

    def register_tools(self, tools: List[Any]) -> None:
        """Register MCP tools discovered from servers."""
        for t in tools:
            name = getattr(t, "name", "")
            if name:
                self._tools[name] = t
                self._openai_schemas[name] = SchemaMapper.mcp_to_openai(t)

    def get_tool(self, name: str) -> Optional[Any]:
        return self._tools.get(name)

    def get_openai_schema(self, name: str) -> Optional[Dict[str, Any]]:
        return self._openai_schemas.get(name)

    def match_categories(self, text: str) -> Set[str]:
        """Detect relevant tool categories from user input text."""
        matched: Set[str] = set()
        for cat, pattern in _CATEGORY_KEYWORDS.items():
            if pattern.search(text):
                matched.add(cat)
        return matched

    def get_dynamic_schemas(self, user_text: str = "") -> List[Dict[str, Any]]:
        """Return an optimized subset of tool schemas matching the user query.
        If no category is detected, returns a minimal set of primary query tools.
        """
        matched_cats = self.match_categories(user_text) if user_text else set()

        if matched_cats:
            target_tools: Set[str] = set()
            for cat in matched_cats:
                target_tools.update(_CATEGORY_TOOLS.get(cat, set()))
            return [self._openai_schemas[name] for name in target_tools if name in self._openai_schemas]

        # Default fallback: provide the 3 core pilot tools to minimize prompt overhead
        pilot_tools = ["get_wifi_details", "search_files", "detailed_system_summary"]
        return [self._openai_schemas[name] for name in pilot_tools if name in self._openai_schemas]

    def get_all_schemas(self) -> List[Dict[str, Any]]:
        """Returns schemas for all registered tools."""
        return list(self._openai_schemas.values())
