"""Supervised Python client for the `nikki-ctl.exe` Rust UIA sidecar.

This is Nikki's only desktop engine on Windows. It fails loudly if the binary is
absent, crashes, times out, or returns malformed data.

Operations implemented on `nikki-ctl` (protocol version 1):
  - `observe` (read-only bounded snapshot)
  - `list_windows` (read-only accessible windows)
  - `query_controls` (read-only bounded controls for a window)
  - `query_focused` (read-only focused control)
  - `list_browser_tabs` (read-only browser tab strip for non-blocked browser window)
  - `activate_browser_tab` (switch tab in non-blocked browser window; no URL shell launch)
  - `verify_target` (pre-action target verification against cached UIA node)
  - `invoke_control` (modal-safe UIA invoke, verifying target first when expected_* given)
  - `set_value` / `toggle` / `select` / `expand` / `focus` / `scroll` (verified UIA pattern actions; fail closed with `pattern_unavailable` when pattern unavailable)
  - `cv_wait_transition` (cancellable visual transition wait on non-blocked foreground window)
  - `native_action` (guarded Win32 focus/click/move/scroll/drag/type/hotkey/manage/clipboard/screenshot/screen_info/launch)
  - staged `native_action` kinds: `browser` (tabs, history, zoom, navigate) and `find`, plus `system_key`
  - `find_browser`, `read_page`, `page_input` (the browser window the user has open)
  - `scene`, `find_control`, `act` (an app with its own dialogs and menus: what is on
    screen, the control a person means, and one checked action on it)
  - `pointer` (the user's own gesture and hand control; never offered to a task)
  - `stop_release_inputs` (cancel active ops & emergency-release held inputs)
  - `ping` / `shutdown` (sidecar lifecycle)

`RustControlDriver` implements all `ComputerDriver` operations (`DRIVER_OPERATIONS`);
unsupported option combinations (e.g. invalid `manage_window(..., side=...)` pairs)
explicitly raise `NotSupported`, and unsupported options (e.g. `"middle"` button) raise
`AgentError("invalid_args", ...)`.
All callers must still pass through Nikki's TaskRunner, Execution Gateway, policy
classification, permission enforcement, ApprovalBroker, window guard, and verifier.
"""
from __future__ import annotations

import asyncio
import atexit
import base64
import collections
import contextlib
import contextvars
import ctypes
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Mapping, Optional

from nikki.agent.agent_common import AgentError
from nikki.agent.drivers.base import DRIVER_OPERATIONS, ComputerDriver, NotSupported, Observation
from nikki.core.app_log import step_log, step_log_enabled
from nikki.core.child_env import child_env
from nikki.core.redact import redact_text

log = logging.getLogger(__name__)

PROTOCOL_VERSION = "1"
PATH_ENV = "NIKKI_CTL_PATH"

DEFAULT_TIMEOUT_S = 2.5
MIN_TIMEOUT_S = 0.1
MAX_TIMEOUT_S = 10.0
MAX_LINE_BYTES = 65_536
MAX_NODES_CAP = 200
MAX_WINDOWS_CAP = 100
MAX_CONTROLS_CAP = 100
MAX_ROLES_LEN = 12
MAX_NAME_HINT_LEN = 120
MAX_TAB_QUERY_LEN = 120
MAX_ELEMENT_ID_LEN = 32
MAX_EXPECTED_ROLE_LEN = 24
MAX_EXPECTED_NAME_LEN = 80
MAX_VALUE_LEN = 4_000
DEFAULT_CV_TIMEOUT_MS = 1_500
MIN_CV_TIMEOUT_MS = 100
MAX_CV_TIMEOUT_MS = 5_000
DEFAULT_CV_SETTLE_MS = 200
MIN_CV_SETTLE_MS = 50
MAX_CV_SETTLE_MS = 1_000
_I32_MIN = -2_147_483_648
_I32_MAX = 2_147_483_647
SHUTDOWN_WAIT_S = 1.0

_ALLOWED_OPS = frozenset({
    "native_action",
    "pointer",
    "find_browser",
    "read_page",
    "page_input",
    "ping",
    "observe",
    "observe_and_capture",
    "list_windows",
    "query_controls",
    "query_focused",
    "element_from_point",
    "scene",
    "find_control",
    "act",
    "list_browser_tabs",
    "activate_browser_tab",
    "verify_target",
    "invoke_control",
    "set_value",
    "toggle",
    "select",
    "expand",
    "focus",
    "scroll",
    "grid_info",
    "grid_cell",
    "window_pattern_state",
    "window_pattern_action",
    "read_text_selection",
    "clipboard_formats",
    "clipboard_read_files",
    "clipboard_write_files",
    "cv_wait_transition",
    "stop_release_inputs",
    "shutdown",
})
_ALLOWED_SCROLL_DIRECTIONS = frozenset({"up", "down", "left", "right"})
_ALLOWED_WINDOW_PATTERN_ACTIONS = frozenset({"close", "minimize", "maximize", "restore", "move", "resize"})
MAX_GRID_ROWS = 200
MAX_GRID_COLS = 50
MAX_RICH_TEXT_CHARS = 4_000
MAX_CLIPBOARD_FILES = 64
_WATCHDOG_BUSY_LIMIT = 2
_ALLOWED_ROLES = frozenset({
    "btn", "button", "edit", "input", "composer", "combo", "combobox",
    "link", "hyperlink", "chk", "checkbox", "rad", "radio", "tab", "tabitem",
    "menu", "menuitem", "item", "listitem", "doc", "document", "text", "group", "slider",
})
_CREATE_NO_WINDOW = 0x0800_0000
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x0000_2000


def needs_ime_paste(text: str) -> bool:
    """Return True when text contains scripts/sequences best delivered via IME-safe clipboard paste."""
    for ch in text:
        cp = ord(ch)
        if (
            cp in (0x200D, 0xFE0F)
            or 0x0300 <= cp <= 0x036F
            or 0x0590 <= cp <= 0x06FF
            or 0x0900 <= cp <= 0x0DFF
            or 0x0E00 <= cp <= 0x0E7F
            or 0x1100 <= cp <= 0x11FF
            or 0x3040 <= cp <= 0x30FF
            or 0x3130 <= cp <= 0x318F
            or 0x3400 <= cp <= 0x9FFF
            or 0xAC00 <= cp <= 0xD7AF
        ):
            return True
    return False


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def default_shot_dir() -> Path:
    """Return a private temp directory for high-res file-mode captures."""
    root = Path(tempfile.gettempdir()) / "nikki-shots"
    root.mkdir(parents=True, exist_ok=True)
    if root.is_symlink():
        raise AgentError("invalid_args", "Screenshot directory must not be a symlink.")
    return root


def _cleanup_shot_file(path_str: str) -> None:
    try:
        if path_str:
            Path(path_str).unlink(missing_ok=True)
    except OSError:
        pass


def _monitors_for_adaptive(rust_monitors: Any) -> list[dict[str, Any]]:
    """Convert Rust `screen_info` monitors (`[gx, gy, lw, lh]`) to Paint's `[gx, gy, rx, by]` shape."""
    out: list[dict[str, Any]] = []
    for item in rust_monitors or ():
        if not isinstance(item, Mapping):
            continue
        native = item.get("native_rect")
        logical = item.get("logical_rect")
        scale = item.get("scale")
        if not (isinstance(native, list) and len(native) == 4 and isinstance(logical, list) and len(logical) == 4):
            continue
        gx, gy, lw, lh = logical
        out.append({
            **item,
            "native_rect": list(native),
            "logical_rect": [gx, gy, gx + lw, gy + lh],
            "scale": float(scale or 1.0),
        })
    return out


def default_sidecar_path() -> Path:
    """Resolve `nikki-ctl.exe` without starting any process."""
    override = os.getenv(PATH_ENV, "").strip()
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        bundled = base / "nikki-ctl.exe"
        if bundled.is_file():
            return bundled
    root = _repo_root()
    release = root / "native" / "target" / "release" / "nikki-ctl.exe"
    if release.is_file():
        return release
    debug = root / "native" / "target" / "debug" / "nikki-ctl.exe"
    if debug.is_file():
        return debug
    return release


def _warn_if_sidecar_stale(exe_path: Path) -> None:
    """Warn in dev checkouts when Rust sources are newer than `nikki-ctl.exe`."""
    if getattr(sys, "frozen", False):
        return
    try:
        resolved = exe_path.resolve()
        native_dir = _repo_root() / "native"
        if native_dir.resolve() not in resolved.parents:
            return
        exe_mtime = resolved.stat().st_mtime
        newest_src = 0.0
        for rs in native_dir.rglob("*.rs"):
            if "target" in rs.parts:
                continue
            mt = rs.stat().st_mtime
            if mt > newest_src:
                newest_src = mt
        if newest_src > exe_mtime + 1.0:
            log.warning(
                "nikki-ctl.exe (%s) is older than Rust source files under %s; rebuild with "
                "'cargo build --release -p nikki-ctl --manifest-path native/Cargo.toml'.",
                exe_path,
                native_dir,
            )
    except OSError:
        return


