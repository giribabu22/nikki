"""Continuous application, window, and task session tracker for Nikki.

Remembers which desktop and browser applications Nikki opened or interacted
with across turns, tracks the active and previous app sessions (including
drawing/document context and completed steps), validates tracked window
handles before reusing them, and exposes concise context for follow-up
resolution and the Screen Live Bar.
"""
from __future__ import annotations

import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

_MAX_STEPS = 12
_MAX_SESSIONS = 24

_APP_ALIASES: dict[str, tuple[str, str]] = {
    "paint": ("paint", "Paint"),
    "mspaint": ("paint", "Paint"),
    "mspaint.exe": ("paint", "Paint"),
    "microsoft paint": ("paint", "Paint"),
    "ms paint": ("paint", "Paint"),
    "chrome": ("chrome", "Chrome"),
    "chrome.exe": ("chrome", "Chrome"),
    "google chrome": ("chrome", "Chrome"),
    "edge": ("edge", "Edge"),
    "msedge": ("edge", "Edge"),
    "msedge.exe": ("edge", "Edge"),
    "microsoft edge": ("edge", "Edge"),
    "firefox": ("firefox", "Firefox"),
    "firefox.exe": ("firefox", "Firefox"),
    "brave": ("brave", "Brave"),
    "brave.exe": ("brave", "Brave"),
    "notepad": ("notepad", "Notepad"),
    "notepad.exe": ("notepad", "Notepad"),
    "calculator": ("calculator", "Calculator"),
    "calc": ("calculator", "Calculator"),
    "calc.exe": ("calculator", "Calculator"),
    "calculatorapp": ("calculator", "Calculator"),
    "calculatorapp.exe": ("calculator", "Calculator"),
    "vscode": ("vscode", "VS Code"),
    "vs code": ("vscode", "VS Code"),
    "visual studio code": ("vscode", "VS Code"),
    "code": ("vscode", "VS Code"),
    "code.exe": ("vscode", "VS Code"),
    "explorer": ("explorer", "File Explorer"),
    "explorer.exe": ("explorer", "File Explorer"),
    "file explorer": ("explorer", "File Explorer"),
    "terminal": ("terminal", "Terminal"),
    "windows terminal": ("terminal", "Terminal"),
    "windowsterminal": ("terminal", "Terminal"),
    "windowsterminal.exe": ("terminal", "Terminal"),
    "wt": ("terminal", "Terminal"),
    "wt.exe": ("terminal", "Terminal"),
    "powershell": ("powershell", "PowerShell"),
    "powershell.exe": ("powershell", "PowerShell"),
    "pwsh": ("powershell", "PowerShell"),
    "pwsh.exe": ("powershell", "PowerShell"),
    "cmd": ("cmd", "Command Prompt"),
    "cmd.exe": ("cmd", "Command Prompt"),
    "command prompt": ("cmd", "Command Prompt"),
}

_RETURN_PREV_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|now|hey|please|nikki)[,\s]+)*"
    r"(?:(?:can|could|would)\s+you\s+|please\s+)?"
    r"(?:go\s+back|switch\s+back|return|jump\s+back|head\s+back)"
    r"(?:\s+to\s+(?:the\s+|my\s+)?(?:previous|last|earlier)\s+(?:app(?:lication)?|window|program))?"
    r"(?:\s+and\s+(?P<followup>.+?))?[\s.?!]*$",
    re.IGNORECASE,
)

_RETURN_APP_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|now|hey|please|nikki)[,\s]+)*"
    r"(?:(?:can|could|would)\s+you\s+|please\s+)?"
    r"(?:go\s+back\s+to|switch\s+back\s+to|return\s+to|back\s+to|resume\s+in)\s+"
    r"(?:the\s+|my\s+|existing\s+)?(?P<app>microsoft\s+paint|google\s+chrome|microsoft\s+edge|"
    r"vs\s*code|visual\s+studio\s+code|file\s+explorer|windows\s+terminal|command\s+prompt|"
    r"paint|mspaint|chrome|edge|firefox|brave|notepad|calculator|calc|code|explorer|terminal|"
    r"powershell|cmd)(?:\s+(?:window|app|session|drawing|document))?"
    r"(?:\s+(?:and|,|then)\s+(?P<followup>.+?))?[\s.?!]*$",
    re.IGNORECASE,
)


