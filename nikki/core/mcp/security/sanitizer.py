"""Sanitizer and prompt-injection guard for MCP tool outputs."""
from __future__ import annotations

import re

_MAC_BSSID_RE = re.compile(r"\b([0-9A-Fa-f]{2}[:-]){5}([0-9A-Fa-f]{2})\b")

_SECRET_RE = re.compile(r"(?i)(api[_-]?key|secret|token|password|bearer\s+[a-z0-9_.-]+)\s*[:=]\s*['\"]?([a-z0-9_.~+-]{8,})['\"]?")


class OutputSanitizer:
    """Sanitizes sensitive data and wraps outputs in untrusted containment tags."""

    @classmethod
    def sanitize(cls, tool_name: str, raw_output: str) -> str:
        text = str(raw_output)

        text = _MAC_BSSID_RE.sub("[REDACTED_MAC]", text)

        text = _SECRET_RE.sub(r"\1: [REDACTED_SECRET]", text)

        text = text.replace("</tool_output>", "&lt;/tool_output&gt;")

        return f'<tool_output name="{tool_name}" untrusted="true">\n{text}\n</tool_output>'
