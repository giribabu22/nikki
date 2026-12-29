"""Approvals for consequential agent actions.

An approval is bound to one action: the tool, its arguments, the page
origin and a fingerprint of the element read fresh from the server. It
lasts 120 seconds, is consumed once, and is checked again against a new
fingerprint right before the action runs. The dialog and the voice
question resolve the same approval id; the voice thread carries only that
id, never the arguments."""
from __future__ import annotations

import contextlib
import logging
import re
import threading
import time
import uuid
import urllib.parse
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Iterator, Mapping, Optional

from nikki.agent.danger import danger_reasons
from nikki.agent.schemas import AgentAction

log = logging.getLogger(__name__)

APPROVAL_TTL_S = 120.0
NEEDS_LOCAL = "That needs your OK on this PC, so say or type yes to me there."
_answering = threading.local()


@contextlib.contextmanager
def answers_from(channel: str) -> Iterator[None]:
    previous = answer_channel()
    _answering.channel = channel
    try:
        yield
    finally:
        _answering.channel = previous


def answer_channel() -> str:
    return getattr(_answering, "channel", "voice")


FINGERPRINT_KEYS = ("tag", "type", "role", "name", "submit", "secret_form", "form_action", "href")


class Outcome(str, Enum):
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    CHANGED = "changed"
    REVOKED = "revoked"
    CONSUMED = "consumed"


@dataclass(frozen=True)
class ApprovalRequest:
    approval_id: str
    task_id: str
    action_id: str
    summary: str
    site: str
    expires_at: float
    details: Mapping[str, str] = field(default_factory=dict)
    tier: str = ""


def element_fingerprint(element: Optional[Mapping[str, Any]]) -> dict:
    if not element:
        return {}
    fp = {k: element.get(k) for k in FINGERPRINT_KEYS}
    if element.get("tag") == "desktop_control":
        fp.update({key: element.get(key) for key in ("hwnd", "pid", "rect", "runtime_id", "automation_id", "title", "state", "states")})
    elif element.get("tag") == "window":
        fp.update({key: element.get(key) for key in ("hwnd", "pid", "rect", "class_name", "process")})
    merged = set(element.get("danger") or []) | set(danger_reasons(dict(element)))
    fp["danger"] = sorted(merged)
    return fp


_SECRET_WORDS = re.compile(
    r"(pass|pwd|card|cvv|cvc|otp|one.?time|\bpin\b|token|secret|security code|ssn|aadhaar|pan\b|iban|account n)",
    re.IGNORECASE,
)
_DIGIT_RUN = re.compile(r"\d[\d \-]{4,}\d")
_MAX_SHOWN = 120


def _mask_digits(match: re.Match) -> str:
    digits = re.sub(r"\D", "", match.group(0))
    if len(digits) < 6:
        return match.group(0)
    return "•" * (len(digits) - 2) + digits[-2:]


def mask_value(value: Any, *labels: str) -> str:
    text = str(value if value is not None else "")
    if any(_SECRET_WORDS.search(str(label or "")) for label in labels):
        return "•" * max(4, min(len(text), 8))
    text = _DIGIT_RUN.sub(_mask_digits, text)
    if len(text) > _MAX_SHOWN:
        text = text[: _MAX_SHOWN - 1] + "…"
    return text


def mask_details(details: Mapping[str, Any]) -> dict[str, str]:
    element = str(details.get("element") or "")
    out: dict[str, str] = {}
    for key, value in details.items():
        if key == "value":
            out[key] = mask_value(value, key, element)
        elif key in ("site", "action"):
            out[key] = str(value)[:_MAX_SHOWN]
        else:
            out[key] = mask_value(value, key)
    return out


def _site(origin: str) -> str:
    return urllib.parse.urlsplit(origin or "").hostname or "this page"