class _KillOnCloseJob:
    """Win32 Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) to prevent orphans."""

    def __init__(self) -> None:
        self._handle: int = 0
        if sys.platform != "win32":
            return
        try:
            k32 = ctypes.windll.kernel32
            k32.CreateJobObjectW.restype = ctypes.c_void_p
            k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
            handle = k32.CreateJobObjectW(None, None)
            if not handle:
                log.warning("CreateJobObjectW failed; nikki-ctl will run without kill-on-close protection.")
                return

            class _BasicLimit(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", ctypes.c_uint32),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", ctypes.c_uint32),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", ctypes.c_uint32),
                    ("SchedulingClass", ctypes.c_uint32),
                ]

            class _IoCounters(ctypes.Structure):
                _fields_ = [
                    ("ReadOperationCount", ctypes.c_uint64),
                    ("WriteOperationCount", ctypes.c_uint64),
                    ("OtherOperationCount", ctypes.c_uint64),
                    ("ReadTransferCount", ctypes.c_uint64),
                    ("WriteTransferCount", ctypes.c_uint64),
                    ("OtherTransferCount", ctypes.c_uint64),
                ]

            class _ExtLimit(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", _BasicLimit),
                    ("IoInfo", _IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            info = _ExtLimit()
            info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            ok = k32.SetInformationJobObject(
                ctypes.c_void_p(handle),
                _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                ctypes.byref(info),
                ctypes.sizeof(info),
            )
            if not ok:
                log.warning("SetInformationJobObject failed; nikki-ctl will run without kill-on-close protection.")
                k32.CloseHandle(ctypes.c_void_p(handle))
                return
            self._handle = int(handle)
        except Exception as exc:
            log.warning("Failed to initialize Win32 Job Object (%s); nikki-ctl will run without kill-on-close protection.", exc)
            self._handle = 0

    def assign(self, proc: subprocess.Popen[Any]) -> bool:
        if not self._handle or sys.platform != "win32":
            return False
        raw_handle = getattr(proc, "_handle", None)
        if raw_handle is None:
            log.warning("Sidecar process has no Win32 handle; cannot attach kill-on-close Job Object.")
            return False
        try:
            ok = ctypes.windll.kernel32.AssignProcessToJobObject(
                ctypes.c_void_p(self._handle),
                ctypes.c_void_p(int(raw_handle)),
            )
            if not ok:
                log.warning("AssignProcessToJobObject failed; nikki-ctl may survive parent exit.")
            return bool(ok)
        except Exception as exc:
            log.warning("AssignProcessToJobObject raised %s; nikki-ctl may survive parent exit.", exc)
            return False

    def close(self) -> None:
        handle, self._handle = self._handle, 0
        if handle and sys.platform == "win32":
            try:
                ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("agent.drivers.rust_ctl:274", _nikki_exc)


@dataclass
class _PendingCall:
    event: threading.Event
    response: Optional[dict[str, Any]] = None
    error: Optional[AgentError] = None


def _has_control_chars(text: str) -> bool:
    return any(ord(c) <= 0x1F or 0x7F <= ord(c) <= 0x9F for c in text)


def _is_non_negative_int(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and value >= 0


def _validate_target_args(op: str, clean: dict[str, Any]) -> dict[str, Any]:
    extra = set(clean) - {"element_id", "expected_role", "expected_name", "expected_rect"}
    if extra:
        raise AgentError("invalid_args", f"Unknown {op} arg(s): {sorted(extra)}.")

    raw_eid = clean.get("element_id")
    if not isinstance(raw_eid, str):
        raise AgentError("invalid_args", f"{op} 'element_id' must be a non-empty string.")
    eid = raw_eid.strip()
    if not (1 <= len(eid) <= MAX_ELEMENT_ID_LEN):
        raise AgentError(
            "invalid_args",
            f"{op} 'element_id' length must be between 1 and {MAX_ELEMENT_ID_LEN}.",
        )
    if not all(0x21 <= ord(c) <= 0x7E for c in eid):
        raise AgentError("invalid_args", f"{op} 'element_id' must contain printable ASCII characters only.")
    out: dict[str, Any] = {"element_id": eid}

    if "expected_role" in clean and clean["expected_role"] is not None:
        raw_role = clean["expected_role"]
        if not isinstance(raw_role, str):
            raise AgentError("invalid_args", f"{op} 'expected_role' must be a string.")
        role = raw_role.strip()
        if len(role) > MAX_EXPECTED_ROLE_LEN:
            raise AgentError(
                "invalid_args",
                f"{op} 'expected_role' exceeds {MAX_EXPECTED_ROLE_LEN} characters.",
            )
        if role:
            if not all((c.isascii() and c.isalnum()) or c in ("_", "-") for c in role):
                raise AgentError("invalid_args", f"{op} 'expected_role' contains invalid characters.")
            out["expected_role"] = role.lower()

    if "expected_name" in clean and clean["expected_name"] is not None:
        raw_name = clean["expected_name"]
        if not isinstance(raw_name, str):
            raise AgentError("invalid_args", f"{op} 'expected_name' must be a string.")
        if _has_control_chars(raw_name):
            raise AgentError("invalid_args", f"{op} 'expected_name' must not contain control characters.")
        name = raw_name.strip()
        if len(name) > MAX_EXPECTED_NAME_LEN:
            raise AgentError(
                "invalid_args",
                f"{op} 'expected_name' exceeds {MAX_EXPECTED_NAME_LEN} characters.",
            )
        if name:
            out["expected_name"] = name

    if "expected_rect" in clean and clean["expected_rect"] is not None:
        raw_rect = clean["expected_rect"]
        if not isinstance(raw_rect, (list, tuple)) or len(raw_rect) != 4:
            raise AgentError(
                "invalid_args",
                f"{op} 'expected_rect' must be a 4-element integer sequence [left, top, right, bottom].",
            )
        coords: list[int] = []
        for item in raw_rect:
            if isinstance(item, bool) or not isinstance(item, int):
                raise AgentError("invalid_args", f"{op} 'expected_rect' entries must be integers.")
            if not (_I32_MIN <= item <= _I32_MAX):
                raise AgentError("invalid_args", f"{op} 'expected_rect' entry overflows i32.")
            coords.append(item)
        if coords[2] < coords[0] or coords[3] < coords[1]:
            raise AgentError(
                "invalid_args",
                f"{op} 'expected_rect' must satisfy right >= left and bottom >= top.",
            )
        out["expected_rect"] = coords

    return out


_TARGET_OPTIONAL_NATIVE_KINDS = frozenset({
    "launch", "screen_info", "clipboard_read", "clipboard_write", "clipboard_meta", "system_key",
    "set_volume", "set_mute", "audio_state", "wait_window_event",
})
_MANAGE_WINDOW_ACTIONS = frozenset({
    "minimize", "maximize", "restore", "close",
    "snap_left", "snap_right",
    "snap_top_left", "snap_top_right", "snap_bottom_left", "snap_bottom_right",
    "center", "pin_top", "unpin_top",
})
_ACTIVATED_KINDS = frozenset({"click", "scroll", "drag", "draw_strokes", "type", "hotkey", "paste_text", "run_steps"})
_STAGED_KINDS = frozenset({"browser", "find", "system_key", "run_steps"})
_STAGED_TIMEOUT_S = 9.0
_SCENE_FRESH_S = 8.0
_ALLOWED_POINTER_MODIFIERS = frozenset({"ctrl", "shift", "alt"})
_ALLOWED_MOUSE_BUTTONS = frozenset({"left", "right", "middle"})
_RUN_STEPS_ALLOWED_KINDS = frozenset({
    "click", "move", "drag", "draw_strokes", "scroll", "type", "hotkey",
    "paste_text", "wait_ms", "wait_window_event", "focus", "manage",
})
DEFAULT_SCENE_NODES = 60
MAX_SETTLE_MS = 6_000
MAX_FIND_LEN = 160
MAX_ACT_TEXT_LEN = 12_000
MAX_SCROLL_STEPS = 20
MAX_ACT_WAIT_MS = 6_000
ACT_VERBS = frozenset({
    "click", "double_click", "right_click", "hover", "open", "focus", "type", "toggle", "on", "off", "select",
    "expand", "collapse", "choose", "set", "scroll", "drag",
})
FIND_PURPOSES = frozenset({
    "", "click", "open", "double_click", "right_click", "hover", "drag", "focus", "type", "toggle", "select", "choose",
    "expand", "collapse", "scroll", "set",
})
_LOOK_TIMEOUT_S = 9.0
_ACT_TIMEOUT_S = 9.8
_watching: contextvars.ContextVar[bool] = contextvars.ContextVar("nikki_watched_input", default=False)
MAX_PASTE_TEXT_BYTES = 40_000
MAX_RUN_STEPS = 32
MAX_WAIT_MS = 500
_MAX_RELATIVE_DELTA = 100_000
BROWSER_COMMANDS = frozenset({
    "new_tab", "close_tab", "reopen_tab", "next_tab", "previous_tab", "reload", "back", "forward",
    "zoom_in", "zoom_out", "zoom_reset", "navigate",
})
SYSTEM_KEYS = frozenset({
    "volume_mute", "volume_down", "volume_up", "media_next", "media_previous", "media_stop", "media_play_pause",
    "media_play", "media_pause",
})
PAGE_EVENTS = frozenset({"click", "double_click", "right_click", "hover", "type", "choose"})
_PAGE_TIMEOUT_S = 8.0
POINTER_EVENTS = frozenset({
    "position", "move", "down", "up", "click", "right_click", "double_click", "scroll", "ctrl_down", "ctrl_up",
})
SCREENSHOT_MODES = frozenset({"inline_jpeg", "full_png_file", "full_jpeg_file", "auto_file"})
_SCREENSHOT_OPTIONAL_KEYS = frozenset({"mode", "out_dir", "max_edge", "quality", "region"})


@contextlib.contextmanager
def watched_input() -> Iterator[None]:
    token = _watching.set(True)
    try:
        yield
    finally:
        _watching.reset(token)


def _validate_modifiers(raw: Any) -> list[str]:
    if not isinstance(raw, (list, tuple)):
        raise AgentError("invalid_args", "Pointer modifiers must be a list of 'ctrl', 'shift', or 'alt'.")
    if len(raw) > 3:
        raise AgentError("invalid_args", "At most 3 pointer modifiers are allowed.")
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            raise AgentError("invalid_args", "Each pointer modifier must be a string.")
        norm = item.strip().lower()
        if norm not in _ALLOWED_POINTER_MODIFIERS:
            raise AgentError("invalid_args", f"Unsupported pointer modifier: {norm!r}.")
        if norm in seen:
            raise AgentError("invalid_args", f"Duplicate pointer modifier: {norm!r}.")
        seen.add(norm)
        out.append(norm)
    return out


_NATIVE_ACTION_SCHEMAS = {
    "focus": set(),
    "click": {"x", "y", "button", "clicks"},
    "move": {"x", "y"},
    "scroll": {"x", "y", "delta"},
    "drag": {"x1", "y1", "x2", "y2"},
    "draw_strokes": {"strokes"},
    "type": {"text", "press_enter"},
    "hotkey": {"keys"},
    "manage": {"action"},
    "clipboard_read": set(),
    "clipboard_write": {"text"},
    "clipboard_meta": set(),
    "screenshot": set(),
    "screen_info": set(),
    "launch": {"app"},
    "browser": {"command", "text"},
    "find": {"text"},
    "system_key": {"key", "presses"},
    "set_volume": {"percent"},
    "set_mute": {"muted"},
    "audio_state": set(),
    "ocr_window": set(),
    "find_text_on_window": {"query"},
    "move_to_monitor": {"monitor"},
    "wait_window_event": set(),
    "paste_text": {"text"},
    "wait_ms": {"ms"},
    "run_steps": {"steps"},
}

_NATIVE_OPTIONAL_FIELDS = {
    "launch": {"approved_dev_admin"},
    "draw_strokes": {"restore_cursor"},
    "click": {"modifiers", "restore_cursor"},
    "move": {"modifiers", "relative"},
    "scroll": {"modifiers", "horizontal", "restore_cursor"},
    "drag": {"button", "modifiers", "restore_cursor"},
    "screenshot": _SCREENSHOT_OPTIONAL_KEYS,
    "ocr_window": {"region", "max_chars"},
    "find_text_on_window": {"region", "max_matches"},
    "wait_window_event": {"timeout_ms", "poll_ms"},
    "type": {"delay_ms"},
    "paste_text": {"restore_clipboard"},
    "run_steps": {"stop_on_error"},
}


def _validate_native_action_object(action: Any, *, inside_run_steps: bool = False) -> dict[str, Any]:
    if not isinstance(action, dict):
        raise AgentError("invalid_args", "Native action must be an object.")
    kind = action.get("kind")
    if not isinstance(kind, str) or kind not in _NATIVE_ACTION_SCHEMAS:
        raise AgentError("invalid_args", "Invalid native action fields.")
    if inside_run_steps and kind not in _RUN_STEPS_ALLOWED_KINDS:
        raise AgentError("invalid_args", f"Action kind {kind!r} is not allowed inside run_steps.")
    required = _NATIVE_ACTION_SCHEMAS[kind] | {"kind"}
    allowed = required | _NATIVE_OPTIONAL_FIELDS.get(kind, set())
    if not required.issubset(action) or not set(action).issubset(allowed):
        raise AgentError("invalid_args", "Invalid native action fields.")

    out = dict(action)
    if kind == "launch" and "approved_dev_admin" in out:
        if type(out["approved_dev_admin"]) is not bool:
            raise AgentError("invalid_args", "approved_dev_admin must be a boolean.")
    if "modifiers" in out:
        if out["modifiers"] is None:
            del out["modifiers"]
        else:
            out["modifiers"] = _validate_modifiers(out["modifiers"])
    if "restore_cursor" in out:
        if out["restore_cursor"] is None:
            del out["restore_cursor"]
        elif type(out["restore_cursor"]) is not bool:
            raise AgentError("invalid_args", f"{kind} restore_cursor must be a boolean.")
    if "relative" in out:
        if out["relative"] is None:
            del out["relative"]
        elif type(out["relative"]) is not bool:
            raise AgentError("invalid_args", "move relative must be a boolean.")
    if "horizontal" in out:
        if out["horizontal"] is None:
            del out["horizontal"]
        elif type(out["horizontal"]) is not bool:
            raise AgentError("invalid_args", "scroll horizontal must be a boolean.")
    if kind == "drag" and "button" in out:
        if out["button"] is None:
            del out["button"]
        elif not isinstance(out["button"], str) or out["button"].strip().lower() not in _ALLOWED_MOUSE_BUTTONS:
            raise AgentError("invalid_args", "Drag button must be 'left', 'right', or 'middle'.")
        else:
            out["button"] = out["button"].strip().lower()
    if kind == "type" and "delay_ms" in out:
        delay_ms = out.get("delay_ms")
        if delay_ms is not None and (type(delay_ms) is not int or not 0 <= delay_ms <= 15):
            raise AgentError("invalid_args", "Typing delay_ms must be an int in 0..15.")
    if kind == "screenshot":
        s_mode = out.get("mode")
        if s_mode is not None and (not isinstance(s_mode, str) or s_mode not in SCREENSHOT_MODES):
            raise AgentError("invalid_args", "Unsupported screenshot mode.")
        is_file_mode = s_mode in ("full_png_file", "full_jpeg_file", "auto_file")
        out_dir = out.get("out_dir")
        if is_file_mode:
            if (
                not isinstance(out_dir, str)
                or not out_dir.strip()
                or len(out_dir) > 260
                or "\0" in out_dir
                or out_dir.startswith(("\\\\", "//"))
                or ".." in out_dir.replace("/", "\\").split("\\")
                or not Path(out_dir).is_absolute()
            ):
                raise AgentError("invalid_args", "File screenshot mode requires a safe absolute out_dir.")
        elif out_dir is not None:
            raise AgentError("invalid_args", "inline_jpeg screenshot mode does not accept out_dir.")
        max_edge = out.get("max_edge")
        if max_edge is not None and (type(max_edge) is not int or not 128 <= max_edge <= 4096):
            raise AgentError("invalid_args", "Screenshot max_edge must be an int in 128..4096.")
        quality = out.get("quality")
        if quality is not None and (type(quality) is not int or not 30 <= quality <= 95):
            raise AgentError("invalid_args", "Screenshot quality must be an int in 30..95.")
        region = out.get("region")
        if region is not None:
            if (
                not isinstance(region, (list, tuple))
                or len(region) != 4
                or any(type(v) is not int for v in region)
            ):
                raise AgentError("invalid_args", "Screenshot region must be 4 integers [left, top, right, bottom].")
            l, t, r, b = region
            if l < 0 or t < 0 or r <= l or b <= t or r > 32_768 or b > 32_768:
                raise AgentError("invalid_args", "Screenshot region must be a valid non-empty window rect.")
            out["region"] = list(region)
    for name in ("x", "y", "x1", "y1", "x2", "y2"):
        if name in out and (type(out[name]) is not int or not _I32_MIN <= out[name] <= _I32_MAX):
            raise AgentError("invalid_args", "Coordinates must be signed 32-bit integers.")
    if kind == "move" and out.get("relative"):
        if abs(out["x"]) > _MAX_RELATIVE_DELTA or abs(out["y"]) > _MAX_RELATIVE_DELTA:
            raise AgentError("invalid_args", "Relative move deltas must be within ±100000.")
    if kind == "click" and (out["button"] not in _ALLOWED_MOUSE_BUTTONS or type(out["clicks"]) is not int or out["clicks"] not in (1, 2, 3)):
        raise AgentError("invalid_args", "Expected left/right/middle button and one to three clicks.")
    if kind == "draw_strokes":
        strokes = out.get("strokes")
        if not isinstance(strokes, (list, tuple)) or not 1 <= len(strokes) <= 64:
            raise AgentError("invalid_args", "draw_strokes requires 1..64 strokes.")
        norm_strokes: list[dict[str, list[list[int]]]] = []
        total_pts = 0
        for stroke in strokes:
            if not isinstance(stroke, Mapping) or set(stroke) != {"points"}:
                raise AgentError("invalid_args", "Each stroke must be an object with 'points'.")
            pts = stroke.get("points")
            if not isinstance(pts, (list, tuple)) or len(pts) < 2:
                raise AgentError("invalid_args", "Each stroke must have at least 2 points.")
            norm_pts: list[list[int]] = []
            for pt in pts:
                if not isinstance(pt, (list, tuple)) or len(pt) != 2:
                    raise AgentError("invalid_args", "Each stroke point must be [x, y].")
                px, py = pt[0], pt[1]
                if type(px) is not int or type(py) is not int or not (_I32_MIN <= px <= _I32_MAX and _I32_MIN <= py <= _I32_MAX):
                    raise AgentError("invalid_args", "Stroke coordinates must be signed 32-bit integers.")
                norm_pts.append([px, py])
            total_pts += len(norm_pts)
            if total_pts > 512:
                raise AgentError("invalid_args", "draw_strokes exceeds 512 total points.")
            norm_strokes.append({"points": norm_pts})
        out["strokes"] = norm_strokes
    if kind == "scroll" and (type(out["delta"]) is not int or not 1 <= abs(out["delta"]) <= 100):
        raise AgentError("invalid_args", "Scroll delta must be nonzero and bounded to 100 ticks.")
    if kind == "type" and (not isinstance(out["text"], str) or len(out["text"]) > MAX_VALUE_LEN or "\0" in out["text"] or type(out["press_enter"]) is not bool):
        raise AgentError("invalid_args", "Invalid text or press_enter flag.")
    if kind == "paste_text":
        text = out.get("text")
        # Never echo pasted text in error messages or logs.
        if not isinstance(text, str) or not text or "\0" in text or len(text.encode("utf-8")) > MAX_PASTE_TEXT_BYTES:
            raise AgentError("invalid_args", f"paste_text requires non-empty UTF-8 text <= {MAX_PASTE_TEXT_BYTES} bytes without NUL bytes.")
        if "restore_clipboard" in out:
            if out["restore_clipboard"] is None:
                del out["restore_clipboard"]
            elif type(out["restore_clipboard"]) is not bool:
                raise AgentError("invalid_args", "paste_text restore_clipboard must be a boolean.")
    if kind == "wait_ms":
        ms = out.get("ms")
        if type(ms) is not int or not 1 <= ms <= MAX_WAIT_MS:
            raise AgentError("invalid_args", f"wait_ms 'ms' must be an int in 1..{MAX_WAIT_MS}.")
    if kind == "run_steps":
        if "stop_on_error" in out:
            if out["stop_on_error"] is None:
                del out["stop_on_error"]
            elif type(out["stop_on_error"]) is not bool:
                raise AgentError("invalid_args", "run_steps stop_on_error must be a boolean.")
        steps = out.get("steps")
        if not isinstance(steps, (list, tuple)) or not 1 <= len(steps) <= MAX_RUN_STEPS:
            raise AgentError("invalid_args", f"run_steps requires 1..{MAX_RUN_STEPS} steps.")
        out["steps"] = [_validate_native_action_object(step, inside_run_steps=True) for step in steps]
    if kind == "hotkey":
        keys = out["keys"]
        if not isinstance(keys, str) or not 1 <= len(keys) <= 120 or not all(c.isascii() and (c.isalnum() or c in "+_- ") for c in keys):
            raise AgentError("invalid_args", "Invalid shortcut.")
    if kind == "manage" and out["action"] not in _MANAGE_WINDOW_ACTIONS:
        raise AgentError("invalid_args", "Unsupported window action.")
    if kind == "browser" and (out["command"] not in BROWSER_COMMANDS or not isinstance(out["text"], str) or len(out["text"]) > 2000):
        raise AgentError("invalid_args", "Unsupported browser command.")
    if kind == "find" and (not isinstance(out["text"], str) or not out["text"].strip() or len(out["text"]) > 200 or _has_control_chars(out["text"])):
        raise AgentError("invalid_args", "Expected short plain text to find.")
    if kind == "system_key" and (out["key"] not in SYSTEM_KEYS or type(out["presses"]) is not int or not 1 <= out["presses"] <= 50):
        raise AgentError("invalid_args", "Unsupported system key.")
    if kind == "set_volume" and (type(out["percent"]) is not int or not 0 <= out["percent"] <= 100):
        raise AgentError("invalid_args", "Volume percent must be an int in 0..100.")
    if kind == "set_mute" and type(out["muted"]) is not bool:
        raise AgentError("invalid_args", "muted must be a boolean.")
    if kind in ("ocr_window", "find_text_on_window"):
        region = out.get("region")
        if region is not None:
            if not isinstance(region, (list, tuple)) or len(region) != 4 or any(type(v) is not int for v in region):
                raise AgentError("invalid_args", "OCR region must be 4 integers [left, top, right, bottom].")
            l, t, r, b = region
            if l < 0 or t < 0 or r <= l or b <= t or r > 32_768 or b > 32_768:
                raise AgentError("invalid_args", "OCR region must be a valid non-empty window rect.")
            out["region"] = list(region)
    if kind == "ocr_window":
        max_chars = out.get("max_chars")
        if max_chars is not None and (type(max_chars) is not int or not 1 <= max_chars <= 4000):
            raise AgentError("invalid_args", "OCR max_chars must be an int in 1..4000.")
    if kind == "find_text_on_window":
        q = out.get("query")
        if not isinstance(q, str) or not q.strip() or len(q.strip()) > 120 or _has_control_chars(q):
            raise AgentError("invalid_args", "OCR query must be non-empty plain text.")
        max_matches = out.get("max_matches")
        if max_matches is not None and (type(max_matches) is not int or not 1 <= max_matches <= 25):
            raise AgentError("invalid_args", "OCR max_matches must be an int in 1..25.")
    if kind == "move_to_monitor" and (type(out["monitor"]) is not int or not 0 <= out["monitor"] <= 15):
        raise AgentError("invalid_args", "Monitor index must be an int in 0..15.")
    if kind == "wait_window_event":
        t_ms = out.get("timeout_ms")
        if t_ms is not None and (type(t_ms) is not int or not 100 <= t_ms <= 5000):
            raise AgentError("invalid_args", "Window event timeout_ms must be an int in 100..5000.")
        p_ms = out.get("poll_ms")
        if p_ms is not None and (type(p_ms) is not int or not 25 <= p_ms <= 250):
            raise AgentError("invalid_args", "Window event poll_ms must be an int in 25..250.")
    if kind == "clipboard_write" and (not isinstance(out["text"], str) or len(out["text"]) > MAX_VALUE_LEN or "\0" in out["text"]):
        raise AgentError("invalid_args", "Invalid clipboard text.")
    if kind == "launch":
        app = out["app"]
        if not isinstance(app, str) or not 1 <= len(app.encode("utf-8")) <= 100 or not all(c.isalnum() or c in " -_." for c in app):
            raise AgentError("invalid_args", "Expected an installed application name without arguments or paths.")
    return out


def _is_window_id(value: Any) -> bool:
    return type(value) is int and 0 < value <= 2**63 - 1


def _validate_scene_args(clean: dict[str, Any]) -> dict[str, Any]:
    nodes, settle = clean.get("max_nodes", DEFAULT_SCENE_NODES), clean.get("settle_ms", 0)
    if set(clean) - {"hwnd", "max_nodes", "settle_ms"} or not _is_non_negative_int(clean.get("hwnd", 0)):
        raise AgentError("invalid_args", "scene takes a window, a node count and a settle time.")
    if type(nodes) is not int or not 1 <= nodes <= MAX_NODES_CAP or type(settle) is not int or not 0 <= settle <= MAX_SETTLE_MS:
        raise AgentError("invalid_args", "The scene request is out of range.")
    return {"hwnd": clean.get("hwnd", 0), "max_nodes": nodes, "settle_ms": settle}


def _validate_find_args(clean: dict[str, Any]) -> dict[str, Any]:
    text, role = clean.get("text"), clean.get("role")
    if set(clean) - {"hwnd", "text", "role", "purpose", "reveal"} or not _is_non_negative_int(clean.get("hwnd", 0)):
        raise AgentError("invalid_args", "find_control takes a window and the words for one control.")
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_FIND_LEN or "\0" in text:
        raise AgentError("invalid_args", f"Name the control in 1 to {MAX_FIND_LEN} characters.")
    if role is not None and not (isinstance(role, str) and role.isascii() and role.isalnum() and len(role) <= MAX_EXPECTED_ROLE_LEN):
        raise AgentError("invalid_args", "Unsupported control role.")
    if clean.get("purpose", "") not in FIND_PURPOSES or type(clean.get("reveal", False)) is not bool:
        raise AgentError("invalid_args", "Unsupported way to look for a control.")
    out = {"hwnd": clean.get("hwnd", 0), "text": text, "purpose": clean.get("purpose", ""), "reveal": clean.get("reveal", False)}
    return {**out, "role": role} if role else out


def _validate_act_args(clean: dict[str, Any]) -> dict[str, Any]:
    needed = {"hwnd", "pid", "element_id", "verb", "expected_role", "expected_name", "expected_rect"}
    optional = {"text", "mode", "submit", "direction", "steps", "to", "real_input", "wait_ms"}
    if not needed <= set(clean) or set(clean) - needed - optional:
        raise AgentError("invalid_args", "Invalid control action fields.")
    verb, text = clean["verb"], clean.get("text", "")
    if not _is_window_id(clean["hwnd"]) or type(clean["pid"]) is not int or not 0 < clean["pid"] <= 2**32 - 1:
        raise AgentError("stale_target", "The control's window is unknown.")
    if verb not in ACT_VERBS:
        raise AgentError("invalid_args", "Unsupported control action.")
    if not all(isinstance(clean[k], str) for k in ("element_id", "expected_role", "expected_name")):
        raise AgentError("invalid_args", "Invalid control identity.")
    if not clean["element_id"] or len(clean["element_id"]) > MAX_ELEMENT_ID_LEN or not clean["expected_role"] or len(clean["expected_name"]) > MAX_EXPECTED_NAME_LEN:
        raise AgentError("invalid_args", "Invalid control identity.")
    rect = clean["expected_rect"]
    if not isinstance(rect, (list, tuple)) or len(rect) != 4 or any(type(v) is not int or not _I32_MIN <= v <= _I32_MAX for v in rect):
        raise AgentError("invalid_args", "Invalid control position.")
    if not isinstance(text, str) or "\0" in text or len(text) > MAX_ACT_TEXT_LEN:
        raise AgentError("invalid_args", f"Text for a control is limited to {MAX_ACT_TEXT_LEN} characters.")
    if clean.get("mode", "replace") not in ("replace", "append", "insert"):
        raise AgentError("invalid_args", "Unsupported way to enter text.")
    if any(type(clean[k]) is not bool for k in ("submit", "real_input") if k in clean):
        raise AgentError("invalid_args", "submit and real_input must be true or false.")
    if (verb == "scroll") != (clean.get("direction") in _ALLOWED_SCROLL_DIRECTIONS):
        raise AgentError("invalid_args", "Scrolling needs up, down, left or right.")
    if "steps" in clean and (type(clean["steps"]) is not int or not 1 <= clean["steps"] <= MAX_SCROLL_STEPS):
        raise AgentError("invalid_args", f"steps must be 1 to {MAX_SCROLL_STEPS}.")
    to = clean.get("to")
    if (verb == "drag") != (to is not None):
        raise AgentError("invalid_args", "Only a drag needs somewhere to drop.")
    if to is not None and (not isinstance(to, (list, tuple)) or len(to) != 2 or any(type(v) is not int or abs(v) > 100_000 for v in to)):
        raise AgentError("invalid_args", "Invalid place to drop.")
    if "wait_ms" in clean and (type(clean["wait_ms"]) is not int or not 0 <= clean["wait_ms"] <= MAX_ACT_WAIT_MS):
        raise AgentError("invalid_args", "wait_ms is out of range.")
    out = {**clean, "expected_rect": list(rect)}
    return {**out, "to": list(to)} if to is not None else out


def _validate_args(op: str, args: Mapping[str, Any]) -> dict[str, Any]:
    if op not in _ALLOWED_OPS:
        raise AgentError("invalid_request", f"Unsupported sidecar operation: {op!r}.")
    if not isinstance(args, Mapping):
        raise AgentError("invalid_args", "Sidecar arguments must be a mapping.")
    clean = dict(args)

    if op == "native_action":
        if "activate" in clean and type(clean["activate"]) is not bool:
            raise AgentError("invalid_args", "activate must be a boolean.")
        if "evidence" in clean and type(clean["evidence"]) is not bool:
            raise AgentError("invalid_args", "evidence must be a boolean.")
        if set(clean) - {"activate", "evidence"} != {"hwnd", "pid", "action"}:
            raise AgentError("invalid_args", "Native actions require hwnd, pid and action.")
        action = _validate_native_action_object(clean["action"], inside_run_steps=False)
        kind = action["kind"]
        target_optional = kind in _TARGET_OPTIONAL_NATIVE_KINDS
        hwnd_val, pid_val = clean["hwnd"], clean["pid"]
        for name, value, upper in (("hwnd", hwnd_val, 2**63 - 1), ("pid", pid_val, 2**32 - 1)):
            lower = 0 if target_optional else 1
            if type(value) is not int or not lower <= value <= upper:
                raise AgentError("invalid_args", f"Invalid native {name}.")
        if target_optional and (hwnd_val == 0) != (pid_val == 0):
            raise AgentError(
                "invalid_args",
                "Target window handle and process identity must both be provided or both be zero.",
            )
        return {**clean, "action": action}

    if op == "scene":
        return _validate_scene_args(clean)

    if op == "find_control":
        return _validate_find_args(clean)

    if op == "act":
        return _validate_act_args(clean)

    if op == "find_browser":
        browser = clean.get("browser", "")
        if set(clean) - {"browser"} or not isinstance(browser, str) or len(browser) > 40 or (browser and not browser.isalnum()):
            raise AgentError("invalid_args", "Invalid browser name.")
        return {"browser": browser}

    if op == "read_page":
        nodes = clean.get("max_nodes", 120)
        if set(clean) - {"hwnd", "max_nodes"} or not _is_non_negative_int(clean.get("hwnd")) or type(nodes) is not int or not 1 <= nodes <= MAX_NODES_CAP:
            raise AgentError("invalid_args", "read_page needs a window and a bounded node count.")
        return {"hwnd": clean["hwnd"], "max_nodes": nodes}

    if op == "page_input":
        allowed = {"element_id", "event", "text", "submit", "expected_role", "expected_name", "expected_rect"}
        rect = clean.get("expected_rect")
        if set(clean) != allowed or clean["event"] not in PAGE_EVENTS or type(clean["submit"]) is not bool:
            raise AgentError("invalid_args", "Unsupported page input.")
        if not all(isinstance(clean[k], str) for k in ("element_id", "text", "expected_role", "expected_name")):
            raise AgentError("invalid_args", "Invalid page target.")
        if not isinstance(rect, (list, tuple)) or len(rect) != 4 or any(type(v) is not int for v in rect):
            raise AgentError("invalid_args", "Invalid page target position.")
        if clean["event"] not in ("type", "choose") and (clean["text"] or clean["submit"]):
            raise AgentError("invalid_args", "Only typing takes text.")
        if len(clean["text"]) > MAX_VALUE_LEN or "\0" in clean["text"]:
            raise AgentError("invalid_args", "Invalid page text.")
        return {**clean, "expected_rect": list(rect)}

    if op == "pointer":
        if set(clean) != {"event", "x", "y"} or clean["event"] not in POINTER_EVENTS:
            raise AgentError("invalid_args", "Unsupported pointer event.")
        if any(type(clean[k]) is not int or abs(clean[k]) > 100_000 for k in ("x", "y")):
            raise AgentError("invalid_args", "Pointer values must be bounded integers.")
        return clean

    if op in ("ping", "query_focused", "stop_release_inputs", "shutdown"):
        if clean:
            raise AgentError("invalid_args", f"Operation '{op}' accepts no arguments.")
        return {}

    if op == "list_windows":
        extra = set(clean) - {"limit"}
        if extra:
            raise AgentError("invalid_args", f"Unknown list_windows arg(s): {sorted(extra)}.")
        limit = clean.get("limit", 50)
        if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= MAX_WINDOWS_CAP):
            raise AgentError("invalid_args", f"list_windows 'limit' must be an int in 1..{MAX_WINDOWS_CAP}.")
        return {"limit": limit}

    if op == "observe":
        extra = set(clean) - {"hwnd", "max_nodes"}
        if extra:
            raise AgentError("invalid_args", f"Unknown observe arg(s): {sorted(extra)}.")
        hwnd = clean.get("hwnd", 0)
        if not _is_non_negative_int(hwnd):
            raise AgentError("invalid_args", "observe 'hwnd' must be a non-negative int.")
        max_nodes = clean.get("max_nodes", 60)
        if isinstance(max_nodes, bool) or not isinstance(max_nodes, int) or not (1 <= max_nodes <= MAX_NODES_CAP):
            raise AgentError("invalid_args", f"observe 'max_nodes' must be an int in 1..{MAX_NODES_CAP}.")
        return {"hwnd": hwnd, "max_nodes": max_nodes}

    if op == "query_controls":
        extra = set(clean) - {"hwnd", "roles", "name_hint", "limit"}
        if extra:
            raise AgentError("invalid_args", f"Unknown query_controls arg(s): {sorted(extra)}.")
        hwnd = clean.get("hwnd", 0)
        if not _is_non_negative_int(hwnd):
            raise AgentError("invalid_args", "query_controls 'hwnd' must be a non-negative int.")
        limit = clean.get("limit", 30)
        if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= MAX_CONTROLS_CAP):
            raise AgentError("invalid_args", f"query_controls 'limit' must be an int in 1..{MAX_CONTROLS_CAP}.")
        out: dict[str, Any] = {"hwnd": hwnd, "limit": limit}
        if "roles" in clean and clean["roles"] is not None:
            roles = clean["roles"]
            if not isinstance(roles, (list, tuple)) or len(roles) > MAX_ROLES_LEN:
                raise AgentError("invalid_args", f"'roles' must be a list of at most {MAX_ROLES_LEN} strings.")
            norm_roles: list[str] = []
            for r in roles:
                if not isinstance(r, str):
                    raise AgentError("invalid_args", "Every role must be a string.")
                rn = r.strip().lower()
                if rn not in _ALLOWED_ROLES:
                    raise AgentError("invalid_args", f"Unsupported control role: {rn!r}.")
                norm_roles.append(rn)
            out["roles"] = norm_roles
        if "name_hint" in clean and clean["name_hint"] is not None:
            hint = clean["name_hint"]
            if not isinstance(hint, str):
                raise AgentError("invalid_args", "'name_hint' must be a string.")
            hint = hint.strip()
            if len(hint.encode("utf-8")) > MAX_NAME_HINT_LEN:
                raise AgentError("invalid_args", f"'name_hint' exceeds {MAX_NAME_HINT_LEN} UTF-8 bytes.")
            if hint:
                out["name_hint"] = hint
        return out

    if op == "element_from_point":
        extra = set(clean) - {"x", "y", "expected_hwnd"}
        if extra or "x" not in clean or "y" not in clean:
            raise AgentError("invalid_args", "element_from_point requires only x, y, and optional expected_hwnd.")
        for key in ("x", "y"):
            val = clean[key]
            if type(val) is not int or not -100_000 <= val <= 100_000:
                raise AgentError("invalid_args", f"Argument '{key}' must be an int within ±100000.")
        exp = clean.get("expected_hwnd")
        if exp is not None and (type(exp) is not int or exp <= 0):
            raise AgentError("invalid_args", "expected_hwnd must be a positive integer.")
        out = {"x": clean["x"], "y": clean["y"]}
        if exp is not None:
            out["expected_hwnd"] = exp
        return out

    if op == "list_browser_tabs":
        extra = set(clean) - {"hwnd"}
        if extra:
            raise AgentError("invalid_args", f"Unknown list_browser_tabs arg(s): {sorted(extra)}.")
        hwnd = clean.get("hwnd", 0)
        if not _is_non_negative_int(hwnd):
            raise AgentError("invalid_args", "list_browser_tabs 'hwnd' must be a non-negative int.")
        return {"hwnd": hwnd}

    if op == "activate_browser_tab":
        extra = set(clean) - {"hwnd", "query"}
        if extra:
            raise AgentError("invalid_args", f"Unknown activate_browser_tab arg(s): {sorted(extra)}.")
        hwnd = clean.get("hwnd", 0)
        if not _is_non_negative_int(hwnd):
            raise AgentError("invalid_args", "activate_browser_tab 'hwnd' must be a non-negative int.")
        raw_query = clean.get("query")
        if not isinstance(raw_query, str):
            raise AgentError("invalid_args", "activate_browser_tab 'query' must be a non-empty string.")
        if _has_control_chars(raw_query):
            raise AgentError("invalid_args", "activate_browser_tab 'query' must not contain control characters.")
        query = raw_query.strip()
        if not (1 <= len(query) <= MAX_TAB_QUERY_LEN):
            raise AgentError(
                "invalid_args",
                f"activate_browser_tab 'query' length must be between 1 and {MAX_TAB_QUERY_LEN}.",
            )
        return {"hwnd": hwnd, "query": query}

    if op in ("verify_target", "invoke_control", "toggle", "select", "focus"):
        return _validate_target_args(op, clean)

    if op == "set_value":
        extra = set(clean) - {"element_id", "value", "expected_role", "expected_name", "expected_rect"}
        if extra:
            raise AgentError("invalid_args", f"Unknown set_value arg(s): {sorted(extra)}.")
        value = clean.get("value")
        # Never echo or include `value` in error messages or logs.
        if not isinstance(value, str):
            raise AgentError("invalid_args", "set_value 'value' must be a string.")
        if "\x00" in value:
            raise AgentError("invalid_args", "set_value 'value' must not contain NUL bytes.")
        if len(value) > MAX_VALUE_LEN:
            raise AgentError("invalid_args", f"set_value 'value' exceeds {MAX_VALUE_LEN} characters.")
        base_args = {k: v for k, v in clean.items() if k != "value"}
        out = _validate_target_args(op, base_args)
        out["value"] = value
        return out

    if op == "expand":
        extra = set(clean) - {"element_id", "expand", "expected_role", "expected_name", "expected_rect"}
        if extra:
            raise AgentError("invalid_args", f"Unknown expand arg(s): {sorted(extra)}.")
        expand = clean.get("expand", True)
        if not isinstance(expand, bool):
            raise AgentError("invalid_args", "expand 'expand' must be a boolean.")
        base_args = {k: v for k, v in clean.items() if k != "expand"}
        out = _validate_target_args(op, base_args)
        out["expand"] = expand
        return out

    if op == "scroll":
        extra = set(clean) - {"element_id", "direction", "expected_role", "expected_name", "expected_rect"}
        if extra:
            raise AgentError("invalid_args", f"Unknown scroll arg(s): {sorted(extra)}.")
        raw_dir = clean.get("direction")
        if not isinstance(raw_dir, str):
            raise AgentError("invalid_args", "scroll 'direction' must be a string.")
        direction = raw_dir.strip().lower()
        if direction not in _ALLOWED_SCROLL_DIRECTIONS:
            raise AgentError(
                "invalid_args",
                "scroll 'direction' must be one of: up, down, left, right.",
            )
        base_args = {k: v for k, v in clean.items() if k != "direction"}
        out = _validate_target_args(op, base_args)
        out["direction"] = direction
        return out

    if op in ("grid_info", "window_pattern_state"):
        extra = set(clean) - {"element_id"}
        if extra:
            raise AgentError("invalid_args", f"Unknown {op} arg(s): {sorted(extra)}.")
        eid = clean.get("element_id")
        if not isinstance(eid, str) or not eid.strip() or len(eid) > MAX_ELEMENT_ID_LEN:
            raise AgentError("invalid_args", f"{op} requires a valid element_id.")
        return {"element_id": eid.strip()}

    if op == "grid_cell":
        extra = set(clean) - {"element_id", "row", "column"}
        if extra:
            raise AgentError("invalid_args", f"Unknown grid_cell arg(s): {sorted(extra)}.")
        eid = clean.get("element_id")
        row, col = clean.get("row", 0), clean.get("column", 0)
        if not isinstance(eid, str) or not eid.strip() or len(eid) > MAX_ELEMENT_ID_LEN:
            raise AgentError("invalid_args", "grid_cell requires a valid element_id.")
        if type(row) is not int or not (0 <= row < MAX_GRID_ROWS):
            raise AgentError("invalid_args", f"grid_cell 'row' must be an int in 0..{MAX_GRID_ROWS - 1}.")
        if type(col) is not int or not (0 <= col < MAX_GRID_COLS):
            raise AgentError("invalid_args", f"grid_cell 'column' must be an int in 0..{MAX_GRID_COLS - 1}.")
        return {"element_id": eid.strip(), "row": row, "column": col}

    if op == "window_pattern_action":
        extra = set(clean) - {"element_id", "action", "x", "y", "width", "height"}
        if extra:
            raise AgentError("invalid_args", f"Unknown window_pattern_action arg(s): {sorted(extra)}.")
        eid = clean.get("element_id")
        raw_action = clean.get("action")
        if not isinstance(eid, str) or not eid.strip() or len(eid) > MAX_ELEMENT_ID_LEN:
            raise AgentError("invalid_args", "window_pattern_action requires a valid element_id.")
        if not isinstance(raw_action, str):
            raise AgentError("invalid_args", "window_pattern_action requires 'action'.")
        action = raw_action.strip().lower()
        if action not in _ALLOWED_WINDOW_PATTERN_ACTIONS:
            raise AgentError("invalid_args", f"Unsupported window_pattern_action: {action!r}.")
        out: dict[str, Any] = {"element_id": eid.strip(), "action": action}
        if action == "move":
            x, y = clean.get("x"), clean.get("y")
            if type(x) is not int or type(y) is not int or abs(x) > 32_768 or abs(y) > 32_768:
                raise AgentError("invalid_args", "window_pattern_action 'move' requires bounded integer x, y.")
            out["x"], out["y"] = x, y
        elif action == "resize":
            w, h = clean.get("width"), clean.get("height")
            if type(w) is not int or type(h) is not int or not (1 <= w <= 16_384) or not (1 <= h <= 16_384):
                raise AgentError("invalid_args", "window_pattern_action 'resize' requires width/height in 1..16384.")
            out["width"], out["height"] = w, h
        return out

    if op == "read_text_selection":
        extra = set(clean) - {"element_id", "max_chars"}
        if extra:
            raise AgentError("invalid_args", f"Unknown read_text_selection arg(s): {sorted(extra)}.")
        eid = clean.get("element_id")
        max_chars = clean.get("max_chars", MAX_RICH_TEXT_CHARS)
        if not isinstance(eid, str) or not eid.strip() or len(eid) > MAX_ELEMENT_ID_LEN:
            raise AgentError("invalid_args", "read_text_selection requires a valid element_id.")
        if type(max_chars) is not int or not (1 <= max_chars <= MAX_RICH_TEXT_CHARS):
            raise AgentError("invalid_args", f"read_text_selection 'max_chars' must be in 1..{MAX_RICH_TEXT_CHARS}.")
        return {"element_id": eid.strip(), "max_chars": max_chars}

    if op == "clipboard_formats":
        if clean:
            raise AgentError("invalid_args", "clipboard_formats accepts no arguments.")
        return {}

    if op == "clipboard_read_files":
        extra = set(clean) - {"max_files"}
        if extra:
            raise AgentError("invalid_args", f"Unknown clipboard_read_files arg(s): {sorted(extra)}.")
        max_files = clean.get("max_files", MAX_CLIPBOARD_FILES)
        if type(max_files) is not int or not (1 <= max_files <= MAX_CLIPBOARD_FILES):
            raise AgentError("invalid_args", f"clipboard_read_files 'max_files' must be in 1..{MAX_CLIPBOARD_FILES}.")
        return {"max_files": max_files}

    if op == "clipboard_write_files":
        extra = set(clean) - {"paths"}
        if extra:
            raise AgentError("invalid_args", f"Unknown clipboard_write_files arg(s): {sorted(extra)}.")
        paths = clean.get("paths")
        if not isinstance(paths, (list, tuple)) or not (1 <= len(paths) <= MAX_CLIPBOARD_FILES):
            raise AgentError("invalid_args", f"clipboard_write_files requires 1..{MAX_CLIPBOARD_FILES} paths.")
        cleaned_paths: list[str] = []
        for raw_p in paths:
            if not isinstance(raw_p, str) or not raw_p.strip() or len(raw_p.strip()) > 260 or "\x00" in raw_p:
                raise AgentError("invalid_args", "Invalid clipboard file path.")
            cleaned_paths.append(raw_p.strip())
        return {"paths": cleaned_paths}

    if op == "observe_and_capture":
        extra = set(clean) - {"hwnd", "max_nodes", "mode", "out_dir", "max_edge", "quality", "region"}
        if extra:
            raise AgentError("invalid_args", f"Unknown observe_and_capture arg(s): {sorted(extra)}.")
        hwnd = clean.get("hwnd", 0)
        max_nodes = clean.get("max_nodes", MAX_NODES_CAP)
        if not _is_non_negative_int(hwnd):
            raise AgentError("invalid_args", "observe_and_capture 'hwnd' must be a non-negative integer.")
        if type(max_nodes) is not int or not 1 <= max_nodes <= MAX_NODES_CAP:
            raise AgentError("invalid_args", f"observe_and_capture 'max_nodes' must be an int in 1..{MAX_NODES_CAP}.")
        return clean

    if op == "observe_and_capture":
        extra = set(clean) - {"hwnd", "max_nodes", "mode", "out_dir", "max_edge", "quality", "region"}
        if extra:
            raise AgentError("invalid_args", f"Unknown observe_and_capture arg(s): {sorted(extra)}.")
        hwnd = clean.get("hwnd", 0)
        max_nodes = clean.get("max_nodes", MAX_NODES_CAP)
        if not _is_non_negative_int(hwnd):
            raise AgentError("invalid_args", "observe_and_capture 'hwnd' must be a non-negative integer.")
        if type(max_nodes) is not int or not 1 <= max_nodes <= MAX_NODES_CAP:
            raise AgentError("invalid_args", f"observe_and_capture 'max_nodes' must be an int in 1..{MAX_NODES_CAP}.")
        return clean

    if op == "cv_wait_transition":
        extra = set(clean) - {"timeout_ms", "settle_ms"}
        if extra:
            raise AgentError("invalid_args", f"Unknown cv_wait_transition arg(s): {sorted(extra)}.")
        timeout_ms = clean.get("timeout_ms", DEFAULT_CV_TIMEOUT_MS)
        if (
            isinstance(timeout_ms, bool)
            or not isinstance(timeout_ms, int)
            or not (MIN_CV_TIMEOUT_MS <= timeout_ms <= MAX_CV_TIMEOUT_MS)
        ):
            raise AgentError(
                "invalid_args",
                f"cv_wait_transition 'timeout_ms' must be an int in {MIN_CV_TIMEOUT_MS}..{MAX_CV_TIMEOUT_MS}.",
            )
        settle_ms = clean.get("settle_ms", DEFAULT_CV_SETTLE_MS)
        if (
            isinstance(settle_ms, bool)
            or not isinstance(settle_ms, int)
            or not (MIN_CV_SETTLE_MS <= settle_ms <= MAX_CV_SETTLE_MS)
        ):
            raise AgentError(
                "invalid_args",
                f"cv_wait_transition 'settle_ms' must be an int in {MIN_CV_SETTLE_MS}..{MAX_CV_SETTLE_MS}.",
            )
        return {"timeout_ms": timeout_ms, "settle_ms": settle_ms}

    return clean


def _validate_response(data: Any, expected_id: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise AgentError("sidecar_protocol_error", "Sidecar response is not a JSON object.")
    if data.get("protocol_version") != PROTOCOL_VERSION:
        raise AgentError(
            "sidecar_protocol_error",
            f"Unexpected sidecar protocol_version: {data.get('protocol_version')!r}.",
        )
    if data.get("id") != expected_id:
        raise AgentError("sidecar_protocol_error", "Sidecar response ID mismatch.")
    ok = data.get("ok")
    if not isinstance(ok, bool):
        raise AgentError("sidecar_protocol_error", "Sidecar response missing boolean 'ok'.")
    if ok:
        if "result" not in data or not isinstance(data["result"], dict):
            raise AgentError("sidecar_protocol_error", "Sidecar success response missing object 'result'.")
        return data["result"]
    err = data.get("error")
    if not isinstance(err, dict):
        raise AgentError("sidecar_protocol_error", "Sidecar error response missing object 'error'.")
    code = str(err.get("code") or "sidecar_error")
    msg = str(err.get("message") or "Sidecar operation failed.")
    raise AgentError(code, msg)


class RustControlClient:
    """Thread-safe, supervised JSON-lines client for `nikki-ctl.exe`."""

    def __init__(
        self,
        exe_path: Optional[Path | str] = None,
        *,
        default_timeout_s: float = DEFAULT_TIMEOUT_S,
        exclude_pid: Optional[int] = None,
    ) -> None:
        self.exe_path = Path(exe_path) if exe_path is not None else default_sidecar_path()
        self.default_timeout_s = max(MIN_TIMEOUT_S, min(MAX_TIMEOUT_S, float(default_timeout_s)))
        self._exclude_pid = os.getpid() if exclude_pid is None else int(exclude_pid)

        self._lifecycle_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._pending_lock = threading.Lock()
        self._pending: dict[str, _PendingCall] = {}
        self._proc: Optional[subprocess.Popen[str]] = None
        self._job: Optional[_KillOnCloseJob] = None
        self._reader: Optional[threading.Thread] = None
        self._stderr_reader: Optional[threading.Thread] = None
        self._stderr_tail: collections.deque[str] = collections.deque(maxlen=40)
        self._closed = False
        self.unknown_id_count = 0
        self.protocol_error_count = 0
        self.restart_epoch = 0
        self.last_startup_ms: Optional[float] = None
        self._consecutive_busy = 0
        self._atexit_registered = False

    @property
    def is_running(self) -> bool:
        proc = self._proc
        return proc is not None and proc.poll() is None

    @property
    def pid(self) -> Optional[int]:
        proc = self._proc
        return proc.pid if (proc is not None and proc.poll() is None) else None

    @property
    def stderr_tail(self) -> tuple[str, ...]:
        return tuple(self._stderr_tail)

    def _build_cmd(self) -> list[str]:
        return [str(self.exe_path), "--exclude-pid", str(self._exclude_pid)]

    def start(self) -> None:
        with self._lifecycle_lock:
            if self.is_running:
                return
            if not self.exe_path.is_file():
                raise AgentError(
                    "sidecar_missing",
                    f"Rust sidecar executable not found at '{self.exe_path}'. "
                    "Reinstall Nikki, or run 'cargo build --release -p nikki-ctl' in the native folder.",
                )
            _warn_if_sidecar_stale(self.exe_path)
            self._closed = False
            t0 = time.perf_counter()
            creationflags = _CREATE_NO_WINDOW if sys.platform == "win32" else 0
            try:
                proc = subprocess.Popen(
                    self._build_cmd(),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    env=child_env(nikki_settings=False),
                    creationflags=creationflags,
                )
            except OSError as exc:
                raise AgentError("sidecar_start_failed", f"Failed to start nikki-ctl: {exc}") from exc

            job = _KillOnCloseJob()
            job.assign(proc)
            self._proc = proc
            self._job = job

            self._reader = threading.Thread(
                target=self._stdout_loop,
                args=(proc,),
                name="nikki-ctl-stdout",
                daemon=True,
            )
            self._stderr_reader = threading.Thread(
                target=self._stderr_loop,
                args=(proc,),
                name="nikki-ctl-stderr",
                daemon=True,
            )
            self._reader.start()
            self._stderr_reader.start()

            if not self._atexit_registered:
                atexit.register(self.close)
                self._atexit_registered = True

            self.restart_epoch += 1
            self.last_startup_ms = (time.perf_counter() - t0) * 1000.0

    def _fail_all_pending(self, err: AgentError) -> None:
        with self._pending_lock:
            pending = list(self._pending.values())
            self._pending.clear()
        for entry in pending:
            entry.error = err
            entry.event.set()

    def _stderr_loop(self, proc: subprocess.Popen[str]) -> None:
        stream = proc.stderr
        if stream is None:
            return
        try:
            for line in stream:
                text = line.rstrip()
                if text:
                    self._stderr_tail.append(redact_text(text)[:400])
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("agent.drivers.rust_ctl:1065", _nikki_exc)

    def _stdout_loop(self, proc: subprocess.Popen[str]) -> None:
        stream = proc.stdout
        if stream is None:
            self._fail_all_pending(AgentError("sidecar_crashed", "nikki-ctl stdout closed."))
            return
        raw_buf = getattr(stream, "buffer", None)
        try:
            while True:
                if raw_buf is not None:
                    raw_bytes = raw_buf.readline(MAX_LINE_BYTES + 1)
                    if not raw_bytes:
                        break
                    if len(raw_bytes) > MAX_LINE_BYTES:
                        self.protocol_error_count += 1
                        self._fail_all_pending(
                            AgentError("sidecar_protocol_error", "Sidecar response exceeds the frame limit.")
                        )
                        self.terminate_force()
                        return
                    try:
                        raw_line = raw_bytes.decode("utf-8")
                    except UnicodeDecodeError:
                        self.protocol_error_count += 1
                        self._fail_all_pending(
                            AgentError("sidecar_protocol_error", "nikki-ctl emitted invalid UTF-8.")
                        )
                        self.terminate_force()
                        return
                else:
                    raw_chunk = stream.readline(MAX_LINE_BYTES + 1)
                    if not raw_chunk:
                        break
                    if isinstance(raw_chunk, bytes):
                        if len(raw_chunk) > MAX_LINE_BYTES:
                            self.protocol_error_count += 1
                            self._fail_all_pending(
                                AgentError("sidecar_protocol_error", "Sidecar response exceeds the frame limit.")
                            )
                            self.terminate_force()
                            return
                        try:
                            raw_line = raw_chunk.decode("utf-8")
                        except UnicodeDecodeError:
                            self.protocol_error_count += 1
                            self._fail_all_pending(
                                AgentError("sidecar_protocol_error", "nikki-ctl emitted invalid UTF-8.")
                            )
                            self.terminate_force()
                            return
                    else:
                        if len(raw_chunk.encode("utf-8")) > MAX_LINE_BYTES:
                            self.protocol_error_count += 1
                            self._fail_all_pending(
                                AgentError("sidecar_protocol_error", "Sidecar response exceeds the frame limit.")
                            )
                            self.terminate_force()
                            return
                        raw_line = raw_chunk
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except ValueError:
                    self.protocol_error_count += 1
                    self._fail_all_pending(
                        AgentError("sidecar_protocol_error", "nikki-ctl emitted malformed JSON.")
                    )
                    self.terminate_force()
                    return
                if not isinstance(data, dict):
                    self.protocol_error_count += 1
                    self._fail_all_pending(
                        AgentError("sidecar_protocol_error", "nikki-ctl emitted non-object JSON.")
                    )
                    self.terminate_force()
                    return
                req_id = data.get("id")
                if not isinstance(req_id, str) or not req_id:
                    self.protocol_error_count += 1
                    err_obj = data.get("error") if isinstance(data.get("error"), dict) else {}
                    code = str(err_obj.get("code") or "sidecar_protocol_error")
                    msg = str(err_obj.get("message") or "nikki-ctl protocol error without request id.")
                    self._fail_all_pending(AgentError(code, msg))
                    self.terminate_force()
                    return
                with self._pending_lock:
                    entry = self._pending.pop(req_id, None)
                if entry is None:
                    self.unknown_id_count += 1
                    continue
                entry.response = data
                entry.event.set()
        except Exception as exc:
            self._fail_all_pending(AgentError("sidecar_crashed", f"nikki-ctl reader error: {exc}"))
            return

        if not self._closed and self._proc is proc:
            rc = proc.poll()
            self._fail_all_pending(
                AgentError("sidecar_crashed", f"nikki-ctl exited unexpectedly (code={rc}).")
            )

    def call(
        self,
        op: str,
        args: Optional[Mapping[str, Any]] = None,
        *,
        timeout_s: Optional[float] = None,
        auto_start: bool = True,
    ) -> dict[str, Any]:
        clean_args = _validate_args(op, args or {})
        if timeout_s is None:
            effective_timeout = self.default_timeout_s
            if op == "cv_wait_transition":
                wait_s = (clean_args["timeout_ms"] + clean_args["settle_ms"] + 500) / 1000.0
                effective_timeout = max(effective_timeout, wait_s)
        else:
            effective_timeout = float(timeout_s)
        effective_timeout = max(MIN_TIMEOUT_S, min(MAX_TIMEOUT_S, effective_timeout))

        if auto_start and not self.is_running:
            self.start()
        with self._lifecycle_lock:
            proc = self._proc
        if proc is None or proc.poll() is not None or proc.stdin is None:
            raise AgentError("sidecar_crashed", "nikki-ctl is not running.")

        req_id = uuid.uuid4().hex
        payload = json.dumps(
            {
                "id": req_id,
                "op": op,
                "args": clean_args,
                "timeout_ms": int(effective_timeout * 1000),
            },
            separators=(",", ":"),
            ensure_ascii=False,
        ) + "\n"
        if len(payload.encode("utf-8")) > MAX_LINE_BYTES:
            raise AgentError("request_too_large", "Serialized sidecar request exceeds limit.")

        entry = _PendingCall(event=threading.Event())
        with self._pending_lock:
            self._pending[req_id] = entry

        try:
            with self._write_lock:
                proc.stdin.write(payload)
                proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError) as exc:
            with self._pending_lock:
                self._pending.pop(req_id, None)
            raise AgentError("sidecar_crashed", f"Failed writing to nikki-ctl stdin: {exc}") from exc

        if not entry.event.wait(effective_timeout):
            with self._pending_lock:
                self._pending.pop(req_id, None)
                should_respawn = False
                if op not in ("stop_release_inputs", "shutdown"):
                    self._consecutive_busy += 1
                    if self._consecutive_busy >= _WATCHDOG_BUSY_LIMIT:
                        self._consecutive_busy = 0
                        should_respawn = True
            # Never retry an operation with uncertain delivery. Cancel the entire
            # sidecar generation (or respawn after consecutive stalls) before a
            # caller can submit replacement work.
            if op not in ("stop_release_inputs", "shutdown"):
                if should_respawn:
                    self.terminate_force()
                else:
                    try:
                        self.call("stop_release_inputs", {}, timeout_s=0.5, auto_start=False)
                    except AgentError:
                        self.terminate_force()
            raise AgentError(
                "sidecar_timeout",
                f"nikki-ctl operation '{op}' timed out after {effective_timeout:.2f}s.",
            )

        if entry.error is not None:
            if op not in ("stop_release_inputs", "shutdown"):
                with self._pending_lock:
                    self._consecutive_busy = 0
            raise entry.error
        try:
            res = _validate_response(entry.response, req_id)
        except AgentError as exc:
            if op not in ("stop_release_inputs", "shutdown"):
                should_respawn = False
                with self._pending_lock:
                    if exc.code == "busy":
                        self._consecutive_busy += 1
                        if self._consecutive_busy >= _WATCHDOG_BUSY_LIMIT:
                            self._consecutive_busy = 0
                            should_respawn = True
                    else:
                        self._consecutive_busy = 0
                if should_respawn:
                    self.terminate_force()
            raise
        if op not in ("stop_release_inputs", "shutdown"):
            with self._pending_lock:
                self._consecutive_busy = 0
        return res

    async def call_async(
        self,
        op: str,
        args: Optional[Mapping[str, Any]] = None,
        *,
        timeout_s: Optional[float] = None,
    ) -> dict[str, Any]:
        """Run a sidecar call off the asyncio event loop."""
        try:
            return await asyncio.to_thread(self.call, op, args, timeout_s=timeout_s)
        except asyncio.CancelledError:
            try:
                await asyncio.shield(asyncio.to_thread(
                    self.call, "stop_release_inputs", {}, timeout_s=0.5, auto_start=False,
                ))
            except AgentError:
                self.terminate_force()
            raise

    def terminate_force(self) -> None:
        """Force-stop the child process and fail any pending requests."""
        with self._pending_lock:
            self._consecutive_busy = 0
        with self._lifecycle_lock:
            proc, self._proc = self._proc, None
            job, self._job = self._job, None
            self._closed = True
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=0.5)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=0.5)
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("agent.drivers.rust_ctl:1271", _nikki_exc)
        if proc is not None:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception as _nikki_exc:
                        from nikki.core.app_log import report_error as _nikki_report_error
                        _nikki_report_error("agent.drivers.rust_ctl:1278", _nikki_exc)
        if job is not None:
            job.close()
        self._fail_all_pending(AgentError("sidecar_stopped", "nikki-ctl was stopped."))

    def close(self) -> None:
        """Gracefully shut down `nikki-ctl` (best-effort `shutdown` then wait/kill)."""
        with self._lifecycle_lock:
            proc = self._proc
            registered = self._atexit_registered
            self._atexit_registered = False
            if proc is None:
                self._closed = True
                if registered:
                    atexit.unregister(self.close)
                return
            self._closed = True

        if registered:
            atexit.unregister(self.close)

        if proc.poll() is None:
            try:
                self.call("shutdown", {}, timeout_s=0.5, auto_start=False)
            except AgentError:
                pass
            try:
                proc.wait(timeout=SHUTDOWN_WAIT_S)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("agent.drivers.rust_ctl:1307", _nikki_exc)

        self.terminate_force()


