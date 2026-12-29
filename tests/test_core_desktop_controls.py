from __future__ import annotations

from types import SimpleNamespace

import pytest

from nikki.agent import apps, policy_file, tool_registry
from nikki.agent.adapters import LOCAL_SCHEMAS, WindowsAdapter
from nikki.agent.browser_session import AgentError
from nikki.agent.policy import classify
from nikki.agent.schemas import ActionClass, AgentAction, ToolOutcome
from nikki.agent.verifier import Verifier, Verdict


def test_mouse_move_is_smooth_and_revalidates_target(monkeypatch):
    pag = object()
    target = SimpleNamespace(hwnd=71)
    moves = []
    checks = []
    monkeypatch.setattr(apps, "_pyautogui", lambda: pag)
    monkeypatch.setattr(
        apps,
        "_prepare_mouse_points",
        lambda points, window, _pag: ([(10, 20, 100, 200)], target),
    )
    monkeypatch.setattr(
        apps,
        "_check_point_target",
        lambda x, y, win=None: checks.append((x, y, win)) or (71, "Notes"),
    )
    from nikki.agent import mouse_motion

    positions = iter([(4, 5), (100, 200)])
    monkeypatch.setattr(mouse_motion, "current_position", lambda *_args: next(positions))
    monkeypatch.setattr(
        mouse_motion,
        "smooth_move",
        lambda _pag, x1, y1, x2, y2, **kw: moves.append((x1, y1, x2, y2, kw["speed"])) or True,
    )

    result = apps.mouse_move(10, 20, window="Notepad", speed="slow")

    assert result["verified"] is True
    assert result["hwnd"] == 71
    assert moves == [(4, 5, 100, 200, "slow")]
    assert checks == [(100, 200, target)]


def test_mouse_move_refuses_a_window_that_moved(monkeypatch):
    target = SimpleNamespace(hwnd=71)
    monkeypatch.setattr(apps, "_pyautogui", lambda: object())
    monkeypatch.setattr(apps, "_prepare_mouse_points", lambda *_args: ([(1, 2, 10, 20)], target))
    monkeypatch.setattr(apps, "_check_point_target", lambda *_args: (72, "Other"))
    from nikki.agent import mouse_motion

    monkeypatch.setattr(mouse_motion, "current_position", lambda *_args: (10, 20))
    monkeypatch.setattr(mouse_motion, "smooth_move", lambda *_args, **_kwargs: True)

    with pytest.raises(AgentError) as exc:
        apps.mouse_move(1, 2, window="Notepad")
    assert exc.value.code == "focus_failed"


def test_click_shortcuts_delegate_without_duplicating_mouse_logic(monkeypatch):
    calls = []
    monkeypatch.setattr(
        apps,
        "mouse_click",
        lambda x, y, **kwargs: calls.append((x, y, kwargs)) or {"verified": True},
    )

    assert apps.mouse_right_click(4, 5, window="Paint", speed="fast")["verified"]
    assert apps.mouse_triple_click(6, 7, window="Notepad", speed="slow")["verified"]
    assert calls == [
        (4, 5, {"button": "right", "window": "Paint", "speed": "fast", "cancel_ev": None}),
        (6, 7, {"clicks": 3, "window": "Notepad", "speed": "slow", "cancel_ev": None}),
    ]


def test_app_scroll_targets_window_center_and_reports_observed_change(monkeypatch):
    win = SimpleNamespace(hwnd=44)
    monkeypatch.setattr(apps, "_require_writable_window", lambda *_args: ("Notepad", win))
    monkeypatch.setattr(apps.win32_windows, "visible_rect", lambda _hwnd: (100, 200, 500, 600))
    monkeypatch.setattr(apps.dpi, "native_to_logical", lambda x, y: (x / 2, y / 2))
    calls = []
    monkeypatch.setattr(
        apps,
        "mouse_scroll",
        lambda x, y, delta, **kwargs: calls.append((x, y, delta, kwargs))
        or {"x": x, "y": y, "delta": delta, "changed": True, "verified": None, "evidence": "Content changed."},
    )

    result = apps.app_scroll("Notepad", -3, speed="normal")

    assert calls == [(150, 200, -3, {"window": "Notepad", "speed": "normal", "cancel_ev": None})]
    assert result["changed"] is True
    assert result["evidence"] == "Content changed."


