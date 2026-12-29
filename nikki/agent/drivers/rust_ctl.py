"""Supervised Python client for the `nikki-ctl.exe` Rust UIA sidecar.

Selection is explicit via `NIKKI_COMPUTER_BACKEND`:
  - `python` (default): existing `WindowsDriver`
  - `native`: `RustControlDriver` (fails loudly if the binary is absent, crashes,
    times out, or returns malformed data — never silently falls back to Python).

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
import collections
import ctypes
import json
import logging
import os
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional

from nikki.agent.browser_session import AgentError
from nikki.agent.drivers.base import DRIVER_OPERATIONS, ComputerDriver, NotSupported, Observation
from nikki.core.child_env import child_env
from nikki.core.redact import redact_text

log = logging.getLogger(__name__)

PROTOCOL_VERSION = "1"
BACKEND_ENV = "NIKKI_COMPUTER_BACKEND"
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
    "ping",
    "observe",
    "list_windows",
    "query_controls",
    "query_focused",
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
    "cv_wait_transition",
    "stop_release_inputs",
    "shutdown",
})
_ALLOWED_SCROLL_DIRECTIONS = frozenset({"up", "down", "left", "right"})
_ALLOWED_ROLES = frozenset({
    "btn", "button", "edit", "input", "composer", "combo", "combobox",
    "link", "hyperlink", "chk", "checkbox", "rad", "radio", "tab", "tabitem",
    "menu", "menuitem", "item", "listitem", "doc", "document", "text", "group", "slider",
})
_CREATE_NO_WINDOW = 0x0800_0000
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x0000_2000


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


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
            except Exception:
                pass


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
    "launch", "screen_info", "clipboard_read", "clipboard_write",
})


def _validate_args(op: str, args: Mapping[str, Any]) -> dict[str, Any]:
    if op not in _ALLOWED_OPS:
        raise AgentError("invalid_request", f"Unsupported sidecar operation: {op!r}.")
    if not isinstance(args, Mapping):
        raise AgentError("invalid_args", "Sidecar arguments must be a mapping.")
    clean = dict(args)

    if op == "native_action":
        if set(clean) != {"hwnd", "pid", "action"}:
            raise AgentError("invalid_args", "Native actions require hwnd, pid and action.")
        action = clean["action"]
        if not isinstance(action, dict):
            raise AgentError("invalid_args", "Native action must be an object.")
        schemas = {
            "focus": set(), "click": {"x", "y", "button", "clicks"},
            "move": {"x", "y"}, "scroll": {"x", "y", "delta"},
            "drag": {"x1", "y1", "x2", "y2"}, "type": {"text", "press_enter"},
            "hotkey": {"keys"}, "manage": {"action"},
            "clipboard_read": set(), "clipboard_write": {"text"},
            "screenshot": set(), "screen_info": set(), "launch": {"app"},
        }
        kind = action.get("kind")
        if not isinstance(kind, str) or kind not in schemas:
            raise AgentError("invalid_args", "Invalid native action fields.")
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
        extra_keys = set(action) - (schemas[kind] | {"kind"})
        if kind == "launch" and extra_keys == {"approved_dev_admin"}:
            if type(action.get("approved_dev_admin")) is not bool:
                raise AgentError("invalid_args", "approved_dev_admin must be a boolean.")
        elif set(action) != schemas[kind] | {"kind"}:
            raise AgentError("invalid_args", "Invalid native action fields.")
        for name in ("x", "y", "x1", "y1", "x2", "y2"):
            if name in action and (type(action[name]) is not int or not _I32_MIN <= action[name] <= _I32_MAX):
                raise AgentError("invalid_args", "Coordinates must be signed 32-bit integers.")
        if kind == "click" and (action["button"] not in ("left", "right") or type(action["clicks"]) is not int or action["clicks"] not in (1, 2, 3)):
            raise AgentError("invalid_args", "Expected left/right button and one to three clicks.")
        if kind == "scroll" and (type(action["delta"]) is not int or not 1 <= abs(action["delta"]) <= 100):
            raise AgentError("invalid_args", "Scroll delta must be nonzero and bounded to 100 ticks.")
        if kind == "type" and (not isinstance(action["text"], str) or len(action["text"]) > MAX_VALUE_LEN or "\0" in action["text"] or type(action["press_enter"]) is not bool):
            raise AgentError("invalid_args", "Invalid text or press_enter flag.")
        if kind == "hotkey":
            keys = action["keys"]
            if not isinstance(keys, str) or not 1 <= len(keys) <= 120 or not all(c.isascii() and (c.isalnum() or c in "+_- ") for c in keys):
                raise AgentError("invalid_args", "Invalid shortcut.")
        if kind == "manage" and action["action"] not in ("minimize", "maximize", "restore", "close", "snap_left", "snap_right"):
            raise AgentError("invalid_args", "Unsupported window action.")
        if kind == "clipboard_write" and (not isinstance(action["text"], str) or len(action["text"]) > MAX_VALUE_LEN or "\0" in action["text"]):
            raise AgentError("invalid_args", "Invalid clipboard text.")
        if kind == "launch":
            app = action["app"]
            if not isinstance(app, str) or not 1 <= len(app.encode("utf-8")) <= 100 or not all(c.isalnum() or c in " -_." for c in app):
                raise AgentError("invalid_args", "Expected an installed application name without arguments or paths.")
        return {**clean, "action": dict(action)}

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
                    "Build native/nikki-ctl or set NIKKI_COMPUTER_BACKEND=python.",
                )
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
        except Exception:
            pass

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
                    continue
                if not isinstance(data, dict):
                    self.protocol_error_count += 1
                    self._fail_all_pending(
                        AgentError("sidecar_protocol_error", "nikki-ctl emitted non-object JSON.")
                    )
                    continue
                req_id = data.get("id")
                if not isinstance(req_id, str) or not req_id:
                    self.protocol_error_count += 1
                    err_obj = data.get("error") if isinstance(data.get("error"), dict) else {}
                    code = str(err_obj.get("code") or "sidecar_protocol_error")
                    msg = str(err_obj.get("message") or "nikki-ctl protocol error without request id.")
                    self._fail_all_pending(AgentError(code, msg))
                    continue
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
            # Never retry an operation with uncertain delivery. Cancel the entire
            # sidecar generation before a caller can submit replacement work.
            if op not in ("stop_release_inputs", "shutdown"):
                try:
                    self.call("stop_release_inputs", {}, timeout_s=0.5, auto_start=False)
                except AgentError:
                    self.terminate_force()
            raise AgentError(
                "sidecar_timeout",
                f"nikki-ctl operation '{op}' timed out after {effective_timeout:.2f}s.",
            )

        if entry.error is not None:
            raise entry.error
        return _validate_response(entry.response, req_id)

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
                except Exception:
                    pass
        if proc is not None:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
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
            except Exception:
                pass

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
    win = snap.get("window") or {}
    nodes = snap.get("nodes") or []
    title = str(win.get("title") or "").strip()
    proc = str(win.get("process") or win.get("process_name") or "").strip()
    lines = [f"Window: {title} ({proc}) — {len(nodes)} control(s)"]
    for n in nodes[:25]:
        name = "[protected]" if n.get("is_protected") else str(n.get("name") or "")
        role = str(n.get("role") or "")
        nid = str(n.get("id") or "")
        lines.append(f"  {nid}: {role} {name!r}".rstrip())
    return "\n".join(lines)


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

    def _resolve_hwnd(self, window: str) -> int:
        raw = str(window or "").strip()
        if not raw:
            return 0
        if raw.isdigit():
            return int(raw)
        data = self.list_windows()
        needle = raw.lower()
        for w in data.get("windows") or ():
            if (
                needle in str(w.get("title") or "").lower()
                or needle in str(w.get("process") or "").lower()
                or needle in str(w.get("process_name") or "").lower()
            ):
                return int(w["hwnd"])
        raise AgentError("window_not_found", f"I couldn't find an open window for '{raw}'.")

    def observe(self, window: str = "", screenshot: bool = False) -> Observation:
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
        **fields: Any,
    ) -> dict:
        action = {"kind": kind, **fields}
        # Reject malformed input before observing or starting the sidecar.
        _validate_args("native_action", {"hwnd": 1, "pid": 1, "action": action})
        if expected_hwnd is not None or expected_pid is not None:
            if (
                type(expected_hwnd) is not int
                or expected_hwnd <= 0
                or type(expected_pid) is not int
                or expected_pid <= 0
            ):
                raise AgentError("stale_target", "Approved target requires valid hwnd and pid.")
            args = _validate_args("native_action", {
                "hwnd": expected_hwnd, "pid": expected_pid, "action": action,
            })
            result = self._client.call("native_action", args)
            label = str(window or expected_hwnd)
            public_fields = {key: value for key, value in fields.items() if key not in ("text", "keys")}
            return {**public_fields, **result, "app": fields.get("app", label), "window": label, "evidence": result.get("message", "Native action sent.")}
        if expected_hwnd is None and expected_pid is None and kind in _TARGET_OPTIONAL_NATIVE_KINDS:
            args = _validate_args("native_action", {
                "hwnd": 0, "pid": 0, "action": action,
            })
            result = self._client.call("native_action", args)
            label = str(fields.get("app") or window or "")
            public_fields = {key: value for key, value in fields.items() if key not in ("text", "keys")}
            return {**public_fields, **result, "app": fields.get("app", label), "window": label, "evidence": result.get("message", "Native action sent.")}
        hwnd = self._resolve_hwnd(window)
        snap = self._client.call("observe", {"hwnd": hwnd, "max_nodes": 1})
        target = snap.get("window") or {}
        args = _validate_args("native_action", {
            "hwnd": target.get("hwnd"), "pid": target.get("pid"), "action": action,
        })
        result = self._client.call("native_action", args)
        label = str(target.get("title") or window)
        public_fields = {key: value for key, value in fields.items() if key not in ("text", "keys")}
        return {**public_fields, **result, "app": fields.get("app", label), "window": label, "evidence": result.get("message", "Native action sent.")}

    def focus(
        self,
        app: str,
        *,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
    ) -> dict:
        return self._native(app, "focus", expected_hwnd=expected_hwnd, expected_pid=expected_pid)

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
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
    ) -> dict:
        return self._native(
            window,
            "click",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            x=x,
            y=y,
            button=button,
            clicks=clicks,
        )

    def send_keys(
        self,
        window: str,
        text: str,
        press_enter: bool = False,
        *,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
    ) -> dict:
        return self._native(
            window,
            "type",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            text=text,
            press_enter=press_enter,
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
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
    ) -> dict:
        return self._native(
            window,
            "scroll",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            x=x,
            y=y,
            delta=delta,
        )

    def drag(
        self,
        x1: Any,
        y1: Any,
        x2: Any,
        y2: Any,
        window: str = "",
        *,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
    ) -> dict:
        return self._native(
            window,
            "drag",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            x1=x1,
            y1=y1,
            x2=x2,
            y2=y2,
        )

    def move(
        self,
        x: Any,
        y: Any,
        window: str = "",
        *,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
    ) -> dict:
        return self._native(
            window,
            "move",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
            x=x,
            y=y,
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
        return self._native("", "launch", app=app)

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
            if act == "snap" and sd in ("left", "right"):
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

    def screenshot(
        self,
        window: str = "",
        *,
        expected_hwnd: Optional[int] = None,
        expected_pid: Optional[int] = None,
    ) -> dict:
        return self._native(
            window,
            "screenshot",
            expected_hwnd=expected_hwnd,
            expected_pid=expected_pid,
        )


# Ensure the class implements all ComputerDriver operations explicitly.
assert not set(DRIVER_OPERATIONS) - set(dir(RustControlDriver))