def _format_window_summary(items: list[dict[str, Any]]) -> str:
    if not items:
        return "No open windows found."
    lines = [
        f"- {w.get('process') or w.get('process_name') or 'app'} (hwnd={w.get('hwnd')})"
        f"{' [minimized]' if w.get('is_minimized') else ''}: {w.get('title') or ''}"
        for w in items[:15]
    ]
    return f"Open windows ({len(items)}):\n" + "\n".join(lines)


def _format_snapshot_summary(snap: dict[str, Any]) -> str:
    from nikki.automation import ui_policy

    win = snap.get("window") or {}
    nodes = snap.get("nodes") or []
    title = str(win.get("title") or "").strip()
    proc = str(win.get("process") or win.get("process_name") or "").strip()
    shown = "Notepad" if proc.lower().removesuffix(".exe") == "notepad" else ui_policy.scrub_text(title)[:80]
    lines = [f"Window: {shown} ({proc}) — {len(nodes)} control(s)"]
    for n in nodes[:25]:
        name = "[protected]" if n.get("is_protected") else ui_policy.visible_name(n, title, proc)
        if name is None:
            continue
        role = str(n.get("role") or "")
        nid = str(n.get("id") or "")
        lines.append(f"  {nid}: {role} {name!r}".rstrip())
    return "\n".join(lines)