def normalize_app(name: str) -> tuple[str, str]:
    """Return (canonical_key, display_name) for an app name, alias, or process."""
    raw = str(name or "").strip().strip(" .?!\"'")
    if not raw:
        return "", ""
    low = raw.lower()
    if low in _APP_ALIASES:
        return _APP_ALIASES[low]
    stem = low.removesuffix(".exe").strip()
    if stem in _APP_ALIASES:
        return _APP_ALIASES[stem]
    clean_key = re.sub(r"[^a-z0-9]+", "_", stem).strip("_")
    label = raw.removesuffix(".exe").strip()
    if label == label.lower():
        label = label.replace("_", " ").title()
    return clean_key, label


@dataclass
class AppSession:
    app_key: str
    display_name: str
    process: str = ""
    hwnd: int = 0
    pid: int = 0
    process_created_at: float = 0.0
    title: str = ""
    last_task: str = ""
    last_action: str = ""
    document_hint: str = ""
    status: str = "active"  # active | background | closed | stale
    artifacts: dict[str, Any] = field(default_factory=dict)
    steps: list[str] = field(default_factory=list)
    opened_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def add_step(self, step: str) -> None:
        text = str(step or "").strip()
        if not text:
            return
        if not self.steps or self.steps[-1] != text:
            self.steps.append(text)
            if len(self.steps) > _MAX_STEPS:
                del self.steps[:-_MAX_STEPS]

    def to_dict(self) -> dict[str, Any]:
        return {
            "app_key": self.app_key,
            "display_name": self.display_name,
            "process": self.process,
            "hwnd": self.hwnd,
            "pid": self.pid,
            "process_created_at": self.process_created_at,
            "title": self.title,
            "last_task": self.last_task,
            "last_action": self.last_action,
            "document_hint": self.document_hint,
            "status": self.status,
            "artifacts": dict(self.artifacts),
            "steps": list(self.steps),
            "opened_at": self.opened_at,
            "updated_at": self.updated_at,
        }


def _session_key(app_key: str, hwnd: int = 0) -> str:
    return f"{app_key}:{int(hwnd)}" if int(hwnd or 0) > 0 else app_key


def _process_created_at(pid: int) -> float:
    if not pid or pid <= 0:
        return 0.0
    try:
        import psutil

        return float(psutil.Process(int(pid)).create_time())
    except Exception:
        return 0.0


def _default_window_verifier(hwnd: int) -> Optional[dict[str, Any]]:
    if not hwnd:
        return None
    try:
        from nikki.perception import win32_windows

        info = win32_windows.window_info(int(hwnd))
        if info is None:
            return None
        return {
            "hwnd": int(info.hwnd),
            "pid": int(info.pid),
            "title": str(info.title or ""),
            "process": str(info.process or ""),
        }
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.session_tracker:168", _nikki_exc)
        return None


def _default_window_finder(app_name: str) -> list[dict[str, Any]]:
    try:
        from nikki.perception import win32_windows

        return [
            {
                "hwnd": int(w.hwnd),
                "pid": int(w.pid),
                "title": str(w.title or ""),
                "process": str(w.process or ""),
            }
            for w in win32_windows.find_windows(app_name)
        ]
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.session_tracker:185", _nikki_exc)
        return []


_OPEN_CONTINUE_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|now|hey|please|nikki)[,\s]+)*"
    r"(?:(?:can|could|would)\s+you\s+|please\s+)?"
    r"(?:open|launch|start|bring\s+up|switch\s+to|reopen)\s+"
    r"(?:the\s+|my\s+)?(?P<app>previous\s+app(?:lication)?|last\s+app(?:lication)?|"
    r"microsoft\s+paint|google\s+chrome|microsoft\s+edge|vs\s*code|visual\s+studio\s+code|"
    r"file\s+explorer|windows\s+terminal|command\s+prompt|paint|mspaint|chrome|edge|firefox|"
    r"brave|notepad|calculator|calc|code|explorer|terminal|powershell|cmd|browser|[a-z][a-z0-9 ._-]{1,30}?)"
    r"(?:\s+(?:app|software|window|browser|session))?"
    r"\s+(?:and|,|then)\s+(?:continue|resume|carry\s+on|keep\s+going|pick\s+up)"
    r"(?:\s+(?:what\s+we\s+(?:are|were)\s+doing|where\s+we\s+(?:stopped|left\s+off)|the\s+(?:previous\s+|last\s+)?task|it|that))?[\s.?!]*$",
    re.IGNORECASE,
)


