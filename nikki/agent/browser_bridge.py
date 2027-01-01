"""Optional Chrome 136+/Edge MV3 Browser Bridge over Native Messaging.

Zero-install Rust UIA (`open_browser.py`) remains Nikki's default backend.
When enabled, `BrowserBridgeServer` listens strictly on `127.0.0.1:0` with a
per-session random auth token stored in a user-private discovery file
(`data/browser_bridge.json`). The Chrome/Edge-spawned Native Messaging host
(`nikki/agent/browser_bridge_host.py`) connects back over loopback and relays
strict `nikki-ctl`-style JSON envelopes between Nikki and the MV3 extension.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import socket
import struct
import threading
import urllib.parse
import uuid
from pathlib import Path
from typing import Any, BinaryIO, Mapping, Optional

from nikki.agent import net_guard
from nikki.agent.agent_common import AgentError

DEFAULT_HOST_NAME = "com.nikki.browser_bridge"
PROTOCOL_VERSION = "1"
MAX_NATIVE_MSG_BYTES = 1024 * 1024  # Chrome Native Messaging host->browser 1 MiB ceiling
MAX_RELAY_LINE_BYTES = 1024 * 1024
ALLOWED_BRIDGE_OPS = frozenset({
    "ping",
    "list_tabs",
    "select_tab",
    "new_tab",
    "navigate",
    "close_tab",
    "back",
    "snapshot",
    "page_input",
    "scroll",
})

_EXT_ID_RE = re.compile(r"^[a-p]{32}$")
_SENSITIVE_QUERY_KEYS = frozenset({
    "token", "access_token", "refresh_token", "id_token", "auth", "authorization",
    "code", "oauth_token", "session", "sessionid", "sid", "key", "api_key", "apikey",
    "secret", "password", "passwd", "pwd", "otp", "pin", "sig", "signature", "jwt",
    "csrf", "xsrf",
})
_SENSITIVE_PATH_RE = re.compile(
    r"(?:^|/)(?:login|signin|sign-in|logout|auth|oauth|2fa|mfa|verify|otp|password|"
    r"reset-password|checkout|payment|billing|banking|transfer|wallet)(?:/|$|\?)",
    re.IGNORECASE,
)
_BANK_AUTH_RE = re.compile(
    r"\b(?:bank(?:ing)?|netbanking|chase|wells[\s-]?fargo|citibank|hdfc|icici|sbi|"
    r"kotak|paypal|stripe|razorpay|sign[\s-]?in|log[\s-]?in|login|signin|two[\s-]?factor|"
    r"2fa|mfa|authenticator|verification[\s-]?code|one[\s-]?time[\s-]?password|otp|"
    r"password[\s-]?reset|checkout|credit[\s-]?card|oauth|authorize)\b",
    re.IGNORECASE,
)
_DEFAULT_PROFILE_MARKERS = (
    "google/chrome/user data",
    "microsoft/edge/user data",
    "brave-browser/user data",
    "bravesoftware/brave-browser/user data",
    "chromium/user data",
    ".config/google-chrome",
    ".config/chromium",
)


def default_discovery_path() -> Path:
    repo_root = Path(__file__).resolve().parents[2]
    return repo_root / "data" / "browser_bridge.json"


def strip_url(raw_url: str) -> str:
    """Strip userinfo, fragments, and sensitive query parameters from a URL."""
    raw = str(raw_url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return ""
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        return f"{scheme}://[blocked]" if scheme else ""
    host = parsed.hostname or ""
    if not host:
        return ""
    netloc = f"[{host}]" if ":" in host else host
    if parsed.port is not None:
        netloc = f"{netloc}:{parsed.port}"
    query = ""
    if parsed.query:
        pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        redacted = []
        for k, v in pairs:
            low = k.lower()
            if low in _SENSITIVE_QUERY_KEYS or "token" in low or "secret" in low or "key" in low:
                redacted.append((k, "[redacted]"))
            else:
                redacted.append((k, v))
        query = urllib.parse.urlencode(redacted, doseq=True)
    return urllib.parse.urlunsplit((scheme, netloc, parsed.path, query, ""))


def is_blocked_page(url: str, title: str = "", has_password_input: bool = False) -> tuple[bool, str]:
    """Mirror guard.js + net_guard checks for URLs, auth/banking pages, and password forms."""
    ok, _reason = net_guard.check(url, allow_blank=False)
    if not ok:
        return True, "blocked_url"
    try:
        parsed = urllib.parse.urlsplit(str(url or "").strip())
    except ValueError:
        return True, "invalid_url"
    if _SENSITIVE_PATH_RE.search(parsed.path or ""):
        return True, "auth_or_banking_path"
    if _BANK_AUTH_RE.search(parsed.hostname or "") or _BANK_AUTH_RE.search(str(title or "")):
        return True, "auth_or_banking_page"
    if has_password_input:
        return True, "password_form_present"
    return False, ""


def read_native_message(stream: BinaryIO, *, max_bytes: int = MAX_NATIVE_MSG_BYTES) -> Optional[dict[str, Any]]:
    """Read one Chrome/Edge Native Messaging frame (4-byte LE uint32 length + UTF-8 JSON)."""
    header = stream.read(4)
    if not header:
        return None
    if len(header) != 4:
        raise ValueError("Truncated Native Messaging length header.")
    (length,) = struct.unpack("<I", header)
    if length == 0 or length > max_bytes:
        raise ValueError(f"Native Messaging payload size {length} out of bounds (1..{max_bytes}).")
    payload = stream.read(length)
    if len(payload) != length:
        raise ValueError("Truncated Native Messaging payload.")
    obj = json.loads(payload.decode("utf-8"))
    if not isinstance(obj, dict):
        raise ValueError("Native Messaging payload must be a JSON object.")
    return obj


def write_native_message(
    stream: BinaryIO,
    payload: Mapping[str, Any],
    *,
    max_bytes: int = MAX_NATIVE_MSG_BYTES,
) -> None:
    """Write one Chrome/Edge Native Messaging frame (4-byte LE uint32 length + UTF-8 JSON)."""
    encoded = json.dumps(dict(payload), separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(encoded) > max_bytes:
        raise ValueError(f"Native Messaging payload size {len(encoded)} exceeds {max_bytes} bytes.")
    stream.write(struct.pack("<I", len(encoded)))
    stream.write(encoded)
    stream.flush()


def build_native_host_manifest(
    host_path: Path | str,
    extension_ids: list[str] | tuple[str, ...],
    *,
    name: str = DEFAULT_HOST_NAME,
    description: str = "Nikki optional MV3 Browser Bridge Native Messaging host",
) -> dict[str, Any]:
    """Build a strict Chrome/Edge Native Messaging host manifest (no wildcards)."""
    resolved = str(Path(host_path))
    if not resolved or not Path(resolved).is_absolute():
        raise ValueError("Native host path must be an absolute path.")
    if not extension_ids:
        raise ValueError("At least one 32-character extension ID is required.")
    origins: list[str] = []
    for raw_id in extension_ids:
        ext_id = str(raw_id or "").strip().lower()
        if not _EXT_ID_RE.match(ext_id):
            raise ValueError(f"Invalid Chrome/Edge extension ID: {raw_id!r}")
        origin = f"chrome-extension://{ext_id}/"
        if origin not in origins:
            origins.append(origin)
    return {
        "name": str(name),
        "description": str(description),
        "path": resolved,
        "type": "stdio",
        "allowed_origins": origins,
    }


def temp_profile_cdp_args(temp_dir: Path | str, *, port: int = 0) -> list[str]:
    """Build isolated temp-profile Chromium flags for anonymous tasks (Chrome 136+ safe).

    Explicitly rejects user default browser profile directories.
    """
    raw = str(temp_dir or "").strip()
    if not raw:
        raise ValueError("temp_dir is required for isolated CDP launch.")
    path = Path(raw).resolve()
    norm = path.as_posix().lower()
    if any(marker in norm for marker in _DEFAULT_PROFILE_MARKERS):
        raise ValueError("Refused to launch CDP against a default browser user-data directory.")
    if not (0 <= int(port) <= 65535):
        raise ValueError("CDP port must be in 0..65535.")
    return [
        f"--user-data-dir={path}",
        f"--remote-debugging-port={int(port)}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-sync",
        "--disable-extensions",
    ]


class BrowserBridgeServer:
    """Loopback-only authenticated NDJSON relay server hosted inside Nikki."""

    def __init__(self, discovery_path: Optional[Path | str] = None) -> None:
        self.discovery_path = Path(discovery_path) if discovery_path else default_discovery_path()
        self.token = secrets.token_urlsafe(32)
        self.port: int = 0
        self._sock: Optional[socket.socket] = None
        self._accept_thread: Optional[threading.Thread] = None
        self._conn_lock = threading.Lock()
        self._conn: Optional[socket.socket] = None
        self._pending_lock = threading.Lock()
        self._pending: dict[str, tuple[threading.Event, dict[str, Any]]] = {}
        self._closed = True

    @property
    def connected(self) -> bool:
        with self._conn_lock:
            return self._conn is not None and not self._closed

    def start(self) -> int:
        if not self._closed:
            return self.port
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(2)
        self.port = int(srv.getsockname()[1])
        self._sock = srv
        self._closed = False
        self._write_discovery()
        self._accept_thread = threading.Thread(
            target=self._accept_loop,
            name="nikki-browser-bridge-accept",
            daemon=True,
        )
        self._accept_thread.start()
        return self.port

    def _write_discovery(self) -> None:
        self.discovery_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.discovery_path.with_suffix(".tmp")
        payload = json.dumps(
            {
                "port": self.port,
                "token": self.token,
                "pid": os.getpid(),
                "host_name": DEFAULT_HOST_NAME,
                "protocol_version": PROTOCOL_VERSION,
            },
            separators=(",", ":"),
        )
        tmp.write_text(payload, encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.discovery_path)

    def _accept_loop(self) -> None:
        srv = self._sock
        while srv is not None and not self._closed:
            try:
                conn, addr = srv.accept()
            except OSError:
                break
            if addr[0] != "127.0.0.1":
                conn.close()
                continue
            threading.Thread(
                target=self._serve_conn,
                args=(conn,),
                name="nikki-browser-bridge-conn",
                daemon=True,
            ).start()

    def _serve_conn(self, conn: socket.socket) -> None:
        conn.settimeout(5.0)
        reader = conn.makefile("r", encoding="utf-8", errors="strict")
        try:
            auth_line = reader.readline(MAX_RELAY_LINE_BYTES + 1)
            if not auth_line or len(auth_line.encode("utf-8")) > MAX_RELAY_LINE_BYTES:
                return
            auth = json.loads(auth_line)
            token = str(auth.get("token") or "") if isinstance(auth, dict) else ""
            if not (isinstance(auth, dict) and auth.get("type") == "auth" and hmac.compare_digest(token, self.token)):
                conn.sendall(b'{"ok":false,"error":{"code":"unauthorized","message":"Invalid bridge token."}}\n')
                return
            conn.sendall(b'{"ok":true,"protocol_version":"1"}\n')
            conn.settimeout(None)
            with self._conn_lock:
                old = self._conn
                self._conn = conn
            if old is not None and old is not conn:
                try:
                    old.close()
                except OSError:
                    pass
            while not self._closed:
                line = reader.readline(MAX_RELAY_LINE_BYTES + 1)
                if not line:
                    break
                if len(line.encode("utf-8")) > MAX_RELAY_LINE_BYTES:
                    break
                msg = json.loads(line)
                if not isinstance(msg, dict):
                    continue
                req_id = str(msg.get("id") or "")
                with self._pending_lock:
                    slot = self._pending.pop(req_id, None)
                if slot is not None:
                    ev, box = slot
                    box.update(msg)
                    ev.set()
        except Exception:
            pass
        finally:
            try:
                reader.close()
            except Exception:
                pass
            try:
                conn.close()
            except OSError:
                pass
            with self._conn_lock:
                if self._conn is conn:
                    self._conn = None
            self._fail_pending("bridge_disconnected", "Browser bridge host disconnected.")

    def _fail_pending(self, code: str, message: str) -> None:
        with self._pending_lock:
            items = list(self._pending.values())
            self._pending.clear()
        for ev, box in items:
            box.update({"ok": False, "error": {"code": code, "message": message}})
            ev.set()

    def call(self, op: str, args: Optional[Mapping[str, Any]] = None, *, timeout_s: float = 5.0) -> dict[str, Any]:
        if op not in ALLOWED_BRIDGE_OPS:
            raise AgentError("invalid_request", f"Unsupported browser bridge op: {op!r}")
        with self._conn_lock:
            conn = self._conn
        if conn is None or self._closed:
            raise AgentError("bridge_disconnected", "Nikki Browser Bridge extension is not connected.")
        req_id = uuid.uuid4().hex
        ev = threading.Event()
        box: dict[str, Any] = {}
        with self._pending_lock:
            self._pending[req_id] = (ev, box)
        line = json.dumps(
            {"id": req_id, "op": op, "args": dict(args or {}), "protocol_version": PROTOCOL_VERSION},
            separators=(",", ":"),
            ensure_ascii=False,
        ) + "\n"
        try:
            conn.sendall(line.encode("utf-8"))
        except OSError as exc:
            with self._pending_lock:
                self._pending.pop(req_id, None)
            raise AgentError("bridge_disconnected", f"Failed sending to browser bridge: {exc}") from exc
        if not ev.wait(max(0.1, min(float(timeout_s), 30.0))):
            with self._pending_lock:
                self._pending.pop(req_id, None)
            raise AgentError("timeout", f"Browser bridge op '{op}' timed out after {timeout_s:.1f}s.")
        if not box.get("ok"):
            err = box.get("error") if isinstance(box.get("error"), dict) else {}
            raise AgentError(str(err.get("code") or "bridge_error"), str(err.get("message") or "Browser bridge error."))
        res = box.get("result")
        return dict(res) if isinstance(res, dict) else {}

    def close(self) -> None:
        self._closed = True
        with self._conn_lock:
            conn, self._conn = self._conn, None
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        self._fail_pending("bridge_stopped", "Browser bridge server stopped.")
        try:
            if self.discovery_path.exists():
                data = json.loads(self.discovery_path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("pid") == os.getpid():
                    self.discovery_path.unlink(missing_ok=True)
        except Exception:
            pass


_shared_server: Optional[BrowserBridgeServer] = None


def set_shared_server(server: Optional[BrowserBridgeServer]) -> None:
    global _shared_server
    _shared_server = server


def env_bridge_enabled() -> bool:
    return os.getenv("NIKKI_BROWSER_BRIDGE", "").strip().lower() in ("1", "true", "yes", "on")


def ensure_shared_server_started(discovery_path: Optional[Path | str] = None) -> Optional[BrowserBridgeServer]:
    """Start the shared loopback BrowserBridgeServer only when NIKKI_BROWSER_BRIDGE is enabled."""
    global _shared_server
    if not env_bridge_enabled():
        return None
    if _shared_server is None:
        srv = BrowserBridgeServer(discovery_path=discovery_path)
        srv.start()
        _shared_server = srv
    return _shared_server


def connected_bridge() -> Optional[BrowserBridgeServer]:
    """Return the active shared bridge server only if an extension host is connected."""
    if _shared_server is not None and _shared_server.connected:
        return _shared_server
    return None