_NATIVE_APP_NAMES = {
    "vs code": ("Visual Studio Code",),
    "chrome": ("Google Chrome",),
    "edge": ("Microsoft Edge",),
    "vlc": ("VLC media player",),
    "teams": ("Microsoft Teams",),
    "outlook": ("Outlook (classic)", "Outlook (new)"),
    "zoom": ("Zoom Workplace",),
}


def app_names(app: str) -> tuple[str, ...]:
    from nikki.automation.app_launcher import canonical_name

    raw = str(app or "").strip()
    known = canonical_name(raw)
    names = [raw, *([known] if known else []), *_NATIVE_APP_NAMES.get(known, ())]
    return tuple({n.lower(): n for n in reversed(names)}.values())[::-1]


def match_window(windows: Any, name: str) -> Optional[dict[str, Any]]:
    wanted = str(name or "").strip().lower()
    if not wanted:
        return None
    rows = [w for w in windows or () if isinstance(w, Mapping)]
    if wanted.isdecimal():
        return next((dict(w) for w in rows if str(w.get("hwnd")) == wanted), None)
    if wanted != "pop-uphost":
        rows = [w for w in rows if str(w.get("title") or "").strip().lower() != "pop-uphost"]

    def stems(win: Mapping[str, Any]) -> set[str]:
        return {str(win.get(key) or "").lower().removesuffix(".exe") for key in ("process", "process_name")}

    checks = (
        lambda w: str(w.get("title") or "").strip().lower() == wanted,
        lambda w: wanted.removesuffix(".exe") in stems(w),
        lambda w: str(w.get("title") or "").strip().lower().endswith(f" - {wanted}"),
        lambda w: wanted in str(w.get("title") or "").lower() or any(wanted in s for s in stems(w)),
    )
    return next((dict(w) for check in checks for w in rows if check(w)), None)


