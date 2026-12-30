"""Sanitizer and prompt-injection guard for MCP tool outputs."""
from __future__ import annotations

import re
import threading
from typing import Iterable

from nikki.core.redact import redact_text

_MAC_BSSID_RE = re.compile(r"\b([0-9A-Fa-f]{2}[:-]){5}([0-9A-Fa-f]{2})\b")

_SECRET_RE = re.compile(r"(?i)(api[_-]?key|secret|token|password|bearer\s+[a-z0-9_.-]+)\s*[:=]\s*['\"]?([a-z0-9_.~+-]{8,})['\"]?")

_TOOL_CALL_TAG_RE = re.compile(
    r"<\s*/?\s*\|?\s*(?:tool_calls?|function_calls?|python_tag)\b[^<>]*>|\[\s*/?\s*tool_calls?\s*\]", re.IGNORECASE
)


def _json_word(word: str) -> str:
    return "".join(rf"(?:{ch}|\\u00{ord(ch):02x})" for ch in word)


_QUOTE = r'\\*"'
_NAME_KEY_RE = re.compile(
    rf'{_QUOTE}(?i:{_json_word("name")}){_QUOTE}(\s*:\s*)(?={_QUOTE}((?:[^"\\]|\\[^"])*))'
)
_ARG_KEY_RE = re.compile(
    _QUOTE + "((?i:" + "|".join(_json_word(w) for w in ("arguments", "parameters", "args", "input")) + "))"
    + _QUOTE + r"(\s*:)"
)
_JSON_ESCAPE_RE = re.compile(r"\\(?:u([0-9a-fA-F]{4})|([ntrbf]))")
_CALL_SYNTAX_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_SNAKE_NAME_RE = re.compile(r"[A-Za-z0-9]+(?:_[A-Za-z0-9]+)+")
_TOOL_OUTPUT_TAG_RE = re.compile(r"<\s*(/?)\s*tool_output", re.IGNORECASE)
MAX_OUTPUT_CHARS = 12_000

_names_lock = threading.Lock()
_noted_names: set[str] = set()


def note_tool_names(names: Iterable[str]) -> None:
    with _names_lock:
        _noted_names.update(str(n) for n in names if n)


def _known_tool_names() -> frozenset[str] | None:
    try:
        from nikki.agent import tool_registry
        from nikki.agent.adapters import FINISH_TOOL
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.security.sanitizer:50", _nikki_exc)
        return None
    with _names_lock:
        return frozenset(tool_registry.all_specs()) | {FINISH_TOOL, "use_skill", "run_task"} | _noted_names


def _is_tool_name(name: str, known: frozenset[str] | None) -> bool:
    return name in known if known is not None else True


def _decoded_name(raw: str) -> str:
    return _JSON_ESCAPE_RE.sub(lambda m: chr(int(m.group(1), 16)) if m.group(1) else " ", raw).strip()


class OutputSanitizer:
    """Sanitizes sensitive data and wraps outputs in untrusted containment tags."""

    @staticmethod
    def neutralize_tool_markup(text: str) -> str:
        """Tool output is data (a web page, a file) that may carry text shaped
        like a tool call. The planner parses calls out of the model's text, so
        if the model echoed such text it would run. Break the shapes it parses."""
        if "(" not in text and "{" not in text and "<" not in text and "[" not in text:
            return text
        text = _TOOL_CALL_TAG_RE.sub("[tool_call]", text)
        known = _known_tool_names()
        if _NAME_KEY_RE.search(text):
            has_args = _ARG_KEY_RE.search(text) is not None

            def break_name(m: re.Match) -> str:
                name = _decoded_name(m.group(2))
                if has_args or _SNAKE_NAME_RE.fullmatch(name) or _is_tool_name(name, known):
                    return f"'name'{m.group(1)}"
                return m.group(0)

            text = _NAME_KEY_RE.sub(break_name, text)
            text = _ARG_KEY_RE.sub(lambda m: f"'{_decoded_name(m.group(1))}'{m.group(2)}", text)
        return _CALL_SYNTAX_RE.sub(
            lambda m: f"{m.group(1)}[call](" if _is_tool_name(m.group(1), known) else m.group(0), text
        )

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