def parse_open_and_continue(text: str) -> Optional[dict[str, str]]:
    """Parse phrases like 'can you open Chrome and continue what we are doing?'."""
    raw = str(text or "").strip()
    if not raw:
        return None
    m = _OPEN_CONTINUE_RE.match(raw)
    if not m:
        return None
    target = str(m.group("app") or "").strip().lower()
    if target in ("previous app", "previous application", "last app", "last application"):
        return {"kind": "previous", "app_key": "", "display_name": ""}
    if target == "browser":
        return {"kind": "browser", "app_key": "", "display_name": "browser"}
    key, label = normalize_app(target)
    return {"kind": "app", "app_key": key, "display_name": label}


def parse_return_request(text: str) -> Optional[dict[str, str]]:
    """Parse phrases like 'go back to Paint and add a sun' or 'return to the previous app'."""
    raw = str(text or "").strip()
    if not raw:
        return None
    m = _RETURN_APP_RE.match(raw)
    if m:
        key, label = normalize_app(m.group("app"))
        return {
            "kind": "app",
            "app_key": key,
            "display_name": label,
            "followup": str(m.group("followup") or "").strip(),
        }
    m = _RETURN_PREV_RE.match(raw)
    if m:
        return {
            "kind": "previous",
            "app_key": "",
            "display_name": "",
            "followup": str(m.group("followup") or "").strip(),
        }
    return None


