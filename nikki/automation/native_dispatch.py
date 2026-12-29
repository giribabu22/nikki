"""Connect desktop command handlers to the guarded task runner in native mode.

Wrap handlers, rather than only Registry.dispatch, because confirmation threads
also invoke registered handlers. The Python backend retains its existing handlers.
"""
from __future__ import annotations

from dataclasses import replace
from functools import wraps

from nikki.core.intents import ActionResult


DESKTOP_INTENTS = frozenset({
    "OPEN_APP", "OPEN_ROUTINE", "OPEN_EMAIL", "SYSTEM_SCREENSHOT",
    "WINDOW_FOCUS", "WINDOW_CLOSE", "WINDOW_MINIMIZE", "WINDOW_MAXIMIZE",
    "WINDOW_RESTORE", "WINDOW_SNAP", "WINDOW_SAVE",
    "UI_LIST_CONTROLS", "UI_CLICK_CONTROL", "UI_TYPE_INTO",
})


def _handler(intent):
    original = intent.handler

    @wraps(original)
    def dispatch(state, text, **kwargs):
        from nikki.agent import control, drivers

        if drivers.selected_backend() != "native":
            return original(state, text, **kwargs)
        # Submission is not execution. TaskRunner owns tool selection, Gateway
        # approval, observation, verification and final UI events for this request.
        ok, message = control.start(state, text, kind="desktop")
        return ActionResult(
            intent=intent.name, ok=ok, speech=message, is_action=False,
            data={"task_started": ok, "executed": False, "verified": False,
                  "backend": "native"},
        )

    dispatch._native_dispatch = True
    return dispatch


def register(registry) -> None:
    for name in DESKTOP_INTENTS:
        intent = registry.get(name)
        if intent is not None and intent.handler and getattr(intent.handler, "_native_dispatch", False) is not True:
            registry.register(replace(intent, handler=_handler(intent)))