def _details(action: AgentAction, site: str, element: Optional[Mapping[str, Any]]) -> dict[str, str]:
    args = action.args or {}
    is_desktop = action.tool.startswith(("app_", "mouse_", "window_")) or action.adapter == "windows"
    if is_desktop and not (site and site != "this page"):
        app_label = str(args.get("app") or "").strip()
        win_label = str(args.get("window") or "").strip()
        if not app_label and win_label:
            app_label = win_label.rsplit(" - ", 1)[-1].strip() if " - " in win_label else win_label
        details: dict[str, Any] = {
            "app": app_label or "Desktop app",
            "action": action.tool.replace("app_", "").replace("mouse_", "mouse ").replace("_", " "),
        }
        if win_label:
            details["window"] = re.sub(r"#\d+$", "", win_label)[:80]
    else:
        details = {"site": site, "action": action.tool.replace("browser_", "").replace("_", " ")}
    if element and element.get("name") and not element.get("is_protected"):
        clean_el = re.sub(r"#\d+$", "", str(element["name"]))[:80]
        if clean_el and clean_el != details.get("window"):
            details["element"] = clean_el
    if action.tool == "mybrowser_tabs":
        win = str(args.get("window") or "").strip()
        if win:
            details["window"] = win
        tab_q = args.get("query") if args.get("query") is not None else args.get("title")
        if tab_q is not None and str(tab_q).strip():
            details["tab"] = str(tab_q).strip()
    if action.tool == "browser_fill" and "text" in args:
        details["value"] = args["text"]
    if action.tool == "browser_select" and "option" in args:
        details["value"] = args["option"]
    if element and element.get("form_action"):
        details["sends to"] = _site(str(element["form_action"]))
    path = args.get("path")
    if path:
        details["file"] = str(path).replace("\\", "/").rsplit("/", 1)[-1]
    return mask_details(details)