def test_app_wait_has_stable_success_and_timeout_shapes(monkeypatch):
    win = SimpleNamespace(hwnd=91)
    monkeypatch.setattr(apps, "_find_window", lambda query: win if query == "Ready" else None)
    monkeypatch.setattr(apps.ui_policy, "check", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(apps, "_safe_window_labels", lambda _win: ("notepad", "Notepad", "Notes"))

    ready = apps.app_wait("Ready", timeout_s=0)
    waiting = apps.app_wait("Missing", timeout_s=0)

    assert {key: value for key, value in ready.items() if key != "elapsed_ms"} == {
        "window": "Notepad",
        "ready": True,
        "hwnd": 91,
        "title": "Notes",
        "process": "notepad",
        "verified": True,
    }
    assert set(waiting) == {"window", "ready", "hwnd", "title", "process", "elapsed_ms", "verified"}
    assert waiting["ready"] is False and waiting["hwnd"] is None


def test_screen_info_returns_serializable_geometry_cursor_and_safe_app(monkeypatch):
    from nikki.agent import mouse_motion, window_guard
    from nikki.core import permissions

    screens = [(0.0, 0.0, 1920.0, 1080.0, 1.0)]
    monkeypatch.setattr(permissions, "is_granted", lambda name: name == "screen_inspection")
    monkeypatch.setattr(apps.dpi, "screen_specs", lambda: screens)
    monkeypatch.setattr(apps.dpi, "native_to_logical", lambda x, y, _screens: (float(x), float(y)))
    monkeypatch.setattr(apps, "_pyautogui", lambda: object())
    monkeypatch.setattr(mouse_motion, "current_position", lambda _pag: (321, 654))
    monkeypatch.setattr(
        window_guard,
        "inspect_foreground",
        lambda: window_guard.SensitiveStatus(False, app="Notepad"),
    )

    result = apps.screen_info()

    assert result == {
        "monitors": screens,
        "cursor_native": (321, 654),
        "cursor_logical": (321.0, 654.0),
        "foreground_app": "Notepad",
        "verified": True,
    }


def test_core_desktop_tools_are_registered_classified_and_offered():
    names = {
        "mouse_move",
        "mouse_right_click",
        "mouse_triple_click",
        "app_scroll",
        "app_wait",
        "screen_info",
    }
    offered = {schema["function"]["name"] for schema in WindowsAdapter().tool_schemas()}
    assert names <= set(LOCAL_SCHEMAS)
    assert names <= offered
    assert names <= set(tool_registry.PHASE1_SPECS)
    assert {tool_registry.get(name).adapter for name in names} == {"windows"}

    desktop_policy = policy_file.AgentPolicy(desktop_needs_approval=False)
    for name in ("app_wait", "screen_info"):
        decision = classify(AgentAction("windows", name, {"window": "Notepad"}), policy=desktop_policy)
        assert decision.allowed and not decision.needs_approval and decision.action_class == ActionClass.READ
    for name, args in (
        ("mouse_move", {"x": 1, "y": 2}),
        ("mouse_right_click", {"x": 1, "y": 2}),
        ("mouse_triple_click", {"x": 1, "y": 2}),
        ("app_scroll", {"window": "Notepad", "delta": -1}),
    ):
        decision = classify(AgentAction("windows", name, args), policy=desktop_policy)
        assert decision.allowed and not decision.needs_approval and decision.action_class == ActionClass.INPUT


def test_core_desktop_tools_dispatch_and_verify(monkeypatch):
    calls = []
    monkeypatch.setattr(apps, "mouse_move", lambda x, y, window="": calls.append(("move", x, y, window)) or {"verified": True})
    monkeypatch.setattr(apps, "mouse_right_click", lambda x, y, window="": calls.append(("right", x, y, window)) or {"changed": True})
    monkeypatch.setattr(apps, "mouse_triple_click", lambda x, y, window="": calls.append(("triple", x, y, window)) or {"changed": True})
    monkeypatch.setattr(apps, "app_scroll", lambda window, delta: calls.append(("scroll", window, delta)) or {"changed": True})
    monkeypatch.setattr(apps, "app_wait", lambda window, timeout_s=10: calls.append(("wait", window, timeout_s)) or {"ready": True, "verified": True})
    monkeypatch.setattr(apps, "screen_info", lambda: calls.append(("screen",)) or {"monitors": [[0, 0, 100, 100, 1]], "verified": True})
    adapter = WindowsAdapter()
    actions = (
        AgentAction("windows", "mouse_move", {"x": 1, "y": 2, "window": "Paint"}),
        AgentAction("windows", "mouse_right_click", {"x": 3, "y": 4}),
        AgentAction("windows", "mouse_triple_click", {"x": 5, "y": 6}),
        AgentAction("windows", "app_scroll", {"window": "Notepad", "delta": -2}),
        AgentAction("windows", "app_wait", {"window": "Calculator", "timeout_s": 1}),
        AgentAction("windows", "screen_info", {}),
    )
    outcomes = [adapter.call(action) for action in actions]

    assert all(outcome.ok for outcome in outcomes)
    assert calls == [
        ("move", 1, 2, "Paint"), ("right", 3, 4, ""), ("triple", 5, 6, ""),
        ("scroll", "Notepad", -2), ("wait", "Calculator", 1), ("screen",),
    ]

    verifier = Verifier()
    for action, outcome in zip(actions, outcomes):
        action_class = ActionClass.READ if action.tool in {"app_wait", "screen_info"} else ActionClass.INPUT
        expected = Verdict.VERIFIED if outcome.data.get("verified") else Verdict.UNCERTAIN
        assert verifier.step(action, outcome, action_class).verdict == expected
    uncertain = ToolOutcome(True, "moved", {"verified": False})
    assert verifier.step(actions[0], uncertain, ActionClass.INPUT).verdict == Verdict.UNCERTAIN


def test_default_launch_apps_include_follow_on_catalog():
    expected = {
        "Chrome", "Edge", "Firefox", "Discord", "Slack", "Zoom", "VLC", "OBS Studio",
        "Figma", "GIMP", "Notion", "Obsidian",
    }
    assert expected <= set(policy_file.DEFAULT_LAUNCH_APPS)
    for sensitive in ("Task Manager", "Windows Terminal", "Git Bash"):
        assert sensitive not in policy_file.DEFAULT_LAUNCH_APPS