def _not_supported(op: str) -> NotSupported:
    return NotSupported("RustControlDriver", op)


class RustControlDriver(ComputerDriver):
    """`ComputerDriver` backed by the `nikki-ctl.exe` Rust sidecar."""

    name = "rust"
    platform = "win32"

    def __init__(
        self,
        exe_path: Optional[Path | str] = None,
        *,
        client: Optional[RustControlClient] = None,
        default_timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        self._client = client or RustControlClient(exe_path, default_timeout_s=default_timeout_s)
        self._scene: Optional[tuple[int, int, str, float]] = None
        self._scene_nodes: Optional[tuple[int, int, str, float, int, list[dict[str, Any]]]] = None
        self._features: tuple[int, frozenset[str]] = (-1, frozenset())

    @property
    def client(self) -> RustControlClient:
        return self._client

    @property
    def available(self) -> bool:
        if sys.platform != "win32" and self._client.exe_path == default_sidecar_path():
            return False
        return self._client.exe_path.is_file()

    def ping(self, timeout_s: Optional[float] = None) -> dict[str, Any]:
        return self._client.call("ping", {}, timeout_s=timeout_s)

    def supports(self, feature: str) -> bool:
        client = self._client
        declared = getattr(client, "features", None)
        if isinstance(declared, (set, frozenset, tuple, list)):
            return feature in declared
        if not isinstance(client, RustControlClient):
            return False
        if not client.is_running or self._features[0] != client.restart_epoch:
            try:
                found = client.call("ping", {}).get("features")
            except AgentError:
                return False
            self._features = (client.restart_epoch, frozenset(str(f) for f in found or ()))
        return feature in self._features[1]

    def scene(self, hwnd: int = 0, *, max_nodes: int = DEFAULT_SCENE_NODES, settle_ms: int = 0) -> dict[str, Any]:
        self._scene_nodes = None
        return self._client.call(
            "scene", {"hwnd": int(hwnd), "max_nodes": int(max_nodes), "settle_ms": int(settle_ms)}, timeout_s=_LOOK_TIMEOUT_S,
        )

    def find_control(
        self, hwnd: int, text: str, *, role: Optional[str] = None, purpose: str = "", reveal: bool = True,
    ) -> dict[str, Any]:
        self._scene_nodes = None
        args = {"hwnd": int(hwnd), "text": text, "purpose": purpose, "reveal": bool(reveal)}
        return self._client.call("find_control", {**args, "role": role} if role else args, timeout_s=_LOOK_TIMEOUT_S)

    def act(self, target: Mapping[str, Any], verb: str, **options: Any) -> dict[str, Any]:
        args = {
            "hwnd": target.get("hwnd"), "pid": target.get("pid"), "element_id": str(target.get("element_id") or ""),
            "verb": verb, "expected_role": str(target.get("role") or ""), "expected_name": str(target.get("name") or ""),
            "expected_rect": list(target.get("rect") or ()),
        }
        given = {key: value for key, value in options.items() if value is not None}
        return self._client.call("act", {**args, **given}, timeout_s=_ACT_TIMEOUT_S)

    def _resolve_hwnd(self, window: str) -> int:
        raw = str(window or "").strip()
        if not raw:
            return 0
        if raw.isdigit():
            return int(raw)
        found = match_window(self.list_windows().get("windows"), raw)
        if found is not None:
            return int(found["hwnd"])
        raise AgentError("window_not_found", f"I couldn't find an open window for '{raw}'.")

    def observe(self, window: str = "", screenshot: bool = False) -> Observation:
        self._scene_nodes = None
        hwnd = self._resolve_hwnd(window)
        snap = self._client.call("observe", {"hwnd": hwnd, "max_nodes": 60})
        win = snap.get("window") or {}
        image_data = {}
        if screenshot:
            image_data = self._client.call("native_action", _validate_args("native_action", {
                "hwnd": win.get("hwnd"), "pid": win.get("pid"), "action": {"kind": "screenshot"},
            }))
        elements = tuple(snap.get("nodes") or ())
        summary = _format_snapshot_summary(snap)
        raw = {
            **snap,
            **image_data,
            "window_title": str(win.get("title") or window),
            "hwnd": win.get("hwnd"),
            "summary": summary,
            "elements": list(elements),
        }
        return Observation(
            window=str(win.get("title") or window),
            hwnd=win.get("hwnd"),
            summary=summary,
            elements=elements,
            screenshot_b64=str(image_data.get("screenshot_b64") or ""),
            taken_at=time.time(),
            raw=raw,
        )

    def list_windows(self, limit: int = 50) -> dict:
        res = self._client.call("list_windows", {"limit": int(limit)})
        windows = list(res.get("windows") or [])
        return {
            "windows": windows,
            "count": int(res.get("count", len(windows))),
            "summary": _format_window_summary(windows),
        }

    def query_controls(
        self,
        window: str = "",
        *,
        roles: Optional[list[str]] = None,
        name_hint: Optional[str] = None,
        limit: int = 30,
    ) -> dict[str, Any]:
        self._scene_nodes = None
        hwnd = self._resolve_hwnd(window)
        args: dict[str, Any] = {"hwnd": hwnd, "limit": int(limit)}
        if roles is not None:
            args["roles"] = list(roles)
        if name_hint is not None:
            args["name_hint"] = name_hint
        return self._client.call("query_controls", args)

    def query_focused(self) -> dict[str, Any]:
        return self._client.call("query_focused", {})

    def list_browser_tabs(self, window: str = "") -> dict[str, Any]:
        hwnd = self._resolve_hwnd(window)
        return self._client.call("list_browser_tabs", {"hwnd": hwnd})

    def activate_browser_tab(self, window: str, query: str) -> dict[str, Any]:
        validated = _validate_args("activate_browser_tab", {"hwnd": 0, "query": query})
        hwnd = self._resolve_hwnd(window)
        return self._client.call(
            "activate_browser_tab",
            {"hwnd": hwnd, "query": validated["query"]},
        )

    def verify_target(
        self,
        element_id: str,
        expected_role: str = "",
        expected_name: str = "",
        expected_rect: Optional[Any] = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {
            "element_id": element_id,
            "expected_role": expected_role,
            "expected_name": expected_name,
            "expected_rect": expected_rect,
        }
        return self._client.call("verify_target", args)

    def invoke_control(
        self,
        element_id: str,
        expected_role: str = "",
        expected_name: str = "",
        expected_rect: Optional[Any] = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {
            "element_id": element_id,
            "expected_role": expected_role,
            "expected_name": expected_name,
            "expected_rect": expected_rect,
        }
        return self._client.call("invoke_control", args)

    def toggle_control(
        self,
        element_id: str,
        expected_role: str = "",
        expected_name: str = "",
        expected_rect: Optional[Any] = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {
            "element_id": element_id,
            "expected_role": expected_role,
            "expected_name": expected_name,
            "expected_rect": expected_rect,
        }
        return self._client.call("toggle", args)

    def select_control(
        self,
        element_id: str,
        expected_role: str = "",
        expected_name: str = "",
        expected_rect: Optional[Any] = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {
            "element_id": element_id,
            "expected_role": expected_role,
            "expected_name": expected_name,
            "expected_rect": expected_rect,
        }
        return self._client.call("select", args)

    def expand_control(
        self,
        element_id: str,
        expand: bool = True,
        expected_role: str = "",
        expected_name: str = "",
        expected_rect: Optional[Any] = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {
            "element_id": element_id,
            "expand": expand,
            "expected_role": expected_role,
            "expected_name": expected_name,
            "expected_rect": expected_rect,
        }
        return self._client.call("expand", args)

    def focus_control(
        self,
        element_id: str,
        expected_role: str = "",
        expected_name: str = "",
        expected_rect: Optional[Any] = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {
            "element_id": element_id,
            "expected_role": expected_role,
            "expected_name": expected_name,
            "expected_rect": expected_rect,
        }
        return self._client.call("focus", args)

    def scroll_control(
        self,
        element_id: str,
        direction: str,
        expected_role: str = "",
        expected_name: str = "",
        expected_rect: Optional[Any] = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {
            "element_id": element_id,
            "direction": direction,
            "expected_role": expected_role,
            "expected_name": expected_name,
            "expected_rect": expected_rect,
        }
        return self._client.call("scroll", args)

    def _find_node_in_elements(self, control: str, elements: tuple[Any, ...]) -> dict[str, Any]:
        ctrl = str(control or "").strip()
        if not ctrl:
            raise AgentError("invalid_args", "Control identifier or name must not be empty.")
        for node in elements:
            if isinstance(node, dict) and str(node.get("id") or "").strip() == ctrl:
                return node
        needle = ctrl.lower()
        matches = [
            node
            for node in elements
            if isinstance(node, dict) and str(node.get("name") or "").strip().lower() == needle
        ]
        if not matches:
            raise AgentError("control_not_found", f"I couldn't find a control matching '{ctrl}'.")
        if len(matches) > 1:
            raise AgentError(
                "ambiguous_control",
                f"Multiple controls match '{ctrl}'; take a fresh snapshot and target an exact id.",
            )
        return matches[0]

    def type_into(self, window: str, control: str, text: str, replace: bool = False) -> dict:
        # Validate `text` before spawning/observing so invalid payloads fail closed.
        _validate_args("set_value", {"element_id": "e0", "value": text})
        ctrl = str(control or "").strip()
        if not ctrl:
            raise AgentError("invalid_args", "Control identifier or name must not be empty.")
        obs = self.observe(window)
        node = self._find_node_in_elements(ctrl, obs.elements)
        if node.get("is_protected"):
            raise AgentError("protected_field", "Protected credential field.")
        if not replace and node.get("has_value"):
            raise AgentError("value_exists", "Field already contains text; pass replace=True to overwrite.")
        eid = str(node.get("id") or "").strip()
        res = self._client.call(
            "set_value",
            {
                "element_id": eid,
                "value": text,
                "expected_role": str(node.get("role") or "").strip(),
                "expected_name": "" if node.get("is_protected") else str(node.get("name") or "").strip(),
                "expected_rect": node.get("rect"),
            },
        )
        return {
            "window": str(obs.window or window),
            "control": str(node.get("name") or eid),
            "element_id": eid,
            "used_pattern": bool(res.get("used_pattern")),
            "verified": bool(res.get("verified")),
            "message": str(res.get("message") or "Set value on element via UIA ValuePattern."),
            "center": res.get("center"),
        }

    def cv_wait_transition(
        self,
        timeout_ms: int = DEFAULT_CV_TIMEOUT_MS,
        settle_ms: int = DEFAULT_CV_SETTLE_MS,
    ) -> dict[str, Any]:
        return self._client.call(
            "cv_wait_transition",
            {"timeout_ms": timeout_ms, "settle_ms": settle_ms},
        )

    def stop_release_inputs(self, timeout_s: float = 1.0) -> dict[str, Any]:
        if not self._client.is_running:
            return {"stopped": True, "cancel_generation": 0, "released_keys": 0, "released_buttons": 0}
        try:
            return self._client.call("stop_release_inputs", {}, timeout_s=timeout_s, auto_start=False)
        except AgentError:
            self._client.terminate_force()
            raise

    def shutdown(self) -> None:
        self._client.close()

    def close(self) -> None:
        self._client.close()

    def _native(
        self,
        window: str,
        kind: str,
        *,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
        ipc_timeout_s: Optional[float] = None,
        **fields: Any,
    ) -> dict:
        action = {"kind": kind, **fields}
        activate = {"activate": True} if kind in _ACTIVATED_KINDS or fields.get("action") == "close" else {}
        watched = kind in _ACTIVATED_KINDS and _watching.get() and self.supports("evidence")
        if watched:
            activate["evidence"] = True
        if ipc_timeout_s is not None:
            call_options = {"timeout_s": float(ipc_timeout_s)}
        elif watched:
            call_options = {"timeout_s": _ACT_TIMEOUT_S}
        elif kind in _STAGED_KINDS:
            call_options = {"timeout_s": _STAGED_TIMEOUT_S}
        else:
            call_options = {}
        # Reject malformed input before observing or starting the sidecar.
        _validate_args("native_action", {"hwnd": 1, "pid": 1, "action": action})
        # P1.5: Skip redundant observe(max_nodes=1) when caller already supplied verified hwnd/pid
        if expected_hwnd is not None or expected_pid is not None:
            if (
                type(expected_hwnd) is not int
                or expected_hwnd <= 0
                or type(expected_pid) is not int
                or expected_pid <= 0
            ):
                raise AgentError("stale_target", "Approved target requires valid hwnd and pid.")
            args = _validate_args("native_action", {
                "hwnd": expected_hwnd, "pid": expected_pid, **activate, "action": action,
            })
            result = self._client.call("native_action", args, **call_options)
            label = str(window or expected_hwnd)
            public_fields = {key: value for key, value in fields.items() if key not in ("text", "keys", "steps")}
            return {**public_fields, **result, "app": fields.get("app", label), "window": label, "evidence": result.get("message", "Native action sent.")}
        if expected_hwnd is None and expected_pid is None and kind in _TARGET_OPTIONAL_NATIVE_KINDS:
            args = _validate_args("native_action", {
                "hwnd": 0, "pid": 0, "action": action,
            })
            result = self._client.call("native_action", args, **call_options)
            label = str(fields.get("app") or window or "")
            public_fields = {key: value for key, value in fields.items() if key not in ("text", "keys", "steps")}
            return {**public_fields, **result, "app": fields.get("app", label), "window": label, "evidence": result.get("message", "Native action sent.")}
        hwnd = self._resolve_hwnd(window)
        snap = self._client.call("observe", {"hwnd": hwnd, "max_nodes": 1})
        target = snap.get("window") or {}
        args = _validate_args("native_action", {
            "hwnd": target.get("hwnd"), "pid": target.get("pid"), **activate, "action": action,
        })
        result = self._client.call("native_action", args, **call_options)
        label = str(target.get("title") or window)
        public_fields = {key: value for key, value in fields.items() if key not in ("text", "keys", "steps")}
        return {**public_fields, **result, "app": fields.get("app", label), "window": label, "evidence": result.get("message", "Native action sent.")}

    def focus(
        self,
        app: str,
        *,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
    ) -> dict:
        return self._native(app, "focus", expected_hwnd=expected_hwnd, expected_pid=expected_pid)

    def browser_command(
        self,
        window: str,
        command: str,
        text: str = "",
        *,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
    ) -> dict:
        return self._native(window, "browser", command=command, text=text,
                            expected_hwnd=expected_hwnd, expected_pid=expected_pid)

    def find_browser(self, browser: str = "") -> dict:
        return dict(self._client.call("find_browser", {"browser": browser})["window"])

    def read_page(self, hwnd: int, max_nodes: int = 120) -> dict:
        return self._client.call("read_page", {"hwnd": hwnd, "max_nodes": max_nodes}, timeout_s=_PAGE_TIMEOUT_S)

    def page_input(self, node: Mapping[str, Any], event: str, text: str = "", *, submit: bool = False) -> dict:
        return self._client.call("page_input", {
            "element_id": str(node["id"]), "event": event, "text": text, "submit": submit,
            "expected_role": str(node["role"]), "expected_name": str(node.get("name") or ""),
            "expected_rect": list(node["rect"]),
        }, timeout_s=_PAGE_TIMEOUT_S)

    def find_text(self, window: str, text: str) -> dict:
        return self._native(window, "find", text=text)

    def system_key(self, key: str, presses: int = 1) -> dict:
        return self._native("", "system_key", key=key, presses=presses)

    def set_volume(self, percent: int) -> dict:
        return self._native("", "set_volume", percent=percent)

    def set_mute(self, muted: bool) -> dict:
        return self._native("", "set_mute", muted=muted)

    def audio_state(self) -> dict:
        return self._native("", "audio_state")

    def ocr_window(
        self,
        window: str = "",
        *,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
        region: Optional[tuple[int, int, int, int] | list[int]] = None,
        max_chars: Optional[int] = None,
    ) -> dict:
        fields: dict[str, Any] = {}
        if region is not None:
            fields["region"] = list(region)
        if max_chars is not None:
            fields["max_chars"] = max_chars
        return self._native(
            window,
            "ocr_window",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            **fields,
        )

    def find_text_on_window(
        self,
        window: str,
        query: str,
        *,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
        region: Optional[tuple[int, int, int, int] | list[int]] = None,
        max_matches: Optional[int] = None,
    ) -> dict:
        fields: dict[str, Any] = {"query": query}
        if region is not None:
            fields["region"] = list(region)
        if max_matches is not None:
            fields["max_matches"] = max_matches
        return self._native(
            window,
            "find_text_on_window",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            **fields,
        )

    def pointer(self, event: str, x: int = 0, y: int = 0) -> tuple[int, int]:
        at = self._client.call("pointer", {"event": event, "x": int(x), "y": int(y)})
        return int(at["x"]), int(at["y"])

    def control_state(
        self,
        window: str,
        control: str,
        desired_state: str,
        *,
        inspect_only: bool = False,
        expected_target: Optional[dict] = None,
    ) -> dict:
        """Inspect or idempotently set a control's UIA state (`on`/`off`/`selected`/`expanded`/`collapsed`)."""
        aliases = {
            "checked": "on", "on": "on", "true": "on", "enable": "on", "enabled": "on",
            "unchecked": "off", "off": "off", "false": "off", "disable": "off", "disabled": "off",
            "selected": "selected", "select": "selected",
            "expanded": "expanded", "expand": "expanded", "open": "expanded",
            "collapsed": "collapsed", "collapse": "collapsed", "close": "collapsed",
        }
        want = aliases.get(str(desired_state or "").strip().lower())
        if want is None:
            raise AgentError("invalid_args", f"Unsupported desired_state: {desired_state!r}.")

        def _locate() -> tuple[dict[str, Any], dict[str, Any]]:
            obs = self.observe(window)
            node = self._find_node_in_elements(control, obs.elements)
            win = obs.raw.get("window") or {}
            return win, node

        win, node = _locate()
        current = str(node.get("state") or "").strip().lower()
        target_info = {
            "hwnd": win.get("hwnd"),
            "pid": win.get("pid"),
            "title": str(win.get("title") or window),
            "process": str(win.get("process") or ""),
            "id": str(node.get("id") or ""),
            "role": str(node.get("role") or ""),
            "name": str(node.get("name") or ""),
            "rect": list(node.get("rect") or ()),
            "runtime_id": list(node.get("runtime_id") or ()),
            "state": current,
            "states": [current] if current else [],
            "desired_state": want,
        }
        if inspect_only:
            return target_info

        def check_identity(expected, actual_win, actual_node):
            for key in ("hwnd", "pid"):
                if expected.get(key) and actual_win.get(key) != expected[key]:
                    raise AgentError("stale_target", "Control window or process changed.")
            # Snapshot-local e1/e2 IDs can be reassigned on every observation.
            # Compare the UIA runtime identity and geometry instead.
            for key in ("name", "role", "rect", "runtime_id"):
                before, after = expected.get(key), actual_node.get(key)
                if key in ("rect", "runtime_id"):
                    before, after = list(before or ()), list(after or ())
                if before and before != after:
                    raise AgentError("stale_target", "The control changed during the action.")

        if expected_target is not None:
            check_identity(expected_target, win, node)
        if node.get("is_protected"):
            raise AgentError("protected_field", "Refused to access protected credential field.")
        if node.get("is_enabled") is False:
            raise AgentError("disabled_control", "The control is disabled.")
        if current == want:
            return {
                **target_info,
                "changed": False,
                "verified": True,
                "evidence": f"Control '{target_info['name']}' is already {want}.",
            }
        verify_kwargs = {
            "element_id": str(node["id"]),
            "expected_role": str(node.get("role") or "") or None,
            "expected_name": str(node.get("name") or "") or None,
            "expected_rect": node.get("rect"),
        }
        if want in ("on", "off"):
            if current not in ("on", "off"):
                raise AgentError("pattern_unavailable", "Control does not report a toggleable on/off state.")
            self.toggle_control(**verify_kwargs)
        elif want == "selected":
            self.select_control(**verify_kwargs)
        else:
            self.expand_control(**verify_kwargs, expand=(want == "expanded"))

        after_win, after_node = _locate()
        check_identity(target_info, after_win, after_node)
        after_state = str(after_node.get("state") or "").strip().lower()
        verified = after_state == want
        return {
            **target_info,
            "state": after_state,
            "states": [after_state] if after_state else [],
            "changed": after_state != current,
            "verified": verified,
            "evidence": (
                f"Control '{target_info['name']}' is now {after_state}."
                if verified
                else f"Control state change sent; observed '{after_state or 'unknown'}' instead of '{want}'."
            ),
        }

    def click_control(self, window: str, control: str) -> dict:
        obs = self.observe(window)
        node = self._find_node_in_elements(control, obs.elements)
        if node.get("is_protected"):
            raise AgentError("protected_field", "Protected control.")
        result = self.invoke_control(str(node["id"]), str(node.get("role") or ""), str(node.get("name") or ""), node.get("rect"))
        return {**result, "window": obs.window, "control": str(node.get("name") or control)}

    def click_point(
        self,
        x: Any,
        y: Any,
        *,
        button: str = "left",
        clicks: int = 1,
        window: str = "",
        modifiers: Optional[list[str]] = None,
        restore_cursor: Optional[bool] = None,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
    ) -> dict:
        extra: dict[str, Any] = {}
        if modifiers is not None:
            extra["modifiers"] = list(modifiers)
        if restore_cursor is not None:
            extra["restore_cursor"] = bool(restore_cursor)
        return self._native(
            window,
            "click",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            x=x,
            y=y,
            button=button,
            clicks=clicks,
            **extra,
        )

    def send_keys(
        self,
        window: str,
        text: str,
        press_enter: bool = False,
        *,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
        delay_ms: Optional[int] = None,
    ) -> dict:
        extra: dict[str, Any] = {}
        if delay_ms is not None:
            extra["delay_ms"] = delay_ms
        return self._native(
            window,
            "type",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            text=text,
            press_enter=press_enter,
            **extra,
        )

    def paste_text(
        self,
        window: str,
        text: str,
        *,
        restore_clipboard: bool = True,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
    ) -> dict:
        return self._native(
            window,
            "paste_text",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            text=text,
            restore_clipboard=bool(restore_clipboard),
        )

    def run_steps(
        self,
        window: str,
        steps: list[dict[str, Any]],
        *,
        stop_on_error: bool = True,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
    ) -> dict:
        return self._native(
            window,
            "run_steps",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            steps=list(steps),
            stop_on_error=bool(stop_on_error),
        )

    def hotkey(
        self,
        window: str,
        keys: Any,
        *,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
    ) -> dict:
        if isinstance(keys, (list, tuple)) and all(isinstance(k, str) for k in keys):
            keys = "+".join(keys)
        return self._native(
            window,
            "hotkey",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            keys=keys,
        )

    def scroll(
        self,
        x: Any,
        y: Any,
        delta: Any,
        window: str = "",
        *,
        modifiers: Optional[list[str]] = None,
        horizontal: Optional[bool] = None,
        restore_cursor: Optional[bool] = None,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
    ) -> dict:
        extra: dict[str, Any] = {}
        if modifiers is not None:
            extra["modifiers"] = list(modifiers)
        if horizontal is not None:
            extra["horizontal"] = bool(horizontal)
        if restore_cursor is not None:
            extra["restore_cursor"] = bool(restore_cursor)
        return self._native(
            window,
            "scroll",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            x=x,
            y=y,
            delta=delta,
            **extra,
        )

    def draw_strokes(
        self,
        strokes: list[dict[str, Any]],
        window: str = "",
        *,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
        restore_cursor: bool = False,
    ) -> dict:
        return self._native(
            window,
            "draw_strokes",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            strokes=strokes,
            restore_cursor=bool(restore_cursor),
        )

    def drag(
        self,
        x1: Any,
        y1: Any,
        x2: Any,
        y2: Any,
        window: str = "",
        *,
        button: Optional[str] = None,
        modifiers: Optional[list[str]] = None,
        restore_cursor: Optional[bool] = None,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
    ) -> dict:
        extra: dict[str, Any] = {}
        if button is not None:
            extra["button"] = str(button).strip().lower()
        if modifiers is not None:
            extra["modifiers"] = list(modifiers)
        if restore_cursor is not None:
            extra["restore_cursor"] = bool(restore_cursor)
        return self._native(
            window,
            "drag",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            x1=x1,
            y1=y1,
            x2=x2,
            y2=y2,
            **extra,
        )

    def move(
        self,
        x: Any,
        y: Any,
        window: str = "",
        *,
        modifiers: Optional[list[str]] = None,
        relative: Optional[bool] = None,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
    ) -> dict:
        extra: dict[str, Any] = {}
        if modifiers is not None:
            extra["modifiers"] = list(modifiers)
        if relative is not None:
            extra["relative"] = bool(relative)
        return self._native(
            window,
            "move",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            x=x,
            y=y,
            **extra,
        )

    def wait(self, window: str, timeout_s: float = 10.0) -> dict:
        if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)) or not 0 < timeout_s <= 10:
            raise AgentError("invalid_args", "Wait timeout must be in (0, 10] seconds.")
        deadline = time.monotonic() + timeout_s
        epoch = self._client.restart_epoch
        while True:
            try:
                hwnd = self._resolve_hwnd(window)
                snap = self._client.call("observe", {"hwnd": hwnd, "max_nodes": 1}, timeout_s=max(0.1, deadline - time.monotonic()))
                return {"ready": True, "window": snap.get("window", {}), "verified": True}
            except AgentError as exc:
                if exc.code not in ("window_not_found", "target_not_found", "no_foreground_window"):
                    raise
            if time.monotonic() >= deadline:
                return {"ready": False, "window": window, "verified": False}
            if self._client.restart_epoch != epoch:
                raise AgentError("sidecar_stopped", "Sidecar changed while waiting; observe again.")
            time.sleep(min(0.1, max(0, deadline - time.monotonic())))

    def open_app(self, app: str, *, approved_dev_admin: bool = False) -> dict:
        if approved_dev_admin:
            return self._native("", "launch", app=app, approved_dev_admin=True)
        names = app_names(app) or (app,)
        for name in names[:-1]:
            try:
                return self._native("", "launch", app=name)
            except AgentError as exc:
                if exc.code != "target_not_found":
                    raise
        return self._native("", "launch", app=names[-1])

    def close_app(
        self,
        app: str,
        *,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
    ) -> dict:
        return self._native(
            app,
            "manage",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            action="close",
        )

    def manage_window(
        self,
        app: str,
        action: str,
        side: str = "",
        *,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
    ) -> dict:
        act = str(action or "").strip().lower()
        sd = str(side or "").strip().lower()
        if sd:
            if act == "snap" and sd in ("left", "right", "top_left", "top_right", "bottom_left", "bottom_right"):
                act = f"snap_{sd}"
            else:
                raise _not_supported(f"manage_window({act}, {sd})")
        return self._native(
            app,
            "manage",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            action=act,
        )

    def screen_info(self) -> dict:
        return self._native("", "screen_info")

    def wait_for_control(
        self,
        window: str,
        control: str,
        *,
        timeout_s: float = 10.0,
        roles: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """Poll `query_controls` until a matching control appears or timeout expires."""
        if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)) or not 0 < timeout_s <= 10:
            raise AgentError("invalid_args", "Wait timeout must be in (0, 10] seconds.")
        needle = str(control or "").strip().lower()
        if not needle:
            raise AgentError("invalid_args", "Control name must not be empty.")
        deadline = time.monotonic() + timeout_s
        epoch = self._client.restart_epoch
        while True:
            try:
                res = self.query_controls(window, roles=roles, name_hint=control[:MAX_NAME_HINT_LEN])
                for item in res.get("controls") or res.get("elements") or ():
                    name = str(item.get("name") or "").lower()
                    eid = str(item.get("id") or "").lower()
                    if needle in name or needle == eid:
                        return {"ready": True, "control": item, "verified": True}
            except AgentError as exc:
                if exc.code not in ("window_not_found", "target_not_found", "no_foreground_window"):
                    raise
            if time.monotonic() >= deadline:
                return {"ready": False, "window": window, "control": control, "verified": False}
            if self._client.restart_epoch != epoch:
                raise AgentError("sidecar_stopped", "Sidecar changed while waiting; observe again.")
            time.sleep(min(0.1, max(0, deadline - time.monotonic())))

    @staticmethod
    def diff_observations(before: Observation, after: Observation) -> dict[str, Any]:
        """Compare two observations to detect real UI changes after an action."""
        before_sig = {
            (str(e.get("id") or ""), str(e.get("role") or ""), str(e.get("name") or ""), tuple(e.get("rect") or ()))
            for e in (before.elements or ())
        }
        after_sig = {
            (str(e.get("id") or ""), str(e.get("role") or ""), str(e.get("name") or ""), tuple(e.get("rect") or ()))
            for e in (after.elements or ())
        }
        window_changed = (before.hwnd != after.hwnd) or (before.window != after.window)
        added = len(after_sig - before_sig)
        removed = len(before_sig - after_sig)
        return {
            "changed": bool(window_changed or added or removed),
            "window_changed": window_changed,
            "elements_added": added,
            "elements_removed": removed,
        }

    def clipboard_read(self) -> dict:
        return self._native("", "clipboard_read")

    def clipboard_write(self, text: str) -> dict:
        return self._native("", "clipboard_write", text=text)

    def clipboard_meta(self) -> dict:
        return self._native("", "clipboard_meta")

    def _require_feature(self, feature: str) -> None:
        if not self.supports(feature):
            raise AgentError(
                "not_supported",
                f"Sidecar does not advertise '{feature}'. Rebuild/sync nikki-ctl.exe to enable it.",
            )

    def clipboard_format_summary(self) -> dict:
        self._require_feature("clipboard_formats")
        return self._client.call("clipboard_formats", {})

    def clipboard_read_files(self, *, max_files: int = MAX_CLIPBOARD_FILES) -> dict:
        self._require_feature("clipboard_formats")
        return self._client.call("clipboard_read_files", {"max_files": int(max_files)})

    def clipboard_write_files(self, paths: list[str] | tuple[str, ...]) -> dict:
        self._require_feature("clipboard_formats")
        return self._client.call("clipboard_write_files", {"paths": [str(p) for p in paths]})

    def grid_info(self, element_id: str) -> dict:
        self._require_feature("grid_table")
        return self._client.call("grid_info", {"element_id": str(element_id)})

    def grid_cell(self, element_id: str, row: int, column: int) -> dict:
        self._require_feature("grid_table")
        return self._client.call(
            "grid_cell",
            {"element_id": str(element_id), "row": int(row), "column": int(column)},
        )

    def window_pattern_state(self, element_id: str) -> dict:
        self._require_feature("window_pattern")
        return self._client.call("window_pattern_state", {"element_id": str(element_id)})

    def window_pattern_action(
        self,
        element_id: str,
        action: str,
        *,
        x: Optional[int] = None,
        y: Optional[int] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
    ) -> dict:
        self._require_feature("window_pattern")
        payload: dict[str, Any] = {"element_id": str(element_id), "action": str(action)}
        if x is not None:
            payload["x"] = int(x)
        if y is not None:
            payload["y"] = int(y)
        if width is not None:
            payload["width"] = int(width)
        if height is not None:
            payload["height"] = int(height)
        return self._client.call("window_pattern_action", payload)

    def read_text_selection(
        self,
        element_id: str,
        *,
        max_chars: int = MAX_RICH_TEXT_CHARS,
    ) -> dict:
        self._require_feature("text_selection")
        return self._client.call(
            "read_text_selection",
            {"element_id": str(element_id), "max_chars": int(max_chars)},
        )

    def move_to_monitor(
        self,
        window: str,
        monitor: int,
        *,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
    ) -> dict:
        return self._native(
            window,
            "move_to_monitor",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            monitor=monitor,
        )

    def wait_window_event(
        self,
        window: str = "",
        *,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
        timeout_ms: Optional[int] = None,
        poll_ms: Optional[int] = None,
    ) -> dict:
        fields: dict[str, Any] = {}
        ipc_timeout_s: Optional[float] = None
        if timeout_ms is not None:
            fields["timeout_ms"] = timeout_ms
            ipc_timeout_s = max(DEFAULT_TIMEOUT_S, min(MAX_TIMEOUT_S, (int(timeout_ms) / 1000.0) + 1.0))
        if poll_ms is not None:
            fields["poll_ms"] = poll_ms
        return self._native(
            window,
            "wait_window_event",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            ipc_timeout_s=ipc_timeout_s,
            **fields,
        )

    def screenshot(
        self,
        window: str = "",
        *,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
        mode: Optional[str] = None,
        out_dir: Optional[str] = None,
        max_edge: Optional[int] = None,
        quality: Optional[int] = None,
        region: Optional[tuple[int, int, int, int] | list[int]] = None,
    ) -> dict:
        fields: dict[str, Any] = {}
        if mode is not None:
            fields["mode"] = mode
        if out_dir is not None:
            fields["out_dir"] = out_dir
        if max_edge is not None:
            fields["max_edge"] = max_edge
        if quality is not None:
            fields["quality"] = quality
        if region is not None:
            fields["region"] = list(region)
        return self._native(
            window,
            "screenshot",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            **fields,
        )

    def adaptive_scene(self, process: str) -> dict:
        """Observe the active application for adaptive skills (e.g. Paint).

        Uses `nikki-ctl` for window enumeration, live UIA checks, `monitors`
        DPI specs, and high-res `auto_file` screenshot capture (with `dhash`,
        `unchanged`, and `dirty_regions` metadata), falling back to
        `apps.app_snapshot()` only for fields `nikki-ctl` did not provide.
        """
        from nikki.agent import apps, window_guard
        from nikki.agent.nuace import Blocked, Pending
        from nikki.automation import ui_automation

        if not process:
            return {**self.list_windows(), "captured_at": time.time()}
        foreground = window_guard.foreground_window()
        if not foreground or foreground.process.lower() != process:
            raise Pending("The requested application is not in front.", reason="not_foreground")
        if window_guard.classify_window(foreground, block_private=True).blocked:
            raise Blocked("A protected window is in front.")
        # P0.1: Prefer Rust-only observation + file-mode screenshot (zero Python ImageGrab / UIA duplicate walk).
        # Fall back to Python `apps.app_snapshot()` only if Rust observe or screenshot did not succeed.
        t_obs0 = time.perf_counter()
        rust_snap: dict[str, Any] = {}
        rust_shot: dict[str, Any] = {}
        rust_monitors: list[dict[str, Any]] = []
        shot_path = ""
        shot_dir = default_shot_dir()
        combined_ok = False
        try:
            combined = self._client.call(
                "observe_and_capture",
                {
                    "hwnd": int(foreground.hwnd),
                    "max_nodes": MAX_NODES_CAP,
                    "mode": "auto_file",
                    "out_dir": str(shot_dir),
                    "max_edge": 1280,
                },
                timeout_s=_LOOK_TIMEOUT_S,
            )
            if isinstance(combined, Mapping) and isinstance(combined.get("screenshot"), Mapping):
                rust_snap = dict(combined)
                rust_shot = dict(combined["screenshot"])
                rust_monitors = _monitors_for_adaptive(combined.get("monitors"))
                shot_path = str(rust_shot.get("path") or "")
                t_uia_ms = (time.perf_counter() - t_obs0) * 1000.0
                t_cap_ms = float(rust_shot.get("capture_ms") or 0.0)
                combined_ok = True
        except AgentError:
            combined_ok = False
        if not combined_ok:
            try:
                rust_snap = self._client.call("observe", {"hwnd": int(foreground.hwnd), "max_nodes": MAX_NODES_CAP})
            except AgentError:
                rust_snap = self._client.call("observe", {"hwnd": int(foreground.hwnd), "max_nodes": 1})
            rust_win = rust_snap.get("window") or {}
            if rust_win.get("hwnd") and int(rust_win["hwnd"]) != int(foreground.hwnd):
                raise Pending("Focus changed during native observation.")

            t_uia_ms = (time.perf_counter() - t_obs0) * 1000.0
            try:
                si = self.screen_info()
                rust_monitors = _monitors_for_adaptive(si.get("monitors"))
            except AgentError:
                pass
            t_cap0 = time.perf_counter()
            try:
                rust_shot = self.screenshot(
                    str(foreground.title),
                    expected_hwnd=int(foreground.hwnd),
                    expected_pid=int(foreground.pid),
                    mode="auto_file",
                    out_dir=str(shot_dir),
                    max_edge=1280,
                )
                shot_path = str(rust_shot.get("path") or "")
            except AgentError:
                rust_shot = {}
            t_cap_ms = (time.perf_counter() - t_cap0) * 1000.0
        rust_win = rust_snap.get("window") or {}
        if rust_win.get("hwnd") and int(rust_win["hwnd"]) != int(foreground.hwnd):
            _cleanup_shot_file(shot_path)
            raise Pending("Focus changed during native observation.")

        def _rust_elements_to_adaptive(nodes: Any) -> list[dict[str, Any]]:
            role_map = {
                "btn": "Button", "edit": "Edit", "combo": "ComboBox", "link": "Hyperlink",
                "chk": "CheckBox", "rad": "RadioButton", "tab": "TabItem", "menu": "MenuItem",
                "item": "ListItem", "doc": "Document", "text": "Text", "group": "Group",
                "slider": "Slider",
            }
            out: list[dict[str, Any]] = []
            for n in nodes or ():
                if not isinstance(n, Mapping):
                    continue
                if n.get("is_protected"):
                    continue
                rect_raw = n.get("rect")
                if isinstance(rect_raw, Mapping):
                    rect_val = [rect_raw.get("left", 0), rect_raw.get("top", 0), rect_raw.get("right", 0), rect_raw.get("bottom", 0)]
                elif isinstance(rect_raw, (list, tuple)) and len(rect_raw) == 4:
                    rect_val = list(rect_raw)
                else:
                    rect_val = None
                st = n.get("state")
                # Native UIA toggle states use on/off; adaptive skills share
                # the checked/unchecked vocabulary of the Python driver.
                states = ({"on": "checked", "off": "unchecked"}.get(str(st), str(st)),) if st else ()
                raw_role = str(n.get("role") or "")
                out.append({
                    "id": str(n.get("id") or ""),
                    "name": str(n.get("name") or ""),
                    "control_type": role_map.get(raw_role, raw_role.title() or "Control"),
                    "automation_id": str(n.get("automation_id") or ""),
                    "rect": rect_val,
                    "enabled": bool(n.get("is_enabled", True)),
                    "states": states,
                })
            return out

        def _norm_rect(raw: Any) -> Optional[list[int]]:
            if isinstance(raw, Mapping):
                return [int(raw.get("left", 0)), int(raw.get("top", 0)), int(raw.get("right", 0)), int(raw.get("bottom", 0))]
            if isinstance(raw, (list, tuple)) and len(raw) == 4:
                return [int(raw[0]), int(raw[1]), int(raw[2]), int(raw[3])]
            return None

        rust_nodes = rust_snap.get("nodes") or ()
        win_rect = _norm_rect(rust_win.get("rect"))
        can_use_rust_only = bool(
            shot_path
            and Path(shot_path).is_file()
            and rust_win
            and win_rect
            and rust_monitors
            and foreground.class_name != "#32770"
        )

        if can_use_rust_only:
            # Verify foreground didn't drift before trusting the capture.
            after_fg = window_guard.foreground_window()
            if not after_fg or after_fg.hwnd != foreground.hwnd or after_fg.pid != foreground.pid:
                _cleanup_shot_file(shot_path)
                raise Pending("Focus changed during capture.")
            elements = _rust_elements_to_adaptive(rust_nodes)
            shot_w = int(rust_shot.get("width") or 0)
            shot_h = int(rust_shot.get("height") or 0)
            data: dict[str, Any] = {
                "captured_at": time.time(),
                "active_window": {
                    "hwnd": int(rust_win.get("hwnd") or foreground.hwnd),
                    "pid": int(rust_win.get("pid") or foreground.pid),
                    "title": str(rust_win.get("title") or foreground.title),
                    "process": str(rust_win.get("process") or rust_win.get("process_name") or foreground.process),
                    "rect": win_rect,
                },
                "elements": elements,
                "monitors": rust_monitors,
                "screenshot_path": shot_path,
                "screenshot_size": (shot_w, shot_h),
                "screenshot_encoding": rust_shot.get("encoding", ""),
                "dhash": rust_shot.get("dhash", ""),
                "unchanged": bool(rust_shot.get("unchanged", False)),
                "dirty_tiles": int(rust_shot.get("dirty_tiles", 0)),
                "dirty_regions": list(rust_shot.get("dirty_regions") or ()),
                "guard_mode": rust_shot.get("guard_mode", ""),
                "capture_ms": rust_shot.get("capture_ms", round(t_cap_ms, 2)),
                "encode_ms": rust_shot.get("encode_ms", 0),
                "uia_ms": round(t_uia_ms, 2),
                "ocr_boxes": (),
                "detections": (),
                "uia": True,
                "rust_verified": True,
                "rust_only_scene": True,
            }
            now_ts = time.monotonic()
            epoch = int(getattr(self._client, "restart_epoch", -1))
            self._scene = (int(foreground.hwnd), int(foreground.pid), str(foreground.title), now_ts)
            self._scene_nodes = (
                int(foreground.hwnd),
                int(foreground.pid),
                str(foreground.title),
                now_ts,
                epoch,
                [dict(n) for n in rust_nodes if isinstance(n, Mapping)],
            )
            if step_log_enabled():
                step_log(
                    f"rust_ctl.adaptive_scene: mode={'observe_and_capture' if combined_ok else 'observe_fallback'} "
                    f"hwnd={foreground.hwnd} pid={foreground.pid} title={foreground.title!r} "
                    f"nodes={len(elements)} shot={bool(shot_path)} uia_ms={round(t_uia_ms, 1)} cap_ms={round(t_cap_ms, 1)} "
                    f"cached_ids={len(self._scene_nodes[5])}"
                )
            return data

        data = apps.app_snapshot("")
        win = data.get("active_window") or {}
        if win.get("hwnd") != foreground.hwnd or win.get("pid") != foreground.pid:
            _cleanup_shot_file(shot_path)
            raise Pending("Focus changed during capture.")

        if rust_monitors:
            data["monitors"] = rust_monitors
        if shot_path and Path(shot_path).is_file():
            try:
                raw_bytes = Path(shot_path).read_bytes()
                data["screenshot_b64"] = base64.b64encode(raw_bytes).decode("ascii")
                data["screenshot_size"] = (int(rust_shot.get("width") or 0), int(rust_shot.get("height") or 0))
                data["screenshot_encoding"] = rust_shot.get("encoding", "")
                data["dhash"] = rust_shot.get("dhash", "")
                data["unchanged"] = bool(rust_shot.get("unchanged", False))
                data["dirty_tiles"] = int(rust_shot.get("dirty_tiles", 0))
                data["dirty_regions"] = list(rust_shot.get("dirty_regions") or ())
                data["guard_mode"] = rust_shot.get("guard_mode", "")
                data["capture_ms"] = rust_shot.get("capture_ms", round(t_cap_ms, 2))
                data["encode_ms"] = rust_shot.get("encode_ms", 0)
            except OSError:
                pass
            finally:
                _cleanup_shot_file(shot_path)

        data["uia_ms"] = round(t_uia_ms, 2)
        data["uia"] = ui_automation.available()
        data["rust_verified"] = True
        self._scene = (int(foreground.hwnd), int(foreground.pid), str(foreground.title), time.monotonic())
        self._scene_nodes = None
        if step_log_enabled():
            step_log(
                f"rust_ctl.adaptive_scene: mode=python_fallback hwnd={foreground.hwnd} "
                f"pid={foreground.pid} title={foreground.title!r} elements={len(data.get('elements') or ())} "
                f"uia_ms={round(t_uia_ms, 1)}"
            )
        if foreground.class_name == "#32770" and foreground.title == "Save As":
            result = ui_automation.read_control(foreground, "File name:")
            if result.ok and not result.data.get("truncated"):
                data["filename"] = result.data.get("value")
        return data

    def scene_control(self, window: str, control: str) -> Optional[dict[str, Any]]:
        """The one usable control with this exact name in the window an adaptive skill just observed."""
        from nikki.agent import window_guard

        scene, wanted = self._scene, str(control or "").strip()
        if scene is None or not wanted or str(window or "").strip() != scene[2]:
            if step_log_enabled():
                step_log(
                    f"rust_ctl.scene_control: miss_window window={window!r} wanted={wanted!r} "
                    f"scene_title={scene[2] if scene else None!r}"
                )
            return None
        age = time.monotonic() - scene[3]
        if age > _SCENE_FRESH_S:
            if step_log_enabled():
                step_log(
                    f"rust_ctl.scene_control: stale_scene wanted={wanted!r} age_s={age:.2f}"
                )
            return None
        front = window_guard.foreground_window()
        if not front or (int(front.hwnd), int(front.pid)) != scene[:2]:
            if step_log_enabled():
                step_log(
                    f"rust_ctl.scene_control: foreground_changed wanted={wanted!r} "
                    f"expected={scene[:2]} actual={(front.hwnd, front.pid) if front else None}"
                )
            return None

        def _pick(raw_nodes: Any, source: str) -> Optional[dict[str, Any]]:
            usable = [
                node for node in raw_nodes or ()
                if isinstance(node, Mapping)
                and node.get("name") == wanted
                and node.get("is_enabled")
                and not node.get("is_protected")
                and node.get("id")
            ]
            direct = [node for node in usable if node.get("role") != "item"]
            matches = direct or usable
            if len(matches) == 1:
                chosen = dict(matches[0])
                if step_log_enabled():
                    step_log(
                        f"rust_ctl.scene_control: hit source={source} wanted={wanted!r} "
                        f"id={chosen.get('id')} role={chosen.get('role')} state={chosen.get('state')} rect={chosen.get('rect')}"
                    )
                return chosen
            if step_log_enabled():
                exact_all = [
                    (n.get("id"), n.get("role"), n.get("is_enabled"), n.get("state"), n.get("rect"))
                    for n in raw_nodes or ()
                    if isinstance(n, Mapping) and not n.get("is_protected") and n.get("name") == wanted
                ]
                step_log(
                    f"rust_ctl.scene_control: miss source={source} wanted={wanted!r} "
                    f"matches={len(matches)} exact_all={exact_all[:6]}"
                )
            return None

        # Prefer the exact snapshot nodes already fetched by adaptive_scene() so we do
        # not wipe Rust's element cache or pay for a second UIA tree walk.
        cached = self._scene_nodes
        epoch = int(getattr(self._client, "restart_epoch", -1))
        if (
            cached is not None
            and cached[:3] == scene[:3]
            and cached[4] == epoch
            and (time.monotonic() - cached[3]) <= _SCENE_FRESH_S
        ):
            return _pick(cached[5], "scene_cache")

        found = self._client.call("query_controls", {"hwnd": scene[0], "limit": 100, "name_hint": wanted})
        return _pick(found.get("controls") or found.get("elements") or (), "query_controls")

    def rebind_scene_control(self, target: Mapping[str, Any]) -> Optional[str]:
        """Return the fresh element_id from the latest adaptive_scene() snapshot matching target strictly."""
        cached = self._scene_nodes
        if cached is None:
            return None
        hwnd, pid, _title, ts, epoch, nodes = cached
        if epoch != int(getattr(self._client, "restart_epoch", -1)):
            return None
        if (time.monotonic() - ts) > _SCENE_FRESH_S:
            return None
        try:
            t_hwnd = int(target.get("hwnd") or 0)
            t_pid = int(target.get("pid") or 0)
        except (TypeError, ValueError):
            return None
        if t_hwnd != hwnd or t_pid != pid:
            return None
        t_role = str(target.get("role") or "").strip()
        t_name = str(target.get("name") or "")
        raw_rect = target.get("rect")
        if not isinstance(raw_rect, (list, tuple)) or len(raw_rect) != 4:
            return None
        t_rect = [int(v) for v in raw_rect]
        t_rid = list(target.get("runtime_id") or ())

        def _rect_of(raw: Any) -> Optional[list[int]]:
            if isinstance(raw, Mapping):
                return [int(raw.get("left", 0)), int(raw.get("top", 0)), int(raw.get("right", 0)), int(raw.get("bottom", 0))]
            if isinstance(raw, (list, tuple)) and len(raw) == 4:
                return [int(v) for v in raw]
            return None

        matches: list[str] = []
        for node in nodes:
            if not isinstance(node, Mapping) or node.get("is_protected") or not node.get("is_enabled", True):
                continue
            nid = str(node.get("id") or "").strip()
            if not nid or str(node.get("role") or "").strip() != t_role or str(node.get("name") or "") != t_name:
                continue
            if _rect_of(node.get("rect")) != t_rect:
                continue
            n_rid = list(node.get("runtime_id") or ())
            if t_rid and n_rid and n_rid != t_rid:
                continue
            matches.append(nid)
        return matches[0] if len(matches) == 1 else None

    def element_from_point(
        self,
        x: int,
        y: int,
        *,
        expected_hwnd: Optional[int] = None,
    ) -> dict:
        args: dict[str, Any] = {"x": int(x), "y": int(y)}
        if expected_hwnd is not None and int(expected_hwnd) > 0:
            args["expected_hwnd"] = int(expected_hwnd)
        return self._client.call("element_from_point", args)

    def check_target(self, window: str, hwnd: int, points: tuple) -> None:
        """Re-verify the target window via `nikki-ctl` and hit-test drawing points.

        Uses Rust `element_from_point` directly when the sidecar client is
        present, falling back to Python `apps.click_target()` only for test
        stubs without `_client` or older sidecar builds lacking the op.
        """
        from nikki.agent import apps, window_guard
        from nikki.agent.nuace import Pending
        from nikki.perception import dpi

        front = window_guard.foreground_window()
        resolved = self._resolve_hwnd(window)
        if not front or int(front.hwnd) != int(hwnd) or int(resolved) != int(hwnd):
            raise Pending("The approved window changed.")
        client = getattr(self, "_client", None)
        use_rust = client is not None
        identity = None
        for x, y in dict.fromkeys(points):
            point: Optional[dict[str, Any]] = None
            if use_rust:
                try:
                    hit = self.element_from_point(int(x), int(y), expected_hwnd=int(hwnd))
                    if not hit.get("found"):
                        raise Pending("The drawing area is obstructed or changed.")
                    point = {
                        "hwnd": int(hit.get("hwnd") or 0),
                        "runtime_id": tuple(hit.get("runtime_id") or ()),
                        "rect": tuple(hit.get("rect") or ()),
                        "control_type": str(hit.get("control_type") or ""),
                        "is_protected": bool(hit.get("is_protected", False)),
                    }
                except AgentError as exc:
                    if exc.code in {"invalid_request", "not_supported", "unknown_op"}:
                        use_rust = False
                    else:
                        raise Pending("The drawing area is obstructed or changed.") from exc
            if point is None:
                lx, ly = dpi.native_to_logical(x, y)
                point = apps.click_target(window, lx, ly)
            if point.get("is_protected"):
                raise Pending("The drawing area contains a protected control.")
            current = (point["hwnd"], point["runtime_id"], point["rect"])
            if (
                point["hwnd"] != hwnd
                or point["control_type"] not in {"Pane", "Document", "Custom", "Image", "Canvas", "Group"}
                or (identity is not None and identity != current)
            ):
                raise Pending("The drawing area is obstructed or changed.")
            identity = current


# Ensure the class implements all ComputerDriver operations explicitly.
assert not set(DRIVER_OPERATIONS) - set(dir(RustControlDriver))
