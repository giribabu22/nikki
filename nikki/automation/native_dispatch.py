from __future__ import annotations

import logging
import os
import re
import threading
from dataclasses import dataclass, replace
from functools import wraps
from typing import Any, Callable, Optional

from nikki.core.intents import ActionResult

log = logging.getLogger(__name__)

VERIFIED, UNVERIFIED, FAILED, ASKED, DECLINED = "verified", "unverified", "failed", "asked", "declined"
ENGINE_MISSING = "The native desktop engine (nikki-ctl) isn't available, so I didn't do that."
OWN_WINDOW = "My own window is in front. Tell me which app you mean, like “close Notepad”."
NO_WINDOW = "I can't tell which window is in front, so I didn't do anything."
WAIT_S = 30.0
DIRECT_SOURCES = frozenset({"voice", "text", "typed"})
_ACTIVE_WINDOW = frozenset({"", "window", "this window", "current window", "the window", "active window"})
_APP_WORDS = re.compile(r"^(?:the|my)\s+|\s+(?:app|application)$", re.IGNORECASE)


@dataclass(frozen=True)
class Step:
    tool: str
    args: dict
    target: str
    done: str
    sent: str


@dataclass(frozen=True)
class Outcome:
    status: str
    speech: str
    code: str = ""
    executed: bool = False


class NoTarget(Exception):
    pass


class _Host:
    def __init__(self, runner: Any, task_id: str, on_ask: Callable[[], None]) -> None:
        from nikki.agent.adapters import WindowsAdapter

        self.adapters = {"windows": WindowsAdapter()}
        self.store, self.broker, self.verifier = runner.store, runner.broker, runner.verifier
        self.task_id = task_id
        self.pending_approval: Optional[str] = None
        self._cancel, self._pause, self._interrupt = threading.Event(), threading.Event(), threading.Event()
        self._on_ask = on_ask

    def _set(self, status: Any, reason: str = "") -> None:
        self.store.update_task(self.task_id, status=getattr(status, "value", str(status)))

    def _emit(self, kind: str, **data: Any) -> None:
        if kind == "approval":
            self._on_ask()


def _policy(asked_by_user: bool) -> Any:
    from nikki.agent import policy_file

    policy = policy_file.load()
    return replace(policy, desktop_needs_approval=False) if asked_by_user else policy


def _preflight() -> Any:
    from nikki.agent import window_guard

    return window_guard.inspect_foreground()


def _read(done: Any, step: Step) -> Outcome:
    from nikki.agent.gateway import Step as Gate
    from nikki.agent.schemas import Verdict

    if done.step == Gate.EXECUTED:
        code = str(getattr(done.outcome, "error", "") or "")
        verdict = done.verification.verdict
        if done.outcome.ok and verdict == Verdict.VERIFIED:
            return Outcome(VERIFIED, step.done, executed=True)
        if done.outcome.ok and verdict == Verdict.UNCERTAIN:
            return Outcome(UNVERIFIED, step.sent, "unverified", executed=True)
        if step.tool == "app_open" and code in ("target_not_found", "app_not_found"):
            return Outcome(FAILED, f"I couldn't find an installed app called {step.target}.", code)
        return Outcome(FAILED, done.receipt.summary or "That didn't work.", code or "failed", executed=True)
    if done.step == Gate.ELEMENT_MISSING:
        code = str(getattr(done.inspected, "error", "") or "window_not_found")
        if code == "window_not_found":
            return Outcome(FAILED, f"I couldn't find an open window for {step.target}.", code)
        return Outcome(FAILED, str(done.inspected.for_model or done.reason or "I couldn't check that window."), code)
    if done.step in (Gate.REJECTED, Gate.ALREADY_REJECTED):
        return Outcome(DECLINED, "", "rejected")
    if done.step == Gate.NO_ANSWER:
        speech = "I didn't hear back, so I left it alone." if done.code == "expired" else ""
        return Outcome(DECLINED, speech, done.code or "no_answer")
    if done.step == Gate.CHANGED:
        return Outcome(FAILED, "The window changed after I asked, so I left it alone.", done.code or "changed")
    if done.step in (Gate.CANCELLED, Gate.PAUSED, Gate.PAUSED_BEFORE_APPROVAL):
        return Outcome(DECLINED, "", "cancelled")
    return Outcome(FAILED, done.reason or "I'm not able to do that.", done.code or "refused")


def _combine(outcomes: list[Outcome]) -> Outcome:
    if len(outcomes) == 1:
        return outcomes[0]
    speech = " ".join(dict.fromkeys(o.speech for o in outcomes if o.speech))
    for status in (FAILED, DECLINED, UNVERIFIED):
        found = next((o for o in outcomes if o.status == status), None)
        if found is not None:
            return Outcome(status, speech, found.code, any(o.executed for o in outcomes))
    return Outcome(VERIFIED, speech, executed=True)


