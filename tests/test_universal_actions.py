"""Unit tests for universal Rust action wiring and Phase 2 universality polish."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from nikki.agent import control, nuace, overlay_tools, policy, task_runner, tool_registry
from nikki.agent.adapters import LOCAL_SCHEMAS, WindowsAdapter
from nikki.agent.agent_common import AgentError
from nikki.agent.drivers.rust_ctl import RustControlDriver, _validate_args
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import ActionClass, AgentAction, DESKTOP_EFFECTS


LENIENT = AgentPolicy(fill_needs_approval=False, click_needs_approval=False, desktop_needs_approval=False)
STRICT = AgentPolicy(fill_needs_approval=True, click_needs_approval=True, desktop_needs_approval=True)


def test_registry_and_schemas_expose_paste_text_and_run_steps():
    for name in ("paste_text", "run_steps"):
        assert name in DESKTOP_EFFECTS
        assert name in LOCAL_SCHEMAS
        spec = tool_registry.get(name)
        assert spec is not None
        assert spec.adapter == "windows"
        assert spec.permission == "win_control"
        assert spec.schema == f"local:{name}"


@pytest.mark.parametrize(
    "bad_kind",
    [
        "launch",
        "browser",
        "clipboard_read",
        "clipboard_write",
        "clipboard_meta",
        "screenshot",
        "ocr_window",
        "find_text_on_window",
        "system_key",
        "set_volume",
        "set_mute",
        "audio_state",
        "screen_info",
        "find",
        "move_to_monitor",
        "run_steps",
    ],
)
def test_run_steps_rejects_disallowed_and_nested_subkinds(bad_kind: str):
    step = {"kind": bad_kind}
    if bad_kind == "run_steps":
        step = {"kind": "run_steps", "steps": [{"kind": "wait_ms", "ms": 10}]}
    elif bad_kind == "launch":
        step = {"kind": "launch", "app": "notepad"}
    elif bad_kind == "clipboard_write":
        step = {"kind": "clipboard_write", "text": "hi"}

    with pytest.raises(AgentError) as exc:
        _validate_args("native_action", {"hwnd": 10, "pid": 20, "action": {"kind": "run_steps", "steps": [step]}})
    assert exc.value.code == "invalid_args"

    dec = policy.classify(AgentAction("windows", "run_steps", {"window": "Notepad", "steps": [step]}), policy=LENIENT)
    assert not dec.allowed
    assert dec.category == "disallowed_subkind"


def test_run_steps_bounds_coords_and_committing_approval():
    # Empty and >32 rejected
    for count in (0, 33):
        steps = [{"kind": "wait_ms", "ms": 10}] * count
        with pytest.raises(AgentError):
            _validate_args("native_action", {"hwnd": 10, "pid": 20, "action": {"kind": "run_steps", "steps": steps}})
        dec = policy.classify(AgentAction("windows", "run_steps", {"window": "Notepad", "steps": steps}), policy=LENIENT)
        assert not dec.allowed

    # Coordinate out of ±100_000 rejected by policy
    bad_coord = [{"kind": "click", "x": 100_001, "y": 50, "button": "left", "clicks": 1}]
    dec = policy.classify(AgentAction("windows", "run_steps", {"window": "Notepad", "steps": bad_coord}), policy=LENIENT)
    assert not dec.allowed and dec.category == "invalid_coords"

    # Non-committing batch allowed under lenient policy, asks under strict policy
    safe_steps = [
        {"kind": "click", "x": -1500, "y": 200, "button": "left", "clicks": 1, "modifiers": ["ctrl"], "restore_cursor": False},
        {"kind": "wait_ms", "ms": 50},
        {"kind": "scroll", "x": -1500, "y": 200, "delta": -3, "horizontal": True},
    ]
    valid = _validate_args("native_action", {"hwnd": 10, "pid": 20, "action": {"kind": "run_steps", "steps": safe_steps, "stop_on_error": True}})
    assert len(valid["action"]["steps"]) == 3
    assert policy.classify(AgentAction("windows", "run_steps", {"window": "Canvas", "steps": safe_steps}), policy=LENIENT).needs_approval is False
    assert policy.classify(AgentAction("windows", "run_steps", {"window": "Canvas", "steps": safe_steps}), policy=STRICT).needs_approval is True

    # Committing sub-steps (hotkey / manage close) NEVER auto-approve even under lenient policy
    for committing in (
        {"kind": "hotkey", "keys": "ctrl+s"},
        {"kind": "manage", "action": "close"},
    ):
        dec = policy.classify(AgentAction("windows", "run_steps", {"window": "Notepad", "steps": [committing]}), policy=LENIENT)
        assert dec.allowed and dec.needs_approval and dec.action_class == ActionClass.CONSEQUENTIAL

    # Driver skips redundant observe when pinned and does not echo step text back
    calls = []

    class _FakeClient:
        restart_epoch = 1

        def call(self, op, args, **_kw):
            calls.append((op, args))
            return {"hwnd": 10, "sent": True, "verified": True, "steps_completed": 1, "total_steps": 1, "results": [], "duration_ms": 4}

    drv = RustControlDriver(client=_FakeClient())
    res = drv.run_steps("Notepad", [{"kind": "paste_text", "text": "hello world"}], expected_hwnd=10, expected_pid=20)
    assert res["steps_completed"] == 1
    assert "steps" not in res
    assert [op for op, _ in calls] == ["native_action"]


def test_modifiers_drag_button_restore_cursor_horizontal_scroll_and_relative_move():
    # Valid pointer upgrades in Rust protocol validator
    click = _validate_args("native_action", {
        "hwnd": 1, "pid": 2,
        "action": {"kind": "click", "x": 10, "y": 20, "button": "left", "clicks": 1, "modifiers": ["Ctrl", "SHIFT"], "restore_cursor": False},
    })
    assert click["action"]["modifiers"] == ["ctrl", "shift"]
    assert click["action"]["restore_cursor"] is False

    for btn in ("left", "right", "middle"):
        drag = _validate_args("native_action", {
            "hwnd": 1, "pid": 2,
            "action": {"kind": "drag", "x1": 10, "y1": 20, "x2": 100, "y2": 200, "button": btn, "modifiers": ["alt"], "restore_cursor": True},
        })
        assert drag["action"]["button"] == btn
        assert drag["action"]["modifiers"] == ["alt"]
        assert drag["action"]["restore_cursor"] is True

    hscroll = _validate_args("native_action", {
        "hwnd": 1, "pid": 2,
        "action": {"kind": "scroll", "x": 50, "y": 60, "delta": 4, "horizontal": True, "modifiers": ["ctrl"], "restore_cursor": False},
    })
    assert hscroll["action"]["horizontal"] is True
    assert hscroll["action"]["modifiers"] == ["ctrl"]

    rel = _validate_args("native_action", {
        "hwnd": 1, "pid": 2,
        "action": {"kind": "move", "x": -40, "y": 25, "relative": True},
    })
    assert rel["action"]["relative"] is True

    # Invalid modifiers / drag button / non-bool horizontal / duplicate modifiers rejected
    for bad_action in (
        {"kind": "click", "x": 1, "y": 2, "button": "left", "clicks": 1, "modifiers": ["super"]},
        {"kind": "click", "x": 1, "y": 2, "button": "left", "clicks": 1, "modifiers": ["ctrl", "CTRL"]},
        {"kind": "drag", "x1": 0, "y1": 0, "x2": 5, "y2": 5, "button": "side"},
        {"kind": "scroll", "x": 1, "y": 2, "delta": 2, "horizontal": "yes"},
        {"kind": "move", "x": 100_001, "y": 0, "relative": True},
    ):
        with pytest.raises(AgentError) as exc:
            _validate_args("native_action", {"hwnd": 1, "pid": 2, "action": bad_action})
        assert exc.value.code == "invalid_args"

    # Policy matches driver invariants
    assert policy.classify(AgentAction("windows", "mouse_click", {"x": 10, "y": 20, "modifiers": ["ctrl", "shift"], "restore_cursor": False}), policy=LENIENT).allowed
    assert policy.classify(AgentAction("windows", "mouse_drag", {"x1": 1, "y1": 2, "x2": 3, "y2": 4, "button": "middle", "modifiers": ["alt"]}), policy=LENIENT).allowed
    assert policy.classify(AgentAction("windows", "mouse_scroll", {"x": 1, "y": 2, "delta": 3, "horizontal": True}), policy=LENIENT).allowed
    assert policy.classify(AgentAction("windows", "mouse_move", {"x": -15, "y": 10, "relative": True}), policy=LENIENT).allowed
    assert not policy.classify(AgentAction("windows", "mouse_drag", {"x1": 1, "y1": 2, "x2": 3, "y2": 4, "button": "invalid"}), policy=LENIENT).allowed
    assert not policy.classify(AgentAction("windows", "mouse_click", {"x": 1, "y": 2, "modifiers": ["ctrl", "ctrl"]}), policy=LENIENT).allowed
    assert not policy.classify(AgentAction("windows", "mouse_scroll", {"x": 1, "y": 2, "delta": 3, "horizontal": "true"}), policy=LENIENT).allowed

    # Adapter inspect_click pins target window for relative move instead of rect hit-testing deltas
    adapter = WindowsAdapter()
    adapter.inspect = lambda win: ({"hwnd": 7, "pid": 8, "title": "Blender", "process": "blender.exe", "rect": [100, 100, 900, 700]}, None)
    fp, _ = adapter.inspect_click({"window": "Blender", "x": -30, "y": 20, "relative": True})
    assert fp is not None and fp["hwnd"] == 7


def test_paste_text_validation_and_secret_rejection():
    # Valid paste_text
    valid = _validate_args("native_action", {
        "hwnd": 11, "pid": 22, "action": {"kind": "paste_text", "text": "Hello multi-line\nworld!", "restore_clipboard": True},
    })
    assert valid["action"]["restore_clipboard"] is True

    # Invalid payloads (empty, NUL, >64_000 UTF-8 bytes)
    for bad_text in ("", "abc\x00def", "x" * 64_001):
        with pytest.raises(AgentError) as exc:
            _validate_args("native_action", {"hwnd": 11, "pid": 22, "action": {"kind": "paste_text", "text": bad_text}})
        assert exc.value.code == "invalid_args"
        assert "abc" not in exc.value.message

    # Secrets rejected by policy (Luhn card, API key, password assignment, protected field)
    for secret in ("4111 1111 1111 1111", "sk-1234567890abcdefghij", "password=hunter2"):
        dec = policy.classify(AgentAction("windows", "paste_text", {"window": "Notepad", "text": secret}), policy=LENIENT)
        assert not dec.allowed and dec.category == "secret_value"

    dec_prot = policy.classify(
        AgentAction("windows", "paste_text", {"window": "App", "text": "normal text"}),
        element={"is_protected": True, "hwnd": 11, "pid": 22, "process": "app.exe"},
        policy=LENIENT,
    )
    assert not dec_prot.allowed and dec_prot.category == "protected_field"

    dec_ctrl = policy.classify(
        AgentAction("windows", "paste_text", {"window": "App", "control": "Password", "text": "normal text"}),
        policy=LENIENT,
    )
    assert not dec_ctrl.allowed and dec_ctrl.category == "protected_field"

    # Safe text under strict mode asks and masks; driver does not echo text in returned dict
    dec_strict = policy.classify(AgentAction("windows", "paste_text", {"window": "Notepad", "text": "hello world"}), policy=STRICT)
    assert dec_strict.allowed and dec_strict.needs_approval

    class _FakeClient:
        restart_epoch = 1

        def call(self, op, args, **_kw):
            return {"hwnd": 11, "sent": True, "verified": False, "bytes": 11, "restored_clipboard": True, "message": "Pasted."}

    drv = RustControlDriver(client=_FakeClient())
    res = drv.paste_text("Notepad", "hello world", expected_hwnd=11, expected_pid=22)
    assert res["bytes"] == 11
    assert "text" not in res


def test_overlay_tools_allows_signed_virtual_desktop_coords():
    assert overlay_tools.MIN_COORD == -100_000
    assert overlay_tools.MAX_COORD == 100_000
    assert overlay_tools.validate_overlay_args("overlay_circle", {"x": -1920, "y": -100})[0] is True
    assert overlay_tools.validate_overlay_args("overlay_arrow", {"x1": -1920, "y1": 0, "x2": 10001, "y2": -50})[0] is True
    assert overlay_tools.validate_overlay_args("overlay_text", {"text": "Look left", "x": -800, "y": 50})[0] is True
    assert overlay_tools.validate_overlay_args("overlay_circle", {"x": -100_001, "y": 0})[1] == "invalid_coords"
    assert overlay_tools.validate_overlay_args("overlay_circle", {"x": 0, "y": 100_001})[1] == "invalid_coords"


def test_freeform_paint_offline_guard(monkeypatch):
    monkeypatch.setattr(control, "_perm_granted", lambda _name: True)
    monkeypatch.setattr(control, "_runner", lambda **kw: pytest.fail("Should fail fast before launching runner"))
    monkeypatch.setattr(control, "_text_model_available", lambda: False)
    ok, msg = control.start(None, "Draw a horse in Paint")
    assert ok is False
    assert "AI model" in msg


def test_can_batch_followup_pins_by_hwnd():
    assert task_runner._can_batch_followup("app_click", {"hwnd": 101, "window": "Notepad"}, "app_click", {"hwnd": 101, "window": "Untitled - Notepad"})
    assert not task_runner._can_batch_followup("app_click", {"hwnd": 102, "window": "Notepad"}, "app_click", {"hwnd": 101, "window": "Notepad"})
    assert not task_runner._can_batch_followup("app_click", {"hwnd": 101, "window": "Notepad"}, "app_click", {"window": "Notepad"})
    assert not task_runner._can_batch_followup("app_click", {"expected_hwnd": 0, "window": "Notepad"}, "app_click", {"expected_hwnd": 0, "window": "Notepad"})
    assert task_runner._can_batch_followup("app_click", {"window": "Notepad"}, "app_click", {"window": "notepad"})


@pytest.mark.parametrize("native_state, expected", [(None, ()), ("on", ("checked",)), ("off", ("unchecked",)), ("selected", ("selected",)), ("indeterminate", ("indeterminate",))])
def test_adaptive_scene_keeps_rust_only_on_empty_non_uia_window(monkeypatch, tmp_path: Path, native_state, expected):
    from nikki.agent import apps, window_guard

    shot_file = tmp_path / "shot.jpg"
    shot_file.write_bytes(b"fake-jpeg-bytes")

    fg = SimpleNamespace(hwnd=555, pid=666, title="CanvasGame", process="game.exe", class_name="SDL_app")
    monkeypatch.setattr(window_guard, "foreground_window", lambda: fg)
    monkeypatch.setattr(window_guard, "classify_window", lambda _w, block_private=True: SimpleNamespace(blocked=False))
    monkeypatch.setattr(apps, "app_snapshot", lambda _w: pytest.fail("Should not fall back to Python app_snapshot for empty non-UIA window"))

    class _FakeClient:
        restart_epoch = 1

        def call(self, op, args, **_kw):
            if op == "observe":
                nodes = [] if native_state is None else [{"name": "Pencil", "role": "btn", "state": native_state, "rect": [10, 10, 40, 40]}]
                return {"window": {"hwnd": 555, "pid": 666, "title": "CanvasGame", "process": "game.exe", "rect": [0, 0, 800, 600]}, "nodes": nodes}
            return {}

    drv = RustControlDriver(client=_FakeClient())
    drv.screen_info = lambda: {"monitors": [{"native_rect": [0, 0, 1920, 1080], "logical_rect": [0, 0, 1920, 1080], "scale": 1.0}]}
    drv.screenshot = lambda *a, **kw: {"path": str(shot_file), "width": 800, "height": 600, "encoding": "jpeg"}

    scene = drv.adaptive_scene("game.exe")
    assert scene["rust_only_scene"] is True
    if native_state is None:
        assert scene["elements"] == []
    else:
        assert scene["elements"][0]["states"] == expected
    assert scene["screenshot_path"] == str(shot_file)


def test_pending_reason_code_controls_refocus():
    p = nuace.Pending("Some message", reason="not_foreground")
    assert p.reason == "not_foreground"
    plain = nuace.Pending("The window is not in front.")
    assert plain.reason == ""


@pytest.mark.parametrize("step, category, action_class", [
    ({"kind": "type", "text": "hello", "press_enter": False}, "run_steps_typing", ActionClass.INPUT),
    ({"kind": "paste_text", "text": "hello"}, "run_steps_typing", ActionClass.INPUT),
    ({"kind": "type", "text": "hello", "press_enter": True}, "run_steps_committing", ActionClass.CONSEQUENTIAL),
    ({"kind": "type", "text": "hello\n", "press_enter": False}, "run_steps_committing", ActionClass.CONSEQUENTIAL),
])
def test_typing_in_a_batch_always_asks_and_shows_what_is_typed(step, category, action_class):
    dec = policy.classify(AgentAction("windows", "run_steps", {"window": "Notepad", "steps": [step]}), policy=LENIENT)
    assert dec.allowed and dec.needs_approval
    assert (dec.category, dec.action_class) == (category, action_class)
    assert "hello" in dec.reason


def test_paste_text_asks_like_other_raw_keyboard_input():
    dec = policy.classify(AgentAction("windows", "paste_text", {"window": "Notepad", "text": "hello"}), policy=LENIENT)
    assert dec.allowed and dec.needs_approval


def test_run_steps_total_wait_is_bounded():
    def decide(count):
        steps = [{"kind": "wait_ms", "ms": 500}] * count
        return policy.classify(AgentAction("windows", "run_steps", {"window": "Notepad", "steps": steps}), policy=LENIENT)

    assert decide(12).allowed
    assert not decide(13).allowed


@pytest.mark.parametrize("reply, ok, error", [
    ({"steps_completed": 2, "total_steps": 2, "results": []}, True, None),
    ({"steps_completed": 1, "total_steps": 2, "stopped_reason": "stale_target:Foreground window changed.",
      "results": [{"index": 0, "ok": True}, {"index": 1, "ok": False, "error": "stale_target:Foreground window changed."}]},
     False, "stale_target"),
    ({"steps_completed": 1, "total_steps": 2,
      "results": [{"index": 0, "ok": False, "error": "no focus"}, {"index": 1, "ok": True}]}, False, "step_failed"),
])
def test_run_steps_outcome_follows_completed_steps(monkeypatch, reply, ok, error):
    from nikki.agent import drivers

    data = {"sent": True, "verified": False, "window": "Notepad", **reply}
    driver = SimpleNamespace(name="rust", available=True, run_steps=lambda *a, **k: data)
    monkeypatch.setattr(drivers, "get_driver", lambda: driver)
    monkeypatch.setattr(drivers, "require_driver", lambda *_a: driver)
    monkeypatch.setattr(WindowsAdapter, "_sync_driver_epoch", lambda *_a: None)
    action = AgentAction("windows", "run_steps", {"window": "Notepad", "steps": [{"kind": "wait_ms", "ms": 1}] * 2},
                         point_target={"hwnd": 10, "pid": 20})
    out = WindowsAdapter().call(action)
    assert out.ok is ok
    assert out.error == error
    if not ok:
        assert "already ran" in out.for_model
