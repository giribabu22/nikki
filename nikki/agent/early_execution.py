"""Advanced autonomous execution primitives (Phase G): safe early-step streaming,
cancellation-safe long-running control, and isolated PiP desktop policy.

Safety invariants:
  - Early streaming ONLY emits complete, syntactically valid JSON objects whose
    tool is in `SAFE_EARLY_TOOLS` (never clicks, typing, shell, deletes, saves,
    payments, or unapproved actions).
  - Every emitted `EarlyStep` still carries `requires_gateway=True`.
  - Speculative side-effecting execution is intentionally disallowed.
  - Isolated PiP desktop execution defaults to `enabled=False` and enforces
    `self_exclude_capture=True` and zero automatic secret/clipboard bridging.
"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

SAFE_EARLY_TOOLS: frozenset[str] = frozenset({
    "app_open",
    "app_focus",
    "list_windows",
    "app_controls",
    "app_inspect",
    "screen_info",
    "browser_read",
})
FORBIDDEN_EARLY_TOOLS: frozenset[str] = frozenset({
    "mouse_click",
    "mouse_double_click",
    "mouse_right_click",
    "mouse_drag",
    "draw_strokes",
    "app_click",
    "app_type",
    "app_send_keys",
    "app_hotkey",
    "app_close",
    "paste_text",
    "run_steps",
    "shell_exec",
    "package_install",
    "write_file",
    "edit_file",
    "recycle_file",
    "move_file",
    "move_any",
})
MAX_STREAM_BUFFER_CHARS = 65_536


@dataclass(frozen=True)
class EarlyStep:
    index: int
    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    requires_gateway: bool = True


class EarlyStepStream:
    """Incrementally extracts complete, safe-allowlisted steps from a streamed `{"steps":[...]}` reply."""

    def __init__(self, *, max_early: int = 2) -> None:
        self._max_early = max(0, min(6, int(max_early)))
        self._buf = ""
        self._emitted_count = 0
        self._seen_raw: set[str] = set()
        self._scan_pos = 0
        self._array_started = False
        self._array_closed = False

    def feed(self, chunk: str) -> list[EarlyStep]:
        if self._array_closed or self._emitted_count >= self._max_early or not chunk:
            return []
        if len(self._buf) + len(chunk) > MAX_STREAM_BUFFER_CHARS:
            raise ValueError("Stream buffer exceeded maximum safe size.")
        self._buf += chunk
        emitted: list[EarlyStep] = []

        if not self._array_started:
            key_idx = self._buf.find('"steps"')
            if key_idx < 0:
                return []
            bracket_idx = self._buf.find("[", key_idx + 7)
            if bracket_idx < 0:
                return []
            self._array_started = True
            self._scan_pos = bracket_idx + 1

        while self._emitted_count < self._max_early and not self._array_closed:
            pos = self._scan_pos
            n = len(self._buf)
            while pos < n and self._buf[pos] in " \t\r\n,":
                pos += 1
            if pos >= n:
                self._scan_pos = pos
                break
            if self._buf[pos] == "]":
                self._array_closed = True
                self._scan_pos = pos + 1
                break
            if self._buf[pos] != "{":
                # Non-object element inside steps -> stop early extraction safely.
                self._array_closed = True
                break
            end = self._find_matching_brace(self._buf, pos)
            if end < 0:
                # Incomplete JSON object; wait for more chunks.
                self._scan_pos = pos
                break
            raw_obj = self._buf[pos : end + 1]
            self._scan_pos = end + 1
            try:
                parsed = json.loads(raw_obj)
            except ValueError:
                # Wait or skip malformed objects; never speculate.
                continue
            step = self._validate_early_step(parsed, raw_obj)
            if step is not None:
                emitted.append(step)
                self._emitted_count += 1
        return emitted

    @staticmethod
    def _find_matching_brace(text: str, start: int) -> int:
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return i
        return -1

    def _validate_early_step(self, obj: Any, raw_obj: str) -> Optional[EarlyStep]:
        if not isinstance(obj, Mapping):
            return None
        tool = str(obj.get("tool") or obj.get("name") or "").strip().lower()
        if not tool or tool in FORBIDDEN_EARLY_TOOLS or tool not in SAFE_EARLY_TOOLS:
            return None
        args = obj.get("args")
        if args is None:
            args = {}
        if not isinstance(args, Mapping):
            return None
        if raw_obj in self._seen_raw:
            return None
        self._seen_raw.add(raw_obj)
        return EarlyStep(index=self._emitted_count, tool=tool, args=dict(args), requires_gateway=True)


class LongRunController:
    """Thread-safe cancellation, pause/resume, and user-yield controller for long tasks."""

    def __init__(self, *, total_steps: int = 0) -> None:
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._pause = threading.Event()
        self._total = max(0, int(total_steps))
        self._completed = 0
        self._status = "idle"  # idle, running, paused, paused_for_user, cancelled, completed
        self._cancel_reason = ""
        self._started = 0.0

    def start(self, *, total_steps: Optional[int] = None) -> None:
        with self._lock:
            if total_steps is not None:
                self._total = max(0, int(total_steps))
            self._completed = 0
            self._cancel.clear()
            self._pause.clear()
            self._cancel_reason = ""
            self._status = "running"
            self._started = time.monotonic()

    def advance(self, n: int = 1) -> None:
        with self._lock:
            if self._cancel.is_set():
                return
            self._completed = min(self._total, self._completed + max(0, int(n))) if self._total else self._completed + max(0, int(n))
            if self._total and self._completed >= self._total:
                self._status = "completed"

    def pause(self, *, for_user: bool = False) -> None:
        with self._lock:
            if self._status in ("cancelled", "completed"):
                return
            self._pause.set()
            self._status = "paused_for_user" if for_user else "paused"

    def resume(self) -> bool:
        with self._lock:
            if self._cancel.is_set() or self._status not in ("paused", "paused_for_user"):
                return False
            self._pause.clear()
            self._status = "running"
            return True

    def cancel(self, reason: str = "user_stop") -> None:
        with self._lock:
            self._cancel_reason = str(reason or "user_stop")[:80]
            self._cancel.set()
            self._pause.clear()
            self._status = "cancelled"

    @property
    def is_cancelled(self) -> bool:
        return self._cancel.is_set()

    @property
    def is_paused(self) -> bool:
        return self._pause.is_set()

    def checkpoint(self) -> str:
        """Return 'continue', 'paused', or 'cancelled' before dispatching the next step."""
        if self._cancel.is_set():
            return "cancelled"
        if self._pause.is_set():
            return "paused"
        return "continue"

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            elapsed_ms = round((time.monotonic() - self._started) * 1000.0, 1) if self._started else 0.0
            return {
                "status": self._status,
                "completed": self._completed,
                "total": self._total,
                "elapsed_ms": elapsed_ms,
                "cancelled_reason": self._cancel_reason,
                "can_resume": self._status in ("paused", "paused_for_user") and not self._cancel.is_set(),
            }


@dataclass(frozen=True)
class IsolatedDesktopPolicy:
    """Opt-in PiP / isolated virtual-desktop execution policy (UFO² + OpenSky pattern)."""

    enabled: bool = False
    self_exclude_capture: bool = True
    share_clipboard_secrets: bool = False
    allow_unapproved_admin: bool = False
    require_handoff_for_primary: bool = True

    def validate(self) -> tuple[bool, str]:
        if not self.self_exclude_capture:
            return False, "Agent overlay/live-bar self-exclusion from capture must remain enabled."
        if self.share_clipboard_secrets:
            return False, "Sharing clipboard secrets across isolated desktops is prohibited."
        if self.allow_unapproved_admin:
            return False, "Unapproved admin execution inside isolated desktops is prohibited."
        if not self.require_handoff_for_primary:
            return False, "Returning actions to the primary desktop requires explicit user handoff."
        if not self.enabled:
            return False, "Isolated PiP desktop is disabled (primary desktop with approvals remains default)."
        return True, "Isolated PiP desktop policy valid."