def _finish_task(store: Any, task_id: str, outcome: Outcome) -> None:
    status, verdict = {
        VERIFIED: ("completed", "verified"),
        UNVERIFIED: ("failed", "uncertain"),
        DECLINED: ("cancelled", None),
    }.get(outcome.status, ("failed", "failed"))
    fields = {"status": status, "result_summary": outcome.speech or outcome.code}
    if verdict:
        fields["verdict"] = verdict
    store.update_task(task_id, **fields)


class _Run:
    def __init__(self, state: Any, intent: str, detail: str, steps: list[Step], source: str, asked_by_user: bool) -> None:
        self.state, self.intent, self.detail = state, intent, detail
        self.steps, self.source, self.asked_by_user = steps, source, asked_by_user
        self.ready = threading.Event()
        self.lock = threading.Lock()
        self.handed_over = False
        self.asked = False
        self.outcome: Optional[Outcome] = None

    def _ask(self) -> None:
        with self.lock:
            self.asked = True
        self.ready.set()

    def work(self, reply: Optional[list]) -> None:
        from nikki.interaction import tts

        try:
            with tts.capture_lines(reply):
                outcome = self._execute()
        except Exception as exc:
            log.exception("native desktop command failed")
            outcome = Outcome(FAILED, "Something went wrong in the native desktop engine, so I stopped.", type(exc).__name__)
        with self.lock:
            self.outcome = outcome
            late = self.handed_over
        self.ready.set()
        if late:
            from nikki.core.intents import respond

            respond(self.state, self.result(outcome), source=self.source)

    def _execute(self) -> Outcome:
        from nikki.agent import control, gateway
        from nikki.agent.mouse_motion import MouseOverrideError
        from nikki.agent.schemas import ActionRequest

        runner = control._runner()
        control._wire(self.state, runner)
        task_id = runner.store.create_task(f"{self.intent.replace('_', ' ').lower()}: {self.detail}", "desktop",
                                           status="running")
        host = _Host(runner, task_id, self._ask)
        outcomes: list[Outcome] = []
        try:
            for step in self.steps:
                done = gateway.run_action(
                    ActionRequest(step.tool, dict(step.args), "user" if self.asked_by_user else "agent", task_id=task_id),
                    host, policy=_policy(self.asked_by_user), preflight=_preflight,
                    invoke=lambda adapter, action: adapter.call(action), interrupt=MouseOverrideError,
                )
                outcomes.append(_read(done, step))
        except Exception:
            _finish_task(runner.store, task_id, Outcome(FAILED, "", "error"))
            raise
        outcome = _combine(outcomes)
        _finish_task(runner.store, task_id, outcome)
        return outcome

    def result(self, outcome: Outcome) -> ActionResult:
        ok = outcome.status in (VERIFIED, UNVERIFIED)
        return ActionResult(
            intent=self.intent, ok=ok, speech=outcome.speech, detail=self.detail,
            is_action=outcome.status == VERIFIED,
            data={"backend": "native", "status": outcome.status, "executed": outcome.executed,
                  "verified": outcome.status == VERIFIED, "error": outcome.code or None,
                  "for_model": outcome.speech or f"Not done ({outcome.code or outcome.status})."},
        )

    def start(self) -> ActionResult:
        from nikki.interaction import tts

        threading.Thread(target=self.work, args=(tts.captured_lines(),), daemon=True, name="nikki-native-command").start()
        self.ready.wait(WAIT_S * len(self.steps))
        with self.lock:
            outcome = self.outcome
            if outcome is None:
                self.handed_over = True
        if outcome is not None:
            return self.result(outcome)
        waiting = "Waiting for the user's approval." if self.asked else "Still working on it."
        return ActionResult(
            intent="CONFIRM_REQUIRED", ok=False, speech="" if self.asked else "I'm still working on that.",
            detail=self.detail,
            data={"backend": "native", "status": ASKED, "executed": False, "verified": False, "for_model": waiting},
        )


def _window(target: str) -> tuple[str, str]:
    from nikki.agent import window_guard
    from nikki.perception import win32_windows

    if target.strip().lower() in _ACTIVE_WINDOW:
        front = window_guard.foreground_window()
        if front is None or not front.title:
            raise NoTarget(NO_WINDOW)
        if front.pid == os.getpid():
            raise NoTarget(OWN_WINDOW)
        return front.title, "the window in front"
    found = win32_windows.find_windows(target)
    return (found[0].title if found and found[0].title else target), target


def _open_steps(app: str) -> list[Step]:
    return [Step("app_open", {"app": app}, app, f"Opened {app}.",
                 f"I asked Windows to open {app}, but I haven't seen its window yet.")]