class ApprovalBroker:
    def __init__(self, store: Any, ttl_s: float = APPROVAL_TTL_S, clock: Callable[[], float] = time.time) -> None:
        self.store = store
        self.ttl_s = float(ttl_s)
        self._clock = clock
        self._lock = threading.Lock()
        self._events: dict[str, threading.Event] = {}
        self._presenters: list[Callable[[ApprovalRequest], None]] = []
        self._listeners: list[Callable[[str, Outcome], None]] = []

    def add_presenter(self, fn: Callable[[ApprovalRequest], None]) -> None:
        with self._lock:
            if fn not in self._presenters:
                self._presenters.append(fn)

    def remove_presenter(self, fn: Callable[[ApprovalRequest], None]) -> None:
        with self._lock:
            if fn in self._presenters:
                self._presenters.remove(fn)

    def add_listener(self, fn: Callable[[str, Outcome], None]) -> None:
        with self._lock:
            if fn not in self._listeners:
                self._listeners.append(fn)

    def action_hash(self, action: AgentAction, origin: str, element: Optional[Mapping[str, Any]]) -> str:
        return self.store.hash_args({
            "adapter": action.adapter,
            "tool": action.tool,
            "args": dict(action.args or {}),
            "origin": origin or "",
            "element": element_fingerprint(element),
        })

    def was_rejected(self, task_id: str, action: AgentAction, origin: str, element: Optional[Mapping[str, Any]]) -> bool:
        return self.store.was_rejected(task_id, self.action_hash(action, origin, element))

    def request(
        self,
        task_id: str,
        action: AgentAction,
        origin: str,
        element: Optional[Mapping[str, Any]],
        summary: str,
        action_id: str = "",
        tier: str = "",
    ) -> ApprovalRequest:
        action_hash = self.action_hash(action, origin, element)
        act_id = action_id or uuid.uuid4().hex
        approval_id = self.store.create_approval(task_id, act_id, action_hash, summary, self.ttl_s, tier=tier)
        site = _site(origin)
        req = ApprovalRequest(
            approval_id=approval_id,
            task_id=task_id,
            action_id=act_id,
            summary=summary,
            site=site,
            expires_at=float(self._clock()) + self.ttl_s,
            details=_details(action, site, element),
            tier=str(tier or ""),
        )
        with self._lock:
            self._events[approval_id] = threading.Event()
            presenters = list(self._presenters)
        for present in presenters:
            try:
                present(req)
            except Exception:
                log.exception("approval presenter failed")
        return req

    def _finish(self, approval_id: str, outcome: Outcome) -> None:
        with self._lock:
            event = self._events.get(approval_id)
            listeners = list(self._listeners)
        if event is not None:
            event.set()
        for listener in listeners:
            try:
                listener(approval_id, outcome)
            except Exception:
                log.exception("approval listener failed")

    def needs_local(self, approval_id: str) -> bool:
        row = self.store.get_approval(approval_id)
        return str((row or {}).get("tier") or "").strip().lower() == "high"

    def decide(self, approval_id: str, approved: bool, via: str) -> bool:
        row = self.store.get_approval(approval_id)
        tier = str((row or {}).get("tier") or "").strip().lower()
        if approved and tier == "forbidden":
            return False
        if approved and tier == "high" and via not in ("voice", "dialog"):
            return False
        if not self.store.decide_approval(approval_id, bool(approved), via):
            return False
        self._finish(approval_id, Outcome.APPROVED if approved else Outcome.REJECTED)
        return True

    def cancel(self, approval_id: str, outcome: Outcome = Outcome.CANCELLED) -> None:
        self.store.void_approval(approval_id, outcome.value)
        self._finish(approval_id, outcome)

    def revoke_all(self, reason: str = "") -> list[str]:
        voided = self.store.revoke_open_approvals(Outcome.REVOKED.value, reason)
        for approval_id in voided:
            self._finish(approval_id, Outcome.REVOKED)
        return voided

    def complete(self, approval_id: str, ok: bool) -> bool:
        return self.store.finish_approval(approval_id, "completed" if ok else "failed")

    def state(self, approval_id: str) -> str:
        return self.store.approval_state(approval_id)

    def is_pending(self, approval_id: str) -> bool:
        row = self.store.get_approval(approval_id)
        return bool(row) and row["decision"] == "pending" and row["expires_at"] > float(self._clock())

    def wait(self, approval_id: str, cancel: Optional[threading.Event] = None, poll_s: float = 0.2) -> Outcome:
        with self._lock:
            event = self._events.setdefault(approval_id, threading.Event())
        while True:
            row = self.store.get_approval(approval_id)
            if row is None:
                return Outcome.CANCELLED
            decision = row["decision"]
            if decision == "approved":
                return Outcome.APPROVED
            if decision == "rejected":
                return Outcome.REJECTED
            if decision != "pending":
                return Outcome(decision) if decision in Outcome._value2member_map_ else Outcome.CANCELLED
            if cancel is not None and cancel.is_set():
                self.cancel(approval_id, Outcome.CANCELLED)
                return Outcome.CANCELLED
            if row["expires_at"] <= float(self._clock()):
                self.cancel(approval_id, Outcome.EXPIRED)
                return Outcome.EXPIRED
            event.wait(poll_s)

    def consume(
        self,
        approval_id: str,
        action: AgentAction,
        origin: str,
        fresh_element: Optional[Mapping[str, Any]],
    ) -> Outcome:
        row = self.store.get_approval(approval_id)
        if row is None:
            return Outcome.CANCELLED
        if row.get("consumed_at") is not None:
            return Outcome.CONSUMED
        if row["action_hash"] != self.action_hash(action, origin, fresh_element):
            self.cancel(approval_id, Outcome.CHANGED)
            return Outcome.CHANGED
        if self.store.consume_approval(approval_id, row["action_hash"]):
            with self._lock:
                self._events.pop(approval_id, None)
            return Outcome.APPROVED
        return self._unusable(approval_id)

    def _unusable(self, approval_id: str) -> Outcome:
        row = self.store.get_approval(approval_id)
        if row is None:
            return Outcome.CANCELLED
        if row.get("consumed_at") is not None:
            return Outcome.CONSUMED
        decision = row.get("decision")
        if decision == "rejected":
            return Outcome.REJECTED
        if decision in Outcome._value2member_map_ and decision not in ("approved", "pending"):
            return Outcome(decision)
        return Outcome.EXPIRED

    def ask(
        self,
        task_id: str,
        action: AgentAction,
        origin: str,
        element: Optional[Mapping[str, Any]],
        summary: str,
        cancel: Optional[threading.Event] = None,
    ) -> tuple[Outcome, Optional[ApprovalRequest]]:
        if self.was_rejected(task_id, action, origin, element):
            return Outcome.REJECTED, None
        req = self.request(task_id, action, origin, element, summary)
        return self.wait(req.approval_id, cancel), req


