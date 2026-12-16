"""Sanitizer and prompt-injection guard for MCP tool outputs."""
from __future__ import annotations

import re

from nikki.core.redact import redact_text

_MAC_BSSID_RE = re.compile(r"\b([0-9A-Fa-f]{2}[:-]){5}([0-9A-Fa-f]{2})\b")

_SECRET_RE = re.compile(r"(?i)(api[_-]?key|secret|token|password|bearer\s+[a-z0-9_.-]+)\s*[:=]\s*['\"]?([a-z0-9_.~+-]{8,})['\"]?")

_TOOL_CALL_TAG_RE = re.compile(r"<\s*/?\s*tool_call\s*>", re.IGNORECASE)
_EMBEDDED_CALL_RE = re.compile(r'"name"(\s*:\s*"[^"]*"\s*,\s*)"arguments"')
_TOOL_OUTPUT_TAG_RE = re.compile(r"<\s*(/?)\s*tool_output", re.IGNORECASE)
MAX_OUTPUT_CHARS = 12_000


class OutputSanitizer:
    """Sanitizes sensitive data and wraps outputs in untrusted containment tags."""

    @staticmethod
    def neutralize_tool_markup(text: str) -> str:
        """Tool output is data (a web page, a file) that may carry text shaped
        like a tool call. The planner parses calls out of the model's text, so
        if the model echoed such text it would run. Break the shapes it parses."""
        text = _TOOL_CALL_TAG_RE.sub("[tool_call]", text)
        return _EMBEDDED_CALL_RE.sub(r"'name'\1'arguments'", text)

    @classmethod
    def sanitize(cls, tool_name: str, raw_output: str) -> str:
        text = str(raw_output)
        if len(text) > MAX_OUTPUT_CHARS:
            text = text[:MAX_OUTPUT_CHARS].rstrip() + "\n[truncated]"

        text = _MAC_BSSID_RE.sub("[REDACTED_MAC]", text)

        text = _SECRET_RE.sub(r"\1: [REDACTED_SECRET]", text)

        text = redact_text(text)

        text = cls.neutralize_tool_markup(text)

        text = _TOOL_OUTPUT_TAG_RE.sub(r"&lt;\1tool_output", text)

        return f'<tool_output name="{tool_name}" untrusted="true">\n{text}\n</tool_output>'
