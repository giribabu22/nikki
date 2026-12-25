"""Translates MCP Tool specifications into OpenAI-compatible function calling schemas."""
from __future__ import annotations

from typing import Any, Dict


class SchemaMapper:
    """Converts MCP Tool metadata into OpenAI/Gemma compatible tool definitions."""

    @staticmethod
    def mcp_to_openai(tool: Any) -> Dict[str, Any]:
        """Maps an mcp.types.Tool instance to an OpenAI tool call schema."""
        name = getattr(tool, "name", "")
        description = getattr(tool, "description", "") or ""
        input_schema = getattr(tool, "inputSchema", None) or getattr(tool, "input_schema", None)

        if not isinstance(input_schema, dict):
            input_schema = {"type": "object", "properties": {}}

        return {
            "type": "function",
            "function": {
                "name": name,
                "description": description,
                "parameters": input_schema,
            },
        }