class SessionTracker:
    """Thread-safe tracker of active/previous applications and task artifacts."""

    def __init__(self, bus_publisher: Optional[Callable[..., Any]] = None, store: Any = None) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, AppSession] = {}
        self._order: deque[str] = deque(maxlen=_MAX_SESSIONS)
        self._active_key: str = ""
        self._previous_key: str = ""
        self._bus_publisher = bus_publisher
        self._store: Any = None
        if store is not None:
            self.attach_store(store)

    def attach_store(self, store: Any) -> None:
        """Persist app sessions to SQLite and hydrate surviving windows safely."""
        with self._lock:
            self._store = store
            if not hasattr(store, "list_app_sessions"):
                return
            try:
                rows = store.list_app_sessions(limit=_MAX_SESSIONS)
            except Exception:
                return
            for row in reversed(rows):
                skey = str(row.get("session_key") or "").strip()
                app_key = str(row.get("app_key") or "").strip()
                if not skey or not app_key or skey in self._sessions:
                    continue
                hwnd = int(row.get("hwnd") or 0)
                pid = int(row.get("pid") or 0)
                saved_ct = float(row.get("process_created_at") or 0.0)
                status = str(row.get("status") or "background")
                if status != "closed" and hwnd > 0 and pid > 0 and saved_ct > 0.0:
                    live_ct = _process_created_at(pid)
                    if not live_ct or abs(live_ct - saved_ct) > 2.0:
                        status = "closed"
                        hwnd = 0
                        pid = 0
                sess = AppSession(
                    app_key=app_key,
                    display_name=str(row.get("display_name") or app_key.capitalize()),
                    process=str(row.get("process") or ""),
                    hwnd=hwnd,
                    pid=pid,
                    process_created_at=saved_ct,
                    title=str(row.get("title") or ""),
                    last_task=str(row.get("last_task") or ""),
                    last_action=str(row.get("last_action") or ""),
                    document_hint=str(row.get("document_hint") or ""),
                    status=status,
                    artifacts=dict(row.get("artifacts") or {}),
                    steps=list(row.get("steps") or ()),
                    opened_at=float(row.get("opened_at") or 0.0),
                    updated_at=float(row.get("updated_at") or 0.0),
                )
                self._sessions[skey] = sess
                self._order.append(skey)
                if status == "active":
                    self._active_key = skey

    def _persist(self, skey: str, session: AppSession) -> None:
        store = self._store
        if store is None or not hasattr(store, "upsert_app_session"):
            return
        try:
            store.upsert_app_session(skey, session.to_dict())
        except Exception:
            pass

    def _latest_key_for_app(self, app_key: str) -> str:
        fallback = ""
        for skey in reversed(self._order):
            sess = self._sessions.get(skey)
            if sess is None or sess.app_key != app_key:
                continue
            if sess.status != "closed":
                return skey
            if not fallback:
                fallback = skey
        return fallback

    def set_bus_publisher(self, publisher: Optional[Callable[..., Any]]) -> None:
        with self._lock:
            self._bus_publisher = publisher

    def _emit(self) -> None:
        pub = self._bus_publisher
        if pub is None:
            return
        try:
            pub("session_context_changed", **self.snapshot())
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("agent.session_tracker:267", _nikki_exc)

    def record_window(
        self,
        app: str,
        *,
        hwnd: int = 0,
        pid: int = 0,
        title: str = "",
        process: str = "",
        task: str = "",
        action: str = "",
        document_hint: str = "",
        step: str = "",
    ) -> Optional[AppSession]:
        app_key, label = normalize_app(app or process)
        if not app_key:
            return None
        hwnd_i = int(hwnd or 0)
        pid_i = int(pid or 0)
        key = _session_key(app_key, hwnd_i)
        now = time.time()
        with self._lock:
            existing = self._sessions.get(key)
            if existing is None and hwnd_i == 0:
                latest_k = self._latest_key_for_app(app_key)
                if latest_k:
                    key = latest_k
                    existing = self._sessions.get(key)
            if existing is None:
                session = AppSession(
                    app_key=app_key,
                    display_name=label,
                    process=str(process or ""),
                    hwnd=hwnd_i,
                    pid=pid_i,
                    process_created_at=_process_created_at(pid_i),
                    title=str(title or ""),
                    last_task=str(task or ""),
                    last_action=str(action or ""),
                    document_hint=str(document_hint or ""),
                    status="active",
                    opened_at=now,
                    updated_at=now,
                )
                self._sessions[key] = session
            else:
                session = existing
                if process:
                    session.process = str(process)
                if hwnd_i:
                    session.hwnd = hwnd_i
                if pid_i:
                    session.pid = pid_i
                    ct = _process_created_at(pid_i)
                    if ct:
                        session.process_created_at = ct
                if title:
                    session.title = str(title)
                if task:
                    session.last_task = str(task)
                if action:
                    session.last_action = str(action)
                if document_hint:
                    session.document_hint = str(document_hint)
                session.status = "active"
                session.updated_at = now
            if step:
                session.add_step(step)

            if self._active_key and self._active_key != key:
                prev = self._sessions.get(self._active_key)
                if prev is not None and prev.status == "active":
                    prev.status = "background"
                    self._persist(self._active_key, prev)
                self._previous_key = self._active_key
            self._active_key = key

            if key in self._order:
                self._order.remove(key)
            self._order.append(key)
            while len(self._sessions) > _MAX_SESSIONS and self._order:
                oldest = self._order[0]
                if oldest in (self._active_key, self._previous_key):
                    break
                self._order.popleft()
                self._sessions.pop(oldest, None)
            self._persist(key, session)
            snap = AppSession(**{**session.__dict__, "artifacts": dict(session.artifacts), "steps": list(session.steps)})
        self._emit()
        return snap

    def record_artifact(self, app: str, key: str, value: Any, *, hwnd: int = 0) -> None:
        app_key, label = normalize_app(app)
        if not app_key or not key:
            return
        with self._lock:
            skey = _session_key(app_key, hwnd) if hwnd else (self._latest_key_for_app(app_key) or app_key)
            session = self._sessions.get(skey)
            if session is None:
                session = AppSession(app_key=app_key, display_name=label, hwnd=int(hwnd or 0), status="background")
                self._sessions[skey] = session
                self._order.append(skey)
            session.artifacts[str(key)] = value
            session.updated_at = time.time()
            self._persist(skey, session)
        self._emit()

    def mark_closed(self, app: str, *, hwnd: int = 0) -> None:
        app_key, _ = normalize_app(app)
        if not app_key:
            return
        changed = False
        with self._lock:
            skey = _session_key(app_key, hwnd) if hwnd else self._latest_key_for_app(app_key)
            session = self._sessions.get(skey) if skey else None
            if session is None:
                return
            if hwnd and session.hwnd and int(hwnd) != session.hwnd:
                return
            session.status = "closed"
            session.hwnd = 0
            session.pid = 0
            session.updated_at = time.time()
            if self._active_key == skey:
                self._active_key = self._previous_key if self._previous_key != skey else ""
                prev = self._sessions.get(self._active_key)
                if prev is not None and prev.status == "background":
                    prev.status = "active"
                self._previous_key = ""
            self._persist(skey, session)
            changed = True
        if changed:
            self._emit()

    def get(self, app: str, *, hwnd: int = 0) -> Optional[AppSession]:
        app_key, _ = normalize_app(app)
        if not app_key:
            return None
        with self._lock:
            skey = _session_key(app_key, hwnd) if hwnd else self._latest_key_for_app(app_key)
            s = self._sessions.get(skey) if skey else None
            if s is None:
                return None
            return AppSession(**{**s.__dict__, "artifacts": dict(s.artifacts), "steps": list(s.steps)})

    def active(self) -> Optional[AppSession]:
        with self._lock:
            if not self._active_key:
                return None
            s = self._sessions.get(self._active_key)
            if s is None:
                return None
            return AppSession(**{**s.__dict__, "artifacts": dict(s.artifacts), "steps": list(s.steps)})

    def previous(self) -> Optional[AppSession]:
        with self._lock:
            if self._previous_key and self._previous_key != self._active_key:
                s = self._sessions.get(self._previous_key)
                if s is not None:
                    return AppSession(**{**s.__dict__, "artifacts": dict(s.artifacts), "steps": list(s.steps)})
            for key in reversed(self._order):
                if key != self._active_key:
                    s = self._sessions.get(key)
                    if s is not None and s.status != "closed":
                        return AppSession(**{**s.__dict__, "artifacts": dict(s.artifacts), "steps": list(s.steps)})
            return None

    def all_sessions(self) -> list[AppSession]:
        with self._lock:
            out = []
            for key in reversed(self._order):
                s = self._sessions.get(key)
                if s is not None:
                    out.append(AppSession(**{**s.__dict__, "artifacts": dict(s.artifacts), "steps": list(s.steps)}))
            return out

    def resolve_window(
        self,
        app: str,
        *,
        verifier: Optional[Callable[[int], Optional[dict[str, Any]]]] = None,
        finder: Optional[Callable[[str], list[dict[str, Any]]]] = None,
    ) -> tuple[Optional[AppSession], str]:
        """Validate the tracked HWND for `app`, rebinding to a live match if needed."""
        verify_fn = verifier or _default_window_verifier
        find_fn = finder or _default_window_finder
        app_key, label = normalize_app(app)
        if not app_key:
            return None, "not_found"
        with self._lock:
            session = self._sessions.get(app_key)
            tracked_hwnd = session.hwnd if session is not None else 0
            search_name = (session.display_name if session is not None else label) or app

        if tracked_hwnd:
            live = verify_fn(tracked_hwnd)
            if live is not None:
                with self._lock:
                    s = self._sessions.get(app_key)
                    if s is not None:
                        s.title = str(live.get("title") or s.title)
                        s.pid = int(live.get("pid") or s.pid)
                        s.process = str(live.get("process") or s.process)
                        if s.status in ("closed", "stale"):
                            s.status = "background"
                        s.updated_at = time.time()
                        return AppSession(**{**s.__dict__, "artifacts": dict(s.artifacts), "steps": list(s.steps)}), "alive"

        candidates = find_fn(search_name) or find_fn(app_key)
        if candidates:
            win = candidates[0]
            updated = self.record_window(
                search_name,
                hwnd=int(win.get("hwnd") or 0),
                pid=int(win.get("pid") or 0),
                title=str(win.get("title") or ""),
                process=str(win.get("process") or ""),
            )
            return updated, "rebound" if session is not None else "alive"

        if session is not None:
            with self._lock:
                s = self._sessions.get(app_key)
                if s is not None:
                    s.status = "stale" if s.hwnd else "closed"
                    s.hwnd = 0
                    s.pid = 0
                    s.updated_at = time.time()
                    snap = AppSession(**{**s.__dict__, "artifacts": dict(s.artifacts), "steps": list(s.steps)})
            self._emit()
            return snap, "closed"
        return None, "not_found"

    def resolve_previous(
        self,
        *,
        verifier: Optional[Callable[[int], Optional[dict[str, Any]]]] = None,
        finder: Optional[Callable[[str], list[dict[str, Any]]]] = None,
    ) -> tuple[Optional[AppSession], str]:
        prev = self.previous()
        if prev is None:
            return None, "not_found"
        return self.resolve_window(prev.app_key, verifier=verifier, finder=finder)

    def record_task_step(
        self,
        tool: str,
        args: dict[str, Any] | None = None,
        summary: str = "",
        *,
        goal: str = "",
    ) -> None:
        """Record a verified desktop or browser task step automatically."""
        payload = args or {}
        name = str(tool or "").strip()
        if not name:
            return
        app = ""
        title = ""
        doc_hint = ""
        if name.startswith(("browser_", "mybrowser_")):
            app = "Chrome"
            if payload.get("url"):
                doc_hint = str(payload["url"])[:120]
        else:
            app = str(payload.get("app") or payload.get("window") or "").strip()
            if app.isdecimal():
                live = _default_window_verifier(int(app)) or {}
                app = str(live.get("process") or "")
            if " - " in app:
                title = app
                app = app.rsplit(" - ", 1)[-1].strip()
            if payload.get("path"):
                doc_hint = str(payload["path"])[:120]
        if not app:
            return
        if name == "app_close":
            self.mark_closed(app)
            return
        step_text = str(summary or name.replace("_", " ")).strip()[:80]
        self.record_window(
            app,
            title=title,
            task=str(goal or "")[:80],
            action=name,
            document_hint=doc_hint,
            step=step_text,
        )

    def describe_history(self, limit: int = 5) -> str:
        """Honest spoken/text summary of what Nikki opened and what it did."""
        sessions = self.all_sessions()[: max(1, int(limit))]
        if not sessions:
            return "I haven't opened any apps or done any tracked tasks yet in this session."
        parts = []
        for s in sessions:
            status_tag = "closed" if s.status == "closed" else ("active" if s.status == "active" else "open")
            if s.steps:
                detail = "; ".join(s.steps[-3:])
                parts.append(f"{s.display_name} ({status_tag}): {detail}")
            elif s.last_task:
                parts.append(f"{s.display_name} ({status_tag}): {s.last_task}")
            else:
                parts.append(f"{s.display_name} ({status_tag})")
        return "Here's what I've worked on: " + " | ".join(parts) + "."

    def summary_for_prompt(self, limit: int = 4) -> str:
        """Concise session context injected into the task runner prompt."""
        sessions = self.all_sessions()
        if not sessions:
            return ""
        active = self.active()
        prev = self.previous()
        lines = []
        if active is not None:
            extra = []
            if active.document_hint:
                extra.append(f"doc={active.document_hint}")
            elems = active.artifacts.get("elements")
            if isinstance(elems, (list, tuple)) and elems:
                extra.append("elements=" + ",".join(str(e) for e in elems[-6:]))
            if active.last_task:
                extra.append(f"last_task={active.last_task[:60]}")
            suffix = f" ({'; '.join(extra)})" if extra else ""
            lines.append(f"Active app: {active.display_name} [{active.status}]{suffix}")
        if prev is not None:
            lines.append(f"Previous app: {prev.display_name} [{prev.status}]")
        others = [
            s for s in sessions
            if (active is None or s.app_key != active.app_key)
            and (prev is None or s.app_key != prev.app_key)
            and s.status != "closed"
        ][:max(0, limit - 2)]
        if others:
            lines.append("Other open/recent apps: " + ", ".join(s.display_name for s in others))
        return "\n".join(lines)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            active = self._sessions.get(self._active_key) if self._active_key else None
            prev = self._sessions.get(self._previous_key) if self._previous_key else None
            return {
                "active_app": active.display_name if active is not None else "",
                "active_app_key": active.app_key if active is not None else "",
                "active_title": active.title if active is not None else "",
                "active_task": active.last_task if active is not None else "",
                "active_status": active.status if active is not None else "",
                "active_steps": list(active.steps[-5:]) if active is not None else [],
                "previous_app": prev.display_name if prev is not None else "",
                "session_count": len(self._sessions),
            }

    def clear(self) -> None:
        with self._lock:
            self._sessions.clear()
            self._order.clear()
            self._active_key = ""
            self._previous_key = ""
        self._emit()


_shared_lock = threading.Lock()
_shared_tracker: Optional[SessionTracker] = None


def shared() -> SessionTracker:
    global _shared_tracker
    with _shared_lock:
        if _shared_tracker is None:
            _shared_tracker = SessionTracker()
        return _shared_tracker


def reset_for_tests(tracker: Optional[SessionTracker] = None) -> None:
    global _shared_tracker
    with _shared_lock:
        _shared_tracker = tracker