def _open_app(text: str, info: dict) -> Optional[list[Step]]:
    from nikki.automation import app_launcher

    target = text[text.lower().find("open ") + 5:].strip(" .?!")
    if target.lower() in app_launcher._COMMON_FOLDERS:
        return None
    return _open_steps(_APP_WORDS.sub("", target).strip() or target)


def _open_email(text: str, info: dict) -> Optional[list[Step]]:
    from nikki.automation import app_launcher

    return _open_steps("Outlook") if app_launcher.resolve("outlook") else None


def _open_routine(text: str, info: dict) -> Optional[list[Step]]:
    from nikki.automation import commands

    return [step for app in commands._ROUTINE_APPS for step in _open_steps(app)]


def _window_step(tool: str, verb: str, extra: Optional[dict] = None, key: str = "app") -> Callable:
    def build(text: str, info: dict) -> list[Step]:
        name, label = _window(str(info.get("target") or info.get("target2") or ""))
        return [Step(tool, {key: name, **(extra or {})}, label, f"{verb} {label}.",
                     f"I sent that to {label}, but I couldn't confirm it worked.")]

    return build


def _snap(text: str, info: dict) -> list[Step]:
    side = "right" if str(info.get("side") or "").lower() == "right" else "left"
    name, label = _window(str(info.get("target") or ""))
    return [Step("window_manage", {"app": name, "action": "snap", "side": side}, label,
                 f"Snapped {label} to the {side}.",
                 f"I tried to snap {label} to the {side}, but I couldn't confirm it moved.")]


def _save(text: str, info: dict) -> list[Step]:
    name, label = _window(str(info.get("target") or ""))
    sent = f"I pressed Ctrl+S in {label}, but I can't confirm the file was saved."
    return [Step("app_hotkey", {"window": name, "keys": "ctrl+s"}, label, f"Saved the file in {label}.", sent)]


BUILDERS: dict[str, Callable[[str, dict], Optional[list[Step]]]] = {
    "OPEN_APP": _open_app,
    "OPEN_EMAIL": _open_email,
    "OPEN_ROUTINE": _open_routine,
    "WINDOW_FOCUS": _window_step("app_focus", "Switched to"),
    "WINDOW_CLOSE": _window_step("app_close", "Closed"),
    "WINDOW_MINIMIZE": _window_step("window_manage", "Minimized", {"action": "minimize"}),
    "WINDOW_MAXIMIZE": _window_step("window_manage", "Maximized", {"action": "maximize"}),
    "WINDOW_RESTORE": _window_step("window_manage", "Restored", {"action": "restore"}),
    "WINDOW_SNAP": _snap,
    "WINDOW_SAVE": _save,
}
DESKTOP_INTENTS = frozenset(BUILDERS)
_CONFIRMED_FIRST = frozenset({"OPEN_APP", "OPEN_EMAIL", "OPEN_ROUTINE"})
_GATEWAY_ASKS = frozenset({"WINDOW_CLOSE"})


def _failure(name: str, speech: str, code: str) -> ActionResult:
    return _Run(None, name, "", [], "", True).result(Outcome(FAILED, speech, code))


def _match(intent: Any, text: str, match_info: Any) -> dict:
    if match_info:
        return dict(match_info)
    found = intent.matcher(text) if callable(intent.matcher) else None
    return dict(found) if isinstance(found, dict) else {}


def _handler(intent: Any) -> Callable:
    original, build = intent.handler, BUILDERS[intent.name]

    @wraps(original)
    def dispatch(state: Any, text: str, **kwargs: Any) -> Any:
        from nikki.agent import drivers

        if not drivers.native_selected():
            return original(state, text, **kwargs)
        info = _match(intent, text, kwargs.get("match_info"))
        source = str(kwargs.get("source") or "voice")
        try:
            steps = build(text, info)
        except NoTarget as exc:
            return _failure(intent.name, str(exc), "no_target")
        if steps is None:
            return original(state, text, **kwargs)
        if not drivers.get_driver().available:
            return _failure(intent.name, ENGINE_MISSING, "sidecar_missing")
        asked_by_user = source in DIRECT_SOURCES or intent.name in _CONFIRMED_FIRST
        return _Run(state, intent.name, steps[0].target if len(steps) == 1 else text, steps, source, asked_by_user).start()

    dispatch._native_dispatch = True
    return dispatch


def _question(original: Any) -> Callable:
    def ask(text: str, info: dict) -> Optional[str]:
        from nikki.agent import drivers

        if drivers.native_selected():
            return None
        return original(text, info) if original is not None else None

    return ask


def register(registry: Any) -> None:
    for name in sorted(DESKTOP_INTENTS):
        intent = registry.get(name)
        if intent is None or not intent.handler or getattr(intent.handler, "_native_dispatch", False):
            continue
        changes: dict[str, Any] = {"handler": _handler(intent)}
        if name in _GATEWAY_ASKS:
            changes["confirm_prompt"] = _question(intent.confirm_prompt)
        registry.register(replace(intent, **changes))