def question_for(req: ApprovalRequest) -> str:
    text = req.summary.rstrip()
    if not text.endswith((".", "?", "!")):
        text += "."
    return f"{text} Should I go ahead?"


def voice_presenter(state: Any, say: Optional[Callable[[str], Any]] = None) -> Callable[[ApprovalRequest], None]:
    def present(req: ApprovalRequest) -> None:
        from nikki.ai import threads

        store = getattr(state, "threads", None)
        question = question_for(req)
        if store is not None:
            store.open(threads.CONFIRM, question, context={"approval_id": req.approval_id})
        speak = say
        if speak is None:
            from nikki.interaction import tts

            speak = tts.say
        speak(question)

    return present


def _qt_ask(req: ApprovalRequest) -> Optional[bool]:
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        return None
    if QApplication.instance() is None:
        return None
    from nikki.ui.ui_confirmation_dialog import request_ui_confirmation

    started = time.monotonic()
    answer = request_ui_confirmation(
        title=f"Nikki wants your OK on {req.site}",
        message=question_for(req),
        details=dict(req.details),
        is_destructive=True,
    )
    if not answer and time.monotonic() - started >= 59.0:
        return None
    return bool(answer)


def dialog_presenter(
    broker: ApprovalBroker, ask: Optional[Callable[[ApprovalRequest], Optional[bool]]] = None
) -> Callable[[ApprovalRequest], None]:
    def present(req: ApprovalRequest) -> None:
        def run() -> None:
            try:
                answer = (ask or _qt_ask)(req)
            except Exception:
                log.exception("approval dialog failed")
                return
            if answer is not None and broker.is_pending(req.approval_id):
                broker.decide(req.approval_id, answer, "dialog")

        threading.Thread(target=run, daemon=True, name="agent-approval-dialog").start()

    return present


def answer_by_voice(
    approval_id: str,
    yes: Optional[bool],
    state: Any = None,
    say: Optional[Callable[[str], Any]] = None,
    speak: bool = True,
) -> Optional[str]:
    if yes is None:
        return None
    broker = shared()
    decided = broker.decide(approval_id, yes, answer_channel())
    if not speak:
        return "yes" if (decided and yes) else "no"
    talk = say
    if talk is None:
        from nikki.interaction import tts

        talk = tts.say
    if not decided:
        talk("That request already closed, so I didn't act on it.")
        return "stale"
    talk("Okay, going ahead." if yes else "Okay, I won't do that.")
    return "yes" if yes else "no"


_shared: Optional[ApprovalBroker] = None
_shared_lock = threading.Lock()


def shared() -> ApprovalBroker:
    global _shared
    with _shared_lock:
        if _shared is None:
            from nikki.agent import store

            _shared = ApprovalBroker(store.shared())
        return _shared


def reset_shared_for_tests(broker: Optional[ApprovalBroker] = None) -> None:
    global _shared
    with _shared_lock:
        _shared = broker


def _void_on_revoke(revoked: list[str]) -> None:
    with _shared_lock:
        broker = _shared
    reason = "permission revoked: " + ", ".join(sorted(revoked))
    try:
        if broker is not None:
            broker.revoke_all(reason)
            return
        from nikki.agent import store as store_mod

        existing = store_mod._shared
        if existing is not None:
            existing.revoke_open_approvals(Outcome.REVOKED.value, reason)
    except Exception:
        log.exception("couldn't void approvals after a permission was revoked")


def _register_revoke_hook() -> None:
    from nikki.core import permissions

    permissions.add_revoke_listener(_void_on_revoke)


_register_revoke_hook()
